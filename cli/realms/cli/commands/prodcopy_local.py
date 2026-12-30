"""``realms prodcopy apply --to local`` and ``realms prodcopy compare``.

``apply`` turns a manifest (``prodcopy describe``) into one sheet per orchestra
for a local network and converges each with ``casals -e local up``:

- **code**: every registry row points at the artifact prod runs, fetched ahead
  (private releases too) and checked against the manifest's hashes, not main's;
- **configuration**: the sheet prod was built from, with its production
  environment copied to a ``local`` one (no DNS, no custom domains, no monitor).

It only builds on a local network, under its own ``CASALS_HOME`` (never the
production bindings in ``~/.casals``), and refuses a sheet that names any of
prod's canister ids.

``compare`` reads the copy's module hashes and controllers back and checks them
against the manifest: the proof that the copy runs what prod runs.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from realms.cli.commands.prodcopy_describe import (
    controller_role,
    parse_release_source,
    registry_row,
    sheet_wasm_keys,
)

TARGETS = ("local",)
LOCAL_ENV = "local"
PROD_ENV = "production"
DEFAULT_HOME = Path("~/.casals-prodcopy").expanduser()
PRODUCTION_HOME = Path("~/.casals").expanduser()
DEFAULT_PORT = 8460
LOCAL_IDENTITY = "local-dev"  # the identity `casals up --local` makes and funds; the copy's deployer
LOCAL_BUDGET_TC = 200  # per orchestra: the local deployer holds 1000 TC for all three
ORCHESTRA_REF = re.compile(r"\$orchestra:([^/\"]+)/")
CANISTER_ID = re.compile(r"\b[a-z0-9]{5}-[a-z0-9]{5}-[a-z0-9]{5}-[a-z0-9]{5}-cai\b")
PLACEHOLDER_INDEX = "<!doctype html><title>prodcopy</title><p>Placeholder: this bundle is not in the manifest.</p>\n"


# ── refusals ─────────────────────────────────────────────────────────────────


def refuse_target(target: str) -> None:
    if target not in TARGETS:
        raise ValueError(f"--to {target!r}: a copy is built only on {', '.join(TARGETS)} (staging is phase 3, prod never)")


def refuse_casals_home(home: Path) -> None:
    """The copy's bindings must never mix with the production ones ``casals`` keeps in ``~/.casals``."""
    if home.expanduser().resolve() == PRODUCTION_HOME.resolve():
        raise ValueError(f"CASALS_HOME {home} holds the production bindings; use a home of its own")
    if any(home.expanduser().glob(f"*.{PROD_ENV}.json")):
        raise ValueError(f"CASALS_HOME {home} holds production bindings; use a home of its own")


def prod_ids(manifest: dict) -> set[str]:
    ids = {c["canister_id"] for o in manifest["orchestras"] for c in o["canisters"]}
    ids |= {o["conductor"] for o in manifest["orchestras"]}
    return ids


def refuse_prod_ids(sheet: dict, manifest: dict) -> None:
    """A local sheet naming one of prod's canisters could make the copy call or configure it."""
    found = sorted(set(CANISTER_ID.findall(json.dumps(sheet))) & prod_ids(manifest))
    if found:
        raise ValueError(f"sheet {sheet.get('name')!r} names prod canister ids: {', '.join(found)}")


# ── the plan ─────────────────────────────────────────────────────────────────


@dataclass
class Fetch:
    """One artifact the copy installs: where it comes from, and the hash it must have."""
    source: str  # release:owner/repo@tag:asset, or local:<path> inside a checkout
    file: str  # where it lands, relative to the work directory
    module_sha256: Optional[str] = None  # wasms: checked after download; bundles: Casals checks the bundle hash


@dataclass
class OrchestraPlan:
    name: str
    sheet: dict
    fetches: list[Fetch] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what will not be prod's: shown before anything runs


def local_environment(prod_env: dict) -> dict:
    """Prod's environment for a local network: same settings, no DNS, no hosts, no monitor."""
    env = copy.deepcopy(prod_env)
    env["network"] = LOCAL_ENV
    env["dns"] = {"provider": "none"}
    for key in list(env):
        if key.endswith("_host"):
            env[key] = ""
    env.pop("monitor", None)  # the copy must not register with prod's monitor
    env["cycles"] = {**(env.get("cycles") or {}), "budget_tc": LOCAL_BUDGET_TC}
    return env


def _fetch_name(source: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._@-]+", "_", source.split(":", 1)[1])
    return "_" + name if name in (".", "..") else name


ORCHESTRA_NAME = re.compile(r"[a-z0-9-]+")


