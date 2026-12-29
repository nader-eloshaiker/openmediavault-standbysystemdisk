# AGENTS.md

openmediavault-standbysystemdisk: an OpenMediaVault 8 plugin that keeps a
bootable standby copy of the system disk on a second disk, refreshed
once changes have settled (also before apt runs). The copying is done by **os-clone**, a
tool (the "engine", `usr/sbin/os-clone`, shipped in this package); the
plugin configures, schedules, shows and reports it. A Python helper (`usr/sbin/omv-standbysystemdisk`) is the only
code that runs os-clone or reads its files; OMV (PHP RPC, salt, YAML
workbench) configures it.

## Rules that always apply

1. **AI attribution is welcome** (owner, 2026-12-17), in the form upstream
   openmediavault's AI policy asks for: an `Assisted-by: Claude Code (<model id>)`
   trailer before any `Signed-off-by:` in each commit Claude helped with, and the
   AI box ticked in pull request templates that have one. No session links or
   "Generated with" lines.
2. **No personal data in the repo**: no IP addresses, host names or serial
   numbers. Use `NAS_HOST` and "the reference NAS".
3. **Never let a data disk become the standby.** Disks are offered by
   rule (empty, or an earlier copy), with model, serial and size shown, and
   a new standby needs its serial typed. Never loosen a rule in
   `classify()` without a test showing why it is safe.
4. **Nothing automatic runs from the standby.** Booted from the standby:
   no scheduled clone, no clone before apt, no Copy now. apt must never be
   blocked there.
5. **The engine contract is one file.** os-clone's paths, command line,
   settings, labels, status fields and exit statuses live in
   `docs/engine-contract.md`, `usr/sbin/os-clone` and
   `usr/sbin/omv-standbysystemdisk`; change them together, with tests.
6. **Versions are PEP 440** (`8.0.N`; major = OMV major; no `~`). New
   config fields need a confdb migration named after the next version
   (the version in `.release-please-manifest.json` plus one in the last
   place); release-please makes the version bump. Defaults live only in
   the datamodel.
7. **Plain words in the UI**: settings are clicks, not commands. The one
   free-text field (folders to leave out) sits under Advanced and is
   validated.
8. Cloning, booting the standby and wiping disks are disk actions: tests
   on a real NAS or VM need the owner's consent. Agents never type
   passwords.
9. Run `make test` before every build.
10. Nothing is published (repository, release, omv-extras) without the
    owner's OK.
11. **Releases come from release-please**
    ([MAINTAINING.md](MAINTAINING.md)). Title every pull request as a
    conventional commit (`feat:`, `fix(scope):`, `docs:`, `test:`,
    `ci:`, `chore:` ...): it is squash-merged under that title, and the
    CI job `pr-title` refuses any other. Only `feat:` and `fix:` (and
    `perf:`, `revert:`) make a release, and their titles become the
    release notes, so write them for the NAS owner; give a change that
    leaves the installed package as it was another type. Never bump the
    version, write `CHANGELOG.md` or a `debian/changelog` entry, edit
    `.release-please-manifest.json` or `version.txt`, or push a tag by
    hand: release-please's pull request `chore: release <version>`
    carries all of them, and merging it releases, with the owner's OK.
    CI releases only a tag on a commit of `main`. After the release, the
    omv-extras fork gets its pull request from
    `tools/upstream-release.sh v<version>`, also only with the owner's
    OK.

## Layout

| Path | What |
|-|-|
| `usr/sbin/omv-standbysystemdisk` | the helper (`status`, `disks`, `run`, `rebuild`, `boot-order`, `may-run-scheduled`, `apt-hook`, `watch`, `booted-from-standby`, `pause`, `resume`) |
| `tests/test_standbysystemdisk.py` | unit tests with fake lsblk trees and a fake engine |
| `usr/sbin/os-clone` | the engine: makes, checks and marks the copy; single layout (one disk) and split layout (stick + disk) |
| `os-clone/` | the engine's notes and tests; `make -C os-clone integration` copies on loop devices in Docker, both layouts |
| `srv/salt/omv/deploy/standbysystemdisk/` | settings files, timer schedule, apt hook |
| `usr/share/openmediavault/` | datamodel, RPC (`StandbySystemDisk`), engine module, workbench (System › Standby system disk: Status, Settings, Disks, Rebuild), dashboard widget |
| `debian/` | packaging; units `standbysystemdisk-clone.{service,timer}` and `standbysystemdisk-watch.{service,timer}` |
| `docs/` | developer documents: `design.md` (decisions), `engine-contract.md` (os-clone), `testing.md` (VM plan) |
| `docs/` (the rest) | the website (GitHub Pages from `main /docs`, https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk/); `_config.yml` keeps the developer documents and `seo-notes.md` off it; never sent to the fork |
| `tools/upstream-release.sh` | builds the release branch for the omv-extras fork (MAINTAINING.md) |
| `tools/github-settings.sh`, `tools/ruleset-*.json` | branch protection and merge settings, applied when the repository goes public |
| `tools/nas-deploy.sh`, `tools/fake-os-clone` | test installs on a NAS or VM |

Repository: `nader-eloshaiker/openmediavault-standbysystemdisk`, private
for now; the website is in `docs/`. How changes, releases and the omv-extras fork
work is in [MAINTAINING.md](MAINTAINING.md): branch, pull request, CI
`build` must pass, squash or rebase merge; `main` takes no direct pushes.

## Commands

```sh
make test                      # unit tests, no hardware needed
make docker-check              # tests + syntax checks + build + lintian, as CI
make docker-deb                # build the .deb in Docker (any OS)
make deploy NAS=root@NAS_HOST  # install on a test NAS over SSH
```

`make deploy` installs with apt, so with *Copy before every update* on,
the target clones first.
