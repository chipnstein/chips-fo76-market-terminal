from html import escape
import json
from pathlib import Path
from urllib.parse import quote

import streamlit as st

rootDir = Path(__file__).resolve().parent.parent
seasonsCacheFile = rootDir / "data" / "seasons_calendar.json"

# Theme-proof duotone icon palette registry.
# Base themes remain permanently available; seasonal palettes are archived by season number
# so inactive seasons stay preserved for future reuse while the active 'seasonal' slot auto-rotates.
defaultIconThemeKey = "vaultTec"

iconPaletteRegistry: dict[str, dict[str, str]] = {
    "vaultTec": {
        "primary": "#f2c14e",      # Vault-Tec Gold
        "primarySoft": "#ffd97d",  # Highlight gold bevel
        "secondary": "#4ea8de",    # Vault Blue steel/blueprint accent
        "green": "#38d975",        # Pip-Boy green accent
        "surface": "#0d141c",      # Deep Vault navy cutout fill
    },
    "pipBoy": {
        "primary": "#38e878",      # Classic Pip-Boy phosphor emerald
        "primarySoft": "#7effad",  # Bright CRT highlight
        "secondary": "#1fa653",    # Deeper phosphor green accent
        "green": "#6dff9e",        # Glowing CRT pulse
        "surface": "#07100a",      # Deep CRT black-green cutout
    },
    "wasteland": {
        "primary": "#e07a38",      # Rusted Nuka-copper / industrial orange
        "primarySoft": "#f2aa6b",  # Warm brass highlight
        "secondary": "#c9a45c",    # Tarnished brass / weathered steel
        "green": "#84b86a",        # Muted wasteland olive-green
        "surface": "#131110",      # Charcoal gunmetal cutout
    },
}

# Archived & active seasonal duotone icon palettes indexed by Fallout 76 Season number.
# When a season ends, its palette remains archived here (inactive) for potential reuse.
seasonalIconPaletteCatalog: dict[int, dict[str, str]] = {
    27: {
        "primary": "#f7c948",      # Season 27 S.P.E.C.I.A.L. sunlit athletic gold
        "primarySoft": "#ffe184",  # Bright gold highlight
        "secondary": "#4f9cf9",    # Vibrant Vault-suit training cobalt
        "green": "#4ade80",        # Fresh obstacle-course turf green
        "surface": "#0c1726",      # Midnight Vault training blue cutout
    },
}


def _getSyncedSeasonNumber() -> int | None:
    """Reads the currently synced Fallout 76 season number from data/seasons_calendar.json."""
    if not seasonsCacheFile.exists():
        return None
    try:
        payload = json.loads(seasonsCacheFile.read_text(encoding="utf-8"))
        rawNum = (payload.get("season") or {}).get("season_number")
        return int(rawNum) if rawNum is not None else None
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _resolveCurrentThemeKey(explicitThemeKey: str | None) -> str:
    if explicitThemeKey:
        return explicitThemeKey
    sessionKey = st.session_state.get("activeThemeKey")
    return str(sessionKey) if sessionKey else defaultIconThemeKey


def resolveIconPalette(themeKey: str | None = None) -> dict[str, str]:
    """Resolves the duotone icon color palette for base themes or the active seasonal slot."""
    activeKey = _resolveCurrentThemeKey(themeKey)
    if activeKey == "seasonal":
        seasonNum = _getSyncedSeasonNumber()
        if seasonNum in seasonalIconPaletteCatalog:
            return seasonalIconPaletteCatalog[seasonNum]
        latestDefinedSeason = max(seasonalIconPaletteCatalog.keys())
        return seasonalIconPaletteCatalog[latestDefinedSeason]
    return iconPaletteRegistry.get(activeKey, iconPaletteRegistry[defaultIconThemeKey])


