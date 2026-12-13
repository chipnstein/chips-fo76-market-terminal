from html import escape
import os
from datetime import datetime, timezone

import streamlit as st

from collectors.sync_nuke_codes import (
    formatNukeCode,
    getNextNukeResetUTC,
    loadNukeCodes,
)
from collectors.sync_seasons_calendar import (
    classifyEventWindow,
    loadSeasonsCalendar,
)
from dashboard.auth import (
    acknowledgeEssentialCookies,
    dismissQuickGuide,
    getActiveThemeKey,
    hasAcknowledgedCookies,
    setActiveThemeKey,
)
from dashboard.icons import getIconSVG
from dashboard.quick_guide import openQuickGuideTour
from dashboard.theme import buildPillHTML, isMobileRequest, listSelectableThemes
from utils.maintenance import bethesdaStatusURL, loadMaintenanceState
from utils.minerva_schedule import formatDurationCountdown, getMinervaStatus

appVersion = "v1.12.0"
defaultGitHubRepoURL = "https://github.com/chipnstein/chips-fo76-market-terminal"
defaultBugReportURL = f"{defaultGitHubRepoURL}/issues"


@st.cache_data(ttl=1800)
def getCachedNukeCodes() -> dict:
    """Caches local/synced weekly nuke codes for 30 minutes per server process."""
    return loadNukeCodes(allowNetworkRefresh=True, maxAgeSeconds=7200)


@st.cache_data(ttl=1800)
def getCachedSeasonsCalendar() -> dict:
    """Reads daily-synced local seasons_calendar.json in <1ms without blocking page loads."""
    return loadSeasonsCalendar(allowNetworkRefresh=False, maxAgeSeconds=86400)


def buildHeaderEventsStripHTML(
    nowUTC: datetime,
    eventsList: list[dict],
    maxVisiblePills: int = 2,
) -> str | None:
    """
    Builds the Option A slim Row-2 event sub-strip HTML for the Global Header:
    - Shows currently active Fallout 76 events with 'Ends in ...' countdowns.
    - On quiet days (no active event), shows the next upcoming event(s) with 'Starts in ...'.
    - Returns None when no active or upcoming events exist in the local cache.
    """
    if not eventsList:
        return None

    classified = [classifyEventWindow(evItem, nowUTC=nowUTC) for evItem in eventsList]
    activeEvents = sorted(
        [ev for ev in classified if ev["state"] == "active"],
        key=lambda ev: (ev["endUTC"], ev["title"]),
    )
    upcomingEvents = sorted(
        [ev for ev in classified if ev["state"] == "upcoming"],
        key=lambda ev: (ev["startUTC"], ev["title"]),
    )

    eventIconHTML = getIconSVG("events", size=16)

    if activeEvents:
        stripLabel = "Live Events" if len(activeEvents) > 1 else "Live Event"
        visibleEvents = activeEvents[:maxVisiblePills]
        extraCount = max(0, len(activeEvents) - maxVisiblePills)
        pillsHTML = "".join(
            f"<span class='m76-event-pill m76-event-pill-live'>"
            f"<span class='m76-event-dot-live'></span>"
            f"{eventIconHTML}"
            f"<span><strong>{escape(ev['title'])}</strong></span>"
            f"<span class='m76-nowrap'>• Ends in <strong>{escape(ev['countdownText'])}</strong></span>"
            f"</span>"
            for ev in visibleEvents
        )
    elif upcomingEvents:
        soonestStart = upcomingEvents[0]["startUTC"]
        nextBatch = [ev for ev in upcomingEvents if ev["startUTC"] == soonestStart]
        stripLabel = "Events"
        visibleEvents = nextBatch[:maxVisiblePills]
        extraCount = max(0, len(nextBatch) - maxVisiblePills)
        pillsHTML = "".join(
            f"<span class='m76-event-pill m76-event-pill-next'>"
            f"<span class='m76-event-dot-next'></span>"
            f"{eventIconHTML}"
            f"<span>Next: <strong>{escape(ev['title'])}</strong></span>"
            f"<span class='m76-nowrap'>• Starts in <strong>{escape(ev['countdownText'])}</strong></span>"
            f"</span>"
            for ev in visibleEvents
        )
    else:
        return None

    extraBadgeHTML = f"<span class='m76-event-more'>+{extraCount} more</span>" if extraCount > 0 else ""
    return (
        "<div class='m76-event-strip'>"
        f"<span class='m76-event-strip-label'>{stripLabel}</span>"
        f"{pillsHTML}"
        f"{extraBadgeHTML}"
        "</div>"
    )


