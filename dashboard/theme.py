import hashlib
from html import escape
import json
from pathlib import Path
import streamlit as st

from dashboard.icons import buildIconDataURI, getIconSVG

rootDir = Path(__file__).resolve().parent.parent
seasonsCacheFile = rootDir / "data" / "seasons_calendar.json"
themesStaticDir = rootDir / "dashboard" / "static" / "themes"
allStaticThemeKeys: tuple[str, ...] = ("vaultTec", "pipBoy", "wasteland", "seasonal")

# Modular theme registry driven by CSS custom properties (--m76-*).
# Base themes are permanently selectable; seasonal themes are cataloged by Season number
# so expired seasons stay archived (inactive) for future reuse while the 'seasonal' slot
# automatically displays the active Fallout 76 Season.
defaultThemeKey = "vaultTec"

themeRegistry: dict[str, dict[str, str]] = {
    "vaultTec": {
        "label": "Modern Vault-Tec",
        "tagline": "Sleek Vault navy, steel blueprint grid, and Vault-Tec Gold accents.",
        "bgBase": "#0d141c",
        "surface": "#141e29",
        "surfaceAlt": "#192634",
        "surfaceHover": "#1f3042",
        "border": "#243447",
        "borderHover": "#3a5472",
        "textMain": "#e6edf3",
        "textMuted": "#94a7bc",
        "accent": "#f2c14e",
        "accentHover": "#ffd166",
        "accentInk": "#0d141c",
        "accentSoftBg": "rgba(242, 193, 78, 0.12)",
        "accentSoftBorder": "rgba(242, 193, 78, 0.30)",
        "accentGlow": "rgba(242, 193, 78, 0.28)",
        "codeText": "#f6d57a",
        "headerBg": "rgba(13, 20, 28, 0.94)",
        "cardBgTop": "rgba(20, 30, 41, 0.96)",
        "cardBgBottom": "rgba(16, 25, 35, 0.96)",
        "metricBottom": "#111a24",
        "expanderBg": "rgba(20, 30, 41, 0.72)",
        "dialogBgTop": "#162230",
        "dialogBgBottom": "#101924",
        "navHoverBg": "rgba(242, 193, 78, 0.06)",
        "navHoverBorder": "rgba(242, 193, 78, 0.45)",
        "wtsColor": "#38d975",
        "wtbColor": "#4ea8de",
        "linkColor": "#6ec1f7",
        "gridLine": "rgba(78, 168, 222, 0.045)",
        "glowPrimary": "rgba(78, 168, 222, 0.10)",
        "glowAccent": "rgba(242, 193, 78, 0.06)",
        "logoFilter": "none",
        "extraCSS": "",
    },
    "pipBoy": {
        "label": "Classic Pip-Boy CRT",
        "tagline": "Retro RobCo phosphor emerald, subtle CRT scanlines, and glowing terminal borders.",
        "bgBase": "#07100a",
        "surface": "#0c1911",
        "surfaceAlt": "#112418",
        "surfaceHover": "#173322",
        "border": "#1d422a",
        "borderHover": "#327a4b",
        "textMain": "#d7fbe3",
        "textMuted": "#76b38b",
        "accent": "#38e878",
        "accentHover": "#66ff9c",
        "accentInk": "#051109",
        "accentSoftBg": "rgba(56, 232, 120, 0.13)",
        "accentSoftBorder": "rgba(56, 232, 120, 0.36)",
        "accentGlow": "rgba(56, 232, 120, 0.32)",
        "codeText": "#7dffaa",
        "headerBg": "rgba(7, 16, 10, 0.95)",
        "cardBgTop": "rgba(12, 25, 17, 0.96)",
        "cardBgBottom": "rgba(9, 19, 13, 0.96)",
        "metricBottom": "#09140d",
        "expanderBg": "rgba(12, 25, 17, 0.78)",
        "dialogBgTop": "#0f2216",
        "dialogBgBottom": "#09150d",
        "navHoverBg": "rgba(56, 232, 120, 0.08)",
        "navHoverBorder": "rgba(56, 232, 120, 0.50)",
        "wtsColor": "#4bf58a",
        "wtbColor": "#53d6c1",
        "linkColor": "#62f59a",
        "gridLine": "rgba(56, 232, 120, 0.055)",
        "glowPrimary": "rgba(56, 232, 120, 0.11)",
        "glowAccent": "rgba(31, 166, 83, 0.07)",
        "logoFilter": "hue-rotate(84deg) saturate(1.25) brightness(1.04)",
        "extraCSS": """
        /* Subtle RobCo CRT scanlines overlay (pure CSS, zero pointer impact) */
        .stApp::after {
            content: "";
            position: fixed;
            inset: 0;
            pointer-events: none;
            z-index: 1;
            background: repeating-linear-gradient(
                0deg,
                rgba(0, 0, 0, 0.14) 0px,
                rgba(0, 0, 0, 0.14) 1px,
                transparent 1px,
                transparent 4px
            );
            opacity: 0.42;
        }
        """,
    },
    "wasteland": {
        "label": "Wasteland Industrial",
        "tagline": "Weathered gunmetal charcoal, rusted Nuka-copper accents, and tarnished brass.",
        "bgBase": "#131110",
        "surface": "#1c1917",
        "surfaceAlt": "#25211e",
        "surfaceHover": "#302a25",
        "border": "#3b322b",
        "borderHover": "#635042",
        "textMain": "#f0e8e0",
        "textMuted": "#b09e8f",
        "accent": "#e07a38",
        "accentHover": "#f29455",
        "accentInk": "#130d08",
        "accentSoftBg": "rgba(224, 122, 56, 0.14)",
        "accentSoftBorder": "rgba(224, 122, 56, 0.36)",
        "accentGlow": "rgba(224, 122, 56, 0.30)",
        "codeText": "#f5b07c",
        "headerBg": "rgba(19, 17, 16, 0.95)",
        "cardBgTop": "rgba(28, 25, 23, 0.96)",
        "cardBgBottom": "rgba(22, 19, 17, 0.96)",
        "metricBottom": "#171412",
        "expanderBg": "rgba(28, 25, 23, 0.78)",
        "dialogBgTop": "#241f1c",
        "dialogBgBottom": "#181513",
        "navHoverBg": "rgba(224, 122, 56, 0.08)",
        "navHoverBorder": "rgba(224, 122, 56, 0.48)",
        "wtsColor": "#7bc96f",
        "wtbColor": "#c9a45c",
        "linkColor": "#f0a268",
        "gridLine": "rgba(201, 164, 92, 0.045)",
        "glowPrimary": "rgba(224, 122, 56, 0.10)",
        "glowAccent": "rgba(201, 164, 92, 0.07)",
        "logoFilter": "hue-rotate(-18deg) saturate(1.12)",
        "extraCSS": "",
    },
}

# Archived & active seasonal themes keyed by Fallout 76 Season number.
# When a season concludes, its preset stays archived here (inactive) for future reuse,
# while users on the 'seasonal' slot automatically receive the active synced season.
seasonalThemeCatalog: dict[int, dict[str, str]] = {
    27: {
        "seasonNumber": "27",
        "label": "Season 27: You Are S.P.E.C.I.A.L.",
        "tagline": "Vault-Tec Training Camp: midnight cobalt, sunlit gold, and obstacle-course turf green.",
        "bgBase": "#0c1726",
        "surface": "#122238",
        "surfaceAlt": "#182d49",
        "surfaceHover": "#203b5e",
        "border": "#264266",
        "borderHover": "#436fa6",
        "textMain": "#eef5ff",
        "textMuted": "#98b4d8",
        "accent": "#f7c948",
        "accentHover": "#ffda6b",
        "accentInk": "#0b1524",
        "accentSoftBg": "rgba(247, 201, 72, 0.14)",
        "accentSoftBorder": "rgba(247, 201, 72, 0.36)",
        "accentGlow": "rgba(247, 201, 72, 0.30)",
        "codeText": "#ffe07d",
        "headerBg": "rgba(12, 23, 38, 0.94)",
        "cardBgTop": "rgba(18, 34, 56, 0.96)",
        "cardBgBottom": "rgba(14, 27, 45, 0.96)",
        "metricBottom": "#0f1d30",
        "expanderBg": "rgba(18, 34, 56, 0.76)",
        "dialogBgTop": "#162a45",
        "dialogBgBottom": "#0f1e33",
        "navHoverBg": "rgba(74, 222, 128, 0.08)",
        "navHoverBorder": "rgba(247, 201, 72, 0.52)",
        "wtsColor": "#4ade80",
        "wtbColor": "#4f9cf9",
        "linkColor": "#7bb6ff",
        "gridLine": "rgba(79, 156, 249, 0.055)",
        "glowPrimary": "rgba(79, 156, 249, 0.14)",
        "glowAccent": "rgba(74, 222, 128, 0.08)",
        "logoFilter": "saturate(1.12)",
        "extraCSS": "",
    },
}


def getActiveSeasonInfo() -> tuple[int, str]:
    """Reads the live Fallout 76 season number & title from data/seasons_calendar.json."""
    latestSeasonNum = max(seasonalThemeCatalog.keys())
    fallbackTitle = seasonalThemeCatalog[latestSeasonNum]["label"]
    if not seasonsCacheFile.exists():
        return latestSeasonNum, fallbackTitle
    try:
        payload = json.loads(seasonsCacheFile.read_text(encoding="utf-8"))
        seasonObj = payload.get("season") or {}
        rawNum = seasonObj.get("season_number")
        resolvedNum = int(rawNum) if rawNum is not None else latestSeasonNum
        resolvedTitle = str(seasonObj.get("title") or "").strip() or fallbackTitle
        return resolvedNum, resolvedTitle
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return latestSeasonNum, fallbackTitle


