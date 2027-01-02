"""Unit tests for os-clone: fake lsblk trees, no disk is touched."""

import importlib.machinery
import importlib.util
import inspect
import json
import os
import stat
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader(
    "os_clone", os.path.join(HERE, "..", "..", "usr", "sbin", "os-clone"))
_spec = importlib.util.spec_from_loader("os_clone", _loader)
oc = importlib.util.module_from_spec(_spec)
_loader.exec_module(oc)

GiB = oc.GiB
MiB = oc.MiB


def part(name, n, fstype=None, label=None, uuid=None, partuuid=None,
         size=GiB, mounts=None):
    return {"name": name, "kname": name, "pkname": name.rstrip("0123456789"),
            "type": "part", "size": size, "serial": None, "fstype": fstype,
            "label": label, "uuid": uuid, "partuuid": partuuid,
            "pttype": None, "ptuuid": None, "mountpoints": mounts or [None],
            "partn": n}


def disk(name, serial, children=(), pttype=None, ptuuid=None, size=500 * GiB,
         fstype=None):
    return {"name": name, "kname": name, "pkname": None, "type": "disk",
            "size": size, "serial": serial, "fstype": fstype, "label": None,
            "uuid": None, "partuuid": None, "pttype": pttype,
            "ptuuid": ptuuid, "mountpoints": [None],
            "children": list(children)}


MAIN_ROOT = disk("/dev/sda", "M2-ONE", pttype="dos", ptuuid="11111111",
                 children=[
                     part("/dev/sda1", 1, "ext4", None, "root-uuid",
                          "11111111-01", 460 * GiB, ["/"]),
                     part("/dev/sda5", 5, "swap", None, "swap-uuid",
                          "11111111-05", 2 * GiB, ["[SWAP]"])])
MAIN_STICK = disk("/dev/sdb", "STICK-A", pttype="dos", ptuuid="79577cfa",
                  size=115 * GiB, children=[
                      part("/dev/sdb1", 1, "vfat", "OMVEFI_A", "7E3E-435B",
                           "79577cfa-01", 512 * MiB, ["/boot/efi"]),
                      part("/dev/sdb2", 2, "ext4", "omvboot-a", "boot-uuid",
                           "79577cfa-02", 2 * GiB, ["/boot"])])
EMPTY_STICK = disk("/dev/sdc", "STICK-B", size=115 * GiB)
OLD_QTS = disk("/dev/sdd", "M2-TWO", pttype="dos", children=[
    part("/dev/sdd1", 1, "ext3", None, "q1"),
    part("/dev/sdd2", 2, "swap", None, "q2")])
DATA = disk("/dev/sde", "DATA-1", pttype="gpt", size=12000 * GiB, children=[
    part("/dev/sde1", 1, "zfs_member", "tank", "z1")])

SETTINGS = {"boot_serial": "STICK-B", "root_serial": "M2-TWO",
            "label": "OMV standby", "nvram": True, "hold_days": 2.0,
            "excludes": "/nonexistent", "mail": False}

MOUNTS = {"/": ("/dev/sda1", "ext4"), "/boot": ("/dev/sdb2", "ext4"),
          "/boot/efi": ("/dev/sdb1", "vfat")}
FSTAB = [("UUID=root-uuid", "/", "ext4"), ("UUID=boot-uuid", "/boot", "ext4"),
         ("UUID=7E3E-435B", "/boot/efi", "vfat"),
         ("UUID=swap-uuid", "none", "swap")]


def nodes(*disks):
    return oc.parse_lsblk(json.dumps({"blockdevices": list(disks)}))


def copy_stick(name="/dev/sdc", serial="STICK-B"):
    return disk(name, serial, pttype="dos", ptuuid="0badcafe", size=115 * GiB,
                children=[
                    part(name + "1", 1, "vfat", oc.L_ESP, "AAAA-BBBB",
                         "0badcafe-01", 512 * MiB),
                    part(name + "2", 2, "ext4", oc.L_BOOT, "sb-boot-uuid",
                         "0badcafe-02", 2 * GiB)])


def copy_disk(name="/dev/sdd", serial="M2-TWO"):
    return disk(name, serial, pttype="gpt", children=[
        part(name + "1", 1, "swap", oc.L_SWAP, "sb-swap-uuid", "p-1", 2 * GiB),
        part(name + "2", 2, "ext4", oc.L_ROOT, "sb-root-uuid", "p-2",
             460 * GiB)])


class TestLayout(unittest.TestCase):
    def test_split_layout(self):
        n = nodes(MAIN_ROOT, MAIN_STICK, EMPTY_STICK)
        m = oc.layout(n, MOUNTS, ["/dev/sda5"], FSTAB)
        self.assertEqual(m["root_disk"]["serial"], "M2-ONE")
        self.assertEqual(m["boot_disk"]["serial"], "STICK-A")
        self.assertEqual(m["swap"]["name"], "/dev/sda5")

    def test_boot_on_system_disk_refused(self):
        n = nodes(MAIN_ROOT, MAIN_STICK)
        mounts = dict(MOUNTS, **{"/boot": ("/dev/sda1", "ext4")})
        with self.assertRaises(oc.Stop) as c:
            oc.layout(n, mounts, [], FSTAB)
        self.assertEqual(c.exception.code, oc.E_LAYOUT)

    def test_no_separate_boot_refused(self):
        n = nodes(MAIN_ROOT, MAIN_STICK)
        mounts = dict(MOUNTS, **{"/boot": (None, None)})
        with self.assertRaises(oc.Stop) as c:
            oc.layout(n, mounts, [], FSTAB)
        self.assertEqual(c.exception.code, oc.E_LAYOUT)

    def test_fstab_by_device_name_refused(self):
        n = nodes(MAIN_ROOT, MAIN_STICK)
        fstab = [("/dev/sda1", "/", "ext4")] + FSTAB[1:]
        with self.assertRaises(oc.Stop) as c:
            oc.layout(n, MOUNTS, [], fstab)
        self.assertEqual(c.exception.code, oc.E_LAYOUT)

    def test_booted_from_standby(self):
        n = nodes(MAIN_ROOT, MAIN_STICK)
        m = oc.layout(n, MOUNTS, [], FSTAB)
        self.assertFalse(oc.booted_from_standby(m, SETTINGS, "quiet"))
        self.assertTrue(oc.booted_from_standby(
            m, SETTINGS, "quiet os_clone=standby"))
        s = dict(SETTINGS, root_serial="M2-ONE")
        self.assertTrue(oc.booted_from_standby(m, s, "quiet"))


class TestClassify(unittest.TestCase):
    def test_empty(self):
        n = nodes(EMPTY_STICK)
        self.assertEqual(oc.classify(n, "/dev/sdc", "boot"), "empty")

    def test_earlier_copies(self):
        n = nodes(copy_stick(), copy_disk())
        self.assertEqual(oc.classify(n, "/dev/sdc", "boot"), "copy")
        self.assertEqual(oc.classify(n, "/dev/sdd", "root"), "copy")

    def test_copy_without_swap(self):
        d = disk("/dev/sdd", "M2-TWO", pttype="gpt", children=[
            part("/dev/sdd1", 1, "ext4", oc.L_ROOT, "u")])
        self.assertEqual(oc.classify(nodes(d), "/dev/sdd", "root"), "copy")

    def test_old_data_refused(self):
        r = oc.classify(nodes(OLD_QTS), "/dev/sdd", "root")
        self.assertIn("wipe it first", r)

    def test_mixed_labels_refused_not_crash(self):
        d = disk("/dev/sdd", "M2-TWO", pttype="dos", children=[
            part("/dev/sdd1", 1, "ext3", None, "q1"),
            part("/dev/sdd2", 2, None, None, None),
            part("/dev/sdd3", 3, "ext3", "QTS", "q3"),
            part("/dev/sdd4", 4, "ext3", None, "q4")])
        self.assertIn("wipe it first", oc.classify(nodes(d), "/dev/sdd",
                                                   "root"))

    def test_zfs_member_refused(self):
        r = oc.classify(nodes(DATA), "/dev/sde", "root")
        self.assertIn("zfs_member", r)

    def test_mounted_refused(self):
        r = oc.classify(nodes(MAIN_STICK), "/dev/sdb", "boot")
        self.assertIn("in use", r)

    def test_stick_layout_on_root_disk_refused(self):
        r = oc.classify(nodes(copy_stick()), "/dev/sdc", "root")
        self.assertNotIn(r, ("empty", "copy"))

    def test_extra_partition_refused(self):
        s = copy_stick()
        s["children"].append(part("/dev/sdc3", 3, "ext4", "photos", "x"))
        self.assertNotIn(oc.classify(nodes(s), "/dev/sdc", "boot"),
                         ("empty", "copy"))

    def test_whole_disk_filesystem_refused(self):
        d = disk("/dev/sdf", "X", fstype="ext4")
        self.assertNotIn(oc.classify(nodes(d), "/dev/sdf", "root"),
                         ("empty", "copy"))


