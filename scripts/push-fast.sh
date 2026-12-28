#!/usr/bin/env bash
# Push with the fast gates run first, so a --no-verify push cannot skip them by accident.
#
# Why this exists. A citation commit changed no logic and still turned the tree red: it moved an
# absence check far enough that the absence audit's guard window no longer covered it, and the
# push went out under --no-verify without `scripts/preflight.sh --fast` ever running. The targeted
# case runs I did see were evidence about the cases, not about the gates, and the gates are what
# CI runs first. A check you have to remember is the check that fails again tomorrow, so the
# order lives here instead of in a habit:
#
#   1. scripts/preflight.sh --fast   (external-coverage table, absence audit - seconds)
#   2. git push --no-verify, naming what the push rested on
#
# The full preflight stays the gate push.sh demands where a full sweep can finish. This script is
# for the pushes that cannot wait for one: it refuses to send anything when a fast gate is red,
# and it prints the verdict so the report can quote it.
#
#   scripts/push-fast.sh "what this push rested on"
set -euo pipefail

cd "$(dirname "$0")/.."

rested_on=${1:-}
if [ -z "$rested_on" ]; then
  echo "usage: scripts/push-fast.sh \"what this push rested on\"" >&2
  exit 2
fi
shift || true

echo "== fast gates"
if ! ./scripts/preflight.sh --fast; then
  echo
  echo "PUSH REFUSED: a fast gate is red. CI runs the same gates; fix it before pushing." >&2
  exit 1
fi

tree=$(git rev-parse 'HEAD^{tree}')
head=$(git rev-parse HEAD)
echo
echo "== pushing $head (tree ${tree:0:12})"
echo "   rested on: $rested_on"
GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -i $HOME/.ssh/ocppconform_deploy -o StrictHostKeyChecking=accept-new -o IdentitiesOnly=yes}" \
  git push --no-verify git@github.com:parijat1222q/ocppconform.git HEAD:main "$@"
