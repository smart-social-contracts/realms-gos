# Realms GOS and the GGG model

Realms GOS implements every domain of the [GGG model](../../ggg/README.md#the-model): its entities,
operations, lifecycles, invariants and permissions. The model lives in the
[`ggg`](https://github.com/smart-social-contracts/ggg) repository, checked out here as the `ggg`
submodule, and is the same for every GOS.

Realms GOS implements GGG 0.3.1, ggg main at
[`96da211`](https://github.com/smart-social-contracts/ggg/commit/96da211).

This page holds only what Realms GOS adds to the model and how it binds it. Look up an entity, an
operation or a rule in the model first. GGG leaves the permissions to each GOS:
[operations.md](operations.md) gives the permission and flags of every GGG operation in Realms GOS.

When the model, this page and the code disagree, the code is wrong.

## 1. How Realms GOS binds the model

| Part of the model | In Realms GOS |
|---|---|
| Entities | the [`ggg/`](../../src/realm_backend/ggg) package, one class per entity, holding data only: behaviour lives in operations |
| Operations | `@op` functions in [`api/`](../../src/realm_backend/api), registered by name with their permission and flags ([operations.md](operations.md)) |
| Authorization (I-ALL-1) | [`core/auth.py`](../../src/realm_backend/core/auth.py) decides every call |
| Guardrails (I-ALL-2) | the `GUARDRAILS` in [`core/auth.py`](../../src/realm_backend/core/auth.py) |
| Private content (GGG domain 12) | vetKeys, with the [`api/crypto.py`](../../src/realm_backend/api/crypto.py) operations |
| Personal data in clear (I-PRV-1) | an attribute's `kind` and `value` are read by `attribute_list` (the person's own) and by the reviewer's `attribute_review` reply; no operation lists another person's, and `realm_export` of `Attribute` takes `attribute.review` besides `db.export`, and gives nobody's date of birth or home cell. An `@op`'s `private` arguments are left out of the audit log (I-ALL-5): an attribute's kind and value, a request's `body` and `reply`, a share's wrapped `keys` |
| GGG replies | a `ggg_*` method's reply is its operation's own reply in GGG's shape: a record holds what the operation showed that caller and nothing else (`ggg_api.record`). A list shows each record as its get shows it to everybody who may call the list, so a list never needs a get to complete a row. A field GGG requires that the realm shows only to some callers is the empty value of its type to the others (`ggg_api.NOT_SHOWN`). `tests/ggg/test_ggg_reads_show_no_more.py` and the mirror (`GGG_MIRROR`) check that a GGG reply holds no value the operation's reply does not |
| Signing policy (`SigningPolicy` of `ggg_codex_status`, GGG domain 10) | not read from the codex yet: Realms GOS applies its defaults, which `ggg_codex_status` reports. A guardrail refuses `signing` operations to agents, and no delegation covers a `signing` permission |

The canister exposes every operation through two methods: `read(name, args)` for `read` operations
(queries) and `run(name, args)` for the rest. Both take and return JSON text. Results are
`{"ok": true, ...}` or `{"ok": false, "error": "...", "kind": "..."}`, and `ops_list` lists every
operation with its permission, flags and description.

A refusal's `kind` is the model's error in snake case: `invalid_argument`, `not_found`, `forbidden`,
`unauthenticated`, `conflict` or `unavailable`. A refusal by the permission check adds
`"denied": true` and the `permission` the caller lacks, when holding it would be enough. An operation
says which kind it means by the exception it raises (`Fail` is a bad argument, `NotFound`,
`Forbidden`, `Conflict` and `Unavailable` the others, in
[`core/db.py`](../../src/realm_backend/core/db.py)).

An operation's reply holds the model's result under the key its `@op` names with `returns`: the
record's id (`"dispute"`), a page's list (`"disputes"`, with `next`), a value, or for a governed
operation the id of the record it created. Without `returns`, the whole reply is the result.

It also implements [`ggg.did`](../../ggg/ggg.did): every method, as a typed call to the same
operation ([the `ggg.did` methods](README.md#the-gggdid-methods)). Both interfaces read and write the
same rows.

`read` and `run` write money and days as GGG's JSON does (GGG 0.3.1): a reply gives `Money` and `SignedMoney` as a
string of digits (a minus sign first below zero) and a `Date` as `YYYY-MM-DD` in the realm's time zone, `null` when
it is not set. An argument may take either form: a number or a string of digits for money, and seconds or
`YYYY-MM-DD` for a date. A canister that calls `read` or `run`, such as a quarter or another realm, is still given
numbers and seconds, so that realms of two releases keep working together while they are upgraded one by one.

Otherwise they predate the model's Internet Computer conventions (decision D6), and keep them:

- times (GGG's `Timestamp`) are integer seconds, with `0` for "not set";
- principals are text;
- lists and batches (tax assessment, invoice refresh, marking notifications read, document deletion)
  take `from` and `count` and return `next`;
- statuses are lower-case text;
- references are `Kind:id`, or a bare id for an organization of that name, or else a user;
- a proposal's action is `{op, args}`, an operation name and its JSON arguments;
- every ratio is on GGG's scale, an integer in hundred-millionths (100 % is 100 000 000): proposal thresholds
  and quorums, department quorums, allocation shares, tender rubric weights and tax rates (`rate`). The
  operations name them as GGG does, without a unit: `governance_update` takes `voting_window` in seconds
  and `voting_threshold` and `voting_quorum`, kept outside the `Realm` row; a `voting_window` of
  0 leaves a realm-wide proposal open until its outcome is certain. An argument still sent under its
  old name (`threshold`, `quorum_percent`, `rate_bp`) is refused, naming the new one;
- every number an operation takes is in the range GGG gives its type in `ggg.did` (`Ratio` 0 to 100 000 000, `Rate`
  and a plain number 0 to the 64-bit integer maximum, 2^63 − 1, `Money` 0 to 2^128 − 1, `SignedMoney` ± that,
  `Period.count` 0 to 1 000 000), or the call is refused with `InvalidArgument` before anything is written. The bounds
  are `src/realm_backend/ggg_ranges.py`, generated with the other `ggg.did` files from the fact schema
  `scripts/ggg_candid.py` builds (GGG 0.3 no longer publishes one), and a time is bounded in seconds. A text of an
  integer counts as the number, which is how an amount above 2^53 reaches the realm intact from JavaScript; for
  money it is the form GGG's JSON writes, and any other text is refused. Land
  coordinates are not negative. Not bounded here: the maps
  that stand for lists of pairs (a tender's rubric weights, bid scores), `expires_in`, which only Realms GOS has, a
  number inside a variant (except the tokens step of `setup_step`), a derived fact, and `limit`, which is `count` and
  is capped by the page size (500; `ggg_proposal_list` returns at most 200, each item a whole GGG record: follow `next`);
- a proposal stores the rule that decides it (I-GOV-3): `kind`, `matter`, `threshold`, `quorum` and `threshold_of`
  (`cast` or `eligible`, lower case) are arguments of `proposal_create`, a stricter rule than the scope's default is
  stored and a weaker one refused. The default is the realm's `voting_threshold` and `voting_quorum` over the votes
  cast for a realm-wide proposal, m/n of the policy (rounded down) with the policy's quorum for a department's; a governed
  call's proposal takes it. A department's threshold is a share of the policy's `n` seats, kept when the vote opens in
  `tally.seats`, whoever sits in them: the default needs exactly `m` yes votes, a stricter `t` needs ceil(`t` · `n`), a
  direct policy needs one, and a vacancy never makes a vote easier (a departure from the model, which words it over the
  eligible seats). The electorate is counted when the vote opens, in `tally.eligible`, for the quorum and for the end
  when everyone has voted, and only those it counts may vote (I-GOV-2): the members active then who are active
  still, or for a department the holders of the seats filled then. A member who joins, joins again or becomes active
  again after the vote opened, and a seat filled after it, vote on the next proposal; a second vote keeps the first's
  electorate. The realm's casting vote is set with `governance_update` (`casting_vote`: the principal of an active
  member or `""`, as `department_edit` names a head, kept with the other voting rules, outside the `Realm` row) and copied onto a realm-wide proposal when it is
  filed; a department's proposals have none;
- a proposal settles itself: the deciding vote, the last vote of every eligible member, or its deadline
  closes it and runs its action at once; `proposal_finalize` does the same for a deadline missed, and
  `proposal_execute` stays for a scheduled proposal's time and for GGG;
- a proposal with an `effective_at` (whole seconds, not in the past) runs its action then, not at the vote. While it waits,
  its status is `execution_scheduled`, and a one-step task of the realm's task scheduler runs it, which
  the scheduler arms again after an upgrade. A vote ends at its deadline, or earlier the moment every
  eligible member has voted (I-GOV-7). A department's vote also ends as soon as its yes votes reach its stored
  threshold of the policy's `n` seats (m approvals under the policy's own rule), every veto holder who can still vote has voted (none against)
  and its quorum is met. Only an acceptance ends it early: until
  its deadline, or until everyone has voted, a no can be replaced. Realms GOS has a rule of its own besides: a
  realm-wide vote in a realm with no voting window ends as soon as its outcome is certain, while a department's vote
  there, if it can't pass on the votes cast so far, stays open until it passes, everyone has voted or its proposer
  withdraws it. After the vote ends no vote is accepted or replaced; when it is closed does not matter, so a timer
  that fires late, an upgrade or a late `proposal_finalize` never moves the end. A vote that ends after `effective_at`
  leaves the proposal `expired`, and nothing runs. One that ended in time but is closed after `effective_at`, by the
  timer, an upgrade or `proposal_finalize`, is accepted and its action runs at once. `proposal_stop` ends a waiting
  proposal as `withdrawn`, and `ggg_proposal_stop` replies `Done` without an id when it applies at once, `Proposed`
  with the new proposal's id under a voting policy. Proposals due at the same second run in no set order;
- a proposal's `links` are `{kind, proposal}` with the kind in lower-case text (`replaces`, `relates_to`) where `ggg.did` has
  a variant; `proposal_linked_from` is the paged read of the links *to* a proposal, `proposal_get` shows `replaced_by`,
  and `ProposalEdge` rows (one per link, indexed by the proposal they point to) are what it pages;
- `Realm.timezone` is `UTC` until the realm sets it with `realm_configure` (or the `realm` setup step). It must be
  `UTC` or a zone of the tz database the release bundles (`src/realm_backend/zonedata`, written by
  `scripts/build_zones.py`), else `InvalidArgument`. The realm reads its own zone's file when it is set and
  after an upgrade, never in a query; a change applies from that moment and rewrites nothing;
- a procedure's `decision_deadline` is `{count, unit}` with the unit in lower-case text (`day`, `working_day`,
  `month`, `year`), and its `silence` is `positive` or `negative`;
- a tender's rubric, a fund's balances, credential fields and wrapped keys are maps where `ggg.did` has
  lists of pairs; an allocation rule is the list of `{fund, share}` that `ggg.did` has;
- a limit in time may be given as `expires_in` seconds instead of `expires_at`, and a delegation's
  permissions are `operations` where the model has `scope`;
- `mandate_create` takes the approving `proposal` as an argument, and a mandate's limit is
  `max_value` inside its `scope`, an amount in the scope's `symbol` (the realm's currency when it names none): a
  contract under the mandate in another token is refused while the mandate has a limit;
- governed operations reply with the operation's own result or the filed proposal, not `Governed`;
- a tax policy's `taxes` are `TaxEntry` maps whose `subject` is `User` (every active member), `Land` (the owners of
  active parcels) or `Declaration` (what the taxpayer declares: `tax_declare` bills it, `tax_assess` does not). An
  entry charges by its `amount`, its `rate`, or the `brackets` of its `facts` (each an `up_to` and a `rate`, the
  last open), at most one of them; its other settings are facts too: `unit_value` (land), `exempt_below`,
  `exempt_profiles` (users), `due_days` and `enabled`. `tax_assess` bills one invoice for each taxpayer, entry and
  period, with the items the active codex computes for each of their subjects (`compute_tax_assess`, which gets the
  view of the subject's row, a parcel's `assessed_value` a `Money` in the accounting currency's decimals: a tax
  billed in another token is not computed by a codex, whatever its subject, and a codex that answers for it refuses the
  call) or, when no
  codex answers, one item from the entry's own charge, rounded to the cent as GGG rounds (the brackets of a
  progressive tax are added up exactly and the total rounded once). A codex answer that is not invoice items, that
  comes to less than nothing or more than an amount of money, or that covers some of a payer's subjects and not the
  others, refuses the call before anyone is billed;