class TestTargets(unittest.TestCase):
    def setUp(self):
        self.n = nodes(MAIN_ROOT, MAIN_STICK, EMPTY_STICK, OLD_QTS)
        self.m = oc.layout(self.n, MOUNTS, ["/dev/sda5"], FSTAB)

    def test_found_by_serial(self):
        d = oc.find_target(self.n, "STICK-B", self.m, "stick")
        self.assertEqual(d["name"], "/dev/sdc")

    def test_missing(self):
        with self.assertRaises(oc.Stop) as c:
            oc.find_target(self.n, "NOPE", self.m, "stick")
        self.assertEqual(c.exception.code, oc.E_MISSING)

    def test_running_disk_refused(self):
        with self.assertRaises(oc.Stop) as c:
            oc.find_target(self.n, "STICK-A", self.m, "stick")
        self.assertEqual(c.exception.code, oc.E_TARGET)

    def test_duplicate_serial_refused(self):
        n = nodes(MAIN_ROOT, MAIN_STICK, EMPTY_STICK,
                  disk("/dev/sdx", "STICK-B"))
        with self.assertRaises(oc.Stop) as c:
            oc.find_target(n, "STICK-B", self.m, "stick")
        self.assertEqual(c.exception.code, oc.E_TARGET)

    def test_sizes(self):
        small = disk("/dev/sdd", "M2-TWO", size=20 * GiB)
        used = {"/": 30 * GiB, "/boot": 300 * MiB, "/boot/efi": 10 * MiB}
        with self.assertRaises(oc.Stop) as c:
            oc.check_sizes(self.m, self.n, EMPTY_STICK, small,
                           {"boot": "empty", "root": "empty"}, used)
        self.assertEqual(c.exception.code, oc.E_TARGET)
        big = disk("/dev/sdd", "M2-TWO", size=500 * GiB)
        oc.check_sizes(self.m, self.n, EMPTY_STICK, big,
                       {"boot": "empty", "root": "empty"}, used)


class TestIdentity(unittest.TestCase):
    def setUp(self):
        self.n = nodes(MAIN_ROOT, MAIN_STICK, copy_stick(), copy_disk())
        self.m = oc.layout(self.n, MOUNTS, ["/dev/sda5"], FSTAB)
        sb_stick, sb_disk = self.n["/dev/sdc"], self.n["/dev/sdd"]
        self.sb = {"root": oc.by_label(self.n, sb_disk, "ext4", oc.L_ROOT),
                   "swap": oc.by_label(self.n, sb_disk, "swap", oc.L_SWAP),
                   "boot": oc.by_label(self.n, sb_stick, "ext4", oc.L_BOOT),
                   "esp": oc.by_label(self.n, sb_stick, "vfat", oc.L_ESP)}

    FSTAB_TEXT = (
        "# /etc/fstab\n"
        "UUID=root-uuid / ext4 errors=remount-ro 0 1\n"
        "UUID=swap-uuid none swap sw 0 0\n"
        "UUID=boot-uuid /boot ext4 defaults,noatime 0 2\n"
        "UUID=7E3E-435B /boot/efi vfat umask=0077 0 1\n"
        "# >>> [openmediavault]\n"
        "/dev/disk/by-uuid/data-1 /srv/dev-disk-by-uuid-data-1 ext4 defaults 0 2\n"
        "# <<< [openmediavault]\n")

    def test_fstab_rewritten(self):
        idmap = oc.identity_map(self.m, self.sb)
        out = oc.rewrite_fstab(self.FSTAB_TEXT, idmap,
                               oc.main_ids(self.m, self.n))
        self.assertIn("UUID=sb-root-uuid / ext4", out)
        self.assertIn("UUID=sb-swap-uuid none swap", out)
        self.assertIn("UUID=sb-boot-uuid /boot ext4", out)
        self.assertIn("UUID=AAAA-BBBB /boot/efi vfat", out)
        self.assertIn("/srv/dev-disk-by-uuid-data-1", out)
        for old in ("root-uuid /", "UUID=boot-uuid", "7E3E-435B"):
            self.assertNotIn("UUID=" + old if not old.startswith("UUID")
                             else old, out)
        self.assertEqual(oc.check_fstab(out, self.sb), [])

    def test_unmapped_main_line_commented(self):
        sb = dict(self.sb, swap=None)
        idmap = oc.identity_map(self.m, sb)
        out = oc.rewrite_fstab(self.FSTAB_TEXT, idmap,
                               oc.main_ids(self.m, self.n))
        self.assertIn("# os-clone: no standby device for this line: "
                      "UUID=swap-uuid", out)

    def test_labels_and_partuuids(self):
        text = ("PARTUUID=11111111-01 / ext4 defaults 0 1\n"
                "LABEL=omvboot-a /boot ext4 defaults 0 2\n"
                "PARTUUID=79577cfa-01 /boot/efi vfat umask=0077 0 1\n")
        out = oc.rewrite_fstab(text, oc.identity_map(self.m, self.sb),
                               oc.main_ids(self.m, self.n))
        self.assertIn("PARTUUID=p-2 /", out)
        self.assertIn("LABEL=%s /boot" % oc.L_BOOT, out)
        self.assertIn("PARTUUID=0badcafe-01 /boot/efi", out)
        self.assertEqual(oc.check_fstab(out, self.sb), [])

    def test_check_fstab_catches_main(self):
        self.assertTrue(oc.check_fstab(self.FSTAB_TEXT, self.sb))

    def test_resume_and_grub(self):
        idmap = oc.identity_map(self.m, self.sb)
        self.assertEqual(oc.replace_ids("RESUME=UUID=swap-uuid\n", idmap),
                         "RESUME=UUID=sb-swap-uuid\n")

    def test_resume_option(self):
        self.assertEqual(oc.resume_option({"swap": {"uuid": "sb-swap"}}),
                         "resume=UUID=sb-swap")
        self.assertEqual(oc.resume_option({"swap": None}), "noresume")

    def test_marker_reaches_the_recovery_entry(self):
        # Debian's GRUB adds GRUB_CMDLINE_LINUX_DEFAULT to the normal
        # entry only; GRUB_CMDLINE_LINUX goes to the recovery entry too.
        with tempfile.TemporaryDirectory() as t:
            old, oc.TARGET = oc.TARGET, t
            old_point, oc.point_at = oc.point_at, lambda *a: None
            try:
                oc.fix_copy(self.m, self.sb, self.n, 0)
                with open(t + oc.GRUB_CFG) as f:
                    cfg = f.read()
            finally:
                oc.TARGET, oc.point_at = old, old_point
        self.assertIn('GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX %s '
                      'resume=UUID=sb-swap-uuid"' % oc.MARKER, cfg)
        self.assertNotIn("GRUB_CMDLINE_LINUX_DEFAULT", cfg)

    def _fix_copy(self, t, badge):
        old = oc.TARGET, oc.point_at, oc.BADGE_SRC
        oc.TARGET, oc.point_at = t + "/c", lambda *a: None
        oc.BADGE_SRC = t + "/badge.png"
        if badge is not None:
            with open(oc.BADGE_SRC, "wb") as f:
                f.write(badge)
        os.makedirs(t + "/c/boot/efi")
        try:
            oc.fix_copy(self.m, self.sb, self.n, 0)
        finally:
            oc.TARGET, oc.point_at, oc.BADGE_SRC = old

    def test_standby_esp_gets_the_badge(self):
        with tempfile.TemporaryDirectory() as t:
            self._fix_copy(t, b"\x89PNG badge")
            with open(t + "/c" + oc.ESP_BADGE, "rb") as f:
                self.assertEqual(f.read(), b"\x89PNG badge")

    def test_no_badge_without_the_picture(self):
        with tempfile.TemporaryDirectory() as t:
            self._fix_copy(t, None)
            self.assertFalse(os.path.exists(t + "/c" + oc.ESP_BADGE))

    def test_verify_copy(self):
        with tempfile.TemporaryDirectory() as t:
            old = oc.TARGET
            oc.TARGET = t
            try:
                os.makedirs(t + "/boot/efi/EFI/BOOT")
                os.makedirs(t + "/boot/efi/EFI/debian")
                open(t + "/boot/efi/EFI/BOOT/BOOTX64.EFI", "w").close()
                open(t + "/boot/efi/EFI/debian/grubx64.efi", "w").close()
                fstab = oc.rewrite_fstab(
                    self.FSTAB_TEXT, oc.identity_map(self.m, self.sb),
                    oc.main_ids(self.m, self.n))
                good = ("search --fs-uuid --set=root sb-boot-uuid\n"
                        "linux /vmlinuz root=UUID=sb-root-uuid ro quiet "
                        "os_clone=standby\n")
                self.assertEqual(oc.verify_copy(self.m, self.sb, good, fstab),
                                 [])
                bad = good.replace("sb-boot-uuid", "boot-uuid")
                self.assertTrue(oc.verify_copy(self.m, self.sb, bad, fstab))
                nomark = good.replace(" os_clone=standby", "")
                self.assertTrue(oc.verify_copy(self.m, self.sb, nomark, fstab))
                if (self.m.get("swap") or {}).get("uuid"):
                    oldswap = good.replace(
                        "os_clone=standby", "os_clone=standby resume=UUID=%s"
                        % self.m["swap"]["uuid"])
                    self.assertTrue(any("swap" in p for p in oc.verify_copy(
                        self.m, self.sb, oldswap, fstab)))
            finally:
                oc.TARGET = old


SINGLE = disk("/dev/sda", "PC-DISK", pttype="gpt", children=[
    part("/dev/sda1", 1, "vfat", None, "ESP-1", "pu-1", 512 * MiB,
         ["/boot/efi"]),
    part("/dev/sda2", 2, "ext4", None, "root-1", "pu-2", 200 * GiB, ["/"]),
    part("/dev/sda3", 3, "swap", None, "swap-1", "pu-3", 4 * GiB,
         ["[SWAP]"])])
SINGLE_MOUNTS = {"/": ("/dev/sda2", "ext4"), "/boot": (None, None),
                 "/boot/efi": ("/dev/sda1", "vfat")}
SINGLE_FSTAB = [("UUID=root-1", "/", "ext4"), ("UUID=ESP-1", "/boot/efi",
                                                "vfat")]


