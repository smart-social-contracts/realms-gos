"""The layout of a ``legislation/`` tree (docs/codices/layered-codex.md §3), the one place its rules live.

``realms legislation check`` runs ``layout_problems`` before it loads any chapter; realms-codices CI runs that
command and has no checker of its own. Each problem is ``<path>: <reason>``, the path relative to the tree.

The rules:

- a folder name is lowercase letters, digits and ``-``;
- a source is a folder with a ``source.json`` (§3.1), whose ``id`` is the folder's path under the tree;
- the only ``.py`` files in a source are ``<subject_matter>.py``, ``<subject_matter>`` a subject matter id the codex
  chose;
- ``calendar.json`` (§3.4) and ``releases.json`` (§3.2) have the shapes the design shows;
- ``<subject_matter>.cases.json`` (§12.1) tests the chapter ``<subject_matter>.py`` beside it, and has the shape of
  ``legislation_cases``;
- a release lists all of its source's chapters and its calendar, and every checksum is the sha256 of the file's
  bytes **at the release's own commit**, which is where a follower fetches them from (§7). The commit must be in the
  history of ``HEAD``: a commit on a side branch or a fork is not what the tree's history vouches for. The tree holds
  only the current files, so history is read with git; a chapter edited after its release is a proposal in progress,
  not a broken release.

Beside the rules, advice that refuses nothing (``unextended``): a chapter that extends nothing where a layer above
shows it was meant to, by a typo or a name the layer above gave up.
"""

import ast
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Callable, Dict, List, Optional

from realms.legislation.calendar import Calendar, parse_day
from realms.legislation.codex import SUBJECT_MATTER_RULE, subject_matter_id, source_id
from realms.legislation.errors import LegislationError, Refused
from realms.legislation.subset import refuse_hidden

SOURCE_FILES = ("source.json", "releases.json", "calendar.json")
CASES_SUFFIX = ".cases.json"
CASE_KINDS = ("call", "guard", "forbid", "compute")
HEX = frozenset("0123456789abcdef")


def is_subject_matter(name: str) -> bool:
    """Whether ``name`` is a subject matter id, by the library's one rule (``subject_matter_id``): a codex files
    chapters under the ids it chooses, so no list of them is kept here."""
    try:
        subject_matter_id(name)
    except LegislationError:
        return False
    return True


def layout_problems(tree: Path) -> List[str]:
    """Every way ``tree`` breaks the layout, folder by folder, top to bottom."""
    problems, folders = [], [tree] + sorted(p for p in tree.rglob("*") if p.is_dir())
    sources = {
        shown(tree, f) for f in folders[1:] if (f / "source.json").is_file()
    }  # the realms a case may name
    for folder in folders:
        problems += folder_problems(tree, folder, sources)
    return problems


def folder_problems(tree: Path, folder: Path, sources: set) -> List[str]:
    problems = []
    if folder != tree:
        try:
            source_id(folder.name)
        except LegislationError:
            problems.append(
                f"{shown(tree, folder)}: folder names are lowercase letters, digits and -"
            )
    files = {f.name: f for f in folder.iterdir() if f.is_file()}
    if folder == tree or "source.json" not in files:
        return problems + [
            f"{shown(tree, files[name])}: not in a source: a source is a folder with a source.json"
            for name in sorted(files)
            if name.endswith((".py", CASES_SUFFIX)) or name in SOURCE_FILES
        ]
    source = folder.relative_to(tree).as_posix()
    problems += json_problems(
        tree, files["source.json"], lambda data: source_reasons(data, source)
    )
    problems += chapter_problems(tree, files)
    for name in sorted(files):
        if name.endswith(CASES_SUFFIX):
            problems += json_problems(
                tree,
                files[name],
                lambda data: cases_reasons(data)
                or realm_reasons(data, source, sources),
            )
    if "calendar.json" in files:
        problems += hidden_problems(tree, files["calendar.json"])
        problems += json_problems(tree, files["calendar.json"], calendar_reasons)
    if "releases.json" in files:
        problems += json_problems(
            tree,
            files["releases.json"],
            lambda data: releases_reasons(data) or history_reasons(tree, source, data),
        )
    return problems


