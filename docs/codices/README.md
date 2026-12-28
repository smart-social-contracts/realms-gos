# Codices

A **codex** is a realm's laws and settings as code: the fees, the departments and courts it starts
with, what happens when someone joins or when the realm enters a new stage. Each realm runs exactly
one codex. The first-party ones are in
[realms-codices](https://github.com/smart-social-contracts/realms-codices) (the `codices/`
submodule): `agora`, `dominion`, `syntropia`.

| Page | What it covers |
|---|---|
| [SDK](sdk.md) | `ggg_sdk`: `hook`, `realm`, and the helpers |
| [Build, test, publish](build-test-publish.md) | From an empty folder to a codex running in a realm |
| [The layered codex](layered-codex.md) | Legislation from several sources as chapters, pinned by checksum and installed by vote |
| [The signed official journal](journal-signature.md) | How each closed issue of a realm's journal is signed by its canister, and how anyone verifies it |

## The package

```text
my_codex/
├── manifest.json      id, version, kind: codex, codex_api_version: 2, hooks, capabilities,
│                      configuration (fees, governance, membership, …) and seed data
└── backend/
    └── hooks.py       the hooks, one self-contained module
```

## A hook

```python
from ggg_sdk import hook, realm


@hook
def on_user_register(args):
    fee = realm.setting("fees.registration", 0)
    if realm.stage in ("beta", "production") and fee > 0:
        invoice = realm.invoice(args["user"], fee, "registration")
        realm.notify(args["user"], "Welcome", "Please settle your registration invoice.")
        return {"invoice": invoice["invoice"]}
    realm.notify(args["user"], "Welcome", "Nothing to pay for now.")
    return {"stage": realm.stage}
```

