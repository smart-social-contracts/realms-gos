# Quarters and federation

One canister holds a few thousand members comfortably. A larger realm becomes a **federation**:
a **capital** canister plus **quarters**, each a full realm canister running the same code. The
code is [`api/quarters.py`](../../src/realm_backend/api/quarters.py) and
[`api/federation.py`](../../src/realm_backend/api/federation.py); the specification is GGG §10
([spec](../ggg/spec.md)), and the original design is in [quarters-design.md](../project/quarters-design.md).

```mermaid
flowchart TB
    C[Capital<br/>directory, federal votes] --- Q1[Quarter 1]
    C --- Q2[Quarter 2]
    C --- Q3[Quarter 3]
    U((member)) -->|home quarter| Q2
```

## Key facts

| | |
|---|---|
| Capacity | 2,000 members per quarter (10 on test networks). A new quarter is wanted at 90%. |
| Size | At most 500 quarters. |
| Quarter status | `setup` → `active` ⇄ `suspended`; `active` → `splitting`, `merging` → `active` |
| Membership | Each member belongs to one **home quarter**. Elsewhere they are a guest with read-only rights. |
| Trust | A quarter accepts federation calls only from canisters it has registered (the capital holds `quarter.sync` on it, and the reverse). |

## Building a federation

Every quarter operation that changes the federation is governed realm-wide.

```bash
# on the capital: add a quarter canister
realms realm call capital quarter_register '{"quarter": "<canister id>", "name": "North"}'

# on the new quarter: accept the capital
realms realm call north quarter_join_federation '{"capital": "<capital canister id>"}'

# activate it, set capacity and the join mode
realms realm call capital quarter_configure '{"quarter": "<canister id>", "status": "active"}'
```

`quarter_deregister` removes a quarter; `quarter_secede` lets a quarter leave and run on its own. A
quarter that leaves ends the federal votes it holds open, and withdraws its local vote on each: they are
its capital's to decide, so none of their actions runs there.

## Joining and moving

- `join_targets` (public) suggests the least-populated active quarter. The capital takes joins
  only until it has quarters. If the codex has an `assign_quarter` hook, the hook may choose
  instead (for example, by region). A layered codex's `compute_realm_join` may instead keep neighbours
  together: given the joiner's optional `home_zone` and the quarters below capacity with the zones
  each holds members of, it may choose the quarter that holds the joiner's zone.
- `quarter_directory` (public) lists the capital and every quarter with its population and codex. The
  districts each quarter's members live in, with how many, are reported in `quarter_sync` for the
  capital's placement alone: a small count singles out a person, so no reply carries one.
- `scale_status` (public) compares populations with the capacity.
- `self_change_quarter` moves your membership to another quarter. The old quarter keeps a signed
  `Forward` record and makes you a guest there. Only an active member moves. Where you are a member
  already, the move changes nothing of your membership, status or profiles there: a suspension there
  stays, and a ban there refuses the move. Elsewhere you arrive as a new member with the member profile.
  How a move ends is in [A member on the move](#a-member-on-the-move).

The UI calls the active quarter with `quarter.read` / `quarter.run` from
[`realm.ts`](../../src/realm_frontend/src/lib/realm.ts), and the capital with `read` / `run`.

## The directory of homes

GGG gives each member one home quarter, and has the capital place new members. The capital keeps
the realm's **directory of homes** (`HomeQuarter`, the realm's own record, which no `ggg_` read
returns): the quarter each member of its quarters lives in. Its own members need no row.

- A join or an addition on a quarter (`realm_join`, `user_add`, `user_import`) first asks the capital
  for the home (`quarter_home`, step `claim`), before it writes anything. Someone who lives in another
  quarter is refused; a capital that does not answer refuses the join with a sentence to try again,
  and the invite code is not used. A code the capital redeems for the quarter claims the home in the
  same message. Once the capital has answered, the quarter makes its checks again (the code, the
  membership), since another join may have come in meanwhile. A join or an addition refused after the
  claim releases the home again, unless the person is a member there after all. Only a trap, which
  undoes the quarter's writes but not the capital's, leaves a home behind; the person can still join
  that quarter.
- A move is the capital changing the home: the quarter they live in lets them go (`move`), the quarter
  they move to takes them in (`arrive`) only when the directory has them moving from its sender to it,
  and a move the destination refuses is taken back (`cancel`). The quarter left reads the member
  again once the capital has let them go: one suspended, banned or removed meanwhile does not move.
