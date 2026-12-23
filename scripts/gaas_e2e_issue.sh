#!/usr/bin/env bash
# Keeps one open GitHub issue while the nightly GaaS journey e2e (.github/workflows/realms-gaas-e2e.yml) is red, and
# closes it when a run is green. A red night nobody is told about gets ignored, and a real fault then hides behind it.
#
# Environment: JOB_STATUS (the e2e job's result: success, failure or skipped), RUN_URL, and GH_TOKEN with
# `issues: write`.
set -euo pipefail

title="GaaS journey e2e is red"

issue_body() {
  echo "The nightly GaaS journey e2e is red: ${RUN_URL}"
  echo
  echo "The run's summary names the commits it tested, and its artifact \`realms-gaas-ui-e2e\` holds the Playwright"
  echo "reports, screenshots and videos. The same run on a laptop: \`scripts/e2e_gaas.sh\`."
  echo
  echo "Kept up to date by \`.github/workflows/realms-gaas-e2e.yml\`; it closes itself when a run is green."
}

open_issue=$(gh issue list --state open --limit 200 --json number,title \
  --jq "map(select(.title == \"${title}\")) | first | .number // empty")

if [ "$JOB_STATUS" = "success" ]; then
  if [ -n "$open_issue" ]; then
    gh issue close "$open_issue" --comment "Green again: ${RUN_URL}"
  fi
elif [ -n "$open_issue" ]; then
  gh issue edit "$open_issue" --body "$(issue_body)"
else
  gh issue create --title "$title" --body "$(issue_body)"
fi
