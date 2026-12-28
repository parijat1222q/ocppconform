#!/usr/bin/env bash
# Put the repo's hooks in place, because a hook that lives only in .git/config is lost on the next
# clone or sandbox reset - and a guard that silently disappears is the failure mode this repo has
# been fixing all day.
set -eu
cd "$(dirname "$0")/.."
git config core.hooksPath scripts/hooks
chmod +x scripts/hooks/*
echo "hooks installed: $(git config core.hooksPath)"
