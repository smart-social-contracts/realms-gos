import builtins
import io
import json
import sys
import traceback

import basilisk
from core import auth, build_variant, candid, chain, journal, language, legislation, localtime, zones
import constants
from constants import ALPHA_RELEASE
import ggg
from core import sandbox
from api import tasks
from core.db import CONVERT_IDS, PAGE_MAX, Conflict, Fail, Forbidden, Unavailable, convert_legacy_indexes, page, view
from api.extensions import trust
from ggg import Calendar, Department, Event, Fund, Member, Realm, Registry, Treasury, User, UserProfile
from ic_python_db import Database, Entity
from api import codex, installs, proposals
from core.op import WouldWait, audit, by_one, call, dispatch, on_behalf, op, ops, watched
from core.ratio import ONE
from core.pending import quoted, without_secrets
from api.members import in_charge
from api.proposals import root

VERSION = "VERSION_PLACEHOLDER"
RELEASE_WASM = "realm_backend.wasm.gz"  # as `realms files publish-release` stores it

PROFILES = {
    "admin": ["all"],
    "member": [
        "self.join", "self.update_public_profile", "self.update_private_data", "self.change_quarter",
        "self.invoice_refresh", "self.data_view", "self.data_manage", "self.delegate", "realm.data_view",
        "proposal.create", "proposal.vote", "federal_vote.propose", "dispute.create", "dispute.view",
        "identity.submit", "attribute.submit", "license.apply", "request.file", "tax.declare", "bid.submit",
        "extension.call",
    ],
    # Held only while the realm is in setup (I-ADM-2): the launch takes it from whoever holds it, and nobody is given it
    # after (members.give). org.set_policy decides how the root department, and any other, decides: the launch asks for
    # the root's (setup_launch).
    "founder": [
        "realm.configure", "realm.configure.branding", "realm.configure.tokens", "realm.configure.infrastructure",
        "realm.configure.trust_policy", "realm.register", "codex.install", "extension.install", "governance.update",
        "it_team.set", "org.set_policy",
    ],
}
# The founder profile an earlier release made, which a realm still in setup is given anew (``start``).
EARLIER_FOUNDER = PROFILES["founder"][:-1]
INSTALL = ("network", "can_test_mode", "founder")
FIELDS = {
    "realm": ("name", "manifesto", "terms", "welcome_message", "open_registration", "ai_assistant_enabled",
              "quarter_join_mode", "auto_scale_enabled", "timezone", "languages", "journal_signing", "test_mode",
              "test_flags", "demo_population", "unlisted"),
    "branding": ("logo_url", "background_image_url", "primary_color"),
    "tokens": ("accounting_currency", "accounting_currency_decimals", "accounting_currency_rounding",
               "token_canister_id", "nft_canister_id", "shared_tokens_json"),
    "infrastructure": ("frontend_canister_id", "file_registry_canister_id", "marketplace_canister_id",
                       "installer_canister_id", "baton_canister_id", "conductor_canister_id", "casals_stand"),
    "trust_policy": ("require_marketplace_approval", "trusted_approvers", "trusted_principals", "identity_verifiers"),
}
# Set by the realm's host alone (``hosted``), in its setup: the installer it names holds ``all`` until the launch
# (core.auth.permissions). After the launch the field only records which installer made the realm.
HOST_FIELDS = ("installer_canister_id",)
# The switches a test or demo realm sets through ``test_flags``. The shell reads each as ``test_mode_<name>``, while the CLI,
# the deployment descriptors and the installer name it without the prefix: a realm kept the name it was given, and the
# shell never saw the switch (realms-gos#737, #738).
TEST_FLAG_NAMES = ("ii_bypass", "user_self_registration", "demo_data", "skip_terms", "skip_passport_zkproof",
              "disable_monetary_tokens", "demo_notice")
# The branding images are kept in the Realm row as data URLs, and setup_step answers with the whole setup state, both
# images included: an update's reply may not pass 2 MiB, so two images and the rest of the state must fit in it. The
# frontend compresses an image to 700 KiB (imageDataUrl.ts), which is 955,759 characters in base64 with the
# "data:image/jpeg;base64," prefix; IMAGE_MAX leaves a little room over that.
IMAGES = ("logo_url", "background_image_url")
# The most a demo realm may show as its head count (demo_population): the world's people.
POPULATION_MAX = 10_000_000_000
IMAGE_MAX = 960_000
# The realm's texts a quarter keeps in sync travel whole with every settings push, whose record (a FederationMessage)
# holds at most 65,536 characters; and the Realm row is read on every message.
TEXTS = ("manifesto", "terms")
TEXT_MAX = 20_000
# Kept in manifest_data["casals"], not on Realm: the stand Casals built the realm on, its baton and its conductor.
CASALS = ("baton_canister_id", "conductor_canister_id", "casals_stand")
# Kept in manifest_data too: how far db_convert_indexes has got, {"after": key, "refused": [key, ...]} while it runs and
# {"done": True, "refused": [...]} at the end (a new realm: {"done": True}). "refused" names the lists it skipped as
# too long to convert.
INDEX_CONVERSION = "index_conversion"
LEG_INDEX = "leg_index"  # FederalVoteLeg.proposal_id indexed for the legs that predate the index (#488)
HEX = "0123456789abcdef"
COUNTED = ("User", "Member", "Department", "Organization", "Proposal", "Extension", "Task", "Notification")
SHELL = """class _Ops:
    def __getattr__(self, name):
        return lambda args=None, **kw: rpc("op", name=name, args={**(args or {}), **kw})


ops = _Ops()


def main():
    return (%s)
"""
CONSOLE = """class Refused(Exception):
    pass


class GGG:
    def __getattr__(self, name):
        def operation(**args):
            reply = rpc("op", name=name, args=args)
            if reply.pop("ok"):
                return reply
            raise type(reply["kind"].title().replace("_", ""), (Refused,), {})(reply["error"])
        return operation


def plain(value, room, depth=0):
    room[0] -= 1
    if room[0] < 0 or depth > 20:
        return False
    if type(value) in (list, tuple):
        return all(plain(v, room, depth + 1) for v in value)
    if type(value) is dict:
        return all(type(k) is str and plain(k, room) and plain(v, room, depth + 1) for k, v in value.items())
    if type(value) is str:
        return value.encode("utf-8", "replace").decode() == value
    if type(value) is float:
        return value - value == 0
    return value is None or type(value) is bool or type(value) is int and abs(value) < 2**63


def where(error):
    line, step = 0, error.__traceback__
    while step:
        line = step.tb_lineno if step.tb_frame.f_code.co_filename == "<console>" else line
        step = step.tb_next
    return " (line %d)" % line if line > 1 else ""


def main(code, kept, most, keep):
    shown, room = [], [keep]

    def show(*values, sep=" ", end="\\n", **_):
        shown.append(sep.join(map(str, values)) + end)

    space = {"__name__": "__console__", "print": show, "ggg": GGG(), "Refused": Refused}
    given = set(space)
    try:
        space.update(kept)
        try:
            line = compile(code.strip(), "<console>", "eval")
        except SyntaxError:
            exec(compile(code, "<console>", "exec"), space)
        else:
            value = eval(line, space)
            if value is not None:
                show(repr(value))
    except (Exception, SystemExit) as e:
        show("%s: %s%s" % (type(e).__name__, e, where(e)))
    left = {k: v for k, v in space.items() if type(k) is str and k not in given and k[:1] != "_" and plain(v, room)}
    output = "".join(shown).encode("utf-8", "replace").decode()
    if len(output) > most:
        output = output[:most] + "\\n(the output is longer than %d characters: the rest is not shown)\\n" % most
    return {"output": output, "kept": left if room[0] >= 0 and len(repr(left)) <= keep else None}
"""
OUTPUT_MAX = 150_000  # characters: a reply holds 2 MiB, and JSON may write one character in 12 bytes
KEPT_MAX = 20_000
CONSOLES_MAX = 32
WAITS_MAX = 30
consoles = {}
roots = {}


