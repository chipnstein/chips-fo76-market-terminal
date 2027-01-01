from datetime import datetime, timezone
from html import escape
from urllib.parse import quote

import pandas as pd
import streamlit as st

from collectors.sync_atomic_shop import (
    atomicShopCachePath,
    classifyDailyDealWindow,
    classifyShopWeekWindow,
    loadAtomicShopData,
)
from dashboard.icons import renderPageHeading
from dashboard.theme import buildPillHTML, isMobileRequest
from utils.atomic_freebies import loadAtomicFreebiesState
from utils.timezone_helper import (
    formatLocalDailyResetTime,
    formatLocalDateTime,
    formatLocalTimeOnly,
    formatLocalWeeklyResetTime,
)


@st.cache_data(ttl=1800)
def getCachedAtomicShopData(cacheMtime: float = 0.0) -> dict:
    """
    Reads cron-synced data/atomic_shop.json in <1ms without blocking visitor page loads
    on external Bethesda/Nuka Knights HTTP requests (only fetches if cache file is missing).
    """
    _ = cacheMtime
    return loadAtomicShopData(allowNetworkRefresh=not atomicShopCachePath.exists(), maxAgeSeconds=43200)


def _buildWikiSearchURL(itemName: str) -> str:
    cleanName = str(itemName or "").strip()
    # Strip trailing '(Fallout 1st)' tag so wiki search matches cleanly
    lookupTerm = cleanName.replace("(Fallout 1st)", "").strip() or cleanName
    return f"https://fallout.wiki/wiki/Special:Search?search={quote(lookupTerm)}&go=Go#{cleanName}"


def _formatAtomsDisplay(itemDict: dict) -> str:
    if itemDict.get("is_free"):
        return "FREE"
    atomsVal = itemDict.get("atoms")
    discountPct = itemDict.get("discount_pct")
    if atomsVal is not None:
        baseStr = f"{int(atomsVal):,} Atoms"
        if discountPct is not None:
            return f"{baseStr} ({discountPct}% off)"
        return baseStr
    return str(itemDict.get("price_text") or "N/A")


def _buildOfferBadgesHTML(itemDict: dict, statusLabel: str | None = None) -> str:
    badges: list[str] = []
    if statusLabel == "active":
        badges.append(buildPillHTML("LIVE TODAY", "completed"))
    elif statusLabel == "upcoming":
        badges.append(buildPillHTML("UPCOMING", "wtb"))
    elif statusLabel == "expired":
        badges.append(buildPillHTML("ENDED", "cancelled"))

    if itemDict.get("is_free"):
        badges.append(buildPillHTML("FREE", "wts"))
    elif itemDict.get("discount_pct") is not None:
        badges.append(buildPillHTML(f"{itemDict['discount_pct']}% OFF", "bundle"))
    elif itemDict.get("is_discounted"):
        badges.append(buildPillHTML("DISCOUNTED", "bundle"))

    if itemDict.get("is_fallout_1st"):
        badges.append(buildPillHTML("FALLOUT 1ST", "currency"))

    return " ".join(badges)


