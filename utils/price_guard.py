import json
import math
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from config import DB_PATH as MARKET_HISTORY_DB_PATH
from database.archive_db import archiveDBPath
from database.listings_db import resolveUnitPrice

rootDir = Path(__file__).resolve().parent.parent
wikiCachePath = rootDir / "data" / "fandom_cache.json"

# Three-tier price check thresholds
softDeviationRatio = 0.40  # ±40% from 90-day median triggers "Are you sure?" warning
minReferenceSamples = 5    # Fewer than 5 trades -> allow normal posting (new/rare items)
referenceLookbackDays = 90
iqrMultiplier = 1.5

# Shared item-name cleanup rules matching dashboard/views/trading.py
bundlePattern = re.compile(r",|\band\b|&", re.IGNORECASE)
qtyPrefixPattern = re.compile(
    r"^x?(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*x?\s+(?!cal\b|mm\b|star|\*|%)(.+)$",
    re.IGNORECASE,
)
qtyParenPattern = re.compile(
    r"^(.+?)\s*\(\s*x?(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*x?\s*\)$",
    re.IGNORECASE,
)
qtySuffixPattern = re.compile(
    r"^(.+?)\s+(?:x(\d[\d,]*(?:\.\d+)?)\s*(k)?|(\d[\d,]*(?:\.\d+)?)\s*(k)?x)$",
    re.IGNORECASE,
)

slangAliases = {
    "coffee": "canned coffee",
    "canned coffee": "canned coffee",
    "tfj": "tattered field jacket",
    "fcjs": "forest camo jumpsuit",
    "tlc": "traveling leather coat",
    "lc": "leather coat",
    "wpjs": "white powder jumpsuit",
    "bosjs": "brotherhood of steel jumpsuit",
    "btats": "berry mentats",
    "ll3": "live love 3",
    "ll8": "live love 8",
    "bw6": "backwoodsman 6",
}


def normalizePriceKey(rawName: str | None) -> str:
    """Normalizes an item name to a clean lowercase alphanumeric lookup key."""
    if not rawName:
        return ""
    cleaned = re.sub(r"[\u200b-\u200d\ufeff]", "", str(rawName))
    cleaned = cleaned.lstrip("¬ ").strip()
    key = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    if key in slangAliases:
        return slangAliases[key]
    if key.endswith("s") and key[:-1] in slangAliases:
        return slangAliases[key[:-1]]
    return key


def loadCanonicalKeyMap(cachePath: Path = wikiCachePath) -> dict[str, str]:
    """Maps cleaned item keys (and singular forms) to canonical lookup keys."""
    keyMap: dict[str, str] = dict(slangAliases)
    if cachePath.exists():
        try:
            rawDict = json.loads(cachePath.read_text(encoding="utf-8"))
            for itemName in rawDict.keys():
                if str(itemName).startswith("-"):
                    continue
                normKey = normalizePriceKey(itemName)
                if normKey:
                    keyMap[normKey] = normKey
        except (OSError, json.JSONDecodeError):
            pass
    return keyMap


