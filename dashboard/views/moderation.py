from datetime import datetime, timedelta, timezone
from html import escape

import streamlit as st

from collectors.sync_atomic_shop import classifyShopWeekWindow, loadAtomicShopData
from dashboard.auth import (
    getAdminDiscordIDs,
    handle_discord_callback,
    isAdminUser,
    isApproverUser,
)
from dashboard.icons import getIconSVG, renderPageHeading
from dashboard.layout import buildSiteAlertBannerHTML
from dashboard.theme import buildPillHTML
from database.listings_db import ListingsDB
from utils.atomic_freebies import (
    clearBonusFreebie,
    clearDailyFreebie,
    dailyUtilityPresets,
    formatFreebieDisplayName,
    getNextWeeklyShopResetUTC,
    loadAtomicFreebiesState,
    saveBonusFreebie,
    saveDailyFreebie,
)
from utils.maintenance import (
    clearMaintenanceBanner,
    getNextTuesdayPatchWindow,
    levelDefaults,
    loadMaintenanceState,
    saveMaintenanceBanner,
    validBannerLevels,
)
from utils.site_alert import (
    alertSeverityMeta,
    clearSiteAlert,
    formatAlertScopeSummary,
    loadSiteAlertState,
    saveSiteAlert,
    siteAlertPageLabelMap,
    siteAlertPageOptions,
    validAlertSeverities,
)
from utils.timezone_helper import (
    formatLocalDailyResetTime,
    formatLocalDateTime,
    formatLocalTimeOnly,
    getCurrentTimezoneLabel,
    getUserTimezone,
)

db = ListingsDB()
sessionUser = handle_discord_callback()

# Always re-verify live DB role status so revoking a Moderator takes effect immediately
liveUser = db.getUserByID(sessionUser["discord_id"]) if sessionUser else None
if liveUser:
    st.session_state["discord_user"] = liveUser

if not isApproverUser(liveUser):
    st.error("Access denied: Admin or Moderator privileges are required to view this page.")
    st.stop()

isAdmin = isAdminUser(liveUser)
adminIDs = getAdminDiscordIDs()
actorDiscordID = str(liveUser["discord_id"])
actorDisplayName = str(liveUser.get("global_name") or liveUser.get("username") or actorDiscordID)
actorRoleLabel = "ADMIN" if isAdmin else "MODERATOR"


def formatTimestampLocal(isoText: str | None) -> str:
    return formatLocalDateTime(isoText, fmt="%Y-%m-%d %H:%M", includeTZ=True, fallback="N/A")


def buildRoleBadgeHTML(isAdminRole: bool, isModeratorRole: bool) -> str:
    if isAdminRole:
        return (
            f"<span class='m76-pill m76-pill-bundle'>{getIconSVG('admin', 14)}"
            f"<span>ADMIN</span></span>"
        )
    if isModeratorRole:
        return (
            f"<span class='m76-pill m76-pill-completed'>{getIconSVG('moderation', 14)}"
            f"<span>MODERATOR</span></span>"
        )
    return buildPillHTML("USER", "platform")


def buildActionBadgeHTML(actionType: str) -> str:
    actionMap = {
        "BANNER_SET": ("BANNER PUBLISHED", "partial"),
        "BANNER_CLEAR": ("BANNER CLEARED", "completed"),
        "ALERT_SET": ("SITE ALERT PUBLISHED", "important"),
        "ALERT_CLEAR": ("SITE ALERT CLEARED", "completed"),
        "FREEBIE_SET": ("FREEBIE PUBLISHED", "wts"),
        "FREEBIE_CLEAR": ("FREEBIE CLEARED", "completed"),
        "MOD_GRANTED": ("MODERATOR GRANTED", "wts"),
        "MOD_REVOKED": ("MODERATOR REVOKED", "cancelled"),
    }
    label, variant = actionMap.get(str(actionType or "").upper(), (str(actionType or "ACTION"), "platform"))
    return buildPillHTML(label, variant)


def formatBannerWindowSummary(startsAtUTC: datetime | None, endsAtUTC: datetime | None) -> str:
    startStr = startsAtUTC.strftime("%b %d %H:%M UTC") if startsAtUTC else "Now"
    endStr = endsAtUTC.strftime("%b %d %H:%M UTC") if endsAtUTC else "Manual clear"
    return f"Window: {startStr} → {endStr}"


# --- Page Header ---
rolePill = buildRoleBadgeHTML(isAdmin, True)
renderPageHeading("moderation", "Moderation Console")
st.markdown(
    f"Signed in as <strong>{escape(actorDisplayName)}</strong> &nbsp;{rolePill}",
    unsafe_allow_html=True,
)

sectionOptions = ["Site Banner"]
if isAdmin:
    sectionOptions.append("Site Alerts")
sectionOptions.extend(["Daily Freebies", "Audit Log"])
if isAdmin:
    sectionOptions.append("Manage Moderators")

selectedSection = (
    st.segmented_control(
        "Moderation View",
        options=sectionOptions,
        default=sectionOptions[0],
        key="moderationSectionControl",
        label_visibility="collapsed",
    )
    or sectionOptions[0]
)

st.divider()

