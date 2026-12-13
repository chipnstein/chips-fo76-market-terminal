"""
Floating dismissible Quick Guide pill & cross-page Spotlight Coachmark Tour.

Uses a zero-dependency native Streamlit v2 JS component mounted directly on the
main document DOM so the floating pill follows scroll smoothly (bottom-right on
desktop, centered bottom on mobile) and highlights live widgets across pages.
"""

import streamlit as st

from dashboard.auth import (
    dismissQuickGuide,
    hasAcknowledgedCookies,
    hasDismissedQuickGuide,
)
from dashboard.icons import getIconSVG

# Ordered 9-step cross-page tour.
# - pageKey: None (stay on current page) or key in app.py's guidePageRegistry.
# - selectors: ordered CSS selectors tried on the live DOM until one matches cleanly.
quickGuideSteps: list[dict] = [
    {
        "id": "globalHeader",
        "pageKey": None,
        "selectors": [
            ".st-key-globalHeaderCard",
            ".st-key-globalHeaderEventRow",
            "header[data-testid='stHeader']",
        ],
        "title": "Live Wasteland Utility Bar",
        "body": (
            "Up top on every page you've got this week's Nuke Codes, Minerva's current spot & countdown, "
            "active Fallout 76 events, and any server maintenance banners when something's going on."
        ),
        "note": (
            "Note: Server status & maintenance banners can only be updated manually for now, "
            "so they might lag slightly behind Bethesda's live status."
        ),
    },
    {
        "id": "tradingFeed",
        "pageKey": "trading",
        "selectors": [
            ".st-key-tradingPlatformSelector",
            ".st-key-tradingFiltersExpander",
            ".m76-page-heading",
        ],
        "title": "Trading — Live 90-Day Market Feed",
        "body": (
            "Near real-time market analytics covering the last 90 days of trade posts. Right now data comes "
            "from r/Market76 — which is why Console volume often looks higher than PC (PC traders lean "
            "heavier on Discord). Use the live search & filters below to check Median price, outlier-cleaned "
            "Min–Max, Sell Ratio (sellers vs buyers), the Daily Median Trend chart, and Recent Listings."
        ),
        "note": "",
    },
    {
        "id": "stashInventory",
        "pageKey": "stash",
        "selectors": [
            ".st-key-stashMainTabsWrap [data-testid='stTab']:nth-of-type(1)",
            ".st-key-stashPlatformSeg",
            ".m76-page-heading",
        ],
        "title": "My Stash — Your Private Inventory",
        "body": (
            "Something you won't find on most FO76 trackers: an interactive private stash supporting up to "
            "3 accounts and 5 characters per platform. Without signing in, all your data stays 100% local to "
            "your browser/device (or connect Discord to sync privately across devices). Every item pulls live "
            "90-day Median / Max estimates & potential totals — and setting My Price + Leaders/Caps feeds "
            "straight into Export WTS for ready-to-paste Discord or Reddit posts."
        ),
        "note": "",
    },
    {
        "id": "stashTracker",
        "pageKey": "stash",
        "selectors": [
            ".st-key-stashMainTabsWrap [data-testid='stTab']:nth-of-type(2)",
            ".st-key-stashMainTabsWrap",
        ],
        "title": "My Stash — Trade Tracker",
        "body": (
            "Linked straight to your Inventory so marking an item sold updates your stock and logs your "
            "profits automatically. You can also flip on Reddit Auto-Match with your Reddit username to "
            "automatically pull in your completed r/Market76 trades as they're cached."
        ),
        "note": "",
    },
    {
        "id": "stashImport",
        "pageKey": "stash",
        "selectors": [
            ".st-key-stashMainTabsWrap [data-testid='stTab']:nth-of-type(3)",
            ".st-key-stashMainTabsWrap",
        ],
        "title": "My Stash — Fast Import (PC Mod & OCR Beta)",
        "body": (
            "Hate typing items one by one? PC players using inventory extraction mods — like "
            "Invent-O-Matic-Stash (Unofficial) or similar — can upload a full JSON/CSV/INI export and pick "
            "what to import. Everyone (especially console players) can snap screenshots or TV photos with our "
            "Screenshot OCR (Beta): tweak the crop & contrast sliders using the live preview, fix any quick "
            "qty or name in the table, and import."
        ),
        "note": "Screenshot OCR images are processed in memory only and never saved; OCR accuracy is actively being refined.",
    },
    {
        "id": "minervaShop",
        "pageKey": "minerva",
        "selectors": [
            ".st-key-minervaItemSearch",
            ".st-key-minervaScopeSelect",
            ".m76-page-heading",
        ],
        "title": "Minerva's Emporium",
        "body": (
            "Plenty of sites show where Minerva is — this one lets you search any plan, check its Gold "
            "Bullion price, and see the exact next date & location she'll carry it. Use the filters right "
            "here to browse Current/Next sales, specific list numbers, locations, or sort by price."
        ),
        "note": "",
    },
    {
        "id": "eventsCalendar",
        "pageKey": "events",
        "selectors": [
            ".st-key-eventsMonthScope",
            ".st-key-eventsFiltersExpander",
            ".m76-page-heading",
        ],
        "title": "Seasons & Community Events",
        "body": (
            "Keep tabs on the current Fallout 76 Season, what's live in-game right now, and when the next "
            "Double XP, Scrip Surplus, or seasonal event drops. Filter the calendar and hit the .ics button "
            "on any event to add a reminder straight to your own calendar."
        ),
        "note": "",
    },
    {
        "id": "atomicShop",
        "pageKey": "atomic-shop",
        "selectors": [
            ".st-key-atomicShopFiltersExpander",
            ".st-key-atomicShopSearch",
            ".m76-page-heading",
        ],
        "title": "Atomic Shop Tracker",
        "body": (
            "Browse current active Atomic Shop discounts, daily deals, featured bundles, and how long "
            "each offer sticks around — with search and filters for the full month."
        ),
        "note": "More features, like dedicated tracking for today's free items, are planned soon.",
    },
    {
        "id": "infoAndFooter",
        "pageKey": None,
        "selectors": [
            ".st-key-globalFooterBar",
            "header[data-testid='stHeader'] [data-testid='stTopNavSection']",
        ],
        "title": "Info, Bug Reports & Re-Opening This Guide",
        "body": (
            "Check Info up top (or down here in the footer) anytime for Server Status, About & Credits, "
            "Disclaimer & T&Cs, and a Report a Bug link straight to GitHub. If you dismiss the floating "
            "Quick Guide pill, you can always re-open this tour right here from the footer!"
        ),
        "note": "",
    },
]


