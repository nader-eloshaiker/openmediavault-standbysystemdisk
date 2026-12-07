<?php
/**
 * This file is part of openmediavault-standbysystemdisk.
 *
 * openmediavault-standbysystemdisk is free software: you can redistribute it
 * and/or modify it under the terms of the GNU General Public License as
 * published by the Free Software Foundation, either version 3 of the
 * License, or any later version.
 *
 * openmediavault-standbysystemdisk is distributed in the hope that it will be
 * useful, but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with openmediavault-standbysystemdisk. If not, see
 * <http://www.gnu.org/licenses/>.
 */

/**
 * Everything about disks and runs comes from omv-standbysystemdisk (the
 * helper), which is also the only thing that starts the clone tool. This
 * file adds the words and the checks on what the admin chose.
 */
class OMVRpcServiceStandbySystemDisk extends \OMV\Rpc\ServiceAbstract
{
	const HELPER = "/usr/sbin/omv-standbysystemdisk";

	// Engine exit statuses (docs/engine-contract.md).
	const EXIT_ON_STANDBY = 3;
	const EXIT_TARGET_UNSAFE = 4;
	const EXIT_NO_STANDBY = 5;
	const EXIT_BUSY = 6;
	const EXIT_CHECK_PROBLEMS = 8;
	const EXIT_UNSUPPORTED = 9;
	const EXIT_STANDBY_STARTED = 10;

	public function getName()
	{
		return "StandbySystemDisk";
	}

	public function initialize()
	{
		$this->registerMethod("getSettings");
		$this->registerMethod("setSettings");
		$this->registerMethod("getDisks");
		$this->registerMethod("getStatus");
		$this->registerMethod("getDashboard");
		$this->registerMethod("cloneNow");
		$this->registerMethod("check");
		$this->registerMethod("pause");
		$this->registerMethod("resume");
		$this->registerMethod("togglePause");
		$this->registerMethod("repairBootOrder");
		$this->registerMethod("getRebuild");
		$this->registerMethod("rebuild");
	}

	public function getSettings($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$db = \OMV\Config\Database::getInstance();
		$result = $db->getAssoc("conf.service.standbysystemdisk");
		// The page asks for typed confirmation while a chosen device
		// differs from the saved one.
		$result['currentserial'] = $result['standbyserial'];
		$result['confirmserial'] = "";
		$result['currentbootserial'] = $result['standbybootserial'];
		$result['confirmbootserial'] = "";
		// The split layout (ESP and /boot on a stick) needs a standby
		// stick too; the page shows that choice only then.
		$status = $this->helper(["status", "--json"]);
		$result['split'] = ($status['layout'] ?? "") === "split";
		return $result;
	}

	public function setSettings($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$this->validateMethodParams($params, "rpc.standbysystemdisk.setsettings");
		$db = \OMV\Config\Database::getInstance();
		$object = $db->get("conf.service.standbysystemdisk");
		$serial = $params['standbyserial'];
		$bootSerial = $params['standbybootserial'];
		$status = $this->helper(["status", "--json"]);
		$split = ($status['layout'] ?? "") === "split";
		if (!$split) {
			$bootSerial = $params['standbybootserial'] = "";
		}
		if ($params['enable']) {
			if (empty($status['supported'])) {
				throw new \OMV\Exception(sprintf(gettext(
					"This system cannot have a standby disk: %s"),
					$this->unsupportedText($status['unsupported'] ?? "")));
			}
			if ($serial === "") {
				throw new \OMV\Exception(gettext(
					"Choose the disk that holds the standby copy."));
			}
			if ($split && $bootSerial === "") {
				throw new \OMV\Exception(gettext(
					"Choose the stick that holds the standby's boot files."));
			}
		}
		if ($serial !== "" && $serial === $bootSerial) {
			throw new \OMV\Exception(gettext(
				"The standby disk and the standby boot stick must be two different devices."));
		}
		if ($params['copywhen'] === "always") {
			if ($params['aptclone'] && $params['holddays'] >= $params['staledays']) {
				throw new \OMV\Exception(gettext(
					"Warn about an old copy only after the copy from before an update is no longer kept: choose a longer warning time or a shorter keep time."));
			}
		} else {
			// A settled change is copied at the first scheduled run after
			// it has settled: up to a day (or a week) later.
			$period = ["daily" => 1, "weekly" => 7][$params['schedule']] ?? 0;
			if ($period && $params['staledays'] <= $params['settledays'] + $period) {
				throw new \OMV\Exception(gettext(
					"Warn about an old copy only after a settled change can have been copied: choose a longer warning time or a shorter settle time."));
			}
		}
		$rows = NULL;
		foreach ([
				["standbyserial", "confirmserial", "eligible", gettext("disk")],
				["standbybootserial", "confirmbootserial", "boot_eligible", gettext("stick")],
				] as [$key, $confirm, $flag, $what]) {
			$chosen = $params[$key];
			if ($chosen === "" || $chosen === $object->get($key)) {
				continue;
			}
			// A new standby device: it must be one the helper offers for
			// this part, and the admin must type its serial number.
			$rows = $rows ?? $this->helper(["disks", "--json"]);
			$disk = NULL;
			foreach ($rows as $row) {
				if ($row['serial'] === $chosen) {
					$disk = $row;
				}
			}
			if (is_null($disk) || empty($disk[$flag])) {
				throw new \OMV\Exception(sprintf(gettext(
					"That %s cannot hold this part of the standby copy. See the Disks tab for why."),
					$what));
			}
			if (trim($params[$confirm] ?? "") !== $chosen) {
				throw new \OMV\Exception(sprintf(gettext(
					"Everything on %s (%s) will be erased at the first clone. Type its serial number %s to confirm."),
					$disk['devicefile'], $disk['model'], $chosen));
			}
		}
		$params['excludes'] = $this->cleanExcludes($params['excludes']);
		unset($params['confirmserial'], $params['confirmbootserial']);
		$object->setAssoc($params);
		$db->set($object);
		return $this->getSettings([], $context);
	}

