#!/usr/bin/env bash
# e2e_basic.sh — the four things a realm must do, in a browser, in a few minutes: a founder creates it with the wizard,
# a second person joins, a poll is voted, and a payment is voted and made (the @basic tests of tests/standalone).
#
#   scripts/e2e_basic.sh            # E2E_PORT, E2E_DIR and E2E_CODEX to change the port, the work dir and the codex
#
# No Casals: a local network with a file registry (the release casals.local.json names) and this tree's marketplace, then
# the realm of scripts/e2e_ui.sh. The network runs without Internet Identity, whose subnets make every call many times
# slower: the tests sign for the people they play. The whole product and every browser test: scripts/up.sh -e local, scripts/e2e_ui.sh.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
export TERM="${TERM:-xterm}" E2E_CODEX="${E2E_CODEX:-syntropia}" E2E_DIR="${E2E_DIR:-/tmp/realms-e2e-basic}"
PORT="${E2E_PORT:-8000}"
URL="http://127.0.0.1:$PORT"
ID="${REALM_IDENTITY:-local-dev}"
NET="$E2E_DIR/network"
export CASALS_HOME="$E2E_DIR/casals-home" REALM_IDENTITY="$ID"
step() { printf '\n== %s (%ss)\n' "$*" "$SECONDS"; }

in_net() { (cd "$NET" && icp "$@"); }
trap 'kill $(jobs -p) 2> /dev/null || true; in_net network stop local > /dev/null 2>&1 || true' EXIT

step "Build: the backends, the realm's page and the extensions"
mkdir -p "$NET/artifacts" "$CASALS_HOME/realms-product"
packages=$(python3 - <<'PY'
import json, os
core = json.load(open("core-extensions.json"))["core_extensions"]
codex = json.load(open(f"codices/codices/{os.environ['E2E_CODEX']}/manifest.json"))
print("\n".join(dict.fromkeys(core + codex["dependencies"])))
PY
)
{
  export PYTHONHASHSEED=0
  CANISTER_CANDID_PATH="$PWD/src/realm_backend/realm_backend.did" python3 scripts/pack_realm_backend.py --variant test
  template=$(python3 scripts/basilisk_cedar_template.py marketplace)
  [ -f "$template" ]
  BASILISK_TEMPLATE_WASM="$template" CANISTER_CANDID_PATH="$NET/artifacts/marketplace_backend.did" \
    python3 -m basilisk marketplace_backend src/marketplace_backend/main.py
  cp .basilisk/marketplace_backend/marketplace_backend.wasm "$NET/artifacts/"
} > "$E2E_DIR/backends.log" 2>&1 & backends=$!
{
  npm ci --ignore-scripts --no-audit --no-fund
  npm run build --workspace packages/extension-bridge
  (cd src/realm_frontend && REALMS_BUILD_VARIANT=test npm run build)
  python3 scripts/check_frontend_variant.py src/realm_frontend/dist test
} > "$E2E_DIR/page.log" 2>&1 & page=$!
# Three at a time: each is an npm ci and a vite build of its own.
xargs -P 3 -I{} realms files build --extensions {} <<< "$packages" > "$E2E_DIR/extensions.log" 2>&1 & extensions=$!

python3 - "$NET/artifacts/file_registry.wasm" <<'PY'
import gzip, hashlib, json, sys, urllib.request
wasm = next(w for w in json.load(open("casals.local.json"))["registry"]["wasms"] if w["family"] == "file-registry")
repo, asset = wasm["source"].removeprefix("release:").rsplit(":", 1)
url = "https://github.com/{}/releases/download/{}/{}".format(*repo.split("@"), asset)
data = gzip.decompress(urllib.request.urlopen(url).read())
if hashlib.sha256(data).hexdigest() != wasm["sha256"]:
    sys.exit(f"{asset} is not the file casals.local.json names")
open(sys.argv[1], "wb").write(data)
PY
cat > "$NET/icp.yaml" <<YAML
networks:
  - name: local
    mode: managed
    gateway: {bind: 127.0.0.1, port: $PORT}
environments:
  - {name: local, network: local}
canisters:
  - name: file_registry
    recipe: {type: "@dfinity/prebuilt@v2.0.0", configuration: {path: artifacts/file_registry.wasm}}
  - name: marketplace_backend
    recipe: {type: "@dfinity/prebuilt@v2.0.0", configuration: {path: artifacts/marketplace_backend.wasm}}
YAML
in_net network start -d local
for part in backends page extensions; do
  wait "${!part}" || { cat "$E2E_DIR/$part.log"; echo "::error::the build of the $part failed"; exit 1; }
done

step "Deploy the file registry and the marketplace"
in_net deploy -e local --identity "$ID" --yes
registry=$(in_net canister status file_registry -e local --identity "$ID" --id-only)
marketplace=$(in_net canister status marketplace_backend -e local --identity "$ID" --id-only)
call() { in_net canister call "$1" "$2" "$3" -e local --identity "$ID"; }
quoted() { python3 -c 'import json, sys; print("(" + json.dumps(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2])))) + ")")' "$@"; }
call file_registry grant_publish "$(quoted namespace '*' principal "$(icp identity principal --identity "$ID")")"
call marketplace_backend set_file_registry_canister_id "(\"$registry\")"
python3 - "$CASALS_HOME/realms-product/realms-product.local" "$URL" "$registry" "$marketplace" <<'PY'
import json, sys
out, url, registry, marketplace = sys.argv[1:]
json.dump({"network_url": url}, open(out + ".json", "w"))
json.dump({"bindings": {"fleet-file-registry": registry, "marketplace-backend": marketplace}},
          open(out + ".export.json", "w"))
PY

step "Publish the codex and the extensions"
publish() { realms files publish --network "$URL" --registry "$registry" --identity "$ID" "$@"; }
export -f publish; export URL registry ID
publish --codices-only --codices "$E2E_CODEX" > "$E2E_DIR/publish.log" 2>&1 & codex=$!
xargs -P 4 -I{} bash -c 'publish --extensions-only --extensions {}' <<< "$packages" >> "$E2E_DIR/publish.log" 2>&1 \
  && wait "$codex" || { cat "$E2E_DIR/publish.log"; exit 1; }

step "Create the realm and run the @basic tests"
scripts/e2e_ui.sh --project=wizard --project=proposals --grep @basic "$@"
step "Done"
