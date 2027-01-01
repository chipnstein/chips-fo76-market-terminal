"""
Floating dismissible Page Guide pill & per-page client-side Spotlight Coachmark Tour.

Uses a zero-dependency native Streamlit v2 JS component mounted directly on the
main document DOM so the floating pill follows scroll smoothly (bottom-right on
desktop, centered bottom on mobile) and steps through the current page's controls
entirely client-side (zero cross-page switches or Streamlit reruns while stepping).
"""

import streamlit as st

from dashboard.auth import (
    dismissQuickGuide,
    hasAcknowledgedCookies,
    hasDismissedQuickGuide,
)
from dashboard.icons import getIconSVG

# Per-page spotlight guides keyed by Streamlit st.Page url_path.
# Each step targets live DOM selectors on the already-loaded page so mobile
# browsers never fight cross-page navigation delays or layout shifts.
quickGuideByPage: dict[str, dict] = {
    "": {
        "pageTitle": "Trading",
        "steps": [
            {
                "id": "globalHeader",
                "selectors": [
                    ".st-key-globalHeaderCard",
                    ".st-key-globalHeaderEventRow",
                    "header[data-testid='stHeader']",
                ],
                "title": "Live Wasteland Utility Bar",
                "body": (
                    "Up top on every page you have this week's Nuke Codes, Minerva's current spot & countdown, "
                    "active Fallout 76 events, and any server maintenance banners when something is going on."
                ),
                "note": (
                    "Note: Maintenance banners are updated manually by site staff, "
                    "so check Bethesda Status under Info -> Server Status for real-time server uptime."
                ),
            },
            {
                "id": "tradingPlatform",
                "selectors": [
                    ".st-key-tradingPlatformSelector",
                    ".m76-page-heading",
                ],
                "title": "Switch Platform (PC / PS / XB)",
                "body": (
                    "Pick your platform to view live 90-day market analytics aggregated from public r/Market76 trade posts. "
                    "Console volume often looks higher than PC because PC traders lean heavier on Discord."
                ),
                "note": "",
            },
            {
                "id": "tradingSearchFilters",
                "selectors": [
                    ".st-key-filter_search",
                    ".st-key-tradingFiltersExpander",
                    ".m76-page-heading",
                ],
                "title": "Live Search, Outlier Protection & Trends",
                "body": (
                    "Type any item name to filter live without pressing Enter. Open Filters to narrow by currency, "
                    "time window, Completed Only trades, or toggle IQR Outlier Filtering, then explore the Market Summary, "
                    "Daily Median Trend chart, and Recent Listings below."
                ),
                "note": "",
            },
        ],
    },
    "stash": {
        "pageTitle": "My Stash",
        "steps": [
            {
                "id": "stashPlatformSync",
                "selectors": [
                    ".st-key-stashPlatformSeg",
                    ".m76-page-heading",
                ],
                "title": "Private Multi-Character Stash",
                "body": (
                    "Organize your Fallout 76 gear across PC, PlayStation, and Xbox with up to 3 accounts and 5 characters "
                    "per platform. Without signing in, everything stays 100% local in your browser (with JSON backup/restore), "
                    "or sign in with Discord to sync privately across devices."
                ),
                "note": "Your private stash is never visible to other users and never mixes into public Trading analytics.",
            },
            {
                "id": "stashInventoryTab",
                "selectors": [
                    ".st-key-stashMainTabsWrap [data-testid='stTab']:nth-of-type(1)",
                    ".st-key-stashMainTabsWrap",
                ],
                "title": "Inventory, Market Estimates & WTS Export",
                "body": (
                    "Every item pulls read-only 90-day Median and Max market estimates plus Potential Value Totals. "
                    "Set your own asking price (0-40,000) with the single-click Leaders/Caps toggle, select items, "
                    "and hit Export WTS for ready-to-paste Discord or Reddit trade lists."
                ),
                "note": "",
            },
            {
                "id": "stashTrackerTab",
                "selectors": [
                    ".st-key-stashMainTabsWrap [data-testid='stTab']:nth-of-type(2)",
                    ".st-key-stashMainTabsWrap",
                ],
                "title": "Linked Trade Tracker & Reddit Auto-Match",
                "body": (
                    "Marking an item sold automatically updates your Inventory stock and logs your profit. "
                    "You can also enable opt-in Reddit Auto-Match with your Reddit username to pull in completed "
                    "r/Market76 trades automatically."
                ),
                "note": "",
            },
            {
                "id": "stashImportTab",
                "selectors": [
                    ".st-key-stashMainTabsWrap [data-testid='stTab']:nth-of-type(3)",
                    ".st-key-stashMainTabsWrap",
                ],
                "title": "Fast Import (PC Mod & Screenshot OCR Beta)",
                "body": (
                    "PC players using inventory mods like Invent-O-Matic-Stash can upload JSON, CSV, or INI exports "
                    "to review and import in bulk. Console and PC players can also upload screenshots or TV photos with "
                    "Screenshot OCR (Beta), tune the crop preview, and confirm detected items."
                ),
                "note": "OCR screenshots are processed strictly in memory (RAM) and immediately discarded.",
            },
        ],
    },
    "minerva": {
        "pageTitle": "Minerva",
        "steps": [
            {
                "id": "minervaStatus",
                "selectors": [
                    ".st-key-btnMinervaViewOnMap",
                    ".m76-page-heading",
                ],
                "title": "Live Schedule & Map Deep-Link",
                "body": (
                    "See whether Minerva is active right now or when she arrives next across her 210-day rotation "
                    "(including Big Sales). Click View on Map to jump straight to her exact camp location on the Appalachia Map, "
                    "or expand the Upcoming Schedule to plan your next 6 visits."
                ),
                "note": "",
            },
            {
                "id": "minervaSearch",
                "selectors": [
                    ".st-key-minervaItemSearch",
                    ".st-key-minervaScopeSelect",
                    ".m76-page-heading",
                ],
                "title": "Search All 24 Lists & Bullion Prices",
                "body": (
                    "Search any Gold Bullion plan to see its exact cost, direct Fallout Wiki link, and the soonest date "
                    "and location Minerva will carry it. Filter by Current/Next Sale, All 24 Lists, specific list numbers, "
                    "or sort by price."
                ),
                "note": "",
            },
        ],
    },
    "events": {
        "pageTitle": "Events",
        "steps": [
            {
                "id": "eventsOverview",
                "selectors": [
                    ".m76-page-heading",
                    ".st-key-eventsMonthScope",
                ],
                "title": "Active Season & Live Event Countdowns",
                "body": (
                    "Track the current Fallout 76 Season alongside what is active in-game right now and what starts next "
                    "(Double XP, Scrip Surplus, Mutated Events, and seasonal drops), all synced to 12:00 PM ET reset windows."
                ),
                "note": "",
            },
            {
                "id": "eventsCalendar",
                "selectors": [
                    ".st-key-eventsMonthScope",
                    ".st-key-eventsFiltersExpander",
                    ".m76-page-heading",
                ],
                "title": "Filter Months & Download .ics Reminders",
                "body": (
                    "Switch between All Upcoming or individual synced months, filter by event type, and click the .ics "
                    "button on any event card to add a reminder straight to your personal calendar."
                ),
                "note": "",
            },
        ],
    },
    "atomic-shop": {
        "pageTitle": "Atomic Shop",
        "steps": [
            {
                "id": "atomicShopDeals",
                "selectors": [
                    ".m76-page-heading",
                    ".st-key-atomicShopSearch",
                ],
                "title": "Today's Daily Deal & Active Discounts",
                "body": (
                    "The top of the page highlights what is free or discounted right now, including Today's 50%-Off Daily Deal, "
                    "Tomorrow's preview with live 12:00 PM ET countdowns, Monthly Free Claims, and Featured Bundles."
                ),
                "note": "",
            },
            {
                "id": "atomicShopFilters",
                "selectors": [
                    ".st-key-atomicShopSearch",
                    ".st-key-atomicShopFiltersExpander",
                    ".m76-page-heading",
                ],
                "title": "Search & Browse the Full Month Schedule",
                "body": (
                    "Search any bundle, camp item, or outfit across the full monthly Bethesda schedule. Open Filters to narrow "
                    "by week, Free & Discounted offers, or Fallout 1st items, with direct Fallout Wiki and Nuka Knights gallery links."
                ),
                "note": "",
            },
        ],
    },
    "challenges": {
        "pageTitle": "Challenges",
        "steps": [
            {
                "id": "challengesToggle",
                "selectors": [
                    ".st-key-chalActiveBucketSeg",
                    ".st-key-chalHideDoneToggle",
                    ".m76-page-heading",
                ],
                "title": "Daily & Weekly Auto-Resetting Checklist",
                "body": (
                    "Switch between Daily and Weekly S.C.O.R.E. Challenges and tick off tasks as you finish them. "
                    "Your checklist ticks stay saved locally in your browser and automatically reset at 12:00 PM ET."
                ),
                "note": "Tip: Flip Hide Completed to keep only your remaining tasks visible.",
            },
            {
                "id": "challengesMap",
                "selectors": [
                    ".st-key-btnChalOpenFullMap",
                    ".st-key-t76ChallengesEmbeddedMap",
                    ".m76-page-heading",
                ],
                "title": "Smart Target Pins & Embedded Spawn Map",
                "body": (
                    "Click the Map button on any mappable challenge to highlight its exact spawn circles live on the "
                    "Appalachia map, use Top Farming Spots to zoom straight to high-density locations, or click Full Map "
                    "to explore with extra filters."
                ),
                "note": "",
            },
            {
                "id": "challengesLifetime",
                "selectors": [
                    ".st-key-chalPageMode",
                    ".m76-page-heading",
                ],
                "title": "Lifetime Challenges & Scouts Tracker",
                "body": (
                    "Switch to Lifetime Tracker to upload Terminal76_Challenges.json from the PC xScal plugin, track "
                    "remaining Atoms and Tadpole/Possum Scout Badges, follow step-by-step guides, and pin targets right "
                    "on the Appalachia Map. Stays local in Guest Mode or syncs privately with Discord."
                ),
                "note": "",
            },
        ],
    },
    "map": {
        "pageTitle": "Appalachia Map",
        "steps": [
            {
                "id": "mapSearchCat",
                "selectors": [
                    ".st-key-mapSearchInput",
                    ".st-key-mapCategorySelect",
                    ".m76-page-heading",
                ],
                "title": "Search Spawns, Scrap, Enemies & POIs",
                "body": (
                    "Type any enemy, flora, collectible, junk/scrap item, or fast-travel location, or filter by Category "
                    "(including Locations / POIs to locate Minerva's camps and named map landmarks)."
                ),
                "note": "",
            },
            {
                "id": "mapTargetFilters",
                "selectors": [
                    ".st-key-mapTargetEntityPicker",
                    ".st-key-mapPickedLocationLabel",
                    ".st-key-mapGuaranteedToggle",
                    ".m76-page-heading",
                ],
                "title": "Guaranteed Spawns, Interiors & Top Spots",
                "body": (
                    "Choose a matched target to display its spawn clusters on the Burning Springs map. Toggle Guaranteed Only "
                    "for 100% fixed spawns, include or hide door-linked interiors (like West Tek), and click any Top Farming Spot "
                    "below to pan and zoom right onto it."
                ),
                "note": "",
            },
        ],
    },
    "builds": {
        "pageTitle": "Builds Generator",
        "steps": [
            {
                "id": "buildsConfigForm",
                "selectors": [
                    ".st-key-bld_config_form",
                    ".m76-page-heading",
                ],
                "title": "Configure & Generate Your Build (BETA)",
                "body": (
                    "Pick your playstyle options below and click Generate Build to compute a complete 2026 loadout "
                    "with exact 56-point base S.P.E.C.I.A.L., 6 Legendary Perks, 1*-4* weapon & armor mods, mutations, "
                    "and consumables, plus a copyable Discord build sheet."
                ),
                "note": "Use Clear anytime to reset back to a blank configurator.",
            },
            {
                "id": "buildsRaceOpt",
                "selectors": [
                    ".st-key-bld_raceProfile",
                    ".st-key-bld_optimizationMode",
                    ".st-key-bld_config_form",
                ],
                "title": "Race, Optimization Mode & Armor",
                "body": (
                    "Choose Human (Full or Low Health) or Ghoul (High-Feral or 0%-Feral Melee), switch between "
                    "General Well-Optimized and Min/Max (with 15+5=20 stat overflow), and pick Regular Armor, Power Armor, "
                    "or a specific armor set."
                ),
                "note": "",
            },
            {
                "id": "buildsWeaponsPresets",
                "selectors": [
                    ".st-key-bld_weapons",
                    ".st-key-bld_damageFocus",
                    ".st-key-bld_config_form",
                ],
                "title": "Weapons, QoL Staples & Veteran Examples",
                "body": (
                    "Pick up to 3 specific weapons or leave it empty to auto-pick Best-in-Slot gear by damage type and class. "
                    "You can also force-keep or drop QoL staples, or expand Veteran Examples below the form for 1-click starters."
                ),
                "note": "",
            },
        ],
    },
    "kitchen": {
        "pageTitle": "Wasteland Kitchen",
        "steps": [
            {
                "id": "kitchenDiet",
                "selectors": [
                    ".st-key-kit_diet_mode",
                    ".st-key-kit_sin_toggle",
                    ".m76-page-heading",
                ],
                "title": "Live Diet & Strange in Numbers Scaling",
                "body": (
                    "Choose Herbivore (2x), Carnivore (2x), or Base (1x) and toggle Strange in Numbers (2.5x) to scale "
                    "every buff value live and automatically hide opposite-diet recipes you cannot benefit from."
                ),
                "note": "",
            },
            {
                "id": "kitchenFilters",
                "selectors": [
                    ".st-key-kit_buff_cat",
                    ".st-key-kit_search_q",
                    ".m76-page-heading",
                ],
                "title": "Filter by Buff Category or Ingredient",
                "body": (
                    "Narrow down by 15 buff categories (Bonus XP, AP Regen, Crit Damage, Carry Weight, SPECIAL stats, "
                    "and more) or search by recipe or ingredient name. Toggle Featured Meta Recipes off to browse all 159 recipes."
                ),
                "note": "",
            },
            {
                "id": "kitchenTreeMap",
                "selectors": [
                    ".st-key-kit_selected_recipe_key",
                    ".st-key-kit_craft_qty",
                    ".m76-page-heading",
                ],
                "title": "Crafting Trees, Shopping List & Spawn Map",
                "body": (
                    "Pick a recipe and adjust Craft Qty to scale both the multi-step crafting tree and the flattened "
                    "Total Base Ingredients shopping list. Click Show on Map next to any mapped ingredient to highlight "
                    "its farming spots on the embedded Appalachia map."
                ),
                "note": "",
            },
        ],
    },
    "_default": {
        "pageTitle": "Terminal76",
        "steps": [
            {
                "id": "defaultHeader",
                "selectors": [
                    ".st-key-globalHeaderCard",
                    "header[data-testid='stHeader']",
                ],
                "title": "Live Wasteland Utility Bar",
                "body": (
                    "Up top on every page you have weekly Nuke Codes, Minerva's live location and countdown, "
                    "active Community Events, and any site-wide maintenance notices."
                ),
                "note": "",
            },
            {
                "id": "defaultFooter",
                "selectors": [
                    ".st-key-globalFooterBar",
                    "header[data-testid='stHeader']",
                ],
                "title": "Per-Page Guides, Themes & Support",
                "body": (
                    "Every main tool on Terminal76.trade has its own tailored Page Guide. If you dismiss the floating "
                    "Page Guide pill, you can re-open the guide for whichever page you are viewing right here in the footer."
                ),
                "note": "",
            },
        ],
    },
}