def _extractRedditUnitPrice(
    itemName: str, totalPrice: float, canonicalMap: dict[str, str]
) -> tuple[str, float] | None:
    """Strips bulk quantities from Reddit trade titles to recover (canonicalKey, unitPrice)."""
    if not itemName or totalPrice is None or totalPrice <= 0:
        return None
    cleaned = re.sub(r"[\u200b-\u200d\ufeff]", "", str(itemName)).strip()
    cleaned = " ".join(cleaned.split())
    if not cleaned or bundlePattern.search(cleaned):
        return None

    qtyVal = 1.0
    prefixMatch = qtyPrefixPattern.match(cleaned)
    if prefixMatch:
        numVal = float(prefixMatch.group(1).replace(",", ""))
        if prefixMatch.group(2):
            numVal *= 1000.0
        if numVal > 0:
            qtyVal = numVal
            cleaned = prefixMatch.group(3).strip()
    else:
        parenMatch = qtyParenPattern.match(cleaned)
        if parenMatch:
            numVal = float(parenMatch.group(2).replace(",", ""))
            if parenMatch.group(3):
                numVal *= 1000.0
            if numVal > 0:
                qtyVal = numVal
                cleaned = parenMatch.group(1).strip()
        else:
            suffixMatch = qtySuffixPattern.match(cleaned)
            if suffixMatch:
                numStr = suffixMatch.group(2) or suffixMatch.group(4)
                hasK = suffixMatch.group(3) or suffixMatch.group(5)
                numVal = float(numStr.replace(",", ""))
                if hasK:
                    numVal *= 1000.0
                if numVal > 0:
                    qtyVal = numVal
                    cleaned = suffixMatch.group(1).strip()

    baseKey = normalizePriceKey(cleaned)
    if not baseKey:
        return None
    if baseKey in canonicalMap:
        resolvedKey = canonicalMap[baseKey]
    elif baseKey.endswith("s") and baseKey[:-1] in canonicalMap:
        resolvedKey = canonicalMap[baseKey[:-1]]
    else:
        resolvedKey = baseKey

    unitPrice = float(totalPrice) / qtyVal
    if not math.isfinite(unitPrice) or unitPrice <= 0:
        return None
    return resolvedKey, unitPrice


def _percentile(sortedVals: list[float], pct: float) -> float:
    """Linear-interpolated percentile (0.0 to 1.0) on a non-empty sorted list."""
    n = len(sortedVals)
    if n == 1:
        return sortedVals[0]
    pos = (n - 1) * pct
    lowIdx = int(math.floor(pos))
    highIdx = int(math.ceil(pos))
    if lowIdx == highIdx:
        return sortedVals[lowIdx]
    frac = pos - lowIdx
    return sortedVals[lowIdx] + (sortedVals[highIdx] - sortedVals[lowIdx]) * frac


def computeIQRBounds(
    rawPrices: list[float],
    minSamples: int = minReferenceSamples,
    fenceMultiplier: float = iqrMultiplier,
) -> dict | None:
    """
    Computes IQR-cleaned market reference statistics (median, safeMin, safeMax, q1, q3).
    Strips extreme legacy typos via Tukey's 1.5*IQR rule so a single absurd historical post
    cannot inflate the acceptable price band. Returns None when fewer than minSamples exist.
    """
    validPrices = sorted(
        float(p) for p in rawPrices if p is not None and math.isfinite(float(p)) and float(p) > 0
    )
    if len(validPrices) < minSamples:
        return None

    q1Val = _percentile(validPrices, 0.25)
    medianVal = _percentile(validPrices, 0.50)
    q3Val = _percentile(validPrices, 0.75)
    iqrVal = q3Val - q1Val

    if iqrVal > 0:
        lowerFence = max(0.0, q1Val - fenceMultiplier * iqrVal)
        upperFence = q3Val + fenceMultiplier * iqrVal
        cleanedPrices = [p for p in validPrices if lowerFence <= p <= upperFence]
    else:
        # Zero-IQR cluster (most trades at the exact same price): drop extreme 4x outliers
        cleanedPrices = [p for p in validPrices if (medianVal * 0.25) <= p <= (medianVal * 4.0)]

    if len(cleanedPrices) < minSamples:
        cleanedPrices = validPrices

    cleanedMedian = _percentile(cleanedPrices, 0.50)
    safeMin = min(cleanedPrices)
    safeMax = max(cleanedPrices)

    # If every single historical trade had the exact same price, allow a modest ±15% band
    # so normal slight negotiation does not unnecessarily spam the moderator approval queue.
    if safeMin == safeMax and cleanedMedian > 0:
        safeMin = cleanedMedian * 0.85
        safeMax = cleanedMedian * 1.15

    return {
        "sampleCount": len(cleanedPrices),
        "rawSampleCount": len(validPrices),
        "median": round(cleanedMedian, 2),
        "safeMin": round(safeMin, 2),
        "safeMax": round(safeMax, 2),
        "q1": round(q1Val, 2),
        "q3": round(q3Val, 2),
    }


