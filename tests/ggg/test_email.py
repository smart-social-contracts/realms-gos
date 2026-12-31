"""Member email (realms-gos#893, api.email): an address only the realm's Email senders can read, a code the realm never
holds, and a permission that ``all`` does not cover."""

import hashlib
import json

import fake_chain
import pytest
import world
from api import email, quarters
from core import legislation, op
from ggg import Department, EmailOut, EmailState, Event, GuestUser, Invite, MemberEmail, Notification, Realm
from kit import call, denied, later, ok, rows
from test_quarters import CAPITAL, capital, quarter

SENDER, OTHER = "mail-sender", "mail-backup"  # principals of their own: no member, no controller
CODE = "042917"
DAY = 86400


def ct(text):
    """Stands for a vetKeys ciphertext: the realm only checks it is hex, and keeps it."""
    return text.encode().hex()


def senders(*principals, by="ctl"):
    return ok("email_configure", by, senders=[{"principal": p, "name": f"Mail of {p}"} for p in principals])


def give(member, address="alice@example.org", epoch=None):
    epoch = Realm["1"].email_epoch if epoch is None else epoch
    return ok("email_set", member, for_senders=ct(f"senders:{epoch}:{address}"), own_copy=ct(f"own:{address}"),
              epoch=epoch)["email"]


def hashed(item, code=CODE):
    return hashlib.sha256(f"{item}:{code}".encode()).hexdigest()


def deliver(sender=SENDER, code=CODE):
    """What the sending program does in one round: read the queue, mail everything, report it. Returns the queue."""
    q = ok("email_queue", sender)
    items = [{"item": i["item"], "status": "sent", **({"code_hash": hashed(i["item"], code)} if i["kind"] == "code"
                                                      else {})} for i in q["items"]]
    ok("email_done", sender, items=items, notices_until=q["until"])
    return q


def verified(member="alice", address="alice@example.org"):
    give(member, address)
    deliver()
    return ok("email_verify", member, code=CODE)["email"]


@pytest.fixture
def agora():
    depts = world.build()
    senders(SENDER)
    return depts


# ---- A member's address


def test_story_alice_gives_her_address_proves_it_and_gets_a_notice_as_its_title_and_a_link(agora):
    status = ok("email_status", "alice")
    assert status["email"] is None and status["epoch"] == 1 and status["topics"] == ["*"]
    assert [(s["principal"], s["name"], s["since"]) for s in status["senders"]] == \
        [(SENDER, f"Mail of {SENDER}", fake_chain.now())]

    mine = give("alice")
    assert (mine["verified"], mine["code"], mine["own_copy"]) == (False, "asked", ct("own:alice@example.org"))
    q = deliver()
    (item,) = q["items"]
    assert item["kind"] == "code" and item["for_senders"] == ct("senders:1:alice@example.org") and item["epoch"] == 1
    sent = ok("email_status", "alice")["email"]
    assert (sent["code"], sent["tries_left"], sent["code_expires"]) == ("sent", 5, fake_chain.now() + 15 * 60)
    assert ok("email_verify", "alice", code=f" {CODE} ")["email"]["verified"]

    later(60)
    n = email_notice("alice", "Your vote on P-3 is open", body="The whole text of P-3", href="/proposal/P-3")
    (notice,) = deliver()["notices"]
    assert notice == {"notice": n, "seq": int(Notification[n]._id), "member": "alice", "epoch": 1,
                      "for_senders": ct("senders:1:alice@example.org"), "title": "Your vote on P-3 is open",
                      "link": "/proposal/P-3"}
    assert deliver()["notices"] == []  # dealt with: the senders' cursor moved past it


def email_notice(member, title, body="", href="", topic="vote"):
    from api.notifications import notify

    return notify(f"User:{member}", title, body, href, topic)


