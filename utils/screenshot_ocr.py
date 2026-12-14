"""
Lightweight Server-Side Fallout 76 Screenshot OCR & Catalog Matching Engine.

Designed for Raspberry Pi 4 (4GB RAM, ARM64) and Windows local dev using ONLY
Pillow + NumPy + pytesseract + rapidfuzz (zero PyTorch / OpenCV bloat).

Key Fallout 76 Capabilities:
  - Auto-inverts Fallout 76 highlighted/selected yellow rows into crisp dark-on-white text.
  - Auto-detects multi-column stitched collages (vertical borders & wide whitespace gutters)
    plus word-bbox horizontal gaps so columns never bleed together.
  - Catalog-aware row-end segmentation + 1★ legendary prefix stripping on weapons/armor
    ("Mutant Slayer's Excavator Left Arm" -> "Excavator Left Arm") while recognizing
    standalone legendary mod boxes ("Mutant Slayer's (8)" -> Legendary Mod).
  - Sums repeated non-stacking items within the same screenshot (e.g. 3x "Elder's Mark"),
    with optional cross-image overlap deduplication for multi-screenshot scroll captures.
  - Pi 4 Safety Guards: 5 MB/image cap, max 5 images/batch, 4K downscaling, threading lock.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

try:
    import pytesseract
except ImportError:  # pragma: no cover - graceful degradation if not installed yet
    pytesseract = None

try:
    from rapidfuzz import fuzz as rfFuzz
    from rapidfuzz import process as rfProcess
except ImportError:  # pragma: no cover - fallback to stdlib difflib if missing
    rfFuzz = None
    rfProcess = None
    import difflib

rootDir = Path(__file__).resolve().parent.parent
wikiCachePath = rootDir / "data" / "fandom_cache.json"
supplementCachePath = rootDir / "data" / "game_catalog_supplement.json"

maxScreenshotBytes = 5 * 1024 * 1024  # 5 MB per image
maxScreenshotsPerBatch = 5
ocrExecutionLock = threading.Lock()

# Normalized ROI boxes (0..1) — default "autoDetect" scans cropped/collage captures cleanly.
# "dualPanel16x9" scans BOTH Left (Inventory) and Right (Stash) panels while skipping center ITEM STATS!
ocrUIPresets: dict[str, dict] = {
    "autoDetect": {
        "label": "Auto-Detect (Cropped / Single or Multi-Column Collage)",
        "roi": {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0},
        "hudMode": "whiteStash",
        "thresholdMode": "softContrast",
    },
    "fullScreenStashRight": {
        "label": "Full-Screen 16:9 - Stash / Container (Right Panel)",
        "roi": {"x": 0.67, "y": 0.10, "w": 0.32, "h": 0.72},
        "hudMode": "whiteStash",
        "thresholdMode": "softContrast",
    },
    "fullScreenInvLeft": {
        "label": "Full-Screen 16:9 - My Inventory (Left Panel)",
        "roi": {"x": 0.00, "y": 0.10, "w": 0.32, "h": 0.72},
        "hudMode": "whiteStash",
        "thresholdMode": "softContrast",
    },
    "fullScreenBothPanels": {
        "label": "Full-Screen 16:9 - Both Panels (Inventory + Stash, Skips Center Stats)",
        "roi": {"x": 0.00, "y": 0.10, "w": 0.99, "h": 0.72},
        "dualPanelROIs": [
            {"x": 0.00, "y": 0.10, "w": 0.32, "h": 0.72},
            {"x": 0.67, "y": 0.10, "w": 0.32, "h": 0.72},
        ],
        "hudMode": "whiteStash",
        "thresholdMode": "softContrast",
    },
    "pipBoyList": {
        "label": "Full-Screen 16:9 - Pip-Boy Inventory",
        "roi": {"x": 0.14, "y": 0.20, "w": 0.44, "h": 0.64},
        "hudMode": "greenPipBoy",
        "thresholdMode": "adaptive",
    },
}

hudModeLabels: dict[str, str] = {
    "whiteStash": "White / Yellow Stash & Vendor UI",
    "greenPipBoy": "Green Pip-Boy CRT",
    "amberPipBoy": "Amber / Gold Pip-Boy",
    "autoLuma": "Standard Luminance (Auto)",
}

thresholdModeLabels: dict[str, str] = {
    "softContrast": "Soft Contrast (Best for Tesseract LSTM)",
    "adaptive": "Adaptive Local (Glare / Translucent HUD)",
    "otsu": "Global Otsu Binary (Crisp Direct Captures)",
}

# Canonical 1-star Fallout 76 legendary prefixes that prepend non-unique weapons/armor.
# When followed by a real weapon/armor base name (e.g. "Mutant Slayer's Excavator Left Arm"),
# the prefix is stripped; when appearing alone (e.g. "Mutant Slayer's (8)"), it matches as a Mod!
canonicalOneStarPrefixes: tuple[str, ...] = (
    "Adrenal",
    "Anti-armor",
    "Aristocrat's",
    "Assassin's",
    "Auto Stim",
    "Berserker's",
    "Bloodied",
    "Bolstering",
    "Chameleon",
    "Cloaking",
    "Executioner's",
    "Exterminator's",
    "Feral",
    "Furious",
    "Ghoul Slayer's",
    "Gourmand's",
    "Hunter's",
    "Instigating",
    "Juggernaut's",
    "Junkie's",
    "Life Saving",
    "Lucid",
    "Medic's",
    "Mutant Slayer's",
    "Mutant's",
    "Nocturnal",
    "Overeater's",
    "Quad",
    "Regenerating",
    "Stalker's",
    "Suppressor's",
    "Troubleshooter's",
    "Two Shot",
    "Unyielding",
    "Vampire's",
    "Vanguard's",
    "Weightless",
    "Zealot's",
)

# Known non-item Fallout 76 HUD headers, clipped tab headers, vendor headers, weight counters & prompts
ignoredHUDLineRegex = re.compile(
    r"^(?:inventory|stash|stash\s*box|new|[mnw]?eapons?|my\s+weapons?|armor|my\s+armor|"
    r"apparel|my\s+apparel|food/drink|my\s+food/drink|aid|my\s+aid|misc|my\s+misc|holo|"
    r"notes?|my\s+notes?|junk|my\s+junk|[m1li]?o[dp]s?|my\s+mods?|ammo|my\s+ammo|"
    r"weight|value|wt|val|caps|bullion|scrip|(?:so)?rt(?:\s*:\s*\w+)?|drop|inspect|transfer|store|take|buy|sell|"
    r"equipped|favorite|all|my\s*stash|container|wts|wtb|wanted|want|item\s+stats|"
    r"mod\s+trade\s+board|available\s+to\s+trade.*|.*\(\s*stash\s*\).*|"
    r"\d+\s*/\s*\d+|(?:weight|wt|stash|caps|bullion|scrip)\s+[\d,./\s]+)$",
    re.IGNORECASE,
)

# Leading "(Known)" plan tag from Fallout 76 Notes tab
leadingKnownTagRegex = re.compile(r"^\s*[\(\[]\s*Known\s*[\)\]]\s*", re.IGNORECASE)
# Trailing vendor price tags (e.g. "C 450", "© 4150", "5000 C") + favorite/price-tag/sparkle icons
trailingIconNoiseRegex = re.compile(
    r"(?:\s+(?:[cC©®¢@O0]\s*\d{1,6}|\d{1,6}\s*[cC©®¢@]))?"
    r"\s*(?:[♥♡❤♦◆❖✦✧★☆*¥¢®©@&%$#]+(?:\s+[♥♡❤♦◆❖✦✧★☆*¥¢®©@&%$#]+)*)\s*$"
)
# Trailing vendor price column alone (e.g. "C 450", "© 1900")
trailingVendorPriceRegex = re.compile(r"\s+(?:[cC©®¢@O]\s*\d{1,6}|\d{1,6}\s*[cC©®¢@])\s*$")
# Trailing stack count in brackets e.g. "(34)" (also tolerates OCR spaces like "(1 0)", O->0 / l/I->1, & 1-2 trailing icon tokens like 🏷️)
trailingQtyParenRegex = re.compile(
    r"\s*[\(\[]\s*([0-9OoIl|](?:\s*[0-9OoIl|]){0,5})\s*[\)\]]\s*(?:(?:[^A-Za-z0-9\s]{1,4}|[A-Za-z0-9]{1,2})(?:\s+(?:[^A-Za-z0-9\s]{1,4}|[A-Za-z0-9]{1,2}))?)?\s*$"
)
trailingQtyXRegex = re.compile(r"\s*[x×]\s*(\d{1,6})\s*$", re.IGNORECASE)
# Leading star tokens (Unicode stars, asterisks, or common OCR glyphs for ★ before an item)
leadingStarsRegex = re.compile(r"^\s*([★☆*✦✧✪✫✬✭✮✯•·+]{1,6})\s+")
trailingStarsRegex = re.compile(r"\s+([★☆*✦]{1,4})\s*$")
trailingStatsColumnRegex = re.compile(r"\s+\d+(?:\.\d+)?(?:\s+\d+(?:\.\d+)?){1,2}\s*$")
cleanKeyRegex = re.compile(r"[^a-z0-9]+")

# Common Fallout 76 HUD OCR character confusions
ocrTypoReplacements: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^\s*P[1lI]an\s*[:;.]\s*", re.IGNORECASE), "Plan: "),
    (re.compile(r"^\s*Rec[1lI]pe\s*[:;.]\s*", re.IGNORECASE), "Recipe: "),
    (re.compile(r"\bBobb[1lI]ehead\b", re.IGNORECASE), "Bobblehead"),
    (re.compile(r"\bJumpsu[1lI]t\b", re.IGNORECASE), "Jumpsuit"),
    (re.compile(r"\bG[1lI]ow[1lI]ng\b", re.IGNORECASE), "Glowing"),
    (re.compile(r"\bUny[1lI]e[1lI]d[1lI]ng\b", re.IGNORECASE), "Unyielding"),
    (re.compile(r"\bB[1lI]ood[1lI]ed\b", re.IGNORECASE), "Bloodied"),
    (re.compile(r"\bOvereater'?s?\b", re.IGNORECASE), "Overeater's"),
    (re.compile(r"\bEnclave\s+P[1lI]asma\b", re.IGNORECASE), "Enclave Plasma"),
    (re.compile(r"\bV\.?A\.?T\.?S\.?\s+Enhanced\b", re.IGNORECASE), "V.A.T.S. Enhanced"),
    (re.compile(r"\bV\.?A\.?T\.?S\.?\s+Optimized\b", re.IGNORECASE), "V.A.T.S. Optimized"),
    (re.compile(r"\bMod\s+Box\b", re.IGNORECASE), ""),
]


def findTesseractBinary() -> tuple[bool, str]:
    """
    Detects the Tesseract OCR executable across TESSERACT_CMD env var, system PATH,
    and common Windows install locations. Returns (isAvailable, resolvedPathOrHint).
    """
    envCmd = os.getenv("TESSERACT_CMD", "").strip()
    if envCmd and Path(envCmd).exists():
        return True, envCmd

    whichPath = shutil.which("tesseract")
    if whichPath:
        return True, whichPath

    winCandidates = [
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
        Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
    ]
    for cand in winCandidates:
        if cand.exists():
            return True, str(cand)

    return (
        False,
        "Install Tesseract OCR (Windows: 'winget install UB-Mannheim.TesseractOCR' | Linux/Pi: 'sudo apt install -y tesseract-ocr').",
    )


def normalizeOCRCatalogKey(rawText: str) -> str:
    return cleanKeyRegex.sub(" ", str(rawText or "").lower()).strip()


def mapWikiCategoryToStashType(wikiCategory: str, itemName: str = "") -> str:
    cat = str(wikiCategory or "").lower()
    name = str(itemName or "").lower()
    if name.startswith("plan:") or name.startswith("recipe:") or "plan" in cat or "recipe" in cat:
        return "Plan / Recipe"
    if "legendary mod" in cat or ("mods" in cat and "paint" not in cat):
        return "Legendary Mod"
    if "bobblehead" in cat or "magazine" in cat:
        return "Bobblehead / Magazine"
    if any(k in cat for k in ("outfit", "headwear", "apparel", "mask", "hazmat", "underarmor", "glasses")) or any(
        w in name for w in ("helmet", "mask", "jumpsuit", "outfit", "hat", "uniform")
    ):
        return "Apparel"
    if "weapon" in cat:
        return "Weapon"
    if "armor" in cat:
        return "Armor / PA"
    if "ammo" in cat or "ammunition" in cat:
        return "Ammo"
    if "junk" in cat:
        return "Junk / Flux"
    if any(k in cat for k in ("consumable", "aid", "food", "chem", "drink")) or "serum" in name:
        return "Aid / Food / Chem"
    if "misc" in cat:
        return "Misc / Collectibles"
    return "Other"


def _buildOneStarPrefixVariants(extraModNames: list[str] | None = None) -> list[str]:
    """
    Builds normalized 1-star prefix strings (longest-first) including both possessive
    ('mutant slayer s' / 'mutant slayers') and base ('mutant slayer') forms so weapon/armor
    prefixes strip cleanly even if OCR drops or alters the apostrophe.
    """
    variants: set[str] = set()
    allSources = list(canonicalOneStarPrefixes) + list(extraModNames or [])
    for rawMod in allSources:
        norm = normalizeOCRCatalogKey(rawMod)
        if not norm:
            continue
        variants.add(norm)
        # Handle "'s" tokenized as trailing " s" (e.g. "mutant slayer's" -> "mutant slayer s")
        if norm.endswith(" s"):
            stem = norm[:-2].strip()
            if len(stem) >= 3:
                variants.add(stem)
                variants.add(stem + "s")
        else:
            variants.add(norm + " s")
            variants.add(norm + "s")
    return sorted(variants, key=len, reverse=True)


def loadOCRCatalogIndex(
    cachePath: Path = wikiCachePath,
    supplementPath: Path = supplementCachePath,
) -> dict:
    """
    Loads data/fandom_cache.json (primary) complemented by data/game_catalog_supplement.json
    (FWDekker/fo76-dumps missing in-game items) into a fast lookup bundle:
      - exactMap: { normKey -> {"name": canonicalName, "stashType": stashCategory} }
      - normKeys: list[str] for rapidfuzz.process.extract
      - oneStarPrefixNorms: longest-first list of normalized 1★ legendary prefixes
      - legendModNorms: set of normalized standalone legendary mod keys
    """
    exactMap: dict[str, dict[str, str]] = {}
    legendModNorms: set[str] = set()

    def _ingestCatalogDict(rawObj: object) -> None:
        if not isinstance(rawObj, dict):
            return
        for rawName, wikiCat in rawObj.items():
            if not rawName or str(rawName).startswith("-"):
                continue
            cleanName = str(rawName).lstrip("¬ ").strip()
            if not cleanName:
                continue
            normKey = normalizeOCRCatalogKey(cleanName)
            stashType = mapWikiCategoryToStashType(str(wikiCat), cleanName)
            if normKey and normKey not in exactMap:
                exactMap[normKey] = {
                    "name": cleanName,
                    "stashType": stashType,
                }
            if stashType == "Legendary Mod" and normKey:
                legendModNorms.add(normKey)

    if cachePath.exists():
        try:
            _ingestCatalogDict(json.loads(cachePath.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            pass

    if supplementPath.exists():
        try:
            suppObj = json.loads(supplementPath.read_text(encoding="utf-8"))
            _ingestCatalogDict(suppObj.get("items") if isinstance(suppObj, dict) else None)
        except (OSError, json.JSONDecodeError):
            pass

    # Ensure every canonical 1★ prefix mod also resolves even if wiki wording differs slightly
    for modName in canonicalOneStarPrefixes:
        mk = normalizeOCRCatalogKey(modName)
        if mk:
            legendModNorms.add(mk)
            if mk not in exactMap:
                exactMap[mk] = {"name": modName, "stashType": "Legendary Mod"}

    return {
        "exactMap": exactMap,
        "normKeys": list(exactMap.keys()),
        "oneStarPrefixNorms": _buildOneStarPrefixVariants(),
        "legendModNorms": legendModNorms,
    }


def _computeOtsuThreshold(grayArr: np.ndarray) -> int:
    hist, _ = np.histogram(grayArr, bins=256, range=(0, 256))
    total = int(grayArr.size)
    if total <= 0:
        return 128
    bins = np.arange(256, dtype=np.float64)
    sumAll = float(np.dot(hist, bins))

    weightBG = np.cumsum(hist).astype(np.float64)
    weightFG = total - weightBG
    sumBG = np.cumsum(hist * bins)

    valid = (weightBG > 0) & (weightFG > 0)
    if not np.any(valid):
        return 128

    meanBG = np.zeros(256, dtype=np.float64)
    meanFG = np.zeros(256, dtype=np.float64)
    meanBG[valid] = sumBG[valid] / weightBG[valid]
    meanFG[valid] = (sumAll - sumBG[valid]) / weightFG[valid]
    betweenVar = weightBG * weightFG * (meanBG - meanFG) ** 2
    return int(np.argmax(betweenVar))


def _applyIntegralAdaptiveThreshold(
    grayArr: np.ndarray, windowRadius: int = 22, biasOffset: int = 14
) -> np.ndarray:
    """Fast vectorized O(N) Bradley-Roth adaptive threshold using NumPy 2D cumsum."""
    h, w = grayArr.shape
    padded = np.pad(grayArr.astype(np.float64), ((1, 0), (1, 0)), mode="constant", constant_values=0.0)
    integral = padded.cumsum(axis=0).cumsum(axis=1)

    ys = np.arange(h)
    xs = np.arange(w)
    y1 = np.maximum(0, ys - windowRadius)
    y2 = np.minimum(h - 1, ys + windowRadius) + 1
    x1 = np.maximum(0, xs - windowRadius)
    x2 = np.minimum(w - 1, xs + windowRadius) + 1

    boxSum = (
        integral[y2[:, None], x2[None, :]]
        - integral[y1[:, None], x2[None, :]]
        - integral[y2[:, None], x1[None, :]]
        + integral[y1[:, None], x1[None, :]]
    )
    areas = (y2 - y1)[:, None] * (x2 - x1)[None, :]
    localMean = boxSum / np.maximum(1.0, areas)
    return np.where(grayArr < (localMean - biasOffset), 0, 255).astype(np.uint8)


def normalizeInvertedHighlightBands(grayArr: np.ndarray) -> np.ndarray:
    """
    Fixes Fallout 76's highlighted/selected yellow menu rows!
    Because selected rows have dark text on a bright yellow bar (opposite polarity to
    normal white-on-dark rows), global inversion turns them into white text on a solid
    black bar. This detects contiguous dark horizontal bands within a column and locally
    re-inverts them so every row becomes clean dark text on white paper.
    """
    h, w = grayArr.shape
    if h < 20 or w < 20:
        return grayArr

    # Inspect the inner horizontal span (ignore thin border frames at left/right edges)
    padX = max(2, int(w * 0.06))
    inner = grayArr[:, padX : w - padX] if (w - 2 * padX) >= 12 else grayArr
    rowMeans = inner.mean(axis=1)
    # A normal dark-text-on-white row has mean brightness ~210-250; an inverted highlight bar is < 110
    isDarkBandRow = rowMeans < 110.0
    if not np.any(isDarkBandRow):
        return grayArr

    outArr = grayArr.copy()
    minBandH = max(12, int(h * 0.015))
    maxBandH = max(90, int(h * 0.14))

    rowIdx = 0
    while rowIdx < h:
        if not isDarkBandRow[rowIdx]:
            rowIdx += 1
            continue
        bandStart = rowIdx
        while rowIdx < h and isDarkBandRow[rowIdx]:
            rowIdx += 1
        bandEnd = rowIdx
        bandHeight = bandEnd - bandStart
        if minBandH <= bandHeight <= maxBandH:
            # Verify the band actually has light pixels inside it (text), not just a solid black divider bar
            bandSlice = inner[bandStart:bandEnd, :]
            if float(np.percentile(bandSlice, 95)) > 140.0:
                outArr[bandStart:bandEnd, :] = 255 - outArr[bandStart:bandEnd, :]
    return outArr


def detectColumnSlices(grayArr: np.ndarray) -> list[tuple[int, int]]:
    """
    Detects stitched multi-column collages (2, 3, or 4 side-by-side Fallout 76 lists)
    by finding tall vertical divider bars (solid dark borders) or wide empty white gutters.
    Returns a list of (xStart, xEnd) column pixel ranges.
    """
    h, w = grayArr.shape
    if w < 420 or h < 120:
        return [(0, w)]

    # Ignore top/bottom 8% margins (which may hold collage border frames or headers)
    yTop = int(h * 0.08)
    yBot = int(h * 0.92)
    core = grayArr[yTop:yBot, :]
    coreH = max(1, core.shape[0])

    # A vertical column x is a "gutter" if >= 94% of its pixels are either near-white (>=235)
    # OR near-black (<=35, e.g. yellow collage borders inverted to black vertical bars!)
    whiteFrac = (core >= 235).sum(axis=0) / coreH
    blackFrac = (core <= 35).sum(axis=0) / coreH
    isGutterCol = (whiteFrac >= 0.94) | (blackFrac >= 0.88)

    # Identify contiguous gutter runs strictly inside the interior (ignore outer 4% frame)
    edgePad = max(8, int(w * 0.04))
    minGutterW = max(5, int(w * 0.006))
    splitCenters: list[int] = []

    x = edgePad
    limitX = w - edgePad
    while x < limitX:
        if not isGutterCol[x]:
            x += 1
            continue
        gStart = x
        while x < limitX and isGutterCol[x]:
            x += 1
        gEnd = x
        gWidth = gEnd - gStart
        # A dark border line can be narrower (~5px) than an empty white gutter (~18px)
        isDarkDivider = bool(np.mean(blackFrac[gStart:gEnd]) >= 0.70)
        neededWidth = minGutterW if isDarkDivider else max(16, int(w * 0.022))
        if gWidth >= neededWidth:
            splitCenters.append((gStart + gEnd) // 2)

    if not splitCenters:
        return [(0, w)]

    # Assemble candidate column intervals & keep only substantial text columns
    bounds = [0] + splitCenters + [w]
    minColW = max(140, int(w * 0.14))
    slices: list[tuple[int, int]] = []
    for i in range(len(bounds) - 1):
        x1, x2 = bounds[i], bounds[i + 1]
        if (x2 - x1) < minColW:
            continue
        # Verify the slice actually has dark text pixels (not an empty margin)
        colPatch = core[:, x1:x2]
        darkInkFrac = float((colPatch < 150).mean())
        if darkInkFrac >= 0.004:
            slices.append((x1, x2))

    return slices if len(slices) >= 2 else [(0, w)]


def renderCropOverlayPreview(
    pilImg: Image.Image,
    roi: dict,
    extraROIs: list[dict] | None = None,
) -> Image.Image:
    """Returns a downscaled copy of the original screenshot with yellow ROI box(es) drawn."""
    preview = pilImg.convert("RGBA")
    maxPreviewW = 840
    if preview.width > maxPreviewW:
        ratio = maxPreviewW / preview.width
        preview = preview.resize(
            (maxPreviewW, max(16, int(preview.height * ratio))),
            Image.Resampling.BILINEAR,
        )

    w, h = preview.size
    roiBoxes = extraROIs if extraROIs else [roi]
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 128))
    drawMask = ImageDraw.Draw(overlay)
    pixelRects: list[tuple[int, int, int, int]] = []
    for rBox in roiBoxes:
        x1 = max(0, min(w - 1, int(float(rBox.get("x", 0.0)) * w)))
        y1 = max(0, min(h - 1, int(float(rBox.get("y", 0.0)) * h)))
        x2 = max(x1 + 2, min(w, int((float(rBox.get("x", 0.0)) + float(rBox.get("w", 1.0))) * w)))
        y2 = max(y1 + 2, min(h, int((float(rBox.get("y", 0.0)) + float(rBox.get("h", 1.0))) * h)))
        drawMask.rectangle([x1, y1, x2, y2], fill=(0, 0, 0, 0))
        pixelRects.append((x1, y1, x2, y2))

    combined = Image.alpha_composite(preview, overlay).convert("RGB")
    drawBorder = ImageDraw.Draw(combined)
    for x1, y1, x2, y2 in pixelRects:
        drawBorder.rectangle([x1, y1, x2 - 1, y2 - 1], outline=(242, 193, 78), width=3)
    return combined


def _preprocessSinglePatch(
    rgbImg: Image.Image,
    hudMode: str = "whiteStash",
    thresholdMode: str = "softContrast",
    invertLightOnDark: bool = True,
    enableSharpen: bool = True,
    minTargetHeightPx: int = 900,
    maxTargetWidthPx: int = 1600,
) -> Image.Image:
    cropW, cropH = rgbImg.size
    scaleFactor = 1.0
    if cropH < minTargetHeightPx:
        scaleFactor = min(2.5, minTargetHeightPx / cropH)
    if cropW * scaleFactor > maxTargetWidthPx:
        scaleFactor = maxTargetWidthPx / cropW

    workImg = rgbImg
    if abs(scaleFactor - 1.0) > 0.03:
        outW = max(16, int(round(cropW * scaleFactor)))
        outH = max(16, int(round(cropH * scaleFactor)))
        workImg = rgbImg.resize((outW, outH), Image.Resampling.LANCZOS)

    arr = np.asarray(workImg, dtype=np.float32)
    rCh, gCh, bCh = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]

    if hudMode == "greenPipBoy":
        gray = np.clip(gCh * 1.15 - rCh * 0.25 - bCh * 0.25, 0.0, 255.0)
    elif hudMode == "amberPipBoy":
        gray = np.clip(rCh * 0.65 + gCh * 0.55 - bCh * 0.35, 0.0, 255.0)
    elif hudMode == "whiteStash":
        luma = 0.299 * rCh + 0.587 * gCh + 0.114 * bCh
        warm = 0.5 * rCh + 0.5 * gCh
        gray = np.clip(np.maximum(luma, warm * 0.95), 0.0, 255.0)
    else:
        gray = np.clip(0.2126 * rCh + 0.7152 * gCh + 0.0722 * bCh, 0.0, 255.0)

    loVal, hiVal = np.percentile(gray, [1.0, 99.0])
    span = max(1.0, float(hiVal - loVal))
    stretched = np.clip((gray - loVal) * (255.0 / span), 0.0, 255.0)
    if invertLightOnDark:
        stretched = 255.0 - stretched

    grayImg = Image.fromarray(stretched.astype(np.uint8), mode="L")
    if enableSharpen:
        grayImg = grayImg.filter(ImageFilter.UnsharpMask(radius=1.2, percent=135, threshold=3))

    workArr = np.asarray(grayImg, dtype=np.uint8)
    if thresholdMode == "otsu":
        cutoff = _computeOtsuThreshold(workArr)
        workArr = np.where(workArr < cutoff, 0, 255).astype(np.uint8)
    elif thresholdMode == "adaptive":
        workArr = _applyIntegralAdaptiveThreshold(workArr, windowRadius=22, biasOffset=14)
    else:
        fArr = workArr.astype(np.float32)
        fArr = np.where(fArr > 185.0, 255.0, np.where(fArr < 65.0, 0.0, (fArr - 65.0) * (255.0 / 120.0)))
        workArr = np.clip(fArr, 0.0, 255.0).astype(np.uint8)

    # Fix inverted yellow highlight bars per column so selected rows also read cleanly!
    if invertLightOnDark:
        colSlices = detectColumnSlices(workArr)
        for x1, x2 in colSlices:
            workArr[:, x1:x2] = normalizeInvertedHighlightBands(workArr[:, x1:x2])

    return Image.fromarray(workArr, mode="L")


def preprocessScreenshot(
    pilImg: Image.Image,
    roi: dict | None = None,
    hudMode: str = "whiteStash",
    thresholdMode: str = "softContrast",
    invertLightOnDark: bool = True,
    enableSharpen: bool = True,
    minTargetHeightPx: int = 900,
    maxTargetWidthPx: int = 1600,
) -> Image.Image:
    """
    Crops to ROI, normalizes resolution, extracts FO76 HUD foreground text, fixes
    inverted yellow highlight rows, and prepares a crisp grayscale canvas for Tesseract.
    """
    rgbImg = pilImg.convert("RGB")
    srcW, srcH = rgbImg.size

    safeROI = roi or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    cropX = max(0, min(srcW - 16, int(float(safeROI.get("x", 0.0)) * srcW)))
    cropY = max(0, min(srcH - 16, int(float(safeROI.get("y", 0.0)) * srcH)))
    cropW = max(16, min(srcW - cropX, int(float(safeROI.get("w", 1.0)) * srcW)))
    cropH = max(16, min(srcH - cropY, int(float(safeROI.get("h", 1.0)) * srcH)))

    cropped = rgbImg.crop((cropX, cropY, cropX + cropW, cropY + cropH))
    return _preprocessSinglePatch(
        cropped,
        hudMode=hudMode,
        thresholdMode=thresholdMode,
        invertLightOnDark=invertLightOnDark,
        enableSharpen=enableSharpen,
        minTargetHeightPx=minTargetHeightPx,
        maxTargetWidthPx=maxTargetWidthPx,
    )


def _extractLinesFromSingleColumn(
    colImg: Image.Image,
    tesseractPSM: str = "6",
) -> tuple[str, list[dict]]:
    """
    Runs Tesseract on a single preprocessed strip and splits any remaining wide
    horizontal word gaps (e.g. staggered 2x2 grids) into independent item lines.
    """
    safePSM = "4" if str(tesseractPSM) == "4" else "6"
    tessConfig = f"--oem 3 --psm {safePSM} -c preserve_interword_spaces=1"

    with ocrExecutionLock:
        dataDict = pytesseract.image_to_data(
            colImg,
            lang="eng",
            config=tessConfig,
            output_type=pytesseract.Output.DICT,
        )

    lineBuckets: dict[tuple[int, int, int], list[dict]] = {}
    tokenCount = len(dataDict.get("text") or [])
    for idx in range(tokenCount):
        word = str(dataDict["text"][idx] or "").strip()
        if not word:
            continue
        try:
            confVal = float(dataDict["conf"][idx])
        except (TypeError, ValueError):
            confVal = -1.0
        if confVal < 0:
            continue

        lineKey = (
            int(dataDict["block_num"][idx]),
            int(dataDict["par_num"][idx]),
            int(dataDict["line_num"][idx]),
        )
        lineBuckets.setdefault(lineKey, []).append(
            {
                "text": word,
                "conf": confVal / 100.0,
                "left": int(dataDict["left"][idx]),
                "width": int(dataDict["width"][idx]),
                "height": max(8, int(dataDict["height"][idx])),
            }
        )

    structuredLines: list[dict] = []
    rawTextLines: list[str] = []

    for tokens in lineBuckets.values():
        tokens.sort(key=lambda t: t["left"])
        if not tokens:
            continue

        # Split horizontally when consecutive words have a wide column gutter (> 2.6x median token height)
        heights = sorted(t["height"] for t in tokens)
        medH = heights[len(heights) // 2]
        gapThreshold = max(42, int(medH * 2.6))

        segments: list[list[dict]] = [[tokens[0]]]
        for tok in tokens[1:]:
            prevTok = segments[-1][-1]
            prevRight = prevTok["left"] + prevTok["width"]
            xGap = tok["left"] - prevRight
            if xGap > gapThreshold:
                segments.append([tok])
            else:
                segments[-1].append(tok)

        for seg in segments:
            lineText = " ".join(t["text"] for t in seg).strip()
            if not lineText:
                continue
            avgConf = sum(t["conf"] for t in seg) / len(seg)
            structuredLines.append({"text": lineText, "confidence": round(avgConf, 3)})
            rawTextLines.append(lineText)

    return "\n".join(rawTextLines), structuredLines


def extractLinesWithTesseract(
    processedImg: Image.Image,
    tesseractPSM: str = "6",
) -> tuple[str, list[dict]]:
    """
    Auto-splits stitched multi-column images into vertical column strips and runs
    Tesseract cleanly on each column under the Pi 4 concurrency lock.
    """
    if pytesseract is None:
        raise RuntimeError("Python package 'pytesseract' is not installed. Run 'pip install pytesseract'.")

    hasBin, binPathOrHint = findTesseractBinary()
    if not hasBin:
        raise RuntimeError(f"Tesseract OCR binary not found. {binPathOrHint}")

    pytesseract.pytesseract.tesseract_cmd = binPathOrHint

    arr = np.asarray(processedImg, dtype=np.uint8)
    colSlices = detectColumnSlices(arr)

    allRawBlocks: list[str] = []
    allLines: list[dict] = []
    for colIdx, (x1, x2) in enumerate(colSlices, start=1):
        colPatch = processedImg.crop((x1, 0, x2, processedImg.height))
        # Ensure narrow split columns are tall/wide enough for crisp Tesseract LSTM reading
        if colPatch.width < 320:
            scaleUp = min(2.0, 380.0 / max(1, colPatch.width))
            colPatch = colPatch.resize(
                (int(colPatch.width * scaleUp), int(colPatch.height * scaleUp)),
                Image.Resampling.LANCZOS,
            )
        colRaw, colLines = _extractLinesFromSingleColumn(colPatch, tesseractPSM=tesseractPSM)
        if colRaw:
            prefix = f"[Col {colIdx}] " if len(colSlices) > 1 else ""
            allRawBlocks.append(f"{prefix}{colRaw}" if not prefix else f"--- Column {colIdx} ---\n{colRaw}")
        allLines.extend(colLines)

    return "\n".join(allRawBlocks), allLines


def _countStarsInToken(tokenStr: str) -> int:
    """Counts star-like glyphs in a leading/trailing star cluster, capped at 4."""
    rawCount = sum(1 for ch in tokenStr if ch in "★☆*✦✧✪✫✬✭✮✯•·+")
    return min(4, rawCount)


def _stripLeadingModNoiseAndStars(textVal: str) -> tuple[str, int]:
    """
    Extracts Fallout 76 leading star counts (1★-4★) and strips tiny OCR garbage tokens
    caused by star glyphs or UI tag-mod icons before the actual item name.
    """
    working = str(textVal or "").strip()
    starCount = 0

    # 1. Explicit star symbol cluster at start (e.g. "★★★ Arms Keeper's", "** Rapid (5)")
    leadMatch = leadingStarsRegex.match(working)
    if leadMatch:
        starCount = max(starCount, _countStarsInToken(leadMatch.group(1)))
        working = working[leadMatch.end() :].strip()

    # 2. Trailing star cluster (e.g. "Pin-Pointer's ★★★★")
    trailMatch = trailingStarsRegex.search(working)
    if trailMatch:
        starCount = max(starCount, _countStarsInToken(trailMatch.group(1)))
        working = working[: trailMatch.start()].strip()

    # 3. Strip leading UI bracket tags or 1-3 char symbol/OCR-star noise (e.g. "« *", "ae ", "ke ", "[] ")
    working = re.sub(r"^\[[^\]]{1,18}\]\s*", "", working).strip()
    # Common Tesseract misreads of 1-4 Fallout ★ icons at the very start of a row
    starMisreadPrefix = re.match(
        r"^(?:(?:[★☆*✦•·+«»©®#@%]|kk|ke|kw|tk|ek|ae|tt|xx|ee|se|fe|te|wk|kk\*){1,4}\s+)+",
        working,
        re.IGNORECASE,
    )
    if starMisreadPrefix:
        prefixChunk = starMisreadPrefix.group(0).strip()
        # Only strip if remaining text still has a real word (>=3 letters)
        remainder = working[starMisreadPrefix.end() :].strip()
        if re.search(r"[A-Za-z]{3,}", remainder):
            if starCount == 0:
                # Estimate star tier from space-separated star-glyph misreads
                glyphTokens = [t for t in prefixChunk.split() if len(t) <= 2]
                if 1 <= len(glyphTokens) <= 4:
                    starCount = len(glyphTokens)
            working = remainder

    # 4. Also handle leading punctuation/symbol garbage from star/category icons (e.g. "> ", "& & ", "‘2 ", "■ ")
    working = re.sub(r"^(?:[\s>■▪•·\-_=|~+«»&%$#@!‘’'`\"]+)+", "", working).strip()
    return working, starCount


def _splitMergedRowOnParenBoundaries(rawLine: str) -> list[str]:
    """
    Row-end detector: if two stitched items still landed on one line separated by
    a closing bracket quantity (e.g. "★ Anti-armor (9)  ★★ Basher's (2)"), splits
    right after each `(qty)` boundary into separate item rows!
    """
    marked = re.sub(
        r"(\(\s*[0-9OoIl|](?:\s*[0-9OoIl|]){0,5}\s*\))\s+(?=[★☆*✦A-Za-z«•+\[])",
        r"\1\n",
        rawLine.strip(),
    )
    return [p.strip() for p in marked.splitlines() if p and p.strip()]


def parseFalloutOCRLines(ocrLines: list[dict]) -> list[dict]:
    """
    Cleans raw OCR lines into candidate Fallout 76 item rows with extracted stack
    quantity `(N)` and legendary star count (0..4).
    """
    parsedItems: list[dict] = []

    for lineObj in ocrLines or []:
        baseLine = str(lineObj.get("text") or "").strip()
        if len(baseLine) < 3:
            continue
        confVal = float(lineObj.get("confidence", 0.5))

        for rawLine in _splitMergedRowOnParenBoundaries(baseLine):
            if len(rawLine) < 3 or ignoredHUDLineRegex.match(rawLine):
                continue

            # Ignore dot-separated manual lists (user requested focusing on in-game row lists)
            if rawLine.count("•") >= 2 or rawLine.count(" · ") >= 2:
                continue

            working = trailingStatsColumnRegex.sub("", rawLine).strip()
            # Strip Fallout 76 "(Known) " prefix on learned plans, vendor price tags ("C 450"), & favorite icons BEFORE qty check!
            working = leadingKnownTagRegex.sub("", working).strip()
            working = trailingVendorPriceRegex.sub("", working).strip()
            working = trailingIconNoiseRegex.sub("", working).strip()
            working = trailingVendorPriceRegex.sub("", working).strip()

            # 1. Extract stack quantity in brackets first: "Speed Demon Serum (1 0)" / "(1O)" -> qty = 10
            qty = 1
            qtyMatch = trailingQtyParenRegex.search(working)
            if qtyMatch:
                rawDigits = (
                    re.sub(r"\s+", "", qtyMatch.group(1))
                    .replace("O", "0")
                    .replace("o", "0")
                    .replace("I", "1")
                    .replace("l", "1")
                    .replace("|", "1")
                )
                if rawDigits.isdigit():
                    qty = max(1, int(rawDigits))
                    working = working[: qtyMatch.start()].strip()
            else:
                # Still tolerate trailing "x5" if present on a single-item line
                qtyMatch = trailingQtyXRegex.search(working)
                if qtyMatch:
                    qty = max(1, int(qtyMatch.group(1)))
                    working = working[: qtyMatch.start()].strip()

            # Re-strip trailing star/symbol clusters that sat directly before "(qty)" or favorite icons
            working = trailingIconNoiseRegex.sub("", working).strip()
            # Strip leading padlock OCR artifacts (e.g. "Gi-Elder's Mark", "A Anchorage Ace")
            working = re.sub(r"^(?:[A-Za-z]{1,2}-)", "", working).strip()

            # 2. Extract leading/trailing stars and strip mod-icon prefix noise
            working, starCount = _stripLeadingModNoiseAndStars(working)

            # 3. Strip any leftover inline star symbols
            inlineStars = re.findall(r"[★☆*✦]{1,4}", working)
            if inlineStars:
                if starCount == 0:
                    starCount = min(4, max(len(m) for m in inlineStars))
                working = re.sub(r"[★☆*✦]+", " ", working).strip()

            # 4. Normalize common FO76 OCR typos & whitespace
            for pattern, repl in ocrTypoReplacements:
                working = pattern.sub(repl, working)
            working = re.sub(r"\s{2,}", " ", working).strip(":;,-.\t ")

            if len(working) < 3 or ignoredHUDLineRegex.match(working):
                continue
            if not re.search(r"[A-Za-z]{2,}", working):
                continue

            parsedItems.append(
                {
                    "rawLine": rawLine,
                    "cleanedText": working,
                    "qty": qty,
                    "starCount": starCount,
                    "ocrConfidence": confVal,
                }
            )

    return parsedItems


armorLimbSuffixRegex = re.compile(
    r"\b(?:left\s+arm|right\s+arm|left\s+leg|right\s+leg|chest\s+piece|torso|helmet)\b",
    re.IGNORECASE,
)


def _tryStripOneStarWeaponArmorPrefix(
    rawCleanedText: str,
    queryKey: str,
    catalogIndex: dict,
    fuzzyAcceptThreshold: float,
) -> tuple[dict | None, float]:
    """
    Implements Fallout 76's 1-star prefix rule:
      - If `queryKey` matches a standalone Legendary Mod by itself (e.g. "mutant slayer s"),
        do NOT strip — caller handles it as a standalone Legendary Mod!
      - If `queryKey` starts with a 1-star prefix (with or without "'s") followed by a
        non-empty base item name (e.g. "Mutant Slayer's Excavator Left Arm" or "Bloodied The Fixer"),
        strip the prefix and match the remainder against Weapon/Armor items (including armor limbs
        whose plan exists in the catalog, like "Plan: Excavator left arm" -> "Excavator Left Arm").
    """
    exactMap: dict[str, dict[str, str]] = catalogIndex.get("exactMap") or {}
    normKeys: list[str] = catalogIndex.get("normKeys") or []
    prefixNorms: list[str] = catalogIndex.get("oneStarPrefixNorms") or []

    for pref in prefixNorms:
        if not queryKey.startswith(pref + " "):
            continue
        remainderKey = queryKey[len(pref) + 1 :].strip()
        if remainderKey.startswith("s ") and len(remainderKey) > 4:
            remainderKey = remainderKey[2:].strip()
        if len(remainderKey) < 3:
            continue

        # 1. Exact base item match (e.g. "The Fixer", "Railway Rifle", "Vulcan Left Arm")
        exactBase = exactMap.get(remainderKey)
        if exactBase and exactBase["stashType"] in ("Weapon", "Armor / PA", "Apparel"):
            return exactBase, 0.99

        # 2. Exact match via "Plan: <armor piece>" (e.g. "Plan: Excavator left arm" -> "Excavator Left Arm")
        planBacked = exactMap.get(f"plan {remainderKey}")
        if planBacked and armorLimbSuffixRegex.search(remainderKey):
            prettyPiece = " ".join(w.capitalize() if not w.isupper() else w for w in remainderKey.split())
            return {"name": prettyPiece, "stashType": "Armor / PA"}, 0.96

        # 3. Armor limb piece with recognized armor set prefix (preserve clean piece name!)
        if armorLimbSuffixRegex.search(remainderKey):
            prettyPiece = " ".join(w.capitalize() if not w.isupper() else w for w in remainderKey.split())
            return {"name": prettyPiece, "stashType": "Armor / PA"}, 0.88

        # 4. Fuzzy match stripped base item against Weapons & Armor
        if normKeys and rfProcess is not None and rfFuzz is not None:
            bestMatch = rfProcess.extractOne(remainderKey, normKeys, scorer=rfFuzz.WRatio)
            if bestMatch:
                matchedKey, scorePct, _ = bestMatch
                scoreNorm = float(scorePct) / 100.0
                candEntry = exactMap.get(matchedKey)
                if (
                    candEntry
                    and scoreNorm >= max(0.82, fuzzyAcceptThreshold)
                    and candEntry["stashType"] in ("Weapon", "Armor / PA")
                ):
                    return candEntry, round(scoreNorm, 3)
        break

    return None, 0.0


def _matchExactWithOptionalStarNoiseStrip(
    rawCleanedText: str,
    exactMap: dict[str, dict[str, str]],
) -> tuple[dict | None, int]:
    """
    Matches an exact catalog item, tolerating:
      - Up to 4 leading short/symbol tokens (padlock icons or leading 1★-4★ star icons).
      - Up to 5 trailing short/symbol tokens (trailing weapon/armor ★★★★◆♥ star/sparkle/heart icons
        that Tesseract emits as e.g. '%& 4 eke ¢', 'We eto', '&k& kK & wee').
    Returns (exactEntryOrNone, inferredStarCountFromStrippedNoise).
    """
    protectedShortWords = {"the", "two", "red", "old", "big", "all", "new", "war", "man", "hat", "box", "gun", "bat", "arm", "leg", "ace"}

    def _lookupExact(keyStr: str) -> dict | None:
        hit = exactMap.get(keyStr)
        if not hit and keyStr.endswith("s") and len(keyStr) >= 5:
            hit = exactMap.get(f"{keyStr[:-1]} s")
        if not hit and not keyStr.endswith("s"):
            hit = exactMap.get(f"{keyStr} s")
        return hit

    def _isLikelyIconNoiseToken(tok: str) -> bool:
        # Never swallow a bracketed stack quantity like "(34)" as icon/star noise!
        if re.match(r"^[\(\[]\d{1,6}[\)\]]$", tok):
            return False
        alnum = re.sub(r"[^A-Za-z0-9]", "", tok)
        if len(alnum) == 0:
            return True
        if len(alnum) <= 3 and alnum.lower() not in protectedShortWords:
            return True
        return False

    fullKey = normalizeOCRCatalogKey(rawCleanedText)
    if not fullKey:
        return None, 0

    directHit = _lookupExact(fullKey)
    if directHit:
        return directHit, 0

    rawWords = rawCleanedText.split()
    nWords = len(rawWords)
    maxLead = min(4, nWords - 1)
    maxTrail = min(5, nWords - 1)

    # Try combinations of stripping leading padlock/star noise and trailing star/heart noise
    for leadDrop in range(0, maxLead + 1):
        if leadDrop > 0 and not all(_isLikelyIconNoiseToken(t) for t in rawWords[:leadDrop]):
            break
        for trailDrop in range(0, maxTrail + 1):
            if leadDrop == 0 and trailDrop == 0:
                continue
            endIdx = nWords - trailDrop
            if endIdx <= leadDrop:
                continue
            if trailDrop > 0 and not all(_isLikelyIconNoiseToken(t) for t in rawWords[endIdx:]):
                break
            midText = " ".join(rawWords[leadDrop:endIdx]).strip()
            midKey = normalizeOCRCatalogKey(midText)
            if len(midKey) < 3:
                continue
            midHit = _lookupExact(midKey)
            if midHit:
                inferred = min(4, max(leadDrop, trailDrop))
                return midHit, inferred

    return None, 0


starEligibleCategories = {"Weapon", "Armor / PA", "Legendary Mod"}


def _sanitizeStarsForCategory(starCount: int, stashType: str) -> int:
    """Only Weapons, Armor/PA, and Legendary Mods can carry 1★-4★ stars in Fallout 76."""
    if stashType not in starEligibleCategories:
        return 0
    return max(0, min(4, int(starCount or 0)))


def matchOCRLinesToCatalog(
    parsedLines: list[dict],
    catalogIndex: dict,
    fuzzyAcceptThreshold: float = 0.86,
    fuzzyReviewThreshold: float = 0.56,
) -> list[dict]:
    """
    Matches parsed OCR lines against the 6,962-item Fallout 76 catalog:
      1. Exact match first (including leading/trailing star-icon OCR noise stripping; preserves unique weapons & standalone Mods!).
      2. 1★ Legendary prefix stripping on weapons/armor ("Mutant Slayer's Excavator Left Arm"
         -> "Excavator Left Arm").
      3. Fuzzy rapidfuzz match across the full catalog + top-3 suggestions.
    """
    exactMap: dict[str, dict[str, str]] = catalogIndex.get("exactMap") or {}
    normKeys: list[str] = catalogIndex.get("normKeys") or []
    results: list[dict] = []

    for item in parsedLines or []:
        queryKey = normalizeOCRCatalogKey(item["cleanedText"])
        if not queryKey:
            continue

        # 1. Exact catalog match (covers standalone Legendary Mods, Unique Weapons/Armor, & leading/trailing ★ noise!)
        exactHit, inferredStars = _matchExactWithOptionalStarNoiseStrip(item["cleanedText"], exactMap)
        if exactHit:
            rawStars = item["starCount"] if item["starCount"] > 0 else inferredStars
            resolvedStars = _sanitizeStarsForCategory(rawStars, exactHit["stashType"])
            results.append(
                {
                    "item_name": exactHit["name"],
                    "qty": item["qty"],
                    "star_count": resolvedStars,
                    "item_type": exactHit["stashType"],
                    "match_status": "EXACT",
                    "match_score": 1.0,
                    "ocr_confidence": round(item["ocrConfidence"], 3),
                    "raw_line": item["rawLine"],
                    "suggestions": [exactHit["name"]],
                }
            )
            continue

        # 2. Check 1★ Legendary Prefix stripping for Weapons & Armor
        strippedEntry, strippedScore = _tryStripOneStarWeaponArmorPrefix(
            item["cleanedText"],
            queryKey,
            catalogIndex,
            fuzzyAcceptThreshold=fuzzyAcceptThreshold,
        )
        if strippedEntry is not None:
            results.append(
                {
                    "item_name": strippedEntry["name"],
                    "qty": item["qty"],
                    "star_count": max(1, item["starCount"]),
                    "item_type": strippedEntry["stashType"],
                    "match_status": "EXACT" if strippedScore >= 0.98 else "FUZZY_HIGH",
                    "match_score": strippedScore,
                    "ocr_confidence": round(item["ocrConfidence"], 3),
                    "raw_line": item["rawLine"],
                    "suggestions": [strippedEntry["name"]],
                }
            )
            continue

        # 3. Full-catalog fuzzy search via rapidfuzz (length-aware ratio avoids short noise matching 40-char paints!)
        topCandidates: list[tuple[str, float]] = []
        if normKeys:
            if rfProcess is not None and rfFuzz is not None:
                rawMatches = rfProcess.extract(
                    queryKey,
                    normKeys,
                    scorer=rfFuzz.ratio,
                    limit=6,
                )
                # Blend standard Levenshtein ratio with token_sort_ratio & enforce sensible length parity
                rescored: list[tuple[str, float]] = []
                for candKey, basePct, _ in rawMatches:
                    lenRatio = min(len(queryKey), len(candKey)) / max(1, max(len(queryKey), len(candKey)))
                    if lenRatio < 0.45:
                        continue
                    tokPct = rfFuzz.token_sort_ratio(queryKey, candKey)
                    blended = (0.65 * float(basePct) + 0.35 * float(tokPct)) / 100.0
                    rescored.append((candKey, blended))
                rescored.sort(key=lambda t: t[1], reverse=True)
                topCandidates = rescored[:3]
            else:
                closeKeys = difflib.get_close_matches(queryKey, normKeys, n=3, cutoff=0.45)
                topCandidates = [
                    (ck, difflib.SequenceMatcher(None, queryKey, ck).ratio())
                    for ck in closeKeys
                ]

        bestKey, bestScore = topCandidates[0] if topCandidates else ("", 0.0)
        bestScoreRounded = round(bestScore, 3)
        bestEntry = exactMap.get(bestKey) if bestKey else None

        if bestEntry and bestScoreRounded >= fuzzyAcceptThreshold:
            matchStatus = "FUZZY_HIGH"
        elif bestEntry and bestScoreRounded >= fuzzyReviewThreshold:
            matchStatus = "NEEDS_REVIEW"
        else:
            matchStatus = "UNKNOWN"

        suggestions = [exactMap[ck]["name"] for ck, _ in topCandidates if ck in exactMap]
        resolvedType = bestEntry["stashType"] if (bestEntry and matchStatus != "UNKNOWN") else "Other"
        results.append(
            {
                "item_name": bestEntry["name"] if (bestEntry and matchStatus == "FUZZY_HIGH") else item["cleanedText"],
                "qty": item["qty"],
                "star_count": _sanitizeStarsForCategory(item["starCount"], resolvedType),
                "item_type": resolvedType,
                "match_status": matchStatus,
                "match_score": bestScoreRounded,
                "ocr_confidence": round(item["ocrConfidence"], 3),
                "raw_line": item["rawLine"],
                "suggestions": suggestions,
            }
        )

    return results


def consolidateWithinSingleImage(imageItems: list[dict]) -> list[dict]:
    """
    Within ONE screenshot, identical non-stacking items listed multiple times
    (e.g. "Elder's Mark" appearing 3 times in a row) are consolidated by SUMMING
    their quantities into one stack (qty = 3) while keeping distinct star tiers separate.
    """
    mergedByKey: dict[tuple[str, int], dict] = {}
    orderedKeys: list[tuple[str, int]] = []

    for item in imageItems or []:
        normName = normalizeOCRCatalogKey(item["item_name"])
        if not normName:
            continue
        stars = int(item.get("star_count") or 0)
        key = (normName, stars)
        if key not in mergedByKey:
            mergedByKey[key] = dict(item)
            orderedKeys.append(key)
        else:
            existing = mergedByKey[key]
            existing["qty"] = int(existing.get("qty") or 1) + int(item.get("qty") or 1)
            # Keep the higher-confidence match metadata
            if float(item.get("match_score") or 0) > float(existing.get("match_score") or 0):
                existing["match_score"] = item["match_score"]
                existing["match_status"] = item["match_status"]
                existing["item_name"] = item["item_name"]

    return [mergedByKey[k] for k in orderedKeys]


def combineMultiImageOCRResults(
    perImageLists: list[list[dict]],
    deduplicateAcrossImages: bool = True,
) -> tuple[list[dict], int]:
    """
    Combines per-image consolidated item lists:
      - deduplicateAcrossImages=True: drops overlapping identical (item, stars, qty) rows
        when scrolling down the same inventory across multiple screenshots.
      - deduplicateAcrossImages=False: sums quantities across all uploaded images.
    Returns (combinedItems, overlapDedupedCount).
    """
    if not perImageLists:
        return [], 0
    if len(perImageLists) == 1:
        return perImageLists[0], 0

    if not deduplicateAcrossImages:
        flatAll = [it for imgItems in perImageLists for it in imgItems]
        return consolidateWithinSingleImage(flatAll), 0

    byKey: dict[tuple[str, int, int], dict] = {}
    orderedKeys: list[tuple[str, int, int]] = []
    overlapCount = 0

    for imgItems in perImageLists:
        for item in imgItems:
            key = (
                normalizeOCRCatalogKey(item["item_name"]),
                int(item.get("star_count") or 0),
                int(item.get("qty") or 1),
            )
            if not key[0]:
                continue
            if key not in byKey:
                byKey[key] = dict(item)
                orderedKeys.append(key)
            else:
                overlapCount += 1
                prev = byKey[key]
                prevRank = (prev.get("match_score", 0.0), prev.get("ocr_confidence", 0.0))
                currRank = (item.get("match_score", 0.0), item.get("ocr_confidence", 0.0))
                if currRank > prevRank:
                    byKey[key] = dict(item)

    return [byKey[k] for k in orderedKeys], overlapCount


def scanScreenshotBatch(
    imageBytesList: list[tuple[str, bytes]],
    catalogIndex: dict,
    roi: dict | None = None,
    perImageROIs: list[dict] | None = None,
    dualPanelROIs: list[dict] | None = None,
    hudMode: str = "whiteStash",
    thresholdMode: str = "softContrast",
    invertLightOnDark: bool = True,
    enableSharpen: bool = True,
    tesseractPSM: str = "6",
    deduplicateAcrossImages: bool = True,
) -> dict:
    """
    End-to-end server-side OCR scan over 1..5 uploaded screenshots.
    Supports single ROI, per-image crop ROIs, or dual-panel 16:9 Left+Right ROIs
    (which cleanly skip the center 3D item preview & ITEM STATS panel!).
    """
    if not imageBytesList:
        raise ValueError("Please upload at least one screenshot to scan.")
    if len(imageBytesList) > maxScreenshotsPerBatch:
        raise ValueError(f"Please upload at most {maxScreenshotsPerBatch} screenshots per scan batch.")

    startSec = time.perf_counter()
    perImageConsolidated: list[list[dict]] = []
    rawTextBlocks: list[str] = []
    totalRawLines = 0
    totalColumnsDetected = 0

    for imgIdx, (fileName, rawBytes) in enumerate(imageBytesList):
        if len(rawBytes) > maxScreenshotBytes:
            raise ValueError(
                f"'{fileName}' exceeds the {maxScreenshotBytes // (1024 * 1024)} MB per-image limit."
            )
        try:
            pilImg = Image.open(io.BytesIO(rawBytes))
            pilImg.load()
        except Exception as err:
            raise ValueError(f"Could not decode image '{fileName}': {err}") from err

        if dualPanelROIs:
            panelsToScan = dualPanelROIs
        else:
            activeROI = (
                perImageROIs[imgIdx]
                if (perImageROIs and imgIdx < len(perImageROIs) and perImageROIs[imgIdx])
                else roi
            )
            panelsToScan = [activeROI]

        imgMatchedAll: list[dict] = []
        imgRawParts: list[str] = []
        imgCols = 0

        for pIdx, panelROI in enumerate(panelsToScan, start=1):
            processedImg = preprocessScreenshot(
                pilImg,
                roi=panelROI,
                hudMode=hudMode,
                thresholdMode=thresholdMode,
                invertLightOnDark=invertLightOnDark,
                enableSharpen=enableSharpen,
            )
            colCount = len(detectColumnSlices(np.asarray(processedImg, dtype=np.uint8)))
            imgCols += colCount

            rawText, ocrLines = extractLinesWithTesseract(processedImg, tesseractPSM=tesseractPSM)
            totalRawLines += len(ocrLines)
            if rawText:
                if len(panelsToScan) > 1:
                    panelLabel = "Left Panel (Inventory)" if pIdx == 1 else "Right Panel (Stash)"
                    imgRawParts.append(f"[{panelLabel}]\n{rawText}")
                else:
                    imgRawParts.append(rawText)

            parsedLines = parseFalloutOCRLines(ocrLines)
            imgMatchedAll.extend(matchOCRLinesToCatalog(parsedLines, catalogIndex))

        totalColumnsDetected += imgCols
        rawTextBlocks.append(f"=== {fileName} ({imgCols} col(s) detected) ===\n" + "\n\n".join(imgRawParts))
        perImageConsolidated.append(consolidateWithinSingleImage(imgMatchedAll))

    combinedItems, overlapRemoved = combineMultiImageOCRResults(
        perImageConsolidated,
        deduplicateAcrossImages=deduplicateAcrossImages,
    )
    elapsedMs = int(round((time.perf_counter() - startSec) * 1000))
    return {
        "schema_version": 1,
        "engine": "python-tesseract-rapidfuzz-v2",
        "images_scanned": len(imageBytesList),
        "columns_detected": totalColumnsDetected,
        "elapsed_ms": elapsedMs,
        "raw_line_count": totalRawLines,
        "deduped_removed": overlapRemoved,
        "items": combinedItems,
        "raw_text": "\n\n".join(rawTextBlocks),
    }