- an invoice's `items` are lines with a `concept` and a signed `amount`, optionally a `quantity`, a `unit` and the
  `legislation` that charges it; they sum to the invoice's `amount`, and `invoice_item_add` adds a line to a pending
  invoice. The invoice of a fine or a restitution has one item, named for the kind of penalty;
- an invoice is paid into the realm's account whose subaccount is the invoice's id (`pay_to`). Once that account holds
  the amount, the realm books the payment into the treasury's `source_fund`, `ROOT` by default, which setup creates for
  a new realm and no department owns, and moves what the account holds into the realm's main account, from which every
  payout is made. The move costs the ledger's fee, so the fund gains the amount less the fee (booked as `ledger_fee`),
  and an adopted allocation rule splits what it gains. A move the ledger does not make is made at the next check of the
  invoice, from what its account holds then. While the source fund does not exist, a check refuses with `Unavailable`
  and the payment waits on the ledger; `realm_monitor` lists it under `problems`, and also counts the payments booked
  but not yet moved (`Treasury.uncollected`, read in constant time);
- a budget line is `revenue` or `expense`, a category is one kind within a fund and period (`budget_draft` refuses a
  line of the other kind with `InvalidArgument`), and `budget_propose` takes the draft lines of a period together: those
  of the `fund` it names, which its owner governs under its own policy (the root when no department owns the fund), or
  every fund's, which the root governs (GGG D19). The pinned `ggg.did` has no `fund` in `BudgetProposeArgs` yet, so
  `ggg_budget_propose` proposes every fund's lines; the operation takes it. The lines are fixed when the proposal is
  filed, by the governed call or by `proposal_create`: they are `proposed`, with the proposal, a later `budget_propose`
  takes only the draft lines left (`Conflict` when there are none), and the vote adopts exactly those, in the order
  they were drafted, so a later line of a fund, period and category amends an earlier one. Only a proposal whose
  proposer holds `org.manage_budget` fixes them: anyone else's is filed and voted on, fixes none and so adopts none
  (`failed` with a `Conflict` if it is accepted). A proposal that ends without adopting them (`rejected`, `expired`,
  `withdrawn`, stopped or `failed`) gives them back as `draft`, with no proposal.
  A department that decides alone files no proposal and adopts the draft lines at once. `years` is a fact for
  legislation and is not kept. `budget_extend` copies a period's budget as it stood at the end of the
  period before into the period as `extended` lines, for each fund that has no extended, proposed or adopted line
  in it yet (`Conflict` when none is left): of each fund and category the newest line that was adopted or extended
  (or `closed` with the period), never a line a newer one replaced. An `extended` line stands in for an adopted one:
  it caps spending, `budget_view` lists it and `period_close` closes it. A proposal for the period replaces
  (`amended`) every extended line of each fund whose lines it adopts, whether it names the line's category or not,
  and leaves the other funds' extensions; `closed` means closed with its period, so a category an adopted budget
  drops does not come back at the next extension. An adopted budget is exhaustive: once a fund has one for the
  period, spending in a category it has no expense line for is refused, while a fund with only extended lines, or
  none, spends as before. Only an expense line caps spending, and its actual counts expense only; a revenue line
  caps nothing, yet a fund whose adopted lines are all revenue has an adopted budget, so it refuses all spending
  but the ledger's fee. A payment with no category is in the category `transfer` and a payroll in `payroll`, so each needs
  its line like any other. The ledger's fee on a payment is a mechanical cost of it, not a spending decision, and
  needs none: the realm books it itself under the category `ledger_fee`, which `transfer_create` and `budget_draft`
  refuse a caller to name (`InvalidArgument`);
- a loan's `term` is a `Period` with the unit in lower-case text (`day`, `working_day`, `month`, `year`), its `lender`
  an `External` the realm knows (`NotFound` otherwise), and `Treasury.debt_outstanding` is kept as a running total,
  like fund balances;
- `codex_activate` makes the pending layered codex, named by its id (its checksum), the active one at once and keeps
  the codex it replaces as `previous`; `codex_status` shows the pending one as `pending`. An `at` in the future is
  refused until activations can be scheduled;
- the model's public reads of proposals and the codex give a caller without `realm.data_view` (anyone not a member, signed
  in or not) the public part only: `proposal_get` without its votes, and `codex_status` without what Realms GOS adds
  for the IT admin team (`problem`, `failures`, `job`, `it_team`, `journal_failure`, `signing_failures`,
  `sync_sources`), which are empty;
- vetKD public keys, transport keys, wrapped keys and private data are hex text where `ggg.did` has
  `blob`;