- A suspension or a ban leaves the home as it is. A removal (`user_remove`) releases it. A quarter
  whose capital does not answer, or refuses, tells it again at each catch-up, so leaving never waits
  for the capital; the removal's reply says so in `note`. Someone who is a member there again by then
  keeps the home.
- A quarter lists the members it had before the directory existed, 500 at each catch-up. People held
  by two quarters are noted on their row, not moved: `home_conflicts` shows them to the realm's people,
  and the realm removes nobody by itself. A removal from one of the two settles it: where it was not
  the home, the quarter is no longer noted; where it was, the other quarter becomes the home. Until a
  quarter has listed them all, a member the directory does not know counts as living there.
- A quarter that was deregistered holds no homes: the people its rows name may join another quarter.
  One registered again, or with another capital, lists its members again: the capital's answer to its
  sync names the row it keeps of the quarter (`registered_row`).
- A realm without quarters makes no call and writes no row. A quarter whose capital is of the release
  before (no `quarter_home`) works as before, without a directory.
- The capital trusts its registered quarters about who their members are: a join, a listing or a move a
  quarter reports is taken on that quarter's word, and nothing the person does confirms it to the capital.
  An arrival its directory does not have is taken only from another registered quarter that has not listed
  its members yet.

## A member on the move

GGG gives each member one home quarter, and fixes the electorate of a vote when it opens. A move keeps
both, with the directory of homes as the one place that orders what happens to a person:

