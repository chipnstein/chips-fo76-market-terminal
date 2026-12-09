"""
Lightweight Fallout 76 Atomic Shop Monthly & Weekly Schedule Sync.

Fetches Bethesda's official server-rendered Monthly Atomic Shop Update article
(https://fallout.bethesda.net/en-US/news/atomic-shop-monthly-update-{month}-{year})
with automatic slug-discovery fallback & in-game gallery linking via Nuka Knights.
Writes parsed data atomically to gitignored data/atomic_shop.json (<1ms local reads).
"""

import html
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

rootDir = Path(__file__).resolve().parent.parent
# Ensure direct cron invocation finds utils/
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from utils.minerva_schedule import easternNoonToUTC, formatDurationCountdown

atomicShopCachePath = rootDir / "data" / "atomic_shop.json"
bethesdaMonthlyURLTemplate = (
    "https://fallout.bethesda.net/en-US/news/atomic-shop-monthly-update-{month}-{year}"
)
nukaKnightsShopIndexURL = "https://nukaknights.com/articles/atomic-shop/"
nukaKnightsBaseURL = "https://nukaknights.com"
shopRequestHeaders = {
    "User-Agent": "Market76TradeTerminal/1.9 (Atomic Shop Sync; +https://market76.trade)"
}

monthNameToNum: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
monthNumToSlug: dict[int, str] = {num: name for name, num in monthNameToNum.items()}

