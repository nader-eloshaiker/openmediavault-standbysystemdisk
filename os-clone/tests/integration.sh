#!/bin/bash
# End-to-end test of os-clone on loop devices, in a privileged Debian 13
# container (make -C os-clone integration). It builds a fake "main" system,
# runs os-clone inside it against empty loop "disks", and checks the copy.
# No real disk is touched: only loop devices get a serial number.
#   LAYOUT=split   stick: ESP + /boot; disk: / + swap (the default)
#   LAYOUT=single  one disk: ESP, / (with /boot), swap
set -euo pipefail
trap 'echo "FAIL: line $LINENO: $BASH_COMMAND" >&2' ERR
LAYOUT=${LAYOUT:-split}

say() { printf '\n=== %s\n' "$*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

say "Tools"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends python3 rsync dosfstools \
    e2fsprogs fdisk util-linux mount grub-efi-amd64-bin grub2-common \
    efibootmgr udev >/dev/null

# Partition nodes appear only on a devtmpfs.
mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/pts /dev/shm
mount -t devpts devpts /dev/pts

W=/work
mkdir -p $W
truncate -s 3G $W/main-root.img
truncate -s 3G $W/main-stick.img
truncate -s 3G $W/sb-stick.img
truncate -s 4G $W/sb-root.img
truncate -s 1G $W/other.img
truncate -s 4G $W/new-root.img
truncate -s 3G $W/new-stick.img
ROOT=$(losetup -P -f --show $W/main-root.img)
STICK=$(losetup -P -f --show $W/main-stick.img)
SBSTICK=$(losetup -P -f --show $W/sb-stick.img)
SBROOT=$(losetup -P -f --show $W/sb-root.img)
OTHER=$(losetup -P -f --show $W/other.img)
NEWROOT=$(losetup -P -f --show $W/new-root.img)
NEWSTICK=$(losetup -P -f --show $W/new-stick.img)
if [ "$LAYOUT" = split ]; then SWAP="${ROOT}p2"; else SWAP="${ROOT}p3"; fi
cleanup() {
    set +e
    for l in standby-swap omv-swap; do swapoff "$(blkid -L $l)" 2>/dev/null; done
    swapoff "$SWAP" 2>/dev/null
    for d in /n /s /c /m; do umount -R $d 2>/dev/null; done
    for d in $ROOT $STICK $SBSTICK $SBROOT $OTHER $NEWROOT $NEWSTICK; do
        losetup -d "$d"
    done
}
trap cleanup EXIT
export OS_CLONE_TEST_UEFI=1    # Docker has no firmware
export OS_CLONE_TEST_SERIALS="$ROOT=M2-ONE,$STICK=STICK-A,$SBSTICK=STICK-B,$SBROOT=M2-TWO,$OTHER=OTHER-1,$NEWROOT=NEW-ROOT,$NEWSTICK=NEW-STICK"

uuid() { blkid -s UUID -o value "$1"; }
mkfs.ext4 -q -L photos "${OTHER}"
mkdir -p /m
if [ "$LAYOUT" = split ]; then
    say "Main system: stick $STICK (ESP + /boot), disk $ROOT (/ + swap)"
    printf 'label: dos\nsize=512MiB, type=ef\nsize=2GiB, type=83\n' | sfdisk -q "$STICK"
    printf 'label: dos\nsize=2560MiB, type=83\ntype=82\n' | sfdisk -q "$ROOT"
    mkfs.vfat -F 32 -n OMVEFI_A "${STICK}p1" >/dev/null
    mkfs.ext4 -q -L omvboot-a "${STICK}p2"
    mkfs.ext4 -q "${ROOT}p1"
    mkswap "$SWAP" >/dev/null
    ESP="${STICK}p1"; ROOTFS="${ROOT}p1"; BOOTFS="${STICK}p2"
else
    say "Main system: one disk $ROOT (ESP, / with /boot, swap)"
    printf 'label: gpt\nsize=512MiB, type=U\nsize=2560MiB, type=L\ntype=S\n' | sfdisk -q "$ROOT"
    mkfs.vfat -F 32 "${ROOT}p1" >/dev/null
    mkfs.ext4 -q "${ROOT}p2"
    mkswap "$SWAP" >/dev/null
    ESP="${ROOT}p1"; ROOTFS="${ROOT}p2"; BOOTFS=""
fi
mount "$ROOTFS" /m
rsync -aAXHx --exclude='/work/*' --exclude=/m / /m/
mkdir -p /m/boot /m/m
[ -z "$BOOTFS" ] || mount "$BOOTFS" /m/boot
mkdir -p /m/boot/efi
mount "$ESP" /m/boot/efi
# A stand-in kernel: GRUB's 10_linux only needs the file names.
head -c 4096 /dev/urandom > /m/boot/vmlinuz-6.12.0-test-amd64
head -c 4096 /dev/urandom > /m/boot/initrd.img-6.12.0-test-amd64
{
    echo "UUID=$(uuid "$ROOTFS") / ext4 errors=remount-ro 0 1"
    [ -z "$BOOTFS" ] || echo "UUID=$(uuid "$BOOTFS") /boot ext4 defaults,noatime 0 2"
    echo "UUID=$(uuid "$ESP") /boot/efi vfat umask=0077 0 1"
    echo "UUID=$(uuid "$SWAP") none swap sw 0 0"
} > /m/etc/fstab
mkdir -p /m/etc/initramfs-tools/conf.d /m/etc/default
echo "RESUME=UUID=$(uuid "$SWAP")" > /m/etc/initramfs-tools/conf.d/resume
echo 'GRUB_TERMINAL=console' > /m/etc/default/grub
swapon "$SWAP"
for d in dev dev/pts proc sys; do mount --bind /$d /m/$d; done
chroot /m grub-install --target=x86_64-efi --efi-directory=/boot/efi \
    --bootloader-id=debian --force-extra-removable --no-nvram 2>&1 | tail -1
chroot /m update-grub 2>&1 | tail -2

install -m 755 /src/usr/sbin/os-clone /m/usr/local/sbin/os-clone
mkdir -p /m/usr/share/os-clone
printf 'PNG test badge' > /m/usr/share/os-clone/standby-badge.png
# A boot manager's own badge on main (a RAID 1 tag, say) stays on main.
printf 'PNG raid1 badge' > /m/boot/efi/.VolumeBadge.png
mkdir -p /m/etc/os-clone
{
    [ "$LAYOUT" = single ] || echo 'STANDBY_BOOT_SERIAL="STICK-B"'
    echo 'STANDBY_ROOT_SERIAL="M2-TWO"'
    echo 'NVRAM="no"'
    echo 'MAIL_ON_FAILURE="no"'
} > /m/etc/os-clone/os-clone.conf
oc() { chroot /m /usr/local/sbin/os-clone "$@"; }
expect() {  # expect <exit> <args...>
    local want=$1 rc=0; shift
    oc "$@" || rc=$?
    [ "$rc" = "$want" ] || fail "os-clone $* exited $rc, expected $want"
}

say "Dry run"
expect 0 --dry-run
[ -z "$(lsblk -no FSTYPE "$SBROOT" | tr -d ' \n')" ] || fail "dry run wrote"

say "Before Copy now, automatic copies write nothing"
expect 11 --dry-run --trigger timer
expect 11 --trigger timer
expect 11 --trigger apt
expect 0 --apt-hook                 # apt goes ahead without a copy
[ -z "$(lsblk -no FSTYPE "$SBROOT" | tr -d ' \n')" ] || fail "an automatic run prepared the empty standby"
[ -z "$(lsblk -no FSTYPE "$SBSTICK" | tr -d ' \n')" ] || fail "an automatic run prepared the empty stick"
python3 -c 'import json; s=json.load(open("/m/var/lib/os-clone/status.json")); assert s["exit"]==11 and s["result"]=="refused", s' \
    || fail "status after a refusal"

say "Refuse a disk with data"
sed -i 's/M2-TWO/OTHER-1/' /m/etc/os-clone/os-clone.conf
out=$(oc --trigger manual || true); echo "$out"
grep -q 'holds something other than an earlier copy' <<<"$out" \
    || fail "data disk not refused as holding data"
[ "$(blkid -s LABEL -o value "$OTHER")" = photos ] || fail "data disk changed"
sed -i 's/OTHER-1/M2-TWO/' /m/etc/os-clone/os-clone.conf

if [ "$LAYOUT" = split ]; then
    say "Refuse a disk the system runs from"
    sed -i 's/"STICK-B"/"M2-ONE"/' /m/etc/os-clone/os-clone.conf
    expect 4 --trigger manual
    sed -i 's/"M2-ONE"/"STICK-B"/' /m/etc/os-clone/os-clone.conf

    say "Standby set to the running stick reads as running from the standby"
    sed -i 's/"STICK-B"/"STICK-A"/' /m/etc/os-clone/os-clone.conf
    expect 3 --trigger manual
    sed -i 's/"STICK-A"/"STICK-B"/' /m/etc/os-clone/os-clone.conf

    say "Missing stick setting"
    sed -i '/STANDBY_BOOT_SERIAL/d' /m/etc/os-clone/os-clone.conf
    expect 2 --trigger manual
    sed -i '1i STANDBY_BOOT_SERIAL="STICK-B"' /m/etc/os-clone/os-clone.conf
fi

say "Missing standby"
sed -i 's/M2-TWO/GONE/' /m/etc/os-clone/os-clone.conf
expect 5 --trigger manual
sed -i 's/GONE/M2-TWO/' /m/etc/os-clone/os-clone.conf

say "First copy (prepares both standby devices)"
# What is on the disk under a mount (a write cache, tmpfs on /var/log)
# must reach the copy.
mkdir -p /m/var/log/under-a-mount
echo kept > /m/var/log/under-a-mount/file
mount -t tmpfs tmpfs /m/var/log
expect 0 --trigger manual
umount /m/var/log
python3 -c 'import json,sys; s=json.load(open("/m/var/lib/os-clone/status.json")); print(s); assert s["result"]=="ok" and s["last_clone"]' \
    || fail "status"

say "Copy now leaves the standby's key; the main system keeps its digest"
KEYFILE=/var/lib/os-clone/standby-key
DIGEST=/m/var/lib/os-clone/standby-key.sha256
mkdir -p /c
mount -o ro "$(blkid -L omv-standby)" /c
KEY=$(cat /c$KEYFILE)
[[ "$KEY" =~ ^[0-9a-f]{64}$ ]] || fail "no key on the standby"
[ "$(stat -c %a /c$KEYFILE)" = 600 ] || fail "the key is readable by others"
umount /c
[ "$(printf %s "$KEY" | sha256sum | cut -d' ' -f1)" = "$(cat $DIGEST)" ] \
    || fail "the digest does not match the key"
if [ "$LAYOUT" = split ]; then
    mount -o ro "$(blkid -L omv-standby-boot)" /c
    [ "$(cat /c/os-clone-standby-key)" = "$KEY" ] || fail "no key on the stick"
    umount /c
fi
test ! -e /m$KEYFILE || fail "the key is on the main system"
test ! -e /m/boot/os-clone-standby-key || fail "the key is on the main /boot"
expect 0 --trigger timer            # the confirmed standby is written
mount -o ro "$(blkid -L omv-standby)" /c
[ "$(cat /c$KEYFILE)" = "$KEY" ] || fail "a scheduled copy changed the key"
umount /c

say "Check"
expect 0 --check

say "The copy"
mkdir -p /c
mount -o ro "$(blkid -L omv-standby)" /c
[ "$(cat /c/var/log/under-a-mount/file 2>/dev/null)" = kept ] \
    || fail "what is under a mount was not copied"
test -d /c/run/os-clone/source && [ -z "$(ls -A /c/run/os-clone/source)" ] \
    || [ ! -e /c/run/os-clone/source ] || fail "the source view was copied"
grep -qx "from=M2-ONE" /c/etc/os-clone/standby-stamp || fail "stamp: from"
if [ "$LAYOUT" = split ]; then want=STICK-A; else want=; fi
grep -qx "from_boot=$want" /c/etc/os-clone/standby-stamp || fail "stamp: from_boot"
umount /c
mount -o ro "$(blkid -L omv-standby)" /c
[ "$LAYOUT" = single ] || mount -o ro "$(blkid -L omv-standby-boot)" /c/boot
mount -o ro "$(blkid -L STANDBY_EFI)" /c/boot/efi
cat /c/etc/fstab
cat /c/etc/initramfs-tools/conf.d/resume
if [ "$LAYOUT" = single ]; then
    [ "$(lsblk -no PKNAME "$(blkid -L STANDBY_EFI)")" = "$(basename "$SBROOT")" ] \
        || fail "the ESP is not on the standby disk"
    SBBOOT_UUID=$(blkid -s UUID -o value "$(blkid -L omv-standby)")
else
    SBBOOT_UUID=$(blkid -s UUID -o value "$(blkid -L omv-standby-boot)")
fi
for u in "$(uuid "$ROOTFS")" "$(uuid "$ESP")" ${BOOTFS:+"$(uuid "$BOOTFS")"} "$(uuid "$SWAP")"; do
    if grep -rqs -- "$u" /c/etc/fstab /c/etc/initramfs-tools/conf.d/resume /c/boot/grub/grub.cfg; then
        fail "the copy still names main UUID $u"
    fi
done
grep -q "root=UUID=$(blkid -s UUID -o value "$(blkid -L omv-standby)")" /c/boot/grub/grub.cfg \
    || fail "grub.cfg does not boot the standby root"
grep -q "search .*$SBBOOT_UUID" /c/boot/grub/grub.cfg \
    || fail "grub.cfg does not search the standby /boot"
grep -q 'os_clone=standby' /c/boot/grub/grub.cfg || fail "no marker"
! grep -E '^[[:space:]]*linux[[:space:]]' /c/boot/grub/grub.cfg | grep -vq 'os_clone=standby' \
    || fail "a boot entry (recovery?) lacks the marker"
grep -Eq "resume=UUID=$(blkid -s UUID -o value "$(blkid -L standby-swap)" 2>/dev/null)|noresume" /c/boot/grub/grub.cfg \
    || fail "grub.cfg does not set the standby's own resume swap"
grep -q 'OMV standby' /c/boot/grub/grub.cfg || fail "no menu name"
cmp -s /m/usr/share/os-clone/standby-badge.png /c/boot/efi/.VolumeBadge.png \
    || fail "no standby badge on the standby ESP"
grep -q 'raid1' /m/boot/efi/.VolumeBadge.png || fail "main's own badge changed"
if [ "$LAYOUT" = split ]; then PREFIX=msdos2; else PREFIX=gpt3; fi
grep -a -q "$PREFIX" /c/boot/efi/EFI/debian/grubx64.efi || fail "grubx64.efi does not look in ($PREFIX)/grub"
test -f /c/boot/efi/EFI/BOOT/BOOTX64.EFI || fail "no fallback loader"
test -f /c/boot/vmlinuz-6.12.0-test-amd64 || fail "kernel not copied"
grep -q 'STANDBY CLONE' /c/etc/issue.d/os-clone-standby.issue || fail "no banner"
test ! -e /m/etc/issue.d/os-clone-standby.issue || fail "banner on main"
grep 'menuentry ' /c/boot/grub/grub.cfg | head -2
umount -R /c

say "Second copy (reuses the earlier copy, deletes removed files)"
touch /m/root/gone-next-time
expect 0 --trigger manual
rm /m/root/gone-next-time
expect 0 --trigger manual
mount -o ro "$(blkid -L omv-standby)" /c
test ! -e /c/root/gone-next-time || fail "deleted file kept"
umount /c

say "A device with the standby's serial but not its key is left alone"
mount "$(blkid -L omv-standby)" /c
KEY=$(cat /c$KEYFILE)
printf '%064d\n' 0 > /c$KEYFILE
touch /c/root/not-for-a-stranger
umount /c
expect 0 --dry-run --trigger timer   # a dry run reads no disk, so cannot tell
expect 11 --trigger timer
expect 11 --trigger apt
expect 0 --apt-hook
expect 8 --check
mount "$(blkid -L omv-standby)" /c
test -e /c/root/not-for-a-stranger || fail "a device without the key was written"
printf '%s\n' "$KEY" > /c$KEYFILE
umount /c
if [ "$LAYOUT" = split ]; then
    mount "$(blkid -L omv-standby-boot)" /c
    rm /c/os-clone-standby-key
    umount /c
    expect 11 --trigger timer       # the stick needs the key too
    mount "$(blkid -L omv-standby-boot)" /c
    printf '%s\n' "$KEY" > /c/os-clone-standby-key
    umount /c
fi
expect 0 --trigger timer            # its key back: written again
mount -o ro "$(blkid -L omv-standby)" /c
test ! -e /c/root/not-for-a-stranger || fail "the standby was not written"
umount /c

say "Without the digest, only Copy now writes"
rm $DIGEST
expect 11 --trigger timer
expect 0 --trigger manual
expect 0 --trigger timer
mount -o ro "$(blkid -L omv-standby)" /c
[ "$(cat /c$KEYFILE)" != "$KEY" ] || fail "Copy now did not make a new key"
umount /c

say "Settled copies: a change is copied once the system stays the same"
# SETTLE_DAYS=0.0002 is about 17 seconds.
printf 'SCHEDULED_COPY="settled"\nSETTLE_DAYS="0.0002"\n' >> /m/etc/os-clone/os-clone.conf
stamp() { mount -o ro "$(blkid -L omv-standby)" /c; sed -n 's/^cloned=//p' /c/etc/os-clone/standby-stamp; umount /c; }
expect 0 --trigger manual           # a good copy saves the fingerprint
python3 -c 'import json; d=json.load(open("/m/var/lib/os-clone/fingerprint")); assert d["digest"] and d["areas"]' \
    || fail "no fingerprint after a copy"
out=$(oc --trigger timer 2>&1) && rc=0 || rc=$?
echo "$out"
[ "$rc" = 7 ] || fail "unchanged system copied (exit $rc)"
grep -q 'nothing that makes up the system has changed' <<<"$out" || fail "unchanged message"
echo noise >> /m/var/log/os-clone-test.log
echo 'ls' >> /m/root/.bash_history
expect 7 --trigger timer            # logs and history do not count
before=$(stamp)
echo one > /m/etc/os-clone-test.conf
out=$(oc --trigger timer 2>&1) && rc=0 || rc=$?
echo "$out"
[ "$rc" = 7 ] || fail "an unsettled change was copied (exit $rc)"
grep -q 'changes are copied once the system has stayed the same' <<<"$out" || fail "waiting message"
grep -q '"/etc"' /m/var/lib/os-clone/changes.json || fail "changes.json: area"
expect 7 --trigger apt              # not before an update either
expect 0 --note-changes
[ "$(stamp)" = "$before" ] || fail "the standby was written before the change settled"
sleep 10
echo two > /m/etc/os-clone-test.conf  # a new change restarts the count
expect 0 --note-changes
sleep 10
expect 7 --trigger timer            # 20 s after the first change, 10 s after the second
sleep 10
expect 0 --trigger timer            # settled: copied
[ "$(stamp)" != "$before" ] || fail "the settled change was not copied"
test ! -e /m/var/lib/os-clone/changes.json || fail "changes.json kept after the copy"
echo three > /m/etc/os-clone-test.conf
expect 0 --trigger manual           # Copy now copies at once
rm /m/var/lib/os-clone/fingerprint
expect 0 --trigger timer            # no fingerprint: copy
rm /m/etc/os-clone-test.conf
sed -i '/^SCHEDULED_COPY=/d; /^SETTLE_DAYS=/d' /m/etc/os-clone/os-clone.conf
expect 0 --trigger timer            # SCHEDULED_COPY unset: always

say "A standby that was started is left alone"
mount "$(blkid -L omv-standby)" /c
mkdir -p /c/var/lib/os-clone
echo 1796000000 > /c/var/lib/os-clone/standby-started
touch /c/root/work-done-on-the-standby
umount /c
expect 10 --trigger timer
mount -o ro "$(blkid -L omv-standby)" /c
test -e /c/root/work-done-on-the-standby || fail "the started standby was written"
umount /c
expect 0 --trigger manual --overwrite-started
mount -o ro "$(blkid -L omv-standby)" /c
test ! -e /c/var/lib/os-clone/standby-started || fail "mark kept after overwrite"
test ! -e /c/root/work-done-on-the-standby || fail "standby not replaced"
umount /c

say "Hold after a pre-update copy"
python3 - <<'EOF'
import json
p = "/m/var/lib/os-clone/status.json"
s = json.load(open(p))
s["last_apt_clone"] = s["last_clone"]
json.dump(s, open(p, "w"))
EOF
expect 7 --trigger timer

say "apt hook: skip variable"
OS_CLONE_SKIP=1 chroot /m /usr/local/sbin/os-clone --apt-hook | grep -q OS_CLONE_SKIP \
    || fail "skip not honoured"

say "Busy"
(chroot /m python3 -c 'import fcntl,time; f=open("/run/os-clone-lock/lock","a"); fcntl.flock(f, fcntl.LOCK_EX); time.sleep(5)' &)
sleep 1
expect 6 --trigger manual
sleep 5

say "Running from the standby is refused"
echo 'STANDBY_ROOT_SERIAL="M2-ONE"' >> /m/etc/os-clone/os-clone.conf
expect 3 --trigger timer
sed -i '$d' /m/etc/os-clone/os-clone.conf

# --- Rebuilding the main system from the standby (--reverse) -------------
if [ "$LAYOUT" = split ]; then TOBOOT="--to-boot NEW-STICK"; else TOBOOT=; fi

say "--reverse is refused on the main system"
expect 2 --reverse --to NEW-ROOT $TOBOOT

say "Run from the standby (the main disk has died)"
swapoff "$SWAP"
umount -R /m
mkdir -p /s
mount "$(blkid -L omv-standby)" /s
[ "$LAYOUT" = single ] || mount "$(blkid -L omv-standby-boot)" /s/boot
mount "$(blkid -L STANDBY_EFI)" /s/boot/efi
swapon "$(blkid -L standby-swap)"
for d in dev dev/pts proc sys; do mount --bind /$d /s/$d; done
# What the watcher does on the standby, and work done while running there.
mkdir -p /s/var/lib/os-clone
echo 1796000000 > /s/var/lib/os-clone/standby-started
echo kept > /s/root/made-on-the-standby
sb() { chroot /s /usr/local/sbin/os-clone "$@"; }
sbexpect() {  # sbexpect <exit> <args...>
    local want=$1 rc=0; shift
    sb "$@" || rc=$?
    [ "$rc" = "$want" ] || fail "on the standby: os-clone $* exited $rc, expected $want"
}
sbexpect 0 --booted-from-standby
sbexpect 3 --trigger manual

say "--reverse refuses anything but an empty disk"
sbexpect 4 --reverse --to M2-ONE $TOBOOT        # the old main, still holding it
sbexpect 4 --reverse --to OTHER-1 $TOBOOT       # data
sbexpect 4 --reverse --to M2-TWO $TOBOOT        # the running standby
sbexpect 5 --reverse --to GONE $TOBOOT
[ "$(blkid -L photos)" = "$OTHER" ] || fail "data disk changed"
[ "$(blkid -s TYPE -o value "$ROOTFS")" = ext4 ] || fail "old main changed"
if [ "$LAYOUT" = split ]; then
    sbexpect 2 --reverse --to NEW-ROOT
    sbexpect 4 --reverse --to NEW-ROOT --to-boot STICK-A
else
    sbexpect 2 --reverse --to NEW-ROOT --to-boot NEW-STICK
fi

say "--reverse --dry-run writes nothing"
sbexpect 0 --reverse --to NEW-ROOT $TOBOOT --dry-run
! blkid -p "$NEWROOT" >/dev/null 2>&1 || fail "dry run wrote"
[ ! -e "${NEWROOT}p1" ] || fail "dry run partitioned"

say "--reverse rebuilds the main system"
SBKEY=$(cat /s$KEYFILE)
sbexpect 0 --reverse --to NEW-ROOT $TOBOOT
python3 -c 'import json; s=json.load(open("/s/var/lib/os-clone/status.json")); print(s); assert s["mode"]=="reverse" and s["result"]=="ok"' \
    || fail "status after --reverse"

say "The new main system"
NROOT=$(blkid -L omv-root); NESP=$(blkid -L OMV_EFI)
[ "$(lsblk -no PKNAME "$NROOT")" = "$(basename "$NEWROOT")" ] || fail "new / not on NEW-ROOT"
if [ "$LAYOUT" = split ]; then
    NBOOT=$(blkid -L omv-boot)
    [ "$(lsblk -no PKNAME "$NBOOT")" = "$(basename "$NEWSTICK")" ] || fail "new /boot not on NEW-STICK"
    [ "$(lsblk -no PKNAME "$NESP")" = "$(basename "$NEWSTICK")" ] || fail "new ESP not on NEW-STICK"
else
    [ "$(lsblk -no PKNAME "$NESP")" = "$(basename "$NEWROOT")" ] || fail "new ESP not on NEW-ROOT"
    ! blkid -p "$NEWSTICK" >/dev/null 2>&1 || fail "NEW-STICK written"
fi
swapoff "$(blkid -L standby-swap)"
umount -R /s
mkdir -p /n
mount "$NROOT" /n
[ "$LAYOUT" = single ] || mount "$NBOOT" /n/boot
mount "$NESP" /n/boot/efi
cat /n/etc/fstab
grep -q "^UUID=$(uuid "$NROOT") / " /n/etc/fstab || fail "fstab: new /"
grep -q "^UUID=$(uuid "$NESP") /boot/efi " /n/etc/fstab || fail "fstab: new ESP"
[ "$LAYOUT" = single ] || grep -q "^UUID=$(uuid "$NBOOT") /boot " /n/etc/fstab || fail "fstab: new /boot"
[ -f /n/var/lib/os-clone/rebuilt ] || fail "no rebuilt mark on the new main"
[ "$(printf %s "$SBKEY" | sha256sum | cut -d' ' -f1)" = "$(cat /n/var/lib/os-clone/standby-key.sha256)" ] \
    || fail "the new main does not trust the standby it came from"
test ! -e /n$KEYFILE || fail "the standby's key is on the new main"
test ! -e /n/boot/os-clone-standby-key || fail "the standby's key is on the new main /boot"
[ ! -e /n/var/lib/os-clone/standby-started ] || fail "the new main has the started mark"
for l in omv-standby STANDBY_EFI standby-swap ${BOOTFS:+omv-standby-boot}; do
    u=$(uuid "$(blkid -L "$l")")
    if grep -rqs -- "$u" /n/etc/fstab /n/etc/initramfs-tools/conf.d/resume /n/boot/grub/grub.cfg; then
        fail "the new main still names the standby's $l ($u)"
    fi
done
grep -q "root=UUID=$(uuid "$NROOT")" /n/boot/grub/grub.cfg || fail "grub.cfg does not boot the new /"
! grep -q 'os_clone=standby' /n/boot/grub/grub.cfg || fail "marker on the new main"
! grep -q 'OMV standby' /n/boot/grub/grub.cfg || fail "standby menu name on the new main"
for f in /etc/os-clone/standby-stamp /etc/issue.d/os-clone-standby.issue \
         /etc/update-motd.d/99-os-clone-standby \
         /etc/default/grub.d/zz-os-clone-standby.cfg \
         /var/lib/os-clone/standby-started /boot/efi/.VolumeBadge.png; do
    test ! -e "/n$f" || fail "$f on the new main"
done
[ "$(cat /n/root/made-on-the-standby)" = kept ] || fail "work on the standby not carried over"
test -f /n/boot/efi/EFI/BOOT/BOOTX64.EFI || fail "no fallback loader on the new main"
test -f /n/boot/efi/EFI/debian/grubx64.efi || fail "no grubx64.efi on the new main"
test -f /n/boot/vmlinuz-6.12.0-test-amd64 || fail "kernel not on the new main"

say "From the new main: copies pause, then resume refreshes the standby"
swapon "$(blkid -L omv-swap)"
for d in dev dev/pts proc sys; do mount --bind /$d /n/$d; done
nm() { chroot /n /usr/local/sbin/os-clone "$@"; }
rc=0; nm --booted-from-standby || rc=$?
[ "$rc" = 1 ] || fail "the new main reads as the standby (exit $rc)"
rc=0; nm --trigger timer || rc=$?
[ "$rc" = 10 ] || fail "the started standby was not left alone (exit $rc)"
nm --trigger manual --overwrite-started || fail "copy from the new main"
mount -o ro "$(blkid -L omv-standby)" /c
grep -qx "from=NEW-ROOT" /c/etc/os-clone/standby-stamp || fail "standby not copied from the new main"
if [ "$LAYOUT" = split ]; then want=NEW-STICK; else want=; fi
grep -qx "from_boot=$want" /c/etc/os-clone/standby-stamp || fail "stamp: from_boot after reverse"
umount /c

say "ALL PASSED"