# ==============================================================================
# SECTION 1: SITE BANNER (Admins & Moderators)
# ==============================================================================
if selectedSection == "Site Banner":
    nowUTC = datetime.now(timezone.utc)
    liveMaint = loadMaintenanceState(nowUTC=nowUTC)

    st.caption(
        "Publish a site-wide **Maintenance**, **Server Outage**, or **System Notice** banner across every page "
        "and on **Info ▾ → Server Status**. Banners with an end time automatically expire and hide themselves. "
        "All changes are recorded in the **Audit Log**."
    )

    with st.container(border=True):
        colCurrState, colCurrClear = st.columns([3.4, 1.3], vertical_alignment="center")
        with colCurrState:
            if liveMaint["isVisible"]:
                pillVar = {"maintenance": "partial", "outage": "cancelled", "info": "wtb"}.get(
                    liveMaint["level"], "partial"
                )
                expInfo = (
                    f"Auto-clears {formatLocalDateTime(liveMaint['endsAtUTC'], fmt='%b %d, %H:%M', includeTZ=True)}"
                    if liveMaint["endsAtUTC"]
                    else "Active until manually cleared"
                )
                updatedMeta = (
                    f" • Set by {liveMaint['updatedBy']}"
                    if liveMaint.get("updatedBy")
                    else ""
                )
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{buildPillHTML(liveMaint['state'].upper() + ' • ' + liveMaint['badge'], pillVar)} "
                    f"&nbsp;<strong>{escape(liveMaint['title'])}</strong><br/>"
                    f"<span style='opacity:0.82; font-size:0.88rem;'>{escape(liveMaint['message'])}</span><br/>"
                    f"<span style='opacity:0.68; font-size:0.82rem;'>{escape(expInfo + updatedMeta)}</span>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{buildPillHTML('INACTIVE', 'completed')} &nbsp;<strong>No banner currently shown to visitors.</strong>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
        with colCurrClear:
            if st.button(
                "✖ Clear Active Banner",
                width="stretch",
                disabled=not liveMaint["isVisible"],
                key="btnClearMaintBanner",
            ):
                prevTitle = liveMaint.get("title") or "Active Banner"
                clearMaintenanceBanner(updatedBy=actorDisplayName)
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="BANNER_CLEAR",
                    targetSummary=f"Cleared banner: {prevTitle}",
                    details=f"Previous level: {liveMaint.get('level') or 'maintenance'}",
                )
                st.toast("Maintenance banner cleared.")
                st.rerun()

    st.markdown("#### Quick 1-Click Presets")
    tueStart, tueEnd = getNextTuesdayPatchWindow(nowUTC=nowUTC)
    tueStartLocalStr = formatLocalDateTime(tueStart, fmt="%b %d %H:%M", includeTZ=False)
    tueEndLocalStr = formatLocalTimeOnly(tueEnd, includeTZ=True)
    colPreTue, colPreHotfix, colPreOutage = st.columns(3)
    with colPreTue:
        if st.button(
            f"Tuesday Patch ({formatLocalDateTime(tueStart, fmt='%b %d', includeTZ=False)})",
            help=f"Sets Scheduled Maintenance for {tueStartLocalStr} - {tueEndLocalStr} (10:00-14:00 ET)",
            width="stretch",
            key="btnPresetTuesdayPatch",
        ):
            bannerTitle = "Scheduled Fallout 76 Patch Maintenance"
            saveMaintenanceBanner(
                active=True,
                level="maintenance",
                title=bannerTitle,
                message=(
                    "Fallout 76 servers are scheduled for patch maintenance (10:00 AM – 2:00 PM ET). "
                    "Check Bethesda's Status Portal for live server recovery."
                ),
                startsAtUTC=tueStart,
                endsAtUTC=tueEnd,
                updatedBy=actorDisplayName,
            )
            db.logAdminAction(
                actorDiscordID=actorDiscordID,
                actorName=actorDisplayName,
                actorRole=actorRoleLabel,
                actionType="BANNER_SET",
                targetSummary=f"[Preset: Tuesday Patch] {bannerTitle}",
                details=formatBannerWindowSummary(tueStart, tueEnd),
            )
            st.toast("Tuesday Patch maintenance banner enabled!")
            st.rerun()
    with colPreHotfix:
        if st.button(
            "2-Hour Hotfix (Now)",
            help="Starts immediately and auto-expires in 2 hours",
            width="stretch",
            key="btnPresetHotfix2h",
        ):
            bannerTitle = "Fallout 76 Hotfix Maintenance"
            endDT = nowUTC + timedelta(hours=2)
            saveMaintenanceBanner(
                active=True,
                level="maintenance",
                title=bannerTitle,
                message="Bethesda is performing a temporary Fallout 76 server hotfix. Expected downtime ~2 hours.",
                startsAtUTC=nowUTC,
                endsAtUTC=endDT,
                updatedBy=actorDisplayName,
            )
            db.logAdminAction(
                actorDiscordID=actorDiscordID,
                actorName=actorDisplayName,
                actorRole=actorRoleLabel,
                actionType="BANNER_SET",
                targetSummary=f"[Preset: 2h Hotfix] {bannerTitle}",
                details=formatBannerWindowSummary(nowUTC, endDT),
            )
            st.toast("2-hour Hotfix banner enabled!")
            st.rerun()
    with colPreOutage:
        if st.button(
            "Live Server Outage (4h)",
            help="High-visibility red outage banner starting now (auto-expires in 4h unless cleared sooner)",
            width="stretch",
            key="btnPresetLiveOutage",
        ):
            bannerTitle = "Fallout 76 Server Outage / Login Issues"
            endDT = nowUTC + timedelta(hours=4)
            saveMaintenanceBanner(
                active=True,
                level="outage",
                title=bannerTitle,
                message=(
                    "Players are currently experiencing Fallout 76 login or server connectivity issues. "
                    "Check Bethesda Status and @BethesdaSupport for live updates."
                ),
                startsAtUTC=nowUTC,
                endsAtUTC=endDT,
                updatedBy=actorDisplayName,
            )
            db.logAdminAction(
                actorDiscordID=actorDiscordID,
                actorName=actorDisplayName,
                actorRole=actorRoleLabel,
                actionType="BANNER_SET",
                targetSummary=f"[Preset: Live Outage] {bannerTitle}",
                details=formatBannerWindowSummary(nowUTC, endDT),
            )
            st.toast("Live Server Outage banner enabled!")
            st.rerun()

    st.markdown("#### Custom Notice")
    with st.container(border=True):
        colLvl, colDur, colDelay = st.columns([1.2, 1.0, 1.0])
        with colLvl:
            customLevel = st.selectbox(
                "Severity Style",
                options=list(validBannerLevels),
                format_func=lambda v: {
                    "maintenance": "Maintenance (Amber)",
                    "outage": "Outage / Issue (Red)",
                    "info": "System Notice (Blue)",
                }[v],
                key="modBannerLevel",
            )
        with colDur:
            durationHours = st.number_input(
                "Auto-clear after (hours, 0 = manual)",
                min_value=0.0,
                max_value=72.0,
                value=4.0,
                step=0.5,
                key="modBannerDuration",
            )
        with colDelay:
            delayHours = st.number_input(
                "Start in (hours, 0 = now)",
                min_value=0.0,
                max_value=72.0,
                value=0.0,
                step=0.5,
                key="modBannerDelay",
            )

        lvlDef = levelDefaults[customLevel]
        customTitle = st.text_input(
            "Banner Title",
            value="",
            placeholder=lvlDef["title"],
            key="modBannerTitle",
        )
        customMessage = st.text_area(
            "Banner Message",
            value="",
            placeholder=lvlDef["message"],
            height=90,
            key="modBannerMessage",
        )

        if st.button(
            "Publish Custom Banner",
            type="primary",
            width="stretch",
            key="btnPublishCustomBanner",
        ):
            startDT = nowUTC + timedelta(hours=float(delayHours))
            endDT = (startDT + timedelta(hours=float(durationHours))) if float(durationHours) > 0 else None
            savedBanner = saveMaintenanceBanner(
                active=True,
                level=customLevel,
                title=customTitle,
                message=customMessage,
                startsAtUTC=startDT,
                endsAtUTC=endDT,
                updatedBy=actorDisplayName,
            )
            db.logAdminAction(
                actorDiscordID=actorDiscordID,
                actorName=actorDisplayName,
                actorRole=actorRoleLabel,
                actionType="BANNER_SET",
                targetSummary=f"[{customLevel.upper()}] {savedBanner['title']}",
                details=f"{formatBannerWindowSummary(startDT, endDT)} • {savedBanner['message'][:180]}",
            )
            st.toast("Custom banner published!")
            st.rerun()