def chapter_problems(tree: Path, files: dict) -> List[str]:
    problems = [
        f"{shown(tree, files[name])}: {name[:-3]} is not a subject matter id ({SUBJECT_MATTER_RULE})"
        for name in sorted(files)
        if name.endswith(".py") and not is_subject_matter(name[:-3])
    ]
    # `calendar` is a layer's calendar, set under <source>/calendar, so it cannot also be a chapter.
    problems += [
        f"{shown(tree, files[name])}: calendar is a layer's calendar.json, not a chapter"
        for name in sorted(files)
        if name == "calendar.py"
    ]
    return problems + [
        f"{shown(tree, files[name])}: cases for {name[: -len(CASES_SUFFIX)]}, but there is no {name[: -len(CASES_SUFFIX)]}.py beside them"
        for name in sorted(files)
        if name.endswith(CASES_SUFFIX)
        and name[: -len(CASES_SUFFIX)] + ".py" not in files
    ]


# ── Advice: a chapter that extends nothing ───────────────────────────────────────────────────────────────────────


def unextended(files, layers: List[str]) -> Dict[str, str]:
    """Advice, never a refusal: the chapters of ``layers`` (a realm's, top to bottom, as ``files`` holds them) that
    extend nothing where a layer above shows they were meant to, as ``{"<source>/<subject_matter>.py": why}``.

    A chapter inherits by name (``class Tax(above("tax"))``) and a codex chooses its names, so a typo, or a name the
    layer above has given up, leaves a chapter that silently inherits nothing and overrides nothing (realms-gos#735).
    A layer that adds a subject matter of its own is common and legitimate (``eu/es`` adds ``tax``, EMSHI ``water``),
    so a name no layer above has is not enough. It takes a name one letter away from a chapter above whose members
    this chapter defines again (``tx.py`` with the ``compute_tax_assess`` of ``tax.py``; a ``taxi`` chapter of its own
    is left alone), or a name that a layer above had in its newest release and has no chapter of now (it renamed or
    dropped it).
    """
    advice: Dict[str, str] = {}
    above: Dict[str, List[str]] = {}  # subject matter: the layers above with a chapter of it, top to bottom
    given_up: Dict[str, str] = {}  # subject matter: the layer above whose newest release had it, and that release
    for source in layers:
        names = [name[:-3] for name in files.names(source) if name.endswith(".py")]
        for name in names:
            if above and name not in above:
                why = misnamed(files, source, name, above) or given_up.get(name)
                if why:
                    advice[f"{source}/{name}.py"] = (
                        f"no layer above has a {name} chapter, so this one extends nothing: {why}"
                    )
        for name in names:
            above.setdefault(name, []).append(source)
        release = newest_release(files, source)
        for name in release["chapters"] if release else []:
            if name not in names:
                given_up[name] = f"{source} had one in its release {release['version']}"
    return advice


def misnamed(files, source: str, name: str, above: Dict[str, List[str]]) -> Optional[str]:
    """Why the chapter ``name`` of ``source`` reads as a typo of a chapter above: one letter away, and defining again
    members that chapter defines. None when nothing above is both."""
    mine = members(files.text(source, f"{name}.py"))
    for other in sorted(above):
        if not one_letter_apart(name, other):
            continue
        theirs = set().union(*(members(files.text(layer, f"{other}.py")) for layer in above[other]))
        shared = sorted(mine & theirs)
        if shared:
            return f"{above[other][-1]}/{other}.py, one letter away, defines {', '.join(shared)} too"
    return None


def members(text: str) -> set:
    """The names the classes of a chapter define: its hooks, guards, computes, helpers and settings; none for a text
    that does not parse, which the check refuses on its own."""
    try:
        module = ast.parse(text)
    except SyntaxError:
        return set()
    names = set()
    for cls in (node for node in module.body if isinstance(node, ast.ClassDef)):
        for item in cls.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(item.name)
            elif isinstance(item, ast.Assign):
                names.update(target.id for target in item.targets if isinstance(target, ast.Name))
            elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                names.add(item.target.id)
    return names


def one_letter_apart(a: str, b: str) -> bool:
    """Whether ``b`` is ``a`` with one letter added, dropped or changed, or two neighbours swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) != len(b):
        short, long = sorted((a, b), key=len)
        return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))
    differ = [i for i in range(len(a)) if a[i] != b[i]]
    if len(differ) == 2:
        first, second = differ
        return second == first + 1 and (a[first], a[second]) == (b[second], b[first])
    return len(differ) == 1


def newest_release(files, source: str) -> Optional[dict]:
    """The newest release in the source's ``releases.json`` (newest last; its shape passed the layout rules), or None."""
    if "releases.json" not in files.names(source):
        return None
    releases = json.loads(files.text(source, "releases.json"))
    return releases[-1] if releases else None


