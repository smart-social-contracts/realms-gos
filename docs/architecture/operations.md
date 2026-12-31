# Operations

An **operation** is a named function of the realm, such as `proposal_vote` or `invoice_create`.
Operations are the only way to read or change a realm. There are a little over 200 of them, in one
registry shared by all callers.

## Calling an operation

The canister has two endpoints, both `(text, text) -> text`:

| Endpoint | Kind | Use for |
|---|---|---|
| `read(name, args)` | query (fast, nothing is kept) | operations flagged `read` |
| `run(name, args)` | update (goes through consensus) | everything else |

`args` and the reply are JSON text. Calling a changing operation with `read` returns
`"<name> changes the realm: call it with run, not read"`.

The text in `args` is Unicode: a call whose arguments hold a lone surrogate (the escape `"\ud800"` alone, at any depth, in
a key or a value) is refused with the argument named, whichever operation it is. No stored row or Candid reply can hold
one, so the call would otherwise trap where it first writes or replies with it (`core/surrogates.py`). A pair
(`"\ud83d\ude00"`) is one character and is fine.

From the CLI:

```bash
realms local call proposal_list '{"status": "voting"}'          # local realm
realms realm call <realm-id-or-name> me                        # any realm
icp canister call realm_backend run '("proposal_vote", "{\"proposal\": \"P-7\", \"choice\": \"yes\"}")'
```

From the web UI ([`src/lib/realm.ts`](../../src/realm_frontend/src/lib/realm.ts)):

```ts
import { read, run, must } from '$lib/realm';

const me = await must(read('me'));                             // throws RealmError on { ok: false }
await run('proposal_vote', { proposal: 'P-7', choice: 'yes' });
```

## Replies

Every reply is a JSON object with `ok`:

```json
{"ok": true, "invoice": "INV-12", "pay_to": "…"}
{"ok": false, "error": "proposal_vote needs proposal.vote"}
{"ok": true, "proposal": "P-8", "requires_vote": true}
```

The last form is a [governed](governance-and-delegation.md) call that became a proposal instead
of running.

| What went wrong | Reply |
|---|---|
| Unknown operation | `{"ok": false, "error": "unknown operation 'x'"}` |
| Not allowed (the permission check) | `{"ok": false, "error": "<op> needs <permission>"}` and similar |
| Invalid input (`Fail`) | `{"ok": false, "error": "<message>"}` |
| An argument holds a lone surrogate | `{"ok": false, "error": "argument 'title' holds a lone surrogate (U+D800 to U+DFFF), which is not text", "kind": "invalid_argument"}` |
| A required argument is missing | `{"ok": false, "error": "missing 'proposal'"}` |
| Any other exception | the call **traps**: every change it made is rolled back |

An update sent from outside the IC can also be **rejected** before it runs, with the reason in the rejection and no JSON
reply (`core.op.refusal`): an anonymous one, unless it calls a public operation that changes the realm and has at most
10,000 bytes, and one above 400,000 bytes from a caller who holds no permission over more than what is their own and no
power of attorney. Reads are queries, which this does not touch: with `icp canister call`, add `--query`.

## Discovering operations

`ops_list` is public and returns every operation with its permission, flags and docstring. The
CLI uses it to choose `read` or `run`; AI tools (MCP) are generated from it. `delegable` says a power of attorney can
reach the operation in this release; `delegable_operations` gives the groups it can be granted in.

```bash
realms local call ops_list
```

The [GGG spec](../ggg/spec.md) lists every operation by domain, with examples. A test
(`tests/ggg/test_spec.py`) fails when the code and the spec's tables disagree.

## Writing an operation

An operation is a function in one of the [`api/`](../../src/realm_backend/api) modules, decorated
with `@op`. Its name is the function name. It takes `c` (the call) and `args` (a dict) and returns
a dict.