# The realms the releases built, v0.1.1 to v0.8.0-rc3, run the realm backend this one replaced (tag v0.8.0-rc3),
# over the same stable memory but with other fields, types and versions, so nothing here can read their rows or convert
# them: they are end of life (docs/deployment/README.md, "Realms of the releases up to v0.8.0-rc3"). Every build of this
# backend writes its Realm row at install, with an ``id`` field (its alias, "1"). The releases tell themselves apart by
# lacking it: from v0.3.5 this backend reads their Realm row, which has no ``id``; before, it reads none of their rows,
# so it finds no Realm row at all, and would otherwise start a new realm over theirs.
RELEASE_REALM = (
    "Upgrade refused, and nothing was changed: the realm keeps the release it runs and all of its data. It holds no "
    "realm of this backend: a realm of a release tagged v0.8.0-rc3 or earlier cannot be upgraded to this release, "
    "which replaced their data model. See \"Realms of the releases up to v0.8.0-rc3\" in docs/deployment/README.md of "
    "smart-social-contracts/realms-gos.")


def refuse_release_realm():
    """Trap the upgrade of a canister that holds no realm of this backend, before anything reads its rows: the replica
    rolls the upgrade back, and the canister keeps its wasm and its memory. ``post_upgrade`` calls it first."""
    stored = Database.get_instance().load("Realm", "1")  # the raw row: no migrate() runs on it
    if stored is None or "id" not in stored:
        chain.trap(RELEASE_REALM)


def start(installer=""):
    """Boot the realm. ``installer``, the init argument, is the GaaS installer canister: it holds every right while the
    realm is in setup, after the stand hands off its controllers, so it can finish setup, and none after the launch.
    Recorded once."""
    # Load every operation here, where it is kept: a query loading modules would redo it on every call.
    ops()
    if Realm["1"] is None:
        realm = Realm(id="1", principal_id=chain.self_id())
        realm.calendar, realm.treasury = Calendar(id="1"), Treasury(id="1")
        # a new database holds no list saved the old way, and no leg that predates its index
        realm.manifest_data = {INDEX_CONVERSION: {"done": True}, LEG_INDEX: True}
        Department(id="Administration", is_root=True, description="The realm's root department")
        # The fund the treasury's default source_fund names, which books every invoice payment: without it a new realm
        # could bill a member and not book the payment (realms-gos#740). No department owns it, so the root governs it
        # (treasury.owner_of), and a codex may still give Administration a fund of its own.
        Fund(id=realm.treasury.config["source_fund"], name="General fund")
    installer = (installer or "").strip()
    if installer and not Realm["1"].installer_canister_id:
        Realm["1"].installer_canister_id = installer
    flags = Realm["1"].test_flags or {}
    if shell_flags(flags) != flags:  # a realm that was configured before it renamed them
        Realm["1"].test_flags = shell_flags(flags)
    for name, allowed in PROFILES.items():
        if UserProfile["id", name] is None:
            UserProfile(id=name, allowed_to=allowed)
    founder = UserProfile["founder"]
    if Realm["1"].status == "setup" and list(founder.allowed_to or []) == EARLIER_FOUNDER:
        founder.allowed_to = PROFILES["founder"]  # as it was made, so the founder can decide the root's policy
    # The parsed zone is gone after an upgrade, and a query could not keep one it parsed: read it here. A zone the
    # release lacks traps the upgrade on purpose: tz names only grow, and the realm must not turn UTC without a word.
    if Realm["1"].timezone != "UTC":  # a UTC realm needs no zone file, nor the reader
        localtime.use(Realm["1"].timezone)
    journal.fix_first_day()  # on the realm's clock
    ease_threshold_never_met()
    if not Realm["1"].manifest_data.get(LEG_INDEX):
        from api import federation

        federation.index_legs()
        remember(LEG_INDEX, True)
    legislation.warm()  # the active layered codex's sandbox is gone after an upgrade, and a query could not keep one
    installs.pause_after_upgrade()
    tasks.rearm()
    resume_stage_hook()
    from api import assets, links, listing, member_realms, proposals, quarters, sync_checks, treasury
    from core import frontend_branding

    frontend_branding.after_start()
    links.resume()
    listing.resume()
    member_realms.resume()
    proposals.resume()
    proposals.relist_tags()
    assets.drop_left_cells()
    quarters.resume()
    sync_checks.resume()
    treasury.resume()


def ease_threshold_never_met():
    """A realm-wide threshold of 100 %, which an earlier release accepted, can never be met (proposals.NEVER_MET): it
    becomes 100 % less one unit, which keeps its meaning, as a single no still fails a vote, and the audit log says so.
    A proposal already open keeps the rule it opened with."""
    rules = Realm["1"].manifest_data.get("governance") or {}
    if rules.get("voting_threshold") == ONE:
        remember("governance", {**rules, "voting_threshold": ONE - 1})
        audit("governance_update", "", chain.self_id(), "upgrade", {"voting_threshold": ONE - 1},
              {"voting_threshold_before": ONE})


@op(None, read=True, public=True)
def status(c, args):
    """The realm's ``version``, ``build_variant`` (production or test), ``status``, ``name``, ``canister`` id and
    number of ``operations``, and ``installs_by_checksum``: an install that names a package's ``checksum`` runs only on
    a package of that digest (api.extensions). A release before it ignores the argument, so a tool that names one
    asks first."""
    realm = Realm["1"]
    return {"version": VERSION, "build_variant": build_variant.BUILD_VARIANT, "status": realm.status if realm else "",
            "name": realm.name if realm else "", "canister": chain.self_id(), "operations": len(ops()),
            "installs_by_checksum": True}


@op(None, read=True, public=True)
def version(c, args):
    """The ``version`` of the realm's code."""
    return {"version": VERSION}


