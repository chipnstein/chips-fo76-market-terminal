from html import escape
import streamlit as st

from dashboard.icons import buildIconDataURI, getIconSVG

# Modular theme registry driven by CSS custom properties (--m76-*).
# Adding new base themes (Pip-Boy CRT, Wasteland Industrial) or rotating seasonal
# themes (e.g. Season 27: You Are S.P.E.C.I.A.L.) later only requires adding a dict entry.
defaultThemeKey = "vaultTec"

themeRegistry: dict[str, dict[str, str]] = {
    "vaultTec": {
        "label": "Modern Vault-Tec Terminal",
        "bgBase": "#0d141c",
        "surface": "#141e29",
        "surfaceAlt": "#192634",
        "border": "#243447",
        "borderHover": "#3a5472",
        "textMain": "#e6edf3",
        "textMuted": "#94a7bc",
        "accent": "#f2c14e",
        "accentHover": "#ffd166",
        "accentInk": "#0d141c",
        "accentSoftBg": "rgba(242, 193, 78, 0.12)",
        "accentSoftBorder": "rgba(242, 193, 78, 0.30)",
        "wtsColor": "#38d975",
        "wtbColor": "#4ea8de",
        "linkColor": "#6ec1f7",
        "gridLine": "rgba(78, 168, 222, 0.045)",
        "glowPrimary": "rgba(78, 168, 222, 0.10)",
        "glowAccent": "rgba(242, 193, 78, 0.06)",
    },
}


