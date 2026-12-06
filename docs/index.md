---
title: A standby system disk for OpenMediaVault
description: >-
  Keep a startable copy of the OpenMediaVault system disk on a second disk,
  kept up to date once changes have settled. If the system disk dies,
  the NAS starts from the copy; if an update breaks something, choose the
  copy in the boot menu.
image: /images/banner.png
---

# A standby system disk for OpenMediaVault

[Source on GitHub](https://github.com/nader-eloshaiker/openmediavault-standbysystemdisk){: .btn }

> **Not released yet.** The plugin works on its reference NAS: copies,
> a start from the copy, and the way back. Rebuilding a replaced system
> disk from the copy is one command, tested in a VM. It is not in
> omv-extras yet.

[OpenMediaVault](https://www.openmediavault.org/) (OMV) runs from one
small system disk, often a cheap SSD or a USB stick. When that disk
dies, the NAS does not start, even though every data disk is fine. When
an update breaks a driver or the web interface, there is no easy way
back.

This plugin keeps a **second, startable copy of the system disk**:

- ✅ **The system disk dies**: the NAS starts from the copy by itself.
- ✅ **An update breaks something**: choose **OMV standby** in the boot
  menu and the system starts as it was before the update.
- ✅ **Copies itself, but not too soon**: a change reaches the copy only
  after the system has stayed the same for a few days (2 by default),
  at night or before an update. So a change that breaks something is not
  copied before you notice. **Clone now** copies at once.
- ✅ **Never touches your data**: only the disk OMV runs from is copied.
  Data disks, RAID and ZFS pool members are never offered as the
  standby, and a new standby needs its serial number typed to confirm.
- ✅ **Point and click**: a Settings page, a Status page with **Clone
  now** and **Check**, a Disks page that says why each disk can or cannot
  hold the copy, and a dashboard widget.

## Why not a mirror?

A RAID1 mirror of the system disk survives a dead disk, but it copies a
bad kernel, driver or OMV update to both disks at once. A copy made
before each update can still start the system from before the update.
Image backups need a rescue system and a restore; this copy is ready to
start.

## What you need

- A PC-style NAS that starts in **UEFI** mode, with OMV on an ext4
  system partition. Either OMV installed the default way, or the EFI
  partition and `/boot` on a USB stick (for a NAS whose firmware cannot
  start from its SATA disks, such as some QNAP models).
- A second disk, **empty** or holding an earlier copy, with room for
  everything on the system disk. It may be smaller than the system disk.
  With the USB stick layout, also a second stick.

Raspberry Pi and other ARM boards, and LVM, RAID, encrypted or btrfs
system disks are not supported. The Status page says so.

## How it works

The copy is made by **os-clone**, a command-line tool that is installed
with the plugin (`/usr/sbin/os-clone`). You do not run it yourself: the
plugin runs it at the scheduled time, before updates, and when you click
**Clone now**. The one time you type it is to rebuild a main system
disk, below. It copies
the running system with `rsync` to the standby, then points the copy at
its own disk: its `fstab`, its GRUB boot menu and its kernel settings
name the standby's own partitions. It checks the result, and adds one
firmware boot entry, **OMV standby**, right after the main one. So the
firmware moves on to the copy when the main system disk is gone. (With
the USB stick layout, if the main disk dies but its stick still works,
the stick starts and cannot find the system: choose **OMV standby** in
the boot menu.)

The copy says what it is: its login screen shows *STANDBY CLONE from*
and the date of the copy, and the plugin's Status page warns when the
NAS runs from it.
Nothing copies itself while it runs from the standby.

## Common questions

### Why wait before copying a change?

A copy made every night trusts that the system works at that moment. If
a setting or an update breaks something during the day, a nightly copy
puts the broken system on the standby too. Waiting until the system has
stayed the same for a few days gives you time to notice. Each new change
starts the count again. The Status page shows what is waiting, and if
the system keeps changing, it warns you and suggests **Clone now**.

### What happens after the NAS has started from the copy?

It runs as normal, from the copy. To get a main system disk again:

1. Fit a new, empty disk (and, with the USB stick layout, a new stick).
2. While the NAS still runs from the copy, log in to it as root (over
   SSH, or at its own screen and keyboard).
3. Run `os-clone --reverse --to SERIAL`, with the new disk's serial
   number from Storage › Disks. With the USB stick layout, add
   `--to-boot SERIAL` for the new stick. Add `--dry-run` first to see
   what it would do.
4. Restart. The NAS starts from the new disk.

os-clone copies the running system, with the work you did on it, to the
new disk, and puts the new disk first in the boot order. It only writes
to disks that are empty, so a wrong serial number cannot destroy
anything.

Back on the main disk, the plugin sees that the copy was started and
does **not** copy over it: copies pause until you click **Pause / resume
copies**. Work you did while running from the copy is never lost by
accident, and a main disk you are still repairing is never copied over
it.

### Can I stop the copies for a while?

Yes: **Pause / resume copies** on the Status page. Updates still go
ahead, without a copy.

### Does it copy my data disks or Docker volumes?

No. Only the file system OMV runs from is copied. Anything mounted from
another disk, a ZFS pool or a RAID array is left out.

### How big must the standby disk be?

Big enough for what is on the system disk now, plus some room. It does
not have to be as big as the system disk.

### Which versions of OpenMediaVault does it work with?

OpenMediaVault 8.

### I run OpenMediaVault on a QNAP. Are there other plugins for it?

Yes: [openmediavault-qnap](https://nader-eloshaiker.github.io/openmediavault-qnap/)
for fans, lights and buttons, and
[openmediavault-spindown](https://nader-eloshaiker.github.io/openmediavault-spindown/)
for hard disks that never go to sleep.

## License

Free and open source, GPL-3.0-or-later.
