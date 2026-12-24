"""The operation registry must match GGG (the ggg submodule: ggg.did and delegation.json), docs/ggg/operations.md,
which gives each GGG operation its permission in Realms GOS, and docs/ggg/spec.md, which lists what Realms GOS adds,
both ways."""

import json
import pathlib
import re

import pytest

from core import op

ROOT = pathlib.Path(__file__).resolve().parents[2]
DID = (ROOT / "ggg" / "ggg.did").read_text()
DELEGATION = json.loads((ROOT / "ggg" / "delegation.json").read_text())["operations"]
GGG_TABLE, ADDED_TABLE = ROOT / "docs" / "ggg" / "operations.md", ROOT / "docs" / "ggg" / "spec.md"
FLAGS = ("read", "delegable", "confirm", "governed", "signing")
# GGG 0.3.1 renamed the licence operations; a release before it called these, and extensions still do (spec.md, §5).
DEPRECATED = {"license_list": "entitlement_list", "license_verify": "entitlement_verify"}
# GGG 0.3.1's member realms: registered as GGG specifies them, and not implemented in this release (spec.md, §8).
NOT_YET = ("membership_add", "membership_remove", "member_realm_accept", "member_realm_remove", "member_realm_report")


def methods():
    """name → (is a query, replies Governed): every ggg_ method of ggg.did."""
    service = DID[DID.index("\nservice"):]
    found = re.findall(r"^\s+ggg_([a-z_0-9]+) : \([^)]*\) -> \((.*)\)( query)?;$", service, re.M)
    return {name: (bool(query), "Ok : Governed;" in reply) for name, reply, query in found}


def table(spec):
    ops, wildcards = {}, {}
    rows = [line for line in spec.read_text().splitlines() if line.startswith("| `") and line.count("|") == 5]
    for row in rows:
        names_cell, perm_cell, flag_cell = [c.strip() for c in row.split("|")[1:4]]
        # A parenthesis explains the row; the arguments it names in backticks are not operations.
        names = re.findall(r"`([a-z_*]+)`", re.sub(r"\([^)]*\)", "", names_cell))
        if not names or ":" in names_cell.split("`")[1]:
            continue
        perms = re.findall(r"`([a-z_]+(?:\.[a-z_*]+)+)`", perm_cell)
        flags = {f: f in re.findall(r"[a-z]+", flag_cell) for f in FLAGS}
        flags["public"] = "(public)" in perm_cell
        for i, name in enumerate(names):
            if len(perms) == len(names):
                allowed = {perms[i]}
            elif any(p.endswith(".*") for p in perms):
                allowed = {perms[0][:-1] + name.split("_", 1)[1]}
            else:
                allowed = set(perms) or {None}  # "—": the operation decides who calls it
            target = wildcards if name.endswith("*") else ops
            target[name.rstrip("*")] = (allowed, flags)
    return ops, wildcards


def spec_ops():
    """Every operation the two tables specify, with the permissions it may need and its flags; and the prefixes."""
    ggg, _ = table(GGG_TABLE)
    added, wildcards = table(ADDED_TABLE)
    return {**ggg, **added}, wildcards


def registered():
    return {n: s for n, s in op.OPS.items() if not n.startswith("t_")}


def flags_of(s):
    """``delegable`` and ``confirm`` are GGG's tiers, direct and ask-each-time: never a decorator's flag. ``governed``
    is a call that may be filed as a proposal, as a Governed reply says: one refused where it would be (``unfiled``)
    is not."""
    filed = s["governed"] is not None and not s["unfiled"]
    return {"read": s["read"], "delegable": s["tier"] == "direct", "confirm": s["tier"] == "confirm",
            "governed": filed, "signing": s["signing"], "public": s["public"]}


def test_the_ggg_table_lists_every_method_of_ggg_did_and_nothing_else():
    ggg, wildcards = table(GGG_TABLE)
    assert not wildcards
    assert sorted(ggg) == sorted(methods())
    assert len(ggg) == 275


def test_each_ggg_operation_has_the_flags_ggg_gives_it():
    """What GGG says of an operation, the table says too: a query reads, a Governed reply is governed, the tier of
    delegation.json is the flag, and an update in the sign group is an act of office."""
    ggg, _ = table(GGG_TABLE)
    for name, (query, governed) in methods().items():
        flags, tier = ggg[name][1], DELEGATION[name]["tier"]
        assert flags["read"] == query, name
        assert flags["governed"] == governed, name
        assert (flags["delegable"], flags["confirm"]) == (tier == "direct", tier == "confirm"), (name, tier)
        assert flags["signing"] == (DELEGATION[name].get("group") == "sign" and not query), name


def test_what_realms_gos_adds_is_not_a_ggg_operation():
    added, _ = table(ADDED_TABLE)
    assert not set(added) & set(methods())


def test_every_spec_operation_is_registered_as_specified():
    ops, wildcards = spec_ops()
    reg = registered()
    missing = sorted(set(ops) - set(reg))
    assert not missing, f"in the specs but not registered: {missing}"
    for name, (allowed, flags) in ops.items():
        s = reg[name]
        assert flags_of(s) == flags, f"{name}: flags {flags_of(s)} != spec {flags}"
        assert (flags["public"] and None in allowed) or s["perm"] in allowed, (
            f"{name}: permission {s['perm']} not in {allowed}")
    for prefix in wildcards:
        assert any(n.startswith(prefix) for n in reg), f"no operation for {prefix}*"


def test_every_registered_operation_is_specified():
    ops, wildcards = spec_ops()
    extra = sorted(n for n in registered() if n not in ops and not any(n.startswith(w) for w in wildcards))
    assert not extra, f"registered but in neither spec: {extra}"


def test_the_deprecated_licence_operations_answer_as_the_entitlement_ones():
    reg = registered()
    for old, new in DEPRECATED.items():
        assert flags_of(reg[old]) == flags_of(reg[new]) and reg[old]["perm"] == reg[new]["perm"], old
    added, _ = table(ADDED_TABLE)
    assert set(DEPRECATED) <= set(added)
    rows = [line for line in ADDED_TABLE.read_text().splitlines() if line.startswith("| `license_")]
    assert len(rows) == len(DEPRECATED) and all("deprecated" in row.split("|")[1] for row in rows), rows


@pytest.mark.parametrize("name", NOT_YET)
def test_the_member_realm_operations_answer_unavailable(name):
    import world
    from kit import call

    world.build()
    args = {"realm": "aaaaa-aa"} if name.startswith("membership") else {"member": "aaaaa-aa", "population": 3}
    out = call(name, "ctl", **args)
    assert out["kind"] == "unavailable" and "member realms" in out["error"], out
