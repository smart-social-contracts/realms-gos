#!/usr/bin/env bash
# Keeps one open GitHub issue while a scheduled check is red, and closes it when a run is green: a red run nobody is
# told about gets ignored, and a real fault then hides behind it. One issue, updated in place, never one a day.
#
# Environment: TITLE (of the issue), JOB_STATUS (success, or anything else for red), RUN_URL, REPORT (optional: what
# failed, as markdown or as Playwright's JSON report), and GH_TOKEN with `issues: write`.
set -euo pipefail

# One entry per failed check, with the first lines of its error, then how many did not run.
FAILURES='
def failing($prefix):
  (.specs[]? | select(.ok | not) |
    "- **\($prefix)\(.title)**\n\n```\n"
    + ([.tests[].results[].error.message // empty] | first // "no error message"
       | gsub("\u001b\\[[0-9;]*m"; "") | split("\n") | .[:12] | join("\n"))
    + "\n```"),
  (.suites[]? | failing($prefix + .title + " › "));
([.suites[] | failing("")] | join("\n\n")),
([.. | objects | select(has("status") and has("results")) | select(.status == "skipped")] | length) as $skipped
  | if $skipped > 0 then "\n\($skipped) check(s) did not run because a check they depend on failed." else empty end
'

issue_body() {
  printf '%s: %s\n\n' "$TITLE" "$RUN_URL"
  if [ ! -s "${REPORT:-}" ]; then
    echo "The run left no report: see its log."
  elif [[ "$REPORT" == *.json ]]; then
    jq -r "$FAILURES" "$REPORT"
  else
    cat "$REPORT"
  fi
  printf '\nThis issue is updated by every red run and closes itself when one is green (docs/development/ci.md).\n'
}

open_issue=$(gh issue list --state open --limit 200 --json number,title \
  --jq "map(select(.title == \"${TITLE}\")) | first | .number // empty")

if [ "$JOB_STATUS" = success ]; then
  if [ -n "$open_issue" ]; then
    gh issue close "$open_issue" --comment "Green again: ${RUN_URL}"
  fi
elif [ -n "$open_issue" ]; then
  gh issue edit "$open_issue" --body "$(issue_body)"
else
  gh issue create --title "$TITLE" --body "$(issue_body)"
fi