- From the first call of `self_change_quarter` to the end of the move the member is **on the move**
  (`Member.moving_to` and `moving_since`, the realm's own fields, which no `ggg_` read returns). The
  mark is written before any call. Until the move ends a second move is refused, they cast no vote
  (`members.may_act_now`, which `proposal_vote` asks), and the population the quarter reports leaves
  them out. They stay in the electorate meanwhile: a vote they cast before still counts, and a veto
  holder on the move still holds a vote open, since the move may end here.
- A vote cast before the move stays where it was cast, in the tally of the quarter left. The quarter
  entered counts them from its next vote, since the membership there is new, or active again, from the
  arrival. So a person counts once in a federal vote, in the leg of the quarter where they voted. A
  move neither carries a vote nor takes one out.
- The move ends with the destination's answer. Without one (a reject, a lost reply), the capital's
  directory says how it ended (step `cancel`). If they still live here, the move ends and they act here
  again; if they were taken in there, the move is made. If the capital doesn't answer either, they
  stay on the move until `move_cancel` (their own) or a catch-up at least an hour later
  (`MOVE_WAIT`) asks the directory again. The mark is stored, so this holds after a trap or an
  upgrade. On the capital the directory is its own, so a move ends within its call; only a trap
  leaves one, which `move_cancel` ends.
- A status given during a move (suspended, banned, inactive) holds here, and it ends the move unless
  the destination has already taken them in. The directory's order decides: an arrival the capital
  hears of after the move was ended is refused. If they were taken in first, they live there now, and
  the reply's `note` says so. A removal during a move works as at any other time, and the arrival is
  then refused.
- A move that is made ends what the mover held in the departments of the quarter left
  (`orgs.end_office_of`): their seats, the seats of the agents they supervise there (an agent needs a
  supervisor in its department, I-ORG-3), and the departments they head. They are a guest there now,
  and a guest acts in nobody's name. The move's confirmation lists all of it, and the reply's
  `seats_ended` says which seats ended. A move that ends here changes no seat. An organization's
  representatives stay as they are. A seat in a department is held only by a member of that canister,
  or by an agent (`org_appoint` refuses a guest before any vote is filed): a ban or a suspension in the
  quarter a person lives in so reaches every seat they hold.
- Those who moved under the release before kept their offices in the quarter left. They end once after
  the upgrade: on a quarter at its catch-ups, on the capital by a timer, 200 moves at a time
  (`end_offices_of_movers`). A department left with nobody acting in its seats is noted in
  `realm_monitor`'s `notes` until they are filled.
- Joining a second quarter directly (`realm_join`) is the same question, and the directory answers it
  the same way: a person who lives in one quarter is refused in another.
- A passport proof stays with the quarter left. The verifier gives one answer per passport for the whole
  realm, whose capital is the requester, so it does not give it again for the new quarter. The move's
  confirmation says so to a member who holds one.

Between releases:

- A destination of this release says in its answer that the directory has taken the home
  (`home_taken`). For one of the release before, which keeps no directory, the quarter left tells the
  capital instead (step `moved`), and tells it again at each catch-up while the capital does not answer.
  The capital takes it only from the quarter its directory has the member living in, only for the move
  that quarter let them make, and only to a quarter registered there. Said twice, or after the
  destination took them in itself, it changes nothing.
- A quarter whose capital is of the release before keeps no directory: a move without an answer
  leaves the member here, as before.

## Keeping in sync

`quarter_sync`, called on a quarter, reports its population, codex and the zones its members live in
to the capital and takes the capital's directory back, with the zones the realm defines: its codex
defines its districts on the capital alone, and a quarter defines the same by id (a repeat redefines in
place; a zone the quarter defined itself stays). The capital flags a quarter whose codex **drifts** from its own.
`federation_message` carries the other messages between registered canisters, each sent by the
operation it belongs to: `user.arrive` by a member's move, `quarter.secede` by a secession, the settings
by their change, a codex by its install and revert, a federal vote by its own operations. Nobody sends
one by hand, an admin or a controller included, and a canister refuses a topic it does not handle. The
capital's codex reaches a quarter in every answer to `quarter_sync`.

A call between the capital and a quarter carries the checksum of the codex its sender runs, and the
receiver records it. A new layered codex reaches the quarters at one switch time: the capital announces
it, each quarter stages it from the capital, and the capital flags a quarter that is not ready by then as
non-compliant ([the layered codex, §9.5](../codices/layered-codex.md#95-updating-a-realms-own-quarters)).

A realm can also take legislation from other realms it chooses by vote, its **sync sources**, with
no parent realm. Those links, the releases a sync source publishes, how a follower installs them, and
how a new codex reaches a realm's own quarters at one switch time are in
[The layered codex](../codices/layered-codex.md) (not built yet).

### What a sync carries

A quarter syncs when it starts and then every `sync_every` seconds, an hour at least. Every quarter of a federation
does, so what a sync costs is paid in each of them every hour, and what it carries must not grow with the size of the
federation when nothing has changed.

The capital notes each change a quarter takes from it in a log of the last 256 (`SyncChange`, `core/sync_log.py`, a ring
of rows that are written over, never deleted): a quarter's row of the directory (it joined, left, was configured, reported
another codex or was judged differently, or its population moved by a hundredth of what a quarter takes, 20 members at the
default), a zone the realm defines, the synced settings, the sweep rules. What every quarter does every hour is no change:
its `last_sync` and a population that moved by less. A quarter's report carries the **cursor** it holds, `have`: the number
of the last change it took and when that one was made. The answer carries what came after it:

| Part of the answer | When it carries something |
|---|---|
| `directory` | the capital's own row, always; the rows of the quarters that changed. `removed` names those that left |
| `zones` | the zones defined or changed |
| `settings`, `sweep` | only after a change of a synced setting or of the sweep rules |
| `codex`, `index`, `sync_every`, `official_timezone`, `rev` | always: they are a few bytes, and `rev` is the cursor to present next time |

A quarter with no cursor, one whose cursor is ahead of the log or names a change that is not the log's (the capital was
restored from a snapshot), one further behind than the log keeps (256 changes), and one whose cursor was read before the
capital last **started** is answered with everything, as every quarter always was. The cursor names the epoch of the log,
a time the capital sets at every install and upgrade: an upgrade may serve what it did not serve, and a capital rolled
back to a release that has no log changes what it serves without a note, so that its log reads, on the next upgrade, as
it did when the quarter last synced. Each quarter of a capital that starts again takes everything once, and the changes
after. So does every quarter in its first sync after it starts: the cursor is presented only by a heap that has already
synced, so an upgrade is followed by a full sync. A quarter keeps the cursor only when it has taken the whole answer; a
sync that failed, or could not read an image or the join screen, is asked for again from the old one.

The quarter's report is cheap too. It carries the population and codex, and the **census** of the zones its members live
in only when a member moved into or out of one since the capital last took it (and in its first sync). The capital writes
a row only where a field differs, and a quarter does the same with the directory, the zones and its settings, so a sync
that changes nothing writes nothing but the quarter's `last_sync` on the capital. A report that changed nothing worth a
note (the same, or a population that moved by less than a step, or another census) leaves no audit event either: every
quarter reports every hour, and the audit log keeps only `EVENTS_KEPT` events of a kind.

What a quarter shows of another quarter is therefore as of that row's last change: its `last_sync`, not that of its last
sync (a row that carried it would change at every sync), and its population, the one the row last told the quarters (a
row that travels for another reason tells the population it has), which is within a hundredth of the capacity of the truth
(a quarter that is full to within 20 members may be offered a member), in a delta as in a full answer. A quarter's first
report tells whatever population it reports, under a step or not, so that its row carries one that stays; a row that told
none (from before the population was kept) shows the quarter's own until the quarter reports, and tells a fall to 0 as
well as a first population. The capital's own list keeps both exact, and nothing reads the other quarters' `last_sync`.

The two ends need not be the same release. A quarter that presents no cursor, which is what the previous release does,
is answered with everything; a quarter that gets an answer without `rev` or `delta`, from a capital on the previous
release, takes it as it always did and never presents a cursor. Both stay correct and as slow as before until both
ends are upgraded, in either order.

## What the realm sets for its quarters

A realm has one face, so its quarters share some settings and keep others
([#528](https://github.com/smart-social-contracts/realms-gos/issues/528)).

| Group | Settings | Rule |
|---|---|---|
| **Identity** | the realm's name (each quarter keeps its own quarter label), logo, background image and colours (branding), manifesto, the realm's terms text, lifecycle stage | **Kept in sync from the capital** |
| **Join screen** | what people accept before they join, which the realm's host sets on the capital (`host_join_screen`) | **Copied from the capital:** a push carries the text's SHA-256, and a quarter that holds another text reads it once. Each quarter keeps its own copy, with its own history of changes. A realm or quarter without one shows its marketplace's |
| **Shared foundations** | accounting currency, the languages offered, the tokens its host adds or withdraws | **Kept in sync from the capital** |
| **Local, with a default** | time zone, welcome message | **Copied once when a quarter joins,** then the quarter's own |
| **Not pushed as settings** | voting rules (window, threshold, quorum) | They belong in the codex |
| **Not pushed** | registration: `quarter_join_mode` is the capital's already, through `quarter_configure`, and `open_registration` is each quarter's own; capacity, the capital's through `quarter_configure`; notification settings, departments, members, treasury | Local, or the capital's already |

**Kept in sync from the capital.** The capital owns these values and a quarter cannot change them. A
realm-wide vote changes them on the capital, with the usual operations (`realm_configure`,
`realm_configure_branding`, `realm_configure_tokens`, `realm_configure_trust_policy`), and the capital pushes
them to every quarter. The fields are `Realm.name`, `manifesto`, `terms`, `logo_url`, `background_image_url`,
`primary_color`, `accounting_currency`, `accounting_currency_decimals`, `languages`, `status`,
`identity_verifiers`, `shared_tokens_json`, `network` and `can_test_mode` (`SYNCED` in [`api/quarters.py`](../../src/realm_backend/api/quarters.py)). The manifesto and the terms text are at
most 20,000 characters each: they travel whole with every push, whose record holds 65,536.
`network` and `can_test_mode` are the capital's install facts, which no vote changes: a quarter runs on its
capital's network and as its capital was installed. A quarter that Casals builds is installed with neither, and
until its first sync counts as production. They choose the threshold key the quarter signs with
([`core/ic_keys.py`](../../src/realm_backend/core/ic_keys.py)), and whether a test build takes test settings and a
test registry's proofs in it, as it does in its capital.
The push also carries the capital's `token_canister_id`. A quarter whose currency changes takes the ledger of its own
token of that symbol, which is active from then on even if the quarter had deactivated it, else the capital's. Until
that symbol is a token of the quarter, it bills nothing in it: the quarter registers it as any other.
The quarter's label is not the realm's name: it is the `name` under which the capital registered the
quarter, which the quarter learns with the directory, as it learns its `index`. Only the capital can
rename a quarter's label, with `quarter_configure` and its `name`; the quarter itself cannot. A realm that joins as a quarter takes the capital's identity at its first sync, and its
former name is dropped. A quarter that secedes keeps the values it last received, and they are its
own to change from then on.

**A different currency cannot join.** Amounts are integers in units of 10**decimals, so changing a
realm's accounting currency, or only its decimals, would rescale its books. A realm whose currency code
or decimals differ from the capital's therefore cannot join as a quarter: `quarter_join_federation`
refuses, with an error that says to change the currency first, through the realm's own governance. A
realm that has not chosen a currency yet (a blank code) takes the capital's code and decimals. The join
reads the capital's public `realm_info`, which holds the currency code and decimals, the time zone and
the welcome message.

One list of synced fields drives the parts of the mechanism, which uses the capital-to-quarter channel
the federation already has (`quarter.sync`):

- **Push.** Any operation that changes a synced field on the capital triggers it: the three
  `realm_configure` operations, `setup_launch` for the stage, and any other that writes one. The
  capital first writes its own values and then sends the current values of all synced fields to every
  active quarter with `federation_message` (topic `realm.settings`), which no member or chapter can
  relay. A quarter accepts it from its capital only and writes the fields directly. The message always
  carries the whole set, so a repeated or late one does no harm.
- **Images travel as digests.** A branding image is a data URL of up to 960,000 characters, too big to
  send with every push and sync, or to keep in a message's record, and two of them with the rest of
  `realm_info` may not fit in the 2 MiB a reply to another canister may be. The push and the sync carry
  each image's sha256 instead, which the capital takes once after each change, and a quarter whose image
  differs reads that image alone from the capital's public `realm_image`. The quarter writes the other
  settings first: an image it cannot read now holds up none of them, keeps its old digest, and is read
  again at the next sync; its reply says so (`images_error`).
- **A quarter that fails does not stop the push.** The capital's relay of a `federation_message` to all
  its quarters stops at the first quarter it cannot reach: the failed call raises and the operation
  traps. The settings push instead sends each quarter a message of its own, as the messages that carry
  a codex do ([the layered codex, §9.5](../codices/layered-codex.md#95-updating-a-realms-own-quarters)),
  and records each quarter's reply, a failure included, in the `FederationMessage` of that message. A
  quarter on an older release answers `ok` to a topic it does not know and applies nothing: a reply that
  does not say what it `configured` is recorded as a `Conflict`, to upgrade the quarter. The
  capital's value stands, so one quarter cannot stop the realm's name from changing. This differs from
  setting one quarter's zone below, where the quarter is the target and its refusal fails the call.
- **Catch-up.** The capital's answer to `quarter_sync` carries the same set of values, next to the
  directory and the codex, and the quarter applies them. A quarter syncs when it starts after an
  upgrade, on a timer every `sync_every` seconds, and whenever it runs `quarter_sync` itself, so a
  quarter that missed a push, because it was down, upgrading or suspended, has the current values at
  its next sync. The answer also names the capital's time zone, `official_timezone`, which the quarter
  keeps beside its own and `realm_info` shows: the realm's official time is the capital's, and the UI shows
  a realm-wide time in it with the quarter's own time beside it when the two clocks differ. It is not a
  synced setting, so the quarter's own zone stays its own. The capital sets `sync_every` with
  `quarter_configure`, from an hour (the default) to a week, and the quarters learn it at their next sync: pushes on change already exist, so the timer only
  catches up, and each sync carries the whole directory. After an upgrade a quarter syncs within two
  minutes, at a moment its canister id sets, so that quarters upgraded together do not all call their
  capital at once. The error of a catch-up that failed stays in the quarter's `sync_state` until one
  succeeds, so a quarter stuck behind shows why.
- **Refusal.** On a quarter, `realm_configure`, `realm_configure_branding`, `realm_configure_tokens`
  and `setup_step` refuse a call that carries a synced field, with `Forbidden` naming the capital. The
  whole call is refused, before it becomes a proposal, so before any vote on the quarter. The
  operation refuses it again when it runs, because a quarter's state can change during a vote.
- **Federal votes.** A federal vote's action is replayed on the capital and, once the result reaches
  them, in every quarter. When the action changes a synced field, only the capital replays it: the
  change takes effect there and reaches the quarters by the push, and each quarter skips the replay,
  so none answers `Forbidden`.

**Local, with a default.** The time zone and the welcome message are copied once, when a quarter joins
the federation. Only a value still at its default takes the capital's (`UTC` for the zone, empty for
the welcome message): a joining realm that already chose one keeps it. After that the value is the
quarter's own, and a later change on the capital does not follow. The quarter changes it through its
own governance (`realm_configure` on the quarter). The realm may also set it for a quarter by a
realm-wide vote, with `quarter_configure` on the capital and the `quarter` it names; the capital sends
it to the quarter as it does a zone (below). A `welcome_message` with no `quarter` is refused before
any vote, like a `timezone` with none.

**Voting rules are not pushed as settings.** The voting window, threshold and quorum belong in the
codex, which reaches every quarter at one switch time
([The layered codex](../codices/layered-codex.md#95-updating-a-realms-own-quarters)). A pushed setting
would arrive at another moment and bypass the legislation.

**The stage and `setup`.** A quarter that has not launched is in `setup`, configured by its founder
without votes, and the sync does not end that: the quarter applies the other synced fields and leaves
its stage alone. A quarter's `setup_launch` takes the capital's stage instead of `alpha`, and is
refused with `Conflict` while its capital is still in `setup`, and also while the quarter has never
synced, because it does not yet know the capital's stage: it must have its first sync. From then on
the stage is kept in sync like the rest. Whenever a push or a sync changes a quarter's stage, the quarter runs its codex's
`on_stage_change` with the new stage, and `setup_launch`'s hook gets the stage the quarter took.

**What `adopt()` does for a new quarter.** When the capital builds a quarter (`quarter_add`), `adopt()`
has the new quarter join, gives it the capital's `open_registration`, registers it under the `name`
`quarter_add` was given, syncs it and launches it:

- The realm's name is not sent: it reaches the quarter by sync, and the label the quarter shows is the
  one the capital registered. A quarter refuses a synced field in `setup_step` anyway.
- `open_registration` is the starting value of a quarter the capital builds, so that the members it is
  offered to can join. Registration stays local: a realm that joins on its own keeps its own, and
  nothing follows after the build.
- Before the launch, the capital furnishes the quarter with its voting rules and its root department's policy (m, n,
  quorum and `threshold_of`, without the veto holders, who hold no seat there). A launch needs a quorum.
- The launch (`setup_launch`) comes right after the first sync, which brings the realm's name the launch
  needs, and the quarter takes the capital's stage at once.
- The quarter stays pending, and `adopt()` looks again every `ADOPT_EVERY` seconds, until the first
  sync and the launch have both succeeded, skipping the steps already done.

## Identity proofs through the capital

A verifier the realm trusts (`identity_verifiers`, [`core/verifiers.py`](../../src/realm_backend/core/verifiers.py))
gives a person one identifier per requester and scope, and refuses a second answer from the same passport within
them. If each quarter were its own requester, one passport could make a member in every quarter. So the capital is
the realm's one requester, and the quarters reach the verifier through it:

1. A member of a quarter submits a proof (`identity_submit` with a trusted issuer and an empty `ref`). The quarter
   asks its capital, `quarter_identity_request`. The capital makes the request with its own settings of the verifier
   (scope, mask, minimum age), keeps which quarter it made it for (`VerifierRequest`: the verifier's canister, the
   request number, the quarter; no person) and passes the verifier's reply back. The quarter keeps the pending identity.
2. The member scans the request with the phone, and submits the `ref` again. The quarter asks its capital,
   `quarter_identity_answer`, which reads the verifier's answer for the quarter it made the request for, and for no
   other, and passes it back unread.
3. The quarter checks the answer as a realm without quarters does, with the capital as the requester, and keeps the
   identity, its status and the person's identifier (`Identity.subject`).

Both operations need `quarter.sync`, which a registered quarter's canister holds at its capital, and a quarter refuses
them: it asks for no one. The verifiers themselves are a synced setting, so a quarter shows the capital's.

## Registration letters through the capital

A registration letter ([`core/letters.py`](../../src/realm_backend/core/letters.py)) carries the code of an invite that
also verifies who joins with it, as a person of the realm's census. One census record must make one member of the whole
realm, so the capital makes every letter (`identity_invite_create`, which a quarter refuses) and keeps, for each record,
the letter in force and who joined with one (`CensusRecord`, under a fingerprint of the record).

A newcomer who brings the code to a quarter is redeemed as with any code of the capital's (`quarter_invite_redeem`). The
reply also carries the fingerprint, and the quarter keeps the verified identity: kind `registry`, issued by the capital,
with the fingerprint as its `Identity.subject`. It goes with the member when they move to another quarter
(`user.arrive`), since a letter cannot be used again there. Neither the audit log nor the record of the message keeps it.

## Time zones in a federation

Quarters can lie in different time zones, and each is a full realm with its own `Realm.timezone`. The zone is
one of the two settings that are local, with a default (above).

- A new quarter **starts on its capital's zone,** copied once by `quarter_join_federation` when the
  joining realm is still on `UTC` (not yet chosen): the join reads the capital's public `realm_info`, and a
  capital that cannot be reached is not joined. A realm that already chose a zone keeps it. After
  that the zone is the quarter's own.
- A quarter **changes its own zone** with `realm_configure`, governed on the quarter as today.
- The realm **sets a quarter's zone** by a realm-wide vote on the capital. The capital sends it to the
  quarter over `quarter.sync` (a `federation_message` of topic `quarter.local_settings`, which only
  `quarter_configure` sends and no member or chapter can relay) before it writes anything else, and the
  quarter applies it; a quarter that refuses it or cannot be reached fails the call, and nothing changes.
  A malformed name, or a `timezone` with no `quarter`, is refused before any vote.

```bash
realms realm call capital quarter_configure '{"quarter": "<canister id>", "timezone": "Asia/Tokyo"}'
```

The codex never sets a zone. Two clocks have separate jobs:

| Clock | Zone | Used for |
|---|---|---|
| The realm's official time | the capital's | realm-wide votes, their deadlines and working days; a realm-wide `effective_at` as people see it; the official journal |
| A quarter's local time | the quarter's | its own departments' deadlines and working days; the local time its members see |

Realm-wide counts are made on the capital. A federal vote's deadline is set there once, as an instant,
and every quarter's leg keeps it. A quarter never counts on the capital's clock, and its own votes, its
root department's included, use its own zone. The UI shows a realm-wide time in the official time, with
the quarter's local time beside it when they differ. The journal on a quarter issues nothing and shows
the capital's.

An `effective_at` is an exact UTC instant, so a codex switch at that time happens at the same moment
in every quarter. The rules are in [The layered codex](../codices/layered-codex.md#45-the-self-api-at-least).

## Federal votes

Some decisions belong to the whole federation. `federal_vote_propose` opens a vote on an action
`{op, args}`; every active quarter holds a local vote, and the capital combines the results under
the federation's **rule** (set with `quarter_configure`):

| Rule field | Values | Default |
|---|---|---|
| `kind` | `majority_of_quarters` (each quarter's result counts once) or `majority_of_members` (votes are pooled) | `majority_of_quarters` |
| `threshold` | share that must be exceeded, in hundred-millionths (100 % is 100000000) | 50000000 |
| `absent` | what a quarter that did not report means: `wait`, `no` or `ignore` | `wait` |
| `window` | seconds a federal vote is open, above 0 (a window of 0 or less is refused, and the realm's own "no deadline" gives the default) | the realm's own voting window |
| `grace` | seconds after the deadline in which the quarters report their legs | 86400 (a day) |
| `wait_at_most` | under `wait`, how many seconds after the grace the vote waits for the legs still missing; then, under `majority_of_quarters`, each absent quarter counts as one against, and under `majority_of_members` their members' votes are not in the pool, as under any `absent`; `null` waits for as long as it takes | 604800 (a week) |

A vote keeps the rule it opened with. One opened before `grace` and `wait_at_most` existed keeps
its rule, with a day's grace: under `wait` it waits as long as it takes, as it did. GGG leaves the
rule's shape open (`rule : Value`), so the realm sets these with `quarter_configure`: the founder
in setup, a realm-wide vote after the launch, or the codex.

`federal_vote_finalize` settles a quarter's leg and reports it, until the capital has taken it, and at
most once a minute while it has not; on the capital, it decides the vote and runs the action if it passed. The capital decides once every quarter has reported, or once the
deadline and the grace have passed. Absent quarters then count as the rule says, and under `wait`
only once the wait has ended. So whoever calls, and when, the outcome is the same. A quarter takes the
result only once it has reported its own leg or the time to report has ended.
`federal_vote_cancel` withdraws an open vote everywhere. A capital holds at most 100 federal votes
open at once, since each opens a vote in every quarter: another is refused until one ends. `federal_vote_list` shows a vote's action and
the result of running it without what the action's operation keeps secret (`secret=`), as a proposal is
shown, and neither the capital's result nor a quarter's record of the messages that carry the vote keeps
it: the quarters run the action from the vote itself. Each vote it lists names `proposal`, the realm's own proposal that is the
vote's local leg and so its ballot, or "" while the realm has none for it: a page finds a vote's ballot by
that id, never by a title.

The capital tells each quarter how a vote ended, its result or its cancellation, in a message of its
own, so a quarter that is down, upgrading, refuses it or answers what is no reply holds up no other.
Until a quarter has taken it, the capital's leg of that quarter says so (`FederalVoteLeg.owed_to`), and
the quarter's reports bring it again: the first 20 such votes at a report, at most once an hour. A
quarter told again changes nothing. A refusal that would be the same however often it is told (the
quarter does not hold the vote, or does not take the message from this capital) ends it; one that says
the quarter is not ready for it yet (a conflict, or unavailable) does not.

### What the capital checks of what a quarter reports

A quarter is a realm of its own, and its canister is run by its controllers. The capital can't see
inside it, so it checks what it can know itself: its directory of homes, its own records and the
vote's published rule. Everything else is the quarter's word.

| A quarter reports | The capital checks | It takes on the quarter's word |
|---|---|---|
| a leg of a federal vote | the leg names the vote's published action, rule and deadline (`hash`); its numbers are whole and add up (yes, no and abstain at most `eligible`); `eligible` is at most the people the capital knew there while the quarters opened their legs (`FederalVoteLeg.bound`: once the quarter has listed its members, the homes and the memberships noted besides in its directory before it asked, and everyone it took in there until the last quarter answered, so that someone who leaves meanwhile is still counted; before that, the voters the quarter named when it opened its leg, at most what one quarter takes, and that much for a quarter of the release before, which names none); one report, by the deadline and the rule's `grace`. The same report again changes nothing, and another is refused. | how its people voted within those numbers, and its outcome under `majority_of_quarters`: a leg carries counts, never names (GGG) |
| a federal vote one of its members proposes | the proposer is a member of that quarter, as far as the directory knows; the delegate it names, who keeps out of the vote, is no member of another quarter; the capital's own forbids, of `federal_vote_propose` and of the call the vote carries, allow it, as for a vote proposed on the capital | that this member asked for it |
| a member's move | the directory has them moving from that quarter to the one they enter; the census record the move carries is the one the person joined the realm with (`CensusRecord`, kept on the capital), else they arrive without it | their nickname and picture |
| a sweep of its funds to the capital (`quarter_sweep_report`) | the capital has a sweep rule for the quarter's fund and token, and the sweep enters the capital fund that rule names, whatever the report says; the ledger shows it: the block the quarter names is, by ICRC-3 (`icrc3_get_blocks`), its transfer of that amount to the capital's main account with the sweep's id as memo. A ledger without ICRC-3 shows nothing: there a person who found the transfer on the ledger confirms it (`sweep_confirm` with `seen`, decided by the department that owns the fund it enters). Until then the sweep is recorded as `sent`, not booked, and the quarter reports it again at each sweep; `sweep_confirm` looks again. | nothing: what the ledger does not show, and no person confirmed, is not booked |
| its population and zones | nothing it can count: a quarter that has listed its members is held to the directory where it matters, in a vote | the figures, used to place newcomers and to see when the realm needs another quarter |

A quarter sends a sweep's transfer once at a time, never while an answer may still come (ten
minutes). When an answer is lost, it looks for the transfer in the ledger's ICRC-3 log, from where
the log stood before the first send. If it finds the block, that is the sweep's. Only once it has read
the log to its end without finding it does it send the same transfer again. It does not count on the
ledger to answer `Duplicate`, which not every ledger does. On a ledger without ICRC-3 a lost answer
makes the sweep `needs_check`, which a person settles with `sweep_resolve`, as with a sweep the
release before left `sending`.

A block the ledger has already moved to an archive canister is not followed in this release. Such a
sweep stays `sent` on the capital: the money is on its account, but not in its books. The capital
looks for the block when the quarter reports it, moments after the transfer, so this is rare.

A quarter that never lists its members keeps the weaker bound, its own word up to what one quarter
takes. The realm's people see it: its `Quarter.homes_listed` stays 0. An honest quarter is never
refused for a count that changed while a vote opened. A quarter that has not listed its members yet,
and holds more members than one quarter takes, is: it lists them at its catch-ups, 500 at a time.
