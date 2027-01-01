"""
Reusable clean-room MIT interactive Appalachia map component for Terminal76.trade.

Powered by Leaflet.js (L.CRS.Simple) mounted via Streamlit's st.components.v2 bridge
with isolate_styles=False so it seamlessly inherits active --m76-* theme tokens and
runs 100% client-side in the browser with near-zero Raspberry Pi 4 CPU/RAM load.
"""

from __future__ import annotations

import json
from pathlib import Path
import streamlit as st

from dashboard.theme import resolveThemeTokens
from database.map_spawns_db import burningSpringsCalibration, worldToMapPixel


rootDir = Path(__file__).resolve().parent.parent
# Streamlit resolves /app/static/* relative to the entrypoint script directory (dashboard/static/)
mapStaticDir = rootDir / "dashboard" / "static" / "map_assets"
classicMapFile = mapStaticDir / "appalachia_classic.webp"
satelliteMapFile = mapStaticDir / "appalachia_satellite.webp"
mapMetaFile = mapStaticDir / "map_assets_meta.json"

defaultMapSizePx = 4096

# Re-export verified Burning Springs affine transform constants for callers
appalachiaCalibrationCfg: dict[str, float] = burningSpringsCalibration

# Visually verified Stage 1 calibration landmarks on FO76_Map_Burning_Springs_Update.webp (4096x4096)
stage1CalibrationLandmarks: list[dict] = [
    {
        "id": "lm_vault76",
        "label": "Vault 76",
        "pixelX": 1314,
        "pixelY": 1372,
        "count": 1,
        "radiusPx": 22,
        "category": "Landmark",
        "subtitle": "The Forest - Starting Vault (Free Fast Travel)",
        "badge": "LANDMARK",
    },
    {
        "id": "lm_crater",
        "label": "The Crater",
        "pixelX": 2270,
        "pixelY": 735,
        "count": 1,
        "radiusPx": 24,
        "category": "Minerva Camp",
        "subtitle": "Toxic Valley - Minerva Regular Sale #2 & Raider Hub",
        "badge": "MINERVA CAMP",
    },
    {
        "id": "lm_fort_atlas",
        "label": "Fort Atlas",
        "pixelX": 2615,
        "pixelY": 1485,
        "count": 1,
        "radiusPx": 24,
        "category": "Minerva Camp",
        "subtitle": "Savage Divide - Minerva Regular Sale #3 & BoS HQ",
        "badge": "MINERVA CAMP",
    },
    {
        "id": "lm_whitespring",
        "label": "The Whitespring Resort",
        "pixelX": 2068,
        "pixelY": 2418,
        "count": 1,
        "radiusPx": 26,
        "category": "Minerva Camp",
        "subtitle": "Savage Divide - Minerva Big Sale #4 & Mall Hub",
        "badge": "MINERVA CAMP",
    },
    {
        "id": "lm_foundation",
        "label": "Foundation",
        "pixelX": 2305,
        "pixelY": 2795,
        "count": 1,
        "radiusPx": 24,
        "category": "Minerva Camp",
        "subtitle": "Savage Divide - Minerva Regular Sale #1 & Settler Hub",
        "badge": "MINERVA CAMP",
    },
]


def worldCoordToPixel(worldX: float, worldY: float) -> tuple[float, float]:
    """Maps Fallout 76 worldspace (X, Y) coordinates to top-left 4096x4096 map pixels."""
    return worldToMapPixel(worldX, worldY)


