"""Unit tests for omv-standbysystemdisk against fake lsblk trees.

Run with: python3 -m unittest discover -s tests -v
"""

import ast
import glob
import io
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, os.pardir)
HELPER = os.path.join(ROOT, "usr", "sbin", "omv-standbysystemdisk")
OMV = os.path.join(ROOT, "usr", "share", "openmediavault")

# Do not drop a __pycache__ into usr/sbin (it would end up in the .deb).
sys.dont_write_bytecode = True
_loader = importlib.machinery.SourceFileLoader("ssd", HELPER)
_spec = importlib.util.spec_from_loader("ssd", _loader)
ssd = importlib.util.module_from_spec(_spec)
_loader.exec_module(ssd)

GiB = 1024 ** 3
MAIN = "MAINSERIAL01"
SPARE = "SPARESERIAL02"


def part(name, fstype=None, label=None, mounts=None, size=10 * GiB,
         uuid=None, children=None):
    node = {"name": name, "path": "/dev/" + name, "type": "part",
            "size": size, "fstype": fstype, "label": label,
            "uuid": uuid, "mountpoints": mounts or [None]}
    if children:
        node["children"] = children
    return node


def disk(name, serial, children=None, size=500 * GiB, tran="sata",
         fstype=None, model="WDC WDS500G1R0B"):
    node = {"name": name, "path": "/dev/" + name, "type": "disk",
            "size": size, "serial": serial, "model": model, "tran": tran,
            "rm": False, "fstype": fstype, "mountpoints": [None]}
    if children:
        node["children"] = children
    return node


def system_disk(name="sda", serial=MAIN, root_fs="ext4"):
    return disk(name, serial, [
        part(name + "1", "vfat", mounts=["/boot/efi"], size=512 * 1024 ** 2),
        part(name + "2", root_fs, mounts=["/"], size=400 * GiB),
        part(name + "3", "swap", mounts=["[SWAP]"], size=8 * GiB),
    ])


def clone_disk(name="sdb", serial=SPARE):
    return disk(name, serial, [
        part(name + "1", "vfat", label="STANDBY_EFI", size=512 * 1024 ** 2),
        part(name + "2", "ext4", label="omv-standby", size=400 * GiB),
    ])


def config(**kw):
    base = {"enable": True, "serial": SPARE, "bootserial": "",
            "schedule": "daily", "hour": 3, "aptclone": True,
            "staledays": 3, "holddays": 2, "notify": True}
    base.update(kw)
    return base