quickGuideOverlayJS = r"""
export default function(component) {
    const { data, setTriggerValue } = component;
    if (!data) return;

    const rootID = "t76-quick-guide-root";
    const styleID = "t76-quick-guide-styles";

    // Inject scoped styles once on document.head using active --m76-* theme tokens
    if (!document.getElementById(styleID)) {
        const stEl = document.createElement("style");
        stEl.id = styleID;
        stEl.textContent = `
            #t76-quick-guide-pill-wrap {
                position: fixed;
                bottom: 1.25rem;
                right: 1.4rem;
                z-index: 980;
                font-family: inherit;
            }
            @media (max-width: 768px) {
                #t76-quick-guide-pill-wrap {
                    left: 50%;
                    right: auto;
                    bottom: 0.85rem;
                    transform: translateX(-50%);
                }
            }
            .t76-guide-pill {
                display: inline-flex;
                align-items: center;
                border-radius: 999px;
                overflow: hidden;
                background: linear-gradient(180deg, var(--m76-surface-alt, #192634) 0%, var(--m76-surface, #141e29) 100%);
                border: 1px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.52), 0 0 14px var(--m76-accent-glow, rgba(242, 193, 78, 0.24));
                color: var(--m76-text, #e6edf3);
                font-size: 0.86rem;
                font-weight: 700;
                line-height: 1;
                transition: transform 0.14s ease, box-shadow 0.16s ease;
            }
            .t76-guide-pill:hover {
                transform: translateY(-1px);
                box-shadow: 0 12px 32px rgba(0, 0, 0, 0.62), 0 0 18px var(--m76-accent-glow, rgba(242, 193, 78, 0.36));
            }
            .t76-guide-pill-open {
                display: inline-flex;
                align-items: center;
                gap: 0.45rem;
                padding: 0.56rem 0.78rem 0.56rem 0.85rem;
                background: transparent;
                border: none;
                color: inherit;
                font: inherit;
                cursor: pointer;
                white-space: nowrap;
            }
            .t76-guide-pill-open:hover {
                color: var(--m76-accent-hover, #ffd166);
            }
            .t76-guide-pill-close {
                display: inline-flex;
                align-items: center;
                justify-content: center;
                padding: 0.56rem 0.72rem;
                background: transparent;
                border: none;
                border-left: 1px solid var(--m76-border, #243447);
                color: var(--m76-muted, #94a7bc);
                font-size: 0.82rem;
                font-weight: 700;
                cursor: pointer;
            }
            .t76-guide-pill-close:hover {
                color: var(--m76-text, #e6edf3);
                background: rgba(255, 255, 255, 0.08);
            }
            #t76-guide-click-shield {
                position: fixed;
                inset: 0;
                z-index: 99985;
                background: transparent;
            }
            #t76-guide-spotlight-ring {
                position: fixed;
                z-index: 99988;
                border-radius: 12px;
                border: 2px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 0 0 9999px rgba(5, 9, 15, 0.76), 0 0 24px var(--m76-accent-glow, rgba(242, 193, 78, 0.4));
                pointer-events: none;
                transition: top 0.24s cubic-bezier(0.22, 1, 0.36, 1),
                            left 0.24s cubic-bezier(0.22, 1, 0.36, 1),
                            width 0.24s cubic-bezier(0.22, 1, 0.36, 1),
                            height 0.24s cubic-bezier(0.22, 1, 0.36, 1);
            }
            #t76-guide-backdrop-fallback {
                position: fixed;
                inset: 0;
                z-index: 99987;
                background: rgba(5, 9, 15, 0.76);
            }
            #t76-guide-popover {
                position: fixed;
                z-index: 99995;
                width: min(23.5rem, calc(100vw - 1.5rem));
                border-radius: 14px;
                padding: 1rem 1.05rem 0.95rem 1.05rem;
                background: linear-gradient(180deg, var(--m76-dialog-top, #162230) 0%, var(--m76-dialog-bottom, #101924) 100%);
                border: 1px solid var(--m76-accent, #f2c14e);
                box-shadow: 0 20px 50px rgba(0, 0, 0, 0.68), 0 0 20px var(--m76-accent-glow, rgba(242, 193, 78, 0.16));
                color: var(--m76-text, #e6edf3);
                font-size: 0.87rem;
                line-height: 1.5;
                transition: top 0.24s cubic-bezier(0.22, 1, 0.36, 1),
                            left 0.24s cubic-bezier(0.22, 1, 0.36, 1);
            }
            .t76-guide-pop-hdr {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
                margin-bottom: 0.55rem;
            }
            .t76-guide-badge {
                display: inline-block;
                padding: 0.18rem 0.62rem;
                border-radius: 999px;
                background: var(--m76-accent-soft-bg, rgba(242, 193, 78, 0.14));
                border: 1px solid var(--m76-accent-soft-border, rgba(242, 193, 78, 0.42));
                color: var(--m76-accent, #f2c14e);
                font-size: 0.74rem;
                font-weight: 700;
                letter-spacing: 0.03em;
            }
            .t76-guide-x {
                background: transparent;
                border: none;
                color: var(--m76-muted, #94a7bc);
                font-size: 1rem;
                line-height: 1;
                cursor: pointer;
                padding: 0.15rem 0.3rem;
                border-radius: 6px;
            }
            .t76-guide-x:hover {
                color: var(--m76-text, #e6edf3);
                background: rgba(255, 255, 255, 0.08);
            }
            .t76-guide-title {
                margin: 0 0 0.4rem 0;
                font-size: 1.02rem;
                font-weight: 800;
                color: var(--m76-text, #e6edf3);
            }
            .t76-guide-body {
                margin: 0;
                color: var(--m76-text, #e6edf3);
                opacity: 0.92;
                font-size: 0.85rem;
            }
            .t76-guide-note {
                margin: 0.65rem 0 0 0;
                padding: 0.45rem 0.65rem;
                border-radius: 8px;
                background: rgba(78, 168, 222, 0.13);
                border: 1px solid rgba(78, 168, 222, 0.38);
                color: var(--m76-link, #7ac9ff);
                font-size: 0.77rem;
                line-height: 1.4;
            }
            .t76-guide-footer {
                display: flex;
                align-items: center;
                justify-content: space-between;
                gap: 0.5rem;
                margin-top: 0.85rem;
                padding-top: 0.68rem;
                border-top: 1px solid var(--m76-border, #243447);
            }
            .t76-guide-dots {
                display: inline-flex;
                align-items: center;
                gap: 0.32rem;
            }
            .t76-guide-dot {
                height: 0.38rem;
                width: 0.38rem;
                border-radius: 999px;
                background: var(--m76-border-hover, #3a5472);
                transition: all 0.2s ease;
            }
            .t76-guide-dot.active {
                width: 1.05rem;
                background: var(--m76-accent, #f2c14e);
            }
            .t76-guide-actions {
                display: inline-flex;
                align-items: center;
                gap: 0.42rem;
            }
            .t76-guide-btn-sec {
                padding: 0.36rem 0.68rem;
                border-radius: 8px;
                border: 1px solid var(--m76-border, #243447);
                background: var(--m76-surface, #141e29);
                color: var(--m76-text, #e6edf3);
                font-size: 0.8rem;
                font-weight: 600;
                cursor: pointer;
            }
            .t76-guide-btn-sec:hover:not(:disabled) {
                border-color: var(--m76-border-hover, #3a5472);
            }
            .t76-guide-btn-sec:disabled {
                opacity: 0.42;
                cursor: default;
            }
            .t76-guide-btn-pri {
                padding: 0.38rem 0.82rem;
                border-radius: 8px;
                border: 1px solid var(--m76-accent, #f2c14e);
                background: var(--m76-accent, #f2c14e);
                color: var(--m76-accent-ink, #0d141c);
                font-size: 0.8rem;
                font-weight: 800;
                cursor: pointer;
            }
            .t76-guide-btn-pri:hover {
                background: var(--m76-accent-hover, #ffd166);
            }
            /* Desktop & 2K readability scaling (matches site-wide >=1024px desktop scale) */
            @media (min-width: 1024px) {
                .t76-guide-pill {
                    font-size: 1.0rem;
                }
                .t76-guide-pill-open {
                    padding: 0.66rem 0.92rem 0.66rem 1.0rem;
                    gap: 0.52rem;
                }
                .t76-guide-pill-open svg {
                    width: 20px;
                    height: 20px;
                }
                .t76-guide-pill-close {
                    padding: 0.66rem 0.85rem;
                    font-size: 0.94rem;
                }
                #t76-guide-popover {
                    width: min(30.5rem, calc(100vw - 2rem));
                    padding: 1.25rem 1.35rem 1.15rem 1.35rem;
                }
                .t76-guide-badge {
                    font-size: 0.86rem;
                    padding: 0.22rem 0.72rem;
                }
                .t76-guide-x {
                    font-size: 1.18rem;
                }
                .t76-guide-title {
                    font-size: 1.24rem;
                    margin-bottom: 0.5rem;
                }
                .t76-guide-body {
                    font-size: 1.04rem;
                    line-height: 1.58;
                }
                .t76-guide-note {
                    font-size: 0.94rem;
                    padding: 0.58rem 0.8rem;
                    line-height: 1.48;
                }
                .t76-guide-footer {
                    margin-top: 1.05rem;
                    padding-top: 0.85rem;
                }
                .t76-guide-dot {
                    height: 0.46rem;
                    width: 0.46rem;
                }
                .t76-guide-dot.active {
                    width: 1.25rem;
                }
                .t76-guide-btn-sec,
                .t76-guide-btn-pri {
                    font-size: 0.95rem;
                    padding: 0.46rem 0.92rem;
                }
            }
        `;
        document.head.appendChild(stEl);
    }

    // Clear previous listeners/timers cleanly across reruns
    if (window.__t76GuideCleanup) {
        try { window.__t76GuideCleanup(); } catch (_err) {}
        window.__t76GuideCleanup = null;
    }

    let rootEl = document.getElementById(rootID);
    if (!rootEl) {
        rootEl = document.createElement("div");
        rootEl.id = rootID;
        document.body.appendChild(rootEl);
    }
    rootEl.innerHTML = "";

    function emitAction(actionName, extraStepIdx = null) {
        const nonce = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
        setTriggerValue("guideEvent", {
            nonce,
            action: actionName,
            stepIdx: extraStepIdx,
        });
    }

    // 1. Render Floating Pill if tour is not active and pill hasn't been dismissed
    if (!data.tourActive && data.showPill) {
        const pillWrap = document.createElement("div");
        pillWrap.id = "t76-quick-guide-pill-wrap";
        pillWrap.innerHTML = `
            <div class="t76-guide-pill">
                <button type="button" class="t76-guide-pill-open" id="t76BtnPillOpen">
                    ${data.guideIconSVG || ""}
                    <span>Quick Guide</span>
                </button>
                <button type="button" class="t76-guide-pill-close" id="t76BtnPillDismiss" title="Dismiss Quick Guide" aria-label="Dismiss Quick Guide">✕</button>
            </div>
        `;
        rootEl.appendChild(pillWrap);

        pillWrap.querySelector("#t76BtnPillOpen").onclick = () => emitAction("open", 0);
        pillWrap.querySelector("#t76BtnPillDismiss").onclick = () => emitAction("dismiss");
        return;
    }

    // 2. Render Active Spotlight Overlay + Tour Popover
    if (!data.tourActive || !data.step) {
        return;
    }

    const step = data.step;
    const stepIdx = Number(data.stepIdx || 0);
    const totalSteps = Number(data.totalSteps || 1);

    const clickShield = document.createElement("div");
    clickShield.id = "t76-guide-click-shield";
    rootEl.appendChild(clickShield);

    const fallbackBackdrop = document.createElement("div");
    fallbackBackdrop.id = "t76-guide-backdrop-fallback";
    fallbackBackdrop.style.display = "none";
    rootEl.appendChild(fallbackBackdrop);

    const ringEl = document.createElement("div");
    ringEl.id = "t76-guide-spotlight-ring";
    ringEl.style.display = "none";
    rootEl.appendChild(ringEl);

    const popEl = document.createElement("div");
    popEl.id = "t76-guide-popover";
    const dotsHTML = Array.from({ length: totalSteps }, (_, idx) =>
        `<span class="t76-guide-dot ${idx === stepIdx ? "active" : ""}"></span>`
    ).join("");

    const noteHTML = step.note
        ? `<p class="t76-guide-note" id="t76GuideNote"></p>`
        : "";

    popEl.innerHTML = `
        <div class="t76-guide-pop-hdr">
            <span class="t76-guide-badge">Step ${stepIdx + 1} of ${totalSteps}</span>
            <button type="button" class="t76-guide-x" id="t76GuideClose" title="Close Quick Guide" aria-label="Close">✕</button>
        </div>
        <h3 class="t76-guide-title" id="t76GuideTitle"></h3>
        <p class="t76-guide-body" id="t76GuideBody"></p>
        ${noteHTML}
        <div class="t76-guide-footer">
            <div class="t76-guide-dots">${dotsHTML}</div>
            <div class="t76-guide-actions">
                <button type="button" class="t76-guide-btn-sec" id="t76GuideBack" ${stepIdx === 0 ? "disabled" : ""}>← Back</button>
                <button type="button" class="t76-guide-btn-pri" id="t76GuideNext">${stepIdx === totalSteps - 1 ? "Done ✓" : "Next →"}</button>
            </div>
        </div>
    `;
    popEl.querySelector("#t76GuideTitle").textContent = step.title || "";
    popEl.querySelector("#t76GuideBody").textContent = step.body || "";
    if (step.note) {
        popEl.querySelector("#t76GuideNote").textContent = step.note;
    }
    rootEl.appendChild(popEl);

    popEl.querySelector("#t76GuideClose").onclick = () => emitAction("close");
    popEl.querySelector("#t76GuideBack").onclick = () => {
        if (stepIdx > 0) emitAction("step", stepIdx - 1);
    };
    popEl.querySelector("#t76GuideNext").onclick = () => {
        if (stepIdx < totalSteps - 1) emitAction("step", stepIdx + 1);
        else emitAction("finish");
    };

    const onKeyDown = (ev) => {
        if (ev.key === "Escape") emitAction("close");
    };
    window.addEventListener("keydown", onKeyDown);

    function findTargetElement() {
        const selectors = Array.isArray(step.selectors) ? step.selectors : [];
        for (const sel of selectors) {
            try {
                const candidate = document.querySelector(sel);
                if (candidate) {
                    const r = candidate.getBoundingClientRect();
                    if (r.width > 4 && r.height > 4) return candidate;
                }
            } catch (_err) {}
        }
        return null;
    }

    let didAutoScroll = false;

    function updatePosition() {
        const vw = window.innerWidth;
        const vh = window.innerHeight;
        const popRect = popEl.getBoundingClientRect();
        const popW = popRect.width || Math.min(376, vw - 24);
        const popH = popRect.height || 220;

        const targetEl = findTargetElement();
        if (!targetEl) {
            ringEl.style.display = "none";
            fallbackBackdrop.style.display = "block";
            popEl.style.top = `${Math.max(16, Math.round((vh - popH) / 2))}px`;
            popEl.style.left = `${Math.max(12, Math.round((vw - popW) / 2))}px`;
            return false;
        }

        const rect = targetEl.getBoundingClientRect();
        if (!didAutoScroll && (rect.top < 72 || rect.bottom > vh - 72)) {
            didAutoScroll = true;
            try {
                targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
            } catch (_err) {}
        }

        const pad = 7;
        const rTop = Math.max(8, rect.top - pad);
        const rLeft = Math.max(8, rect.left - pad);
        const rWidth = Math.min(vw - 16, rect.width + pad * 2);
        const rHeight = Math.min(vh * 0.56, rect.height + pad * 2);

        fallbackBackdrop.style.display = "none";
        ringEl.style.display = "block";
        ringEl.style.top = `${rTop}px`;
        ringEl.style.left = `${rLeft}px`;
        ringEl.style.width = `${rWidth}px`;
        ringEl.style.height = `${rHeight}px`;

        const spaceBelow = vh - (rTop + rHeight);
        const spaceAbove = rTop;
        let pTop;
        if (spaceBelow >= popH + 18) {
            pTop = rTop + rHeight + 14;
        } else if (spaceAbove >= popH + 18) {
            pTop = rTop - popH - 14;
        } else {
            pTop = Math.max(14, Math.min(vh - popH - 14, vh - popH - 18));
        }

        let pLeft = rLeft;
        if (pLeft + popW > vw - 12) {
            pLeft = vw - popW - 12;
        }
        pLeft = Math.max(12, pLeft);

        popEl.style.top = `${Math.round(pTop)}px`;
        popEl.style.left = `${Math.round(pLeft)}px`;
        return true;
    }

    // Retry briefly after page navigation while Streamlit finishes mounting widgets
    let attempts = 0;
    const retryTimer = window.setInterval(() => {
        attempts += 1;
        updatePosition();
        if (attempts >= 12) {
            window.clearInterval(retryTimer);
        }
    }, 130);

    const onViewportChange = () => updatePosition();
    window.addEventListener("resize", onViewportChange, { passive: true });
    window.addEventListener("scroll", onViewportChange, { passive: true });
    requestAnimationFrame(() => updatePosition());

    window.__t76GuideCleanup = () => {
        window.clearInterval(retryTimer);
        window.removeEventListener("keydown", onKeyDown);
        window.removeEventListener("resize", onViewportChange);
        window.removeEventListener("scroll", onViewportChange);
    };
}
"""