def test_the_verification_code_is_in_no_reply_or_notice_a_member_can_read(agora):
    replies = [give("alice"), ok("email_status", "alice")]
    deliver()
    replies += [ok("email_status", "alice"), call("email_verify", "alice", code="000000"),
                ok("email_verify", "alice", code=CODE), ok("me", "alice"), ok("notification_list", "alice")]
    assert all(CODE not in json.dumps(r) for r in replies)
    for cls in (Notification, Event, EmailOut, MemberEmail):
        assert all(CODE not in json.dumps(r.serialize()) for r in rows(cls)), cls.__name__
    assert "unknown entity" in call("realm_export", "ctl", entity="MemberEmail")["error"]


def test_a_code_has_five_tries_and_fifteen_minutes(agora):
    give("alice")
    assert "no code was mailed" in denied("email_verify", "alice", code=CODE)
    deliver()
    for left in (4, 3, 2, 1, 0):
        assert "not the code" in denied("email_verify", "alice", code="111111")
        assert MemberEmail["alice"].tries_left == left
    assert "too many tries" in denied("email_verify", "alice", code=CODE)
    give("alice")
    deliver()
    later(15 * 60)
    assert "expired" in denied("email_verify", "alice", code=CODE)
    assert ok("email_status", "alice")["email"]["code"] == ""


def test_a_new_address_replaces_the_old_and_its_code(agora):
    verified()
    give("alice", "alice@example.net")
    (first,) = [i.id for i in rows(EmailOut)]
    give("alice", "alice@example.com")  # before any sender mailed the first code
    (second,) = [i.id for i in rows(EmailOut)]
    assert second != first and MemberEmail["alice"].verified_at == 0
    ok("email_done", SENDER, items=[{"item": first, "status": "sent", "code_hash": hashed(first)}])  # too late
    assert MemberEmail["alice"].code_hash == ""


def test_a_member_asks_for_at_most_five_codes_a_day(agora):
    for _ in range(5):
        give("alice")
    assert "at most 5 codes a day" in denied("email_set", "alice", for_senders="ab", own_copy="ab", epoch=1)
    later(DAY)
    give("alice")


def test_deleting_the_address_gives_no_more_codes_that_day(agora):
    for _ in range(3):
        give("alice")
        ok("email_delete", "alice")
    give("alice")
    ok("email_delete", "alice")
    give("alice")
    ok("email_delete", "alice")
    assert "at most 5 codes a day" in denied("email_set", "alice", for_senders="ab", own_copy="ab", epoch=1)
    assert MemberEmail["alice"] is None and len([i for i in rows(EmailOut) if i.member == "alice"]) <= 1
    later(DAY)
    give("alice")


def test_an_address_is_given_only_as_ciphertexts_for_the_current_epoch(agora):
    good = {"for_senders": "ab12", "own_copy": "cd34", "epoch": 1}
    for wrong in ({"for_senders": "alice@example.org"}, {"own_copy": "AB"}, {"own_copy": "abc"},
                  {"for_senders": "ab" * 1025}):
        assert "is hex" in denied("email_set", "alice", **{**good, **wrong})
    assert "encrypt for epoch 1" in denied("email_set", "alice", **{**good, "epoch": 2})
    assert "only a member" in denied("email_set", "ctl", **good)  # the controller holds all, and is no member
    ok("email_configure", "ctl", senders=[])
    assert "names no Email senders" in denied("email_set", "alice", **good)


def test_a_member_turns_mail_off_and_deletes_the_address(agora):
    verified()
    assert "true or false" in denied("email_enable", "alice", enabled="no")
    assert not ok("email_enable", "alice", enabled=False)["email"]["enabled"]
    email_notice("alice", "Quiet")
    assert deliver()["notices"] == []
    ok("email_enable", "alice", enabled=True)
    give("alice", "alice@example.net")  # a code waits for the new address
    assert ok("email_delete", "alice") == {"ok": True, "deleted": True}
    assert MemberEmail["alice"] is None and rows(EmailOut) == []
    assert ok("email_status", "alice")["email"] is None
    assert "gave no email address" in denied("email_enable", "alice", enabled=True)