class Temp(unittest.TestCase):
    """Points every path of the helper into a temporary directory."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patches = []
        for name in ("CONFIG", "ENGINE_STATUS", "ENGINE_LOCK", "WATCH_STATE",
                     "OMV_DEFAULTS", "BOOT_ID", "CMDLINE", "PAUSE_STATE",
                     "ENGINE_STARTED", "ENGINE_STAMP", "ENGINE_CHANGES",
                     "ENGINE_REBUILT", "BOOT_STATE", "ENGINE_KEY_DIGEST"):
            self.patch(name, os.path.join(self.tmp, name.lower()))
        # A standby that Copy now has confirmed (engine contract).
        with open(ssd.ENGINE_KEY_DIGEST, "w") as f:
            f.write("0" * 64 + "\n")
        self.patch("EFI_DIR", self.tmp)  # exists: UEFI
        self.patch("next_scheduled_run", lambda: None)
        self.patch("read_boot_order", lambda: None)
        self.patch("fix_root_mntent", lambda: "")
        # Keep the helper's messages out of the test report.
        for stream in ("sys.stdout", "sys.stderr"):
            p = unittest.mock.patch(stream, new_callable=io.StringIO)
            p.start()
            self.patches.append(p)
        # The tests describe an x86-64 NAS whatever runs them.
        p = unittest.mock.patch("platform.machine", return_value="x86_64")
        p.start()
        self.patches.append(p)
        self.engine = os.path.join(self.tmp, "os-clone")
        os.environ["OMV_STANDBYSYSTEMDISK_ENGINE"] = self.engine
        os.environ.pop(ssd.SKIP_ENV, None)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        os.environ.pop("OMV_STANDBYSYSTEMDISK_ENGINE", None)
        os.environ.pop(ssd.SKIP_ENV, None)
        shutil.rmtree(self.tmp)

    def patch(self, name, value):
        p = unittest.mock.patch.object(ssd, name, value)
        p.start()
        self.patches.append(p)

    def fake_engine(self, code=0):
        """An engine that records its arguments and exits with code."""
        with open(self.engine, "w") as f:
            f.write("#!/bin/sh\necho \"$@\" > %s/args\n"
                    "echo \"$@\" >> %s/calls\nexit %d\n" %
                    (self.tmp, self.tmp, code))
        os.chmod(self.engine, 0o755)

    def engine_calls(self):
        try:
            with open(os.path.join(self.tmp, "calls")) as f:
                return [l.split() for l in f.read().splitlines()]
        except FileNotFoundError:
            return []

    def engine_args_seen(self):
        """The last call, leaving out the boot order look after a copy."""
        calls = [c for c in self.engine_calls() if c[:1] != ["--boot-order"]]
        if not calls:
            raise FileNotFoundError("the engine was not run")
        return calls[-1]

    def put_status(self, **kw):
        ssd.write_json(ssd.ENGINE_STATUS, kw)


def read(path):
    with open(path) as f:
        return f.read()


class TestLayout(unittest.TestCase):
    def check(self, devices, reason, machine="x86_64", efi=True):
        info = ssd.layout(devices, machine=machine, efi=efi)
        self.assertEqual(info["reason"], reason)
        self.assertEqual(info["supported"], reason == "")
        return info

    def test_supported(self):
        info = self.check([system_disk(), clone_disk()], "")
        self.assertEqual(info["root_disk"]["serial"], MAIN)
        self.assertEqual(info["esp_size"], 512 * 1024 ** 2)

    def test_bios(self):
        self.check([system_disk()], "bios", efi=False)

    def test_arm(self):
        self.check([system_disk()], "arch", machine="aarch64")

    def test_btrfs_root(self):
        self.check([system_disk(root_fs="btrfs")], "rootfs")

    def test_lvm_root(self):
        d = disk("sda", MAIN, [
            part("sda1", "vfat", mounts=["/boot/efi"]),
            part("sda2", "LVM2_member", children=[
                {"name": "vg-root", "path": "/dev/mapper/vg-root",
                 "type": "lvm", "size": GiB, "fstype": "ext4",
                 "mountpoints": ["/"]}]),
        ])
        info = self.check([d], "rootstack")
        self.assertEqual(info["root_disk"]["serial"], MAIN)

    def test_separate_boot(self):
        d = system_disk()
        d["children"].append(part("sda4", "ext4", mounts=["/boot"]))
        self.check([d], "bootpart")

    def test_esp_on_other_disk(self):
        d = system_disk()
        esp = d["children"].pop(0)
        other = disk("sdc", "OTHER", [esp])
        self.check([d, other], "espdisk")

    def test_no_esp_mounted(self):
        d = system_disk()
        d["children"][0]["mountpoints"] = [None]
        self.check([d], "noesp")

    def test_whole_disk_root(self):
        d = disk("sda", MAIN, fstype="ext4")
        d["mountpoints"] = ["/"]
        self.check([d], "rootstack")


class TestDisks(Temp):
    def rows(self, devices, uuids=frozenset(), used=50 * GiB, **kw):
        with open(ssd.CONFIG, "w") as f:
            json.dump(config(**kw), f)
        rows = ssd.disk_rows(devices, used=used, omv_uuids=set(uuids))
        return {r["devicefile"]: r for r in rows}

    def test_on_standby_main_disk_is_named_not_wiped(self):
        # Running from the standby (SPARE holds /): the main disk holds
        # data, but it is the main system and must say so.
        os.makedirs(os.path.dirname(ssd.ENGINE_STAMP), exist_ok=True)
        with open(ssd.ENGINE_STAMP, "w") as f:
            f.write("cloned=1\nfrom=%s\nfrom_boot=\n" % MAIN)
        with open(ssd.CMDLINE, "w") as f:
            f.write("root=UUID=x ro os_clone=standby\n")
        main = disk("sdc", MAIN, [part("sdc1", "ext4", label="old-root")])
        other = disk("sdd", "OTHER", [part("sdd1", "ext4", label="media")])
        r = self.rows([system_disk(serial=SPARE), main, other])
        self.assertEqual((r["/dev/sdc"]["role"], r["/dev/sdc"]["eligible"]),
                         ("mainsystem", False))
        self.assertEqual(r["/dev/sdd"]["role"], "data")
        self.assertTrue(r["/dev/sdd"]["onstandby"])

    def test_main_not_marked_when_not_on_standby(self):
        os.makedirs(os.path.dirname(ssd.ENGINE_STAMP), exist_ok=True)
        with open(ssd.ENGINE_STAMP, "w") as f:
            f.write("cloned=1\nfrom=OTHER\n")
        other = disk("sdd", "OTHER", [part("sdd1", "ext4", label="media")])
        r = self.rows([system_disk(), other])
        self.assertEqual(r["/dev/sdd"]["role"], "data")
        self.assertFalse(r["/dev/sdd"]["onstandby"])

    def test_system_disk_never_offered(self):
        rows = self.rows([system_disk(), clone_disk()])
        self.assertEqual(rows["/dev/sda"]["role"], "system")
        self.assertFalse(rows["/dev/sda"]["eligible"])

    def test_previous_clone_offered_and_selected(self):
        r = self.rows([system_disk(), clone_disk()])["/dev/sdb"]
        self.assertEqual(r["role"], "clone")
        self.assertTrue(r["eligible"])
        self.assertTrue(r["selected"])

    def test_empty_disk_offered(self):
        r = self.rows([system_disk(), disk("sdc", "NEW")])["/dev/sdc"]
        self.assertEqual((r["role"], r["eligible"]), ("empty", True))
        self.assertFalse(r["selected"])

    def test_data_disk_refused(self):
        d = disk("sdc", "DATA", [part("sdc1", "ext4", label="media")])
        r = self.rows([system_disk(), d])["/dev/sdc"]
        self.assertEqual((r["role"], r["eligible"]), ("data", False))

    def test_mixed_labels_refused_not_crash(self):
        # An old NAS system disk: labelled and unlabelled file systems and
        # partitions with none, as on the reference NAS.
        d = disk("sdc", "OLD", [part("sdc1", "ext3"), part("sdc2"),
                                part("sdc3", "ext3", label="QTS"),
                                part("sdc5", "swap")])
        r = self.rows([system_disk(), d])["/dev/sdc"]
        self.assertEqual((r["role"], r["eligible"]), ("data", False))

    def test_unformatted_partition_refused(self):
        d = disk("sdc", "DATA", [part("sdc1")])
        self.assertEqual(self.rows([system_disk(), d])["/dev/sdc"]["role"],
                         "data")

    def test_pool_members_refused(self):
        for fstype in ("zfs_member", "linux_raid_member", "LVM2_member",
                       "crypto_LUKS"):
            d = disk("sdc", "POOL", [part("sdc1", fstype)])
            r = self.rows([system_disk(), d])["/dev/sdc"]
            self.assertEqual((r["role"], r["eligible"]), ("member", False),
                             fstype)
        d = disk("sdc", "WHOLE", fstype="zfs_member")
        self.assertEqual(self.rows([system_disk(), d])["/dev/sdc"]["role"],
                         "member")

    def test_mounted_refused(self):
        d = clone_disk()
        d["children"][1]["mountpoints"] = ["/mnt/x"]
        r = self.rows([system_disk(), d])["/dev/sdb"]
        self.assertEqual((r["role"], r["detail"]), ("mounted", "/mnt/x"))

    def test_omv_file_system_refused(self):
        d = clone_disk()
        d["children"][1]["uuid"] = "ABCD-1234"
        r = self.rows([system_disk(), d], uuids={"abcd-1234"})["/dev/sdb"]
        self.assertEqual(r["role"], "omvfs")

    def test_unknown_omv_file_systems_refuse_everything(self):
        with open(ssd.CONFIG, "w") as f:
            json.dump(config(), f)
        rows = ssd.disk_rows([system_disk(), disk("sdc", "NEW")], used=GiB,
                             omv_uuids=None, read_omv=False)
        self.assertFalse(any(r["eligible"] for r in rows))

    def test_clone_with_foreign_partition_refused(self):
        d = clone_disk()
        d["children"].append(part("sdb3", "xfs"))
        self.assertEqual(self.rows([system_disk(), d])["/dev/sdb"]["role"],
                         "data")

    def test_no_serial_refused(self):
        r = self.rows([system_disk(), disk("sdc", "")])["/dev/sdc"]
        self.assertEqual(r["role"], "noserial")

    def test_too_small(self):
        small = disk("sdc", "SMALL", size=40 * GiB)
        r = self.rows([system_disk(), small], used=50 * GiB)["/dev/sdc"]
        self.assertEqual((r["role"], r["eligible"]), ("toosmall", False))
        self.assertGreater(int(r["detail"]), 55 * GiB)
        # A smaller disk is fine while the files fit.
        r = self.rows([system_disk(), small], used=20 * GiB)["/dev/sdc"]
        self.assertTrue(r["eligible"])

    def test_non_disks_skipped(self):
        loop = {"name": "loop0", "path": "/dev/loop0", "type": "loop",
                "size": GiB}
        self.assertNotIn("/dev/loop0", self.rows([system_disk(), loop]))


class TestStatus(Temp):
    NOW = 2_000_000_000

    def status(self, devices=None, **kw):
        devices = devices or [system_disk(), clone_disk()]
        return ssd.status(devices, config(**kw), now=self.NOW)

    def test_ok(self):
        self.fake_engine()
        self.put_status(result="ok", mode="clone", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        st = self.status()
        self.assertEqual(st["state"], "ok")
        self.assertEqual(st["age"], 3600)
        self.assertTrue(st["can_clone"])
        self.assertFalse(st["booted_from_standby"])

    def test_no_engine(self):
        st = self.status()
        self.assertEqual(st["state"], "noengine")
        self.assertFalse(st["can_clone"])

    def test_unconfigured_and_disabled(self):
        self.fake_engine()
        self.assertEqual(self.status(serial="")["state"], "unconfigured")
        self.assertEqual(self.status(enable=False)["state"], "disabled")

    def test_stale(self):
        self.fake_engine()
        self.put_status(result="ok", last_clone=self.NOW - 4 * 86400)
        st = self.status()
        self.assertEqual(st["state"], "stale")
        self.assertTrue(st["stale"])
        # Never cloned counts as stale too.
        os.remove(ssd.ENGINE_STATUS)
        self.assertEqual(self.status()["state"], "stale")

    def test_nothing_changed_keeps_the_standby_current(self):
        self.fake_engine()
        self.put_status(result="skipped", exit=7,
                        last_clone=self.NOW - 10 * 86400,
                        last_unchanged=self.NOW - 3600)
        st = self.status()
        self.assertEqual(st["state"], "ok")
        self.assertFalse(st["stale"])
        self.assertEqual(st["last_unchanged"], self.NOW - 3600)
        self.assertEqual(st["last_clone"], self.NOW - 10 * 86400)
        # A check older than the copy says nothing new.
        self.put_status(result="ok", last_clone=self.NOW - 4 * 86400,
                        last_unchanged=self.NOW - 5 * 86400)
        st = self.status()
        self.assertIsNone(st["last_unchanged"])
        self.assertEqual(st["state"], "stale")

    def test_changes_waiting_to_settle(self):
        self.fake_engine()
        self.put_status(result="skipped", last_clone=self.NOW - 86400)
        ssd.write_json(ssd.ENGINE_CHANGES, {"since": self.NOW - 3600,
                                            "areas": ["/etc", "/opt"]})
        p = self.status()["pending"]
        self.assertEqual(p["areas"], ["/etc", "/opt"])
        self.assertEqual(p["settle_at"], self.NOW - 3600 + 2 * 86400)
        self.assertIsNone(self.status(copywhen="always")["pending"])

    def test_a_system_that_keeps_changing(self):
        """gears, December 2026: a change most nights for a week, so no
        change ever settled and the standby went out of date."""
        self.fake_engine()
        D = 86400
        self.put_status(result="skipped", last_clone=self.NOW - 4 * D)
        for first, since, want in (
                (self.NOW - 3 * D - 60, self.NOW - 3600, True),
                (self.NOW - 3 * D + 60, self.NOW - 3600, False),  # too new
                (self.NOW - 3 * D - 60, self.NOW - 2 * D, False),  # settled
                (None, self.NOW - 3600, False)):           # before 8.0.4
            ch = {"since": since, "areas": ["/etc"]}
            if first:
                ch["first"] = first
            ssd.write_json(ssd.ENGINE_CHANGES, ch)
            p = self.status()["pending"]
            self.assertEqual(p["keeps_changing"], want, (first, since))
            self.assertEqual(p["first"], first or since)

    def test_copywhen_setting(self):
        with open(ssd.CONFIG, "w") as f:
            json.dump({"enable": True}, f)
        self.assertEqual(ssd.load_config()["copywhen"], "settled")
        self.assertEqual(ssd.load_config()["settledays"], 2)
        with open(ssd.CONFIG, "w") as f:
            json.dump({"copywhen": "always"}, f)
        self.assertEqual(ssd.load_config()["copywhen"], "always")
        self.assertEqual(self.status(copywhen="always")["copywhen"], "always")

    def test_failed(self):
        self.fake_engine()
        self.put_status(result="failed", exit=1, last_clone=self.NOW - 60)
        self.assertEqual(self.status()["state"], "failed")

    def test_unconfirmed_until_clone_now(self):
        # A new standby, or the update that brought the standby's key:
        # automatic copies write nothing until Copy now.
        self.fake_engine()
        os.remove(ssd.ENGINE_KEY_DIGEST)
        self.put_status(result="ok", last_clone=self.NOW - 60)
        st = self.status()
        self.assertEqual((st["state"], st["unconfirmed"]),
                         ("unconfirmed", "first"))
        self.assertTrue(st["can_clone"])
        self.assertEqual(self.status([system_disk()])["state"], "missing")
        self.assertEqual(self.status(serial="")["unconfirmed"], "")

    def test_unrecognised_standby_refused(self):
        self.fake_engine()
        self.put_status(result="refused", exit=ssd.EXIT_UNCONFIRMED,
                        trigger="timer", last_clone=self.NOW - 86400)
        st = self.status()
        self.assertEqual((st["state"], st["unconfirmed"]),
                         ("unconfirmed", "refused"))
        self.put_status(result="ok", exit=0, last_clone=self.NOW - 60)
        self.assertEqual(self.status()["state"], "ok")

    def test_missing_standby(self):
        self.fake_engine()
        st = self.status([system_disk()])
        self.assertEqual(st["state"], "missing")
        self.assertFalse(st["can_clone"])
        self.assertFalse(st["can_check"])

    def test_booted_from_standby(self):
        self.fake_engine()
        # The standby's copy is now the running system.
        devices = [system_disk("sda", SPARE), clone_disk("sdb", MAIN)]
        st = self.status(devices)
        self.assertEqual(st["state"], "onstandby")
        self.assertTrue(st["booted_from_standby"])
        self.assertFalse(st["can_clone"])
        self.assertFalse(st["can_check"])
        self.assertIsNone(st["next_run"])

    def test_unsupported_wins(self):
        self.fake_engine()
        st = self.status([system_disk(root_fs="btrfs"), clone_disk()])
        self.assertEqual((st["state"], st["unsupported"]),
                         ("unsupported", "rootfs"))

    def test_running(self):
        self.fake_engine()
        self.patch("lock_held", lambda: True)
        st = self.status()
        self.assertEqual(st["state"], "running")
        self.assertFalse(st["can_clone"])

    def test_lock_held(self):
        import fcntl
        self.assertFalse(ssd.lock_held())  # no lock file
        fd = os.open(ssd.ENGINE_LOCK, os.O_CREAT | os.O_RDWR)
        self.assertFalse(ssd.lock_held())
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            # flock locks belong to the open file, so a second open sees it.
            self.assertTrue(ssd.lock_held())
        finally:
            os.close(fd)

    def test_engine_path_from_omv_defaults(self):
        del os.environ["OMV_STANDBYSYSTEMDISK_ENGINE"]
        self.assertEqual(ssd.engine_path(), ssd.ENGINE_DEFAULT)
        with open(ssd.OMV_DEFAULTS, "w") as f:
            f.write('OMV_X=1\nOMV_STANDBYSYSTEMDISK_ENGINE="/opt/os-clone"\n')
        self.assertEqual(ssd.engine_path(), "/opt/os-clone")


class TestRunning(Temp):
    def setUp(self):
        super().setUp()
        self.devices = [system_disk(), clone_disk()]
        self.patch("lsblk", lambda: self.devices)
        with open(ssd.CONFIG, "w") as f:
            json.dump(config(), f)

    def test_engine_arguments(self):
        self.fake_engine()
        self.assertEqual(ssd.run_engine("clone", "timer"), 0)
        self.assertEqual(self.engine_args_seen(), ["--trigger", "timer"])
        ssd.run_engine("check")
        self.assertEqual(self.engine_args_seen(), ["--check"])

    def test_exit_status_passes_through(self):
        self.fake_engine(4)
        self.assertEqual(ssd.main(["run", "clone"]), 4)

    def test_missing_engine(self):
        self.assertEqual(ssd.run_engine("clone"), ssd.EXIT_USAGE)

    def test_scheduled_run_conditions(self):
        self.fake_engine()
        self.assertEqual(ssd.main(["may-run-scheduled"]), 0)
        self.assertFalse(ssd.may_run_scheduled(config(enable=False),
                                               self.devices)[0])
        self.devices = [system_disk("sda", SPARE)]
        self.assertEqual(ssd.main(["may-run-scheduled"]), 1)
        # The timer's run refuses by itself too, without starting the engine.
        self.assertEqual(ssd.main(["run", "clone", "--trigger=timer"]), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))

    def test_scheduled_run_with_missing_standby_still_runs(self):
        # So that the engine records the failure and the watcher mails it.
        self.fake_engine()
        self.devices = [system_disk()]
        self.assertTrue(ssd.may_run_scheduled()[0])


class TestAptHook(Temp):
    def setUp(self):
        super().setUp()
        self.devices = [system_disk(), clone_disk()]

    def hook(self, **kw):
        return ssd.apt_hook(config(**kw), self.devices)

    def test_success_lets_apt_continue(self):
        self.fake_engine(0)
        self.assertEqual(self.hook(), 0)
        self.assertEqual(self.engine_args_seen(), ["--trigger", "apt"])

    def test_already_done_in_this_transaction(self):
        self.fake_engine(ssd.EXIT_ALREADY_DONE)
        self.assertEqual(self.hook(), 0)

    def test_failure_stops_apt(self):
        for code in (1, 4, 5, 6):
            self.fake_engine(code)
            self.assertEqual(self.hook(), 1, code)

    def test_unrecognised_standby_lets_apt_go_ahead(self):
        # Nothing was written and the device may not be the standby: say
        # so, never "the clone FAILED ... still holds the previous copy".
        self.fake_engine(ssd.EXIT_UNCONFIRMED)
        self.assertEqual(self.hook(), 0)
        said = sys.stderr.getvalue()
        self.assertIn("NO COPY was made", said)
        self.assertNotIn("FAILED", said)
        self.assertNotIn("previous copy", said)

    def test_override(self):
        self.fake_engine(1)
        os.environ[ssd.SKIP_ENV] = "1"
        self.assertEqual(self.hook(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))

    def test_off(self):
        self.fake_engine(1)
        self.assertEqual(self.hook(aptclone=False), 0)
        self.assertEqual(self.hook(enable=False), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))

    def test_never_blocks_on_the_standby(self):
        self.fake_engine(1)
        self.devices = [system_disk("sda", SPARE)]
        self.assertEqual(self.hook(), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))

    def test_missing_engine_does_not_block(self):
        self.assertEqual(self.hook(), 0)


class TestRootMntent(unittest.TestCase):
    """OMV's record of / after a Rebuild gave / a new UUID."""
    UUID = "fe0f6c3f-e26b-4fc3-aa96-c36578e4855d"
    OLD = "/dev/disk/by-uuid/1535c5f7-66fd-420e-b5c0-dbeddb558821"

    def go(self, fsname, findmnt=None, entries=None, fail=None):
        rows = entries if entries is not None else [
            {"uuid": "79684322-3eac-11ea-a974-63a080abab18", "fsname": fsname,
             "dir": "/", "type": "ext4", "hidden": True},
            {"uuid": "x", "fsname": "tank-bulk", "dir": "/tank", "type": "zfs"}]
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            if fail and cmd[0] == fail:
                raise subprocess.CalledProcessError(1, cmd)
            if cmd[0] == "findmnt":
                out = findmnt if findmnt is not None else \
                    "/dev/sdc2 %s\n" % self.UUID
            elif cmd[1] == "read":
                out = json.dumps(rows)
            else:
                out = ""
            return unittest.mock.Mock(stdout=out, returncode=0)
        with unittest.mock.patch.object(ssd.subprocess, "run", run), \
                unittest.mock.patch("sys.stdout", new_callable=io.StringIO):
            result = ssd.fix_root_mntent()
        updates = [json.loads(c[3]) for c in calls if c[:2] ==
                   ["omv-confdbadm", "update"]]
        return result, updates

    def test_stale_uuid_is_replaced(self):
        result, updates = self.go(self.OLD)
        self.assertEqual(result, "/dev/disk/by-uuid/" + self.UUID)
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["fsname"], result)
        self.assertEqual(updates[0]["dir"], "/")
        self.assertTrue(updates[0]["hidden"])         # nothing else changes

    def test_right_record_is_left_alone(self):
        for fsname in ("/dev/disk/by-uuid/" + self.UUID, self.UUID):
            self.assertEqual(self.go(fsname), ("", []))

    def test_cannot_check_changes_nothing(self):
        self.assertEqual(self.go(self.OLD, fail="findmnt"), (None, []))
        self.assertEqual(self.go(self.OLD, fail="omv-confdbadm"), (None, []))
        self.assertEqual(self.go(self.OLD, findmnt=""), (None, []))
        two = [{"dir": "/", "fsname": self.OLD}] * 2
        self.assertEqual(self.go(self.OLD, entries=two), (None, []))
        self.assertEqual(self.go(self.OLD, entries=[]), (None, []))