A hook **reads** (the configuration, the realm's facts, read operations) and **returns effects**:
the operations it wants run. The realm applies them after the hook ends, through the normal
operations, checked by Cedar. See [Sandboxing](../architecture/sandboxing.md#codex-hooks).

## Hooks (codex_api_version 2)

All are optional. The manifest's `hooks` lists the ones the codex implements.

| Hook | Fired by | `args` | Returns |
|---|---|---|---|
| `init` | `codex_install`, after activating the codex | `{}` | anything |
| `on_user_register` | `realm_join`, after someone joins | `{"user"}` | anything |
| `on_stage_change` | a change of the realm's stage | `{"stage"}` | anything |
| `on_seats_change` | `position_create`, `position_edit` and `position_close`, when a department has more or fewer seats than before; not when a codex made the change | `{"department", "before", "seats", "policy"}` | anything; the codex may set the department's policy anew |
| `on_invoice_paid` | the check that finds an invoice paid | `{"invoice", "payer", "reason"}` | anything |
| `check_appointment` | `appoint` and `appoint_acting`, for a member | `{"user", "position", "status", "reason"}`, the last two of the membership | `{"refuse": "<why>"}` refuses it; anything else lets it through, and so does a hook that fails: the codex is then unhealthy |
| `assign_quarter` | `join_targets`, in a federation | `{"user", "quarters": [{"id", "name", "population", …}]}` | `{"quarter": "<id>"}`, one of the offered ids; anything else keeps the default |
| `federal_vote_outcome` | the end of a vote of this realm's member realms: every leg is in, or the deadline has passed | `{"vote", "action", "legs": [{"realm", "name", "population", "member", "status", "outcome", "yes", "no", "abstain", "eligible"}], "tally"}` | `True` passes the vote; anything else fails it, a text being the reason. It only answers: with an effect it fails |
| `member_realm_vote` | the look at a realm this one is a member of, when it finds a new vote of its member realms | `{"realm", "vote", "action"}` | `{"department": "<id>"}`, who decides this realm's word; anything else leaves it to the whole realm |

A codex may list more functions in `hooks` and have the realm run them on a schedule: `realm.schedule(pay_salaries)`
in a hook runs the codex's `pay_salaries` (also a `@hook`) at once and then every hour, with `args` `{}`. It needs
`codex_task_schedule` in `capabilities`. The function runs as any hook does, with the same capabilities. The task belongs
to the realm: it shows in the task list, no member can change it, and it ends when the active codex no longer lists the
function. Schedule again in `init`, so that an upgrade of the codex keeps its schedule: that keeps the rhythm, so the
new version's function first runs when the old one's would have. A revert starts again what the restored codex had
scheduled.

`setup_launch` puts the realm in `alpha`, and `realm_stage_set` then in `beta` and `production`. The department to which
the codex gives `realm.set_stage` decides, when the call names it, else the whole realm does. Nothing enters the later
stages of the lifecycle (`deprecation`, `terminated`, GGG §10) yet.

The realm does not apply a manifest's `governance` by itself: a codex that declares voting rules sets them in `init` with
`governance_update` (in `capabilities`). To change what an earlier version set and leave alone what the realm voted since,
keep what was set with `realm.remember` and compare; Agora does this for its voting rules and departments.

An entry of the manifest's `parameters` with `decided_by`, a department, is a setting that department may change with
`codex_setting_set`, within the entry's `min` and `max`.

`init` should be **idempotent**: it runs again on every install of the codex, upgrades included. A revert
does not run it.

A failing hook never fails the operation that fired it. `codex_status` then reports the codex as
unhealthy, with the error, until a hook succeeds again. However the hook fails counts: an error inside it,
a function the code does not define, a signature that does not take what the realm gives it (`init(args,
context)`), a spent budget.

The same holds for `init` when a codex is installed: a failing `init` never undoes the install. The switch
stands, the call (and the proposal that carried it) succeeds with the hook's failure in `init`, and the codex
is unhealthy with the reason until a hook succeeds. A manifest that lists a hook its code does not
define as a function of its own (`def` or `async def`, decorated or not, at the top of the module: not a method, not
nested in another function, not assigned or imported) is refused before anything is installed: such a hook could
never run. It is read from the compiled code, so it comes after the trust policy: `codex_install` checks it once the
code is trusted, and the filing of an install (and a call's own check) only for code the realm takes without asking
anyone (no approval required, or the code's checksum pinned), as it compiles no other. A codex of the file registry
(`codex` and `version`) is fetched by the call, so it is checked there only. What it fetches is held to what a sent
package is: a manifest that is not JSON, is not a record that is not empty, nests lists or records more than 100
levels deep, or whose `id` and `version` are not text or whose `hooks` and `capabilities` are not lists of text, and
code that is not UTF-8 or a file that is not base64, are refused with the file named. So is a reply of the registry
that is not a record, a call to it that fails (it ran out of instructions on a large file, or its reply is over the
limit), and a reply that holds a lone surrogate: the install fails, with the reason recorded, and the vote or the
timer that ran it concludes. An extension's install (`extension_install`) reads its manifest the same way (it nests no deeper than a codex's may), and the frontend it copies from the registry: the listing, each chunk and the store call to the realm's frontend are held to a record or a list, a count and base64, or refused with the file named. The checks
are the same on the canister, whose JSON and base64 are its own and stop at limits of their own: whatever they raise
is caught, and the shapes are tested there (`tests/deployed/test_registry_path.py`).

## Capabilities

`capabilities` in the manifest lists every operation the codex may use, by name:

```json
"capabilities": ["user_list", "department_list", "realm_configure", "department_create",
                 "invoice_create", "notification_send", "payroll_run"]
```

- **Read** operations in the list (`user_list`) can be called during the hook with `realm.call`.
  At most 32.
- The others (`invoice_create`) can only be returned as effects.
- Anything not listed is refused by Cedar's guardrail.

A codex acts as the realm itself, so its capabilities are powerful: this list is what a reviewer
and a voting member should read first.

## Configuration

Every other block of the manifest (`fees`, `governance`, `membership`, `onboarding`, `seed`, …) is
configuration the hooks read with `realm.setting("fees.registration")`. A realm's
`manifest_data.config_overrides` are merged over it, so a realm can change values without changing
the codex (`codex_setting_set`, for the `parameters` the codex lets a department change).

`realm.seed()` creates the departments of the manifest's `seed` that do not exist, with their policy, fund and
seats. For one that exists, such as `Administration`, the root department every realm starts with, the realm sets the
policy the codex declares when it installs it, where nobody chose that department's policy, and in setup also where an
earlier codex did; a policy the founder or a vote chose stays, also when the seed runs again after an upgrade, and the
install's reply lists it under `policies`. A codex that declares none for `Administration` leaves the realm to its
founder, who has the only seat there and goes on deciding alone after the launch
([how a realm starts](../architecture/governance-and-delegation.md#governed-operations)).

A codex installed while the realm is in setup sets the realm's voting rules from its `governance` block, as
`governance_update` would: `voting_window_days` (days), `approval_threshold` (a share: 0.5 is a half; below 1, which
no yes votes can exceed, so a codex that declares 1 is not installed) and `quorum_percent` (percent of the members). A
rule the founder set with `governance_update` stands; a rule an earlier
codex brought is replaced, and one that only the earlier codex declared goes back to unset when it is replaced or
uninstalled in setup. The founder may change them with `governance_update` until the launch,
and `setup_launch` refuses a realm whose quorum nobody has decided: no codex declared one and no `governance_update`
set one. An explicit 0, the codex's or the founder's, launches. A codex installed after the launch leaves the realm's
rule as it is; a realm launched before the launch asked keeps its rule, and `realm_monitor` notes a quorum of 0.

These three are the only keys of the `governance` block the core reads. Any other key there is for the codex's own
hooks, which read it with `realm.setting`; the core neither applies nor refuses it. The reply of `codex_install` and
`codex_status` show it in `governance`:

- `applied`: each key the core read, with the `rule` it sets, the value the codex `declares`, the rule `in_force` (as
  `governance_update` takes it) and who chose that value (`chosen_by`: `codex`, `governance`, or "" for a rule
  nobody set). A `note` says why when the realm keeps another value, for example "the codex declares 50 %, the
  realm keeps the 60 % its founder set".
- `unused`: the keys the core did not read.
- `rules`: the realm's voting rules in force, each with its `value` and `chosen_by`. A quorum nobody has decided has
  no value.

`parameters` describes the values a founder may tune in the setup wizard:

```json
"parameters": [
  { "path": "governance.voting_window_days", "label": "Voting window (days)",
    "type": "number", "default": 7, "min": 0.0001 }
]
```

## In a realm

| Operation | Governed | Does |
|---|---|---|
| `codex_install {url, checksum}` | realm-wide | Installs a package, or a layered codex, from an https address ([how](../architecture/trust-and-registry.md#one-way-to-install-an-address-and-a-checksum)). Returns `job`. |
| `codex_install {codex, version}` | realm-wide | Fetches `ext/<id>/<version>/` (manifest + `backend/hooks.py`), checks the trust policy, activates it, runs `init`. The replaced codex is kept. |
| `codex_install {manifest, source}` | realm-wide | The same from inline code; its checksum must be pinned in the trust policy. |
| `codex_revert` | realm-wide | Back to the codex it replaced. |
| `codex_uninstall` | realm-wide | Run with no codex. |
| `codex_status` | read | The active codex, its health, hooks, effective configuration, and the install history. A layered codex shows its layers, chapters and `activates_at`; `pending` is the layered codex waiting for its time and `job` the latest install job. |

`codex_install` installs only the codex. Its `dependencies` (extensions) are installed separately;
`realms local setup --codex <id>` does both.