# All icons share a crisp 24x24 vector grid so they stay razor-sharp from 18px tabs to 34px titles.
iconTemplates: dict[str, str] = {
    # 1. Trading — Pip-Boy wrist terminal with glowing ECG / market pulse screen
    "trading": (
        '<path d="M4 5.2C4 4 5 3.2 6.2 3.2h8.6c1 0 1.8.6 2.1 1.4h1.9c1.2 0 2.2 1 2.2 2.2v9.6'
        'c0 1.2-1 2.2-2.2 2.2h-2.1l-1.5 1.8c-.4.5-1 .8-1.7.8H8.5c-.7 0-1.3-.3-1.7-.8l-1.3-1.8H4'
        'c-1.1 0-2-.9-2-2V7.2c0-1.1.9-2 2-2Z" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.65" stroke-linejoin="round"/>'
        '<rect x="4.6" y="5.8" width="10.4" height="9.4" rx="2" '
        'fill="{secondary}" fill-opacity="0.18" stroke="{primary}" stroke-width="1.35"/>'
        '<path d="M5.8 10.6h2.2l1.2-2.8 1.5 5.4 1.3-2.6h2" '
        'fill="none" stroke="{green}" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"/>'
        '<rect x="17.2" y="6.2" width="1.8" height="1.2" rx="0.4" fill="{primary}"/>'
        '<rect x="17.2" y="8.4" width="1.8" height="1.2" rx="0.4" fill="{secondary}"/>'
        '<circle cx="18.1" cy="13.8" r="1.4" fill="{surface}" stroke="{primary}" stroke-width="1.3"/>'
        '<rect x="8.2" y="17.4" width="5.2" height="2" rx="0.8" fill="{secondary}" fill-opacity="0.65"/>'
    ),
    # 2. Listings — Iconic Fallout 76 Leader Bobblehead behind Vault-Tec podium & vintage mic
    "listing": (
        # Round Vault-Tec pedestal base
        '<ellipse cx="12" cy="21.4" rx="6.2" ry="1.6" fill="{surface}" stroke="{primary}" stroke-width="1.35"/>'
        # Vault Blue suit shoulders + outstretched presenting arm on left + hand on hip on right
        '<path d="M3.4 11.4l4.4.8c.7-.9 1.9-1.4 3.4-1.4h1.6c2.2 0 3.8 1 4.4 2.7l.7 1.8-1.9 1.1" '
        'fill="{secondary}" fill-opacity="0.72" stroke="{secondary}" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>'
        '<circle cx="3.2" cy="11.1" r="1.05" fill="{primarySoft}"/>'
        # Yellow Vault suit collar/stripe
        '<path d="M10.4 10.9L12 12.6l1.6-1.7" fill="none" stroke="{primary}" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"/>'
        # Tapered speaker podium in foreground
        '<polygon points="7.2,13.4 16.8,13.4 15.1,20.8 8.9,20.8" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.5" stroke-linejoin="round"/>'
        '<polygon points="8.4,14.5 15.6,14.5 14.3,19.8 9.7,19.8" fill="{primary}" fill-opacity="0.16"/>'
        # Vintage microphone rising from top of podium
        '<line x1="12.6" y1="13.4" x2="12.6" y2="11.5" stroke="{primarySoft}" stroke-width="1.3" stroke-linecap="round"/>'
        '<ellipse cx="12.6" cy="10.7" rx="1.45" ry="1.15" fill="{primarySoft}" stroke="{surface}" stroke-width="0.6"/>'
        '<line x1="11.5" y1="10.7" x2="13.7" y2="10.7" stroke="{surface}" stroke-width="0.7"/>'
        # Oversized Vault Boy head + iconic swooped golden hair curl + big grin
        '<circle cx="12.2" cy="6.2" r="3.6" fill="{primarySoft}" stroke="{primary}" stroke-width="0.9"/>'
        '<path d="M8.3 5.2C8 3.2 9.4 1.9 11.4 2.3c.7-.9 2.2-.9 3.1-.1 1 .8 1.5 2 1.3 3.4-.9-.9-2.2-1.4-3.7-1.4-1.5 0-2.8.4-3.8 1Z" '
        'fill="{primary}"/>'
        '<circle cx="10.8" cy="6.1" r="0.55" fill="{surface}"/>'
        '<circle cx="13.4" cy="6.1" r="0.55" fill="{surface}"/>'
        '<path d="M10.5 7.7c.9.8 2.4.8 3.3 0" fill="none" stroke="{surface}" stroke-width="1.15" stroke-linecap="round"/>'
    ),
    # 3. Minerva — Gleaming stacked Gold Bullion bars
    "minerva": (
        '<path d="M2.2 18.8l1.6-4.8h6.4l1.6 4.8H2.2Z" '
        'fill="{primary}" stroke="{surface}" stroke-width="0.9" stroke-linejoin="round"/>'
        '<path d="M12.2 18.8l1.6-4.8h6.4l1.6 4.8h-9.6Z" '
        'fill="{primary}" stroke="{surface}" stroke-width="0.9" stroke-linejoin="round"/>'
        '<path d="M7.2 13.6l1.7-5h6.2l1.7 5H7.2Z" '
        'fill="{primarySoft}" stroke="{surface}" stroke-width="0.9" stroke-linejoin="round"/>'
        '<path d="M9.6 10.2h4.8" stroke="{surface}" stroke-width="1.15" stroke-linecap="round" opacity="0.65"/>'
        '<path d="M4.6 15.6h4.2M14.6 15.6h4.2" stroke="{surface}" stroke-width="1.1" stroke-linecap="round" opacity="0.55"/>'
        '<path d="M19.5 4.2v3M18 5.7h3" stroke="{secondary}" stroke-width="1.45" stroke-linecap="round"/>'
        '<path d="M5 5.4v2M4 6.4h2" stroke="{primarySoft}" stroke-width="1.25" stroke-linecap="round"/>'
    ),
    # 4. Events — Fallout 76 Vault Calendar with crisp vector "76" inside
    "events": (
        '<rect x="2.8" y="4.5" width="18.4" height="17" rx="2.4" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.6"/>'
        '<path d="M2.8 8.8h18.4V6.9c0-1.3-1.1-2.4-2.4-2.4H5.2c-1.3 0-2.4 1.1-2.4 2.4v1.9Z" '
        'fill="{secondary}" fill-opacity="0.45"/>'
        '<line x1="2.8" y1="9" x2="21.2" y2="9" stroke="{primary}" stroke-width="1.35"/>'
        '<line x1="7.8" y1="2.3" x2="7.8" y2="6.2" stroke="{primarySoft}" stroke-width="1.9" stroke-linecap="round"/>'
        '<line x1="16.2" y1="2.3" x2="16.2" y2="6.2" stroke="{primarySoft}" stroke-width="1.9" stroke-linecap="round"/>'
        # Vector "7"
        '<path d="M6.4 12.2h4.6l-2.8 6.4" fill="none" stroke="{primary}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"/>'
        # Vector "6"
        '<path d="M16.8 12.6c-.4-.4-1-.6-1.7-.6-1.5 0-2.5 1.2-2.5 3.3 0 2 .9 3.3 2.5 3.3 1.4 0 2.3-.9 2.3-2.2 0-1.2-.9-2.1-2.2-2.1-.9 0-1.6.4-2 1" '
        'fill="none" stroke="{primary}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    # 5. Moderation — Ogua Monster Carapace Shield (hexagonal shell plates)
    "moderation": (
        '<path d="M12 2.2C17.2 2.2 20.2 5.4 20.2 10.8c0 5.6-3.7 9.4-8.2 11-4.5-1.6-8.2-5.4-8.2-11C3.8 5.4 6.8 2.2 12 2.2Z" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M12 4.6c3.8 0 6 2.3 6 6.2 0 4.1-2.6 7-6 8.3-3.4-1.3-6-4.2-6-8.3 0-3.9 2.2-6.2 6-6.2Z" '
        'fill="{secondary}" fill-opacity="0.16" stroke="{primary}" stroke-width="1.2"/>'
        '<polygon points="10.2,6.4 13.8,6.4 15.2,9.2 13.8,11.6 10.2,11.6 8.8,9.2" '
        'fill="{primary}" fill-opacity="0.22" stroke="{primary}" stroke-width="1.2" stroke-linejoin="round"/>'
        '<polygon points="10.2,11.6 13.8,11.6 15,14.4 13.4,16.8 10.6,16.8 9,14.4" '
        'fill="{primary}" fill-opacity="0.22" stroke="{primary}" stroke-width="1.2" stroke-linejoin="round"/>'
        '<path d="M10.2 6.4L8.4 5.2M13.8 6.4l1.8-1.2M8.8 9.2H6.2M15.2 9.2h2.6M9 14.4l-2.3.8M15 14.4l2.3.8M12 16.8v2.2" '
        'stroke="{primary}" stroke-width="1.15" stroke-linecap="round"/>'
    ),
    # 6. About & Credits — Fallout 76 Plans spiral binder with blueprint sheets peeking out
    "about": (
        '<path d="M9 4.5l4.8-2 2.4 4.2-6.4 1.6Z" fill="{secondary}" fill-opacity="0.72" stroke="{secondary}" stroke-width="0.9" stroke-linejoin="round"/>'
        '<path d="M14.4 5.8l4.2-1.8 2.4 5.2-4.8 2.2Z" fill="{secondary}" fill-opacity="0.55" stroke="{secondary}" stroke-width="0.9" stroke-linejoin="round"/>'
        '<path d="M6.4 19.6l4.6 2.1 1.6-2.4-5.2-.8Z" fill="{secondary}" fill-opacity="0.65"/>'
        '<rect x="5.4" y="4.8" width="12.2" height="15.2" rx="1.4" '
        'fill="{green}" fill-opacity="0.28" stroke="{primary}" stroke-width="1.5"/>'
        '<path d="M3.6 7.4h3.2M3.6 10.2h3.2M3.6 13h3.2M3.6 15.8h3.2M3.6 18.2h3.2" '
        'stroke="{primarySoft}" stroke-width="1.45" stroke-linecap="round"/>'
        '<line x1="9.2" y1="9.2" x2="15" y2="9.2" stroke="{primary}" stroke-width="1.2" stroke-linecap="round" opacity="0.8"/>'
        '<line x1="9.2" y1="12.2" x2="14.2" y2="12.2" stroke="{secondary}" stroke-width="1.2" stroke-linecap="round"/>'
    ),
    # 7. Disclaimer & T&Cs — Brotherhood of Steel winged gear-and-sword emblem
    "disclaimer": (
        '<circle cx="12" cy="10.2" r="6.4" fill="none" stroke="{secondary}" stroke-width="1.1" stroke-dasharray="14 6" opacity="0.8"/>'
        '<path d="M14.2 6.8a3.6 3.6 0 0 1 0 6.8" fill="none" stroke="{secondary}" stroke-width="2.1" stroke-dasharray="2.1 1.3"/>'
        '<circle cx="8.6" cy="9.2" r="1.4" fill="none" stroke="{secondary}" stroke-width="1.3"/>'
        '<circle cx="9.2" cy="12.5" r="1.2" fill="none" stroke="{secondary}" stroke-width="1.2"/>'
        '<path d="M10 18.6C5.6 18 3.2 14.6 3 9.4c1.3 2.4 2.7 3.6 4.8 4.4-1.3.4-2.1 0-3-.6.9 2.2 2.8 3.6 5.2 3.8Z" '
        'fill="{primary}"/>'
        '<path d="M14 18.6c4.4-.6 6.8-4 7-9.2-1.3 2.4-2.7 3.6-4.8 4.4 1.3.4 2.1 0 3-.6-.9 2.2-2.8 3.6-5.2 3.8Z" '
        'fill="{primary}"/>'
        '<path d="M12 2.2l1.1 14.4h-2.2L12 2.2Z" fill="{primarySoft}"/>'
        '<path d="M9.4 17.6h5.2M12 16.6v5.1" stroke="{primary}" stroke-width="1.75" stroke-linecap="round"/>'
        '<circle cx="12" cy="21.6" r="1" fill="{primarySoft}"/>'
    ),
    # 8. Report a Bug — Stylized Fallout Radroach
    "bug": (
        '<path d="M10.4 6.2C9.2 4 7 2.8 4.8 2.6M13.6 6.2C14.8 4 17 2.8 19.2 2.6" '
        'fill="none" stroke="{primarySoft}" stroke-width="1.35" stroke-linecap="round"/>'
        '<ellipse cx="12" cy="6.6" rx="2.4" ry="1.8" fill="{secondary}" stroke="{primary}" stroke-width="1.2"/>'
        '<ellipse cx="12" cy="14" rx="4.2" ry="6.2" fill="{primary}" fill-opacity="0.28" stroke="{primary}" stroke-width="1.6"/>'
        '<path d="M8.4 11.8h7.2M8.2 14.6h7.6M8.8 17.3h6.4" stroke="{primary}" stroke-width="1.15" stroke-linecap="round"/>'
        '<line x1="12" y1="8.4" x2="12" y2="19.6" stroke="{secondary}" stroke-width="1.1" opacity="0.75"/>'
        '<path d="M8 10.6L4.6 8.8M7.6 13.8H3.8M8.4 17.2l-3.6 2.2M16 10.6l3.4-1.8M16.4 13.8h3.8M15.6 17.2l3.6 2.2" '
        'stroke="{primary}" stroke-width="1.45" stroke-linecap="round"/>'
    ),
    # 9. Donate — Iconic serrated Nuka Bottle Cap
    "donate": (
        '<polygon points="12,1.8 14,3.4 16.5,2.7 17.5,5 20,5.5 19.8,8 21.8,9.6 20.5,11.9 21.8,14.2 19.8,15.8 '
        '20,18.3 17.5,18.8 16.5,21.1 14,20.4 12,22 10,20.4 7.5,21.1 6.5,18.8 4,18.3 4.2,15.8 2.2,14.2 '
        '3.5,11.9 2.2,9.6 4.2,8 4,5.5 6.5,5 7.5,2.7 10,3.4" '
        'fill="{primary}" stroke="{primarySoft}" stroke-width="0.7" stroke-linejoin="round"/>'
        '<circle cx="12" cy="11.9" r="6.3" fill="{surface}" stroke="{primarySoft}" stroke-width="1.1"/>'
        '<path d="M8.6 9.8a4.2 4.2 0 0 1 6.4-.8" fill="none" stroke="{secondary}" stroke-width="1.45" stroke-linecap="round"/>'
        '<polygon points="12,8.8 12.9,11 15.2,11.2 13.4,12.7 14,15 12,13.7 10,15 10.6,12.7 8.8,11.2 11.1,11" '
        'fill="{primary}"/>'
    ),
    # 10. Profile — Vault Citizen ID Card
    "profile": (
        '<rect x="2.2" y="4.2" width="19.6" height="15.6" rx="2.4" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.6"/>'
        '<path d="M2.2 7.6h19.6V6.6c0-1.3-1.1-2.4-2.4-2.4H4.6c-1.3 0-2.4 1.1-2.4 2.4v1Z" '
        'fill="{secondary}" fill-opacity="0.5"/>'
        '<circle cx="8.2" cy="11.4" r="2.1" fill="{primary}"/>'
        '<path d="M4.8 17.4c.4-2.1 1.8-3.1 3.4-3.1s3 1 3.4 3.1" '
        'fill="{secondary}" fill-opacity="0.55" stroke="{primary}" stroke-width="1.25" stroke-linecap="round"/>'
        '<line x1="13.4" y1="11.2" x2="19" y2="11.2" stroke="{primary}" stroke-width="1.6" stroke-linecap="round"/>'
        '<line x1="13.4" y1="14.2" x2="18.2" y2="14.2" stroke="{secondary}" stroke-width="1.45" stroke-linecap="round"/>'
        '<line x1="13.4" y1="16.8" x2="16.8" y2="16.8" stroke="{secondary}" stroke-width="1.35" stroke-linecap="round" opacity="0.75"/>'
    ),
    # 11. Nuke Codes — Vault-Tec Radiation Trefoil
    "nuke": (
        '<circle cx="12" cy="12" r="9.6" fill="{surface}" stroke="{secondary}" stroke-width="1.25" opacity="0.85"/>'
        '<path d="M12 12L7.4 4.2a9 9 0 0 1 9.2 0L12 12Z" fill="{primary}"/>'
        '<path d="M12 12l9 0a9 9 0 0 1-4.5 7.8L12 12Z" fill="{primary}"/>'
        '<path d="M12 12l-4.5 7.8A9 9 0 0 1 3 12h9Z" fill="{primary}"/>'
        '<circle cx="12" cy="12" r="3.2" fill="{surface}"/>'
        '<circle cx="12" cy="12" r="1.9" fill="{primarySoft}"/>'
    ),
    # 12. Admin / Overseer — Precision Vault-Tec Gear with Star
    "admin": (
        '<path d="M10.4 2.4h3.2l.5 2.1c.6.2 1.2.4 1.7.8l1.9-1.1 2.2 2.2-1.1 1.9c.3.5.6 1.1.8 1.7l2.1.5v3.2l-2.1.5'
        'c-.2.6-.4 1.2-.8 1.7l1.1 1.9-2.2 2.2-1.9-1.1c-.5.3-1.1.6-1.7.8l-.5 2.1h-3.2l-.5-2.1c-.6-.2-1.2-.4-1.7-.8'
        'l-1.9 1.1-2.2-2.2 1.1-1.9c-.3-.5-.6-1.1-.8-1.7l-2.1-.5v-3.2l2.1-.5c.2-.6.4-1.2.8-1.7L4.1 6.4l2.2-2.2 1.9 1.1'
        'c.5-.3 1.1-.6 1.7-.8l.5-2.1Z" fill="{primary}"/>'
        '<circle cx="12" cy="12" r="5.6" fill="{surface}"/>'
        '<polygon points="12,7.6 13.2,10.5 16.2,10.7 13.9,12.7 14.6,15.7 12,14.1 9.4,15.7 10.1,12.7 7.8,10.7 10.8,10.5" '
        'fill="{secondary}"/>'
    ),
    # 13. Platform PC — Retro Vault-Tec Desktop Monitor Terminal (Cyan accent)
    "pc": (
        '<rect x="2.5" y="3.5" width="19" height="13" rx="2.2" '
        'fill="{surface}" stroke="#5cc8ff" stroke-width="1.75"/>'
        '<rect x="5" y="6" width="14" height="8" rx="1" fill="#5cc8ff" fill-opacity="0.22"/>'
        '<path d="M7.2 9.4l2 1.6-2 1.6M10.8 12.6h4.2" fill="none" stroke="#5cc8ff" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M9.5 16.5v3M14.5 16.5v3M7 20h10" stroke="#5cc8ff" stroke-width="1.75" stroke-linecap="round"/>'
    ),
    # 14. Platform PlayStation (PS) — Stylized Dual-Grip Console Pad (Cobalt Blue accent)
    "ps": (
        '<path d="M6.6 7h10.8c2.1 0 3.6 1.6 4 4.1l.7 4.4c.3 1.8-.9 3.3-2.5 3.3-1 0-1.9-.5-2.5-1.4l-1.3-1.9H8.2l-1.3 1.9'
        'c-.6.9-1.5 1.4-2.5 1.4-1.6 0-2.8-1.5-2.5-3.3l.7-4.4C3 8.6 4.5 7 6.6 7Z" '
        'fill="{surface}" stroke="#6ea8ff" stroke-width="1.65" stroke-linejoin="round"/>'
        '<path d="M6.4 11.4h3.2M8 9.8v3.2" stroke="#6ea8ff" stroke-width="1.5" stroke-linecap="round"/>'
        '<circle cx="16.2" cy="10.2" r="0.95" fill="#6ea8ff"/>'
        '<circle cx="17.8" cy="11.8" r="0.95" fill="#9cc3ff"/>'
        '<circle cx="16.2" cy="13.4" r="0.95" fill="#6ea8ff"/>'
        '<circle cx="14.6" cy="11.8" r="0.95" fill="#9cc3ff"/>'
    ),
    # 15. Platform Xbox (XB) — Stylized Crossed-Arc Console Sphere (Emerald Green accent)
    "xb": (
        '<circle cx="12" cy="12" r="9.4" fill="{surface}" stroke="#52ee8d" stroke-width="1.7"/>'
        '<path d="M6.4 6.8c2.2 1.6 4 3.4 5.6 5.6 1.6-2.2 3.4-4 5.6-5.6" '
        'fill="none" stroke="#52ee8d" stroke-width="1.8" stroke-linecap="round"/>'
        '<path d="M6.2 17.6c1.5-2.6 3.5-4.7 5.8-6.4 2.3 1.7 4.3 3.8 5.8 6.4" '
        'fill="none" stroke="#52ee8d" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    # 16. Theme Switcher — Vault-Tec Terminal Palette Swatch Dial
    "theme": (
        '<path d="M12 2.4c-5.4 0-9.6 4-9.6 9.1 0 4.6 3.5 8.1 8 8.1h1.5c1.1 0 2-.9 2-2 0-.5-.2-1-.5-1.3'
        '-.3-.4-.5-.8-.5-1.3 0-1.1.9-2 2-2h1.9c2.7 0 4.8-2.1 4.8-4.8C21.6 5.6 17.3 2.4 12 2.4Z" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.65" stroke-linejoin="round"/>'
        '<circle cx="7.4" cy="10.4" r="1.45" fill="{primary}"/>'
        '<circle cx="10.8" cy="6.8" r="1.45" fill="{secondary}"/>'
        '<circle cx="15.4" cy="7.4" r="1.45" fill="{green}"/>'
        '<circle cx="17.2" cy="11.2" r="1.3" fill="{primarySoft}"/>'
    ),
    # 17. Atomic Shop — Fallout Atom Nucleus with 3 Tilted Orbital Rings & Electrons
    "shop": (
        '<circle cx="12" cy="12" r="9.4" fill="{surface}" fill-opacity="0.65"/>'
        '<ellipse cx="12" cy="12" rx="9.4" ry="3.7" fill="none" stroke="{secondary}" stroke-width="1.5"/>'
        '<ellipse cx="12" cy="12" rx="9.4" ry="3.7" transform="rotate(60 12 12)" '
        'fill="none" stroke="{primary}" stroke-width="1.55"/>'
        '<ellipse cx="12" cy="12" rx="9.4" ry="3.7" transform="rotate(-60 12 12)" '
        'fill="none" stroke="{primary}" stroke-width="1.55"/>'
        '<circle cx="12" cy="12" r="2.75" fill="{primary}" stroke="{surface}" stroke-width="0.7"/>'
        '<circle cx="12" cy="12" r="1.25" fill="{primarySoft}"/>'
        '<circle cx="20.6" cy="12" r="1.25" fill="{green}"/>'
        '<circle cx="7.6" cy="4.4" r="1.15" fill="{primarySoft}"/>'
        '<circle cx="7.6" cy="19.6" r="1.15" fill="{secondary}"/>'
    ),
    # 18. Server Status — Fallout Radio Relay Tower with Live Broadcast Waves
    "status": (
        '<path d="M12 10.5L8.2 21h7.6L12 10.5Z" fill="{surface}" stroke="{primary}" '
        'stroke-width="1.65" stroke-linejoin="round"/>'
        '<line x1="9.6" y1="17.2" x2="14.4" y2="17.2" stroke="{primarySoft}" stroke-width="1.35" stroke-linecap="round"/>'
        '<line x1="6.4" y1="21" x2="17.6" y2="21" stroke="{primary}" stroke-width="1.65" stroke-linecap="round"/>'
        '<circle cx="12" cy="9.2" r="2.1" fill="{green}" stroke="{surface}" stroke-width="0.7"/>'
        '<path d="M8.1 6.4a5.6 5.6 0 0 0 0 5.6M15.9 6.4a5.6 5.6 0 0 1 0 5.6" '
        'fill="none" stroke="{secondary}" stroke-width="1.55" stroke-linecap="round"/>'
        '<path d="M5.4 4.2a9.2 9.2 0 0 0 0 10M18.6 4.2a9.2 9.2 0 0 1 0 10" '
        'fill="none" stroke="{primary}" stroke-width="1.45" stroke-linecap="round" opacity="0.82"/>'
    ),
    # 19. Vendor Shop — Fallout 76 C.A.M.P. Mobile Deployment Module & Awning Box
    "vendor": (
        '<path d="M8.8 6.8V5.1c0-1 .8-1.8 1.8-1.8h2.8c1 0 1.8.8 1.8 1.8v1.7" '
        'fill="none" stroke="{primarySoft}" stroke-width="1.55" stroke-linecap="round"/>'
        '<line x1="18.2" y1="6.8" x2="19.6" y2="2.6" stroke="{secondary}" stroke-width="1.55" stroke-linecap="round"/>'
        '<circle cx="19.8" cy="2.4" r="1.15" fill="{green}"/>'
        '<rect x="2.8" y="6.8" width="18.4" height="13.8" rx="2.2" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.65" stroke-linejoin="round"/>'
        '<path d="M2.8 10.6h18.4V9c0-1.2-1-2.2-2.2-2.2H5C3.8 6.8 2.8 7.8 2.8 9v1.6Z" '
        'fill="{secondary}" fill-opacity="0.38"/>'
        '<line x1="2.8" y1="10.8" x2="21.2" y2="10.8" stroke="{primary}" stroke-width="1.35"/>'
        '<rect x="5.4" y="13.2" width="6.2" height="4.8" rx="1" '
        'fill="{primary}" fill-opacity="0.18" stroke="{primarySoft}" stroke-width="1.2"/>'
        '<circle cx="15.8" cy="15.6" r="2.2" fill="{surface}" stroke="{green}" stroke-width="1.45"/>'
        '<circle cx="15.8" cy="15.6" r="0.85" fill="{green}"/>'
    ),
    # 20. My Stash — Angled 3D Vault-Tec Stash Crate (Option 1B)
    "stashBox": (
        '<path d="M4.6 4.4h14.8l2.4 4.2v10.2c0 1-.8 1.8-1.8 1.8H4c-1 0-1.8-.8-1.8-1.8V8.6l2.4-4.2Z" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.55" stroke-linejoin="round"/>'
        '<polygon points="4.6,4.4 19.4,4.4 21.8,8.6 2.2,8.6" '
        'fill="{secondary}" fill-opacity="0.48" stroke="{secondary}" stroke-width="1"/>'
        '<rect x="3" y="8.8" width="18" height="11" rx="0.8" fill="{secondary}" fill-opacity="0.24"/>'
        '<line x1="7.4" y1="6.4" x2="16.6" y2="6.4" stroke="{primarySoft}" stroke-width="1.55" stroke-linecap="round"/>'
        '<line x1="2.2" y1="11.2" x2="21.8" y2="11.2" stroke="{surface}" stroke-width="2.1"/>'
        '<line x1="2.2" y1="11.2" x2="21.8" y2="11.2" stroke="{primary}" stroke-width="1.2"/>'
        '<rect x="5" y="9.2" width="2.4" height="3.2" rx="0.5" fill="{primary}"/>'
        '<rect x="16.6" y="9.2" width="2.4" height="3.2" rx="0.5" fill="{primary}"/>'
        '<line x1="9" y1="15.8" x2="15" y2="15.8" stroke="{primary}" stroke-width="1.8" stroke-linecap="round"/>'
        '<line x1="7.2" y1="12.5" x2="7.2" y2="19.6" stroke="{secondary}" stroke-width="1" opacity="0.6"/>'
        '<line x1="16.8" y1="12.5" x2="16.8" y2="19.6" stroke="{secondary}" stroke-width="1" opacity="0.6"/>'
    ),
    # 21. Trade Tracker — Dual-Tube Nixie Code Counter Transceiver (Option 2B)
    "tradeTracker": (
        '<line x1="19.8" y1="3" x2="19.8" y2="18.6" stroke="{secondary}" stroke-width="1.65" stroke-linecap="round"/>'
        '<circle cx="19.8" cy="3" r="1.2" fill="{green}"/>'
        '<path d="M16.4 17.8h3.4" stroke="{secondary}" stroke-width="2" stroke-linecap="round"/>'
        '<rect x="3.4" y="4" width="13.2" height="16.6" rx="2.1" fill="{surface}" stroke="{primary}" stroke-width="1.6"/>'
        '<rect x="5.4" y="6.2" width="4" height="7.6" rx="1" fill="{primary}" fill-opacity="0.2" stroke="{primarySoft}" stroke-width="1.15"/>'
        '<rect x="10.6" y="6.2" width="4" height="7.6" rx="1" fill="{primary}" fill-opacity="0.2" stroke="{primarySoft}" stroke-width="1.15"/>'
        '<path d="M6.4 8.2h2l-1.2 3.8" fill="none" stroke="{primarySoft}" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M13.5 8.5c-.4-.3-1.2-.3-1.6.3-.3.6-.3 1.7.1 2.2.4.5 1.3.4 1.6-.2.2-.5-.1-1.1-.7-1.1-.4 0-.8.2-1 .5" '
        'fill="none" stroke="{primarySoft}" stroke-width="1.3" stroke-linecap="round"/>'
        '<rect x="5.4" y="15.8" width="9.2" height="2.4" rx="0.7" fill="{secondary}" fill-opacity="0.75"/>'
    ),
    # 22. Stash Import — Data Uplink Tray (Option 3C)
    "stashImport": (
        '<path d="M12 3v11.2M7.8 10.6L12 14.8l4.2-4.2" fill="none" stroke="{green}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M3.2 14.2v4.4c0 1.2 1 2.2 2.2 2.2h13.2c1.2 0 2.2-1 2.2-2.2v-4.4" '
        'fill="none" stroke="{primary}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"/>'
        '<rect x="6.2" y="17.2" width="11.6" height="1.8" rx="0.8" fill="{secondary}" fill-opacity="0.7"/>'
    ),
    # 23. PC Import — Sloped RobCo Vault-Tec Terminal (Option 4A)
    "robcoTerminal": (
        '<path d="M5 2.8h14l1.6 10.6 1 5.4c.1 1-.6 1.8-1.6 1.8H4c-1 0-1.7-.8-1.6-1.8l1-5.4L5 2.8Z" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.55" stroke-linejoin="round"/>'
        '<rect x="6.4" y="4.8" width="11.2" height="7.4" rx="1.4" fill="{green}" fill-opacity="0.22" stroke="{green}" stroke-width="1.35"/>'
        '<path d="M8.4 7.4l1.6 1.3-1.6 1.3M11.2 10h3.6" fill="none" stroke="{green}" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>'
        '<rect x="9.6" y="13.4" width="4.8" height="1.6" rx="0.4" fill="{primary}" fill-opacity="0.75"/>'
        '<path d="M5.6 16.8h12.8M6.2 18.8h11.6" stroke="{secondary}" stroke-width="1.55" stroke-linecap="round" stroke-dasharray="2 1.8"/>'
    ),
    # 24. Console / Screenshot OCR — ProSnap Deluxe Camera + OCR Scan Corners (Option 5C)
    "prosnapOCR": (
        '<path d="M2 5.4V3h2.4M22 5.4V3h-2.4M2 18.6V21h2.4M22 18.6V21h-2.4" '
        'fill="none" stroke="{green}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
        '<rect x="6.4" y="4.8" width="2.2" height="1.8" rx="0.5" fill="{primarySoft}"/>'
        '<rect x="14.6" y="4.8" width="3.2" height="1.8" rx="0.5" fill="{secondary}"/>'
        '<rect x="4" y="6.6" width="16" height="11.6" rx="1.8" fill="{surface}" stroke="{primary}" stroke-width="1.55"/>'
        '<circle cx="8.2" cy="9.2" r="1.4" fill="{surface}" stroke="{secondary}" stroke-width="1.2"/>'
        '<circle cx="14.2" cy="13" r="3.6" fill="{surface}" stroke="{primary}" stroke-width="1.55"/>'
        '<circle cx="14.2" cy="13" r="1.8" fill="{green}" fill-opacity="0.35" stroke="{green}" stroke-width="1.2"/>'
        '<line x1="6.4" y1="14.8" x2="9.2" y2="14.8" stroke="{primarySoft}" stroke-width="1.4" stroke-linecap="round"/>'
    ),
    # 25. Quick Guide — Vault-Tec Ringed Terminal Help Badge
    "guide": (
        '<circle cx="12" cy="12" r="9.4" fill="{surface}" stroke="{primary}" stroke-width="1.75"/>'
        '<circle cx="12" cy="12" r="7.1" fill="{secondary}" fill-opacity="0.16"/>'
        '<path d="M9.6 9.3a2.5 2.5 0 0 1 4.9.7c0 1.4-1.8 1.9-2.3 2.6-.2.3-.2.7-.2 1.1" '
        'fill="none" stroke="{primarySoft}" stroke-width="1.85" stroke-linecap="round"/>'
        '<circle cx="12" cy="16.9" r="1.2" fill="{green}"/>'
    ),
    # 26. Interactive Map - Folded Appalachia Vault-Tec Map with Spawn Target Pin
    "map": (
        '<polygon points="2.6,6.2 8.8,3.8 15.2,6.2 21.4,3.8 21.4,17.8 15.2,20.2 8.8,17.8 2.6,20.2" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.55" stroke-linejoin="round"/>'
        '<polygon points="8.8,3.8 15.2,6.2 15.2,20.2 8.8,17.8" fill="{secondary}" fill-opacity="0.22"/>'
        '<line x1="8.8" y1="3.8" x2="8.8" y2="17.8" stroke="{primary}" stroke-width="1.25" stroke-opacity="0.78"/>'
        '<line x1="15.2" y1="6.2" x2="15.2" y2="20.2" stroke="{primary}" stroke-width="1.25" stroke-opacity="0.78"/>'
        '<path d="M12 6.8a3.2 3.2 0 0 1 3.2 3.2c0 2.3-3.2 5.4-3.2 5.4S8.8 12.3 8.8 10A3.2 3.2 0 0 1 12 6.8Z" '
        'fill="{green}" fill-opacity="0.28" stroke="{green}" stroke-width="1.45" stroke-linejoin="round"/>'
        '<circle cx="12" cy="10" r="1.15" fill="{primarySoft}"/>'
    ),
    # 27. Daily & Weekly Challenges - Vault-Tec S.C.O.R.E. Star Crest
    "challenges": (
        '<circle cx="12" cy="12" r="9.2" fill="{surface}" stroke="{primary}" stroke-width="1.6"/>'
        '<circle cx="12" cy="12" r="6.7" fill="{secondary}" fill-opacity="0.16" stroke="{secondary}" stroke-width="1.1" stroke-dasharray="2.2 1.8"/>'
        '<polygon points="12,5.6 13.7,9.4 17.8,9.8 14.7,12.5 15.6,16.5 12,14.4 8.4,16.5 9.3,12.5 6.2,9.8 10.3,9.4" '
        'fill="{primary}" fill-opacity="0.32" stroke="{primarySoft}" stroke-width="1.35" stroke-linejoin="round"/>'
        '<circle cx="12" cy="11.6" r="1.2" fill="{green}"/>'
    ),
    # 28. Builds & Synergy Generator - Stacked S.P.E.C.I.A.L. Perk Card & Blueprint Gear
    "builds": (
        '<rect x="3.2" y="4.2" width="12.2" height="15.8" rx="2.1" '
        'fill="{surface}" stroke="{secondary}" stroke-width="1.45"/>'
        '<rect x="6.4" y="2.8" width="12.8" height="16.4" rx="2.1" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.6"/>'
        '<rect x="8.2" y="4.8" width="9.2" height="3.2" rx="0.9" fill="{primary}" fill-opacity="0.28"/>'
        '<polygon points="12.8,9.4 13.8,11.6 16.2,11.9 14.4,13.5 14.9,15.8 12.8,14.6 10.7,15.8 11.2,13.5 9.4,11.9 11.8,11.6" '
        'fill="{green}" fill-opacity="0.35" stroke="{green}" stroke-width="1.2" stroke-linejoin="round"/>'
        '<circle cx="17.8" cy="17.8" r="3.4" fill="{surface}" stroke="{primarySoft}" stroke-width="1.4"/>'
        '<circle cx="17.8" cy="17.8" r="1.25" fill="{primary}"/>'
    ),
    # 29. Wasteland Kitchen - Vault-Tec Cooking Pot with Rising Herbal Steam
    "kitchen": (
        '<path d="M5.2 11.2h13.6v5.2a4.2 4.2 0 0 1-4.2 4.2H9.4a4.2 4.2 0 0 1-4.2-4.2v-5.2Z" '
        'fill="{surface}" stroke="{primary}" stroke-width="1.6" stroke-linejoin="round"/>'
        '<path d="M6.8 12.6h10.4v3.4a2.8 2.8 0 0 1-2.8 2.8H9.6a2.8 2.8 0 0 1-2.8-2.8v-3.4Z" '
        'fill="{secondary}" fill-opacity="0.22"/>'
        '<line x1="3.1" y1="12.2" x2="5.2" y2="12.2" stroke="{primarySoft}" stroke-width="1.6" stroke-linecap="round"/>'
        '<line x1="18.8" y1="12.2" x2="20.9" y2="12.2" stroke="{primarySoft}" stroke-width="1.6" stroke-linecap="round"/>'
        '<path d="M8.6 8.4c0-1.1 1-1.3 1-2.5M12 8.4c0-1.2 1-1.5 1-2.9M15.4 8.4c0-1.1 1-1.3 1-2.5" '
        'fill="none" stroke="{green}" stroke-width="1.45" stroke-linecap="round"/>'
    ),
}


def getIconSVG(
    iconName: str,
    size: int = 20,
    themeKey: str | None = None,
    extraClass: str = "",
) -> str:
    """Returns a crisp inline duotone Fallout <svg> string sized to size x size px."""
    bodyTemplate = iconTemplates.get(iconName)
    if not bodyTemplate:
        return ""
    palette = resolveIconPalette(themeKey)
    svgBody = bodyTemplate.format(**palette)
    clsAttr = f"m76-icon {extraClass}".strip()
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'width="{int(size)}" height="{int(size)}" class="{escape(clsAttr)}" '
        f'aria-hidden="true" focusable="false">{svgBody}</svg>'
    )


def buildIconDataURI(iconName: str, themeKey: str | None = None) -> str:
    """Encodes a duotone SVG icon as a lightweight CSS url('data:image/svg+xml,...') string."""
    rawSVG = getIconSVG(iconName, size=24, themeKey=themeKey)
    if not rawSVG:
        return ""
    encodedSVG = quote(rawSVG, safe=":/=,;")
    return f"url(\"data:image/svg+xml,{encodedSVG}\")"


def renderPageHeading(
    iconName: str,
    titleText: str,
    subtitleText: str | None = None,
    themeKey: str | None = None,
) -> None:
    """Renders a bold Vault-Tec page title paired with a crisp 34px duotone Fallout icon."""
    iconHTML = getIconSVG(iconName, size=34, themeKey=themeKey, extraClass="m76-title-icon")
    st.markdown(
        f"<h1 class='m76-page-heading'>{iconHTML}<span>{escape(titleText)}</span></h1>",
        unsafe_allow_html=True,
    )
    if subtitleText:
        st.caption(subtitleText)
