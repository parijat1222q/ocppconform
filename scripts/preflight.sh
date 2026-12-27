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

if [ "$fast" -eq 0 ]; then
  # Exactly what CI's step 5 runs, in the same way: the whole tests directory, discovered, not a
  # list somebody maintains. A module added tomorrow is covered without editing this file.
  step "unit and case tests (the same discovery CI runs)" \
    python3 -m unittest discover -s tests
fi

if [ "$status" -ne 0 ]; then
  echo
  echo "preflight failed: fix the steps above before pushing. CI runs the same gates."
fi
exit "$status"