def single_copy(name="/dev/sdb", serial="PC-SPARE", swap=True):
    kids = [part(name + "1", 1, "vfat", oc.L_ESP, "SB-ESP", "sp-1",
                 512 * MiB),
            part(name + "3", 3, "ext4", oc.L_ROOT, "sb-root", "sp-3",
                 200 * GiB)]
    if swap:
        kids.insert(1, part(name + "2", 2, "swap", oc.L_SWAP, "sb-swap",
                            "sp-2", 4 * GiB))
    return disk(name, serial, kids, pttype="gpt")


class TestSingleLayout(unittest.TestCase):
    def test_layout(self):
        n = nodes(SINGLE)
        m = oc.layout(n, SINGLE_MOUNTS, ["/dev/sda3"], SINGLE_FSTAB)
        self.assertEqual(m["kind"], "single")
        self.assertIsNone(m["boot"])
        self.assertIsNone(m["boot_disk"])
        self.assertEqual(m["swap"]["name"], "/dev/sda3")

    def test_esp_elsewhere_without_boot_refused(self):
        n = nodes(MAIN_ROOT, MAIN_STICK)
        mounts = dict(MOUNTS, **{"/boot": (None, None)})
        with self.assertRaises(oc.Stop) as c:
            oc.layout(n, mounts, [], FSTAB)
        self.assertEqual(c.exception.code, oc.E_LAYOUT)

    def test_separate_boot_on_system_disk_refused(self):
        d = dict(SINGLE, children=SINGLE["children"] + [
            part("/dev/sda4", 4, "ext4", None, "b", "pu-4", GiB, ["/boot"])])
        mounts = dict(SINGLE_MOUNTS, **{"/boot": ("/dev/sda4", "ext4")})
        with self.assertRaises(oc.Stop) as c:
            oc.layout(nodes(d), mounts, [], SINGLE_FSTAB +
                      [("UUID=b", "/boot", "ext4")])
        self.assertEqual(c.exception.code, oc.E_LAYOUT)

    def test_classify(self):
        n = nodes(single_copy(), single_copy("/dev/sdc", "X", swap=False))
        self.assertEqual(oc.classify(n, "/dev/sdb", "single"), "copy")
        self.assertEqual(oc.classify(n, "/dev/sdc", "single"), "copy")
        # A split-layout root copy has no ESP: not a single-layout copy.
        n = nodes(copy_disk())
        self.assertNotEqual(oc.classify(n, "/dev/sdd", "single"), "copy")
        # And the other way round.
        n = nodes(single_copy())
        self.assertNotEqual(oc.classify(n, "/dev/sdb", "root"), "copy")

    def test_fstab_and_booted_from_standby(self):
        n = nodes(SINGLE, single_copy())
        m = oc.layout(n, SINGLE_MOUNTS, ["/dev/sda3"], SINGLE_FSTAB)
        sb = {"root": n["/dev/sdb3"], "swap": n["/dev/sdb2"],
              "esp": n["/dev/sdb1"], "boot": None}
        text = ("UUID=root-1 / ext4 defaults 0 1\n"
                "UUID=ESP-1 /boot/efi vfat umask=0077 0 1\n"
                "UUID=swap-1 none swap sw 0 0\n")
        out = oc.rewrite_fstab(text, oc.identity_map(m, sb),
                               oc.main_ids(m, n))
        self.assertIn("UUID=sb-root /", out)
        self.assertIn("UUID=SB-ESP /boot/efi", out)
        self.assertIn("UUID=sb-swap none", out)
        self.assertEqual(oc.check_fstab(out, sb), [])
        s = dict(SETTINGS, boot_serial="")
        self.assertFalse(oc.booted_from_standby(m, s, ""))
        self.assertTrue(oc.booted_from_standby(
            m, dict(s, root_serial="PC-DISK"), ""))

    def test_gpt_boot_entry(self):
        path = "HD(1,GPT,0b5e1c2a-0000-4000-8000-00000000abcd,0x800,0x100000)"
        esp = {"partuuid": "0B5E1C2A-0000-4000-8000-00000000ABCD"}
        self.assertTrue(oc.entry_points_at(path, {}, esp))
        self.assertFalse(oc.entry_points_at(path, {}, {"partuuid": "x"}))
        mbr = "HD(1,MBR,0x79577cfa,0x800,0x100000)"
        self.assertTrue(oc.entry_points_at(mbr, {"ptuuid": "79577cfa"}, {}))


EFI = """BootCurrent: 0000
Timeout: 1 seconds
BootOrder: 0000,0002,0001
Boot0000* OMV main (stick A)\tHD(1,MBR,0x79577cfa,0x800,0x100000)/\\EFI\\debian\\grubx64.efi
Boot0001* UEFI: Built-in EFI Shell\tVenMedia(5023b95c-db26-429b-a648-bd47664c8012)
Boot0002* UEFI: KingstonDataTraveler 3.0PMAP, Partition 1\tPciRoot(0x0)/USB(0xd,0x0)/HD(1,MBR,0x79577cfa,0x800,0x100000)
"""


class TestBootEntries(unittest.TestCase):
    def test_parse(self):
        info = oc.parse_efibootmgr(EFI)
        self.assertEqual(info["current"], "0000")
        self.assertEqual(info["order"], ["0000", "0002", "0001"])
        self.assertEqual(info["entries"]["0000"][0], "OMV main (stick A)")
        self.assertEqual(oc.entry_disk_signature(info["entries"]["0000"][1]),
                         0x79577cfa)

    def test_new_entry_goes_after_current(self):
        self.assertEqual(oc.new_order(["0003", "0000", "0002"], "0000",
                                      "0003"), ["0000", "0003", "0002"])
        self.assertEqual(oc.new_order(["0003", "0005"], None, "0003"),
                         ["0005", "0003"])
        self.assertEqual(oc.new_order(["0003"], None, "0003"), ["0003"])


class FakeFirmware:
    """efibootmgr -v and -o against a boot order kept in memory."""
    PATHS = {"A": "HD(1,MBR,0xa040a7ed,0x800,0x100000)/File(\\EFI\\debian\\grubx64.efi)",
             "B": "HD(1,MBR,0x314b8645,0x800,0x100000)/File(\\EFI\\debian\\grubx64.efi)",
             "C": "HD(1,MBR,0x5ca1ab1e,0x800,0x100000)/File(\\EFI\\debian\\grubx64.efi)",
             "gone": "VenHw(99e275e7-75a0-4b37-a2e6-c5385e6c00cb)",
             "legacy": "BBS(HD,,0x0)0000424f"}
    DISKS = {"sdk": "A", "sdi": "B", "sdn": "C"}

    def __init__(self, order, entries):
        self.order, self.entries, self.calls = order, entries, []

    def run(self, cmd, capture=False, **kw):
        self.calls.append(cmd)
        if "-B" in cmd:
            n = cmd[cmd.index("-b") + 1]
            del self.entries[n]
            self.order = [x for x in self.order if x != n]
        if "-c" in cmd:
            n = "%04X" % (max(int(x, 16) for x in self.entries) + 1)
            self.entries[n] = (cmd[cmd.index("-L") + 1],
                               self.DISKS[cmd[cmd.index("-d") + 1]])
            self.order = [n] + self.order
        if "-o" in cmd:
            self.order = cmd[cmd.index("-o") + 1].split(",")
        text = "BootCurrent: 0005\nBootOrder: %s\n" % ",".join(self.order)
        for n, (label, where) in self.entries.items():
            text += "Boot%s* %s\t%s\n" % (n, label, self.PATHS[where])
        return unittest.mock.Mock(stdout=text, returncode=0)


class TestEnsureEntry(unittest.TestCase):
    S = {"nvram": True, "label": "OMV standby"}
    SDN = {"name": "sdn", "ptuuid": "5ca1ab1e"}
    SDK = {"name": "sdk", "ptuuid": "a040a7ed"}

    def go(self, entries, order=None):
        fw = FakeFirmware(order or sorted(entries), dict(entries))
        with unittest.mock.patch.object(oc, "run", fw.run), \
                unittest.mock.patch.object(oc, "say"):
            result = oc.ensure_entry(self.S, self.SDN, {"partuuid": ""},
                                     self.SDK, {"partuuid": ""})
        return result, fw

    def test_entry_for_this_standby_is_kept(self):
        (warnings, created), fw = self.go({"0005": ("OMV main", "A"),
                                           "0003": ("OMV standby", "C")})
        self.assertEqual((warnings, created), ([], None))
        self.assertFalse(any("-B" in c or "-c" in c for c in fw.calls))

    def test_entry_for_earlier_standby_is_replaced(self):
        (warnings, created), fw = self.go({"0005": ("OMV main", "A"),
                                           "0003": ("OMV standby", "B"),
                                           "0004": ("OMV standby", "gone")})
        self.assertEqual(warnings, [])
        self.assertNotIn("0003", fw.entries)
        self.assertNotIn("0004", fw.entries)
        self.assertEqual(fw.entries[created], ("OMV standby", "C"))

    def test_main_and_current_entries_are_never_removed(self):
        # The standby's name on the main system's entry, or on the entry
        # the system started from (BootCurrent 0005): warn, delete nothing.
        for entries in ({"0005": ("OMV main", "A"),
                         "0003": ("OMV standby", "A")},
                        {"0005": ("OMV standby", "B")}):
            (warnings, created), fw = self.go(entries)
            self.assertTrue(warnings, entries)
            self.assertIsNone(created)
            self.assertEqual(fw.entries, entries)
            self.assertFalse(any("-B" in c or "-c" in c for c in fw.calls))