def buildMarketReferenceMap(
    platformCode: str,
    lookbackDays: int = referenceLookbackDays,
    marketHistoryPath: Path = MARKET_HISTORY_DB_PATH,
    archivePath: Path = archiveDBPath,
) -> dict[tuple[str, str], dict]:
    """
    Builds a fast lookup map {(canonicalItemKey, currencyCode): iqrStatsDict} for a platform
    using the last lookbackDays of market_history.db and verified listings_archive.db sales.
    """
    platformNorm = platformCode.strip().upper()
    cutoffISO = (datetime.now(timezone.utc) - timedelta(days=lookbackDays)).isoformat()
    canonicalMap = loadCanonicalKeyMap()
    priceBuckets: dict[tuple[str, str], list[float]] = {}

    if marketHistoryPath.exists():
        try:
            with closing(
                sqlite3.connect(f"file:{marketHistoryPath}?mode=ro", uri=True, timeout=10.0)
            ) as histConn:
                rows = histConn.execute(
                    """
                    SELECT item_name, price, currency
                    FROM trades
                    WHERE platform = ? AND created_utc >= ? AND price IS NOT NULL AND price > 0
                    """,
                    (platformNorm, cutoffISO),
                ).fetchall()
            for rawName, rawPrice, currCode in rows:
                if not currCode:
                    continue
                extracted = _extractRedditUnitPrice(rawName, float(rawPrice), canonicalMap)
                if not extracted:
                    continue
                itemKey, unitVal = extracted
                priceBuckets.setdefault((itemKey, str(currCode)), []).append(unitVal)
        except sqlite3.Error:
            pass

    if archivePath.exists():
        try:
            with closing(
                sqlite3.connect(f"file:{archivePath}?mode=ro", uri=True, timeout=10.0)
            ) as archConn:
                archRows = archConn.execute(
                    """
                    SELECT s.item_name, s.unit_price, l.currency
                    FROM archived_sales s
                    JOIN archived_listings l ON s.archived_listing_id = l.id
                    WHERE l.platform = ? AND s.sold_at >= ? AND s.unit_price IS NOT NULL AND s.unit_price > 0
                    """,
                    (platformNorm, cutoffISO),
                ).fetchall()
            for rawName, unitPrice, currCode in archRows:
                itemKey = normalizePriceKey(rawName)
                if not itemKey or not currCode:
                    continue
                resolvedKey = canonicalMap.get(itemKey, itemKey)
                priceBuckets.setdefault((resolvedKey, str(currCode)), []).append(float(unitPrice))
        except sqlite3.Error:
            pass

    referenceMap: dict[tuple[str, str], dict] = {}
    for bucketKey, priceList in priceBuckets.items():
        stats = computeIQRBounds(priceList)
        if stats is not None:
            referenceMap[bucketKey] = stats
    return referenceMap


def _formatCompactPrice(val: float, currCode: str) -> str:
    rounded = round(float(val), 2)
    if rounded.is_integer():
        return f"{int(rounded):,} {currCode}"
    return f"{rounded:,.2f}".rstrip("0").rstrip(".") + f" {currCode}"