def resolveThemeTokens(themeKey: str = defaultThemeKey) -> dict[str, str]:
    """Resolves CSS tokens for any base theme or the auto-rotating 'seasonal' slot."""
    if themeKey == "seasonal":
        liveSeasonNum, liveTitle = getActiveSeasonInfo()
        if liveSeasonNum in seasonalThemeCatalog:
            return dict(seasonalThemeCatalog[liveSeasonNum])
        latestPreset = dict(seasonalThemeCatalog[max(seasonalThemeCatalog.keys())])
        latestPreset["label"] = liveTitle
        return latestPreset
    return dict(themeRegistry.get(themeKey, themeRegistry[defaultThemeKey]))


def listSelectableThemes() -> list[dict]:
    """Returns the 3 base themes + the single currently active Seasonal slot for the Theme Picker."""
    liveSeasonNum, liveSeasonTitle = getActiveSeasonInfo()
    seasonalTokens = resolveThemeTokens("seasonal")
    seasonalLabel = (
        seasonalTokens["label"]
        if liveSeasonNum in seasonalThemeCatalog
        else f"{liveSeasonTitle} (Seasonal)"
    )

    entries: list[dict] = []
    for baseKey in ("vaultTec", "pipBoy", "wasteland"):
        t = themeRegistry[baseKey]
        entries.append(
            {
                "key": baseKey,
                "label": t["label"],
                "tagline": t["tagline"],
                "isSeasonal": False,
                "swatches": [t["bgBase"], t["surface"], t["accent"], t["wtbColor"]],
            }
        )
    entries.append(
        {
            "key": "seasonal",
            "label": seasonalLabel,
            "tagline": seasonalTokens["tagline"],
            "isSeasonal": True,
            "swatches": [
                seasonalTokens["bgBase"],
                seasonalTokens["surface"],
                seasonalTokens["accent"],
                seasonalTokens["wtsColor"],
            ],
        }
    )
    return entries


