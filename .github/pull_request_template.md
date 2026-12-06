## What and why

<!-- What does this change, and what problem does it solve? -->

## Tested on

<!-- "Unit tests only", or the VM / NAS, OMV version and what you checked
(clone, boot from the standby, apt hook...). Leave out host names, IP
addresses and serial numbers. -->

## Checklist

- [ ] `make test` passes
- [ ] No rule that keeps data disks safe was loosened without a test
- [ ] Nothing automatic runs when booted from the standby
- [ ] os-clone changes are in `docs/engine-contract.md`
- [ ] New config fields: version bumped in `debian/changelog` and a confdb
      migration added
- [ ] README and the website (`docs/index.md`) updated if behaviour changed
