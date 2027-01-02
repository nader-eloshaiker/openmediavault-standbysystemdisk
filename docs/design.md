# Design

Why the plugin is built the way it is, and the decisions the handoff
asked to settle up front.

## Why a standby copy, not a mirror

openmediavault has no way to keep a second disk bootable and current.
openmediavault-backup writes image files that need a rescue boot and a
manual restore; its Clonezilla option clones only offline and by hand.

A mirror (mdadm RAID1) was considered and dropped: it copies a bad
kernel, NVIDIA or OMV update to both disks at once. A standby copy taken
nightly and before every apt run covers both failures:

- **Dead system disk**: the firmware falls through to the standby, whose
  NVRAM entry comes after the main disk.
- **Bad update**: choose **OMV standby** in the boot menu; it holds the
  system as it was before the update.

A copy made by the clock trusts that the system is good at that moment,
and the likely trouble is a change that breaks something during the
day: it would reach the standby that night, and few people pause copies
before a change they think is safe. So by default (*Copy changes: Only when
the system is unchanged*) a change is copied only after the system has
stayed the same for a few days (*The system must be unchanged for*,
default 2). Any
new change restarts the count, so a bad change cannot ride along with an
earlier good one. The same rule holds before an update: if the system
has not settled, the update goes ahead without a copy, and the standby
keeps the last settled system, which is from before the update too.
This replaces the hold after an update, which only covered updates.

os-clone fingerprints what makes up the system (packages, `/etc` with
the OMV settings, boot files, `/opt`, `/home`, `/root`, `/srv`,
`/usr/local`); logs, caches and history do not count. The watcher notes
changes hourly, so they settle from when they were made and the Status
page shows what is waiting. The fingerprint is deleted before the
standby is written and when a check fails, so a half-written or damaged
standby is always copied again.

There is no "copy anyway after N days": that would copy whatever the
system is on that day, the case this guards against. OMV installs Debian
security updates by itself (unattended-upgrades), so such a copy could
also take updates that no one has looked at. If the system keeps
changing, the admin is told and asked to click **Copy now**: the admin,
not a timer, says the system works. Since 8.0.4 the Status page, the
dashboard and one mail (with notifications on) say so as soon as the
oldest change not copied has waited a day longer than the settle time
while the newest has not settled (`changes.json` keeps the time of the
first change for this). Before, only the out-of-date warning said it,
days later. *Every time* keeps the old behaviour, for a system disk that
also holds app data that should reach the standby every night.

## Pieces

```
web UI (YAML pages)      ── RPC StandbySystemDisk (PHP) ──┐
dashboard widget         ──┘                              │ runs
standbysystemdisk-clone.timer ── .service ────────────────┤
apt DPkg::Pre-Invoke hook ────────────────────────────────┤
standbysystemdisk-watch.timer ── .service ────────────────┤
                                                          ▼
                       omv-standbysystemdisk (Python helper)
                         │ reads lsblk, config.json, status.json
                         │ runs
                         ▼
                       os-clone (the engine, usr/sbin/os-clone; engine-contract.md)
```

- **conf.service.standbysystemdisk** in `config.xml` holds the settings,
  so OMV's own config backup carries them.
- **Salt** (`srv/salt/omv/deploy/standbysystemdisk`) writes
  `/etc/openmediavault-standbysystemdisk/config.json` (for the helper),
  `/etc/os-clone/os-clone.conf` and `excludes` (for the engine), the
  timer's schedule as a drop-in, and the apt hook. It enables or stops
  both timers.
- **omv-standbysystemdisk** is the only code that runs the engine or
  reads its files. It classifies disks, works out the state, wraps the
  apt hook and sends the mails. PHP adds the words and the checks on what
  the admin chose. Having one adapter means the engine's real command
  line or file formats change one file.
- The **units** ship in the package with `--no-enable --no-start`; salt
  turns them on only once a standby disk is chosen and the plugin is
  enabled.

## Supported systems

The helper's `layout()` decides, the Status page says why when it is not
supported, and Settings refuses to enable the plugin.

