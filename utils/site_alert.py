"""
Lightweight Admin-Only Site Alerts & Known Issues Banner State Engine.

Stores site-wide known-issue, fix, or user-action-required banners atomically in
gitignored `data/site_alert.json` (<1ms local reads, zero external dependencies).
Supports silent server-side auto-expiry (`expires_at` in UTC) without displaying
any countdown or expiry timestamp to public visitors.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

rootDir = Path(__file__).resolve().parent.parent
siteAlertFilePath = rootDir / "data" / "site_alert.json"

validAlertSeverities: tuple[str, ...] = ("warning", "important", "critical")

# Canonical (url_path, label) catalog matching dashboard/app.py st.Page routes
siteAlertPageOptions: list[tuple[str, str]] = [
    ("", "Trading (/)"),
    ("stash", "My Stash (/stash)"),
    ("minerva", "Minerva (/minerva)"),
    ("events", "Events (/events)"),
    ("atomic-shop", "Atomic Shop (/atomic-shop)"),
    ("challenges", "Challenges (/challenges)"),
    ("map", "Appalachia Map (/map)"),
    ("builds", "Builds (/builds)"),
    ("kitchen", "Wasteland Kitchen (/kitchen)"),
    ("status", "Server Status (/status)"),
    ("about", "About & Credits (/about)"),
    ("disclaimer", "Disclaimer & T&Cs (/disclaimer)"),
]
siteAlertPageLabelMap: dict[str, str] = dict(siteAlertPageOptions)


def normalizePageURLPath(rawPath: str | None) -> str:
    """Normalizes a Streamlit st.Page url_path into lowercase slug form ('' for root '/')."""
    return str(rawPath or "").strip().strip("/").lower()


def formatAlertScopeSummary(targetPages: list[str] | None) -> str:
    """Formats target page list cleanly for Admin status card and Audit Log entries."""
    if not targetPages:
        return "All pages"
    labels = [siteAlertPageLabelMap.get(p, f"/{p}" if p else "/") for p in targetPages]
    return "Pages: " + ", ".join(labels)


def isSiteAlertVisibleOnPage(alertState: dict, currentPageURLPath: str | None) -> bool:
    """Returns True when an active Site Alert should display on currentPageURLPath."""
    if not alertState or not alertState.get("isVisible"):
        return False
    targetPages = alertState.get("targetPages") or []
    if not targetPages:
        return True
    normCurrent = normalizePageURLPath(currentPageURLPath)
    return normCurrent in {normalizePageURLPath(p) for p in targetPages}

alertSeverityMeta: dict[str, dict[str, str]] = {
    "warning": {
        "label": "Warning (Yellow)",
        "badge": "WARNING",
        "pillVariant": "partial",
        "cssClass": "m76-site-alert-warning",
    },
    "important": {
        "label": "Important (Orange)",
        "badge": "IMPORTANT",
        "pillVariant": "important",
        "cssClass": "m76-site-alert-important",
    },
    "critical": {
        "label": "Critical (Red)",
        "badge": "CRITICAL",
        "pillVariant": "cancelled",
        "cssClass": "m76-site-alert-critical",
    },
}


def _parseUTCIso(rawVal: str | None) -> datetime | None:
    if not rawVal:
        return None
    try:
        dtObj = datetime.fromisoformat(str(rawVal).strip().replace("Z", "+00:00"))
        if dtObj.tzinfo is None:
            dtObj = dtObj.replace(tzinfo=timezone.utc)
        return dtObj.astimezone(timezone.utc)
    except ValueError:
        return None


def saveSiteAlert(
    active: bool,
    severity: str = "warning",
    title: str = "",
    message: str = "",
    expiresAtUTC: datetime | None = None,
    targetPages: list[str] | None = None,
    updatedBy: str = "Admin",
    filePath: Path = siteAlertFilePath,
) -> dict:
    """Atomically persists the Admin-only Site Alert banner to data/site_alert.json."""
    cleanSeverity = str(severity or "warning").strip().lower()
    if cleanSeverity not in validAlertSeverities:
        cleanSeverity = "warning"

    cleanPages: list[str] = []
    if targetPages:
        seenPages: set[str] = set()
        for rawSlug in targetPages:
            normSlug = normalizePageURLPath(rawSlug)
            if normSlug in siteAlertPageLabelMap and normSlug not in seenPages:
                seenPages.add(normSlug)
                cleanPages.append(normSlug)

    nowUTC = datetime.now(timezone.utc)
    expISO = (
        expiresAtUTC.astimezone(timezone.utc).isoformat()
        if isinstance(expiresAtUTC, datetime)
        else None
    )
    payload = {
        "active": bool(active),
        "severity": cleanSeverity,
        "title": str(title or "").strip(),
        "message": str(message or "").strip(),
        "target_pages": cleanPages,
        "expires_at": expISO,
        "updated_at": nowUTC.isoformat(),
        "updated_by": str(updatedBy or "Admin").strip(),
    }

    filePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = filePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmpPath.replace(filePath)
    return payload


def clearSiteAlert(
    updatedBy: str = "Admin",
    filePath: Path = siteAlertFilePath,
) -> dict:
    """Disables any active Site Alert banner cleanly."""
    return saveSiteAlert(
        active=False,
        severity="warning",
        title="",
        message="",
        expiresAtUTC=None,
        updatedBy=updatedBy,
        filePath=filePath,
    )


def loadSiteAlertState(
    nowUTC: datetime | None = None,
    filePath: Path = siteAlertFilePath,
) -> dict:
    """
    Reads data/site_alert.json in <1ms and returns live visibility state:
      - 'active': currently live (`isVisible=True`)
      - 'expired': hidden `expires_at` passed -> automatically hidden (`isVisible=False`)
      - 'inactive': disabled or missing file -> hidden (`isVisible=False`)
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    baseInactive = {
        "state": "inactive",
        "isVisible": False,
        "severity": "warning",
        "badge": "",
        "pillVariant": "partial",
        "cssClass": "m76-site-alert-warning",
        "title": "",
        "message": "",
        "targetPages": [],
        "expiresAtUTC": None,
        "updatedAt": None,
        "updatedBy": None,
    }

    if not filePath.exists():
        return baseInactive

    try:
        rawData = json.loads(filePath.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return baseInactive

    if not rawData.get("active"):
        return {
            **baseInactive,
            "updatedAt": rawData.get("updated_at"),
            "updatedBy": rawData.get("updated_by"),
        }

    sevKey = str(rawData.get("severity") or "warning").strip().lower()
    if sevKey not in validAlertSeverities:
        sevKey = "warning"
    sevMeta = alertSeverityMeta[sevKey]

    titleText = str(rawData.get("title") or "").strip()
    messageText = str(rawData.get("message") or "").strip()
    if not titleText and not messageText:
        return baseInactive

    rawTargetPages = rawData.get("target_pages")
    parsedTargetPages: list[str] = (
        [normalizePageURLPath(p) for p in rawTargetPages if isinstance(p, str)]
        if isinstance(rawTargetPages, list)
        else []
    )

    expDT = _parseUTCIso(rawData.get("expires_at"))
    if expDT is not None and refUTC >= expDT:
        return {
            **baseInactive,
            "state": "expired",
            "severity": sevKey,
            "badge": sevMeta["badge"],
            "pillVariant": sevMeta["pillVariant"],
            "cssClass": sevMeta["cssClass"],
            "title": titleText,
            "message": messageText,
            "targetPages": parsedTargetPages,
            "expiresAtUTC": expDT,
            "updatedAt": rawData.get("updated_at"),
            "updatedBy": rawData.get("updated_by"),
        }

    return {
        "state": "active",
        "isVisible": True,
        "severity": sevKey,
        "badge": sevMeta["badge"],
        "pillVariant": sevMeta["pillVariant"],
        "cssClass": sevMeta["cssClass"],
        "title": titleText,
        "message": messageText,
        "targetPages": parsedTargetPages,
        "expiresAtUTC": expDT,
        "updatedAt": rawData.get("updated_at"),
        "updatedBy": rawData.get("updated_by"),
    }
