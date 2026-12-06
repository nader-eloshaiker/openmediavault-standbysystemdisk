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
# same settings as openmediavault-spindown: merge options, security
# features (Dependabot alerts and security updates, secret scanning with
# push protection, private vulnerability reporting), and the rulesets in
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
    -F allow_update_branch=true \
    -f squash_merge_commit_title=PR_TITLE \
    -f squash_merge_commit_message=PR_BODY \
    -F has_wiki=false -F has_projects=false -F has_discussions=false \
    >/dev/null

gh api -X PUT "repos/$REPO/vulnerability-alerts" >/dev/null
gh api -X PUT "repos/$REPO/automated-security-fixes" >/dev/null
gh api -X PUT "repos/$REPO/private-vulnerability-reporting" >/dev/null
gh api -X PATCH "repos/$REPO" --input - >/dev/null <<'EOF'
{"security_and_analysis": {
  "secret_scanning": {"status": "enabled"},
  "secret_scanning_push_protection": {"status": "enabled"}}}
EOF
echo "merge options and security features set"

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