class TestWatch(Temp):
    NOW = 2_000_000_000

    def setUp(self):
        super().setUp()
        self.fake_engine()
        self.mails = []
        self.devices = [system_disk(), clone_disk()]

    def mail(self, subject, body):
        self.mails.append(subject)
        return True

    def watch(self, now=None, **kw):
        return ssd.watch(now or self.NOW, self.mail, self.devices,
                         config(**kw))

    def test_quiet_when_fine(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.assertEqual(self.watch(), [])

    def scripted_engine(self, boot=(0, ""), started=(0, "")):
        """An engine that answers --boot-order and --standby-started."""
        with open(self.engine, "w") as f:
            f.write('#!/bin/sh\necho "$@" >> %s/calls\n'
                    'case "$*" in\n'
                    '  *--boot-order*) printf "%%s" "%s"; exit %d;;\n'
                    '  *--standby-started*) printf "%%s" "%s"; exit %d;;\n'
                    'esac\nexit 0\n' % (self.tmp, boot[1], boot[0],
                                          started[1], started[0]))
        os.chmod(self.engine, 0o755)
        with open(ssd.BOOT_ID, "w") as f:
            f.write("boot-1\n")

    def test_boot_order_problem_shown(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.scripted_engine(boot=(ssd.EXIT_CHECK_PROBLEMS,
                                   "Problem: the entry is not first\n"
                                   "the entry is not first\n"))
        self.watch()
        self.assertIn(["--boot-order", "--dry-run"], self.engine_calls())
        st = ssd.status(self.devices, config(), self.NOW)
        self.assertEqual(st["boot_problem"], "the entry is not first")
        self.scripted_engine()
        self.watch(now=self.NOW + 3600)     # not again in the same start
        st = ssd.status(self.devices, config(), self.NOW)
        self.assertEqual(st["boot_problem"], "the entry is not first")
        self.assertEqual(self.engine_calls().count(
            ["--boot-order", "--dry-run"]), 1)
        with open(ssd.BOOT_ID, "w") as f:   # the next start
            f.write("boot-2\n")
        self.watch(now=self.NOW + 7200)
        st = ssd.status(self.devices, config(), self.NOW)
        self.assertEqual(st["boot_problem"], "")

    def test_root_record_checked_once_per_start_on_main_only(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.scripted_engine()
        checks = []
        self.patch("fix_root_mntent", lambda: checks.append(1) or "")
        self.watch()
        self.watch(now=self.NOW + 3600)     # not again in the same start
        self.assertEqual(len(checks), 1)
        with open(ssd.BOOT_ID, "w") as f:   # the next start
            f.write("boot-2\n")
        self.watch(now=self.NOW + 7200)
        self.assertEqual(len(checks), 2)
        with open(ssd.BOOT_ID, "w") as f:   # started from the standby
            f.write("boot-3\n")
        os.makedirs(os.path.dirname(ssd.ENGINE_STAMP), exist_ok=True)
        with open(ssd.ENGINE_STAMP, "w") as f:
            f.write("cloned=1\nfrom=%s\nfrom_boot=\n" % MAIN)
        with open(ssd.CMDLINE, "w") as f:
            f.write("root=UUID=x ro os_clone=standby\n")
        self.devices = [system_disk(serial=SPARE)]
        self.assertTrue(ssd.status(self.devices, config(),
                                   self.NOW)["booted_from_standby"])
        self.watch(now=self.NOW + 10800)
        self.assertEqual(len(checks), 2)

    def test_boot_order_checked_after_a_copy(self):
        self.scripted_engine(boot=(ssd.EXIT_CHECK_PROBLEMS,
                                   "Problem: no entry for the standby\n"))
        with open(ssd.CONFIG, "w") as f:
            json.dump(config(), f)
        self.assertEqual(ssd.run_engine("clone", "manual"), 0)
        self.assertIn(["--boot-order", "--dry-run"], self.engine_calls())
        st = ssd.status(self.devices, config(), self.NOW)
        self.assertEqual(st["boot_problem"], "no entry for the standby")

    def test_boot_order_retried_when_the_engine_is_busy(self):
        self.scripted_engine(boot=(ssd.EXIT_BUSY, ""))
        self.watch()
        self.watch(now=self.NOW + 3600)
        self.assertEqual(self.engine_calls().count(
            ["--boot-order", "--dry-run"]), 2)

    def test_boot_order_not_checked_when_entries_are_off(self):
        self.scripted_engine()
        self.watch(bootentry=False)
        self.assertNotIn(["--boot-order", "--dry-run"], self.engine_calls())

    def test_back_from_standby_pauses_at_once(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.scripted_engine(started=(ssd.EXIT_STANDBY_STARTED, "1999990000\n"))
        self.watch()
        p = ssd.read_pause()
        self.assertTrue(p["paused"])
        self.assertEqual(p["reason"], "started")
        self.assertEqual(p["since"], 1999990000)
        ssd.resume()
        self.watch(now=self.NOW + 3600)    # once per start of the system
        self.assertEqual(self.engine_calls().count(["--standby-started"]), 1)
        self.assertFalse(ssd.read_pause()["paused"])

    def test_standby_look_retried_when_busy(self):
        self.scripted_engine(started=(ssd.EXIT_BUSY, ""))
        self.watch()
        self.watch(now=self.NOW + 3600)
        self.assertEqual(self.engine_calls().count(["--standby-started"]), 2)
        self.assertFalse(ssd.read_pause()["paused"])

    def test_quiet_hour_writes_nothing(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.scripted_engine()
        self.watch()                        # first run of this start
        before = os.stat(ssd.WATCH_STATE).st_mtime_ns
        os.utime(ssd.WATCH_STATE, ns=(1, 1))
        self.watch(now=self.NOW + 3600)
        self.assertEqual(os.stat(ssd.WATCH_STATE).st_mtime_ns, 1, before)

    def test_not_started_no_pause(self):
        self.scripted_engine()
        self.watch()
        self.assertFalse(ssd.read_pause()["paused"])

    def test_notes_changes_hourly(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.watch()
        self.assertIn(["--note-changes"], self.engine_calls())

    def test_no_note_with_every_time(self):
        self.put_status(result="ok", last_clone=self.NOW - 3600,
                        finished=self.NOW - 3600)
        self.watch(copywhen="always")
        self.assertNotIn(["--note-changes"], self.engine_calls())

    def test_stale_mail_says_changes_have_not_settled(self):
        bodies = []
        self.put_status(result="ok", last_clone=self.NOW - 9 * 86400,
                        finished=self.NOW - 9 * 86400)
        ssd.write_json(ssd.ENGINE_CHANGES, {"since": self.NOW - 3600,
                                            "areas": ["/etc"]})
        ssd.watch(self.NOW, lambda subj, body: bodies.append(body) or True,
                  self.devices, config())
        self.assertTrue(any("has not copied the changes yet" in b and "Copy now" in b
                            for b in bodies), bodies)

    def test_keeps_changing_mailed_once_per_run_of_changes(self):
        D = 86400
        self.put_status(result="skipped", last_clone=self.NOW - 4 * D,
                        finished=self.NOW - 3600)
        ssd.write_json(ssd.ENGINE_CHANGES, {
            "since": self.NOW - 3600, "first": self.NOW - 4 * D,
            "areas": ["/etc"]})
        kw = {"staledays": 7, "settledays": 2}
        self.assertEqual(len(self.watch(**kw)), 1)
        self.assertIn("waits for Copy now", self.mails[0])
        # A new change does not start a new run: no second mail.
        ssd.write_json(ssd.ENGINE_CHANGES, {
            "since": self.NOW + D, "first": self.NOW - 4 * D,
            "areas": ["/etc"]})
        self.assertEqual(self.watch(self.NOW + D + 60, **kw), [])
        # Nothing without notifications.
        self.assertEqual(self.watch(self.NOW + D + 120, notify=False, **kw), [])
        # A copy ends the run; the next run gets its own mail.
        os.remove(ssd.ENGINE_CHANGES)
        self.put_status(result="ok", last_clone=self.NOW + 2 * D,
                        finished=self.NOW + 2 * D)
        self.assertEqual(self.watch(self.NOW + 2 * D + 60, **kw), [])
        ssd.write_json(ssd.ENGINE_CHANGES, {
            "since": self.NOW + 6 * D - 3600, "first": self.NOW + 2 * D + 3600,
            "areas": ["/usr"]})
        self.assertEqual(len(self.watch(self.NOW + 6 * D, **kw)), 1)

    def test_keeps_changing_not_mailed_when_stale(self):
        # The out-of-date mail already says it; one mail, not two.
        D = 86400
        self.put_status(result="skipped", last_clone=self.NOW - 9 * D,
                        finished=self.NOW - 3600)
        ssd.write_json(ssd.ENGINE_CHANGES, {
            "since": self.NOW - 3600, "first": self.NOW - 9 * D,
            "areas": ["/etc"]})
        sent = self.watch(staledays=7, settledays=2)
        self.assertEqual(len(sent), 1)
        self.assertIn("out of date", sent[0])

    def test_failure_mailed_once(self):
        self.put_status(result="failed", exit=1, finished=self.NOW - 60,
                        last_clone=self.NOW - 86400, message="rsync error")
        self.assertEqual(len(self.watch()), 1)
        self.assertIn("FAILED", self.mails[0])
        self.assertEqual(self.watch(), [])
        # The next failure is a new event.
        self.put_status(result="failed", exit=1, finished=self.NOW + 60,
                        last_clone=self.NOW - 86400)
        self.assertEqual(len(self.watch(self.NOW + 120)), 1)

    def test_unrecognised_standby_mailed_once(self):
        self.put_status(result="refused", exit=ssd.EXIT_UNCONFIRMED,
                        trigger="timer", finished=self.NOW - 60,
                        last_clone=self.NOW - 3600)
        self.assertEqual(len(self.watch()), 1)
        self.assertIn("NOTHING was copied", self.mails[0])
        self.assertEqual(self.watch(self.NOW + 86400), [])
        # A good Copy now ends it; the next refusal is a new event.
        self.put_status(result="ok", exit=0, finished=self.NOW + 90000,
                        last_clone=self.NOW + 90000)
        self.assertEqual(self.watch(self.NOW + 90060), [])
        self.put_status(result="refused", exit=ssd.EXIT_UNCONFIRMED,
                        finished=self.NOW + 99000, last_clone=self.NOW + 90000)
        self.assertEqual(len(self.watch(self.NOW + 99060)), 1)

    def test_stale_mailed_daily(self):
        self.put_status(result="ok", last_clone=self.NOW - 5 * 86400,
                        finished=self.NOW - 5 * 86400)
        self.assertEqual(len(self.watch()), 1)
        self.assertEqual(self.watch(self.NOW + 3600), [])
        self.assertEqual(len(self.watch(self.NOW + 86400)), 1)

    def test_nothing_without_notifications(self):
        self.put_status(result="failed", exit=1, finished=self.NOW)
        self.assertEqual(self.watch(notify=False), [])

    def test_standby_boot_mailed_once_per_boot(self):
        self.devices = [system_disk("sda", SPARE)]
        with open(ssd.BOOT_ID, "w") as f:
            f.write("boot-1\n")
        self.put_status(result="ok", last_clone=self.NOW - 10 * 86400)
        sent = self.watch()
        self.assertEqual(len(sent), 1)
        self.assertIn("STANDBY", sent[0])
        self.assertEqual(self.watch(self.NOW + 3600), [])
        # Nothing protects it: a reminder once a day.
        sent = self.watch(self.NOW + 86400)
        self.assertEqual(len(sent), 1)
        self.assertIn("STILL", sent[0])
        self.assertEqual(self.watch(self.NOW + 86400 + 60), [])
        with open(ssd.BOOT_ID, "w") as f:
            f.write("boot-2\n")
        sent = self.watch(self.NOW + 86400 + 120)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("STILL", sent[0])

    def test_failed_mail_retried(self):
        self.put_status(result="failed", exit=1, finished=self.NOW,
                        last_clone=self.NOW - 3600)
        ssd.watch(self.NOW, lambda s, b: False, self.devices, config())
        self.assertEqual(len(self.watch()), 1)


STICK_A = "STICKSERIAL0A"
STICK_B = "STICKSERIAL0B"
MiB = 1024 ** 2


def split_system():
    """The split layout: / on an M.2, ESP and /boot on a USB stick."""
    m2 = disk("sda", MAIN, [
        part("sda1", "ext4", mounts=["/"], size=460 * GiB),
        part("sda5", "swap", mounts=["[SWAP]"], size=2 * GiB)])
    stick = disk("sdb", STICK_A, [
        part("sdb1", "vfat", label="OMVEFI_A", mounts=["/boot/efi"],
             size=512 * MiB),
        part("sdb2", "ext4", label="omvboot-a", mounts=["/boot"],
             size=2 * GiB)], size=115 * GiB, tran="usb",
        model="DataTraveler 3.0")
    return [m2, stick]


def stick_copy(name="sdc", serial=STICK_B):
    return disk(name, serial, [
        part(name + "1", "vfat", label="STANDBY_EFI", size=512 * MiB),
        part(name + "2", "ext4", label="omv-standby-boot", size=2 * GiB)],
        size=115 * GiB, tran="usb", model="DataTraveler 3.0")


def split_root_copy(name="sdd", serial=SPARE):
    return disk(name, serial, [
        part(name + "1", "swap", label="standby-swap", size=2 * GiB),
        part(name + "2", "ext4", label="omv-standby", size=460 * GiB)])


class TestSplitLayout(Temp):
    def test_layout(self):
        info = ssd.layout(split_system(), machine="x86_64", efi=True)
        self.assertTrue(info["supported"])
        self.assertEqual(info["kind"], "split")
        self.assertEqual(info["boot_disk"]["serial"], STICK_A)
        self.assertEqual(info["boot_size"], 2 * GiB)

    def test_boot_partition_on_the_system_disk_refused(self):
        d = system_disk()
        d["children"].append(part("sda4", "ext4", mounts=["/boot"]))
        info = ssd.layout([d], machine="x86_64", efi=True)
        self.assertEqual(info["reason"], "bootpart")

    def test_boot_and_esp_on_different_sticks_refused(self):
        m2, stick = split_system()
        esp = stick["children"].pop(0)
        other = disk("sdx", "OTHER", [esp], tran="usb")
        info = ssd.layout([m2, stick, other], machine="x86_64", efi=True)
        self.assertEqual(info["reason"], "bootpart")

    def rows(self, devices, **kw):
        with open(ssd.CONFIG, "w") as f:
            json.dump(config(**kw), f)
        rows = ssd.disk_rows(devices, used=30 * GiB, omv_uuids=set())
        return {r["devicefile"]: r for r in rows}

    def test_disks(self):
        empty_stick = disk("sdc", STICK_B, size=115 * GiB, tran="usb")
        empty_m2 = disk("sdd", SPARE)
        rows = self.rows(split_system() + [empty_stick, empty_m2])
        self.assertEqual(rows["/dev/sda"]["role"], "system")
        self.assertEqual(rows["/dev/sdb"]["role"], "system")
        self.assertFalse(rows["/dev/sdb"]["boot_eligible"])
        # An empty disk can take either part; both are big enough here.
        self.assertTrue(rows["/dev/sdc"]["boot_eligible"])
        self.assertTrue(rows["/dev/sdd"]["eligible"])
        self.assertTrue(rows["/dev/sdd"]["split"])

    def test_small_stick_only_for_boot(self):
        small = disk("sdc", STICK_B, size=8 * GiB, tran="usb")
        rows = self.rows(split_system() + [small])
        self.assertEqual(rows["/dev/sdc"]["role"], "empty")
        self.assertFalse(rows["/dev/sdc"]["eligible"])
        self.assertTrue(rows["/dev/sdc"]["boot_eligible"])

    def test_earlier_copies(self):
        rows = self.rows(split_system() + [stick_copy(), split_root_copy()],
                         bootserial=STICK_B)
        self.assertEqual(rows["/dev/sdc"]["role"], "bootclone")
        self.assertTrue(rows["/dev/sdc"]["boot_eligible"])
        self.assertFalse(rows["/dev/sdc"]["eligible"])
        self.assertTrue(rows["/dev/sdc"]["bootselected"])
        self.assertEqual(rows["/dev/sdd"]["role"], "clone")
        self.assertTrue(rows["/dev/sdd"]["eligible"])

    def test_stick_copy_not_offered_on_a_single_disk_system(self):
        rows = self.rows([system_disk(), stick_copy()])
        self.assertEqual(rows["/dev/sdc"]["role"], "bootclone")
        self.assertFalse(rows["/dev/sdc"]["eligible"])
        self.assertFalse(rows["/dev/sdc"]["boot_eligible"])

    def test_stick_with_extra_partition_refused(self):
        s = stick_copy()
        s["children"].append(part("sdc3", "ext4", label="photos"))
        rows = self.rows(split_system() + [s])
        self.assertEqual(rows["/dev/sdc"]["role"], "data")

    def status(self, devices, cmdline="", **kw):
        self.fake_engine()
        return ssd.status(devices, config(**kw), now=2_000_000_000,
                          cmdline=cmdline)

    def test_status_needs_the_stick(self):
        devs = split_system() + [stick_copy(), split_root_copy()]
        st = self.status(devs)
        self.assertEqual(st["state"], "unconfigured")
        self.assertFalse(st["can_clone"])
        self.put_status(result="ok", last_clone=2_000_000_000 - 60,
                        finished=2_000_000_000 - 60)
        st = self.status(devs, bootserial=STICK_B)
        self.assertEqual(st["state"], "ok")
        self.assertEqual(st["layout"], "split")
        self.assertEqual(st["standby_boot"]["devicefile"], "/dev/sdc")
        self.assertTrue(st["can_clone"])
        st = self.status(split_system() + [split_root_copy()],
                         bootserial=STICK_B)
        self.assertEqual(st["state"], "missing")
        self.assertFalse(st["can_clone"])

    def test_running_from_the_standby(self):
        devs = split_system() + [stick_copy(), split_root_copy()]
        st = self.status(devs, cmdline="ro quiet os_clone=standby",
                         bootserial=STICK_B)
        self.assertEqual(st["state"], "onstandby")
        self.assertFalse(st["can_clone"])
        # Started from the standby stick with the main M.2 as /: still
        # the standby (never copy over it).
        st = self.status(devs, bootserial=STICK_A)
        self.assertTrue(st["booted_from_standby"])

    def test_scheduled_run_needs_the_stick(self):
        self.fake_engine()
        ok, why = ssd.may_run_scheduled(config(), split_system())
        self.assertFalse(ok)
        self.assertIn("stick", why)
        ok, _ = ssd.may_run_scheduled(config(bootserial=STICK_B),
                                      split_system())
        self.assertTrue(ok)


EFIBOOTMGR = """BootCurrent: 0005
BootNext: 0003
Timeout: 1 seconds
BootOrder: 0005,0003,0009,0001
Boot0001   USB DISK MODULE PMAP\tBBS(HD,,0x0)0000424f
Boot0003* OMV standby\tHD(1,MBR,0x314b8645,0x800,0x100000)/File(\\EFI\\debian\\grubx64.efi)
Boot0005* OMV main    HD(1,MBR,0xa040a7ed,0x800,0x100000)/File(\\EFI\\debian\\grubx64.efi)
Boot0009* KingstonDataTraveler 3.0PMAP\tBBS(HD,,0x0)0000424f
Boot000A* Not in the order\tHD(1)
"""


class TestBootOrder(Temp):
    def test_parse(self):
        order = ssd.parse_boot_order(EFIBOOTMGR)
        self.assertEqual([e["num"] for e in order],
                         ["0005", "0003", "0009", "0001"])
        self.assertEqual([e["label"] for e in order],
                         ["OMV main", "OMV standby",
                          "KingstonDataTraveler 3.0PMAP", "USB DISK MODULE PMAP"])
        self.assertTrue(order[0]["current"])
        self.assertTrue(order[1]["next"])
        self.assertEqual([e["active"] for e in order],
                         [True, True, True, False])

    def test_status_shows_it(self):
        order = ssd.parse_boot_order(EFIBOOTMGR)
        self.patch("read_boot_order", lambda: order)
        st = ssd.status([system_disk(), clone_disk()], config(), cmdline="")
        self.assertEqual(st["boot_order"], order)
        self.assertTrue(st["bootentry"])
        st = ssd.status([system_disk(), clone_disk()],
                        config(bootentry=False), cmdline="")
        self.assertFalse(st["bootentry"])

    def test_boot_entry_on_unless_turned_off(self):
        self.assertTrue(ssd.load_config()["bootentry"])
        with open(ssd.CONFIG, "w") as f:
            json.dump({"bootentry": False}, f)
        self.assertFalse(ssd.load_config()["bootentry"])


class TestRebuild(Temp):
    """Running from the standby (sda): empty disks can take the rebuilt
    main system, and only they."""
    NEW = "NEWDISKSERIAL"

    def setUp(self):
        super().setUp()
        self.patch("omv_mount_uuids", lambda: set())
        self.patch("root_used_bytes", lambda: 30 * GiB)
        with open(ssd.ENGINE_STAMP, "w") as f:
            f.write("cloned=1\ncloned_at=x\nfrom=%s\n" % MAIN)
        self.devices = [
            system_disk("sda", SPARE),          # the running standby
            disk("sdb", self.NEW),              # new and empty
            disk("sdc", MAIN),                  # the old main, wiped
            disk("sdd", "DATASERIAL", [part("sdd1", "ext4")]),
        ]

    def rows(self, cmdline=ssd.MARKER):
        return {r["devicefile"]: r for r in ssd.disk_rows(
            self.devices, config(), used=30 * GiB, omv_uuids=set(),
            cmdline=cmdline)}

    def test_only_empty_disks_on_the_standby(self):
        rows = self.rows()
        self.assertTrue(rows["/dev/sdb"]["rebuild_eligible"])
        # The wiped old main disk is still never offered as the standby,
        # but it may take the rebuilt main system.
        self.assertEqual(rows["/dev/sdc"]["role"], "mainsystem")
        self.assertFalse(rows["/dev/sdc"]["eligible"])
        self.assertTrue(rows["/dev/sdc"]["rebuild_eligible"])
        self.assertFalse(rows["/dev/sdd"]["rebuild_eligible"])
        self.assertFalse(rows["/dev/sda"]["rebuild_eligible"])
        self.assertFalse(any(r["rebuild_boot_eligible"]
                             for r in rows.values()))   # one-disk layout

    def test_nothing_on_the_main_system(self):
        self.devices[0] = system_disk("sda", MAIN)
        self.devices[2] = disk("sdc", "OTHEREMPTY")
        rows = self.rows(cmdline="")
        self.assertTrue(rows["/dev/sdb"]["eligible"])
        self.assertFalse(any(r["rebuild_eligible"] for r in rows.values()))
        self.fake_engine()
        self.assertEqual(ssd.rebuild(self.NEW, devices=self.devices,
                                     config=config(), cmdline=""),
                         ssd.EXIT_USAGE)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))

    def test_rebuild_runs_the_engine(self):
        self.fake_engine()
        self.assertEqual(ssd.rebuild(self.NEW, dry_run=True,
                                     devices=self.devices, config=config(),
                                     cmdline=ssd.MARKER), 0)
        self.assertEqual(self.engine_args_seen(),
                         ["--reverse", "--to", self.NEW, "--dry-run"])

    def test_rebuild_refuses_other_disks(self):
        self.fake_engine()
        for serial in ("DATASERIAL", SPARE, "GONE", ""):
            self.assertEqual(ssd.rebuild(serial, devices=self.devices,
                                         config=config(),
                                         cmdline=ssd.MARKER),
                             ssd.EXIT_TARGET_UNSAFE, serial)
        self.assertEqual(ssd.rebuild(self.NEW, "STICK", devices=self.devices,
                                     config=config(), cmdline=ssd.MARKER),
                         ssd.EXIT_USAGE)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))


class TestNextRun(unittest.TestCase):
    def fake(self, outputs):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            key = "list-timers" if "list-timers" in cmd else "show"
            return subprocess.CompletedProcess(cmd, 0, outputs.get(key, ""),
                                               "")
        return unittest.mock.patch.object(ssd.subprocess, "run", run)

    def test_json_timer_list(self):
        out = json.dumps([{"next": 1796572800000000, "left": 1,
                           "unit": ssd.CLONE_TIMER}])
        with self.fake({"list-timers": out}):
            self.assertEqual(ssd.next_scheduled_run(), 1796572800)

    def test_falls_back_to_show(self):
        with self.fake({"list-timers": "garbage", "show": "@1796572800"}):
            self.assertEqual(ssd.next_scheduled_run(), 1796572800)

    def test_systemd_257_show_is_ignored(self):
        with self.fake({"show": "Mon 2026-12-07 03:00:00 AEDT"}):
            self.assertIsNone(ssd.next_scheduled_run())

    def test_timer_not_running(self):
        out = json.dumps([{"next": 0, "unit": ssd.CLONE_TIMER}])
        with self.fake({"list-timers": out}):
            self.assertIsNone(ssd.next_scheduled_run())


class TestPause(Temp):
    NOW = 2_000_000_000

    def setUp(self):
        super().setUp()
        self.fake_engine()
        self.put_status(result="ok", last_clone=self.NOW - 60,
                        finished=self.NOW - 60)

    def status(self, **kw):
        return ssd.status([system_disk(), clone_disk()], config(**kw),
                          now=self.NOW, cmdline="")

    def test_manual_pause_and_resume(self):
        self.assertTrue(self.status()["can_pause"])
        ssd.pause("manual", now=self.NOW)
        st = self.status()
        self.assertEqual(st["state"], "paused")
        self.assertFalse(st["can_clone"])
        self.assertFalse(st["can_pause"])
        self.assertTrue(st["can_resume"])
        ok, why = ssd.may_run_scheduled(config(), [system_disk(), clone_disk()])
        self.assertFalse(ok)
        self.assertIn("paused", why)
        self.assertEqual(ssd.apt_hook(config(), [system_disk(), clone_disk()]), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "args")))
        ssd.resume()
        self.assertEqual(self.status()["state"], "ok")
        # The next copy may overwrite a started standby, once.
        self.assertEqual(ssd.run_engine("clone", "timer"), 0)
        self.assertIn("--overwrite-started", self.engine_args_seen())
        ssd.run_engine("clone", "timer")
        self.assertNotIn("--overwrite-started", self.engine_args_seen())

    def test_engine_finds_started_standby_pauses(self):
        self.fake_engine(ssd.EXIT_STANDBY_STARTED)
        self.assertEqual(ssd.run_engine("clone", "timer"),
                         ssd.EXIT_STANDBY_STARTED)
        st = self.status()
        self.assertEqual(st["state"], "paused")
        self.assertEqual(st["pause_reason"], "started")

    def test_apt_goes_ahead_when_standby_was_started(self):
        self.fake_engine(ssd.EXIT_STANDBY_STARTED)
        self.assertEqual(ssd.apt_hook(config(), [system_disk(), clone_disk()]), 0)
        self.assertTrue(ssd.read_pause()["paused"])

    def test_failed_overwrite_keeps_permission(self):
        ssd.pause("started")
        ssd.resume()
        self.fake_engine(1)
        ssd.run_engine("clone", "manual")
        self.assertTrue(ssd.read_pause()["overwrite"])

    def test_standby_shows_its_copy_date(self):
        os.remove(ssd.ENGINE_STATUS)        # not copied to the standby
        os.makedirs(os.path.dirname(ssd.ENGINE_STAMP), exist_ok=True)
        with open(ssd.ENGINE_STAMP, "w") as f:
            f.write("cloned=%d\ncloned_at=x\nfrom=y\n" % (self.NOW - 600))
        st = ssd.status([system_disk(serial=SPARE)], config(), now=self.NOW,
                        cmdline="")
        self.assertTrue(st["booted_from_standby"])
        self.assertEqual(st["last_clone"], self.NOW - 600)

    def test_rebuilt_main_pauses_at_once(self):
        with open(ssd.ENGINE_REBUILT, "w") as f:
            f.write("%d\n" % (self.NOW - 3600))
        self.assertTrue(ssd.adopt_rebuild())
        st = self.status()
        self.assertEqual(st["state"], "paused")
        self.assertEqual(st["pause_reason"], "started")
        self.assertEqual(st["paused_since"], self.NOW - 3600)
        self.assertFalse(os.path.exists(ssd.ENGINE_REBUILT))
        # Once only: a resume is not undone by a later run.
        ssd.resume()
        self.assertFalse(ssd.adopt_rebuild())
        self.assertEqual(self.status()["state"], "ok")

    def test_every_command_adopts_a_rebuild(self):
        with open(ssd.ENGINE_REBUILT, "w") as f:
            f.write("0\n")
        self.patch("may_run_scheduled", lambda *a, **k: (False, "paused"))
        ssd.main(["run", "clone", "--trigger", "timer"])
        self.assertTrue(ssd.read_pause()["paused"])
        self.assertFalse(os.path.exists(ssd.ENGINE_REBUILT))

    def test_standby_marks_itself_started(self):
        cfg = config()
        ssd.watch(now=self.NOW, mail=lambda s, b: True,
                  devices=[system_disk(serial=SPARE)], config=cfg)
        self.assertEqual(read(ssd.ENGINE_STARTED).strip(), str(self.NOW))

    def test_main_does_not_mark(self):
        ssd.watch(now=self.NOW, mail=lambda s, b: True,
                  devices=[system_disk(), clone_disk()], config=config())
        self.assertFalse(os.path.exists(ssd.ENGINE_STARTED))

    def test_automatic_pause_mailed_once(self):
        ssd.pause("started", now=self.NOW - 10)
        sent = []
        mail = lambda s, b: sent.append(s) or True
        devs = [system_disk(), clone_disk()]
        ssd.watch(now=self.NOW, mail=mail, devices=devs, config=config())
        ssd.watch(now=self.NOW + 3600, mail=mail, devices=devs,
                  config=config())
        self.assertEqual(len([x for x in sent if "PAUSED" in x]), 1)


