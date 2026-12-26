# Authorization

Every call to every operation is decided by one permission check, plain Python in
[`core/auth.py`](../../src/realm_backend/core/auth.py): `allowed(context, held, banned)`, over the permits and
guardrails below. No operation asks whether its caller is an admin, and there is no back door. Where the matter is
someone's record or an office's, the operation then checks that the caller is that someone: those checks are
[listed below](#what-operations-check-besides-the-permission). The facts of a layered codex's forbids are built in
[`core/forbids.py`](../../src/realm_backend/core/forbids.py).

## The request

For each call, `dispatch` calls `auth.authorize`, which asks one question: *may this user make this call, in this
context?* `allowed` reads three things:

- **`held`**: the set of permissions the user holds (see below).
- **`banned`**: whether the user is banned.
- **`context`**: facts about this call.

| Context field | Meaning |
|---|---|
| `op` | The operation name, e.g. `proposal_vote` |
| `permission` | The permission the operation needs (from `@op`, or `perm_for(args)`) |
| `user` | Who the call is for: the signer, or the grantor in `on_behalf_of` |
| `signer` | Who signed the message |
| `origin` | `user`, `extension`, `codex` or `replay` |
| `read`, `public`, `signing` | The operation's flags |
| `delegable` | A delegate may do the call at once: its tier is direct, and the release has switched it on |
| `delegated` | `user != signer` |
| `signer_agent` | The operation is `signing` and the signer holds an agent appointment |
| `covered` | The grant the signer acts under reaches the call (`false` without one) |
| `declared` | The operations the calling extension or codex declared |
| `parties` | The principals the matter is about (from `parties(args)`) |

## The permits

A call is allowed when at least one of `PERMITS` holds and none of `GUARDRAILS` does.

```python
PERMITS = (
    # Anyone may call a public operation.
    lambda c, held, banned: c["public"],
    # A user who holds the permission, or "all", may call the operation. "all" covers every permission but the Email
    # senders' (core.email_senders.PERMISSION).
    lambda c, held, banned: ("all" in held and c["permission"] != "email.deliver") or c["permission"] in held,
    # A codex may call the operations it declared.
    lambda c, held, banned: c["origin"] == "codex" and c["op"] in c["declared"],
)
```

## The guardrails

A guardrail beats every permit, so they hold even for a user with `all`. They are a constant in the code: no
operation, vote, codex or extension can change them (invariant I-ALL-2).

```python
GUARDRAILS = (
    # Agents never make signing acts (a judge's ruling, a licence, a freeze).
    lambda c, held, banned: c["signing"] and c["signer_agent"],
    # Signing acts are never done under a power of attorney...
    lambda c, held, banned: c["delegated"] and c["signing"],
    # ...nor are operations that are not direct (they ask the member each time, or are the member's own)...
    lambda c, held, banned: c["delegated"] and not c["delegable"],
    # ...nor anything the grant does not cover.
    lambda c, held, banned: c["delegated"] and not c["covered"],
    # Nobody decides a matter they are a party to.
    lambda c, held, banned: c["user"] in c["parties"] or c["signer"] in c["parties"],
    # A banned member can still read, but changes nothing.
    lambda c, held, banned: (banned or c["signer_banned"]) and not c["read"],
    # A suspended member acts for nobody, and a banned one reads for nobody.
    lambda c, held, banned: c["delegated"] and c["signer_suspended"] and not c["read"],
    lambda c, held, banned: c["delegated"] and c["signer_banned"],
    # Extensions and codices reach only the operations their manifest declares.
    lambda c, held, banned: c["origin"] in ("extension", "codex") and c["op"] not in c["declared"],
    lambda c, held, banned: c["permission"] == "email.deliver" and ("all" in held or c["origin"] != "user"
                                                                     or c["delegated"]),
)
```

The last one: the Email senders' permission serves an Email sender calling for itself, never a holder of `all`, a
delegate, a codex, an extension, the shell or a task.

`delegable` says the call's tier is direct, the release has switched the operation on, and, under a grant by
groups, its arguments do not make it ask each time. `covered` says the grant reaches the call: it names the
operation's group (or everything), the group's longest duration has not passed since the grant began, or, for a
grant made before groups, the operation is one of the 24 it covers and its permission is named. Both are computed by
[`core/poa.py`](../../src/realm_backend/core/poa.py); see
[Delegation](governance-and-delegation.md#delegation-power-of-attorney).

When `allowed` says no, `reason()` turns the context into a readable message, such as
`proposal_vote needs proposal.vote`, `resolution_issue must be done by a human, not an agent` or
`dispute_accept: you are a party to this matter` or `profile_update: bob is banned, and a banned member can only read`.
For a delegate it says which guardrail refused:
`payment_account_add cannot be done under this power of attorney: this grant does not cover it` (or `it asks the member
each time`, or `it is not delegable`).

## The forbids of a layered codex

A [layered codex](../codices/layered-codex.md) can add forbids, the `forbid(...)` rules of its chapters, `F`
expressions (§6, §9.4). They are bound in the codex sandbox and handed to the realm as plain data; at install step 5
and when the codex becomes the running one, the realm rebuilds each and checks it against its own fact schema
(`realms.legislation.binding.load`), and it evaluates them in Python. Each names an action: the operation
(`tax_policy_propose`) or one of its lists (`tax_policy_propose.taxes`, `tax_policy_draft.taxes`). The facts of a
forbid are the operation's arguments as GGG defines them ([`ggg_facts.py`](../../src/realm_backend/ggg_facts.py)) and
the facts the operation derives (`derived=` on `@op`).

After the permission decision, `dispatch` calls `auth.refuse_forbidden`, which asks, for the operation, one request
per forbid-named action (one per element of a list, at most 500), with its facts: its arguments in GGG's form,
`on_behalf_of` among them, and the facts it derives. `core.forbids.firing` evaluates the forbids on that action, and
one that cannot judge the facts fires. It asks nothing when no forbid names the operation, so a realm with a legacy
codex or none decides as before.

The forbids hold wherever the call can start or finish:

- A governed call that becomes a proposal is asked as `proposal_create` too, and `proposal_create` and
  `federal_vote_propose` ask them of the action they carry, when they file: a proposal that could only fail is never
  put to the vote.
- A pending action (a delegate's call the member approves) is asked when it is prepared, with the call a prepared
  `proposal_create` or `federal_vote_propose` carries, and when the member approves it, with the member as
  `on_behalf_of` both times.
- The replay of an accepted proposal has no permission decision of its own (the vote was it), but the forbids of the
  legislation in force still apply, and a replay one refuses ends the proposal `failed`.
- While a codex does not load, the operations its forbids named are refused, reads included.
- No forbid can name a reserved operation, and none is asked of a reserved operation or of a proposal about one.

A refusal names the forbids that fired, their ids and citations
(`taxes[1]: refused by eu/es/tax/ibi_urban_cap (TRLRHL Art. 72.3)`).

## Where permissions come from

`permissions(principal)` builds the principal's set fresh for each call:

| Source | Grants |
|---|---|
| A controller of the canister | `all` |
| The installer canister (`Realm.installer_canister_id`), which only the host names | `all` while the realm is in setup; nothing after the launch |
| The anonymous principal | nothing (only `public` operations work) |
| Everyone else | `self.join` |
| The user's profiles (`admin`, `member`, …) | each profile's `allowed_to` |
| Direct grants (`permission_grant`) | `User.permissions` |
| A guest from another quarter | `GuestUser.permissions` |
| A canister registered as a quarter | `quarter.sync` |
| The capital at the other side of a link this realm has voted on (`SyncSource` or `Follower`) | `link.sync` |
| A principal the realm's settings name as an Email sender (`Realm.email_senders`) | `email.deliver`, which no other source gives (below) |
| Each **active** appointment | the position's profile, the department's permissions, and the operations of `Authority` rows granted to the department; nothing while its holder is suspended or banned |
| A **suspended** member, instead of all the above | only what concerns themselves, of their member profile: the `self.*` permissions, `realm.data_view`, `extension.call`, `dispute.create`, `dispute.view`, `identity.submit`, `attribute.submit`, `request.file`, `tax.declare` and `license.apply` (`auth.SUSPENDED_KEEP`), whatever else the profile holds |

`all` covers every permission but `email.deliver`. Only the realm's list of Email senders gives that one: a profile,
seat, permission row or power of attorney that names it gives nothing, and a controller or the installer canister,
which hold `all`, never hold it ([`core/email_senders.py`](../../src/realm_backend/core/email_senders.py)).

Profiles are created at setup ([`api/setup.py`](../../src/realm_backend/api/setup.py), `PROFILES`):

- `admin` holds `all`.
- `member` holds the everyday permissions: `self.join`, `self.update_public_profile`, `self.update_private_data`,
  `self.change_quarter`, `self.invoice_refresh`, `self.data_view`, `self.data_manage`, `self.delegate`,
  `realm.data_view`, `proposal.create`, `proposal.vote`, `federal_vote.propose`, `dispute.create`, `dispute.view`,
  `identity.submit`, `attribute.submit`, `license.apply`, `request.file`, `tax.declare`, `bid.submit` and
  `extension.call`.
- `founder` holds the setup permissions: `realm.configure` and its parts `realm.configure.branding`, `.tokens`,
  `.infrastructure` and `.trust_policy`, `realm.register`, `codex.install`, `extension.install`, `governance.update`,
  `it_team.set` and `org.set_policy`. It is removed when the realm launches.

## Special cases

- **Anonymous callers** are refused with `sign in first` before the permission check, unless the operation is
  `public`.
- **Replays** (a passed proposal running its action, origin `replay`) skip authorization: the vote
  was the authorization. The forbids of a layered codex still apply to them (above). The original
  caller was checked when they filed it. A proposal a delegate filed is checked again when it runs: the grant
  it was filed under must not have been revoked or replaced, and must still be able to make the call
  (`proposals.check_grant`). An expired grant is enough.
- **Extensions** call as the user (origin `extension`). They need the user's permission *and*
  the operation in their manifest. An extension can never do more than the user could.
- **Codices** call as the realm itself (origin `codex`). The third permit lets them through, but
  only for declared operations, and the guardrails still apply.

## What operations check besides the permission

The permission check decides whether the caller may make the call at all. Where the matter belongs to someone, the
operation then checks that the caller is its side, and refuses (`forbidden`) otherwise; `request_get` answers
`not_found`, so that nobody learns whose request exists. What every kind of caller gets from every operation is in the
realm's access table, [`tests/ggg/access_table.md`](../../tests/ggg/access_table.md), which the tests check cell by
cell.

| The caller must be | Operations |
|---|---|
| the proposer | `proposal_withdraw`, `proposal_set_tags` |
| the task's creator | `task_edit`, `task_delete`, `task_run`, `task_add_schedule`, `task_reschedule`, `task_cancel` |
| the owner | `invoice_check`, `payment_account_remove` |
| the vendor's representative | `bid_submit`, `bid_withdraw` |
| living in the cell | `zone_clear` |
| the holder, or the applicant | `entitlement_accept`, `entitlement_renew` |
| one of the grant's parties | `delegation_activity`: its delegate needs `self.join` alone |
| the envelope's holder, or the scope's key manager | `crypto_envelope` (with `self.join` alone), `crypto_access` |
| the filer, or the department the filing is with | `request_get`, `filing_route`, `filing_message`, `filing_messages`; `filing_assign`: a member of that department takes it, and only its head gives it to another |
| one of the organization's admins | `organization_edit`, `representative_add`, `representative_remove` |
| staff of the mandate's executor department | `contract_create` under a mandate |
| staff of the document's department | `document_list`, `document_store`, `document_share`, `document_publish`, `document_revoke`, `document_delete` |
| a party | `dispute_get`, `evidence_submit`, `appeal_file`; `dispute_withdraw`: the claimant |
| a judge assigned to the case | `evidence_evaluate`, `verdict_issue`, `verdict_modify_terms` |
| a judge of the appeal's court | `appeal_decide` |
| a seat of the issuing organization that signs the credential's schema | `credential_issue`, `credential_revoke` |
| in the electorate: an active member, or on a department's own proposal one of its seats | `proposal_vote` |
| the realm's host | `host_install`, `host_infrastructure`, `host_registry` |
| a registered quarter canister | `quarter_report`, `quarter_sweep_report`, `quarter_identity_request`, `quarter_identity_answer`, `quarter_invite_redeem` |
| a follower this realm accepted, or the capital at the other side of an accepted link | `follower_report`, `link_notify` |
| an Email sender | `email_queue`, `email_done`, `email_sender_key` |
| a member of this realm, on their own address | `self_change_quarter`, `email_set`, `email_verify`, `email_enable`, `email_test` |
| a seat of the IT team: no profile carries `codex.revert_fast` | `codex_revert_fast` |

`identity_invite_create` needs `invite.manage` besides its own `identity.review`.

## Signing permissions

The GGG spec lists the signing permissions (§13), for example `identity.review`, `license.issue`,
`dispute.accept`, `resolution.issue`, `token.freeze` and `bid.evaluate`. An operation with one of
them is declared `@op(..., signing=True)`, and the guardrails keep agents and delegates away from it.

## Testing a rule

The unit tests run the same `allowed` and the same forbids (`auth.live`) as the canister. A rule is tested by calling
an operation. From
[`tests/ggg/test_kernel.py`](../../tests/ggg/test_kernel.py), where `t_sign` and `t_decide` are test
operations declared `signing=True` and with `parties`:

```python
def test_agent_never_signs():
    member("bot", "credential.sign")
    Appointment(id="1", user="bot", agent=True, position=Position(id="clinic.records"))
    assert "human" in denied("t_sign", "bot")


def test_party_cannot_decide():
    member("elena", "dispute.accept")
    assert "party" in denied("t_decide", "elena", claimant="elena")
    ok("t_decide", "elena", claimant="bob")
```

See [Testing](../development/testing.md).
