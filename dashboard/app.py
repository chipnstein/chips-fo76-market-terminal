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
from dashboard.theme import applyActiveTheme
from database.listings_db import ListingsDB

load_dotenv(ROOT_DIR / ".env")

logoSVGPath = str(ROOT_DIR / "dashboard" / "assets" / "logo.svg")
iconSVGPath = str(ROOT_DIR / "dashboard" / "assets" / "icon.svg")

st.set_page_config(
    page_title="Market76 Trade Terminal (Unofficial)",
    page_icon=iconSVGPath,
    layout="wide",
)

st.logo(logoSVGPath, size="large")
activeThemeKey = getActiveThemeKey()
applyActiveTheme(activeThemeKey)

# Restore persistent signed-cookie session or complete incoming OAuth2 redirect across all pages
currentUser = handleAuthSession()

trading_page = st.Page(
    "views/trading.py",
    title="Trading",
    default=True,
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

# Keep the Listings page hidden in production until Phase 1 is ready for release.
# Set SHOW_LISTINGS_PAGE=true locally (in shell or .env) to test Listings during development.
showListingsPage = os.getenv("SHOW_LISTINGS_PAGE", "false").strip().lower() in ("1", "true", "yes")

navPages = [trading_page]
if showListingsPage:
    navPages.append(listing_page)
navPages.append(minervaPage)
navPages.append(eventsPage)
navPages.append(atomicShopPage)

# Dynamically expose the Moderation tab ONLY to authenticated Admins & Approvers
if isApproverUser(currentUser):
    pendingApprovalCount = ListingsDB().countPendingApprovals()
    modTabTitle = (
        f"Moderation ({pendingApprovalCount})" if pendingApprovalCount > 0 else "Moderation"
    )
    moderationPage = st.Page(
        "views/moderation.py",
        title=modTabTitle,
        url_path="moderation",
    )
    navPages.append(moderationPage)

# Hidden Admin-only Vendor Shop prototype (isolated from Listings & Trading)
if isAdminUser(currentUser):
    vendorShopPage = st.Page(
        "views/vendor_shop.py",
        title="Vendor Shop",
        url_path="vendor-shop",
    )
    navPages.append(vendorShopPage)

# Expose footer page refs cleanly so gated pages (e.g. Closed Beta screen) also get live footer links
st.session_state["footerCreditsPage"] = aboutPage
st.session_state["footerDisclaimerPage"] = disclaimerPage

pg = st.navigation(
    {
        "": navPages,
        "Info": [statusPage, aboutPage, disclaimerPage],
    },
    position="top",
)

# If Discord OAuth redirected back to the root URL, route smoothly to Listings so
# the user immediately sees either their unlocked Listings or the access-denied notice.
if showListingsPage and st.session_state.pop("routeToListingAfterAuth", False):
    if pg.url_path != "listing":
        st.switch_page(listing_page)

renderCookieNoticeIfNeeded()
renderGlobalHeader(eventsPage=eventsPage, showEventsLink=(pg.url_path != "events"))
renderTopNavThemeButton()
pg.run()
renderGlobalFooter(creditsPage=aboutPage, disclaimerPage=disclaimerPage)