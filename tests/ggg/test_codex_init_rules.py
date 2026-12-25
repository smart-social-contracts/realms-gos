"""A codex sets voting rules from its own code (governance_update as an effect of init or another hook) as the rules it
declares are brought: in setup, chosen by the codex and only where governance did not choose them, so that the next
codex or its uninstall takes them back; after the launch never, as then only governance_update decided by the realm
changes them. The rule a codex became active with is recorded for a vote to revert to it."""
from api.proposals import chosen_by, settings
from ggg import Codex, Realm
from kit import ok
from test_codex import build

SETS = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect("governance_update", voting_quorum=20_000_000, voting_threshold=60_000_000)
    return {}
'''
NONE = '''
from ggg_sdk import hook


@hook
def init(args):
    return {}
'''


def install(source, codex_id="rules", version="1.0.0"):
    manifest = {"id": codex_id, "version": version, "codex_api_version": 2, "hooks": ["init"],
                "capabilities": ["governance_update"]}
    return ok("codex_install", "ctl", manifest=manifest, source=source)


def test_in_setup_a_codexs_init_sets_the_rules_governance_left_and_the_next_codex_takes_them_back():
    build()
    ok("governance_update", "ctl", voting_threshold=55_000_000)  # the founder's choice
    out = install(SETS)
    assert out["init"]["effects"] == [{"op": "governance_update", "ok": True}]
    assert settings()["voting_quorum"] == 20_000_000 and settings()["voting_threshold"] == 55_000_000
    assert chosen_by()["voting_quorum"] == "codex" and chosen_by()["voting_threshold"] == "governance"
    assert Codex["id", "rules@1.0.0"].voting_rule["quorum"] == 20_000_000
    install(NONE, codex_id="plain")
    assert "voting_quorum" not in settings() and settings()["voting_threshold"] == 55_000_000


def test_after_the_launch_a_codexs_code_changes_no_voting_rule():
    build()
    Realm["1"].status = "alpha"
    rules = settings()
    out = ok("codex_install", "ctl", manifest={"id": "rules", "version": "1.0.0", "codex_api_version": 2,
                                               "hooks": ["init"], "capabilities": ["governance_update"]}, source=SETS)
    if out.get("requires_vote"):
        from test_codex import vote_through

        vote_through(out["proposal"])
    assert Codex["id", "rules@1.0.0"].status == "active"
    assert settings() == rules
    failure = Realm["1"].codex_install_state
    assert "governance_update" in failure.get("error", "") and "as the realm decides it" in failure["error"]
