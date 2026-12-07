from html import escape
import os
from datetime import datetime, timezone

import streamlit as st

from collectors.sync_nuke_codes import (
    formatNukeCode,
    getNextNukeResetUTC,
    loadNukeCodes,
)
from dashboard.auth import acknowledgeEssentialCookies, hasAcknowledgedCookies
from dashboard.icons import getIconSVG
from utils.minerva_schedule import formatDurationCountdown, getMinervaStatus

appVersion = "v1.8.1"
defaultGitHubRepoURL = "https://github.com/chipnstein/chips-fo76-market-terminal"
defaultBugReportURL = f"{defaultGitHubRepoURL}/issues"


@st.cache_data(ttl=1800)
def getCachedNukeCodes() -> dict:
    """Caches local/synced weekly nuke codes for 30 minutes per server process."""
    return loadNukeCodes(allowNetworkRefresh=True, maxAgeSeconds=7200)


@st.dialog("🍪 Essential Cookie Notice", width="small", dismissible=False)
def essentialCookieDialog() -> None:
    st.markdown(
        "**Market76.trade** uses **strictly necessary functional cookies only**:"
    )
    st.markdown(
        "- **`market76_session`** — keeps you signed in across page refreshes and server restarts.\n"
        "- **`market76_cookie_ack`** — remembers that you acknowledged this notice."
    )
    st.caption(
        "No ads, no analytics, and no third-party tracking cookies are used on this site."
    )
    if st.button(
        "Accept Essential Cookies",
        type="primary",
        width="stretch",
        key="btnAcceptEssentialCookies",
    ):
        acknowledgeEssentialCookies()
        st.rerun()


@st.dialog("☕ Support Market76.trade", width="small")
def donationPlaceholderDialog() -> None:
    st.markdown(
        "That's **very kind of you** to want to donate! 💛\n\n"
        "The donations page isn't up just yet—we're waiting until full public launch. "
        "Thanks for supporting **Market76.trade** and helping keep the Vault lights on!"
    )
    if st.button("Got it!", type="primary", width="stretch", key="btnCloseDonatePlaceholder"):
        st.rerun()


def renderCookieNoticeIfNeeded() -> None:
    """Shows the forced essential-cookie notice once per browser until acknowledged."""
    if not hasAcknowledgedCookies():
        essentialCookieDialog()


def renderGlobalHeader() -> None:
    """Renders the compact live utility bar (Weekly Nuke Codes + Minerva Status) on every page."""
    nukeData = getCachedNukeCodes()
    minervaInfo = getMinervaStatus()

    nowUTC = datetime.now(timezone.utc)
    resetUTC = getNextNukeResetUTC(nowUTC)
    resetCountdown = formatDurationCountdown(resetUTC - nowUTC)

    alphaStr = formatNukeCode(nukeData.get("alpha"))
    bravoStr = formatNukeCode(nukeData.get("bravo"))
    charlieStr = formatNukeCode(nukeData.get("charlie"))

    startDateLabel = minervaInfo["startUTC"].strftime("%a %b %d")
    endDateLabel = minervaInfo["endUTC"].strftime("%a %b %d")

    nukeIconHTML = getIconSVG("nuke", size=22)
    minervaIconHTML = getIconSVG("minerva", size=22)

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

    with st.container(border=True):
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


def renderGlobalFooter(creditsPage=None, disclaimerPage=None) -> None:
    """Renders the consistent global footer across every dashboard page."""
    donationURL = os.getenv("DONATION_URL", "").strip()
    resolvedCreditsPage = creditsPage or st.session_state.get("footerCreditsPage")
    resolvedDisclaimerPage = disclaimerPage or st.session_state.get("footerDisclaimerPage")

    st.divider()
    colBrand, colCredits, colDisclaimer, colBug, colDonate = st.columns(
        [2.2, 1.1, 1.3, 1.2, 1.1], vertical_alignment="center"
    )
    with colBrand:
        st.markdown(
            f"<div class='m76-footer-inline'>{getIconSVG('nuke', 20)}"
            f"<strong>Market76.trade</strong> • <code>{appVersion}</code></div>",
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