headingTagRegex = re.compile(r"<h([1-4])[^>]*>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)
paragraphTagRegex = re.compile(r"<p[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)
tableTagRegex = re.compile(r"<table\b[^>]*>(.*?)</table>", re.IGNORECASE | re.DOTALL)
trTagRegex = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
cellTagRegex = re.compile(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", re.IGNORECASE | re.DOTALL)
weekHeadingRegex = re.compile(
    r"Week\s+of\s+([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?",
    re.IGNORECASE,
)
monthDayRegex = re.compile(
    r"\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?\b",
    re.IGNORECASE,
)
yearRegex = re.compile(r"\b(20\d{2})\b")
discountPctRegex = re.compile(r"(\d{1,2})\s*%\s*off", re.IGNORECASE)
atomsNumberRegex = re.compile(r"\b(\d[\d,]*)\b")
bethesdaArticleLinkRegex = re.compile(
    r"https?://(?:fallout\.)?bethesda\.net/[a-z-]+/news/atomic-shop-[a-z0-9-]+",
    re.IGNORECASE,
)
nukaArticleHrefRegex = re.compile(
    r'href=["\'](/articles/atomic-shop-update-[^"\'#]+)["\']',
    re.IGNORECASE,
)


def _cleanHTMLText(rawFragment: str) -> str:
    """Strips HTML tags, decodes entities, and collapses whitespace cleanly."""
    noTags = re.sub(r"<[^>]+>", " ", rawFragment)
    return " ".join(html.unescape(noTags).split())


def _resolveDateWithRollover(
    monthName: str,
    dayNum: int,
    anchorYear: int,
    anchorMonth: int | None = None,
) -> date | None:
    """
    Converts a Month + Day string into a concrete date, handling year rollover
    (e.g., 'January 1' appearing inside December 2026's final week -> 2027-01-01).
    """
    monthNum = monthNameToNum.get(monthName.strip().lower())
    if not monthNum:
        return None
    resolvedYear = anchorYear
    if anchorMonth is not None:
        if anchorMonth == 12 and monthNum == 1:
            resolvedYear = anchorYear + 1
        elif anchorMonth == 1 and monthNum == 12:
            resolvedYear = anchorYear - 1
    try:
        return date(resolvedYear, monthNum, int(dayNum))
    except ValueError:
        return None


def _parsePriceMetadata(itemName: str, priceText: str) -> dict:
    """Extracts structured atoms price, discount percentage, free flag, and Fallout 1st flag."""
    priceClean = " ".join(priceText.split())
    lowPrice = priceClean.lower()
    lowName = itemName.lower()

    isFree = ("free" in lowPrice) or (lowPrice in ("0", "0 atoms"))
    discountMatch = discountPctRegex.search(priceClean)
    discountPct = int(discountMatch.group(1)) if discountMatch else None
    isDiscounted = discountPct is not None or ("off" in lowPrice)
    isFallout1st = "fallout 1st" in lowName or "fallout 1st" in lowPrice

    atomsVal: int | None = 0 if isFree else None
    if not isFree:
        # Take the first numeric token before any '(50% off!)' suffix
        priceLead = priceClean.split("(")[0]
        numMatch = atomsNumberRegex.search(priceLead)
        if numMatch:
            atomsVal = int(numMatch.group(1).replace(",", ""))

    return {
        "price_text": priceClean,
        "atoms": atomsVal,
        "discount_pct": discountPct,
        "is_free": isFree,
        "is_discounted": isDiscounted,
        "is_fallout_1st": isFallout1st,
    }


def _extractTableRows(tableHTML: str) -> list[list[str]]:
    parsedRows: list[list[str]] = []
    for trMatch in trTagRegex.finditer(tableHTML):
        cells = [_cleanHTMLText(c.group(1)) for c in cellTagRegex.finditer(trMatch.group(1))]
        if any(cells):
            parsedRows.append(cells)
    return parsedRows


def parseBethesdaMonthlyShopHTML(
    htmlText: str,
    sourceURL: str = "",
    fallbackYear: int | None = None,
) -> dict:
    """
    Parses Bethesda's official 'Atomic Shop Monthly Update' HTML page into structured
    monthly freebies, weekly featured offers, and daily 50%-off deals.
    """
    refYear = fallbackYear if fallbackYear is not None else datetime.now(timezone.utc).year

    h1Match = re.search(r"<h1[^>]*>(.*?)</h1>", htmlText, re.IGNORECASE | re.DOTALL)
    articleTitle = _cleanHTMLText(h1Match.group(1)) if h1Match else "Atomic Shop Monthly Update"

    # Trim strictly to the main article region (between <h1> and <footer>)
    startPos = h1Match.start() if h1Match else 0
    footerPos = htmlText.find("<footer", startPos)
    articleBody = htmlText[startPos:footerPos] if footerPos != -1 else htmlText[startPos:]

    yearMatch = yearRegex.search(articleTitle)
    articleYear = int(yearMatch.group(1)) if yearMatch else refYear
    articleMonthNum: int | None = None
    for mName, mNum in monthNameToNum.items():
        if mName in articleTitle.lower():
            articleMonthNum = mNum
            break

    # Locate all "Week of <Month> <Day>" headings to slice monthly perks vs weekly blocks
    allHeadings = list(headingTagRegex.finditer(articleBody))
    weekMatches: list[tuple[re.Match, re.Match]] = []
    for hMatch in allHeadings:
        hText = _cleanHTMLText(hMatch.group(2))
        wMatch = weekHeadingRegex.search(hText)
        if wMatch:
            weekMatches.append((hMatch, wMatch))

    # 1. Monthly Perks / Freebies (everything between <h1> and the first "Week of ...")
    monthlyPerks: list[dict] = []
    introEndPos = weekMatches[0][0].start() if weekMatches else len(articleBody)
    introSlice = articleBody[:introEndPos]
    introHeadings = [
        h for h in headingTagRegex.finditer(introSlice) if int(h.group(1)) >= 2
    ]
    for idx, perkHeadingMatch in enumerate(introHeadings):
        perkTitle = _cleanHTMLText(perkHeadingMatch.group(2))
        if not perkTitle:
            continue
        secStart = perkHeadingMatch.end()
        secEnd = introHeadings[idx + 1].start() if idx + 1 < len(introHeadings) else len(introSlice)
        secHTML = introSlice[secStart:secEnd]
        paragraphs = [
            _cleanHTMLText(p.group(1))
            for p in paragraphTagRegex.finditer(secHTML)
            if _cleanHTMLText(p.group(1))
        ]
        # Filter out generic promotional boilerplates like "Learn how to become a Fallout 1st Member"
        cleanDesc = " ".join(
            p for p in paragraphs if "learn how to become a fallout 1st" not in p.lower()
        ).strip()
        lowPerk = f"{perkTitle} {cleanDesc}".lower()
        monthlyPerks.append(
            {
                "title": perkTitle,
                "description": cleanDesc,
                "is_fallout_1st": "fallout 1st" in lowPerk,
                "is_free": "free" in lowPerk or "claim" in lowPerk,
            }
        )

    # 2. Weekly Blocks (Featured Offers + Weekly Daily Deals)
    weeksList: list[dict] = []
    for idx, (hMatch, wMatch) in enumerate(weekMatches):
        weekHeadingText = _cleanHTMLText(hMatch.group(2))
        weekMonthStr = wMatch.group(1)
        weekDayNum = int(wMatch.group(2))
        weekStartDate = _resolveDateWithRollover(
            weekMonthStr,
            weekDayNum,
            anchorYear=articleYear,
            anchorMonth=articleMonthNum,
        )
        if weekStartDate is None:
            continue
        weekEndDate = weekStartDate + timedelta(days=7)

        blockStart = hMatch.end()
        blockEnd = weekMatches[idx + 1][0].start() if idx + 1 < len(weekMatches) else len(articleBody)
        blockHTML = articleBody[blockStart:blockEnd]

        # Capture the brief featured intro sentence if present before the first table
        firstTableMatch = tableTagRegex.search(blockHTML)
        preTableHTML = blockHTML[: firstTableMatch.start()] if firstTableMatch else blockHTML
        introParas = [
            _cleanHTMLText(p.group(1))
            for p in paragraphTagRegex.finditer(preTableHTML)
            if _cleanHTMLText(p.group(1))
        ]
        weekSummary = introParas[0] if introParas else ""

        featuredItems: list[dict] = []
        dailyOffers: list[dict] = []

        for tblMatch in tableTagRegex.finditer(blockHTML):
            rows = _extractTableRows(tblMatch.group(1))
            if len(rows) < 2:
                continue
            headerRow = [col.lower() for col in rows[0]]
            isDailyTable = len(headerRow) >= 3 and any("available" in col for col in headerRow)

            if isDailyTable:
                for dataRow in rows[1:]:
                    if len(dataRow) < 3:
                        continue
                    itemName, priceText, availText = dataRow[0], dataRow[1], dataRow[2]
                    if not itemName:
                        continue
                    dayMatch = monthDayRegex.search(availText)
                    availDateObj: date | None = None
                    if dayMatch:
                        availDateObj = _resolveDateWithRollover(
                            dayMatch.group(1),
                            int(dayMatch.group(2)),
                            anchorYear=weekStartDate.year,
                            anchorMonth=weekStartDate.month,
                        )
                    priceMeta = _parsePriceMetadata(itemName, priceText)
                    dailyOffers.append(
                        {
                            "name": itemName,
                            **priceMeta,
                            "available_label": availText,
                            "available_date": availDateObj.isoformat() if availDateObj else None,
                        }
                    )
            else:
                for dataRow in rows[1:]:
                    if len(dataRow) < 2:
                        continue
                    itemName, priceText = dataRow[0], dataRow[1]
                    if not itemName:
                        continue
                    priceMeta = _parsePriceMetadata(itemName, priceText)
                    featuredItems.append(
                        {
                            "name": itemName,
                            **priceMeta,
                        }
                    )

        weeksList.append(
            {
                "label": weekHeadingText,
                "start_date": weekStartDate.isoformat(),
                "end_date": weekEndDate.isoformat(),
                "summary": weekSummary,
                "featured_items": featuredItems,
                "daily_offers": dailyOffers,
            }
        )

    weeksList.sort(key=lambda w: w["start_date"])
    return {
        "title": articleTitle,
        "year": articleYear,
        "month": articleMonthNum,
        "source_url": sourceURL,
        "monthly_perks": monthlyPerks,
        "weeks": weeksList,
    }


def discoverNukaKnightsLatestShopLinks(timeoutSeconds: int = 10) -> tuple[str | None, str | None]:
    """
    Polite check of Nuka Knights' Atomic Shop index (permitted by robots.txt).
    Returns (latestNukaGalleryURL, discoveredBethesdaMonthlyURL) — both optional.
    """
    try:
        idxResp = requests.get(
            nukaKnightsShopIndexURL,
            headers=shopRequestHeaders,
            timeout=timeoutSeconds,
        )
        idxResp.raise_for_status()
    except requests.RequestException:
        return None, None

    latestArticleHref: str | None = None
    firstNonWeekendHref: str | None = None
    for m in nukaArticleHrefRegex.finditer(idxResp.text):
        href = m.group(1)
        if latestArticleHref is None:
            latestArticleHref = href
        if "weekend-sale" not in href.lower():
            firstNonWeekendHref = href
            break

    chosenHref = firstNonWeekendHref or latestArticleHref
    if not chosenHref:
        return None, None

    nukaGalleryURL = f"{nukaKnightsBaseURL}{chosenHref}"
    discoveredBethesdaURL: str | None = None
    try:
        artResp = requests.get(
            nukaGalleryURL,
            headers=shopRequestHeaders,
            timeout=timeoutSeconds,
        )
        if artResp.ok:
            bMatch = bethesdaArticleLinkRegex.search(artResp.text)
            if bMatch:
                discoveredBethesdaURL = bMatch.group(0)
    except requests.RequestException:
        pass

    return nukaGalleryURL, discoveredBethesdaURL


def classifyShopWeekWindow(weekItem: dict, nowUTC: datetime | None = None) -> dict:
    """Computes live active / upcoming / expired status for a Tuesday-to-Tuesday shop week (12:00 PM ET)."""
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    startUTC = easternNoonToUTC(date.fromisoformat(weekItem["start_date"]))
    endUTC = easternNoonToUTC(date.fromisoformat(weekItem["end_date"]))

    if startUTC <= refUTC < endUTC:
        stateLabel = "active"
        countdownText = formatDurationCountdown(endUTC - refUTC)
    elif refUTC < startUTC:
        stateLabel = "upcoming"
        countdownText = formatDurationCountdown(startUTC - refUTC)
    else:
        stateLabel = "expired"
        countdownText = ""

    return {
        **weekItem,
        "startUTC": startUTC,
        "endUTC": endUTC,
        "state": stateLabel,
        "countdownText": countdownText,
    }


def classifyDailyDealWindow(dealItem: dict, nowUTC: datetime | None = None) -> dict:
    """Computes live active / upcoming / expired status for a 24-hour daily Atomic Shop deal (12:00 PM ET)."""
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    if refUTC.tzinfo is None:
        refUTC = refUTC.replace(tzinfo=timezone.utc)

    availISO = dealItem.get("available_date")
    if not availISO:
        return {**dealItem, "startUTC": None, "endUTC": None, "state": "unknown", "countdownText": ""}

    startDateObj = date.fromisoformat(availISO)
    startUTC = easternNoonToUTC(startDateObj)
    endUTC = easternNoonToUTC(startDateObj + timedelta(days=1))

    if startUTC <= refUTC < endUTC:
        stateLabel = "active"
        countdownText = formatDurationCountdown(endUTC - refUTC)
    elif refUTC < startUTC:
        stateLabel = "upcoming"
        countdownText = formatDurationCountdown(startUTC - refUTC)
    else:
        stateLabel = "expired"
        countdownText = ""

    return {
        **dealItem,
        "startUTC": startUTC,
        "endUTC": endUTC,
        "state": stateLabel,
        "countdownText": countdownText,
    }


def _buildCandidateBethesdaURLs(nowUTC: datetime) -> list[tuple[str, int]]:
    """Builds current-month and previous-month candidate official Bethesda Atomic Shop URLs."""
    curYear = nowUTC.year
    curMonth = nowUTC.month
    prevYear = curYear - 1 if curMonth == 1 else curYear
    prevMonth = 12 if curMonth == 1 else curMonth - 1

    return [
        (
            bethesdaMonthlyURLTemplate.format(
                month=monthNumToSlug[curMonth],
                year=curYear,
            ),
            curYear,
        ),
        (
            bethesdaMonthlyURLTemplate.format(
                month=monthNumToSlug[prevMonth],
                year=prevYear,
            ),
            prevYear,
        ),
    ]


def fetchAndSaveAtomicShop(timeoutSeconds: int = 12) -> dict | None:
    """
    Fetches Bethesda's official monthly Atomic Shop update (with Nuka Knights slug-discovery
    fallback and gallery link) and writes data/atomic_shop.json atomically.
    """
    nowUTC = datetime.now(timezone.utc)
    nukaGalleryURL, discoveredBethesdaURL = discoverNukaKnightsLatestShopLinks(
        timeoutSeconds=min(timeoutSeconds, 10)
    )

    candidateURLs: list[tuple[str, int]] = []
    seenURLs: set[str] = set()
    for candURL, candYear in _buildCandidateBethesdaURLs(nowUTC):
        if candURL not in seenURLs:
            candidateURLs.append((candURL, candYear))
            seenURLs.add(candURL)
    if discoveredBethesdaURL and discoveredBethesdaURL not in seenURLs:
        candidateURLs.append((discoveredBethesdaURL, nowUTC.year))

    parsedData: dict | None = None
    for targetURL, fallbackYear in candidateURLs:
        try:
            resp = requests.get(targetURL, headers=shopRequestHeaders, timeout=timeoutSeconds)
            if not resp.ok:
                continue
            candidateParsed = parseBethesdaMonthlyShopHTML(
                resp.text,
                sourceURL=resp.url,
                fallbackYear=fallbackYear,
            )
            if candidateParsed.get("weeks"):
                parsedData = candidateParsed
                break
        except requests.RequestException:
            continue

    if not parsedData:
        return None

    payload = {
        "fetched_at": nowUTC.isoformat(),
        "source_url": parsedData["source_url"],
        "nuka_knights_url": nukaGalleryURL or nukaKnightsShopIndexURL,
        "title": parsedData["title"],
        "year": parsedData["year"],
        "month": parsedData["month"],
        "monthly_perks": parsedData["monthly_perks"],
        "weeks": parsedData["weeks"],
    }

    atomicShopCachePath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = atomicShopCachePath.with_suffix(".tmp")
    tmpPath.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmpPath.replace(atomicShopCachePath)
    return payload


def loadAtomicShopData(allowNetworkRefresh: bool = True, maxAgeSeconds: int = 43200) -> dict:
    """
    Reads local data/atomic_shop.json in <1ms. If missing or older than maxAgeSeconds,
    attempts one lightweight refresh and degrades gracefully if offline.
    """
    nowUTC = datetime.now(timezone.utc)
    cachedData: dict | None = None

    if atomicShopCachePath.exists():
        try:
            cachedData = json.loads(atomicShopCachePath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cachedData = None

    needsRefresh = True
    if cachedData and cachedData.get("fetched_at"):
        try:
            fetchedDT = datetime.fromisoformat(cachedData["fetched_at"])
            if fetchedDT.tzinfo is None:
                fetchedDT = fetchedDT.replace(tzinfo=timezone.utc)
            needsRefresh = (nowUTC - fetchedDT).total_seconds() > maxAgeSeconds
        except ValueError:
            needsRefresh = True

    if needsRefresh and allowNetworkRefresh:
        freshData = fetchAndSaveAtomicShop()
        if freshData:
            return freshData

    if cachedData:
        return cachedData

    return {
        "fetched_at": None,
        "source_url": None,
        "nuka_knights_url": nukaKnightsShopIndexURL,
        "title": None,
        "year": None,
        "month": None,
        "monthly_perks": [],
        "weeks": [],
    }


if __name__ == "__main__":
    result = fetchAndSaveAtomicShop()
    if result:
        totalFeatured = sum(len(w["featured_items"]) for w in result["weeks"])
        totalDaily = sum(len(w["daily_offers"]) for w in result["weeks"])
        print(
            f"Synced Atomic Shop: {result['title']} | "
            f"{len(result['monthly_perks'])} monthly perks | "
            f"{len(result['weeks'])} weeks | {totalFeatured} featured | {totalDaily} daily deals"
        )
    else:
        print("Failed to sync Atomic Shop schedule.", file=sys.stderr)
        sys.exit(1)
