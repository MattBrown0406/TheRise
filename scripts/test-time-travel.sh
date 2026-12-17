#!/usr/bin/env bash
# Runs the behaviour suite on a fixed list of future dates and in other time
# zones, so an assertion that only passes today fails now rather than on the day.
#
#   scripts/test-time-travel.sh          # logic suite: seconds per date
#   scripts/test-time-travel.sh --dom    # also the DOM suite on four dates and two zones (about 2 minutes each)
#
# The clock is shifted by RISE_TEST_NOW (scripts/lib/test-clock.mjs). Each line
# of DATES is an instant in UTC and what it is on Oregon's clock. Add a date
# when a calendar rule is added to the app: a season boundary, a booklet year,
# a DST change.
set -uo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

DATES=(
  "2026-12-01T08:30:00Z|Dec 1 2026, 12:30 AM PST - winter fly lists begin"
  "2026-12-31T20:00:00Z|Dec 31 2026, noon - last day of the bundled booklet year"
  "2027-01-01T08:05:00Z|Jan 1 2027, 12:05 AM PST - the 2027 regulations take effect"
  "2027-01-15T20:00:00Z|Jan 15 2027, noon - one-fly January lists"
  "2027-02-28T20:00:00Z|Feb 28 2027, noon - the day before the March 1 check"
  "2027-03-01T20:00:00Z|Mar 1 2027, noon - the March 1 check is due"
  "2027-03-14T10:30:00Z|Mar 14 2027, 3:30 AM PDT - clocks went forward an hour ago"
  "2027-05-22T19:00:00Z|May 22 2027, noon - general trout season opens"
  "2027-06-15T19:00:00Z|Jun 15 2027, noon - peak season"
  "2027-08-15T04:30:00Z|Aug 14 2027, 9:30 PM PDT - after every prime window"
  "2027-10-31T19:00:00Z|Oct 31 2027, noon - last day of the general season"
  "2027-11-01T20:00:00Z|Nov 1 2027, noon - closed seasons begin"
  "2027-11-07T09:30:00Z|Nov 7 2027, 1:30 AM PST - clocks went back half an hour ago"
  "2028-02-29T20:00:00Z|Feb 29 2028, noon - leap day, two booklets on"
)
# Dates the DOM suite is also run on with --dom.
DOM_DATES=("2026-12-01T08:30:00Z" "2027-01-15T20:00:00Z" "2027-06-15T19:00:00Z" "2028-02-29T20:00:00Z")
# The device's zone must never decide Oregon's date.
ZONES=("Asia/Tokyo" "UTC" "Pacific/Auckland")
DOM_ZONES=("Asia/Tokyo" "UTC")

with_dom=0
for arg in "$@"; do
  case "$arg" in
    --dom) with_dom=1 ;;
    -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failed=0
runs=0

# The behaviour suite takes a few seconds and holds no shared state, so its
# runs go four at a time; the DOM suite launches a browser and runs alone.
LOGIC_JOBS="${RISE_TEST_JOBS:-4}"

# queue <label> <suite script> <RISE_TEST_NOW or ""> <TZ or "">
queued=()
queue() { queued+=("$1|$2|$3|$4"); }

one() {
  local index="$1" suite="$2" now="$3" zone="$4"
  env ${now:+RISE_TEST_NOW="$now"} ${zone:+TZ="$zone"} node "$suite" >"$work/$index.log" 2>&1
  echo $? >"$work/$index.rc"
}

# flush <jobs>: runs what is queued, <jobs> at a time, and reports in order.
flush() {
  local jobs="$1" index=0 running=0 entry label suite now zone rest
  for entry in "${queued[@]}"; do
    label="${entry%%|*}"; rest="${entry#*|}"
    suite="${rest%%|*}"; rest="${rest#*|}"
    now="${rest%%|*}"; zone="${rest#*|}"
    one "$index" "$suite" "$now" "$zone" &
    index=$((index + 1)); running=$((running + 1))
    # macOS ships Bash 3.2, which has no wait -n. Wait for a full
    # batch before starting another, including the serial browser runs.
    if [ "$running" -ge "$jobs" ]; then wait; running=0; fi
  done
  wait
  index=0
  for entry in "${queued[@]}"; do
    label="${entry%%|*}"
    runs=$((runs + 1))
    summary="$(grep -E '^[0-9]+/[0-9]+ checks passed' "$work/$index.log" | tail -1)"
    if [ "$(cat "$work/$index.rc" 2>/dev/null)" = "0" ]; then
      echo "ok    $label  $summary"
    else
      failed=$((failed + 1))
      echo "FAIL  $label  $summary"
      # A suite that died without a summary line still has to say why.
      { grep -E '^  FAIL ' "$work/$index.log" || tail -5 "$work/$index.log"; } | sed 's/^/        /'
    fi
    index=$((index + 1))
  done
  rm -f "$work"/*.log "$work"/*.rc
  queued=()
}

echo "Behaviour suite on other dates (scripts/test-app-logic.mjs)"
for entry in "${DATES[@]}"; do
  queue "${entry#*|}" scripts/test-app-logic.mjs "${entry%%|*}" ""
done
for zone in "${ZONES[@]}"; do
  queue "today, device in $zone" scripts/test-app-logic.mjs "" "$zone"
done
queue "Jan 1 2027 12:05 AM PST, device in Asia/Tokyo" scripts/test-app-logic.mjs "2027-01-01T08:05:00Z" "Asia/Tokyo"
flush "$LOGIC_JOBS"

if [ "$with_dom" = 1 ]; then
  echo
  echo "DOM suite on other dates (scripts/test-app-dom.mjs)"
  for now in "${DOM_DATES[@]}"; do
    queue "$now" scripts/test-app-dom.mjs "$now" ""
  done
  for zone in "${DOM_ZONES[@]}"; do
    queue "today, device in $zone" scripts/test-app-dom.mjs "" "$zone"
  done
  flush 1
fi

echo
if [ "$failed" -gt 0 ]; then
  echo "$failed of $runs time-travel runs FAILED"
  exit 1
fi
echo "$runs/$runs time-travel runs passed"