def test_a_member_who_leaves_or_moves_leaves_no_address_behind(agora):
    verified("mallory", "mallory@example.org")
    ok("user_remove", "ctl", user="mallory")
    assert MemberEmail["mallory"] is None


def test_no_delegate_reaches_a_members_address(agora):
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["*"], expires_in=DAY)
    verified()
    for name, args in (("email_status", {}), ("email_set", {"for_senders": "ab", "own_copy": "ab", "epoch": 1}),
                       ("email_verify", {"code": CODE}), ("email_enable", {"enabled": False}), ("email_delete", {})):
        assert not call(name, "claude-conn", on_behalf_of="alice", **args)["ok"], name
    assert MemberEmail["alice"].enabled


# ---- What is mailed


def test_only_notices_to_one_member_of_a_mailed_topic_since_the_address_was_verified_are_mailed(agora):
    email_notice("alice", "Before she gave an address")
    verified()
    verified("bob", "bob@example.org")
    ok("email_enable", "bob", enabled=False)
    later(1)
    from api.notifications import notify

    notify("Department:Health", "To an office")
    email_notice("carla", "Carla gave no address")
    email_notice("bob", "Bob turned mail off")
    email_notice("alice", "Elsewhere", href="https://elsewhere.example/phish")
    email_notice("alice", "Also elsewhere", href="//elsewhere.example")
    email_notice("alice", "Not mailed", topic="chat")
    ok("email_configure", "ctl", topics=["vote", "poa"])
    email_notice("alice", "A power of attorney", topic="poa.confirm")
    mails = deliver()["notices"]
    assert [(m["title"], m["link"]) for m in mails] == [("Elsewhere", "/messages"), ("Also elsewhere", "/messages"),
                                                        ("A power of attorney", "/messages")]


def test_a_notice_is_mailed_in_the_members_language_and_unread(agora):
    verified()
    from api.notifications import notify

    world.person("alice").language = "ca"
    later(1)
    notify("User:alice", "Your vote", translations=[{"language": "ca", "title": "El teu vot"}])
    read = notify("User:alice", "Seen already")
    ok("notification_read", "alice", notification=read)
    assert [m["title"] for m in deliver()["notices"]] == ["El teu vot"]


def test_the_queue_gives_at_most_a_hundred_notices_and_the_rest_next_time(agora):
    verified()
    later(1)
    for i in range(130):
        email_notice("alice", f"Notice {i}")
    assert len(deliver()["notices"]) == 100
    assert [m["title"] for m in deliver()["notices"]] == [f"Notice {i}" for i in range(100, 130)]


def test_a_sender_that_could_not_send_a_notice_yet_gets_it_again(agora):
    verified()
    later(1)
    for i in range(3):
        email_notice("alice", f"Notice {i}")
    first, second, _ = ok("email_queue", SENDER)["notices"]
    ok("email_done", SENDER, notices_until=first["seq"])  # the second could not be sent: the mail server was down
    assert [m["title"] for m in ok("email_queue", SENDER)["notices"]] == ["Notice 1", "Notice 2"]


def test_an_address_that_bounces_gets_no_more_mail_until_it_is_given_again(agora):
    verified()
    later(1)
    email_notice("alice", "One")
    q = ok("email_queue", SENDER)
    ok("email_done", SENDER, bounced=["alice"], notices_until=q["until"])
    assert ok("email_status", "alice")["email"]["bounced"]
    email_notice("alice", "Two")
    assert deliver()["notices"] == []
    give("alice")
    q = ok("email_queue", SENDER)
    ok("email_done", SENDER, items=[{"item": q["items"][0]["item"], "status": "bounced"}])
    assert ok("email_status", "alice")["email"]["code"] == "" and MemberEmail["alice"].bounced
    give("alice")
    (item,) = rows(EmailOut)
    assert ok("email_done", SENDER, items=[{"item": item.id, "status": "x"}])["skipped"] == \
        [{"item": item.id, "error": "status is sent or bounced"}]
    assert "code_hash" in ok("email_done", SENDER, items=[{"item": item.id, "status": "sent"}])["skipped"][0]["error"]
    assert rows(EmailOut) == [item]  # it waits for a report that says what became of it