	/**
	 * Whole disks with why each can or cannot hold the standby copy. The
	 * Settings page lists the "selectable" ones only.
	 */
	public function getDisks($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$rows = [];
		$db = \OMV\Config\Database::getInstance();
		$settings = $db->getAssoc("conf.service.standbysystemdisk");
		$current = $settings['standbyserial'];
		$currentBoot = $settings['standbybootserial'];
		$found = $foundBoot = FALSE;
		foreach ($this->helper(["disks", "--json"]) as $row) {
			$mine = $row['serial'] !== "" && $row['serial'] === $current;
			$mineBoot = $row['serial'] !== "" && $row['serial'] === $currentBoot;
			$found = $found || $mine;
			$foundBoot = $foundBoot || $mineBoot;
			$row['statustext'] = $this->roleText($row);
			$row['selectable'] = !empty($row['eligible']) || $mine;
			$row['bootselectable'] = !empty($row['boot_eligible']) || $mineBoot;
			$row['usable'] = !empty($row['eligible']) || !empty($row['boot_eligible']);
			$row['rebuildselectable'] = !empty($row['rebuild_eligible']);
			$row['rebuildbootselectable'] = !empty($row['rebuild_boot_eligible']);
			$row['description'] = $this->diskText($row);
			$rows[] = $row;
		}
		// Keep a chosen device selectable while it is unplugged.
		foreach ([[$current, $found, FALSE], [$currentBoot, $foundBoot, TRUE]]
				as [$serial, $present, $boot]) {
			if ($serial === "" || $present) {
				continue;
			}
			$rows[] = [
				"devicefile" => "",
				"model" => "",
				"serial" => $serial,
				"size" => 0,
				"transport" => "",
				"role" => "missing",
				"eligible" => FALSE,
				"boot_eligible" => FALSE,
				"usable" => FALSE,
				"selectable" => !$boot,
				"bootselectable" => $boot,
				"selected" => !$boot,
				"bootselected" => $boot,
				"statustext" => $boot ?
					gettext("The chosen standby boot stick is not connected.") :
					gettext("The chosen standby disk is not connected."),
				"description" => sprintf(gettext("Serial %s (not connected)"), $serial),
			];
		}
		return $rows;
	}

	/**
	 * The Status page: one flat object of texts and flags.
	 */
	public function getStatus($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		$last = $st['last_run'] ?? NULL;
		$standby = $st['standby'] ?? NULL;
		$root = $st['root_disk'] ?? NULL;
		$attention = $this->attentionText($st);
		$message = $last['message'] ?? "";
		return [
			"hasattention" => "" !== $attention,
			"hasmessage" => "" !== $message,
			"state" => $st['state'] ?? "unknown",
			"statetext" => $this->stateText($st),
			"onstandby" => !empty($st['booted_from_standby']),
			"unsupported" => empty($st['supported']),
			"unsupportedtext" => $this->unsupportedText($st['unsupported'] ?? ""),
			"noengine" => empty($st['engine_installed']),
			"enginetext" => sprintf(gettext(
				"The clone tool %s is not installed yet, so no copy can be made. The settings can be saved already."),
				$st['engine'] ?? "os-clone"),
			"problem" => in_array($st['state'] ?? "", ["failed", "stale", "missing",
				"unconfirmed"]),
			"lastclone" => $this->lastCloneText($st),
			"haspending" => !empty($st['pending']),
			"pendingtext" => $this->pendingText($st),
			"lastrun" => $this->lastRunText($last),
			"lastmessage" => $message,
			"bootedfrom" => !empty($st['booted_from_standby']) ?
				gettext("The STANDBY disk (the copy)") :
				($root ? sprintf(gettext("The main system disk: %s"),
					$this->shortDisk($root['devicefile'] ?? "",
						$root['model'] ?? "", $root['serial'] ?? "")) :
					gettext("Unknown")),
			"standby" => $this->standbyText($standby, $st['serial'] ?? ""),
			"split" => ($st['layout'] ?? "") === "split",
			"standbyboot" => $this->standbyText($st['standby_boot'] ?? NULL,
				$st['bootserial'] ?? ""),
			"scheduletext" => $this->scheduleText($st),
			"hasbootorder" => is_array($st['boot_order'] ?? NULL),
			"bootordertext" => $this->bootOrderText($st),
			"attention" => $attention,
			"nextrun" => $this->whenText($st['next_run'] ?? NULL, TRUE),
			"pausedstarted" => !empty($st['paused']) &&
				($st['pause_reason'] ?? "") === "started",
			"pausedmanual" => !empty($st['paused']) &&
				($st['pause_reason'] ?? "") !== "started",
			"cantoggle" => !empty($st['can_pause']) || !empty($st['can_resume']),
			"canpause" => !empty($st['can_pause']),
			"canresume" => !empty($st['can_resume']),
			"canclone" => !empty($st['can_clone']),
			"cancheck" => !empty($st['can_check']),
			"canrepairboot" => "" !== ($st['boot_problem'] ?? ""),
		];
	}

