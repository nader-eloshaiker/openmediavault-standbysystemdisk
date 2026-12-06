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

The second case holds for *Keep the copy from before an update* (default
2 days): scheduled copies are skipped that long after a copy made by the
apt hook. Then the next scheduled copy replaces it.

Scheduled copies run only when the system has changed (*Copy: Only when
the system has changed*, the default). A copy that changes nothing still
mounts the standby, rewrites its stamp and reinstalls GRUB, and every
write is a chance to replace a good standby with a system that broke
during the day. So os-clone compares a fingerprint of what makes up the
system (packages, `/etc` with the OMV settings, boot files, `/opt`,
`/home`, `/root`, `/srv`, `/usr/local`) with the one saved at the last
good copy, and skips when they match. Logs, caches and history do not
count. The fingerprint is deleted before the standby is written and when
a check fails, so a half-written or damaged standby is always copied
again. A skipped run confirms the standby is current, so the out-of-date
warning counts from it. *Every time* is for a system disk that also
holds app data (for example Docker volumes) that should reach the
standby every night; those files do not count as a change.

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
- **Clone now is disabled**, and the RPC refuses it.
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

Rebuilding the main disk is a command-line step, run from the standby:
`os-clone --reverse --to SERIAL` (and `--to-boot SERIAL` for the stick
layout). It is not on the web UI: it partitions disks while the system
runs from its fallback, and the serials typed are the confirmation. It
writes only to empty disks, never over the old main disk or an earlier
copy, so a mistyped serial cannot destroy anything. The rebuilt main has
its own labels (`omv-root`, …) and none of the standby's marks, and gets
the boot entry `OMV main`, first in the boot order. The standby keeps its
started mark, so copies pause until the admin, back on the main disk,
resumes them.

## Upgrades across OMV majors

- The plugin's major follows OMV's (8.0.N for OMV 8), like the other
  plugins. An OMV 9 release is a new line, tested again.
- `omv-release-upgrade` runs apt, so the hook copies the OMV 8 system to
  the standby first. If the upgrade goes wrong, the standby starts OMV 8.
- After a major upgrade, the next scheduled copy replaces that OMV 8
  copy. The README advises turning the schedule off for a few days around
  a major upgrade.

## Open questions

1. **Rebuilding the main disk** (`os-clone --reverse`) passes on loop
   devices in both layouts, and in a UEFI VM (OVMF) with the one-disk
   layout on 2026-12-06: the main disk removed, the firmware started the
   standby, `--reverse` rebuilt the main system on an empty disk, the VM
   started from it through *OMV main*, copies paused, and after a resume
   the standby was refreshed. Not yet tested: the stick layout on real
   hardware.
2. **Translations.** The `.pot` and `.po` files are not generated yet.
