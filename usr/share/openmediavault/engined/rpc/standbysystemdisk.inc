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
					"Select the standby disk."));
			}
			if ($split && $bootSerial === "") {
				throw new \OMV\Exception(gettext(
					"Select the standby boot stick."));
			}
		}
		if ($serial !== "" && $serial === $bootSerial) {
			throw new \OMV\Exception(gettext(
				"The standby disk and the standby boot stick must be two different devices."));
		}
		if ($params['copywhen'] === "always") {
			if ($params['aptclone'] && $params['holddays'] >= $params['staledays']) {
				throw new \OMV\Exception(gettext(
					"The warning time must be longer than the time the plugin keeps the copy from before an update. Select a longer warning time or a shorter keep time."));
			}
		} else {
			// A settled change is copied at the first scheduled run after
			// it has settled: up to a day (or a week) later.
			$period = ["daily" => 1, "weekly" => 7][$params['schedule']] ?? 0;
			if ($period && $params['staledays'] <= $params['settledays'] + $period) {
				throw new \OMV\Exception(gettext(
					"The warning time must be longer than the time the system must be unchanged. Select a longer warning time or a shorter unchanged time."));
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
					"You cannot use this %s for the standby. The Disks tab shows why."),
					$what));
			}
			if (trim($params[$confirm] ?? "") !== $chosen) {
				throw new \OMV\Exception(sprintf(gettext(
					"The first copy erases all data on %s (%s). To confirm, type its serial number %s."),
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
					gettext("The selected standby boot stick is not connected.") :
					gettext("The selected standby disk is not connected."),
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
				"The copy tool %s is not installed, so the plugin cannot make a copy. You can save the settings now."),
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
				($root ? sprintf(gettext("The main disk: %s"),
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
				"The NAS runs from the STANDBY disk, not from the main disk. The main disk failed, or someone selected the standby in the boot menu. While the NAS runs from the standby, the plugin copies nothing, and there is no standby. If the main disk failed, rebuild it on a new, empty disk in the Rebuild tab. Then restart the NAS. If the main disk is good, restart the NAS from it. Then click Pause / resume copies on the Status page when you are ready.");
		} elseif (!empty($st['paused'])) {
			$lines[] = (($st['pause_reason'] ?? "") === "started") ?
				gettext(
					"Automatic copies are PAUSED. The NAS started from the standby after the last copy, so the plugin did not copy over it. The standby can hold work done while the NAS ran from it. When the main disk is ready to copy again, click Pause / resume copies. The next copy replaces the standby.") :
				gettext(
					"Automatic copies are paused: no scheduled copies and no copies before updates. The standby keeps its current copy. To start the copies again, click Pause / resume copies.");
		}
		if (empty($st['engine_installed'])) {
			$lines[] = sprintf(gettext(
				"The copy tool %s is not installed, so the plugin cannot make a copy."),
				$st['engine'] ?? "os-clone");
		}
		if ("first" === ($st['unconfirmed'] ?? "") && empty($st['paused']) &&
				!empty($st['enabled'])) {
			$lines[] = gettext(
				"Automatic copies write only to a standby that got a copy from Copy now. This standby has no such copy yet, because it is new or the plugin was updated. Until then, automatic copies copy nothing. Make sure that the standby below (model, serial number, size) is the disk you selected. Then click Copy now.");
		} elseif ("refused" === ($st['unconfirmed'] ?? "")) {
			$lines[] = gettext(
				"NOTHING WAS COPIED. The last automatic copy found a device with the standby's serial number, but without the key that Copy now put on the standby. This can be a different device that shows the same serial number. If you installed a new standby disk, make sure that the standby below (model, serial number, size) is that disk. Then click Copy now. If you did not change the standby, do NOT click Copy now. Copy now writes the whole system to the device, with all passwords and keys. First find out what is connected to the NAS.");
		}
		if ($this->keepsChanging($st)) {
			$lines[] = sprintf(gettext(
				"The system keeps changing, so the plugin has not copied it since %s. The plugin copies a change only when the system stays unchanged for %d days, and each new change starts this time again. The oldest change that is not copied is from %s. If the system works correctly, click Copy now."),
				$this->whenText($st['last_clone'] ?? NULL),
				$st['settledays'] ?? 2,
				$this->whenText($st['pending']['first'] ?? NULL));
		}
		if (in_array($state, ["failed", "stale", "missing"])) {
			$lines[] = gettext(
				"The last copy failed, the standby disk is missing, or the copy is too old. The standby may not hold a recent system that can start. See Last run below.");
		}
		if ("" !== ($st['boot_problem'] ?? "")) {
			$lines[] = sprintf(gettext(
				"The BIOS boot order is wrong: %s. At the next start, the NAS can start the standby, or not start at all. This happens when the BIOS did not find the main disk or stick for some time, for example after a start from the standby. Click Repair boot order. This puts the main disk first and the standby second."),
				$st['boot_problem']);
		}
		$zone = $this->zoneMismatchText();
		if ("" !== $zone) {
			$lines[] = $zone . " " . gettext(
				"Copies follow the system clock. If you save System › Date & Time, the time of the scheduled copy changes. Set the time zone there to the system's time zone.");
		}
		return implode("\n\n", $lines);
	}

	/**
	 * Changes wait to settle, but the system never stays unchanged long
	 * enough: only Copy now copies them (docs/design.md).
	 */
	private function keepsChanging(array $st)
	{
		return !empty($st['pending']['keeps_changing']) &&
			!empty($st['enabled']) && empty($st['paused']) &&
			empty($st['booted_from_standby']);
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
		if ("ok" === $state && $this->keepsChanging($st)) {
			$colour = $warn;
		}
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
			$intro = gettext("Nothing to do now. The NAS runs from its main disk.\n\nUse this page only after the main disk fails and the NAS starts from the standby disk. The page then copies the running system to a new, empty disk. That disk becomes the new main disk.");
		} else {
			$intro = implode("\n\n", [
				gettext("The NAS runs from the STANDBY disk. There is no standby now: if this disk also fails, the NAS cannot start. Rebuild the main disk as soon as possible."),
				$split ?
					gettext("1. Install a new, empty disk and a new, empty USB stick. To use the old ones again, wipe them first in Storage › Disks. The lists below show only empty devices.") :
					gettext("1. Install a new, empty disk. To use the old disk again, wipe it first in Storage › Disks. The list below shows only empty disks."),
				$split ?
					gettext("2. Select the disk and the stick. Type their serial numbers. This erases all data on them.") :
					gettext("2. Select the disk. Type its serial number. This erases all data on it."),
				gettext("3. Click Show what it does to see the steps. Then click Rebuild. The plugin copies the running system to the new disk, with all work done since the NAS started. The new disk becomes the main disk and comes first in the BIOS boot order. This takes a few minutes. You can use the NAS during this time."),
				gettext("4. Restart the NAS. It starts from the new main disk. Automatic copies stay paused, so the standby keeps its data. To start the copies again, click Pause / resume copies on the Status page."),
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
				"The NAS runs from its main disk, so there is nothing to rebuild."));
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
				"Select an empty disk for the new main disk. You can use only empty disks."));
		}
		if ($split && ($toBoot === "" || empty($rows[$toBoot]['rebuild_boot_eligible']))) {
			throw new \OMV\Exception(gettext(
				"Select an empty stick for the main disk's boot files. You can use only empty devices."));
		}
		if ($split && $to === $toBoot) {
			throw new \OMV\Exception(gettext(
				"The disk and the stick must be two different devices."));
		}
		$dryRun = !empty($params['dryrun']);
		if (!$dryRun) {
			if (trim($params['confirmserial'] ?? "") !== $to) {
				throw new \OMV\Exception(sprintf(gettext(
					"This erases all data on %s (%s). To confirm, type its serial number %s."),
					$rows[$to]['devicefile'], $rows[$to]['model'], $to));
			}
			if ($split && trim($params['confirmbootserial'] ?? "") !== $toBoot) {
				throw new \OMV\Exception(sprintf(gettext(
					"This erases all data on %s (%s). To confirm, type its serial number %s."),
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
				gettext("Nothing was written. To rebuild, type the serial numbers and click Rebuild.") :
				gettext("Done. Restart the NAS to start from the new main disk. Automatic copies stay paused until you click Pause / resume copies on the Status page.")) .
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
				"The NAS runs from the standby disk, so it cannot copy to it. To rebuild the main disk, use the Rebuild tab."));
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
				"The NAS runs from the standby disk. Repair the boot order when the NAS runs from the main disk again."));
		}
		return $this->execBgProc(function($bgStatusFilename, $bgOutputFilename) {
			$cmd = new \OMV\System\Process(self::HELPER, "boot-order",
				"--repair");
			$cmd->setRedirect2to1();
			$exitStatus = $this->exec($cmd, $output, $bgOutputFilename);
			if (0 !== $exitStatus) {
				throw new \OMV\Exception(gettext(
					"The plugin could not repair the boot order. See the output above. You can also set it in the BIOS setup: first \"OMV main\", then \"OMV standby\"."));
			}
			file_put_contents($bgOutputFilename, "\n" . gettext(
				"Done. The BIOS starts the main disk first. If it cannot, it starts the standby.") .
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
			"You cannot pause or resume copies now. The plugin is not set up, it is turned off, or the NAS runs from the standby."));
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
				gettext("Done. The standby disk is complete and can start the NAS.")) .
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
			gettext("Not selected: see Settings");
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
					"'%s' is not a folder path such as /var/cache/example. Type one full path on each line."),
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
			return $this->keepsChanging($st) ?
				gettext("Waiting for Copy now: the system keeps changing") :
				gettext("Up to date");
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
				gettext("Waiting for Copy now: no automatic copies yet");
		case "onstandby":
			return gettext("Running from the STANDBY disk");
		case "disabled":
			return gettext("Turned off");
		case "paused":
			return sprintf(gettext("Paused since %s"),
				$this->whenText($st['paused_since'] ?? NULL));
		case "unconfigured":
			return gettext("Not set up: select a standby disk in Settings");
		case "noengine":
			return gettext("The copy tool (os-clone) is not installed");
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
			return gettext("it needs a PC with a 64-bit Intel or AMD processor. ARM boards such as the Raspberry Pi are not supported.");
		case "bios":
			return gettext("the NAS starts in legacy BIOS mode. Only UEFI mode is supported.");
		case "rootstack":
			return gettext("the system is on LVM, RAID or an encrypted volume. Only a plain partition is supported.");
		case "rootfs":
			return gettext("the system file system is not ext4.");
		case "bootpart":
			return gettext("/boot is on a separate partition, but not on the same stick or disk as the EFI system partition.");
		case "noesp":
		case "espdisk":
			return gettext("the EFI system partition is missing, is not a plain FAT partition, or is on a different disk without /boot.");
		case "noroot":
			return gettext("the plugin cannot find the system disk.");
		}
		return $reason;
	}

	private function roleText(array $row)
	{
		switch ($row['role']) {
		case "system":
			return gettext("The disk the NAS runs from now");
		case "noserial":
			return gettext("Has no serial number, so the plugin cannot identify it safely");
		case "mounted":
			return sprintf(gettext("In use: mounted at %s"), $row['detail']);
		case "member":
			return gettext("Part of a RAID, LVM, ZFS pool or encrypted volume");
		case "omvfs":
			return gettext("Holds a file system that OpenMediaVault uses");
		case "mainsystem":
			return gettext("The main disk (the NAS does not run from it now)");
		case "data":
			if (!empty($row['onstandby'])) {
				// It may be the main system: never advise wiping it.
				return gettext("Holds other data");
			}
			return gettext("Holds other data. If you do not need the data, wipe the disk first in Storage › Disks.");
		case "toosmall":
			return sprintf(gettext("Too small: needs at least %s"),
				binary_format((int)$row['detail']));
		case "clone":
			$text = $row['selected'] ? gettext("The standby disk") :
				gettext("Holds an old standby copy. You can use it.");
			break;
		case "bootclone":
			if (empty($row['boot_eligible'])) {
				return gettext("Holds an old standby boot stick. This NAS does not use a boot stick.");
			}
			$text = $row['bootselected'] ? gettext("The standby boot stick") :
				gettext("Holds an old standby boot stick. You can use it.");
			break;
		case "empty":
			if (!empty($row['eligible']) && !empty($row['boot_eligible'])) {
				$text = gettext("Empty. You can use it as the standby disk or boot stick.");
			} else if (!empty($row['boot_eligible'])) {
				$text = gettext("Empty. You can use it as the standby boot stick. It is too small for the system.");
			} else {
				$text = gettext("Empty. You can use it.");
			}
			break;
		default:
			return $row['role'];
		}
		if ($row['transport'] === "usb") {
			$text .= " " . gettext("(USB: the BIOS may not start from it automatically)");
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
			gettext("Only with Copy now");
		if (!empty($st['aptclone'])) {
			$text .= gettext(", and before every update");
		}
		if (($st['copywhen'] ?? "settled") === "settled") {
			$text .= sprintf(gettext("; a change is copied when the system is unchanged for %d days"),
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
			"clone" => gettext("Copy"), "check" => gettext("Check"),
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
				gettext("No OMV standby entry. Adding it is turned off in Settings. The NAS starts the standby only if you select it in the BIOS boot menu, or if a boot manager starts it.") :
				gettext("No OMV standby entry yet. The next copy adds it.");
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
		return sprintf(gettext("Changed %s (%s). The plugin copies this on %s if nothing else changes before then. Copy now copies at once."),
			$this->whenText($p['since'] ?? NULL),
			implode(", ", $areas) ?: "-",
			$this->whenText($p['settle_at'] ?? NULL, TRUE));
	}

	private function lastCloneText(array $st)
	{
		$text = $this->whenText($st['last_clone'] ?? NULL);
		if (!empty($st['last_unchanged'])) {
			$text .= sprintf(gettext("; no changes since then (checked %s)"),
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
			return gettext("Refused: the NAS runs from the standby disk.");
		case self::EXIT_TARGET_UNSAFE:
			return gettext("Refused: the standby disk is in use, is too small, or holds data that is not an old copy. Nothing was written.");
		case self::EXIT_NO_STANDBY:
			return gettext("The standby disk is not connected.");
		case self::EXIT_BUSY:
			return gettext("Another copy is running now. Try again when it is finished.");
		case self::EXIT_CHECK_PROBLEMS:
			return gettext("The check found problems. See the output above. Click Copy now to make a new copy.");
		case self::EXIT_UNSUPPORTED:
			return gettext("The copy tool does not support how this system is installed, or rsync is older than 3.5.0. See the output above. Nothing was written.");
		case self::EXIT_STANDBY_STARTED:
			return gettext("Not copied: the NAS started from the standby after the last copy, so the standby can hold work. Automatic copies are paused. To replace the standby, click Pause / resume copies.");
		}
		if ($mode === "rebuild") {
			return sprintf(gettext("The rebuild FAILED (exit status %d). See the output above. The NAS continues to run from the standby. The new disk can hold a partial copy. Wipe the disk, then do the rebuild again."), $exitStatus);
		}
		return sprintf($mode === "clone" ?
			gettext("The copy FAILED (exit status %d). See the output above. The standby may not start until a copy is successful.") :
			gettext("The check FAILED (exit status %d). See the output above."),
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
				"Cannot read the state of the standby disk."));
		}
		return $result;
	}
}