	/**
	 * Everything that needs the admin's attention, one paragraph each;
	 * empty when all is well. OMV form hints cannot be shown or hidden by
	 * a constraint (they have no form control), so the Status page shows
	 * this one field, and only when it is not empty.
	 */
	private function attentionText(array $st)
	{
		$lines = [];
		$state = $st['state'] ?? "";
		if (empty($st['supported'])) {
			$lines[] = sprintf(gettext("This system cannot have a standby disk: %s"),
				$this->unsupportedText($st['unsupported'] ?? ""));
		}
		if (!empty($st['booted_from_standby'])) {
			$lines[] = gettext(
				"This NAS is running from the STANDBY disk, not from the main system disk: either the main disk failed or the standby was chosen in the boot menu. Nothing is copied while it runs from here, so the standby is never overwritten by itself. While it runs from here there is no standby. If the main disk failed, rebuild the main system on a new, empty disk in the Rebuild tab, then restart. If the main disk is fine, simply restart from it; when it is ready, click Pause / resume copies there.");
		} elseif (!empty($st['paused'])) {
			$lines[] = (($st['pause_reason'] ?? "") === "started") ?
				gettext(
					"Copies are PAUSED: the standby was started since the last copy, so it was left alone instead of being copied over. It may hold work done while running from it. Click Pause / resume copies when the main system is ready to be copied again; the next copy replaces the standby.") :
				gettext(
					"Copies are paused: no nightly copy and no copy before updates, so the standby keeps the copy it has. Click Pause / resume copies to turn them back on.");
		}
		if (empty($st['engine_installed'])) {
			$lines[] = sprintf(gettext(
				"The clone tool %s is not installed, so no copy can be made."),
				$st['engine'] ?? "os-clone");
		}
		if ("first" === ($st['unconfirmed'] ?? "") && empty($st['paused']) &&
				!empty($st['enabled'])) {
			$lines[] = gettext(
				"Scheduled copies and copies before updates write only to a standby that Clone now has copied to, and this one has none yet: it is new, or the plugin was updated. Until then they copy nothing. Check that the standby shown below (model, serial number, size) is the disk you chose, then click Clone now.");
		} elseif ("refused" === ($st['unconfirmed'] ?? "")) {
			$lines[] = gettext(
				"NOTHING WAS COPIED: the last automatic copy found a device with the standby's serial number that does not hold the key the last Clone now left on the standby. It may be another device that reports the same serial number. If you put in a new standby disk, check that the standby shown below (model, serial number, size) is that disk, then click Clone now. If you did not change the standby, do NOT click Clone now: it writes the whole system, with its passwords and keys, to the device. Find out what is connected to the NAS first.");
		}
		if (in_array($state, ["failed", "stale", "missing"])) {
			$lines[] = gettext(
				"The last copy failed, the standby disk is missing, or the copy is out of date: the standby may not hold a recent, startable system. See Last run below.");
		}
		if ("" !== ($st['boot_problem'] ?? "")) {
			$lines[] = sprintf(gettext(
				"The firmware boot order is wrong: %s. The NAS may start the standby, or not start at all, next time. This happens when the firmware could not find the main system's disk or stick for a while, for example after a start from the standby. Click Repair boot order: it puts the main system first and the standby second."),
				$st['boot_problem']);
		}
		$zone = $this->zoneMismatchText();
		if ("" !== $zone) {
			$lines[] = $zone . " " . gettext(
				"Copies follow the system's clock, so saving System > Date & Time would move the time of the nightly copy. Set it to the system's time zone.");
		}
		return implode("\n\n", $lines);
	}

