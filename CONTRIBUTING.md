# Contributing

Thanks for helping. Issues and pull requests are welcome, especially
reports from systems the standby copy did or did not start on.

## Before you start

- Read [AGENTS.md](AGENTS.md) for the rules that always apply (they are
  for people too), and [docs/design.md](docs/design.md) for why things are
  the way they are.
- For anything larger than a fix, open an issue first so we can agree on
  the approach.

## Making a change

```sh
make test           # unit tests, no hardware needed
make docker-check   # what CI runs: tests, syntax checks, build, lintian
```

- A data disk must never be offered as the standby. Changes to the disk
  rules come with tests.
- Changes to how os-clone is called or read go into
  [docs/engine-contract.md](docs/engine-contract.md) in the same pull
  request.
- New config fields need a confdb migration, named after the next
  version; release-please makes the version bump. Versions are PEP 440: `8.0.N`.
- Title the pull request as a [conventional commit](https://www.conventionalcommits.org)
  (`feat: ...`, `fix: ...`, `docs: ...`, `chore: ...`, with an optional
  scope). It is squash-merged under that title, and release-please makes
  the version and the release notes from it, so write `feat` and `fix`
  titles for the NAS owner. CI checks the title.
- Commit messages: an imperative subject, and a body explaining why.
- Every change reaches `main` through a pull request, and CI must pass
  first.
- Don't include host names, IP addresses or serial numbers in code, docs,
  logs or screenshots.

Changes that touch cloning or booting are tested on a UEFI VM first
([docs/testing.md](docs/testing.md)). Say what you tested in the pull
request.

## Code of conduct

Everyone taking part is expected to follow the
[code of conduct](CODE_OF_CONDUCT.md).
