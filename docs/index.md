---
title: A standby system disk for OpenMediaVault
description: >-
  A second, ready-to-boot copy of your OpenMediaVault boot and system
  disks. If either dies, the NAS starts from the copy. If a change breaks
  something, you can start the last good system instead.
image: /images/banner.png
---

> **The plugin is in omv-extras.** See [Install](#install). It runs on its
> reference NAS, a QNAP TS-877 that starts from a USB stick.

Your data disks are probably mirrored, scrubbed and backed up. The disk
OpenMediaVault itself starts from usually isn't. It is often a cheap SSD
or a USB stick, and when it dies, the NAS doesn't start, even though
every byte of your data is fine. Or an update lands overnight, and in the
morning the web interface won't load.

This plugin keeps a **second system disk, ready to start**, so neither of
those becomes a rebuild-from-scratch weekend.

![The Status page: when the last good copy was made, how the last run went, and which disk the NAS is running from](images/status.png)

## What you get

- **The boot stick or system disk dies, the NAS starts anyway.** The copy
  has its own entry in the firmware's boot order, right after the main
  one. When the main disk is gone, the firmware simply moves on to the
  copy.
- **A separate boot stick is covered too.** Lots of NAS boxes can't start
  from their SATA disks, so OMV boots from a USB stick and runs from
  another disk. The plugin copies both, onto a second stick and a second
  disk, and keeps them in step.
- **A change goes wrong, you go back.** Pick **OMV standby** in the boot
  menu and the NAS starts the last good system.
- **It is careful about what it copies.** A change only reaches the copy
  once the system has stayed the same for a while. More on that below,
  because it is the whole point.
- **Your data is never touched.** Only the disk OMV runs from is copied.
  Data disks, RAID and ZFS members are never offered as the copy's disk,
  and choosing one means typing its serial number.
- **Point and click.** A Settings page, a Status page with **Copy now**
  and **Check**, a Disks page that explains why each disk can or cannot
  hold the copy, and a dashboard widget.

## A copy that waits

The obvious way to keep a spare system disk is to copy it every night.
The trouble is what that copies.

Say you change a share setting on Monday afternoon. It looks fine. At
3 am the nightly copy dutifully puts it on the spare. On Wednesday you
notice something is broken, and now **both** disks have the bad setting.
The copy you were counting on copied your mistake.

So this plugin waits. Every hour it takes a fingerprint of everything
that makes up the system: the installed packages, the OMV settings, the
boot files, `/opt`, `/home`, `/root`, `/srv` and `/usr/local`. Logs,
caches and shell history don't count. When the fingerprint changes, the
clock starts. A change is copied only once the system has been left
alone for **two days** (you can choose 1 day to 2 weeks), and every new
change starts the clock again.

In the Monday example, Monday's change is still waiting on Wednesday, and
the spare still holds the system from before it. Choose **OMV standby**
in the boot menu, and you're back.

The same rule covers updates. Before apt installs anything, the plugin
checks: if the system has settled, it is copied first, so the spare
holds the system from just before the update. If it hasn't settled, the
update goes ahead without a copy, and the spare keeps the last settled
system, which is also from before the update.

When you *know* the system is good, **Copy now** copies straight away.
And if the system keeps changing for so long that the copy gets old, the
Status page and a mail tell you so, and suggest exactly that.

![The Settings page: the disk for the copy, when copies are made, and how long a change must settle](images/settings.png)

## Only disks that are safe to use

The plugin never lets you pick a disk that holds data. The Disks page
lists every disk with its model, serial number and size, and says why it
can or cannot hold the copy: in use by the system, part of a ZFS pool,
holding a file system OMV knows about, too small, or simply not empty. A
disk is offered only if it is **empty** or already holds an earlier copy,
and choosing a new one means typing its serial number to confirm.

A serial number is easy to fake, though: a USB gadget can report any
number it likes. So the first copy to a new standby is always yours to
start, with **Copy now**. It leaves a secret key on the standby, and the
nightly copies and the copies before updates write only to a disk that
holds it. If your standby dies and something else turns up with its
serial number, it gets nothing, and the Status page tells you.

![The Disks page: every disk, and why it can or cannot hold the copy](images/disks.png)

## When the NAS starts from the copy

It runs as normal: your shares, your containers, your settings, as they
were at the last copy. You will know it is the copy, because the login
screen says *STANDBY CLONE from* and the date, and the Status page shows
a warning.

While it runs from the copy, nothing copies itself, and updates are
never blocked. When the main disk is back, the plugin notices that the
copy was started and does **not** copy over it. Copies stay paused until
you click **Pause / resume copies**, so work you did on the copy is
never lost by accident.

### Getting a main disk back

Running from the copy is a stopgap: while it lasts, there is no spare.
So the plugin keeps reminding you, on the Status page and, with
notifications on, by mail every day.

1. Fit a new, empty disk (with the USB stick layout, a new stick too).
2. Open the **Rebuild** tab. It lists only empty disks. Pick the new
   one and type its serial number to confirm.
3. Click **Show what it does** to see the plan, then **Rebuild**. The
   running system, with everything you did on it, is copied to the new
   disk, which becomes the main disk again.
4. Restart. The NAS starts from the new disk. Copies stay paused until
   you say the new disk is good, so the copy you just ran from is kept
   until then.

The rebuild only ever writes to disks that are empty, so picking the
wrong one cannot destroy anything. Under the hood it is **os-clone**, the
small copy tool that comes with the plugin, which you can also run from
a root shell as `os-clone --reverse`.

## What you need

- A PC-style NAS that starts in **UEFI** mode, with OMV on an ext4
  system partition. Either OMV installed the default way, or the EFI
  partition and `/boot` on a USB stick, as on NAS boxes whose firmware
  cannot start from their SATA disks.
- A second disk, **empty** or holding an earlier copy, with room for
  what is on the system disk now. It does not have to be as big as the
  system disk. With the USB stick layout, a second stick as well.

Raspberry Pi and other ARM boards, and LVM, RAID, encrypted or btrfs
system disks are not supported. The Status page says so if yours is one
of them.

## Install

The plugin is in [omv-extras](https://wiki.omv-extras.org/).

1. If omv-extras isn't installed yet, install it first, as its wiki
   describes.
2. In the OMV web interface, open **System › Plugins**, search for
   *standbysystemdisk*, select **openmediavault-standbysystemdisk** and
   click **Install**.
3. Reload the OMV web interface in your browser, then open **System ›
   Standby system disk**.

## Under the hood

os-clone copies the running system with `rsync`, from a read-only view
of the system disk, so the data disks mounted inside it are never part
of the copy. Then it makes the copy stand on its own: its `fstab`, its
GRUB boot menu and its kernel settings point at the copy's own
partitions, never at the main disk's. Every copy is checked before it
counts as good, and the firmware boot entry **OMV standby** is made
once, right after the main one.

The copy also knows what it is. It carries a mark on its kernel command
line, so the plugin can always tell which disk it is running from, and
nothing automatic ever runs from the copy.

## How it is tested

A tool that writes to disks and changes the boot order has to earn
trust, so every part of it is tested three ways before a release.

**On every change, automatically.** About 230 automated tests cover
which disks may be used, the settings, the schedule, the boot order and
the mails. Then the copy tool runs for real on disk images in Docker,
for both layouts: it partitions, copies, installs GRUB, checks the copy,
and rebuilds a main disk from it. A change can't be merged until all of
it passes.

**In a virtual machine (OMV installed the default way, on one disk).**
The machine makes a copy, then starts with its main disk removed: the
firmware moves on to the copy by itself. From there it rebuilds the
main system on a new, empty disk and starts from that.

**On real hardware: my own NAS**, a QNAP TS-877 that starts from a USB
stick, with ZFS pools and over 30 Docker containers. On it, I:

- pulled the main boot stick and switched on: the NAS started from the
  copy by itself, with the pools and every container up;
- chose the copy in the boot menu, then went back to the main disk:
  copies paused by themselves, so the copy wasn't overwritten;
- wiped the main disk and boot stick, rebuilt both from the copy, and
  started from them again;
- moved the boot sticks between USB ports: nothing depends on which
  port a stick is in.

**What the testing found, and what changed because of it.** The firmware
on the QNAP rewrote the main boot entry while its stick was missing, and
then wouldn't start until I fixed the order by hand. So the plugin now
checks the boot order at every start and has a *Repair boot order*
button. A rebuilt system waited 30 seconds at every start for a swap
partition that no longer existed. That is fixed too, for the copy and
for a rebuild, and checked again in the virtual machine.

**A security review.** It runs as root, writes whole disks, and copies
everything on the system disk, passwords and keys included. So before
asking anyone to install it, I ran a security review over the whole
code and fixed everything it found. Every fix went through the automated
tests, and the ones that change how the copy works were tried on the NAS
again:

- only root can get into the folders where the copy is mounted, or hold
  the lock that guards it, and nothing on a mounted copy can run with
  extra rights;
- scheduled copies only write to a standby that holds a secret key left
  by the last *Copy now*, so a USB device pretending to have the
  standby's serial number gets nothing;
- it needs rsync 3.5.0 or newer, which fixes a race that could let a
  user get a copy of a protected file;
- what a disk reports about itself (model, serial) shows up as plain
  text on the Disks page.

The full test plan and every result are in
[testing.md](https://github.com/nader-eloshaiker/openmediavault-standbysystemdisk/blob/main/docs/testing.md).

## Why not a mirror?

A RAID1 mirror of the system disk survives a dead disk, but it copies a
bad kernel, driver or OMV update to both disks the moment it happens.
Image backups survive a bad update, but getting back means a rescue
system and a restore. A standby copy does both jobs, and it is already
sitting there, ready to start.

## Common questions

### Does it copy my data disks or Docker volumes?

No. Only the file system OMV runs from is copied. Anything mounted from
another disk, a ZFS pool or a RAID array is left out.

### Can I stop the copies for a while?

Yes: **Pause / resume copies** on the Status page. Updates still go
ahead, without a copy.

### Does copying slow the NAS down?

Hardly. After the first copy, only what changed is written, usually a
few hundred megabytes, and it runs at night by default.

### Which versions of OpenMediaVault does it work with?

OpenMediaVault 8.

### I run OpenMediaVault on a QNAP. Are there other plugins for it?

Yes: [openmediavault-qnap](https://nader-eloshaiker.github.io/openmediavault-qnap/)
for fans, lights and buttons, and
[openmediavault-spindown](https://nader-eloshaiker.github.io/openmediavault-spindown/)
for hard disks that never go to sleep.

## License

Free and open source, GPL-3.0-or-later.
[Source on GitHub](https://github.com/nader-eloshaiker/openmediavault-standbysystemdisk).