- a dispatch's outcome is `{"Confirmed": {"at", "receipt"}}` or `{"Failed": reason}`; its status is `queued`,
  `confirmed` or `failed`, with `outcome_at`, `receipt` and `failure` beside it. `external_add` is refused for the id
  `realm`, which `tender_notice` uses for the realm's own journal, and a `channel` is `manual` or an `https://` URL.
  `notification_send` to an `External` queues a dispatch (its `body` is `{"text": body}`) and answers `dispatch` where it answers `notification` to
  anyone else; its `translations` are kept with a notification, and `notification_list` shows each reader the one in
  their `User.language` (the same tag, else the same primary language), else the title and body sent. A dispatch to an
  outside body carries no translations. `document_publish` with an outside journal in `to` queues one dispatch
  (`topic` `publication`, `body` the clear copy's `ref` and `hash`) and adds a `Publication` to the document that its
  confirmation fills; a second call queues again only when the first dispatch failed. `external_report` is audited as
  its `Event`, whose arguments the audit log keeps up to `AUDIT_ARGS_MAX` (2000) characters of JSON: a longer report is
  refused, and a long body belongs in the file its `evidence_ref` names;
- GGG's `Task` is a task of the realm's scheduler (`ic-basilisk-toolkit`'s) with one step and one schedule that does not
  repeat: `task_schedule` makes it, named `TASK-<n>`, and it runs once, through `dispatch` with origin `task`, as the
  user who scheduled it. Only a user calling for themselves schedules: a codex, an extension, the replay of a proposal
  or another task is refused with `InvalidArgument`, as is an operation that only reads. A task that is refused ends
  `failed` (it has no event); one that ran keeps the id of the operation's own `Event` (`event`). Its `scheduled_by` is
  `User:<principal>`, or `Realm:1` for a task the realm scheduled itself, such as a proposal's run. `task_list` shows
  every task of the scheduler as a `Task` made of its first step and first schedule, with the step's arguments as the
  audit log keeps them (without the secrets and the operation's private arguments), and filters by `op` and by `status`
  (`scheduled`, `run`, `failed`, `cancelled`). `task_cancel` of a task `task_schedule` made that already ran or failed
  is `Conflict`; any other task cancels. `task_cancel` is for the task's creator, a controller, or a holder of `all`:
  it stops a task and runs nothing in its creator's name, whereas running, scheduling, rescheduling, editing or
  deleting it is the creator's or a controller's alone. A task with several steps, or a repeat, is made with `task_create` and
  `task_add_schedule`;
- a tender's `kind`, `procedure` and `estimated_value` are optional on `tender_create`; `tender_notice` appends a
  notice to the tender in the order recorded, and the derived fact `published_in` of `tender_award` is the journals of
  its notices, each once. A contract made from a tender (`contract_create` with `tender`, or `tender_award`) takes its
  kind and procedure, and `contract_create` refuses others.
- `contract_get` says besides, for the page of a contract, what an amendment of it is held to: `paid`, the least its value
  may be amended to (I-FIN-11), `governed_by`, the department that governs it, `needs_vote`, whether that department's
  policy makes a member's amendment a proposal, and `budgets`, the budget lines its payments are charged to (`id`,
  `fund`, `period`, `category`). A page states them instead of repeating the rules.

Where the two interfaces cannot say the same thing, the `ggg.did` methods do this:

- A `Call` to an operation that has no `ggg_` method keeps the operation's name, and its arguments
  are JSON, not Candid. Codex hooks and extensions can file such proposals.
- ICRC-3 values have no null or boolean. A `null` crosses as an empty map, and a boolean as `Nat` 0
  or 1.
- The treasury epoch and a position's salary period are named (`monthly`, `quarterly`, `yearly`).
  `ggg.did` reads them as 30, 91 and 365 days.
- A proposal's `result` is the replayed operation's JSON reply, in `Reply`.
- A federal vote proposed on a quarter lives on the capital. The quarter replies with what it knows,
  with an empty rule and tally.
- A `User`'s `avatar` is `picture:` and 8 hex digits of a fingerprint of the picture the realm keeps for them, which
  `user_picture` reads (a list of users carries no picture), or "" for none. `profile_update` takes a picture as a
  data URL of a JPEG, PNG or WebP of at most 40 KiB and 512 pixels a side, checked by its bytes (an SVG never), or
  "" to remove it; an address on another site is refused, and the value the user holds is no change. `user_edit`
  may only remove a picture. A move to another quarter carries the picture, and the message's record keeps only its
  reference. An avatar stored before the realm kept pictures stays as it was until the member changes it;
- `ggg_user_get` always answers callers about themselves;
- `document_get` is public. For a published document it answers anyone with the record of its public copy:
  the title, kind, languages, `public` and `publications`, but not the ciphertext `ref` and `hash` nor the
  `facts` (I-PRV-4). Staff and key holders get the whole record, and for a document not published anyone else
  is refused. `ggg_document_get` does the same: the `Document` record conceals those three fields for any reader who
  is neither staff nor a key holder, whichever reply carries it;
- `License.decision_due` is set when the application is made, from the `Procedure` of its kind, as the end of the
  last day of the deadline on the realm's clock (`localtime.add_period`): that day counts in full, so positive silence
  applies from the next. A deadline in `WorkingDay`s needs the calendar of the layers the realm runs; a realm with none
  refuses the application with `Unavailable`;
- a request's `body` and `reply`, and a dispatch's `body`, are not checked for personal data, which the realm
  cannot see: whoever files or decides puts personal data in an encrypted `Document` and names its id there;
- `request_get` answers `NotFound` for a request that is not the caller's, as for one that does not exist.

Realms GOS also differs from the model in what it keeps:

- `Event` does not yet record whether the caller acted as an agent, nor its supervisor (I-ALL-7);
- `realm_configure` and its variants also take Realms GOS settings (`ai_assistant_enabled`, `terms`,
  `test_mode`, `primary_color`, token and NFT canister ids), and `quarter_configure` takes `sync_every`, the
  seconds between a quarter's catch-up syncs (an hour to a week), which `ggg.did` would carry as
  `realms_gos_` fields, and setup has `install` and `infrastructure` steps of its own
  (`realm_configure_infrastructure` is a Realms GOS operation, not GGG). They do what GGG's
  `host_install` and `host_infrastructure` do, which run the same code; the GaaS installer still
  calls the steps. The host is a controller or the installer the canister was created with, and
  the marketplace, installer and Casals baton canisters go in `extra` as `realms_gos:marketplace`,
  `realms_gos:installer` and `realms_gos:baton`. Only the host names the installer, which holds `all` while the realm
  is in setup and nothing after the launch. `host_install`'s `registry` is kept for
  `realm_register`, and the realm keeps its listing in that registry up to date: it publishes its name, members,
  stage and (an https) logo when it launches and from a timer that looks once a day and calls only when one of them
  changed (`api/listing.py`). `host_registry` is the Realms GOS operation that tells a realm its registry at any
  time, for a realm made before it did (after the launch, only a controller holds `realm.host`); `realm_numbers` is its public count of members, proposals and votes;
- a federal vote's title is kept inside its action;
- calls between realms (a link's notices and reports, and the reads of the check for a cycle) are not bounded-wait:
  basilisk 0.15 has no call with a timeout, so a canister that never answers holds the message of the vote that
  called it open, and an open call blocks stopping the realm for an upgrade. The model asks for bounded-wait
  calls (§10); until basilisk has them, a vote names only realms its members trust. A call that is rejected, a
  stopped realm among them, is handled: the vote's notice is sent again, and a check that cannot read a realm is
  `Unavailable`;
- the check for a cycle (I-NEST-2) runs when the vote applies, not when a proposal that carries it is filed: filing
  makes no call to another realm. A vote refused at the end of the vote leaves the proposal `failed`;
- `Quarter.compliance` is written by the capital when a quarter reports the layered codex it runs, and a minute
  after the capital switches codex (§9.5 of the layered codex); it reads `Unknown` until a quarter has reported one;
- only the last 2,000 events of each kind (`Event.ring`) are kept, and older ones are deleted rather than archived (I-EXT-4).

A realm created before attributes and requests existed keeps the `member` profile it stored, which lacks
`attribute.submit` and `request.file`: its admins add both with `profile_edit` (`profile: member`, `allowed_to` the
current list plus those two), or its members cannot submit attributes or file requests.

### GGG 0.3.1

Release 0.8.3 implements GGG 0.3.1. What changed for a realm, and how Realms GOS binds it:

- **Entitlements.** GGG calls what a department grants by a decision an entitlement; 0.2 called it a licence. The
  rows keep their entity, `License`, and the permissions keep their names (`license.apply`, `license.issue`,
  `license.revoke`), so a realm upgraded from 0.8.2 reads every stored licence as an entitlement, value for value,
  with nothing migrated. The operations are `entitlement_*`. `license_list` and `license_verify` remain as
  deprecated aliases (§5). An entitlement can be `offered` and wait for the holder's `entitlement_accept` until
  `accept_by`, when its kind's procedure sets an `acceptance` period. Once that day has passed, it reads `expired`.
- **Filings.** `request_file` and `entitlement_apply` route a filing to the department its kind's procedure names. A
  filing with no department waits for whoever holds `filing.route` (`filing_route`). Staff of that department take it
  or are given it with `filing_assign`, and the filer's side and the department exchange `filing_message`s. A
  procedure with `private_filer` lists who filed only to the filer's side and the department's staff.
- **Dependants.** `dependant_register` records a person who has no account of their own, with a pending
  `guardian_of` attribute on the guardian's person. Once that attribute is verified, the guardian files and reads for
  them. Each person's row lists the `guardian_of` attributes that name them (`Human.guardian_attributes`).
- **Filings: who may.** No permission covers `filing_route`, `filing_assign`, `filing_message` or `filing_messages`:
  who may call one depends on the filing. Each is public to the permission check and refuses anyone else itself
  ([operations.md](operations.md) names who). A document of a filing, kept by its filer before the filing is routed
  (`document_store` with `filing`), is not implemented yet: it answers `Unavailable`.
- **Rounding.** A token's `rounding` is the decimals legislation counts it in, at most its `decimals`: money computed
  from a ratio or a rate is rounded, an exact half away from zero, to `10^(decimals - rounding)` smallest units.
  `token_register` takes it, and `realm_configure_tokens` takes `accounting_currency_rounding` for the realm's
  currency, which its token gets when it is registered. A token registered before 0.8.3 has none stored and rounds
  as before, to the cent (2, or its decimals if fewer), which is what `ggg.did` reports for it. A quarter keeps its
  own rounding: the capital does not sync it in this release. Allocation splits still round down to the smallest
  unit, as they did.
- **Dates.** A GGG `Date` is a day in the realm's time zone, `YYYY-MM-DD`. Realms GOS stores it in seconds, so
  stored data needs no conversion:
  - `starts_at`, `date_of_birth`, `assessed_at`, `published_at` and `at` are stored as the start of the day;
  - a contract's `ends_at` (in `Contract`, `ContractTerms` and the arguments of `contract_create` and
    `contract_amend`) is its last day, stored as the start of that day, as Realms GOS has always stored it;
  - every other date (an expiry, a due date, a fiscal period's `ends_at`) is stored as the start of the next day,
    because GGG makes something due on a date due until that day ends;
  - `Human.date_of_birth` stays text.
  
  The `ggg.did` methods convert at the boundary. A text that is not a real date is `InvalidArgument`.
- **Member realms.** A membership is a link both sides vote on, separate from a legislation link, and a cycle of
  memberships is refused like one of legislation. A realm looks once an hour at the realms it is a member of, and at once
  when one tells it (`ggg_link_notify`):
  - *How the votes count* is no part of the core. The realm votes the rule with `quarter_configure` (`rule` with
    `voters: "member_realms"`), and until it has, `federal_vote_propose` with `MemberRealms` is a `Conflict`, since the
    action of such a vote runs as the realm itself. The rule always states how long a vote is open (`window`, in seconds,
    an hour at least) and what a leg that is not in at the deadline counts as (`absent`): `no`, left out (`ignore`), or
    the vote waits for it (`wait`). Neither has a default. A leg reported after the deadline is refused, unless the rule
    waits.
  - *Which votes pass* is decided by the realm's codex, when it has a function for it: the hook `federal_vote_outcome` of
    a single-file codex or `compute_federal_vote_finalize` of a layered one. It gets the action, every leg with its
    counts and population, and the tally, and only `True` passes the vote. A function that fails passes nothing. The
    vote's published rule then says `decided_by: "codex"`, and no codex decides on a reserved operation such as a
    revert. For a realm whose codex has no such function the rule it voted decides: each condition must hold, `at_least`
    or `more_than` a share, in hundred-millionths, of the `realms`, of their `population`, of the `weight` that `weights`
    gives each by population, or of the members' `votes`. The EU's (TEU Art. 16(4)) is `{"at_least": {"realms": 55000000,
    "population": 65000000}}`; the Bundesrat's (Grundgesetz Art. 51(2), 52(3)) is `{"more_than": {"weight": 50000000},
    "weights": [[0, 3], [2000000, 4], [6000000, 5], [7000000, 6]]}`, each with `voters`, `window` and `absent`.
  - *Who decides a member realm's leg* is its codex's choice: the hook `member_realm_vote` of a single-file codex, which
    returns `{"department": <id>}`, or `compute_member_realm_report` of a layered one, which returns the id. Without one
    the whole realm votes, in every quarter if it has them. The vote ends two hours before the other realm's, or a
    quarter of the time left if that is less.
  - A population is the member realm's own claim; the one of the day a vote opens counts in it.
  - Only a passed vote's action runs, and only in the realm that opened it. A codex's `update_rules` see
    `voters: "member_realms"` and `whole_realm: false` for it, so rules that ask for the whole realm refuse it unless they
    say otherwise.
  - The capital of an active member realm reads what a member reads, and its own invoices (payer `MemberRealm:<capital>`),
    which `membership_vote_list` shows on the other side. It pays them by a transfer, decided by its own rules.
- **Quarters.** GGG 0.3.1 has no `splitting` or `merging` status. No quarter enters either. One that an earlier
  release left in one is still listed, reads `Active` through `ggg.did`, and can be set back to `active`.
- **Grants made before groups.** A grant whose `scope` names permissions covers only these operations, with the rules
  that held before groups: `me`, `profile_update`, `zone_set`, `zone_clear`, `proposal_create` (a motion),
  `proposal_withdraw`, `proposal_vote`, `transfer_create` (always a proposal), `invoice_check`, `my_invoices`,
  `tax_declare`, `entitlement_apply`, `entitlement_renew` (`license_apply` and `license_renew` when it was granted),
  `request_file`, `request_get`, `dispute_file`, `dispute_withdraw`, `dispute_get`, `evidence_submit`, `appeal_file`,
  `bid_submit`, `bid_withdraw`, `notification_list` and `notification_read`. Not `attribute_list`, though it was
  delegable then too: an attribute is personal data (I-PRV-1), and such a grant was consented to for the member's own
  card, notifications and invoices. It is read under `see`. GGG listed these until 0.3.0. Under such a grant, these
  stay refused: a proposal with an action, a payout account, an identity proof, an attribute, a quarter move and a
  federal vote. Nothing widens an old grant.

## 2. Fields Realms GOS adds to model entities

`UserProfile.extensions` and `Department.extensions` (→ `Extension`*) say which extensions a
profile or a department sees.

`Zone.defined` tells a zone of the realm (`zone_define`, which members name as their `home_zone`) from a member's
home cell, and `Zone.population` is a running total of the members whose `home_zone` it is, kept by joining,
`user_edit` and `user_remove`. A member's home cell is private, like `Human.h3_index`: a layered codex's chapters see only the zones
the realm defined (`defined`), never a home cell, and read a member's district as `User.home_zone`. `zone_set` and
`zone_clear`, which take the cell, keep it from the legislation and the audit log (`secret=`).

`User.organizations_left` holds the row numbers of the last 200 organizations the person left (`organization_leave`) and is not
back in.

Indexed lookup keys, kept so that no lookup scans a collection: `Attribute.human`, `Delegation.link` (grantor and
delegate while pending or active), `Dispatch.to` and `Dispatch.status`, `Vote.proposal_id`, `Budget.slot` (`fund:period:category`),
`Land.cell` (`x//16:y//16`) and `TaxDeclaration.key` (declarant, base and period). `KeyEnvelope.scope`,
`KeyEnvelope.principal` and `Transfer.payroll` are indexed too, and a `KeyEnvelope`'s id is
`scope|principal`. Totals such as fund balances and period statements are kept as running totals.

Next to the model's fields, the `Realm` row holds:

- `manifest_data`, the realm manifest it was created from;
- canisters: `principal_id`, `frontend_canister_id`, `token_canister_id`, `nft_canister_id`,
  `file_registry_canister_id`, `marketplace_canister_id`, `installer_canister_id`,
  `shared_tokens_json`;
- scaling and sync: `auto_scale_enabled`, `scale_in_flight`, `scale_requested_at`,
  `bootstrap_state`, `sync_state`, `codex_install_state`, `last_activity_at`;
- `ai_assistant_enabled`;
- `terms`, the realm's terms text (at most 20,000 characters, as is the `manifesto`), which `realm_configure` sets
  and `realm_info` shows; a capital keeps it in sync for its quarters with the rest of its identity;
- test flags: `can_test_mode`, `test_mode` and the `test_mode_*` switches;
- member email: `email_senders` (the Email senders, each a `principal`, the `name` members see and `since`),
  `email_epoch` (the epoch of the senders' key, raised when a sender is removed) and `email_topics` (the notice topics
  mailed, `*` for all), which a capital keeps in sync for its quarters.

## 3. Entities Realms GOS adds

| Entity | Fields | Notes | Example |
|---|---|---|---|
| `Task`, `TaskStep`, `TaskSchedule`, `TaskExecution`, `Call` | as in `ic-basilisk-toolkit` | Scheduled and multi-step automation. GGG's `Task` is one of these with a single step and a single schedule (see §1). | Monthly payroll on the 1st; last run succeeded |
| `Extension` | `id` (name), `version`, `status`, `operations` (Json: the only operations its frontend and backend may call), `manifest` (Json), `source` (its backend, when the manifest sets `backend`), `access` (Json: profiles and departments), `sidebar` (Json) | A feature package with its own frontend and, optionally, backend code. | `voting` 2.1.0, for `[member]`, in the Governance menu |
| `LayeredCodex` | `id` (`sha256:` and the checksum of its layers, layer paths and chapter checksums), `layers`, `layer_paths`, `chapters` (Json: chapter id → source, version, sha256, vouched_by, route, fetched_at, url, size), `previous` (a codex of either kind), `status` (`pending`, `active`, `inactive`, `reverted`), `activates_at`, `installed_at`, `proposal` | A realm's legislation built from the chapters of several sources ([layered codex](../codices/layered-codex.md) §9.1). Active in place of a `Codex`, never beside one. | `sha256:4be1…`, active, tax path EU → Spain → CV |
| `UserPicture` | `id` (the member's principal), `data` (the picture, a data URL) | A member's picture, kept out of the `User` row so that a list of users carries no picture (see §1, `avatar`). | Alice's 18 KB WebP |
| `LegalText` | `id` (`join`, `join:0`, `join:<n>`), `value` | The join screen: the text in use, the number of its changes, and the second and SHA-256 of each one. The old wording is not kept, in the audit log either. | `join:2`, `1798554112 75730089…` |
| `ChapterSource` | `sha256` (key), `source` | The text of a chapter or calendar, stored once under its checksum; at most 256 KB. | the text of `eu/es/tax` |
| `SyncSource`, `Follower` | `id` (a realm's capital, or a stand-in record's url), `status` (`requested`, `active`, `ended`), `ended_by`, `ended_at`, `unsent`, `checking`; a sync source also `name` and the record's `checksum`, a follower also `layers`, `compliance`, `population`, `reported_at` | The two sides of a link between realms (§8 of the [layered codex](../codices/layered-codex.md)): `Realm.sync_sources` and GGG's `Follower`. | CV's link to València: `active`; València's last report: compliant |
| `Release` | `id` (`<source>@<version>`), `source`, `version`, `relayed`, `rank`, `published`, `effective_from`, `commit`, `chapters` (subject matter → sha256), `calendar`, `notes` | One release in the realm's published record: its own, or one it relays from above, as the record that vouches for it lists it. | `eu/es@2.4.0`, relayed, rank 2 |
| `InstallJob` | `id`, `proposal`, `change_list` (`{url, checksum}`), `step`, `staged`, `status` (`running`, `paused`, `failed`, `done`), `error`, `started_at`, `finished_at` | One install of a layered codex. At most one job is `running` or `paused`. | `J-1`, running, fetching chapters |
| `JournalEntry` | `id`, `day` (the local day on the capital's clock, `YYYY-MM-DD`), `at` (seconds, UTC), `kind` (`codex_installed`, `codex_reverted`; `not_recorded` when one of them could not be), `details` (Json: only the fields the journal extension's personal-data rules allow; for `not_recorded`, the kind and the codices' ids) | One report of the official journal, appended when the realm learns of it and never changed; an issue is the entries of one day, so a past issue does not change when the realm changes its zone, and no entry is stamped into a day already signed. A quarter records none. | `E-1`, `codex_installed`, on `2026-11-09` |
| `MemberEmail` | `id` (the member's principal), `for_senders` and `own_copy` (vetKeys IBE ciphertexts of the address, in hex: one for the identity `email-senders:<epoch>`, one for the member), `epoch`, `verified_at`, `enabled`, `bounced`, `code_item`, `code_hash`, `code_expires`, `tries_left`, `asked_day`, `asked` | A member's email address, kept on the canister that keeps the member and only encrypted: the Email senders open one copy, the member the other. `code_hash` is the hash of the code a sender mailed; the realm never holds the code. `realm_export` refuses these rows. | Alice's address, verified on 20 Dec, mail on |
| `EmailOut` | `id`, `kind` (`code`, `test`, `join`), `member`, `ciphertext` and `epoch` (a join link's recipient and code, encrypted for the senders), `invite`, `at` | A mail waiting for the Email senders, other than a notice; deleted once a sender reports it. | `MAIL-4`, the code for Alice's new address |
| `EmailState` | `id` (`1`), `notices_after`, `day`, `joins`, `tests`, `keys` | How far the senders have read this canister's notifications, and its daily counts of join links, test mails and senders' keys. | The senders have dealt with the notifications up to the 812th |
| `SignedDocument` | `id` (`<kind>:<subject>`), `code` (the verification code, `XXXX-XXXX-XXXX-XXXX`), `canonical` (the document as signed: JSON with its kind, realm canister id, subject, body, the previous document's digest and the key), `digest` (SHA-256 of it), `root` (of the batch's Merkle tree), `path` (from the digest to the root), `signature` (Ed25519, of the root) | A document of any kind signed by the realm's canister with the IC's threshold Schnorr key for the kind (`realms:<kind>`), stored once and never changed (docs/codices/journal-signature.md). The official journal's issues are the first kind. | `journal:2026-11-09` |

Extensions are callers of their own (see the model's "Callers"): an extension calls operations
only as the user using it (as the delegate for the user, when a delegate calls it), and only those its manifest declares.

## 4. Codices and extensions

A codex is a `manifest.json` (`codex_api_version` 2, `hooks`, `capabilities`, configuration) and one
hooks module, run in a fresh sandbox per call. A hook reads its context (the codex configuration, the
realm, the time) and the read operations it declares, and returns `(op, args)` effects that the realm
applies as itself with origin `codex`; a guardrail refuses the undeclared ones. Hooks: `init` (after
install), `on_user_register` `{user}`, `on_stage_change` `{stage}`, `assign_quarter`
`{user, preferred, quarters}`.

The trust policy that I-EXT-3 sets for codex code applies to extension code too. Code is accepted
under `require_marketplace_approval` when its checksum is pinned in
`trusted_approvers`, or when the file registry reports it approved by a trusted approver (by default
the realm's marketplace).

Credential schemas are in the active codex's manifest as
`credentials: {schema: {license, positions, collection, transferable, public, after_license}}`:
`positions` lists accepted position ids or titles, `public` the only extra keys allowed on the token,
and `after_license` (`keep` or `void`) whether credentials stand once their licence is gone (I-AST-3).
`credential_verify` takes the token's header and frozen flag as read from the ledger.

## 5. Operations Realms GOS adds

Flags are those of [operations.md](operations.md): `delegable` is the direct tier of power of attorney and `confirm` asks
each time. These operations get their tier and group in `core/poa.py` (`OWN`), as the model's get theirs in
`ggg/delegation.json`. An operation with no flag is the member's own, the founder's or needs no power of attorney.

They are Realms GOS's own additions: other GGG realms may not have them. A codex makes and reads only GGG's operations,
with these exceptions, the realm's own that a codex needs from a hook to follow up its own work (`CODEX_OWN` and
`CODEX_OWN_READS` in `core/legislation.py`): it makes `codex_task_schedule`, `codex_remember`, `invoice_surcharge` and
`realm_stage_set`, and reads `invoice_due_list`, `member_standing` and `profile_get`, of which it sees the fields the
list names. Each only when the codex's manifest names it in `capabilities` (`all` names none), with every other limit of
an effect. A codex that sets the realm's stage hears of it in its own `on_stage_change`, in a message of its own. Every
other operation of this section is refused to a codex. Of GGG's own reads, a codex reads `department_get`, which no view
of an entity gives whole, as the department and its seats with the number of them taken, without who holds them.

| Operation | Permission | Flags | Example |
|---|---|---|---|
| `task_create`, `task_edit`, `task_delete`, `task_run` (only the task's creator, or a controller; a cancelled task stays cancelled; under a grant, only the tasks made under that grant, whose steps run as the delegate and stop when the grant ends) | `task.*` | delegable | Create a daily invoice check |
| `task_add_schedule` (a time, and optionally a repeat, for the creator's named task) | `task.schedule` | delegable | Run the invoice check every day from 1 Jan |
| `task_logs` | `task.view` | read, delegable | Payroll task and its last 3 runs |
| `proposal_run_scheduled` (runs the action of a proposal waiting for its effective time once that time has come, else does nothing; the task scheduler calls it) | — (public) | | At `effective_at`, the realm runs `P-12`'s transfer |
| `codex_switch_staged` (a quarter switches to the codex it staged from its capital once the capital's switch time has come, else does nothing; the task scheduler calls it) | — (public) | | At `effective_at`, each quarter switches to the codex the realm voted for |
| `codex_task_schedule` (the active codex has the realm run one of its functions, a hook its manifest lists or, in a layered codex, what a chapter lists in `schedules`, now and then every `every` seconds, an hour at least; only a codex's hook may ask), `codex_task_run` (runs that function; only the realm's scheduler may call it, and the task ends when the active codex no longer lists the function) | — (public) | | Agora pays the salaries of the month in batches, every hour |
| `realm_stage_set` (the next stage of the lifecycle, `beta` from alpha or `production` from beta; `department` decides if the realm gave it the permission, else the whole realm votes; quarters follow their capital) | `realm.set_stage` | governed, delegable | Agora's Parliament votes to enter beta |
| `codex_remember` (what the active codex keeps for its later runs and versions, a record of at most 16,000 characters; only a codex's hook may ask) | — (public) | | Agora keeps which permissions it gave each department, to change them in its next version |
| `codex_facts` (what a codex's hook needs of the realm besides its entities: the memory it keeps, the voting rules in force, the date each stage began) | `realm.data_view` | read, delegable | Agora's next version reads which permissions it gave |
| `codex_update_rules` (who may change which files of the codex in force: the function the codex names for each, or none, when the whole realm votes on every change) | `realm.data_view` | read, delegable | Parliament may change `finances`; the rest takes the whole realm |
| `profile_get` (the permissions a profile gives) | `user.view` | read, delegable | Agora compares a seat's permissions with those of its new version |
| `codex_setting_set` (a number the active codex lets a department change: the entry of its `parameters` for `path` names it in `decided_by`, with the bounds) | `codex.configure` | governed, delegable | Agora's Parliament lowers the surcharge on late taxes to 3 % |
| `member_standing` (the status of a membership and the reason it was set for) | `user.view` | read, delegable | Agora asks whether Alice is suspended for a debt |
| `invoice_due_list` (unpaid invoices due before a time, filtered by status, kind, payer and whether they had a surcharge) | `treasury.view` | read, delegable | The taxes 30 days late |
| `invoice_surcharge` (bills the payer of an overdue invoice a surcharge, once, as an invoice of its own) | `treasury.manage` | delegable | 5 % on Alice's overdue tax |
| `court_list` (the realm's courts, a closed one too: who runs each, its level and jurisdiction, and the court its appeals go to) | `dispute.create` | read, delegable | Alice reads the courts she may file her dispute with |
| `dispute_list_mine` (the disputes `dispute_get` shows the caller, in full, a page of the realm's disputes at a time: those they filed and those against a party they act for) | `dispute.view` | read, delegable | Mallory finds the dispute Alice filed against her |
| `ops_list` | — (public) | read | geister reads it to build MCP tools |
| `license_list` (deprecated since 0.8.3: `entitlement_list` under the name GGG 0.2 gave it, replying `licenses`; the `land_registry` and `admin_dashboard` extensions still call it) | — (public) | read | The land registry marks the parcels that hold a building permit |
| `license_verify` (deprecated since 0.8.3: `entitlement_verify` under the name GGG 0.2 gave it, taking and replying `license`; no extension calls it) | — (public) | read | A patient checks that Clinic B holds an active `health` entitlement |
| `orchestration_decide` (approve or reject a Casals baton action for this realm) | `orchestration.approve` | confirm | Approve Casals' action "upgrade North to 0.9.1" |
| `extension_install`, `extension_uninstall` (an install names a package by its `url` and `checksum`, from any https address, as `codex_install` does, or one of the file registry by its name and version; the whole realm decides, or for an install the `department` named, which must handle `extension.install` and decides at once only through a seat in it; an install by `url` returns its `job`) | `extension.install`, `extension.uninstall` | governed, delegable | Install `procurement` 1.0.3 (marketplace-approved) → vote |
| `package_seal` (whether somebody the realm trusts for it, by default its marketplace, vouches for the package or change list of a `url` and `checksum`, and who; an update because it asks the file registry, but it changes nothing, so it leaves no audit event and runs no legislation) | `realm.data_view` | delegable | A voter sees that the marketplace approved the package a proposal installs |
| `install_job` (one install of a codex or an extension: its step, status and error, the address and checksum it was given, and what it installed) | `realm.data_view` | read, delegable | After the vote, `J-4` installed `procurement@1.0.3` |
| `extension_call` | `extension.call` + the extension's declared operation | delegable (each operation it calls is held to the grant) | The voting extension casts Alice's vote through `proposal_vote` |
| `extension_set_access`, `sidebar_configure` | `realm.configure` | governed, delegable | Show `vault` only to Finance |
| `extension_list` | — (public) | read | Alice's sidebar shows `voting`, not `vault`; a visitor's shows the public dashboard |
| `journal_issue` (the issue of `day`, default today, or of the verification `code`: the realm's name, its `number`, counted from the journal's first day, the day's entries, its `status`, which is `provisional` today, `signed`, or `unsigned` for a closed day with no signature, which anyone may ask for with `journal_sign`, and, when signed, its `proof`; every day from the first to today has one, a future day has none; on a quarter `issued` is false and the capital's id is named) | — (public) | read | Today's issue of the official journal lists the codex installed that morning and is provisional; the day before it is empty and signed |
| `signature_proof` (the proof that the realm's canister made and, once it is signed, signed a document, by its `kind` and `subject`, or by its verification `code`: the `canonical` text, its `digest`, the batch's `root`, its `path` to it, the `signature`, empty until the document is signed, and the `code`) | — (public) | read | The proof of `journal` `2026-11-09`, checked by `docs/verify/index.html` |
| `journal_sign` (signs the official journal's issue of `day` now if nobody has, and returns its proof: for anyone, an anonymous caller too, at most once a day, so the realm's cost is never above that of signing every day; an issue already signed is returned as it is, one being signed by another call is `pending`; a day not closed, before the journal's first day, or a quarter's is refused; it runs no legislation and leaves an audit event only when it makes a signature) | — (public) | | Anyone asks for the signature of yesterday's issue and is given its proof |
| `journal_capital_issue` (on a quarter, the capital's issue of `day`, asked of the capital by an update, because a read cannot call another canister; it changes nothing, so it leaves no audit event and runs no legislation) | `realm.data_view` | delegable | A quarter's journal page shows the capital's issue |
| `shell` (calls operations as the caller: `code`, lines of Python whose reply is the `output` they print, for a person's own call only, or `expr`, one expression whose reply is its `result`; in the alpha release only for a person who controls the canister) | `shell.execute` | delegable | A controller runs `ggg.proposal_list(status="voting")` |
| `status`, `version` | — (public) | read | Thin summaries of `realm_info` |
| `quarter_identity_request`, `quarter_identity_answer` (on a capital, for one of its quarters: make a request at an identity verifier the realm trusts, the capital being the realm's one requester, and read its answer for the quarter it was made for alone; the verifier's replies pass back unread, and the quarter keeps the identity) | `quarter.sync` (a registered quarter) | | Quarter 3's member scans a passport request the capital made, and Quarter 3 verifies her |
| `user_picture` (the picture of `user`, a data URL, "" when the realm keeps none; a member reads their own with no permission of their own, as `ggg_user_get` answers callers about themselves) | `user.view` | read, delegable | Settings shows Alice's picture, which her card names `picture:64a3d25a` |
| `realm_image` | — (public) | read | One branding image (`logo_url` or `background_image_url`): what a quarter reads of its capital's when it changes, one a call, since two may not fit in one reply |
| `token_catalog` | — (public) | read | The ICRC-1 ledgers this GOS ships with, with those its host adds, such as test money (`shared_tokens_json`), and whether each is `available`: in an alpha release real money is not, unless the host says so. Not the realm's registered tokens |
| `scale_status` | — (public) | read | Quarter populations against this GOS's auto-scale capacity |
| `realm_numbers` | — (public) | read | The realm's own count of its members (every quarter's), proposals and votes: what the public dashboard shows |
| `host_registry` | `realm.host` (the host only: after the launch, a controller) | | The host names a realm registry that lists the realm, at any time (after the launch, a controller does): the realm keeps its listing there up to date and publishes it at once (the installer says it of a new realm, `host_install`'s `registry` does too) |
| `host_join_screen` | `realm.host` (the host only: after the launch, a controller) | | The host sets what people accept before they join, on the capital; Casals does it with the canister's method `set_join_screen`, which takes one text |
| `join_screen` | — (public) | read | What people accept before they join, to draw, and when it changed, each change with the text's SHA-256. The join page reads it, and a quarter its capital's. A realm without a text gives its `marketplace`, which has the standard one |
| `quarter_add` (on the capital: Casals grows the realm's stand by <stand>-quarter-<n>, then the capital makes that canister a quarter and registers it; filed by the realm itself once a quarter is wanted) | `quarter.register` | governed, delegable | The members vote for a fourth quarter → Casals builds `agora-quarter-4` |
| `quarter_extension_call` (on the capital: run an extension's function on one of its quarters as the capital, a controller of each quarter it grows, which nobody else administers) | `quarter.configure` | governed, confirm | The setup script starts demo_simulator's schedule on Quarter 4, which fills it |
| `quarter_invite_redeem` (on the capital, called by one of its quarters: a newcomer the join page sent to that quarter brought a code the quarter does not hold; a code that gives a seat is refused, its holder joins the capital; the code of a registration letter also returns the fingerprint of the census record it verifies) | `quarter.sync` (a registered quarter) | | Quarter 1 has the capital redeem `ARDENIA-MEMBER` for its newcomer: the use is counted once, on the capital, and the quarter gives the profile the code names |
| `quarter_home` (on the capital, called by one of its quarters: keep the realm's directory of homes, the quarter each member of its quarters lives in; a join or an addition there claims the home and is refused when the person lives in another quarter; a move is let go by the quarter they live in and taken in by the one they move to, or reported by the quarter left when the one they move to is of the release before; a move without an answer ends where the directory says they live; a quarter lists the members it had before, and those in two quarters are noted, not moved; a removal releases the home) | `quarter.sync` (a registered quarter) | | Quarter 2 claims the home of its newcomer; Bob moves from Quarter 2 to Quarter 3 and the capital changes his home |
| `home_conflicts` (on the capital: the people more than one quarter holds a membership of, with the quarter the directory has them living in and the others; the realm removes nobody by itself) | `user.view` | read, delegable | The Civil Registry finds that Ana is a member of Quarter 1 and Quarter 4 from before the directory |
| `organization_leave` (stop being an admin or a representative of an organization: your seats in it end, and its admins cannot list or seat you again until you call it with `back` true) | `self.join` | | Carla, whom BuildCo lists as an admin, leaves it |
| `move_cancel` (end your own move to another quarter while it has had no answer: the realm's directory of homes says where you live now; still here, the move ends and you act here again; taken in there already, the move is made) | `self.change_quarter` | | Bob's move to Quarter 3 had no answer; he ends it and is a member of Quarter 2 again |
| `sweep_confirm` (on the capital: look on the ledger again for a sweep a quarter reported, which the ledger did not show yet, and book it once it does: its block, by ICRC-3, is that quarter's transfer of the amount to the capital's account with the sweep's id as memo; on a ledger without ICRC-3, which shows nothing, `seen` books it on the word of a person who found the transfer there, decided by the department that owns the fund it enters) | `treasury.manage` | governed, delegable | The treasurer books North's sweep once the ledger has its block |
| `identity_invite_create` (on the capital: the code of a registration letter for `record`, the census's own id of a person; whoever joins with it gets a verified identity of kind `registry`; it also takes `invite.manage`; an earlier letter that still works is cancelled only with `replace`, and once a member joined with one there are no more; the realm keeps only a fingerprint of the record) | `identity.review` | signing | Dana, of the Civil Registry, makes the letter of census record `C-1042`; Zoe joins with its code and is verified |
| `census_record_get` (on the capital: what became of the letter of `record`, and the account that joined with it) | `identity.review` | read | Maria's letter was stolen: the Civil Registry finds the account that used it |
| `realm_configure_infrastructure` | `realm.configure.infrastructure` | governed, delegable | Frontend, file-registry, marketplace and Casals baton canister ids; the installer's is the host's to name, in setup |
| `frontend_pin` (pin the folders the realm writes on its own frontend, `/ext/` for extension bundles and `/custom/` for its branding images, so that a deploy of its website keeps them; pinning again changes nothing; returns the prefixes the frontend lists; the installer calls it, and a controller through the realm's `frontend_pin` method of one text, as a Casals multisig's CallCanister) | `realm.configure.infrastructure` | | The installer pins a new realm's folders; the gaas multisig pins a realm made before it |
| `realm_export` | `db.export` | read, delegable | One page of an entity's rows, as stored (I-PRV-1 above says what is left out), for a backup. An entity with large rows (`ChapterSource`: up to 256 KB each) returns fewer rows than `count` asks for: follow `next` |
| `codex_install_resume` (an admin resumes the install of a layered codex that an upgrade paused: the step it stopped in runs again, for the change list the vote approved; nothing else can change) | `codex.install` | delegable | After an upgrade in the middle of an install, the admin resumes `J-3` |
| `it_team_set` (designate the department that is the IT admin team, or "" for none; reserved: no codex may call it or change the department) | `it_team.set` | governed, delegable | The admins designate `IT`; after launch the realm votes on a change |
| `codex_revert_fast` (go back to the codex the active one replaced, decided by the IT admin team's department under its own policy; refused when no team is designated; reserved) | `codex.revert_fast` | governed, delegable | `check_proposal_create` of the new legislation refuses every proposal: two of the three `IT` seats approve the revert |
| `codex_check_config` (check the sync sources every `interval` hours, 1 to 168, 24 until set; reserved), `codex_check_now` (check them at once, in the next message; reserved) | `realm.configure` | delegable | The admins check hourly while a release is due, and force a check the day the source publishes |
| `codex_views` (the flattened view of every subject matter of the active layered codex: its layer path and a row for each public member of its resolved chapter, with the layers that define it and the legislation each cites; empty when no layered codex is active) | — (public) | read | The codex page shows how `tax` applies in València: Spain's forbid on the IBI cap, València's own bonus |
| `membership_vote_list` (the votes of the realms this one is a member of, as this realm casts them, with the proposal that decides each here; and its memberships, with the invoices each has billed it) | `realm.data_view` | read, delegable | Spain's members open the EU's vote they are deciding |
| `membership_vote_cast` (the word of a realm with quarters on such a vote, which each quarter votes on; it changes nothing by itself) | `sync_source.manage` | governed | Spain asks its quarters about the EU's budget |
| `codex_releases_found` (the releases the checks of the sync sources found, once each, with the sync source whose record listed it and when: what the official journal reports) | — (public) | read | The journal lists arcadia 2.0.0, found on 3 Nov |
| `db_convert_indexes` | `db.convert` | | After an upgrade from a release before ic-python-db 0.13: converts the index lists saved as one array each, a batch per call, until `done` (a list too long for one call is skipped and named in `refused`); a new realm, or one already converted, does nothing |
| `invoice_collect` (move the payment of a paid invoice from the invoice's own account into the realm's main account, for an invoice paid before the realm did so itself, which the fund it was booked into pays the ledger's fee for; refused unless the invoice's account still holds what it was paid with, so a payment that is not on the token's ledger is never marked moved) | `treasury.manage` | governed, delegable | Finance moves `INV-7`, paid in October, into the realm's account: the fund pays 0.0001 DOM, and `INV-7` can be paid out |
| `invoice_fee_rebook` (book on the fund a waiting payment was booked into the `difference` between the ledger fee it was booked with and the token's fee now, which the call names and which must be that change exactly, then move the payment at the new fee, which must be less than the invoice's amount; a payment whose fee changed waits until then; the call names the new `fee` too, so it cannot book a later change of the same size; realm_monitor counts the differences booked in the treasury epoch; no grant reaches it in this release, as it is not in poa.ENABLED) | `treasury.manage` | governed, delegable | The ledger's fee rose from 0.0001 to 0.00012 DOM: Finance votes to book 0.00002 DOM on ROOT, and `INV-9` is moved |
| `tax_policy_view` | `realm.data_view` | read, delegable | A member reads the tax policy they are taxed under (with its currency), the newest drafts, and their own declarations |
| `budget_view` | `realm.data_view` | read, delegable | A member sees each fund's balances, allocation rule and, for one fiscal period (default: now), its budgets in force, adopted or extended |
| `contract_list` (one page of contracts, `from` and `count`, optionally only those with a `status`; each with its parties, value, term, `split`, tender and `lot`, `framework` and mandate) | `realm.data_view` | read, delegable | The contracts page lists `C-9` and the call-off `C-14`; GGG has `contract_get` for one and no list |
| `email_status` (who can read members' addresses, the Email senders, each with its name and since when; the epoch a new address is encrypted for; the topics mailed; and the caller's own address as only they can open it, whether it is verified, on or bounced, and whether a code waits; never the senders' copy, never a code) | `self.data_view` | read | Before she types her address, Alice reads that the realm's sending program can read it, since 20 Dec 2026 |
| `email_set`, `email_verify`, `email_enable`, `email_delete` (a member's own address, on the canister that keeps them: two vetKeys ciphertexts, one for the identity `email-senders:<epoch>` and one for the member, never the address; setting it asks a sender to mail a code, at most 5 a day; the sender draws the code and reports only its hash, which the code typed must match within 15 minutes and 5 tries; mail on or off; deleting removes both copies and the mail waiting for them) | `self.data_manage` | | Alice gives her address, types the code that arrived, and later turns mail off |
| `email_configure` (the Email senders, at most 5 principals that are no member, controller or installer of the realm, each with the name members see; and the notice topics mailed, `*` for all; removing a sender raises the epoch, and the senders encrypt the earlier addresses again; a capital keeps both in sync for its quarters, which refuse it) | `realm.configure.trust_policy` | governed | The realm votes to name the sending program of gos.earth its Email sender |
| `email_test` (a test mail with the senders' fixed text, only to the caller's own verified address; 5 a day) | `realm.configure` | | An admin checks that mail arrives |
| `email_invite_send` (a join link with the senders' fixed text: an invite that can still be used, and its recipient and code encrypted for the senders, who mail it only if the code is the invite's; 50 a day) | `invite.manage` | | Bob, of the Civil Registry, mails Zoe her invitation |
| `email_queue` (for an Email sender, calling for itself: the codes, test mails and join links to send, with the addresses encrypted for the senders, a page at a time; the notices to mail, as a title and a link into the realm; the addresses to encrypt again for the current epoch; the realm's capital, itself unless it is a quarter; on a capital, its quarters) | `email.deliver` | read | The sending program reads what Quarter 2 has to mail |
| `email_done`, `email_sender_key` (for an Email sender, calling for itself: what became of each mail, with a mailed code's hash, and the addresses encrypted again, a malformed entry skipped and named; the senders' vetKey of an epoch, encrypted to a transport key, with the canister's vetKD public key, 20 a day) | `email.deliver` | | The sending program reports Alice's code as sent, and fetches Quarter 2's key once |

Permissions these add: `extension.install`, `extension.uninstall`, `extension.call`, `task.create`, `task.edit`, `task.delete`, `task.run`, `task.view`,
`orchestration.approve`, `shell.execute`, `it_team.set`, `codex.revert_fast` (held by the seat holders of the IT admin team),
`email.deliver` (held by the Email senders alone: `all` does not cover it, and no profile, seat or grant gives it). (`task.schedule` is the model's; `task.cancel` is no longer used: `task_cancel`
needs `task.schedule`, and `task_list` needs `realm.monitor`.)

## 6. Invariants Realms GOS adds

- I-ADM-1: Test flags can be enabled only on non-production networks or when `can_test_mode` was set
  at install.
- I-EXT-1: An extension can call only the operations its manifest declares, always as the calling
  user, never with more permissions than that user.
- I-EML-1: A member's email address is kept only encrypted, for the member and for the Email senders. Only an Email
  sender, calling for itself, reads the mail queue or fetches the senders' key: not a holder of `all`, a controller,
  a delegate, a codex or an extension. No reply or notice holds a verification code, and no operation takes a
  recipient, a subject or a text of a mail.

## 7. History

What the model replaced in earlier versions of Realms GOS:

- Entities: `RegistrationCode` → `Invite`; `DepartmentAuthority` → `Authority`; `TreasuryConfig` →
  `Treasury.config`; `Instrument` → `Token`/`NFTToken`; `Rfp` → `Tender`; `EntityMigration` →
  `Forward`; `MenuItemConfig`, `MenuCategoryConfig`, `MenuDepartmentVisibility` → `Extension.sidebar`;
  `MarketPlace` → `Realm.marketplace_canister_id`; `BidPayload` merged into `Bid`.
- Removed entities: `Balance` (the ledgers are the source of truth), `Service` (services are provided
  by licensed organizations), `JusticeSystem` (courts stand on their own), `QuarterResident` (no
  central user directory), `RfpTransition` (the `Event` log records transitions), `VendorRecord`
  (derived from awarded tenders).
- A fund that has an adopted budget refuses spending in a category it has no expense line for: the vault's and the
  voting extension's payments (category `transfer`) and a codex's payroll (`payroll`) need a line in such a fund,
  where they needed none before.
- A budget proposal still being voted on at the upgrade was filed when its lines were plain drafts: nothing ties them
  to it. If it is accepted it fails with `Conflict` ("fixed no budget line") and adopts nothing, rather than adopting
  every draft of the period, some of which nobody voted on; the drafts wait for a new proposal. If it ends otherwise
  it frees nothing, and never the lines of a newer proposal. A federal vote that carries `budget_propose` fails the same
  way, for its local leg files no lines.
- A budget line whose `kind` the upgrade turned into `expense` may share its fund, period and category with a
  `revenue` line, which the model now forbids. The upgrade leaves both rows; `budget_extend` carries only the newer of
  the two into the next period (a slot holds one line), and skips a line whose category the new period already holds
  as the other kind, even in a draft.
- A tax policy kept its taxes in `document.taxes`, each with a `base` and a `method`; they are `TaxPolicy.taxes`,
  typed entries (a flat tax is a tax on `User`, a land tax one on `Land`, a declared tax one on `Declaration`;
  a fixed tax is an `amount`, a proportional one a `rate`, the settings and brackets are `facts`). Stored
  policies and drafts waiting in a proposal convert on first read:

  ```
  before: document = {"symbol": "REALM", "taxes": [{"code": "property", "base": "land_area", "method": "progressive",
                      "unit_value": 100, "brackets": [{"up_to": 50000, "rate": 400000}, {"up_to": null, "rate": 800000}]},
                      {"code": "revenue", "base": "declared", "method": "proportional", "rate": 2000000}]}
  after:  document = {"symbol": "REALM"}
          taxes    = [{"code": "property", "kind": "tax", "subject": "Land",
                       "facts": {"unit_value": 100,
                                 "brackets": [{"up_to": 50000, "rate": 400000}, {"up_to": null, "rate": 800000}]}},
                      {"code": "revenue", "kind": "tax", "subject": "Declaration", "rate": 2000000, "facts": {}}]
  ```
- An invoice of the previous release has one item for its whole amount, named as the ledger names its revenue
  (`taxdeclaration` for a tax invoice, `invoice` when it has no reason); a budget line whose `kind` was any text is
  `expense` unless it was `revenue`.
- New entities: `Event`, `TaxDeclaration`.
- New permissions: `self.delegate`, `tax.manage`, `tax.assess`, `tax.declare`, `credential.sign`,
  `license.apply`, `tender.manage`, `quarter.sync`.
- Removed permissions: `realm.admin` (same as `all`), `extension.sync_call` and
  `extension.async_call` (one `extension.call`), `db.manage` (no raw database writes), `demo.manage`
  (no demo code in the canister), `realm.configure.codex` (→ `codex.install`), `scope.authorize`,
  `permission.view` and `permission.revoke` (viewing and revoking roles is covered by `user.view`
  and `role.revoke`).

## 8. Decisions

| # | Decision | Outcome |
|---|---|---|
| D5 | Keep the `Task*` entities in `ic-basilisk-toolkit`, shared with Casals | Accepted |

Decisions D1 to D4 and D6 onwards concern the model and are recorded there. D8 is why extensions
are on this page and not in the model.