def plan_orchestra(orchestra: dict, family_fallbacks: dict[str, dict]) -> OrchestraPlan:
    """The local sheet for one described orchestra, and the files it needs."""
    sheet = copy.deepcopy(orchestra["sheet"]["document"])
    if not isinstance(sheet.get("name"), str) or not ORCHESTRA_NAME.fullmatch(sheet["name"]):
        # The name is the folder of the copy: a/../ or an absolute path would write elsewhere.
        raise ValueError(f"orchestra name {sheet.get('name')!r} is not a-z, 0-9 and '-'")
    plan = OrchestraPlan(name=sheet["name"], sheet=sheet)
    envs = sheet.get("environments") or {}
    if PROD_ENV not in envs:
        raise ValueError(f"sheet {sheet['name']!r} has no {PROD_ENV} environment")
    envs[LOCAL_ENV] = local_environment(envs[PROD_ENV])
    sheet["environments"] = {PROD_ENV: envs[PROD_ENV], LOCAL_ENV: envs[LOCAL_ENV]}
    resolve_conductor_aliases(plan, envs[LOCAL_ENV].get("principals") or {})

    wasm_keys = sheet_wasm_keys(sheet)
    chosen: dict[int, dict] = {}  # id(registry row) → the artifact it must install
    for canister in orchestra["canisters"]:
        key = wasm_keys.get(canister["name"])
        if key is None:
            plan.notes.append(f"{canister['name']}: in prod but not in the sheet; the copy has no such canister")
            continue
        row = registry_row(sheet, key)
        if row is None:
            continue  # a wasm Casals ships itself (the conductor's frontend): compare says whether it matches
        artifact = canister["artifact"]
        if artifact is None:
            family = key.partition("@")[0]
            artifact = family_fallbacks.get(family)
            if artifact is None:
                plan.notes.append(f"{canister['name']}: no published artifact runs {canister['module_hash'][:12]}…; "
                                  f"the copy installs the sheet's {row['source']}")
                continue
            plan.notes.append(f"{canister['name']}: no published artifact runs {canister['module_hash'][:12]}…; "
                              f"the copy installs {artifact['source']}, which the other orchestras' {family} run")
        previous = chosen.setdefault(id(row), artifact)
        if previous["source"] != artifact["source"]:
            raise ValueError(f"{sheet['name']}: canisters sharing the row {key} run different artifacts "
                             f"({previous['source']} and {artifact['source']}); one sheet cannot pin both")
        row["source"], row["sha256"] = artifact["source"], artifact["module_sha256"]

    for row in (sheet.get("registry") or {}).get("wasms") or []:
        if row["source"].startswith(("release:", "local:")):
            fetch = Fetch(row["source"], f"artifacts/{_fetch_name(row['source'])}", row.get("sha256"))
            plan.fetches.append(fetch)
            row["source"] = f"local:{fetch.file}"
    for row in (sheet.get("registry") or {}).get("bundles") or []:
        fetch = Fetch(row["source"], f"bundles/{_fetch_name(row['source'])}")
        plan.fetches.append(fetch)
        row["source"] = f"local:{fetch.file}"
    return plan


def resolve_conductor_aliases(plan: OrchestraPlan, principals: dict) -> None:
    """Casals v0.7.1 hands the conductor's own canisters to their controllers without resolving a ``$principal:``
    alias (`casals up` fails at its last step with "invalid value '$principal:operator'"). The copy writes what the
    alias names instead (casals's store: ``$principal:operator``, which is ``$deployer``), as prod's controllers
    show it resolved."""
    for key, block in (plan.sheet.get("conductor") or {}).items():
        if not isinstance(block, dict):
            continue
        controllers = block.get("controllers") or []
        resolved = [principals.get(c.removeprefix("$principal:"), c) if c.startswith("$principal:") else c
                    for c in controllers]
        if resolved != controllers:
            block["controllers"] = list(dict.fromkeys(resolved))
            plan.notes.append(f"conductor {key}: controllers {controllers} written as {block['controllers']} "
                              "(Casals v0.7.1 does not resolve $principal: there)")


def family_fallbacks(manifest: dict) -> dict[str, dict]:
    """Family → the artifact the manifest resolved for it somewhere: what a canister
    no published artifact explains installs instead (Casals's own conductor runs a
    from-source build; the copy runs the release the other conductors run)."""
    found: dict[str, dict] = {}
    for orchestra in manifest["orchestras"]:
        keys = sheet_wasm_keys(orchestra["sheet"]["document"])
        for canister in orchestra["canisters"]:
            key = keys.get(canister["name"])
            if key and canister["artifact"] and canister["artifact"]["source"].startswith("release:"):
                found.setdefault(key.partition("@")[0], canister["artifact"])
    return found