def evaluateDraftPricing(
    cleanItems: list[dict],
    currencyCode: str,
    referenceMap: dict[tuple[str, str], dict],
    deviationRatio: float = softDeviationRatio,
) -> dict:
    """
    Evaluates every item in a draft listing against 90-day IQR market reference bounds.
    Checks both explicit Price Each and effective bulk unit price (Price Lot / Qty)
    so outliers cannot slip through via bulk pricing alone.

    Returns:
      - overallStatus: 'APPROVAL_REQUIRED' | 'SOFT_WARNING' | 'OK'
      - approvalFlags: list of hard-outlier dicts (below safeMin or above safeMax)
      - softWarnings: list of ±40% median deviation dicts (within safeMin..safeMax)
      - flagReasonSummary: compact persisted string for listings.flag_reason
    """
    approvalFlags: list[dict] = []
    softWarnings: list[dict] = []

    for itemRow in cleanItems:
        itemName = str(itemRow.get("Item") or "").strip()
        itemQty = max(1, int(itemRow.get("Quantity") or 1))
        priceEach = itemRow.get("Price Each")
        priceLot = itemRow.get("Price Lot")

        itemKey = normalizePriceKey(itemName)
        refStats = referenceMap.get((itemKey, currencyCode))
        if not refStats and itemKey.endswith("s"):
            refStats = referenceMap.get((itemKey[:-1], currencyCode))
        if not refStats:
            continue

        # Collect candidate unit prices to validate (unit price and/or bulk per-unit price)
        candidates: list[tuple[str, float]] = []
        if priceEach is not None and float(priceEach) > 0:
            candidates.append(("Price Each", float(priceEach)))
        if priceLot is not None and float(priceLot) > 0:
            candidates.append(("Price Lot (per unit)", float(priceLot) / itemQty))
        if not candidates:
            unitVal, _, _ = resolveUnitPrice(priceEach, priceLot, itemQty, pricingMode="AUTO")
            if unitVal is not None and unitVal > 0:
                candidates.append(("Unit Price", float(unitVal)))

        medianVal = float(refStats["median"])
        safeMin = float(refStats["safeMin"])
        safeMax = float(refStats["safeMax"])
        sampleCount = int(refStats["sampleCount"])

        for priceLabel, candidatePrice in candidates:
            if candidatePrice < safeMin or candidatePrice > safeMax:
                directionText = "below" if candidatePrice < safeMin else "above"
                boundText = _formatCompactPrice(safeMin if candidatePrice < safeMin else safeMax, currencyCode)
                approvalFlags.append(
                    {
                        "itemName": itemName,
                        "priceLabel": priceLabel,
                        "enteredPrice": candidatePrice,
                        "median": medianVal,
                        "safeMin": safeMin,
                        "safeMax": safeMax,
                        "sampleCount": sampleCount,
                        "message": (
                            f"{itemName} ({priceLabel}: {_formatCompactPrice(candidatePrice, currencyCode)}) "
                            f"is {directionText} the 90-day range "
                            f"({_formatCompactPrice(safeMin, currencyCode)} – {_formatCompactPrice(safeMax, currencyCode)}, "
                            f"median {_formatCompactPrice(medianVal, currencyCode)} across {sampleCount} trades; "
                            f"limit {boundText})"
                        ),
                    }
                )
            elif medianVal > 0:
                pctDiff = (candidatePrice - medianVal) / medianVal
                if abs(pctDiff) > deviationRatio:
                    pctAbs = int(round(abs(pctDiff) * 100))
                    dirWord = "above" if pctDiff > 0 else "below"
                    softWarnings.append(
                        {
                            "itemName": itemName,
                            "priceLabel": priceLabel,
                            "enteredPrice": candidatePrice,
                            "median": medianVal,
                            "safeMin": safeMin,
                            "safeMax": safeMax,
                            "sampleCount": sampleCount,
                            "pctDiff": pctDiff,
                            "message": (
                                f"{itemName} ({priceLabel}: {_formatCompactPrice(candidatePrice, currencyCode)}) "
                                f"is {pctAbs}% {dirWord} the 90-day median "
                                f"({_formatCompactPrice(medianVal, currencyCode)}, range "
                                f"{_formatCompactPrice(safeMin, currencyCode)} – {_formatCompactPrice(safeMax, currencyCode)} "
                                f"across {sampleCount} trades)"
                            ),
                        }
                    )

    if approvalFlags:
        overallStatus = "APPROVAL_REQUIRED"
        flagReasonSummary = " | ".join(flag["message"] for flag in approvalFlags)
    elif softWarnings:
        overallStatus = "SOFT_WARNING"
        flagReasonSummary = ""
    else:
        overallStatus = "OK"
        flagReasonSummary = ""

    return {
        "overallStatus": overallStatus,
        "approvalFlags": approvalFlags,
        "softWarnings": softWarnings,
        "flagReasonSummary": flagReasonSummary,
    }