def _renderItemCardHTML(
    itemDict: dict,
    statusLabel: str | None = None,
    subtitleLine: str | None = None,
) -> str:
    itemName = str(itemDict.get("name") or "Unknown Item")
    wikiHref = _buildWikiSearchURL(itemName)
    badgesHTML = _buildOfferBadgesHTML(itemDict, statusLabel=statusLabel)
    priceDisplay = _formatAtomsDisplay(itemDict)
    subHTML = (
        f"<div style='opacity:0.78; font-size:0.84rem; margin-top:0.25rem;'>{subtitleLine}</div>"
        if subtitleLine
        else ""
    )
    linkHTML = (
        f"<a href='{escape(wikiHref)}' target='_blank' rel='noopener noreferrer'>"
        f"{escape(itemName)} &#8599;</a>"
    )
    priceHTML = (
        f"<span style='font-weight:700; font-size:0.96rem; color:var(--m76-accent); "
        f"white-space:nowrap;'>{escape(priceDisplay)}</span>"
    )

    # Cancel Streamlit's -1rem bottom margin on raw-HTML stMarkdownContainer so cards stay evenly padded
    if badgesHTML:
        return (
            f"<div style='margin-bottom:1rem;'>"
            f"<div style='display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; "
            f"gap:0.45rem; margin-bottom:0.35rem;'>"
            f"<div style='display:inline-flex; flex-wrap:wrap; gap:0.3rem;'>{badgesHTML}</div>"
            f"{priceHTML}"
            f"</div>"
            f"<div style='font-weight:700; font-size:1.02rem;'>{linkHTML}</div>"
            f"{subHTML}"
            f"</div>"
        )

    return (
        f"<div style='margin-bottom:1rem;'>"
        f"<div style='display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; "
        f"gap:0.5rem;'>"
        f"<div style='font-weight:700; font-size:1.02rem;'>{linkHTML}</div>"
        f"{priceHTML}"
        f"</div>"
        f"{subHTML}"
        f"</div>"
    )


def _renderDailyFreebieCardHTML(dailyFreebie: dict, shopDay: dict, resetLocalLabel: str) -> str:
    """Renders Today's Daily Freebie spotlight card (or subtle 'not yet reported' state)."""
    if dailyFreebie.get("isActive"):
        badges = [buildPillHTML("DAILY FREEBIE", "completed"), buildPillHTML("FREE", "wts")]
        if dailyFreebie.get("isFallout1st"):
            badges.append(buildPillHTML("FALLOUT 1ST", "currency"))
        wikiHref = _buildWikiSearchURL(dailyFreebie["itemName"])
        titleLinkHTML = (
            f"<a href='{escape(wikiHref)}' target='_blank' rel='noopener noreferrer'>"
            f"{escape(dailyFreebie['displayName'])} &#8599;</a>"
        )
        subParts = [
            f"Leaves in <strong>{escape(dailyFreebie['countdownText'])}</strong> ({escape(resetLocalLabel)})",
        ]
        if dailyFreebie.get("note"):
            subParts.append(escape(dailyFreebie["note"]))
        return (
            f"<div style='margin-bottom:1rem;'>"
            f"<div style='display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; "
            f"gap:0.45rem; margin-bottom:0.35rem;'>"
            f"<div style='display:inline-flex; flex-wrap:wrap; gap:0.3rem;'>{' '.join(badges)}</div>"
            f"<span style='font-weight:700; font-size:0.96rem; color:var(--m76-accent); white-space:nowrap;'>FREE</span>"
            f"</div>"
            f"<div style='font-weight:700; font-size:1.05rem;'>{titleLinkHTML}</div>"
            f"<div style='opacity:0.8; font-size:0.86rem; margin-top:0.25rem;'>{' • '.join(subParts)}</div>"
            f"</div>"
        )

    pendingBadges = [buildPillHTML("DAILY FREEBIE", "platform"), buildPillHTML("NOT YET REPORTED", "partial")]
    return (
        f"<div style='margin-bottom:1rem;'>"
        f"<div style='display:inline-flex; flex-wrap:wrap; gap:0.3rem; margin-bottom:0.35rem;'>"
        f"{' '.join(pendingBadges)}</div>"
        f"<div style='font-weight:700; font-size:1.02rem;'>Today's Daily Freebie - Not Yet Reported</div>"
        f"<div style='opacity:0.78; font-size:0.86rem; margin-top:0.25rem;'>"
        f"Check the in-game Atomic Shop Utility tab. Current shop day resets in "
        f"<strong>{escape(shopDay['countdownText'])}</strong> ({escape(resetLocalLabel)}).</div>"
        f"</div>"
    )