def buildThemeCSS(themeKey: str = defaultThemeKey) -> str:
    """Generates pure-CSS custom properties and polished Vault-Tec component rules."""
    tokens = themeRegistry.get(themeKey, themeRegistry[defaultThemeKey])

    # Pre-encoded duotone Fallout SVG data-URIs for top-nav tabs, buttons & platform controls
    icoTrading = buildIconDataURI("trading", themeKey)
    icoListing = buildIconDataURI("listing", themeKey)
    icoMinerva = buildIconDataURI("minerva", themeKey)
    icoEvents = buildIconDataURI("events", themeKey)
    icoModeration = buildIconDataURI("moderation", themeKey)
    icoAbout = buildIconDataURI("about", themeKey)
    icoDisclaimer = buildIconDataURI("disclaimer", themeKey)
    icoProfile = buildIconDataURI("profile", themeKey)
    icoDonate = buildIconDataURI("donate", themeKey)
    icoPC = buildIconDataURI("pc", themeKey)
    icoPS = buildIconDataURI("ps", themeKey)
    icoXB = buildIconDataURI("xb", themeKey)

    return f"""
    <style>
    :root {{
        --m76-bg: {tokens['bgBase']};
        --m76-surface: {tokens['surface']};
        --m76-surface-alt: {tokens['surfaceAlt']};
        --m76-border: {tokens['border']};
        --m76-border-hover: {tokens['borderHover']};
        --m76-text: {tokens['textMain']};
        --m76-muted: {tokens['textMuted']};
        --m76-accent: {tokens['accent']};
        --m76-accent-hover: {tokens['accentHover']};
        --m76-accent-ink: {tokens['accentInk']};
        --m76-accent-soft-bg: {tokens['accentSoftBg']};
        --m76-accent-soft-border: {tokens['accentSoftBorder']};
        --m76-wts: {tokens['wtsColor']};
        --m76-wtb: {tokens['wtbColor']};
        --m76-link: {tokens['linkColor']};
        --m76-grid: {tokens['gridLine']};
        --m76-glow-primary: {tokens['glowPrimary']};
        --m76-glow-accent: {tokens['glowAccent']};
    }}

    /* Subtle Vault-Tec radial spotlight + faint architectural blueprint grid */
    .stApp {{
        background-color: var(--m76-bg);
        background-image:
            radial-gradient(ellipse 80% 45% at 50% -10%, var(--m76-glow-primary), transparent 70%),
            radial-gradient(ellipse 45% 35% at 88% 8%, var(--m76-glow-accent), transparent 65%),
            linear-gradient(var(--m76-grid) 1px, transparent 1px),
            linear-gradient(90deg, var(--m76-grid) 1px, transparent 1px);
        background-size: 100% 100%, 100% 100%, 40px 40px, 40px 40px;
        background-attachment: fixed;
    }}

    /* Sleek frosted top navigation bar with Vault-Tec Gold active underline */
    header[data-testid="stHeader"] {{
        background: rgba(13, 20, 28, 0.94) !important;
        backdrop-filter: blur(10px);
        border-bottom: 1px solid var(--m76-border);
        min-height: 4.35rem !important;
    }}

    /* Hide dev deploy button cleanly even in local dev mode */
    [data-testid="stAppDeployButton"] {{
        display: none !important;
    }}

    /* Prominent top-left logo sizing (full wide Market76.trade wordmark) */
    [data-testid="stLogo"] {{
        height: 2.55rem !important;
        width: auto !important;
        max-width: 23.5rem !important;
        object-fit: contain;
        margin-right: 0.9rem;
    }}

    /* Top navigation tabs: larger desktop sizing with Vault-Tec Gold active underline */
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
        background: rgba(242, 193, 78, 0.06) !important;
        border-bottom-color: rgba(242, 193, 78, 0.45) !important;
    }}

    header[data-testid="stHeader"] nav a[aria-current="page"],
    header[data-testid="stHeader"] [data-testid="stTopNavLink"][aria-current="page"] {{
        color: #ffffff !important;
        font-weight: 700 !important;
        background: transparent !important;
        border-bottom: 2.5px solid var(--m76-accent) !important;
    }}

    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button {{
        background: transparent !important;
        color: var(--m76-muted) !important;
        font-weight: 500 !important;
        font-size: 1.02rem !important;
        padding: 0.65rem 0.9rem !important;
    }}

    header[data-testid="stHeader"] [data-testid="stTopNavSection"] button:hover {{
        color: var(--m76-text) !important;
        background: rgba(242, 193, 78, 0.06) !important;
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

    /* Duotone Fallout SVG icons attached via CSS ::before to nav tabs, Info dropdown, mobile drawer & footer links */
    header[data-testid="stHeader"] a[href$="/"]::before,
    header[data-testid="stHeader"] a[href$="/listing"]::before,
    header[data-testid="stHeader"] a[href$="/minerva"]::before,
    header[data-testid="stHeader"] a[href$="/events"]::before,
    header[data-testid="stHeader"] a[href$="/moderation"]::before,
    [data-testid="stSidebar"] a[href$="/"]::before,
    [data-testid="stSidebar"] a[href$="/listing"]::before,
    [data-testid="stSidebar"] a[href$="/minerva"]::before,
    [data-testid="stSidebar"] a[href$="/events"]::before,
    [data-testid="stSidebar"] a[href$="/moderation"]::before,
    a[href$="/about"]::before,
    a[href$="/disclaimer"]::before,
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

    header[data-testid="stHeader"] a[href$="/listing"]::before,
    [data-testid="stSidebar"] a[href$="/listing"]::before {{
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

    header[data-testid="stHeader"] a[href$="/moderation"]::before,
    [data-testid="stSidebar"] a[href$="/moderation"]::before {{
        background-image: {icoModeration};
    }}

    a[href$="/about"]::before,
    .st-key-footerLinkAbout a::before {{
        background-image: {icoAbout};
    }}

    a[href$="/disclaimer"]::before,
    .st-key-footerLinkDisclaimer a::before {{
        background-image: {icoDisclaimer};
    }}

    /* Keyed Streamlit buttons with custom duotone SVGs centered right beside button text */
    .st-key-btnOpenProfile button [data-testid="stMarkdownContainer"] p,
    .st-key-btnFooterDonatePlaceholder button [data-testid="stMarkdownContainer"] p,
    .st-key-btnFooterDonateLink a [data-testid="stMarkdownContainer"] p {{
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 0.45rem;
    }}

    .st-key-btnOpenProfile button [data-testid="stMarkdownContainer"] p::before,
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

    .st-key-btnFooterDonatePlaceholder button [data-testid="stMarkdownContainer"] p::before,
    .st-key-btnFooterDonateLink a [data-testid="stMarkdownContainer"] p::before {{
        background-image: {icoDonate};
    }}

    /* Trading Platform Selector: custom PC / PS / XB SVG icons & signature platform colors */
    .st-key-tradingPlatformSelector button::before {{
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

    .st-key-tradingPlatformSelector button:nth-of-type(1)::before {{
        background-image: {icoPC};
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(2)::before {{
        background-image: {icoPS};
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(3)::before {{
        background-image: {icoXB};
    }}

    /* Active platform highlight matching each platform's signature color */
    .st-key-tradingPlatformSelector button:nth-of-type(1)[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: rgba(56, 189, 248, 0.22) !important;
        border-color: #38bdf8 !important;
        color: #e0f2fe !important;
    }}
    .st-key-tradingPlatformSelector button:nth-of-type(1)[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: #e0f2fe !important;
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(2)[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: rgba(37, 99, 235, 0.34) !important;
        border-color: #60a5fa !important;
        color: #eff6ff !important;
    }}
    .st-key-tradingPlatformSelector button:nth-of-type(2)[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: #eff6ff !important;
    }}

    .st-key-tradingPlatformSelector button:nth-of-type(3)[data-testid="stBaseButton-segmented_controlActive"] {{
        background-color: rgba(34, 197, 94, 0.24) !important;
        border-color: #38d975 !important;
        color: #ecfdf5 !important;
    }}
    .st-key-tradingPlatformSelector button:nth-of-type(3)[data-testid="stBaseButton-segmented_controlActive"] p {{
        color: #ecfdf5 !important;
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

    /* Clear top padding below the taller fixed navbar so header card top border never clips */
    .block-container {{
        padding-top: 4.5rem;
        padding-bottom: 2.5rem;
    }}

    /* Elevated card surfaces for bordered containers (Header, Listings, Minerva, About) */
    [data-testid="stVerticalBlockBorderWrapper"] {{
        background: linear-gradient(180deg, rgba(20, 30, 41, 0.96) 0%, rgba(16, 25, 35, 0.96) 100%);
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
        background: linear-gradient(180deg, var(--m76-surface) 0%, #111a24 100%);
        border: 1px solid var(--m76-border);
        border-top: 2px solid rgba(148, 167, 188, 0.45);
        border-radius: 10px;
        padding: 0.85rem 1rem;
        box-shadow: 0 3px 12px rgba(0, 0, 0, 0.22);
    }}

    /* Semantic column accents on 4-card KPI strips (Buy=Blue, Sell=Green, Ratio=Gold) */
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) [data-testid="stMetric"] {{
        border-top-color: rgba(78, 168, 222, 0.72);
    }}

    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(3) [data-testid="stMetric"] {{
        border-top-color: rgba(56, 217, 117, 0.72);
    }}

    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(4) [data-testid="stMetric"] {{
        border-top-color: rgba(242, 193, 78, 0.78);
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
        box-shadow: 0 0 14px rgba(242, 193, 78, 0.28);
    }}

    button[kind="primary"] p,
    [data-testid="stBaseButton-primary"] p,
    [data-testid="stLinkButton"] a[kind="primary"] p {{
        color: var(--m76-accent-ink) !important;
        font-weight: 600 !important;
    }}

    /* Secondary buttons with crisp steel-blue framing and subtle gold hover border */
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
        background-color: #1f3042 !important;
    }}

    /* Inline code chips — elevates Nuke Codes (Alpha/Bravo/Charlie) & version tags */
    code {{
        background-color: var(--m76-accent-soft-bg) !important;
        color: #f6d57a !important;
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
        background-color: rgba(20, 30, 41, 0.72);
        border: 1px solid var(--m76-border) !important;
        border-radius: 10px !important;
    }}

    /* Polished modals / dialogs */
    [data-testid="stDialog"] [role="dialog"] {{
        background: linear-gradient(180deg, #162230 0%, #101924 100%) !important;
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
        color: #f6d57a;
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
            max-width: 27.5rem !important;
            margin-right: 1.15rem;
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

        header[data-testid="stHeader"] [data-testid="stTopNavSection"] button {{
            font-size: 1.16rem !important;
            padding: 0.78rem 1.05rem !important;
        }}

        header[data-testid="stHeader"] a[href$="/"]::before,
        header[data-testid="stHeader"] a[href$="/listing"]::before,
        header[data-testid="stHeader"] a[href$="/minerva"]::before,
        header[data-testid="stHeader"] a[href$="/events"]::before,
        header[data-testid="stHeader"] a[href$="/moderation"]::before,
        a[href$="/about"]::before,
        a[href$="/disclaimer"]::before,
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
            height: 1.85rem !important;
            max-width: min(15.8rem, calc(100vw - 6.5rem)) !important;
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

        .m76-page-heading {{
            font-size: 1.75rem;
            gap: 0.5rem;
        }}

        [data-testid="stMetric"] {{
            padding: 0.65rem 0.8rem;
        }}
    }}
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
        "cancelled",
    }
    safeVariant = variant if variant in allowedVariants else "platform"
    return f"<span class='m76-pill m76-pill-{safeVariant}'>{escape(str(labelText))}</span>"


def buildPlatformPillHTML(platformCode: str, themeKey: str = defaultThemeKey) -> str:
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


def applyActiveTheme(themeKey: str = defaultThemeKey) -> None:
    """Injects the active Market76.trade CSS theme variables and component rules."""
    st.markdown(buildThemeCSS(themeKey), unsafe_allow_html=True)
