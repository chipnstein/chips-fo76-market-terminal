import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

load_dotenv(rootDir / ".env")

from dashboard.theme import seasonalThemeCatalog
from utils.notifier import (
    dispatchNotification,
    getChannelMode,
    getConfiguredChannels,
    sendEmailMessage,
)

watchdogStatePath = rootDir / "data" / "watchdog_state.json"
seasonsCachePath = rootDir / "data" / "seasons_calendar.json"
mapSpawnsDBPath = rootDir / "data" / "appalachia_spawns.db"
marketDBPath = rootDir / "data" / "market_history.db"
mappalachiaReleaseAPI = "https://api.github.com/repos/AHeroicLlama/Mappalachia/releases/latest"
mapReleaseCheckIntervalHours = 12.0
defaultServices = ("fo76-dashboard", "fo76-collector", "cloudflared")
defaultHealthURL = "http://127.0.0.1:8501/_stcore/health"
defaultMaxDiskPct = 85.0
defaultMinAvailMemPct = 10.0
defaultMaxTempC = 75.0
defaultMaxBackupAgeHours = 30.0
defaultMaxTradeAgeHours = 6.0
defaultReminderHours = 6.0


def _getEnvFloat(envKey: str, fallbackVal: float) -> float:
    rawVal = os.getenv(envKey, "").strip()
    if not rawVal:
        return fallbackVal
    try:
        return float(rawVal)
    except ValueError:
        return fallbackVal


def checkSystemdServices(serviceNames: tuple[str, ...]) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """Checks systemd service states; skips cleanly on non-systemd hosts (e.g. local dev)."""
    reportLines: list[tuple[str, str]] = []
    alerts: dict[str, str] = {}

    if not shutil.which("systemctl"):
        reportLines.append(("Services", "SKIP (systemctl not available on this OS)"))
        return reportLines, alerts

    for svcName in serviceNames:
        try:
            proc = subprocess.run(
                ["systemctl", "is-active", svcName],
                capture_output=True,
                text=True,
                timeout=5,
            )
            stateText = (proc.stdout or proc.stderr or "unknown").strip()
            if proc.returncode == 0 and stateText == "active":
                reportLines.append((f"Service: {svcName}", "OK (active)"))
            else:
                msg = f"Service '{svcName}' is NOT active (state: {stateText})"
                reportLines.append((f"Service: {svcName}", f"ALERT ({stateText})"))
                alerts[f"service:{svcName}"] = msg
        except (OSError, subprocess.SubprocessError) as err:
            msg = f"Failed to query service '{svcName}': {err}"
            reportLines.append((f"Service: {svcName}", f"ALERT ({err})"))
            alerts[f"service:{svcName}"] = msg

    return reportLines, alerts


def checkDashboardHealth(healthURL: str) -> tuple[tuple[str, str], dict[str, str]]:
    """Probes Streamlit's lightweight /_stcore/health endpoint without starting a session."""
    try:
        resp = requests.get(healthURL, timeout=6)
        bodyText = resp.text.strip().lower()
        if resp.status_code == 200 and bodyText == "ok":
            return ("Dashboard Health", f"OK (200 ok @ {healthURL})"), {}
        msg = f"Dashboard health check returned HTTP {resp.status_code} (body: {bodyText[:80]!r})"
        return ("Dashboard Health", f"ALERT (HTTP {resp.status_code})"), {"dashboard_http": msg}
    except requests.RequestException as err:
        msg = f"Dashboard health endpoint unreachable ({healthURL}): {err}"
        return ("Dashboard Health", f"ALERT ({err})"), {"dashboard_http": msg}


def checkDiskUsage(targetPath: Path, maxUsedPct: float) -> tuple[tuple[str, str], dict[str, str]]:
    """Checks root filesystem usage to warn before SQLite/logs can run out of disk space."""
    usage = shutil.disk_usage(targetPath)
    usedPct = (usage.used / usage.total) * 100.0 if usage.total > 0 else 0.0
    freeGB = usage.free / (1024**3)
    if usedPct >= maxUsedPct:
        msg = f"Disk usage is {usedPct:.1f}% (limit {maxUsedPct:.0f}%, only {freeGB:.2f} GB free)"
        return ("Disk Usage", f"ALERT ({usedPct:.1f}% used, {freeGB:.2f} GB free)"), {"disk_usage": msg}
    return ("Disk Usage", f"OK ({usedPct:.1f}% used, {freeGB:.2f} GB free)"), {}


