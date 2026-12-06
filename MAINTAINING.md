# Maintaining

How changes and releases move between this repository and the omv-extras
fork. This file stays in this repository; it is never sent to the fork.

## The two repositories

| Repository | Role |
|-|-|
| `nader-eloshaiker/openmediavault-standbysystemdisk` (`origin`) | The source. All development happens here: README, issues, GitHub releases. |
| `nader-eloshaiker/openmediavault-standbysystemdisk-site` | The website, https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk-site/ (once public). Never sent to the fork. |
| `OpenMediaVault-Plugin-Developers/openmediavault-standbysystemdisk` (`upstream`) | The omv-extras fork, maintained by Aaron Murray (`ryecoaaron`), once he creates it. omv-extras builds its package from here. We have read access only. |

Both repositories here are private until the owner makes them public.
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
as omv-spindown-plugin's). Then make the website repository public and
turn on its GitHub Pages (Settings › Pages: branch `main`, folder `/`),
and add it to Search Console (the site carries the verification file).

## Day to day

1. Branch from `main`, commit, push the branch and open a pull request
   here.
2. CI must pass (`build`). `main` is protected: no direct pushes, no
   force-pushes, linear history.
3. Squash-merge, or rebase-merge to keep someone else's commits under
   their name.

## Releasing

1. In a pull request: add the `debian/changelog` entry (PEP 440,
   `8.0.N`) and merge it.
2. Tag `main` with `v8.0.N` and push the tag. CI checks the tag against
   `debian/changelog`, builds the package and publishes the GitHub
   release.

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
