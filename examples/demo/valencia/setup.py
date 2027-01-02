"""València as the Episode 3 walkthrough films it: one script for a local mundus and for the IC.

    PY=~/.realms/mundi/venv/bin/python          # the mundus' environment: geister, ic-py and the realms CLI
    $PY examples/demo/valencia/setup.py local [--mundus demo] [step ...]
    $PY examples/demo/valencia/setup.py ic --backend ID --founder ICP_IDENTITY --founder-principal P --registry ID \
        [--frontend ID] [step ...]
    $PY examples/demo/valencia/setup.py TARGET... member [name]   # after the citizen has joined, in the browser
    $PY examples/demo/valencia/setup.py TARGET... pay [name]      # she pays her waste fee from her wallet
    $PY examples/demo/valencia/setup.py TARGET... daily           # a little of the city's life, once a day
    $PY examples/demo/valencia/setup.py local swarm [days]        # AI-simulated residents (geister), for its dashboard

The realm must exist and have launched with its layered codex: locally ``realms mundus up demo`` makes it
(examples/mundi/demo.json); on the IC, the demo portal mints it and its founder launches it. Without steps, every step
of ``STEPS`` runs, in order. Each step is idempotent: what exists already is kept ("exists" answers count as done), so a
step can run again after a fix, and the whole setup again after a rebuild.

**The two targets differ only in how a call is signed.** Locally the founder is geister's key for València's seed (the
key the mundus minted it with, which geister makes from the seed, the name and this machine's secret file); on the IC
the founder is an ``icp`` identity (a delegation from the production YubiKey), whose calls go through
``icp canister call``. Everyone else is a key of the **kept key file**,
``~/.config/ssc-demo-recording/valencia-keys.json`` (mode 600, never in git): the cast, the residents, the citizen's
wallet, the nonce secret of the sealed bids and the invite codes, made at random on first use. So the cast has the
same principals on both targets, and nobody who reads this file can act as them. What a run made that the realm cannot
list back (its courts and judges) is kept beside it, one file per network.

**Members.** València has 850,000 members, the city's population (``--goal``), every one a row (the user, 1 Dec
2026): the capital holds the named people only (the founder, the cast, the residents and the people the camera
follows), so that its turnout and its lists are theirs, and 85 quarters (``--quarters``) of 10,000 (``--capacity``)
hold the rest. Each of those is an AI-simulated resident, geister's roster (geister/roster.py, geister#9): member ``i``
of the quarters is the agent ``resident-<i+1>``, whose key geister makes from ``SEED``, its name and the secret file
of this machine (``~/.local/share/geister/agents.secret``, or ``GEISTER_SECRET``), so the ``swarm`` step can act as any
of them, a few hundred a day (the user, 4 Dec 2026: "go ahead with the 850k agents"). With fewer
quarters, the realm shows 850,000 as a simulated head count over the rows it has (``demo_population``, realms-gos#840;
a test build of the realm only). The quarters are the realm's own: ``population`` asks for the first, each quarter
reports itself full, the realm proposes the next ("Add Quarter n"), the cast votes it through, Casals builds it and the
capital furnishes it with its extensions; then ``population`` imports the quarter's residents through the capital
(``quarter_extension_call`` of demo_simulator's ``import_members``, 1,000 per message), the only principal a quarter the
realm grew answers to. Once the realm has its quarters, auto-scale is turned off.

The people the camera follows join **the capital**, by a join link that names it (``/join?quarter=<capital>``): the join
page sends everyone else to a quarter, whose members see none of the capital's proposals, tenders or courts
(realms-gos#814).

Moved here from the workspace's ``.cto/capture-env/seed/seed.py`` (26 Nov 2026), where the scene data was first written
for a València without quarters.
"""

import argparse
import base64
import hashlib
import json
import math
import os
import random
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REALM = "valencia"
SEED = 105  # València's seed in the mundus file: the founder's key (with geister's secret file), the simulator's names
UNIT = 10 ** 8  # the realm currency has 8 decimals
KEPT = Path.home() / ".config" / "ssc-demo-recording"
HERE = Path(__file__).resolve().parent
GOAL = 850_000  # members of the realm: the city of València's population (the user, 1 Dec 2026)
CAPACITY = 10_000  # members a quarter takes
QUARTERS = 85  # quarters of residents: enough for every member to be a row (the user, 1 Dec 2026, evening)
VOTING_WINDOW = 180  # seconds a proposal stays open: a week cannot pass on a demo
# Residents per message into a quarter: 2,000 fit, 3,000 do not (28 Nov, local). 1,000 keyed ones into a quarter of
# 9,000 took 4.3 s and 17.5 B cycles (PocketIC, 4 Dec 2026, .cto measure-keyed-import.py in the workspace).
IMPORT_BATCH = 1000
# The residents' personas: mostly the calm ones (see SWARM_POPULATION), and 5 % watchful, who go to their quarter's
# court and sit on its bench (the user, 4 Dec 2026, agreeing to "make 5 % of residents watchful, so disputes and
# appeals happen")
ROSTER_MIX = {"compliant": 57, "apathetic": 38, "watchful": 5}
POLL = 10  # seconds between looks while the quarters grow
# Seconds an "Add Quarter" proposal stays open while they grow: it passes only at its deadline (a realm-wide vote counts
# the quarters' members too), and at 180 s that was half of each quarter's 6 to 7 minutes (28 Nov 2026, local).
GROWTH_WINDOW = 60
GROWTH_TIMEOUT = 10 * 3600  # 85 quarters took 5.5 h (1-2 Dec 2026, local); their residents now come in that loop

# Who plays whom. Names are what the realm shows; keys are the kept key file's.
CAST = {
    "economy-head": "Laia Ferrer",
    "procurement-officer": "Marc Sanchis",
    "evaluator": "Joan Peris",
    "judge-1": "Empar Llorca",
    "judge-2": "Vicent Navarro",
    "appeal-judge": "Rosa Climent",
    "infra-head": "Pau Ribes",
    "vendor-a": "Carme Vidal",
    "vendor-b": "Xavier Molina",
    "vendor-c": "Neus Pastor",
}

# The city's other residents, who vote and pay: a mix of Valencian and Castilian names and a few people who moved here.
# Invented names; none is a public figure.
RESIDENTS = ["Júlia Martí", "Andreu Bellver", "Carmen Ortega", "Vicenta Sanchis", "Jordi Ferrer", "Lucía Romero",
             "Ximo Peiró", "Rosa María Gil", "Pere Monzó", "Elena Castillo", "Toni Garrigues", "Maite Lozano",
             "Salvador Alapont", "Inma Tortosa", "David Herrero", "Clara Mompó", "Miguel Ángel Ruiz", "Nerea Benlloch",
             "Francesc Llopis", "Paula Navarro", "Sophie Laurent", "Lukas Becker", "Giulia Romano", "Tom Harris",
             "Marina Soriano"]

DEPARTMENTS = {
    "Economy": ("Treasury, budget, taxes and procurement",
                ["treasury.manage", "transfer.create", "org.manage_budget", "tax.assess", "tender.manage",
                 "bid.evaluate", "notification.send", "realm.data_view"]),
    "Justice": ("Courts, cases and verdicts",
                ["dispute.accept", "dispute.reject", "dispute.assign", "dispute.view_all", "evidence.evaluate",
                 "resolution.draft", "resolution.issue", "resolution.finalize", "resolution.query", "appeal.allow",
                 "realm.data_view"]),
    "Infrastructure": ("Land, zones and public works",
                       ["land.assess", "realm.configure", "notification.send", "document.manage", "realm.data_view"]),
}
SEAT_TITLES = {"economy-head": "Head of Economy", "procurement-officer": "Procurement officer",
               "evaluator": "Procurement evaluator", "judge-1": "Judge", "judge-2": "Judge",
               "appeal-judge": "Appeal judge", "infra-head": "Head of Infrastructure"}
SEATS = {"economy-head": "Economy", "procurement-officer": "Economy", "evaluator": "Economy", "judge-1": "Justice",
         "judge-2": "Justice", "appeal-judge": "Justice", "infra-head": "Infrastructure"}

VENDORS = {"vendor-a": ("sol-i-sostre", "Sol i Sostre SL"), "vendor-b": ("teulada-verda", "Teulada Verda SL"),
           "vendor-c": ("llum-de-barri", "Llum de Barri Coop.")}


def log(step: str, what: str, out: dict) -> dict:
    ok = out.get("ok") or "exists" in str(out.get("error", "")) or "already" in str(out.get("error", ""))
    print(f"  {step}: {what}: {'ok' if ok else out.get('error')}", flush=True)
    return out


# -- the kept key file


class Kept:
    """``valencia-keys.json``: an Ed25519 key per name, a secret and the invite codes, each made at random the first
    time it is asked for and kept from then on. Written whole, mode 600, through a file of its own."""

    def __init__(self, path: Path = KEPT / "valencia-keys.json"):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else {
            "about": "València's demo cast (examples/demo/valencia/setup.py): keys, invite codes, the bid secret. "
                     "Never in git; never shared.", "keys": {}, "invites": {}}

    def _write(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(self.data, indent=1, ensure_ascii=False) + "\n")
        part.replace(self.path)

    def identity(self, name: str):
        from ic.identity import Identity

        if name not in self.data["keys"]:
            self.data["keys"][name] = secrets.token_hex(32)
            self._write()
        return Identity(privkey=self.data["keys"][name], type="ed25519")

    def secret(self) -> str:
        if not self.data.get("secret"):
            self.data["secret"] = secrets.token_hex(16)
            self._write()
        return self.data["secret"]

    def invite(self, role: str, short: bool) -> str:
        """The invite code for ``role``: a short one the citizen types on camera, a long one for a seat."""
        if role not in self.data["invites"]:
            tail = f"2026-{secrets.randbelow(9000) + 1000}" if short else secrets.token_hex(8).upper()
            self.data["invites"][role] = f"VLC-{tail}"
            self._write()
        return self.data["invites"][role]


# -- where the realm is


def candid_reply(raw: bytes) -> dict:
    from geister.transport import reply

    return reply(raw)


class Local:
    """València on a local mundus: its founder is geister's key for the realm's seed and this machine's secret."""

    passport_environments = ["test"]  # a test registry: made-up passports, which only a test build accepts

    def __init__(self, mundus: str, passport_registry: str = ""):
        from realms.cli.commands import mundus_local, mundus_realms

        self.passport_registry = passport_registry

        m = mundus_local.open_mundus(mundus)
        record = mundus_realms.load(m, REALM)
        dr = mundus_realms.platform(m)
        self.url, self.backend = mundus_realms.network_url(m), record["backend"]
        self.founder, self.founder_identity = record["founder"], mundus_realms.founder_key(record["seed"])
        self.registry = dr.bindings(dr.conductor_backend())["realm-registry-backend"]
        self.frontend_url = record["frontend_url"]
        # One state per realm: a fresh local network repeats the canister ids and the root key alike (28 Nov 2026: the
        # setup read the night before's courts and started quarters, and left Quarter 1 empty). The installer's job id
        # carries the time of the mint.
        self.place = f"local-{record['job_id']}"

        # The GaaS orchestra's multisig, a controller of every realm canister it built, and the mundus' key, its only
        # signer here (``offices``)
        self.multisig, self.signer = dr.bindings(dr.conductor_backend())["multisig"], m.identity
        self.casals_project = Path(m.env()["CASALS_HOME"]) / "gaas" / "projects" / "gaas.local"

    def founder_call(self, transport, op: str, args: dict, read: bool) -> dict:
        return transport.call(self.founder, op, args, read=read)

    def controller_shell(self, canister: str, code: str) -> None:
        """Run ``code`` in ``canister`` as its controller (basilisk's ``__shell__``), through the multisig, which runs
        a call it is asked for at once with its one signer."""
        text = '"' + code.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
        proposal = (f'(variant {{ CallCanister = record {{ canister = principal "{canister}"; method = "__shell__"; '
                    f'arg_json = {text} }} }}, null)')
        with tempfile.NamedTemporaryFile("w", suffix=".candid") as f:
            f.write(proposal)
            f.flush()
            out = subprocess.run(["icp", "canister", "call", self.multisig, "propose", "--args-file", f.name,
                                  "--identity", self.signer, "-e", "local"], cwd=self.casals_project,
                                 capture_output=True, text=True, timeout=600)
        if out.returncode:
            raise RuntimeError(f"the multisig's call to {canister}: {(out.stderr or out.stdout).strip()[-500:]}")