def checkMemoryUsage(minAvailPct: float) -> tuple[tuple[str, str], dict[str, str]]:
    """Reads /proc/meminfo on Linux hosts to warn when available RAM drops critically low."""
    memInfoPath = Path("/proc/meminfo")
    if not memInfoPath.exists():
        return ("Memory (RAM)", "SKIP (/proc/meminfo not available)"), {}

    memValuesKB: dict[str, int] = {}
    for line in memInfoPath.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            memValuesKB[parts[0].rstrip(":")] = int(parts[1])

    totalKB = memValuesKB.get("MemTotal", 0)
    availKB = memValuesKB.get("MemAvailable", 0)
    if totalKB <= 0:
        return ("Memory (RAM)", "SKIP (unable to parse MemTotal)"), {}

    availPct = (availKB / totalKB) * 100.0
    availMB = availKB / 1024.0
    totalMB = totalKB / 1024.0
    if availPct < minAvailPct:
        msg = (
            f"Available RAM is critically low: {availPct:.1f}% "
            f"({availMB:.0f} MB / {totalMB:.0f} MB free, threshold {minAvailPct:.0f}%)"
        )
        return ("Memory (RAM)", f"ALERT ({availPct:.1f}% free)"), {"memory_low": msg}
    return ("Memory (RAM)", f"OK ({availPct:.1f}% free, {availMB:.0f}/{totalMB:.0f} MB)"), {}


def checkCPUTemp(maxTempC: float) -> tuple[tuple[str, str], dict[str, str]]:
    """Reads Linux thermal zone temperature (zero external tools required)."""
    thermalPath = Path("/sys/class/thermal/thermal_zone0/temp")
    if not thermalPath.exists():
        return ("CPU Temp", "SKIP (no Linux thermal_zone0)"), {}

    try:
        rawMilliC = float(thermalPath.read_text(encoding="utf-8").strip())
        tempC = rawMilliC / 1000.0 if rawMilliC > 200 else rawMilliC
    except (OSError, ValueError) as err:
        return ("CPU Temp", f"SKIP ({err})"), {}

    if tempC >= maxTempC:
        msg = f"CPU temperature is high: {tempC:.1f}°C (threshold {maxTempC:.1f}°C)"
        return ("CPU Temp", f"ALERT ({tempC:.1f}°C)"), {"cpu_temp": msg}
    return ("CPU Temp", f"OK ({tempC:.1f}°C)"), {}


def checkThrottleStatus() -> tuple[tuple[str, str], dict[str, str]]:
    """Checks hardware power/thermal throttling flags when vcgencmd is available."""
    vcgenBin = shutil.which("vcgencmd") or ("/usr/bin/vcgencmd" if Path("/usr/bin/vcgencmd").exists() else None)
    if not vcgenBin:
        return ("Power/Throttle", "SKIP (vcgencmd not installed)"), {}

    try:
        proc = subprocess.run([vcgenBin, "get_throttled"], capture_output=True, text=True, timeout=5)
        outText = (proc.stdout or "").strip()
        if proc.returncode != 0 or "=" not in outText:
            return ("Power/Throttle", f"SKIP ({outText or 'no permission'})"), {}
        hexStr = outText.split("=", 1)[1].strip()
        flagVal = int(hexStr, 16)
        if flagVal != 0:
            activeNow = bool(flagVal & 0xF)
            scopeNote = "ACTIVE right now" if activeNow else "occurred since last boot"
            msg = f"Hardware power/thermal throttling flag detected: {outText} ({scopeNote})"
            return ("Power/Throttle", f"ALERT ({outText})"), {"hw_throttled": msg}
        return ("Power/Throttle", f"OK ({outText})"), {}
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        return ("Power/Throttle", f"SKIP ({err})"), {}