# ── The shape of each JSON file ──────────────────────────────────────────────────────────────────────────────────


def hidden_problems(tree: Path, file: Path) -> List[str]:
    """The calendar ``file`` as the realm stores it, from its bytes: no character that shows as other than it is
    (subset.HIDDEN_CHARACTERS), such as the \\r of a \\r\\n line end."""
    try:
        refuse_hidden(file.read_bytes().decode("utf-8", "replace"), shown(tree, file), "calendar")
    except Refused as e:
        return [str(e)]
    return []


def json_problems(tree: Path, file: Path, reasons_of: Callable) -> List[str]:
    """``reasons_of(data)`` for the JSON in ``file``, each as ``<path>: <reason>``."""
    try:
        data = json.loads(file.read_text())
    except ValueError as e:  # a bad JSON text and bytes that are not UTF-8 alike
        return [f"{shown(tree, file)}: not valid JSON: {e}"]
    return [f"{shown(tree, file)}: {reason}" for reason in reasons_of(data)]


def source_reasons(data, source: str) -> List[str]:
    """§3.1: ``id`` (the folder's path), ``name`` by language, ``created_by`` (left out when no act created the source)
    and ``publisher.realm``."""
    if not isinstance(data, dict):
        return ["an object with id, name and publisher"]
    reasons = []
    if data.get("id") != source:
        reasons.append(f"id is {data.get('id')!r}, but the folder is {source}")
    if not by_language(data.get("name")):
        reasons.append('name is the official names by language, {"es": "..."}')
    if "created_by" in data and not is_text(data["created_by"]):
        reasons.append(
            "created_by is the act that created the source; leave it out when none did"
        )
    publisher = data.get("publisher")
    if not (
        isinstance(publisher, dict)
        and "realm" in publisher
        and (publisher["realm"] is None or is_text(publisher["realm"]))
    ):
        reasons.append(
            'publisher is {"realm": <canister id>}, or {"realm": null} for a source with no realm of its own'
        )
    return reasons


def calendar_reasons(data) -> List[str]:
    """§3.4: what the library's ``Calendar`` takes, with the ``legislation`` it comes from and each holiday's name."""
    try:
        Calendar([data])
    except LegislationError as e:
        return [str(e)]
    reasons = []
    if not is_text(data.get("legislation")):
        reasons.append("legislation is the provision the dates come from")
    for entries in (data.get("years") or {}).values():
        reasons += [
            f"holiday {entry['date']} has no name by language"
            for entry in entries
            if not by_language(entry.get("name"))
        ]
    return reasons


def cases_reasons(data) -> List[str]:
    """§12.1, ``<subject_matter>.cases.json``: a list of cases, each with a name, one kind of test and what it
    expects."""
    if not isinstance(data, list):
        return ["a list of cases"]
    reasons = []
    for case in data:
        label = f"case {case.get('name')!r}" if isinstance(case, dict) else "a case"
        reasons += [f"{label}: {r}" for r in case_reasons(case)]
    return reasons


def realm_reasons(cases: list, source: str, sources: set) -> List[str]:
    """A case runs in the codex of its ``realm``, which has the chapter's source among its layers: a source in the
    tree, the chapter's own or one below it. Any other realm would never run the case, and a case that never runs
    must fail."""
    return [
        f"case {case['name']!r}: realm {case['realm']} is not a source at or below {source}"
        for case in cases
        if "realm" in case
        and not (
            case["realm"] in sources
            and (case["realm"] == source or case["realm"].startswith(source + "/"))
        )
    ]


