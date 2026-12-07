import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

rootDir = Path(__file__).resolve().parent.parent
minervaListsPath = rootDir / "data" / "minerva_lists.json"
wikiAPIURL = "https://fallout.wiki/api.php"
wikiHeaders = {
    "User-Agent": "Market76TradeTerminal/1.3 (Minerva Catalog Sync; +https://market76.trade)"
}
batchSize = 50

# Regular sale lists (18 total). Big Sales (4, 8, 12, 16, 20, 24) combine their 3 preceding lists.
baseSaleNumbers = (1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15, 17, 18, 19, 21, 22, 23)

# Manual fallbacks for plans missing |value on fallout.wiki infoboxes:
# { cleanName: (baseBullionPrice_or_None, minervaBullionPrice) }
manualPriceOverrides: dict[str, tuple[int | None, int]] = {
    "Plan: Cowboy Chaps": (150, 113),
    "Plan: Cowboy Duster": (150, 113),
    "Plan: Cowboy Hat": (100, 75),
    # Daily Ops exclusives have no regular bullion vendor price, only Minerva's price
    "Plan: Flatwoods Monster Tube": (None, 1500),
    "Plan: Hot Rod Flames Handmade Skin": (None, 350),
}

suffixCleanRegex = re.compile(r"\s*\(Fallout 76\)\s*$", re.IGNORECASE)
infoboxValueRegex = re.compile(r"\|\s*value\s*=\s*([0-9][0-9,]*)", re.IGNORECASE)
minervaPriceTextRegex = re.compile(
    r"Minerva[^.\n]{0,120}?([0-9][0-9,]*)\s*(?:\{\{\s*bullion\s*\}\}|\[\[Gold Bullion\]\]|Gold Bullion)",
    re.IGNORECASE,
)


def fetchCategoryPages(httpSession: requests.Session, categoryTitle: str) -> list[str]:
    """Fetches all namespace-0 page titles in a MediaWiki category."""
    pageTitles: list[str] = []
    cmContinue = None
    while True:
        params = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": categoryTitle,
            "cmtype": "page",
            "cmlimit": "500",
            "format": "json",
        }
        if cmContinue:
            params["cmcontinue"] = cmContinue
        resp = httpSession.get(wikiAPIURL, params=params, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        for member in payload.get("query", {}).get("categorymembers", []):
            if member.get("ns") == 0 and member.get("title"):
                pageTitles.append(member["title"])
        cmContinue = payload.get("continue", {}).get("cmcontinue")
        if not cmContinue:
            break
        time.sleep(0.15)
    return pageTitles


def fetchPlanBullionPrices(
    httpSession: requests.Session, rawTitles: list[str]
) -> dict[str, tuple[int | None, int | None]]:
    """
    Fetches plan infobox wikitext in batches of 50 and returns:
    { rawTitle: (baseBullionPrice, minervaDiscountedPrice) }.
    Fallout 76 applies a 25% discount rounded half-up (int(base * 0.75 + 0.5)).
    """
    priceMap: dict[str, tuple[int | None, int | None]] = {}
    uniqueTitles = sorted(set(rawTitles))

    for startIdx in range(0, len(uniqueTitles), batchSize):
        batchTitles = uniqueTitles[startIdx : startIdx + batchSize]
        resp = httpSession.get(
            wikiAPIURL,
            params={
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "redirects": "1",
                "format": "json",
                "titles": "|".join(batchTitles),
            },
            timeout=25,
        )
        resp.raise_for_status()
        queryData = resp.json().get("query", {})
        pages = queryData.get("pages", {})

        # Map normalized/redirected titles back to our requested title keys
        redirectMap = {
            r["to"]: r["from"] for r in queryData.get("redirects", []) if "to" in r and "from" in r
        }

        for pageID, pageData in pages.items():
            if pageID == "-1":
                continue
            resolvedTitle = pageData.get("title", "")
            origTitle = redirectMap.get(resolvedTitle, resolvedTitle)
            revisions = pageData.get("revisions", [])
            wikitext = (
                revisions[0].get("slots", {}).get("main", {}).get("*", "") if revisions else ""
            )

            infoboxSlice = wikitext[:2200]
            valMatch = infoboxValueRegex.search(infoboxSlice)
            basePrice: int | None = None
            minervaPrice: int | None = None

            if valMatch:
                parsedVal = int(valMatch.group(1).replace(",", ""))
                if parsedVal > 0:
                    basePrice = parsedVal
                    minervaPrice = int(basePrice * 0.75 + 0.5)

            # Fallback: inspect Locations prose if infobox value is absent
            if minervaPrice is None:
                proseMatch = minervaPriceTextRegex.search(wikitext)
                if proseMatch:
                    minervaPrice = int(proseMatch.group(1).replace(",", ""))

            priceMap[origTitle] = (basePrice, minervaPrice)
            priceMap[resolvedTitle] = (basePrice, minervaPrice)

        time.sleep(0.15)

    return priceMap


def syncMinervaLists() -> dict:
    """Pulls all 18 base Minerva sale lists from fallout.wiki and saves data/minerva_lists.json."""
    httpSession = requests.Session()
    httpSession.headers.update(wikiHeaders)

    listToRawTitles: dict[int, list[str]] = {}
    allRawTitles: list[str] = []

    print("Step 1/2: Fetching Category:Minerva Sale 1..23 from fallout.wiki...")
    for listNum in baseSaleNumbers:
        catName = f"Category:Minerva Sale {listNum}"
        titles = fetchCategoryPages(httpSession, catName)
        listToRawTitles[listNum] = sorted(titles)
        allRawTitles.extend(titles)
        time.sleep(0.12)

    print(f"Found {len(allRawTitles)} plan entries ({len(set(allRawTitles))} unique). Fetching bullion prices...")
    priceMap = fetchPlanBullionPrices(httpSession, allRawTitles)

    listsPayload: dict[str, list[dict]] = {}
    missingPriceCount = 0

    for listNum in baseSaleNumbers:
        entries: list[dict] = []
        for rawTitle in listToRawTitles[listNum]:
            cleanName = suffixCleanRegex.sub("", rawTitle).strip()
            basePrice, minervaPrice = priceMap.get(rawTitle, (None, None))
            if minervaPrice is None and cleanName in manualPriceOverrides:
                basePrice, minervaPrice = manualPriceOverrides[cleanName]
            if minervaPrice is None:
                missingPriceCount += 1
            entries.append(
                {
                    "name": cleanName,
                    "wiki_title": rawTitle,
                    "base_price": basePrice,
                    "minerva_price": minervaPrice,
                    "base_list": listNum,
                }
            )
        entries.sort(key=lambda item: item["name"].lower())
        listsPayload[str(listNum)] = entries

    outputData = {
        "synced_at": datetime.now(timezone.utc).isoformat(),
        "source": "https://fallout.wiki/wiki/Minerva%27s_Emporium",
        "lists": listsPayload,
    }

    minervaListsPath.parent.mkdir(parents=True, exist_ok=True)
    minervaListsPath.write_text(
        json.dumps(outputData, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"[OK] Saved {len(allRawTitles)} items across {len(listsPayload)} base lists "
        f"to {minervaListsPath.name} (missing prices: {missingPriceCount})."
    )
    return outputData


if __name__ == "__main__":
    syncMinervaLists()