def buildThemeCSS(themeKey: str = defaultThemeKey, hideListingsNav: bool = False) -> str:
    """Generates pure-CSS custom properties and themed Vault-Tec component rules."""
    tokens = resolveThemeTokens(themeKey)
    hideListingsNavCSS = (
        """
    /* Hide public Listing link from desktop top-nav & mobile drawer while keeping direct /listing URL active */
    header[data-testid="stHeader"] a[href$="/listing"],
    [data-testid="stSidebar"] li:has(a[href$="/listing"]),
    [data-testid="stSidebar"] a[href$="/listing"] {
        display: none !important;
    }
        """
        if hideListingsNav
        else ""
    )

    # Pre-encoded duotone Fallout SVG data-URIs recolored automatically for the active theme
    icoTrading = buildIconDataURI("trading", themeKey)
    icoListing = buildIconDataURI("listing", themeKey)
    icoMinerva = buildIconDataURI("minerva", themeKey)
    icoEvents = buildIconDataURI("events", themeKey)
    icoShop = buildIconDataURI("shop", themeKey)
    icoMap = buildIconDataURI("map", themeKey)
    icoChallenges = buildIconDataURI("challenges", themeKey)
    icoBuilds = buildIconDataURI("builds", themeKey)
    icoKitchen = buildIconDataURI("kitchen", themeKey)
    icoModeration = buildIconDataURI("moderation", themeKey)
    icoVendor = buildIconDataURI("vendor", themeKey)
    icoStashBox = buildIconDataURI("stashBox", themeKey)
    icoTradeTracker = buildIconDataURI("tradeTracker", themeKey)
    icoStashImport = buildIconDataURI("stashImport", themeKey)
    icoAbout = buildIconDataURI("about", themeKey)
    icoDisclaimer = buildIconDataURI("disclaimer", themeKey)
    icoStatus = buildIconDataURI("status", themeKey)
    icoProfile = buildIconDataURI("profile", themeKey)
    icoDonate = buildIconDataURI("donate", themeKey)
    icoTheme = buildIconDataURI("theme", themeKey)
    icoGuide = buildIconDataURI("guide", themeKey)
    icoPC = buildIconDataURI("pc", themeKey)
    icoPS = buildIconDataURI("ps", themeKey)
    icoXB = buildIconDataURI("xb", themeKey)

    return f"""
    <style>
    :root {{
        --m76-bg: {tokens['bgBase']};
        --m76-surface: {tokens['surface']};
        --m76-surface-alt: {tokens['surfaceAlt']};
        --m76-surface-hover: {tokens['surfaceHover']};
        --m76-border: {tokens['border']};
        --m76-border-hover: {tokens['borderHover']};
        --m76-text: {tokens['textMain']};
        --m76-muted: {tokens['textMuted']};
        --m76-accent: {tokens['accent']};
        --m76-accent-hover: {tokens['accentHover']};
        --m76-accent-ink: {tokens['accentInk']};
        --m76-accent-soft-bg: {tokens['accentSoftBg']};
        --m76-accent-soft-border: {tokens['accentSoftBorder']};
        --m76-accent-glow: {tokens['accentGlow']};
        --m76-code-text: {tokens['codeText']};
        --m76-header-bg: {tokens['headerBg']};
        --m76-card-bg-top: {tokens['cardBgTop']};
        --m76-card-bg-bottom: {tokens['cardBgBottom']};
        --m76-metric-bottom: {tokens['metricBottom']};
        --m76-expander-bg: {tokens['expanderBg']};
        --m76-dialog-top: {tokens['dialogBgTop']};
        --m76-dialog-bottom: {tokens['dialogBgBottom']};
        --m76-nav-hover-bg: {tokens['navHoverBg']};
        --m76-nav-hover-border: {tokens['navHoverBorder']};
        --m76-wts: {tokens['wtsColor']};
        --m76-wtb: {tokens['wtbColor']};
        --m76-link: {tokens['linkColor']};
        --m76-grid: {tokens['gridLine']};
        --m76-glow-primary: {tokens['glowPrimary']};
        --m76-glow-accent: {tokens['glowAccent']};
    }}

    /* Subtle radial spotlight + faint architectural blueprint grid */
    .stApp {{
        background-color: var(--m76-bg);
        color: var(--m76-text);
        background-image:
            radial-gradient(ellipse 80% 45% at 50% -10%, var(--m76-glow-primary), transparent 70%),
            radial-gradient(ellipse 45% 35% at 88% 8%, var(--m76-glow-accent), transparent 65%),
            linear-gradient(var(--m76-grid) 1px, transparent 1px),
            linear-gradient(90deg, var(--m76-grid) 1px, transparent 1px);
        background-size: 100% 100%, 100% 100%, 40px 40px, 40px 40px;
        background-attachment: fixed;
    }}

    /* Sleek frosted top navigation bar with active theme underline */
    header[data-testid="stHeader"] {{
        background: var(--m76-header-bg) !important;
        backdrop-filter: blur(10px);
        border-bottom: 1px solid var(--m76-border);
        min-height: 4.35rem !important;
    }}

    /* Hide dev deploy button cleanly even in local dev mode */
    [data-testid="stAppDeployButton"] {{
        display: none !important;
    }}

    /* Prominent top-left logo sizing (full wide Terminal76.trade wordmark) */
    [data-testid="stLogo"] {{
        height: 2.55rem !important;
        width: auto !important;
        max-width: 26.5rem !important;
        flex-shrink: 0 !important;
        object-fit: contain;
        margin-right: 0.9rem;
        filter: {tokens['logoFilter']} !important;
    }}

    /* Fixed top-right Theme Switcher button anchored cleanly inside the navbar left of the ⋮ menu */
    .st-key-btnTopNavTheme {{
        position: fixed !important;
        top: 0.72rem;
        right: 3.45rem;
        z-index: 999995;
        width: auto !important;
    }}

    .st-key-btnTopNavTheme button {{
        background-color: var(--m76-surface) !important;
        border: 1px solid var(--m76-border) !important;
        color: var(--m76-text) !important;
        border-radius: 999px !important;
        padding: 0.34rem 0.82rem !important;
        min-height: 2.15rem !important;
        box-shadow: 0 2px 10px rgba(0, 0, 0, 0.25);
    }}

    .st-key-btnTopNavTheme button:hover {{
        border-color: var(--m76-accent) !important;
        background-color: var(--m76-surface-hover) !important;
    }}

    /* Floating bottom-right Vendor Shop batch-add pill (follows scroll, never touches top navbar) */
    .st-key-btnFloatingAddToShop {{
        position: fixed !important;
        bottom: 1.45rem;
        right: 1.65rem;
        z-index: 99990;
        width: auto !important;
    }}

    .st-key-btnFloatingAddToShop button {{
        border-radius: 999px !important;
        padding: 0.62rem 1.3rem !important;
        font-size: 0.98rem !important;
        font-weight: 700 !important;
        box-shadow: 0 8px 26px rgba(0, 0, 0, 0.55), 0 0 18px var(--m76-accent-glow) !important;
    }}

    /* My Stash character tab: tiny semi-transparent ✏️ rename button tucked in top-right corner */
    [class*="st-key-charTabWrap_"] {{
        position: relative !important;
        gap: 0 !important;
    }}

    [class*="st-key-charTabWrap_"] [class*="st-key-btnCharTab_"] button {{
        padding-right: 1.75rem !important;
    }}

    [class*="st-key-charTabWrap_"] [class*="st-key-btnRenameChar_"] {{
        position: absolute !important;
        top: 3px !important;
        right: 4px !important;
        width: auto !important;
        z-index: 5 !important;
    }}

    [class*="st-key-charTabWrap_"] [class*="st-key-btnRenameChar_"] button {{
        min-height: 1.35rem !important;
        height: 1.35rem !important;
        width: 1.35rem !important;
        padding: 0 !important;
        border: none !important;
        background: transparent !important;
        box-shadow: none !important;
        opacity: 0.46;
        border-radius: 5px !important;
        transition: opacity 0.15s ease, background-color 0.15s ease;
    }}

    [class*="st-key-charTabWrap_"] [class*="st-key-btnRenameChar_"] button p {{
        font-size: 0.72rem !important;
        line-height: 1 !important;
        margin: 0 !important;
    }}

    [class*="st-key-charTabWrap_"] [class*="st-key-btnRenameChar_"] button:hover {{
        opacity: 1 !important;
        background: rgba(0, 0, 0, 0.28) !important;
        border: none !important;
    }}

    .st-key-btnTopNavTheme button [data-testid="stMarkdownContainer"] p,
    .st-key-btnSidebarTheme button [data-testid="stMarkdownContainer"] p {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 0.42rem;
        font-size: 0.92rem !important;
        font-weight: 600 !important;
    }}

    .st-key-btnTopNavTheme button [data-testid="stMarkdownContainer"] p::before,
    .st-key-btnSidebarTheme button [data-testid="stMarkdownContainer"] p::before {{
        content: "";
        display: inline-block;
        width: 1.18rem;
        height: 1.18rem;
        flex-shrink: 0;
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
        background-image: {icoTheme};
    }}

    /* Theme swatch dots inside the Choose Terminal Theme modal */
    .m76-theme-swatches {{
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        margin-bottom: 0.35rem;
    }}

    .m76-swatch-dot {{
        width: 16px;
        height: 16px;
        border-radius: 999px;
        border: 1px solid rgba(255, 255, 255, 0.28);
        display: inline-block;
    }}

    /* Top navigation tabs: larger desktop sizing with active accent underline */
    header[data-testid="stHeader"] nav a,
    header[data-testid="stHeader"] [data-testid="stTopNavLink"] {{
        background: transparent !important;
        border-radius: 0 !important;
        border-bottom: 2.5px solid transparent !important;
        padding: 0.72rem 1.05rem !important;
        font-size: 1.04rem !important;
        color: var(--m76-muted) !important;
        font-weight: 500 !important;
        transition: color 0.15s ease, border-color 0.15s ease;
    }}

    header[data-testid="stHeader"] nav a span,
    header[data-testid="stHeader"] [data-testid="stTopNavLink"] span {{
        font-size: 1.02rem !important;
    }}

    header[data-testid="stHeader"] nav a:hover,
    header[data-testid="stHeader"] [data-testid="stTopNavLink"]:hover {{
        color: var(--m76-text) !important;
        background: var(--m76-nav-hover-bg) !important;
        border-bottom-color: var(--m76-nav-hover-border) !important;
    }}

    header[data-testid="stHeader"] nav a[aria-current="page"],
    header[data-testid="stHeader"] [data-testid="stTopNavLink"][aria-current="page"] {{
        color: #ffffff !important;
        font-weight: 700 !important;
        background: transparent !important;
        border-bottom: 2.5px solid var(--m76-accent) !important;
    }}

    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button,
    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button span,
    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button p {{
        background: transparent !important;
        color: var(--m76-muted) !important;
        font-weight: 500 !important;
        font-size: 1.02rem !important;
    }}

    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button {{
        padding: 0.65rem 0.9rem !important;
    }}

    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button:hover {{
        color: var(--m76-text) !important;
        background: var(--m76-nav-hover-bg) !important;
    }}

    /* Prevent desktop top-nav items from colliding with the fixed top-right Theme button */
    @media (min-width: 769px) {{
        header[data-testid="stHeader"] nav,
        header[data-testid="stHeader"] [data-testid="stTopNavSection"] {{
            flex-wrap: nowrap !important;
            white-space: nowrap !important;
        }}
    }}

    /* Medium desktop screens (769px-1380px): slightly tighter nav padding before overflow collapse */
    @media (min-width: 769px) and (max-width: 1380px) {{
        [data-testid="stLogo"] {{
            height: 2.25rem !important;
            max-width: 18.5rem !important;
            margin-right: 0.55rem;
        }}

        header[data-testid="stHeader"] nav a,
        header[data-testid="stHeader"] [data-testid="stTopNavLink"] {{
            padding: 0.68rem 0.72rem !important;
            font-size: 0.96rem !important;
        }}

        header[data-testid="stHeader"] [data-testid="stTopNavSection"] button {{
            padding: 0.62rem 0.68rem !important;
        }}
    }}

    /* React-safe desktop top-nav overflow hiding + themed More dropdown.
       Uses a custom data-* attribute because React overwrites className on SPA route changes. */
    .t76-nav-overflow-hidden,
    header[data-testid="stHeader"] [data-t76-overflow="1"] {{
        display: none !important;
    }}

    #t76-nav-more-wrap {{
        position: fixed;
        z-index: 999994;
        display: none;
        align-items: center;
    }}

    .t76-nav-more-btn {{
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        padding: 0.42rem 0.82rem;
        border-radius: 999px;
        border: 1px solid var(--m76-border);
        background: var(--m76-surface);
        color: var(--m76-text);
        font-family: inherit;
        font-size: 0.94rem;
        font-weight: 600;
        cursor: pointer;
        white-space: nowrap;
        transition: border-color 0.15s ease, background-color 0.15s ease, color 0.15s ease;
    }}

    .t76-nav-more-btn:hover,
    .t76-nav-more-btn[aria-expanded="true"] {{
        border-color: var(--m76-accent);
        background: var(--m76-surface-hover);
        color: var(--m76-accent);
    }}

    .t76-nav-more-menu {{
        position: absolute;
        top: calc(100% + 0.42rem);
        right: 0;
        min-width: 12.5rem;
        padding: 0.4rem;
        border-radius: 12px;
        border: 1px solid var(--m76-border-hover);
        background: linear-gradient(180deg, var(--m76-dialog-top) 0%, var(--m76-dialog-bottom) 100%);
        box-shadow: 0 14px 34px rgba(0, 0, 0, 0.56);
        display: none;
        flex-direction: column;
        gap: 0.18rem;
    }}

    .t76-nav-more-menu.is-open {{
        display: flex;
    }}

    .t76-nav-more-item {{
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.5rem;
        width: 100%;
        padding: 0.55rem 0.78rem;
        border: none;
        border-radius: 8px;
        background: transparent;
        color: var(--m76-text);
        font-family: inherit;
        font-size: 0.94rem;
        font-weight: 500;
        text-align: left;
        cursor: pointer;
        white-space: nowrap;
    }}

    .t76-nav-more-item:hover {{
        background: var(--m76-nav-hover-bg);
        color: var(--m76-accent);
    }}

    .t76-nav-more-item.is-active {{
        background: var(--m76-accent-soft-bg);
        color: var(--m76-accent);
        font-weight: 700;
    }}

    /* Upgrade Streamlit's subtle '>>' sidebar drawer chevron into an unmistakable Vault-Tec Menu pill.
       In Streamlit 1.67+, data-testid="stExpandSidebarButton" is on the <button> itself.
       Placed outside media queries so it also applies cleanly on tablet/narrow-desktop drawers. */
    header[data-testid="stHeader"] button[data-testid="stExpandSidebarButton"],
    button[data-testid="stExpandSidebarButton"] {{
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
        gap: 0.38rem !important;
        width: auto !important;
        min-width: 5.1rem !important;
        height: 2.25rem !important;
        padding: 0.28rem 0.78rem !important;
        border-radius: 999px !important;
        border: 1.5px solid var(--m76-accent) !important;
        background: var(--m76-surface-alt) !important;
        color: var(--m76-text) !important;
        box-shadow: 0 0 12px var(--m76-accent-glow) !important;
        white-space: nowrap !important;
        flex-shrink: 0 !important;
    }}

    button[data-testid="stExpandSidebarButton"]:hover {{
        background: var(--m76-surface-hover) !important;
        border-color: var(--m76-accent-hover) !important;
    }}

    button[data-testid="stExpandSidebarButton"] > *,
    button[data-testid="stExpandSidebarButton"] [data-testid="stIconMaterial"],
    button[data-testid="stExpandSidebarButton"] svg {{
        display: none !important;
    }}

    button[data-testid="stExpandSidebarButton"]::before {{
        content: "☰";
        color: var(--m76-accent);
        font-size: 1.02rem;
        font-weight: 700;
        line-height: 1;
    }}

    button[data-testid="stExpandSidebarButton"]::after {{
        content: "Menu";
        color: var(--m76-text);
        font-size: 0.86rem;
        font-weight: 700;
        letter-spacing: 0.02em;
        line-height: 1;
    }}

    /* Segmented controls (PC | PS | XB, Active | Archived): solid Vault-Tec Gold active pill */
    button[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: var(--m76-accent) !important;
        border-color: var(--m76-accent) !important;
        color: var(--m76-accent-ink) !important;
        font-weight: 700 !important;
    }}

    button[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: var(--m76-accent-ink) !important;
        font-weight: 700 !important;
    }}

    button[data-testid="stBaseButton-segmented_control"] {{
        background-color: var(--m76-surface) !important;
        border-color: var(--m76-border) !important;
        color: var(--m76-muted) !important;
    }}

    button[data-testid="stBaseButton-segmented_control"]:hover {{
        color: var(--m76-text) !important;
        border-color: var(--m76-border-hover) !important;
    }}

    /* Reusable Vault-Tec status & trade pill badges */
    .m76-pill {{
        display: inline-flex;
        align-items: center;
        gap: 0.3rem;
        padding: 0.14rem 0.58rem;
        border-radius: 999px;
        font-size: 0.76rem;
        font-weight: 700;
        letter-spacing: 0.03em;
        line-height: 1.35;
        vertical-align: middle;
        white-space: nowrap;
    }}

    .m76-pill-wts {{
        background: rgba(56, 217, 117, 0.16);
        color: #52ee8d;
        border: 1px solid rgba(56, 217, 117, 0.42);
    }}

    .m76-pill-wtb {{
        background: rgba(78, 168, 222, 0.16);
        color: #7ac9ff;
        border: 1px solid rgba(78, 168, 222, 0.42);
    }}

    .m76-pill-platform {{
        background: rgba(148, 167, 188, 0.13);
        color: #d6e4f0;
        border: 1px solid rgba(148, 167, 188, 0.30);
    }}

    /* Color-coded Platform badges (PC=Cyan, PS=Cobalt Blue, XB=Emerald Green) */
    .m76-pill-plat-pc {{
        background: rgba(56, 189, 248, 0.14);
        color: #7dd3fc;
        border: 1px solid rgba(56, 189, 248, 0.44);
    }}

    .m76-pill-plat-ps {{
        background: rgba(37, 99, 235, 0.22);
        color: #93c5fd;
        border: 1px solid rgba(96, 165, 250, 0.48);
    }}

    .m76-pill-plat-xb {{
        background: rgba(34, 197, 94, 0.16);
        color: #6ee7b7;
        border: 1px solid rgba(56, 217, 117, 0.46);
    }}

    /* Duotone Fallout SVG icons attached via CSS ::before to nav tabs, Admin/Info dropdowns, mobile drawer & footer links */
    header[data-testid="stHeader"] a[href$="/"]::before,
    header[data-testid="stHeader"] a[href$="/stash"]::before,
    header[data-testid="stHeader"] a[href$="/minerva"]::before,
    header[data-testid="stHeader"] a[href$="/events"]::before,
    header[data-testid="stHeader"] a[href$="/atomic-shop"]::before,
    header[data-testid="stHeader"] a[href$="/map"]::before,
    header[data-testid="stHeader"] a[href$="/challenges"]::before,
    header[data-testid="stHeader"] a[href$="/builds"]::before,
    header[data-testid="stHeader"] a[href$="/kitchen"]::before,
    [data-testid="stSidebar"] a[href$="/"]::before,
    [data-testid="stSidebar"] a[href$="/stash"]::before,
    [data-testid="stSidebar"] a[href$="/minerva"]::before,
    [data-testid="stSidebar"] a[href$="/events"]::before,
    [data-testid="stSidebar"] a[href$="/atomic-shop"]::before,
    [data-testid="stSidebar"] a[href$="/map"]::before,
    [data-testid="stSidebar"] a[href$="/challenges"]::before,
    [data-testid="stSidebar"] a[href$="/builds"]::before,
    [data-testid="stSidebar"] a[href$="/kitchen"]::before,
    a[href$="/listing"]::before,
    a[href$="/moderation"]::before,
    a[href$="/vendor-shop"]::before,
    a[href$="/about"]::before,
    a[href$="/disclaimer"]::before,
    a[href$="/status"]::before,
    .st-key-footerLinkAbout a::before,
    .st-key-footerLinkDisclaimer a::before {{
        content: "";
        display: inline-block;
        width: 1.42rem;
        height: 1.42rem;
        margin-right: 0.48rem;
        vertical-align: middle;
        flex-shrink: 0;
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
    }}

    header[data-testid="stHeader"] a[href$="/"]::before,
    [data-testid="stSidebar"] a[href$="/"]::before {{
        background-image: {icoTrading};
    }}

    a[href$="/listing"]::before {{
        background-image: {icoListing};
    }}

    header[data-testid="stHeader"] a[href$="/minerva"]::before,
    [data-testid="stSidebar"] a[href$="/minerva"]::before {{
        background-image: {icoMinerva};
    }}

    header[data-testid="stHeader"] a[href$="/events"]::before,
    [data-testid="stSidebar"] a[href$="/events"]::before {{
        background-image: {icoEvents};
    }}

    header[data-testid="stHeader"] a[href$="/atomic-shop"]::before,
    [data-testid="stSidebar"] a[href$="/atomic-shop"]::before {{
        background-image: {icoShop};
    }}

    header[data-testid="stHeader"] a[href$="/map"]::before,
    [data-testid="stSidebar"] a[href$="/map"]::before {{
        background-image: {icoMap};
    }}

    header[data-testid="stHeader"] a[href$="/challenges"]::before,
    [data-testid="stSidebar"] a[href$="/challenges"]::before {{
        background-image: {icoChallenges};
    }}

    header[data-testid="stHeader"] a[href$="/builds"]::before,
    [data-testid="stSidebar"] a[href$="/builds"]::before {{
        background-image: {icoBuilds};
    }}

    header[data-testid="stHeader"] a[href$="/kitchen"]::before,
    [data-testid="stSidebar"] a[href$="/kitchen"]::before {{
        background-image: {icoKitchen};
    }}

    a[href$="/moderation"]::before {{
        background-image: {icoModeration};
    }}

    header[data-testid="stHeader"] a[href$="/stash"]::before,
    [data-testid="stSidebar"] a[href$="/stash"]::before {{
        background-image: {icoStashBox};
    }}

    a[href$="/vendor-shop"]::before {{
        background-image: {icoVendor};
    }}

    a[href$="/about"]::before,
    .st-key-footerLinkAbout a::before {{
        background-image: {icoAbout};
    }}

    a[href$="/disclaimer"]::before,
    .st-key-footerLinkDisclaimer a::before {{
        background-image: {icoDisclaimer};
    }}

    a[href$="/status"]::before {{
        background-image: {icoStatus};
    }}

    /* Align footer st.page_link items flush-left with uniform icon gap matching Brand & Bug Report */
    .st-key-footerLinkAbout a,
    .st-key-footerLinkDisclaimer a {{
        padding-left: 0 !important;
        gap: 0.45rem !important;
        align-items: center !important;
    }}

    .st-key-footerLinkAbout a::before,
    .st-key-footerLinkDisclaimer a::before {{
        margin-right: 0 !important;
    }}

    /* Keyed Streamlit buttons with custom duotone SVGs centered right beside button text */
    .st-key-btnOpenProfile button [data-testid="stMarkdownContainer"] p,
    .st-key-btnFooterQuickGuide button [data-testid="stMarkdownContainer"] p,
    .st-key-btnFooterDonatePlaceholder button [data-testid="stMarkdownContainer"] p,
    .st-key-btnFooterDonateLink a [data-testid="stMarkdownContainer"] p {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 0.45rem;
    }}

    .st-key-btnOpenProfile button [data-testid="stMarkdownContainer"] p::before,
    .st-key-btnFooterQuickGuide button [data-testid="stMarkdownContainer"] p::before,
    .st-key-btnFooterDonatePlaceholder button [data-testid="stMarkdownContainer"] p::before,
    .st-key-btnFooterDonateLink a [data-testid="stMarkdownContainer"] p::before {{
        content: "";
        display: inline-block;
        width: 1.32rem;
        height: 1.32rem;
        flex-shrink: 0;
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
    }}

    .st-key-btnOpenProfile button [data-testid="stMarkdownContainer"] p::before {{
        background-image: {icoProfile};
    }}

    .st-key-btnFooterQuickGuide button {{
        background: transparent !important;
        border: 1px solid transparent !important;
        padding: 0.25rem 0.45rem !important;
        color: var(--m76-link) !important;
        min-height: 0 !important;
    }}

    .st-key-btnFooterQuickGuide button:hover {{
        color: var(--m76-accent) !important;
        background: var(--m76-nav-hover-bg) !important;
        border-color: var(--m76-border) !important;
    }}

    .st-key-btnFooterQuickGuide button [data-testid="stMarkdownContainer"] p::before {{
        background-image: {icoGuide};
        width: 1.24rem;
        height: 1.24rem;
    }}

    .st-key-btnFooterDonatePlaceholder button [data-testid="stMarkdownContainer"] p::before,
    .st-key-btnFooterDonateLink a [data-testid="stMarkdownContainer"] p::before {{
        background-image: {icoDonate};
    }}

    /* Platform Selectors (Trading & My Stash): custom PC / PS / XB SVG icons & signature platform colors */
    .st-key-tradingPlatformSelector button::before,
    .st-key-stashPlatformSeg button::before {{
        content: "";
        display: inline-block;
        width: 1.24rem;
        height: 1.24rem;
        margin-right: 0.44rem;
        flex-shrink: 0;
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(1)::before,
    .st-key-stashPlatformSeg button:nth-of-type(1)::before {{
        background-image: {icoPC};
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(2)::before,
    .st-key-stashPlatformSeg button:nth-of-type(2)::before {{
        background-image: {icoPS};
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(3)::before,
    .st-key-stashPlatformSeg button:nth-of-type(3)::before {{
        background-image: {icoXB};
    }}

    /* Active platform highlight matching each platform's signature color (supports Streamlit 1.67+ React Aria [data-selected] & legacy BaseWeb) */
    .st-key-tradingPlatformSelector button:nth-of-type(1)[data-selected],
    .st-key-stashPlatformSeg button:nth-of-type(1)[data-selected],
    .st-key-tradingPlatformSelector button:nth-of-type(1)[data-testid="stBaseButton-segmented_controlActive"],
    .st-key-stashPlatformSeg button:nth-of-type(1)[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: rgba(56, 189, 248, 0.22) !important;
        border-color: #38bdf8 !important;
        color: #e0f2fe !important;
    }}
    .st-key-tradingPlatformSelector button:nth-of-type(1)[data-selected] p,
    .st-key-stashPlatformSeg button:nth-of-type(1)[data-selected] p,
    .st-key-tradingPlatformSelector button:nth-of-type(1)[data-testid="stBaseButton-segmented_controlActive"] p,
    .st-key-stashPlatformSeg button:nth-of-type(1)[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: #e0f2fe !important;
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(2)[data-selected],
    .st-key-stashPlatformSeg button:nth-of-type(2)[data-selected],
    .st-key-tradingPlatformSelector button:nth-of-type(2)[data-testid="stBaseButton-segmented_controlActive"],
    .st-key-stashPlatformSeg button:nth-of-type(2)[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: rgba(37, 99, 235, 0.34) !important;
        border-color: #60a5fa !important;
        color: #eff6ff !important;
    }}
    .st-key-tradingPlatformSelector button:nth-of-type(2)[data-selected] p,
    .st-key-stashPlatformSeg button:nth-of-type(2)[data-selected] p,
    .st-key-tradingPlatformSelector button:nth-of-type(2)[data-testid="stBaseButton-segmented_controlActive"] p,
    .st-key-stashPlatformSeg button:nth-of-type(2)[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: #eff6ff !important;
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(3)[data-selected],
    .st-key-stashPlatformSeg button:nth-of-type(3)[data-selected],
    .st-key-tradingPlatformSelector button:nth-of-type(3)[data-testid="stBaseButton-segmented_controlActive"],
    .st-key-stashPlatformSeg button:nth-of-type(3)[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: rgba(34, 197, 94, 0.24) !important;
        border-color: #38d975 !important;
        color: #ecfdf5 !important;
    }}
    .st-key-tradingPlatformSelector button:nth-of-type(3)[data-selected] p,
    .st-key-stashPlatformSeg button:nth-of-type(3)[data-selected] p,
    .st-key-tradingPlatformSelector button:nth-of-type(3)[data-testid="stBaseButton-segmented_controlActive"] p,
    .st-key-stashPlatformSeg button:nth-of-type(3)[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: #ecfdf5 !important;
    }}

    /* My Stash Main Tabs: custom Fallout 76 duotone SVGs (Streamlit 1.67+ React Aria [data-testid="stTab"]) */
    .st-key-stashMainTabsWrap [data-testid="stTab"] {{
        gap: 0.45rem !important;
    }}

    .st-key-stashMainTabsWrap [data-testid="stTab"]::before {{
        content: "";
        display: inline-block;
        width: 1.24rem;
        height: 1.24rem;
        flex-shrink: 0;
        background-size: contain;
        background-repeat: no-repeat;
        background-position: center;
    }}

    .st-key-stashMainTabsWrap [data-testid="stTab"]:nth-of-type(1)::before {{
        background-image: {icoStashBox};
    }}

    .st-key-stashMainTabsWrap [data-testid="stTab"]:nth-of-type(2)::before {{
        background-image: {icoTradeTracker};
    }}

    .st-key-stashMainTabsWrap [data-testid="stTab"]:nth-of-type(3)::before {{
        background-image: {icoStashImport};
    }}

    .m76-section-heading {{
        display: flex;
        align-items: center;
        gap: 0.55rem;
        font-size: 1.48rem;
        font-weight: 700;
        line-height: 1.25;
        margin: 0.35rem 0 0.25rem 0;
        color: var(--m76-text);
    }}

    .m76-pill-currency {{
        background: rgba(242, 193, 78, 0.14);
        color: #f6d57a;
        border: 1px solid rgba(242, 193, 78, 0.35);
    }}

    .m76-pill-bundle {{
        background: rgba(242, 193, 78, 0.18);
        color: #ffd56b;
        border: 1px solid rgba(242, 193, 78, 0.45);
    }}

    .m76-pill-completed {{
        background: rgba(56, 217, 117, 0.18);
        color: #52ee8d;
        border: 1px solid rgba(56, 217, 117, 0.48);
    }}

    .m76-pill-partial {{
        background: rgba(242, 193, 78, 0.18);
        color: #ffd166;
        border: 1px solid rgba(242, 193, 78, 0.48);
    }}

    .m76-pill-important {{
        background: rgba(249, 115, 22, 0.22);
        color: #fdba74;
        border: 1px solid rgba(251, 146, 60, 0.56);
    }}

    .m76-pill-cancelled {{
        background: rgba(239, 68, 68, 0.16);
        color: #fca5a5;
        border: 1px solid rgba(239, 68, 68, 0.42);
    }}

    .m76-minerva-banner {{
        display: inline-flex;
        align-items: center;
        gap: 0.45rem;
        padding: 0.32rem 0.85rem;
        border-radius: 999px;
        font-size: 0.85rem;
        font-weight: 500;
        line-height: 1.35;
    }}

    .m76-minerva-active {{
        background: linear-gradient(90deg, rgba(56, 217, 117, 0.18) 0%, rgba(20, 38, 32, 0.85) 100%);
        color: #d7fbe5;
        border: 1px solid rgba(56, 217, 117, 0.50);
        box-shadow: 0 0 14px rgba(56, 217, 117, 0.14);
    }}

    .m76-minerva-next {{
        background: linear-gradient(90deg, rgba(242, 193, 78, 0.16) 0%, rgba(56, 217, 117, 0.10) 100%);
        color: #f7ebd0;
        border: 1px solid rgba(242, 193, 78, 0.46);
        box-shadow: 0 0 14px rgba(242, 193, 78, 0.12);
    }}

    /* Global Header Row 2: Slim Active / Upcoming Fallout 76 Events sub-strip */
    .st-key-globalHeaderEventRow {{
        border-top: 1px solid var(--m76-border);
        padding-top: 0.85rem;
        margin-top: 0.1rem;
    }}

    /* Cancel Streamlit's -1rem bottom margin on raw-HTML markdown containers inside Row 2
       so the card's native bottom padding matches the top spacing cleanly. */
    .st-key-globalHeaderEventRow [data-testid="stMarkdownContainer"] {{
        margin-bottom: 0 !important;
    }}

    /* Conditional Admin-Only Site Alert Banner (known issues, fixes, user actions; no countdown) */
    .m76-site-alert-banner {{
        display: flex;
        flex-direction: column;
        gap: 0.3rem;
        padding: 0.78rem 1.05rem;
        border-radius: 12px;
        margin-bottom: 0.65rem;
        line-height: 1.45;
    }}

    .m76-site-alert-warning {{
        background: linear-gradient(90deg, rgba(250, 204, 21, 0.18) 0%, rgba(34, 29, 12, 0.94) 100%);
        border: 1px solid rgba(250, 204, 21, 0.58);
        border-left: 4px solid #facc15;
        box-shadow: 0 4px 18px rgba(250, 204, 21, 0.14);
        color: #fef9c3;
    }}

    .m76-site-alert-important {{
        background: linear-gradient(90deg, rgba(249, 115, 22, 0.22) 0%, rgba(38, 20, 10, 0.94) 100%);
        border: 1px solid rgba(251, 146, 60, 0.64);
        border-left: 4px solid #fb923c;
        box-shadow: 0 4px 18px rgba(249, 115, 22, 0.18);
        color: #ffedd5;
    }}

    .m76-site-alert-critical {{
        background: linear-gradient(90deg, rgba(239, 68, 68, 0.24) 0%, rgba(38, 13, 16, 0.95) 100%);
        border: 1px solid rgba(248, 113, 113, 0.68);
        border-left: 4px solid #f87171;
        box-shadow: 0 4px 18px rgba(239, 68, 68, 0.20);
        color: #ffe4e6;
    }}

    .m76-site-alert-hdr {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.48rem;
        font-size: 0.98rem;
        font-weight: 700;
    }}

    .m76-site-alert-msg {{
        font-size: 0.90rem;
        opacity: 0.94;
        white-space: pre-line;
    }}

    /* Conditional Site-Wide Maintenance / Outage Banner (only shown when active/scheduled) */
    .m76-maint-banner {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 0.55rem 1rem;
        padding: 0.72rem 1rem;
        border-radius: 12px;
        margin-bottom: 0.65rem;
        line-height: 1.4;
    }}

    .m76-maint-maintenance {{
        background: linear-gradient(90deg, rgba(242, 193, 78, 0.17) 0%, rgba(28, 24, 14, 0.92) 100%);
        border: 1px solid rgba(242, 193, 78, 0.55);
        box-shadow: 0 4px 18px rgba(242, 193, 78, 0.14);
        color: #fff3d1;
    }}

    .m76-maint-outage {{
        background: linear-gradient(90deg, rgba(239, 68, 68, 0.22) 0%, rgba(36, 14, 16, 0.94) 100%);
        border: 1px solid rgba(248, 113, 113, 0.62);
        box-shadow: 0 4px 18px rgba(239, 68, 68, 0.18);
        color: #ffe4e6;
    }}

    .m76-maint-info {{
        background: linear-gradient(90deg, rgba(78, 168, 222, 0.18) 0%, rgba(15, 25, 38, 0.94) 100%);
        border: 1px solid rgba(78, 168, 222, 0.52);
        box-shadow: 0 4px 18px rgba(78, 168, 222, 0.14);
        color: #e0f2fe;
    }}

    .m76-maint-main {{
        display: flex;
        flex-direction: column;
        gap: 0.2rem;
        min-width: 0;
        flex: 1 1 260px;
    }}

    .m76-maint-title-row {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.45rem;
        font-size: 0.96rem;
        font-weight: 700;
    }}

    .m76-maint-msg {{
        font-size: 0.87rem;
        opacity: 0.9;
    }}

    .m76-maint-actions {{
        display: inline-flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.5rem;
        flex-shrink: 0;
    }}

    .m76-maint-link {{
        display: inline-flex;
        align-items: center;
        gap: 0.3rem;
        padding: 0.3rem 0.72rem;
        border-radius: 999px;
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.24);
        color: #ffffff !important;
        font-size: 0.82rem;
        font-weight: 600;
        text-decoration: none !important;
    }}

    .m76-maint-link:hover {{
        background: rgba(255, 255, 255, 0.16);
        border-color: var(--m76-accent);
    }}

    .m76-event-strip {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.42rem 0.6rem;
    }}

    .m76-event-strip-label {{
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: var(--m76-muted);
        margin-right: 0.1rem;
    }}

    .m76-event-pill {{
        display: inline-flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 0.38rem;
        padding: 0.24rem 0.72rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 500;
        line-height: 1.3;
    }}

    .m76-event-pill-live {{
        background: var(--m76-accent-soft-bg);
        border: 1px solid var(--m76-accent-soft-border);
        color: var(--m76-accent);
        box-shadow: 0 0 12px var(--m76-accent-glow);
    }}

    .m76-event-pill-next {{
        background: rgba(78, 168, 222, 0.11);
        border: 1px solid rgba(78, 168, 222, 0.34);
        color: var(--m76-link);
    }}

    .m76-event-dot-live {{
        width: 7px;
        height: 7px;
        border-radius: 999px;
        background: var(--m76-wts);
        box-shadow: 0 0 8px var(--m76-wts);
        flex-shrink: 0;
    }}

    .m76-event-dot-next {{
        width: 7px;
        height: 7px;
        border-radius: 999px;
        background: var(--m76-link);
        flex-shrink: 0;
    }}

    .m76-event-more {{
        display: inline-flex;
        align-items: center;
        padding: 0.18rem 0.55rem;
        border-radius: 999px;
        background: rgba(255, 255, 255, 0.06);
        border: 1px solid var(--m76-border);
        color: var(--m76-text);
        font-size: 0.76rem;
        font-weight: 600;
    }}

    .st-key-headerLinkEvents [data-testid="stPageLink"] {{
        display: flex;
        justify-content: flex-end;
    }}

    .st-key-headerLinkEvents a {{
        padding: 0.15rem 0.35rem !important;
        margin: 0 !important;
        min-height: 0 !important;
        color: var(--m76-link) !important;
        font-size: 0.84rem !important;
        font-weight: 600 !important;
        justify-content: flex-end !important;
        width: auto !important;
    }}

    .st-key-headerLinkEvents a:hover {{
        color: var(--m76-accent) !important;
        background: transparent !important;
    }}

    .st-key-headerLinkEvents a p {{
        color: inherit !important;
        font-size: inherit !important;
        font-weight: inherit !important;
        margin: 0 !important;
    }}

    /* Clear top padding below the taller fixed navbar so header card top border never clips */
    .block-container {{
        padding-top: 4.5rem;
        padding-bottom: 2.5rem;
    }}

    /* Elevated card surfaces for bordered containers (Header, Listings, Minerva, About) */
    [data-testid="stVerticalBlockBorderWrapper"] {{
        background: linear-gradient(180deg, var(--m76-card-bg-top) 0%, var(--m76-card-bg-bottom) 100%);
        border: 1px solid var(--m76-border) !important;
        border-radius: 12px !important;
        box-shadow: 0 4px 18px rgba(0, 0, 0, 0.28);
        transition: border-color 0.2s ease, box-shadow 0.2s ease;
    }}

    [data-testid="stVerticalBlockBorderWrapper"]:hover {{
        border-color: var(--m76-border-hover) !important;
    }}

    /* KPI metric cards with semantic top-border accents & tabular figures */
    [data-testid="stMetric"] {{
        background: linear-gradient(180deg, var(--m76-surface) 0%, var(--m76-metric-bottom) 100%);
        border: 1px solid var(--m76-border);
        border-top: 2px solid var(--m76-border-hover);
        border-radius: 10px;
        padding: 0.85rem 1rem;
        box-shadow: 0 3px 12px rgba(0, 0, 0, 0.22);
    }}

    /* Semantic column accents on 4-card KPI strips */
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) [data-testid="stMetric"] {{
        border-top-color: var(--m76-wtb);
    }}

    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(3) [data-testid="stMetric"] {{
        border-top-color: var(--m76-wts);
    }}

    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(4) [data-testid="stMetric"] {{
        border-top-color: var(--m76-accent);
    }}

    [data-testid="stMetricLabel"] {{
        color: var(--m76-muted) !important;
        font-size: 0.84rem !important;
        letter-spacing: 0.02em;
    }}

    [data-testid="stMetricValue"] {{
        color: var(--m76-text) !important;
        font-variant-numeric: tabular-nums;
        font-weight: 700 !important;
    }}

    /* High-contrast Vault-Tec Gold primary buttons (dark navy text for crisp legibility) */
    button[kind="primary"],
    [data-testid="stBaseButton-primary"],
    [data-testid="stLinkButton"] a[kind="primary"] {{
        background-color: var(--m76-accent) !important;
        color: var(--m76-accent-ink) !important;
        border: 1px solid var(--m76-accent) !important;
        font-weight: 600 !important;
        border-radius: 8px !important;
        transition: background-color 0.15s ease, transform 0.12s ease, box-shadow 0.15s ease;
    }}

    button[kind="primary"]:hover,
    [data-testid="stBaseButton-primary"]:hover,
    [data-testid="stLinkButton"] a[kind="primary"]:hover {{
        background-color: var(--m76-accent-hover) !important;
        border-color: var(--m76-accent-hover) !important;
        color: var(--m76-accent-ink) !important;
        box-shadow: 0 0 14px var(--m76-accent-glow);
    }}

    /* Same-tab OAuth sign-in button matching primary Vault-Tec button styling */
    .stMarkdown a.m76-oauth-btn,
    a.m76-oauth-btn {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 0.45rem;
        background-color: var(--m76-accent) !important;
        color: var(--m76-accent-ink) !important;
        border: 1px solid var(--m76-accent) !important;
        border-radius: 8px !important;
        padding: 0.48rem 1.05rem;
        min-height: 2.5rem;
        font-size: 0.96rem;
        font-weight: 600 !important;
        line-height: 1.3;
        text-decoration: none !important;
        cursor: pointer;
        transition: background-color 0.15s ease, transform 0.12s ease, box-shadow 0.15s ease;
    }}

    .stMarkdown a.m76-oauth-btn:hover,
    a.m76-oauth-btn:hover {{
        background-color: var(--m76-accent-hover) !important;
        border-color: var(--m76-accent-hover) !important;
        color: var(--m76-accent-ink) !important;
        text-decoration: none !important;
        box-shadow: 0 0 14px var(--m76-accent-glow);
    }}

    a.m76-oauth-btn-full {{
        width: 100%;
    }}

    button[kind="primary"] p,
    [data-testid="stBaseButton-primary"] p,
    [data-testid="stLinkButton"] a[kind="primary"] p {{
        color: var(--m76-accent-ink) !important;
        font-weight: 600 !important;
    }}

    /* Secondary buttons with crisp framing and subtle accent hover border */
    button[kind="secondary"],
    [data-testid="stBaseButton-secondary"],
    [data-testid="stLinkButton"] a[kind="secondary"] {{
        background-color: var(--m76-surface-alt) !important;
        border: 1px solid var(--m76-border) !important;
        color: var(--m76-text) !important;
        border-radius: 8px !important;
        transition: border-color 0.15s ease, background-color 0.15s ease;
    }}

    button[kind="secondary"]:hover,
    [data-testid="stBaseButton-secondary"]:hover,
    [data-testid="stLinkButton"] a[kind="secondary"]:hover {{
        border-color: var(--m76-accent) !important;
        background-color: var(--m76-surface-hover) !important;
    }}

    /* Inline code chips — elevates Nuke Codes (Alpha/Bravo/Charlie) & version tags */
    code {{
        background-color: var(--m76-accent-soft-bg) !important;
        color: var(--m76-code-text) !important;
        border: 1px solid var(--m76-accent-soft-border);
        border-radius: 6px !important;
        padding: 0.12rem 0.42rem !important;
        font-variant-numeric: tabular-nums;
        font-weight: 600;
    }}

    /* Clean framing for DataFrames & Expanders */
    [data-testid="stDataFrame"] {{
        border: 1px solid var(--m76-border);
        border-radius: 10px;
        overflow: hidden;
    }}

    [data-testid="stExpander"] {{
        background-color: var(--m76-expander-bg);
        border: 1px solid var(--m76-border) !important;
        border-radius: 10px !important;
    }}

    /* Polished modals / dialogs */
    [data-testid="stDialog"] [role="dialog"] {{
        background: linear-gradient(180deg, var(--m76-dialog-top) 0%, var(--m76-dialog-bottom) 100%) !important;
        border: 1px solid var(--m76-border-hover) !important;
        border-radius: 14px !important;
        box-shadow: 0 18px 48px rgba(0, 0, 0, 0.55) !important;
    }}

    /* Clean subtle horizontal dividers */
    hr {{
        border-color: var(--m76-border) !important;
        opacity: 0.75;
    }}

    /* Links: crisp Vault blue transitioning to Vault-Tec Gold on hover */
    .stMarkdown a {{
        color: var(--m76-link);
        text-decoration: none;
        transition: color 0.15s ease;
    }}

    .stMarkdown a:hover {{
        color: var(--m76-accent);
        text-decoration: underline;
    }}

    /* Crisp focus framing on search inputs & selectboxes */
    [data-testid="stTextInput"] input:focus,
    [data-testid="stNumberInput"] input:focus {{
        border-color: var(--m76-accent) !important;
        box-shadow: 0 0 0 1px rgba(242, 193, 78, 0.35) !important;
    }}

    /* Desktop right-alignment that gracefully flips left when columns stack on mobile */
    .m76-align-right-desktop {{
        text-align: right;
    }}

    .m76-nowrap {{
        white-space: nowrap;
    }}

    /* Structured Nuke Codes bar: inline row on desktop, clean 1-per-row stack on mobile */
    .m76-nuke-bar {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.45rem 0.75rem;
    }}

    .m76-nuke-title {{
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        font-weight: 700;
        white-space: nowrap;
    }}

    /* Custom duotone Fallout SVG icon alignment & title headings */
    .m76-icon {{
        display: inline-block;
        vertical-align: -0.18em;
        flex-shrink: 0;
    }}

    .m76-title-icon {{
        filter: drop-shadow(0 0 8px rgba(242, 193, 78, 0.22));
    }}

    .m76-page-heading {{
        display: flex;
        align-items: center;
        gap: 0.65rem;
        font-size: 2.35rem;
        font-weight: 800;
        line-height: 1.18;
        margin: 0.35rem 0 0.25rem 0;
        padding: 0;
        color: var(--m76-text);
    }}

    .m76-footer-inline {{
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        color: var(--m76-muted);
        font-size: 0.86rem;
        line-height: 1.4;
    }}

    .m76-inline-icon-label {{
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
    }}

    .m76-nuke-codes-list {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.45rem 0.85rem;
    }}

    .m76-nuke-item {{
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        white-space: nowrap;
    }}

    .m76-nuke-silo {{
        color: var(--m76-muted);
        font-size: 0.88rem;
        font-weight: 600;
    }}

    .m76-nuke-code-chip {{
        background-color: var(--m76-accent-soft-bg);
        color: var(--m76-code-text);
        border: 1px solid var(--m76-accent-soft-border);
        border-radius: 6px;
        padding: 0.14rem 0.48rem;
        font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        font-size: 0.88rem;
        font-variant-numeric: tabular-nums;
        font-weight: 700;
        white-space: nowrap;
    }}

    .m76-minerva-banner {{
        flex-wrap: wrap;
        row-gap: 0.2rem;
        column-gap: 0.45rem;
        max-width: 100%;
    }}

    /* Responsive Listing Card Grids (table on desktop, labeled mini-cards on mobile) */
    .m76-listing-header {{
        line-height: 1.9;
    }}

    .m76-table-hdr {{
        color: var(--m76-muted);
        font-size: 0.82rem;
        font-weight: 700;
        letter-spacing: 0.02em;
        padding: 0.25rem 0 0.45rem 0;
        border-bottom: 1px solid rgba(36, 52, 71, 0.85);
        margin-bottom: 0.2rem;
    }}

    .m76-owner-hdr-wrap {{
        display: grid;
        grid-template-columns: minmax(0, 7.4fr) minmax(0, 2.2fr);
        gap: 1rem;
        align-items: center;
    }}

    .m76-active-grid {{
        display: grid;
        grid-template-columns: minmax(0, 3.2fr) minmax(0, 1.8fr) minmax(0, 1.3fr) minmax(0, 1.3fr);
        gap: 0.75rem;
        align-items: center;
    }}

    .m76-archived-grid {{
        display: grid;
        grid-template-columns: minmax(0, 3.2fr) minmax(0, 1.05fr) minmax(0, 1.15fr) minmax(0, 1.15fr) minmax(0, 1.2fr) minmax(0, 1.2fr);
        gap: 0.75rem;
        align-items: center;
    }}

    .m76-item-row {{
        padding: 0.5rem 0;
        border-bottom: 1px solid rgba(36, 52, 71, 0.48);
        font-size: 0.95rem;
        font-variant-numeric: tabular-nums;
    }}

    .m76-item-row:last-child {{
        border-bottom: none;
    }}

    .m76-item-row-owner {{
        padding: 0.35rem 0;
        font-size: 0.95rem;
        font-variant-numeric: tabular-nums;
    }}

    .m76-item-name {{
        word-break: break-word;
    }}

    .m76-item-done {{
        opacity: 0.72;
    }}

    .m76-muted-note {{
        color: var(--m76-muted);
        font-style: italic;
        font-size: 0.84rem;
    }}

    .m76-cell-label {{
        display: none;
    }}

    .m76-item-done-tag {{
        color: var(--m76-muted);
        font-size: 0.85rem;
        font-weight: 600;
    }}

    /* Seasons & Community Events page typography helpers */
    .m76-event-badges {{
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 0.35rem;
        margin-bottom: 0.45rem;
    }}

    .m76-season-heading {{
        font-size: 1.45rem;
        font-weight: 800;
        color: var(--m76-text);
        line-height: 1.25;
        margin-bottom: 0.3rem;
    }}

    .m76-season-blurb {{
        color: var(--m76-muted);
        font-size: 0.94rem;
        line-height: 1.45;
    }}

    .m76-event-title {{
        font-size: 1.06rem;
        font-weight: 700;
        color: var(--m76-text);
        line-height: 1.3;
        margin-bottom: 0.25rem;
    }}

    .m76-event-dates {{
        color: #c8d8e8;
        font-size: 0.88rem;
        font-variant-numeric: tabular-nums;
        margin-bottom: 0.2rem;
    }}

    .m76-event-desc {{
        color: var(--m76-muted);
        font-size: 0.86rem;
        line-height: 1.4;
    }}

    .m76-event-countdown {{
        font-size: 0.88rem;
        font-variant-numeric: tabular-nums;
        margin-top: 0.35rem;
    }}

    .m76-event-countdown-inline {{
        font-weight: 700;
        white-space: nowrap;
        font-variant-numeric: tabular-nums;
    }}

    /* Desktop-only readability scaling (125% chrome: nav/header/footer, ~112% core content; mobile untouched) */
    @media (min-width: 1024px) {{
        /* --- ~125% Desktop Chrome: Top Nav Bar --- */
        header[data-testid="stHeader"] {{
            min-height: 5.05rem !important;
        }}

        [data-testid="stLogo"] {{
            height: 3.05rem !important;
            max-width: 30.5rem !important;
            flex-shrink: 0 !important;
            margin-right: 1.15rem;
        }}

        .st-key-btnTopNavTheme {{
            top: 1.05rem;
            right: 3.8rem;
        }}

        .st-key-btnTopNavTheme button {{
            padding: 0.45rem 1.05rem !important;
            min-height: 2.65rem !important;
        }}

        .st-key-btnTopNavTheme button [data-testid="stMarkdownContainer"] p {{
            font-size: 1.06rem !important;
        }}

        .st-key-btnTopNavTheme button [data-testid="stMarkdownContainer"] p::before {{
            width: 1.48rem;
            height: 1.48rem;
        }}

        header[data-testid="stHeader"] nav a,
        header[data-testid="stHeader"] [data-testid="stTopNavLink"] {{
            padding: 0.85rem 1.22rem !important;
            font-size: 1.18rem !important;
        }}

        header[data-testid="stHeader"] nav a span,
        header[data-testid="stHeader"] [data-testid="stTopNavLink"] span {{
            font-size: 1.16rem !important;
        }}

        header[data-testid="stHeader"] [data-testid="stTopNavSection"] button,
        header[data-testid="stHeader"] [data-testid="stTopNavSection"] button span,
        header[data-testid="stHeader"] [data-testid="stTopNavSection"] button p {{
            font-size: 1.16rem !important;
        }}

        header[data-testid="stHeader"] [data-testid="stTopNavSection"] button {{
            padding: 0.78rem 1.05rem !important;
        }}

        header[data-testid="stHeader"] a[href$="/"]::before,
        header[data-testid="stHeader"] a[href$="/stash"]::before,
        header[data-testid="stHeader"] a[href$="/minerva"]::before,
        header[data-testid="stHeader"] a[href$="/events"]::before,
        header[data-testid="stHeader"] a[href$="/atomic-shop"]::before,
        header[data-testid="stHeader"] a[href$="/map"]::before,
        header[data-testid="stHeader"] a[href$="/challenges"]::before,
        header[data-testid="stHeader"] a[href$="/builds"]::before,
        header[data-testid="stHeader"] a[href$="/kitchen"]::before,
        a[href$="/listing"]::before,
        a[href$="/moderation"]::before,
        a[href$="/vendor-shop"]::before,
        a[href$="/about"]::before,
        a[href$="/disclaimer"]::before,
        a[href$="/status"]::before,
        .st-key-footerLinkAbout a::before,
        .st-key-footerLinkDisclaimer a::before {{
            width: 1.68rem;
            height: 1.68rem;
            margin-right: 0.54rem;
        }}

        /* --- ~125% Desktop Chrome: Global Nuke Codes + Minerva Header --- */
        .m76-nuke-title {{
            font-size: 1.16rem;
            gap: 0.48rem;
        }}

        .m76-nuke-title svg {{
            width: 26px;
            height: 26px;
        }}

        .m76-nuke-silo {{
            font-size: 1.05rem;
        }}

        .m76-nuke-code-chip {{
            font-size: 1.08rem;
            padding: 0.2rem 0.62rem;
        }}

        .m76-minerva-banner {{
            font-size: 1.04rem;
            padding: 0.44rem 1.05rem;
            gap: 0.55rem;
        }}

        .m76-minerva-banner svg {{
            width: 25px;
            height: 25px;
        }}

        .m76-event-strip-label {{
            font-size: 0.82rem;
        }}

        .m76-event-pill {{
            font-size: 0.96rem;
            padding: 0.32rem 0.92rem;
            gap: 0.45rem;
        }}

        .m76-event-pill svg {{
            width: 19px;
            height: 19px;
        }}

        .m76-event-more {{
            font-size: 0.86rem;
            padding: 0.22rem 0.65rem;
        }}

        .st-key-headerLinkEvents a {{
            font-size: 0.94rem !important;
        }}

        /* --- ~125% Desktop Chrome: Global Footer --- */
        .m76-footer-inline {{
            font-size: 1.04rem;
            gap: 0.5rem;
        }}

        .m76-footer-inline svg {{
            width: 24px;
            height: 24px;
        }}

        .st-key-footerLinkAbout a,
        .st-key-footerLinkDisclaimer a {{
            font-size: 1.06rem !important;
        }}

        .st-key-footerLinkAbout a p,
        .st-key-footerLinkDisclaimer a p {{
            font-size: 1.06rem !important;
        }}

        .st-key-btnFooterDonatePlaceholder button,
        .st-key-btnFooterDonateLink a {{
            padding-top: 0.55rem !important;
            padding-bottom: 0.55rem !important;
        }}

        .st-key-btnFooterDonatePlaceholder button p,
        .st-key-btnFooterDonateLink a p {{
            font-size: 1.08rem !important;
        }}

        .st-key-btnFooterDonatePlaceholder button [data-testid="stMarkdownContainer"] p::before,
        .st-key-btnFooterDonateLink a [data-testid="stMarkdownContainer"] p::before {{
            width: 1.54rem;
            height: 1.54rem;
        }}

        /* --- ~110-115% Core Page Content on Desktop & 2K Monitors --- */
        .block-container {{
            padding-top: 5.3rem;
            padding-left: 2.75rem;
            padding-right: 2.75rem;
            max-width: 1760px;
        }}

        .m76-page-heading {{
            font-size: 2.6rem;
            gap: 0.72rem;
        }}

        .m76-page-heading svg {{
            width: 38px;
            height: 38px;
        }}

        .stMarkdown p,
        .stMarkdown li {{
            font-size: 1.06rem;
        }}

        [data-testid="stCaptionContainer"] p {{
            font-size: 0.94rem !important;
        }}

        [data-testid="stWidgetLabel"] p {{
            font-size: 0.96rem !important;
        }}

        [data-testid="stTextInput"] input,
        [data-testid="stNumberInput"] input,
        [data-testid="stSelectbox"] div[data-baseweb="select"] {{
            font-size: 1.02rem !important;
        }}

        [data-testid="stBaseButton-primary"] p,
        [data-testid="stBaseButton-secondary"] p,
        [data-testid="stBaseButton-segmented_control"] p,
        [data-testid="stBaseButton-segmented_controlActive"] p {{
            font-size: 1.02rem !important;
        }}

        [data-testid="stMetricLabel"] p {{
            font-size: 0.96rem !important;
        }}

        [data-testid="stMetricValue"] {{
            font-size: 2.35rem !important;
        }}

        .m76-pill {{
            font-size: 0.84rem;
            padding: 0.18rem 0.68rem;
        }}

        .m76-table-hdr {{
            font-size: 0.90rem;
        }}

        .m76-item-row,
        .m76-item-row-owner {{
            font-size: 1.04rem;
            padding: 0.56rem 0;
        }}

        .m76-season-heading {{
            font-size: 1.65rem;
        }}

        .m76-season-blurb {{
            font-size: 1.03rem;
        }}

        .m76-event-title {{
            font-size: 1.18rem;
        }}

        .m76-event-dates,
        .m76-event-desc,
        .m76-event-countdown {{
            font-size: 0.97rem;
        }}
    }}

    /* Mobile & narrow-viewport responsiveness (phones / Safari) */
    @media (max-width: 768px) {{
        header[data-testid="stHeader"] {{
            min-height: 3.6rem !important;
        }}

        .block-container {{
            padding-top: 3.9rem;
            padding-left: 0.85rem;
            padding-right: 0.85rem;
            padding-bottom: 2rem;
        }}

        [data-testid="stLogo"] {{
            height: 1.48rem !important;
            max-width: min(11.2rem, calc(100vw - 10.6rem)) !important;
            margin-right: 0.35rem !important;
        }}

        header[data-testid="stHeader"] button[data-testid="stExpandSidebarButton"],
        button[data-testid="stExpandSidebarButton"] {{
            min-width: auto !important;
            height: 2.05rem !important;
            padding: 0.22rem 0.62rem !important;
            gap: 0.3rem !important;
            margin-right: 0.25rem !important;
        }}

        button[data-testid="stExpandSidebarButton"]::before {{
            font-size: 0.94rem;
        }}

        button[data-testid="stExpandSidebarButton"]::after {{
            font-size: 0.82rem;
        }}

        #t76-nav-more-wrap {{
            display: none !important;
        }}

        /* Mobile uses the clean sidebar nav drawer button; hide desktop overlay on narrow viewports */
        .st-key-btnTopNavTheme {{
            display: none !important;
        }}

        .st-key-btnFloatingAddToShop {{
            bottom: 1.0rem;
            right: 1.0rem;
        }}

        .m76-desktop-only {{
            display: none !important;
        }}

        .m76-active-grid,
        .m76-archived-grid {{
            grid-template-columns: repeat(3, minmax(0, 1fr));
            gap: 0.55rem 0.65rem;
            align-items: start;
        }}

        .m76-listing-table {{
            padding-bottom: 0.45rem;
        }}

        .m76-item-row,
        .m76-item-row-owner {{
            background: rgba(25, 38, 52, 0.52);
            border: 1px solid rgba(36, 52, 71, 0.85);
            border-radius: 10px;
            padding: 0.65rem 0.75rem;
            margin-bottom: 0.55rem;
        }}

        .m76-item-row-owner {{
            margin-bottom: 0.45rem;
        }}

        .m76-item-row:last-child {{
            border-bottom: 1px solid rgba(36, 52, 71, 0.85);
            margin-bottom: 0.15rem;
        }}

        .m76-item-name {{
            grid-column: 1 / -1;
            font-size: 0.98rem;
            padding-bottom: 0.42rem;
            border-bottom: 1px solid rgba(36, 52, 71, 0.55);
        }}

        .m76-cell-label {{
            display: block;
            color: var(--m76-muted);
            font-size: 0.70rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            margin-bottom: 0.12rem;
        }}

        .m76-cell-val {{
            font-size: 0.90rem;
            font-weight: 600;
            color: var(--m76-text);
            word-break: break-word;
        }}

        .m76-nuke-bar {{
            flex-direction: column;
            align-items: flex-start;
            gap: 0.35rem;
        }}

        .m76-nuke-codes-list {{
            flex-direction: column;
            align-items: flex-start;
            gap: 0.35rem;
        }}

        .m76-nuke-silo {{
            display: inline-block;
            min-width: 3.9rem;
        }}

        .m76-align-right-desktop {{
            text-align: left !important;
            margin-top: 0.25rem;
        }}

        .m76-minerva-banner {{
            font-size: 0.82rem;
            padding: 0.35rem 0.72rem;
            border-radius: 12px;
        }}

        .m76-event-pill {{
            font-size: 0.78rem;
            padding: 0.26rem 0.64rem;
            border-radius: 12px;
        }}

        .st-key-headerLinkEvents [data-testid="stPageLink"],
        .st-key-headerLinkEvents a {{
            justify-content: flex-start !important;
            padding-left: 0 !important;
        }}

        .m76-page-heading {{
            font-size: 1.75rem;
            gap: 0.5rem;
        }}

        [data-testid="stMetric"] {{
            padding: 0.65rem 0.8rem;
        }}
    }}
    /* Reset CRT scanline overlay cleanly when switching from Pip-Boy to another theme */
    .stApp::after {{
        content: none;
    }}
    {hideListingsNavCSS}
    {tokens.get('extraCSS', '')}
    </style>
    """