def build_order(plans: list[OrchestraPlan]) -> list[OrchestraPlan]:
    """Orchestras that others reference (``$orchestra:<name>/…``) come up first."""
    by_name = {p.name: p for p in plans}
    ordered: list[OrchestraPlan] = []

    def visit(plan: OrchestraPlan, path: tuple[str, ...]) -> None:
        if plan in ordered:
            return
        if plan.name in path:
            raise ValueError(f"orchestras reference each other in a cycle: {' → '.join((*path, plan.name))}")
        for other in sorted(set(ORCHESTRA_REF.findall(json.dumps(plan.sheet["environments"][LOCAL_ENV])))):
            if other in by_name:
                visit(by_name[other], (*path, plan.name))
        ordered.append(plan)

    for plan in plans:
        visit(plan, ())
    return ordered


def plan_copy(manifest: dict, only: Optional[list[str]] = None) -> list[OrchestraPlan]:
    fallbacks = family_fallbacks(manifest)
    plans = [plan_orchestra(o, fallbacks) for o in manifest["orchestras"] if not only or o["name"] in only]
    for plan in plans:
        refuse_prod_ids(plan.sheet, manifest)
    return build_order(plans)


# ── fetching ─────────────────────────────────────────────────────────────────


def fetch_all(plans: list[OrchestraPlan], workdir: Path, checkouts: dict[str, Path],
              download: Callable[[str, str, str, Path], None], sha256_of_module: Callable[[Path], str]) -> None:
    """Every file the sheets name, into ``workdir/<orchestra>/``; a wasm whose module
    hash is not the manifest's stops the copy before anything is installed."""
    for plan in plans:
        base = workdir / plan.name
        for fetch in plan.fetches:
            target = base / fetch.file
            target.parent.mkdir(parents=True, exist_ok=True)
            release = parse_release_source(fetch.source)
            if release:
                if not target.exists():
                    download(release[0], release[1], release[2], target)
            else:
                _copy_local(plan, fetch, target, checkouts)
            if fetch.module_sha256 and target.is_file() and sha256_of_module(target) != fetch.module_sha256:
                raise ValueError(f"{plan.name}: {fetch.source} is not the module the manifest pins "
                                 f"({fetch.module_sha256[:12]}…)")


def _copy_local(plan: OrchestraPlan, fetch: Fetch, target: Path, checkouts: dict[str, Path]) -> None:
    """A ``local:`` source resolves in the checkout given for its orchestra; a bundle
    missing there becomes a one-page placeholder (frontend content is not compared)."""
    rel = fetch.source[len("local:"):]
    if rel.startswith(("/", "\\")) or ".." in Path(rel.replace("\\", "/")).parts:
        raise ValueError(f"{plan.name}: {fetch.source} is not a path inside the checkout")
    checkout = checkouts.get(plan.name)
    found = checkout / rel if checkout else None
    if found is not None and found.exists():
        inside = checkout.resolve()
        if inside != found.resolve() and inside not in found.resolve().parents:
            raise ValueError(f"{plan.name}: {fetch.source} leads out of {checkout}")
        links = [p for p in ([found] + (list(found.rglob("*")) if found.is_dir() else [])) if p.is_symlink()]
        if links:
            raise ValueError(f"{plan.name}: {links[0]} is a symbolic link; a copy takes no file through a link")
        if found.is_dir():
            shutil.copytree(found, target, dirs_exist_ok=True)
        else:
            shutil.copyfile(found, target)
        return
    if fetch.file.startswith("bundles/"):
        target.mkdir(parents=True, exist_ok=True)
        (target / "index.html").write_text(PLACEHOLDER_INDEX)
        plan.notes.append(f"bundle {rel}: not found{' in ' + str(checkout) if checkout else ''}; a placeholder page")
        return
    raise ValueError(f"{plan.name}: {fetch.source} needs --checkout {plan.name}=<dir>"
                     + (f" (not in {checkout})" if checkout else ""))


# ── compare ──────────────────────────────────────────────────────────────────


