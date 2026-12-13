import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv
import streamlit as st
from dashboard.auth import getActiveThemeKey, handleAuthSession, isAdminUser, isApproverUser
from dashboard.layout import (
    renderCookieNoticeIfNeeded,
    renderGlobalFooter,
    renderGlobalHeader,
    renderTopNavThemeButton,
)
from dashboard.quick_guide import (
    handlePendingQuickGuideNavigation,
    renderQuickGuideOverlay,
)
from dashboard.theme import applyActiveTheme
from database.listings_db import ListingsDB

load_dotenv(ROOT_DIR / ".env")

logoSVGPath = str(ROOT_DIR / "dashboard" / "assets" / "logo.svg")
iconSVGPath = str(ROOT_DIR / "dashboard" / "assets" / "icon.svg")

st.set_page_config(
    page_title="Terminal76.trade — Fallout 76 Market Terminal (Unofficial)",
    page_icon=iconSVGPath,
    layout="wide",
)

st.logo(logoSVGPath, size="large")
activeThemeKey = getActiveThemeKey()

# Restore persistent signed-cookie session or complete incoming OAuth2 redirect across all pages
currentUser = handleAuthSession()
isAdmin = isAdminUser(currentUser)
isApprover = isApproverUser(currentUser)

# Keep /listing registered when SHOW_LISTINGS_PAGE=true so direct URLs & invite links still work.
# HIDE_LISTINGS_NAV defaults to true so public visitors do not see Listing in the navbar
# (Admins access Listing, Moderation, and Vendor Shop cleanly inside the Admin dropdown).
showListingsPage = os.getenv("SHOW_LISTINGS_PAGE", "false").strip().lower() in ("1", "true", "yes")
hideListingsNavFlag = os.getenv("HIDE_LISTINGS_NAV", "true").strip().lower() in ("1", "true", "yes")
shouldHideListingLink = showListingsPage and hideListingsNavFlag and not isAdmin

applyActiveTheme(activeThemeKey, hideListingsNav=shouldHideListingLink)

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
listing_page = st.Page(
    "views/listing.py",
    title="Listing",
    url_path="listing",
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

navPages = [trading_page, stashPage]
if showListingsPage and not isAdmin:
    # Registered for direct /listing access & OAuth redirects; hidden from nav via CSS when HIDE_LISTINGS_NAV=true
    navPages.append(listing_page)
navPages.append(minervaPage)
navPages.append(eventsPage)
navPages.append(atomicShopPage)

# Build role-gated admin / moderation pages
moderationPage = None
if isApprover:
    pendingApprovalCount = ListingsDB().countPendingApprovals()
    modTabTitle = (
        f"Moderation ({pendingApprovalCount})" if pendingApprovalCount > 0 else "Moderation"
    )
    moderationPage = st.Page(
        "views/moderation.py",
        title=modTabTitle,
        url_path="moderation",
    )

# Non-admin delegated Approvers keep direct top-nav access to Moderation
if isApprover and not isAdmin and moderationPage is not None:
    navPages.append(moderationPage)

navSections: dict[str, list] = {"": navPages}

# Dedicated Admin-only dropdown grouping Listing, Moderation, and Vendor Shop
if isAdmin:
    vendorShopPage = st.Page(
        "views/vendor_shop.py",
        title="Vendor Shop",
        url_path="vendor-shop",
    )
    adminDropdownPages = []
    if showListingsPage:
        adminDropdownPages.append(listing_page)
    if moderationPage is not None:
        adminDropdownPages.append(moderationPage)
    adminDropdownPages.append(vendorShopPage)
    navSections["Admin"] = adminDropdownPages

navSections["Info"] = [statusPage, aboutPage, disclaimerPage]

# Expose footer page refs cleanly so gated pages (e.g. Closed Beta screen) also get live footer links
st.session_state["footerCreditsPage"] = aboutPage
st.session_state["footerDisclaimerPage"] = disclaimerPage

pg = st.navigation(
    navSections,
    position="top",
)

# If Discord OAuth redirected back to the root URL, route smoothly to the page that
# initiated sign-in (/stash or /listing).
postAuthTarget = st.session_state.pop("routeAfterAuthTarget", None)
if postAuthTarget == "stash":
    if pg.url_path != "stash":
        st.switch_page(stashPage)
elif postAuthTarget == "listing" and showListingsPage:
    if pg.url_path != "listing":
        st.switch_page(listing_page)

guidePageRegistry = {
    "trading": trading_page,
    "stash": stashPage,
    "minerva": minervaPage,
    "events": eventsPage,
    "atomic-shop": atomicShopPage,
}
handlePendingQuickGuideNavigation(currentURLPath=pg.url_path, pageRegistry=guidePageRegistry)

renderCookieNoticeIfNeeded(currentUser=currentUser)
renderGlobalHeader(eventsPage=eventsPage, showEventsLink=(pg.url_path != "events"))
renderTopNavThemeButton()
pg.run()
renderGlobalFooter(creditsPage=aboutPage, disclaimerPage=disclaimerPage)
renderQuickGuideOverlay(
    currentPageURLPath=pg.url_path,
    pageRegistry=guidePageRegistry,
    themeKey=activeThemeKey,
)