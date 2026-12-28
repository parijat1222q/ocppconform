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

# The hook cannot be relied on: this sandbox runs every git command with
# -c core.hooksPath=/dev/null, so hooks never fire here, and a fresh clone has none until
# scripts/install-hooks.sh runs. This check is the one that holds in every environment, because it
# sits in the only path a push leaves this clone by.
gitdir=$(git rev-parse --git-dir)
tree_hash=$(git rev-parse "HEAD^{tree}")
diff_hash=$( { git status --porcelain; git diff; } | sha256sum | cut -d' ' -f1)
verdict=$(sed -n '1p' "$gitdir/preflight.verdict" 2>/dev/null)
verdict_tree=$(sed -n '2p' "$gitdir/preflight.verdict" 2>/dev/null)
verdict_diff=$(sed -n '3p' "$gitdir/preflight.verdict" 2>/dev/null)
# The suite measures the working tree, so the verdict has to name the same tree and the same
# uncommitted diff. A commit is not enough: a slice that ran on one tree and a slice that ran on a
# modified one is not a clean sweep.
if [ "$verdict" != "PREFLIGHT OK" ] \
   || [ "$verdict_tree" != "tree $tree_hash" ] \
   || [ "$verdict_diff" != "diff $diff_hash" ]; then
  echo "nothing was pushed: no green preflight verdict for this tree."
  echo "  verdict: ${verdict:-<none>} ${verdict_tree:-} ${verdict_diff:-}"
  echo "  this tree: tree $tree_hash diff $diff_hash"
  exit 1
fi

exec git push "https://parijat1222q:${token}@github.com/parijat1222q/ocppconform.git" "$@"
