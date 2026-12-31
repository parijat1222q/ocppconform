#!/usr/bin/env bash
# Everything CI checks that a local run can check, in one command.
#
# Four pushes on 27 Dec went out with a local green that CI did not share, and two of them were
# the same gate: docs/EXTERNAL-COVERAGE.md is generated from the code, so a case that starts or
# stops skipping in external mode changes it, and nothing regenerated it. A check you have to
# remember is a check that fails again tomorrow. scripts/push.sh runs this script and refuses to
# push when it fails, so the gates are structural rather than remembered.
#
#   scripts/preflight.sh           # everything below
#   scripts/preflight.sh --fast    # skip the slower case tests
#
# The full unit and case sweep is here because leaving it out is how three gates in one day were
# green locally and red on CI: the coverage table, the case sweep, and the unit and case tests
# themselves. It takes about thirteen minutes, which is the price of a push that means what CI
# means. --fast skips it, and a --fast push is a push nobody has checked.
set -u
cd "$(dirname "$0")/.."

# The pid file is what makes "is it running?" answerable: scripts/preflight-status.sh reads it
# with the log's mtime and a verdict line, because `pgrep -f preflight.sh` matches the shell that
# runs it and reported a dead preflight as running for three quarters of an hour. A second
# preflight is refused for the same reason a second test run is: they fight over fixed ports.
gitdir=$(git rev-parse --git-dir 2>/dev/null || echo .git)
pidfile=${PREFLIGHT_PIDFILE:-"$gitdir/preflight.pid"}

# What the suite actually measures is the working tree, not a commit: a slice that ran on one tree
# and a slice that ran on a modified one is not a clean sweep, and HEAD cannot tell the difference.
# The tree hash plus a hash of the uncommitted diff can.
tree_hash=$(git rev-parse "HEAD^{tree}" 2>/dev/null || echo no-tree)
diff_hash=$( { git status --porcelain 2>/dev/null; git diff 2>/dev/null; } | sha256sum | cut -d' ' -f1)
partial="$gitdir/preflight.partial"
verdict_file="$gitdir/preflight.verdict"
if [ -f "$pidfile" ]; then
  other=$(tr -dc '0-9' < "$pidfile" 2>/dev/null)
  if [ -n "${other:-}" ] && kill -0 "$other" 2>/dev/null; then
    echo "PREFLIGHT FAILED: another preflight is already running (pid $other)."
    echo "  One at a time: two runs fight over the fixed ports. Check it with"
    echo "  scripts/preflight-status.sh <its log> rather than starting a second one."
    exit 1
  fi
fi
echo $$ > "$pidfile"
trap 'rm -f "$pidfile"' EXIT

fast=0
mode=full
chunk_index=0
chunk_count=0
case "${1:-}" in
  --fast) fast=1 ;;
  --chunk)
    # The sweep takes thirteen minutes and one tool call here caps at two, so the suite is run in
    # slices. A slice on its own proves nothing; --finish writes the verdict only when every slice
    # passed against the same tree.
    mode=chunk
    chunk_index=${2:?usage: --chunk N M}
    chunk_count=${3:?usage: --chunk N M}
    ;;
  --finish) mode=finish ;;
esac

# The tests import the package from src, and the hook runs in whatever environment git was
# started from - a bare shell with no venv - so the path is set here rather than assumed.
export PYTHONPATH="src:scripts${PYTHONPATH:+:$PYTHONPATH}"

status=0
step() {
  local name=$1
  shift
  echo "== $name"
  if "$@"; then
    return 0
  fi
  echo "FAILED: $name"
  status=1
}

# ---------------------------------------------------------------------------
# Sliced sweep: --chunk N M runs one slice, --finish writes the verdict
# ---------------------------------------------------------------------------
modules=()
while IFS= read -r module; do modules+=("$module"); done < <(ls tests/test_*.py | sort)

if [ "$mode" = "finish" ]; then
  if [ ! -f "$partial" ]; then
    echo "PREFLIGHT FAILED: no slices recorded at $partial, so there is no sweep to finish."
    exit 1
  fi
  total=$(awk -F'\t' -v t="$tree_hash" -v d="$diff_hash" '$2==t && $3==d {print $1}' "$partial" | sort -u | wc -l)
  declared=$(awk -F'\t' -v t="$tree_hash" -v d="$diff_hash" '$2==t && $3==d {print $4}' "$partial" | sort -u | head -1)
  failed=$(awk -F'\t' -v t="$tree_hash" -v d="$diff_hash" '$2==t && $3==d && $5!="OK" {print $1}' "$partial" | sort -u | tr '\n' ' ')
  if [ -z "$declared" ]; then
    echo "PREFLIGHT FAILED: no slice was run against this tree (${tree_hash:0:12}/${diff_hash:0:12})."
    exit 1
  fi
  if [ -n "$failed" ]; then
    echo "PREFLIGHT FAILED: slices failed: $failed"
    exit 1
  fi
  if [ "$total" -lt "$declared" ]; then
    echo "PREFLIGHT FAILED: $total of $declared slices recorded for this tree; run the rest."
    exit 1
  fi
  # A sliced sweep does not vouch yet, and says so in the verdict. Running the suite in pieces
  # changed what it sees: tests.test_firmware passes alone and fails inside a slice, so the suite
  # is not order-independent and a sliced green would be a green for a run that never happened.
  # push.sh wants exactly "PREFLIGHT OK", so it refuses this until the order dependence is fixed.
  echo "PREFLIGHT OK (sliced: $total/$declared slices, tree ${tree_hash:0:12}) - not a verdict a push accepts"
  printf 'PREFLIGHT OK (sliced)\ntree %s\ndiff %s\nhead %s\n' \
    "$tree_hash" "$diff_hash" "$(git rev-parse HEAD 2>/dev/null || echo unknown)" > "$verdict_file"
  rm -f "$partial"
  exit 0