def checkBackupFreshness(
    backupDir: Path, maxAgeHours: float
) -> tuple[tuple[str, str], dict[str, str]]:
    """Verifies nightly SQLite backups exist and ran within maxAgeHours."""
    if not backupDir.exists():
        return ("SQLite Backups", f"SKIP ({backupDir} not found)"), {}

    dbFiles = list(backupDir.glob("*.db"))
    if not dbFiles:
        msg = f"No .db backup files found inside {backupDir}"
        return ("SQLite Backups", "ALERT (0 backups found)"), {"backup_stale": msg}

    newestMtime = max(f.stat().st_mtime for f in dbFiles)
    ageHours = (datetime.now(timezone.utc).timestamp() - newestMtime) / 3600.0
    if ageHours > maxAgeHours:
        msg = f"Latest SQLite backup is {ageHours:.1f}h old (threshold {maxAgeHours:.0f}h) in {backupDir}"
        return ("SQLite Backups", f"ALERT (latest {ageHours:.1f}h ago)"), {"backup_stale": msg}
    return ("SQLite Backups", f"OK (latest {ageHours:.1f}h ago, {len(dbFiles)} files)"), {}


def checkTradeFeedFreshness(
    dbPath: Path, maxAgeHours: float
) -> tuple[tuple[str, str], dict[str, str]]:
    """
    Checks that market_history.db has received at least one scraped trade within
    maxAgeHours. Opens SQLite strictly read-only so it never contends with writers.
    Catches silent collector failures where the systemd service remains 'active'.
    """
    if not dbPath.exists():
        return ("Reddit Trade Feed", f"SKIP ({dbPath.name} not found)"), {}

    dbURI = f"{dbPath.resolve().as_uri()}?mode=ro"
    dbConn = None
    try:
        dbConn = sqlite3.connect(dbURI, uri=True, timeout=3.0)
        latestRow = dbConn.execute("SELECT MAX(created_utc) FROM trades").fetchone()
    except sqlite3.Error as err:
        msg = f"Unable to query trade freshness in {dbPath.name}: {err}"
        return ("Reddit Trade Feed", f"ALERT (SQLite error)"), {"trade_feed_stale": msg}
    finally:
        if dbConn is not None:
            dbConn.close()

    latestRawTS = str(latestRow[0]).strip() if latestRow and latestRow[0] else ""
    if not latestRawTS:
        msg = f"No trade rows found in {dbPath.name} — check 'journalctl -u fo76-collector'"
        return ("Reddit Trade Feed", "ALERT (0 trades in DB)"), {"trade_feed_stale": msg}

    # Normalize ISO-8601 variants (trailing 'Z' or '+0000' without colon) for cross-version safety
    normalizedTS = latestRawTS
    if normalizedTS.endswith("Z"):
        normalizedTS = normalizedTS[:-1] + "+00:00"
    elif len(normalizedTS) >= 5 and normalizedTS[-5] in ("+", "-") and ":" not in normalizedTS[-5:]:
        normalizedTS = normalizedTS[:-2] + ":" + normalizedTS[-2:]

    try:
        latestDT = datetime.fromisoformat(normalizedTS)
        if latestDT.tzinfo is None:
            latestDT = latestDT.replace(tzinfo=timezone.utc)
        latestDT = latestDT.astimezone(timezone.utc)
    except ValueError as err:
        msg = f"Invalid created_utc timestamp ({latestRawTS!r}) in {dbPath.name}: {err}"
        return ("Reddit Trade Feed", "ALERT (invalid timestamp)"), {"trade_feed_stale": msg}

    ageHours = max(0.0, (datetime.now(timezone.utc) - latestDT).total_seconds() / 3600.0)
    latestLabel = latestDT.strftime("%Y-%m-%d %H:%M UTC")
    if ageHours > maxAgeHours:
        msg = (
            f"Latest scraped trade in {dbPath.name} is {ageHours:.1f}h old "
            f"(threshold {maxAgeHours:.0f}h, last post: {latestLabel}) — "
            f"check 'journalctl -u fo76-collector'"
        )
        return ("Reddit Trade Feed", f"ALERT (latest {ageHours:.1f}h ago)"), {"trade_feed_stale": msg}
    return ("Reddit Trade Feed", f"OK (latest trade {ageHours:.1f}h ago)"), {}