	/**
	 * Dashboard tiles: {label, value, colour}.
	 */
	public function getDashboard($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		$state = $st['state'] ?? "unknown";
		$good = "omv-background-color-pair-success";
		$warn = "omv-background-color-pair-warning";
		$bad = "omv-background-color-pair-error";
		$grey = "omv-background-color-pair-gray";
		$colour = [
			"ok" => $good, "running" => $good, "stale" => $warn,
			"failed" => $bad, "missing" => $bad, "onstandby" => $bad,
			"paused" => $warn, "unconfirmed" => $warn,
		][$state] ?? $grey;
		$rows = [[
			"label" => gettext("Standby copy"),
			"value" => $this->stateText($st),
			"colour" => $colour,
		]];
		if (!empty($st['last_clone'])) {
			$rows[] = [
				"label" => gettext("Last good copy"),
				"value" => $this->ageText(time() - $st['last_clone']),
				"colour" => !empty($st['stale']) ? $warn : $good,
			];
		}
		$rows[] = [
			"label" => gettext("Running from"),
			"value" => !empty($st['booted_from_standby']) ?
				gettext("STANDBY disk") : gettext("Main disk"),
			"colour" => !empty($st['booted_from_standby']) ? $bad : $good,
		];
		return $rows;
	}

	/**
	 * The Rebuild page: what it does, and whether it can be used now.
	 */
	public function getRebuild($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		$onStandby = !empty($st['booted_from_standby']);
		$split = ($st['layout'] ?? "") === "split";
		if (!$onStandby) {
			$intro = gettext("Nothing to do now: the NAS is running from its main system disk.\n\nThis page is for after the main system disk has failed and the NAS has started from the standby. It then copies the running system onto a new, empty disk, which becomes the main system again.");
		} else {
			$intro = implode("\n\n", [
				gettext("The NAS is running from the STANDBY disk. While it does, there is no standby: if this disk fails too, the NAS does not start. Rebuild the main system as soon as you can."),
				$split ?
					gettext("1. Fit a new, empty disk and a new, empty USB stick. To reuse the old ones, wipe them first in Storage › Disks. Only empty devices are listed below.") :
					gettext("1. Fit a new, empty disk. To reuse the old one, wipe it first in Storage › Disks. Only empty disks are listed below."),
				$split ?
					gettext("2. Choose the disk and the stick, and type their serial numbers to confirm. Everything on them is erased.") :
					gettext("2. Choose the disk, and type its serial number to confirm. Everything on it is erased."),
				gettext("3. Click Show what it does to see the plan, then Rebuild. The running system, with everything done on it since it started, is copied to the new disk, which becomes the main system and first in the firmware's boot order. This takes a few minutes; the NAS keeps working."),
				gettext("4. Restart the NAS. It starts from the new main system. Copies stay paused, so this standby keeps what it has, until you click Pause / resume copies on the Status page."),
			]);
		}
		return [
			"onstandby" => $onStandby,
			"split" => $split,
			"canrebuild" => $onStandby && !empty($st['supported']) &&
				!empty($st['engine_installed']),
			"introtext" => $intro,
			"rebuildserial" => "",
			"confirmserial" => "",
			"rebuildbootserial" => "",
			"confirmbootserial" => "",
		];
	}

	/**
	 * Running from the standby: rebuild the main system on an empty disk
	 * (and stick), as a background task with live output. With dryrun,
	 * only show what it would do.
	 */
	public function rebuild($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$this->validateMethodParams($params, "rpc.standbysystemdisk.rebuild");
		$st = $this->helper(["status", "--json"]);
		if (empty($st['booted_from_standby'])) {
			throw new \OMV\Exception(gettext(
				"The NAS is running from its main system disk, so there is nothing to rebuild."));
		}
		$split = ($st['layout'] ?? "") === "split";
		$to = trim($params['rebuildserial']);
		$toBoot = $split ? trim($params['rebuildbootserial']) : "";
		$rows = [];
		foreach ($this->helper(["disks", "--json"]) as $row) {
			$rows[$row['serial']] = $row;
		}
		if ($to === "" || empty($rows[$to]['rebuild_eligible'])) {
			throw new \OMV\Exception(gettext(
				"Choose an empty disk for the main system. Only empty disks can be used."));
		}
		if ($split && ($toBoot === "" || empty($rows[$toBoot]['rebuild_boot_eligible']))) {
			throw new \OMV\Exception(gettext(
				"Choose an empty stick for the main system's boot files. Only empty devices can be used."));
		}
		if ($split && $to === $toBoot) {
			throw new \OMV\Exception(gettext(
				"The disk and the stick must be two different devices."));
		}
		$dryRun = !empty($params['dryrun']);
		if (!$dryRun) {
			if (trim($params['confirmserial'] ?? "") !== $to) {
				throw new \OMV\Exception(sprintf(gettext(
					"Everything on %s (%s) will be erased. Type its serial number %s to confirm."),
					$rows[$to]['devicefile'], $rows[$to]['model'], $to));
			}
			if ($split && trim($params['confirmbootserial'] ?? "") !== $toBoot) {
				throw new \OMV\Exception(sprintf(gettext(
					"Everything on %s (%s) will be erased. Type its serial number %s to confirm."),
					$rows[$toBoot]['devicefile'], $rows[$toBoot]['model'], $toBoot));
			}
		}
		$args = ["rebuild", "--to", $to];
		if ($split) {
			$args = array_merge($args, ["--to-boot", $toBoot]);
		}
		if ($dryRun) {
			$args[] = "--dry-run";
		}
		return $this->execBgProc(function($bgStatusFilename, $bgOutputFilename)
				use ($args, $dryRun) {
			$cmd = new \OMV\System\Process(array_merge([self::HELPER], $args));
			$cmd->setRedirect2to1();
			$exitStatus = $this->exec($cmd, $output, $bgOutputFilename);
			if (0 !== $exitStatus) {
				throw new \OMV\Exception($this->exitText("rebuild", $exitStatus));
			}
			file_put_contents($bgOutputFilename, "\n" . ($dryRun ?
				gettext("Nothing was written. Type the serial numbers and click Rebuild to do it.") :
				gettext("Done. Restart the NAS to run from the new main system. Copies stay paused until you click Pause / resume copies on the Status page.")) .
				"\n", FILE_APPEND);
			return $output;
		});
	}

