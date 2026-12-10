# Testing

## Without hardware

```sh
make test          # helper unit tests: layouts, disk rules, states, apt hook, mails
make docker-check  # the same plus YAML, PHP and shell syntax, build and lintian (as CI)
make -C os-clone integration   # a full copy on loop devices, both layouts (Docker)
```

The integration test runs the real os-clone against disk images in a
privileged container: partitioning, the copy, fstab and GRUB on the copy,
the refusals and the hold after an update. It cannot start the copy.

The tests run the helper against fake `lsblk` trees and a fake engine
that records its arguments. Nothing touches a disk.

## UI without os-clone

`tools/fake-os-clone` acts like os-clone (lock, output, status file,
exit statuses) but **copies nothing**. On a test VM:

```sh
install -m 755 tools/fake-os-clone /usr/local/sbin/fake-os-clone
echo OMV_STANDBYSYSTEMDISK_ENGINE=/usr/local/sbin/fake-os-clone >> /etc/default/openmediavault
```

`FAKE_EXIT=1` (set in the environment of the run, e.g. in a
`systemctl edit standbysystemdisk-clone.service` drop-in) makes it fail,
which covers the failure mail and the red dashboard tile.

## VM test plan (with os-clone)

A UEFI VM (OVMF) with two virtual disks of different sizes, OMV 8
installed on the first. Agents need the owner's consent before each step
that writes a disk or reboots the VM.

1. **Settings.** The Disks tab lists both disks, the system disk
   refused. Add a third disk with an ext4 file system: it is refused as
   holding data. Choose the second disk: the serial confirmation appears;
   a wrong serial is refused; the right one saves. Apply.
2. **Copy now.** Before it, Status says *Waiting for Copy now* and
   `systemctl start standbysystemdisk-clone.service` writes nothing
   (exit 11). The dialog shows os-clone's output; Status turns *Up to
   date*; the dashboard tile is green. `--check` passes; the standby holds
   `/var/lib/os-clone/standby-key` (mode 0600), the main system only
   `standby-key.sha256`.
   **Not the standby.** Mount the standby, change one digit of its key,
   unmount: the scheduled run writes nothing (exit 11), Status says *NOT
   COPIED: the standby was not recognised*, one mail comes, and `apt-get
   install --reinstall nano` goes ahead with *NO COPY was made*. Copy now
   puts it right.
3. **Boot the standby** from the firmware boot menu (*OMV standby*):
   - the login banner says `STANDBY CLONE from <date>`;
   - the Status page warns at the top; Copy now is disabled;
   - `/proc/cmdline` has `os_clone=standby`, and `efibootmgr` shows
     `BootCurrent` = the *OMV standby* entry;
   - `systemctl start standbysystemdisk-clone.service` is skipped by its
     `ExecCondition`;
   - `apt-get install --reinstall nano` goes ahead without a clone;
   - one mail arrives (with notifications on);
   - after 2 minutes, `/var/lib/os-clone/standby-started` exists.

   Start from the main disk again. The next copy (Copy now is disabled,
   so `systemctl start standbysystemdisk-clone.service`) leaves the
   standby alone: Status says *Paused* with the reason, one mail arrives,
   `apt-get install --reinstall nano` goes ahead without a copy. **Pause / resume copies**, then **Copy now** replaces the standby.
4. **Dead main disk.** Detach the first disk; the VM starts from the
   standby by itself.
5. **Rebuild.** (Passed in a VM on 2026-12-06, one-disk layout: a
   Debian 13 cloud image, whose fstab names partitions by `PARTUUID=`.)
   Still running from the standby after step 4, add a new
   empty disk to the VM. `os-clone --reverse --to <its serial>` refuses
   the old first disk (wipe it first) and copies to the new one;
   `efibootmgr` shows *OMV main* first. Restart: the VM runs from the new
   disk, without the `STANDBY CLONE` banner or `os_clone=standby`; Status
   says *Paused* (the standby was started); **Pause / resume copies**,
   then **Copy now** refreshes the standby.

   **Passed on the reference NAS on 2026-12-07, USB stick layout.** Clone
   now; `efibootmgr -n` the *OMV standby* entry and restart; check
   `os_clone=standby`, the banner, ZFS, the containers and the web UI.
   Save images of the main disk (`e2image -ra` of its / partition) and
   of the stick to a data pool, then wipe both (`wipefs -a`, partitions
   first). Find the disks by serial: device names changed between starts
   (the stick went from `sdk` to `sdj`, another USB disk took `sdk`).
   `--dry-run`, then `os-clone --reverse --to <disk serial> --to-boot
   <stick serial>`: 16.5 GiB in a few minutes, boot entry *OMV main*
   first. Restart: the NAS runs from the new disk and stick. Status first
   said *Out of date*, not *Paused* (fixed since: `--reverse` now leaves
   a rebuilt mark, and Status says *Paused* at once); Copy now stopped
   with exit 10 and paused copies; **Pause / resume
   copies**, then **Copy now** copies 0.1 GiB, and Check passes. The
   old firmware entry for the stick no longer matches it (the new stick
   has a new disk ID); remove it by hand with `efibootmgr -b XXXX -B`.
   **From the web UI** (not yet run on hardware): on the standby, the
   Rebuild tab lists only empty disks (a wiped old main disk too, never
   the running standby or a data disk). *Show what it does* prints the
   `--dry-run` plan; *Rebuild* stays greyed out until the typed serial
   numbers match, then asks for a ticked confirmation; the task dialog
   shows os-clone's output and ends with *Restart the NAS*. With
   notifications on, a second mail arrives a day after the standby
   started (*STILL running from its standby*).