fi

if [ "$mode" = "chunk" ]; then
  count=${#modules[@]}
  if [ "$chunk_count" -lt 1 ] || [ "$chunk_index" -lt 1 ] || [ "$chunk_index" -gt "$chunk_count" ]; then
    echo "usage: scripts/preflight.sh --chunk N M   (1 <= N <= M)" >&2
    exit 64
  fi
  slice=()
  for index in "${!modules[@]}"; do
    if [ $(( (index % chunk_count) + 1 )) -eq "$chunk_index" ]; then
      slice+=("${modules[$index]}")
    fi
  done
  echo "== slice $chunk_index/$chunk_count: ${#slice[@]} module(s) of $count"
  if PYTHONPATH="src:scripts${PYTHONPATH:+:$PYTHONPATH}" python3 -m unittest "${slice[@]}"; then
    state=OK
  else
    state=FAIL
  fi
  printf '%s\t%s\t%s\t%s\t%s\n' "$chunk_index" "$tree_hash" "$diff_hash" "$chunk_count" "$state" >> "$partial"
  if [ "$state" = "FAIL" ]; then
    echo "PREFLIGHT FAILED: slice $chunk_index/$chunk_count"
    exit 1
  fi
  echo "slice $chunk_index/$chunk_count OK (${#slice[@]} module(s))"
  exit 0
fi

# Twice in one day a helper was deleted by an edit that removed a block next to it, and both
# shipped: the code that used the name still imported, because the use sat inside a function,
# and only a case that reached that line raised. This imports every module and then reports a
# name a function loads and nothing binds, which is the shape of both defects. Seconds, and it
# does not depend on which cases somebody happened to run.
step "every module imports and every name is bound" \
  python3 scripts/import_sweep.py --undefined --collect

# The gate that has failed twice: the document is generated from the code.
step "external-coverage table matches the code" \
  python3 scripts/external_coverage.py --check

# The absence checks that still read after a fixed sleep are listed in a ledger that may only
# shrink. A new one fails here rather than being counted by hand in a report, which is how "42"
# and then "44" happened: a number nobody could reproduce.
step "absence audit matches the ledger" \
  python3 scripts/absence_audit.py --check

# A fault that no longer fails the check it names is invisible to the fault matrix - the case
# fails, so the matrix counts the fault as caught - and only the slow sweep's declaration test
# notices, seventeen minutes after the push. Run 550 went red on exactly that after two checks
# were split and their faults kept the old names, so the cases this push touches are checked
# here, before it leaves.
step "fault declarations hold for the cases this push touches" \
  python3 scripts/fault_declarations.py --changed "${PREFLIGHT_BASE:-HEAD~1}"

if [ "$fast" -eq 0 ]; then
  # Exactly what CI's step 5 runs, in the same way: the whole tests directory, discovered, not a
  # list somebody maintains. A module added tomorrow is covered without editing this file.
  step "unit and case tests (the same discovery CI runs)" \
    python3 -m unittest discover -s tests
fi

if [ "$status" -ne 0 ]; then
  echo
  echo "PREFLIGHT FAILED: fix the steps above before pushing. CI runs the same gates."
  printf 'PREFLIGHT FAILED\n%s\n' "$(git rev-parse HEAD 2>/dev/null || echo unknown)" > "$verdict_file"
else
  if [ "$fast" -eq 1 ]; then
    # A fast run is not the sweep: it says so in the verdict, so push.sh (which wants exactly
    # "PREFLIGHT OK") will not accept it. That is the point of --fast: it is for the checks you
    # can run now, not a licence to push.
    echo "PREFLIGHT OK (fast: the unit and case tests were skipped)"
    printf 'PREFLIGHT OK (fast)\ntree %s\ndiff %s\nhead %s\n' \
      "$tree_hash" "$diff_hash" "$(git rev-parse HEAD 2>/dev/null || echo unknown)" > "$verdict_file"
  else
    echo "PREFLIGHT OK"
    printf 'PREFLIGHT OK\ntree %s\ndiff %s\nhead %s\n' \
      "$tree_hash" "$diff_hash" "$(git rev-parse HEAD 2>/dev/null || echo unknown)" > "$verdict_file"
  fi
fi
exit "$status"