def case_reasons(case) -> List[str]:
    if not isinstance(case, dict):
        return ["a case is an object"]
    reasons = []
    if not is_text(case.get("name")):
        reasons.append("name is text")
    if "realm" in case:
        try:
            source_id(case["realm"])
        except LegislationError:
            reasons.append("realm is a source id, such as eu/es/vc/46250-valencia")
    kinds = [k for k in CASE_KINDS if k in case]
    if len(kinds) != 1:
        return reasons + [f"one of {', '.join(CASE_KINDS)} says what is tested"]
    kind = kinds[0]
    if not is_text(case[kind]):
        reasons.append(f"{kind} is a name")
    expected = {
        "call": "returns",
        "guard": "denies",
        "forbid": "fires",
        "compute": "returns",
    }[kind]
    if expected not in case:
        reasons.append(f"{expected} is what the case expects")
    if kind == "call" and not isinstance(case.get("args", []), list):
        reasons.append("args is a list")
    if kind == "guard":
        if not isinstance(case.get("args", {}), dict):
            reasons.append("args is an object")
        if (
            not (case.get("denies") is None or is_text(case["denies"]))
            and "denies" in case
        ):
            reasons.append("denies is the reason, or null for a guard that allows")
        approvals = case.get("approvals", [])
        if not (isinstance(approvals, list) and all(is_text(a) for a in approvals)):
            reasons.append("approvals is a list of department names")
        if type(case.get("now", 0)) is not int:
            reasons.append("now is a time in seconds")
    if kind == "compute":
        reasons += compute_reasons(case)
    if kind == "forbid":
        if not isinstance(case.get("facts"), dict):
            reasons.append("facts is an object")
        if "each" in case and not is_text(case["each"]):
            reasons.append("each names a list")
        fires = case.get("fires", [])
        if not (isinstance(fires, list) and all(is_text(f) for f in fires)):
            reasons.append("fires is a list of forbid ids")
    return reasons


def compute_reasons(case) -> List[str]:
    reasons = []
    if not isinstance(case.get("args"), dict):
        reasons.append("args is the arguments of the compute_ method, as an object")
    if type(case.get("decimals")) is not int or case["decimals"] < 0:
        reasons.append("decimals is the token's decimals, a whole number")
    records = case.get("records")
    if not (
        isinstance(records, dict)
        and all(
            isinstance(rows, list)
            and all(isinstance(r, dict) and "id" in r for r in rows)
            for rows in records.values()
        )
    ):
        reasons.append("records is {Entity: [row, ...]}, each row an object with an id")
    return reasons


def release_reasons(release) -> List[str]:
    """§3.2, one entry of ``releases.json``: its fields and their forms, not yet what the files say."""
    if not isinstance(release, dict):
        return ["a release is an object"]
    reasons = []
    if not is_text(release.get("version")):
        reasons.append("version is text, such as 2.4.0")
    reasons += [
        r
        for r in (
            day_reason(release, "published"),
            day_reason(release, "effective_from"),
        )
        if r
    ]
    if not is_commit(release.get("commit")):
        reasons.append("commit is the 40 hex digits of a git commit")
    chapters = release.get("chapters")
    if not isinstance(chapters, dict) or not chapters:
        reasons.append("chapters is {subject_matter: sha256:<hex>}")
    else:
        for subject_matter, checksum in chapters.items():
            if not is_subject_matter(subject_matter):
                reasons.append(f"chapters lists {subject_matter}, which is not a subject matter id")
            if not is_checksum(checksum):
                reasons.append(f"chapters.{subject_matter} is sha256:<64 hex digits>")
    if release.get("calendar") is not None and not is_checksum(release["calendar"]):
        reasons.append("calendar is sha256:<64 hex digits>, or null")
    if "notes" in release and not by_language(release["notes"]):
        reasons.append("notes are text by language")
    return reasons


def releases_reasons(data) -> List[str]:
    """§3.2, ``releases.json``: a list of releases, newest last, each version once."""
    if not isinstance(data, list) or not data:
        return ["a list of releases, newest last"]
    reasons = []
    for release in data:
        label = (
            f"release {release.get('version')}"
            if isinstance(release, dict)
            else "a release"
        )
        reasons += [f"{label}: {r}" for r in release_reasons(release)]
    if reasons:
        return reasons
    versions = [r["version"] for r in data]
    if len(set(versions)) != len(versions):
        reasons.append("a version is released twice")
    published = [parse_day(r["published"]) for r in data]
    if published != sorted(published):
        reasons.append("releases are newest last: published goes up")
    return reasons


def day_reason(release: dict, field: str) -> Optional[str]:
    try:
        parse_day(release.get(field))
    except LegislationError:
        return f"{field} is a day, YYYY-MM-DD"
    return None


def is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def by_language(value) -> bool:
    """A non-empty object of text by language."""
    return (
        isinstance(value, dict)
        and bool(value)
        and all(is_text(k) and is_text(v) for k, v in value.items())
    )


