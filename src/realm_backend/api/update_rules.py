"""Who may change which files of the codex: the update rules a codex declares (docs/codices/layered-codex.md §7.1).

The realm knows nothing of constitutions and bylaws. A codex may say, by file, which of its own functions decides on a
change: ``{"finances": "by_parliament", "*": "by_everyone"}``, the most specific pattern first (ic_python_repo). When an
install is about to replace the codex, the realm compares the two, asks the functions of the codex **in force**, never of
the new one, and installs only when every one of them answers True. A codex without rules changes by a vote of the whole
realm and nothing else is asked, as before.

- A **layered codex** has them in the setting ``update_rules`` of one chapter of its own layer, whose methods are the
  functions. A file is a chapter: ``finances`` for the realm's own layer, ``eu/es/tax`` for one from above.
- A **single-file codex** has them in its manifest's ``update_rules``, and the functions are hooks it lists. Its files are
  ``manifest.json`` and ``backend/hooks.py``.

A function gets the change: ``files``, each with its ``file``, ``change`` (added, changed or removed), ``members`` (what the new
  chapter defines: the ``name`` and ``kind`` of each, and a setting's ``value``) and ``acts`` (what it may do by itself); the ``department`` that decided and
whether it was the ``whole_realm``; and ``votes`` (``yes``, ``no``, ``abstain``, ``eligible``). It answers True or a refusal.

A revert asks nobody here: no codex can keep the realm from going back (§10).
"""

import json

from core import legislation
from core.db import Fail, first
from core.op import op
from ggg import Codex, Department, FederalVoteLeg, LayeredCodex, Proposal, Realm
from ic_python_repo import Rules, RulesError, changes

MANIFEST, HOOKS = "manifest.json", "backend/hooks.py"


def files(codex):
    """``{file: a text that differs when the file does}`` of ``codex``, of either kind; none for None."""
    if codex is None:
        return {}
    if isinstance(codex, Codex):
        return single(codex.manifest, codex.source)
    return chapters(codex.chapters, codex.layers[-1])


def single(manifest, source):
    return {MANIFEST: json.dumps(manifest or {}, sort_keys=True), HOOKS: source}


def chapters(entries, own):
    """The files of a layered codex whose ``entries`` are its chapters by id and ``own`` its realm's layer."""
    return {named(chapter, own): entry["sha256"] for chapter, entry in entries.items()}


def named(chapter, own):
    source, _, subject_matter = chapter.rpartition("/")
    return subject_matter if source == own else chapter


def rules_of(codex):
    """``(subject matter, Rules)`` of ``codex``, the active one (the subject matter is None for a single-file codex), or
    None when it has no rules."""
    if isinstance(codex, LayeredCodex):
        found = legislation.update_rules(codex)
    else:
        rules = (codex.manifest or {}).get("update_rules") if codex is not None else None
        found = (None, rules) if rules is not None else None
    if found is None:
        return None
    try:
        return found[0], Rules(found[1])
    except RulesError as e:
        raise Fail(f"the update_rules of the codex: {e}")


@op("realm.data_view", read=True)
def codex_update_rules(c, args):
    """Who may change which files of the codex in force: ``rules`` (``{pattern: function}``, None without them, when the
    whole realm votes on every change) and ``files``, each with the function that decides on it."""
    from api import codex

    current = codex.active()
    found = rules_of(current)
    if found is None:
        return {"rules": None, "files": []}
    chapter, rules = found
    return {"rules": rules.as_dict(), "chapter": chapter or "",
            "files": [{"file": f, "decided_by": rules.function_for(f)} for f in sorted(files(current))]}


def deciding(args):
    """Who votes on a ``codex_install``: the whole realm, or the ``department`` named, which must hold ``codex.install`` and
    whose word the codex in force must be able to weigh: it has update rules."""
    from api import codex, members, proposals  # they import the install task, which imports this module

    if not args.get("department"):
        return proposals.root()
    department = members.in_charge("codex.install")(args)
    if rules_of(codex.active()) is None:
        raise Fail(f"the codex in force has no update rules: only the whole realm changes it, not {department.id}")
    return department


def decision(proposal_id, directly=""):
    """Who decided, for the functions: by the proposal ``proposal_id``, or with no vote (``""``), the department that decided
    ``directly``, as one of a single seat does, or the realm's root."""
    p = Proposal[proposal_id] if proposal_id else None
    tally = dict(p.tally or {}) if p is not None else {}
    leg = first(FederalVoteLeg, "proposal_id", proposal_id) if proposal_id else None
    if leg is not None:  # the vote was held in every quarter: the votes of all of them
        legs = list(leg.vote.legs)
        tally = {k: sum(int(getattr(each, k)) for each in legs) for k in ("yes", "no", "abstain", "eligible")}
    department = p.department if p is not None else Department[directly] if directly else None
    if p is None:
        tally = {"yes": 1, "eligible": 1}  # whoever may act without a vote is all there is to ask
    voters = tally.get("voters", "members")  # the member realms' vote is not one of the realm's own members
    whole = voters == "members" and (department is None or bool(department.is_root))
    return {"department": department.id if department else "", "whole_realm": whole, "voters": voters,
            "votes": {k: int(tally.get(k, 0)) for k in ("yes", "no", "abstain", "eligible")}}


def described(change, views, own):
    """One change as the functions read it, with what the new chapter defines, from the ``views`` of its codex."""
    entry = {"file": change.path, "change": change.kind, "members": [], "acts": []}
    view = views.get(change.path) if "/" not in change.path else None
    if change.kind != "removed" and view is not None:
        entry["members"] = [{"name": m["name"], "kind": m["kind"], "value": m.get("value")} for m in view["members"]
                            if any(layer["source"] == own for layer in m["layers"])]
        entry["acts"] = list(legislation.acts_in(view))
    return entry


def check(current, new, proposal_id, directly="", views=None, own=""):
    """Before ``new`` (its ``files``) replaces the codex ``current``: every function that ``current`` names for a file that
    changes allows it, or Fail with the reason. ``views`` and ``own`` describe a layered codex (``core.legislation.build``).
    A generator: a function of a single-file codex is a hook."""
    from api import codex

    if current is None or Realm["1"].status == "setup":  # the founder decides until the realm launches (I-ADM-2)
        return
    decided, rules = decision(proposal_id, directly), rules_of(current)
    if rules is None:
        if not decided["whole_realm"]:
            raise Fail(f"the codex in force has no update rules: only the whole realm changes it, not {decided['department']}")
        return
    subject_matter, rules = rules
    answers = {}
    changed = changes(files(current), new)
    for function, group in rules.group(changed).items():
        change = {**decided, "files": [described(c, views or {}, own) for c in group]}
        if subject_matter is not None:
            answers[function] = legislation.ask(subject_matter, function, change)
        else:
            out = yield from codex.hook(function, change)
            answers[function] = "the codex lists no such hook" if out is None else out.get("error") or out.get("result")
    verdict = rules.judge(changed, lambda function, _: answers[function])
    if not verdict:
        raise Fail(f"the codex in force refuses the change: {verdict.reason}"[:500])