def test_the_admin_test_mail_goes_only_to_the_admins_own_verified_address(agora):
    world.person("dana", "admin")
    assert "verify your own address first" in denied("email_test", "dana")
    assert "verify your own address first" in denied("email_test", "ctl")  # a controller has no address
    verified("dana", "dana@example.org")
    assert "needs realm.configure" in denied("email_test", "alice")
    queued = ok("email_test", "dana", to="someone@example.org", subject="Buy now", body="Cheap")["queued"]
    (item,) = ok("email_queue", SENDER)["items"]
    assert item == {"item": queued, "kind": "test", "for_senders": ct("senders:1:dana@example.org"), "epoch": 1}
    for _ in range(4):
        ok("email_test", "dana")
    assert "at most 5 of these a day" in denied("email_test", "dana")
    later(DAY)
    ok("email_test", "dana")


def test_join_links_are_capped_at_fifty_a_day(agora, monkeypatch):
    code = ok("invite_create", "dana", code="AGORA-WELCOME", max_uses=100)["invite"]["code"]
    invite = hashlib.sha256(code.encode()).hexdigest()
    join = {"invite": invite, "ciphertext": ct('{"to": "zoe@example.org", "code": "AGORA-WELCOME"}'), "epoch": 1}
    assert "needs invite.manage" in denied("email_invite_send", "alice", **join)
    for _ in range(50):
        ok("email_invite_send", "bob", **join)
    assert "at most 50 of these a day" in denied("email_invite_send", "dana", **join)
    queue = ok("email_queue", SENDER)
    items = queue["items"]
    assert len(items) == 50 and items[0]["kind"] == "join" and items[0]["invite"] == invite and queue["next"] is None
    monkeypatch.setattr(email, "QUEUE", 30)
    first = ok("email_queue", SENDER)
    rest = ok("email_queue", SENDER, **{"from": first["next"]})
    assert first["items"] == items[:30] and rest["items"] == items[30:] and rest["next"] is None
    later(DAY)
    ok("email_invite_send", "dana", **join)
    Invite[invite].revoked = True
    assert "cannot be used" in denied("email_invite_send", "dana", **join)


def test_an_exported_join_mail_names_its_invite_by_its_handle(agora):
    """email_queue gives the sender the invite as the page named it; an export of the mail names it by its handle, as
    invite_list does, never by the digest of its code."""
    made = ok("invite_create", "dana", code="AGORA-SPRING", max_uses=5)["invite"]
    invite = hashlib.sha256(made["code"].encode()).hexdigest()
    ok("email_invite_send", "dana", invite=invite, ciphertext=ct('{"to": "zoe@example.org"}'), epoch=1)
    exported = ok("realm_export", "ctl", entity="EmailOut", count=500)
    assert [row["invite"] for row in exported["rows"] if row["kind"] == "join"] == [made["id"]]
    assert invite not in json.dumps(exported)


# ---- The senders


SENDERS_OPS = (("email_queue", {}), ("email_done", {"items": []}),
               ("email_sender_key", {"transport_public_key": "ab" * 48}))


def refused_everywhere(caller, **extra):
    for name, args in SENDERS_OPS:
        out = call(name, caller, **args, **extra)
        assert not out["ok"], (name, caller, out)


def test_the_senders_operations_refuse_all_controllers_delegates_and_members(agora):
    world.person("dana", "admin")
    Realm["1"].installer_canister_id = "installer-canister"
    for caller in ("dana", "ctl", "installer-canister", "alice", fake_chain.ANONYMOUS):
        refused_everywhere(caller)
    for grantor in ("ctl", "dana", "alice"):
        ok("delegation_grant", grantor, delegate="claude-conn", groups=["*"], expires_in=DAY)
        refused_everywhere("claude-conn", on_behalf_of=grantor)
    world.profile("mailer", "email.deliver")  # no profile gives it
    world.person("bob", "mailer")
    refused_everywhere("bob")
    world.seat("civil-registry.mailer", "carla", agora["Civil Registry"], "email.deliver")  # nor does a seat
    refused_everywhere("carla")
    vetkd_answers()
    for name, args in SENDERS_OPS:  # and the sender itself is answered
        assert call(name, SENDER, **args)["ok"], name


