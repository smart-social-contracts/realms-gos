"""A setting a department changes (codex_setting_set) is what the running codex names it, and nothing else: it applies at
a path the codex's ``parameters`` name, of the type and within the bounds that entry gives now. A choice made under
another version that the running one does not name, or names with other bounds, is kept and not applied. A setting is
a finite number. After the launch a setting becomes no voting rule and no capability."""
from api import codex
from api.proposals import root, settings
from ggg import Codex, Department, Realm
from kit import call, ok
from test_codex import build, vote_through
from test_codex_tasks import SETTING, SOURCE, install, manifest


def config_rate():
    return ok("codex_status", "ctl")["config"]["taxes"]["rate"]


def finance_decides():
    Department["Finance"].policy, root().policy = {"m": 1, "n": 1}, {"m": 2, "n": 3}


def test_a_kept_setting_applies_only_where_and_within_what_the_running_codex_names():
    build()
    install(parameters=[SETTING], taxes={"rate": 5})
    finance_decides()
    ok("codex_setting_set", "ctl", path="taxes.rate", value=15)
    assert config_rate() == 15
    install(version="1.1.0", parameters=[{**SETTING, "max": 10}], taxes={"rate": 5})
    assert config_rate() == 5  # out of this version's bounds: the codex's own value
    install(version="1.2.0", parameters=[], taxes={"rate": 5})
    assert config_rate() == 5  # this version names no such setting
    install(version="1.3.0", parameters=[SETTING], taxes={"rate": 5})
    assert config_rate() == 15  # kept, and within this version's bounds again


def test_a_setting_is_a_finite_number():
    for value in (float("inf"), float("-inf"), float("nan")):
        assert codex.setting_refusal({"path": "taxes.rate"}, value)
    assert codex.setting_refusal({"path": "taxes.rate"}, 7.5) is None
    build()
    install(parameters=[{"path": "taxes.rate", "decided_by": "Finance"}], taxes={"rate": 5})  # no bounds named
    finance_decides()
    assert not call("codex_setting_set", "ctl", path="taxes.rate", value=float("inf"))["ok"]
    assert config_rate() == 5


def test_after_the_launch_a_setting_becomes_no_voting_rule_and_no_capability():
    build()
    named = [{"path": "governance.approval_threshold", "decided_by": "Finance", "min": 0, "max": 1},
             {"path": "capabilities", "decided_by": "Finance"}]
    install(parameters=named)
    finance_decides()
    Realm["1"].status = "alpha"
    rules = settings()
    ok("codex_setting_set", "ctl", path="governance.approval_threshold", value=0.9)
    ok("codex_setting_set", "ctl", path="capabilities", value=3)
    out = ok("codex_install", "ctl", manifest=manifest("1.1.0", parameters=named), source=SOURCE)
    if out.get("requires_vote"):  # after the launch the whole realm decides an install
        vote_through(out["proposal"])
    assert Codex["id", "clock@1.1.0"].status == "active"
    assert settings() == rules
    assert Codex["id", "clock@1.1.0"].capabilities == ["notification_send", "codex_task_schedule"]