def _renderBonusFreebieCardHTML(bonusFreebie: dict) -> str:
    """Renders an active Bonus / Weekly Freebie card with optional external claim link."""
    badges = [buildPillHTML("BONUS / WEEKLY FREEBIE", "bundle"), buildPillHTML("FREE", "wts")]
    if bonusFreebie.get("isFallout1st"):
        badges.append(buildPillHTML("FALLOUT 1ST", "currency"))

    claimURL = bonusFreebie.get("claimURL") or ""
    targetHref = claimURL if claimURL else _buildWikiSearchURL(bonusFreebie["itemName"])
    titleLinkHTML = (
        f"<a href='{escape(targetHref)}' target='_blank' rel='noopener noreferrer'>"
        f"{escape(bonusFreebie['displayName'])} &#8599;</a>"
    )
    subParts: list[str] = []
    if bonusFreebie.get("countdownText"):
        subParts.append(f"Ends in <strong>{escape(bonusFreebie['countdownText'])}</strong>")
    if bonusFreebie.get("note"):
        subParts.append(escape(bonusFreebie["note"]))
    if claimURL:
        subParts.append(
            f"<a href='{escape(claimURL)}' target='_blank' rel='noopener noreferrer'>Claim Link &#8599;</a>"
        )
    subHTML = (
        f"<div style='opacity:0.82; font-size:0.86rem; margin-top:0.25rem;'>{' • '.join(subParts)}</div>"
        if subParts
        else ""
    )

    return (
        f"<div style='margin-bottom:1rem;'>"
        f"<div style='display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; "
        f"gap:0.45rem; margin-bottom:0.35rem;'>"
        f"<div style='display:inline-flex; flex-wrap:wrap; gap:0.3rem;'>{' '.join(badges)}</div>"
        f"<span style='font-weight:700; font-size:0.96rem; color:var(--m76-accent); white-space:nowrap;'>FREE</span>"
        f"</div>"
        f"<div style='font-weight:700; font-size:1.05rem;'>{titleLinkHTML}</div>"
        f"{subHTML}"
        f"</div>"
    )


renderPageHeading(
    "shop",
    "Atomic Shop",
    "Weekly & monthly Fallout 76 Atomic Shop schedule: daily freebies, free claims, daily 50% off deals, and featured bundles.",
)

shopCacheMtime = atomicShopCachePath.stat().st_mtime if atomicShopCachePath.exists() else 0.0
shopData = getCachedAtomicShopData(shopCacheMtime)
weeksRaw = shopData.get("weeks") or []
monthlyPerks = shopData.get("monthly_perks") or []

if not weeksRaw and not monthlyPerks:
    st.warning(
        "Atomic Shop schedule data is currently unavailable. "
        "It refreshes automatically once daily from Bethesda's official monthly update."
    )
    st.stop()

nowUTC = datetime.now(timezone.utc)
dailyResetLocalLabel = formatLocalDailyResetTime(nowUTC)
weeklyResetLocalLabel = formatLocalWeeklyResetTime(nowUTC)
classifiedWeeks = [classifyShopWeekWindow(w, nowUTC=nowUTC) for w in weeksRaw]
activeWeek = next((w for w in classifiedWeeks if w["state"] == "active"), None)
if activeWeek is None:
    activeWeek = next((w for w in classifiedWeeks if w["state"] == "upcoming"), None)
if activeWeek is None and classifiedWeeks:
    activeWeek = classifiedWeeks[-1]

# Flatten all daily deals across the month so Today / Tomorrow works smoothly even across Tuesday boundaries
allDailyDeals: list[dict] = []
for wk in classifiedWeeks:
    for rawDeal in wk.get("daily_offers") or []:
        classifiedDeal = classifyDailyDealWindow(rawDeal, nowUTC=nowUTC)
        classifiedDeal["week_label"] = wk["label"]
        classifiedDeal["week_start"] = wk["start_date"]
        allDailyDeals.append(classifiedDeal)

