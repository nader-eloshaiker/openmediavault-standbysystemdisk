# openmediavault-standbysystemdisk

**[🌐 Project website](https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk/)** ·
[🐞 Report a problem](https://github.com/nader-eloshaiker/openmediavault-standbysystemdisk/issues)

An [OpenMediaVault](https://www.openmediavault.org/) 8 plugin that keeps
a **startable copy of the system disk** on a second disk, refreshed every
night and before every update.

- **The system disk dies**: the NAS starts from the copy by itself.
  (With the USB stick layout, if the disk dies but its stick still
  works, choose **OMV standby** in the boot menu.)
- **An update breaks something**: choose **OMV standby** in the boot
  menu to start the system as it was before the update.

Your data disks are never copied or touched. Only the disk OMV itself
runs from is copied.

> **Status: not released yet.** The copying is done by **os-clone**,
> which is included. It passes a full copy test on disk images in both
> layouts, and on the reference NAS (USB stick layout) the copy, a start
> from it and the way back all work. Not tested yet: the one-disk layout
> on real hardware. Rebuilding a replaced main disk from the copy is not
> automated yet. See [docs/testing.md](docs/testing.md).

## Why not a mirror?

A RAID1 mirror of the system disk protects against a dead disk, but it
copies a bad kernel, driver or OMV update to both disks at once. A copy
made before each update can still start the system from before the
update. Image backups (openmediavault-backup) need a rescue boot and a
manual restore; this copy is ready to start.

## What you need

- A PC-style NAS that starts in **UEFI** mode (not legacy BIOS), with
  the system on an ext4 partition and either:
  - OMV installed the default way: the EFI system partition on the same
    disk as the system; or
  - the EFI system partition and `/boot` on a separate USB stick, for a
    NAS whose firmware cannot start from its SATA disks.

  Raspberry Pi and other ARM boards, LVM, RAID or encrypted system disks,
  and btrfs system disks are not supported. The Status page says so if
  yours is one of them.
- A second disk, **empty** or holding an earlier copy, with room for
  everything on the system disk. It may be smaller than the system disk.
  With the USB stick layout, also a second stick for the standby's boot
  files. A disk with any other data is never offered: wipe it in
  Storage › Disks first if you are sure it is not needed.

## Using it

**System › Standby system disk**

- **Settings**: tick *Keep a standby copy*, choose the disk (model,
  serial number and size are shown), type its serial number to confirm,
  pick when copies are made, Save and Apply. With the USB stick layout,
  choose and confirm the standby stick the same way.
- **Copy**: *Only when the system has changed* (the default) skips the
  scheduled copy when no package, setting, boot file or file in `/opt`,
  `/home`, `/root`, `/srv` or `/usr/local` has changed since the last
  good copy; logs and caches do not count. Choose *Every time* if the
  system disk also holds app data (Docker volumes, for example) that
  should reach the standby every night.
- **Status**: how old the copy is, how the last run went, which disk the
  NAS is running from. **Clone now** makes a copy straight away; **Check**
  checks the copy without changing it.
- **Disks**: every disk, and why it can or cannot hold the copy.

The dashboard widget *Standby system disk* shows the copy's age and
which disk the NAS is running from.

To get a mail when a copy fails, when the copy is out of date, or when
the NAS starts from the standby, turn on notifications (System ›
Notification) and tick *Standby system disk* under Events.

## Copy before every update

With this on, each apt run (Update Management, `apt`, `omv-upgrade`)
copies the system first. If that copy fails, **the update does not go
ahead**, so the standby always holds a system that worked. To update
anyway, turn the option off, or run apt with `STANDBYSYSTEMDISK_SKIP=1`:

```sh
STANDBYSYSTEMDISK_SKIP=1 apt-get upgrade
```

When the NAS is running from the standby, updates always go ahead
without a copy.

*Keep the copy from before an update for* (default 2 days) skips the
automatic copies for that long after a copy made before an update. If an
update causes a problem that only shows later, the standby still holds
the system from before it. **Clone now** always copies.

## When the NAS starts from the standby

The standby is a full copy, including this plugin. The login screen says
`STANDBY CLONE from <date>`, the Status page shows a warning, and nothing
copies itself automatically, so the copy is never overwritten.

The standby also marks itself as started. When the NAS later runs from
the main disk again, the first copy finds that mark and leaves the
standby alone: copies **pause** (Status page, and a mail with
notifications on) until you click **Pause / resume copies**. So a main
disk you are still repairing is never copied over a standby you worked
on. Then:

1. Fit a new main system disk (and, with the USB stick layout, a new
   stick). To reuse the old disk, wipe it first in Storage › Disks:
   nothing is ever written over a disk that holds something.
2. While still running from the standby, rebuild the main system on it,
   as root. Use the serial numbers shown in Storage › Disks; try it with
   `--dry-run` first:

   ```sh
   os-clone --reverse --to NEW_DISK_SERIAL --dry-run
   os-clone --reverse --to NEW_DISK_SERIAL
   # USB stick layout: name the new stick too
   os-clone --reverse --to NEW_DISK_SERIAL --to-boot NEW_STICK_SERIAL
   ```

   This copies the standby, with the work you did on it, to the new disk
   and makes it start as the main system, with the boot entry **OMV
   main** first.
3. Restart. The NAS runs from the new main disk, and copies are paused.
   When you are happy with it, click **Pause / resume copies** on the
   Status page; the next copy refreshes the standby.

## Pausing copies

**Pause / resume copies** on the Status page stops the scheduled copy and
the copy before updates; click it again to turn them back on. Use it
while you work on the system and want the standby to keep what it has.
"Standby copy" on the Status page says whether copies are paused.
Updates go ahead without a copy while paused.

## Major OMV upgrades

The upgrade runs through apt, so the standby gets the system from just
before it. It is kept for the days set in *Keep the copy from before an
update*, then replaced by the next scheduled copy. To keep it longer
while you check the upgraded system, click **Pause / resume copies**,
and click it again when you are happy.

## Building

```sh
make test         # unit tests
make docker-deb   # build dist/openmediavault-standbysystemdisk_<version>_all.deb
```

See [AGENTS.md](AGENTS.md) for the layout and
[docs/design.md](docs/design.md) for how it works.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