class IC:
    """València on the IC: its founder is an ``icp`` identity, so each of its calls is ``icp canister call``."""

    url = "https://icp-api.io"
    passport_environments = ["production"]

    def __init__(self, backend: str, identity: str, principal: str, registry: str, frontend: str = "",
                 passport_registry: str = ""):
        self.passport_registry = passport_registry
        # The principal is given, not read from the identity: check it with ``icp identity list`` at the sitting (a
        # delegation once came out rooted at another key than the one it was made for).
        self.backend, self.identity, self.founder, self.registry = backend, identity, principal, registry
        self.frontend_url = f"https://{frontend}.icp0.io" if frontend else ""
        self.place = f"ic-{backend}"

    @staticmethod
    def icp(*args) -> str:
        out = subprocess.run(["icp", *args], capture_output=True, text=True, timeout=600)
        if out.returncode:
            raise RuntimeError(f"icp {' '.join(args[:3])}: {(out.stderr or out.stdout).strip()[-500:]}")
        return out.stdout

    def raw(self, canister: str, method: str, arg: bytes, read: bool) -> bytes:
        # The argument goes in a file: a batch of 1,000 residents as hex is past the kernel's limit on one command
        # line ("Argument list too long", 5 Dec 2026, the first quarter on the IC).
        with tempfile.NamedTemporaryFile("w", suffix=".hex") as f:
            f.write(arg.hex())
            f.flush()
            cmd = ["canister", "call", canister, method, "--args-file", f.name, "--args-format", "hex", "-o", "hex",
                   "-n", "ic", "--identity", self.identity]
            return bytes.fromhex(self.icp(*cmd, *(["--query"] if read else [])).strip().splitlines()[-1].strip())

    def founder_call(self, transport, op: str, args: dict, read: bool) -> dict:
        from geister.transport import LEDGER_OPS, ledger_reply, ledger_request, payload

        if op in LEDGER_OPS:
            method, arg = ledger_request(op, args)
            return ledger_reply(op, self.raw(args["ledger"], method, arg, read))
        return candid_reply(self.raw(self.backend, "read" if read else "run", payload(op, args), read))


class Realm:
    """Calls to València as one of its people: ``founder``, a cast or resident key, or ``wallet:<principal>``."""

    def __init__(self, where, kept: Kept, goal: int, capacity: int, voting_window: int, quarters: int = QUARTERS):
        from geister.transport import AgentTransport

        self.where, self.kept = where, kept
        self.goal, self.capacity, self.voting_window, self.quarters = goal, capacity, voting_window, quarters
        self.backend = where.backend
        self.keys = {}
        self.transport = AgentTransport(where.url, where.backend, self.keys.__getitem__)
        if isinstance(where, Local):
            self.keys[where.founder] = where.founder_identity
        self.state_file = KEPT / f"valencia-state-{where.place}.json"
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {}

    def save(self, key: str, value) -> None:
        """What the setup made that the realm cannot list back (its courts), kept beside the key file."""
        self.state[key] = value
        self.state_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(self.state, indent=1) + "\n")

    def principal(self, key: str) -> str:
        if key == "founder":
            return self.where.founder
        ident = self.kept.identity(key)
        self.keys.setdefault(ident.sender().to_str(), ident)  # a wallet's key is made on first use
        return ident.sender().to_str()

    def call(self, who: str, op: str, args: dict = None, read: bool = False) -> dict:
        if who == "founder":
            return self.where.founder_call(self.transport, op, args or {}, read)
        return self.transport.call(self.principal(who), op, args or {}, read=read)

    def govern(self, step: str, what: str, op: str, args: dict) -> dict:
        """``op`` as the founder: at once where the root department decides alone, else filed as a proposal, which the
        cast and the residents vote for."""
        out = log(step, what, self.call("founder", op, args))
        if out.get("ok") and out.get("requires_vote"):
            for key in voters():
                self.call(key, "proposal_vote", {"proposal": out["proposal"], "choice": "yes"})
            got = self.call("founder", "proposal_get", {"proposal": out["proposal"]}, read=True).get("proposal", {})
            print(f"  {step}: {what}: proposal {out['proposal']} {got.get('status')}", flush=True)
        return out


# -- the steps


WELCOME = ("Welcome to València, a simulated city on Realms GOS. Everything on this page is public: look around. To "
           "take part, join with an invitation.")
COLOUR = "#1f1f1f"  # a neutral black for the buttons, beside the coat of arms
# On the IC the layers are realms of the demo portal: EU, Spain and the Comunitat Valenciana, the four layers the video
# names, and no EMSHI (the user, 5 Dec 2026: "yes drop EMSHI"), so the manifesto names those. A local mundus keeps the
# mundus file's, which has EMSHI.
IC_MANIFESTO = ("The city of València. Its ordinances sit on the legislation of the EU, Spain and the Comunitat "
                "Valenciana, and its members live in quarters that the realm grows as it fills.")


def branding(r: Realm) -> None:
    """The city's public face: the logo (``logo.png``, València's coat of arms as the staging realm shows it, the
    user's choice of 30 Nov 2026), its colour, the background photo when ``background.jpg`` is here (its licence in the README), and the
    welcome message, which says the city is simulated."""
    values = {"primary_color": COLOUR}
    for field, name, mime in (("logo_url", "logo.png", "image/png"), ("background_image_url", "background.jpg",
                                                                       "image/jpeg")):
        if (HERE / name).exists():
            values[field] = f"data:{mime};base64,{base64.b64encode((HERE / name).read_bytes()).decode()}"
    shown = ", ".join(n for f, n in (("logo_url", "logo"), ("background_image_url", "photo")) if f in values)
    r.govern("branding", f"{shown}, colour", "realm_configure_branding", values)
    r.govern("branding", "welcome message", "realm_configure", {"welcome_message": WELCOME})
    if isinstance(r.where, IC):
        r.govern("branding", "manifesto", "realm_configure", {"manifesto": IC_MANIFESTO})


PASSPORT_ISSUER = "ic-passport-proof"
# The label the holder's app shows them ("Label: València"). A passport gives one identifier per realm and scope, so
# it stays fixed for good: a new scope would give every passport a new identifier.
PASSPORT_SCOPE = "València"
PASSPORT_MAINNET = "p7rgz-myaaa-aaaac-qhraa-cai"  # ic-passport-proof's registry on the IC


def wanted_extensions() -> dict:
    """València's extensions: the core ones every realm has (``core-extensions.json``, its pages, the public one
    included) and the list ``examples/mundi/demo.json`` gives it (one list for both targets), each at the version this
    checkout's extensions submodule has. The core ones are installed at launch at the newest version the file registry
    had then, so a newer pin (public_dashboard 1.4.3, 2 Dec 2026) reaches a running realm only through this step."""
    root = HERE.parents[2]
    mundus = json.loads((HERE.parents[1] / "mundi" / "demo.json").read_text())
    names = json.loads((root / "core-extensions.json").read_text())["core_extensions"]
    names += next(realm["extensions"] for realm in mundus["realms"] if realm["name"] == REALM)
    shelf = root / "extensions" / "extensions"
    return {name: json.loads((shelf / name / "manifest.json").read_text())["version"] for name in dict.fromkeys(names)}


def extensions(r: Realm) -> None:
    """Every extension València needs, passport_verification among them (the passport scenes' page), installed at the
    version the submodule pins, or upgraded to it. Locally ``realms mundus up demo`` installs them already and this
    checks; on the IC the portal installs only what its form asked for, so this installs the rest. The demo's file
    registry must have each version (published with the release): the realm refuses one it cannot fetch."""
    have = {e["id"]: e["version"] for e in
            r.call("founder", "extension_list", {"count": 500}, read=True).get("extensions", [])}
    for name, version in wanted_extensions().items():
        if have.get(name) == version:
            print(f"  extensions: {name} {version}: ok", flush=True)
            continue
        r.govern("extensions", f"{name} {version}" + (f" (was {have[name]})" if name in have else ""),
                 "extension_install", {"extension": name, "version": version})


def passport(r: Realm) -> None:
    """València verifies passports itself (realms-gos api/verifiers.py, the user's decision of 1 Dec 2026): it trusts
    ic-passport-proof's registry, makes each request as the requester and checks the answer, with no reviewer. Locally
    the registry is a test one (``--passport-registry``: made-up passports, its ``test`` environment, which only a
    test build accepts); on the IC it is the mainnet registry, which must first list València's backend as a requester
    (the registry's add_requester, the user's call). The page is the passport_verification extension (2.0.0)."""
    canister = r.where.passport_registry
    if not canister:
        print("  passport: no --passport-registry: skipped", flush=True)
        return
    verifier = {"issuer": PASSPORT_ISSUER, "protocol": "ic-passport-proof", "canister": canister, "kinds": ["passport"],
                "scope": PASSPORT_SCOPE, "mask": 2, "min_age": 18, "environments": r.where.passport_environments}
    r.govern("passport", f"trusts {PASSPORT_ISSUER} at {canister} ({', '.join(verifier['environments'])})",
             "realm_configure_trust_policy", {"identity_verifiers": [verifier]})


def scale(r: Realm) -> None:
    """Before anyone joins: the short voting window a demo needs, and quarters of ``capacity`` members, grown by the
    realm itself. A local network's default capacity is 10, so the cast alone would fill a quarter."""
    r.govern("scale", f"voting window {r.voting_window} s", "governance_update", {"voting_window": r.voting_window})
    r.govern("scale", f"quarters of {r.capacity:,}, auto-scale on", "quarter_configure",
             {"capacity": r.capacity, "auto_scale_enabled": True})


def window(r: Realm, seconds: str = "") -> None:
    """The voting window a viewer should see (Realm Settings, #117-123): a week, as a city votes. The setup keeps
    ``VOTING_WINDOW`` (180 s) so its own proposals pass, and Settings would read "0.0020833 days" (the local rehearsal,
    2 Dec 2026). Run it after the last scene that needs a proposal to pass; ``window 180`` sets it back."""
    seconds = int(seconds or 7 * 24 * 3600)
    r.govern("window", f"voting window {seconds} s", "governance_update", {"voting_window": seconds})


# Hours between a quarter's catch-up syncs with its capital (quarter_configure ``sync_every``; the realm's default is
# one). Measured on the IC, 6 Dec 2026, València full (85 quarters, idle overnight): hourly syncs cost each quarter
# ~0.4 G a sync, 1.1 T/day for the 85, and the capital ~0.35 T/day answering them. A catch-up only fetches what a
# quarter missed while it was down (the capital pushes a settings change at once), so a demo that sits idle between
# filming days syncs every 6 hours. A quarter takes the new interval from its next sync's answer.
SYNC_HOURS = 6


def sync(r: Realm, hours: str = "") -> None:
    """The quarters' catch-up sync: every ``hours`` (default ``SYNC_HOURS``). Run once the quarters are in."""
    hours = int(hours or SYNC_HOURS)
    r.govern("sync", f"quarters sync every {hours} h", "quarter_configure", {"sync_every": hours * 3600})