allDailyDeals.sort(key=lambda d: d.get("available_date") or "9999-99-99")
todaysDeal = next((d for d in allDailyDeals if d["state"] == "active"), None)
upcomingDeals = [d for d in allDailyDeals if d["state"] == "upcoming"]
tomorrowsDeal = upcomingDeals[0] if upcomingDeals else None

# --- Hero Summary Bar ---
with st.container(border=True):
    colHeroInfo, colHeroActions = st.columns([2.2, 1.3], vertical_alignment="center")
    with colHeroInfo:
        heroTitle = shopData.get("title") or "Atomic Shop Schedule"
        if activeWeek and activeWeek["state"] == "active":
            weekBadge = buildPillHTML(f"ACTIVE WEEK • {activeWeek['label'].upper()}", "completed")
            weekMeta = f"Resets in <strong>{escape(activeWeek['countdownText'])}</strong> ({escape(weeklyResetLocalLabel)})"
        elif activeWeek and activeWeek["state"] == "upcoming":
            weekBadge = buildPillHTML(f"UPCOMING • {activeWeek['label'].upper()}", "wtb")
            weekMeta = f"Starts in <strong>{escape(activeWeek['countdownText'])}</strong> ({escape(dailyResetLocalLabel)})"
        else:
            weekBadge = buildPillHTML("MONTHLY ARCHIVE", "platform")
            weekMeta = "Showing latest synced monthly schedule"

        syncedLabel = ""
        if shopData.get("fetched_at"):
            syncedLocal = formatLocalDateTime(shopData["fetched_at"], fmt="%b %d, %H:%M", includeTZ=True, fallback="")
            if syncedLocal:
                syncedLabel = f" • Synced {syncedLocal}"

        st.markdown(
            f"<div style='margin-bottom:0.35rem;'>{weekBadge}</div>"
            f"<div style='font-size:1.35rem; font-weight:700; margin-bottom:0.2rem;'>{escape(heroTitle)}</div>"
            f"<div style='opacity:0.82; font-size:0.9rem;'>{weekMeta}{escape(syncedLabel)}</div>",
            unsafe_allow_html=True,
        )
    with colHeroActions:
        if shopData.get("source_url"):
            st.link_button(
                "Official Bethesda Post ↗",
                shopData["source_url"],
                width="stretch",
                type="primary",
            )
        if shopData.get("nuka_knights_url"):
            st.link_button(
                "In-Game Screenshots (Nuka Knights) ↗",
                shopData["nuka_knights_url"],
                width="stretch",
            )

# --- SECTION 1: FREE & DISCOUNTED RIGHT NOW (Top Priority) ---
st.subheader("Free & Discounted Right Now")
st.caption(
    f"Daily freebies and 50%-off deals rotate every day at {dailyResetLocalLabel}. "
    "Click any item name to look it up on Fallout Wiki."
)

# 1A. Today's Daily Freebie + Optional Bonus / Weekly Freebie (<1ms uncached read so staff edits appear live)
freebiesState = loadAtomicFreebiesState(nowUTC=nowUTC)
liveDailyFreebie = freebiesState["daily"]
liveBonusFreebie = freebiesState["bonus"]
activeShopDay = freebiesState["shopDay"]
shopDayResetLocal = formatLocalTimeOnly(activeShopDay.get("endUTC"), includeTZ=True, fallback=dailyResetLocalLabel)

if liveBonusFreebie["isActive"]:
    colDailyFree, colBonusFree = st.columns(2)
    with colDailyFree:
        with st.container(border=True, height="stretch"):
            st.markdown(
                _renderDailyFreebieCardHTML(liveDailyFreebie, activeShopDay, shopDayResetLocal),
                unsafe_allow_html=True,
            )
    with colBonusFree:
        with st.container(border=True, height="stretch"):
            st.markdown(
                _renderBonusFreebieCardHTML(liveBonusFreebie),
                unsafe_allow_html=True,
            )