	/**
	 * Clone now (background task with live output).
	 */
	public function cloneNow($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		if (!empty($st['booted_from_standby'])) {
			throw new \OMV\Exception(gettext(
				"This NAS is running from the standby disk, so it cannot copy itself onto it. To rebuild the main system, open the Rebuild tab."));
		}
		if (empty($st['can_clone'])) {
			throw new \OMV\Exception($this->stateText($st));
		}
		return $this->runInBackground("clone");
	}

	/**
	 * Check (background task): is the standby complete and bootable?
	 */
	public function check($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		if (empty($st['can_check'])) {
			throw new \OMV\Exception($this->stateText($st));
		}
		return $this->runInBackground("check");
	}

	/**
	 * Repair boot order (background task): the main system's firmware
	 * boot entry first, the standby's second.
	 */
	public function repairBootOrder($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		if (!empty($st['booted_from_standby'])) {
			throw new \OMV\Exception(gettext(
				"This NAS is running from the standby disk. Repair the boot order once it runs from the main system again."));
		}
		return $this->execBgProc(function($bgStatusFilename, $bgOutputFilename) {
			$cmd = new \OMV\System\Process(self::HELPER, "boot-order",
				"--repair");
			$cmd->setRedirect2to1();
			$exitStatus = $this->exec($cmd, $output, $bgOutputFilename);
			if (0 !== $exitStatus) {
				throw new \OMV\Exception(gettext(
					"The boot order could not be repaired; see the output above. It can also be set in the firmware setup (the BIOS): the entry \"OMV main\" first, then \"OMV standby\"."));
			}
			file_put_contents($bgOutputFilename, "\n" . gettext(
				"Done. The firmware starts the main system first, and the standby if it cannot.") .
				"\n", FILE_APPEND);
			return $output;
		});
	}

	/**
	 * Stop every automatic copy (nightly and before updates) until resume.
	 */
	public function pause($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$this->helperRun(["pause"]);
	}

	/**
	 * Allow copies again. The next one replaces the standby, even if it
	 * was started since the last copy.
	 */
	public function resume($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$this->helperRun(["resume"]);
	}

	/**
	 * One button on the Status page: pause when copies run, resume when
	 * they are paused. Returns {"paused": bool} after the change.
	 */
	public function togglePause($params, $context)
	{
		$this->validateMethodContext($context, ["role" => OMV_ROLE_ADMINISTRATOR]);
		$st = $this->helper(["status", "--json"]);
		if (!empty($st['can_resume'])) {
			$this->helperRun(["resume"]);
			return ["paused" => FALSE];
		}
		if (!empty($st['can_pause'])) {
			$this->helperRun(["pause"]);
			return ["paused" => TRUE];
		}
		throw new \OMV\Exception(gettext(
			"Copies cannot be paused or resumed now (not set up, turned off, or running from the standby)."));
	}

	private function helperRun(array $args)
	{
		$cmd = new \OMV\System\Process(array_merge([self::HELPER], $args));
		$cmd->setQuiet(TRUE);
		$cmd->execute($output, $exitStatus);
		if (0 !== $exitStatus) {
			throw new \OMV\Exception(implode("\n", $output));
		}
	}

	private function runInBackground($mode)
	{
		return $this->execBgProc(function($bgStatusFilename, $bgOutputFilename)
				use ($mode) {
			$cmd = new \OMV\System\Process(self::HELPER, "run", $mode,
				"--trigger=manual");
			$cmd->setRedirect2to1();
			$exitStatus = $this->exec($cmd, $output, $bgOutputFilename);
			if (0 !== $exitStatus) {
				throw new \OMV\Exception($this->exitText($mode, $exitStatus));
			}
			file_put_contents($bgOutputFilename, "\n" . ($mode === "clone" ?
				gettext("Done. The standby disk now holds a copy of the system.") :
				gettext("Done. The standby disk looks complete and bootable.")) .
				"\n", FILE_APPEND);
			return $output;
		});
	}

