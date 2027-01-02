# The clone tool contract (os-clone)

The plugin does not copy anything itself. The copying is done by
**os-clone** ([usr/sbin/os-clone](../usr/sbin/os-clone), tests and notes
in [../os-clone](../os-clone/README.md)), which ships in this package.
This page lists everything the plugin expects of it.

Change this page, `usr/sbin/omv-standbysystemdisk` (the only plugin code
that runs os-clone or reads its files), os-clone and the tests together.
`tests/test_standbysystemdisk.py` checks that the settings salt writes
and the labels the helper looks for match what os-clone reads and makes.

## Where it lives

| What | Path | Written by |
|-|-|-|
| The tool | `/usr/sbin/os-clone` | this package |
| Settings | `/etc/os-clone/os-clone.conf` | the plugin (salt) |
| Folders to leave out | `/etc/os-clone/excludes` | the plugin (salt) |
| Result of the last run | `/var/lib/os-clone/status.json` | os-clone |
| Fingerprint of the system at the last good copy | `/var/lib/os-clone/fingerprint` (JSON: `digest`, `areas` {area: digest}, `copied`) | os-clone: written after a good copy; deleted before the standby is written and when `--check` fails |
| Changes since the last good copy | `/var/lib/os-clone/changes.json` (JSON: `fingerprint`, `since` (Unix time the system last changed), `first` (Unix time it first changed after the last good copy; may be missing in files from before 8.0.4), `areas` [list]); absent when the system is as copied | os-clone: every run and `--note-changes` |
| Lock while running | `/run/os-clone-lock/lock` (directory mode 0700, file mode 0600, both root's) | os-clone |
| The standby was started | `/var/lib/os-clone/standby-started` (on the standby's own `/`; first line: Unix time) | the plugin's watcher, while running from the standby |
| The standby's key | `/var/lib/os-clone/standby-key` on the standby's own `/` and, split layout, `/os-clone-standby-key` on its `/boot` (the stick): 64 random hex digits and a newline, mode 0600, root's | os-clone: a new key after each good `--trigger manual` copy |
| Digest of the standby's key | `/var/lib/os-clone/standby-key.sha256` on the main system (the SHA-256 of the 64 hex digits, as 64 hex digits); absent until the first good `--trigger manual` copy | os-clone: after each good `--trigger manual` copy; `--reverse` writes the running standby's onto the new main |
| A main system rebuilt from a started standby | `/var/lib/os-clone/rebuilt` (on the new main's `/`; first line: Unix time the standby was started, 0 if unknown) | `os-clone --reverse`; the plugin pauses copies when it finds it, then deletes it |

A different tool path can be set with
`OMV_STANDBYSYSTEMDISK_ENGINE=/path/to/tool` in
`/etc/default/openmediavault`. `tools/fake-os-clone` uses this for UI
tests on a VM.

## Command line

| Plugin runs | Meaning |
|-|-|
| `os-clone --trigger manual` | Copy now, started from the web UI |
| `os-clone --trigger timer` | Scheduled clone (`standbysystemdisk-clone.timer`); writes only to a standby that holds its key (exit 11) |
| `os-clone --trigger apt` | Clone before dpkg changes packages (apt hook); writes only to a standby that holds its key (exit 11) |
| `os-clone --check` | Check the standby without writing to it; a missing digest or key is a problem (exit 8) |
| `os-clone --trigger ... --overwrite-started` | Copy even if the standby was started since the last copy (after the admin resumed copies) |
| `os-clone --dry-run` | Show what a copy would do; writes nothing and mounts nothing (for people, not the plugin). With `--trigger timer` or `apt` it stops with exit 11 when it knows without reading a disk: no digest, or an empty standby device |
| `os-clone --booted-from-standby` | Exit 0 when running from the standby |
| `os-clone --note-changes` | Hourly, from the watcher: update `changes.json`; writes no disk, never copies. Exit 6 when a run holds the lock |
| `os-clone --boot-order --dry-run` | Once per start (from the watcher) and after each good copy, with `NVRAM="yes"`: on the main system, exit 0 when the firmware boot order starts the main system first and the standby second, else exit 8 with `Problem: ...` lines. Writes nothing |
| `os-clone --boot-order` | Repair boot order on the Status page: put the main system's entry first (create it if the firmware lost it) and the standby's second |
| `os-clone --standby-started` | Once per start, from the watcher: mount the standby read-only; exit 10 and print the Unix time (0 if unknown) when it was started since the last copy, else exit 0. Writes nothing; exit 6 when a run holds the lock |

For people only, never run by the plugin; the web UI does not offer it:

| Command | Meaning |
|-|-|
| `os-clone --reverse --to SERIAL [--to-boot SERIAL] [--dry-run]` | Running from the standby: rebuild the main system on the empty disk `--to` (and, split layout, the empty stick `--to-boot`) |

`--reverse` runs only while the system runs from the standby (exit 2
otherwise). It writes only to disks that are empty: an earlier copy, an
old system or data is refused (exit 4), as is the running standby. It
labels the new file systems `omv-root`, `omv-boot`, `OMV_EFI` and
`omv-swap`, so a rebuilt main disk is never read as a copy. The new main
gets none of the standby's own files (stamp, banner, GRUB settings, the
`os_clone=standby` marker, the started mark, the ESP badge), GRUB is set up on it, and
with `NVRAM="yes"` the boot entry `OMV main` is put first in the boot
order (an `OMV main` entry for another ESP is removed). Its status file
run has `mode` `reverse` and an empty `trigger`; `last_clone` is
unchanged. The new main gets the rebuilt mark, so the plugin pauses
copies as soon as it runs there; the standby keeps its started mark, so
a copy made without the plugin stops too (exit 10). The new main gets
the digest of the running standby's key, so it trusts the standby it was
rebuilt from; neither key file is copied to it.

Output goes to stdout and stderr as plain lines. The web UI shows them
live in the Copy now and Check dialogs, and apt shows them in its log.

## Settings file

Shell syntax, one `KEY="value"` per line. Salt writes it from
`conf.service.standbysystemdisk`; os-clone only reads it.

```sh
STANDBY_ROOT_SERIAL="WD-XXXXXXXXXXXX"  # the standby disk (for /), by serial
STANDBY_BOOT_SERIAL=""                 # split layout: the standby stick
EXCLUDES_FILE="/etc/os-clone/excludes"
NVRAM_LABEL="OMV standby"              # the firmware boot entry, made once
NVRAM="yes"                            # "no": never write firmware boot entries
HOLD_AFTER_UPDATE_DAYS="2"             # always: skip scheduled copies after a pre-update copy
SCHEDULED_COPY="settled"               # "settled" or "always" (default): see below
SETTLE_DAYS="2"                        # settled: days the system must stay the same
MAIL_ON_FAILURE="no"                   # the plugin's watcher mails instead
SCHEDULE="*-*-* 03:00:00"          # informational; the plugin's timer runs it
APT_HOOK="yes"                     # informational; the plugin's hook runs it
```

The plugin owns the timer and the apt hook. os-clone must not install its
own when the plugin manages it (for example when `/etc/os-clone/os-clone.conf`
starts with the openmediavault auto-generated header).

`SCHEDULED_COPY` decides what scheduled (`--trigger timer`) and
pre-update (`--trigger apt`) runs copy. Manual runs always copy.

- `always`: every run copies. After a pre-update copy, scheduled runs are
  skipped for `HOLD_AFTER_UPDATE_DAYS`.
- `settled`: a change is copied only once the system has stayed the same
  for `SETTLE_DAYS`, so a change that breaks something is not copied
  before anyone notices. Each run (and `--note-changes`, hourly) compares
  a fingerprint of the system with the one saved at the last good copy:
  - the same: nothing is copied (exit 7, `last_unchanged` set);
  - different: `changes.json` records when the system last changed (a
    new difference restarts it). The run copies once `since` is
    `SETTLE_DAYS` old; before that it exits 7 and writes nothing. A
    pre-update run then lets apt go ahead: the standby keeps the last
    settled system, which is from before the update too;
  - no saved fingerprint (no good copy yet, a failed or interrupted copy,
    a failed check) or an empty standby: it copies.

What counts as a change:

- contents of `/etc`, `/var/lib/dpkg/status` and `/var/spool/cron`;
- names, sizes, owners, modes and change times in `/boot`, the ESP,
  `/usr/local`, `/opt`, `/root`, `/home` and `/srv`, each on its own file
  system only (data disks mounted below are not read);
- the standby's serial numbers and the folders to leave out.

Shell and editor history files and `.cache` folders do not count, nor do
the folders to leave out.

`excludes` holds one absolute folder path per line, plus `#` comment
lines. os-clone passes each as an rsync exclude anchored at `/`. The
plugin allows only `/` followed by letters, digits and `._@+%=,:/ -`.

## Status file

Written atomically (temporary file, then rename) at the end of every run,
including refused and skipped ones:

```json
{
  "mode": "clone",
  "trigger": "timer",
  "started": 1796000000,
  "finished": 1796000420,
  "exit": 0,
  "result": "ok",
  "message": "Cloned 12.4 GiB to WD-XXXXXXXXXXXX",
  "bytes": 13314398618,
  "booted_from": "WD-YYYYYYYYYYYY",
  "standby": "WD-XXXXXXXXXXXX",
  "last_clone": 1796000420
}
```

| Field | Meaning |
|-|-|
| `mode` | `clone`, `check` or `reverse` |
| `trigger` | `manual`, `timer` or `apt`; empty for `--check` and `--reverse` |
| `started`, `finished` | Unix times |
| `exit` | the exit status below |
| `result` | `ok`, `failed` (exit 1, 2, 5 or 8), `refused` (exit 3, 4, 9, 10 or 11) or `skipped` (exit 6 or 7) |
| `message` | one line for people: what happened or what went wrong |
| `bytes` | bytes copied by this run (0 for a check) |
| `booted_from` | serial number of the disk that holds the running `/` |
| `standby` | serial number of the standby disk used (for `/`) |
| `standby_boot` | split layout: serial number of the standby stick; else empty |
| `last_apt_clone` | finish time of the last successful clone made by the apt hook; scheduled copies are skipped for `HOLD_AFTER_UPDATE_DAYS` after it (exit 7) |
| `last_unchanged` | time of the last scheduled or pre-update run that found nothing changed since `last_clone` (`SCHEDULED_COPY="settled"`); carried over between runs |
| `last_clone` | finish time of the last **successful** clone. It is carried over from the previous status file when this run did not succeed, so a failed run never makes the standby look newer. |

The plugin treats the copy as out of date when `last_clone` is missing,
or when both `last_clone` and a newer `last_unchanged` are older than the
limit set on the Settings page. With `settled`, it shows the waiting
changes from `changes.json`. It mails a failure when
`result` is `failed` and `finished` is newer than the last failure it
mailed. When the last run exited 11, or when the digest is missing, it
shows that automatic copies wait for Copy now; it mails once when a
scheduled or pre-update run exited 11 with the digest present.

## Exit statuses

| Exit | Meaning | apt hook |
|-|-|-|
| 0 | done | apt goes ahead |
| 1 | failed; the standby may not start until a clone succeeds | apt stops |
| 2 | usage or settings error | apt stops |
| 3 | refused: running from the standby disk | (the plugin never calls the tool then) |
| 4 | refused: the target is mounted, too small or holds something other than an earlier clone (for `--reverse`: is not empty); nothing written | apt stops |
| 5 | the standby disk is not connected | apt stops |
| 6 | busy: another run holds the lock | apt stops |
| 7 | skipped: already cloned in this apt run; within `HOLD_AFTER_UPDATE_DAYS` of a pre-update copy (`always`); or (`settled`) nothing has changed since the last good copy, or the changes have not settled | apt goes ahead |
| 8 | `--check` found problems | — |
| 9 | this system's layout is not supported, it is not an x86-64 PC started in UEFI mode, or (copies and `--reverse`) rsync is older than 3.5.0 (checked before any disk is written) | apt stops for a layout problem; on a non-x86-64 or BIOS machine the apt hook lets apt go ahead |
| 10 | refused: the standby was started since the last copy (it holds `/var/lib/os-clone/standby-started`); nothing written. The plugin pauses copies until the admin resumes them | apt goes ahead |
| 11 | refused, `--trigger timer` or `apt` only: the standby is not confirmed. There is no digest of its key yet (no good `--trigger manual` copy since os-clone 0.2.0), a standby device is empty, or a device with the standby's serial number does not hold the key. Nothing written | apt goes ahead, with a warning that no copy was made |

## The lock

os-clone holds an exclusive `flock` on `/run/os-clone-lock/lock` for the
whole run. The plugin shows "Copying now" and disables Copy now and Check while
the lock is held. It tests the lock with a non-blocking shared `flock`,
which never waits.

Only root may enter `/run/os-clone-lock`. `flock` works on a read-only
descriptor, so a lock file other users could open would let any of them
hold the lock and stop every run (and, with copies before updates, apt).

## What os-clone guarantees (from the handoff)

The plugin relies on these and does not check them again:

- `rsync -aAXHx --delete` of `/` to the standby's root (ext4, label
  `omv-standby`), a copy of the ESP, and the standby's own `fstab` and
  GRUB set up to boot by its own UUIDs.
- `grub-install --no-nvram` on routine runs; one NVRAM entry
  **OMV standby**, created once and ordered after the main disk. An
  **OMV standby** entry for another ESP (an earlier standby disk) is
  removed first, but never the entry the system started from or one
  for the main ESP; those stay, with a warning.
- After each copy, `fstrim` of the standby's file systems before they
  are unmounted, so a flash standby with TRIM learns which blocks are
  free. Devices without TRIM are skipped; it never fails a copy.
- A stamp on the standby (when it was cloned), the login banner
  `STANDBY CLONE from <date>`, **OMV standby** in its boot menu, and the
  kernel parameter `os_clone=standby` on it (normal and recovery
  entries), which the plugin reads to tell that it runs from the standby.
- `/.VolumeBadge.png` on the standby's ESP, copied from
  `/usr/share/os-clone/standby-badge.png` when that file exists. Boot
  managers such as rEFInd draw it on the standby's menu entry. The main
  ESP never gets it; another badge there (a boot manager's RAID 1 tag,
  say) is left alone, and the copy's is replaced by the standby badge.
- Split layout (ESP and `/boot` on a stick): the same, with the standby
  stick getting the ESP and `/boot` (labels `STANDBY_EFI`,
  `omv-standby-boot`) and the standby disk getting `/` and swap.
- Disks are found by serial number. No automatic run while booted
  from the standby. Refuses a target that is mounted, too small, or holds
  anything other than a previous clone. One run per apt transaction.
- A serial number is not proof: a USB device can report any. A scheduled
  or pre-update run writes only to a standby that holds the key of the
  last good `--trigger manual` copy; it never partitions an empty device.
  It reads the key with the standby mounted read-only (`ro,noexec`) at
  `/run/os-clone/target`, before anything is written, and follows no
  symlink on the standby to reach it. Only `--trigger manual` writes to an
  unconfirmed device: there the admin's click is the proof.
- The standby is mounted only under `/run/os-clone`, which only root may
  enter (mode 0700; a symlink or another owner there stops the run), and
  every disk is mounted `nosuid,nodev`. A read-write mount of a partition
  that is still held open (for example after an earlier lazy unmount)
  stops with exit 1 and asks for a restart; nothing is written to it.

The plugin adds its own checks before offering a disk or starting a run
(see [design.md](design.md)). It never relies on them instead of
os-clone's.

## Dependencies

os-clone needs `rsync` 3.5.0 or later (older versions follow a source folder that a user swaps for a symlink during the copy, CVE-2026-53797 and CVE-2026-53801; os-clone refuses them with exit 9), `efibootmgr`, `dosfstools`, `fdisk` (sfdisk),
`e2fsprogs` and `util-linux`, which are `Depends:` of this package, and
the system's own GRUB for EFI (`grub-install`, `update-grub`), which every
supported system already has.
