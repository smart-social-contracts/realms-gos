from ic_python_db import Boolean, Integer, OneToOne, String

from core.db import Json, Row
from core.ratio import PERCENT, upgrade_federal_rule


class Realm(Row):
    __alias__ = "id"
    __version__ = 2  # 2: the voting rules in hundred-millionths, under GGG's names
    id = String(default="1")
    name = String(default="")
    manifesto = String(default="")
    terms = String(default="")  # the realm's terms text, which a member accepts on joining (Realms GOS adds it)
    welcome_message = String(default="")
    status = String(default="setup")  # setup | alpha | beta | production | deprecation | terminated
    manifest_data = Json({})
    calendar = OneToOne("Calendar", "realm")
    treasury = OneToOne("Treasury", "realm")
    accounting_currency = String(default="")
    accounting_currency_decimals = Integer(default=8)
    accounting_currency_rounding = Integer(default=None)  # its Token.rounding: None is 2, the cent
    principal_id = String(default="")
    frontend_canister_id = String(default="")
    token_canister_id = String(default="")
    nft_canister_id = String(default="")
    file_registry_canister_id = String(default="")
    marketplace_canister_id = String(default="")
    installer_canister_id = String(default="")
    shared_tokens_json = Json({})
    is_quarter = Boolean(default=False)
    is_capital = Boolean(default=True)
    federation_realm_id = String(default="")
    federation_codex = String(default="")
    quarter_join_mode = String(default="auto")
    auto_scale_enabled = Boolean(default=True)
    scale_in_flight = Boolean(default=False)
    scale_requested_at = Integer(default=0)
    bootstrap_state = Json({})
    sync_state = Json({})
    codex_install_state = Json({})
    last_activity_at = Integer(default=0)
    trusted_principals = Json([])
    require_marketplace_approval = Boolean(default=True)
    trusted_approvers = Json([])
    identity_verifiers = Json([])  # the verifiers whose answer verifies an identity without a review (core.verifiers)
    open_registration = Boolean(default=False)
    ai_assistant_enabled = Boolean(default=True)
    logo_url = String(default="")
    background_image_url = String(default="")
    primary_color = String(default="")
    installed_version = String(default="")
    network = String(default="")
    timezone = String(default="UTC")  # an IANA name (core.zones); UTC until the realm sets one
    languages = Json([])  # BCP 47 tags, the first the default; none until the realm sets them
    journal_signing = String(default="on_request")  # the official journal's days are signed "on_request" or each "daily"
    can_test_mode = Boolean(default=False)
    test_mode = Boolean(default=False)
    test_flags = Json({})  # the test_mode_* switches
    # A demo realm's head count, for a city whose people are no rows: the members it shows instead of the ones it counts,
    # when more (core.build_variant.population). 0 is none. Only a test build shows it, and only on a demo or test realm.
    demo_population = Integer(default=0)
    # Unlisted: the registries that list the realm keep it off their directory and their globe (api.listing). Not
    # private: anyone with its address still reaches it. Set at deploy (the portal's "Unlisted" box) or with
    # realm_configure, which the realm's policy governs after launch.
    unlisted = Boolean(default=False)
    it_team = String(default="")  # the department that reverts a failing codex fast (§10.2): the admins designate it
    # Member email (api.email): the principals that send it, [{principal, name, since}], each alone able to read members'
    # addresses; the epoch of the senders' key, one more at each removal; the notice topics mailed ("*": all of them).
    email_senders = Json([])
    email_epoch = Integer(default=1)
    email_topics = Json(["*"])

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        # A Json field a stored row lacks reads as the text of its default ("[]", not []): ic-python-db's own default is
        # the field's stored text, which Json encodes again. Each Json field added to Realm needs its line here.
        obj.setdefault("languages", [])
        obj.setdefault("identity_verifiers", [])  # realms-gos#839
        obj.setdefault("email_senders", [])  # realms-gos#893
        obj.setdefault("email_topics", ["*"])
        manifest = obj.get("manifest_data") or {}
        rules = manifest.get("governance", {})
        # The old names show a rule still in whole percents.
        for old, new in (("threshold", "voting_threshold"), ("quorum_percent", "voting_quorum")):
            if old in rules:
                rules[new] = rules.pop(old) * PERCENT
        federation = manifest.get("federation", {})
        if "rule" in federation:
            federation["rule"] = upgrade_federal_rule(federation["rule"])
        return obj
