# Maintaining

How changes and releases move between this repository and the omv-extras
fork. This file stays in this repository; it is never sent to the fork.

## The two repositories

| Repository | Role |
|-|-|
| `nader-eloshaiker/openmediavault-standbysystemdisk` (`origin`) | The source. All development happens here: README, issues, GitHub releases, and the website in `docs/` (GitHub Pages from `main /docs`, https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk/ once public), which is never sent to the fork. |
| `OpenMediaVault-Plugin-Developers/openmediavault-standbysystemdisk` (`upstream`) | The omv-extras fork, maintained by Aaron Murray (`ryecoaaron`), once he creates it. omv-extras builds its package from here. We have read access only. |

This repository is private until the owner makes it public.
Before asking for the fork, `os-clone --reverse` (rebuilding a replaced
main disk from the standby) must exist; see docs/design.md.

The fork receives one pull request per release, not one per change, so
reviewing it stays light for its maintainer.

`gh` picks the `upstream` remote by default in this checkout. Name the
repository on every `gh` command: `--repo nader-eloshaiker/openmediavault-standbysystemdisk`
for this one, `--repo OpenMediaVault-Plugin-Developers/openmediavault-standbysystemdisk`
for the fork.

## Going public

GitHub allows rulesets (branch protection) and auto-merge on a private
repository only with GitHub Pro. Until the owner makes this repository
public, `main` is not protected: still work through pull requests. Right
after making it public (owner's OK), run:

```sh
tools/github-settings.sh
```

It applies the merge settings and the two rulesets in `tools/` (the same
as openmediavault-spindown's). Then turn on GitHub Pages (Settings ›
Pages: branch `main`, folder `/docs`) and add the site to Search Console
(`docs/` carries the verification file; see `docs/seo-notes.md`).

## Day to day

1. Branch from `main`, commit, push the branch and open a pull request
   here.
2. CI must pass (`build`). `main` is protected: no direct pushes, no
   force-pushes, linear history.
3. Squash-merge, or rebase-merge to keep someone else's commits under
   their name.

## Releasing

Releases come from `main` through release-please (owner, 2026-12-29).

1. **Title every pull request as a conventional commit.** It is
   squash-merged under its title, and release-please reads that title;
   the CI job `pr-title` refuses any other.
   - `feat:` and `fix:` make a release, and their titles are its notes:
     the `debian/changelog` entry, which also goes to the fork. Use them
     only for changes to files the plugin installs, and write them
     for the NAS owner.
   - `docs:`, `test:`, `build:`, `ci:`, `refactor:`, `style:` and `chore:`
     make no release.
2. **release-please keeps the release pull request.** After each push to
   `main`, `release-please.yml` opens or updates `chore: release 8.0.N`.
   Every release raises the last number by one. It holds the version
   (`.release-please-manifest.json`, `version.txt`), the notes
   (`CHANGELOG.md`) and the `debian/changelog` entry, which the workflow
   writes on the pull request's branch with `tools/release-changelog.py`,
   dated never earlier than the entry before it. Edit the entry's words
   on that branch just before merging if they need it: release-please
   rewrites the branch whenever `main` moves.
3. **Merge the release pull request.** release-please tags the merge
   commit `v8.0.N` and creates a **draft** release. The tag's CI run
   checks the tag against `debian/changelog`, builds the package, adds it
   to the draft and publishes it. If that run does not start, run
   `gh workflow run ci.yml --ref v8.0.N`.

release-please runs with the secret `RELEASE_PLEASE_TOKEN`, a
fine-grained personal access token of the owner with **Contents** and
**Pull requests** set to read and write on this repository. The workflow
token cannot do it: a pull request it opens runs no checks, so `build`
never passes, and only an admin may create a `v*` tag (ruleset "release
tags"). Without the secret the workflow does nothing, and a tag pushed by
an admin still releases as before; then set
`.release-please-manifest.json` to that version in the next pull request.

A release is made only from a commit on main: the release job stops on a tag
anywhere else, so even this token, which acts as an admin, cannot get its
own code released. The token has no expiry date: that check, not an expiry,
limits what a stolen token can do.

## Sending a release to the fork

```sh
tools/upstream-release.sh v8.0.N
```

The script builds a local branch `omv-extras/v8.0.N`. It starts from the
fork's `main` and makes the paths in `TO_FORK` (at the top of the script)
match the tag: `debian/`, `srv/`, `usr/`, `README.md`,
`LICENSE`, `.gitignore` and `.gitattributes`. Nothing else goes to the
fork. The plugins in the omv-extras organisation carry only the package
and a README; the website, agent docs, tools, tests, CI, the os-clone
notes and tests (`os-clone/`) and the contributing files stay here.
Add `images` to `TO_FORK` once the README shows screenshots (without
serial numbers). A new top-level file or folder stays here
too, until it is added to `TO_FORK`.

The result is one commit, `openmediavault-standbysystemdisk 8.0.N`, with the
changelog entry as its message. The script never pushes. It stops, and
keeps nothing, when:

- the fork has commits that this repository does not have yet, so that a
  release never undoes work done on the fork;
- a path in `TO_FORK` is missing from the tag (a typo, or a folder that
  was renamed);
- anything outside `TO_FORK` would be added or changed on the fork.

Files outside `TO_FORK` that our own commits once put on the fork come
off it with the next release. Files the fork's maintainer added there
stay. `tests/test_upstream_release.py` covers all of this against
throwaway repositories, and runs in CI.

Then:

1. Review what the fork will receive: `git diff upstream/main omv-extras/v8.0.N`.
2. Push the branch here and open the pull request against the fork's
   `main`. The script prints both commands.
3. Once it is merged, delete the branch.

`README.md` goes to the fork as it is. Keep it correct in both places:
links to other files in this repository as
full URLs rather than relative paths.

## Changes made on the fork

The fork's maintainer sometimes commits there directly (packaging fixes,
translations). Bring those commits here before the next release:

```sh
git fetch upstream
git cherry main upstream/main     # + lines are missing here, apart from
                                  # our own release commits
git switch -c sync/upstream main
git cherry-pick <commit>...       # each missing commit, oldest first
git push -u origin sync/upstream
gh pr create --repo nader-eloshaiker/openmediavault-standbysystemdisk --base main --head sync/upstream
```

Rebase-merge that pull request, so the commits keep their author.