def is_commit(value) -> bool:
    """The 40 hex digits of a git commit: the only form a tool passes to git, so that no name, option or path does."""
    return isinstance(value, str) and len(value) == 40 and set(value) <= HEX


def is_checksum(value) -> bool:
    return (
        isinstance(value, str)
        and value.startswith("sha256:")
        and len(value) == 71
        and set(value[7:]) <= HEX
    )


# ── The releases against the files they name ─────────────────────────────────────────────────────────────────────


def history_reasons(tree: Path, source: str, releases: list) -> List[str]:
    """Each release against the source's files at its commit (``releases`` has the shape ``releases_reasons`` wants)."""
    return [
        f"release {release['version']}: {reason}"
        for release in releases
        for reason in release_history_reasons(tree, source, release)
    ]


def release_history_reasons(tree: Path, source: str, release: dict) -> List[str]:
    """What the source's folder held at the release's commit against the release: every chapter and the calendar
    listed, and each checksum the sha256 of that file's bytes."""
    commit, short = release["commit"], release["commit"][:7]
    try:
        if not is_ancestor(tree, commit):
            return [f"commit {short} is not in the history of HEAD"]
        names = names_at(tree, commit, source)
    except LegislationError as e:
        return [f"commit {short} cannot be read ({e}); check out the full history"]
    held = {n[:-3] for n in names if n.endswith(".py")}
    listed, calendar = release["chapters"], release.get("calendar")
    reasons = [
        f"does not list {d}, but {source}/{d}.py is in commit {short}: a release lists all of the source's chapters"
        for d in sorted(held - set(listed))
    ]
    reasons += [
        f"lists {d}, but {source}/{d}.py is not in commit {short}"
        for d in sorted(set(listed) - held)
    ]
    wanted = {f"{d}.py": listed[d] for d in sorted(held & set(listed))}
    if ("calendar.json" in names) != (calendar is not None):
        reasons.append(
            f"lists a calendar, but {source}/calendar.json is not in commit {short}"
            if calendar is not None
            else f"does not list the calendar, but {source}/calendar.json is in commit {short}"
        )
    elif calendar is not None:
        wanted["calendar.json"] = calendar
    for name, checksum in wanted.items():
        found = "sha256:" + sha256(bytes_at(tree, commit, source, name)).hexdigest()
        if found != checksum:
            reasons.append(
                f"{source}/{name} at commit {short} is {found}, not the {checksum} the release lists"
            )
    return reasons


def names_at(tree: Path, commit: str, source: str) -> List[str]:
    """The file names directly in ``source``'s folder at ``commit``."""
    out = git(tree, "ls-tree", "--name-only", commit, f"./{source}/")
    return [line.rsplit("/", 1)[-1] for line in out.decode().splitlines()]


def bytes_at(tree: Path, commit: str, source: str, name: str) -> bytes:
    return git(tree, "show", f"{commit}:./{source}/{name}")


def is_ancestor(tree: Path, commit: str) -> bool:
    """Whether ``commit`` is ``HEAD`` or in its history. A commit git does not have is a ``LegislationError``."""
    done = run_git(tree, "merge-base", "--is-ancestor", commit, "HEAD")
    if done.returncode > 1:  # 1 is "not an ancestor"; anything else is git failing
        raise LegislationError(refusal(done))
    return done.returncode == 0


def commit_of(tree: Path, rev: str) -> str:
    """The 40 hex digits of the commit ``rev`` names, so that a URL built from it is for that commit and no other."""
    return git(tree, "rev-parse", "--verify", f"{rev}^{{commit}}").decode().strip()


def git(tree: Path, *args: str) -> bytes:
    """git's output, run from ``tree`` so that ``./`` paths are the tree's. A refusal is a ``LegislationError``."""
    done = run_git(tree, *args)
    if done.returncode:
        raise LegislationError(refusal(done))
    return done.stdout


def run_git(tree: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(tree), *args], capture_output=True)
    except FileNotFoundError:
        raise LegislationError("git is not installed")


def refusal(done: subprocess.CompletedProcess) -> str:
    """The last line git said on stderr."""
    return (
        done.stderr.decode().strip().splitlines()[-1] if done.stderr else "git failed"
    )


def shown(tree: Path, path: Path) -> str:
    return path.relative_to(tree).as_posix()