quickGuideOverlayComponent = st.components.v2.component(
    "terminal76_quick_guide",
    js=quickGuideOverlayJS,
)


def openQuickGuideTour(startStepIdx: int = 0) -> None:
    """Activates the cross-page Spotlight Quick Guide tour starting at startStepIdx."""
    safeIdx = max(0, min(len(quickGuideSteps) - 1, int(startStepIdx)))
    st.session_state["quickGuideActive"] = True
    st.session_state["quickGuideStepIdx"] = safeIdx
    targetPageKey = quickGuideSteps[safeIdx].get("pageKey")
    if targetPageKey:
        st.session_state["quickGuidePendingNavPageKey"] = targetPageKey
    st.rerun()


def handlePendingQuickGuideNavigation(currentURLPath: str, pageRegistry: dict) -> None:
    """
    Executes any one-shot cross-page switch requested by the Quick Guide's Next/Back buttons
    before pg.run() executes so the destination page renders cleanly with zero flicker.
    """
    pendingKey = st.session_state.pop("quickGuidePendingNavPageKey", None)
    if not pendingKey or pendingKey not in pageRegistry:
        return
    targetPage = pageRegistry[pendingKey]
    expectedPath = str(getattr(targetPage, "url_path", "") or "")
    if str(currentURLPath or "") != expectedPath:
        st.switch_page(targetPage)


