# openmediavault-standbysystemdisk

**[🌐 Project website](https://nader-eloshaiker.github.io/openmediavault-standbysystemdisk/)** ·
[🐞 Report a problem](https://github.com/nader-eloshaiker/openmediavault-standbysystemdisk/issues)

An [OpenMediaVault](https://www.openmediavault.org/) 8 plugin that keeps
a **startable copy of the system disk** on a second disk, kept up to
date once changes have settled (by default, when the system has stayed
the same for 2 days).

- **The system disk dies**: the NAS starts from the copy by itself.
  (With the USB stick layout, if the disk dies but its stick still
  works, choose **OMV standby** in the boot menu.)
- **An update breaks something**: choose **OMV standby** in the boot
  menu to start the system as it was before the update.

Your data disks are never copied or touched. Only the disk OMV itself
runs from is copied.

> **Status: in omv-extras since version 8.0.2** (see *Install* below).
> The copying is done by **os-clone**, a
> command-line tool installed with the plugin (`/usr/sbin/os-clone`); the
> plugin runs it for you. It passes a full copy test on disk images in
> both layouts, and on the reference NAS (USB stick layout) the copy, a
> start from it and the way back all work. Rebuilding a replaced main
> disk from the copy (`os-clone --reverse`) passes on disk images, in
> a UEFI VM (one-disk layout) and on the reference NAS (USB stick
> layout). See [docs/testing.md](docs/testing.md).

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

## Install

The plugin is in [omv-extras](https://wiki.omv-extras.org/).

1. If omv-extras isn't installed yet, install it first, as its wiki
   describes.
2. In the OMV web interface, open **System › Plugins**, search for
   *standbysystemdisk*, select **openmediavault-standbysystemdisk** and
   click **Install**.
3. Reload the OMV web interface in your browser, then open **System ›
   Standby system disk**.

Updates come through **System › Update Management** like any other
package. Without omv-extras, you can install the `.deb` from the
[latest release](https://github.com/nader-eloshaiker/openmediavault-standbysystemdisk/releases/latest)
instead: download it to the NAS and, as root, run
`apt install ./openmediavault-standbysystemdisk_<version>_all.deb`.

## Using it

**System › Standby system disk**

- **Settings**: tick *Keep a copy of the main disk on a standby disk*,
  select the disk (model, serial number and size are shown), type its
  serial number, select when copies are made, Save and Apply. With the
  USB stick layout, select the standby stick the same way. Then click
  **Copy now** on the Status page: the first copy to a new standby is always
  made by hand (see *The first copy is made by hand*).
- **Copy changes**: *Only when the system is unchanged* (the default)
  copies a change only after the system has stayed the same for *The
  system must be unchanged for* (default 2 days), so a change that breaks something is
  not copied before you notice. See below. *Every time* copies at every
  scheduled time and before every update.
- **Status**: how old the copy is, how the last run went, which disk the
  NAS is running from. **Copy now** makes a copy straight away; **Check**
  checks the copy without changing it.
- **Disks**: every disk, and why it can or cannot hold the copy.

The dashboard widget *Standby system disk* shows the copy's age and
which disk the NAS is running from.

To get a mail when a copy fails, when the copy is out of date, or when
the NAS starts from the standby, turn on notifications (System ›
Notification) and tick *Standby system disk* under Events.

## Changes are copied once they have settled

A change to the system (a package, a setting in OMV, a file in `/etc`,
`/boot`, `/opt`, `/home`, `/root`, `/srv` or `/usr/local`) reaches the
standby only after the system has stayed the same for the settle time.
Each new change starts the count again. Logs and caches do not count.

- A change that breaks something is not copied before you notice: the
  standby still holds the system from before it.
- The Status page shows what changed and when it will be copied.
- **Copy now** copies at once, when you know the system works.
- If the system keeps changing, the standby gets older. A day after the
  change should have been copied, the Status page, the dashboard and one
  mail (with notifications on) say so. They ask you to click **Copy now**
  once you know the system works. After the time set in *Warn when the
  last good copy is older than*, the out-of-date mail follows each day.

## Copy before every update

With this on, each apt run (Update Management, `apt`, `omv-upgrade`)
brings the standby up to date first. With changes copied once settled,
an unsettled system is not copied: the update goes ahead, and the
standby keeps the last settled system, which is from before the update
too. Otherwise the system is copied first. If that copy fails, **the
update does not go ahead**, so the standby always holds a system that
worked. To update anyway, turn the option off, or run apt with `STANDBYSYSTEMDISK_SKIP=1`:

```sh
STANDBYSYSTEMDISK_SKIP=1 apt-get upgrade
```

When the NAS is running from the standby, updates always go ahead
without a copy. When the standby is not recognised (see below), nothing
is written to it, and the update goes ahead with a warning that no copy
was made.

After an update the packages have changed, so the update itself must
settle before it is copied: if it causes a problem that only shows
later, the standby still holds the system from before it. (With *Every
time*, *Keep the copy from before an update for* does this instead.)
**Copy now** always copies.

## The first copy is made by hand

The standby is recognised by its serial number, but a USB device can
report any serial number. So that a device put in place of a missing
standby never gets a copy of the whole system (with its passwords and
keys) without you, automatic copies (scheduled, and before updates)
write only to a standby that **Copy now** has copied to. Each Copy now
leaves a new secret key on the standby, and automatic copies check it
before they write anything.

- After you choose a new standby, click **Copy now** once. Until then
  no automatic copy is made, and the Status page says so.
- After the update that brought this check, click **Copy now** once
  too, for the same reason.
- If an automatic copy finds a device with the standby's serial number
  but without the key, it writes nothing, updates go ahead without a
  copy, and the Status page (and, with notifications on, a mail) says
  so. If you did not change the standby, **do not** click Copy now: it
  writes the whole system to that device. Find out what is connected
  first.

## The firmware boot order

The first copy adds the entry **OMV standby** to the firmware's boot
order, right after the entry the NAS started from. The firmware tries
the entries in order, so when the main system's boot disk is missing it
starts the standby by itself. On the reference NAS, the firmware setup
shows them as *Boot Option #1: OMV main* and *#2: OMV standby*.

- **Where it is written:** in the motherboard's firmware settings
  (UEFI variables, with `efibootmgr`), not on any disk. Debian's own GRUB
  updates write to the same place.
- **How often:** once. Routine copies never touch the firmware settings;
  a copy only adds the entry when it is missing. Rebuilding the main
  disk adds **OMV main** once, first in the order.
- **Seeing it:** the Status page shows the firmware boot order.
- **Repairing it:** at each start of the NAS, and after each copy, the
  plugin checks that the main system comes first and the standby
  second. Some firmware moves or rewrites
  the main system's entry while its disk is missing, for example while
  the NAS runs from the standby. Then it may start the standby again,
  or not start at all. The Status page warns, and **Repair boot order**
  puts the entries back in order.
- **Turning it off:** Settings › Advanced › *Add a boot entry for the
  standby*. Then nothing is written to the firmware, and you set the
  boot order yourself in the firmware setup. An entry that was already
  added stays; remove it there, or with `efibootmgr -b XXXX -B` (the
  number from `efibootmgr`).

With the USB stick layout, the firmware only checks that it can load the
boot loader from the stick. If the stick dies, the NAS starts the
standby by itself. If only the system disk dies and its stick still
works, the start stops with Linux unable to find `/`: choose **OMV
standby** in the firmware's boot menu.

Tested on the reference NAS: with the main boot stick pulled, the
firmware started **OMV standby** by itself. With the stick back, the
firmware had put a legacy USB entry first and did not start at all
until **OMV main** was put first again in the firmware setup (Boot tab).
If that happens: in the firmware setup, set *Boot Option #1* to
**OMV main** and *#2* to **OMV standby**, or choose **OMV main** under
*Save & Exit › Boot Override*. Once the NAS runs, **Repair boot order**
fixes the rest.

## When the NAS starts from the standby

The standby is a full copy, including this plugin. The login screen says
`STANDBY CLONE from <date>`, the Status page shows a warning, and nothing
copies itself automatically, so the copy is never overwritten.

The standby also marks itself as started. When the NAS later runs from
the main disk again, the first copy finds that mark and leaves the
standby alone: copies **pause** (Status page, and a mail with
notifications on) until you click **Pause / resume copies**. So a main
disk you are still repairing is never copied over a standby you worked
on.

While the NAS runs from the standby, there is no standby: if this disk
fails too, the NAS does not start. The Status page says so, and with
notifications on, a mail comes every day until the main system is back.

### Rebuilding the main system

If the main disk failed, rebuild it while the NAS runs from the standby:

1. Fit a new, empty disk (and, with the USB stick layout, a new, empty
   stick). To reuse the old one, wipe it first in Storage › Disks:
   nothing is ever written over a disk that holds something.
2. Open **System › Standby system disk › Rebuild**. It lists only empty
   disks. Choose the new disk (and stick), and type their serial numbers
   to confirm.
3. Click **Show what it does** to see the plan; nothing is written.
   Then click **Rebuild** and confirm. The running system, with the work
   you did on it, is copied to the new disk, which becomes the main
   system with the boot entry **OMV main** first. The NAS keeps working
   meanwhile.
4. Restart. The NAS runs from the new main disk, and copies are paused,
   so the standby keeps what it has. When you are happy with the new
   main disk, click **Pause / resume copies** on the Status page; the
   next copy refreshes the standby.

The same can be done from a root shell with **os-clone**, the copy tool
the plugin uses:

```sh
os-clone --reverse --to NEW_DISK_SERIAL --dry-run
os-clone --reverse --to NEW_DISK_SERIAL
# USB stick layout: name the new stick too
os-clone --reverse --to NEW_DISK_SERIAL --to-boot NEW_STICK_SERIAL
```

If the main disk is fine (you chose the standby in the boot menu),
simply restart from it, and click **Pause / resume copies** when it is
ready to be copied again.

## Pausing copies

**Pause / resume copies** on the Status page stops the scheduled copy and
the copy before updates; click it again to turn them back on. Use it
while you work on the system and want the standby to keep what it has.
"Standby copy" on the Status page says whether copies are paused.
Updates go ahead without a copy while paused.

## Major OMV upgrades

The upgrade runs through apt, so the standby holds the system from
before it. The upgraded system reaches the standby only after it has
stayed the same for the settle time. To keep the old system longer
while you check the upgraded one, click **Pause / resume copies**, and
click it again when you are happy.

## Building

```sh
make test         # unit tests
make docker-deb   # build dist/openmediavault-standbysystemdisk_<version>_all.deb
```

See [AGENTS.md](AGENTS.md) for the layout and
[docs/design.md](docs/design.md) for how it works.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
