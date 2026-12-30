"""``realms legislation diff`` (docs/codices/layered-codex.md §12.3): each section of the report, on a small tree in a
throw-away git repository.
"""

import json

import pytest
from typer.testing import CliRunner

from realms.cli.commands import legislation
from realms.cli.commands.legislation import legislation_app
from realms.cli.commands.legislation_report import Comparison

VALENCIA = "eu/es/vc/46250-valencia"
RATE = {"type": "Long", "optional": True, "min": 0, "max": 100_000_000}
AMOUNT = {"type": "Long", "optional": True, "min": 0, "max": 1_000_000}
TAX_ENTRY = {"code": "String", "rate": RATE, "amount": AMOUNT}
KINDS = ["Fine", "Restitution", "CommunityService", "Suspension"]
PENALTY = {"type": "String", "values": KINDS}  # an enumeration of GGG
FACTS = {
    "tax_policy_propose": {"facts": {"policy": "String"}},
    "tax_policy_propose.taxes": {
        "facts": TAX_ENTRY,
        "also": ["tax_policy_draft.taxes"],
    },
    "tax_policy_draft.taxes": {"facts": TAX_ENTRY},
    "document_share": {"facts": {"kind": "String"}},
    "verdict_draft": {"facts": {"case": "String"}},
    "verdict_draft.penalties": {"facts": {"kind": PENALTY}},
    "loan_create": {
        "facts": {
            "term": "Period",
            "region": "String",
            "rate": {"type": "Long", "min": 0, "max": 100_000_000},
        }
    },
}
OPERATIONS = frozenset(
    {
        "tax_policy_propose",
        "tax_policy_draft",
        "document_share",
        "loan_create",
        "verdict_draft",
        "tax_assess",
        "proposal_create",
    }
)


def tax(cap="1.10", extra=""):
    """Spain's tax chapter: the urban cap, which a capital raises by 0.07 %, and ``extra`` members."""
    return f"""from realms.legislation import F, S, above, forbid, overridable, pct, when

class Tax(above('tax')):
    capital = overridable(False, legislation='TRLRHL Art. 72.3')

    ibi_urban_cap = forbid('tax_policy_propose',
        (F.code == 'ibi_urban') & F.rate.is_some() & (F.rate > pct('{cap}') + when(S.capital, pct('0.07'))),
        each='taxes', legislation='TRLRHL Art. 72.3')
{extra}"""


def rustic(cap):
    return f"""
    ibi_rustic_cap = forbid('tax_policy_propose',
        (F.code == 'ibi_rustic') & F.rate.is_some() & (F.rate > pct('{cap}')),
        each='taxes', legislation='TRLRHL Art. 72.3')
"""


VALENCIA_TAX = "from realms.legislation import above\n\nclass Tax(above('tax')):\n    capital = True\n"
CALLS_TAX = """from realms.legislation import above

class LocalRegime(above('local_regime')):
    uses = ['tax']
"""
CASES = [{"name": "the cap", "call": "capital", "returns": False}]


def source_json(source):
    return {"id": source, "name": {"en": source}, "publisher": {"realm": None}}


@pytest.fixture
def world(tmp_path, git, monkeypatch):
    """A tree of eu, eu/es and València in a git repository, and ``world.change(files)``: the files written and
    committed, the commit returned. The first commit is the base."""
    monkeypatch.setattr(legislation, "ggg_operations", lambda: OPERATIONS)
    monkeypatch.setattr(legislation, "fact_schema", lambda: FACTS)
    git(tmp_path, "init", "-q")
    tree = tmp_path / "legislation"

    class World:
        def __init__(self):
            self.tree = tree

        def change(self, files):
            for path, text in files.items():
                (tree / path).parent.mkdir(parents=True, exist_ok=True)
                (tree / path).write_text(
                    json.dumps(text) if isinstance(text, (dict, list)) else text
                )
            git(tmp_path, "add", "-A")
            git(tmp_path, "commit", "-q", "--no-verify", "-m", "change")
            return git(tmp_path, "rev-parse", "HEAD")

        def diff(self, base, head, *args):
            return CliRunner().invoke(
                legislation_app,
                ["diff", str(tree), "--base", base, "--head", head, *args],
            )

        def realm(self, base, head, realm):
            ggg = legislation.check_view()
            return Comparison(tree, base, head, OPERATIONS, FACTS, ggg).realm(realm)

    world = World()
    world.base = world.change(
        {
            **{f"{s}/source.json": source_json(s) for s in ("eu", "eu/es", VALENCIA)},
            "eu/es/tax.py": tax(extra=rustic("0.90")),
            f"{VALENCIA}/tax.py": VALENCIA_TAX,
        }
    )
    return world


# ── The rest of the report (points 1, 5, 6 and 7) ────────────────────────────────────────────────────────────────