6. **apt hook.** With *Copy before every update* on, `apt-get install
   --reinstall nano` clones first. Detach the standby: apt stops with the
   message and changes nothing; `STANDBYSYSTEMDISK_SKIP=1 apt-get ...`
   goes ahead.
7. **Stale.** Set the limit to 1 day, turn the schedule off, move the
   clock forward: Status says *Out of date*, one mail a day.
   **Settled.** With *Copy changes: Only when the system is unchanged* (1 day),
   change a setting in OMV and Apply. Within an hour the Status page
   shows *Changes not copied yet* with `/etc`. `systemctl start
   standbysystemdisk-clone.service` ends with *changes are copied once
   the system has stayed the same* (exit 7); so does `apt-get install
   --reinstall nano`, which goes ahead. A day later the scheduled run
   copies, and *Changes not copied yet* goes away. Right after a copy, a run
   ends with *nothing that makes up the system has changed* (exit 7).
   **Hold.** After a copy made by the apt hook, `systemctl start
   standbysystemdisk-clone.service` ends with *kept the copy made before
   the update* (exit 7, not a failure) until the days in *Keep the copy
   from before an update* have passed.
8. **Remove the plugin.** `/etc/apt/apt.conf.d/05openmediavault-standbysystemdisk`
   is gone and apt works; purge removes the settings.

Then repeat 1–3 on the reference NAS, with the owner present.

## The reference NAS (split layout)

Its ESP and `/boot` are on USB stick A, `/` on the first M.2; the standby
is stick B and the second M.2. Each step that writes a disk or a boot
entry, or reboots, needs the owner's OK, and a heads-up to the session
that owns the qnap plugin before a reboot.

1. Install the plugin. Settings shows *Standby boot stick*; the Disks tab
   shows stick A and the first M.2 as the running system.
2. `os-clone --dry-run` with the settings saved but not enabled:
   the right stick and M.2, by serial. Check `head -3 /usr/sbin/grub-install`:
   if Proxmox's wrapper is there, it must pass through to the real one.
3. Wipe the old partitions off the second M.2 (owner's OK), so it is
   offered.
4. Choose and confirm both, enable, Apply, **Copy now** (owner's OK:
   writes stick B, the second M.2 and one boot entry). Then **Check**, and
   `efibootmgr -v`: *OMV standby* right after the main entry.
5. Start from *OMV standby* (owner's OK, reboot): the checks of step 3
   above. Then start from the main system again: no marker in
   `/proc/cmdline`.

If the first M.2 dies, stick A still starts but cannot find `/`: choose
*OMV standby* in the firmware's boot menu. If stick A dies, the firmware
moves on to *OMV standby* by itself.

**Stick A removed (2026-12-07, passed with a finding).** With stick A
pulled, the AMI firmware started *OMV standby* by itself: STANDBY banner,
pools online, containers up. Meanwhile it rewrote *OMV main* to a
`VenHw(...)` placeholder and moved it last. With stick A back (stick B
out) the firmware put a legacy `BBS` Kingston entry first and did not
start until *OMV main* was set as Boot Option #1 in the firmware setup.
Back on the main system, the first copy paused (the standby had been
started). Since then the watcher looks for the standby's started mark at
each start, so the pause shows at once, and checks the boot order at
each start and after each copy;
**Repair boot order** on the Status page puts *OMV main* first and
*OMV standby* second.

6. After a start from the standby, back on the main system: within
   2 minutes the Status page says copies are PAUSED (standby started).
7. Move *OMV standby* first (`efibootmgr -o`), run
   `omv-standbysystemdisk boot-order` (the check the watcher makes at
   each start): the Status page
   warns about the boot order; **Repair boot order** puts *OMV main*
   first again.

**Resume swap after the rebuild (2026-12-07, fixed).** Each start of the
rebuilt main system waited about 30 s ("Gave up waiting for
suspend/resume device", with many `mdadm: No arrays found` lines): the
rebuild had rewritten `conf.d/resume` to the new swap but kept the old
initramfs, which named the old one. `--reverse` now rebuilds the
initramfs, and a copy puts `resume=UUID=<standby swap>` on the standby's
kernel command line (its initramfs is the main system's). After
`update-initramfs -u -k all` on the reference NAS, the kernel phase went
from 45.7 s to 12.5 s.

**VM, one-disk layout (2026-12-07, passed).** A Debian 13 cloud image
with `cloud-initramfs-growroot` removed and a 1 GiB swap partition added,
with `RESUME=` set, like an OMV install. The copy's `grub.cfg` has
`resume=UUID=<standby swap>`. Started with the main disk detached: the
firmware fell back to *OMV standby*, kernel phase 2.3 s; without the
option (control) 33.9 s. `--reverse` onto an empty disk rebuilt the
initramfs (it names the new swap) and set the boot order to *OMV main*,
then *OMV standby*; the rebuilt system started in 2.4 s and
`os-clone --boot-order --dry-run` found the order right. Before that
fix, a rebuild left *OMV standby* fourth, and the Status page would
have warned until **Repair boot order**.
