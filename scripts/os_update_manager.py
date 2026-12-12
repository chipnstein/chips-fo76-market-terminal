"""
Linux / Debian APT Update Manager with Immediate Security Patching & 7-Day Deferral.

Policy:
  1. Critical security updates (-security origin) are installed immediately (non-interactive,
     preserving existing config files) with a Telegram/SMTP confirmation.
  2. Non-security OS, firmware, and system package updates are tracked in gitignored
     data/update_state.json, announced ONCE via Telegram/SMTP when first discovered,
     deferred for UPDATE_DEFER_DAYS (default: 7 days), and auto-installed once mature.
  3. Never auto-reboots unexpectedly: checks /var/run/reboot-required and sends a
     Telegram/SMTP heads-up (max once per 24h) listing the packages needing a reboot.

Usage:
  python scripts/os_update_manager.py --dry-run
  python scripts/os_update_manager.py --check-only
  sudo /opt/market76/.venv/bin/python /opt/market76/scripts/os_update_manager.py
"""

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys

from dotenv import load_dotenv

rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

load_dotenv(rootDir / ".env")

from utils.notifier import dispatchNotification, getChannelMode, getConfiguredChannels

updateStatePath = rootDir / "data" / "update_state.json"
rebootFlagPath = Path("/var/run/reboot-required")
rebootPkgsPath = Path("/var/run/reboot-required.pkgs")
defaultDeferDays = 7.0
defaultRebootReminderHours = 24.0

# Matches lines from `apt list --upgradable`, e.g.:
#   openssl/stable-security 3.0.15-1~deb12u1 arm64 [upgradable from: 3.0.14-1~deb12u2]
aptListLineRegex = re.compile(
    r"^([^/\s]+)/(\S+)\s+(\S+)\s+\S+\s+\[upgradable from:\s+([^\]]+)\]",
    re.IGNORECASE,
)


def _getEnvFloat(envKey: str, fallbackVal: float) -> float:
    rawVal = os.getenv(envKey, "").strip()
    if not rawVal:
        return fallbackVal
    try:
        return float(rawVal)
    except ValueError:
        return fallbackVal


def loadUpdateState(statePath: Path = updateStatePath) -> dict:
    if not statePath.exists():
        return {"pendingPackages": {}, "lastRebootNotifiedAt": None, "lastRunAt": None}
    try:
        data = json.loads(statePath.read_text(encoding="utf-8"))
        data.setdefault("pendingPackages", {})
        data.setdefault("lastRebootNotifiedAt", None)
        return data
    except (OSError, json.JSONDecodeError):
        return {"pendingPackages": {}, "lastRebootNotifiedAt": None, "lastRunAt": None}


def saveUpdateState(stateDict: dict, statePath: Path = updateStatePath) -> None:
    statePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = statePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(stateDict, indent=2), encoding="utf-8")
    tmpPath.replace(statePath)


def _isSecuritySuiteText(suiteOrPolicyText: str) -> bool:
    low = str(suiteOrPolicyText or "").lower()
    return (
        "-security" in low
        or "security.debian.org" in low
        or "debian-security" in low
        or "ubuntu-security" in low
    )


def parseAptUpgradableOutput(stdoutText: str) -> list[dict]:
    """Parses `apt list --upgradable` output into structured package upgrade records."""
    packages: list[dict] = []
    for rawLine in stdoutText.splitlines():
        line = rawLine.strip()
        if not line or line.lower().startswith("listing"):
            continue
        matchObj = aptListLineRegex.match(line)
        if not matchObj:
            continue
        pkgName, suiteStr, candidateVer, currentVer = matchObj.groups()
        packages.append(
            {
                "name": pkgName.strip(),
                "suite": suiteStr.strip(),
                "candidateVersion": candidateVer.strip(),
                "currentVersion": currentVer.strip(),
                "isSecurity": _isSecuritySuiteText(suiteStr),
            }
        )
    return packages


