"""The report of ``realms legislation diff`` (docs/codices/layered-codex.md §12.3): what a change to ``legislation/`` does
to every realm it reaches, between two commits of the tree.

``Comparison`` loads each affected realm's codex at both commits (``legislation_load``), diffs the canonical text of
its forbids and the flattened views of the subject matters reached, and runs the realm's test cases; ``render`` writes
the result as Markdown for a pull request. A realm is affected when a source on its layer path changed a chapter or a
calendar; a subject matter, when it changed or calls (``uses``), however far, one that changed (point 6). Every failure
is listed.
"""

import difflib
import re
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Dict, List, Optional, Set, Tuple

from realms.cli.commands.legislation_cases import case_results
from realms.cli.commands.legislation_layout import CASES_SUFFIX, git
from realms.cli.commands.legislation_load import CommitFiles, layers_of, load_realm
from realms.cli.commands.legislation_resolve import view_lines
from realms.legislation import LegislationError
from realms.legislation.view import flatten

NOT_ANALYSED = "not analysed (time budget)"
MARKER = "<!-- realms-legislation-diff -->"  # a comment on the pull request that holds a report is replaced, not added to


@dataclass
class RealmDiff:
    realm: str
    problems: List[str] = field(
        default_factory=list
    )  # a codex that does not load: nothing else is asked
    subject_matters: List[str] = field(
        default_factory=list
    )  # the subject matters the change reaches
    forbids: List[str] = field(default_factory=list)  # the diff of the forbids' canonical text
    views: Dict[str, Tuple[List[str], List[str]]] = field(
        default_factory=dict
    )  # subject matter: lines before and after
    cases: List[tuple] = field(default_factory=list)

    def failures(self) -> List[str]:
        out = [f"{self.realm}: {p}" for p in self.problems]
        out += [f"{self.realm}: {which}: {why}" for which, why in self.cases if why]
        return list(dict.fromkeys(out))


def change_list_commit(data: dict) -> str:
    """The one commit the chapters of a change list (§7) are served from, named in their URLs; "" where it sets none."""
    commits = {
        m.group(1)
        for c in data.get("set", [])
        for m in [re.search(r"/([0-9a-f]{40})/", c.get("url", ""))]
        if m
    }
    if len(commits) > 1:
        raise LegislationError(
            f"the chapters of the change list come from {len(commits)} commits: {', '.join(sorted(commits))}"
        )
    return commits.pop() if commits else ""


def changed_files(tree, base: str, head: str) -> Dict[str, Set[str]]:
    """The chapters (``tax``), their test cases (``tax.cases.json``) and calendars (``calendar``) that differ between
    two commits, by source."""
    out = git(
        tree, "diff", "--name-only", "--relative", base, head, "--", "./"
    ).decode()
    changed: Dict[str, Set[str]] = {}
    for line in out.splitlines():
        path = PurePosixPath(line)
        if path.suffix == ".py":
            changed.setdefault(path.parent.as_posix(), set()).add(path.stem)
        elif path.name.endswith(CASES_SUFFIX):  # the cases of a chapter: its change
            changed.setdefault(path.parent.as_posix(), set()).add(
                path.name[: -len(CASES_SUFFIX)]
            )
        elif path.name == "calendar.json":
            changed.setdefault(path.parent.as_posix(), set()).add("calendar")
    return changed


