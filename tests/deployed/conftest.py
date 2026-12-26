import fcntl
import hashlib
import os
import shutil
import sys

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


def principal(name):
    """A stable self-authenticating principal per test persona."""
    return Principal.self_authenticating(hashlib.sha256(name.encode()).digest()).to_str()


@pytest.fixture(scope="session")
def wasm_of(tmp_path_factory):
    """The realm wasm of a build variant, packed once, also for the workers of pytest-xdist. Packing rewrites .basilisk
    in place, so one packs at a time and each wasm is copied aside."""
    shared = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        shared = shared.parent

    def get(variant, version=None):
        built = shared / f"realm_backend-{variant}-{version}.wasm"
        with open(shared / "pack.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not built.exists():
                shutil.copy(pack(version=version, variant=variant), built)
        return str(built)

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
def pytest_testnodedown(node):
    for what, counts in getattr(node, "workeroutput", {}).get("costs", {}).items():
        COSTS.samples.setdefault(what, []).extend(counts)


def pytest_terminal_summary(terminalreporter):
    if COSTS.samples:
        terminalreporter.section("instruction costs reported by tests")
        for line in COSTS.table():
            terminalreporter.write_line(line)