	private function standbyText($device, $serial)
	{
		if ($device) {
			return $this->shortDisk($device['devicefile'], $device['model'],
				$serial) . " · " . binary_format($device['size']);
		}
		return $serial !== "" ?
			sprintf(gettext("Serial %s: NOT CONNECTED"), $serial) :
			gettext("Not chosen yet: see Settings");
	}

	private function cleanExcludes($text)
	{
		$lines = [];
		foreach (preg_split('/\r?\n/', $text) as $line) {
			$line = rtrim(trim($line), "/");
			if ($line === "") {
				continue;
			}
			if (!preg_match('#^/[A-Za-z0-9._@+%=,:/ -]{1,254}$#', $line) ||
					preg_match('#(^|/)\.\.?(/|$)#', $line)) {
				throw new \OMV\Exception(sprintf(gettext(
					"'%s' is not a folder path such as /var/cache/example. Write one full path per line."),
					$line));
			}
			$lines[] = $line;
		}
		return implode("\n", array_unique($lines));
	}

	private function stateText(array $st)
	{
		switch ($st['state'] ?? "") {
		case "ok":
			return gettext("Up to date");
		case "running":
			return gettext("Copying now ...");
		case "stale":
			return sprintf(gettext("Out of date: the last good copy is older than %d days"),
				$st['staledays'] ?? 0);
		case "failed":
			return gettext("The last run FAILED");
		case "missing":
			return gettext("A standby device is NOT CONNECTED");
		case "unconfirmed":
			return ("refused" === ($st['unconfirmed'] ?? "")) ?
				gettext("NOT COPIED: the standby was not recognised") :
				gettext("Waiting for Clone now: no automatic copies yet");
		case "onstandby":
			return gettext("Running from the STANDBY disk");
		case "disabled":
			return gettext("Turned off");
		case "paused":
			return sprintf(gettext("Paused since %s"),
				$this->whenText($st['paused_since'] ?? NULL));
		case "unconfigured":
			return gettext("Not set up: choose a standby disk in Settings");
		case "noengine":
			return gettext("The clone tool is not installed");
		case "unsupported":
			return gettext("Not possible on this system");
		}
		return gettext("Unknown");
	}

	private function unsupportedText($reason)
	{
		switch ($reason) {
		case "":
			return "";
		case "arch":
			return gettext("only PCs with 64-bit Intel or AMD processors are supported, not ARM boards such as the Raspberry Pi.");
		case "bios":
			return gettext("the NAS starts in legacy BIOS mode; only UEFI start-up is supported.");
		case "rootstack":
			return gettext("the system is on LVM, RAID or an encrypted volume; only a plain partition is supported.");
		case "rootfs":
			return gettext("the system file system is not ext4.");
		case "bootpart":
			return gettext("/boot is a separate partition, but not on one stick or disk together with the EFI system partition.");
		case "noesp":
		case "espdisk":
			return gettext("the EFI system partition is missing, not a plain FAT partition, or on another disk without /boot.");
		case "noroot":
			return gettext("the system disk could not be found.");
		}
		return $reason;
	}

	private function roleText(array $row)
	{
		switch ($row['role']) {
		case "system":
			return gettext("The running system disk");
		case "noserial":
			return gettext("No serial number, so it cannot be recognised reliably");
		case "mounted":
			return sprintf(gettext("In use: mounted at %s"), $row['detail']);
		case "member":
			return gettext("Part of a RAID, LVM, ZFS pool or encrypted volume");
		case "omvfs":
			return gettext("Holds a file system that OpenMediaVault uses");
		case "mainsystem":
			return gettext("The main system (not running now)");
		case "data":
			if (!empty($row['onstandby'])) {
				// It may be the main system: never advise wiping it.
				return gettext("Holds other data");
			}
			return gettext("Holds other data. If it is not needed, wipe it in Storage › Disks first.");
		case "toosmall":
			return sprintf(gettext("Too small: needs at least %s"),
				binary_format((int)$row['detail']));
		case "clone":
			$text = $row['selected'] ? gettext("The standby disk") :
				gettext("Holds an earlier standby copy; can be used");
			break;
		case "bootclone":
			if (empty($row['boot_eligible'])) {
				return gettext("Holds an earlier standby boot stick, which this system does not use");
			}
			$text = $row['bootselected'] ? gettext("The standby boot stick") :
				gettext("Holds an earlier standby boot stick; can be used");
			break;
		case "empty":
			if (!empty($row['eligible']) && !empty($row['boot_eligible'])) {
				$text = gettext("Empty; can be the standby disk or boot stick");
			} else if (!empty($row['boot_eligible'])) {
				$text = gettext("Empty; can be the standby boot stick (too small for the system)");
			} else {
				$text = gettext("Empty; can be used");
			}
			break;
		default:
			return $row['role'];
		}
		if ($row['transport'] === "usb") {
			$text .= " " . gettext("(USB: the NAS may not start from it by itself)");
		}
		return $text;
	}

