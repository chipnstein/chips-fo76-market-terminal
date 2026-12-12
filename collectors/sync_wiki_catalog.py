import json
import re
import time
from pathlib import Path
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_PATH = ROOT_DIR / "data" / "fandom_cache.json"

WIKI_API_URL = "https://fallout.wiki/api.php"
HEADERS = {"User-Agent": "Terminal76Trade/1.12 (Catalog Sync; +https://terminal76.trade)"}
BATCH_SIZE = 50

ROOT_CATEGORIES = [
    "Category:Fallout 76 items",
    "Category:Fallout 76 plans",
    "Category:Fallout 76 workshop object plans",
    "Category:Fallout 76 recipes",
    "Category:Fallout 76 legendary mods",
    "Category:Fallout 76 power armor mods",
    "Category:Fallout 76 armor mods",
    "Category:Fallout 76 weapon mods",
    "Category:Fallout 76 outfits",
    "Category:Fallout 76 headwear",
    "Category:Fallout 76 Armor",
    "Category:Fallout 76 underarmors",
    "Category:Fallout 76 Hazmat Suits",
    "Category:Fallout 76 weapons",
    "Category:Fallout 76 bobbleheads",
]

SKIP_SUBCAT_KEYWORDS = (
    "cut content",
    "unobtainable",
    "unused",
    "atomic shop",
    "atom shop",
    "season",
    "nuclear winter",
    "images",
    "quest items",
    "notes",
    "holotapes",
    "keys",
    "tokens",
    "currencies",
    "fallout 3",
    "fallout 4",
    "new vegas",
    "fallout 2",
    "fallout shelter",
    "far harbor",
    "nuka-world",
    "automatron",
    "templates",
    "pages using",
    "articles with",
)

# Manual overrides: tradeable items flagged non-tradeable on the wiki or listed only as
# sub-variants on parent wiki pages (e.g. Hazmat Suit / Operative Underarmor variants)
FORCE_TRADEABLE_EXCEPTIONS = {
    "Plan: Vault Boy Plushie Backpack",
    "Plan: Vault Girl Plushie Backpack",
    "Urban Operative Underarmor",
    "Forest Operative Underarmor",
    "Enclave Secret Operative Underarmor",
    "Hazmat Suit - Pink",
    "Hazmat Suit - Teal",
}

# Fixed in-game numbered Fallout 76 perk magazine series (wiki pages use issue subtitles instead)
perkMagazineSeries: dict[str, int] = {
    "Astoundingly Awesome Tales": 13,
    "Backwoodsman": 10,
    "Grognak the Barbarian": 10,
    "Guns and Bullets": 10,
    "Live & Love": 9,
    "Scouts' Life": 10,
    "Tales from the West Virginia Hills": 5,
    "Tesla Science": 9,
    "Tumblers Today": 5,
    "U.S. Covert Operations Manual": 10,
    "Unstoppables": 5,
}

SUFFIX_RE = re.compile(r"\s*\(Fallout 76(?:\s+Legendary Mod)?\)\s*$", re.IGNORECASE)

# Matches infobox flags for non-tradeable items or non-cap currencies
NON_TRADEABLE_RE = re.compile(
    r"\|\s*(?:tradeable|tradable)\s*=\s*(?:no|false|0|n)\b"
    r"|\|\s*notrade\s*=\s*(?:yes|true|1|y)\b"
    r"|\{\{\s*Icon\s*\|\s*[^}]*(?:notrade|non-?tradeable|bullion|gold|stamp|atom|scrip|ticket)"
    r"|\|\s*(?:value|currency)\s*=\s*[^\n|{}]*(?:bullion|gold|stamp|atom|scrip|ticket|\bno\b)",
    re.IGNORECASE,
)


def fetch_category_members(
    session: requests.Session, category: str
) -> tuple[list[str], list[str]]:
    """Returns (page_titles, subcat_titles) for a given MediaWiki category."""
    pages: list[str] = []
    subcats: list[str] = []
    cmcontinue = None

    while True:
        params = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": category,
            "cmtype": "page|subcat",
            "cmlimit": "500",
            "format": "json",
        }
        if cmcontinue:
            params["cmcontinue"] = cmcontinue

        resp = session.get(WIKI_API_URL, params=params, timeout=20)
        resp.raise_for_status()
        data = resp.json()

        for member in data.get("query", {}).get("categorymembers", []):
            ns = member.get("ns")
            title = member.get("title", "")
            if ns == 0:
                pages.append(title)
            elif ns == 14:
                subcats.append(title)

        cmcontinue = data.get("continue", {}).get("cmcontinue")
        if not cmcontinue:
            break
        time.sleep(0.1)

    return pages, subcats