```python
from core.db import Conflict, Fail, find
from core.op import op


@op("proposal.vote", delegable=True, returns="vote")
def proposal_vote(c, args):
    """Vote on ``proposal`` before its deadline: ``choice`` is yes, no or abstain. Returns ``vote``."""
    p = find(Proposal, args["proposal"])          # NotFound("unknown Proposal 'P-9'") if missing
    if args["choice"] not in CHOICES:
        raise Fail(f"choice must be one of {', '.join(CHOICES)}")
    if p.status != "voting":
        raise Conflict(f"{p.id} is not open for voting")
    ...
    return {"vote": v.id}
```

What an operation does **not** contain: permission checks (`core/auth.py` does them), `try/except`
(dispatch turns a refusal into an error reply), JSON handling, response classes, or audit code.

### Refusals

Raise the exception that says why. Dispatch replies `{"ok": false, "error": ..., "kind": ...}`, and
the `ggg_` methods turn `kind` into the matching `GggError`.

| Raise | `kind` | When |
|---|---|---|
| `Fail` | `invalid_argument` | The arguments are wrong, whatever the realm holds |
| `NotFound` | `not_found` | A record the call needs doesn't exist (`find` raises it) |
| `Forbidden` | `forbidden` | Not the caller's to do, beyond what the permission check decides: not theirs, not a party |
| `Conflict` | `conflict` | The realm's current state contradicts it: already done, closed, still open, wrong status |
| `Unavailable` | `unavailable` | Something the realm needs is not set up |

`tests/ggg/test_refusals.py` fails on a plain `Fail` whose message talks about a record's state or
its owner.

### `@op` arguments

```python
op(perm, read=False, delegable=False, governed=None, signing=False,
   parties=None, public=False, perm_for=None, returns=None)
```

| Argument | Meaning |
|---|---|
| `perm` | The permission the caller needs, e.g. `"treasury.manage"`. `None` with `public=True`. |
| `read` | Changes nothing; callable through `read`. Not audited. |
| `delegable` | A delegate may call it with `on_behalf_of`. |
| `governed` | `governed(args) -> Department`: that department's policy decides whether the call runs now or becomes a proposal. Use `realm_wide` for the root department. |
| `signing` | Must be done by a human in person: never by an agent, never under delegation. |
| `parties` | `parties(args) -> principals` with a stake in the matter; they may not perform it. |
| `public` | Anyone may call it, including anonymous callers. |
| `perm_for` | `perm_for(args) -> permission`, when the permission depends on the arguments. |
| `returns` | The key of the reply that holds the model's result: a record's id, a page's list, a value, or for a governed operation the id of the record it created. Without it, the whole reply is the result. A `tests/ggg/test_candid.py` test requires it when the `ggg_` method replies with a record, a page or a value. |

### The call object `c`

| Field | Meaning |
|---|---|
| `c.user` | Who acts: the caller, or the grantor when a delegate passes `on_behalf_of` |
| `c.by` | Who signed the message: the caller (or the delegate) |
| `c.delegated` | `c.user != c.by` |
| `c.origin` | `user`, `extension`, `codex`, `replay` or `shell` |
| `c.proposal` | The passed proposal this call replays, if any |

### Calling other canisters

An operation that calls another canister is a generator: it `yield`s the call, and dispatch drives
it. Such an operation cannot be a `read` (queries cannot make update calls).

```python
@op("token.freeze", signing=True, governed=realm_wide, parties=lambda a: {a.get("account", "")})
def token_freeze(c, args):
    token = find(Token, args["symbol"])
    method = "freeze_account" if args.get("frozen", True) else "unfreeze_account"
    reply = yield from chain.call(token.ledger, method,
                                  f'(record {{ account = {account(args["account"])}; '
                                  f'reason = opt {text(args.get("reason", "")[:64])} }})')
    if outcome(reply) is None:
        raise Fail(f"{method} refused: {reply[:200]}")
    return {"account": args["account"], "frozen": method == "freeze_account"}
```