| Layout | Supported | Why |
|-|-|-|
| UEFI, x86-64, `/` on an ext4 partition, ESP (vfat) on the same disk, `/boot` on `/` | **Yes** ("single") | The default OMV install on a PC. The standby is one disk. |
| UEFI, x86-64, `/` on an ext4 partition; ESP (vfat) and `/boot` (ext4) together on another device, usually a USB stick | **Yes** ("split") | For firmware that cannot start from SATA, such as the QNAP TS-877. The standby is a stick and a disk. |
| Legacy BIOS boot | No | Needs a different GRUB set-up and has no NVRAM fallback order. |
| ARM boards (Raspberry Pi and others) | No | Start through U-Boot or firmware files, not GRUB EFI. |
| LVM, mdadm RAID or LUKS under `/` | No | rsync of `/` works, but the standby's initramfs and fstab would need the same stack rebuilt. |
| btrfs, XFS, ZFS root | No | os-clone formats the standby ext4 and rewrites fstab for it. |
| Separate `/boot` on the system disk | No | One more partition to copy and rewrite; rare on OMV. |
| ESP on another disk, `/boot` on `/` | No | The standby must be startable without the main disk. |
| Standby disk of a different size | Yes | It needs room for the files on `/` plus the ESP; the Disks tab shows the minimum. |
| USB standby disk | Yes, with a warning | Many firmwares do not fall through to USB by themselves. |
| USB system disk | Yes, if the layout above holds | |

## Never pick a data disk

A mistake in the UI must never let a data disk become the standby.

- **Disks are offered by rule, not chosen freely.** Only an *empty* disk
  (no partitions, no file system) or one holding an earlier standby copy
  (exactly the partitions and labels os-clone makes, see
  os-clone/README.md) is listed on Settings. Everything else is refused,
  with the reason on the Disks tab:
  - the running system disk;
  - a disk without a serial number (it cannot be recognised reliably);
  - anything mounted;
  - members of mdadm, LVM, ZFS, LUKS, bcache;
  - a disk holding a file system OMV mounts (Storage › File Systems). If
    that list cannot be read, **no** disk is offered;
  - a disk with any other data: the admin wipes it in Storage › Disks
    first, a deliberate step outside this plugin;
  - a disk too small for the files on `/`.
- **Model, serial number and size** are shown wherever a disk is chosen.
- **Typed confirmation**: choosing a different standby disk, or standby
  stick, needs its serial number typed. The RPC checks this, not just the
  page.
- **The RPC checks again** on save: the serial must belong to a disk the
  helper offers at that moment.
- os-clone repeats its own checks before writing (engine contract).

## A serial number is not proof