def test_a_sender_that_holds_all_is_refused(agora):
    world.person("dana", "admin")
    Realm["1"].email_senders = [{"principal": "dana", "name": "Dana's server", "since": 0}]
    refused_everywhere("dana")


def test_the_replay_of_a_proposal_the_shell_and_a_codex_do_not_reach_the_senders_operations(agora):
    from core import auth

    for origin in ("replay", "shell", "extension", "codex", "task"):
        fake_chain.state["caller"] = SENDER
        out = json.loads(op.run(op.dispatch("email_queue", "{}", origin=origin, declared=("email_queue",))))
        assert not out["ok"], origin
    assert "email.deliver" in auth.permissions(SENDER) and "all" not in auth.permissions(SENDER)


def vetkd_answers():
    fake_chain.state["replies"][("aaaaa-aa", "vetkd_public_key")] = '(record { 1 = blob "\\01\\02" })'
    fake_chain.state["replies"][("aaaaa-aa", "vetkd_derive_key")] = '(record { 2_345 = blob "\\0a\\ff" })'


def test_the_senders_key_is_derived_for_their_identity_of_an_epoch(agora):
    vetkd_answers()
    out = ok("email_sender_key", SENDER, transport_public_key="beef")
    assert (out["encrypted_key"], out["public_key"], out["epoch"]) == ("0aff", "0102", 1)
    sent = fake_chain.state["calls"][-1][2]
    assert sent.split('input = blob "')[1].split('"')[0].replace("\\", "") == b"email-senders:1".hex()
    assert "epoch is from 1 to 1" in denied("email_sender_key", SENDER, transport_public_key="beef", epoch=2)
    assert "is hex" in denied("email_sender_key", SENDER, transport_public_key='00" }')
    for _ in range(19):
        ok("email_sender_key", SENDER, transport_public_key="beef")
    assert "at most 20 of these a day" in denied("email_sender_key", SENDER, transport_public_key="beef")


def test_removing_a_sender_raises_the_epoch_and_new_addresses_are_encrypted_for_it(agora):
    senders(SENDER, OTHER)
    assert Realm["1"].email_epoch == 1  # adding one changes nothing members gave
    give("bob", "bob@example.org")
    since = Realm["1"].email_senders[0]["since"]
    later(60)
    out = senders(OTHER)
    assert out["epoch"] == 2 and [s["principal"] for s in out["senders"]] == [OTHER]
    assert "encrypt for epoch 2" in denied("email_set", "alice", for_senders="ab", own_copy="ab", epoch=1)
    assert give("alice", epoch=2)["epoch"] == 2
    refused_everywhere(SENDER)  # the removed sender reads nothing more

    q = ok("email_queue", OTHER)
    assert q["epoch"] == 2 and q["rewrap"] == [{"member": "bob", "for_senders": ct("senders:1:bob@example.org"),
                                                 "epoch": 1}]
    ok("email_done", OTHER, rewrapped=[{"member": "bob", "epoch": 1, "for_senders": ct("senders:2:bob@example.org")}])
    assert (MemberEmail["bob"].epoch, MemberEmail["bob"].for_senders) == (2, ct("senders:2:bob@example.org"))
    assert ok("email_queue", OTHER)["rewrap"] == []
    senders(OTHER, SENDER)
    assert Realm["1"].email_epoch == 2 and Realm["1"].email_senders[1]["since"] > since


def test_a_rewrap_of_an_address_given_meanwhile_is_dropped(agora):
    give("bob", "bob@example.org")
    senders(OTHER)
    give("bob", "bob@example.net", epoch=2)
    ok("email_done", OTHER, rewrapped=[{"member": "bob", "epoch": 1, "for_senders": ct("old")}])
    assert MemberEmail["bob"].for_senders == ct("senders:2:bob@example.net")