def buildPillHTML(labelText: str, variant: str = "platform") -> str:
    """Returns a safe HTML span rendered as a sleek Vault-Tec pill badge."""
    allowedVariants = {
        "wts",
        "wtb",
        "platform",
        "currency",
        "bundle",
        "completed",
        "partial",
        "important",
        "cancelled",
    }
    safeVariant = variant if variant in allowedVariants else "platform"
    return f"<span class='m76-pill m76-pill-{safeVariant}'>{escape(str(labelText))}</span>"


def buildPlatformPillHTML(platformCode: str, themeKey: str | None = None) -> str:
    """Returns a color-coded Platform pill with its custom PC / PS / XB duotone SVG icon."""
    codeUpper = str(platformCode or "").strip().upper()
    platformStyleMap = {
        "PC": ("pc", "m76-pill-plat-pc"),
        "PS": ("ps", "m76-pill-plat-ps"),
        "XB": ("xb", "m76-pill-plat-xb"),
    }
    iconKey, cssClass = platformStyleMap.get(codeUpper, ("", "m76-pill-platform"))
    iconHTML = getIconSVG(iconKey, size=13, themeKey=themeKey) if iconKey else ""
    return f"<span class='m76-pill {cssClass}'>{iconHTML}<span>{escape(codeUpper)}</span></span>"