def getMapAssetAvailability() -> dict:
    """Inspects gitignored static/map_assets/ and returns static URLs + image dimensions."""
    imgWidth = defaultMapSizePx
    imgHeight = defaultMapSizePx
    if mapMetaFile.exists():
        try:
            metaObj = json.loads(mapMetaFile.read_text(encoding="utf-8"))
            classicMeta = metaObj.get("classic") or {}
            imgWidth = int(classicMeta.get("width") or defaultMapSizePx)
            imgHeight = int(classicMeta.get("height") or defaultMapSizePx)
        except Exception:
            pass

    hasClassic = classicMapFile.exists() and classicMapFile.stat().st_size > 50_000
    hasSatellite = satelliteMapFile.exists() and satelliteMapFile.stat().st_size > 50_000

    classicURL = (
        f"/app/static/map_assets/{classicMapFile.name}?v={int(classicMapFile.stat().st_mtime)}"
        if hasClassic
        else ""
    )
    satelliteURL = (
        f"/app/static/map_assets/{satelliteMapFile.name}?v={int(satelliteMapFile.stat().st_mtime)}"
        if hasSatellite
        else ""
    )
    return {
        "hasClassic": hasClassic,
        "hasSatellite": hasSatellite,
        "classicURL": classicURL,
        "satelliteURL": satelliteURL,
        "widthPx": imgWidth,
        "heightPx": imgHeight,
    }


