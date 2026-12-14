from datetime import datetime, timedelta, timezone
from html import escape

import streamlit as st

from dashboard.auth import (
    getAdminDiscordIDs,
    handle_discord_callback,
    isAdminUser,
    isApproverUser,
)
from dashboard.icons import getIconSVG, renderPageHeading
from dashboard.theme import buildPillHTML
from database.listings_db import ListingsDB
from utils.maintenance import (
    clearMaintenanceBanner,
    getNextTuesdayPatchWindow,
    levelDefaults,
    loadMaintenanceState,
    saveMaintenanceBanner,
    validBannerLevels,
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


def formatTimestampUTC(isoText: str | None) -> str:
    if not isoText:
        return "N/A"
    return str(isoText)[:16].replace("T", " ") + " UTC"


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

sectionOptions = ["Site Banner", "Audit Log"]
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
                    f"Auto-clears {liveMaint['endsAtUTC'].strftime('%b %d, %H:%M UTC')}"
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
    colPreTue, colPreHotfix, colPreOutage = st.columns(3)
    with colPreTue:
        if st.button(
            f"Tuesday Patch ({tueStart.strftime('%b %d')})",
            help=f"Sets Scheduled Maintenance for {tueStart.strftime('%b %d %H:%M UTC')} – {tueEnd.strftime('%H:%M UTC')} (10am–2pm ET)",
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
# SECTION 2: AUDIT LOG (Admins & Moderators)
# ==============================================================================
elif selectedSection == "Audit Log":
    colFilterType, colLimit = st.columns([2.2, 1.0])
    with colFilterType:
        auditFilterChoice = st.selectbox(
            "Filter by Action",
            options=["ALL", "BANNER", "ROLES"],
            format_func=lambda v: {
                "ALL": "All Admin & Moderator Actions",
                "BANNER": "Site Banner Changes",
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
                    f"{formatTimestampUTC(entry.get('created_at'))} • Actor ID: `{entry.get('actor_discord_id')}`"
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
                        f"Discord ID: `{uID}` • Last login: {formatTimestampUTC(uRow.get('last_login'))}"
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
