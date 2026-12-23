# Stored entity schemas

Each `*.json` file here is the entity schema a realm in the field stores (`_system/_schema`, ic-python-db's
`build_schema` output at its last upgrade). `tests/ggg/test_schema_upgrade.py` checks, for every file, that this
release's entities may replace it: the check a realm runs in `post_upgrade`, which rejects the upgrade when a field
without a default is added to an entity with no `migrate()`.

| File | Taken from |
|---|---|
| `deployed.json` | the wasm staging runs since 8 Nov 2026: realms-gos `b765793f`, wave 1 plus power-of-attorney phase 0 (`local-b765793f`), after an upgrade over itself |
| `staging.json` | the staging realm "Staging Test 20 Dec" (`mkkas`) on 0.8.3-rc2, read through `__shell__` on 22 Dec 2026: byte for byte v0.8.3-rc2's `tests/fixtures/current_schema.json` (sha256 of the compact JSON `796617da…`), which v0.8.3-rc3's is too: an upgrade from either meets the same check |

## Why a file

A realm installed fresh stores no schema, so an upgrade test that starts from a previous wasm never meets the check;
only a realm that was upgraded before does, and the staging realm was (realms-gos#620: `Event.grant`, `Land.area` and
`Land.assessed_value` would have made its upgrade fail). CI cannot start from a deployed wasm, so it starts from its
schema.

## Refresh it at each staging or production deploy

The file must be the schema of the oldest build still running anywhere that is upgraded to this branch. After a deploy
succeeds, the realm stores the schema of the build it now runs: replace the file with that (or add a file per
environment, `staging.json`, `production.json`: the test runs on every file).

From the wasm the realm runs, at the root of a worktree (PocketIC, no access to the realm):

```python
import sys
sys.path.insert(0, "tests/deployed")
from pic import Canister

realm = Canister("path/to/realm_backend.wasm", installer="snapshot")
realm.wait(600)
realm.upgrade()  # an upgrade stores the schema; an installed canister has none yet
print(realm.shell("import json\nfrom ic_python_db import Database\n"
                  "print(json.dumps(Database.get_instance().load('_system', '_schema'), sort_keys=True, indent=1))"))
```

Save the printed JSON as the file. The same two lines of Python read the schema straight from a live realm
through `__shell__` (an update call a controller makes; it writes nothing).

## `../current_schema.json`: the schema of this build

`tests/fixtures/current_schema.json` is the schema the **current** wasm stores, taken the same way. The fast test runs in
CPython, where `ggg` also imports the toolkit's crypto module that the canister never imports (its `KeyEnvelope` shadows
the realm's, and it adds a `CryptoGroup` and a `CryptoGroupMember`): `test_the_registry_is_what_the_canister_registers`
holds the registry the fast test checks to this file, and `tests/deployed/test_schema_snapshot.py` holds the file to the
wasm. When an entity changes (a field, a default, a `migrate()`), both fail until the file is taken again: build the
wasm of the branch, run the snippet above on it, save the output as `current_schema.json`, and commit it with the change.
(A diff of the file is the list of what the next deploy will change in the stored schema.)

Run `tests/ggg/test_schema_upgrade.py` after replacing a file. A file that was refreshed too early (from a build that
already has a new field) hides the problem the next deploy would meet.
