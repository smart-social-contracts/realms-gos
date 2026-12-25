"""A GGG reply that names a record by its id shows what the operation's own reply shows of it, not the row as it is
now: a pending action's kept result shows a record it names by the id alone, and invoice_refresh shows each invoice by
its id and its status."""
import fake_chain
import ggg_api
import ggg_methods as g
import world
from core import op
from core.candid import Reader
from ggg import Invoice
from kit import ok
from test_pending_actions import approved
from test_signing_acts import prepared
from test_treasury import balance_reply, one_item, setup_finance


def test_a_delegate_reads_the_kept_result_of_an_approved_review_by_the_attributes_id_alone():
    act, _, a = prepared("attribute_review")
    approved(a, act.official)
    attribute = act.args["attribute"]
    fake_chain.state["caller"] = "claude-conn"
    kept = g.ggg_action_get(a)["Ok"]["result"]
    ok_t = ggg_api.fields(ggg_api.METHODS["attribute_review"][1])["Ok"]
    shown = ggg_api.from_candid(Reader(fake_chain.candid_decode(kept)).args()[0], ok_t)
    assert shown["id"] == attribute
    assert (shown["kind"], shown["value"], shown["ref"], shown["human"]) == ("", "", "", "")


def test_ggg_invoice_refresh_shows_each_invoice_by_its_id_and_status():
    setup_finance()
    inv = ok("invoice_create", "bob", payer="alice", amount=120, items=one_item(120), reason="User:alice",
             due_at=fake_chain.now() + 10)["invoice"]
    fake_chain.state["now"] += 20
    balance_reply(0)
    fake_chain.state["caller"] = "bob"
    items = op.run(g.ggg_invoice_refresh({"invoice": None, "cursor": None, "limit": None}))["Ok"]["items"]
    assert [i["id"] for i in items] == [inv] and items[0]["status"] == {"Overdue": None}
    assert items[0]["items"] == [] and items[0]["amount"] in ("", "0", 0) and items[0]["payment"] is None
    assert Invoice[inv].amount == 120


def test_ggg_invite_revoke_shows_the_invite_as_invite_list_does_never_who_redeemed_it():
    world.build()
    made = ok("invite_create", "bob", max_uses=2)["invite"]
    ok("realm_join", "maria", code=made["code"])
    fake_chain.state["caller"] = "bob"
    shown = op.run(g.ggg_invite_revoke(made["id"]))["Ok"]
    assert shown["id"] == made["id"] and shown["revoked"] is True and shown["uses"] == 1
    assert shown["redeemed_by"] == []