def runAllHealthChecks() -> tuple[list[tuple[str, str]], dict[str, str]]:
    """Executes all configured health checks and returns (reportRows, activeAlertsDict)."""
    rawServices = os.getenv("WATCHDOG_SERVICES", "").strip()
    servicesTuple = (
        tuple(s.strip() for s in rawServices.split(",") if s.strip())
        if rawServices
        else defaultServices
    )
    healthURL = os.getenv("WATCHDOG_HEALTH_URL", defaultHealthURL).strip() or defaultHealthURL
    maxDiskPct = _getEnvFloat("WATCHDOG_MAX_DISK_PCT", defaultMaxDiskPct)
    minAvailMemPct = _getEnvFloat("WATCHDOG_MIN_MEM_PCT", defaultMinAvailMemPct)
    maxTempC = _getEnvFloat("WATCHDOG_MAX_TEMP_C", defaultMaxTempC)
    maxBackupHours = _getEnvFloat("WATCHDOG_MAX_BACKUP_HOURS", defaultMaxBackupAgeHours)
    maxTradeAgeHours = _getEnvFloat("WATCHDOG_MAX_TRADE_AGE_HOURS", defaultMaxTradeAgeHours)
    backupDirStr = os.getenv("WATCHDOG_BACKUP_DIR", "").strip()
    backupDir = Path(backupDirStr) if backupDirStr else (rootDir / "backups")
    marketDBOverride = os.getenv("WATCHDOG_MARKET_DB_PATH", "").strip()
    resolvedMarketDBPath = Path(marketDBOverride) if marketDBOverride else marketDBPath

    reportRows: list[tuple[str, str]] = []
    activeAlerts: dict[str, str] = {}

    svcRows, svcAlerts = checkSystemdServices(servicesTuple)
    reportRows.extend(svcRows)
    activeAlerts.update(svcAlerts)

    for rowItem, alertDict in (
        checkDashboardHealth(healthURL),
        checkDiskUsage(rootDir, maxDiskPct),
        checkMemoryUsage(minAvailMemPct),
        checkCPUTemp(maxTempC),
        checkThrottleStatus(),
        checkBackupFreshness(backupDir, maxBackupHours),
        checkTradeFeedFreshness(resolvedMarketDBPath, maxTradeAgeHours),
    ):
        reportRows.append(rowItem)
        activeAlerts.update(alertDict)

    return reportRows, activeAlerts


def loadWatchdogState(statePath: Path = watchdogStatePath) -> dict:
    if not statePath.exists():
        return {"activeAlerts": {}, "lastAlertSentAt": None}
    try:
        return json.loads(statePath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"activeAlerts": {}, "lastAlertSentAt": None}


def saveWatchdogState(stateDict: dict, statePath: Path = watchdogStatePath) -> None:
    statePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = statePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(stateDict, indent=2), encoding="utf-8")
    tmpPath.replace(statePath)


def shouldSendAlertEmail(
    prevState: dict,
    currentAlerts: dict[str, str],
    nowUTC: datetime,
    reminderHours: float = defaultReminderHours,
) -> tuple[str | None, str]:
    """
    Decides whether to send an ALERT, RECOVERED, or no email (prevents inbox spam).
    Returns (eventType: 'ALERT' | 'RECOVERED' | None, reasonText).
    """
    prevAlerts = prevState.get("activeAlerts") or {}
    if currentAlerts:
        newKeys = set(currentAlerts.keys()) - set(prevAlerts.keys())
        if newKeys:
            return "ALERT", f"New alert(s): {', '.join(sorted(newKeys))}"

        lastSentRaw = prevState.get("lastAlertSentAt")
        if not lastSentRaw:
            return "ALERT", "Initial alert notification"
        try:
            lastSentDT = datetime.fromisoformat(lastSentRaw)
            if lastSentDT.tzinfo is None:
                lastSentDT = lastSentDT.replace(tzinfo=timezone.utc)
            hoursSinceLast = (nowUTC - lastSentDT).total_seconds() / 3600.0
            if hoursSinceLast >= reminderHours:
                return "ALERT", f"Ongoing alert reminder ({hoursSinceLast:.1f}h since last email)"
        except ValueError:
            return "ALERT", "Invalid prior timestamp"
        return None, "Alert already active within cooldown window"

    if prevAlerts:
        return "RECOVERED", "All previously failing checks are now healthy"
    return None, "All checks healthy"


