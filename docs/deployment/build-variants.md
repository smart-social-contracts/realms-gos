# Build variants: production vs test WASM

Test-mode code paths are **compiled out** of a production build, not merely
switched off at runtime. A stale `test_mode` row in the database, a compromised
admin session, or an extension writing to the `Realm` entity all have nothing to
switch on, because the code is not in the artifact.

**Production is the default.** Every build is production unless you explicitly
ask for the test variant.

```bash
python3 scripts/pack_realm_backend.py                    # production (default)
python3 scripts/pack_realm_backend.py --variant test     # test
```

## How it works

`basilisk` packs the whole `src/realm_backend` tree, so anything left in that
tree ships. The variants therefore live **outside** it, in
`scripts/build_variants/{production,test}.py`, and the packer copies the selected
one over `src/realm_backend/core/build_variant.py` before packing and restores
production afterwards. Whatever was not selected is *absent*, not disabled.

After packing, the WASM is byte-scanned for the test-only symbols
(`TEST_ONLY_SYMBOLS` in the packer, defined only in `test.py`). A production build
containing any of them fails; a test build missing them fails too — a one-sided
check would pass vacuously. The scan runs in every path that builds a realm wasm
(`up.sh`, `publish_build.py`, `release.yml`, the PocketIC tests).

| | Production | Test |
|---|---|---|
| `test_flags_allowed(network, can_test_mode)` | always `False` | `can_test_mode`, or a network in `NON_PRODUCTION_NETWORKS` (`local`, `test`, `demo`); an unset or unknown network is production |
| `population(realm, counted)`: the members a realm shows (`realm_numbers`, its registry listing) | always `counted` | the realm's `demo_population` when more, where `test_flags_allowed`; it then says `members_simulated` |
| Test-only symbols in WASM | absent | present |

`realm_configure` (and the `realm` setup step) refuse `test_mode`, any enabled
`test_flags` and a `demo_population` unless `test_flags_allowed`. `demo_population` is the head count a demo realm
shows for a city whose people are no rows; unlike the flags it needs no `test_mode`, so it brings none of
test mode's banners. `can_test_mode` is set only by the install
step, once, by the realm's host; no endpoint sets it afterwards.

## Which artifact runs where

| Environment | Realm backend | Realm frontend |
|---|---|---|
| `production`, `staging` | production | production |
| `local`, and `test` / `demo` when they need deterministic identities | test | test |

`up.sh` and `publish_build.py` refuse the test variant for `staging` and `production`.
A release attaches both wasms: `realm-backend-<tag>.wasm.gz` (production) and
`realm-backend-test-<tag>.wasm.gz` (test). A test build published to a registry is
labelled `main-test.*` / `<version>+test`, so a production rollout never picks it up.

## Which artifact does a live canister run?

`status()` reports `build_variant`, but that is the canister speaking about itself.
The proof is the module hash: `icp canister status <id> -n ic` (or the IC dashboard) shows
the installed module's SHA-256, and `checksums-<tag>.txt` of the release lists two
hashes for each wasm: of the `.wasm.gz` file, and of the decompressed "module"
(`realm-backend-<tag>` for production, `realm-backend-test-<tag>` for test). The
canister's hash equals one of them, depending on whether it was installed gzipped. A
match is the artifact; anything else is a build nobody released.

## Frontend

The realm frontend has the matching split, via a Vite compile-time constant.
Unset means production; only the exact value `test` opts in.

```bash
npm run build                                # production bundle
REALMS_BUILD_VARIANT=test npm run build      # test bundle
python3 scripts/check_frontend_variant.py src/realm_frontend/dist production
```

`npm run dev` keeps test identities available. `publish_build.py --variant test`
builds both halves as test and labels the artifact `main-test.*` so a test build
is never picked up by a production `main` rollout.

**Never deploy a test variant to a production network.** Test builds exist for
CI and for demo environments that need deterministic identities.
