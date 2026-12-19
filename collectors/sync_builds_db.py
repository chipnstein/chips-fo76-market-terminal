"""
Live game-data sync collector for Terminal76.trade's Builds & Synergy DB
(`data/builds_mechanics.db`).

Sources (current live patch only, never historical patch-note scraping):
1. `FWDekker/fo76-dumps` latest GitHub release (4 compact tabular files:
   `tabular.WEAP.csv`, `tabular.ARMO.csv`, `tabular.ALCH.csv`, `tabular.OMOD.csv.7z`).
2. `fallout.wiki` MediaWiki API (CC BY-SA 3.0) for live Perk Card infoboxes,
   Legendary Perks, 1*-4* Legendary Mods, Armor/PA Set Bonuses, and Mutations.

Writes atomically via a temp SQLite file so an interrupted sync never leaves a
corrupted database. Strictly isolated from all trading/stash/map databases.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from typing import Any
import urllib.parse
import urllib.request


rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.builds_db import defaultBuildsDBPath, initBuildsSchema


userAgent = "Terminal76-BuildsSync/1.0 (+https://terminal76.trade)"
fo76DumpsAPIURL = "https://api.github.com/repos/FWDekker/fo76-dumps/releases/latest"
falloutWikiAPIURL = "https://fallout.wiki/api.php"

specialFullToCode: dict[str, str] = {
    "strength": "S",
    "perception": "P",
    "endurance": "E",
    "charisma": "C",
    "intelligence": "I",
    "agility": "A",
    "luck": "L",
}


# ---------------------------------------------------------------------------
# Pure-stdlib HTML table & wikitext helpers (zero third-party parser deps)
# ---------------------------------------------------------------------------

class WikiTableParser(HTMLParser):
    """Extracts H2/H3 headings and top-level HTML tables using Python stdlib."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[dict[str, Any]] = []
        self._curH2 = ""
        self._curH3 = ""
        self._headingTag: str | None = None
        self._headingBuf: list[str] = []
        self._tableDepth = 0
        self._curTable: dict[str, Any] | None = None
        self._curRow: list[dict[str, Any]] | None = None
        self._curCell: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrMap = dict(attrs)
        if tag in ("h2", "h3") and self._tableDepth == 0:
            self._headingTag = tag
            self._headingBuf = []
            return
        if tag == "table":
            self._tableDepth += 1
            if self._tableDepth == 1:
                self._curTable = {"h2": self._curH2, "h3": self._curH3, "rows": []}
            return
        if self._tableDepth == 1:
            if tag == "tr":
                self._curRow = []
            elif tag in ("td", "th") and self._curRow is not None:
                try:
                    rowspan = int(attrMap.get("rowspan") or 1)
                except ValueError:
                    rowspan = 1
                self._curCell = {"tag": tag, "rowspan": rowspan, "text": [], "links": []}
            elif tag == "a" and self._curCell is not None:
                href = attrMap.get("href") or ""
                title = attrMap.get("title") or ""
                if href.startswith("/wiki/") and not href.startswith("/wiki/File:"):
                    self._curCell["links"].append((href, title))
            elif tag == "br" and self._curCell is not None:
                self._curCell["text"].append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == self._headingTag:
            rawHeading = "".join(self._headingBuf)
            cleanHeading = re.sub(r"\[edit\]$", "", re.sub(r"\s+", " ", rawHeading).strip()).strip()
            if tag == "h2":
                self._curH2 = cleanHeading
                self._curH3 = ""
            elif tag == "h3":
                self._curH3 = cleanHeading
            self._headingTag = None
            self._headingBuf = []
            return
        if tag == "table":
            if self._tableDepth == 1 and self._curTable is not None:
                self.tables.append(self._curTable)
                self._curTable = None
            self._tableDepth = max(0, self._tableDepth - 1)
            return
        if self._tableDepth == 1:
            if tag in ("td", "th") and self._curCell is not None and self._curRow is not None:
                self._curCell["text"] = re.sub(r"\s+", " ", "".join(self._curCell["text"])).strip()
                self._curRow.append(self._curCell)
                self._curCell = None
            elif tag == "tr" and self._curRow is not None and self._curTable is not None:
                if self._curRow:
                    self._curTable["rows"].append(self._curRow)
                self._curRow = None

    def handle_data(self, data: str) -> None:
        if self._headingTag:
            self._headingBuf.append(data)
        elif self._curCell is not None:
            self._curCell["text"].append(data)


def slugifyKey(rawText: str) -> str:
    """Normalizes an item/perk/mod name into a stable lowercase underscore key."""
    cleaned = rawText.lower().strip()
    cleaned = cleaned.replace("'", "").replace(".", "")
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned)
    return cleaned.strip("_")


