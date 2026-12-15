"""
Lightweight fetcher for Terminal76.trade interactive map background assets.

Downloads the official Burning Springs Fallout 76 Appalachia map (Style A, 4096x4096 WebP,
CC BY-SA 3.0) from fallout.wiki into gitignored `dashboard/static/map_assets/appalachia_classic.webp`
so Streamlit static serving (rooted next to `dashboard/app.py`) can deliver it cleanly with browser
caching and zero WebSocket overhead.

Optional Style B (satellite/top-down terrain): place a cleanly sourced WebP image at
`dashboard/static/map_assets/appalachia_satellite.webp` (for example rendered from your own PC game
files with MIT-licensed fo76utils) and the map viewer's Style A / Style B layer toggle enables automatically.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import urllib.parse
import urllib.request


rootDir = Path(__file__).resolve().parent.parent
# Streamlit resolves enableStaticServing relative to the entrypoint script (dashboard/app.py)
mapAssetDir = rootDir / "dashboard" / "static" / "map_assets"
classicMapPath = mapAssetDir / "appalachia_classic.webp"
satelliteMapPath = mapAssetDir / "appalachia_satellite.webp"
mapMetaPath = mapAssetDir / "map_assets_meta.json"

wikiClassicFileTitle = "File:FO76 Map Burning Springs Update.webp"
fallbackClassicURL = "https://images.fallout.wiki/e/e2/FO76_Map_Burning_Springs_Update.webp"
userAgentHeader = "Terminal76-MapSync/1.0 (+https://terminal76.trade)"


def resolveWikiFileInfo(fileTitle: str) -> dict:
    """Queries fallout.wiki MediaWiki API for the current direct URL and image dimensions."""
    apiURL = (
        "https://fallout.wiki/api.php?action=query"
        "&titles=" + urllib.parse.quote(fileTitle)
        + "&prop=imageinfo&iiprop=url|size|mime&format=json"
    )
    req = urllib.request.Request(apiURL, headers={"User-Agent": userAgentHeader})
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="replace"))

    pages = payload.get("query", {}).get("pages", {})
    for pageInfo in pages.values():
        infoList = pageInfo.get("imageinfo") or []
        if infoList:
            firstInfo = infoList[0]
            return {
                "url": firstInfo.get("url") or fallbackClassicURL,
                "width": int(firstInfo.get("width") or 4096),
                "height": int(firstInfo.get("height") or 4096),
                "mime": str(firstInfo.get("mime") or "image/webp"),
                "sizeBytes": int(firstInfo.get("size") or 0),
            }
    return {
        "url": fallbackClassicURL,
        "width": 4096,
        "height": 4096,
        "mime": "image/webp",
        "sizeBytes": 0,
    }


def downloadFileAtomically(sourceURL: str, destPath: Path) -> int:
    """Streams sourceURL to a .tmp file and atomically replaces destPath on completion."""
    destPath.parent.mkdir(parents=True, exist_ok=True)
    tmpPath = destPath.with_suffix(destPath.suffix + ".tmp")
    req = urllib.request.Request(sourceURL, headers={"User-Agent": userAgentHeader})
    bytesWritten = 0
    try:
        with urllib.request.urlopen(req, timeout=45) as resp, open(tmpPath, "wb") as outFH:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                outFH.write(chunk)
                bytesWritten += len(chunk)
        if bytesWritten < 50_000:
            raise RuntimeError(f"Downloaded file unexpectedly small ({bytesWritten} bytes)")
        tmpPath.replace(destPath)
        return bytesWritten
    except Exception:
        if tmpPath.exists():
            tmpPath.unlink(missing_ok=True)
        raise


def syncClassicMapAsset(forceDownload: bool = False) -> dict:
    """Ensures static/map_assets/appalachia_classic.webp is present and records metadata."""
    mapAssetDir.mkdir(parents=True, exist_ok=True)
    if classicMapPath.exists() and classicMapPath.stat().st_size > 50_000 and not forceDownload:
        print(f"[map-assets] Already present: {classicMapPath} ({classicMapPath.stat().st_size / 1024 / 1024:.2f} MB)")
        if mapMetaPath.exists():
            return json.loads(mapMetaPath.read_text(encoding="utf-8"))

    fileInfo = resolveWikiFileInfo(wikiClassicFileTitle)
    print(f"[map-assets] Downloading {fileInfo['url']} ...")
    byteCount = downloadFileAtomically(fileInfo["url"], classicMapPath)
    metaPayload = {
        "classic": {
            "filename": classicMapPath.name,
            "source": "Fallout Wiki (fallout.wiki)",
            "license": "CC BY-SA 3.0",
            "sourceTitle": wikiClassicFileTitle,
            "sourceURL": fileInfo["url"],
            "width": fileInfo["width"],
            "height": fileInfo["height"],
            "sizeBytes": byteCount,
            "syncedAtUTC": datetime.now(timezone.utc).isoformat(),
        },
        "satelliteAvailable": satelliteMapPath.exists() and satelliteMapPath.stat().st_size > 50_000,
    }
    tmpMeta = mapMetaPath.with_suffix(".json.tmp")
    tmpMeta.write_text(json.dumps(metaPayload, indent=2), encoding="utf-8")
    tmpMeta.replace(mapMetaPath)
    print(
        f"[map-assets] Saved {classicMapPath.name} ({fileInfo['width']}x{fileInfo['height']}, "
        f"{byteCount / 1024 / 1024:.2f} MB)"
    )
    return metaPayload


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Fallout 76 Appalachia map assets for Terminal76.trade")
    parser.add_argument("--force", action="store_true", help="Re-download even if the map file already exists")
    args = parser.parse_args()
    try:
        syncClassicMapAsset(forceDownload=bool(args.force))
        return 0
    except Exception as err:
        print(f"[map-assets] Sync failed: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
