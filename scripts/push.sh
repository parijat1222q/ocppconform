#!/usr/bin/env bash
# The only way a push leaves this clone: preflight first, then the push.
#
# Hooks are disabled in this checkout (git is invoked with core.hooksPath=/dev/null), so a
# .git/hooks/pre-push cannot be the guard. This script is the guard instead: it runs the same
# gates CI runs, and refuses to push when one of them fails, so a local green means what CI's
# green means.
#
#   scripts/push.sh <github-token> HEAD:main
#   scripts/push.sh <github-token> --no-verify HEAD:main     # not recommended
set -u
cd "$(dirname "$0")/.."

token=${1:?usage: scripts/push.sh <github-token> [refspec...]}
shift

if ! ./scripts/preflight.sh; then
  echo
  echo "nothing was pushed: preflight failed. Fix the steps above, or say why they do not apply."
  exit 1
fi

exec git push "https://parijat1222q:${token}@github.com/parijat1222q/ocppconform.git" "$@"