def test_the_report_has_the_forbids_diff_and_the_flattened_view_before_and_after(world):
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    spain = world.realm(world.base, head, "eu/es")
    removed = [line for line in spain.forbids if line.startswith("-") and "1100000" in line]
    added = [line for line in spain.forbids if line.startswith("+") and "1000000" in line]
    assert removed and added and not any("ibi_rustic" in line for line in removed + added)
    before, after = spain.views["tax"]
    assert [line for line in before if "ibi_urban_cap" in line] and [
        line for line in after if "ibi_urban_cap" in line
    ]


def test_a_subject_matter_that_calls_a_changed_one_is_reached_through_uses(world):
    first = world.change({"eu/es/local_regime.py": CALLS_TAX})
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    spain = world.realm(first, head, "eu/es")
    assert spain.subject_matters == ["local_regime", "tax"]
    report = world.diff(first, head).output
    assert (
        "Changed: `eu/es/tax`" in report
        and "| `eu/es` | `local_regime`, `tax` |" in report
    )


def test_only_the_realms_a_changed_source_is_a_layer_of_are_reached(world):
    head = world.change({f"{VALENCIA}/tax.py": VALENCIA_TAX.replace("True", "False")})
    report = world.diff(world.base, head).output
    assert f"| `{VALENCIA}` | `tax` |" in report and "| `eu/es` |" not in report


def test_the_realms_test_cases_run_and_a_failing_one_fails_the_report(world):
    first = world.change({"eu/es/tax.cases.json": CASES})
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    assert world.realm(first, head, "eu/es").cases == [
        ('eu/es/tax.cases.json: case "the cap"', None)
    ]
    failing = world.change({"eu/es/tax.cases.json": [{**CASES[0], "returns": True}]})
    spain = world.realm(first, failing, "eu/es")
    assert [why for _, why in spain.cases] == ["returns False, written True"]
    assert world.diff(first, failing).exit_code == 1


def test_a_codex_that_does_not_load_fails_with_the_refusal(world):
    head = world.change({"eu/es/tax.py": "import os\n" + tax()})
    spain = world.realm(world.base, head, "eu/es")
    assert (
        spain.problems and "does not load" in spain.problems[0] and spain.forbids == []
    )
    assert world.diff(world.base, head).exit_code == 1


def test_a_forbid_that_does_not_bind_fails_that_realm_and_is_no_usage_error(world):
    unbound = (
        "\n    ghost = forbid('document_share', F.nothing == 'x', legislation='x')\n"
    )
    head = world.change({"eu/es/tax.py": tax("1.10", rustic("0.90") + unbound)})
    spain = world.realm(world.base, head, "eu/es")
    assert spain.forbids == [] and spain.failures()
    assert all("does not load" in f for f in spain.failures())
    out = world.diff(world.base, head)
    assert out.exit_code == 1 and "does not load" in out.output
    fixed = world.change({"eu/es/tax.py": tax("1.10", rustic("0.90"))})
    again = world.realm(head, fixed, "eu/es")
    assert any("does not load at the base commit" in f for f in again.failures())
    assert world.diff(head, fixed).exit_code == 1


def test_a_change_to_only_the_cases_of_a_chapter_reaches_the_realms_that_run_them(
    world,
):
    first = world.change({"eu/es/tax.cases.json": CASES})
    head = world.change({"eu/es/tax.cases.json": [{**CASES[0], "returns": True}]})
    spain = world.realm(first, head, "eu/es")
    assert spain.subject_matters == ["tax"] and [why for _, why in spain.cases] == [
        "returns False, written True"
    ]
    out = world.diff(first, head)
    assert out.exit_code == 1 and "Changed: `eu/es/tax`" in out.output


def test_a_realm_added_by_the_change_has_every_forbid_added(world):
    head = world.change(
        {
            "eu/fr/source.json": source_json("eu/fr"),
            "eu/fr/tax.py": tax("1.00", rustic("0.90")),
        }
    )
    france = world.realm(world.base, head, "eu/fr").forbids
    added = [line for line in france[2:] if not line.startswith("@@")]
    assert added and all(line.startswith("+") for line in added)
    assert sum("@id(" in line for line in added) == 2


# ── The command ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_a_clean_change_exits_0_and_a_report_names_the_commits(world):
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    report = world.diff(world.base, head)
    assert report.exit_code == 0, report.output
    assert report.output.startswith("<!-- realms-legislation-diff -->\n")
    assert f"`{world.base[:7]}` → `{head[:7]}`" in report.output
    assert "**No failure**, 2 realm(s) reached" in report.output


def test_the_report_goes_to_a_file_with_out(world, tmp_path):
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    out = tmp_path / "report.md"
    assert world.diff(world.base, head, "--out", str(out)).exit_code == 0
    assert out.read_text().startswith("<!-- realms-legislation-diff -->")