class TestPackaging(unittest.TestCase):
    """Versions, datamodel and workbench files agree with each other."""

    PEP440ISH = re.compile(r"^\d+(\.\d+)*$")

    def test_changelog_version(self):
        with open(os.path.join(ROOT, "debian", "changelog")) as f:
            version = re.match(r"\S+ \(([^)]+)\)", f.readline()).group(1)
        self.assertRegex(version, self.PEP440ISH)

    def test_migration_versions(self):
        d = os.path.join(OMV, "confdb", "migrations.d")
        for name in os.listdir(d) if os.path.isdir(d) else []:
            version = name.rsplit("_", 1)[1][:-len(".sh")]
            self.assertRegex(version, self.PEP440ISH, name)

    def defaults(self):
        with open(os.path.join(OMV, "datamodels",
                               "conf.service.standbysystemdisk.json")) as f:
            return {k: v["default"] for k, v in
                    json.load(f)["properties"].items()}

    def test_schedule_is_valid_oncalendar(self):
        # systemd rejects '*' as a weekday ("* *-*-* 03:00:00").
        sls = read(os.path.join(ROOT, "srv/salt/omv/deploy/"
                                "standbysystemdisk/default.sls"))
        m = re.search(r"set weekday = (\{.*?\})", sls)
        weekday = ast.literal_eval(m.group(1))
        fmt = re.search(r"set oncalendar = '([^']*%02d[^']*)'", sls).group(1)
        for schedule, day in weekday.items():
            spec = fmt % (day, 3)
            self.assertRegex(spec, r"^((Mon|Tue|Wed|Thu|Fri|Sat|Sun) )?"
                             r"\*-\*-\* \d\d:00:00$", schedule)

    def test_dashboard_widget_uses_datasource(self):
        # OMV 8.10 reads a widget's data from dataSource; the classic UI
        # and Atrium UI store the chosen widgets by id, so it never changes.
        try:
            import yaml
        except ImportError:
            self.skipTest("python3-yaml not installed")
        data = yaml.safe_load(read(os.path.join(
            ROOT, "usr/share/openmediavault/workbench/dashboard.d",
            "standbysystemdisk.yaml")))["data"]
        self.assertEqual(data["id"], "5c9e1b74-3a2f-4d86-b0e7-2f8a6d4c1e93")
        self.assertEqual(data["dataSource"], {
            "kind": "datastore",
            "proxy": {"service": "StandbySystemDisk",
                      "get": {"method": "getDashboard"}}})
        self.assertNotIn("request", data)
        self.assertNotIn("store", data)
        self.assertNotIn("store", data["grid"])
        self.assertRegex(read(os.path.join(ROOT, "debian/control")),
                         r"openmediavault \(>= 8\.10\.0\)")

    def test_form_pages_that_load_data_are_editing_routes(self):
        # OMV loads a form page's data only on a route with editing: true.
        try:
            import yaml
        except ImportError:
            self.skipTest("python3-yaml not installed")
        wb = os.path.join(ROOT, "usr/share/openmediavault/workbench")
        loads = set()
        for path in glob.glob(os.path.join(wb, "component.d", "*.yaml")):
            data = yaml.safe_load(read(path))["data"]
            if data.get("type") == "formPage" and \
                    data["config"].get("request", {}).get("get"):
                loads.add(data["name"])
        self.assertTrue(loads)
        for path in glob.glob(os.path.join(wb, "route.d", "*.yaml")):
            data = yaml.safe_load(read(path))["data"]
            if data["component"] in loads:
                self.assertTrue(data.get("editing"), path)

    def test_page_constraints_name_form_fields(self):
        # OMV evaluates show/hide rules and button rules against form
        # values only, and cannot show or hide a hint at all.
        try:
            import yaml
        except ImportError:
            self.skipTest("python3-yaml not installed")

        def props(c):
            if isinstance(c, dict):
                found = [c["prop"]] if "prop" in c else []
                return found + [p for v in c.values() for p in props(v)]
            if isinstance(c, list):
                return [p for v in c for p in props(v)]
            return []
        pages = glob.glob(os.path.join(
            ROOT, "usr/share/openmediavault/workbench/component.d/*.yaml"))
        for path in pages:
            data = yaml.safe_load(read(path))["data"]
            if data.get("type") != "formPage":
                continue
            fields = data["config"].get("fields", [])
            names = {f.get("name") for f in fields}
            for f in fields:
                for m in f.get("modifiers") or []:
                    self.assertNotEqual(f["type"], "hint", (path, m))
                    for p in props(m.get("constraint")):
                        self.assertIn(p, names, (path, f.get("name")))
                        # OMV never re-checks a rule on the field itself.
                        self.assertNotEqual(p, f.get("name"), path)
            for b in data["config"].get("buttons", []):
                for p in props(b.get("enabledConstraint")):
                    self.assertIn(p, names, (path, b.get("text")))

    def test_form_defaults_match_datamodel(self):
        defaults = self.defaults()
        page = os.path.join(OMV, "workbench", "component.d",
                            "omv-system-standbysystemdisk-settings-form-page.yaml")
        name, checked = None, set()
        for line in read(page).splitlines():
            line = line.strip()
            if line.startswith("- type:"):
                name = None
            elif line.startswith("name:"):
                name = line.split(":", 1)[1].strip()
            elif line.startswith("value:") and name in defaults:
                value = line.split(":", 1)[1].strip().strip('"')
                expected = defaults[name]
                if isinstance(expected, bool):
                    expected = "true" if expected else "false"
                self.assertEqual(value, str(expected), name)
                checked.add(name)
        self.assertEqual(checked, set(defaults))

    def test_rpc_params_match_datamodel(self):
        with open(os.path.join(OMV, "datamodels",
                               "rpc.standbysystemdisk.json")) as f:
            rpc = {r["id"]: r for r in json.load(f)}
        params = rpc["rpc.standbysystemdisk.setsettings"]["params"]
        names = set(params["properties"]) - {"confirmserial",
                                              "confirmbootserial"}
        self.assertEqual(names, set(self.defaults()))

    def test_serial_patterns(self):
        # Some USB sticks report a 120-character serial number.
        found = {}
        with open(os.path.join(OMV, "datamodels",
                               "conf.service.standbysystemdisk.json")) as f:
            props = json.load(f)["properties"]
        for name in ("standbyserial", "standbybootserial"):
            found["conf." + name] = props[name]["pattern"]
        with open(os.path.join(OMV, "datamodels",
                               "rpc.standbysystemdisk.json")) as f:
            rpc = {r["id"]: r for r in json.load(f)}
        for rid, r in rpc.items():
            for name, p in r["params"].get("properties", {}).items():
                if name.endswith("serial") and not name.startswith("confirm"):
                    found[rid + "." + name] = p["pattern"]
        self.assertEqual(len(found), 6, found)
        self.assertEqual(len(set(found.values())), 1, found)
        pattern = re.compile(next(iter(found.values())))
        for good in ("", "WD-WX12345678", "0101" + "ab12" * 29,
                     "A" * 256):
            self.assertTrue(pattern.match(good), good)
        for bad in ("A" * 257, "abc def", 'a"b', "a$b", "a;b", "a\nb"):
            self.assertFalse(pattern.match(bad), bad)

    def test_routes_navigation_components(self):
        wb = os.path.join(OMV, "workbench")
        components = {os.path.basename(p)[:-5] for p in
                      glob.glob(os.path.join(wb, "component.d", "*.yaml"))}
        urls = set()
        for path in glob.glob(os.path.join(wb, "route.d", "*.yaml")):
            text = read(path)
            urls.add(re.search(r'url: "([^"]+)"', text).group(1))
            component = re.search(r"component: (\S+)", text).group(1)
            self.assertIn(component, components, path)
        for path in glob.glob(os.path.join(wb, "navigation.d", "*.yaml")):
            url = re.search(r'url: "([^"]+)"', read(path)).group(1)
            self.assertIn(url, urls, path)

    def test_rpc_methods_used_exist(self):
        rpc = read(os.path.join(OMV, "engined", "rpc",
                                "standbysystemdisk.inc"))
        registered = set(re.findall(r'registerMethod\("(\w+)"\)', rpc))
        used = set()
        for path in glob.glob(os.path.join(OMV, "workbench", "*", "*.yaml")):
            used |= set(re.findall(r"method: (\w+)", read(path)))
        self.assertTrue(used)
        self.assertLessEqual(used, registered)

    def test_unit_commands_exist(self):
        commands = set()
        for path in glob.glob(os.path.join(ROOT, "debian", "*.service")):
            commands |= set(re.findall(
                r"omv-standbysystemdisk (\S+)", read(path)))
        self.assertEqual(commands, {"may-run-scheduled", "run", "watch"})
        for command in commands:
            with unittest.mock.patch("sys.stderr"), \
                    unittest.mock.patch("sys.stdout"), \
                    self.assertRaises(SystemExit) as cm:
                ssd.main([command, "--help"])
            self.assertEqual(cm.exception.code, 0)

    def test_prerm_stops_timers_salt_enabled(self):
        """Salt enables the timers, so dpkg's remove must undo it."""
        prerm = read(os.path.join(ROOT, "debian", "prerm"))
        rules = read(os.path.join(ROOT, "debian", "rules"))
        self.assertIn("--no-start", rules)
        for timer in ("standbysystemdisk-clone.timer",
                      "standbysystemdisk-watch.timer"):
            self.assertIn(timer, prerm)
        self.assertIn("deb-systemd-invoke stop", prerm)
        self.assertIn("deb-systemd-helper disable", prerm)
        # A running clone is left to finish.
        self.assertNotIn("standbysystemdisk-clone.service", prerm)
        # No check of the file mode: the omv-extras fork keeps maintainer
        # scripts 0644, and dh_fixperms makes them 0755 in the package.

    def test_yaml_parses(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("python3-yaml not installed")
        files = glob.glob(os.path.join(OMV, "workbench", "**", "*.yaml"),
                          recursive=True)
        for path in files:
            with open(path) as f:
                self.assertIsInstance(yaml.safe_load(f), dict, path)

    def test_disks_table_shows_device_strings_as_text(self):
        # A device reports its own model and serial number; without a text
        # cell template the table would render a '<' in them as HTML.
        try:
            import yaml
        except ImportError:
            self.skipTest("python3-yaml not installed")
        page = os.path.join(
            OMV, "workbench", "component.d",
            "omv-system-standbysystemdisk-disks-datatable-page.yaml")
        columns = {c["prop"]: c for c in
                   yaml.safe_load(read(page))["data"]["config"]["columns"]}
        for prop in ("model", "serial", "statustext"):
            self.assertEqual(columns[prop].get("cellTemplateName"), "text",
                             prop)

    def test_salt_writes_what_os_clone_reads(self):
        sls = read(os.path.join(ROOT, "srv", "salt", "omv", "deploy",
                                "standbysystemdisk", "default.sls"))
        written = set(re.findall(r"^\s+([A-Z_]+)=\"", sls, re.M))
        engine = read(os.path.join(ROOT, "usr", "sbin", "os-clone"))
        read_keys = set(re.findall(r'conf\.get\("([A-Z_]+)"', engine))
        for key in ("STANDBY_ROOT_SERIAL", "STANDBY_BOOT_SERIAL",
                    "HOLD_AFTER_UPDATE_DAYS", "MAIL_ON_FAILURE",
                    "SCHEDULED_COPY",
                    "NVRAM_LABEL", "EXCLUDES_FILE"):
            self.assertIn(key, written)
            self.assertIn(key, read_keys)

    def test_labels_agree_with_os_clone(self):
        engine = read(os.path.join(ROOT, "usr", "sbin", "os-clone"))
        for name, value in (("L_ROOT", ssd.STANDBY_LABEL),
                            ("L_BOOT", ssd.BOOT_LABEL),
                            ("L_ESP", ssd.ESP_LABEL),
                            ("L_SWAP", ssd.SWAP_LABEL),
                            ("MARKER", ssd.MARKER)):
            self.assertRegex(engine, r'(?m)^%s = "%s"' % (name, re.escape(value)))

    def test_lock_agrees_with_os_clone(self):
        # In a directory only root may enter (os-clone's open_lock).
        engine = read(os.path.join(ROOT, "usr", "sbin", "os-clone"))
        self.assertRegex(engine, r'(?m)^LOCK_DIR = "%s"$' % re.escape(
            os.path.dirname(ssd.ENGINE_LOCK)))
        self.assertRegex(engine, r'(?m)^LOCK = LOCK_DIR \+ "/%s"$' % re.escape(
            os.path.basename(ssd.ENGINE_LOCK)))

    def test_helper_is_executable(self):
        self.assertTrue(os.stat(HELPER).st_mode & stat.S_IXUSR)

    def test_standby_badge_is_a_32px_png_with_its_source(self):
        # rEFInd draws /.VolumeBadge.png at 32x32; os-clone copies this one.
        base = os.path.join(ROOT, "usr", "share", "os-clone")
        with open(os.path.join(base, "standby-badge.png"), "rb") as f:
            head = f.read(24)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(head[12:16], b"IHDR")
        self.assertEqual((int.from_bytes(head[16:20], "big"),
                          int.from_bytes(head[20:24], "big")), (32, 32))
        self.assertTrue(os.path.isfile(os.path.join(base,
                                                    "standby-badge.svg")))


if __name__ == "__main__":
    unittest.main()