	private function diskText(array $row)
	{
		return sprintf("%s · %s · %s %s · %s", $row['devicefile'],
			$row['model'] ?: gettext("unknown model"), gettext("serial"),
			$row['serial'], binary_format($row['size']));
	}

	private function shortDisk($devicefile, $model, $serial)
	{
		return sprintf("%s · %s · %s %s", $devicefile,
			$model ?: gettext("unknown model"), gettext("serial"), $serial);
	}

	private function scheduleText(array $st)
	{
		if (empty($st['enabled'])) {
			return gettext("Turned off");
		}
		$hour = sprintf("%02d:00", $st['hour'] ?? 0);
		$zone = $this->systemZoneName();
		if ("" !== $zone) {
			$hour .= sprintf(" (%s)", $zone);
		}
		$scheduled = [
			"daily" => sprintf(gettext("Every day at %s"), $hour),
			"weekly" => sprintf(gettext("Every Sunday at %s"), $hour),
		];
		$text = $scheduled[$st['schedule'] ?? ""] ??
			gettext("Only when started by hand");
		if (!empty($st['aptclone'])) {
			$text .= gettext(", and before every update");
		}
		if (($st['copywhen'] ?? "settled") === "settled") {
			$text .= sprintf(gettext("; a change is copied once the system has stayed the same for %d days"),
				$st['settledays'] ?? 2);
		}
		if (!empty($st['booted_from_standby'])) {
			$text .= " " . gettext("(paused: running from the standby disk)");
		}
		return $text;
	}

	private function lastRunText($last)
	{
		if (!is_array($last) || empty($last['finished'])) {
			return gettext("None yet");
		}
		$mode = [
			"clone" => gettext("Clone"), "check" => gettext("Check"),
			"reverse" => gettext("Rebuild of the main disk"),
		][$last['mode'] ?? ""] ?? ($last['mode'] ?? "");
		$trigger = [
			"timer" => gettext("scheduled"), "apt" => gettext("before an update"),
			"manual" => gettext("started by hand"),
		][$last['trigger'] ?? ""] ?? "";
		$result = [
			"ok" => gettext("OK"), "failed" => gettext("FAILED"),
			"refused" => gettext("refused"), "skipped" => gettext("skipped"),
		][$last['result'] ?? ""] ?? ($last['result'] ?? "");
		$text = ("" === $trigger) ?
			sprintf("%s, %s: %s", $this->whenText($last['finished']),
				$mode, $result) :
			sprintf("%s, %s: %s, %s", $this->whenText($last['finished']),
				$mode, $trigger, $result);
		if (!empty($last['bytes'])) {
			$text .= sprintf(gettext(", %s copied"), binary_format($last['bytes']));
		}
		return $text;
	}

	/**
	 * When the last good copy was made, and when a scheduled run last
	 * found that nothing had changed since.
	 */
	/**
	 * Changes since the last copy that wait to settle.
	 */
	/**
	 * The firmware boot order, one entry per line, as the firmware tries
	 * them; and a note when there is no standby entry to fall back to.
	 */
	private function bootOrderText(array $st)
	{
		$order = $st['boot_order'] ?? NULL;
		if (!is_array($order)) {
			return "";
		}
		$lines = [];
		$standby = FALSE;
		foreach ($order as $i => $e) {
			$notes = [];
			if (!empty($e['current'])) {
				$notes[] = gettext("started from this one");
			}
			if (!empty($e['next'])) {
				$notes[] = gettext("next start only");
			}
			if (empty($e['active'])) {
				$notes[] = gettext("off");
			}
			if (($e['label'] ?? "") === "OMV standby" && !empty($e['active'])) {
				$standby = TRUE;
			}
			$lines[] = sprintf("%d. %s%s", $i + 1, $e['label'] ?? "",
				$notes ? " (" . implode(", ", $notes) . ")" : "");
		}
		if (!$standby && !empty($st['serial'])) {
			$lines[] = empty($st['bootentry']) ?
				gettext("No OMV standby entry: adding it is turned off in Settings, so the NAS starts the standby only when you choose it in the firmware.") :
				gettext("No OMV standby entry yet: the next copy adds it.");
		}
		return implode("\n", $lines);
	}

	private function pendingText(array $st)
	{
		$p = $st['pending'] ?? NULL;
		if (empty($p)) {
			return "";
		}
		$names = [
			"settings" => gettext("the standby or the folders left out"),
			"/var/lib/dpkg/status" => gettext("packages"),
			"/var/spool/cron" => gettext("scheduled jobs"),
			"/boot/efi" => gettext("the EFI partition"),
		];
		$areas = array_map(function($a) use ($names) {
			return $names[$a] ?? $a;
		}, $p['areas'] ?? []);
		return sprintf(gettext("Changed %s (%s). Copied once nothing more changes until %s; Clone now copies at once."),
			$this->whenText($p['since'] ?? NULL),
			implode(", ", $areas) ?: "-",
			$this->whenText($p['settle_at'] ?? NULL, TRUE));
	}