@st.dialog("🍪 Essential Cookie Notice", width="small", dismissible=False)
def essentialCookieDialog(triggeredByGuideDismiss: bool = False) -> None:
    st.markdown(
        "**Terminal76.trade** uses **strictly necessary functional cookies only**:"
    )
    st.markdown(
        "- **`terminal76_session`** — keeps you signed in across page refreshes and server restarts.\n"
        "- **`terminal76_theme`** — remembers your selected visual theme preference.\n"
        "- **`terminal76_guide_dismissed`** — remembers if you dismissed the floating Quick Guide pill.\n"
        "- **`terminal76_cookie_ack`** — remembers that you acknowledged this notice."
    )
    st.caption(
        "No ads, no analytics, and no third-party tracking cookies are used on this site."
    )
    if triggeredByGuideDismiss:
        colAcc, colKeep = st.columns([1.45, 1.0])
        with colAcc:
            if st.button(
                "Accept & Dismiss Guide",
                type="primary",
                width="stretch",
                key="btnAcceptCookiesAndDismissGuide",
            ):
                st.session_state["pendingGuideDismissCookiePrompt"] = False
                acknowledgeEssentialCookies()
                dismissQuickGuide()
                st.toast("Quick Guide dismissed — re-open it anytime from the footer!")
                st.rerun()
        with colKeep:
            if st.button(
                "Keep Guide",
                width="stretch",
                key="btnKeepGuideCancelCookie",
            ):
                st.session_state["pendingGuideDismissCookiePrompt"] = False
                st.rerun()
    else:
        if st.button(
            "Accept Essential Cookies",
            type="primary",
            width="stretch",
            key="btnAcceptEssentialCookies",
        ):
            acknowledgeEssentialCookies()
            st.rerun()


@st.dialog("☕ Support Terminal76.trade", width="small")
def donationPlaceholderDialog() -> None:
    st.markdown(
        "That's **very kind of you** to want to donate! 💛\n\n"
        "The donations page isn't up just yet—we're waiting until full public launch. "
        "Thanks for supporting **Terminal76.trade** and helping keep the Vault lights on!"
    )
    if st.button("Got it!", type="primary", width="stretch", key="btnCloseDonatePlaceholder"):
        st.rerun()


