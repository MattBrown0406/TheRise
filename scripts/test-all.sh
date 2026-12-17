#!/usr/bin/env bash
# Every test suite, then one line per suite saying what ran and what did not.
#
#   npm test        (or: bash scripts/test-all.sh)
#
# A suite that cannot run on this machine is SKIPPED in capitals on its own line
# at the end, not buried in the scroll above: the native storage tests need a
# Swift toolchain, and "npm test passed" on Linux used to read as if they had
# run. A skip does not fail the run; a failure does.
set -uo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

log="$(mktemp)"
trap 'rm -f "$log"' EXIT
results=()
failed=0

# suite <name> <command...>: runs it with its output shown, keeps its last line.
suite() {
  local name="$1"; shift
  echo
  echo "=== $name"
  "$@" 2>&1 | tee "$log"
  local status="${PIPESTATUS[0]}"
  local summary
  summary="$(grep -v '^[[:space:]]*$' "$log" | tail -1)"
  if [ "$status" -ne 0 ]; then
    failed=$((failed + 1))
    results+=("FAILED   $name - $summary")
  elif [[ "$summary" == SKIP* ]]; then
    results+=("SKIPPED  $name - NOT verified on this machine (${summary#SKIP: })")
  else
    results+=("passed   $name - $summary")
  fi
}

suite "source monitor fixtures (scripts/test-monitor-sources.mjs)" node scripts/test-monitor-sources.mjs
suite "app behaviour tests (scripts/test-app-logic.mjs)" node scripts/test-app-logic.mjs
suite "app behaviour tests on other dates and in other time zones (scripts/test-time-travel.sh)" bash scripts/test-time-travel.sh
suite "real-DOM tests (scripts/test-app-dom.mjs)" node scripts/test-app-dom.mjs
suite "launch-contract checks (scripts/test-native-launch.py)" python3 scripts/test-native-launch.py
suite "native storage, alert and Watch tests (scripts/test-rise-store.sh)" bash scripts/test-rise-store.sh

echo
echo "=== Summary"
for line in "${results[@]}"; do
  echo "$line"
done
if printf '%s\n' "${results[@]}" | grep -q '^SKIPPED'; then
  echo
  echo "native tests SKIPPED (no swiftc): run scripts/test-rise-store.sh on a Mac before a release."
fi
if [ "$failed" -gt 0 ]; then
  echo
  echo "$failed suite(s) FAILED"
  exit 1
fi
