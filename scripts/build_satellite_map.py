"""
Aligns and converts a top-down Fallout 76 Appalachia render (e.g. from MIT fo76utils
`render.exe`) into Terminal76.trade's optional Style B Satellite Map asset:
    dashboard/static/map_assets/appalachia_satellite.webp

Why alignment is required:
    The official Burning Springs Classic map (`appalachia_classic.webp`, Style A) has a
    slight ~2.8% X/Y aspect difference (`scaleX = 0.00708`, `scaleY = -0.00728`,
    `offset = 2048.0`), whereas `fo76utils/render` produces an isotropic square projection.
    This script resamples the raw `.dds` (or `.png`/`.tga`/`.webp`) render directly into
    the exact 4096x4096 `burningSpringsCalibration` frame so all 463 POIs and 18,818 spawn
    pins remain locked on identical coordinates when toggling Style A <-> Style B.

Typical usage (from repo root):
    1. Render raw DDS with fo76utils `render.exe` against your Fallout 76 Data folder:
       render.exe "E:\\Steam\\steamapps\\common\\Fallout76\\Data\\SeventySix.esm" ^
           appalachia_raw.dds 4224 4096 "E:\\Steam\\steamapps\\common\\Fallout76\\Data" ^
           -w 0x0025DA15 -r -100 -100 100 100 ^
           -view 0.00728 180 0 0 0 0 4096 ^
           -light 1.7 70.5288 135 -lcolor 1 0xFFFCF0 0.875 -1 -1 ^
           -ltxtres 512 -rq 15 -ssaa 1

    2. Align, verify landmarks, and export WebP:
       .venv\\Scripts\\python.exe scripts/build_satellite_map.py appalachia_raw.dds
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageOps

rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from collectors.sync_map_assets import classicMapPath, mapMetaPath, satelliteMapPath
from dashboard.map_component import stage1CalibrationLandmarks
from database.map_spawns_db import MapSpawnsDB, burningSpringsCalibration

# Default backdrop color matching Modern Vault-Tec dark base if any edge padding is needed
vaultDarkRGB: tuple[int, int, int] = (13, 20, 28)
defaultRenderScale: float = 0.00728


def alignRenderToClassicFrame(
    srcImg: Image.Image,
    *,
    renderScale: float = defaultRenderScale,
    shiftXPx: float = 0.0,
    shiftYPx: float = 0.0,
    scaleXMult: float = 1.0,
    scaleYMult: float = 1.0,
    flipY: bool = False,
) -> Image.Image:
    """
    Maps an isotropic top-down worldspace render centered at world (0, 0) into the exact
    4096x4096 `burningSpringsCalibration` pixel grid using high-quality Lanczos resampling.
    """
    workImg = srcImg.convert("RGB")
    if flipY:
        workImg = ImageOps.flip(workImg)

    srcW, srcH = workImg.size
    cfg = burningSpringsCalibration
    targetW = int(cfg["imgWidthPx"])
    targetH = int(cfg["imgHeightPx"])
    effScaleX = cfg["scaleX"] * scaleXMult
    effScaleY = cfg["scaleY"] * scaleYMult

    # World bounds spanned by target pixels [0..targetW] and [0..targetH]
    worldXMin = (0.0 - cfg["offsetX"]) / effScaleX
    worldXMax = (float(targetW) - cfg["offsetX"]) / effScaleX
    # Note: scaleY is negative (North = smaller pixel Y = larger world Y)
    worldYTop = (0.0 - cfg["offsetY"]) / effScaleY
    worldYBot = (float(targetH) - cfg["offsetY"]) / effScaleY

    # Source pixel coordinates corresponding to those exact world bounds
    srcLeft = (srcW / 2.0) + (worldXMin * renderScale) + shiftXPx
    srcRight = (srcW / 2.0) + (worldXMax * renderScale) + shiftXPx
    srcTop = (srcH / 2.0) - (worldYTop * renderScale) + shiftYPx
    srcBottom = (srcH / 2.0) - (worldYBot * renderScale) + shiftYPx

    # If the requested crop extends outside the source image, pad cleanly with Vault dark RGB
    padLeft = max(0, int(-srcLeft) + 2) if srcLeft < 0.0 else 0
    padTop = max(0, int(-srcTop) + 2) if srcTop < 0.0 else 0
    padRight = max(0, int(srcRight - srcW) + 2) if srcRight > srcW else 0
    padBottom = max(0, int(srcBottom - srcH) + 2) if srcBottom > srcH else 0

    if padLeft or padTop or padRight or padBottom:
        paddedImg = Image.new(
            "RGB",
            (srcW + padLeft + padRight, srcH + padTop + padBottom),
            vaultDarkRGB,
        )
        paddedImg.paste(workImg, (padLeft, padTop))
        workImg = paddedImg
        srcLeft += padLeft
        srcRight += padLeft
        srcTop += padTop
        srcBottom += padTop

    return workImg.resize(
        (targetW, targetH),
        resample=Image.Resampling.LANCZOS,
        box=(srcLeft, srcTop, srcRight, srcBottom),
    )


def _collectCheckLandmarks() -> list[dict]:
    """Combines our 5 core calibration landmarks with extra Burning Springs / edge POIs."""
    landmarks: list[dict] = [
        {
            "label": lm["label"],
            "pixelX": float(lm["pixelX"]),
            "pixelY": float(lm["pixelY"]),
        }
        for lm in stage1CalibrationLandmarks
    ]
    extraNames = (
        "Point Pleasant",
        "Watoga",
        "Wavy Willard's Water Park",
        "Charleston Capitol Building",
    )
    spawnsDB = MapSpawnsDB()
    if spawnsDB.isAvailable():
        for poiName in extraNames:
            locRow = spawnsDB.getLocationByLabel(poiName)
            if locRow:
                landmarks.append(
                    {
                        "label": str(locRow["label"]),
                        "pixelX": float(locRow["pixel_x"]),
                        "pixelY": float(locRow["pixel_y"]),
                    }
                )
    return landmarks


def writeAlignmentCheckImage(
    alignedSatImg: Image.Image,
    checkOutPath: Path,
    *,
    blendClassic: bool = True,
    previewSizePx: int = 1280,
) -> None:
    """
    Saves a compact verification PNG with bright crosshairs on key Appalachia landmarks
    (optionally 50/50 blended with Style A Classic) so pixel alignment can be inspected quickly.
    """
    if blendClassic and classicMapPath.exists():
        with Image.open(classicMapPath) as classicFile:
            classicRGB = classicFile.convert("RGB")
            if classicRGB.size != alignedSatImg.size:
                classicRGB = classicRGB.resize(alignedSatImg.size, Image.Resampling.LANCZOS)
            baseImg = Image.blend(alignedSatImg, classicRGB, alpha=0.38)
    else:
        baseImg = alignedSatImg.copy()

    scaleRatio = previewSizePx / float(alignedSatImg.width)
    previewImg = baseImg.resize((previewSizePx, previewSizePx), Image.Resampling.LANCZOS)
    drawCtx = ImageDraw.Draw(previewImg)

    for lm in _collectCheckLandmarks():
        pxX = lm["pixelX"] * scaleRatio
        pxY = lm["pixelY"] * scaleRatio
        ringR = 11
        drawCtx.ellipse(
            (pxX - ringR, pxY - ringR, pxX + ringR, pxY + ringR),
            outline=(242, 193, 78),
            width=2,
        )
        drawCtx.line((pxX - 16, pxY, pxX + 16, pxY), fill=(56, 217, 117), width=2)
        drawCtx.line((pxX, pxY - 16, pxX, pxY + 16), fill=(56, 217, 117), width=2)
        labelText = lm["label"]
        textPos = (pxX + 14, pxY - 8)
        drawCtx.rectangle(
            (textPos[0] - 3, textPos[1] - 2, textPos[0] + len(labelText) * 6 + 6, textPos[1] + 14),
            fill=(13, 20, 28),
        )
        drawCtx.text(textPos, labelText, fill=(255, 255, 255))

    checkOutPath.parent.mkdir(parents=True, exist_ok=True)
    previewImg.save(checkOutPath, format="PNG", optimize=True)


def updateMapAssetsMeta(outputWebPPath: Path, widthPx: int, heightPx: int, sizeBytes: int) -> None:
    """Updates dashboard/static/map_assets/map_assets_meta.json with Style B satellite metadata."""
    metaPayload: dict = {}
    if mapMetaPath.exists():
        try:
            metaPayload = json.loads(mapMetaPath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metaPayload = {}

    metaPayload["satelliteAvailable"] = True
    metaPayload["satellite"] = {
        "filename": outputWebPPath.name,
        "source": "Rendered locally from Fallout 76 PC files via fo76utils (MIT)",
        "width": int(widthPx),
        "height": int(heightPx),
        "sizeBytes": int(sizeBytes),
        "builtAtUTC": datetime.now(timezone.utc).isoformat(),
    }
    tmpMeta = mapMetaPath.with_suffix(".json.tmp")
    tmpMeta.write_text(json.dumps(metaPayload, indent=2), encoding="utf-8")
    tmpMeta.replace(mapMetaPath)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Align a fo76utils top-down Appalachia render and export appalachia_satellite.webp."
    )
    parser.add_argument(
        "input_image",
        type=Path,
        help="Path to raw rendered map image (.dds, .png, .tga, or .webp) from fo76utils render.exe",
    )
    parser.add_argument(
        "--render-scale",
        type=float,
        default=defaultRenderScale,
        help=f"Pixels-per-world-unit scale passed to fo76utils -view (default: {defaultRenderScale})",
    )
    parser.add_argument(
        "--shift-x",
        type=float,
        default=0.0,
        help="Optional horizontal source pixel nudge for fine alignment (positive shifts map left)",
    )
    parser.add_argument(
        "--shift-y",
        type=float,
        default=0.0,
        help="Optional vertical source pixel nudge for fine alignment (positive shifts map up)",
    )
    parser.add_argument(
        "--scale-x-mult",
        type=float,
        default=1.0,
        help="Optional fine multiplier on target X scale (default: 1.0)",
    )
    parser.add_argument(
        "--scale-y-mult",
        type=float,
        default=1.0,
        help="Optional fine multiplier on target Y scale (default: 1.0)",
    )
    parser.add_argument(
        "--flip-y",
        action="store_true",
        help="Flip input image vertically before alignment (use only if output appears upside-down)",
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=82,
        help="WebP compression quality 1-100 (default: 82; ~1.5-2.2 MB at 4096x4096)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=satelliteMapPath,
        help=f"Destination WebP path (default: {satelliteMapPath})",
    )
    parser.add_argument(
        "--check-out",
        type=Path,
        default=satelliteMapPath.parent / "satellite_alignment_check.png",
        help="Path for the landmark-crosshair alignment check PNG (pass 'none' to skip)",
    )
    parser.add_argument(
        "--no-blend",
        action="store_true",
        help="Render alignment check PNG without blending Style A Classic map underneath",
    )
    args = parser.parse_args()

    inputPath = args.input_image.resolve()
    if not inputPath.exists():
        print(f"[Error] Input image not found: {inputPath}", file=sys.stderr)
        return 1

    print(f"[satellite] Loading {inputPath.name} ...")
    with Image.open(inputPath) as rawImg:
        print(f"[satellite] Source size: {rawImg.width}x{rawImg.height} ({rawImg.mode})")
        alignedImg = alignRenderToClassicFrame(
            rawImg,
            renderScale=args.render_scale,
            shiftXPx=args.shift_x,
            shiftYPx=args.shift_y,
            scaleXMult=args.scale_x_mult,
            scaleYMult=args.scale_y_mult,
            flipY=bool(args.flip_y),
        )

    outPath = args.output.resolve()
    outPath.parent.mkdir(parents=True, exist_ok=True)
    tmpOut = outPath.with_suffix(".webp.tmp")
    print(f"[satellite] Encoding {alignedImg.width}x{alignedImg.height} WebP (quality={args.quality}) ...")
    alignedImg.save(tmpOut, format="WEBP", quality=int(args.quality), method=6)
    tmpOut.replace(outPath)
    sizeBytes = outPath.stat().st_size
    print(f"[satellite] Saved {outPath} ({sizeBytes / 1024 / 1024:.2f} MB)")

    if outPath == satelliteMapPath.resolve():
        updateMapAssetsMeta(outPath, alignedImg.width, alignedImg.height, sizeBytes)
        print(f"[satellite] Updated {mapMetaPath.name} (satelliteAvailable=true)")

    if str(args.check_out).strip().lower() != "none":
        checkPath = args.check_out.resolve()
        writeAlignmentCheckImage(
            alignedImg,
            checkPath,
            blendClassic=not args.no_blend,
        )
        print(f"[satellite] Saved visual alignment check -> {checkPath}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