appalachiaMapJS = r"""
export default function(component) {
    const { parentElement, data, setTriggerValue } = component;
    if (!parentElement || !data) return;

    const leafletCSSPrimary = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css";
    const leafletJSPrimary = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js";
    const leafletJSFallback = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";

    const styleTagID = "t76-appalachia-map-styles";
    if (!document.getElementById(styleTagID)) {
        const stEl = document.createElement("style");
        stEl.id = styleTagID;
        stEl.textContent = `
            .t76-map-shell {
                position: relative;
                box-sizing: border-box;
                width: 100%;
                border-radius: 14px;
                overflow: hidden;
                border: 1px solid var(--m76-border, #243447);
                background: var(--m76-bg, #0d141c);
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.38);
                font-family: inherit;
            }
            .t76-map-canvas,
            .t76-map-canvas.leaflet-container {
                width: 100%;
                height: 100%;
                background: var(--m76-bg, #0d141c) !important;
                z-index: 1;
            }
            .t76-map-canvas .leaflet-control-attribution {
                background: rgba(13, 20, 28, 0.78) !important;
                color: var(--m76-muted, #94a7bc) !important;
                font-size: 0.70rem !important;
                border-top-left-radius: 8px;
                padding: 2px 7px !important;
            }
            .t76-map-canvas .leaflet-control-attribution a {
                color: var(--m76-link, #6ec1f7) !important;
            }
            .t76-map-toolbar {
                position: absolute;
                top: 12px;
                right: 12px;
                z-index: 420;
                display: flex;
                align-items: center;
                gap: 6px;
                flex-wrap: wrap;
                justify-content: flex-end;
            }
            .t76-map-style-group {
                display: inline-flex;
                align-items: center;
                padding: 3px;
                border-radius: 999px;
                background: rgba(13, 20, 28, 0.88);
                border: 1px solid var(--m76-border-hover, #3a5472);
                backdrop-filter: blur(8px);
                box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45);
            }
            .t76-map-style-btn {
                border: none;
                border-radius: 999px;
                padding: 5px 11px;
                font-family: inherit;
                font-size: 0.78rem;
                font-weight: 700;
                color: var(--m76-muted, #94a7bc);
                background: transparent;
                cursor: pointer;
                transition: background-color 0.14s ease, color 0.14s ease;
                white-space: nowrap;
            }
            .t76-map-style-btn:hover:not(:disabled) {
                color: var(--m76-text, #e6edf3);
            }
            .t76-map-style-btn.is-active {
                background: var(--m76-accent, #f2c14e);
                color: var(--m76-accent-ink, #0d141c);
            }
            .t76-map-style-btn:disabled {
                opacity: 0.42;
                cursor: not-allowed;
            }
            .t76-map-reset-btn {
                border: 1px solid var(--m76-border-hover, #3a5472);
                border-radius: 999px;
                padding: 6px 12px;
                font-family: inherit;
                font-size: 0.78rem;
                font-weight: 700;
                color: var(--m76-text, #e6edf3);
                background: rgba(13, 20, 28, 0.88);
                backdrop-filter: blur(8px);
                cursor: pointer;
                box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45);
                white-space: nowrap;
            }
            .t76-map-reset-btn:hover {
                border-color: var(--m76-accent, #f2c14e);
                color: var(--m76-accent, #f2c14e);
            }
            .t76-map-hud {
                position: absolute;
                left: 12px;
                bottom: 12px;
                z-index: 420;
                display: inline-flex;
                align-items: center;
                gap: 10px;
                padding: 6px 11px;
                border-radius: 10px;
                background: rgba(13, 20, 28, 0.86);
                border: 1px solid var(--m76-border, #243447);
                backdrop-filter: blur(8px);
                color: var(--m76-text, #e6edf3);
                font-size: 0.78rem;
                font-weight: 600;
                pointer-events: none;
            }
            .t76-map-hud-muted {
                color: var(--m76-muted, #94a7bc);
                font-variant-numeric: tabular-nums;
            }
            .t76-map-tooltip.leaflet-tooltip {
                background: linear-gradient(180deg, var(--m76-dialog-top, #162230) 0%, var(--m76-dialog-bottom, #101924) 100%);
                border: 1px solid var(--m76-accent, #f2c14e);
                border-radius: 10px;
                color: var(--m76-text, #e6edf3);
                box-shadow: 0 10px 26px rgba(0, 0, 0, 0.62);
                padding: 8px 11px;
                font-family: inherit;
                white-space: normal;
                max-width: 260px;
            }
            .t76-map-tooltip.leaflet-tooltip::before {
                border-top-color: var(--m76-accent, #f2c14e) !important;
            }
            .t76-tt-title {
                font-size: 0.90rem;
                font-weight: 700;
                color: #ffffff;
                margin-bottom: 3px;
            }
            .t76-tt-sub {
                font-size: 0.78rem;
                color: var(--m76-muted, #94a7bc);
                line-height: 1.35;
            }
            .t76-tt-badge {
                display: inline-block;
                margin-top: 5px;
                padding: 2px 7px;
                border-radius: 999px;
                font-size: 0.68rem;
                font-weight: 700;
                letter-spacing: 0.04em;
                background: var(--m76-accent-soft-bg, rgba(242, 193, 78, 0.14));
                color: var(--m76-accent, #f2c14e);
                border: 1px solid var(--m76-accent-soft-border, rgba(242, 193, 78, 0.36));
            }
            .t76-map-canvas .leaflet-bar a {
                background-color: rgba(13, 20, 28, 0.90) !important;
                color: var(--m76-text, #e6edf3) !important;
                border-color: var(--m76-border-hover, #3a5472) !important;
            }
            .t76-map-canvas .leaflet-bar a:hover {
                background-color: var(--m76-surface-hover, #1f3042) !important;
                color: var(--m76-accent, #f2c14e) !important;
            }
            .t76-map-loading {
                position: absolute;
                inset: 0;
                display: flex;
                align-items: center;
                justify-content: center;
                color: var(--m76-muted, #94a7bc);
                font-size: 0.92rem;
                font-weight: 600;
                z-index: 410;
                background: rgba(9, 16, 23, 0.75);
            }
        `;
        document.head.appendChild(stEl);
    }

    const ensureLeafletLoaded = () => {
        if (window.L && typeof window.L.map === "function") {
            return Promise.resolve(window.L);
        }
        if (window.__t76LeafletLoadPromise) {
            return window.__t76LeafletLoadPromise;
        }
        window.__t76LeafletLoadPromise = new Promise((resolve, reject) => {
            if (!document.querySelector('link[data-t76-leaflet="css"]')) {
                const linkEl = document.createElement("link");
                linkEl.rel = "stylesheet";
                linkEl.href = leafletCSSPrimary;
                linkEl.setAttribute("data-t76-leaflet", "css");
                document.head.appendChild(linkEl);
            }
            const loadScript = (srcURL, fallbackURL) => {
                const scEl = document.createElement("script");
                scEl.src = srcURL;
                scEl.async = true;
                scEl.onload = () => resolve(window.L);
                scEl.onerror = () => {
                    if (fallbackURL) {
                        loadScript(fallbackURL, null);
                    } else {
                        reject(new Error("Could not load Leaflet.js from CDN."));
                    }
                };
                document.head.appendChild(scEl);
            };
            loadScript(leafletJSPrimary, leafletJSFallback);
        });
        return window.__t76LeafletLoadPromise;
    };

    const escapeTxt = (val) =>
        String(val ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");

    const heightPx = Math.max(360, Number(data.mapHeightPx) || 620);
    const imgW = Number(data.widthPx) || 4096;
    const imgH = Number(data.heightPx) || 4096;
    const accentHex = data.accentColor || "#f2c14e";
    const greenHex = data.greenColor || "#38d975";

    let shellEl = parentElement.querySelector(".t76-map-shell");
    if (!shellEl) {
        parentElement.innerHTML = "";
        shellEl = document.createElement("div");
        shellEl.className = "t76-map-shell";
        shellEl.innerHTML = `
            <div class="t76-map-toolbar">
                <div class="t76-map-style-group">
                    <button type="button" class="t76-map-style-btn" data-style="classic">Style A: Classic</button>
                    <button type="button" class="t76-map-style-btn" data-style="satellite">Style B: Satellite</button>
                </div>
                <button type="button" class="t76-map-reset-btn" title="Fit full Appalachia map">Reset View</button>
            </div>
            <div class="t76-map-canvas"></div>
            <div class="t76-map-hud">
                <span class="t76-map-hud-count">0 markers</span>
                <span class="t76-map-hud-muted t76-map-hud-coords">Hover map for px coords</span>
            </div>
            <div class="t76-map-loading">Loading Appalachia Map...</div>
        `;
        parentElement.appendChild(shellEl);
    }

    shellEl.style.height = `${heightPx}px`;
    const canvasEl = shellEl.querySelector(".t76-map-canvas");
    const loadingEl = shellEl.querySelector(".t76-map-loading");
    const countEl = shellEl.querySelector(".t76-map-hud-count");
    const coordsEl = shellEl.querySelector(".t76-map-hud-coords");
    const btnClassic = shellEl.querySelector('[data-style="classic"]');
    const btnSatellite = shellEl.querySelector('[data-style="satellite"]');
    const btnReset = shellEl.querySelector(".t76-map-reset-btn");

    btnSatellite.disabled = !data.hasSatellite;
    btnSatellite.title = data.hasSatellite
        ? "Switch to Satellite / Terrain layer"
        : "Optional Style B: place dashboard/static/map_assets/appalachia_satellite.webp to enable";

    ensureLeafletLoaded()
        .then((L) => {
            if (loadingEl) loadingEl.style.display = "none";

            const bounds = [[0, 0], [imgH, imgW]];
            let state = shellEl.__t76MapState;

            if (!state) {
                const mapObj = L.map(canvasEl, {
                    crs: L.CRS.Simple,
                    minZoom: -3,
                    maxZoom: 2,
                    zoomSnap: 0.25,
                    zoomDelta: 0.5,
                    wheelPxPerZoomLevel: 90,
                    maxBounds: [[-350, -350], [imgH + 350, imgW + 350]],
                    maxBoundsViscosity: 0.85,
                    attributionControl: true,
                });

                mapObj.attributionControl.setPrefix("Terminal76.trade");
                mapObj.attributionControl.addAttribution(
                    'Map: <a href="https://fallout.wiki/" target="_blank" rel="noopener">Fallout Wiki</a> (CC BY-SA 3.0)'
                );

                const classicLayer = data.classicURL
                    ? L.imageOverlay(data.classicURL, bounds)
                    : null;
                const satelliteLayer = data.satelliteURL
                    ? L.imageOverlay(data.satelliteURL, bounds)
                    : null;

                const markerGroup = L.layerGroup().addTo(mapObj);
                const gridGroup = L.layerGroup().addTo(mapObj);

                const setActiveStyle = (styleName) => {
                    const targetStyle =
                        styleName === "satellite" && satelliteLayer ? "satellite" : "classic";
                    if (classicLayer && mapObj.hasLayer(classicLayer)) mapObj.removeLayer(classicLayer);
                    if (satelliteLayer && mapObj.hasLayer(satelliteLayer)) mapObj.removeLayer(satelliteLayer);
                    if (targetStyle === "satellite" && satelliteLayer) {
                        satelliteLayer.addTo(mapObj);
                    } else if (classicLayer) {
                        classicLayer.addTo(mapObj);
                    }
                    state.activeStyle = targetStyle;
                    btnClassic.classList.toggle("is-active", targetStyle === "classic");
                    btnSatellite.classList.toggle("is-active", targetStyle === "satellite");
                };

                mapObj.on("mousemove", (ev) => {
                    const pxX = Math.round(ev.latlng.lng);
                    const pxY = Math.round(imgH - ev.latlng.lat);
                    if (pxX >= 0 && pxX <= imgW && pxY >= 0 && pxY <= imgH) {
                        coordsEl.textContent = `px (${pxX}, ${pxY})`;
                    }
                });

                btnReset.addEventListener("click", () => {
                    mapObj.fitBounds(bounds, { padding: [12, 12] });
                });

                state = {
                    mapObj,
                    classicLayer,
                    satelliteLayer,
                    markerGroup,
                    gridGroup,
                    activeStyle: data.defaultStyle || "classic",
                    setActiveStyle,
                    lastCenterKey: "",
                };
                shellEl.__t76MapState = state;

                btnClassic.addEventListener("click", () => state.setActiveStyle("classic"));
                btnSatellite.addEventListener("click", () => state.setActiveStyle("satellite"));

                state.setActiveStyle(data.defaultStyle || "classic");
                mapObj.fitBounds(bounds, { padding: [12, 12] });

                // Re-invalidate when container resizes (e.g., sidebar toggle or window resize)
                const ro = new ResizeObserver(() => {
                    try { mapObj.invalidateSize(false); } catch (_e) {}
                });
                ro.observe(shellEl);
            } else {
                state.mapObj.invalidateSize(false);
            }

            // Optional calibration grid overlay (every 512px) for visual coordinate checks
            state.gridGroup.clearLayers();
            if (data.showGridOverlay) {
                for (let g = 0; g <= imgW; g += 512) {
                    L.polyline([[0, g], [imgH, g]], {
                        color: accentHex,
                        weight: 1,
                        opacity: 0.25,
                        interactive: false,
                    }).addTo(state.gridGroup);
                }
                for (let g = 0; g <= imgH; g += 512) {
                    L.polyline([[g, 0], [g, imgW]], {
                        color: accentHex,
                        weight: 1,
                        opacity: 0.25,
                        interactive: false,
                    }).addTo(state.gridGroup);
                }
            }

            // Render glowing Vault-Tec spawn / landmark circles
            state.markerGroup.clearLayers();
            const markersList = Array.isArray(data.markers) ? data.markers : [];
            markersList.forEach((m) => {
                const pxX = Number(m.pixelX);
                const pxY = Number(m.pixelY);
                if (!Number.isFinite(pxX) || !Number.isFinite(pxY)) return;

                const latLng = [imgH - pxY, pxX];
                const spawnCount = Math.max(1, Number(m.count) || 1);
                const baseRadius = Number(m.radiusPx) || Math.min(34, Math.max(12, 10 + Math.sqrt(spawnCount) * 4.2));
                const ringColor = m.color || (m.category === "Minerva Camp" ? greenHex : accentHex);

                // Outer glowing halo circle
                const haloCircle = L.circleMarker(latLng, {
                    radius: baseRadius,
                    color: ringColor,
                    weight: 2,
                    opacity: 0.92,
                    fillColor: ringColor,
                    fillOpacity: 0.24,
                });

                // Crisp bright center dot
                const coreDot = L.circleMarker(latLng, {
                    radius: Math.max(4, Math.min(7, baseRadius * 0.24)),
                    color: "#ffffff",
                    weight: 1.5,
                    opacity: 0.95,
                    fillColor: ringColor,
                    fillOpacity: 0.95,
                    interactive: false,
                });

                const ttHTML = `
                    <div class="t76-tt-title">${escapeTxt(m.label)}</div>
                    ${m.subtitle ? `<div class="t76-tt-sub">${escapeTxt(m.subtitle)}</div>` : ""}
                    ${m.badge ? `<div class="t76-tt-badge">${escapeTxt(m.badge)}</div>` : ""}
                `;
                haloCircle.bindTooltip(ttHTML, {
                    direction: "top",
                    offset: [0, -Math.round(baseRadius * 0.75)],
                    className: "t76-map-tooltip",
                    opacity: 1,
                });

                haloCircle.on("mouseover", () => {
                    haloCircle.setStyle({ weight: 3, fillOpacity: 0.38 });
                });
                haloCircle.on("mouseout", () => {
                    haloCircle.setStyle({ weight: 2, fillOpacity: 0.24 });
                });
                haloCircle.on("click", () => {
                    setTriggerValue("selectedMarker", {
                        id: m.id || "",
                        label: m.label || "",
                        nonce: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
                    });
                });

                haloCircle.addTo(state.markerGroup);
                coreDot.addTo(state.markerGroup);
            });

            countEl.textContent = `${markersList.length} ${markersList.length === 1 ? "marker" : "markers"} shown`;

            // Fly smoothly when caller focuses a specific landmark or spawn spot
            if (Array.isArray(data.centerPixel) && data.centerPixel.length === 2) {
                const cX = Number(data.centerPixel[0]);
                const cY = Number(data.centerPixel[1]);
                const zoomVal = Number.isFinite(Number(data.initialZoom)) ? Number(data.initialZoom) : 0;
                const centerKey = `${cX},${cY},${zoomVal},${data.focusNonce || ""}`;
                if (centerKey !== state.lastCenterKey) {
                    state.lastCenterKey = centerKey;
                    state.mapObj.flyTo([imgH - cY, cX], zoomVal, { duration: 0.55 });
                }
            }
        })
        .catch((err) => {
            if (loadingEl) {
                loadingEl.textContent = `Map failed to load: ${err.message || err}`;
            }
        });
}
"""