# València's barris, district by district, the names quarters carry (the user, 3 Dec 2026: quarters should have a
# name, displayed in the website and the footage). Their official names, from the city's statistics office (valencia.es,
# Barrios2026.zip, the user's yes to download it): 19 districts, 87 barris and the Port (11.0, no residents). The realm
# has 85 quarters, so the Port and the two smallest barris, Mauella (60 residents on 1 Jan 2025) and les Cases de
# Bàrcena (395), are left out.
BARRIS = {
    "Ciutat Vella": ["la Seu", "la Xerea", "el Carme", "el Pilar", "el Mercat", "Sant Francesc"],
    "l'Eixample": ["Russafa", "el Pla del Remei", "la Gran Via"],
    "Extramurs": ["el Botànic", "la Roqueta", "la Petxina", "Arrancapins"],
    "Campanar": ["Campanar", "les Tendetes", "el Calvari", "Sant Pau"],
    "la Saïdia": ["Marxalenes", "Morvedre", "Trinitat", "Tormos", "Sant Antoni"],
    "el Pla del Real": ["Exposició", "Mestalla", "Jaume Roig", "Ciutat Universitària"],
    "l'Olivereta": ["Nou Moles", "Soternes", "Tres Forques", "la Fontsanta", "la Llum"],
    "Patraix": ["Patraix", "Sant Isidre", "Vara de Quart", "el Safranar", "Favara"],
    "Jesús": ["la Raiosa", "l'Hort de Senabre", "la Creu Coberta", "Sant Marcel·lí", "Camí Real"],
    "Quatre Carreres": ["Mont-Olivet", "en Corts", "Malilla", "la Fonteta de Sant Lluís", "na Rovella", "la Punta",
                        "Ciutat de les Arts i de les Ciències"],
    "Poblats Marítims": ["el Grau", "el Cabanyal-el Canyamelar", "la Malva-rosa", "Beteró", "Natzaret"],
    "Camins al Grau": ["Aiora", "Albors", "la Creu del Grau", "Camí Fondo", "Penya-roja"],
    "Algirós": ["l'Illa Perduda", "Ciutat Jardí", "l'Amistat", "la Bega Baixa", "la Carrasca"],
    "Benimaclet": ["Benimaclet", "Camí de Vera"],
    "Rascanya": ["Orriols", "Torrefiel", "Sant Llorenç"],
    "Benicalap": ["Benicalap", "Ciutat Fallera"],
    "Pobles del Nord": ["Benifaraig", "Poble Nou", "Carpesa", "Massarrojos", "Borbotó"],
    "Pobles de l'Oest": ["Benimàmet", "Beniferri"],
    "Pobles del Sud": ["el Forn d'Alcedo", "Castellar-l'Oliveral", "Pinedo", "el Saler", "el Palmar", "el Perellonet",
                       "la Torre", "Faitanar"],
}
QUARTER_NAMES = [barri for barris in BARRIS.values() for barri in barris]


def quarter_names(r: Realm) -> None:
    """Each quarter, in the order the realm grew them, named after a barri: one that still has the name it was
    registered with ("Quarter N") is renamed; one named already is left as it is."""
    rows = r.call("founder", "quarter_directory", read=True).get("quarters", [])
    quarters = sorted((q for q in rows if not q.get("capital")), key=lambda q: q["index"])
    for q, name in zip(quarters, QUARTER_NAMES):
        if q.get("name") == name or not str(q.get("name", "")).startswith("Quarter "):
            continue
        r.govern("quarters", f"{q['name']} is {name}", "quarter_configure", {"quarter": q["id"], "name": name})


def outside(r: Realm) -> None:
    """The outside bodies València's legislation writes to: Spain's register chapter tells the INE of every new
    resident (Ley 7/1985 Art. 17.3), and fails each time while the realm does not know it."""
    log("outside", "INE", r.call("founder", "external_add", {
        "external": "INE", "name": "Instituto Nacional de Estadística", "kind": "authority", "channel": "manual"}))
    # The codex viewer reads "Unknown / Last checked —" for each layer above until the realm has looked once.
    log("outside", "layers above checked", r.call("founder", "codex_check_now"))


def cast(r: Realm) -> None:
    """Every member of the cast and every resident is a member of València; the founder signs as the administration."""
    log("cast", "City Administration", r.call("founder", "profile_update", {"nickname": "City Administration"}))
    for key, name in CAST.items():
        log("cast", name, r.call("founder", "user_add", {"user": r.principal(key), "nickname": name}))
    for i, name in enumerate(RESIDENTS):
        log("cast", name, r.call("founder", "user_add", {"user": r.principal(f"resident-{i}"), "nickname": name}))


def departments(r: Realm) -> None:
    """Economy, Justice and Infrastructure under the root, each with a profile its seats get and one seat per person."""
    for dept, (description, allowed) in DEPARTMENTS.items():
        log("departments", dept, r.call("founder", "department_create", {"department": dept, "description": description}))
        profile = f"{dept.lower()}_officer"
        made = log("departments", profile, r.call("founder", "profile_create", {
            "profile": profile, "allowed_to": allowed, "description": f"Seats of {dept}"}))
        if "exists" in str(made.get("error", "")):  # bring an earlier run's profile up to date
            r.call("founder", "profile_edit", {"profile": profile, "allowed_to": allowed})
    for key, dept in SEATS.items():
        position = f"{dept.lower()}-{key}"
        made = log("departments", position, r.call("founder", "position_create", {
            "department": dept, "position": position, "title": SEAT_TITLES[key], "profile": f"{dept.lower()}_officer"}))
        if "exists" in str(made.get("error", "")):
            r.call("founder", "position_edit", {"position": position, "title": SEAT_TITLES[key]})
        log("departments", f"{CAST[key]} seated", r.call("founder", "appoint", {"position": position,
                                                                                "user": r.principal(key)}))
    # The Zones screen (zone_selector) is installed for administrators only; Infrastructure keeps the zones.
    r.govern("departments", "Zones for Infrastructure", "extension_set_access",
             {"extension": "zone_selector", "profiles": ["admin"], "departments": ["Infrastructure"]})


# -- the members, in quarters


def voters() -> list:
    return list(CAST) + [f"resident-{i}" for i in range(len(RESIDENTS))]


def quarter_proposals(r: Realm) -> list:
    out = r.call("founder", "proposal_list", {"status": "voting", "count": 100}, read=True).get("proposals", [])
    return [p for p in out if (p.get("action") or {}).get("op") == "quarter_add" or p["title"].startswith("Add Quarter")]


def rows_wanted(r: Realm, capital: int) -> int:
    """The residents the quarters take: up to ``quarters`` of ``capacity``, and no more than the realm's ``goal``
    beside the capital's ``capital`` named people. Counted once and kept: people the camera follows join the capital
    later, and the residents already in the quarters stay."""
    if "residents" not in r.state:
        r.save("residents", max(0, min(r.quarters * r.capacity, r.goal - capital)))
    return r.state["residents"]


def roster(r: Realm):
    """geister's roster of València's residents: SEED, ``capacity`` per quarter (see the module's docstring)."""
    from geister.roster import Roster

    return Roster(seed=SEED, size=r.state.get("residents") or r.quarters * r.capacity, per_quarter=r.capacity,
                  mix=ROSTER_MIX)


def fill(r: Realm, k: int, q: dict, target: int) -> bool:
    """One batch of quarter ``k``'s residents into ``q`` (the ``k``-th by index), up to ``target``: the roster's members
    ``k * capacity + population`` on. The quarter tells its own population (the capital's directory hears of it only
    when the quarter reports), so a batch that was refused or timed out is not imported twice. True when it is full."""
    def run(function: str, args: dict) -> dict:
        out = r.call("founder", "quarter_extension_call", {"quarter": q["id"], "extension": "demo_simulator",
                                                           "function": function, "args": args})
        # 850 votes would not do: the founder runs it directly while the realm grows, and so must the quarter's root,
        # where demo_simulator's user_import is filed as a proposal otherwise (its result's status is "proposed").
        result = out.get("result") if isinstance(out.get("result"), dict) else {}
        filed = out.get("proposal") if out.get("requires_vote") else result.get("proposal")
        if out.get("requires_vote") or result.get("status") == "proposed":
            sys.exit(f"population: {q['name']}: {function} needs a vote ({filed}); the root department must decide "
                     "directly while the quarters grow")
        return out
    status = run("get_status", {})
    if not status.get("ok"):
        log("population", f"{q['name']}: its population", status)
        return False
    have = int(status["result"]["population"])
    if have >= target:
        return True
    n = min(IMPORT_BATCH, target - have)
    out = log("population", f"{q['name']}: residents {have + 1:,} to {have + n:,} of {target:,}",
              run("import_members", {"users": roster(r).members(k * r.capacity + have, n)}))
    imported = out.get("ok") and (out.get("result") or {}).get("success") is not False
    return imported and have + n >= target


def population(r: Realm) -> None:
    """The realm grows quarters until it has ``goal`` members: the capital's named people and the residents in the
    quarters (geister's roster), ``capacity`` each, the last one taking what is left; 85 quarters of 10,000 by default, so every member of
    the 850,000 is a row (the user, 1 Dec 2026). With fewer quarters than that (``--quarters 3 --capacity 2000``), the
    realm shows ``goal`` as a simulated head count over the rows it has (``demo_population``, realms-gos#840), which
    only a test build of the realm takes. It runs until the quarters are full, looking every POLL seconds; run again, it
    carries on where the realm stands. While it runs, a proposal stays open GROWTH_WINDOW seconds; the realm's own
    window comes back when it ends, however it ends."""
    capital = next(q for q in r.call("founder", "quarter_directory", read=True)["quarters"] if q.get("capital"))
    if capital["population"] + rows_wanted(r, capital["population"]) < r.goal:
        shown = r.govern("population", f"{r.goal:,} members shown, simulated", "realm_configure",
                         {"demo_population": r.goal})
        if not shown.get("ok"):
            sys.exit("population: the realm refuses its head count; it needs a test build of the realm, on a local, "
                     "test or demo network (realms-gos#840)")
    elif r.call("founder", "realm_numbers", read=True).get("members_simulated"):
        r.govern("population", "no head count: every member is a row", "realm_configure", {"demo_population": 0})
    r.govern("population", f"voting window {GROWTH_WINDOW} s while the quarters grow", "governance_update",
             {"voting_window": GROWTH_WINDOW})
    try:
        grow(r)
    finally:
        r.govern("population", f"voting window back to {r.voting_window} s", "governance_update",
                 {"voting_window": r.voting_window})


def grow(r: Realm) -> None:
    filled = set(r.state.get("filled", []))
    began, last, voted = time.time(), None, set()
    while time.time() - began < GROWTH_TIMEOUT:
        rows = r.call("founder", "quarter_directory", read=True)["quarters"]
        status = r.call("founder", "scale_status", read=True)
        capital = next(q for q in rows if q.get("capital"))
        quarters = sorted((q for q in rows if not q.get("capital")), key=lambda q: q["index"])
        others = rows_wanted(r, capital["population"])
        needed = math.ceil(others / r.capacity)
        busy = False
        for k, q in enumerate(quarters):  # one batch per quarter per look, so the realm's proposals are voted in time
            target = min(r.capacity, others - k * r.capacity)
            if q["status"] != "active" or target <= 0 or q["id"] in filled:
                continue
            busy = True
            if fill(r, k, q, target):
                filled.add(q["id"])
                r.save("filled", sorted(filled))
                print(f"  population: {q['name']}: its {target:,} residents are in", flush=True)
        total = capital["population"] + sum(min(r.capacity, others - k * r.capacity) if q["id"] in filled
                                            else q["population"] for k, q in enumerate(quarters))
        enough = len(quarters) >= needed
        if enough and status.get("enabled"):
            r.govern("population", f"{len(quarters)} quarters: auto-scale off", "quarter_configure",
                     {"auto_scale_enabled": False})
        elif not enough and quarters and not status.get("enabled"):
            # A run for fewer quarters turned it off (on the IC, 5 Dec 2026: one quarter measured first, then 85):
            # without it the realm never proposes the next quarter, and this loop waits for nothing.
            r.govern("population", f"{len(quarters)} of {needed} quarters: auto-scale on", "quarter_configure",
                     {"auto_scale_enabled": True})
        if not quarters and not status.get("in_flight") and not status.get("pending"):
            # The capital's people are the named ones: it never fills, so the realm is asked for its first quarter.
            r.govern("population", "the first quarter", "quarter_add", {"name": "Quarter 1"})
        elif (not enough and status.get("enabled") and status.get("wanted") and not status.get("in_flight")
              and not status.get("pending") and not quarter_proposals(r)):
            # The realm asks for its next quarter itself, but only when a quarter or a new member reports in: a full
            # quarter that has gone quiet (auto-scale turned back on after it filled) never does. Ask for it here.
            r.govern("population", f"Quarter {len(quarters) + 1}", "quarter_add",
                     {"name": f"Quarter {len(quarters) + 1}"})
        for p in quarter_proposals(r):  # the realm's own proposal for its next quarter, voted once
            choice = "no" if enough else "yes"
            if (p["id"], choice) in voted:
                continue
            voted.add((p["id"], choice))
            for key in voters():
                r.call(key, "proposal_vote", {"proposal": p["id"], "choice": choice})
            print(f"  population: {p['id']} {p['title']}: the cast voted {choice}", flush=True)
        line = (f"{total:,} members of {capital['population'] + others:,}"
                + (f" ({r.goal:,} shown)" if capital["population"] + others < r.goal else "")
                + f"; {len(quarters)} of {needed} quarters"
                + (f"; building {status['pending']['member']}" if status.get("pending") else ""))
        if line != last:
            print(f"  population: {line}", flush=True)
            last = line
        if enough and len(filled) >= needed:
            return
        if not busy:
            time.sleep(POLL)
    sys.exit(f"population: still {last} after {GROWTH_TIMEOUT // 3600} h")