# ==============================================================================
# SECTION 1B: ADMIN-ONLY SITE ALERTS / KNOWN ISSUES BANNER
# ==============================================================================
elif selectedSection == "Site Alerts":
    if not isAdmin:
        st.error("Access denied: Site Alerts management is restricted to Site Admins.")
        st.stop()

    nowUTC = datetime.now(timezone.utc)
    userTZ = getUserTimezone()
    tzLabel = getCurrentTimezoneLabel(nowUTC, userTZ=userTZ)
    liveAlert = loadSiteAlertState(nowUTC=nowUTC)

    st.caption(
        "Admin-only site notice banner displayed right below the top navigation bar and above "
        "Nuke Codes / Minerva for known issues, fixes, or user action instructions. "
        "Auto-clear times are hidden from visitors (no countdown shown on the banner)."
    )

    with st.container(border=True):
        colAlertState, colAlertClear = st.columns([3.4, 1.3], vertical_alignment="center")
        with colAlertState:
            if liveAlert["isVisible"]:
                expSummary = (
                    f"Auto-clears silently {formatLocalDateTime(liveAlert['expiresAtUTC'], fmt='%b %d, %Y %H:%M', includeTZ=True)}"
                    if liveAlert.get("expiresAtUTC")
                    else "Active until manually cleared"
                )
                scopeSummary = formatAlertScopeSummary(liveAlert.get("targetPages"))
                updatedByNote = (
                    f" • Set by {liveAlert['updatedBy']}"
                    if liveAlert.get("updatedBy")
                    else ""
                )
                titleDisplay = liveAlert["title"] or "(No title)"
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{buildPillHTML('LIVE • ' + liveAlert['badge'], liveAlert['pillVariant'])} "
                    f"&nbsp;<strong>{escape(titleDisplay)}</strong><br/>"
                    f"<span style='opacity:0.86; font-size:0.88rem; white-space:pre-line;'>{escape(liveAlert['message'])}</span><br/>"
                    f"<span style='opacity:0.68; font-size:0.82rem;'>{escape(scopeSummary + ' • ' + expSummary + updatedByNote)}</span>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                stateTag = "EXPIRED" if liveAlert.get("state") == "expired" else "INACTIVE"
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{buildPillHTML(stateTag, 'completed')} &nbsp;<strong>No Site Alert currently shown to visitors.</strong>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
        with colAlertClear:
            if st.button(
                "✖ Clear Active Alert",
                width="stretch",
                disabled=not liveAlert["isVisible"],
                key="btnClearSiteAlert",
            ):
                prevDesc = liveAlert.get("title") or (liveAlert.get("message") or "")[:60] or "Active Alert"
                clearSiteAlert(updatedBy=actorDisplayName)
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="ALERT_CLEAR",
                    targetSummary=f"Cleared Site Alert: {prevDesc}",
                    details=f"Previous severity: {liveAlert.get('severity') or 'warning'}",
                )
                st.toast("Site Alert cleared.")
                st.rerun()

    st.markdown("#### Publish / Update Site Alert")
    with st.container(border=True):
        colSev, colScope, colExpMode = st.columns([1.15, 1.05, 1.35])
        with colSev:
            alertSeverity = st.selectbox(
                "Severity Style",
                options=list(validAlertSeverities),
                format_func=lambda v: alertSeverityMeta[v]["label"],
                key="adminSiteAlertSeverity",
            )
        with colScope:
            pageScopeMode = st.selectbox(
                "Display On",
                options=["all", "selected"],
                format_func=lambda v: "All pages" if v == "all" else "Selected pages only",
                key="adminSiteAlertScopeMode",
            )
        with colExpMode:
            autoClearMode = st.selectbox(
                "Auto-Clear Schedule (hidden from visitors)",
                options=["manual", "hours", "days", "datetime"],
                format_func=lambda v: {
                    "manual": "Manual clear (no auto-expiry)",
                    "hours": "Auto-clear after hours",
                    "days": "Auto-clear after days",
                    "datetime": f"Specific date & time ({tzLabel})",
                }[v],
                key="adminSiteAlertAutoClearMode",
            )

        selectedTargetPages: list[str] = []
        scopeErrorMsg = ""
        if pageScopeMode == "selected":
            allPageSlugs = [slug for slug, _ in siteAlertPageOptions]
            selectedTargetPages = st.multiselect(
                "Choose pages where this alert should appear",
                options=allPageSlugs,
                format_func=lambda slug: siteAlertPageLabelMap.get(slug, slug),
                placeholder="Select one or more pages (e.g. Challenges, Map, My Stash)...",
                key="adminSiteAlertSelectedPages",
            )
            if not selectedTargetPages:
                scopeErrorMsg = "Select at least one page, or switch Display On back to All pages."

        computedExpiresUTC: datetime | None = None
        expiryErrorMsg = ""
        if autoClearMode == "hours":
            clearHoursVal = st.number_input(
                "Auto-clear after (hours)",
                min_value=1,
                max_value=336,
                value=24,
                step=1,
                key="adminSiteAlertHours",
            )
            computedExpiresUTC = nowUTC + timedelta(hours=int(clearHoursVal))
            st.caption(
                f"Will hide automatically at **{formatLocalDateTime(computedExpiresUTC, fmt='%b %d, %Y %H:%M', includeTZ=True)}**."
            )
        elif autoClearMode == "days":
            clearDaysVal = st.number_input(
                "Auto-clear after (days)",
                min_value=1,
                max_value=60,
                value=3,
                step=1,
                key="adminSiteAlertDays",
            )
            computedExpiresUTC = nowUTC + timedelta(days=int(clearDaysVal))
            st.caption(
                f"Will hide automatically at **{formatLocalDateTime(computedExpiresUTC, fmt='%b %d, %Y %H:%M', includeTZ=True)}**."
            )
        elif autoClearMode == "datetime":
            defaultLocalDT = (nowUTC + timedelta(days=1)).astimezone(userTZ)
            colExpDate, colExpTime = st.columns(2)
            with colExpDate:
                pickedDate = st.date_input(
                    f"Auto-clear Date ({tzLabel})",
                    value=defaultLocalDT.date(),
                    key="adminSiteAlertDate",
                )
            with colExpTime:
                pickedTime = st.time_input(
                    f"Auto-clear Time (24h {tzLabel})",
                    value=defaultLocalDT.replace(minute=0, second=0, microsecond=0).time(),
                    step=900,
                    key="adminSiteAlertTime",
                )
            localTargetDT = datetime.combine(pickedDate, pickedTime, tzinfo=userTZ)
            computedExpiresUTC = localTargetDT.astimezone(timezone.utc)
            if computedExpiresUTC <= nowUTC:
                expiryErrorMsg = "Selected date and time is in the past. Please choose a future time."
                st.warning(expiryErrorMsg)
            else:
                st.caption(
                    f"Will hide automatically at **{formatLocalDateTime(computedExpiresUTC, fmt='%b %d, %Y %H:%M', includeTZ=True)}** "
                    f"(`{computedExpiresUTC.strftime('%Y-%m-%d %H:%M UTC')}`)."
                )

        alertTitleInput = st.text_input(
            "Alert Title (optional)",
            value="",
            placeholder="e.g. Lifetime Challenges Fix - Action Needed",
            key="adminSiteAlertTitle",
        )
        alertMessageInput = st.text_area(
            "Alert Message",
            value="",
            placeholder=(
                "e.g. Fixed a multi-language bug affecting Lifetime Challenge titles. "
                "If any of your challenges appeared in another language, please re-upload your Terminal76_Challenges.json once."
            ),
            height=105,
            key="adminSiteAlertMessage",
        )

        # Live visual preview matching exact public header rendering (no countdown)
        previewTitle = alertTitleInput.strip()
        previewMsg = alertMessageInput.strip()
        if previewTitle or previewMsg:
            sevMetaPreview = alertSeverityMeta[alertSeverity]
            previewHTML = buildSiteAlertBannerHTML(
                {
                    "isVisible": True,
                    "severity": alertSeverity,
                    "badge": sevMetaPreview["badge"],
                    "pillVariant": sevMetaPreview["pillVariant"],
                    "cssClass": sevMetaPreview["cssClass"],
                    "title": previewTitle,
                    "message": previewMsg,
                }
            )
            if previewHTML:
                st.caption("Live Visitor Preview (exact styling, no expiry shown):")
                st.markdown(previewHTML, unsafe_allow_html=True)

        if scopeErrorMsg:
            st.warning(scopeErrorMsg)

        if st.button(
            "Publish Site Alert",
            type="primary",
            width="stretch",
            disabled=bool(expiryErrorMsg or scopeErrorMsg),
            key="btnPublishSiteAlert",
        ):
            if not previewTitle and not previewMsg:
                st.error("Please enter a title or message before publishing.")
            else:
                effectiveTargetPages = selectedTargetPages if pageScopeMode == "selected" else []
                savedAlert = saveSiteAlert(
                    active=True,
                    severity=alertSeverity,
                    title=previewTitle,
                    message=previewMsg,
                    expiresAtUTC=computedExpiresUTC,
                    targetPages=effectiveTargetPages,
                    updatedBy=actorDisplayName,
                )
                expAuditStr = (
                    f"Auto-clear: {computedExpiresUTC.strftime('%Y-%m-%d %H:%M UTC')}"
                    if computedExpiresUTC
                    else "Auto-clear: Manual"
                )
                scopeAuditStr = formatAlertScopeSummary(savedAlert.get("target_pages"))
                summaryLabel = savedAlert["title"] or savedAlert["message"][:70]
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="ALERT_SET",
                    targetSummary=f"[{alertSeverity.upper()}] {summaryLabel}",
                    details=f"{scopeAuditStr} • {expAuditStr} • {savedAlert['message'][:180]}",
                )
                st.toast("Site Alert published!")
                st.rerun()

