# Vendored Candid declarations for GaaS canisters

The directories `realm_registry_backend/` and `realm_installer/` contain
Candid interface files and generated JS/TS bindings vendored from
[smart-social-contracts/gos-as-a-service](https://github.com/smart-social-contracts/gos-as-a-service)
release artifacts.

Source `.did` files live under `src/gos-vendor/<canister>/` (not here), so
regenerating the bindings in this tree never deletes the candid input. Refresh
both trees when bumping the GOS release pin in `scripts/fetch_gos_artifacts.py`
(`GOS_RELEASE`): copy the new `.did` files into `src/gos-vendor/`, then run
`scripts/generate_declarations.py` (didc), which writes every directory here
from its `.did`. `--check` says whether the committed files are current.

`realm_backend/` is the exception: it holds only the methods the frontends call
(`read` and `run`, with the init argument), which the script cuts from
`src/realm_backend/realm_backend.did`. Its `.did` here is that cut, not a copy.
The script writes the realm frontend's committed copy
(`src/realm_frontend/src/lib/declarations/realm_backend/`) with it, and
`--check` covers both.