# -- scene 11: procurement


def sealed(price: int, nonce: str) -> str:
    """The commitment a sealed bid carries: sha256 of ``price:nonce`` (api/procurement.seal)."""
    return "sha256:" + hashlib.sha256(f"{price}:{nonce}".encode()).hexdigest()


RUBRIC = {"price": 40_000_000, "quality": 35_000_000, "delivery": 25_000_000}  # 40 / 35 / 25 %, hundred-millionths
OPEN_CALL = {"title": "Shade canopies for the playgrounds of twelve public schools",
             "description": "Supply and installation of fixed shade canopies over the playgrounds of twelve public "
                            "schools, with five years of maintenance.",
             "kind": "works", "procedure": "open", "estimated_value": 480_000 * UNIT}
AWARDED_CALL = {"title": "Maintenance of public lighting in Russafa",
                "description": "Two years of preventive and corrective maintenance of the street lighting of the "
                               "Russafa quarter.",
                "kind": "services", "procedure": "open", "estimated_value": 90_000 * UNIT}
# (price in whole units, marks for price / quality / delivery out of 10)
OPEN_BIDS = {"vendor-a": 455_000, "vendor-b": 431_000, "vendor-c": 472_500}
AWARDED_BIDS = {"vendor-a": (86_400, {"price": 7, "quality": 8, "delivery": 7}),
                "vendor-b": (81_900, {"price": 9, "quality": 7, "delivery": 8}),
                "vendor-c": (88_750, {"price": 6, "quality": 9, "delivery": 6})}
DAY = 86_400


def find_tender(r: Realm, title: str):
    """The call with ``title`` that is not cancelled, with its bids, or None."""
    tenders = r.call("founder", "tender_list", {"count": 500}, read=True).get("tenders", [])
    found = next((t for t in tenders if t["title"] == title and t["status"] != "cancelled"), None)
    return found and r.call("founder", "tender_get", {"tender": found["id"]}, read=True)["tender"]


def opening(r: Realm, tender: str, key: str, price: int) -> dict:
    """The price and nonce a vendor's sealed bid commits to: the nonce comes from the kept secret, so a re-run can open
    the bid and nobody else can."""
    nonce = hashlib.sha256(f"{r.kept.secret()}:{tender}:{key}".encode()).hexdigest()[:24]
    return {"price": price * UNIT, "nonce": nonce}


def bid(r: Realm, tender: dict, key: str, price: int) -> str:
    """``key``'s sealed bid on ``tender``, made unless it is there; returns its id."""
    org, _ = VENDORS[key]
    made = next((b["id"] for b in tender["bids"] if b["vendor"] == org), None)
    if made:
        return made
    o = opening(r, tender["id"], key, price)
    out = log("procurement", f"sealed bid of {CAST[key]}", r.call(key, "bid_submit", {
        "tender": tender["id"], "vendor": org, "payload_ref": f"sealed:{tender['id']}:{org}",
        "payload_hash": sealed(o["price"], o["nonce"])}))
    return out.get("bid")


def vendors(r: Realm) -> None:
    """Three companies, each registered by the person who represents it."""
    log("procurement", "company_representative", r.call("founder", "profile_create", {
        "profile": "company_representative", "allowed_to": ["organization.add", "organization.edit", "bid.submit"],
        "description": "People who act for a company"}))
    for key, (org, name) in VENDORS.items():
        log("procurement", f"{CAST[key]} represents companies", r.call("founder", "role_assign", {
            "user": r.principal(key), "profile": "company_representative"}))
        log("procurement", name, r.call(key, "organization_register", {"organization": org, "description": name,
                                                                       "kind": "company"}))
        if not r.state.get("payout", {}).get(org):  # where the realm pays the company: a wallet of its own
            made = log("procurement", f"{name} is paid in DEMO at its wallet", r.call(key, "payment_account_add", {
                "organization": org, "network": "ICP", "address": r.principal(f"company:{org}"), "symbol": "DEMO",
                "label": f"{name} treasury"}))
            if made.get("ok"):
                r.save("payout", {**r.state.get("payout", {}), org: made["account"]})


def call_for(r: Realm, terms: dict, seconds: int) -> dict:
    """The call with ``terms`` taking bids for ``seconds`` from now, opened by the procurement officer; one that
    stopped taking bids with none is cancelled and made again."""
    t = find_tender(r, terms["title"])
    if t and t["status"] == "open" and not t["bids"] and t["closes_at"] <= time.time():
        log("procurement", f"{t['id']} closed with no bids", r.call("procurement-officer", "tender_cancel",
                                                                    {"tender": t["id"]}))
        t = None
    if not t:
        now = int(time.time())
        made = log("procurement", terms["title"], r.call("procurement-officer", "tender_create", {
            **terms, "requester": "Economy", "rubric": RUBRIC, "opens_at": now, "closes_at": now + seconds}))
        log("procurement", "opened", r.call("procurement-officer", "tender_open", {"tender": made["tender"]}))
        t = find_tender(r, terms["title"])
    return t


def procurement(r: Realm) -> None:
    """An open call taking sealed bids for three weeks, and a call already awarded, made by three different people:
    the procurement officer opens it, the evaluator scores, the head of Economy awards."""
    vendors(r)
    t = call_for(r, OPEN_CALL, 21 * DAY)
    for key, price in OPEN_BIDS.items():
        bid(r, t, key, price)
    t = call_for(r, AWARDED_CALL, 120)
    if t["status"] in ("awarded", "contracted"):
        return
    bids = {key: bid(r, t, key, price) for key, (price, _) in AWARDED_BIDS.items()}
    wait = t["closes_at"] + 5 - time.time()
    if wait > 0:
        print(f"  procurement: waiting {wait:.0f} s for the call to close", flush=True)
        time.sleep(wait)
    if t["status"] == "open":
        log("procurement", "bids revealed", r.call("procurement-officer", "bids_reveal", {
            "tender": t["id"],
            "openings": {b: opening(r, t["id"], key, AWARDED_BIDS[key][0]) for key, b in bids.items()}}))
    for key, b in bids.items():
        log("procurement", f"{CAST['evaluator']} scored {CAST[key]}", r.call("evaluator", "bid_score", {
            "bid": b, "scores": AWARDED_BIDS[key][1]}))
    log("procurement", "awarded", r.call("economy-head", "tender_award", {"tender": t["id"]}))


# -- scene 8: voting. The proposal the camera votes on, open for a month, and others already decided on other topics.

OPEN_PROPOSAL = ("Solar panels on the roofs of public schools",
                 "Install photovoltaic panels on the roofs of the city's public schools, financed from the 2027 "
                 "investment budget. The electricity the schools do not use goes to the municipal buildings nearby; "
                 "the call for offers would follow the city's procurement rules.")
DECIDED = [  # (title, description, how the cast votes)
    ("Extend the opening hours of the municipal libraries",
     "Keep the eleven municipal libraries open until 22:00 on weekdays during the exam periods.", "yes"),
    ("Pedestrianise the old town on Sunday mornings",
     "Close the streets of Ciutat Vella to motor traffic on Sundays from 9:00 to 14:00, residents and deliveries "
     "excepted.", "no"),
    ("Plant 500 trees along the paths of the Túria gardens",
     "Plant 500 native trees along the walking and cycling paths of the Túria gardens over the next two winters.",
     "yes"),
    ("Free public transport for students under 18",
     "Make the city buses free for every student under 18 who lives in the city, from the next school year.", "no"),
]
MONTH = 30 * DAY


def leaning(title: str, key: str, choice: str, abstain: bool = False) -> str:
    """How ``key`` votes on ``title``: with the outcome ``choice`` about seven times in ten, otherwise against (or, where
    ``abstain``, sometimes abstaining). Derived from the names, so a re-run votes the same way."""
    n = int(hashlib.sha256(f"{title}:{key}".encode()).hexdigest(), 16) % 10
    if n < 7:
        return choice
    if abstain and n == 9:
        return "abstain"
    return "no" if choice == "yes" else "yes"


def proposals(r: Realm) -> None:
    """The decided proposals first, on the realm's short voting window; then the open one, filed while the window is a
    month long, and the window set back. A proposal keeps the deadline it was filed with."""
    filed = {p["title"] for p in r.call("founder", "proposal_list", {"count": 500}, read=True).get("proposals", [])}
    for title, description, choice in DECIDED:
        if title in filed:
            continue
        made = log("proposals", title, r.call("founder", "proposal_create", {"title": title,
                                                                          "description": description}))
        for key in voters():
            r.call(key, "proposal_vote", {"proposal": made["proposal"], "choice": leaning(title, key, choice)})
    if OPEN_PROPOSAL[0] not in filed:
        log("proposals", "a month to vote", r.call("founder", "governance_update", {"voting_window": MONTH}))
        made = log("proposals", OPEN_PROPOSAL[0], r.call("founder", "proposal_create", {
            "title": OPEN_PROPOSAL[0], "description": OPEN_PROPOSAL[1]}))
        for key in voters()[::2]:  # half have voted so far; the vote stays open until its deadline
            r.call(key, "proposal_vote", {"proposal": made["proposal"],
                                          "choice": leaning(OPEN_PROPOSAL[0], key, "yes", abstain=True)})
        log("proposals", "window back", r.call("founder", "governance_update", {"voting_window": r.voting_window}))


# -- the city on the portal's globe: its 19 districts as zones of the realm, one H3 cell each (resolution 8, about 0.7 km²)
# at the district's centre, approximately. A realm publishes the zones it defined (realms-gos#835), by name, never with
# a member count.

DISTRICTS = [("Ciutat Vella", 39.4753, -0.3768), ("L'Eixample", 39.4655, -0.3700), ("Extramurs", 39.4710, -0.3880),
             ("Campanar", 39.4830, -0.4000), ("La Saïdia", 39.4880, -0.3780), ("El Pla del Real", 39.4790, -0.3600),
             ("L'Olivereta", 39.4690, -0.4050), ("Patraix", 39.4590, -0.3970), ("Jesús", 39.4530, -0.3850),
             ("Quatre Carreres", 39.4500, -0.3650), ("Poblats Marítims", 39.4610, -0.3290),
             ("Camins al Grau", 39.4650, -0.3480), ("Algirós", 39.4750, -0.3480), ("Benimaclet", 39.4870, -0.3600),
             ("Rascanya", 39.4970, -0.3750), ("Benicalap", 39.4960, -0.3970), ("Pobles del Nord", 39.5250, -0.3700),
             ("Pobles de l'Oest", 39.4800, -0.4250), ("Pobles del Sud", 39.3700, -0.3300)]
DISTRICT_RESOLUTION = 8


def territory(r: Realm) -> None:
    """Each district a zone of the realm, so that the realm lands on the portal's globe where València is. Two districts
    whose centres share a cell share it under the first name."""
    try:
        import h3
    except ImportError:
        sys.exit("territory needs the h3 package: pip install 'realms-gos[listings]'")
    taken = set()
    for name, lat, lng in DISTRICTS:
        cell = h3.latlng_to_cell(lat, lng, DISTRICT_RESOLUTION)
        if cell in taken:
            continue
        taken.add(cell)
        log("territory", f"{name} ({cell})", r.call("founder", "zone_define", {"zone": cell, "name": name,
                                                                              "kind": "district"}))


# -- scene 13: what land may be used for, as zones, and parcels that lie in them, each assessed twice (its history).

ZONES = {"russafa-residencial": ("Russafa: residential", "residential"),
         "ciutat-vella-comercial": ("Ciutat Vella: commercial", "commercial"),
         "horta-benimaclet": ("Horta de Benimaclet: agricultural", "agricultural"),
         "parc-turia": ("Túria gardens: green space", "green")}