def compare(manifest: dict, copy_state: dict[str, dict]) -> list[dict]:
    """One row per prod canister: does the copy run the same module, under the same controllers?

    ``copy_state``: orchestra name → ``{"conductor", "deployer", "canisters": {name: {"canister_id",
    "module_hash", "controllers"}}}`` as read from the copy.

    ``match``: the same module hash. ``same-artifact``: the same release asset, installed
    gzipped on one side and raw on the other. ``unreproducible``: no published artifact
    runs prod's module (the manifest says so), so the copy cannot match: a from-source
    build, or the asset canister icp-cli fetches from dfinity/sdk's latest release when a
    conductor's frontend is created. ``differs`` and ``missing`` fail the comparison."""
    rows = []
    for orchestra in manifest["orchestras"]:
        state = copy_state.get(orchestra["name"]) or {"canisters": {}}
        local = state["canisters"]
        names_by_id = {v["canister_id"]: k for k, v in local.items()}
        for c in orchestra["canisters"]:
            mine = local.get(c["name"])
            row = {"orchestra": orchestra["name"], "canister": c["name"], "prod": c["module_hash"],
                   "copy": mine and mine["module_hash"]}
            if not mine:
                row["result"] = "missing"
            elif mine["module_hash"] == c["module_hash"]:
                row["result"] = "match"
            elif c["artifact"] and mine["module_hash"] in (c["artifact"]["module_sha256"], c["artifact"]["gzip_sha256"]):
                row["result"] = "same-artifact"
            elif c["artifact"] is None:
                row["result"] = "unreproducible"
            else:
                row["result"] = "differs"
            if mine:
                roles = [controller_role(p, state["conductor"], names_by_id, state.get("deployer"))
                         for p in mine["controllers"]]
                row["controllers"] = "same" if sorted(roles) == sorted(c["controllers"]) else f"differs: {sorted(roles)}"
            rows.append(row)
    return rows


FAILING = ("differs", "missing")


def comparison_failed(rows: list[dict], strict: bool = False) -> bool:
    failing = FAILING + (("unreproducible",) if strict else ())
    return any(r["result"] in failing or str(r.get("controllers", "same")).startswith("differs") for r in rows)


# ── running casals ───────────────────────────────────────────────────────────


@dataclass
class LocalNetwork:
    """Where the copy lives: its own CASALS_HOME and replica port, and the casals CLI that builds it."""
    home: Path = DEFAULT_HOME
    port: int = DEFAULT_PORT
    casals: str = "casals"
    identity: str = LOCAL_IDENTITY

    def env(self) -> dict:
        return {**os.environ, "CASALS_HOME": str(self.home), "CASALS_REPLICA_PORT": str(self.port)}

    @property
    def url(self) -> str:
        return f"http://localhost:{self.port}"

    def casals_run(self, sheet_path: Path, *args: str, capture: bool = False) -> subprocess.CompletedProcess:
        # absolute: casals runs in the sheet's directory and names the orchestra from the sheet it finds there
        sheet_path = sheet_path.resolve()
        cmd = [self.casals, "-e", LOCAL_ENV, "--identity", self.identity, *args[:1], str(sheet_path), *args[1:]]
        return subprocess.run(cmd, cwd=sheet_path.parent, env=self.env(), text=True,
                              capture_output=capture, check=False)


def write_sheets(plans: list[OrchestraPlan], workdir: Path) -> list[Path]:
    paths = []
    for plan in plans:
        path = workdir / plan.name / "casals.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(plan.sheet, indent=2) + "\n")
        paths.append(path)
    return paths


def read_copy(net: LocalNetwork, plans: list[OrchestraPlan], workdir: Path,
              status: Callable[[str], dict]) -> dict[str, dict]:
    """What the copy runs, per orchestra: ids from ``casals show`` (as the local
    operator), module hashes and controllers from the state tree."""
    state = {}
    for plan in plans:
        sheet_path = workdir / plan.name / "casals.json"
        shown = net.casals_run(sheet_path, "show", "--json", capture=True)
        if shown.returncode != 0:
            raise RuntimeError(f"casals show {plan.name}: {shown.stderr.strip()[-400:]}")
        view = json.loads(shown.stdout)
        bindings = json.loads((net.home / f"{plan.name}.{LOCAL_ENV}.json").read_text())
        ids = {c["name"]: c["canister_id"] for c in view.get("canisters") or [] if c.get("canister_id")}
        ids.update({name: cid for name, cid in (bindings.get("conductor") or {}).items()})
        if view.get("multisig_id"):
            ids["multisig"] = view["multisig_id"]
        canisters = {}
        for name, cid in ids.items():
            st = status(cid)
            canisters[name] = {"canister_id": cid, "module_hash": (st.get("module_hash") or "").removeprefix("0x"),
                               "controllers": st.get("controllers") or []}
        state[plan.name] = {"conductor": bindings["backend_id"], "deployer": bindings.get("deployer"),
                            "canisters": canisters}
    return state