else:
    with st.container(border=True):
        st.markdown(
            _renderDailyFreebieCardHTML(liveDailyFreebie, activeShopDay, shopDayResetLocal),
            unsafe_allow_html=True,
        )

# 1B. Today's Daily Deal + Tomorrow's Preview
if todaysDeal or tomorrowsDeal:
    colToday, colTomorrow = st.columns(2)
    with colToday:
        with st.container(border=True, height="stretch"):
            if todaysDeal:
                subText = (
                    f"Available <strong>{escape(todaysDeal['available_label'])}</strong> • "
                    f"Leaves in <strong>{escape(todaysDeal['countdownText'])}</strong> ({escape(dailyResetLocalLabel)})"
                )
                st.markdown(
                    _renderItemCardHTML(todaysDeal, statusLabel="active", subtitleLine=subText),
                    unsafe_allow_html=True,
                )
            else:
                st.markdown("**Today's Daily Deal**")
                st.caption("No active daily deal matched for today's date window.")
    with colTomorrow:
        with st.container(border=True, height="stretch"):
            if tomorrowsDeal:
                subText = (
                    f"Available <strong>{escape(tomorrowsDeal['available_label'])}</strong> • "
                    f"Starts in <strong>{escape(tomorrowsDeal['countdownText'])}</strong> ({escape(dailyResetLocalLabel)})"
                )
                st.markdown(
                    _renderItemCardHTML(tomorrowsDeal, statusLabel="upcoming", subtitleLine=subText),
                    unsafe_allow_html=True,
                )
            else:
                st.markdown("**Next Daily Deal**")
                st.caption("Awaiting next month's official Bethesda Atomic Shop schedule.")