@st.dialog("Choose Terminal Theme", width="medium")
def themePickerDialog() -> None:
    """Interactive 2x2 theme selector modal (3 permanent base themes + auto-rotating seasonal slot)."""
    currentThemeKey = getActiveThemeKey()
    selectableThemes = listSelectableThemes()

    st.caption(
        "Pick your preferred Fallout 76 terminal look. Saved in a functional cookie across visits."
    )

    for rowStart in range(0, len(selectableThemes), 2):
        rowCols = st.columns(2)
        for colIdx, themeItem in enumerate(selectableThemes[rowStart : rowStart + 2]):
            tKey = themeItem["key"]
            isCurrent = tKey == currentThemeKey
            swatchesHTML = "".join(
                f"<span class='m76-swatch-dot' style='background:{escape(hexColor)};'></span>"
                for hexColor in themeItem["swatches"]
            )
            badgesHTML = ""
            if themeItem["isSeasonal"]:
                badgesHTML += buildPillHTML("★ SEASONAL", "bundle") + " "
            if isCurrent:
                badgesHTML += buildPillHTML("✓ ACTIVE", "completed")

            with rowCols[colIdx]:
                with st.container(border=True, height="stretch"):
                    st.markdown(
                        f"<div style='display:flex; align-items:center; justify-content:space-between; "
                        f"gap:0.4rem; min-height:1.75rem; margin-bottom:0.45rem; flex-wrap:wrap;'>"
                        f"<div class='m76-theme-swatches' style='margin-bottom:0;'>{swatchesHTML}</div>"
                        f"<div style='display:inline-flex; gap:0.3rem; flex-wrap:wrap;'>{badgesHTML}</div>"
                        f"</div>"
                        f"<div style='font-weight:700; font-size:1.02rem; margin-bottom:0.25rem;'>"
                        f"{escape(themeItem['label'])}</div>"
                        f"<div style='opacity:0.78; font-size:0.84rem; min-height:3.2rem; margin-bottom:0.55rem;'>"
                        f"{escape(themeItem['tagline'])}</div>",
                        unsafe_allow_html=True,
                    )
                    if isCurrent:
                        st.button(
                            "Active Theme",
                            disabled=True,
                            width="stretch",
                            key=f"btnThemeActive_{tKey}",
                        )
                    else:
                        if st.button(
                            "Apply Theme",
                            type="primary",
                            width="stretch",
                            key=f"btnThemeApply_{tKey}",
                        ):
                            setActiveThemeKey(tKey)
                            st.toast(f"Theme switched to {themeItem['label']}!")
                            st.rerun()

    st.caption(
        "★ The Seasonal slot automatically updates to the newest Fallout 76 Season when a season changes."
    )


def renderTopNavThemeButton() -> None:
    """
    Renders the Theme Switcher button cleanly per form factor:
    - Desktop: fixed pill in the top-right of the frosted navbar (left of ⋮).
    - Mobile: placed inside the pull-out navigation drawer (st.sidebar) so the narrow
      mobile header stays 100% clear with zero overlap on the logo or >> menu arrows.
    """
    if isMobileRequest():
        with st.sidebar:
            st.divider()
            if st.button(
                "Theme",
                width="stretch",
                help="Switch terminal theme (Vault-Tec, Pip-Boy CRT, Wasteland, or Seasonal)",
                key="btnSidebarTheme",
            ):
                themePickerDialog()
    else:
        if st.button(
            "Theme",
            help="Switch terminal theme (Vault-Tec, Pip-Boy CRT, Wasteland, or Seasonal)",
            key="btnTopNavTheme",
        ):
            themePickerDialog()


def renderCookieNoticeIfNeeded(currentUser: dict | None = None) -> None:
    """
    Shows the essential-cookie notice once per browser either after a user signs in
    or when an anonymous visitor clicks ✕ to dismiss the floating Quick Guide pill,
    keeping passive browsing completely free of blocking cookie modals.
    """
    if st.session_state.get("pendingGuideDismissCookiePrompt"):
        essentialCookieDialog(triggeredByGuideDismiss=True)
    elif currentUser is not None and not hasAcknowledgedCookies():
        essentialCookieDialog(triggeredByGuideDismiss=False)


def buildMaintenanceBannerHTML(maintState: dict) -> str | None:
    """Returns themed HTML for the conditional site-wide Maintenance / Outage banner."""
    if not maintState or not maintState.get("isVisible"):
        return None

    levelKey = str(maintState.get("level") or "maintenance")
    cssVariant = f"m76-maint-{levelKey}" if levelKey in ("maintenance", "outage", "info") else "m76-maint-maintenance"
    pillVariant = {"maintenance": "partial", "outage": "cancelled", "info": "wtb"}.get(levelKey, "partial")

    badgeLabel = maintState.get("badge") or "NOTICE"
    if maintState.get("state") == "scheduled":
        badgeLabel = f"UPCOMING • {badgeLabel}"

    timerHTML = ""
    if maintState.get("countdownText"):
        timerPrefix = "Starts in" if maintState.get("state") == "scheduled" else "Est. ends in"
        timerHTML = f"<span class='m76-nowrap' style='opacity:0.9;'>• {timerPrefix} <strong>{escape(maintState['countdownText'])}</strong></span>"

    statusIconHTML = getIconSVG("status", size=19)
    return (
        f"<div class='m76-maint-banner {cssVariant}'>"
        f"<div class='m76-maint-main'>"
        f"<div class='m76-maint-title-row'>"
        f"{statusIconHTML}"
        f"{buildPillHTML(badgeLabel, pillVariant)}"
        f"<span>{escape(str(maintState.get('title') or ''))}</span>"
        f"{timerHTML}"
        f"</div>"
        f"<div class='m76-maint-msg'>{escape(str(maintState.get('message') or ''))}</div>"
        f"</div>"
        f"<div class='m76-maint-actions'>"
        f"<a class='m76-maint-link' href='{escape(bethesdaStatusURL)}' target='_blank' rel='noopener noreferrer'>"
        f"Bethesda Status &#8599;</a>"
        f"</div>"
        f"</div>"
    )


