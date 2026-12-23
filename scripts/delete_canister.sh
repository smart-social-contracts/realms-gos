#!/bin/bash
# Delete a canister on a given network and recover cycles
#
# Usage: ./delete_canister.sh <canister_id> [network]
#   canister_id  - The canister ID to delete
#   network      - network: ic, or staging/demo/test (all on mainnet), or local (default: ic)
#
# Example:
#   ./delete_canister.sh <canister_id> ic

set -e

CANISTER_ID="${1}"
NETWORK="${2:-ic}"
# staging, demo, test and production are environments on mainnet, which icp calls ic.
case "$NETWORK" in staging|demo|test|production) ICP_NETWORK=ic ;; *) ICP_NETWORK="$NETWORK" ;; esac

if [ -z "$CANISTER_ID" ]; then
    echo "❌ Usage: $0 <canister_id> [network]"
    echo "   Example: $0 <canister_id> ic"
    exit 1
fi

echo "╭────────────────────────────────────────╮"
echo "│ 🗑️  Delete Canister & Recover Cycles    │"
echo "╰────────────────────────────────────────╯"
echo "📡 Network: $NETWORK"
echo "🆔 Canister: $CANISTER_ID"
echo ""

# Check current cycles balance
echo "💰 Current cycles balance:"
icp cycles balance -n "$ICP_NETWORK" 2>/dev/null || echo "   (could not check balance)"
echo ""

# Check canister status
echo "📊 Canister status:"
icp canister status "$CANISTER_ID" -n "$ICP_NETWORK" 2>/dev/null || echo "   (could not get status)"
echo ""

# Stop the canister first
echo "⏹️  Stopping canister..."
icp canister stop "$CANISTER_ID" -n "$ICP_NETWORK" 2>/dev/null || echo "   (already stopped or not found)"

# Delete and recover cycles (icp moves them to your cycles-ledger account first)
echo "🗑️  Deleting canister and recovering cycles..."
icp canister delete "$CANISTER_ID" -n "$ICP_NETWORK"

echo ""
echo "💰 New cycles balance:"
icp cycles balance -n "$ICP_NETWORK" 2>/dev/null || echo "   (could not check balance)"

echo ""
echo "✅ Done."