class TestTrim(unittest.TestCase):
    def go(self, split, mounted, codes=None, error=None):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd[1])
            if error:
                raise error
            return unittest.mock.Mock(returncode=(codes or {}).get(cmd[1], 0))
        with unittest.mock.patch.object(oc.os.path, "ismount",
                                        side_effect=lambda p: p in mounted), \
                unittest.mock.patch.object(oc.subprocess, "run", run), \
                unittest.mock.patch.object(oc, "say"):
            return oc.trim_standby(split), calls

    def test_trims_the_standby_mounts_only(self):
        t = oc.TARGET
        trimmed, calls = self.go(False, {t, t + "/boot/efi"})
        self.assertEqual(calls, [t, t + "/boot/efi"])
        self.assertEqual(trimmed, calls)
        trimmed, calls = self.go(True, {t, t + "/boot", t + "/boot/efi"})
        self.assertEqual(calls, [t, t + "/boot", t + "/boot/efi"])
        self.assertTrue(all(c.startswith(t) for c in calls))

    def test_no_trim_support_is_not_an_error(self):
        t = oc.TARGET
        trimmed, _ = self.go(False, {t, t + "/boot/efi"},
                             codes={t: 1, t + "/boot/efi": 1})
        self.assertEqual(trimmed, [])
        trimmed, _ = self.go(False, {t}, error=FileNotFoundError("fstrim"))
        self.assertEqual(trimmed, [])

    def test_copy_trims_before_unmounting(self):
        src = inspect.getsource(oc.clone)
        self.assertLess(src.index("trim_standby("), src.index("m.release()"))


class TestPlatform(unittest.TestCase):
    def test_x86_uefi_only(self):
        self.assertEqual(oc.platform_problem("x86_64", True), "")
        self.assertEqual(oc.platform_problem("amd64", True), "")
        self.assertIn("aarch64", oc.platform_problem("aarch64", True))
        self.assertIn("BIOS", oc.platform_problem("x86_64", False))


class TestBootOrder(unittest.TestCase):
    S = {"nvram": True, "label": "OMV standby"}
    NODES = {"sdk": {"name": "sdk", "ptuuid": "a040a7ed"},
             "sdi": {"name": "sdi", "ptuuid": "314b8645"}}
    ENTRIES = {"0005": ("OMV main", "A"), "0003": ("OMV standby", "B"),
               "0006": ("KingstonDataTraveler 3.0PMAP", "legacy"),
               "0001": ("USB DISK MODULE PMAP", "legacy")}

    def go(self, order, entries=None, repair=False, standby=True):
        fw = FakeFirmware(order, dict(entries or self.ENTRIES))
        main = {"esp": {"disk": "sdk", "partuuid": ""}}
        found = (self.NODES, main, {"esp": {"partuuid": ""}} if standby
                 else None, self.NODES["sdi"] if standby else None)
        with unittest.mock.patch.object(oc, "main_and_standby",
                                        return_value=found), \
                unittest.mock.patch.object(oc, "run", fw.run), \
                unittest.mock.patch.object(oc, "say"):
            try:
                result = oc.boot_order(self.S, {}, repair)
            except oc.Stop as e:
                result = (e.code, e.message)
        return result, fw

    def test_right_order(self):
        (code, msg), fw = self.go(["0005", "0003", "0006", "0001"])
        self.assertEqual(code, 0)
        self.assertIn("then the standby", msg)
        self.assertFalse(any("-o" in c for c in fw.calls))

    def test_main_moved_last_while_missing(self):
        order = ["0003", "0006", "0001", "0005"]
        (code, msg), fw = self.go(order)
        self.assertEqual(code, oc.E_CHECK)
        self.assertIn("not first", msg)
        self.assertEqual(fw.order, order)               # only checked
        (code, msg), fw = self.go(order, repair=True)
        self.assertEqual(code, 0)
        self.assertEqual(fw.order, ["0005", "0003", "0006", "0001"])

    def test_legacy_entry_put_first(self):
        (code, _), fw = self.go(["0006", "0005", "0003", "0001"], repair=True)
        self.assertEqual(fw.order, ["0005", "0003", "0006", "0001"])

    def test_standby_not_second(self):
        (code, msg), _ = self.go(["0005", "0006", "0003"])
        self.assertEqual(code, oc.E_CHECK)
        self.assertIn("right after", msg)

    def test_main_entry_rewritten_by_firmware(self):
        entries = dict(self.ENTRIES, **{"0005": ("OMV main", "gone")})

        def make(esp_disk, esp):
            fw.entries["0007"] = ("OMV main", "A")
            return [], "0007"
        fw = None
        with unittest.mock.patch.object(oc, "ensure_main_entry",
                                        side_effect=lambda d, e: make(d, e)):
            (code, msg), fw0 = self.go(["0003", "0006", "0005"], entries)
            self.assertEqual(code, oc.E_CHECK)
            self.assertIn("no entry", msg)
            fw = FakeFirmware(["0003", "0006", "0005"], dict(entries))
            main = {"esp": {"disk": "sdk", "partuuid": ""}}
            with unittest.mock.patch.object(
                    oc, "main_and_standby",
                    return_value=(self.NODES, main, {"esp": {}},
                                  self.NODES["sdi"])), \
                    unittest.mock.patch.object(oc, "run", fw.run), \
                    unittest.mock.patch.object(oc, "say"):
                code, msg = oc.boot_order(self.S, {}, True)
        self.assertEqual(code, 0)
        self.assertEqual(fw.order[:2], ["0007", "0003"])

    def test_new_standby_disk_replaces_old_entry(self):
        # The standby disk was replaced: 0003 still starts the old one.
        nodes = dict(self.NODES, sdn={"name": "sdn", "ptuuid": "5ca1ab1e"})
        fw = FakeFirmware(["0005", "0003", "0006"], dict(self.ENTRIES))
        main = {"esp": {"disk": "sdk", "partuuid": ""}}
        with unittest.mock.patch.object(
                oc, "main_and_standby",
                return_value=(nodes, main, {"esp": {"partuuid": ""}},
                              nodes["sdn"])), \
                unittest.mock.patch.object(oc, "run", fw.run), \
                unittest.mock.patch.object(oc, "say"):
            with self.assertRaises(oc.Stop) as c:
                oc.boot_order(self.S, {}, False)
            self.assertIn("no entry", c.exception.message)
            self.assertIn("0003", fw.entries)           # only checked
            code, msg = oc.boot_order(self.S, {}, True)
        self.assertEqual(code, 0)
        self.assertNotIn("0003", fw.entries)
        new = [n for n, (label, where) in fw.entries.items()
               if label == "OMV standby"]
        self.assertEqual(len(new), 1)
        self.assertEqual(fw.entries[new[0]][1], "C")
        self.assertEqual(fw.order[:2], ["0005", new[0]])

    def test_no_standby_only_main_checked(self):
        (code, msg), _ = self.go(["0005", "0006"], standby=False)
        self.assertEqual(code, 0)
        self.assertNotIn("standby", msg)

    def test_nvram_off_leaves_standby_alone(self):
        old = self.S
        self.S = dict(old, nvram=False)
        try:
            (code, _), _ = self.go(["0005", "0006", "0003"])
        finally:
            self.S = old
        self.assertEqual(code, 0)


class TestSettings(unittest.TestCase):
    def write(self, text):
        f = tempfile.NamedTemporaryFile("w", delete=False)
        f.write(text)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_read(self):
        p = self.write('# c\nSTANDBY_BOOT_SERIAL="A B"\n'
                       'STANDBY_ROOT_SERIAL=XYZ  # note\nNVRAM="no"\n')
        s = oc.settings(oc.read_conf(p))
        self.assertEqual(s["boot_serial"], "A B")
        self.assertEqual(s["root_serial"], "XYZ")
        self.assertFalse(s["nvram"])
        self.assertEqual(s["hold_days"], 2.0)

    def test_code_is_not_run(self):
        p = self.write('STANDBY_BOOT_SERIAL="$(reboot)"\nX=`id`\n')
        self.assertEqual(oc.read_conf(p),
                         {"STANDBY_BOOT_SERIAL": "$(reboot)", "X": "`id`"})
        with self.assertRaises(oc.Stop):
            oc.read_conf(self.write("echo hi\n"))

    def test_same_disk_refused(self):
        p = self.write('STANDBY_BOOT_SERIAL="A"\nSTANDBY_ROOT_SERIAL="A"\n')
        with self.assertRaises(oc.Stop) as c:
            oc.settings(oc.read_conf(p))
        self.assertEqual(c.exception.code, oc.E_USAGE)

    def test_excludes(self):
        p = self.write("# c\n/srv/cache/\n/var/lib/docker\n")
        self.assertEqual(oc.read_excludes(p), ["/srv/cache", "/var/lib/docker"])
        for bad in ("relative\n", "/a/../etc\n", "/\n", "/a;rm\n"):
            with self.assertRaises(oc.Stop):
                oc.read_excludes(self.write(bad))


class TestLabelsAndTestHooks(unittest.TestCase):
    def test_label_lengths(self):
        # vfat 11, ext4 16, swap read back as 15 at most by blkid
        self.assertLessEqual(len(oc.L_ESP), 11)
        self.assertLessEqual(len(oc.L_BOOT), 16)
        self.assertLessEqual(len(oc.L_ROOT), 16)
        self.assertLessEqual(len(oc.L_SWAP), 15)

    def test_test_serials_only_touch_loop_devices(self):
        loop = {"name": "/dev/loop3", "kname": "/dev/loop3", "pkname": None,
                "type": "loop", "size": GiB, "serial": None}
        n = nodes(dict(MAIN_ROOT), loop)
        oc.loop_serials(n, "/dev/sda=EVIL,/dev/loop3=FAKE")
        self.assertEqual(n["/dev/sda"]["serial"], "M2-ONE")
        self.assertEqual(n["/dev/loop3"]["type"], "disk")
        self.assertEqual(n["/dev/loop3"]["serial"], "FAKE")