# ==============================================================================
# SECTION 2: ATOMIC SHOP DAILY & BONUS FREEBIES (Admins & Moderators)
# ==============================================================================
elif selectedSection == "Daily Freebies":
    nowUTC = datetime.now(timezone.utc)
    freebiesState = loadAtomicFreebiesState(nowUTC=nowUTC)
    shopDay = freebiesState["shopDay"]
    liveDaily = freebiesState["daily"]
    liveBonus = freebiesState["bonus"]
    dailyResetLocal = formatLocalTimeOnly(
        shopDay.get("endUTC"),
        includeTZ=True,
        fallback=formatLocalDailyResetTime(nowUTC),
    )

    st.caption(
        f"Report **Today's Daily Freebie** (auto-expires at **{dailyResetLocal}**) and an optional **Bonus / Weekly Freebie** "
        "(e.g. surprise weekly cosmetic or `freebundle.bethesda.net` promo) shown on **`/atomic-shop`**. "
        "All updates are recorded in the **Audit Log**."
    )

    # --- 2A. Today's Daily Freebie ---
    st.markdown("#### Today's Daily Freebie")
    with st.container(border=True):
        colDailyState, colDailyClear = st.columns([3.4, 1.3], vertical_alignment="center")
        with colDailyState:
            if liveDaily["isActive"]:
                dailyPills = [buildPillHTML("LIVE TODAY", "completed"), buildPillHTML("FREE", "wts")]
                if liveDaily["isFallout1st"]:
                    dailyPills.append(buildPillHTML("FALLOUT 1ST", "currency"))
                noteLineHTML = (
                    f"<span style='opacity:0.84; font-size:0.88rem;'>{escape(liveDaily['note'])}</span><br/>"
                    if liveDaily["note"]
                    else ""
                )
                expText = (
                    f"Auto-expires in {liveDaily['countdownText']} ({dailyResetLocal})"
                    + (f" • Set by {liveDaily['updatedBy']}" if liveDaily.get("updatedBy") else "")
                )
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{' '.join(dailyPills)} &nbsp;<strong>{escape(liveDaily['displayName'])}</strong><br/>"
                    f"{noteLineHTML}"
                    f"<span style='opacity:0.68; font-size:0.82rem;'>{escape(expText)}</span>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{buildPillHTML('NOT REPORTED', 'partial')} &nbsp;"
                    f"<strong>No daily freebie reported for {escape(shopDay['cycleDate'])}.</strong><br/>"
                    f"<span style='opacity:0.72; font-size:0.84rem;'>Current shop window resets in "
                    f"{escape(shopDay['countdownText'])} ({escape(dailyResetLocal)}).</span>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
        with colDailyClear:
            if st.button(
                "✖ Clear Daily",
                width="stretch",
                disabled=not liveDaily["isActive"],
                key="btnClearDailyFreebie",
            ):
                prevName = liveDaily.get("displayName") or "Daily Freebie"
                clearDailyFreebie(updatedBy=actorDisplayName, nowUTC=nowUTC)
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="FREEBIE_CLEAR",
                    targetSummary=f"[Daily] Cleared freebie: {prevName}",
                    details=f"Shop day: {shopDay['cycleDate']}",
                )
                st.toast("Today's daily freebie cleared.")
                st.rerun()

    st.caption(
        f"Quick 1-Click Daily Utility Presets (publishes immediately for today's {dailyResetLocal} window):"
    )
    quickUtilityPicks = (
        "Lunchbox",
        "Basic Repair Kit",
        "Scrap Kit",
        "Carry Weight Booster",
        "Perfect Bubblegum",
        "Scout's Banner",
        "250 Caps",
        "Vault-Tec Supply Package",
    )
    for rowStart in range(0, len(quickUtilityPicks), 4):
        qCols = st.columns(4)
        for colIdx, presetName in enumerate(quickUtilityPicks[rowStart : rowStart + 4]):
            with qCols[colIdx]:
                if st.button(
                    presetName,
                    width="stretch",
                    key=f"btnQuickDailyFreebie_{rowStart}_{colIdx}",
                ):
                    savedDaily = saveDailyFreebie(
                        itemName=presetName,
                        qty=1,
                        isFallout1st=False,
                        note="",
                        updatedBy=actorDisplayName,
                        nowUTC=nowUTC,
                    )
                    db.logAdminAction(
                        actorDiscordID=actorDiscordID,
                        actorName=actorDisplayName,
                        actorRole=actorRoleLabel,
                        actionType="FREEBIE_SET",
                        targetSummary=f"[Daily Preset] {savedDaily['item_name']}",
                        details=f"Shop day: {savedDaily['cycle_date']} (auto-expires 12:00 PM ET)",
                    )
                    st.toast(f"Published today's daily freebie: {savedDaily['item_name']}!")
                    st.rerun()

    with st.container(border=True):
        st.markdown("**Custom or Multi-Quantity Daily Freebie**")
        customOptionLabel = "Custom Item..."
        dailyChoiceOptions = list(dailyUtilityPresets) + [customOptionLabel]
        colDPick, colDQty, colDFo1st = st.columns([2.2, 0.8, 1.0], vertical_alignment="bottom")
        with colDPick:
            selectedDailyPreset = st.selectbox(
                "Item Preset",
                options=dailyChoiceOptions,
                index=0,
                key="modDailyFreebiePreset",
            )
        with colDQty:
            dailyQtyVal = st.number_input(
                "Qty",
                min_value=1,
                max_value=99,
                value=1,
                step=1,
                key="modDailyFreebieQty",
            )
        with colDFo1st:
            dailyFo1stFlag = st.checkbox(
                "Fallout 1st Only",
                value=False,
                key="modDailyFreebieFo1st",
            )

        customDailyName = ""
        if selectedDailyPreset == customOptionLabel:
            customDailyName = st.text_input(
                "Custom Daily Freebie Name",
                value="",
                placeholder="e.g. Vault-Tec Photomode Frame, Free Player Icon...",
                key="modDailyFreebieCustomName",
            ).strip()

        dailyNoteText = st.text_input(
            "Short Note (optional)",
            value="",
            placeholder="e.g. Claim under the Utility tab in the Atomic Shop.",
            key="modDailyFreebieNote",
        ).strip()

        if st.button(
            "Publish Today's Daily Freebie",
            type="primary",
            width="stretch",
            key="btnPublishDailyFreebie",
        ):
            resolvedDailyName = (
                customDailyName if selectedDailyPreset == customOptionLabel else selectedDailyPreset
            )
            if not resolvedDailyName:
                st.warning("Please enter a custom item name before publishing.")
            else:
                savedDaily = saveDailyFreebie(
                    itemName=resolvedDailyName,
                    qty=int(dailyQtyVal),
                    isFallout1st=bool(dailyFo1stFlag),
                    note=dailyNoteText,
                    updatedBy=actorDisplayName,
                    nowUTC=nowUTC,
                )
                dispLabel = formatFreebieDisplayName(savedDaily["item_name"], savedDaily["qty"])
                foTag = " (Fallout 1st)" if savedDaily["is_fallout_1st"] else ""
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="FREEBIE_SET",
                    targetSummary=f"[Daily] {dispLabel}{foTag}",
                    details=(
                        f"Shop day: {savedDaily['cycle_date']}"
                        + (f" • {dailyNoteText[:140]}" if dailyNoteText else "")
                    ),
                )
                st.toast(f"Published today's daily freebie: {dispLabel}!")
                st.rerun()

    st.divider()

    # --- 2B. Bonus / Weekly Freebie (Optional) ---
    st.markdown("#### Bonus / Weekly Freebie (Optional)")
    with st.container(border=True):
        colBonusState, colBonusClear = st.columns([3.4, 1.3], vertical_alignment="center")
        with colBonusState:
            if liveBonus["isActive"]:
                bonusPills = [buildPillHTML("BONUS FREEBIE", "bundle"), buildPillHTML("FREE", "wts")]
                if liveBonus["isFallout1st"]:
                    bonusPills.append(buildPillHTML("FALLOUT 1ST", "currency"))
                bNoteHTML = (
                    f"<span style='opacity:0.84; font-size:0.88rem;'>{escape(liveBonus['note'])}</span><br/>"
                    if liveBonus["note"]
                    else ""
                )
                bURLHTML = (
                    f"<span style='opacity:0.78; font-size:0.82rem;'>Claim link: "
                    f"<code>{escape(liveBonus['claimURL'])}</code></span><br/>"
                    if liveBonus["claimURL"]
                    else ""
                )
                bExpText = (
                    f"Expires in {liveBonus['countdownText']}"
                    + (
                        f" ({formatLocalDateTime(liveBonus['endsAtUTC'], fmt='%b %d, %H:%M', includeTZ=True)})"
                        if liveBonus["endsAtUTC"]
                        else ""
                    )
                    + (f" • Set by {liveBonus['updatedBy']}" if liveBonus.get("updatedBy") else "")
                )
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{' '.join(bonusPills)} &nbsp;<strong>{escape(liveBonus['displayName'])}</strong><br/>"
                    f"{bNoteHTML}{bURLHTML}"
                    f"<span style='opacity:0.68; font-size:0.82rem;'>{escape(bExpText)}</span>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f"<div style='margin-bottom:1rem;'>"
                    f"{buildPillHTML('INACTIVE', 'completed')} &nbsp;"
                    f"<strong>No bonus or weekly freebie currently active.</strong>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
        with colBonusClear:
            if st.button(
                "✖ Clear Bonus",
                width="stretch",
                disabled=not liveBonus["isActive"],
                key="btnClearBonusFreebie",
            ):
                prevBonus = liveBonus.get("displayName") or "Bonus Freebie"
                clearBonusFreebie(updatedBy=actorDisplayName, nowUTC=nowUTC)
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="FREEBIE_CLEAR",
                    targetSummary=f"[Bonus] Cleared freebie: {prevBonus}",
                    details="Cleared manually",
                )
                st.toast("Bonus freebie cleared.")
                st.rerun()

    # Pull active week's synced Atomic Shop item names (local <1ms read) so staff can pick or type custom
    cachedShop = loadAtomicShopData(allowNetworkRefresh=False)
    weeklyShopItemNames: list[str] = []
    seenWeeklyNames: set[str] = set()
    for rawWk in cachedShop.get("weeks") or []:
        clsWk = classifyShopWeekWindow(rawWk, nowUTC=nowUTC)
        if clsWk["state"] in ("active", "upcoming"):
            for itemListKey in ("featured_items", "daily_offers"):
                for itemRow in rawWk.get(itemListKey) or []:
                    iName = str(itemRow.get("name") or "").strip()
                    if iName and iName.lower() not in seenWeeklyNames:
                        seenWeeklyNames.add(iName.lower())
                        weeklyShopItemNames.append(iName)
            if clsWk["state"] == "active":
                break

    with st.container(border=True):
        bonusCustomLabel = "Custom Item..."
        bonusSourceOptions = [bonusCustomLabel] + weeklyShopItemNames
        nextTueUTC = getNextWeeklyShopResetUTC(nowUTC=nowUTC)
        expiryChoices = [
            "next_tuesday",
            "24h",
            "3d",
            "7d",
            "14d",
        ]
        expiryLabels = {
            "next_tuesday": f"Next Weekly Reset ({formatLocalDateTime(nextTueUTC, fmt='%a %b %d, %H:%M', includeTZ=True)})",
            "24h": "24 Hours from now",
            "3d": "3 Days from now",
            "7d": "7 Days from now",
            "14d": "14 Days from now",
        }

        colBPick, colBQty, colBExp = st.columns([2.0, 0.7, 1.5], vertical_alignment="bottom")
        with colBPick:
            selectedBonusPick = st.selectbox(
                "Pick From This Week's Shop or Enter Custom",
                options=bonusSourceOptions,
                index=0,
                key="modBonusFreebiePick",
            )
        with colBQty:
            bonusQtyVal = st.number_input(
                "Qty",
                min_value=1,
                max_value=99,
                value=1,
                step=1,
                key="modBonusFreebieQty",
            )
        with colBExp:
            bonusExpiryKey = st.selectbox(
                "Auto-Expires",
                options=expiryChoices,
                format_func=lambda k: expiryLabels[k],
                key="modBonusFreebieExpiry",
            )

        bonusCustomName = ""
        if selectedBonusPick == bonusCustomLabel:
            bonusCustomName = st.text_input(
                "Bonus / Weekly Freebie Name",
                value="",
                placeholder="e.g. Free Holiday Player Icon, Bethesda Web Free Bundle...",
                key="modBonusFreebieCustomName",
            ).strip()

        colBUrl, colBFo1st = st.columns([2.8, 1.0], vertical_alignment="bottom")
        with colBUrl:
            bonusClaimURL = st.text_input(
                "External Claim URL (optional)",
                value="",
                placeholder="https://freebundle.bethesda.net (leave blank for in-game Atomic Shop)",
                key="modBonusFreebieURL",
            ).strip()
        with colBFo1st:
            bonusFo1stFlag = st.checkbox(
                "Fallout 1st Only",
                value=False,
                key="modBonusFreebieFo1st",
            )

        bonusNoteText = st.text_input(
            "Short Note (optional)",
            value="",
            placeholder="e.g. Surprise free item in the Atomic Shop Featured tab this week!",
            key="modBonusFreebieNote",
        ).strip()

        if st.button(
            "Publish Bonus / Weekly Freebie",
            type="primary",
            width="stretch",
            key="btnPublishBonusFreebie",
        ):
            resolvedBonusName = (
                bonusCustomName if selectedBonusPick == bonusCustomLabel else selectedBonusPick
            )
            if not resolvedBonusName:
                st.warning("Please enter a bonus freebie name before publishing.")
            elif bonusClaimURL and not (
                bonusClaimURL.lower().startswith("https://")
                or bonusClaimURL.lower().startswith("http://")
            ):
                st.warning("External Claim URL must start with https:// or http:// (or leave it blank).")
            else:
                expiryMap = {
                    "next_tuesday": nextTueUTC,
                    "24h": nowUTC + timedelta(hours=24),
                    "3d": nowUTC + timedelta(days=3),
                    "7d": nowUTC + timedelta(days=7),
                    "14d": nowUTC + timedelta(days=14),
                }
                chosenEndUTC = expiryMap[bonusExpiryKey]
                savedBonus = saveBonusFreebie(
                    itemName=resolvedBonusName,
                    qty=int(bonusQtyVal),
                    isFallout1st=bool(bonusFo1stFlag),
                    note=bonusNoteText,
                    claimURL=bonusClaimURL,
                    endsAtUTC=chosenEndUTC,
                    updatedBy=actorDisplayName,
                    nowUTC=nowUTC,
                )
                bDisp = formatFreebieDisplayName(savedBonus["item_name"], savedBonus["qty"])
                bFoTag = " (Fallout 1st)" if savedBonus["is_fallout_1st"] else ""
                db.logAdminAction(
                    actorDiscordID=actorDiscordID,
                    actorName=actorDisplayName,
                    actorRole=actorRoleLabel,
                    actionType="FREEBIE_SET",
                    targetSummary=f"[Bonus] {bDisp}{bFoTag}",
                    details=(
                        f"Expires: {chosenEndUTC.strftime('%b %d %H:%M UTC')}"
                        + (f" • {bonusNoteText[:120]}" if bonusNoteText else "")
                    ),
                )
                st.toast(f"Published bonus freebie: {bDisp}!")
                st.rerun()