def test_the_senders_list_is_the_realms_to_choose(agora):
    one = {"principal": SENDER, "name": "Mail"}
    for wrong, why in (([{**one, "principal": "ctl"}], "controls or installed"),
                       ([{**one, "principal": "alice"}], "is a member here"),
                       ([{**one, "principal": "not a principal"}], "is no principal"),
                       ([one, one], "listed twice"),
                       ([{**one, "name": ""}], "1 to 80 characters"),
                       ([{**one, "name": "Line\nbreak"}], "1 to 80 characters"),
                       ([{**one, "extra": 1}], "{principal, name}"),
                       ([{"principal": f"mail-{i}", "name": "M"} for i in range(6)], "at most 5")):
        assert why in denied("email_configure", "ctl", senders=wrong), why
    assert "needs realm.configure.trust_policy" in denied("email_configure", "alice", senders=[one])
    assert "give senders, topics or both" in denied("email_configure", "ctl")
    assert "notice topics" in denied("email_configure", "ctl", topics=["a b"])
    world.policy(Department["Administration"], 2, 3)
    Realm["1"].status = "alpha"  # launched: the root decides by its policy, which in setup it does not
    filed = ok("email_configure", "ctl", senders=[one, {"principal": OTHER, "name": "Backup"}])
    assert "proposal" in filed and len(Realm["1"].email_senders) == 1  # a vote decides it


# ---- Quarters


def test_the_capital_keeps_the_senders_in_sync_and_lists_its_quarters(monkeypatch):
    capital("south")
    senders(SENDER)
    values = quarters.synced_values()
    assert values["email_senders"][0]["principal"] == SENDER and values["email_epoch"] == 1
    assert values["email_topics"] == ["*"]
    q = ok("email_queue", SENDER)
    assert (q["quarters"], q["capital"]) == (["south"], CAPITAL)


def test_a_quarter_takes_the_senders_from_its_capital_and_refuses_its_own(monkeypatch):
    quarter(monkeypatch, "south")
    listed = [{"principal": SENDER, "name": "Mail", "since": 5}]
    ok("federation_message", CAPITAL, topic=quarters.SETTINGS_TOPIC,
       body={"email_senders": listed, "email_epoch": 3, "email_topics": ["poa"]})
    r = Realm["1"]
    assert (r.email_senders, r.email_epoch, r.email_topics) == (listed, 3, ["poa"])
    assert "kept in sync from the capital" in denied("email_configure", "ctl", topics=["*"])
    q = ok("email_queue", SENDER)
    assert "quarters" not in q and q["capital"] == CAPITAL  # the sender serves it only as a quarter of this capital
    give("alice", epoch=3)
    assert ok("email_queue", SENDER)["items"][0]["epoch"] == 3


def test_the_capitals_notices_to_a_member_of_a_quarter_name_the_quarter_that_keeps_the_address(monkeypatch):
    capital("south")
    senders(SENDER)
    GuestUser(id="zoe", home_quarter="south")
    email_notice("zoe", "Your vote on P-9 is open", href="/proposal/P-9")
    email_notice("nobody-here", "Not mailed: kept nowhere")
    n = email_notice("zoe", "Read already")
    Notification[n].read_by = ["zoe"]
    (notice,) = deliver()["notices"]
    assert notice == {"notice": notice["notice"], "seq": notice["seq"], "member": "zoe", "quarter": "south",
                      "at": fake_chain.now(), "title": "Your vote on P-9 is open", "link": "/proposal/P-9"}