def getPageGuideConfig(currentPageURLPath: str | None) -> tuple[str, dict]:
    """Resolves the normalized page key and per-page guide config for the active route."""
    normKey = str(currentPageURLPath or "").strip().strip("/").lower()
    if normKey in quickGuideByPage:
        return normKey, quickGuideByPage[normKey]
    return "_default", quickGuideByPage["_default"]


quickGuideOverlayJS = r"""
export default function(component) {
    const { data, setTriggerValue } = component;
    if (!data) return;

    const rootID = "t76-quick-guide-root";
    const styleID = "t76-quick-guide-styles";

    // Inject scoped styles once on document.head using active --m76-* theme tokens
    if (!document.getElementById(styleID)) {
        const stEl = document.createElement("style");
        stEl.id = styleID;
        stEl.textContent = `
            #t76-quick-guide-pill-wrap {
                position: fixed;
                bottom: 1.25rem;
                right: 1.4rem;
                z-index: 980;
                font-family: inherit;
            }
            @media (max-width: 768px) {
                #t76-quick-guide-pill-wrap {
                    left: 50%;
                    right: auto;
                    bottom: 0.85rem;
                    transform: translateX(-50%);
                }
            }
            .t76-guide-pill {
                display: inline-flex;
                align-items: center;
                border-radius: 999px;
                overflow: hidden;
                background: linear-gradient(180deg, var(--m76-surface-alt, #192634) 0%, var(--m76-surface, #141e29) 100%);
                border: 1px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.52), 0 0 14px var(--m76-accent-glow, rgba(242, 193, 78, 0.24));
                color: var(--m76-text, #e6edf3);
                font-size: 0.86rem;
                font-weight: 700;
                line-height: 1;
                transition: transform 0.14s ease, box-shadow 0.16s ease;
            }
            .t76-guide-pill:hover {
                transform: translateY(-1px);
                box-shadow: 0 12px 32px rgba(0, 0, 0, 0.62), 0 0 18px var(--m76-accent-glow, rgba(242, 193, 78, 0.36));
            }
            .t76-guide-pill-open {
                display: inline-flex;
                align-items: center;
                gap: 0.45rem;
                padding: 0.56rem 0.78rem 0.56rem 0.85rem;
                background: transparent;
                border: none;
                color: inherit;
                font: inherit;
                cursor: pointer;
                white-space: nowrap;
            }
            .t76-guide-pill-open:hover {
                color: var(--m76-accent-hover, #ffd166);
            }
            .t76-guide-pill-close {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                padding: 0.56rem 0.72rem;
                background: transparent;
                border: none;
                border-left: 1px solid var(--m76-border, #243447);
                color: var(--m76-muted, #94a7bc);
                font-size: 0.82rem;
                font-weight: 700;
                cursor: pointer;
            }
            .t76-guide-pill-close:hover {
                color: var(--m76-text, #e6edf3);
                background: rgba(255, 255, 255, 0.08);
            }
            #t76-guide-click-shield {
                position: fixed;
                inset: 0;
                z-index: 99985;
                background: transparent;
            }
            #t76-guide-spotlight-ring {
                position: fixed;
                z-index: 99988;
                border-radius: 12px;
                border: 2px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 0 0 9999px rgba(5, 9, 15, 0.76), 0 0 24px var(--m76-accent-glow, rgba(242, 193, 78, 0.4));
                pointer-events: none;
                transition: top 0.2s cubic-bezier(0.22, 1, 0.36, 1),
                            left 0.2s cubic-bezier(0.22, 1, 0.36, 1),
                            width 0.2s cubic-bezier(0.22, 1, 0.36, 1),
                            height 0.2s cubic-bezier(0.22, 1, 0.36, 1);
            }
            #t76-guide-backdrop-fallback {
                position: fixed;
                inset: 0;
                z-index: 99987;
                background: rgba(5, 9, 15, 0.76);
            }
            #t76-guide-popover {
                position: fixed;
                z-index: 99995;
                width: min(23.5rem, calc(100vw - 1.5rem));
                max-height: calc(100vh - 1.5rem);
                overflow-y: auto;
                border-radius: 14px;
                padding: 1rem 1.05rem 0.95rem 1.05rem;
                background: linear-gradient(180deg, var(--m76-dialog-top, #162230) 0%, var(--m76-dialog-bottom, #101924) 100%);
                border: 1px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 20px 50px rgba(0, 0, 0, 0.68), 0 0 20px var(--m76-accent-glow, rgba(242, 193, 78, 0.16));
                color: var(--m76-text, #e6edf3);
                font-size: 0.87rem;
                line-height: 1.5;
                transition: top 0.2s cubic-bezier(0.22, 1, 0.36, 1),
                            left 0.2s cubic-bezier(0.22, 1, 0.36, 1);
            }
            .t76-guide-pop-hdr {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
                margin-bottom: 0.55rem;
            }
            .t76-guide-badge {
                display: inline-block;
                padding: 0.18rem 0.62rem;
                border-radius: 999px;
                background: var(--m76-accent-soft-bg, rgba(242, 193, 78, 0.14));
                border: 1px solid var(--m76-accent-soft-border, rgba(242, 193, 78, 0.42));
                color: var(--m76-accent, #f2c14e);
                font-size: 0.74rem;
                font-weight: 700;
                letter-spacing: 0.03em;
            }
            .t76-guide-x {
                background: transparent;
                border: none;
                color: var(--m76-muted, #94a7bc);
                font-size: 1rem;
                line-height: 1;
                cursor: pointer;
                padding: 0.15rem 0.3rem;
                border-radius: 6px;
            }
            .t76-guide-x:hover {
                color: var(--m76-text, #e6edf3);
                background: rgba(255, 255, 255, 0.08);
            }
            .t76-guide-title {
                margin: 0 0 0.4rem 0;
                font-size: 1.02rem;
                font-weight: 800;
                color: var(--m76-text, #e6edf3);
            }
            .t76-guide-body {
                margin: 0;
                color: var(--m76-text, #e6edf3);
                opacity: 0.92;
                font-size: 0.85rem;
            }
            .t76-guide-note {
                margin: 0.65rem 0 0 0;
                padding: 0.45rem 0.65rem;
                border-radius: 8px;
                background: rgba(78, 168, 222, 0.13);
                border: 1px solid rgba(78, 168, 222, 0.38);
                color: var(--m76-link, #7ac9ff);
                font-size: 0.77rem;
                line-height: 1.4;
            }
            .t76-guide-footer {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
                margin-top: 0.85rem;
                padding-top: 0.68rem;
                border-top: 1px solid var(--m76-border, #243447);
            }
            .t76-guide-dots {
                display: inline-flex;
                align-items: center;
                gap: 0.32rem;
            }
            .t76-guide-dot {
                height: 0.38rem;
                width: 0.38rem;
                border-radius: 999px;
                background: var(--m76-border-hover, #3a5472);
                transition: all 0.2s ease;
            }
            .t76-guide-dot.active {
                width: 1.05rem;
                background: var(--m76-accent, #f2c14e);
            }
            .t76-guide-actions {
                display: inline-flex;
                align-items: center;
                gap: 0.42rem;
            }
            .t76-guide-btn-sec {
                padding: 0.36rem 0.68rem;
                border-radius: 8px;
                border: 1px solid var(--m76-border, #243447);
                background: var(--m76-surface, #141e29);
                color: var(--m76-text, #e6edf3);
                font-size: 0.8rem;
                font-weight: 600;
                cursor: pointer;
            }
            .t76-guide-btn-sec:hover:not(:disabled) {
                border-color: var(--m76-border-hover, #3a5472);
            }
            .t76-guide-btn-sec:disabled {
                opacity: 0.42;
                cursor: default;
            }
            .t76-guide-btn-pri {
                padding: 0.38rem 0.82rem;
                border-radius: 8px;
                border: 1px solid var(--m76-accent, #f2c14e);
                background: var(--m76-accent, #f2c14e);
                color: var(--m76-accent-ink, #0d141c);
                font-size: 0.8rem;
                font-weight: 800;
                cursor: pointer;
            }
            .t76-guide-btn-pri:hover {
                background: var(--m76-accent-hover, #ffd166);
            }
            /* Desktop & 2K readability scaling (matches site-wide >=1024px desktop scale) */
            @media (min-width: 1024px) {
                .t76-guide-pill {
                    font-size: 1.0rem;
                }
                .t76-guide-pill-open {
                    padding: 0.66rem 0.92rem 0.66rem 1.0rem;
                    gap: 0.52rem;
                }
                .t76-guide-pill-open svg {
                    width: 20px;
                    height: 20px;
                }
                .t76-guide-pill-close {
                    padding: 0.66rem 0.85rem;
                    font-size: 0.94rem;
                }
                #t76-guide-popover {
                    width: min(30.5rem, calc(100vw - 2rem));
                    padding: 1.25rem 1.35rem 1.15rem 1.35rem;
                }
                .t76-guide-badge {
                    font-size: 0.86rem;
                    padding: 0.22rem 0.72rem;
                }
                .t76-guide-x {
                    font-size: 1.18rem;
                }
                .t76-guide-title {
                    font-size: 1.24rem;
                    margin-bottom: 0.5rem;
                }
                .t76-guide-body {
                    font-size: 1.04rem;
                    line-height: 1.58;
                }
                .t76-guide-note {
                    font-size: 0.94rem;
                    padding: 0.58rem 0.8rem;
                    line-height: 1.48;
                }
                .t76-guide-footer {
                    margin-top: 1.05rem;
                    padding-top: 0.85rem;
                }
                .t76-guide-dot {
                    height: 0.46rem;
                    width: 0.46rem;
                }
                .t76-guide-dot.active {
                    width: 1.25rem;
                }
                .t76-guide-btn-sec,
                .t76-guide-btn-pri {
                    font-size: 0.95rem;
                    padding: 0.46rem 0.92rem;
                }
            }
        `;
        document.head.appendChild(stEl);
    }

    // Clear previous listeners/timers cleanly across Streamlit reruns
    if (window.__t76GuideCleanup) {
        try { window.__t76GuideCleanup(); } catch (_err) {}
        window.__t76GuideCleanup = null;
    }

    let rootEl = document.getElementById(rootID);
    if (!rootEl) {
        rootEl = document.createElement("div");
        rootEl.id = rootID;
        document.body.appendChild(rootEl);
    }

    const steps = Array.isArray(data.steps) ? data.steps : [];
    const pageKey = String(data.pageKey || "_default");
    const pageTitle = String(data.pageTitle || "Page");
    const showPillBase = Boolean(data.showPill);
    const guideIconSVG = String(data.guideIconSVG || "");
    const openNonce = Number(data.openNonce || 0);

    // Keep client-side state scoped to the active page so switching pages never leaves a stale overlay
    const state = window.__t76PageGuideState || {
        pageKey: "",
        tourActive: false,
        stepIdx: 0,
        lastOpenNonce: 0,
    };
    window.__t76PageGuideState = state;

    if (state.pageKey !== pageKey) {
        state.pageKey = pageKey;
        state.tourActive = false;
        state.stepIdx = 0;
    }

    // Handle explicit footer "Page Guide" button click (via incrementing openNonce)
    if (openNonce > 0 && openNonce !== state.lastOpenNonce) {
        state.lastOpenNonce = openNonce;
        state.tourActive = steps.length > 0;
        state.stepIdx = 0;
    }

    let activeOverlayCleanup = null;

    function clearOverlayListeners() {
        if (activeOverlayCleanup) {
            try { activeOverlayCleanup(); } catch (_err) {}
            activeOverlayCleanup = null;
        }
    }

    function emitDismiss() {
        const nonce = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        setTriggerValue("guideEvent", {
            nonce,
            action: "dismiss",
        });
    }

    function findTargetElement(selectors) {
        const selList = Array.isArray(selectors) ? selectors : [];
        for (const sel of selList) {
            try {
                const candidate = document.querySelector(sel);
                if (candidate) {
                    const r = candidate.getBoundingClientRect();
                    if (r.width > 4 && r.height > 4) return candidate;
                }
            } catch (_err) {}
        }
        return null;
    }

    function render() {
        clearOverlayListeners();
        rootEl.innerHTML = "";

        // 1. Floating Page Guide Pill (shown when tour is closed and not globally dismissed)
        if (!state.tourActive) {
            if (!showPillBase || steps.length === 0) {
                return;
            }
            const pillWrap = document.createElement("div");
            pillWrap.id = "t76-quick-guide-pill-wrap";
            pillWrap.innerHTML = `
                <div class="t76-guide-pill">
                    <button type="button" class="t76-guide-pill-open" id="t76BtnPillOpen">
                        ${guideIconSVG}
                        <span>Page Guide</span>
                    </button>
                    <button type="button" class="t76-guide-pill-close" id="t76BtnPillDismiss" title="Dismiss Page Guide" aria-label="Dismiss Page Guide">✕</button>
                </div>
            `;
            rootEl.appendChild(pillWrap);

            // Instant 100% client-side open (zero Streamlit server round-trip)
            pillWrap.querySelector("#t76BtnPillOpen").onclick = () => {
                state.tourActive = true;
                state.stepIdx = 0;
                render();
            };
            pillWrap.querySelector("#t76BtnPillDismiss").onclick = () => {
                state.tourActive = false;
                rootEl.innerHTML = "";
                emitDismiss();
            };
            return;
        }

        // 2. Active Per-Page Spotlight Overlay + Popover
        const safeIdx = Math.max(0, Math.min(steps.length - 1, Number(state.stepIdx || 0)));
        state.stepIdx = safeIdx;
        const step = steps[safeIdx];
        const totalSteps = steps.length;

        const clickShield = document.createElement("div");
        clickShield.id = "t76-guide-click-shield";
        rootEl.appendChild(clickShield);

        const fallbackBackdrop = document.createElement("div");
        fallbackBackdrop.id = "t76-guide-backdrop-fallback";
        fallbackBackdrop.style.display = "none";
        rootEl.appendChild(fallbackBackdrop);

        const ringEl = document.createElement("div");
        ringEl.id = "t76-guide-spotlight-ring";
        ringEl.style.display = "none";
        rootEl.appendChild(ringEl);

        const popEl = document.createElement("div");
        popEl.id = "t76-guide-popover";
        const dotsHTML = Array.from({ length: totalSteps }, (_, idx) =>
            `<span class="t76-guide-dot ${idx === safeIdx ? "active" : ""}"></span>`
        ).join("");
        const noteHTML = step.note
            ? `<p class="t76-guide-note" id="t76GuideNote"></p>`
            : "";

        popEl.innerHTML = `
            <div class="t76-guide-pop-hdr">
                <span class="t76-guide-badge" id="t76GuideBadge"></span>
                <button type="button" class="t76-guide-x" id="t76GuideClose" title="Close Page Guide" aria-label="Close">✕</button>
            </div>
            <h3 class="t76-guide-title" id="t76GuideTitle"></h3>
            <p class="t76-guide-body" id="t76GuideBody"></p>
            ${noteHTML}
            <div class="t76-guide-footer">
                <div class="t76-guide-dots">${dotsHTML}</div>
                <div class="t76-guide-actions">
                    <button type="button" class="t76-guide-btn-sec" id="t76GuideBack" ${safeIdx === 0 ? "disabled" : ""}>← Back</button>
                    <button type="button" class="t76-guide-btn-pri" id="t76GuideNext">${safeIdx === totalSteps - 1 ? "Done ✓" : "Next →"}</button>
                </div>
            </div>
        `;
        popEl.querySelector("#t76GuideBadge").textContent = `${pageTitle} • Step ${safeIdx + 1} of ${totalSteps}`;
        popEl.querySelector("#t76GuideTitle").textContent = step.title || "";
        popEl.querySelector("#t76GuideBody").textContent = step.body || "";
        if (step.note) {
            popEl.querySelector("#t76GuideNote").textContent = step.note;
        }
        rootEl.appendChild(popEl);

        const closeTour = () => {
            state.tourActive = false;
            render();
        };

        popEl.querySelector("#t76GuideClose").onclick = closeTour;
        popEl.querySelector("#t76GuideBack").onclick = () => {
            if (safeIdx > 0) {
                state.stepIdx = safeIdx - 1;
                render();
            }
        };
        popEl.querySelector("#t76GuideNext").onclick = () => {
            if (safeIdx < totalSteps - 1) {
                state.stepIdx = safeIdx + 1;
                render();
            } else {
                closeTour();
            }
        };

        const onKeyDown = (ev) => {
            if (ev.key === "Escape") closeTour();
        };
        window.addEventListener("keydown", onKeyDown);

        let didAutoScroll = false;
        let observedTarget = null;
        let targetResizeObserver = null;

        function updatePosition() {
            const vw = window.innerWidth;
            const vh = window.innerHeight;
            const popRect = popEl.getBoundingClientRect();
            const popW = popRect.width || Math.min(376, vw - 24);
            const popH = Math.min(popRect.height || 220, vh - 24);

            const targetEl = findTargetElement(step.selectors);
            if (!targetEl) {
                ringEl.style.display = "none";
                fallbackBackdrop.style.display = "block";
                popEl.style.top = `${Math.max(12, Math.round((vh - popH) / 2))}px`;
                popEl.style.left = `${Math.max(12, Math.round((vw - popW) / 2))}px`;
                return;
            }

            if (observedTarget !== targetEl) {
                if (targetResizeObserver) targetResizeObserver.disconnect();
                observedTarget = targetEl;
                if (typeof ResizeObserver !== "undefined") {
                    targetResizeObserver = new ResizeObserver(() => updatePosition());
                    targetResizeObserver.observe(targetEl);
                }
            }

            const rect = targetEl.getBoundingClientRect();
            const topSafe = 76;
            const botSafe = vh - 76;
            if (!didAutoScroll && (rect.top < topSafe || rect.bottom > botSafe)) {
                didAutoScroll = true;
                try {
                    targetEl.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
                } catch (_err) {}
            }

            // Clamp spotlight bounds cleanly inside the visible viewport (critical on narrow mobile screens)
            const pad = 6;
            const rawTop = rect.top - pad;
            const rawLeft = rect.left - pad;
            const rTop = Math.max(8, Math.min(vh - 36, rawTop));
            const rLeft = Math.max(8, Math.min(vw - 36, rawLeft));
            const maxW = vw - rLeft - 8;
            const maxH = Math.min(vh * 0.48, vh - rTop - 8);
            const rWidth = Math.max(24, Math.min(maxW, rect.width + pad * 2));
            const rHeight = Math.max(24, Math.min(maxH, rect.height + pad * 2));

            fallbackBackdrop.style.display = "none";
            ringEl.style.display = "block";
            ringEl.style.top = `${Math.round(rTop)}px`;
            ringEl.style.left = `${Math.round(rLeft)}px`;
            ringEl.style.width = `${Math.round(rWidth)}px`;
            ringEl.style.height = `${Math.round(rHeight)}px`;

            const gap = 12;
            const spaceBelow = vh - (rTop + rHeight) - 12;
            const spaceAbove = rTop - 12;
            let pTop;
            if (spaceBelow >= popH + gap) {
                pTop = rTop + rHeight + gap;
            } else if (spaceAbove >= popH + gap) {
                pTop = rTop - popH - gap;
            } else if (spaceBelow >= spaceAbove) {
                pTop = Math.max(12, Math.min(vh - popH - 12, rTop + rHeight + gap));
            } else {
                pTop = Math.max(12, rTop - popH - gap);
            }

            let pLeft = vw <= 768 ? Math.round((vw - popW) / 2) : rLeft;
            if (pLeft + popW > vw - 12) {
                pLeft = vw - popW - 12;
            }
            pLeft = Math.max(12, pLeft);

            popEl.style.top = `${Math.round(pTop)}px`;
            popEl.style.left = `${Math.round(pLeft)}px`;
        }

        // Track smooth-scroll settling so spotlight lands dead-on even on slower mobile CPUs
        let settleTicks = 0;
        const settleTimer = window.setInterval(() => {
            settleTicks += 1;
            updatePosition();
            if (settleTicks >= 10) {
                window.clearInterval(settleTimer);
            }
        }, 80);

        const onViewportChange = () => updatePosition();
        window.addEventListener("resize", onViewportChange, { passive: true });
        window.addEventListener("orientationchange", onViewportChange, { passive: true });
        window.addEventListener("scroll", onViewportChange, { passive: true, capture: true });
        requestAnimationFrame(() => updatePosition());

        activeOverlayCleanup = () => {
            window.clearInterval(settleTimer);
            if (targetResizeObserver) targetResizeObserver.disconnect();
            window.removeEventListener("keydown", onKeyDown);
            window.removeEventListener("resize", onViewportChange);
            window.removeEventListener("orientationchange", onViewportChange);
            window.removeEventListener("scroll", onViewportChange, { capture: true });
        };
    }

    render();

    window.__t76GuideCleanup = () => {
        clearOverlayListeners();
    };
}
"""