def checkSeasonalThemeCoverage(
    cachePath: Path = seasonsCachePath,
    knownSeasons: dict | None = None,
) -> tuple[tuple[str, str], dict | None]:
    """
    Checks whether the currently synced Fallout 76 Season has a curated theme preset
    in seasonalThemeCatalog. Returns (reportRow, unconfiguredSeasonInfoOrNone).
    Informational only — never marks server health as failing.
    """
    if not cachePath.exists():
        return ("Seasonal Theme", "SKIP (seasons_calendar.json not found)"), None

    try:
        payload = json.loads(cachePath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        return ("Seasonal Theme", f"SKIP (unreadable cache: {err})"), None

    seasonInfo = payload.get("season") or {}
    rawNum = seasonInfo.get("season_number")
    if rawNum is None:
        return ("Seasonal Theme", "SKIP (no season_number in cache)"), None

    try:
        seasonNum = int(rawNum)
    except (TypeError, ValueError):
        return ("Seasonal Theme", f"SKIP (invalid season_number: {rawNum!r})"), None

    seasonTitle = str(seasonInfo.get("title") or f"Season {seasonNum}").strip()
    catalog = knownSeasons if knownSeasons is not None else seasonalThemeCatalog
    if seasonNum in catalog:
        return ("Seasonal Theme", f"OK (Season {seasonNum} configured)"), None

    return (
        "Seasonal Theme",
        f"INFO (New Season {seasonNum} detected — no custom theme preset yet)",
    ), {
        "seasonNumber": seasonNum,
        "title": seasonTitle,
        "description": str(seasonInfo.get("description") or "").strip(),
        "officialURL": str(
            seasonInfo.get("official_url")
            or payload.get("source_url")
            or "https://fallout.bethesda.net/en-EU/games/fallout-76/seasons"
        ).strip(),
    }


def checkMapSpawnsUpstreamUpdate(
    prevState: dict,
    nowUTC: datetime,
    dbPath: Path = mapSpawnsDBPath,
) -> tuple[tuple[str, str], dict | None, str | None]:
    """
    Checks GitHub Releases at most once every 12h to detect newer Mappalachia game-patch DBs
    compared against local `data/appalachia_spawns.db`.
    Informational only: never marks server health as failing.
    Returns (reportRow, updateMetaOrNone, updatedCheckTimestampISO).
    """
    if not dbPath.exists():
        return ("Map Spawns DB", "SKIP (appalachia_spawns.db not built yet)"), None, prevState.get("lastMapReleaseCheckAt")

    try:
        conn = sqlite3.connect(f"file:{dbPath.as_posix()}?mode=ro", uri=True)
        row = conn.execute("SELECT value FROM meta WHERE key = 'release_tag' LIMIT 1").fetchone()
        verRow = conn.execute("SELECT value FROM meta WHERE key = 'game_version' LIMIT 1").fetchone()
        conn.close()
        localTag = str(row[0]).strip() if row else ""
        localGameVer = str(verRow[0]).strip() if verRow else "unknown"
    except sqlite3.Error as err:
        return ("Map Spawns DB", f"SKIP (unreadable DB: {err})"), None, prevState.get("lastMapReleaseCheckAt")

    # Throttle GitHub Releases polling to once per 12h to stay well inside unauthenticated rate limits
    lastCheckISO = prevState.get("lastMapReleaseCheckAt")
    if lastCheckISO:
        try:
            lastCheckDT = datetime.fromisoformat(str(lastCheckISO))
            if (nowUTC - lastCheckDT).total_seconds() < mapReleaseCheckIntervalHours * 3600:
                return (
                    "Map Spawns DB",
                    f"OK (local {localTag or 'unknown'}, Game {localGameVer}; upstream check throttled)",
                ), None, lastCheckISO
        except ValueError:
            pass

    try:
        resp = requests.get(
            mappalachiaReleaseAPI,
            headers={"User-Agent": "Terminal76-Watchdog/1.0 (+https://terminal76.trade)"},
            timeout=10,
        )
        if resp.status_code != 200:
            return (
                "Map Spawns DB",
                f"OK (local {localTag or 'unknown'}; GitHub HTTP {resp.status_code})",
            ), None, nowUTC.isoformat()
        relPayload = resp.json()
    except (requests.RequestException, ValueError):
        return (
            "Map Spawns DB",
            f"OK (local {localTag or 'unknown'}; upstream check skipped)",
        ), None, nowUTC.isoformat()

    upstreamTag = str(relPayload.get("tag_name") or "").strip()
    releaseURL = str(
        relPayload.get("html_url") or "https://github.com/AHeroicLlama/Mappalachia/releases/latest"
    ).strip()
    releaseName = str(relPayload.get("name") or upstreamTag).strip()

    if not upstreamTag or upstreamTag == localTag:
        return (
            "Map Spawns DB",
            f"OK (up to date: {localTag or upstreamTag}, Game {localGameVer})",
        ), None, nowUTC.isoformat()

    return (
        "Map Spawns DB",
        f"INFO (Upstream Mappalachia {upstreamTag} available; local is {localTag or 'unknown'})",
    ), {
        "localTag": localTag or "unknown",
        "localGameVer": localGameVer,
        "upstreamTag": upstreamTag,
        "releaseName": releaseName,
        "releaseURL": releaseURL,
    }, nowUTC.isoformat()


def formatMapUpdateHeadsUpBody(mapUpdateMeta: dict, nowUTC: datetime) -> str:
    lines = [
        "A newer Mappalachia game-update database release was detected on GitHub:",
        "",
        f"Upstream Release: {mapUpdateMeta['releaseName']} ({mapUpdateMeta['upstreamTag']})",
        f"Local Curated DB: {mapUpdateMeta['localTag']} (Game {mapUpdateMeta['localGameVer']})",
        f"Release Notes: {mapUpdateMeta['releaseURL']}",
        f"Detected: {nowUTC.strftime('%Y-%m-%d %H:%M:%S UTC')}",
        "",
        "To refresh Terminal76.trade's curated spawn database on the Pi, run:",
        "  /opt/market76/.venv/bin/python /opt/market76/collectors/sync_map_spawns.py",
        "",
        "- Terminal76.trade Watchdog",
    ]
    return "\n".join(lines)


def sendAlertEmail(subjectText: str, bodyText: str) -> None:
    """Backward-compatible SMTP email helper delegated to utils.notifier."""
    sendEmailMessage(subjectText, bodyText)


def formatSeasonHeadsUpBody(seasonMeta: dict, nowUTC: datetime) -> str:
    lines = [
        f"A new Fallout 76 Season was detected in data/seasons_calendar.json without a matching preset in seasonalThemeCatalog:",
        "",
        f"Season: {seasonMeta['title']} (#{seasonMeta['seasonNumber']})",
    ]
    if seasonMeta.get("description"):
        lines.append(f"Summary: {seasonMeta['description']}")
    lines.extend(
        [
            f"Source: {seasonMeta['officialURL']}",
            f"Detected: {nowUTC.strftime('%Y-%m-%d %H:%M:%S UTC')}",
            "",
            "Next step: Curate a new theme entry in dashboard/theme.py (seasonalThemeCatalog) "
            "and dashboard/icons.py (seasonalIconPaletteCatalog). Previous seasons stay archived as inactive presets.",
            "",
            "-- Terminal76.trade Watchdog",
        ]
    )
    return "\n".join(lines)


def formatReportBody(
    headline: str,
    reportRows: list[tuple[str, str]],
    activeAlerts: dict[str, str],
    nowUTC: datetime,
) -> str:
    hostName = socket.gethostname()
    lines = [
        headline,
        "",
        f"Host: {hostName}",
        f"Time: {nowUTC.strftime('%Y-%m-%d %H:%M:%S UTC')}",
        "",
    ]
    if activeAlerts:
        lines.append("Active Issues:")
        for errMsg in activeAlerts.values():
            lines.append(f"  - {errMsg}")
        lines.append("")

    lines.append("Full Health Snapshot:")
    for labelText, statusText in reportRows:
        lines.append(f"  - {labelText}: {statusText}")
    lines.append("")
    lines.append("-- Terminal76.trade Health Watchdog")
    return "\n".join(lines)


def pingOptionalHealthchecks() -> None:
    """Optional dead-man's-switch heartbeat (e.g. Healthchecks.io) when all checks pass."""
    pingURL = os.getenv("HEALTHCHECKS_PING_URL", "").strip()
    if not pingURL:
        return
    try:
        requests.get(pingURL, timeout=8)
    except requests.RequestException:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Terminal76.trade Server Health Watchdog (Telegram + SMTP Alerts)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print health report without sending notifications or saving state",
    )
    parser.add_argument(
        "--test-alert",
        action="store_true",
        help="Send a one-shot test notification via configured channel(s) (Telegram primary / SMTP fallback)",
    )
    parser.add_argument(
        "--test-email",
        action="store_true",
        help="Send a one-shot test email specifically via SMTP to verify email fallback settings",
    )
    args = parser.parse_args()

    nowUTC = datetime.now(timezone.utc)
    prevState = loadWatchdogState()
    reportRows, activeAlerts = runAllHealthChecks()
    seasonRow, missingSeasonMeta = checkSeasonalThemeCoverage()
    reportRows.append(seasonRow)
    mapRow, mapUpdateMeta, updatedMapCheckISO = checkMapSpawnsUpstreamUpdate(prevState, nowUTC)
    reportRows.append(mapRow)

    configuredChannels = getConfiguredChannels()
    channelSummary = ", ".join(configuredChannels) if configuredChannels else "none"
    reportRows.append(("Alert Channels", f"mode={getChannelMode()} ({channelSummary})"))

    if args.dry_run:
        print(formatReportBody("Terminal76.trade Health Watchdog (Dry Run)", reportRows, activeAlerts, nowUTC))
        return 1 if activeAlerts else 0

    if args.test_alert:
        body = formatReportBody(
            "This is a test notification from the Terminal76.trade Health Watchdog. Alerts are configured properly!",
            reportRows,
            activeAlerts,
            nowUTC,
        )
        delivered = dispatchNotification("[TEST] Terminal76.trade Health Watchdog", body)
        print(f"Test notification delivered via: {', '.join(delivered)}")
        return 0

    if args.test_email:
        body = formatReportBody(
            "This is a test SMTP fallback notification from the Terminal76.trade Health Watchdog.",
            reportRows,
            activeAlerts,
            nowUTC,
        )
        delivered = dispatchNotification(
            "[TEST] Terminal76.trade Health Watchdog (SMTP)",
            body,
            channelMode="email",
        )
        print(f"Test email delivered via: {', '.join(delivered)}")
        return 0

    reminderHours = _getEnvFloat("WATCHDOG_REMINDER_HOURS", defaultReminderHours)
    eventType, _ = shouldSendAlertEmail(prevState, activeAlerts, nowUTC, reminderHours=reminderHours)

    newState = {
        "activeAlerts": activeAlerts,
        "lastAlertSentAt": prevState.get("lastAlertSentAt"),
        "lastCheckedAt": nowUTC.isoformat(),
        "notifiedSeasonNumber": prevState.get("notifiedSeasonNumber"),
        "lastMapReleaseCheckAt": updatedMapCheckISO,
        "notifiedMapReleaseTag": prevState.get("notifiedMapReleaseTag"),
    }

    if eventType == "ALERT":
        subject = f"🚨 [ALERT] Terminal76.trade Server Health Issue ({len(activeAlerts)} active)"
        body = formatReportBody(
            "One or more server health checks failed on Terminal76.trade:",
            reportRows,
            activeAlerts,
            nowUTC,
        )
        dispatchNotification(subject, body)
        newState["lastAlertSentAt"] = nowUTC.isoformat()
    elif eventType == "RECOVERED":
        subject = "✅ [RECOVERED] Terminal76.trade Server Health OK"
        body = formatReportBody(
            "All previously failing health checks on Terminal76.trade have recovered:",
            reportRows,
            {},
            nowUTC,
        )
        dispatchNotification(subject, body)
        newState["lastAlertSentAt"] = None

    # One-time informational heads-up when a brand-new Fallout 76 Season drops
    if missingSeasonMeta is not None:
        newSeasonNum = missingSeasonMeta["seasonNumber"]
        if prevState.get("notifiedSeasonNumber") != newSeasonNum:
            seasonSubject = (
                f"🎨 [NEW SEASON] Fallout 76 Season {newSeasonNum} detected — time for a new theme!"
            )
            seasonBody = formatSeasonHeadsUpBody(missingSeasonMeta, nowUTC)
            dispatchNotification(seasonSubject, seasonBody)
            newState["notifiedSeasonNumber"] = newSeasonNum

    # One-time informational heads-up when a newer Mappalachia game-patch DB drops
    if mapUpdateMeta is not None:
        newMapTag = mapUpdateMeta["upstreamTag"]
        if prevState.get("notifiedMapReleaseTag") != newMapTag:
            mapSubject = (
                f"🗺️ [MAP UPDATE] Mappalachia {newMapTag} available - refresh appalachia_spawns.db"
            )
            mapBody = formatMapUpdateHeadsUpBody(mapUpdateMeta, nowUTC)
            dispatchNotification(mapSubject, mapBody)
            newState["notifiedMapReleaseTag"] = newMapTag

    saveWatchdogState(newState)

    if not activeAlerts:
        pingOptionalHealthchecks()

    return 1 if activeAlerts else 0


if __name__ == "__main__":
    raise SystemExit(main())