# ==============================================================================
# SECTION 3: AUDIT LOG (Admins & Moderators)
# ==============================================================================
elif selectedSection == "Audit Log":
    colFilterType, colLimit = st.columns([2.2, 1.0])
    with colFilterType:
        auditFilterChoice = st.selectbox(
            "Filter by Action",
            options=["ALL", "BANNER", "FREEBIES", "ROLES"],
            format_func=lambda v: {
                "ALL": "All Admin & Moderator Actions",
                "BANNER": "Site Banner Changes",
                "FREEBIES": "Atomic Shop Freebies",
                "ROLES": "Moderator Role Changes",
            }[v],
            key="auditLogTypeFilter",
        )
    with colLimit:
        auditLimit = st.selectbox(
            "Entries",
            options=[50, 100, 250],
            index=0,
            key="auditLogLimitSelect",
        )

    actionTypeTuple = {
        "BANNER": ("BANNER_SET", "BANNER_CLEAR"),
        "FREEBIES": ("FREEBIE_SET", "FREEBIE_CLEAR"),
        "ROLES": ("MOD_GRANTED", "MOD_REVOKED"),
    }.get(auditFilterChoice)

    auditEntries = db.listAdminAuditLogs(limit=int(auditLimit), actionTypes=actionTypeTuple)
    if not auditEntries:
        st.info("No Admin or Moderator actions have been logged yet.")
    else:
        st.caption(f"Showing the latest **{len(auditEntries)}** operational action(s).")
        for entry in auditEntries:
            actionPill = buildActionBadgeHTML(entry.get("action_type"))
            isActorAdmin = str(entry.get("actor_role") or "").upper() == "ADMIN"
            actorBadge = buildRoleBadgeHTML(isActorAdmin, not isActorAdmin)
            actorNameStr = str(entry.get("actor_name") or entry.get("actor_discord_id") or "Unknown")
            targetText = str(entry.get("target_summary") or "")
            detailsText = str(entry.get("details") or "").strip()

            with st.container(border=True):
                st.markdown(
                    f"<div class='m76-listing-header'>{actionPill} &nbsp;{actorBadge} &nbsp;"
                    f"<strong>{escape(actorNameStr)}</strong></div>",
                    unsafe_allow_html=True,
                )
                st.markdown(f"**{escape(targetText)}**")
                if detailsText:
                    st.caption(detailsText)
                st.caption(
                    f"{formatTimestampLocal(entry.get('created_at'))} • Actor ID: `{entry.get('actor_discord_id')}`"
                )