class TestStarted(unittest.TestCase):
    def test_started_since_copy(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(oc.started_since_copy(t))
            os.makedirs(t + "/var/lib/os-clone")
            with open(t + oc.STARTED, "w") as f:
                f.write("1796000000\n")
            self.assertEqual(oc.started_since_copy(t), 1796000000)
            with open(t + oc.STARTED, "w") as f:
                f.write("garbage")
            self.assertEqual(oc.started_since_copy(t), 0)

    def test_mark_is_not_copied_from_main(self):
        self.assertIn("/var/lib/os-clone/*", oc.ROOT_EXCLUDES)


class TestLock(unittest.TestCase):
    """Only root may open the lock: flock needs no write access, so a lock
    file other users can open is one they can hold, stopping every run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = oc.LOCK_DIR, oc.LOCK
        oc.LOCK_DIR = os.path.join(self.tmp.name, "os-clone-lock")
        oc.LOCK = oc.LOCK_DIR + "/lock"

    def tearDown(self):
        oc.LOCK_DIR, oc.LOCK = self.old
        self.tmp.cleanup()

    def modes(self):
        return (os.stat(oc.LOCK_DIR).st_mode & 0o777,
                os.stat(oc.LOCK).st_mode & 0o777)

    def test_made_for_root_alone(self):
        import fcntl
        with oc.open_lock() as f:
            self.assertEqual(self.modes(), (0o700, 0o600))
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with oc.open_lock() as g:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(g, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_loose_modes_are_closed(self):
        os.mkdir(oc.LOCK_DIR, 0o755)
        os.chmod(oc.LOCK_DIR, 0o755)
        with open(oc.LOCK, "w"):
            pass
        os.chmod(oc.LOCK, 0o644)
        oc.open_lock().close()
        self.assertEqual(self.modes(), (0o700, 0o600))

    def test_directory_of_another_user_is_refused(self):
        os.mkdir(oc.LOCK_DIR, 0o700)
        with unittest.mock.patch.object(oc.os, "geteuid",
                                        return_value=os.geteuid() + 1):
            with self.assertRaises(oc.Stop):
                oc.open_lock()
        self.assertFalse(os.path.exists(oc.LOCK))


class TestPackagingFiles(unittest.TestCase):
    def test_script_executable(self):
        self.assertTrue(os.access(os.path.join(HERE, "..", "..", "usr", "sbin",
                                               "os-clone"), os.X_OK))

    def test_own_files_never_copied_from_main(self):
        for f in oc.OWN_FILES:
            self.assertIn(f, oc.ROOT_EXCLUDES)


class TestSettledCopies(unittest.TestCase):
    """SCHEDULED_COPY="settled": copy a change once the system has stayed
    the same for SETTLE_DAYS."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = self.tmp.name
        for d in ("etc/openmediavault", "var/lib/dpkg", "var/log", "boot",
                  "root/.cache", "opt/app", "home", "state"):
            os.makedirs(os.path.join(r, d))
        self.write("etc/openmediavault/config.xml", "<config/>")
        self.write("var/lib/dpkg/status", "Package: a\n")
        self.write("boot/vmlinuz-1", "k")
        self.write("opt/app/compose.yml", "services: {}")
        self.s = dict(SETTINGS, scheduled_copy="settled", settle_days=2.0)
        self.old = oc.FINGERPRINT, oc.CHANGES
        oc.FINGERPRINT = os.path.join(r, "state", "fingerprint")
        oc.CHANGES = os.path.join(r, "state", "changes.json")

    def tearDown(self):
        oc.FINGERPRINT, oc.CHANGES = self.old
        self.tmp.cleanup()

    def write(self, rel, text, mtime=None):
        path = os.path.join(self.root, rel)
        with open(path, "w") as f:
            f.write(text)
        if mtime:
            os.utime(path, (mtime, mtime))

    def fp(self, s=None, excludes=()):
        return oc.fingerprint(s or self.s, list(excludes), root=self.root)[0]

    def save(self, when=1000):
        d, a = oc.fingerprint(self.s, [], root=self.root)
        oc.write_json_file(oc.FINGERPRINT, {"digest": d, "areas": a,
                                            "copied": when})

    def track(self, now):
        d, a = oc.fingerprint(self.s, [], root=self.root)
        return oc.track_changes(oc.read_fingerprint(), d, a, now)

    # -- the fingerprint ---------------------------------------------------

    def test_same_system_same_fingerprint(self):
        self.assertEqual(self.fp(), self.fp())

    def test_settings_packages_and_boot_files_count(self):
        for rel, text in (("etc/openmediavault/config.xml", "<config>x"),
                          ("var/lib/dpkg/status", "Package: b\n"),
                          ("boot/initrd.img-1", "i"),
                          ("opt/app/compose.yml", "services: {web: {}}")):
            before = self.fp()
            self.write(rel, text)
            self.assertNotEqual(before, self.fp(), rel)

    def test_etc_counts_contents_not_times(self):
        before = self.fp()
        self.write("etc/openmediavault/config.xml", "<config/>",
                   mtime=1700000000)
        self.assertEqual(before, self.fp())

    def test_logs_history_and_caches_do_not_count(self):
        before = self.fp()
        self.write("var/log/syslog", "noise")
        self.write("root/.bash_history", "ls")
        self.write("root/.cache/pip", "x")
        self.assertEqual(before, self.fp())

    def test_left_out_folders_do_not_count_but_the_list_does(self):
        before = self.fp(excludes=["/opt/app"])
        self.write("opt/app/compose.yml", "changed")
        self.assertEqual(before, self.fp(excludes=["/opt/app"]))
        self.assertNotEqual(before, self.fp(excludes=[]))

    def test_a_new_standby_counts(self):
        self.assertNotEqual(self.fp(), self.fp(dict(self.s,
                                                    root_serial="OTHER")))

    # -- tracking changes --------------------------------------------------

    def test_nothing_waits_before_the_first_fingerprint(self):
        self.write("etc/openmediavault/config.xml", "<config>x")
        self.assertIsNone(self.track(2000))
        self.assertFalse(os.path.exists(oc.CHANGES))
        self.assertEqual(oc.plan(self.s, "timer", {"root": "copy"}, None,
                                 None, 2000), "copy")

    def test_no_change_since_the_copy(self):
        self.save()
        self.assertIsNone(self.track(2000))
        self.assertFalse(os.path.exists(oc.CHANGES))

    def test_a_change_is_noted_once_with_its_area(self):
        self.save()
        self.write("etc/openmediavault/config.xml", "<config>x")
        ch = self.track(2000)
        self.assertEqual(ch["since"], 2000)
        self.assertEqual(ch["areas"], ["/etc"])
        self.assertEqual(self.track(9000)["since"], 2000)   # same change

    def test_a_new_change_restarts_the_count(self):
        self.save()
        self.write("etc/openmediavault/config.xml", "<config>x")
        self.track(2000)
        self.write("opt/app/compose.yml", "services: {web: {}}")
        ch = self.track(5000)
        self.assertEqual(ch["since"], 5000)
        self.assertEqual(ch["areas"], ["/etc", "/opt"])

    def test_undoing_a_change_clears_it(self):
        self.save()
        self.write("etc/openmediavault/config.xml", "<config>x")
        self.track(2000)
        self.write("etc/openmediavault/config.xml", "<config/>")
        self.assertIsNone(self.track(3000))
        self.assertFalse(os.path.exists(oc.CHANGES))

    # -- the decision ------------------------------------------------------

    def test_plan(self):
        copy, D = {"root": "copy"}, 86400
        saved = {"digest": "a"}
        ch = {"since": 0}
        for trigger in ("timer", "apt"):
            self.assertEqual(oc.plan(self.s, trigger, copy, saved, None, D),
                             "unchanged")
            self.assertEqual(oc.plan(self.s, trigger, copy, saved, ch, D),
                             "waiting")
            self.assertEqual(oc.plan(self.s, trigger, copy, saved, ch, 2 * D),
                             "copy")
        # Copy now, Every time, no saved fingerprint, an empty standby.
        self.assertEqual(oc.plan(self.s, "manual", copy, saved, ch, D), "copy")
        self.assertEqual(oc.plan(dict(self.s, scheduled_copy="always"),
                                 "timer", copy, saved, None, D), "copy")
        self.assertEqual(oc.plan(self.s, "timer", copy, None, ch, D), "copy")
        self.assertEqual(oc.plan(self.s, "apt", {"root": "empty"}, saved, ch,
                                 D), "copy")

    def test_the_first_change_is_kept(self):
        self.save()
        self.write("etc/openmediavault/config.xml", "<config>x")
        self.assertEqual(self.track(2000)["first"], 2000)
        self.write("opt/app/compose.yml", "services: {web: {}}")
        ch = self.track(5000)
        self.assertEqual((ch["since"], ch["first"]), (5000, 2000))
        # A changes.json from before 8.0.4 has no "first": use "since".
        oc.write_json_file(oc.CHANGES, {"fingerprint": "old", "since": 3000,
                                        "areas": ["/etc"]})
        self.assertEqual(self.track(6000)["first"], 3000)

    def test_forget_clears_both_files(self):
        self.save()
        self.write("etc/openmediavault/config.xml", "<config>x")
        self.track(2000)
        oc.forget_fingerprint()
        self.assertIsNone(oc.read_fingerprint())
        self.assertFalse(os.path.exists(oc.CHANGES))

    def test_settings(self):
        base = {"STANDBY_ROOT_SERIAL": "X"}
        st = oc.settings(base)
        self.assertEqual((st["scheduled_copy"], st["settle_days"]),
                         ("always", 2.0))
        st = oc.settings(dict(base, SCHEDULED_COPY="settled",
                              SETTLE_DAYS="3"))
        self.assertEqual((st["scheduled_copy"], st["settle_days"]),
                         ("settled", 3.0))
        for bad in ({"SCHEDULED_COPY": "changed"}, {"SETTLE_DAYS": "x"},
                    {"SETTLE_DAYS": "-1"}):
            with self.assertRaises(oc.Stop):
                oc.settings(dict(base, **bad))


class TestReverse(unittest.TestCase):
    """--reverse: rebuild the main system from the standby."""

    def setUp(self):
        # Running from the standby: / on M2-TWO, /boot and ESP on STICK-B.
        self.n = nodes(copy_stick(), copy_disk(), EMPTY_STICK_2,
                       disk("/dev/sdf", "NEW-ROOT"), OLD_QTS_AT_SDG, DATA,
                       MAIN_STICK_UNMOUNTED)
        for k in ("/dev/sdc1", "/dev/sdc2", "/dev/sdd2", "/dev/sdd1"):
            self.n[k]["mountpoints"] = {"/dev/sdc1": ["/boot/efi"],
                                        "/dev/sdc2": ["/boot"],
                                        "/dev/sdd2": ["/"],
                                        "/dev/sdd1": ["[SWAP]"]}[k]
        mounts = {"/": ("/dev/sdd2", "ext4"), "/boot": ("/dev/sdc2", "ext4"),
                  "/boot/efi": ("/dev/sdc1", "vfat")}
        fstab = [("UUID=sb-root-uuid", "/", "ext4"),
                 ("UUID=sb-boot-uuid", "/boot", "ext4"),
                 ("UUID=AAAA-BBBB", "/boot/efi", "vfat")]
        self.running = oc.layout(self.n, mounts, ["/dev/sdd1"], fstab)

    def test_running_is_the_standby(self):
        self.assertTrue(oc.booted_from_standby(self.running, SETTINGS, ""))

    def test_only_an_empty_disk(self):
        self.assertEqual(oc.reverse_state(self.n, "/dev/sdf", "root"),
                         "empty")
        self.assertEqual(oc.reverse_state(self.n, "/dev/sdh", "boot"),
                         "empty")

    def test_an_earlier_copy_is_refused(self):
        n = nodes(copy_disk("/dev/sdx", "OLD-COPY"))
        self.assertEqual(oc.classify(n, "/dev/sdx", "root"), "copy")
        self.assertIn("holds a standby copy",
                      oc.reverse_state(n, "/dev/sdx", "root"))

    def test_an_old_system_or_data_is_refused(self):
        self.assertIn("wipe it first",
                      oc.reverse_state(self.n, "/dev/sdg", "root"))
        self.assertIn("wipe it first",
                      oc.reverse_state(self.n, "/dev/sdb", "boot"))
        self.assertIn("zfs_member",
                      oc.reverse_state(self.n, "/dev/sde", "root"))

    def test_the_running_standby_is_refused(self):
        with self.assertRaises(oc.Stop) as c:
            oc.find_target(self.n, "M2-TWO", self.running, "disk",
                           "new main")
        self.assertEqual(c.exception.code, oc.E_TARGET)
        self.assertIn("new main", c.exception.message)

    def test_rebuilt_main_is_never_read_as_a_copy(self):
        lab = oc.MAIN_LABELS
        d = disk("/dev/sdx", "X", pttype="gpt", children=[
            part("/dev/sdx1", 1, "swap", lab["swap"], "a"),
            part("/dev/sdx2", 2, "ext4", lab["root"], "b")])
        s = disk("/dev/sdy", "Y", pttype="dos", children=[
            part("/dev/sdy1", 1, "vfat", lab["esp"], "c"),
            part("/dev/sdy2", 2, "ext4", lab["boot"], "d")])
        n = nodes(d, s)
        self.assertNotIn(oc.classify(n, "/dev/sdx", "root"),
                         ("empty", "copy"))
        self.assertNotIn(oc.classify(n, "/dev/sdy", "boot"),
                         ("empty", "copy"))
        for k in lab:
            self.assertNotEqual(lab[k], oc.STANDBY_LABELS[k])

    def test_main_label_lengths(self):
        self.assertLessEqual(len(oc.MAIN_LABELS["esp"]), 11)
        self.assertLessEqual(len(oc.MAIN_LABELS["boot"]), 16)
        self.assertLessEqual(len(oc.MAIN_LABELS["root"]), 16)
        self.assertLessEqual(len(oc.MAIN_LABELS["swap"]), 15)

    def test_main_entry_goes_first(self):
        self.assertEqual(oc.first_in_order(["0003", "0000", "0007"], "0007"),
                         ["0007", "0003", "0000"])
        self.assertEqual(oc.first_in_order([], "0007"), ["0007"])
        # A rebuild: the standby it runs from goes second.
        self.assertEqual(oc.first_in_order(
            ["0000", "0001", "0009", "0004"], "000A", "0009"),
            ["000A", "0009", "0000", "0001", "0004"])
        self.assertEqual(oc.first_in_order(["0003", "0007"], "0007", "0007"),
                         ["0007", "0003"])

    def _target(self):
        return {"root": {"name": "/dev/sdf2", "uuid": "new-root-uuid"},
                "boot": {"name": "/dev/sdh2", "uuid": "new-boot-uuid"},
                "esp": {"name": "/dev/sdh1", "uuid": "NEW1-ESP1"},
                "swap": None}

    def _tree(self, t, marker=False, stamp=False):
        os.makedirs(t + "/boot/efi/EFI/BOOT")
        os.makedirs(t + "/boot/efi/EFI/debian")
        for f in ("/boot/efi/EFI/BOOT/BOOTX64.EFI",
                  "/boot/efi/EFI/debian/grubx64.efi"):
            open(t + f, "w").close()
        if stamp:
            os.makedirs(t + "/etc/os-clone")
            open(t + oc.STAMP, "w").close()
        cfg = "linux /vmlinuz root=UUID=new-root-uuid ro quiet"
        return cfg + (" " + oc.MARKER if marker else "")

    def test_verify_new_main(self):
        fstab = ("UUID=new-root-uuid / ext4 defaults 0 1\n"
                 "UUID=new-boot-uuid /boot ext4 defaults 0 2\n"
                 "UUID=NEW1-ESP1 /boot/efi vfat umask=0077 0 1\n")
        with tempfile.TemporaryDirectory() as t:
            old, oc.TARGET = oc.TARGET, t
            try:
                good = self._tree(t)
                self.assertEqual(oc.verify_copy(self.running, self._target(),
                                                good, fstab, False), [])
                marked = good + " " + oc.MARKER
                self.assertTrue(any("marker" in p for p in oc.verify_copy(
                    self.running, self._target(), marked, fstab, False)))
                names_sb = good + " search sb-boot-uuid"
                self.assertTrue(any("standby /boot" in p for p in
                                    oc.verify_copy(self.running,
                                                   self._target(), names_sb,
                                                   fstab, False)))
                os.makedirs(t + "/etc/os-clone")
                open(t + oc.STAMP, "w").close()
                self.assertTrue(any(oc.STAMP in p for p in oc.verify_copy(
                    self.running, self._target(), good, fstab, False)))
            finally:
                oc.TARGET = old

    def _badge_src(self, t):
        src = tempfile.NamedTemporaryFile("w", suffix=".png", delete=False)
        src.write("standby badge")
        src.close()
        self.addCleanup(os.remove, src.name)
        old, oc.BADGE_SRC = oc.BADGE_SRC, src.name
        self.addCleanup(setattr, oc, "BADGE_SRC", old)

    def test_new_main_keeps_another_badge(self):
        # A boot manager's own badge (a RAID 1 tag, say) is not ours.
        with tempfile.TemporaryDirectory() as t:
            self._badge_src(t)
            old, oc.TARGET = oc.TARGET, t
            try:
                self._tree(t, stamp=False)
                os.makedirs(t + "/etc")
                with open(t + "/etc/fstab", "w") as f:
                    f.write("UUID=sb-root-uuid / ext4 defaults 0 1\n"
                            "UUID=sb-boot-uuid /boot ext4 defaults 0 2\n"
                            "UUID=AAAA-BBBB /boot/efi vfat umask=0077 0 1\n")
                with open(t + oc.ESP_BADGE, "w") as f:
                    f.write("raid1 badge")
                oc.fix_main(self.running, self._target(), self.n)
                self.assertTrue(os.path.exists(t + oc.ESP_BADGE))
                self.assertFalse(any(oc.ESP_BADGE in p for p in oc.verify_copy(
                    self.running, self._target(), "", "", False)))
                with open(t + oc.ESP_BADGE, "w") as f:
                    f.write("standby badge")
                self.assertTrue(any(oc.ESP_BADGE in p for p in oc.verify_copy(
                    self.running, self._target(), "", "", False)))
            finally:
                oc.TARGET = old

    def test_fix_main_points_at_new_disks_and_drops_standby_files(self):
        with tempfile.TemporaryDirectory() as t:
            self._badge_src(t)
            old, oc.TARGET = oc.TARGET, t
            try:
                self._tree(t, stamp=True)
                os.makedirs(t + "/var/lib/os-clone")
                open(t + oc.STARTED, "w").close()
                os.makedirs(t + "/etc/default/grub.d")
                with open(t + oc.GRUB_CFG, "w") as f:
                    f.write('GRUB_DISTRIBUTOR="OMV standby"\n')
                os.makedirs(t + "/boot/efi", exist_ok=True)
                with open(t + oc.ESP_BADGE, "w") as f:
                    f.write("standby badge")
                with open(t + "/etc/fstab", "w") as f:
                    f.write("UUID=sb-root-uuid / ext4 defaults 0 1\n"
                            "UUID=sb-boot-uuid /boot ext4 defaults 0 2\n"
                            "UUID=AAAA-BBBB /boot/efi vfat umask=0077 0 1\n"
                            "UUID=photos-uuid /srv/photos ext4 defaults 0 2\n")
                target = self._target()
                oc.fix_main(self.running, target, self.n, started=1234)
                with open(t + "/etc/fstab") as f:
                    fstab = f.read()
                self.assertIn("UUID=new-root-uuid / ", fstab)
                self.assertIn("UUID=new-boot-uuid /boot ", fstab)
                self.assertIn("UUID=NEW1-ESP1 /boot/efi ", fstab)
                self.assertIn("UUID=photos-uuid /srv/photos", fstab)
                self.assertNotIn("sb-root-uuid", fstab)
                for f in (oc.STAMP, oc.GRUB_CFG, oc.STARTED, oc.ESP_BADGE):
                    self.assertFalse(os.path.exists(t + f), f)
                with open(t + oc.REBUILT) as f:
                    self.assertEqual(f.read().strip(), "1234")
            finally:
                oc.TARGET = old

    def test_command_line(self):
        for argv in (["--reverse"], ["--to", "X", "--trigger", "manual"],
                     ["--reverse", "--to", "X", "--overwrite-started"],
                     ["--reverse", "--to", "X", "--check"]):
            with self.assertRaises(SystemExit) as c, \
                    open(os.devnull, "w") as null:
                err, oc.sys.stderr = oc.sys.stderr, null
                try:
                    oc.main(argv)
                finally:
                    oc.sys.stderr = err
            self.assertEqual(c.exception.code, 2, argv)


EMPTY_STICK_2 = disk("/dev/sdh", "NEW-STICK", size=115 * GiB)
OLD_QTS_AT_SDG = disk("/dev/sdg", "OLD-MAIN", pttype="dos", children=[
    part("/dev/sdg1", 1, "ext4", None, "old-root-uuid")])
MAIN_STICK_UNMOUNTED = disk("/dev/sdb", "STICK-A", pttype="dos", children=[
    part("/dev/sdb1", 1, "vfat", "OMVEFI_A", "7E3E-435B", "79577cfa-01"),
    part("/dev/sdb2", 2, "ext4", "omvboot-a", "boot-uuid", "79577cfa-02")])


class TestMounts(unittest.TestCase):
    """Other users never reach the standby while it is mounted."""

    def test_disks_mounted_nosuid_nodev_written_ones_not_held(self):
        cmds, checked = [], []
        with unittest.mock.patch.object(oc, "private_work") as private, \
                unittest.mock.patch.object(oc, "not_held", checked.append), \
                unittest.mock.patch.object(oc, "run", cmds.append), \
                unittest.mock.patch.object(oc.os, "makedirs"):
            m = oc.Mounts()
            m.mount(["/dev/sdd3"], oc.TARGET)
            m.mount(["-o", "ro", "/dev/sdd1"], oc.TARGET + "/boot/efi")
            m.mount(["--bind", "/dev"], oc.TARGET + "/dev")
        self.assertEqual(private.call_count, 3)
        self.assertEqual(checked, ["/dev/sdd3"])
        self.assertEqual(cmds, [
            ["mount", "-o", "nosuid,nodev", "/dev/sdd3", oc.TARGET],
            ["mount", "-o", "nosuid,nodev", "-o", "ro", "/dev/sdd1",
             oc.TARGET + "/boot/efi"],
            ["mount", "--bind", "/dev", oc.TARGET + "/dev"]])

    def test_file_system_still_held_is_refused(self):
        # A lazily unmounted earlier mount, still open: O_EXCL gives EBUSY.
        busy = OSError(oc.errno.EBUSY, "Device or resource busy")
        with unittest.mock.patch.object(oc.os, "open",
                                        side_effect=busy) as fake_open:
            with self.assertRaises(oc.Stop) as c:
                oc.not_held("/dev/sdd3")
        fake_open.assert_called_once_with("/dev/sdd3",
                                          os.O_RDONLY | os.O_EXCL)
        self.assertEqual(c.exception.code, oc.E_FAIL)
        self.assertIn("still in use", c.exception.message)

    def test_free_file_system_passes(self):
        with unittest.mock.patch.object(oc.os, "open",
                                        return_value=99) as fake_open, \
                unittest.mock.patch.object(oc.os, "close") as fake_close:
            oc.not_held("/dev/sdd3")
        fake_open.assert_called_once_with("/dev/sdd3",
                                          os.O_RDONLY | os.O_EXCL)
        fake_close.assert_called_once_with(99)

    def test_work_only_root_can_enter(self):
        with tempfile.TemporaryDirectory() as t:
            new = os.path.join(t, "new")
            with unittest.mock.patch.object(oc, "WORK", new):
                oc.private_work()
            self.assertEqual(stat.S_IMODE(os.lstat(new).st_mode), 0o700)
            old = os.path.join(t, "old")        # made 0755 by earlier runs
            os.mkdir(old)
            os.chmod(old, 0o755)
            with unittest.mock.patch.object(oc, "WORK", old):
                oc.private_work()
            self.assertEqual(stat.S_IMODE(os.lstat(old).st_mode), 0o700)
            link = os.path.join(t, "link")
            os.symlink(old, link)
            with unittest.mock.patch.object(oc, "WORK", link), \
                    self.assertRaises(oc.Stop):
                oc.private_work()


KEY_A = "a" * 64
KEY_B = "b" * 64


class TestStandbyKey(unittest.TestCase):
    """F3: a device can report any serial number, so a scheduled or
    pre-update copy writes only to a standby holding the key that the last
    copy started by hand left on it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = self.tmp.name
        p = unittest.mock.patch.object(
            oc, "KEY_DIGEST", "/main/var/lib/os-clone/standby-key.sha256")
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.read = []

    def keep(self, key):
        oc.save_digest(key, self.t)
        oc.KEY_DIGEST = self.t + oc.KEY_DIGEST

    def fake_standby(self, keys):
        """standby_key reads keys[(device, rel)]; records each read."""
        def standby_key(dev, rel):
            self.read.append((dev, rel))
            return keys.get((dev, rel))
        p = unittest.mock.patch.object(oc, "standby_key", standby_key)
        p.start()
        self.addCleanup(p.stop)

    def confirm(self, trigger="timer", split=True, states=None,
                dry_run=False):
        n = nodes(MAIN_ROOT, MAIN_STICK, copy_stick(), copy_disk())
        boot = n["/dev/sdc"] if split else None
        states = states or ({"root": "copy", "boot": "copy"} if split
                            else {"root": "copy"})
        with unittest.mock.patch.object(oc, "say"):
            oc.confirm_standby(trigger, states, n, boot, n["/dev/sdd"],
                               dry_run)

    def refused(self, **kw):
        with self.assertRaises(oc.Stop) as c:
            self.confirm(**kw)
        self.assertEqual(c.exception.code, oc.E_UNCONFIRMED)
        self.assertIn("nothing was written", c.exception.message)
        return c.exception.message

    def test_write_and_read(self):
        oc.write_key(self.t, oc.KEY, KEY_A)
        path = self.t + oc.KEY
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(oc.read_key(self.t, oc.KEY), KEY_A)
        oc.write_key(self.t, oc.KEY, KEY_B)     # a new copy: a new key
        self.assertEqual(oc.read_key(self.t, oc.KEY), KEY_B)
        self.assertFalse(os.path.exists(path + ".new"))
        self.assertIsNone(oc.read_key(self.t, oc.BOOT_KEY))

    def test_only_a_plain_file_of_64_hex_digits(self):
        path = self.t + oc.KEY
        os.makedirs(os.path.dirname(path))
        for text in ("", KEY_A[:63], KEY_A + "0", KEY_A.upper(),
                     "g" * 64, KEY_A + "\n\n", " " + KEY_A):
            with open(path, "w") as f:
                f.write(text)
            self.assertIsNone(oc.read_key(self.t, oc.KEY), repr(text))
        os.remove(path)
        os.mkfifo(path)                 # never waits on a pipe
        self.assertIsNone(oc.read_key(self.t, oc.KEY))

    def test_no_symlink_is_followed(self):
        elsewhere = os.path.join(self.t, "elsewhere")
        os.makedirs(elsewhere)
        with open(os.path.join(elsewhere, "standby-key"), "w") as f:
            f.write(KEY_A)
        root = os.path.join(self.t, "standby")
        os.makedirs(root + "/var/lib")
        os.symlink(elsewhere, root + "/var/lib/os-clone")
        self.assertIsNone(oc.read_key(root, oc.KEY))
        with self.assertRaises(OSError):
            oc.write_key(root, oc.KEY, KEY_B)
        os.remove(root + "/var/lib/os-clone")
        os.makedirs(root + "/var/lib/os-clone")
        os.symlink(os.path.join(elsewhere, "standby-key"), root + oc.KEY)
        self.assertIsNone(oc.read_key(root, oc.KEY))
        oc.write_key(root, oc.KEY, KEY_B)       # replaces the link itself
        self.assertFalse(os.path.islink(root + oc.KEY))
        with open(os.path.join(elsewhere, "standby-key")) as f:
            self.assertEqual(f.read(), KEY_A)

    def test_digest(self):
        self.assertIsNone(oc.read_digest(self.t))
        oc.save_digest(KEY_A, self.t)
        self.assertEqual(oc.read_digest(self.t), oc.key_digest(KEY_A))
        with open(self.t + oc.KEY_DIGEST) as f:
            self.assertNotIn(KEY_A, f.read())
        with open(self.t + oc.KEY_DIGEST, "w") as f:
            f.write("not a digest\n")
        self.assertIsNone(oc.read_digest(self.t))
        self.assertTrue(oc.key_matches(KEY_A, oc.key_digest(KEY_A)))
        self.assertFalse(oc.key_matches(KEY_B, oc.key_digest(KEY_A)))
        self.assertFalse(oc.key_matches(None, oc.key_digest(KEY_A)))
        self.assertFalse(oc.key_matches(KEY_A, None))

    def test_clone_now_needs_no_key(self):
        self.fake_standby({})
        self.confirm("manual", states={"root": "empty", "boot": "empty"})
        self.assertEqual(self.read, [])

    def test_no_digest_refused_without_reading_the_standby(self):
        # A new standby, or an install updated from os-clone 0.1.
        self.fake_standby({})
        for trigger in ("timer", "apt"):
            self.assertIn("Copy now", self.refused(trigger=trigger))
        self.assertEqual(self.read, [])

    def test_empty_device_never_prepared_automatically(self):
        self.keep(KEY_A)
        self.fake_standby({})
        self.assertIn("is empty", self.refused(
            states={"root": "empty", "boot": "copy"}))
        self.assertIn("STICK-B", self.refused(
            states={"root": "copy", "boot": "empty"}))
        self.assertEqual(self.read, [])

    def test_standby_with_its_key_is_written(self):
        self.keep(KEY_A)
        self.fake_standby({("/dev/sdd2", oc.KEY): KEY_A,
                           ("/dev/sdc2", oc.BOOT_KEY): KEY_A})
        self.confirm()
        self.assertEqual(sorted(self.read), [("/dev/sdc2", oc.BOOT_KEY),
                                             ("/dev/sdd2", oc.KEY)])

    def test_single_layout_reads_only_the_disk(self):
        self.keep(KEY_A)
        self.fake_standby({("/dev/sdd2", oc.KEY): KEY_A})
        self.confirm(split=False)
        self.assertEqual(self.read, [("/dev/sdd2", oc.KEY)])

    def test_a_device_with_the_serial_but_not_the_key_is_refused(self):
        # The F3 exploit: the standby is gone, and a device that reports
        # its serial and carries its labels is connected instead.
        self.keep(KEY_A)
        for keys in ({}, {("/dev/sdd2", oc.KEY): KEY_B,
                          ("/dev/sdc2", oc.BOOT_KEY): KEY_A},
                     {("/dev/sdd2", oc.KEY): KEY_A},
                     {("/dev/sdd2", oc.KEY): KEY_A,
                      ("/dev/sdc2", oc.BOOT_KEY): KEY_B}):
            self.fake_standby(keys)
            self.assertIn("may be another device", self.refused())

    def test_dry_run_reads_no_disk(self):
        self.keep(KEY_A)
        self.fake_standby({})
        self.confirm(dry_run=True)
        self.assertEqual(self.read, [])
        oc.KEY_DIGEST = self.t + "/nothing"
        self.refused(dry_run=True)      # known without a disk
        self.assertEqual(self.read, [])

    def test_key_read_with_the_standby_mounted_read_only(self):
        cmds, checked = [], []
        with unittest.mock.patch.object(oc, "private_work"), \
                unittest.mock.patch.object(oc, "not_held", checked.append), \
                unittest.mock.patch.object(oc, "run", cmds.append), \
                unittest.mock.patch.object(oc.os, "makedirs"), \
                unittest.mock.patch.object(oc.os.path, "ismount",
                                           return_value=False), \
                unittest.mock.patch.object(oc, "read_key",
                                           return_value=KEY_A), \
                unittest.mock.patch.object(oc.subprocess, "run") as umount:
            umount.return_value.returncode = 0
            self.assertEqual(oc.standby_key("/dev/sdd2", oc.KEY), KEY_A)
        self.assertEqual(cmds, [["mount", "-o", "nosuid,nodev", "-o", "ro",
                                 "-o", "noexec", "/dev/sdd2", oc.TARGET]])
        self.assertEqual(checked, [])
        umount.assert_called_once_with(["umount", oc.TARGET])

    def test_key_never_copied_between_systems(self):
        # On the standby's / it is under /var/lib/os-clone, left out (and so
        # kept) by every copy; on its /boot it is left out by name.
        self.assertTrue(oc.KEY.startswith("/var/lib/os-clone/"))
        self.assertTrue(oc.KEY_DIGEST.endswith("/var/lib/os-clone/"
                                               "standby-key.sha256"))
        self.assertIn("/var/lib/os-clone/*", oc.ROOT_EXCLUDES)
        calls = []
        m = unittest.mock.Mock()
        with unittest.mock.patch.object(oc, "rsync",
                                        lambda a, s, d: calls.append(a) or 0), \
                unittest.mock.patch.object(oc, "say"):
            oc.copy_system(m, {"root": {"name": "r"}, "boot": {"name": "b"},
                               "esp": {"name": "e"}}, True, ())
        self.assertIn(["--exclude", oc.BOOT_KEY],
                      [calls[1][i:i + 2] for i in range(len(calls[1]))])

    def test_refusal_is_exit_11_and_lets_apt_go_ahead(self):
        self.assertEqual(oc.E_UNCONFIRMED, 11)
        self.assertEqual(oc.RESULT[oc.E_UNCONFIRMED], "refused")
        with unittest.mock.patch.object(oc, "platform_problem",
                                        return_value=""), \
                unittest.mock.patch.object(oc.subprocess, "run") as r, \
                unittest.mock.patch.object(oc, "say"):
            for rc, want in ((oc.E_UNCONFIRMED, 0), (oc.E_TARGET, 4)):
                r.return_value.returncode = rc
                self.assertEqual(oc.apt_hook(), want)

    def test_check_reports_an_unconfirmed_standby(self):
        old, oc.TARGET = oc.TARGET, self.t
        try:
            single, split = {"boot": None}, {"boot": {"name": "/dev/sdc2"}}
            self.assertIn("Copy now", oc.key_problems(single)[0])
            self.keep(KEY_A)
            self.assertIn("does not hold", oc.key_problems(single)[0])
            oc.write_key(self.t, oc.KEY, KEY_A)
            self.assertEqual(oc.key_problems(single), [])
            os.mkdir(self.t + "/boot")     # where the stick is mounted
            self.assertIn("does not hold", oc.key_problems(split)[0])
            oc.write_key(self.t + "/boot", oc.BOOT_KEY, KEY_A)
            self.assertEqual(oc.key_problems(split), [])
        finally:
            oc.TARGET = old

    def test_rebuilt_main_trusts_the_standby_it_came_from(self):
        with unittest.mock.patch.object(oc, "TARGET", self.t), \
                unittest.mock.patch.object(oc, "point_at"), \
                unittest.mock.patch.object(oc, "read_key",
                                           return_value=KEY_A) as rk:
            oc.fix_main({}, {}, {})
        rk.assert_called_once_with("/", oc.KEY)
        self.assertEqual(oc.read_digest(self.t), oc.key_digest(KEY_A))
        self.assertFalse(os.path.exists(self.t + oc.KEY))



class TestRsyncVersion(unittest.TestCase):
    """rsync before 3.5.0 follows a source folder a user swaps for a
    symlink during the copy (CVE-2026-53797, CVE-2026-53801)."""

    def problem(self, out=None, fails=False):
        def fake(cmd, capture=False, **kw):
            self.assertEqual(cmd, ["rsync", "--version"])
            if fails:
                raise oc.Stop(oc.E_FAIL, "rsync --version failed")
            return unittest.mock.Mock(stdout=out)
        with unittest.mock.patch.object(oc, "run", fake):
            return oc.rsync_problem()

    def test_versions(self):
        line = "rsync  version %s  protocol version 32\nCopyright ...\n"
        for v in ("3.5.0", "3.5.1", "3.10.0", "4.0.0"):
            self.assertEqual(self.problem(line % v), "", v)
        for v in ("3.4.1", "3.2.7", "2.6.9"):
            self.assertIn("too old", self.problem(line % v), v)
        self.assertIn("cannot tell", self.problem("something else\n"))
        self.assertIn("not installed", self.problem(fails=True))

    def test_refused_before_any_disk_is_written(self):
        with unittest.mock.patch.object(oc, "rsync_problem",
                                        return_value="rsync 3.4.1 is too old"):
            with self.assertRaises(oc.Stop) as c:
                oc.need_safe_rsync()
        self.assertEqual(c.exception.code, oc.E_LAYOUT)
        self.assertIn("nothing was written", c.exception.message)
        with unittest.mock.patch.object(oc, "rsync_problem", return_value=""):
            oc.need_safe_rsync()

    def test_checked_by_copies_and_rebuilds(self):
        import inspect
        for f in (oc.clone, oc.reverse):
            src = inspect.getsource(f)
            self.assertLess(src.index("need_safe_rsync()"),
                            src.index("prepare_disks("), f.__name__)

    def test_no_option_turns_the_guard_off(self):
        unsafe = {"-L", "-k", "--copy-links", "--copy-unsafe-links",
                  "--copy-dirlinks", "--keep-dirlinks", "--insecure-links"}
        calls = []
        with unittest.mock.patch.object(oc.subprocess, "run") as r, \
                unittest.mock.patch.object(oc, "say"):
            r.return_value = unittest.mock.Mock(returncode=0, stdout="")
            for split in (True, False):
                oc.copy_system(unittest.mock.Mock(), {
                    "root": {"name": "r"}, "boot": {"name": "b"},
                    "esp": {"name": "e"}}, split, ("/srv/cache",))
            calls = [c.args[0] for c in r.call_args_list]
        self.assertEqual(len(calls), 5)
        for cmd in calls:
            self.assertEqual(cmd[0], "rsync")
            flags = {a for a in cmd if a.startswith("-")}
            short = {"-" + ch for a in flags
                     if a.startswith("-") and not a.startswith("--")
                     for ch in a[1:]}
            self.assertFalse((flags | short) & unsafe, cmd)
        with open(os.path.join(HERE, "..", "..", "debian", "control")) as f:
            self.assertIn("rsync (>= 3.5.0)", f.read())

if __name__ == "__main__":
    unittest.main()