def renderQuickGuideOverlay(
    currentPageURLPath: str,
    pageRegistry: dict,
    themeKey: str | None = None,
) -> None:
    """
    Mounts the floating Quick Guide pill & Spotlight Coachmark Tour inside a permanent
    container so every page gets the guide with zero sibling element-index shifts.
    """
    tourActive = bool(st.session_state.get("quickGuideActive", False))
    stepIdx = max(0, min(len(quickGuideSteps) - 1, int(st.session_state.get("quickGuideStepIdx", 0))))
    showPill = (not tourActive) and (not hasDismissedQuickGuide())

    stepPayload = quickGuideSteps[stepIdx] if tourActive else None
    payloadData = {
        "showPill": showPill,
        "tourActive": tourActive,
        "stepIdx": stepIdx,
        "totalSteps": len(quickGuideSteps),
        "step": stepPayload,
        "guideIconSVG": getIconSVG("guide", size=17, themeKey=themeKey) if showPill else "",
    }

    with st.container(key="t76QuickGuideSlot"):
        compRes = quickGuideOverlayComponent(
            data=payloadData,
            key="t76QuickGuideBridge",
            on_guideEvent_change=lambda: None,
        )

    eventVal = getattr(compRes, "guideEvent", None) if compRes else None
    if not isinstance(eventVal, dict):
        return
    eventNonce = str(eventVal.get("nonce") or "")
    if not eventNonce or eventNonce == st.session_state.get("quickGuideLastEventNonce"):
        return
    st.session_state["quickGuideLastEventNonce"] = eventNonce

    actionName = str(eventVal.get("action") or "")
    if actionName == "open":
        openQuickGuideTour(0)
    elif actionName in ("close", "finish"):
        st.session_state["quickGuideActive"] = False
        st.rerun()
    elif actionName == "step":
        rawNext = eventVal.get("stepIdx")
        nextIdx = max(0, min(len(quickGuideSteps) - 1, int(rawNext if rawNext is not None else 0)))
        st.session_state["quickGuideStepIdx"] = nextIdx
        st.session_state["quickGuideActive"] = True
        destPageKey = quickGuideSteps[nextIdx].get("pageKey")
        if destPageKey and destPageKey in pageRegistry:
            targetPage = pageRegistry[destPageKey]
            expectedPath = str(getattr(targetPage, "url_path", "") or "")
            if str(currentPageURLPath or "") != expectedPath:
                st.session_state["quickGuidePendingNavPageKey"] = destPageKey
        st.rerun()
    elif actionName == "dismiss":
        st.session_state["quickGuideActive"] = False
        if not hasAcknowledgedCookies():
            # Trigger the Essential Cookie Notice before saving the dismissal preference cookie
            st.session_state["pendingGuideDismissCookiePrompt"] = True
            st.rerun()
        else:
            dismissQuickGuide()
            st.toast("Quick Guide dismissed — re-open it anytime from the footer!")
            st.rerun()