A call the realm pays for has a limit that the realm's own running sets, whoever may make it: a member's key derivation
(`crypto_derive_key`, a vetKD derivation of about 26 billion cycles) runs at most 30 times a day for each member and
1,000 times a day for all of them together (once they had 500, a member who had 3 that day is told to try again
tomorrow, so the rest stays for those who had fewer), and not at all while the realm holds less than 1 T cycles, and the browser
derives it once for as long as its tab is signed in as the member; a journal issue is signed once, ever
(`journal_sign`); the Email senders' keys and mails are counted a day (`api/email.py`); an HTTPS outcall fetches only
what a vote installs or a sync source names.

### Pagination

Lists are paged by id range. Pass `from` (default 1) and `count` (default 100, at most 500); the
reply carries `next`, the `from` of the next page, or `null` at the end.

```python
@op("user.view", read=True)
def user_list(c, args):
    rows, nxt = page(User, args)
    return {"users": [card(u) for u in rows], "next": nxt}
```

A page may hold fewer rows than `count` when a filter drops some; keep going until `next` is null.

### Helpers in [`core/db.py`](../../src/realm_backend/core/db.py)

| Helper | Use |
|---|---|
| `find(Entity, id)` | Load a row or `Fail("unknown Entity 'id'")` |
| `first(Entity, field, value)` | First row with an indexed field value, or `None` |
| `each(Entity, field, value)` | Iterate rows by an indexed field |
| `page`, `page_by` | Paginated lists (above) |
| `next_id(Entity, "P")` | The next readable id, e.g. `P-8` |
| `ref(row)` / `deref("User:alice")` | Polymorphic references as `Entity:id` text |
| `view(row, *fields)` | A plain dict of a row's fields |
| `Fail(message)` | Refuse with a readable error |

## Audit

Every successful call of a non-read operation is stored as an `Event`: operation, user, signer,
origin, arguments and the plain fields of the result, with secrets (`code`, `private_data`,
`payload`, `ciphertext`) removed. The log keeps the latest 2,000 events of each of three kinds (`Event.ring`): calls
whose permission nobody has to be given (public, `self.*`, or in the member profile) and what quarters, linked realms and
Email senders report, what the codex does, and the rest. Each new event drops the one of its kind that falls out, with `Event.forget`, about 1.7 M instructions
(`Entity.delete` would cost 20 M here). Read them with `events` (permission `realm.monitor`).

## Calling operations from Python

Inside the backend, `core.op.call(name, args, user, origin)` runs an operation through dispatch
and the permission check and returns its reply as a dict. Sandboxed code uses `rpc(name, **args)` instead; see
[sandboxing](sandboxing.md).

## The console

In the alpha release (`ALPHA_RELEASE` in `constants.py`) only a controller of the canister can use the shell. The realm
refuses everyone else, `shell.execute` or not, and the `shell` operation answers no canister either. In a later release,
whoever holds `shell.execute` can open a Python console on the realm, as themselves:

```bash
basilisk-toolkit shell --canister realm_backend --network local --identity ana
realm_backend# ggg.proposal_create(title="Bike lane")
realm_backend# for p in ggg.proposal_list()["proposals"]: print(p["id"], p["title"], p["status"])
```

`ggg.<operation>(name=value)` runs an operation with the caller's own permissions, answers its reply as a dict, and raises
a `Refused` (`Forbidden: department_create needs org.create`) when the realm refuses it. The code runs in the
[sandbox](sandboxing.md). What JSON can hold (text, numbers, lists, dicts by text) is kept for the next line; functions and
imports are not, so send those as one script. Code that waits for another canister, as a payment does, runs again from the top with the replies
it already had, at most 30 times; each operation runs once. The audit log names every operation that changes something, never the code.

No profile has `shell.execute` but `admin`: a realm's codex or its administrators decide who else does. A controller of
the canister gets a root shell instead, past every permission; the toolkit's `%` commands that read the canister
(`%ls`, `%df`, `%db`, `%cat`, `%task`) need it.

Underneath, the canister's `__shell__` passes the code to the `shell` operation, which a program can call through `run`
too: `code` for lines as above, in a person's own call only, or `expr` for one expression, where `ops.<name>(args)`
answers the reply unraised:

```bash
realms local call shell '{"expr": "ops.proposal_list({\"status\": \"voting\"})"}'
```