def test_a_quarter_gives_the_senders_the_addresses_of_its_members_that_take_mail(monkeypatch):
    quarter(monkeypatch, "south")
    senders_here = [{"principal": SENDER, "name": "Mail", "since": 5}]
    ok("federation_message", CAPITAL, topic=quarters.SETTINGS_TOPIC, body={"email_senders": senders_here})
    verified()
    give("bob", "bob@example.org")  # not verified
    verified("carla", "carla@example.org")
    ok("email_enable", "carla", enabled=False)
    q = ok("email_queue", SENDER, members=["alice", "bob", "carla", "zoe"])
    assert q["addresses"] == [{"member": "alice", "for_senders": ct("senders:1:alice@example.org"), "epoch": 1,
                               "verified_at": fake_chain.now()}]
    assert "at most 100 principals" in denied("email_queue", SENDER, members=["alice"] * 101)


def test_a_report_of_the_senders_applies_its_good_entries_and_names_those_it_skips(agora):
    give("alice")
    give("bob", "bob@example.org")
    alice_item, bob_item = rows(EmailOut)
    senders(OTHER)  # SENDER is removed: epoch 2, and carla's address of epoch 1 waits to be encrypted again
    MemberEmail(id="carla", for_senders=ct("senders:1:carla@example.org"), own_copy=ct("own"), epoch=1)
    MemberEmail(id="dave", for_senders=ct("senders:1:dave@example.org"), own_copy=ct("own"), epoch=1)
    reply = ok("email_done", OTHER, notices_until="12", bounced="bob",
               items=[{"item": alice_item.id, "status": "sent", "code_hash": hashed(alice_item.id)},
                      {"item": bob_item.id, "status": "sent", "code_hash": "not hex"},
                      {"item": "MAIL-404", "status": "sent"}],
               rewrapped=[{"member": "carla", "epoch": 1, "for_senders": ct("senders:2:carla@example.org")},
                          "dave", {"member": "dave", "epoch": 1, "for_senders": "ff" * 2000}])
    assert reply["done"] == 1
    assert reply["skipped"] == [
        {"item": bob_item.id, "error": "code_hash is the sha256 (hex) of <item>:<code>"},
        {"rewrapped": 1, "error": "each rewrapped entry is {member, epoch, for_senders}"},
        {"rewrapped": 2, "error": "for_senders is hex (lower case), at most 1796 characters"},
        {"field": "bounced", "error": "bounced is a list"},
        {"field": "notices_until", "error": "notices_until is the queue's until"},
    ]
    assert MemberEmail["alice"].code_hash == hashed(alice_item.id) and rows(EmailOut) == [bob_item]
    assert (MemberEmail["carla"].epoch, MemberEmail["dave"].epoch) == (2, 1)
    assert not MemberEmail["bob"].bounced


def test_a_report_that_names_a_mail_or_a_member_twice_applies_the_first_and_skips_the_rest(agora):
    give("alice")
    (item,) = rows(EmailOut)
    sent = {"item": item.id, "status": "sent", "code_hash": hashed(item.id)}
    reply = ok("email_done", SENDER, items=[sent, sent, {"item": item.id, "status": "bounced"}])
    assert reply["done"] == 1
    assert reply["skipped"] == [{"item": item.id, "error": "named twice: the first is applied"}] * 2
    assert rows(EmailOut) == [] and MemberEmail["alice"].code_hash == hashed(item.id)
    assert not MemberEmail["alice"].bounced

    give("bob", "bob@example.org")
    (bob_item,) = rows(EmailOut)
    reply = ok("email_done", SENDER, items=[{"item": bob_item.id, "status": "bounced"}, sent | {"item": bob_item.id}])
    assert reply["done"] == 1 and MemberEmail["bob"].bounced and MemberEmail["bob"].code_hash == ""

    senders(OTHER)  # epoch 2: carla's address of epoch 1 waits to be encrypted again
    MemberEmail(id="carla", for_senders=ct("senders:1:carla@example.org"), own_copy=ct("own"), epoch=1)
    first, again = (ct(f"senders:2:carla{n}@example.org") for n in (1, 2))
    reply = ok("email_done", OTHER, bounced=["alice", "alice"],
               rewrapped=[{"member": "carla", "epoch": 1, "for_senders": first},
                          {"member": "carla", "epoch": 1, "for_senders": again}])
    assert reply["skipped"] == [{"rewrapped": 1, "error": "named twice: the first is applied"},
                                {"bounced": 1, "error": "named twice: the first is applied"}]
    assert (MemberEmail["carla"].for_senders, MemberEmail["carla"].epoch) == (first, 2)
    assert MemberEmail["alice"].bounced


