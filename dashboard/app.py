import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv
import streamlit as st
from dashboard.auth import (
    getActiveThemeKey,
    handleAuthSession,
    isAdminUser,
    isApproverUser,
    parseSyncLinkParams,
)
from dashboard.layout import (
    renderCookieNoticeIfNeeded,
    renderGlobalFooter,
    renderGlobalHeader,
    renderTopNavThemeButton,
)
from dashboard.quick_guide import renderQuickGuideOverlay
from dashboard.theme import applyActiveTheme

load_dotenv(ROOT_DIR / ".env")

logoSVGPath = str(ROOT_DIR / "dashboard" / "assets" / "logo.svg")
iconSVGPath = str(ROOT_DIR / "dashboard" / "assets" / "icon.svg")

st.set_page_config(
    page_title="Terminal76.trade - Fallout 76 Market Terminal (Unofficial)",
    page_icon=iconSVGPath,
    layout="wide",
)

st.logo(logoSVGPath, size="large")
activeThemeKey = getActiveThemeKey()

# Restore persistent signed-cookie session or complete incoming OAuth2 redirect across all pages
currentUser = handleAuthSession()
isAdmin = isAdminUser(currentUser)
isModerator = isApproverUser(currentUser)

# NOTE: Native public Listing (views/listing.py) and Admin Vendor Shop (views/vendor_shop.py)
# are obsolete/deprecated and intentionally omitted from navigation (archived in repo only).
applyActiveTheme(activeThemeKey, hideListingsNav=True)

trading_page = st.Page(
    "views/trading.py",
    title="Trading",
    default=True,
)
stashPage = st.Page(
    "views/stash.py",
    title="My Stash",
    url_path="stash",
)
minervaPage = st.Page(
    "views/minerva.py",
    title="Minerva",
    url_path="minerva",
)
eventsPage = st.Page(
    "views/events.py",
    title="Events",
    url_path="events",
)
atomicShopPage = st.Page(
    "views/atomic_shop.py",
    title="Atomic Shop",
    url_path="atomic-shop",
)
mapPage = st.Page(
    "views/map_explorer.py",
    title="Map",
    url_path="map",
)
challengesPage = st.Page(
    "views/challenges.py",
    title="Challenges",
    url_path="challenges",
)
buildsPage = st.Page(
    "views/builds.py",
    title="Builds",
    url_path="builds",
)
kitchenPage = st.Page(
    "views/kitchen.py",
    title="Kitchen",
    url_path="kitchen",
)
aboutPage = st.Page(
    "views/about.py",
    title="About & Credits",
    url_path="about",
)
disclaimerPage = st.Page(
    "views/disclaimer.py",
    title="Disclaimer & T&Cs",
    url_path="disclaimer",
)
statusPage = st.Page(
    "views/status.py",
    title="Server Status",
    url_path="status",
)

navPages = [trading_page, stashPage, minervaPage, eventsPage, atomicShopPage, challengesPage, mapPage, buildsPage, kitchenPage]

# Staff-only Moderation Console (Site Banner, Audit Log, and Admin-only Manage Moderators)
if isModerator:
    moderationPage = st.Page(
        "views/moderation.py",
        title="Moderation",
        url_path="moderation",
    )
    navPages.append(moderationPage)

navSections: dict[str, list] = {
    "": navPages,
    "Info": [statusPage, aboutPage, disclaimerPage],
}

# Expose footer & cross-page deep-link page refs cleanly so all pages get instant SPA navigation
st.session_state["footerCreditsPage"] = aboutPage
st.session_state["footerDisclaimerPage"] = disclaimerPage
st.session_state["mapExplorerPage"] = mapPage

pg = st.navigation(
    navSections,
    position="top",
)

# Capture optional companion tray-app linking query params (?link_port=...&link_nonce=...)
# and route smoothly to the Lifetime Challenges tab (invisible for regular visitors).
incomingSyncLink = parseSyncLinkParams(
    st.query_params.get("link_port"),
    st.query_params.get("link_nonce"),
)
if incomingSyncLink:
    st.session_state["pendingSyncLink"] = incomingSyncLink
    st.session_state.pop("completedSyncLink", None)
    st.session_state["chalPageMode"] = "lifetime"
    try:
        del st.query_params["link_port"]
    except KeyError:
        pass
    try:
        del st.query_params["link_nonce"]
    except KeyError:
        pass
    if pg.url_path != "challenges":
        st.switch_page(challengesPage)

# If Discord OAuth redirected back to the root URL, route smoothly to the originating feature page.
postAuthTarget = st.session_state.pop("routeAfterAuthTarget", None)
if postAuthTarget in ("stash", "listing"):
    if pg.url_path != "stash":
        st.switch_page(stashPage)
elif postAuthTarget == "challenges":
    st.session_state["chalPageMode"] = "lifetime"
    if pg.url_path != "challenges":
        st.switch_page(challengesPage)

renderCookieNoticeIfNeeded(currentUser=currentUser)
renderGlobalHeader(
    eventsPage=eventsPage,
    showEventsLink=(pg.url_path != "events"),
    currentPageURLPath=pg.url_path,
)
pg.run()
renderGlobalFooter(creditsPage=aboutPage, disclaimerPage=disclaimerPage)
# Mount fixed-position overlays after page content so they never add empty containers
# or vertical flex gaps above the main heading inside stVerticalBlock.
renderTopNavThemeButton()
renderQuickGuideOverlay(
    currentPageURLPath=pg.url_path,
    themeKey=activeThemeKey,
)