	private function lastCloneText(array $st)
	{
		$text = $this->whenText($st['last_clone'] ?? NULL);
		if (!empty($st['last_unchanged'])) {
			$text .= sprintf(gettext("; nothing has changed since (checked %s)"),
				$this->whenText($st['last_unchanged']));
		}
		return $text;
	}

	private function whenText($epoch, $future = FALSE)
	{
		if (empty($epoch)) {
			return $future ? gettext("Not scheduled") : gettext("Never");
		}
		$when = new \DateTime("@" . (int)$epoch);
		$when->setTimezone($this->localTimeZone());
		$text = $when->format("Y-m-d H:i");
		if (!$future) {
			$text .= " (" . $this->ageText(time() - (int)$epoch) . ")";
		}
		return $text;
	}

	/**
	 * The time zone the system runs on (/etc/localtime). The timer
	 * follows it; engined's PHP itself runs in UTC.
	 */
	private function systemZoneName()
	{
		$link = @readlink("/etc/localtime");
		return (FALSE === $link) ? "" :
			preg_replace("#^.*zoneinfo/#", "", $link);
	}

	/**
	 * The time zone on OMV's Date & Time page. It can differ from the
	 * system's until that page is saved, which then moves the copy time.
	 */
	private function omvZoneName()
	{
		try {
			$db = \OMV\Config\Database::getInstance();
			return (string)$db->get("conf.system.time")->get("timezone");
		} catch (\Throwable $e) {
			return "";
		}
	}

	private function localTimeZone()
	{
		foreach ([$this->systemZoneName(), $this->omvZoneName()] as $name) {
			try {
				if ("" !== $name) {
					return new \DateTimeZone($name);
				}
			} catch (\Throwable $e) {
			}
		}
		return new \DateTimeZone(date_default_timezone_get());
	}

	/**
	 * Empty, or why OMV's Date & Time setting would move the copy time.
	 */
	private function zoneMismatchText()
	{
		$sys = $this->systemZoneName();
		$omv = $this->omvZoneName();
		if ("" === $sys || "" === $omv || $sys === $omv) {
			return "";
		}
		return sprintf(gettext("The system runs on %s, but System > Date & Time is set to %s."),
			$sys, $omv);
	}

	private function ageText($seconds)
	{
		$hours = intdiv(max(0, (int)$seconds), 3600);
		if ($hours < 1) {
			return gettext("less than an hour ago");
		}
		if ($hours < 48) {
			return sprintf(gettext("%d hours ago"), $hours);
		}
		return sprintf(gettext("%d days ago"), intdiv($hours, 24));
	}

	private function exitText($mode, $exitStatus)
	{
		switch ($exitStatus) {
		case self::EXIT_ON_STANDBY:
			return gettext("Refused: the NAS is running from the standby disk.");
		case self::EXIT_TARGET_UNSAFE:
			return gettext("Refused: the standby disk is in use, too small, or holds something other than an earlier copy. Nothing was written.");
		case self::EXIT_NO_STANDBY:
			return gettext("The standby disk is not connected.");
		case self::EXIT_BUSY:
			return gettext("Another copy is already running. Try again when it has finished.");
		case self::EXIT_CHECK_PROBLEMS:
			return gettext("The check found problems; see the output above. Click Clone now to make a fresh copy.");
		case self::EXIT_UNSUPPORTED:
			return gettext("The clone tool does not support how this system is installed, or rsync is older than 3.5.0. See the output above. Nothing was written.");
		case self::EXIT_STANDBY_STARTED:
			return gettext("Left alone: the standby was started since the last copy and may hold work. Copies are paused; click Pause / resume copies to replace it.");
		}
		if ($mode === "rebuild") {
			return sprintf(gettext("The rebuild FAILED (exit status %d); see the output above. The NAS keeps running from the standby; the new disk may hold a half-made copy, which a new rebuild replaces once the disk is wiped."), $exitStatus);
		}
		return sprintf($mode === "clone" ?
			gettext("The clone FAILED (exit status %d); see the output above. The standby may not start until a clone succeeds.") :
			gettext("The check FAILED (exit status %d); see the output above."),
			$exitStatus);
	}

	private function helper(array $args)
	{
		$cmd = new \OMV\System\Process(array_merge([self::HELPER], $args));
		$cmd->setQuiet(TRUE);
		$cmd->execute($output, $exitStatus);
		$result = json_decode(implode("", $output), TRUE);
		if (!is_array($result)) {
			throw new \OMV\Exception(gettext(
				"Cannot read the state of the standby system disk."));
		}
		return $result;
	}
}
