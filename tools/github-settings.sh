#!/bin/sh
#
# This file is part of openmediavault-standbysystemdisk.
#
# openmediavault-standbysystemdisk is free software: you can redistribute it
# and/or modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation, either version 3 of the License,
# or any later version.
#
# github-settings.sh: run once, with the owner's OK, right after the
# repository is made public. GitHub only allows rulesets and auto-merge on
# a private repository with GitHub Pro, so they wait until then. Applies the
# same settings as omv-spindown-plugin: merge options, and the rulesets in
# ruleset-main.json (main: no deletion, no force-push, linear history, CI
# "build" must pass, changes only by pull request) and
# ruleset-release-tags.json (tags v* only by admins). Safe to run again:
# rulesets that already exist by name are replaced.
set -eu

REPO=${1:-nader-eloshaiker/openmediavault-standbysystemdisk}
HERE=$(dirname "$0")

[ "$(gh api "repos/$REPO" --jq .visibility)" = public ] || {
    echo "github-settings: $REPO is not public yet; rulesets need it public" >&2
    exit 1
}

gh api -X PATCH "repos/$REPO" -F allow_merge_commit=false \
    -F allow_squash_merge=true -F allow_rebase_merge=true \
    -F delete_branch_on_merge=true -F allow_auto_merge=true \
    -F has_wiki=false -F has_projects=false >/dev/null

for file in "$HERE/ruleset-main.json" "$HERE/ruleset-release-tags.json"; do
    name=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$file")
    id=$(gh api "repos/$REPO/rulesets" --jq ".[] | select(.name == \"$name\") | .id")
    if [ -n "$id" ]; then
        gh api -X PUT "repos/$REPO/rulesets/$id" --input "$file" >/dev/null
    else
        gh api -X POST "repos/$REPO/rulesets" --input "$file" >/dev/null
    fi
    echo "ruleset '$name' set"
done
