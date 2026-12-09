#!/usr/bin/env bash
# propose.sh <clone dir> <owner/repo> <branch> <title> <file>...
#
# Commits <file>... (already written in the clone) on <branch>, opens the pull
# request (or reuses an open one), waits for every check the base branch's
# protection requires, and squash-merges it. Nothing changed: does nothing.
#
# Shared by the platform's self-service workflows (onboard-app, app-resources,
# app-secret). Needs GH_TOKEN, with git credentials set up (gh auth setup-git), and
# RUN_URL for the commit and pull request text.
set -euo pipefail
DIR="$1" REPO="$2" BRANCH="$3" TITLE="$4"
shift 4

cd "$DIR"
git add -- "$@"
if git diff --cached --quiet; then
  echo "$REPO: nothing to change"
  exit 0
fi
git checkout -q -B "$BRANCH"
git commit -qm "$TITLE" -m "By $RUN_URL"
git push -qf origin "$BRANCH"

PR=$(gh pr list -R "$REPO" --head "$BRANCH" --state open --json url -q '.[0].url')
if [ -z "$PR" ]; then
  PR=$(gh pr create -R "$REPO" --head "$BRANCH" --base main --title "$TITLE" \
    --body "$(printf '%s\n\nOpened by %s' "$TITLE" "$RUN_URL")")
fi
echo "pull request: $PR"
if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  echo "- $REPO: $PR" >>"$GITHUB_STEP_SUMMARY"
fi

WANT=$(gh api "repos/$REPO/branches/main/protection/required_status_checks" -q '.contexts | length')
for _ in $(seq 1 90); do
  # Exits non-zero while checks are pending or before any is reported.
  STATES=$(gh pr checks "$PR" -R "$REPO" --required --json bucket -q '[.[].bucket]' 2>/dev/null || true)
  jq -e 'type == "array"' <<<"$STATES" >/dev/null 2>&1 || STATES='[]'
  if jq -e 'any(.[]; . == "fail" or . == "cancel")' <<<"$STATES" >/dev/null; then
    echo "::error::required checks failed: $PR"
    exit 1
  fi
  if [ "$(jq '[.[] | select(. == "pass")] | length' <<<"$STATES")" -ge "$WANT" ]; then
    gh pr merge "$PR" -R "$REPO" --squash --delete-branch
    exit 0
  fi
  sleep 20
done
echo "::error::required checks did not finish in 30 minutes: $PR"
exit 1