def enrichSecurityOriginsFromPolicy(packages: list[dict]) -> list[dict]:
    """
    Runs a single batched `apt-cache policy` check to verify security-repository origins
    even when `apt list` only prints a short suite label.
    """
    if not packages or not shutil.which("apt-cache"):
        return packages

    pkgNames = [p["name"] for p in packages]
    try:
        proc = subprocess.run(
            ["apt-cache", "policy", *pkgNames],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            return packages
    except (OSError, subprocess.SubprocessError):
        return packages

    policyBlocks: dict[str, str] = {}
    currentPkg: str | None = None
    bufLines: list[str] = []
    for line in proc.stdout.splitlines():
        if line and not line[0].isspace() and line.endswith(":"):
            if currentPkg is not None:
                policyBlocks[currentPkg] = "\n".join(bufLines)
            currentPkg = line[:-1].strip()
            bufLines = []
        else:
            bufLines.append(line)
    if currentPkg is not None:
        policyBlocks[currentPkg] = "\n".join(bufLines)

    for pkg in packages:
        if pkg["isSecurity"]:
            continue
        blockText = policyBlocks.get(pkg["name"], "")
        if not blockText:
            continue
        # Check the version table entry matching candidateVersion for security repo URLs
        candVer = pkg["candidateVersion"]
        lines = blockText.splitlines()
        for idx, bLine in enumerate(lines):
            if candVer in bLine and not bLine.strip().startswith("Candidate:") and not bLine.strip().startswith("Installed:"):
                # Inspect the repo lines immediately following the version line
                for repoLine in lines[idx + 1 : idx + 6]:
                    if not repoLine.startswith("        "):
                        break
                    if _isSecuritySuiteText(repoLine):
                        pkg["isSecurity"] = True
                        break
                if pkg["isSecurity"]:
                    break

    return packages


def refreshAndListUpgradable(runAptUpdate: bool = True) -> list[dict]:
    """Refreshes APT package lists (when permitted) and returns upgradable packages."""
    if not shutil.which("apt"):
        return []

    if runAptUpdate and shutil.which("apt-get"):
        subprocess.run(
            ["apt-get", "update", "-qq"],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )

    proc = subprocess.run(
        ["apt", "list", "--upgradable"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        return []

    packages = parseAptUpgradableOutput(proc.stdout)
    return enrichSecurityOriginsFromPolicy(packages)


def evaluateUpdatePlan(
    upgradablePackages: list[dict],
    prevState: dict,
    nowUTC: datetime,
    deferDays: float = defaultDeferDays,
) -> dict:
    """
    Pure planning engine classifying upgradable packages into:
      - securityNow: critical security updates to install immediately
      - matureDeferred: non-security updates that have soaked >= deferDays (ready to auto-install)
      - newlyDiscovered: brand-new non-security updates to announce once via Telegram
      - stillWaiting: non-security updates mid-deferral (silent, no spam)
      - nextPendingMap: updated pendingPackages dict to persist in data/update_state.json
    """
    prevPending = prevState.get("pendingPackages") or {}
    securityNow: list[dict] = []
    matureDeferred: list[dict] = []
    newlyDiscovered: list[dict] = []
    stillWaiting: list[dict] = []
    nextPendingMap: dict[str, dict] = {}

    for pkg in upgradablePackages:
        if pkg.get("isSecurity"):
            securityNow.append(pkg)
            continue

        pkgName = pkg["name"]
        candVer = pkg["candidateVersion"]
        prevRec = prevPending.get(pkgName)

        if prevRec and prevRec.get("version") == candVer and prevRec.get("firstSeenAt"):
            firstSeenISO = prevRec["firstSeenAt"]
            notifiedVer = prevRec.get("notifiedVersion")
        else:
            # New package or bumped candidate version -> start a fresh soak window
            firstSeenISO = nowUTC.isoformat()
            notifiedVer = None

        try:
            firstSeenDT = datetime.fromisoformat(firstSeenISO)
            if firstSeenDT.tzinfo is None:
                firstSeenDT = firstSeenDT.replace(tzinfo=timezone.utc)
        except ValueError:
            firstSeenDT = nowUTC
            firstSeenISO = nowUTC.isoformat()

        ageDays = (nowUTC - firstSeenDT).total_seconds() / 86400.0
        installTargetDT = firstSeenDT + timedelta(days=deferDays)
        enrichedPkg = {
            **pkg,
            "firstSeenAt": firstSeenISO,
            "ageDays": round(ageDays, 2),
            "installAfterUTC": installTargetDT.strftime("%Y-%m-%d"),
        }

        nextPendingMap[pkgName] = {
            "version": candVer,
            "firstSeenAt": firstSeenISO,
            "notifiedVersion": notifiedVer,
        }

        if ageDays >= deferDays:
            matureDeferred.append(enrichedPkg)
        elif notifiedVer != candVer:
            newlyDiscovered.append(enrichedPkg)
        else:
            stillWaiting.append(enrichedPkg)

    return {
        "securityNow": securityNow,
        "matureDeferred": matureDeferred,
        "newlyDiscovered": newlyDiscovered,
        "stillWaiting": stillWaiting,
        "nextPendingMap": nextPendingMap,
    }


def installAptPackages(packages: list[dict]) -> tuple[bool, str]:
    """Installs specified packages non-interactively while preserving local config files."""
    if not packages:
        return True, ""
    pkgNames = [p["name"] for p in packages]
    envCopy = {
        **os.environ,
        "DEBIAN_FRONTEND": "noninteractive",
        "NEEDRESTART_MODE": "l",
    }
    cmd = [
        "apt-get",
        "install",
        "-y",
        "--only-upgrade",
        "-o",
        "Dpkg::Options::=--force-confdef",
        "-o",
        "Dpkg::Options::=--force-confold",
        *pkgNames,
    ]
    try:
        proc = subprocess.run(
            cmd,
            env=envCopy,
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode == 0:
            return True, proc.stdout[-800:].strip()
        errDetail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        return False, errDetail[-800:]
    except (OSError, subprocess.SubprocessError) as err:
        return False, str(err)


def checkRebootRequired(
    prevState: dict,
    nowUTC: datetime,
    flagPath: Path = rebootFlagPath,
    pkgsPath: Path = rebootPkgsPath,
    reminderHours: float = defaultRebootReminderHours,
) -> tuple[bool, bool, list[str]]:
    """
    Returns (isRebootRequired, shouldNotifyNow, triggeringPackagesList).
    Never auto-reboots; throttles Telegram reminders to once every reminderHours.
    """
    if not flagPath.exists():
        return False, False, []

    pkgList: list[str] = []
    if pkgsPath.exists():
        try:
            pkgList = sorted(
                {ln.strip() for ln in pkgsPath.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip()}
            )
        except OSError:
            pkgList = []

    lastSentRaw = prevState.get("lastRebootNotifiedAt")
    if not lastSentRaw:
        return True, True, pkgList

    try:
        lastSentDT = datetime.fromisoformat(lastSentRaw)
        if lastSentDT.tzinfo is None:
            lastSentDT = lastSentDT.replace(tzinfo=timezone.utc)
        hoursElapsed = (nowUTC - lastSentDT).total_seconds() / 3600.0
        return True, (hoursElapsed >= reminderHours), pkgList
    except ValueError:
        return True, True, pkgList


def _formatPackageList(pkgs: list[dict], includeSchedule: bool = False, maxShow: int = 20) -> list[str]:
    lines: list[str] = []
    for p in pkgs[:maxShow]:
        base = f"  - {p['name']} ({p['currentVersion']} -> {p['candidateVersion']})"
        if includeSchedule and p.get("installAfterUTC"):
            base += f" [auto-install >= {p['installAfterUTC']}]"
        lines.append(base)
    if len(pkgs) > maxShow:
        lines.append(f"  - ...and {len(pkgs) - maxShow} more package(s)")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Terminal76.trade OS/Firmware Update Manager (Immediate Security + 7-Day Deferral)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show pending, deferred, and mature updates without installing or sending alerts",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Check and notify on Telegram without installing any packages",
    )
    parser.add_argument(
        "--no-apt-update",
        action="store_true",
        help="Skip running `apt-get update` before checking upgradable packages",
    )
    args = parser.parse_args()

    nowUTC = datetime.now(timezone.utc)
    hostName = socket.gethostname()
    deferDays = _getEnvFloat("UPDATE_DEFER_DAYS", defaultDeferDays)
    prevState = loadUpdateState()

    if not shutil.which("apt"):
        print("APT is not available on this OS (Linux/Debian host required).")
        return 0

    upgradable = refreshAndListUpgradable(runAptUpdate=(not args.no_apt_update and not args.dry_run))
    plan = evaluateUpdatePlan(upgradable, prevState, nowUTC, deferDays=deferDays)
    rebootNeeded, shouldNotifyReboot, rebootPkgs = checkRebootRequired(prevState, nowUTC)

    if args.dry_run:
        channels = ", ".join(getConfiguredChannels()) or "none"
        print(f"OS Update Manager (Dry Run) | Host: {hostName} | Defer: {deferDays:g}d | Channels: {getChannelMode()} ({channels})")
        print(f"  Security (immediate): {len(plan['securityNow'])}")
        for ln in _formatPackageList(plan["securityNow"]):
            print(ln)
        print(f"  Deferred (mature >= {deferDays:g}d, ready to install): {len(plan['matureDeferred'])}")
        for ln in _formatPackageList(plan["matureDeferred"]):
            print(ln)
        print(f"  Deferred (newly detected): {len(plan['newlyDiscovered'])}")
        for ln in _formatPackageList(plan["newlyDiscovered"], includeSchedule=True):
            print(ln)
        print(f"  Deferred (soaking): {len(plan['stillWaiting'])}")
        print(f"  Reboot required: {'YES (' + ', '.join(rebootPkgs) + ')' if rebootNeeded else 'No'}")
        return 0

    nextPending = dict(plan["nextPendingMap"])
    newState = {
        "pendingPackages": nextPending,
        "lastRebootNotifiedAt": prevState.get("lastRebootNotifiedAt") if rebootNeeded else None,
        "lastRunAt": nowUTC.isoformat(),
    }

    # 1. Install critical security updates immediately
    if plan["securityNow"] and not args.check_only:
        okSec, detailSec = installAptPackages(plan["securityNow"])
        if okSec:
            bodyLines = [
                f"Installed {len(plan['securityNow'])} critical security update(s) immediately on {hostName}:",
                "",
                *_formatPackageList(plan["securityNow"]),
            ]
            dispatchNotification(
                f"🔒 [SECURITY PATCH] {len(plan['securityNow'])} update(s) applied",
                "\n".join(bodyLines),
                raiseOnFailure=False,
            )
        else:
            dispatchNotification(
                "🚨 [OS UPDATES] Security update installation failed",
                f"Host: {hostName}\nError:\n{detailSec}",
                raiseOnFailure=False,
            )

    # 2. Install mature non-security updates (>= deferDays old)
    if plan["matureDeferred"] and not args.check_only:
        okDef, detailDef = installAptPackages(plan["matureDeferred"])
        if okDef:
            for p in plan["matureDeferred"]:
                nextPending.pop(p["name"], None)
            bodyLines = [
                f"Installed {len(plan['matureDeferred'])} deferred OS/firmware update(s) after {deferDays:g}-day soak on {hostName}:",
                "",
                *_formatPackageList(plan["matureDeferred"]),
            ]
            dispatchNotification(
                f"✅ [OS UPDATES] {len(plan['matureDeferred'])} deferred update(s) applied",
                "\n".join(bodyLines),
                raiseOnFailure=False,
            )
        else:
            dispatchNotification(
                "🚨 [OS UPDATES] Deferred update installation failed",
                f"Host: {hostName}\nError:\n{detailDef}",
                raiseOnFailure=False,
            )

    # 3. Announce newly discovered non-security updates ONCE (with their +7 day target date)
    if plan["newlyDiscovered"]:
        bodyLines = [
            f"{len(plan['newlyDiscovered'])} new non-security update(s) available on {hostName}.",
            f"Deferred for {deferDays:g} days before automatic install (security patches still apply immediately):",
            "",
            *_formatPackageList(plan["newlyDiscovered"], includeSchedule=True),
        ]
        delivered = dispatchNotification(
            f"📦 [OS UPDATES] {len(plan['newlyDiscovered'])} update(s) available (deferred {deferDays:g}d)",
            "\n".join(bodyLines),
            raiseOnFailure=False,
        )
        if delivered:
            for p in plan["newlyDiscovered"]:
                if p["name"] in nextPending:
                    nextPending[p["name"]]["notifiedVersion"] = p["candidateVersion"]

    # 4. Re-check reboot flag AFTER any installs above (never auto-reboots unexpectedly)
    rebootNeededAfter, shouldNotifyRebootAfter, rebootPkgsAfter = checkRebootRequired(newState, nowUTC)
    if rebootNeededAfter and shouldNotifyRebootAfter:
        pkgsText = ", ".join(rebootPkgsAfter) if rebootPkgsAfter else "kernel / system libraries"
        bodyLines = [
            f"A kernel or firmware update on {hostName} requires a reboot to take effect.",
            f"Triggering package(s): {pkgsText}",
            "",
            "Auto-reboot is disabled so you stay in control. Reboot whenever convenient via SSH:",
            "  sudo reboot",
        ]
        delivered = dispatchNotification(
            f"🔄 [REBOOT REQUIRED] {hostName} needs a restart",
            "\n".join(bodyLines),
            raiseOnFailure=False,
        )
        if delivered:
            newState["lastRebootNotifiedAt"] = nowUTC.isoformat()
    elif not rebootNeededAfter:
        newState["lastRebootNotifiedAt"] = None

    saveUpdateState(newState)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