def renderGlobalHeader(eventsPage=None, showEventsLink: bool = True) -> None:
    """Renders the conditional Maintenance Banner + compact live utility bar on every page."""
    nukeData = getCachedNukeCodes()
    minervaInfo = getMinervaStatus()
    seasonsData = getCachedSeasonsCalendar()

    nowUTC = datetime.now(timezone.utc)
    maintState = loadMaintenanceState(nowUTC=nowUTC)
    maintBannerHTML = buildMaintenanceBannerHTML(maintState)
    if maintBannerHTML:
        st.markdown(maintBannerHTML, unsafe_allow_html=True)
    resetUTC = getNextNukeResetUTC(nowUTC)
    resetCountdown = formatDurationCountdown(resetUTC - nowUTC)

    alphaStr = formatNukeCode(nukeData.get("alpha"))
    bravoStr = formatNukeCode(nukeData.get("bravo"))
    charlieStr = formatNukeCode(nukeData.get("charlie"))

    startDateLabel = minervaInfo["startUTC"].strftime("%a %b %d")
    endDateLabel = minervaInfo["endUTC"].strftime("%a %b %d")

    nukeIconHTML = getIconSVG("nuke", size=22)
    minervaIconHTML = getIconSVG("minerva", size=22)
    eventsStripHTML = buildHeaderEventsStripHTML(nowUTC, seasonsData.get("events") or [])

    nukeBarHTML = (
        "<div class='m76-nuke-bar'>"
        f"<span class='m76-nuke-title'>{nukeIconHTML}<span>Nuke Codes</span></span>"
        "<div class='m76-nuke-codes-list'>"
        f"<span class='m76-nuke-item'><span class='m76-nuke-silo'>Alpha</span>"
        f"<span class='m76-nuke-code-chip'>{alphaStr}</span></span>"
        f"<span class='m76-nuke-item'><span class='m76-nuke-silo'>Bravo</span>"
        f"<span class='m76-nuke-code-chip'>{bravoStr}</span></span>"
        f"<span class='m76-nuke-item'><span class='m76-nuke-silo'>Charlie</span>"
        f"<span class='m76-nuke-code-chip'>{charlieStr}</span></span>"
        "</div>"
        "</div>"
    )

    if minervaInfo["isActive"]:
        minervaHeaderHTML = (
            f"<span class='m76-minerva-banner m76-minerva-active'>"
            f"<span class='m76-nowrap m76-inline-icon-label'>{minervaIconHTML}"
            f"<strong>Minerva @ {minervaInfo['location']}</strong> ({minervaInfo['saleLabel']})</span>"
            f"<span class='m76-nowrap'>• Leaves in <strong>{minervaInfo['countdownText']}</strong></span>"
            f"</span>"
        )
    else:
        minervaHeaderHTML = (
            f"<span class='m76-minerva-banner m76-minerva-next'>"
            f"<span class='m76-nowrap m76-inline-icon-label'>{minervaIconHTML}"
            f"<strong>Minerva next @ {minervaInfo['location']}</strong> ({minervaInfo['saleLabel']})</span>"
            f"<span class='m76-nowrap'>• Arrives in <strong>{minervaInfo['countdownText']}</strong></span>"
            f"</span>"
        )

    with st.container(border=True, key="globalHeaderCard"):
        colNukes, colMinerva = st.columns([1.25, 1.0], vertical_alignment="center")
        with colNukes:
            st.markdown(nukeBarHTML, unsafe_allow_html=True)
            st.caption(
                f"Resets in {resetCountdown} (Tue 00:00 UTC) • Codes via [NukaCrypt](https://nukacrypt.com/)"
            )
        with colMinerva:
            st.markdown(
                f"<div class='m76-align-right-desktop'>{minervaHeaderHTML}</div>",
                unsafe_allow_html=True,
            )
            st.markdown(
                f"<div class='m76-align-right-desktop' style='opacity:0.7; font-size:0.82rem; margin-top:0.2rem;'>"
                f"{startDateLabel} – {endDateLabel} (12:00 PM ET)</div>",
                unsafe_allow_html=True,
            )

        if eventsStripHTML:
            with st.container(key="globalHeaderEventRow"):
                if showEventsLink and eventsPage is not None:
                    colEventPills, colEventLink = st.columns([5.0, 1.2], vertical_alignment="center")
                    with colEventPills:
                        st.markdown(eventsStripHTML, unsafe_allow_html=True)
                    with colEventLink:
                        with st.container(key="headerLinkEvents"):
                            st.page_link(eventsPage, label="View calendar →")
                else:
                    st.markdown(eventsStripHTML, unsafe_allow_html=True)