def cleanWikiMarkup(rawText: str) -> str:
    """Converts common MediaWiki infobox markup into readable plain text."""
    if not rawText:
        return ""
    txt = rawText
    # Remove HTML comments and footnote tags
    txt = re.sub(r"<!--.*?-->", "", txt, flags=re.DOTALL)
    txt = re.sub(r"<ref[^>]*>.*?</ref>", "", txt, flags=re.DOTALL | re.IGNORECASE)
    txt = re.sub(r"<ref[^>]*/>", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<br\s*/?>", " ", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", "", txt)
    # Extract Form ID from {{ID|00123456}}
    txt = re.sub(r"\{\{ID\|([^}|]+)(?:\|[^}]*)?\}\}", r"\1", txt, flags=re.IGNORECASE)
    # Strip remaining simple templates like {{icon|...}} or {{in|FO76}}
    txt = re.sub(r"\{\{[^{}]*\}\}", "", txt)
    # Convert wiki links: [[Target|Label]] -> Label, [[Target]] -> Target
    txt = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", txt)
    txt = re.sub(r"\[\[([^\]]+)\]\]", r"\1", txt)
    # Strip bold/italic quotes
    txt = txt.replace("'''", "").replace("''", "")
    # Remove [note N] or [bug N] brackets
    txt = re.sub(r"\[(?:note|bug)\s*\d+\]", "", txt, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", txt).strip()


def normalizeFormID(rawVal: str) -> str:
    """Extracts an 8-char lowercase hex Form ID if present."""
    match = re.search(r"\b([0-9a-fA-F]{6,8})\b", rawVal or "")
    if not match:
        return ""
    return match.group(1).lower().zfill(8)


def httpGetJSON(url: str, timeoutSec: int = 30) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": userAgent})
    with urllib.request.urlopen(req, timeout=timeoutSec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def downloadFile(url: str, destPath: Path) -> None:
    if destPath.exists() and destPath.stat().st_size > 0:
        return
    req = urllib.request.Request(url, headers={"User-Agent": userAgent})
    with urllib.request.urlopen(req, timeout=120) as resp, destPath.open("wb") as outFile:
        while True:
            chunk = resp.read(262_144)
            if not chunk:
                break
            outFile.write(chunk)


def extract7zArchive(archivePath: Path, destDir: Path) -> None:
    """Extracts a .7z archive using bsdtar/tar, 7z/7za, or py7zr (Windows & Pi ARM64 compatible)."""
    for binName in ("bsdtar", "tar"):
        binPath = shutil.which(binName)
        if binPath:
            res = subprocess.run(
                [binPath, "-xf", str(archivePath), "-C", str(destDir)],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return
    for binName in ("7z", "7za", "7zz"):
        binPath = shutil.which(binName)
        if binPath:
            res = subprocess.run(
                [binPath, "x", "-y", f"-o{destDir}", str(archivePath)],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return
    try:
        import py7zr  # type: ignore[import-not-found]
        with py7zr.SevenZipFile(archivePath, mode="r") as zf:
            zf.extractall(path=destDir)
        return
    except ImportError as exc:
        raise RuntimeError(
            "Unable to extract .7z archive. Install `libarchive-tools` (bsdtar), `7zip`, or `py7zr`."
        ) from exc


def fetchWikiParsedHTML(pageTitle: str, cacheDir: Path | None = None, slug: str = "") -> str:
    if cacheDir and slug:
        cacheFile = cacheDir / f"{slug}.html"
        if cacheFile.exists() and cacheFile.stat().st_size > 0:
            return cacheFile.read_text(encoding="utf-8")
    url = falloutWikiAPIURL + "?" + urllib.parse.urlencode(
        {"action": "parse", "page": pageTitle, "prop": "text", "format": "json"}
    )
    payload = httpGetJSON(url, timeoutSec=40)
    htmlText = payload["parse"]["text"]["*"]
    if cacheDir and slug:
        cacheDir.mkdir(parents=True, exist_ok=True)
        (cacheDir / f"{slug}.html").write_text(htmlText, encoding="utf-8")
    return htmlText


def fetchWikiWikitextBatch(titles: list[str], cacheDir: Path | None = None) -> dict[str, dict[str, str]]:
    """Batch-fetches individual perk wikitext pages in groups of 45 (minimizes API calls)."""
    cacheFile = (cacheDir / "perk_infoboxes_cache.json") if cacheDir else None
    cachedPages: dict[str, dict[str, str]] = {}
    if cacheFile and cacheFile.exists():
        try:
            cachedPages = json.loads(cacheFile.read_text(encoding="utf-8"))
        except ValueError:
            cachedPages = {}

    missingTitles = [t for t in titles if t and t not in cachedPages]
    batchSize = 45
    for idx in range(0, len(missingTitles), batchSize):
        chunk = missingTitles[idx : idx + batchSize]
        url = falloutWikiAPIURL + "?" + urllib.parse.urlencode(
            {
                "action": "query",
                "titles": "|".join(chunk),
                "prop": "revisions",
                "rvprop": "content|timestamp",
                "rvslots": "main",
                "redirects": "1",
                "format": "json",
            }
        )
        data = httpGetJSON(url, timeoutSec=45)
        queryObj = data.get("query", {})
        # Track redirect & normalization chains so requested titles map back cleanly
        normMap = {r["from"]: r["to"] for r in queryObj.get("normalized", [])}
        redirMap = {r["from"]: r["to"] for r in queryObj.get("redirects", [])}
        byFinalTitle: dict[str, dict[str, str]] = {}
        for page in queryObj.get("pages", {}).values():
            revs = page.get("revisions", [])
            if not revs:
                continue
            byFinalTitle[page.get("title", "")] = {
                "title": page.get("title", ""),
                "timestamp": revs[0].get("timestamp", ""),
                "content": revs[0].get("slots", {}).get("main", {}).get("*", ""),
            }
        for reqTitle in chunk:
            resolved = normMap.get(reqTitle, reqTitle)
            resolved = redirMap.get(resolved, resolved)
            if resolved in byFinalTitle:
                cachedPages[reqTitle] = byFinalTitle[resolved]

    if cacheFile and missingTitles:
        cacheFile.parent.mkdir(parents=True, exist_ok=True)
        cacheFile.write_text(json.dumps(cachedPages), encoding="utf-8")
    return cachedPages


def parsePerkInfobox(wikitext: str) -> dict[str, str]:
    """Extracts key=value fields from `{{Infobox perk FO76 ...}}` cleanly handling nested braces."""
    startMatch = re.search(r"\{\{\s*Infobox\s+perk\s+FO76\b", wikitext, flags=re.IGNORECASE)
    if not startMatch:
        return {}
    pos = startMatch.end()
    depth = 2
    endPos = pos
    while pos < len(wikitext) and depth > 0:
        if wikitext[pos : pos + 2] == "{{":
            depth += 2
            pos += 2
            continue
        if wikitext[pos : pos + 2] == "}}":
            depth -= 2
            pos += 2
            endPos = pos - 2
            continue
        pos += 1
    body = wikitext[startMatch.end() : endPos]
    fields: dict[str, str] = {}
    curKey: str | None = None
    curValParts: list[str] = []
    for line in body.splitlines():
        m = re.match(r"^\s*\|\s*([a-zA-Z0-9_ ]+?)\s*=\s*(.*)$", line)
        if m:
            if curKey is not None:
                fields[curKey] = "\n".join(curValParts).strip()
            curKey = m.group(1).strip().lower()
            curValParts = [m.group(2).strip()]
        elif curKey is not None:
            curValParts.append(line.strip())
    if curKey is not None:
        fields[curKey] = "\n".join(curValParts).strip()
    return fields


# ---------------------------------------------------------------------------
# Section parsers (Perks, Legendary Perks, Legendary Mods, Mutations, Gear)
# ---------------------------------------------------------------------------

def parsePerksFromWiki(perksHTML: str, wikiCacheDir: Path | None) -> list[dict[str, Any]]:
    """
    Combines the canonical Regular & Ghoul Perk tables from `Fallout 76 Perks`
    with batched live individual `{{Infobox perk FO76}}` fetches so every perk
    has current 2026 rank costs (`cardpoints`) and descriptions.
    """
    parser = WikiTableParser()
    parser.feed(perksHTML)

    seedPerks: list[dict[str, Any]] = []
    seenKeys: set[str] = set()

    for table in parser.tables:
        h2Low = table["h2"].lower()
        h3Low = table["h3"].lower()
        if "regular perk" not in h2Low and "ghoul perk" not in h2Low:
            continue
        statCode = specialFullToCode.get(h3Low, "")
        if not statCode:
            continue
        isGhoul = "ghoul" in h2Low

        curPerk: dict[str, Any] | None = None
        for row in table["rows"]:
            texts = [c["text"] for c in row]
            if not texts or texts[0].endswith("Perks") or texts[0].endswith("(Ghoul-only)"):
                continue
            if len(texts) >= 2 and texts[1] == "Name":
                continue

            # New perk header row usually has 6 cells: [Image, Name, Level, Rank, Description, FormID]
            if len(row) >= 5 and row[1]["text"] and not row[1]["text"].isdigit():
                perkName = row[1]["text"].strip()
                wikiTitle = ""
                for _href, linkTitle in row[1]["links"]:
                    if linkTitle:
                        wikiTitle = linkTitle
                        break
                try:
                    minLevel = int(re.sub(r"[^\d]", "", row[2]["text"]) or 1)
                except ValueError:
                    minLevel = 1
                try:
                    rankNum = int(re.sub(r"[^\d]", "", row[3]["text"]) or 1)
                except ValueError:
                    rankNum = 1
                descText = cleanWikiMarkup(row[4]["text"])
                formID = normalizeFormID(row[5]["text"]) if len(row) >= 6 else ""

                perkKey = slugifyKey(perkName)
                if perkKey in seenKeys:
                    curPerk = None
                    continue
                seenKeys.add(perkKey)
                curPerk = {
                    "perkKey": perkKey,
                    "name": perkName,
                    "specialStat": statCode,
                    "isGhoulOnly": isGhoul,
                    "minLevel": minLevel,
                    "wikiTitle": wikiTitle or perkName,
                    "wikiRevision": "",
                    "tableRanks": [
                        {"rank": rankNum, "pointCost": rankNum, "description": descText, "formID": formID, "editorID": ""}
                    ],
                }
                seedPerks.append(curPerk)
            elif curPerk is not None and len(row) >= 2:
                # Continuation rank row: [Rank, Description, FormID]
                if row[0]["text"].isdigit():
                    rankNum = int(row[0]["text"])
                    descText = cleanWikiMarkup(row[1]["text"])
                    formID = normalizeFormID(row[2]["text"]) if len(row) >= 3 else ""
                    curPerk["tableRanks"].append(
                        {"rank": rankNum, "pointCost": rankNum, "description": descText, "formID": formID, "editorID": ""}
                    )

    # Batch-fetch live individual perk pages for up-to-date 2026 cardpoints & descriptions
    allTitles = [p["wikiTitle"] for p in seedPerks]
    infoboxPages = fetchWikiWikitextBatch(allTitles, cacheDir=wikiCacheDir)

    finalPerks: list[dict[str, Any]] = []
    for perk in seedPerks:
        pageInfo = infoboxPages.get(perk["wikiTitle"], {})
        wikitext = pageInfo.get("content", "")
        perk["wikiRevision"] = pageInfo.get("timestamp", "")
        ib = parsePerkInfobox(wikitext) if wikitext else {}

        # Extract per-rank data from {{Infobox perk FO76}} if available
        ranksFromInfobox: list[dict[str, Any]] = []
        if ib:
            if ib.get("requires"):
                lvlMatch = re.search(r"\d+", ib["requires"])
                if lvlMatch:
                    perk["minLevel"] = int(lvlMatch.group(0))
            for rIdx in range(1, 6):
                suffix = "" if rIdx == 1 else str(rIdx)
                effRaw = ib.get(f"effect{suffix}", "")
                ptsRaw = ib.get(f"cardpoints{suffix}", "")
                edidRaw = ib.get(f"edid{suffix}", "")
                fidRaw = ib.get(f"formid{suffix}", "")
                if not effRaw and rIdx > 1:
                    break
                if effRaw:
                    ptsMatch = re.search(r"\d+", ptsRaw)
                    pointCost = int(ptsMatch.group(0)) if ptsMatch else rIdx
                    ranksFromInfobox.append(
                        {
                            "rank": rIdx,
                            "pointCost": pointCost,
                            "description": cleanWikiMarkup(effRaw),
                            "formID": normalizeFormID(fidRaw),
                            "editorID": cleanWikiMarkup(edidRaw),
                        }
                    )

        chosenRanks = ranksFromInfobox if ranksFromInfobox else perk["tableRanks"]
        # Backfill missing Form IDs from the master table if infobox omitted them
        for idx, rk in enumerate(chosenRanks):
            if not rk.get("formID") and idx < len(perk["tableRanks"]):
                rk["formID"] = perk["tableRanks"][idx].get("formID", "")

        finalPerks.append(
            {
                "perkKey": perk["perkKey"],
                "name": perk["name"],
                "specialStat": perk["specialStat"],
                "isGhoulOnly": 1 if perk["isGhoulOnly"] else 0,
                "minLevel": perk["minLevel"],
                "maxRank": len(chosenRanks) or 1,
                "ranks": chosenRanks,
                "wikiTitle": perk["wikiTitle"],
                "wikiRevision": perk["wikiRevision"],
            }
        )
    return finalPerks


def parseLegendaryPerksFromWiki(legPerksHTML: str) -> list[dict[str, Any]]:
    """Parses active Regular and Ghoul Legendary Perks (skipping Unused table)."""
    parser = WikiTableParser()
    parser.feed(legPerksHTML)
    results: list[dict[str, Any]] = []
    seenKeys: set[str] = set()

    for table in parser.tables:
        h2Low = table["h2"].lower()
        if "unused" in h2Low:
            continue
        if "list" not in h2Low and "ghoul" not in h2Low:
            continue
        isGhoul = "ghoul" in h2Low

        curItem: dict[str, Any] | None = None
        for row in table["rows"]:
            texts = [c["text"] for c in row]
            if not texts or texts[0].startswith("Legendary Perks") or texts[0] == "Name":
                continue
            if len(row) >= 4 and row[0]["text"] and not row[0]["text"].isdigit():
                name = row[0]["text"].strip()
                legKey = slugifyKey(name)
                if legKey in seenKeys:
                    curItem = None
                    continue
                seenKeys.add(legKey)
                rankNum = int(row[2]["text"]) if row[2]["text"].isdigit() else 1
                descText = cleanWikiMarkup(row[3]["text"])
                formID = normalizeFormID(row[4]["text"]) if len(row) >= 5 else ""

                boostStat = ""
                if name.lower().startswith("legendary "):
                    statWord = name.lower().replace("legendary ", "").strip()
                    boostStat = specialFullToCode.get(statWord, "")

                curItem = {
                    "legPerkKey": legKey,
                    "name": name,
                    "isGhoulOnly": 1 if isGhoul else 0,
                    "isSpecialBoost": 1 if boostStat else 0,
                    "boostStat": boostStat,
                    "ranks": [{"rank": rankNum, "description": descText, "formID": formID}],
                    "formID": formID,
                }
                results.append(curItem)
            elif curItem is not None and len(row) >= 2 and row[0]["text"].isdigit():
                rankNum = int(row[0]["text"])
                descText = cleanWikiMarkup(row[1]["text"])
                formID = normalizeFormID(row[2]["text"]) if len(row) >= 3 else ""
                curItem["ranks"].append({"rank": rankNum, "description": descText, "formID": formID})
    return results


def parseLegendaryModsFromWiki(
    slotType: str,
    htmlText: str,
    omodByFormID: dict[str, dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """
    Parses 1*-4* Legendary Mods from a wiki slot page (`weapon`, `armor`, `power_armor`)
    and extracts any Set Bonuses table present on armor/PA pages.
    """
    parser = WikiTableParser()
    parser.feed(htmlText)

    mods: list[dict[str, Any]] = []
    seenModKeys: set[str] = set()
    setBonuses: dict[str, str] = {}

    # Track how many sub-tables appear under each star heading on weapon pages:
    # order on fallout.wiki is 0=all weapons, 1=melee only, 2=ranged only.
    weaponStarSubIdx: dict[int, int] = {}

    for table in parser.tables:
        h2Low = table["h2"].lower()
        h3Low = table["h3"].lower()

        if "set bonus" in h2Low:
            for row in table["rows"]:
                if len(row) >= 4 and row[0]["text"] not in ("Name", "Set Bonuses", ""):
                    bonusName = row[0]["text"].strip()
                    bonusDesc = cleanWikiMarkup(row[1]["text"])
                    avail = row[3]["text"].strip()
                    if avail and bonusDesc:
                        setBonuses[avail.lower()] = f"{bonusName}: {bonusDesc}"
            continue

        if "gameplay" not in h2Low:
            continue
        starMatch = re.match(r"(\d)-star", h3Low)
        if not starMatch:
            continue
        starTier = int(starMatch.group(1))

        weaponScope = "all"
        if slotType == "weapon":
            subIdx = weaponStarSubIdx.get(starTier, 0)
            weaponStarSubIdx[starTier] = subIdx + 1
            weaponScope = ("all", "melee", "ranged")[min(subIdx, 2)]

        for row in table["rows"]:
            if len(row) < 3:
                continue
            name = row[0]["text"].strip()
            if not name or name == "Name":
                continue
            descText = cleanWikiMarkup(row[1]["text"])
            notesText = cleanWikiMarkup(row[2]["text"])
            formID = normalizeFormID(row[3]["text"]) if len(row) >= 4 else ""

            omodRow = omodByFormID.get(formID, {})
            # Cross-check scope from live OMOD target keywords only when the wiki row
            # has a single Form ID (dual-FormID all-weapon mods like Rapid & Vital list
            # the melee Form ID first and the ranged Form ID second).
            rawFormCell = row[3]["text"] if len(row) >= 4 else ""
            allFormIDsInCell = re.findall(r"\b[0-9a-fA-F]{6,8}\b", rawFormCell)
            targetKWs = _parseJSONList(omodRow.get("Target keywords", ""))
            if slotType == "weapon" and targetKWs and len(allFormIDsInCell) <= 1 and weaponScope != "all":
                joinedKW = " ".join(targetKWs).lower()
                if "weaponmelee" in joinedKW:
                    weaponScope = "melee"
                elif "weaponranged" in joinedKW:
                    weaponScope = "ranged"

            modKey = f"{slotType}_{starTier}star_{slugifyKey(name)}"
            if modKey in seenModKeys:
                continue
            seenModKeys.add(modKey)

            # Prefer non-empty live OMOD description only when wiki description is missing
            if not descText and omodRow.get("Description"):
                descText = omodRow["Description"].strip()

            mods.append(
                {
                    "modKey": modKey,
                    "name": name,
                    "starTier": starTier,
                    "slotType": slotType,
                    "weaponScope": weaponScope,
                    "description": descText,
                    "notes": notesText,
                    "formID": formID,
                    "editorID": omodRow.get("Editor ID", "").strip(),
                    "attachPoint": omodRow.get("Attach point", "").strip(),
                    "targetKeywords": targetKWs,
                }
            )
    return mods, setBonuses


def backfillMissingLegendaryOMODs(
    existingMods: list[dict[str, Any]],
    omodRows: list[dict[str, str]],
) -> list[dict[str, Any]]:
    """
    Captures live craftable 1*-4* legendary OMODs from `tabular.OMOD.csv` that
    have not yet been added to `fallout.wiki` DPL tables (e.g., Patch 72 2*
    elemental weapon mods: Cryologist's, Pyro-Technician's, Poisoner's).
    """
    seenKeys = {m["modKey"] for m in existingMods}
    seenFormIDs = {m["formID"] for m in existingMods if m.get("formID")}
    added: list[dict[str, Any]] = []

    for r in omodRows:
        name = r.get("Name", "").strip()
        edid = r.get("Editor ID", "").strip()
        ap = r.get("Attach point", "").strip()
        if not name or not edid:
            continue
        edidLow = edid.lower()
        if any(bad in edidLow for bad in ("zzz_", "test_", "cut_", "unused", "reroll", "extract", "custom")):
            continue

        starMatch = re.search(r"ap_Legendary([1-4])\b", ap)
        if not starMatch:
            continue
        starTier = int(starMatch.group(1))

        targetKWs = _parseJSONList(r.get("Target keywords", ""))
        targetStr = " ".join(targetKWs).lower()
        if "ma_legendarycrafting_" not in targetStr:
            continue

        slotType = ""
        weaponScope = "all"
        if "ma_legendarycrafting_powerarmor" in targetStr:
            slotType = "power_armor"
        elif "ma_legendarycrafting_armor" in targetStr:
            slotType = "armor"
        elif "ma_legendarycrafting_weaponmelee" in targetStr:
            slotType = "weapon"
            weaponScope = "melee"
        elif "ma_legendarycrafting_weaponranged" in targetStr:
            slotType = "weapon"
            weaponScope = "ranged"
        elif "ma_legendarycrafting_weapon" in targetStr:
            slotType = "weapon"
            weaponScope = "all"

        if not slotType:
            continue

        formID = normalizeFormID(r.get("Form ID", ""))
        modKey = f"{slotType}_{starTier}star_{slugifyKey(name)}"
        if modKey in seenKeys or (formID and formID in seenFormIDs):
            continue
        seenKeys.add(modKey)
        if formID:
            seenFormIDs.add(formID)

        added.append(
            {
                "modKey": modKey,
                "name": name,
                "starTier": starTier,
                "slotType": slotType,
                "weaponScope": weaponScope,
                "description": r.get("Description", "").strip(),
                "notes": "Auto-backfilled from live SeventySix.esm OMOD record.",
                "formID": formID,
                "editorID": edid,
                "attachPoint": ap,
                "targetKeywords": targetKWs,
            }
        )

    if added:
        print(f"Backfilled {len(added)} live ESM legendary OMOD(s) not yet on wiki: {[a['modKey'] for a in added]}")
    return existingMods + added


def parseMutationsFromWiki(mutHTML: str) -> list[dict[str, Any]]:
    """Parses all 19 live Fallout 76 Mutations from `Fallout 76 Mutations`."""
    parser = WikiTableParser()
    parser.feed(mutHTML)
    results: list[dict[str, Any]] = []
    for table in parser.tables:
        if "mutations list" not in table["h2"].lower() or table["h3"]:
            continue
        for row in table["rows"]:
            if len(row) < 5:
                continue
            name = row[1]["text"].strip()
            if not name or name == "Name":
                continue
            mutKey = slugifyKey(name)
            conflicts = ""
            if mutKey == "herbivore":
                conflicts = "carnivore"
            elif mutKey == "carnivore":
                conflicts = "herbivore"
            results.append(
                {
                    "mutationKey": mutKey,
                    "name": name,
                    "positiveEffect": cleanWikiMarkup(row[2]["text"]),
                    "negativeEffect": cleanWikiMarkup(row[3]["text"]),
                    "serumName": row[4]["text"].strip(),
                    "formID": normalizeFormID(row[5]["text"]) if len(row) >= 6 else "",
                    "conflictsWith": conflicts,
                }
            )
    return results


def _parseJSONList(rawText: str) -> list[Any]:
    if not rawText:
        return []
    try:
        parsed = json.loads(rawText)
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


# ---------------------------------------------------------------------------
# Curated endgame Weapons, Armor/PA Sets, Normal Mods & Consumables from ESM
# ---------------------------------------------------------------------------

def inferWeaponCategoryAndDamage(name: str, keywords: list[str]) -> tuple[str, list[str]]:
    """Derives weapon category and damage types from live ESM weapon keywords."""
    kwStr = " ".join(keywords).lower()
    nameLow = name.lower()

    if "weapontypebow" in kwStr or "bow" in nameLow or "crossbow" in nameLow:
        cat = "bow"
    elif "weapontypeheavygun" in kwStr or any(k in nameLow for k in ("minigun", "gatling", "caster", "cremator", "flamer", "holy fire", "light machine gun", "red terror", "50 cal", "pepper shaker", "cryolator", "harpoons", "broadsider")):
        cat = "heavy"
    elif "weapontypeunarmed" in kwStr or any(k in nameLow for k in ("gauntlet", "power fist", "drill fist", "knuckles", "deathclaw")):
        cat = "unarmed"
    elif "weapontypemelee" in kwStr or any(k in nameLow for k in ("auto axe", "chainsaw", "glaive", "zweihaender", "scythe", "knife", "tenderizer", "super sledge", "plasma cutter")):
        cat = "melee"
    elif "weapontypeshotgun" in kwStr or "shotgun" in nameLow or "cold shoulder" in nameLow:
        cat = "shotgun"
    elif "weapontypepistol" in kwStr or "pistol" in nameLow or "blaster" in nameLow or "revolver" in nameLow:
        cat = "pistol"
    elif "weapontypeexplosive" in kwStr or "grenade launcher" in nameLow or "fat man" in nameLow or "missile" in nameLow:
        cat = "explosive"
    elif "weapontyperifle" in kwStr or any(k in nameLow for k in ("fixer", "handmade", "railway", "submachine", "elder's mark", "anchorage ace", "tesla", "enclave plasma", "gauss rifle", "flatliner", "laser", "lever action", "hunting")):
        cat = "commando" if ("automatic" in kwStr or any(k in nameLow for k in ("fixer", "handmade", "railway", "submachine", "elder's mark", "anchorage ace", "tesla", "enclave plasma", "ticket to revenge", "lickety-split", "v63-bertha"))) else "rifle"
    else:
        cat = "other"

    dmgTypes: list[str] = []
    if "weapontypeenergy" in kwStr or any(k in nameLow for k in ("tesla", "v63-bertha", "plasma", "laser", "gauss", "flatliner", "enclave", "alien", "gamma", "assaulttron")):
        dmgTypes.append("energy")
    if "weapontypefire" in kwStr or any(k in nameLow for k in ("flamer", "holy fire", "cremator", "red terror", "shishkebab")):
        dmgTypes.append("fire")
    if "cryo" in nameLow or "cold shoulder" in nameLow:
        dmgTypes.append("cryo")
    if "weapontypeexplosive" in kwStr or any(k in nameLow for k in ("gauss", "cremator", "grenade", "missile", "fat man", "nuka-launcher")):
        dmgTypes.append("explosive")
    if "weapontypeballistic" in kwStr or (not dmgTypes and cat not in ("melee", "unarmed")):
        dmgTypes.append("ballistic")
    if cat in ("melee", "unarmed") and not dmgTypes:
        dmgTypes.append("melee")
    return cat, sorted(set(dmgTypes))


# Curated named unique weapons that exist as custom OMODs on base weapons in SeventySix.esm
curatedUniqueWeapons: list[dict[str, Any]] = [
    {"name": "Elder's Mark", "base": "Submachine Gun", "cat": "commando", "dmg": ["ballistic"], "ammo": ".45", "effect": "Cursed (+15% dmg, +20% fire rate, lower durability) & +2% V.A.T.S. Crit Dmg per Onslaught stack.", "omodHint": "mod_custom_eldersmark"},
    {"name": "Anchorage Ace", "base": "10mm Submachine Gun", "cat": "commando", "dmg": ["ballistic"], "ammo": "10mm", "effect": "Prototype Integrated Silencer, Reflex Sight, reduced AP cost and stealth bonus.", "omodHint": "anchorageace"},
    {"name": "Red Terror", "base": "Light Machine Gun", "cat": "heavy", "dmg": ["ballistic", "fire"], "ammo": ".45 / .308", "effect": "Double magazine capacity & innate Fire damage (scales with Pyro-Technician in INT).", "omodHint": "mod_custom_redterror"},
    {"name": "V63-BERTHA", "base": "Tesla Rifle", "cat": "commando", "dmg": ["energy"], "ammo": "Fusion Cell", "effect": "Double magazine capacity Tesla Rifle with strong crippling / arcing synergy.", "omodHint": "bertha"},
    {"name": "Flatliner", "base": "Gauss Rifle", "cat": "rifle", "dmg": ["energy", "ballistic", "explosive"], "ammo": "2mm EC", "effect": "Raid unique Gauss Rifle with enhanced weak-spot / conductive synergy.", "omodHint": "strikebreaker"},
    {"name": "Ticket to Revenge", "base": "Railway Rifle", "cat": "commando", "dmg": ["ballistic"], "ammo": "Railway Spike", "effect": "Double ammo capacity Railway Rifle with innate Furious synergy.", "omodHint": "tickettorevenge"},
    {"name": "Lickety-Split", "base": "Railway Rifle", "cat": "commando", "dmg": ["ballistic"], "ammo": "Railway Spike", "effect": "Raid unique Railway Rifle with boosted fire rate and reload synergy.", "omodHint": "licketysplit"},
    {"name": "Holy Fire", "base": "Flamer", "cat": "heavy", "dmg": ["fire"], "ammo": "Fuel", "effect": "Cursed blue-flame Flamer (+15% dmg, +20% fire rate, higher burn).", "omodHint": "holyfire"},
    {"name": "Cold Shoulder", "base": "Double-Barrel Shotgun", "cat": "shotgun", "dmg": ["ballistic", "cryo"], "ammo": "Shotgun Shell", "effect": "Quad capacity, +50% dmg vs Cryptids, adds Cryo damage and target slow.", "omodHint": "coldshoulder"},
    {"name": "V63 Zweihaender", "base": "V63 Zweihaender", "cat": "melee", "dmg": ["melee", "energy"], "ammo": "None", "effect": "Two-handed shock greatsword with high base energy + physical melee damage.", "omodHint": "zweihaender"},
    {"name": "Cosmic Knife", "base": "Combat Knife", "cat": "melee", "dmg": ["melee", "fire"], "ammo": "None", "effect": "Fast one-handed melee blade with Super-Heated fire/bleed mod option.", "omodHint": "cosmicknife"},
    {"name": "Drill Fist", "base": "Power Fist", "cat": "unarmed", "dmg": ["melee"], "ammo": "None", "effect": "Raid unique unarmed weapon with high base damage & Frozen/bleed synergy.", "omodHint": "drillfist"},
    {"name": "Headhunter Scythe", "base": "Pickaxe", "cat": "melee", "dmg": ["melee"], "ammo": "None", "effect": "Two-handed scythe dealing bonus bleed damage over time.", "omodHint": "headhunter"},
    {"name": "Nuka-Launcher", "base": "Auto Grenade Launcher", "cat": "explosive", "dmg": ["explosive"], "ammo": "40mm Grenade", "effect": "Faster fire rate, +50% dmg vs Mole Miners, innate Two Shot explosive launcher.", "omodHint": "nukalauncher"},
    {"name": "Western Spirit", "base": "Lever Action Rifle", "cat": "rifle", "dmg": ["ballistic"], "ammo": ".45", "effect": "+2 ammo capacity and boosted base damage Lever Action Rifle.", "omodHint": "westernspirit"},
    {"name": "Love Tap", "base": "Submachine Gun", "cat": "commando", "dmg": ["ballistic"], "ammo": ".45", "effect": "+20% base damage Submachine Gun.", "omodHint": "lovetap"},
    {"name": "Burning Love", "base": "Compound Bow", "cat": "bow", "dmg": ["ballistic", "fire"], "ammo": "Arrow", "effect": "Innate fire damage over time on Compound Bow (stacks with Pyro-Technician & arrow mods).", "omodHint": "burninglove"},
    {"name": "Cauterizer", "base": "Chainsaw", "cat": "melee", "dmg": ["melee", "fire"], "ammo": "None", "effect": "Raid unique fiery auto-melee weapon.", "omodHint": "cauterizer"},
    {"name": "Valkyrie", "base": "Gatling Laser", "cat": "heavy", "dmg": ["energy"], "ammo": "Fusion Core", "effect": "Raid unique Ultracite Gatling Laser with bully/sustained fire synergy.", "omodHint": "valkyrie"},
    {"name": "Boiling Point", "base": "Flamer", "cat": "heavy", "dmg": ["fire"], "ammo": "Fuel", "effect": "Raid unique Flamer tuned for Pyro-Technician / Pyromaniac's synergy.", "omodHint": "boilingpoint"},
    {"name": "Resolve Breaker", "base": "Auto Grenade Launcher", "cat": "explosive", "dmg": ["explosive", "cryo"], "ammo": "40mm Grenade", "effect": "Raid unique Cryo Auto Grenade Launcher.", "omodHint": "resolvebreaker"},
]


def buildWeaponsTable(weapRows: list[dict[str, str]], omodRows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Builds clean player weapons (regular bases + named uniques) from live WEAP & OMOD rows."""
    weapons: list[dict[str, Any]] = []
    seenKeys: set[str] = set()

    # 1. Clean playable base weapons from tabular.WEAP.csv
    skipPrefixes = ("cr", "zzz", "test", "dummy", "workshop", "trap", "turret", "vertibird", "unarmed")
    for r in weapRows:
        name = r.get("Name", "").strip()
        edid = r.get("Editor ID", "").strip()
        if not name or not edid:
            continue
        edidLow = edid.lower()
        if edidLow.startswith(skipPrefixes) or "npc" in edidLow or "debug" in edidLow or "cut_" in edidLow:
            continue
        levels = _parseJSONList(r.get("Levels", ""))
        if not levels:
            continue
        keywords = _parseJSONList(r.get("Keywords", ""))
        attachSlots = _parseJSONList(r.get("Attach slots", ""))
        if not attachSlots and "melee" not in " ".join(keywords).lower():
            continue

        wKey = slugifyKey(name)
        if wKey in seenKeys:
            continue
        seenKeys.add(wKey)

        cat, dmgTypes = inferWeaponCategoryAndDamage(name, keywords)
        weapons.append(
            {
                "weaponKey": wKey,
                "name": name,
                "isUnique": 1 if name in ("The Fixer", "V63 Zweihaender", "Oathbreaker") else 0,
                "baseWeaponName": name,
                "weaponCategory": cat,
                "damageTypes": dmgTypes,
                "ammoType": "",
                "uniqueEffect": "Improved stealth and movement speed while sneaking." if name == "The Fixer" else "",
                "formID": normalizeFormID(r.get("Form ID", "")),
                "editorID": edid,
                "attachSlots": attachSlots,
                "keywords": keywords,
            }
        )

    # Index OMODs by Editor ID / Name lowercase for unique lookup
    omodIndex = [(o.get("Editor ID", "").lower(), o.get("Name", "").lower(), o) for o in omodRows]

    # 2. Named unique weapons (represented as custom OMODs on base weapons in SeventySix.esm)
    for spec in curatedUniqueWeapons:
        wKey = slugifyKey(spec["name"])
        if wKey in seenKeys:
            # Enrich existing WEAP entry (e.g., V63 Zweihaender)
            for existing in weapons:
                if existing["weaponKey"] == wKey:
                    existing["isUnique"] = 1
                    existing["weaponCategory"] = spec["cat"]
                    existing["damageTypes"] = spec["dmg"]
                    existing["ammoType"] = spec["ammo"]
                    existing["uniqueEffect"] = spec["effect"]
            continue
        seenKeys.add(wKey)

        hint = spec["omodHint"].lower()
        matchedOmod = None
        for edLow, nmLow, oRow in omodIndex:
            if hint in edLow or hint in nmLow.replace(" ", "").replace("-", ""):
                matchedOmod = oRow
                break

        # Inherit attach slots/keywords from base weapon when available
        baseKey = slugifyKey(spec["base"])
        baseMatch = next((w for w in weapons if w["weaponKey"] == baseKey), None)

        weapons.append(
            {
                "weaponKey": wKey,
                "name": spec["name"],
                "isUnique": 1,
                "baseWeaponName": spec["base"],
                "weaponCategory": spec["cat"],
                "damageTypes": spec["dmg"],
                "ammoType": spec["ammo"],
                "uniqueEffect": spec["effect"],
                "formID": normalizeFormID(matchedOmod.get("Form ID", "")) if matchedOmod else "",
                "editorID": matchedOmod.get("Editor ID", "").strip() if matchedOmod else "",
                "attachSlots": baseMatch["attachSlots"] if baseMatch else [],
                "keywords": baseMatch["keywords"] if baseMatch else [],
            }
        )
    return weapons


curatedArmorCatalog: list[dict[str, Any]] = [
    # Endgame Regular Armor Sets
    {"name": "Secret Service Armor", "match": "Secret Service ", "cls": "regular", "jetpack": True, "bonus": "High balanced DR/ER/RR; supports Jetpack without sacrificing set utility."},
    {"name": "Brotherhood Recon Armor", "match": "Brotherhood Recon ", "cls": "regular", "jetpack": True, "bonus": "Top ballistic DR among regular armor sets; supports Jetpack."},
    {"name": "Civil Engineer Armor", "match": "Civil Engineer Armor", "cls": "regular", "jetpack": True, "bonus": "Weapons break 35% slower; 10% chance to deal Fire damage to melee attackers."},
    {"name": "Covert Scout Armor", "match": "Covert Scout Armor", "cls": "regular", "jetpack": False, "bonus": "Innate Shadowed effect on every piece (stacks for top stealth detection reduction)."},
    {"name": "Urban Scout Armor", "match": "Urban Scout Armor", "cls": "regular", "jetpack": False, "bonus": "High DR/ER tradeable scout set with Shadowed/Polymer mod support."},
    {"name": "Forest Scout Armor", "match": "Forest Scout Armor", "cls": "regular", "jetpack": False, "bonus": "High DR/ER tradeable scout set with Shadowed/Polymer mod support."},
    {"name": "Thorn Armor", "match": "Thorn Armor", "cls": "regular", "jetpack": False, "bonus": "Harder to detect while sneaking; melee attacks & attackers suffer stacking Bleed damage."},
    {"name": "Solar Armor", "match": "Solar Armor", "cls": "regular", "jetpack": False, "bonus": "Regenerates Health for you and nearby teammates while above 60% HP."},
    {"name": "Marine Armor", "match": "Marine Armor", "cls": "regular", "jetpack": False, "bonus": "Balanced DR/ER/RR tradeable armor set."},
    {"name": "Botsmith Armor", "match": "Botsmith ", "cls": "regular", "jetpack": False, "bonus": "High DR/ER/RR heavy-tier non-PA armor."},
    # Named Unique Endgame Pieces (swappable into chest slots)
    {"name": "Bulwark", "match": "__OMOD__mod_Custom_Bulwark", "cls": "unique_piece", "jetpack": True, "bonus": "Unique heavy chest piece (+35% protection, supports Buttressed & Jetpack; popular swap on Secret Service builds)."},
    {"name": "Last Stand", "match": "__OMOD__mod_Custom_LastStand", "cls": "unique_piece", "jetpack": True, "bonus": "Unique Brotherhood Recon chest piece with innate defensive unique effect and Jetpack support."},
    # ALL Power Armor Sets (for 1st, 2nd, 3rd BiS ranking)
    {"name": "Vulcan Power Armor", "match": "Vulcan ", "cls": "power_armor", "jetpack": True, "bonus": "+25% AP Regen Rate, +25% Fusion Core Duration; unique Gimbal Bracers (+15% accuracy)."},
    {"name": "Union Power Armor", "match": "Union ", "cls": "power_armor", "jetpack": True, "bonus": "+75 Carry Weight, +150 Poison Resistance."},
    {"name": "Strangler Heart Power Armor", "match": "Strangler Heart ", "cls": "power_armor", "jetpack": True, "bonus": "Deals poison damage to nearby enemies and adds acid/poison damage to attacks."},
    {"name": "Hellcat Power Armor", "match": "Hellcat ", "cls": "power_armor", "jetpack": True, "bonus": "Reduces incoming ballistic damage by 2% per piece (up to 12% full set)."},
    {"name": "T-65 Power Armor", "match": "T-65 ", "cls": "power_armor", "jetpack": True, "bonus": "Highest raw ballistic/energy/radiation resistances among standard Power Armor sets."},
    {"name": "Excavator Power Armor", "match": "Excavator ", "cls": "power_armor", "jetpack": False, "bonus": "+100 Carry Weight and increased ore yield from mining."},
    {"name": "Ultracite Power Armor", "match": "Ultracite ", "cls": "power_armor", "jetpack": True, "bonus": "High ballistic DR tradeable Power Armor."},
    {"name": "X-01 Power Armor", "match": "X-01 ", "cls": "power_armor", "jetpack": True, "bonus": "High Energy and Radiation Resistance Power Armor."},
    {"name": "T-51b Power Armor", "match": "T-51b ", "cls": "power_armor", "jetpack": True, "bonus": "Strong balanced DR/ER tradeable Power Armor."},
    {"name": "T-60 Power Armor", "match": "T-60 ", "cls": "power_armor", "jetpack": True, "bonus": "Low repair cost balanced Power Armor."},
    {"name": "T-45 Power Armor", "match": "T-45 ", "cls": "power_armor", "jetpack": True, "bonus": "Entry-tier Power Armor."},
    {"name": "Raider Power Armor", "match": "Raider Power ", "cls": "power_armor", "jetpack": True, "bonus": "Low-level entry Power Armor."},
]


def buildArmorSetsTable(
    armoRows: list[dict[str, str]],
    omodRows: list[dict[str, str]],
    wikiSetBonuses: dict[str, str],
) -> list[dict[str, Any]]:
    """Builds endgame Regular Armor, unique chest pieces, and ALL Power Armor sets."""
    pieceSlots = ("Helmet", "Helm", "Chest Piece", "Torso", "Left Arm", "Right Arm", "Left Leg", "Right Leg")
    results: list[dict[str, Any]] = []

    for spec in curatedArmorCatalog:
        setKey = slugifyKey(spec["name"])
        matchToken = spec["match"]
        pieces: list[str] = []
        sampleFormID = ""
        keywords: list[str] = []

        if matchToken.startswith("__OMOD__"):
            targetEdid = matchToken.replace("__OMOD__", "").lower()
            oHit = next((o for o in omodRows if o.get("Editor ID", "").lower() == targetEdid), None)
            if oHit:
                sampleFormID = normalizeFormID(oHit.get("Form ID", ""))
                keywords = _parseJSONList(oHit.get("Target keywords", ""))
            pieces = ["Chest Piece"]
        else:
            matchedArmo = [
                a for a in armoRows
                if a.get("Name", "").startswith(matchToken)
                and any(ps in a.get("Name", "") for ps in pieceSlots)
                and "zzz" not in a.get("Editor ID", "").lower()
                and "atx" not in a.get("Editor ID", "").lower()
                and "underarmor" not in a.get("Name", "").lower()
            ]
            seenPieceNames: set[str] = set()
            for a in matchedArmo:
                pName = a["Name"].strip()
                if pName not in seenPieceNames:
                    seenPieceNames.add(pName)
                    pieces.append(pName)
                if not sampleFormID:
                    sampleFormID = normalizeFormID(a.get("Form ID", ""))
                    keywords = _parseJSONList(a.get("Keywords", ""))

        # Overlay live wiki set bonus wording if matched
        bonusText = spec["bonus"]
        for availKey, wikiBonus in wikiSetBonuses.items():
            if spec["name"].lower().split()[0] in availKey:
                bonusText = wikiBonus
                break

        results.append(
            {
                "setKey": setKey,
                "name": spec["name"],
                "armorClass": spec["cls"],
                "pieces": sorted(pieces),
                "setBonus": bonusText,
                "supportsJetpack": 1 if spec["jetpack"] else 0,
                "sampleFormID": sampleFormID,
                "keywords": keywords,
            }
        )
    return results


def buildNormalModsTable(omodRows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """
    Extracts functional non-legendary mods from `tabular.OMOD.csv`
    (Underarmor Styles/Linings, Backpack functional mods, Armor Materials/Misc,
    Power Armor functional mods, and Weapon functional mods), excluding cosmetic paints/flairs.
    """
    mods: list[dict[str, Any]] = []
    seenKeys: set[str] = set()

    for r in omodRows:
        name = r.get("Name", "").strip()
        edid = r.get("Editor ID", "").strip()
        formType = r.get("Form type", "").strip()
        ap = r.get("Attach point", "").strip()
        if not name or not edid:
            continue

        edidLow = edid.lower()
        apLow = ap.lower()
        if any(bad in edidLow for bad in ("zzz_", "test_", "cut_", "atx_", "paint", "skin", "flair", "materialmod")):
            continue
        if any(badAP in apLow for badAP in ("legendary", "paint", "appearance", "flair", "headlamp", "pipboy", "materialmod")):
            continue

        targetKWs = _parseJSONList(r.get("Target keywords", ""))
        targetStr = " ".join(targetKWs).lower()
        modCat = ""

        if formType == "Armor":
            if "ap_underarmor_style" in apLow:
                modCat = "underarmor_style"
            elif "ap_backpack_effectmod" in apLow:
                modCat = "backpack_mod"
            elif "ap_armor_lining" in apLow and "underarmor" in targetStr:
                modCat = "underarmor_lining"
            elif "ap_armor_tier" in apLow:
                modCat = "armor_material"
            elif "ap_armor_lining" in apLow:
                modCat = "armor_misc"
            elif "ap_powerarmor_misc" in apLow or "ap_powerarmor_lining" in apLow:
                modCat = "pa_mod"
        elif formType == "Weapon":
            if "ap_gun_" in apLow or "ap_melee_" in apLow or "ap_bow_" in apLow:
                modCat = "weapon_mod"

        if not modCat:
            continue

        formID = normalizeFormID(r.get("Form ID", ""))
        modKey = f"{modCat}_{slugifyKey(name)}_{formID[-4:] if formID else '0000'}"
        if modKey in seenKeys:
            continue
        seenKeys.add(modKey)

        props = _parseJSONList(r.get("Properties", ""))
        mods.append(
            {
                "modKey": modKey,
                "name": name,
                "formType": formType,
                "modCategory": modCat,
                "attachPoint": ap,
                "description": r.get("Description", "").strip(),
                "properties": props,
                "targetKeywords": targetKWs,
                "formID": formID,
                "editorID": edid,
            }
        )
    return mods


def buildConsumablesTable(alchRows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Extracts live buff food, drinks, chems, and serums from `tabular.ALCH.csv`."""
    items: list[dict[str, Any]] = []
    seenKeys: set[str] = set()

    for r in alchRows:
        name = r.get("Name", "").strip()
        edid = r.get("Editor ID", "").strip()
        if not name or not edid:
            continue
        edidLow = edid.lower()
        if any(bad in edidLow for bad in ("zzz_", "test_", "cut_", "spoiled", "raw", "template")):
            continue

        effects = _parseJSONList(r.get("Effects", ""))
        if not effects:
            continue
        keywords = _parseJSONList(r.get("Keywords", ""))
        flags = _parseJSONList(r.get("Flags", ""))
        kwStr = " ".join(keywords).lower()
        flagStr = " ".join(flags).lower()
        nameLow = name.lower()

        if "serum" in nameLow:
            category = "serum"
        elif "objecttypechem" in kwStr or "chem" in kwStr or "aid" in edidLow or any(c in nameLow for c in ("overdrive", "psychobuff", "psychotats", "berry mentats", "fury", "toxic goo")):
            category = "chem"
        elif "objecttypedrink" in kwStr or "tea" in nameLow or "coffee" in nameLow or "juice" in nameLow or "bock" in nameLow or "soothin" in nameLow or "alcohol" in kwStr:
            category = "drink"
        elif "food item" in flagStr or "objecttypefood" in kwStr:
            category = "food"
        else:
            continue

        # Detect Herbivore / Carnivore diet type from ESM keywords
        if "ingredienttypeplant" in kwStr or "objecttypefoodplant" in kwStr or "herbivore" in kwStr or "soup" in nameLow or "relish" in nameLow or "brain bombs" in nameLow or "tea" in nameLow or "chai" in nameLow or "pie" in nameLow:
            dietType = "herbivore"
        elif "ingredienttypemeat" in kwStr or "objecttypefoodmeat" in kwStr or "carnivore" in kwStr or "steak" in nameLow or "stew" in nameLow or "broiled" in nameLow:
            dietType = "carnivore"
        else:
            dietType = "any"

        # Summarize non-trivial buff effects (skip plain radiation/hunger/thirst noise when summarizing)
        effSummaries: list[str] = []
        for eff in effects:
            baseEff = str(eff.get("Base Effect", ""))
            if any(skip in baseEff.lower() for skip in ("damageradiationeating", "restorehunger", "restorethirst", "diseasechance", "addictionodds")):
                continue
            mName = re.search(r'"([^"]+)"', baseEff)
            label = mName.group(1) if mName else baseEff.split("[")[0].strip()
            mag = str(eff.get("Magnitude", "")).strip()
            dur = str(eff.get("Duration", "")).strip()
            if label:
                effSummaries.append(f"{label} ({mag}, {dur}s)" if mag and dur else label)

        if not effSummaries and "toxic goo" not in nameLow and category != "serum":
            continue

        itemKey = slugifyKey(name)
        if itemKey in seenKeys:
            continue
        seenKeys.add(itemKey)

        items.append(
            {
                "itemKey": itemKey,
                "name": name,
                "category": category,
                "dietType": dietType,
                "effectsSummary": "; ".join(effSummaries[:5]),
                "effects": effects,
                "formID": normalizeFormID(r.get("Form ID", "")),
                "keywords": keywords,
            }
        )
    return items


# ---------------------------------------------------------------------------
# Main Sync Orchestrator & 5-Build Validation Audit
# ---------------------------------------------------------------------------

def syncBuildsDatabase(
    dbPath: Path = defaultBuildsDBPath,
    cacheDir: Path | None = None,
    checkOnly: bool = False,
    forceRebuild: bool = False,
    offlineCache: bool = False,
) -> dict[str, Any]:
    """Downloads live game data + wiki infoboxes and atomically rebuilds `builds_mechanics.db`."""
    if offlineCache and cacheDir and (cacheDir / "release_meta.json").exists():
        relData = json.loads((cacheDir / "release_meta.json").read_text(encoding="utf-8"))
        relData["assets"] = []
    else:
        relData = httpGetJSON(fo76DumpsAPIURL, timeoutSec=30)
    dumpsTag = str(relData.get("tag_name", "unknown"))
    publishedAt = str(relData.get("published_at", ""))
    gameVersionMatch = re.search(r"v(\d+\.\d+\.\d+\.\d+)", dumpsTag)
    gameVersion = gameVersionMatch.group(1) if gameVersionMatch else dumpsTag

    existingTag = ""
    if dbPath.exists():
        checkConn = None
        try:
            checkConn = sqlite3.connect(str(dbPath))
            row = checkConn.execute("SELECT value FROM meta WHERE key = 'fo76_dumps_tag'").fetchone()
            if row:
                existingTag = str(row[0])
        except sqlite3.Error:
            existingTag = ""
        finally:
            if checkConn is not None:
                checkConn.close()

    print(f"Latest FWDekker/fo76-dumps: {dumpsTag} (game {gameVersion}, published {publishedAt})")
    if checkOnly:
        upToDate = existingTag == dumpsTag and bool(existingTag)
        print(f"Local DB tag: {existingTag or 'none'} -> {'UP TO DATE' if upToDate else 'UPDATE AVAILABLE'}")
        return {"upToDate": upToDate, "remoteTag": dumpsTag, "localTag": existingTag}

    if existingTag == dumpsTag and not forceRebuild:
        print(f"Local builds DB is already synced to {dumpsTag}. Pass --force to rebuild.")
        return {"upToDate": True, "remoteTag": dumpsTag, "localTag": existingTag}

    workRoot = cacheDir if cacheDir else Path(tempfile.mkdtemp(prefix="t76_builds_sync_"))
    workRoot.mkdir(parents=True, exist_ok=True)
    wikiCache = workRoot / "wiki_cache"
    shouldCleanup = cacheDir is None

    try:
        # 1. Download 4 compact fo76-dumps tabular files (~6.2 MB total)
        wantFiles = {"tabular.WEAP.csv", "tabular.ARMO.csv", "tabular.ALCH.csv", "tabular.OMOD.csv.7z"}
        for asset in relData.get("assets", []):
            aName = asset.get("name", "")
            if aName in wantFiles:
                dest = workRoot / aName
                print(f"Fetching {aName}...")
                downloadFile(asset["browser_download_url"], dest)

        omodCSV = workRoot / "tabular.OMOD.csv"
        if not omodCSV.exists():
            print("Extracting tabular.OMOD.csv.7z...")
            extract7zArchive(workRoot / "tabular.OMOD.csv.7z", workRoot)

        def loadCSV(fileName: str) -> list[dict[str, str]]:
            with (workRoot / fileName).open("r", encoding="utf-8", errors="replace", newline="") as f:
                return list(csv.DictReader(f, skipinitialspace=True))

        weapRows = loadCSV("tabular.WEAP.csv")
        armoRows = loadCSV("tabular.ARMO.csv")
        alchRows = loadCSV("tabular.ALCH.csv")
        omodRows = loadCSV("tabular.OMOD.csv")
        omodByFormID = {normalizeFormID(o.get("Form ID", "")): o for o in omodRows if o.get("Form ID")}

        # 2. Fetch live fallout.wiki master pages + batched perk infoboxes
        print("Fetching live fallout.wiki tables (Perks, Legendary Perks, Mods, Mutations)...")
        perksHTML = fetchWikiParsedHTML("Fallout 76 Perks", wikiCache, "perks")
        legPerksHTML = fetchWikiParsedHTML("Legendary Perks", wikiCache, "legendary_perks")
        legWeapHTML = fetchWikiParsedHTML("Fallout 76 Legendary Weapon Mods", wikiCache, "leg_weapon_mods")
        legArmoHTML = fetchWikiParsedHTML("Fallout 76 Legendary Armor Mods", wikiCache, "leg_armor_mods")
        legPAHTML = fetchWikiParsedHTML("Fallout 76 Legendary Power Armor Mods", wikiCache, "leg_pa_mods")
        mutHTML = fetchWikiParsedHTML("Fallout 76 Mutations", wikiCache, "mutations")

        print("Parsing & cross-joining all mechanics tables...")
        perksList = parsePerksFromWiki(perksHTML, wikiCache)
        legPerksList = parseLegendaryPerksFromWiki(legPerksHTML)

        weapMods, _ = parseLegendaryModsFromWiki("weapon", legWeapHTML, omodByFormID)
        armoMods, armoSetBonuses = parseLegendaryModsFromWiki("armor", legArmoHTML, omodByFormID)
        paMods, paSetBonuses = parseLegendaryModsFromWiki("power_armor", legPAHTML, omodByFormID)
        allLegMods = weapMods + armoMods + paMods
        allLegMods = backfillMissingLegendaryOMODs(allLegMods, omodRows)

        allSetBonuses = {**armoSetBonuses, **paSetBonuses}
        mutationsList = parseMutationsFromWiki(mutHTML)
        weaponsList = buildWeaponsTable(weapRows, omodRows)
        armorSetsList = buildArmorSetsTable(armoRows, omodRows, allSetBonuses)
        normalModsList = buildNormalModsTable(omodRows)
        consumablesList = buildConsumablesTable(alchRows)

        # 3. Write atomically to a temp SQLite DB, then swap into place
        dbPath.parent.mkdir(parents=True, exist_ok=True)
        tmpDBPath = dbPath.with_suffix(".db.tmp")
        if tmpDBPath.exists():
            tmpDBPath.unlink()

        conn = sqlite3.connect(str(tmpDBPath))
        try:
            initBuildsSchema(conn)
            with conn:
                conn.executemany(
                    """
                    INSERT INTO perks (perk_key, name, special_stat, is_ghoul_only, min_level, max_rank, ranks_json, wiki_title, wiki_revision)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            p["perkKey"], p["name"], p["specialStat"], p["isGhoulOnly"],
                            p["minLevel"], p["maxRank"], json.dumps(p["ranks"], ensure_ascii=False),
                            p["wikiTitle"], p["wikiRevision"],
                        )
                        for p in perksList
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO legendary_perks (leg_perk_key, name, is_ghoul_only, is_special_boost, boost_stat, ranks_json, form_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            lp["legPerkKey"], lp["name"], lp["isGhoulOnly"], lp["isSpecialBoost"],
                            lp["boostStat"], json.dumps(lp["ranks"], ensure_ascii=False), lp["formID"],
                        )
                        for lp in legPerksList
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO legendary_mods (mod_key, name, star_tier, slot_type, weapon_scope, description, notes, form_id, editor_id, attach_point, target_keywords_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            m["modKey"], m["name"], m["starTier"], m["slotType"], m["weaponScope"],
                            m["description"], m["notes"], m["formID"], m["editorID"], m["attachPoint"],
                            json.dumps(m["targetKeywords"], ensure_ascii=False),
                        )
                        for m in allLegMods
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO weapons (weapon_key, name, is_unique, base_weapon_name, weapon_category, damage_types_json, ammo_type, unique_effect, form_id, editor_id, attach_slots_json, keywords_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            w["weaponKey"], w["name"], w["isUnique"], w["baseWeaponName"], w["weaponCategory"],
                            json.dumps(w["damageTypes"], ensure_ascii=False), w["ammoType"], w["uniqueEffect"],
                            w["formID"], w["editorID"], json.dumps(w["attachSlots"], ensure_ascii=False),
                            json.dumps(w["keywords"], ensure_ascii=False),
                        )
                        for w in weaponsList
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO armor_sets (set_key, name, armor_class, pieces_json, set_bonus, supports_jetpack, sample_form_id, keywords_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            a["setKey"], a["name"], a["armorClass"], json.dumps(a["pieces"], ensure_ascii=False),
                            a["setBonus"], a["supportsJetpack"], a["sampleFormID"],
                            json.dumps(a["keywords"], ensure_ascii=False),
                        )
                        for a in armorSetsList
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO normal_mods (mod_key, name, form_type, mod_category, attach_point, description, properties_json, target_keywords_json, form_id, editor_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            nm["modKey"], nm["name"], nm["formType"], nm["modCategory"], nm["attachPoint"],
                            nm["description"], json.dumps(nm["properties"], ensure_ascii=False),
                            json.dumps(nm["targetKeywords"], ensure_ascii=False), nm["formID"], nm["editorID"],
                        )
                        for nm in normalModsList
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO mutations (mutation_key, name, positive_effect, negative_effect, serum_name, form_id, conflicts_with)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            mu["mutationKey"], mu["name"], mu["positiveEffect"], mu["negativeEffect"],
                            mu["serumName"], mu["formID"], mu["conflictsWith"],
                        )
                        for mu in mutationsList
                    ],
                )
                conn.executemany(
                    """
                    INSERT INTO consumables (item_key, name, category, diet_type, effects_summary, effects_json, form_id, keywords_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            c["itemKey"], c["name"], c["category"], c["dietType"], c["effectsSummary"],
                            json.dumps(c["effects"], ensure_ascii=False), c["formID"],
                            json.dumps(c["keywords"], ensure_ascii=False),
                        )
                        for c in consumablesList
                    ],
                )

                syncedAt = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                metaPairs = [
                    ("fo76_dumps_tag", dumpsTag),
                    ("game_version", gameVersion),
                    ("dumps_published_at", publishedAt),
                    ("synced_at_utc", syncedAt),
                    ("perks_count", str(len(perksList))),
                    ("legendary_perks_count", str(len(legPerksList))),
                    ("legendary_mods_count", str(len(allLegMods))),
                    ("weapons_count", str(len(weaponsList))),
                    ("armor_sets_count", str(len(armorSetsList))),
                    ("normal_mods_count", str(len(normalModsList))),
                    ("mutations_count", str(len(mutationsList))),
                    ("consumables_count", str(len(consumablesList))),
                    ("attribution", "Game data via FWDekker/fo76-dumps; descriptions via Fallout Wiki (CC BY-SA 3.0)."),
                ]
                conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", metaPairs)

            conn.execute("VACUUM")
            conn.execute("ANALYZE")
        finally:
            conn.close()

        tmpDBPath.replace(dbPath)
        sizeMB = dbPath.stat().st_size / (1024 * 1024)
        print(f"\nBuilt {dbPath} ({sizeMB:.2f} MB) cleanly!")
        return {
            "upToDate": False,
            "remoteTag": dumpsTag,
            "sizeMB": round(sizeMB, 2),
            "counts": {
                "perks": len(perksList),
                "legendary_perks": len(legPerksList),
                "legendary_mods": len(allLegMods),
                "weapons": len(weaponsList),
                "armor_sets": len(armorSetsList),
                "normal_mods": len(normalModsList),
                "mutations": len(mutationsList),
                "consumables": len(consumablesList),
            },
        }
    finally:
        if shouldCleanup:
            shutil.rmtree(workRoot, ignore_errors=True)


def runBenchmarkValidation(dbPath: Path = defaultBuildsDBPath) -> int:
    """
    Verifies database coverage against every key perk, legendary mod, weapon,
    armor/PA set, underarmor style, mutation, and consumable from the 5 live
    reference builds, and flags any wiki discrepancies for admin override review.
    """
    from database.builds_db import BuildsDB

    db = BuildsDB(dbPath=dbPath)
    if not db.isAvailable():
        print("ERROR: builds_mechanics.db is missing or empty.")
        return 1

    perks = {p["name"].lower(): p for p in db.listPerks(includeGhoul=True)}
    legPerks = {lp["name"].lower(): lp for lp in db.listLegendaryPerks(includeGhoul=True)}
    legMods = db.listLegendaryMods()
    weapons = {w["name"].lower(): w for w in db.listWeapons()}
    armorSets = {a["name"].lower(): a for a in db.listArmorSets()}
    normalMods = db.listNormalMods()
    mutations = {m["name"].lower(): m for m in db.listMutations()}
    consumables = {c["name"].lower(): c for c in db.listConsumables()}

    expectedPerks = [
        "Arms Keeper", "Bullet Storm", "Lock and Load", "Bringing the Big Guns", "Traveling Pharmacy",
        "Number Cruncher", "Concentrated Fire", "Center Masochist", "Tank Killer", "Awareness", "Deal Sealer", "Rad-Reaver",
        "Ironclad", "Thru-Hiker", "Starched Genes", "Glowing Gut", "Chem Diet", "Life Giver",
        "Strange in Numbers", "Tenderizer", "United Ordeal", "Glowing One",
        "Batteries Included", "Good With Salt", "Science!", "Science Monster", "Pyro-Technician", "Cryologist", "Nerd Rage!", "Demolition Expert",
        "Covert Operative", "Gunslinger", "Gunslinger Expert", "Guerrilla Expert", "Guerrilla Master", "Action Boy", "Jaguar Speed", "Packin' Light", "Ninja",
        "Better Criticals", "Critical Savvy", "Class Freak", "Faulty Spots", "Glowing Criticals", "Wild West Hands", "One Gun Army",
    ]
    expectedLegPerks = [
        "Legendary Strength", "Legendary Perception", "Legendary Endurance",
        "Legendary Intelligence", "Legendary Agility", "Legendary Luck",
        "Follow Through", "Taking One for the Team", "Survival Shortcut",
    ]
    expectedLegMods = [
        ("weapon", 1, "Furious"), ("weapon", 1, "Two Shot"), ("weapon", 1, "Feral's"),
        ("weapon", 2, "Rapid"), ("weapon", 3, "V.A.T.S. Optimized"), ("weapon", 3, "Swift"),
        ("weapon", 4, "Conductor's"), ("weapon", 4, "Pin-Pointer's"), ("weapon", 4, "Pounder's"), ("weapon", 4, "Bully's"), ("weapon", 4, "Fencer's"),
        ("armor", 1, "Lucid"), ("armor", 1, "Unyielding"), ("armor", 1, "Mutant's"), ("armor", 1, "Chameleon"),
        ("armor", 2, "Agility"), ("armor", 2, "Endurance"), ("armor", 2, "Strength"), ("armor", 2, "Elementalist"),
        ("armor", 3, "Active"), ("armor", 3, "Healthy"), ("armor", 3, "Thru-Hiker's"), ("armor", 3, "Secret Agent's"),
        ("armor", 4, "Limit-Breaking"), ("armor", 4, "Ranger's"), ("armor", 4, "Bruiser's"),
        ("power_armor", 1, "Bolstering"), ("power_armor", 4, "Rejuvenator's"), ("power_armor", 4, "Bruiser's"),
    ]
    expectedWeapons = [
        "Elder's Mark", "Anchorage Ace", "Red Terror", "V63-BERTHA", "Gauss Minigun",
        "Flatliner", "Ticket to Revenge", "Lickety-Split", "V63 Zweihaender",
        "Cosmic Knife", "Drill Fist", "Headhunter Scythe", "The Fixer", "Holy Fire", "Auto Axe",
    ]
    expectedArmor = [
        "Secret Service Armor", "Bulwark", "Brotherhood Recon Armor", "Last Stand",
        "Civil Engineer Armor", "Covert Scout Armor", "Thorn Armor", "Solar Armor", "Marine Armor", "Botsmith Armor",
        "Vulcan Power Armor", "Union Power Armor", "Strangler Heart Power Armor", "Hellcat Power Armor", "T-65 Power Armor", "Excavator Power Armor",
    ]
    expectedMutations = [
        "Adrenal Reaction", "Bird Bones", "Chameleon", "Eagle Eyes", "Egg Head",
        "Herbivore", "Carnivore", "Herd Mentality", "Marsupial", "Scaly Skin", "Speed Demon", "Talons", "Twisted Muscles",
    ]
    expectedConsumables = [
        "Company Tea", "Canned Blight Soup", "Black-Eyed Susan's Soothin'", "Cranberry Relish",
        "Canned Brain Bombs", "Toxic Goo", "Overdrive",
    ]

    missing: list[str] = []
    for pName in expectedPerks:
        if pName.lower() not in perks:
            missing.append(f"PERK: {pName}")
    for lpName in expectedLegPerks:
        if lpName.lower() not in legPerks:
            missing.append(f"LEG_PERK: {lpName}")
    legModIndex = {(m["slotType"], m["starTier"], m["name"].lower()): m for m in legMods}
    for slot, star, mName in expectedLegMods:
        if (slot, star, mName.lower()) not in legModIndex:
            missing.append(f"LEG_MOD: {slot} {star}* {mName}")
    for wName in expectedWeapons:
        if wName.lower() not in weapons:
            missing.append(f"WEAPON: {wName}")
    for aName in expectedArmor:
        if aName.lower() not in armorSets:
            missing.append(f"ARMOR: {aName}")
    for muName in expectedMutations:
        if muName.lower() not in mutations:
            missing.append(f"MUTATION: {muName}")
    for cName in expectedConsumables:
        if cName.lower() not in consumables:
            missing.append(f"CONSUMABLE: {cName}")

    uaStyles = [m["name"] for m in normalMods if m["modCategory"] == "underarmor_style"]
    bpMods = [m["name"] for m in normalMods if m["modCategory"] == "backpack_mod"]

    print("\n=== 5-BUILD BENCHMARK VALIDATION ===")
    meta = db.getMetadata()
    print(
        f"DB Summary: {meta.get('perks_count')} perks | {meta.get('legendary_perks_count')} leg perks | "
        f"{meta.get('legendary_mods_count')} leg mods | {meta.get('weapons_count')} weapons | "
        f"{meta.get('armor_sets_count')} armor/PA sets | {meta.get('normal_mods_count')} normal mods | "
        f"{meta.get('mutations_count')} mutations | {meta.get('consumables_count')} consumables | "
        f"{meta.get('db_size_mb')} MB"
    )
    print(f"Underarmor Styles ({len(uaStyles)}): {sorted(uaStyles)}")
    print(f"Backpack Functional Mods ({len(bpMods)}): {sorted(bpMods)[:12]}")
    print(f"Missing Benchmark Items ({len(missing)}): {missing if missing else 'NONE (100% covered!)'}")

    # Highlight potential wiki lag vs. 2026 live screenshots for user review
    print("\n=== SPOT-CHECK LIVE DESCRIPTIONS / POTENTIAL WIKI LAG ===")
    spotChecks = [
        ("Perk: Number Cruncher", perks.get("number cruncher", {}).get("ranks")),
        ("Perk: Bullet Storm", perks.get("bullet storm", {}).get("ranks")),
        ("Perk: Pyro-Technician", perks.get("pyro-technician", {}).get("ranks")),
        ("LegMod: Lucid (Armor 1*)", legModIndex.get(("armor", 1, "lucid"), {}).get("description")),
        ("LegMod: Bolstering (PA 1*)", legModIndex.get(("power_armor", 1, "bolstering"), {}).get("description")),
        ("LegMod: Healthy (Armor 3*)", legModIndex.get(("armor", 3, "healthy"), {}).get("description")),
        ("Mutation: Adrenal Reaction", mutations.get("adrenal reaction", {}).get("positiveEffect")),
    ]
    for label, val in spotChecks:
        print(f"  {label:28s}: {str(val)[:160]}")

    return 0 if not missing else 2


def main() -> int:
    argParser = argparse.ArgumentParser(description="Sync Terminal76 Fallout 76 Builds Mechanics DB.")
    argParser.add_argument("--check-only", action="store_true", help="Check if a newer fo76-dumps release exists.")
    argParser.add_argument("--force", action="store_true", help="Force full rebuild even if tag matches.")
    argParser.add_argument("--cache-dir", type=str, default="", help="Optional cache directory for downloaded source files.")
    argParser.add_argument("--offline-cache", action="store_true", help="Rebuild strictly from cached files in --cache-dir without network calls.")
    argParser.add_argument("--validate-only", action="store_true", help="Run 5-build benchmark validation without syncing.")
    args = argParser.parse_args()

    if args.validate_only:
        return runBenchmarkValidation()

    cachePath = Path(args.cache_dir) if args.cache_dir else None
    syncBuildsDatabase(
        dbPath=defaultBuildsDBPath,
        cacheDir=cachePath,
        checkOnly=args.check_only,
        forceRebuild=args.force,
        offlineCache=args.offline_cache,
    )
    if args.check_only:
        return 0
    return runBenchmarkValidation()


if __name__ == "__main__":
    raise SystemExit(main())
