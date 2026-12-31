"""
Lightweight New Year's Day Celebration Burst Overlay (Client-Side Local Timezone).

Renders a zero-dependency, non-blocking (<canvas>, pointer-events: none) confetti burst
and subtle Vault-Tec greeting toast strictly during each visitor's own local Jan 1
(00:00:00 through 23:59:59), once per browser session.

Outside Dec 31 - Jan 2 UTC (covering every global timezone from UTC+14 to UTC-12),
this helper returns immediately without mounting any JS unless `?ny_preview=1` is set.
"""

from datetime import datetime, timezone

import streamlit as st

newYearEffectJS = r"""
export default function(component) {
    const { data } = component;
    if (!data) return;

    const now = new Date();
    const isPreview = Boolean(data.forcePreview) ||
        new URLSearchParams(window.location.search).get("ny_preview") === "1";

    // Strictly Jan 1 (00:00:00 through 23:59:59) in the visitor's own local timezone
    const isLocalNewYearsDay = now.getMonth() === 0 && now.getDate() === 1;
    if (!isLocalNewYearsDay && !isPreview) {
        return;
    }

    // Display upcoming year when previewing in December, otherwise current Jan 1 year
    const displayYear = now.getMonth() === 11 ? now.getFullYear() + 1 : now.getFullYear();
    const sessionKey = `t76_ny_celebrated_${displayYear}`;

    // Trigger only once per browser session on Jan 1 (preview mode bypasses guard)
    if (!isPreview) {
        try {
            if (window.sessionStorage.getItem(sessionKey) === "1") {
                return;
            }
            window.sessionStorage.setItem(sessionKey, "1");
        } catch (_err) {
            if (window.__t76NewYearDoneYear === displayYear) return;
            window.__t76NewYearDoneYear = displayYear;
        }
    }

    // Avoid duplicate overlapping bursts if Streamlit reruns mid-animation
    if (window.__t76NewYearRunning) {
        return;
    }
    window.__t76NewYearRunning = true;

    const reducedMotion = Boolean(
        window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );

    const styleID = "t76-new-year-styles";
    if (!document.getElementById(styleID)) {
        const stEl = document.createElement("style");
        stEl.id = styleID;
        stEl.textContent = `
            #t76-ny-canvas {
                position: fixed;
                inset: 0;
                width: 100vw;
                height: 100vh;
                pointer-events: none;
                z-index: 999998;
            }
            #t76-ny-banner {
                position: fixed;
                top: 5.5rem;
                left: 50%;
                transform: translate(-50%, -14px);
                opacity: 0;
                pointer-events: none;
                z-index: 999999;
                display: inline-flex;
                align-items: center;
                gap: 0.5rem;
                padding: 0.55rem 1.15rem;
                border-radius: 999px;
                background: linear-gradient(
                    180deg,
                    var(--m76-surface-alt, rgba(22, 34, 48, 0.94)) 0%,
                    var(--m76-surface, rgba(16, 25, 36, 0.94)) 100%
                );
                border: 1px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 12px 32px rgba(0, 0, 0, 0.55), 0 0 18px var(--m76-accent-glow, rgba(242, 193, 78, 0.28));
                color: var(--m76-text, #e6edf3);
                font-size: 0.92rem;
                font-weight: 600;
                letter-spacing: 0.01em;
                white-space: nowrap;
                transition: opacity 0.45s ease, transform 0.45s cubic-bezier(0.22, 1, 0.36, 1);
            }
            #t76-ny-banner.show {
                opacity: 1;
                transform: translate(-50%, 0);
            }
            @media (max-width: 768px) {
                #t76-ny-banner {
                    top: 3.8rem;
                    font-size: 0.84rem;
                    padding: 0.46rem 0.92rem;
                }
            }
        `;
        document.head.appendChild(stEl);
    }

    // Subtle non-blocking Vault-Tec greeting pill positioned cleanly below the live navbar
    const existingBanner = document.getElementById("t76-ny-banner");
    if (existingBanner) existingBanner.remove();
    const bannerEl = document.createElement("div");
    bannerEl.id = "t76-ny-banner";
    bannerEl.setAttribute("role", "status");
    bannerEl.setAttribute("aria-live", "polite");
    bannerEl.textContent = `Happy New Year ${displayYear}, Vault Dweller!`;
    const headerEl = document.querySelector("header[data-testid='stHeader']");
    const headerBottom = headerEl ? Math.ceil(headerEl.getBoundingClientRect().bottom) : 72;
    bannerEl.style.top = `${Math.max(64, headerBottom + 14)}px`;
    document.body.appendChild(bannerEl);

    requestAnimationFrame(() => bannerEl.classList.add("show"));
    window.setTimeout(() => {
        bannerEl.classList.remove("show");
        window.setTimeout(() => bannerEl.remove(), 550);
    }, 4800);

    if (reducedMotion) {
        window.setTimeout(() => {
            window.__t76NewYearRunning = false;
        }, 5500);
        return;
    }

    const existingCanvas = document.getElementById("t76-ny-canvas");
    if (existingCanvas) existingCanvas.remove();

    const canvas = document.createElement("canvas");
    canvas.id = "t76-ny-canvas";
    document.body.appendChild(canvas);

    const ctx = canvas.getContext("2d");
    if (!ctx) {
        canvas.remove();
        window.__t76NewYearRunning = false;
        return;
    }

    let dpr = Math.min(window.devicePixelRatio || 1, 2);
    let vw = window.innerWidth;
    let vh = window.innerHeight;

    function resizeCanvas() {
        dpr = Math.min(window.devicePixelRatio || 1, 2);
        vw = window.innerWidth;
        vh = window.innerHeight;
        canvas.width = Math.floor(vw * dpr);
        canvas.height = Math.floor(vh * dpr);
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    resizeCanvas();
    window.addEventListener("resize", resizeCanvas, { passive: true });

    // Vault-Tec gold, blue, Pip-Boy green, warm amber, and crisp white
    const palette = ["#F2C14E", "#FACC15", "#38BDF8", "#4ADE80", "#FB923C", "#F8FAFC"];
    const isMobile = vw <= 768;
    const totalParticles = isMobile ? 65 : 115;
    const particles = [];

    for (let i = 0; i < totalParticles; i++) {
        // Mix side-cannon launches with a gentle top shower for a clean celebratory burst
        const mode = i % 3;
        let x, y, vx, vy;
        if (mode === 0) {
            x = vw * (0.04 + Math.random() * 0.14);
            y = vh * (0.14 + Math.random() * 0.16);
            vx = 3.2 + Math.random() * 5.4;
            vy = -(4.8 + Math.random() * 5.8);
        } else if (mode === 1) {
            x = vw * (0.82 + Math.random() * 0.14);
            y = vh * (0.14 + Math.random() * 0.16);
            vx = -(3.2 + Math.random() * 5.4);
            vy = -(4.8 + Math.random() * 5.8);
        } else {
            x = vw * (0.15 + Math.random() * 0.7);
            y = -12 - Math.random() * 90;
            vx = (Math.random() - 0.5) * 2.6;
            vy = 1.4 + Math.random() * 2.6;
        }

        particles.push({
            x,
            y,
            vx,
            vy,
            w: 5 + Math.random() * 5,
            h: 3 + Math.random() * 4,
            color: palette[i % palette.length],
            rot: Math.random() * Math.PI * 2,
            vRot: (Math.random() - 0.5) * 0.18,
            wobble: Math.random() * Math.PI * 2,
            wobbleSpeed: 0.04 + Math.random() * 0.06,
            isCircle: i % 5 === 0,
        });
    }

    const durationMs = 6500;
    const fadeStartMs = 4600;
    const startTs = performance.now();
    let prevTs = startTs;

    function finish() {
        window.removeEventListener("resize", resizeCanvas);
        canvas.remove();
        window.__t76NewYearRunning = false;
    }

    function step(nowTs) {
        const elapsed = nowTs - startTs;
        if (elapsed >= durationMs) {
            finish();
            return;
        }

        const dt = Math.min((nowTs - prevTs) / 16.667, 2.2);
        prevTs = nowTs;

        const globalAlpha = elapsed > fadeStartMs
            ? Math.max(0, 1 - (elapsed - fadeStartMs) / (durationMs - fadeStartMs))
            : 1;

        ctx.clearRect(0, 0, vw, vh);
        ctx.globalAlpha = globalAlpha * 0.88;

        let anyVisible = false;
        for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            p.vy += 0.11 * dt;
            p.vx *= Math.pow(0.988, dt);
            p.vy *= Math.pow(0.992, dt);
            p.wobble += p.wobbleSpeed * dt;
            p.x += (p.vx + Math.sin(p.wobble) * 0.55) * dt;
            p.y += p.vy * dt;
            p.rot += p.vRot * dt;

            if (p.y < vh + 30) {
                anyVisible = true;
                ctx.save();
                ctx.translate(p.x, p.y);
                ctx.rotate(p.rot);
                ctx.fillStyle = p.color;
                if (p.isCircle) {
                    ctx.beginPath();
                    ctx.arc(0, 0, p.w * 0.36, 0, Math.PI * 2);
                    ctx.fill();
                } else {
                    const tilt = Math.cos(p.wobble);
                    ctx.fillRect(-p.w * 0.5, -p.h * 0.5 * tilt, p.w, Math.max(1.5, Math.abs(p.h * tilt)));
                }
                ctx.restore();
            }
        }

        if (!anyVisible) {
            finish();
            return;
        }
        requestAnimationFrame(step);
    }

    requestAnimationFrame(step);
}
"""

newYearEffectComponent = st.components.v2.component(
    "terminal76_new_year_effect",
    js=newYearEffectJS,
)


def isWithinGlobalNewYearWindow(nowUTC: datetime | None = None) -> bool:
    """
    Returns True across Dec 31 - Jan 2 UTC so every timezone on Earth (UTC+14 to UTC-12)
    is covered while keeping zero JS mounted for the other 362 days of the year.
    """
    refUTC = nowUTC if nowUTC is not None else datetime.now(timezone.utc)
    return (refUTC.month == 12 and refUTC.day == 31) or (refUTC.month == 1 and refUTC.day <= 2)


def renderNewYearEffectIfApplicable() -> None:
    """
    Mounts the client-side New Year celebration burst strictly during the global
    Dec 31 - Jan 2 UTC window (or when `?ny_preview=1` is present for testing).
    """
    rawPreview = str(st.query_params.get("ny_preview", "")).strip().lower()
    isPreview = rawPreview in ("1", "true", "yes")
    if not isPreview and not isWithinGlobalNewYearWindow():
        return

    with st.container(key="t76NewYearEffectSlot"):
        newYearEffectComponent(
            data={"forcePreview": isPreview},
            key="t76NewYearEffectBridge",
        )