# (owner key or organization, x, y, width, height, kind, zone, assessed value 2025 and 2026 in whole units, area m²)
PARCELS = [("economy-head", 4, 0, 1, 1, "residential", "russafa-residencial", 182_000, 191_500, 96),
           ("judge-1", 5, 0, 1, 1, "residential", "russafa-residencial", 214_000, 226_000, 118),
           ("infra-head", 6, 0, 2, 1, "residential", "russafa-residencial", 305_000, 318_000, 164),
           ("evaluator", 4, 1, 1, 1, "residential", "russafa-residencial", 168_500, 176_000, 88),
           ("vendor-a", 5, 1, 2, 2, "commercial", "ciutat-vella-comercial", 640_000, 668_000, 410),
           ("vendor-b", 7, 1, 1, 1, "commercial", "ciutat-vella-comercial", 255_000, 262_500, 140),
           ("judge-2", 8, 0, 1, 1, "residential", "russafa-residencial", 199_000, 207_000, 102),
           ("vendor-c", 8, 1, 2, 1, "commercial", "ciutat-vella-comercial", 390_000, 401_000, 225),
           ("appeal-judge", 4, 3, 3, 2, "agricultural", "horta-benimaclet", 96_000, 98_500, 6_400),
           ("procurement-officer", 7, 3, 2, 2, "agricultural", "horta-benimaclet", 71_000, 73_000, 4_100),
           ("founder", 10, 0, 4, 4, "green", "parc-turia", 0, 0, 52_000)]


def land(r: Realm) -> None:
    """The use zones, then each parcel: registered to its owner, assessed for 2025 and again for 2026 by the head of
    Infrastructure, and placed in its zone."""
    for zone, (name, kind) in ZONES.items():
        log("land", name, r.call("founder", "zone_define", {"zone": zone, "name": name, "kind": kind}))
    held = {(x["x"], x["y"]) for x in r.call("founder", "land_list", {"count": 500}, read=True).get("lands", [])}
    for owner, x, y, w, h, kind, zone, v2025, v2026, area in PARCELS:
        if (x, y) in held:
            continue
        made = log("land", f"parcel at {x},{y} for {CAST.get(owner, owner)}", r.call("founder", "land_register", {
            "owner": r.principal(owner), "x": x, "y": y, "width": w, "height": h, "kind": kind}))
        parcel = made.get("land")
        if not parcel:
            continue
        for year, value in (("2025", v2025), ("2026", v2026)):
            log("land", f"{parcel} assessed {year}", r.call("infra-head", "land_assess", {
                "land": parcel, "value": value * UNIT, "area": area, "reference": f"CAT-{year}-{parcel}",
                "legislation": "eu/es/tax: valor catastral"}))
        log("land", f"{parcel} in {zone}", r.call("founder", "land_zone_set", {"land": parcel, "zones": [zone]}))


# -- scene 10: the city's money, in DEMO. One general fund owned by Economy; the 2026 budget; the IBI of Spain's tax
# chapter at a rate inside its range (TRLRHL Art. 72: 0.40-1.10 %, + 0.07 for a capital); bills to the parcel owners,
# some paid; and the first payment of the Russafa lighting contract, charged to its budget line.
#
# The amounts: the user, 2 Dec 2026, "the vault, budget and financial report numbers are not realistic ... too low ...
# check on the internet what order they should be"; 3 Dec, "The Financial Report figures still are too small... check
# realistic figures of Valencia on the internet". València's 2026 budget is 1,250.9 million (valencia.es; elperiodic.com,
# "La Junta de Gobierno aprueba ... 1.250,9 millones"): staff 400 M for 7,215 posts, social services 134.8 M, the EMT bus
# company 93.9 M, waste collection 90.78 M, street cleaning 59.13 M, an IBI forecast of 203 M. The other lines are this
# demo's estimates, so that each side adds up to 1,250.9 M. They fit since GGG 0.3.1 (ggg#79), whose Money goes up to
# 2**128 - 1 base units, and realms-gos takes them with cco/money-range; before, 2**53 - 1 base units (90,071,992 DEMO)
# capped a line and a year's total.
FUND, PERIOD = "GENERAL", "2026"
BUDGET = [("staff", "expense", 400_000_000),
          ("social_services", "expense", 134_822_135),
          ("public_transport", "expense", 93_900_000),
          ("waste_collection", "expense", 90_780_000),
          ("street_cleaning", "expense", 59_130_000),
          ("parks_and_gardens", "expense", 46_500_000),       # estimate
          ("school_maintenance", "expense", 24_800_000),      # estimate
          ("street_lighting", "expense", 21_400_000),         # estimate
          ("debt_service", "expense", 38_000_000),            # estimate
          ("other_services", "expense", 341_567_865),         # the rest of the 1,250.9 M
          # the realm books a tax payment under its invoice's reason, "TaxDeclaration:…", for the IBI too
          ("taxdeclaration", "revenue", 203_000_000),
          ("state_transfers", "revenue", 512_000_000),        # estimate: the State's and the Generalitat's share
          ("other_taxes", "revenue", 214_000_000),            # estimate: vehicles, business activity, works, plusvalía
          ("invoice", "revenue", 321_900_000)]                # estimate: fees, charges and the rest
STAGES = {"staff": (31_000_000, 334_000_000), "social_services": (18_200_000, 96_400_000),
          "public_transport": (0, 86_075_000), "waste_collection": (4_100_000, 83_215_000),
          "street_cleaning": (2_300_000, 54_200_000), "parks_and_gardens": (6_900_000, 31_800_000),
          "school_maintenance": (5_200_000, 14_600_000), "street_lighting": (1_900_000, 16_300_000),
          "debt_service": (0, 38_000_000), "other_services": (42_000_000, 236_000_000)}  # reserved, committed
IBI_RATE = 700_000  # 0.70 %, in hundred-millionths
TREASURY_CASH = 318_000_000  # estimate: a city of this size holds a few months of spending
PAID = ("economy-head", "judge-1", "infra-head", "vendor-a", "judge-2", "evaluator", "vendor-b")  # paid their IBI


def token(r: Realm) -> dict:
    view = r.call("founder", "treasury_view", read=True)
    return next(t for t in view.get("tokens", []) if t["id"] == "DEMO")


def money(r: Realm) -> None:
    now = int(time.time())
    log("money", "general fund", r.call("founder", "fund_create", {"fund": FUND, "name": "General fund",
                                                                   "department": "Economy"}))
    log("money", "payments go to it", r.call("founder", "treasury_configure", {"config": {"source_fund": FUND}}))
    log("money", "fiscal year", r.call("founder", "period_open", {"period": PERIOD, "name": "Fiscal year 2026",
                                                                  "starts_at": now, "ends_at": now + 365 * DAY}))
    budget(r)
    demo = token(r)
    held = r.call("founder", "ledger_balance", {"ledger": demo["ledger"], "of": {"owner": r.backend}},
                  read=True).get("balance", 0)
    if held < TREASURY_CASH * UNIT:
        log("money", "treasury cash", r.call("founder", "ledger_mint", {
            "ledger": demo["ledger"], "to": {"owner": r.backend}, "amount": TREASURY_CASH * UNIT - held}))
    allocation(r)
    tax(r)  # the fund holds only what it received: the IBI comes in before the contract is paid from it
    flows(r)
    russafa = find_tender(r, AWARDED_CALL["title"])
    if russafa and russafa.get("contract"):
        instalment(r, russafa)


# The year so far in the books, so that the financial reports show a city's figures (the user, 3 Dec 2026: "The
# Financial Report figures still are too small"). The reports read the realm's own ledger entries, which come from paid
# invoices and transfers, so the first three quarters of 2026 are booked as quarterly totals: money in from the bodies
# that pay the city (an invoice each, its reason naming the budget line it is booked under), money out to the ones it
# pays (a transfer each, charged to its budget line, within the money committed on it). The bodies are named as what
# they stand for, totals of many payers and payees, not real accounts. Amounts: what came in or went out in the three
# quarters, in DEMO, about three quarters of each line's year.
FLOW_QUARTERS = ("2026-Q1", "2026-Q2", "2026-Q3")
FLOW_OPENING = ("remanent-2025", "Cash carried over from 2025 (romanent de tresoreria)", "romanent", 330_000_000)
FLOW_IN = [  # (organization, name, budget line booked under, received in the three quarters)
    ("recaptacio-ibi", "Property tax (IBI) collected from the city's other parcels", "taxdeclaration", 152_250_000),
    ("govern-espanya", "Government of Spain: the city's share of state taxes", "state_transfers", 384_000_000),
    ("recaptacio-municipal", "Municipal tax office: vehicle, business, works and plusvalía taxes", "other_taxes",
     160_500_000),
    ("taxes-i-preus", "Fees and charges: permits, services and the rest", "invoice", 241_400_000)]
FLOW_OUT = [  # (organization, name, budget line charged, paid in the three quarters)
    ("nomina-municipal", "Municipal payroll (7,215 posts)", "staff", 300_000_000),
    ("serveis-socials", "Social services providers", "social_services", 72_300_000),
    ("emt-valencia", "EMT València, the bus company", "public_transport", 70_425_000),
    ("recollida-residus", "Waste collection contract", "waste_collection", 68_085_000),
    ("neteja-viaria", "Street cleaning contract", "street_cleaning", 44_347_500),
    ("deute-municipal", "Municipal debt: interest and repayments", "debt_service", 28_500_000),
    ("proveidors", "Other suppliers", "other_services", 177_000_000)]