# 1B. Monthly Freebies (Fallout 1st & All-Player Free Claims)
if monthlyPerks:
    st.markdown("#### Monthly Free Claims")
    for rowIdx in range(0, len(monthlyPerks), 2):
        perkCols = st.columns(2)
        for colIdx, perkItem in enumerate(monthlyPerks[rowIdx : rowIdx + 2]):
            with perkCols[colIdx]:
                with st.container(border=True, height="stretch"):
                    perkBadges = [buildPillHTML("FREE CLAIM", "wts")]
                    if perkItem.get("is_fallout_1st"):
                        perkBadges.append(buildPillHTML("FALLOUT 1ST", "currency"))
                    st.markdown(
                        f"<div style='margin-bottom:1rem;'>"
                        f"<div style='display:inline-flex; flex-wrap:wrap; gap:0.3rem; margin-bottom:0.4rem;'>"
                        f"{' '.join(perkBadges)}</div>"
                        f"<div style='font-weight:700; font-size:1.05rem; margin-bottom:0.25rem;'>"
                        f"{escape(perkItem['title'])}</div>"
                        f"<div style='opacity:0.84; font-size:0.9rem;'>{escape(perkItem.get('description') or '')}</div>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )

# 1C. Free & Discounted Featured Offers in the Active Week
if activeWeek:
    activeFeatured = activeWeek.get("featured_items") or []
    activeFreeOrDiscount = [
        item for item in activeFeatured if item.get("is_free") or item.get("is_discounted")
    ]
    activeRegularFeatured = [
        item for item in activeFeatured if not (item.get("is_free") or item.get("is_discounted"))
    ]

    if activeFreeOrDiscount:
        st.markdown(f"#### {activeWeek['label']} - Free & Discounted Featured Offers")
        for rowIdx in range(0, len(activeFreeOrDiscount), 2):
            dealCols = st.columns(2)
            for colIdx, featItem in enumerate(activeFreeOrDiscount[rowIdx : rowIdx + 2]):
                with dealCols[colIdx]:
                    with st.container(border=True, height="stretch"):
                        st.markdown(
                            _renderItemCardHTML(
                                featItem,
                                subtitleLine=f"{escape(activeWeek['label'])} Featured Offer",
                            ),
                            unsafe_allow_html=True,
                        )

    st.divider()

    # --- SECTION 2: THIS WEEK'S FEATURED BUNDLES & 7-DAY DEALS ---
    st.subheader(f"{activeWeek['label']} - Featured Bundles & Weekly Schedule")
    if activeWeek.get("summary"):
        st.caption(activeWeek["summary"])

    if activeRegularFeatured:
        for rowIdx in range(0, len(activeRegularFeatured), 2):
            featCols = st.columns(2)
            for colIdx, featItem in enumerate(activeRegularFeatured[rowIdx : rowIdx + 2]):
                with featCols[colIdx]:
                    with st.container(border=True, height="stretch"):
                        st.markdown(
                            _renderItemCardHTML(featItem),
                            unsafe_allow_html=True,
                        )

    activeWeekDailies = [
        classifyDailyDealWindow(d, nowUTC=nowUTC) for d in (activeWeek.get("daily_offers") or [])
    ]
    if activeWeekDailies:
        st.markdown(f"#### {activeWeek['label']} - Daily 50%-Off Schedule")
        dailyRows = []
        for deal in activeWeekDailies:
            stateDisplay = {
                "active": f"🟢 Live Today (ends in {deal['countdownText']})",
                "upcoming": f"⏳ Starts in {deal['countdownText']}",
                "expired": "Ended",
            }.get(deal["state"], "N/A")
            dailyRows.append(
                {
                    "Available On": deal.get("available_label") or deal.get("available_date") or "N/A",
                    "Item": _buildWikiSearchURL(deal["name"]),
                    "Price": _formatAtomsDisplay(deal),
                    "Status": stateDisplay,
                }
            )
        st.dataframe(
            pd.DataFrame(dailyRows),
            width="stretch",
            hide_index=True,
            column_config={
                "Item": st.column_config.LinkColumn("Item", display_text=r"#(.+)$"),
            },
        )

st.divider()

# --- SECTION 3: FULL MONTH PREVIEW & SEARCHABLE SCHEDULE ---
st.subheader("Full Month Preview & Searchable Schedule")

shopSearch = st.text_input(
    "Search Atomic Shop items",
    placeholder="e.g. Bundle, Backpack, Paint, Power Armor, Plushie, Shelter...",
    type="search",
    live="300ms",
    key="atomicShopSearch",
)

weekOptions = ["All Weeks"] + [w["label"] for w in classifiedWeeks]
curWeekScope = st.session_state.get("atomicShopWeek", "All Weeks")
curOfferKind = st.session_state.get("atomicShopKind", "All")
curDealsOnly = bool(st.session_state.get("atomicShopDealsOnly", False))
curFo1stOnly = bool(st.session_state.get("atomicShopFo1stOnly", False))
curHideExpired = bool(st.session_state.get("atomicShopHideExpired", True))

filterSummaryTags: list[str] = []
if curWeekScope != "All Weeks":
    filterSummaryTags.append(curWeekScope)
if curOfferKind != "All":
    filterSummaryTags.append(curOfferKind)
if curDealsOnly:
    filterSummaryTags.append("Free & Discounted")
if curFo1stOnly:
    filterSummaryTags.append("Fallout 1st")
if curHideExpired:
    filterSummaryTags.append("Active & Upcoming")
else:
    filterSummaryTags.append("All Dates")

expanderLabel = f"Filters  •  {' • '.join(filterSummaryTags)}"
with st.expander(
    expanderLabel,
    expanded=not isMobileRequest(),
    key="atomicShopFiltersExpander",
):
    colWeek, colKind, colDeals, colFo1st, colExp = st.columns(
        [1.35, 1.25, 1.05, 0.95, 1.0],
        vertical_alignment="bottom",
    )
    with colWeek:
        selectedWeek = st.selectbox("Week", options=weekOptions, key="atomicShopWeek")
    with colKind:
        selectedKind = st.selectbox(
            "Offer Type",
            options=["All", "Daily Deals", "Featured Offers"],
            key="atomicShopKind",
        )
    with colDeals:
        dealsOnly = st.checkbox("Free & Discounted", value=False, key="atomicShopDealsOnly")
    with colFo1st:
        fo1stOnly = st.checkbox("Fallout 1st Only", value=False, key="atomicShopFo1stOnly")
    with colExp:
        hideExpired = st.checkbox("Hide Ended", value=True, key="atomicShopHideExpired")

scheduleRecords: list[dict] = []
for wk in classifiedWeeks:
    if selectedWeek != "All Weeks" and wk["label"] != selectedWeek:
        continue

    if selectedKind in ("All", "Daily Deals"):
        for rawDeal in wk.get("daily_offers") or []:
            deal = classifyDailyDealWindow(rawDeal, nowUTC=nowUTC)
            if hideExpired and deal["state"] == "expired":
                continue
            if dealsOnly and not (deal.get("is_free") or deal.get("is_discounted")):
                continue
            if fo1stOnly and not deal.get("is_fallout_1st"):
                continue
            if shopSearch and shopSearch.strip().lower() not in deal["name"].lower():
                continue

            statusText = {
                "active": f"🟢 Live Today ({deal['countdownText']} left)",
                "upcoming": f"⏳ {deal['countdownText']}",
                "expired": "Ended",
            }.get(deal["state"], "N/A")
            scheduleRecords.append(
                {
                    "_sortDate": deal.get("available_date") or wk["start_date"],
                    "_priority": 0 if deal["state"] == "active" else (1 if deal["state"] == "upcoming" else 2),
                    "Date / Week": deal.get("available_label") or wk["label"],
                    "Type": "Daily Deal",
                    "Item": _buildWikiSearchURL(deal["name"]),
                    "Price": _formatAtomsDisplay(deal),
                    "Fallout 1st": "Yes" if deal.get("is_fallout_1st") else "N/A",
                    "Status": statusText,
                }
            )

    if selectedKind in ("All", "Featured Offers"):
        for feat in wk.get("featured_items") or []:
            if hideExpired and wk["state"] == "expired":
                continue
            if dealsOnly and not (feat.get("is_free") or feat.get("is_discounted")):
                continue
            if fo1stOnly and not feat.get("is_fallout_1st"):
                continue
            if shopSearch and shopSearch.strip().lower() not in feat["name"].lower():
                continue

            statusText = {
                "active": f"🟢 Active Week ({wk['countdownText']} left)",
                "upcoming": f"⏳ Starts in {wk['countdownText']}",
                "expired": "Ended",
            }.get(wk["state"], "N/A")
            scheduleRecords.append(
                {
                    "_sortDate": wk["start_date"],
                    "_priority": 0 if wk["state"] == "active" else (1 if wk["state"] == "upcoming" else 2),
                    "Date / Week": wk["label"],
                    "Type": "Featured",
                    "Item": _buildWikiSearchURL(feat["name"]),
                    "Price": _formatAtomsDisplay(feat),
                    "Fallout 1st": "Yes" if feat.get("is_fallout_1st") else "N/A",
                    "Status": statusText,
                }
            )

if not scheduleRecords:
    st.info("No Atomic Shop items match your current filters.")
else:
    scheduleDF = pd.DataFrame(scheduleRecords).sort_values(
        ["_priority", "_sortDate", "Type"],
        ascending=[True, True, True],
    )
    st.caption(f"Showing **{len(scheduleDF):,}** matching schedule entries.")
    st.dataframe(
        scheduleDF[["Date / Week", "Type", "Item", "Price", "Fallout 1st", "Status"]],
        width="stretch",
        hide_index=True,
        column_config={
            "Item": st.column_config.LinkColumn("Item", display_text=r"#(.+)$"),
        },
    )