def public_facts(realm):
    """What anyone reads of ``realm`` beyond its profile, as GGG's Realm has it: its id, its voting rules, the members
    it counts (a quarter its own, a capital also what its quarters last reported), the release it runs, its calendar and
    treasury, its rounding, and its federation and trust settings."""
    from api import quarters

    rules = proposals.settings()
    members = quarters.population() + (0 if quarters.federated() else sum(q.population for q in quarters.known()))
    decimals = realm.accounting_currency_decimals if realm.accounting_currency else None
    rounding = realm.accounting_currency_rounding if realm.accounting_currency_rounding is not None else \
        min(2, int(decimals or 0))
    return {"id": realm.id, "member_count": members, "voting_threshold": int(rules.get("voting_threshold", ONE // 2)),
            "voting_quorum": int(rules.get("voting_quorum", 0)), "casting_vote": rules.get("casting_vote"),
            "installed_version": realm.installed_version or VERSION,
            "accounting_currency_rounding": rounding if realm.accounting_currency else None,
            "calendar": realm.calendar.id if realm.calendar else "", "treasury": realm.treasury.id if realm.treasury else "",
            **view(realm, "is_quarter", "federation_realm_id", "federation_codex", "quarter_join_mode", "memberships",
                   "trusted_principals", "require_marketplace_approval", "trusted_approvers")}


@op(None, read=True, public=True)
def realm_info(c, args):
    """The realm's public profile: name, manifesto, terms, welcome message, status, branding, accounting currency and
    its decimals, whether registration is open and whether it is a capital, whether it is ``unlisted`` (off its
    registries' directory and globe), its network, time zone and languages, and its test mode and test flags, and its
    ``sync_sources``: the realms it takes legislation from, each with the status
    of its link, and its ``memberships``, the realms it is a member of. ``official_timezone`` is the zone of the realm's
    official time: its own, or on a quarter its capital's as of the last sync (``timezone`` is the quarter's own). Also
    what anyone reads of it beyond its profile (``public_facts``): its voting rules, member count, release, calendar,
    treasury and federation and trust settings."""
    from api import links, member_realms, quarters

    realm = Realm["1"]
    return {"realm": {**view(realm, "name", "manifesto", "terms", "welcome_message", "status", "logo_url",
                             "background_image_url", "primary_color", "accounting_currency",
                             "accounting_currency_decimals", "open_registration", "is_capital", "network", "timezone",
                             "languages", "journal_signing", "test_mode", "test_flags", "unlisted"),
                      "official_timezone": quarters.official_timezone(), **public_facts(realm)} if realm else {},
            "sync_sources": [links.source_view(s) for s in links.sources()],
            "memberships": [member_realms.membership_view(m) for m in links.links_of(links.Membership)]}


@op(None, read=True, public=True)
def realm_image(c, args):
    """One of the realm's branding images, ``image`` (``logo_url`` or ``background_image_url``), as ``value``. A quarter
    reads its capital's this way when one changes (api.quarters), one image a call: two images and the rest of
    ``realm_info`` may not fit in the 2 MiB a reply to another canister may be."""
    if args["image"] not in IMAGES:
        raise Fail(f"image is one of {', '.join(IMAGES)}")
    return {"image": args["image"], "value": getattr(Realm["1"], args["image"])}


@op(None, read=True, public=True)
def token_catalog(c, args):
    """The tokens a realm may adopt as its treasury token: ``symbol``, ``name``, ``description``, ``ledger``,
    ``indexer``, ``decimals`` and whether it is ``monetary`` (real money). Any other ICRC-1 ledger is added by hand.
    The realm's ``shared_tokens_json`` adds tokens and changes these by symbol: its host may add test money, with the
    ``page`` that mints it, or say whether one is ``available``. In the alpha release real money is not, unless the
    host says so."""
    from api import treasury

    tokens = {t["symbol"]: {**t, "available": not (ALPHA_RELEASE and t["monetary"])} for t in constants.TOKENS}
    for symbol, entry in treasury.shared_tokens().items():
        tokens[symbol] = {**tokens.get(symbol, {}), **entry, "symbol": symbol}
    return {"tokens": [dict(t) for t in tokens.values() if t.get("ledger")]}


def launched(args):
    """Configuration is governed once the realm has launched; during setup the founder acts directly (I-ADM-2)."""
    return None if Realm["1"].status == "setup" else root()


def draft():
    return Realm["1"].manifest_data.get("setup", {"done": []})


def remember(key, value):
    realm = Realm["1"]
    realm.manifest_data = {**realm.manifest_data, key: value}


def configurable(values):
    """The check of ``realm_configure`` and its branding and tokens variants, so that a call that cannot succeed is
    refused before a voting policy turns it into a proposal: on a quarter, a setting the capital keeps in sync; and the
    values ``valid_values`` refuses."""
    from api import quarters  # it imports this module

    quarters.refuse_synced(values)
    valid_values(values)


def valid_values(values):
    """Refuse a ``timezone`` this release has no zone file for, ``languages`` that are no BCP 47 tags, a
    ``journal_signing`` that is no mode, a branding image above ``IMAGE_MAX``, a manifesto or terms above ``TEXT_MAX``, a
    ``demo_population`` that is no whole number from 0 to ``POPULATION_MAX``, and an ``unlisted`` that is not true or
    false, or set on a quarter, which has no listing of its own."""
    if "timezone" in values and not zones.known(values["timezone"]):
        raise Fail(f"timezone must be an IANA name such as Europe/Madrid, or UTC; this release has no zone "
                   f"'{values['timezone']}'")
    if "languages" in values:
        language.require_all(values["languages"])
    if "journal_signing" in values and values["journal_signing"] not in journal.SIGNING_MODES:
        raise Fail(f"journal_signing is one of {', '.join(journal.SIGNING_MODES)}")
    for name in IMAGES:
        if len(values.get(name) or "") > IMAGE_MAX:
            raise Fail(f"{name} is above {IMAGE_MAX:,} characters (an image of about 700 KiB): the realm sends its "
                       f"images with every page it shows")
    for name in TEXTS:
        if len(values.get(name) or "") > TEXT_MAX:
            raise Fail(f"{name} is above {TEXT_MAX:,} characters")
    population = values.get("demo_population", 0)
    if isinstance(population, bool) or not isinstance(population, int) or not 0 <= population <= POPULATION_MAX:
        raise Fail(f"demo_population is a whole number from 0 to {POPULATION_MAX:,}, not {population!r}")
    if "identity_verifiers" in values:
        from core import verifiers

        verifiers.validate(values["identity_verifiers"])
    if "accounting_currency_rounding" in values:
        from api import treasury

        decimals = values.get("accounting_currency_decimals", Realm["1"].accounting_currency_decimals)
        treasury.valid_rounding(values["accounting_currency_rounding"], decimals, "accounting_currency_rounding")
    if "unlisted" in values:
        from api import quarters  # it imports this module

        if not isinstance(values["unlisted"], bool):
            raise Fail(f"unlisted is true or false, not {values['unlisted']!r}")
        if quarters.federated():
            raise Forbidden(f"a quarter is listed through its capital {quarters.capital()}: the realm is unlisted there")


def shell_flags(flags):
    """``flags`` with each switch named as the shell reads it, ``test_mode_<name>``: a switch given without the prefix is
    renamed. Any other key stays as it is."""
    return {f"test_mode_{k}" if k in TEST_FLAG_NAMES else k: v for k, v in flags.items()}


def configure(fields, values):
    """Set ``values``, any of ``fields``. On a capital, a change of a synced setting is pushed to its quarters; a
    quarter refuses one (api.quarters.SYNCED)."""
    from api import quarters  # it imports this module

    realm, color = Realm["1"], values.get("primary_color")
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise Fail(f"cannot configure {', '.join(unknown)} here")
    quarters.refuse_synced(values)
    valid_values(values)
    if "test_flags" in values:
        values = {**values, "test_flags": shell_flags(values["test_flags"])}
    if color and not (len(color) == 7 and color[0] == "#" and all(ch in HEX for ch in color[1:].lower())):
        raise Fail(f"primary_color must look like #1E6B52, not {color}")
    if (values.get("test_mode") or any((values.get("test_flags") or {}).values())) \
            and not build_variant.test_flags_allowed(realm.network, realm.can_test_mode):
        raise Fail("test flags need a test build, on a non-production network or with can_test_mode set at install")
    if values.get("demo_population") and not build_variant.test_flags_allowed(realm.network, realm.can_test_mode):
        raise Fail("demo_population needs a test build, on a local, test or demo network or with can_test_mode set at "
                   "install")
    for k, v in values.items():
        if k in CASALS:
            remember("casals", {**realm.manifest_data.get("casals", {}), k: v})
        else:
            setattr(realm, k, v)
    if "timezone" in values:
        localtime.use(realm.timezone)  # from now on; nothing stored is rewritten
        journal.fix_first_day()  # a zone west of the old one can put today before the journal's first day
    quarters.forget_digests(values)
    if set(values) & set(quarters.SYNCED):
        quarters.push_settings()
    if "unlisted" in values:
        from api import listing  # it imports this module

        listing.publish_soon()  # the registries take it now, not at the next daily look
    return {"configured": sorted(values)}


def install(values):
    """The installer's facts, set once: network, can_test_mode and the founder."""
    realm, unknown = Realm["1"], sorted(set(values) - set(INSTALL))
    if unknown:
        raise Fail(f"cannot set {', '.join(unknown)} at install")
    realm.network, realm.can_test_mode = values.get("network", realm.network), bool(values.get("can_test_mode"))
    founder = values.get("founder")
    if founder:
        user = User["id", founder] or User(id=founder)
        held = [*user.profiles, UserProfile["member"], UserProfile["founder"]]
        user.profiles = list({p.id: p for p in held}.values())
        Member["id", founder] or Member(id=founder, joined_at=chain.now())
    return founder or ""


def undecided_root(department):
    """Why a realm whose root ``department``'s policy nobody has decided does not launch, and how to decide it."""
    return (f"nobody has decided how {department.id}, the root department, decides: under 1 of 1 one officer who holds "
            f"a permission acts alone for the whole realm, its money included; with more than 1, each such act is a "
            f"realm-wide vote. Decide it with department_set_policy on {department.id}, an explicit 1 of 1 included, "
            f"or install a codex that declares it")


# What lets somebody fill the root department or change how it decides: every permission, appointing to it, or setting
# its policy. A holder of anything less acts for it only in that, and cannot hand the rest on.
ROOT_KEYS = frozenset({"all", "org.appoint", "org.set_policy"})


def root_officer(department):
    """Somebody other than a controller of the canister who, once the realm has launched, could fill the root
    ``department`` or change how it decides, or "": a holder of one of its seats whose seat gives every permission,
    org.appoint or org.set_policy (``auth.seat_permissions``), or a user who holds one of them through the admin
    profile, the profile of one of the root's positions or a direct grant; the founder's profile, which the launch ends,
    does not count. Those are the profiles looked in, not every profile (a read of a whole collection): a profile a codex
    made elsewhere is not, and such a realm launches with ``empty_root`` or once its host gives somebody the admin
    profile. A holder who is suspended or banned acts in nothing (``auth.acts_in_office``), as in ``acting_holders``."""
    from ggg import Permission

    def able(principal):
        return not chain.is_controller(principal) and auth.acts_in_office(principal)

    for pos in sorted(department.positions, key=lambda pos: pos.id):
        for a in pos.appointments:
            if a.status == "active" and able(a.user) and ROOT_KEYS & auth.seat_permissions(a):
                return a.user
    profiles = [UserProfile["admin"]] + [pos.profile for pos in department.positions]
    for profile in profiles:
        if profile is not None and profile.id != "founder" and ROOT_KEYS & set(profile.allowed_to or []):
            for user in profile.users:
                if able(user.id):
                    return user.id
    for name in sorted(ROOT_KEYS):
        permission = Permission["id", name]
        for user in (permission.users if permission else []):
            if able(user.id):
                return user.id
    return ""


def empty_root(department):
    """Why a realm whose root ``department`` decides by one officer, and no single officer could fill or re-decide, does
    not launch, and the ways out."""
    return (f"after the launch no single officer could fill {department.id}, the root department, or change how it "
            f"decides: it decides by one officer, and nobody but a controller of the canister holds a seat in it, or "
            f"every permission, org.appoint or org.set_policy, that would let them. Seat an officer who holds one of "
            f"them, give somebody such a profile (role_assign, which takes a holder of every permission it gives: the "
            f"realm's host can make the founder its administrator), or let the members vote (department_set_policy on "
            f"{department.id} with threshold_of cast); or launch with empty_root true: then only a vote of all members "
            f"could fill the root or change how it decides")


def root_policy():
    """The root department's policy, and whether somebody has decided it, for the setup wizard, with the policy in
    words as a notice reads it (``shown``: ``orgs.shown_policy``), and ``realm_rule``: the realm's own rule, its
    threshold and its words (``proposals.rule_words``), which decides the root's calls once its policy puts them to a
    vote (``proposals.default_rule``), whatever m of n or quorum the policy names."""
    from api import orgs  # it imports this module through api.members

    department = root()
    by = orgs.policy_chosen_by(department)
    rule = proposals.realm_rule()  # what decides the root's votes: proposals.default_rule
    alone = by_one(department.policy)
    return {"department": department.id, "policy": department.policy, "decided": bool(by), "chosen_by": by,
            "shown": orgs.shown_policy({"m": 1, "n": 1, **(department.policy or {})}),
            "realm_rule": {"threshold": rule["threshold"], "words": proposals.rule_words(rule)},
            "by_one": alone, "officer": root_officer(department)}


def notes():
    """What realm_monitor notes of a launched realm whose root policy nobody decided: it launched before the launch
    asked, and runs as it did."""
    if Realm["1"].status == "setup" or root_policy()["decided"]:
        return []
    return [f"nobody has decided how {root().id} decides: one officer who holds a permission acts alone for the "
            f"whole realm, its money included; department_set_policy on {root().id} decides it"]


@op("realm.configure")
def setup_state(c, args):
    """Setup progress: the realm's ``status``, its ``founder``, the steps ``done`` and ``todo``, its settings, and
    ``root_policy``: the root department's policy, whether somebody has decided it, which the launch needs, and who
    (``chosen_by``: ``codex``, ``governance`` or "")."""
    realm, d = Realm["1"], draft()
    fields = [f for group in FIELDS.values() for f in group if f not in CASALS]
    return {"status": realm.status, "founder": d.get("founder", ""), "done": d["done"],
            "todo": [s for s in ("install", *FIELDS) if s not in d["done"]],
            "realm": view(realm, "network", "can_test_mode", *fields), "root_policy": root_policy()}


# The permission each setup step needs: the one of the operation that sets the same fields after the launch. The
# install's facts are set once, by the installer that made the realm (apply_step).
STEP_PERMISSIONS = {"install": "realm.configure", "realm": "realm.configure", "branding": "realm.configure.branding",
                    "tokens": "realm.configure.tokens", "infrastructure": "realm.configure.infrastructure",
                    "trust_policy": "realm.configure.trust_policy"}


def step_permission(args):
    return STEP_PERMISSIONS.get(args.get("step"), "realm.configure")


@op("realm.configure", perm_for=step_permission)
def setup_step(c, args):
    """One setup step: ``step`` (install, realm, branding, tokens, infrastructure, trust_policy) and its values.
    The values are the fields of the matching realm_configure operation, and the step needs that operation's permission
    (STEP_PERMISSIONS); install takes network, can_test_mode and founder, once. Returns the setup progress, as setup_state. A tokens step that leaves the realm with a currency
    and a ledger registers the currency as a token (``register_currency``). Only the realm's host names its installer
    (HOST_FIELDS)."""
    from core import frontend_branding

    if Realm["1"].status != "setup":  # before any call to the ledger the step names
        raise Conflict("the realm has launched: configuration is governed now")
    values = {k: v for k, v in args.items() if k != "step"}
    host_only = sorted(set(values) & set(HOST_FIELDS))
    if host_only and not is_host(c.by):
        raise Forbidden(f"only the realm's host sets {', '.join(host_only)}")
    fee = (yield from ledger_fee(values)) if args["step"] == "tokens" else None
    apply_step(args["step"], values)
    register_currency(fee)
    refused = (yield from frontend_branding.publish(values)) if args["step"] == "branding" else []
    return {**setup_state(c, {}), **({"notes": refused} if refused else {})}


# The fields that name the realm's currency and the ledger it is paid through.
CURRENCY = ("accounting_currency", "accounting_currency_decimals", "accounting_currency_rounding", "token_canister_id")


def ledger_fee(values):
    """The fee of the ledger the realm's currency is paid through, when ``values`` change the currency or its ledger
    and the realm has a ledger then; else None. The ledger's ``icrc1_decimals`` is read beside it, and decimals other
    than the ledger's are refused: an amount counts the ledger's base units, so the realm's currency counts in the same
    decimals as its ledger. Asked before anything changes, because a call to another canister keeps what was written
    before it even when the operation then fails. A generator."""
    ledger = values.get("token_canister_id", Realm["1"].token_canister_id)
    if not (set(values) & set(CURRENCY) and ledger):
        return None
    fee = yield from ledger_number(ledger, "icrc1_fee")
    decimals = yield from ledger_number(ledger, "icrc1_decimals")
    wanted = values.get("accounting_currency_decimals", Realm["1"].accounting_currency_decimals)
    if wanted != decimals:
        raise Fail(f"the ledger {ledger} counts its token in {decimals} decimals, not {wanted}: set "
                   f"accounting_currency_decimals to {decimals}")
    return fee


def ledger_number(ledger, method):
    """The natural number ``method`` of ``ledger`` answers. Any failure, or a reply without a number, refuses the
    ledger as the realm's currency. A generator."""
    from api import treasury

    try:
        number = treasury.nat((yield from chain.call(ledger, method)))
    except Exception as e:  # noqa: BLE001  any failure of the ledger's answer is the same refusal
        raise Fail(f"the ledger {ledger} did not answer {method}, so it cannot be the realm's currency: {e}")
    if number is None:
        raise Fail(f"the ledger {ledger} did not answer {method}, so it cannot be the realm's currency")
    return number


def register_currency(fee):
    """Register the realm's currency in its token registry, with its ledger, its decimals (the ledger's, as
    ``ledger_fee`` checked) and the ledger's ``fee`` (from ``ledger_fee``; None leaves the registry as it is). The
    realm bills and pays only in registered tokens (``invoice_create`` refuses any other), and the setup wizard names
    the currency nowhere else: without this, a codex that bills a member who joins, such as Syntropia's deposit, fails
    until the token is registered by vote."""
    realm = Realm["1"]
    if fee is None or not (realm.accounting_currency and realm.token_canister_id):
        return
    from api import treasury
    from ggg import Token

    token = treasury.registered(Token, realm.accounting_currency)
    token.ledger, token.decimals, token.fee = realm.token_canister_id, realm.accounting_currency_decimals, fee
    token.rounding = realm.accounting_currency_rounding


def apply_step(step, values, **noted):
    """Run one setup step and record it as done, with anything ``noted`` alongside."""
    d = draft()
    if Realm["1"].status != "setup":
        raise Conflict("the realm has launched: configuration is governed now")
    if step == "install" and "install" in d["done"]:
        raise Conflict("the install facts are set once, by the installer")
    if step != "install" and step not in FIELDS:
        raise Fail(f"unknown setup step '{step}'")
    if step == "install":
        d["founder"] = install(values)
    else:
        configure(FIELDS[step], values)
    d.update(noted)
    d["done"] = sorted(set(d["done"]) | {step})
    remember("setup", d)


def is_host(principal):
    """Whether ``principal`` is the realm's host: a controller, or the installer it was created with."""
    return chain.is_controller(principal) or principal == Realm["1"].installer_canister_id


def hosted(c):
    """Only the realm's host (``is_host``); ``all`` is not enough. Whether the call belongs to the setup is the
    operation's to say (host_install, host_infrastructure): host_registry is the host's at any time."""
    if not is_host(c.by):
        raise Forbidden("only the realm's host does this")


# GGG's names for the canisters Realms GOS keeps as infrastructure fields.
HOSTED = {"frontend": "frontend_canister_id", "file_registry": "file_registry_canister_id",
          "realms_gos:marketplace": "marketplace_canister_id", "realms_gos:installer": "installer_canister_id",
          "realms_gos:baton": "baton_canister_id", "realms_gos:conductor": "conductor_canister_id"}


@op("realm.host")
def host_install(c, args):
    """The host's install, once and before anything else: the ``founder``, the ``network``, the ``registry`` that
    lists the realm (kept for realm_register, and the realm keeps its listing there up to date, api.listing) and
    whether ``test_mode`` may be turned on. Returns the setup progress, as setup_state."""
    from api import listing

    hosted(c)
    values = {"founder": args["founder"], "network": args["network"], "can_test_mode": bool(args.get("test_mode"))}
    apply_step("install", values, **({"registry": args["registry"]} if args.get("registry") else {}))
    if args.get("registry"):
        listing.join(args["registry"])  # the registry that lists the realm also takes its figures, once it has launched
    return setup_state(c, {})


@op("realm.host")
def host_registry(c, args):
    """The host's word, at any time, of the ``registry`` (a canister id) that lists the realm: from now on the realm keeps its
    listing there up to date, and publishes it at once if it has launched (api.listing). For a realm that was made before it
    did; the installer says it of a new one. Returns ``registry``."""
    from api import listing

    hosted(c)
    listing.join(args["registry"])
    return {"registry": args["registry"]}


@op("realm.host")
def host_infrastructure(c, args):
    """The canisters the realm works with, from its host during setup: ``frontend``, ``file_registry`` and
    ``extra`` pairs named ``realms_gos:<role>`` (marketplace, installer, baton). Returns the setup progress."""
    hosted(c)
    named = {"frontend": args.get("frontend"), "file_registry": args.get("file_registry"), **dict(args.get("extra") or [])}
    unknown = sorted(set(named) - set(HOSTED))
    if unknown:
        raise Fail(f"this realm keeps no {', '.join(unknown)}")
    apply_step("infrastructure", {HOSTED[k]: v for k, v in named.items() if v})
    return setup_state(c, {})


@op("realm.configure", returns="realm")
def setup_launch(c, args):
    """Open the realm (status ``alpha``; a quarter takes its capital's stage). The founder's setup rights end;
    configuration is governed from now on. Returns ``realm`` and its ``status``.
    A root department that decides by one officer needs somebody who could fill it or change how it decides: a realm
    where nobody but a controller of the canister could (``root_officer``) launches only with ``empty_root`` true, which
    the audit log keeps with the call and the reply repeats. Only a vote of all members can then fill the root or change
    how it decides."""
    realm, d = Realm["1"], draft()
    if realm.status != "setup":
        raise Conflict("the realm has already launched")
    if not realm.name:
        raise Conflict("name the realm first")
    stage = launch_stage()
    if not proposals.quorum_decided():
        raise Conflict(proposals.UNDECIDED_QUORUM)
    policy = root_policy()
    if not policy["decided"]:
        raise Conflict(undecided_root(root()))
    empty = args.get("empty_root", False)
    if not isinstance(empty, bool):
        raise Fail("empty_root is true or false")
    nobody = policy["by_one"] and not policy["officer"]
    if nobody and not empty:
        raise Conflict(empty_root(root()))
    for holder in founder_holders():  # the recorded founder, and whoever else was given the profile in setup
        holder.profiles = [p for p in holder.profiles if p.id != "founder"]
    remember("setup", {**d, "launched_at": chain.now(), **({"empty_root": True} if nobody else {})})
    yield from enter(stage)
    return {"realm": realm.id, "status": stage, **({"empty_root": True} if nobody else {})}


def founder_holders():
    """Who holds the founder profile, which the launch takes from each: its permissions are held only in setup."""
    from ic_python_db.errors import TooLargeError

    profile = UserProfile["id", "founder"]
    try:
        return list(profile.users) if profile is not None else []
    except TooLargeError:
        raise Conflict("more members hold the founder profile than the launch can take it from in one call: revoke it "
                       "from some first (role_revoke)")


def enter(stage, hook_now=True):
    """Put the realm in ``stage``, tell its quarters and the registries that list it, and run the codex's
    ``on_stage_change``: here, or with ``hook_now`` false in a message of its own, for a stage the codex set from one of
    its hooks, so that no hook runs inside another. A generator."""
    from api import listing, quarters  # they import this module

    Realm["1"].status = stage
    note_stage(stage)
    quarters.push_settings()
    listing.publish_soon()
    if hook_now:
        yield from codex.hook("on_stage_change", {"stage": stage})
    else:
        # Due until it runs, in order: an upgrade before then clears the timer, and start() sets it again
        remember(STAGE_HOOKS_DUE, [*stages_due(), stage])
        chain.set_timer(0, stage_changed)


STAGE_HOOKS_DUE = "stage_hooks_due"  # the stages, in order, whose on_stage_change has yet to run in a message of its own


def stages_due():
    return list(Realm["1"].manifest_data.get(STAGE_HOOKS_DUE) or [])


def stage_changed():
    """The codex's ``on_stage_change`` for the first stage still due, which the realm entered in an earlier message:
    each one once, in the order the realm entered them, a timer each. It is taken off before it runs, so that a stage
    the hook sets is due after it. A generator."""
    due = stages_due()
    if not due:
        return
    remember(STAGE_HOOKS_DUE, due[1:])
    yield from codex.hook("on_stage_change", {"stage": due[0]})


def resume_stage_hook():
    """After an upgrade, which clears timers: a timer for each ``on_stage_change`` still due (``enter``)."""
    for _ in stages_due():
        chain.set_timer(0, stage_changed)


def note_stage(stage):
    """Keep the day, in the realm's time zone, on which it first entered ``stage``: a codex reads them (codex.hook)."""
    stages = Realm["1"].manifest_data.get("stages", {})
    if stage not in stages:
        remember("stages", {**stages, stage: localtime.today()})


NEXT_STAGE = {"alpha": "beta", "beta": "production"}  # GGG's lifecycle; nothing enters deprecation or terminated yet


def next_stage(args):
    """Refuse a stage that does not follow the realm's, before anyone votes on it, and again when the vote runs it."""
    from api import quarters

    quarters.refuse_synced({"status": args["stage"]})
    now = Realm["1"].status
    if args["stage"] != NEXT_STAGE.get(now):
        raise Conflict(f"a realm in {now} cannot enter {args['stage']}"
                       + (f": {NEXT_STAGE[now]} comes next" if now in NEXT_STAGE else ""))


@op("realm.set_stage", governed=in_charge("realm.set_stage"), check=next_stage)
def realm_stage_set(c, args):
    """Move the realm to the next ``stage`` of its lifecycle: ``beta`` from alpha, ``production`` from beta. It never goes
    back. ``department`` decides, if the realm gave it ``realm.set_stage``; without one, the whole realm votes. The
    quarters follow their capital. The codex may set it from a hook, as one of its own operations (CODEX_OWN), when its
    manifest names it: its ``on_stage_change`` then runs in a message of its own. Returns the ``status``."""
    next_stage(args)
    yield from enter(args["stage"], hook_now=c.origin != "codex")
    return {"status": args["stage"]}


def launch_stage():
    """The stage a launch takes: ``alpha``, or on a quarter its capital's, which the quarter learns when it syncs. A
    quarter that has not synced yet, or whose capital is still in setup, cannot launch."""
    from api import quarters  # it imports this module

    if not quarters.federated():
        return "alpha"
    stage = (Realm["1"].sync_state or {}).get("stage")
    if stage is None:
        raise Conflict("this quarter does not know its capital's stage yet: run quarter_sync first")
    if stage == "setup":
        raise Conflict(f"the capital {quarters.capital()} is still in setup: a quarter launches after it")
    return stage


@op("realm.configure", governed=launched, check=configurable)
def realm_configure(c, args):
    """Set any of ``name``, ``manifesto`` and ``terms`` (at most 20,000 characters each), ``welcome_message``,
    ``open_registration``, ``ai_assistant_enabled``, ``quarter_join_mode``, ``auto_scale_enabled``, ``timezone``,
    ``languages`` (BCP 47 tags, the first the default), ``journal_signing`` (``on_request``, the default, or ``daily``:
    whether the official journal's days are signed when someone asks or each as it closes, which costs the realm a
    threshold signature a day; a change to ``daily`` also signs, once, every day made after the last signed one, a
    signature for each 31 days), ``test_mode``, ``test_flags`` and ``demo_population`` (the head count a demo realm shows
    for a city whose people are no rows, api.listing; 0 is none) and ``unlisted`` (true keeps the realm off the
    directory and the globe of the registries that list it, api.listing; it stays reachable by its address; a quarter
    refuses it, as its capital is the listing). Returns ``configured``. The
    ``timezone`` is an IANA name such as ``Europe/Madrid`` that this release bundles, or ``UTC``,
    which a realm has until it sets one; the new zone applies from the moment it is set, and nothing stored changes.
    Test mode, test flags and ``demo_population`` need a test build, on a non-production network or with
    ``can_test_mode`` set at install; a production build refuses them. On a quarter, the settings its capital keeps in sync (api.quarters.SYNCED: the
    name, the manifesto, the terms and the languages here) are refused with Forbidden."""
    return configure(FIELDS["realm"], args)


@op("realm.configure.branding", governed=launched, check=configurable)
def realm_configure_branding(c, args):
    """Set any of ``logo_url``, ``background_image_url`` and ``primary_color`` (like ``#1E6B52``). An image is a URL or
    a data URL of at most 960,000 characters, about 700 KiB. A quarter refuses them: its capital keeps them in sync.
    The realm's frontend gets the images too, where its tab icon, its loading screen and a portal's realm card read them
    (core.frontend_branding): a PNG, JPEG, WebP or GIF only; the reply's ``notes`` name an image it did not publish."""
    from core import frontend_branding

    reply = configure(FIELDS["branding"], args)
    refused = yield from frontend_branding.publish(args)
    return {**reply, **({"notes": refused} if refused else {})}


@op("realm.configure.tokens", governed=launched, check=configurable)
def realm_configure_tokens(c, args):
    """Set any of ``accounting_currency``, ``accounting_currency_decimals``, ``accounting_currency_rounding`` (the
    decimals legislation counts it in, at most its decimals; unset, 2), ``token_canister_id``, ``nft_canister_id`` and
    ``shared_tokens_json``. A quarter refuses the accounting currency, its decimals and ``shared_tokens_json``: its
    capital keeps them in sync. A currency with a ledger is registered as a token, as in the setup's tokens step."""
    fee = yield from ledger_fee(args)
    reply = configure(FIELDS["tokens"], args)
    register_currency(fee)
    return reply


@op("realm.configure.infrastructure", governed=launched)
def realm_configure_infrastructure(c, args):
    """Set the canisters the realm uses, any of ``frontend_canister_id``, ``file_registry_canister_id``,
    ``marketplace_canister_id``, ``baton_canister_id`` (the Casals baton), ``conductor_canister_id`` and
    ``casals_stand`` (the Casals conductor and the stand it built the realm on). The installer is the host's to name,
    in its setup step (HOST_FIELDS)."""
    return configure([f for f in FIELDS["infrastructure"] if f not in HOST_FIELDS], args)


@op("realm.configure.infrastructure")
def frontend_pin(c, args):
    """Pin the folders the realm writes on its own frontend, ``/ext/`` (extension bundles) and ``/custom/`` (its
    branding images), so that a deploy of its website keeps them: the frontend asset canister keeps what is under a
    pinned prefix, and a deploy replaces every other file the new bundle does not hold. The installer calls it once the
    realm holds Commit there; a realm made before it calls it once. Changes no setting, so no vote. Returns ``pinned``,
    the prefixes the frontend lists, and ``frontend``."""
    from core import frontend

    canister = Realm["1"].frontend_canister_id
    if not canister:
        raise Conflict("the realm has no frontend canister of its own")
    try:
        pinned = yield from frontend.pin(canister)
    except Exception as e:  # noqa: BLE001  no Commit there, or a frontend without pinning
        raise Fail(f"the frontend {canister} did not pin {', '.join(frontend.PINNED)}: {str(e)[:300]}")
    missing = [p for p in frontend.PINNED if p not in pinned]
    if missing:
        raise Fail(f"the frontend {canister} does not list {', '.join(missing)} as pinned after pinning: {pinned}")
    return {"frontend": canister, "pinned": pinned}


@op("realm.configure.trust_policy", governed=launched)
def realm_configure_trust_policy(c, args):
    """Which code the realm accepts: ``require_marketplace_approval``, ``trusted_approvers``, ``trusted_principals``;
    and whose answer verifies an identity without a review: ``identity_verifiers`` (core.verifiers)."""
    return configure(FIELDS["trust_policy"], args)


def text(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


@op("realm.register", governed=launched, returns="registry")
def realm_register(c, args):
    """List the realm in a realm registry: ``registry`` (canister id), optional ``url`` and ``backend_url``. The realm then
    keeps its listing there up to date (api.listing)."""
    from api import listing

    realm = Realm["1"]
    ids = "|".join((realm.frontend_canister_id, realm.token_canister_id, realm.nft_canister_id))
    fields = (realm.name, args.get("url", ""), "", args.get("backend_url", ""), ids)
    reply = yield from chain.call(args["registry"], "register_realm", "(" + ", ".join(map(text, fields)) + ")")
    if not candid.result(reply)[0]:  # only an Ok, read by its name or its number, registers; anything else refuses
        raise Fail(f"the registry refused: {reply[:300]}")
    Registry["id", args["registry"]] or Registry(id=args["registry"], principal_id=args["registry"], description=realm.name)
    listing.publish_soon()
    return {"registry": args["registry"]}


@op("realm.upgrade", governed=launched)
def realm_upgrade(c, args):
    """Accept release ``version`` with wasm ``module_hash`` (hex, optionally prefixed ``sha256:``) for Casals to
    install, if the trust policy accepts that exact module (I-ADM-3): its hash is pinned, or it is the release's
    backend wasm in the file registry (``wasm/realm-backend/<version>/realm_backend.wasm.gz``) and a trusted approver
    approved that namespace."""
    digest = args["module_hash"].removeprefix("sha256:")
    approver = yield from trust(digest, f"wasm/realm-backend/{args['version']}", RELEASE_WASM)
    release = {"version": args["version"], "module_hash": args["module_hash"], "approved_by": approver,
               "accepted_at": chain.now()}
    remember("upgrade", release)
    return release


DECISIONS = {"approve": "submit_approval", "reject": "reject_action"}


def deciding(user, args, grant):
    """What deciding a Casals action does. The realm holds the action's id and no more of it: the upgrade it carries is
    in the baton, so the member is told to read it there."""
    if args["decision"] not in DECISIONS:
        raise Fail("decision is approve or reject")
    action = quoted(args["action_id"])
    if args["decision"] == "reject":
        return [{"label": "What changes", "value": f"Rejects Casals action {action}, which then does not run"}]
    return [{"label": "What changes",
             "value": f"Approves Casals action {action}. Once it has the approvals it needs, the upgrade it carries "
                      "takes effect at once. The realm cannot show you the upgrade here: read it in Casals before you approve"}]


@op("orchestration.approve", summary=deciding, title="Decide a Casals action")
def orchestration_decide(c, args):
    """Approve or reject (``decision``) the Casals baton action ``action_id`` for this realm."""
    method = DECISIONS.get(args["decision"])
    baton = Realm["1"].manifest_data.get("casals", {}).get("baton_canister_id")
    if method is None:
        raise Fail("decision is approve or reject")
    if not baton:
        raise Unavailable("no Casals baton is configured")
    reply = json.loads((yield from chain.call_text(baton, method, str(args["action_id"]))))
    if reply.get("ok") is False:
        raise Fail(f"the baton refused: {reply.get('error')}")
    return {"action_id": str(args["action_id"]), "decision": args["decision"], "reply": reply}


@op("realm.monitor", read=True)
def realm_monitor(c, args):
    """Health figures: status, running and installed versions, cycles, stable ``memory`` in bytes, counts of
    operations, events and rows per entity, the last accepted ``upgrade``, the ``problems`` of its settings, in
    words: what they keep the realm from doing, such as booking a payment, and ``notes`` on how it is set up that are
    its own choice, such as votes with no quorum."""
    from api import treasury

    realm = Realm["1"]
    return {"status": realm.status, "version": VERSION, "installed_version": realm.installed_version or VERSION,
            "cycles": chain.cycles(), "memory": chain.memory(), "operations": len(ops()), "events": Event.max_id(),
            "rows": {n: getattr(ggg, n).count() for n in COUNTED}, "upgrade": realm.manifest_data.get("upgrade", {}),
            "problems": treasury.problems(), "notes": proposals.notes() + notes()}


# Entities whose rows hold personal data in clear: exporting them takes their readers' permission too (I-PRV-1).
READERS = {"Attribute": "attribute.review"}


# The entities whose rows name an invite: by its id, the digest of its code, which no reply gives.
INVITE_NAMED = ("Invite", "CensusRecord", "EmailOut")


def invite_by_handle(entity, row, shown):
    """``shown``, an exported row of ``entity``, with the invite it is or names given by its handle: a code a person
    chose could be tried against its digest."""
    from core import invites

    if entity == "Invite":
        return {**shown, "id": invites.handle(row)}
    named = ggg.Invite["id", shown["invite"]] if shown.get("invite") else None
    return {**shown, "invite": invites.handle(named) if named is not None else ""}


@op("db.export", read=True, returns="rows")
def realm_export(c, args):
    """One page of an entity's rows (``entity``, ``from``, ``count``); ``next`` continues it. An entity whose rows are
    large returns fewer rows than ``count`` asks for: follow ``next``, never compute ``from``. Exporting ``Attribute``
    takes attribute.review as well, since its rows hold personal data in clear. ``RealmSecret`` and ``MemberEmail``
    are never exported: one holds the realm's own keys, the other the hashes of codes that prove an address. A pending
    action, a proposal, an event, a federal vote or a federation message is exported without the secrets of the call
    it carries (federation.shown for a vote, as anyone reads it), an event also without its own operation's
    (notifications.shown_event, as ``events`` shows it), a task's step with its
    arguments as the task list shows them, a request without its body and reply to whoever does not read it whole
    (requests.exported), a sealed bid without its encrypted reference until its tender closes, as tender_get
    shows it, a membership without the reason its status was set for to whoever does not hold user.view, and an
    invite by its handle in place of its id, the digest of its code (core.invites.handle), as are the invites a census
    record's letter and a join mail name."""
    cls = getattr(ggg, args["entity"], None)
    if not (isinstance(cls, type) and issubclass(cls, Entity)) or cls in (ggg.RealmSecret, ggg.MemberEmail):
        raise Fail(f"unknown entity '{args['entity']}'")
    reader = READERS.get(args["entity"])
    if reader and not {"all", reader} & auth.permissions(c.user):
        raise Forbidden(f"exporting {args['entity']} needs {reader}")
    rows, nxt = page(cls, args, most=getattr(cls, "export_most", PAGE_MAX))
    out = [view(r) for r in rows]
    if args["entity"] == "PendingAction":  # whoever exports, the secrets of the calls the actions hold stay out
        out = [without_secrets(r["method"], r) for r in out]
    if args["entity"] == "Proposal":  # and those of the calls proposals and events carry, as anyone reads them
        out = [legislation.proposal_shown(r) for r in out]
    if args["entity"] == "Event":
        from api import notifications

        out = [notifications.shown_event(e) for e in rows]
    if args["entity"] == "FederalVote":
        from api import federation

        out = [federation.shown(v) for v in rows]
    if args["entity"] == "FederationMessage":
        from api import federation

        out = [federation.message_shown(r) for r in out]
    if args["entity"] == "TaskStep":
        from api import tasks

        out = [{**shown, "action": json.dumps({k: v for k, v in tasks.shown(step).items() if k not in ("wait", "status")})}
               if getattr(step, "action", None) else shown for step, shown in zip(rows, out)]
    if args["entity"] == "Request":
        from api import requests

        out = [requests.exported(c, r, shown) for r, shown in zip(rows, out)]
    if args["entity"] == "Bid":
        out = [{**shown, "payload_ref": ""} if bid.sealed and bid.tender and chain.now() < bid.tender.closes_at
               else shown for bid, shown in zip(rows, out)]
    if args["entity"] in INVITE_NAMED:
        out = [invite_by_handle(args["entity"], row, shown) for row, shown in zip(rows, out)]
    if args["entity"] == "Member" and not {"all", "user.view"} & auth.permissions(c.user):
        out = [{**shown, "status_reason": ""} for shown in out]  # personal data member_standing gives to user.view
    return {"entity": args["entity"], "rows": out, "next": nxt}


@op("db.convert")
def db_convert_indexes(c, args):
    """After an upgrade from a release before ic-python-db 0.13: convert the index lists saved as one array each, at
    most ``ids`` (default 10,000, at most 140,000) of their ids per call. Call it until ``done``. A realm created by
    this release, or one that is done, answers at once and reads no index entry. Returns the ``lists`` and ``ids``
    converted, whether it is ``done`` and the lists ``refused`` so far: one longer than a call can convert is left as
    it was."""
    progress = Realm["1"].manifest_data.get(INDEX_CONVERSION) or {}
    refused = progress.get("refused", [])
    if progress.get("done"):
        return {"lists": 0, "ids": 0, "done": True, "refused": refused}
    out = convert_legacy_indexes(progress.get("after", ""), max(1, int(args.get("ids") or CONVERT_IDS)))
    refused = refused + out["refused"]
    done = out["next"] is None
    progress = {"done": True} if done else {"after": out["next"]}
    remember(INDEX_CONVERSION, {**progress, "refused": refused})
    return {"lists": out["lists"], "ids": out["ids"], "done": done, "refused": refused}


@op("shell.execute", private=("output",))
def shell(c, args):
    """Run Python in the sandbox as you, with your permissions: called by your delegate, as the delegate for you, so
    under the grant. In the alpha release only a person who controls the canister can call it. ``code`` is one or more
    lines, where ``ggg.<operation>(name=value)`` calls an operation; the reply's ``output`` is what they print, and the
    plain values they leave are there for your next call. ``expr`` is one expression instead, where ``ops.<name>(args)``
    calls an operation, and the reply's ``result`` its value.
    Example: ``{"code": "for p in ggg.proposal_list(status='voting')['proposals']: print(p['title'])"}``."""
    if ALPHA_RELEASE and (chain.is_canister(c.by) or not chain.is_controller(c.by)):
        raise Forbidden("only a person who controls this realm's canister can use the shell in the alpha release")

    def as_caller(_, kw):
        try:
            return call(kw["name"], kw["args"], user=c.user, origin="shell", by=c.by, root=c.root)
        except WouldWait:
            chain.trap(f"{kw['name']} waits for another canister, which expr cannot do: use code")

    if "code" in args:
        if c.origin != "user":
            raise Fail("a console runs code for the person who sends it: a task, a proposal or other code uses expr")
        return (yield from console(c, args["code"]))
    return {"result": sandbox.execute(SHELL % args["expr"], "main", {}, as_caller, ("op",))}


def console(c, code):
    """Run ``code`` in ``c``'s console. A sandbox cannot stop halfway, so when an operation has to wait for another
    canister the run is dropped, the operation is finished here, and the code runs again from the top, given the replies
    it already had: no operation runs twice. The realm calls itself before that second run, which commits what the
    operation did: a trap in the rest of the code cannot undo a payment's record. After ``WAITS_MAX`` waits every further
    operation of the line is refused."""
    who, made = f"{c.user} {c.by}", []
    kept = consoles.get(who, "{}")
    for left in range(WAITS_MAX, -1, -1):
        stays, waiting = ran(made), []
        past = iter(list(made))

        def as_caller(_, kw):
            if waiting:
                raise WouldWait("the console waits for another canister")
            asked, before = json.dumps(kw), next(past, None)
            if before:
                if before[0] != asked:
                    chain.trap(f"the code did not repeat the calls it made before it waited for another canister{stays}")
                return before[1]
            if not left:
                return {"ok": False, "kind": Unavailable.kind,
                        "error": f"this code has waited for other canisters {WAITS_MAX} times: send the rest on its own"}
            gen = dispatch(kw["name"], json.dumps(on_behalf(c.user, c.by, kw["args"])), origin="shell", signer=c.by,
                           root=c.root)
            try:
                waiting.append((asked, gen, next(gen)))
            except StopIteration as done:
                made.append((asked, json.loads(done.value)))
                return made[-1][1]
            raise WouldWait("the console waits for another canister")

        try:
            out = sandbox.execute(CONSOLE, "main", {"code": code, "kept": json.loads(kept), "most": OUTPUT_MAX,
                                                    "keep": KEPT_MAX}, as_caller, ("op",))
        except Exception as e:  # noqa: BLE001
            chain.trap(f"shell: {e}{stays}")
        if not waiting:
            return {"output": out["output"] + keep(who, out["kept"])}
        asked, gen, item = waiting.pop()
        made.append((asked, json.loads((yield from watched(gen, [], item)))))
        try:
            yield from chain.call_text(chain.self_id(), "hook_effects", "[]")
        except Exception as e:  # noqa: BLE001
            raise Unavailable(f"the rest of the code did not run: {e}{ran(made)}")


def ran(made):
    """What to add to the error of code that ends early: the calls of ``made`` that are done, whatever comes after."""
    names = [json.loads(asked)["name"] for asked, reply in made if reply["ok"]]
    done = ", ".join(f"{name} ({names.count(name)})" for name in dict.fromkeys(names))
    return f". These calls are done, so do not send them again: {done}" if done else ""


def keep(who, kept):
    """Keep the values a console left for its next line, dropping the console used longest ago when there are more than
    ``CONSOLES_MAX``; what to tell its user when the values are too long to keep."""
    consoles.pop(who, None)
    text = json.dumps(kept, ensure_ascii=False)
    if type(kept) is not dict or len(text) > KEPT_MAX:
        return f"(your variables are longer than {KEPT_MAX} characters: none is kept)\n"
    consoles[who] = text
    if len(consoles) > CONSOLES_MAX:
        del consoles[next(iter(consoles))]
    return ""


def terminal(code):
    """The canister's ``__shell__``, which ``basilisk-toolkit shell`` calls: a controller's Python runs in the canister
    itself, past every permission; anyone else's runs through ``shell``, which the alpha release refuses."""
    if chain.is_controller(chain.caller()):
        return as_root(chain.caller(), code)
    reply = json.loads((yield from dispatch("shell", {"code": code}, ingress=True)))
    return reply["output"] if reply["ok"] else f"{reply['kind'].title().replace('_', '')}: {reply['error']}"


def as_root(who, code):
    """What ``code`` prints, run in the canister as basilisk's own ``__shell__`` runs it, with the names ``who`` left."""
    space = roots.setdefault(who, {"__builtins__": builtins, "ic": basilisk.ic, "basilisk": basilisk})
    screen, streams = io.StringIO(), (sys.stdout, sys.stderr)
    sys.stdout = sys.stderr = screen
    try:
        exec(code, space)
    except Exception:
        traceback.print_exc()
    finally:
        sys.stdout, sys.stderr = streams
    return screen.getvalue()