def flows(r: Realm) -> None:
    """Each quarter of FLOW_QUARTERS: an invoice to each FLOW_IN body for a third of what it paid, paid on the ledger
    and checked, and a committed transfer of a third of what went to each FLOW_OUT body; then an interim financial
    report of the period. What an earlier run booked (the setup's own state, ``flows``) is not booked again."""
    demo, done = token(r), set(r.state.get("flows", []))
    before = set(done)

    def booked(key):
        done.add(key)
        r.save("flows", sorted(done))

    orgs = {o["id"] for o in r.call("founder", "organization_list", {"count": 500}, read=True).get("organizations", [])}
    for org, name, *_ in [FLOW_OPENING] + FLOW_IN + FLOW_OUT:
        if org in orgs:
            continue
        log("flows", name, r.call("founder", "organization_register", {"organization": org, "description": name,
                                                                         "kind": "other"}))
        log("flows", f"{org} is paid in DEMO", r.call("founder", "payment_account_add", {
            "organization": org, "network": "ICP", "address": r.principal(f"company:{org}"), "symbol": "DEMO",
            "label": name}))
    def bill(org, name, reason, amount, key):
        made = log("flows", name, r.call("economy-head", "invoice_create", {
            "payer": f"Organization:{org}", "amount": amount, "reason": reason,
            "items": [{"concept": name, "amount": amount}]}))
        if not made.get("invoice"):
            return
        r.call("founder", "ledger_mint", {"ledger": demo["ledger"], "to": {"owner": r.principal("founder")},
                                          "amount": amount + demo["fee"]})
        r.call("founder", "ledger_transfer", {"ledger": demo["ledger"], "to": made["pay_to"], "amount": amount})
        checked = log("flows", f"{org} paid {made['invoice']}", r.call("founder", "invoice_check", {
            "invoice": made["invoice"]}))
        if checked.get("status") == "paid":
            booked(key)

    org, name, line, total = FLOW_OPENING
    if f"in:{org}" not in done:  # the year opens with what 2025 left, before its quarters
        bill(org, name, f"{line.capitalize()}:{org}", total * UNIT, f"in:{org}")
    for quarter in FLOW_QUARTERS:
        for org, name, line, total in FLOW_IN:
            key = f"in:{org}:{quarter}"
            if key in done:
                continue
            bill(org, f"{name}, {quarter}", f"{line.capitalize()}:{org}-{quarter}", total // 3 * UNIT, key)
        for org, name, line, total in FLOW_OUT:
            key = f"out:{org}:{quarter}"
            if key in done:
                continue
            made = log("flows", f"{name}, {quarter}", r.call("economy-head", "transfer_create", {
                "fund": FUND, "to": org, "amount": total // 3 * UNIT, "category": line, "committed": True,
                "description": f"{name}, {quarter}"}))
            if made.get("ok"):
                booked(key)
    if "report" not in done or done != before:  # a new interim report supersedes the last one
        done.discard("report")
        made = log("flows", "interim financial report", r.call("economy-head", "report_issue", {
            "period": PERIOD, "kind": "interim"}))
        if made.get("report"):
            booked("report")


def budget_lines(r: Realm) -> dict:
    books = r.call("founder", "budget_view", {"period": PERIOD}, read=True)
    return {b["category"]: b for f in books.get("funds", []) if f["id"] == FUND for b in f.get("budgets", [])}


def budget(r: Realm) -> None:
    """The 2026 budget as ``BUDGET`` and ``STAGES`` have it: lines it lacks are drafted and adopted, a line planned
    otherwise is amended, and each expense line's reserved and committed money is moved to its stage. So a realm set up
    with the earlier, smaller figures takes these on a re-run."""
    lines = budget_lines(r)
    missing = [(c, k, p) for c, k, p in BUDGET if c not in lines]
    for category, kind, planned in missing:
        log("money", f"draft {category}", r.call("economy-head", "budget_draft", {
            "fund": FUND, "period": PERIOD, "category": category, "kind": kind, "planned": planned * UNIT}))
    if missing:
        log("money", "budget adopted", r.call("economy-head", "budget_propose", {"period": PERIOD, "fund": FUND}))
    for category, _, planned in BUDGET:
        line = lines.get(category)
        if line and line["planned"] != planned * UNIT:
            log("money", f"{category} amended to {planned:,}", r.call("economy-head", "budget_amend", {
                "budget": line["id"], "planned": planned * UNIT}))
    lines = budget_lines(r)
    for category, (reserved, committed) in STAGES.items():
        line = lines[category]
        more_committed = committed * UNIT - line["committed"]
        more_reserved = reserved * UNIT - line["reserved"]
        if more_reserved + more_committed:  # reserve first what is to be committed, then commit it from the reserve
            log("money", f"{category} reserved", r.call("economy-head", "budget_stage", {
                "budget": line["id"], "reserve": more_reserved + more_committed}))
        if more_committed:
            log("money", f"{category} committed", r.call("economy-head", "budget_stage", {
                "budget": line["id"], "reserve": -more_committed, "commit": more_committed}))


def instalment(r: Realm, tender: dict) -> None:
    """The first payment of the Russafa lighting contract, to the company whose bid won. Until 28 Nov 2026 the setup
    paid the winning bid's id, which no ledger account answers to: the ledger refused it, and the transfer stayed
    pending. A pending one (the ledger refused it) is reverted and paid again."""
    company = next(b["vendor"] for b in tender["bids"] if b["id"] == tender["winner"])
    paid = [t for t in r.call("founder", "transfer_list", {"count": 50}, read=True).get("transfers", [])
            if t.get("contract") == tender["contract"]]
    for t in paid:
        if t["status"] == "pending":
            log("money", f"{t['id']} reverted: the ledger refused it", r.call("founder", "transfer_revert", {
                "transfer": t["id"], "reason": "paid to the bid, not to the company"}))
    if any(t["status"] not in ("pending", "failed", "cancelled") for t in paid):
        return
    # Monthly: 81,900 over two years, the contract one neighbourhood's lighting is.
    log("money", "Russafa lighting, first instalment", r.call("economy-head", "transfer_create", {
        "fund": FUND, "to": company, "amount": 3_412 * UNIT, "category": "street_lighting",
        "contract": tender["contract"], "committed": True,
        "description": "Maintenance of public lighting in Russafa: first monthly instalment"}))


# 8 % and 2 %: at a city's scale the general fund pays almost everything (30 % and 10 % until 3 Dec 2026, when the
# year's flows came in and the general fund could not pay its own lines)
SPLIT = {"WORKS": ("Public works fund", "Infrastructure", 8_000_000), "COURTS": ("Courts fund", "Justice", 2_000_000)}


def allocation(r: Realm) -> None:
    """How the city's income is split: a fund for public works and one for the courts, each owned by its department,
    take 8 % and 2 % of what is paid into the general fund; the rest stays in it. Applied as payments arrive. An
    adopted rule with other shares is replaced by one with these."""
    for fund, (name, dept, _) in SPLIT.items():
        log("money", name, r.call("founder", "fund_create", {"fund": fund, "name": name, "department": dept}))
    view = r.call("founder", "budget_view", read=True)
    rules = [f["rule"] for f in view.get("funds", []) if f.get("rule")]
    shares = {x.get("fund"): x.get("share") for rule in rules if isinstance(rule, dict) for x in rule.get("rules", [])}
    if not rules or shares != {fund: share for fund, (_, _, share) in SPLIT.items()}:
        draft = log("money", "allocation drafted", r.call("economy-head", "allocation_rule_draft", {
            "source_fund": FUND, "rules": [{"fund": fund, "share": share} for fund, (_, _, share) in SPLIT.items()]}))
        log("money", "allocation adopted", r.call("economy-head", "allocation_rule_propose", {"rule": draft.get("rule")}))
    log("money", "allocated as payments arrive", r.call("founder", "treasury_configure", {
        "config": {"source_fund": FUND, "auto_allocate": True}}))


def tax(r: Realm) -> None:
    """The IBI policy, adopted; the parcels' owners billed for 2026; some of them paying."""
    view = r.call("founder", "tax_policy_view", read=True)
    if not view.get("policy"):
        draft = log("money", "IBI drafted", r.call("founder", "tax_policy_draft", {
            "description": "Impost sobre béns immobles (IBI), on the assessed value of each urban parcel",
            "taxes": [{"code": "ibi_urban", "kind": "tax", "subject": "Land", "rate": IBI_RATE}],
            "document": {"text": "Every owner of an urban parcel owes each year 0.70 % of its assessed value, as Spain's "
                                 "TRLRHL lets a city set it; large families have the bonus of València's own layer.",
                         "symbol": "DEMO"}}))
        log("money", "IBI adopted", r.call("founder", "tax_policy_propose", {"policy": draft.get("policy")}))
    out = log("money", "IBI billed", r.call("economy-head", "tax_assess", {"period": PERIOD}))
    while out.get("next"):
        out = r.call("economy-head", "tax_assess", {"period": PERIOD, "from": out["next"]})
    demo = token(r)
    for key in PAID:
        for invoice in r.call(key, "my_invoices", {"count": 20}, read=True).get("invoices", []):
            if invoice["status"] not in ("pending", "overdue"):
                continue
            r.call("founder", "ledger_mint", {"ledger": demo["ledger"], "to": {"owner": r.principal(key)},
                                              "amount": invoice["amount"] + demo["fee"]})
            r.call(key, "ledger_transfer", {"ledger": demo["ledger"], "to": invoice["pay_to"],
                                            "amount": invoice["amount"]})
            log("money", f"{CAST[key]} paid {invoice['id']}", r.call(key, "invoice_check", {"invoice": invoice["id"]}))


# -- scene 12: the city's courts, run by Justice, and cases between residents decided at first instance, one appealed.
# A case's title is plain text; its description is encrypted in the browser, so these cases (filed by the setup) have
# none, and the member's own case is filed on screen.

COURTS = {"first": ("Court of First Instance", "first_instance"), "appeal": ("Court of Appeal", "appellate")}
BENCH = {"judge-1": "first", "judge-2": "first", "appeal-judge": "appeal"}
CASES = [  # (claimant resident, respondent resident, title, decision, appealed by the losing side)
    (3, 7, "Water damage from the flat above", "The respondent pays for the repair of the ceiling.", False),
    (11, 15, "Unpaid rent for a commercial premises", "The respondent pays the three months owed.", True),
    (18, 2, "Boundary wall between two allotments", "The wall stays; the costs are shared.", False),
]

# The rest of the docket (the user, 3 Dec 2026, reviewing v16: "The Justice extension shows only 3 cases... there
# should be hundreds"): everyday disputes between residents, each on a street of the city, at the stage a city's courts
# would have them: 40 % filed and waiting, 20 % accepted and assigned, 30 % decided, 10 % decided and appealed.
DOCKET = [  # (title, decision)
    ("Noise from a bar terrace after midnight", "The bar closes its terrace at 23:00 on weekdays."),
    ("Deposit not returned at the end of a lease", "The landlord returns the deposit, less the cleaning bill."),
    ("Damage to a parked car in a shared garage", "The respondent pays for the repair."),
    ("Unpaid invoice for plumbing work", "The respondent pays the invoice within 30 days."),
    ("Tree roots lifting a neighbour's patio", "The tree stays; its roots are cut back at the respondent's cost."),
    ("Community fees owed to the building", "The respondent pays the fees owed, in three instalments."),
    ("Faulty washing machine not replaced by the seller", "The seller replaces the machine."),
    ("Dog barking at night", "The claim is dismissed: the noise stayed within the limits."),
    ("Scaffolding left in a shared courtyard", "The scaffolding goes within two weeks."),
    ("Unpaid wages for a summer job", "The respondent pays the wages owed."),
    ("Furniture delivered three months late", "The seller refunds a fifth of the price."),
    ("Leak from a rooftop terrace", "The owner of the terrace pays for the waterproofing."),
    ("Disputed water meter readings", "The bill is recalculated on the average of the last two years."),
    ("A parking space sold twice", "The first sale stands; the second buyer is refunded."),
    ("Venue deposit kept after a cancelled wedding", "Half of the deposit is returned."),
    ("Kitchen renovation left unfinished", "The builder finishes the work or returns the advance."),
    ("Bicycle taken from a locked storage room", "The claim is dismissed for lack of evidence."),
    ("Smoke from a neighbour's barbecue", "Barbecues on the balcony are not allowed by the building's rules."),
    ("Gym membership not cancelled when asked", "The gym refunds the fees charged after the request."),
    ("Shared wall cracked by building works", "The respondent repairs the wall."),
    ("Rent raised above the agreed index", "The rent goes back to the agreed index."),
    ("Air conditioner dripping onto a balcony below", "The unit gets a drain within a month."),
    ("Loan between friends not paid back", "The respondent pays the loan back in six months."),
    ("Car repair that did not fix the fault", "The garage repairs the car again at no cost."),
    ("Holiday flat not as advertised", "The host refunds two nights."),
    ("Music lessons paid for and not given", "The respondent refunds the lessons not given."),
    ("Mirror broken by a moving company", "The company pays for a new mirror."),
    ("Satellite dish on a listed façade", "The dish moves to the roof."),
    ("Irrigation turn in an orchard not respected", "The turns are kept as the irrigation community set them."),
    ("Falla stall blocking a shop entrance", "The stall moves to the side of the entrance."),
    ("Unpaid bill for a private dinner", "The respondent pays the bill."),
    ("Second-hand scooter sold with a hidden fault", "The sale is undone and the price returned."),
]
STREETS = ["Carrer de Cuba", "Carrer de Sueca", "Carrer de la Reina", "Avinguda del Port", "Carrer de Sant Vicent",
           "Carrer de Russafa", "Carrer del Doctor Sumsi", "Avinguda de Blasco Ibáñez", "Carrer de Benimaclet",
           "Carrer de Quart", "Carrer de Cavanilles", "Avinguda de Peris i Valero"]
DOCKET_SIZE = 240
DOCKET_STAGES = ("filed",) * 4 + ("accepted",) * 2 + ("decided",) * 3 + ("appealed",)


def docket() -> list:
    """Every case the setup files: CASES (the three the camera opens), then DOCKET_SIZE more, the same on every run.
    Each is (claimant, respondent, title, decision, stage)."""
    rng = random.Random(46250)
    out = [(c, r, title, decision, "appealed" if appealed else "decided") for c, r, title, decision, appealed in CASES]
    for i in range(DOCKET_SIZE):
        title, decision = DOCKET[i % len(DOCKET)]
        claimant, respondent = rng.sample(range(len(RESIDENTS)), 2)
        out.append((claimant, respondent, f"{title}, {STREETS[i // len(DOCKET) % len(STREETS)]}", decision,
                    DOCKET_STAGES[rng.randrange(len(DOCKET_STAGES))]))
    return out


def courts(r: Realm) -> dict:
    """{'first': court id, 'appeal': court id}, made unless the setup made them already. The realm lists no courts, so
    the setup keeps their ids in its own state."""
    ids = r.state.get("courts", {})
    for key in ("appeal", "first"):
        if key in ids:
            continue
        name, level = COURTS[key]
        args = {"name": name, "operator": "Department:Justice", "level": level}
        if key == "first":
            args["parent"] = ids["appeal"]
        ids[key] = log("justice", name, r.call("founder", "court_create", args))["court"]
        r.save("courts", ids)
    return ids


def justice(r: Realm) -> None:
    """The bench, then each case taken as far as it should go from wherever it stands, so a re-run finishes a case
    that an earlier run left half way."""
    ids = courts(r)
    judges = r.state.get("judges", {})
    for key, court in BENCH.items():
        if key not in judges:
            judges[key] = log("justice", f"{CAST[key]} sits at the {COURTS[court][0]}", r.call(
                "founder", "judge_appoint", {"user": r.principal(key), "court": ids[court]})).get("judge")
            r.save("judges", judges)
    # The founder may list every dispute (dispute_list_all) but read only its own (dispute_get: "D-1 is not your
    # dispute"), so the disputes are found in the list, read once, page by page; one filed now is known by the id
    # dispute_file returns.
    filed, start = {}, None
    while True:
        page = r.call("founder", "dispute_list_all", {"count": 500, **({"from": start} if start else {})}, read=True)
        filed.update({d["title"]: d for d in page.get("disputes", [])})
        start = page.get("next")
        if not start:
            break
    for claimant, respondent, title, decision, stage in docket():
        claimant, respondent = f"resident-{claimant}", f"resident-{respondent}"
        if title not in filed:
            made = log("justice", title, r.call(claimant, "dispute_file", {"title": title, "respondent": r.principal(respondent)}))
            filed[title] = {"id": made.get("dispute"), "status": "filed"}
        dispute = filed[title]
        if dispute.get("status") != "filed" or stage == "filed" or not dispute.get("id"):
            continue  # accepted (or rejected) by an earlier run, or left waiting: its case went on from there
        case = log("justice", "accepted", r.call("judge-1", "dispute_accept", {
            "dispute": dispute["id"], "court": ids["first"]})).get("case")
        log("justice", "assigned", r.call("judge-1", "case_assign", {"case": case, "judge": judges["judge-2"]}))
        if stage == "accepted":
            continue
        verdict = log("justice", "verdict drafted", r.call("judge-2", "verdict_draft", {
            "case": case, "decision": decision})).get("verdict")
        log("justice", "verdict issued", r.call("judge-2", "verdict_issue", {"verdict": verdict}))
        if stage == "appealed":
            log("justice", "appealed", r.call(respondent, "appeal_file", {"verdict": verdict}))


# -- the people the camera follows: identities made in the browser, who join the capital with these invites. The
# invite seats staff in their department; the citizen joins as a member. Locally, Internet Identity is the test build
# and asks for a seed index; on the IC the citizen is the demo recording identity (~/.config/ssc-demo-recording).

BROWSER = {  # role: (local II seed index, name, profile, department, seat title)
    "citizen": (6, "Jose Demo", "member", "", ""),  # Noelia Giner (2) until 30 Nov 2026: the user renamed the member
    "economy": (3, "Ricard Mas", "admin", "Economy", "Treasurer"),
    "justice": (4, "Sílvia Tormo", "member", "Justice", "Court clerk"),
    "infrastructure": (5, "Òscar Beltran", "member", "Infrastructure", "Planning officer"),
}


def invites(r: Realm) -> None:
    """A seat and a one-use invite for each person the camera follows, and the join link that keeps them in the
    capital."""
    for role, (_, name, profile, dept, title) in BROWSER.items():
        # The citizen's invite is kept by name: a new person needs a new code (Noelia Giner's was spent on 29 Nov).
        code = r.kept.invite(name if role == "citizen" else role, short=role == "citizen")
        args = {"code": code, "profile": profile, "max_uses": 1}
        if dept:
            position = f"{dept.lower()}-{role}-browser"
            log("invites", f"{title} seat", r.call("founder", "position_create", {
                "department": dept, "position": position, "title": title, "profile": f"{dept.lower()}_officer"}))
            args.update(department=dept, position=position)
        made = r.call("founder", "invite_create", args)
        if "taken" in str(made.get("error", "")):  # made by an earlier run: say whether it can still be used
            ids = {i["id"]: i for i in r.call("founder", "invite_list", {"count": 500}, read=True).get("invites", [])}
            kept = ids.get(hashlib.sha256(code.strip().upper().encode()).hexdigest(), {})
            used = int(kept.get("uses", 0)) >= int(kept.get("max_uses", 1))
            made = {"ok": not used and not kept.get("revoked"),
                    "error": "its one use is spent" if used else "revoked"}
        log("invites", f"{name}: invite kept in {r.kept.path.name}", made)
    print(f"  invites: join at {r.where.frontend_url}/join?quarter={r.backend}", flush=True)


def joined(r: Realm, name: str) -> str:
    """The principal of the member called ``name`` (they set it when they joined)."""
    users = r.call("founder", "user_list", {"count": 500}, read=True).get("users", [])
    found = [u["id"] for u in users if (u.get("nickname") or "").strip() == name]
    if len(found) != 1:
        sys.exit(f"{len(found)} members of the capital are called {name}: join first, once, at the capital")
    return found[0]


def member(r: Realm, name: str = BROWSER["citizen"][1]) -> None:
    """What the citizen's own screens show, once they have joined: a parcel and its IBI bill, the waste collection fee,
    some DEMO to pay with, and two messages from the city."""
    who = joined(r, name)
    lands = r.call("founder", "land_list", {"count": 500}, read=True).get("lands", [])
    owned = [x for x in lands if x["owner"] == f"User:{who}"]
    if not owned:
        held = {(x["x"] + dx, x["y"] + dy) for x in lands for dx in range(x["width"]) for dy in range(x["height"])}
        x, y = next((x, y) for y in (2, 0, 1, 5) for x in range(4, 30) if (x, y) not in held)  # beside the cast's
        parcel = log("member", "a flat in Russafa", r.call("founder", "land_register", {
            "owner": who, "x": x, "y": y, "width": 1, "height": 1, "kind": "residential"})).get("land")
        if not parcel:
            sys.exit("member: the flat was not registered")
        log("member", "assessed", r.call("infra-head", "land_assess", {
            "land": parcel, "value": 176_400 * UNIT, "area": 84, "reference": f"CAT-2026-{parcel}",
            "legislation": "eu/es/tax: valor catastral"}))
        log("member", "zoned", r.call("founder", "land_zone_set", {"land": parcel, "zones": ["russafa-residencial"]}))
        log("member", "IBI billed", r.call("economy-head", "tax_assess", {"period": PERIOD}))
    seeded = r.state.get("members", {}).get(who, {})
    # Their picture is theirs to set (realms-gos#842: user_edit only removes one), and this setup cannot sign as them,
    # an Internet Identity user: the capture sets it in Settings, signed in as them (capture.py ``set_picture``).
    if not seeded.get("waste_fee"):
        out = log("member", "waste collection fee", r.call("economy-head", "invoice_create", {
            "payer": who, "amount": 86 * UNIT, "reason": "Waste collection fee 2026",
            "items": [{"concept": "Waste collection, one household", "amount": 86 * UNIT}]}))
        seeded["waste_fee"], seeded["pay_to"] = out.get("invoice"), out.get("pay_to")
    if not seeded.get("purse"):  # her wallet: the realm has no in-app payment, a member pays from a wallet of their own
        demo = token(r)
        log("member", "DEMO in their wallet", r.call("founder", "ledger_mint", {
            "ledger": demo["ledger"], "to": {"owner": r.principal(f"wallet:{who}")}, "amount": 400 * UNIT}))
        seeded["purse"] = 400
    r.save("members", {**r.state.get("members", {}), who: seeded})
    if seeded.get("messages"):
        return
    sent = []
    for sender, title, body in [
            ("economy-head", "Your IBI bill for 2026",
             "Your property tax for 2026 is ready in My dashboard. It is 0.70 % of your flat's assessed value."),
            ("infra-head", "Works in your street",
             "From 2 December the pavements of your street are renewed; access to the buildings stays open.")]:
        sent.append(log("member", title, r.call(sender, "notification_send", {"recipient": f"User:{who}",
                                                                              "title": title, "body": body})))
    if all(out.get("ok") for out in sent):
        r.save("members", {**r.state["members"], who: {**seeded, "messages": True}})


def pay(r: Realm, name: str = BROWSER["citizen"][1]) -> None:
    """The member pays the waste collection fee from their own wallet: an ICRC-1 transfer of DEMO to the invoice's
    account, signed by the wallet's key, made once (kept as ``transferred``: a check that comes too soon must not pay
    twice). Then the realm checks the invoice, as the dashboard's Refresh would, until it reads paid, so the dashboard
    shows it paid beside the IBI bill still open."""
    who = joined(r, name)
    seeded = r.state["members"][who]
    fee = seeded["waste_fee"]

    def checked():
        return r.call("founder", "invoice_refresh", {"invoice": fee}).get("invoices", {}).get(fee)

    status = checked()
    if status != "paid" and not seeded.get("transferred"):
        out = log("pay", f"{name} pays {fee} from their wallet", r.call(f"wallet:{who}", "ledger_transfer", {
            "ledger": token(r)["ledger"], "to": seeded["pay_to"], "amount": 86 * UNIT}))
        if out.get("ok"):
            seeded["transferred"] = True
            r.save("members", {**r.state["members"], who: seeded})
    for _ in range(12):
        if status == "paid":
            break
        time.sleep(POLL)
        status = checked()
    print(f"  pay: {fee} {status}", flush=True)


# -- scene 3: a little of the city's life each day until filming, so its activity is not one day's spike. At most once
# a day (``daily``): curated topics only, decided the same day on the short voting window, and a few more votes on
# the open proposal.

DAILY_TOPICS = [
    ("Water fountains in the Benimaclet market square", "Install two drinking fountains in the market square.", "yes"),
    ("Longer opening hours for the Russafa sports centre", "Open the sports centre until 23:00 on weekdays.", "yes"),
    ("Bicycle parking at every primary school", "Install covered bicycle racks at each public primary school.", "yes"),
    ("A second weekly market in Ciutat Vella", "Hold a Saturday food market in the old town's main square.", "no"),
    ("Quiet hours for terraces after 23:00", "Close bar and café terraces at 23:00 from Sunday to Thursday.", "no"),
    ("Free entry to municipal museums on Sundays", "Make the city's museums free every Sunday morning.", "yes"),
    ("Restore the benches of the Túria gardens", "Repair or replace the 140 wooden benches along the gardens.", "yes"),
    ("Online appointments for the civil registry", "Let residents book registry appointments online.", "yes"),
    ("Shade trees for bus stops without shelter", "Plant a shade tree at each bus stop that has no shelter.", "no"),
    ("A reading club in every municipal library", "Start a monthly reading club in each library, open to all.", "yes"),
]


def daily(r: Realm) -> None:
    day = time.strftime("%Y-%m-%d")
    if r.state.get("daily", {}).get(day):
        print(f"  daily: {day} done already", flush=True)
        return
    done = len(r.state.get("daily", {}))
    title, description, choice = DAILY_TOPICS[done % len(DAILY_TOPICS)]
    made = log("daily", title, r.call("founder", "proposal_create", {"title": title, "description": description}))
    for key in voters():
        r.call(key, "proposal_vote", {"proposal": made.get("proposal"), "choice": leaning(title, key, choice)})
    open_one = next((p for p in r.call("founder", "proposal_list", {"status": "voting", "count": 100},
                                       read=True).get("proposals", []) if p["title"] == OPEN_PROPOSAL[0]), None)
    if open_one:  # three more residents make up their minds, never all of them: the vote stays open
        for key in voters()[1::2][done * 3:done * 3 + 3]:
            r.call(key, "proposal_vote", {"proposal": open_one["id"],
                                          "choice": leaning(OPEN_PROPOSAL[0], key, "yes", abstain=True)})
    r.save("daily", {**r.state.get("daily", {}), day: title})
    listing(r)


def listing(r: Realm) -> None:
    """The portal's globe shows the members the realm last published: at launch, then once a day. Told the registry
    again, it publishes now (api/listing.py)."""
    log("listing", "published to the registry", r.call("founder", "realm_register", {"registry": r.where.registry}))
    numbers = r.call("founder", "realm_numbers", read=True)
    print(f"  listing: {numbers.get('members', 0):,} members, {numbers.get('proposals', 0)} proposals, "
          f"{numbers.get('votes', 0)} votes", flush=True)


# AI-simulated residents (geister's swarm) as members of València, so that the film can show them at work (the user,
# 2 Dec 2026: "#42, #43 should be screenshots of geister dashboard ... with agents as users of Valencia realm"). Residents
# only (geister#8): geister's administration invites them and builds nothing of its own (its courts, fund, dues and
# wages), and their proposals carry no action. Only the calm personas: they vote, declare and now and then ask, but file
# no disputes and appeal nothing, so the courts, tenders and lists the camera films stay as the setup made them.
SWARM_POPULATION = {"compliant": 18, "apathetic": 12}
SWARM_DAY = 60  # seconds of the wall clock a simulated day lasts
# The quarters' residents in the swarm (geister#9's roster): all of them its agents, this many picked anew each day to act
# in their quarter, by this many threads (the user, 4 Dec 2026: "the geister footage doesnt show 850k agents ... and
# actually it should (not running simultaneosly ofc)").
# 24 quarters at once: each is a canister of its own, and the offices' first days take a few thousand calls (4 Dec 2026)
SWARM_DAILY, SWARM_WORKERS = 500, 24


# Each quarter's office (geister#9's RosterLife, geister.office): one of its residents, the roster's first member there,
# is the quarter's administrator, so that its residents find an income tax to declare, a desk for licences and
# petitions, invoices to pay and a court with judges from among them (the user, 4 Dec 2026: "yes, add tax declarations
# and licences for residents, and paying invoices, and disputes and appeals"). A quarter the realm grew answers only to
# its controllers, its capital and the GaaS multisig, and no operation of the capital's makes someone a quarter's
# administrator; so on a local mundus the multisig, whose only signer is the mundus' key, has each quarter run one line
# in its controller's shell: the admin profile for the clerk. Everything else the clerk does through the realm's
# operations, in the swarm. A quarter's root department decides alone, so its office needs no vote.
APPOINT = """from ggg import User, UserProfile
from api.members import give, has
u, a = User[{clerk!r}], UserProfile["admin"]
print("missing" if u is None or a is None else "had" if has(u, a) else (give(u, a) or "given"))
"""


def offices(r: Realm) -> None:
    """Make the roster's first member of each quarter its administrator, where they are not yet (local only)."""
    from geister.identity import identity
    from geister.transport import AgentTransport

    if not isinstance(r.where, Local):
        sys.exit("offices: on the IC no key of the setup's controls the quarters; not yet")
    residents = roster(r)
    rows = sorted((q for q in r.call("founder", "quarter_directory", read=True)["quarters"] if not q.get("capital")),
                  key=lambda q: q.get("index", 0))
    for k, q in enumerate(rows):
        name = residents.name(k * r.capacity)
        clerk, key = residents.principal(k * r.capacity), identity(SEED, name)
        as_clerk = AgentTransport(r.where.url, q["id"], lambda _, key=key: key)
        def admin() -> bool:  # treasury_view needs treasury.view, which only the administration holds in a quarter
            return bool(as_clerk.call(clerk, "treasury_view", {}, read=True).get("ok"))
        if admin():
            continue
        r.where.controller_shell(q["id"], APPOINT.format(clerk=clerk))
        if not admin():
            sys.exit(f"offices: {q['name']}: {name} is not its administrator after the multisig's call")
        print(f"  offices: {q['name']}: {name} runs its office", flush=True)
    print(f"  offices: {len(rows)} quarters have one", flush=True)


def swarm(r: Realm, days: str = "3") -> None:
    """Run the swarm in València for ``days`` simulated days (``SWARM_DAY`` seconds each), then stop it; its agents stay
    members. Its config and state are kept beside the key file (``valencia-swarm-<place>``), so a second run goes on
    where the first stopped, and ``geister swarm dashboard --config <dir>/swarm.yaml --dir <dir>/.swarm`` shows it.
    The swarm's administration (its invites) is the key of (``SEED``, "founder"), València's founder on a local mundus
    only: on the IC the founder is a YubiKey, so this step is local until an administrator key is given to it."""
    import yaml

    if not isinstance(r.where, Local):
        sys.exit("swarm: the IC needs an administrator key for geister (admin_pem); not yet")
    home = KEPT / f"valencia-swarm-{r.where.place}"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = home / "swarm.yaml"
    residents = roster(r)
    offices(r)
    demo = token(r)  # the quarters take the city's currency: their offices register it
    currency = {"symbol": demo["id"], "ledger": demo["ledger"], "decimals": int(demo.get("decimals", 0)),
                "fee": int(demo.get("fee", 0))}
    config.write_text(yaml.safe_dump({"url": r.where.url, "day_seconds": SWARM_DAY, "realms": [
        {"name": REALM, "canister": r.backend, "seed": SEED, "population": SWARM_POPULATION,
         "residents_only": True,  # geister#8: they live in València, they do not run it
         "roster": {"size": residents.size, "per_quarter": residents.per_quarter, "mix": ROSTER_MIX,
                    "daily": SWARM_DAILY, "workers": SWARM_WORKERS, "offices": {"token": currency}}}]},
                                     sort_keys=False))
    geister = [str(Path(sys.executable).parent / "geister")]
    where = ["--config", str(config), "--dir", str(home / ".swarm")]
    print(f"  swarm: {sum(SWARM_POPULATION.values())} agents in the capital and {residents.size:,} in the quarters "
          f"({SWARM_DAILY} a day) for {days} days of {SWARM_DAY} s", flush=True)
    # An agent's proposal may carry an action (a new voting threshold, a district), which passes within the realm's
    # voting window of minutes: the first run (2 Dec 2026) defined a "Harbour district" in València. So proposals get a
    # month while the swarm runs, and what the agents filed is withdrawn before the window comes back.
    r.govern("swarm", "a month to vote while the swarm runs", "governance_update", {"voting_window": MONTH})
    try:
        subprocess.run(geister + ["swarm", "start"] + where, check=True)
        try:
            time.sleep(int(days) * SWARM_DAY)
        finally:
            subprocess.run(geister + ["swarm", "stop"] + where, check=False)
        agents = {}
        for line in subprocess.run(geister + ["agent", "ls"] + where, capture_output=True, text=True).stdout.splitlines():
            cols = line.split()
            if len(cols) >= 4 and cols[0] == REALM:
                agents[cols[3]] = cols[1]
        for p in r.call("founder", "proposal_list", {"status": "voting", "count": 100}, read=True).get("proposals", []):
            if p.get("proposer") in agents:
                out = subprocess.run(geister + ["agent", "act", agents[p["proposer"]], "proposal_withdraw",
                                                json.dumps({"proposal": p["id"]})] + where, capture_output=True, text=True)
                print(f"  swarm: {p['id']} ({p['title']}) withdrawn by {agents[p['proposer']]}: "
                      f"{'ok' if out.returncode == 0 else out.stderr.strip()[-200:]}", flush=True)
    finally:
        r.govern("swarm", f"voting window back to {r.voting_window} s", "governance_update",
                 {"voting_window": r.voting_window})
    print(subprocess.run(geister + ["swarm", "status"] + where, capture_output=True, text=True).stdout, flush=True)
    print(f"  swarm: the dashboard: {' '.join(geister)} swarm dashboard {' '.join(where)}", flush=True)


# Population before the proposals: the voting screen lists the newest first, so the city's own topics come above the
# realm's "Add Quarter" proposals.
CAMERA_EXTENSION = "hello_world"  # #72, the user, 3 Dec 2026: "just install the Hello World extension and run it after
# intsallation so the viewer see that it works"


def install_votes(r: Realm) -> None:
    """#71-72 on camera: an administrator installs an extension from the Package Manager, which files a proposal; then
    the cast and the residents vote for every open ``extension_install`` proposal, and this waits until the realm has
    installed it (at most 3 minutes)."""
    open_ = [p for p in r.call("founder", "proposal_list", {"status": "voting", "count": 100}, read=True)
             .get("proposals", []) if (p.get("action") or {}).get("op") == "extension_install"]
    if not open_:
        print("  install-votes: no extension_install proposal is open", flush=True)
        return
    for p in open_:
        for key in voters():
            r.call(key, "proposal_vote", {"proposal": p["id"], "choice": "yes"})
        got = r.call("founder", "proposal_get", {"proposal": p["id"]}, read=True).get("proposal", {})
        log("install-votes", f"{p['id']} {p.get('title', '')}", {"ok": True, "status": got.get("status")})
    end = time.time() + 180
    while time.time() < end:
        have = {e["id"] for e in r.call("founder", "extension_list", {"count": 500}, read=True).get("extensions", [])}
        if CAMERA_EXTENSION in have:
            print(f"  install-votes: {CAMERA_EXTENSION} installed", flush=True)
            return
        time.sleep(5)
    sys.exit(f"install-votes: {CAMERA_EXTENSION} is not installed after 3 minutes")


def install_reset(r: Realm, name: str = CAMERA_EXTENSION) -> None:
    """Before a retake of #71-72: the camera's extension (or ``name``) uninstalled again (governed, as any uninstall)."""
    have = {e["id"] for e in r.call("founder", "extension_list", {"count": 500}, read=True).get("extensions", [])}
    if name not in have:
        print(f"  install-reset: {name} is not installed", flush=True)
        return
    r.govern("install-reset", name, "extension_uninstall", {"extension": name})


STEPS = {"scale": scale, "branding": branding, "extensions": extensions, "passport": passport, "outside": outside, "territory": territory, "cast": cast, "departments": departments,
         "population": population, "quarter-names": quarter_names,
         "procurement": procurement, "proposals": proposals, "land": land, "money": money, "justice": justice,
         "invites": invites, "listing": listing}
LATER = {"member": member, "pay": pay, "daily": daily, "swarm": swarm, "offices": offices, "sync": sync, "window": window,
         "install-votes": install_votes, "install-reset": install_reset}  # not part of the setup: run on their own


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    targets = parser.add_subparsers(dest="target", required=True)
    local = targets.add_parser("local", help="a local mundus (realms mundus up demo)")
    local.add_argument("--mundus", default="demo")
    ic = targets.add_parser("ic", help="the IC: the founder is an icp identity")
    ic.add_argument("--backend", required=True, help="València's backend canister")
    ic.add_argument("--frontend", default="", help="its frontend canister, for the join link")
    ic.add_argument("--founder", required=True, help="the icp identity of València's founder")
    ic.add_argument("--founder-principal", required=True, help="its principal, as `icp identity list` shows it")
    ic.add_argument("--registry", required=True, help="the realm registry the portal reads")
    for p in (local, ic):
        p.add_argument("--goal", type=int, default=GOAL, help="the members the realm shows (its demo_population)")
        p.add_argument("--capacity", type=int, default=CAPACITY, help="members a quarter takes")
        p.add_argument("--quarters", type=int, default=QUARTERS, help="quarters of keyless members behind the head count")
        p.add_argument("--voting-window", type=int, default=VOTING_WINDOW)
        p.add_argument("--passport-registry", default="" if p is local else PASSPORT_MAINNET,
                       help="ic-passport-proof's registry canister, which València trusts for passports")
        p.add_argument("steps", nargs="*", help=f"steps: {', '.join(STEPS)}; or one of {', '.join(LATER)} [name]")
    a = parser.parse_args()
    where = (Local(a.mundus, a.passport_registry) if a.target == "local"
             else IC(a.backend, a.founder, a.founder_principal, a.registry, a.frontend, a.passport_registry))
    r = Realm(where, Kept(), a.goal, a.capacity, a.voting_window, a.quarters)
    if a.steps[:1] and a.steps[0] in LATER:
        LATER[a.steps[0]](r, *a.steps[1:2])
        return
    unknown = [s for s in a.steps if s not in STEPS]
    if unknown:
        sys.exit(f"unknown steps {unknown}: the steps are {', '.join(STEPS)}")
    for name in a.steps or list(STEPS):
        print(f"== {name}", flush=True)
        STEPS[name](r)


if __name__ == "__main__":
    main()