def renderGlobalFooter(creditsPage=None, disclaimerPage=None) -> None:
    """Renders the consistent global footer across every dashboard page."""
    donationURL = os.getenv("DONATION_URL", "").strip()
    resolvedCreditsPage = creditsPage or st.session_state.get("footerCreditsPage")
    resolvedDisclaimerPage = disclaimerPage or st.session_state.get("footerDisclaimerPage")

    st.divider()
    with st.container(key="globalFooterBar"):
        colBrand, colCredits, colDisclaimer, colGuide, colBug, colDonate = st.columns(
            [1.95, 1.05, 1.25, 1.05, 1.05, 1.0], vertical_alignment="center"
        )
        with colBrand:
            st.markdown(
                f"<div class='m76-footer-inline'>{getIconSVG('nuke', 20)}"
                f"<strong>Terminal76.trade</strong> • <code>{appVersion}</code> • "
                f"<span style='opacity:0.78;'>© 2026 (MIT)</span></div>",
                unsafe_allow_html=True,
            )
        with colCredits:
            if resolvedCreditsPage is not None:
                with st.container(key="footerLinkAbout"):
                    st.page_link(resolvedCreditsPage, label="About & Credits")
            else:
                st.markdown(
                    f"<div class='m76-footer-inline'>{getIconSVG('about', 20)}<span>About &amp; Credits</span></div>",
                    unsafe_allow_html=True,
                )
        with colDisclaimer:
            if resolvedDisclaimerPage is not None:
                with st.container(key="footerLinkDisclaimer"):
                    st.page_link(resolvedDisclaimerPage, label="Disclaimer & T&Cs")
            else:
                st.markdown(
                    f"<div class='m76-footer-inline'>{getIconSVG('disclaimer', 20)}<span>Disclaimer &amp; T&amp;Cs</span></div>",
                    unsafe_allow_html=True,
                )
        with colGuide:
            if st.button(
                "Quick Guide",
                help="Open the interactive Terminal76.trade spotlight walkthrough",
                key="btnFooterQuickGuide",
            ):
                openQuickGuideTour(0)
        with colBug:
            bugReportURL = os.getenv("BUG_REPORT_URL", defaultBugReportURL).strip() or defaultBugReportURL
            st.markdown(
                f"<div class='m76-footer-inline'>{getIconSVG('bug', 21)}"
                f"<a href='{escape(bugReportURL)}' target='_blank' rel='noopener noreferrer'>Report a Bug</a></div>",
                unsafe_allow_html=True,
            )
        with colDonate:
            if donationURL:
                with st.container(key="btnFooterDonateLink"):
                    st.link_button("Donate", donationURL, width="stretch")
            else:
                if st.button("Donate", width="stretch", key="btnFooterDonatePlaceholder"):
                    donationPlaceholderDialog()