def should_skip_subcat(subcat_title: str) -> bool:
    low = subcat_title.lower()
    return any(kw in low for kw in SKIP_SUBCAT_KEYWORDS)


def filter_tradeable_titles(
    session: requests.Session, title_to_cat: dict[str, str]
) -> dict[str, str]:
    """Inspects page infoboxes in batches of 50 and drops untradeable items."""
    raw_titles = list(title_to_cat.keys())
    tradeable: dict[str, str] = {}
    skipped = 0

    for i in range(0, len(raw_titles), BATCH_SIZE):
        batch = raw_titles[i : i + BATCH_SIZE]
        params = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "redirects": "1",
            "format": "json",
            "titles": "|".join(batch),
        }
        try:
            resp = session.get(WIKI_API_URL, params=params, timeout=20)
            resp.raise_for_status()
            pages = resp.json().get("query", {}).get("pages", {})
        except requests.RequestException as e:
            print(f"[Warn] Batch {i // BATCH_SIZE + 1} failed, keeping batch: {e}")
            for raw_t in batch:
                clean_t = SUFFIX_RE.sub("", raw_t).strip()
                tradeable[clean_t] = title_to_cat[raw_t]
            continue

        for page_id, page_data in pages.items():
            if page_id == "-1":
                continue
            raw_t = page_data.get("title", "")
            clean_t = SUFFIX_RE.sub("", raw_t).strip()
            if not clean_t:
                continue

            revisions = page_data.get("revisions", [])
            wikitext = (
                revisions[0].get("slots", {}).get("main", {}).get("*", "")
                if revisions
                else ""
            )
            # Only inspect the infobox area at the top of the page
            infobox_slice = wikitext[:2000]

            if clean_t not in FORCE_TRADEABLE_EXCEPTIONS and NON_TRADEABLE_RE.search(infobox_slice):
                skipped += 1
                continue

            tradeable[clean_t] = title_to_cat.get(raw_t, "Fallout 76 items")

        time.sleep(0.1)

    print(f"Filtered out {skipped:,} untradeable / non-cap items.", flush=True)
    return tradeable


def sync_catalog(max_depth: int = 2) -> None:
    session = requests.Session()
    session.headers.update(HEADERS)

    visited_cats: set[str] = set()
    queue: list[tuple[str, int]] = [(cat, 0) for cat in ROOT_CATEGORIES]
    raw_discovered: dict[str, str] = {}

    print("Step 1/2: Crawling fallout.wiki categories...", flush=True)
    while queue:
        cat, depth = queue.pop(0)
        if cat in visited_cats:
            continue
        visited_cats.add(cat)

        try:
            pages, subcats = fetch_category_members(session, cat)
        except requests.RequestException as e:
            print(f"[Skip] Error fetching {cat}: {e}", flush=True)
            continue

        clean_cat = cat.replace("Category:", "").strip()
        for title in pages:
            if title not in raw_discovered:
                raw_discovered[title] = clean_cat

        if depth < max_depth:
            for sub in subcats:
                if sub not in visited_cats and not should_skip_subcat(sub):
                    queue.append((sub, depth + 1))

        time.sleep(0.1)

    print(f"Found {len(raw_discovered):,} raw pages across {len(visited_cats)} categories.", flush=True)
    if len(raw_discovered) < 100:
        raise SystemExit("Aborting catalog overwrite: network fetch returned too few wiki pages.")
    print("Step 2/2: Checking infoboxes for tradeable status...", flush=True)
    tradeable = filter_tradeable_titles(session, raw_discovered)

    # Always ensure manual exceptions & numbered Fallout 76 perk magazines are present
    for exc_item in FORCE_TRADEABLE_EXCEPTIONS:
        tradeable.setdefault(exc_item, "Manual Exception")
    for seriesTitle, maxIssue in perkMagazineSeries.items():
        for issueNum in range(1, maxIssue + 1):
            tradeable.setdefault(f"{seriesTitle} {issueNum}", "Fallout 76 perk magazines")

    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    sorted_cache = dict(sorted(tradeable.items(), key=lambda kv: kv[0].lower()))
    tmpPath = CACHE_PATH.with_suffix(".tmp")
    tmpPath.write_text(
        json.dumps(sorted_cache, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    tmpPath.replace(CACHE_PATH)

    print(f"Done! Saved {len(sorted_cache):,} tradeable items to {CACHE_PATH.name}.")


if __name__ == "__main__":
    sync_catalog()