The standby is found by serial number, and any USB device can report any
serial number. If the standby fails or is taken out, a device that
reports its serial (empty, or with the standby's labels) would pass every
check above, and the next scheduled or pre-update copy would write the
whole system to it: `/etc/shadow`, SSH host keys, the OMV settings.
(Security scan of 2026-12-07, finding F3.)

So the admin's click is the proof, and the standby carries a key:

- Every good **Copy now** leaves a new random key on the standby (and
  its stick). The main system keeps only the key's SHA-256.
- Scheduled and pre-update copies write only to a standby that holds that
  key. They never prepare an empty device. Anything else stops with
  os-clone exit 11, before a disk is written.
- **Strict, on purpose.** The first copy to a new standby, and the first
  copy after the update that brought the key, must be Copy now. A
  one-time "trust what is there" step was turned down: it would reopen the
  gap for exactly the case of a standby that is missing at the update.
  A recorded partition-table id was turned down too: any local user can
  read it from udev, so a device can copy it.
- **apt goes ahead** on exit 11, with a warning that no copy was made.
  Nothing was written and the device may not be the standby at all, so
  stopping apt would only let a stranger's device block updates.
- The Status page says why no copy is made and what to do; the watcher
  mails once. The text warns that Copy now writes the whole system to
  the device, so the admin checks model, serial number and size first,
  and does not click it for a standby they did not change.
- A dry run reads no disk, so it cannot check the key; it stops only on
  what it knows without one (no digest, an empty device).
- `--reverse` gives the rebuilt main system the digest of the standby it
  runs from, so copies go on to it once resumed.

## Users cannot steer the copy

The copy reads `/` as root while other users may be logged in. Before
rsync 3.5.0, a user could swap a folder in their home for a symlink to
`/etc` while the copy ran; rsync then read `/etc/shadow` (or SSH host
keys) and wrote it to the standby as the user's own, readable file
(CVE-2026-53797, CVE-2026-53801; reproduced with rsync 3.4.1 in Docker).
rsync 3.5.0 refuses the swap: the copy then fails and nothing leaks.
(Security scan of 2026-12-07, an item a reviewer raised beside F3.)

- The package needs `rsync (>= 3.5.0)`, and os-clone refuses an older
  rsync itself (exit 9, before any disk is written), for anyone who runs
  it without the package.
- os-clone never passes the rsync options that turn the guard off
  (`-L`, `-k`, `--copy-unsafe-links`, `--insecure-links`).
- A user who wins the race makes that copy fail (rsync exit 23). With
  copies before updates on, that stops one apt run. This is accepted:
  it needs a shell account and a race won each time.

## Running from the standby

The standby is a full copy, including this plugin, its settings and its
timers. So when the NAS starts from it:

- The standby's boot menu passes `os_clone=standby` to the kernel, and
  the helper finds it in `/proc/cmdline`. As a second sign, the disk
  holding `/` (or the stick holding `/boot`) has a standby serial number.
- **Scheduled clones are skipped**: the clone service has an
  `ExecCondition` that refuses, and `run --trigger=timer` refuses again.
- **The apt hook lets apt go ahead without a clone**, so repairs are
  never blocked while running from the copy.
- **Copy now is disabled**, and the RPC refuses it.
- The **Status page** shows a warning at the top, and the dashboard shows
  *Running from: STANDBY disk* in red.
- The watcher **mails once per boot**, and leaves the mark
  `/var/lib/os-clone/standby-started` on the standby (2 minutes after it
  starts).
- Back on the main disk, the first copy finds that mark and stops
  without writing (os-clone exit 10). The plugin then **pauses** all
  automatic copies, shows why and mails once. Only **Pause / resume copies**
  lets the next copy replace the standby. This keeps a standby that
  holds work, and never copies a main disk that is still being repaired.
- **Pause / resume copies** (one button) does the same by hand, at any time.

Rebuilding the main disk runs from the standby: the **Rebuild** tab, or
`os-clone --reverse --to SERIAL` (and `--to-boot SERIAL` for the stick
layout) in a root shell. It was command-line only at first, to keep a
disk-partitioning step away from casual clicks; but a NAS left running
from its standby has no fallback, and a hard step gets put off. So it is
a page with guards instead:

- It is usable only while running from the standby.
- It lists only empty disks (`rebuild_eligible`: classify() says
  `empty`, including the old main disk once wiped). The helper's
  `rebuild` command and os-clone check that again.
- *Show what it does* runs `--dry-run` first. *Rebuild* is enabled only
  when the typed serial numbers match the chosen devices, and asks for a
  critical confirmation (a tick box) naming them.
- While running from the standby, the watcher mails once a day.

It writes only to empty disks, never over the old main disk or an earlier
copy, so a wrong choice cannot destroy anything. The rebuilt main has
its own labels (`omv-root`, …) and none of the standby's marks, and gets
the boot entry `OMV main`, first in the boot order. The standby keeps its
started mark, so copies pause until the admin, back on the main disk,
resumes them. OMV keeps its own (hidden) record of the file system on
`/`; on the rebuilt main it still names the old main's UUID, so
Storage › File Systems showed a *Missing* row. Since 8.0.3 the watcher,
once per start on the main system, points that record at the running
`/` (`fix_root_mntent`). `--reverse` also leaves the mark
`/var/lib/os-clone/rebuilt` on the new main, so the plugin pauses copies
as soon as it runs there; without it, Status said *Out of date* until
the first copy found the started mark.

Tested on 2026-12-06 in a UEFI VM (one-disk layout) and on 2026-12-07 on
the reference NAS (USB stick layout): the main disk and stick wiped, the
NAS started from the standby, `--reverse` rebuilt both, the NAS started
from *OMV main*, the first copy paused, and after a resume the standby
was refreshed.

## Firmware boot entries

os-clone writes the firmware's boot variables only to add **OMV standby**
once, after the entry the system started from, and (`--reverse`) **OMV
main** once, first. When the standby disk is replaced, the old disk's
**OMV standby** entry is removed and a new one made; until 8.0.3 it
stayed, and the new standby got no entry. Routine copies run `grub-install --no-nvram`. Making
this automatic is what gives the fallback on a NAS with no screen; a
manual step would need a monitor, a keyboard and firmware that can add an
entry by file path. Settings › Advanced turns it off (`NVRAM="no"`) for
admins who keep the boot order themselves, and the Status page shows the
boot order so the change is visible without a screen.

## Upgrades across OMV majors

- The plugin's major follows OMV's (8.0.N for OMV 8), like the other
  plugins. An OMV 9 release is a new line, tested again.
- `omv-release-upgrade` runs apt, so the hook copies the OMV 8 system to
  the standby first. If the upgrade goes wrong, the standby starts OMV 8.
- After a major upgrade, the OMV 9 system reaches the standby only once
  it has settled. The README advises **Pause / resume copies** to keep
  the OMV 8 copy longer.

## Open questions

1. **Translations.** The `.pot` and `.po` files are not generated yet.