def isMobileRequest() -> bool:
    """Detects mobile clients via HTTP User-Agent header (zero JS round-trip, proxy-safe)."""
    try:
        reqHeaders = st.context.headers
        userAgent = (reqHeaders.get("User-Agent") or reqHeaders.get("user-agent") or "").lower()
    except Exception:
        return False
    mobileTokens = ("mobile", "android", "iphone", "ipod", "iemobile", "opera mini")
    return any(token in userAgent for token in mobileTokens)


def _stripStyleWrapper(styleBlockHTML: str) -> str:
    """Strips outer <style>...</style> tags so CSS can be served as a standalone .css asset."""
    trimmed = styleBlockHTML.strip()
    if trimmed.startswith("<style>"):
        trimmed = trimmed[len("<style>") :]
    if trimmed.endswith("</style>"):
        trimmed = trimmed[: -len("</style>")]
    return trimmed.strip() + "\n"


def _writeThemeFileIfChanged(themeKey: str, hideListingsNav: bool) -> str | None:
    """
    Writes dashboard/static/themes/<themeKey>.css atomically only when contents changed
    (avoiding unnecessary SD card writes on Raspberry Pi) and returns its versioned URL.
    """
    safeKey = themeKey if themeKey in allStaticThemeKeys else defaultThemeKey
    rawCSS = _stripStyleWrapper(buildThemeCSS(safeKey, hideListingsNav=hideListingsNav))
    cssHash = hashlib.sha256(rawCSS.encode("utf-8")).hexdigest()[:12]
    targetFile = themesStaticDir / f"{safeKey}.css"

    try:
        themesStaticDir.mkdir(parents=True, exist_ok=True)
        needsWrite = True
        if targetFile.exists():
            try:
                existingBytes = targetFile.read_bytes()
                if hashlib.sha256(existingBytes).hexdigest()[:12] == cssHash:
                    needsWrite = False
            except OSError:
                needsWrite = True
        if needsWrite:
            tmpFile = targetFile.with_suffix(".css.tmp")
            tmpFile.write_text(rawCSS, encoding="utf-8")
            tmpFile.replace(targetFile)
        return f"/app/static/themes/{safeKey}.css?v={cssHash}"
    except OSError:
        return None