class Comparison:
    """The tree at two commits, the realms the change reaches, and what happens to each."""

    def __init__(self, tree, base, head, operations, facts, ggg, deadline=None):
        """``deadline`` (``time.monotonic()``): no realm starts after it, and the realms not reached are reported as
        not analysed (``--budget``)."""
        self.deadline = deadline
        self.tree, self.operations, self.facts, self.ggg = tree, operations, facts, ggg
        self.old, self.new = CommitFiles(tree, base), CommitFiles(tree, head)
        self.changed = changed_files(tree, base, head)

    def affected(self, only: Optional[List[str]] = None) -> List[str]:
        """The realms (sources at the head commit) with a changed source among their layers, or ``only``."""
        known = self.new.sources()
        if only:
            unknown = [r for r in only if r not in known]
            if unknown:
                raise LegislationError(
                    f"{', '.join(unknown)} has no source.json in the tree at the head commit"
                )
            return list(only)
        return [r for r in known if any(s in self.changed for s in layers_of(r, known))]

    def realm(self, realm: str) -> RealmDiff:
        """What the change does to ``realm``; within the time budget, or the realm as not analysed."""
        if self.deadline is not None and time.monotonic() >= self.deadline:
            return RealmDiff(realm, problems=[NOT_ANALYSED])
        return self.analyse_realm(realm)

    def analyse_realm(self, realm: str) -> RealmDiff:
        result = RealmDiff(realm)
        old, new = self.load(self.old, realm), self.load(self.new, realm)
        result.problems = [
            f"does not load at the base commit: {p}" for p in (old[1] if old else [])
        ]
        result.problems += [f"does not load: {p}" for p in new[1]]
        if result.problems:
            return result
        old, new = old[0] if old else None, new[0]
        for codex, what in (
            (old, "does not load at the base commit"),
            (new, "does not load"),
        ):
            try:
                codex and codex.forbids()  # a forbid that does not bind is a refusal of this realm
            except LegislationError as e:
                result.problems.append(f"{what}: {e}")
        if result.problems:
            return result
        result.subject_matters = self.reached(realm, new)
        result.forbids = forbids_diff(old, new)
        result.views = {
            d: (self.view(old, d), self.view(new, d)) for d in result.subject_matters
        }
        result.cases = case_results(
            self.new, new, realm, lambda ggg: self.load(self.new, realm, ggg)[0]
        )
        return result

    def load(self, files, realm: str, ggg=None):
        """The codex of ``realm`` and the refusals met loading it; None where the realm is not a source at that commit."""
        if realm not in files.sources():
            return None
        return load_realm(files, realm, self.operations, self.facts, ggg or self.ggg)

    def reached(self, realm: str, new) -> List[str]:
        """The subject matters the change reaches in ``realm``: those that changed, and those that call one (``uses``),
        however far."""
        reached = {
            d
            for s in layers_of(realm, self.new.sources())
            for d in self.changed.get(s, ())
        } & set(new.chapters)
        while True:
            more = {
                d
                for d, chain in new.chapters.items()
                if any(set(cls.__uses__) & reached for cls in chain)
            }
            if more <= reached:
                return sorted(reached)
            reached |= more

    def view(self, codex, subject_matter: str) -> List[str]:
        """The flattened view of ``subject_matter`` (§5.9) in ``codex``."""
        if codex is None or subject_matter not in codex.chapters:
            return []
        return view_lines(flatten(codex, subject_matter)["members"])


def forbids_diff(old, new) -> List[str]:
    before = old.listing().splitlines() if old else []
    return list(
        difflib.unified_diff(
            before, new.listing().splitlines(), "before", "after", lineterm=""
        )
    )


# ── The Markdown ──────────────────────────────────────────────────────────────────────────────────────────────────


def render(
    base: str, head: str, realms: List[RealmDiff], changed: Dict[str, Set[str]]
) -> str:
    failures = [f for r in realms for f in r.failures()]
    out = [MARKER, f"## Legislation analysis: `{base[:7]}` → `{head[:7]}`", ""]
    out.append(
        f"**{len(failures)} failure(s)**, {len(realms)} realm(s) reached."
        if failures
        else f"**No failure**, {len(realms)} realm(s) reached."
    )
    out += ["", *[f"- FAILED {f}" for f in failures], ""]
    out += dependencies(realms, changed)
    for realm in realms:
        out += section(realm)
    return "\n".join(out).rstrip() + "\n"


def dependencies(realms: List[RealmDiff], changed: Dict[str, Set[str]]) -> List[str]:
    out = [
        "### Dependencies",
        "",
        "Changed: "
        + (
            ", ".join(
                f"`{s}/{d}`" for s, ds in sorted(changed.items()) for d in sorted(ds)
            )
            or "nothing"
        ),
        "",
    ]
    out += [
        "| realm | subject matters reached (changed, or calling one that changed) |",
        "|---|---|",
    ]
    out += [
        f"| `{r.realm}` | {', '.join(f'`{d}`' for d in r.subject_matters) or '-'} |"
        for r in realms
    ]
    return out + [""]


def section(realm: RealmDiff) -> List[str]:
    out = [f"### `{realm.realm}`", ""]
    if realm.problems:
        return out + [f"- FAILED {p}" for p in realm.problems] + [""]
    out += cases_lines(realm.cases)
    out += [
        "<details><summary>Flattened view of the changed subject matters, before and after</summary>",
        "",
    ]
    for subject_matter, (before, after) in realm.views.items():
        out += [
            f"**{subject_matter}**",
            "",
            "Before:",
            "```",
            *before,
            "```",
            "After:",
            "```",
            *after,
            "```",
            "",
        ]
    out += [
        "</details>",
        "",
        "<details><summary>Forbids, diff</summary>",
        "",
        "```diff",
        *(realm.forbids or ["(no change)"]),
        "```",
        "",
        "</details>",
        "",
    ]
    return out


def cases_lines(cases: List[tuple]) -> List[str]:
    failed = [(which, why) for which, why in cases if why]
    return [
        "#### Test cases",
        "",
        f"{len(cases) - len(failed)} of {len(cases)} pass.",
        *[f"- FAILED {which}: {why}" for which, why in failed],
        "",
    ]