def test_a_change_list_gives_the_realm_and_the_commit_it_comes_from(world, tmp_path):
    head = world.change(
        {
            "eu/es/tax.py": tax("1.00", rustic("0.90")),
            f"{VALENCIA}/tax.py": VALENCIA_TAX.replace("True", "False"),
        }
    )
    url = f"https://raw.githubusercontent.com/smart-social-contracts/realms-codices/{head}/legislation/{VALENCIA}/tax.py"
    listing = tmp_path / "change.json"
    listing.write_text(
        json.dumps(
            {"realm": VALENCIA, "set": [{"chapter": f"{VALENCIA}/tax", "url": url}]}
        )
    )
    other = world.change(
        {"eu/es/tax.py": tax("1.30", rustic("0.90"))}
    )  # a later commit: the change list's is the head
    out = CliRunner().invoke(
        legislation_app,
        [
            "diff",
            str(world.tree),
            "--base",
            world.base,
            "--head",
            other,
            "--change-list",
            str(listing),
        ],
    )
    assert out.exit_code == 0, out.output
    assert (
        f"`{world.base[:7]}` → `{head[:7]}`" in out.output
        and "| `eu/es` |" not in out.output
    )


def test_a_change_list_whose_chapters_come_from_two_commits_is_refused(world, tmp_path):
    urls = [f"https://example.org/{c * 40}/legislation/eu/es/tax.py" for c in "ab"]
    listing = tmp_path / "change.json"
    listing.write_text(
        json.dumps(
            {
                "realm": "eu/es",
                "set": [{"chapter": "eu/es/tax", "url": u} for u in urls],
            }
        )
    )
    out = CliRunner().invoke(
        legislation_app,
        ["diff", str(world.tree), "--base", world.base, "--change-list", str(listing)],
    )
    assert out.exit_code == 2 and "come from 2 commits" in out.output


def test_the_realms_the_time_budget_does_not_reach_are_listed_as_not_analysed_and_fail(
    world, monkeypatch
):
    from types import SimpleNamespace

    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    monkeypatch.setattr(legislation, "time", SimpleNamespace(monotonic=lambda: 0.0))
    out = world.diff(world.base, head, "--budget", "1")  # the deadline is 1: long past
    assert out.exit_code == 1
    assert "**2 failure(s)**" in out.output
    assert "- FAILED eu/es: not analysed (time budget)" in out.output
    assert f"- FAILED {VALENCIA}: not analysed (time budget)" in out.output
    assert out.output.startswith("<!-- realms-legislation-diff -->")


def test_a_realm_that_is_no_source_is_refused_like_check_does(world, tmp_path):
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    out = world.diff(world.base, head, "--realm", "eu/xx")
    assert out.exit_code == 2 and "eu/xx has no source.json" in out.output
    listing = tmp_path / "change.json"
    listing.write_text(json.dumps({"realm": "eu/xx", "set": []}))
    out = world.diff(world.base, head, "--change-list", str(listing))
    assert out.exit_code == 2 and "eu/xx has no source.json" in out.output


def test_the_report_has_each_section_with_its_heading_and_a_key_line(world):
    secret = (
        "\n    secret = forbid('document_share', F.kind == 'secret', legislation='x')\n"
    )
    first = world.change(
        {
            "eu/es/tax.cases.json": CASES,
            "eu/es/tax.py": tax("1.10", rustic("0.90") + secret),
        }
    )
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90") + secret)})
    out = world.diff(first, head)
    assert out.exit_code == 0, out.output
    report = out.output
    ordered = [
        "<!-- realms-legislation-diff -->",
        f"## Legislation analysis: `{first[:7]}` → `{head[:7]}`",
        "**No failure**, 2 realm(s) reached.",
        "### Dependencies",
        "Changed: `eu/es/tax`",
        "| realm | subject matters reached (changed, or calling one that changed) |",
        "### `eu/es`",
        "#### Test cases",
        "1 of 1 pass.",
        "<summary>Flattened view of the changed subject matters, before and after</summary>",
        "ibi_urban_cap",
        "<summary>Forbids, diff</summary>",
        "-  when ",
        "+  when ",
        f"### `{VALENCIA}`",
    ]
    at = -1
    for line in ordered:
        found = report.find(line, at + 1)
        assert found > at, f"{line!r} is missing or out of order in:\n{report}"
        at = found
    assert "eu/es/tax/secret" not in report


def test_a_commit_git_does_not_have_is_refused(world):
    out = world.diff("f" * 40, world.base)
    assert out.exit_code == 2


def test_the_realm_option_narrows_the_realms(world):
    head = world.change({"eu/es/tax.py": tax("1.00", rustic("0.90"))})
    out = world.diff(world.base, head, "--realm", VALENCIA).output
    assert f"### `{VALENCIA}`" in out and "### `eu/es`" not in out
