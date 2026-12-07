# os-clone

The engine that makes the standby copy. It ships in the package as
`/usr/sbin/os-clone`; the plugin writes its settings
(`/etc/os-clone/os-clone.conf`), runs it from its timer, its apt hook and
the Clone now and Check buttons, and reads its status file. What the
plugin relies on is in [../docs/engine-contract.md](../docs/engine-contract.md).
This folder holds its tests.

## Layouts

UEFI on x86-64, `/` on ext4 on a plain partition, and either:

| Layout | Main system | Standby (made by os-clone) |
|-|-|-|
| single | one disk: ESP (vfat), `/` with `/boot`, swap | one disk, GPT: p1 ESP `STANDBY_EFI`, p2 swap `standby-swap`, p3 `/` `omv-standby` |
| split | a stick: ESP + `/boot` (ext4); a disk: `/`, swap | a stick, MBR: p1 ESP `STANDBY_EFI`, p2 `/boot` `omv-standby-boot`; a disk, GPT: p1 swap, p2 `/` |

Partition sizes follow the main system's (ESP, `/boot`, swap); `/` takes
the rest. The split layout is for firmware that cannot start from SATA
(the reference NAS). Anything else (`/boot` on its own partition of the
system disk, LVM, RAID, encryption) is refused with exit 9.

## What a copy does

1. Finds the main devices from the mounts of `/`, `/boot` and
   `/boot/efi`, and the standby by serial number.
2. Refuses (exit 4, nothing written) unless each standby device is
   **empty** (no partition table, no file system) or holds **an earlier
   copy** (exactly the partitions and labels above). It also refuses
   anything mounted, held, or part of ZFS, RAID, LVM or LUKS, and a
   device the system runs from. What a device holds is read from the
   device itself (`blkid -p`), never only from udev's cache.
3. Scheduled and pre-update runs (`--trigger timer`, `apt`) go on only
   if the standby holds the key that the last copy started by hand
   (`--trigger manual`, Clone now) left on it. Else they exit 11 and
   write nothing: see "The standby's key" below.
4. On first use (by hand only), partitions and formats the empty devices.
5. Holds dpkg's lock (timer and manual runs), so it never copies a
   half-upgraded system. apt holds it already when it runs the hook.
6. `rsync -aAXHx --delete` of `/`, `/boot` (split) and the ESP, with
   rsync 3.5.0 or later only (exit 9 otherwise, nothing written): older
   versions let a user who swaps one of their folders for a symlink
   during the copy get root-only files into the copy. `/` is
   copied from a read-only bind view of it, so what is on the disk under
   other mounts (a write cache's overlays, tmpfs on `/var/log`) reaches
   the copy and no folder is left empty. Other file systems (data disks,
   ZFS datasets, Docker mounts) are never copied.
7. Points the copy at the standby: its `fstab`, `resume` and GRUB
   settings name the standby's own UUIDs. Lines for main-disk devices
   with no standby counterpart are commented out.
8. Marks the copy: the login banner `STANDBY CLONE from <date>`, the boot
   menu says **OMV standby**, and the kernel gets `os_clone=standby`, so
   `/proc/cmdline` proves which system started. A copy started by hand
   also leaves a new key on it.
9. `grub-install --no-nvram --force-extra-removable` and `update-grub` in
   a chroot of the copy, then checks the copy's `fstab`, `grub.cfg` and
   EFI files. Any mismatch fails the run (exit 1).
10. Creates the firmware boot entry **OMV standby** once, right after
    the entry the system started from. Later runs never change boot
    entries.

Running from the standby (marker in `/proc/cmdline`, or `/` or `/boot`
on a standby device), nothing copies itself (exit 3) and apt goes ahead.

With `SCHEDULED_COPY="always"`, scheduled copies are skipped for
`HOLD_AFTER_UPDATE_DAYS` after a copy made before an update (Settings:
*Keep the copy from before an update*), so the system from before the
update survives a while. Clone now always runs.

With `SCHEDULED_COPY="settled"`, scheduled and pre-update runs copy a
change only once the system has stayed the same for `SETTLE_DAYS`
(packages, `/etc`, boot files, `/usr/local`, `/opt`, `/root`, `/home`
and `/srv`; not logs or caches). Otherwise they exit 7 and write
nothing; `HOLD_AFTER_UPDATE_DAYS` then does not apply. `--note-changes`
records when the system last changed. See docs/engine-contract.md for
exactly what counts.

## The standby's key

The standby is found by its serial number, but any USB device can report
any serial number. So that a device put in place of a missing standby
never gets a copy of the whole system (passwords, SSH keys, settings)
without the admin:

- A good copy started by hand writes 64 random hex digits to
  `/var/lib/os-clone/standby-key` on the standby's `/` (split layout:
  also `/os-clone-standby-key` on its `/boot`), mode 0600. The main
  system keeps only its SHA-256, in
  `/var/lib/os-clone/standby-key.sha256`. No copy carries either file
  from one system to another.
- Before a scheduled or pre-update run writes anything, it mounts the
  standby read-only and compares. No digest, an empty standby device, or
  a key that does not match: exit 11, nothing written. apt goes ahead.
- So the first copy to a new standby, and the first copy after an update
  from os-clone 0.1, must be started by hand. `--check` reports a
  missing or wrong key as a problem.
- `--reverse` gives the new main system the digest of the running
  standby's key, so copies go on to the same standby once resumed.

The copy keeps the main system's initramfs. If it names the main swap
for resume, a start from the standby with the main disk gone may wait a
few seconds for it, then carries on.

## Commands

```
os-clone --dry-run              what a copy would do; writes nothing
os-clone --trigger manual       copy now
os-clone --check                check the standby read-only (exit 8 on problems)
os-clone --booted-from-standby  exit 0 when running from the standby

# Running from the standby, after the main disk was replaced:
os-clone --reverse --to SERIAL [--to-boot SERIAL] --dry-run   what it would do
os-clone --reverse --to SERIAL [--to-boot SERIAL]             rebuild the main system
```

`--reverse` copies the running standby to an **empty** disk (with the
stick layout, an empty disk and an empty stick), named by serial. It
never writes over a disk holding anything, including the old main disk:
wipe that first if you mean to reuse it. The new main system gets its
own labels, no standby marks, GRUB, and the boot entry `OMV main` first
in the boot order. Restart to run from it; then resume copies (the
standby was started, so copies pause) and the next copy refreshes the
standby.

## Tests

```sh
make -C os-clone test          # unit tests, fake lsblk trees
make -C os-clone integration   # a full copy on loop devices, both layouts (Docker, privileged, amd64)
```

The integration test builds a main system on loop devices, runs os-clone
inside it, and checks the copy's fstab, resume, grub.cfg, the GRUB
prefix, EFI files, banner, the refusals (data disk, running disk, missing
disk, busy, running from the standby, no key or a wrong key on the
standby) and the hold after an update.
It then runs from the standby and rebuilds the main system with
`--reverse` on empty loop disks: the refusals, a dry run, the new main's
fstab, grub.cfg and files, and that copies from it pause until resumed.
`OS_CLONE_TEST_SERIALS` gives loop devices a serial for this; it cannot
change a real disk. It does not start the copy: that needs a VM or the
reference NAS (docs/testing.md).
