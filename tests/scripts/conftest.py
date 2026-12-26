"""Shared fixtures of tests/scripts."""

import os

import pytest


@pytest.fixture(scope="session", autouse=True)
def git_reads_no_machine_config():
    """Every git these tests run, in their throwaway repositories or on this checkout, reads neither the developer's
    global config nor the system's: no signing of a commit or a tag, no hooks, no aliases from this machine."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        yield