@st.cache_resource
def ensureStaticThemeFiles(hideListingsNav: bool = True, seasonNumKey: int = 0) -> dict[str, str]:
    """
    Generates/verifies all 4 static theme CSS files once per server startup (or when
    the active Fallout 76 Season rotates) so browsers & Cloudflare Edge can cache them.
    """
    _ = seasonNumKey
    urlMap: dict[str, str] = {}
    for keyName in allStaticThemeKeys:
        staticURL = _writeThemeFileIfChanged(keyName, hideListingsNav=hideListingsNav)
        if staticURL:
            urlMap[keyName] = staticURL
    return urlMap


def applyActiveTheme(themeKey: str = defaultThemeKey, hideListingsNav: bool = False) -> None:
    """
    Applies the active terminal CSS theme via Streamlit's style-only st.html() event
    container (zero layout space in stMain) referencing the cached static stylesheet
    instead of streaming ~88 KB of inline CSS over WebSocket on every rerun.
    """
    safeKey = themeKey if themeKey in allStaticThemeKeys else defaultThemeKey
    activeSeasonNum, _ = getActiveSeasonInfo()
    themeURLMap = ensureStaticThemeFiles(
        hideListingsNav=hideListingsNav,
        seasonNumKey=activeSeasonNum,
    )
    cssURL = themeURLMap.get(safeKey)
    if cssURL:
        st.html(f'<style>@import url("{cssURL}");</style>')
    else:
        st.html(buildThemeCSS(safeKey, hideListingsNav=hideListingsNav))