# ==============================================================================
# SECTION 3: MANAGE MODERATORS (Admin-Only)
# ==============================================================================
elif selectedSection == "Manage Moderators":
    if not isAdmin:
        st.error("Only site Admins can manage Moderator access.")
        st.stop()

    st.caption(
        "Grant or revoke **Moderator** privileges for authenticated Discord users. "
        "Moderators can publish or clear the global **Site Banner** and view the **Audit Log**, "
        "while only **Admins** (configured via `ADMIN_DISCORD_IDS` in `.env`) can promote or demote Moderators."
    )

    userSearch = st.text_input(
        "Search users",
        placeholder="Search by Discord display name, @username, IGN, or Discord ID...",
        type="search",
        live="300ms",
        key="modUserSearch",
    ).strip().lower()

    allUsers = db.listAllUsersForAdmin(limit=250)
    if userSearch:
        allUsers = [
            u
            for u in allUsers
            if userSearch in str(u.get("global_name") or "").lower()
            or userSearch in str(u.get("username") or "").lower()
            or userSearch in str(u.get("ign") or "").lower()
            or userSearch in str(u.get("discord_id") or "").lower()
        ]

    if not allUsers:
        st.info("No authenticated users match your search.")
    else:
        st.caption(f"Showing **{len(allUsers)}** authenticated user(s).")
        for uRow in allUsers:
            uID = str(uRow["discord_id"])
            uName = str(uRow.get("global_name") or uRow.get("username") or uID)
            uHandle = str(uRow.get("username") or "")
            isRowAdmin = uID in adminIDs
            isRowModerator = bool(uRow.get("is_approver"))

            uRolePill = buildRoleBadgeHTML(isRowAdmin, isRowModerator)

            ignText = f" • IGN: <strong>{escape(uRow['ign'])}</strong>" if uRow.get("ign") else ""
            redditText = (
                f" • u/{escape(uRow['reddit_username'])}"
                if uRow.get("reddit_username")
                else ""
            )

            with st.container(border=True):
                colUserMeta, colUserAction = st.columns([4.2, 1.5], vertical_alignment="center")
                with colUserMeta:
                    st.markdown(
                        f"<div class='m76-listing-header'>{uRolePill} &nbsp;"
                        f"<strong>{escape(uName)}</strong> "
                        f"<span style='opacity:0.75;'>(@{escape(uHandle)})</span>"
                        f"{ignText}{redditText}</div>",
                        unsafe_allow_html=True,
                    )
                    st.caption(
                        f"Discord ID: `{uID}` • Last login: {formatTimestampLocal(uRow.get('last_login'))}"
                    )
                with colUserAction:
                    if isRowAdmin:
                        st.caption("Managed via `.env`")
                    elif isRowModerator:
                        if st.button(
                            "Revoke Moderator",
                            width="stretch",
                            key=f"btnRevokeMod_{uID}",
                        ):
                            db.setUserApproverRole(uID, False)
                            db.logAdminAction(
                                actorDiscordID=actorDiscordID,
                                actorName=actorDisplayName,
                                actorRole=actorRoleLabel,
                                actionType="MOD_REVOKED",
                                targetSummary=f"Revoked Moderator role from {uName} (@{uHandle})",
                                details=f"Target Discord ID: {uID}",
                            )
                            st.toast(f"Revoked Moderator access from {uName}.")
                            st.rerun()
                    else:
                        if st.button(
                            "Grant Moderator",
                            type="primary",
                            width="stretch",
                            key=f"btnGrantMod_{uID}",
                        ):
                            db.setUserApproverRole(uID, True)
                            db.logAdminAction(
                                actorDiscordID=actorDiscordID,
                                actorName=actorDisplayName,
                                actorRole=actorRoleLabel,
                                actionType="MOD_GRANTED",
                                targetSummary=f"Granted Moderator role to {uName} (@{uHandle})",
                                details=f"Target Discord ID: {uID}",
                            )
                            st.toast(f"Granted Moderator access to {uName}!")
                            st.rerun()
