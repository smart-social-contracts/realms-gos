#!/usr/bin/env bash
# Keeps one open GitHub issue while a check of .github/workflows/daily.yml is red, and closes it when it is green
# again. A red day nobody is told about gets ignored, and a real fault then hides behind it.
#
# Environment: CHECK (journey or install), JOB_STATUS (its job's result: success, failure or skipped), RUN_URL, and
# GH_TOKEN with `issues: write`.
set -euo pipefail

case "$CHECK" in
  journey)
    title="GaaS journey e2e is red"
    what="The daily gos.earth journey on main is red"
    how="Its artifact \`realms-gaas-ui-e2e\` holds the Playwright reports, screenshots and videos. The same run on a laptop: \`scripts/e2e_gaas.sh\`."
    ;;
  install)
    title="Install from PyPI is red"
    what="The daily onboarding with \`pipx install realms-gos\` from PyPI, in a fresh VM, is red"
    how="Its artifact \`devenv-artifacts\` holds the logs and screenshots. The same run on a laptop: \`devenv/devenv.sh run --cli-source pypi\`."
    ;;
  *) echo "::error::CHECK must be journey or install, not '${CHECK}'"; exit 1 ;;
esac

issue_body() {
  echo "${what}: ${RUN_URL}"
  echo
  echo "${how}"
  echo
  echo "Kept up to date by \`.github/workflows/daily.yml\`; it closes itself when a run is green."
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