quickGuideOverlayComponent = st.components.v2.component(
    "terminal76_quick_guide",
    js=quickGuideOverlayJS,
)


def openQuickGuideTour() -> None:
    """Signals the client-side Page Guide overlay to open for the currently loaded page."""
    nextNonce = int(st.session_state.get("quickGuideOpenNonce", 0)) + 1
    st.session_state["quickGuideOpenNonce"] = nextNonce
    st.rerun()


def renderQuickGuideOverlay(
    currentPageURLPath: str,
    themeKey: str | None = None,
) -> None:
    """
    Mounts the floating Page Guide pill & client-side Spotlight Coachmark Tour inside a
    permanent container so every page gets its own tailored guide with zero cross-page lag.
    """
    pageKey, pageCfg = getPageGuideConfig(currentPageURLPath)
    guideSteps = pageCfg.get("steps") or []
    showPill = (not hasDismissedQuickGuide()) and bool(guideSteps)
    openNonce = int(st.session_state.get("quickGuideOpenNonce", 0))

    payloadData = {
        "pageKey": pageKey,
        "pageTitle": pageCfg.get("pageTitle") or "Page",
        "showPill": showPill,
        "openNonce": openNonce,
        "steps": guideSteps,
        "guideIconSVG": getIconSVG("guide", size=17, themeKey=themeKey) if showPill else "",
    }

    with st.container(key="t76QuickGuideSlot"):
        compRes = quickGuideOverlayComponent(
            data=payloadData,
            key="t76QuickGuideBridge",
            on_guideEvent_change=lambda: None,
        )

    eventVal = getattr(compRes, "guideEvent", None) if compRes else None
    if not isinstance(eventVal, dict):
        return
    eventNonce = str(eventVal.get("nonce") or "")
    if not eventNonce or eventNonce == st.session_state.get("quickGuideLastEventNonce"):
        return
    st.session_state["quickGuideLastEventNonce"] = eventNonce

    actionName = str(eventVal.get("action") or "")
    if actionName == "dismiss":
        if not hasAcknowledgedCookies():
            # Trigger the Essential Cookie Notice before saving the site-wide dismissal cookie
            st.session_state["pendingGuideDismissCookiePrompt"] = True
            st.rerun()
        else:
            dismissQuickGuide()
            st.toast("Page Guide dismissed. Re-open it for any page anytime from the footer!")
            st.rerun()