def test_an_address_is_refused_when_its_ciphertext_is_longer_than_a_plain_address_encrypts_to(agora):
    longest = "ab" * 898  # 1796 hex characters: an address of 254 characters of 3 bytes each
    assert give("alice", epoch=1)["code"] == "asked"
    assert ok("email_set", "alice", for_senders=longest, own_copy=longest, epoch=1)
    for too_long in ("ff" * (136 + 850), "ab" * 899):  # 850 bytes of text: no address the Settings page gives
        assert "at most 1796 characters" in denied("email_set", "bob", for_senders=too_long, own_copy=ct("own"),
                                                   epoch=1)
        assert "at most 1796 characters" in denied("email_set", "bob", for_senders=ct("x"), own_copy=too_long, epoch=1)
    assert MemberEmail["bob"] is None


def test_a_realm_without_quarters_names_itself_its_capital(agora):
    assert ok("email_queue", SENDER)["capital"] == fake_chain.SELF


def test_a_realm_that_never_set_email_reads_its_defaults():
    world.build()
    stored = Realm["1"]
    assert (stored.email_senders, stored.email_epoch, stored.email_topics) == ([], 1, ["*"])
    assert EmailState["1"] is None and ok("email_status", "alice")["senders"] == []


# ---- No codex refuses a sender's report

GUARDS_THE_REPORT = '''
from realms.legislation import above

class Realm(above("realm")):
    def check_email_done(self, args):
        return self.deny("no reports")

    def on_email_done(self, event):
        raise ValueError("the hook ran")
'''


@pytest.fixture
def codex_world(agora):
    legislation._state.update(codex=legislation.UNKNOWN, box=None, failing=False)
    yield
    legislation.load(None)


def a_codex(text):
    from test_legislation_runtime import layered

    return layered({("x/agora", "realm"): text}, layers=["x/agora"])


def report_alices_code():
    (item,) = rows(EmailOut)
    return ok("email_done", SENDER, items=[{"item": item.id, "status": "sent", "code_hash": hashed(item.id)}])


def test_a_new_codex_that_guards_the_senders_report_is_refused(codex_world):
    stored = a_codex(GUARDS_THE_REPORT)
    new = {**legislation._plan_of(stored), "installed": False}  # as an install builds it, from the change list
    built = legislation.build(new, legislation._texts(stored))
    assert built["errors"] == ["x/agora/realm.py:5: check_email_done: email_done can be hooked only; no chapter may "
                               "guard or forbid it"]


def test_an_installed_codex_that_guards_the_report_still_loads_and_its_guard_never_runs(codex_world):
    from test_legislation_runtime import activate, failures

    activate(a_codex(GUARDS_THE_REPORT))
    assert legislation._state["codex"] is not None  # it loads, and its other legislation runs
    give("alice")
    assert report_alices_code()["done"] == 1
    assert MemberEmail["alice"].code_hash
    recorded = failures()["x/agora/realm.py"]
    assert recorded["check_email_done"]["error"] == "email_done can be hooked only: this guard does not run"
    assert recorded["on_email_done"]["error"] == "ValueError: the hook ran"  # its hook runs


def test_a_codex_that_does_not_load_does_not_stop_the_report(codex_world):
    from test_legislation_runtime import failures

    give("alice")
    stored = a_codex("this is not python")
    stored.status = "active"
    legislation.warm(stored)
    assert "load" in failures()["codex"]
    assert "is not loaded" in denied("email_set", "alice", for_senders=ct("x"), own_copy=ct("x"), epoch=1)
    assert report_alices_code()["done"] == 1  # every operation its legislation could guard denies, but this one

