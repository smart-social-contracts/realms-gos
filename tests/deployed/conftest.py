import contextlib
import fcntl
import hashlib
import os
import shutil
import sys
import tempfile

import pytest
from ic.principal import Principal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path[:0] = [HERE, os.path.join(ROOT, "scripts")]
sys.path.append(os.path.join(ROOT, "tests"))  # tests/fixtures

from costs import Costs  # noqa: E402
from pack_realm_backend import pack  # noqa: E402
from pic import CONTROLLER, Canister  # noqa: E402

COSTS = Costs()
PACK_LOCK = os.path.join(tempfile.gettempdir(),
                         f"realms-pack-{hashlib.sha256(os.path.abspath(ROOT).encode()).hexdigest()[:12]}.lock")


@contextlib.contextmanager
def packing():
    """One pack of this checkout at a time, across pytest-xdist workers: a pack rewrites its sources and .basilisk."""
    with open(PACK_LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def principal(name):
    """A stable self-authenticating principal per test persona."""
    return Principal.self_authenticating(hashlib.sha256(name.encode()).digest()).to_str()


@pytest.fixture(scope="session")
def wasm_of(tmp_path_factory):
    """The realm wasm of a build variant, packed once for the run, whatever its workers. Packing rewrites .basilisk in
    place, so each is copied aside."""
    run = tmp_path_factory.getbasetemp()
    run = run.parent if os.environ.get("PYTEST_XDIST_WORKER") else run

    def get(variant):
        wasm = run / f"wasm-{variant}" / "realm_backend.wasm"
        with packing():
            if not wasm.exists():
                wasm.parent.mkdir(exist_ok=True)
                shutil.copy(pack(variant=variant), wasm)
        return wasm

    return get


@pytest.fixture(scope="session")
def realm(wasm_of):
    return Canister(wasm_of("production"), installer=principal("installer"))


@pytest.fixture(scope="session")
def people():
    return {n: principal(n) for n in ("founder", "alice", "bob", "claude-conn", "mallory", "installer")} | {"ctl": CONTROLLER}


@pytest.fixture(scope="session")
def costs():
    """Where tests report the instructions something cost; the session ends with the table of them."""
    return COSTS


def pytest_sessionfinish(session):
    if hasattr(session.config, "workeroutput"):
        session.config.workeroutput["costs"] = COSTS.samples


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    for what, counts in getattr(node, "workeroutput", {}).get("costs", {}).items():
        COSTS.samples.setdefault(what, []).extend(counts)


def pytest_terminal_summary(terminalreporter):
    if COSTS.samples:
        terminalreporter.section("instruction costs reported by tests")
        for line in COSTS.table():
            terminalreporter.write_line(line)
