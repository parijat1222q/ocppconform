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
[ "${1:-}" = "--fast" ] && fast=1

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

# The gate that has failed twice: the document is generated from the code.
step "external-coverage table matches the code" \
  python3 scripts/external_coverage.py --check

# The absence checks that still read after a fixed sleep are listed in a ledger that may only
# shrink. A new one fails here rather than being counted by hand in a report, which is how "42"
# and then "44" happened: a number nobody could reproduce.
step "absence audit matches the ledger" \
  python3 scripts/absence_audit.py --check

if [ "$fast" -eq 0 ]; then
  # Exactly what CI's step 5 runs, in the same way: the whole tests directory, discovered, not a
  # list somebody maintains. A module added tomorrow is covered without editing this file.
  step "unit and case tests (the same discovery CI runs)" \
    python3 -m unittest discover -s tests
fi

verdict_file="$gitdir/preflight.verdict"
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
    printf 'PREFLIGHT OK (fast)\n%s\n' "$(git rev-parse HEAD 2>/dev/null || echo unknown)" > "$verdict_file"
  else
    echo "PREFLIGHT OK"
    printf 'PREFLIGHT OK\n%s\n' "$(git rev-parse HEAD 2>/dev/null || echo unknown)" > "$verdict_file"
  fi
fi
exit "$status"