appalachiaMapComponent = st.components.v2.component(
    "terminal76_appalachia_map",
    js=appalachiaMapJS,
    isolate_styles=False,
)


def renderAppalachiaMap(
    markers: list[dict],
    *,
    mapHeightPx: int = 620,
    defaultStyle: str = "classic",
    centerPixel: tuple[float, float] | None = None,
    initialZoom: float | None = None,
    focusNonce: str = "",
    showGridOverlay: bool = False,
    themeKey: str | None = None,
    componentKey: str = "t76AppalachiaMap",
) -> dict | None:
    """
    Renders the interactive Appalachia Leaflet map with Style A (Classic) default and
    optional Style B (Satellite) toggle. Returns the clicked marker payload if clicked.
    """
    assetInfo = getMapAssetAvailability()
    if not assetInfo["hasClassic"]:
        st.warning(
            "Appalachia map image (`dashboard/static/map_assets/appalachia_classic.webp`) has not been synced yet. "
            "Run `python collectors/sync_map_assets.py` to download it."
        )
        return None

    resolvedHeightPx = max(360, int(mapHeightPx))
    tokens = resolveThemeTokens(themeKey) if themeKey else resolveThemeTokens()
    payload = {
        "classicURL": assetInfo["classicURL"],
        "satelliteURL": assetInfo["satelliteURL"],
        "hasSatellite": assetInfo["hasSatellite"],
        "widthPx": assetInfo["widthPx"],
        "heightPx": assetInfo["heightPx"],
        "defaultStyle": defaultStyle,
        "mapHeightPx": resolvedHeightPx,
        "markers": markers,
        "centerPixel": list(centerPixel) if centerPixel is not None else None,
        "initialZoom": initialZoom,
        "focusNonce": focusNonce,
        "showGridOverlay": bool(showGridOverlay),
        "accentColor": tokens["accent"],
        "greenColor": tokens["wtsColor"],
    }

    # Reserve exact pixel height on the Streamlit component wrapper before JS/Leaflet
    # finishes loading so surrounding elements never shift vertically (eliminating CLS).
    compRes = appalachiaMapComponent(
        data=payload,
        key=componentKey,
        height=resolvedHeightPx,
        on_selectedMarker_change=lambda: None,
    )
    selectedVal = getattr(compRes, "selectedMarker", None) if compRes else None
    return selectedVal if isinstance(selectedVal, dict) else None
