/**
 * Terminal76.trade — Cloudflare Edge Failover & Planned Maintenance Worker
 *
 * Runs at Cloudflare's edge (Free Tier: 100k requests/day, zero origin overhead):
 *   1. Automatic "Site Down" Failover: Catches 502/503/504/520-530 origin/tunnel
 *      errors (when the app or host is offline) and serves a branded Vault-Tec
 *      offline screen with a 30-second auto-retry timer.
 *   2. One-Switch Planned Maintenance Mode: Set MAINTENANCE_MODE="true" in the
 *      Cloudflare Worker's Variables & Secrets to display a branded maintenance
 *      page (works even when the origin server is powered off or migrating).
 *   3. Optional Admin Bypass: Set BYPASS_TOKEN as a Cloudflare Secret, then visit
 *      https://terminal76.trade/?m76_bypass=<TOKEN> to preview the live origin while
 *      visitors see the maintenance screen (?m76_bypass=clear to exit preview).
 *   4. Rich Social / Discord Embeds (OpenGraph) & Frame-0 Head Optimizations:
 *      Streams HTML navigations through Cloudflare's native HTMLRewriter to inject
 *      Vault-Tec Gold theme-color, clean <title>, og:* / twitter:* metadata, the
 *      visitor's active static theme stylesheet (<link rel="stylesheet">), and
 *      Leaflet CDN preconnect hints on map routes so layout dimensions apply at
 *      Frame 0 (reducing LCP & CLS).
 *   5. Edge & Browser Caching for Static Assets: Caches Streamlit's content-hashed
 *      /static/* bundles and versioned /app/static/* assets (theme CSS, Appalachia
 *      map WebP) at Cloudflare's edge so global visitors bypass the home Pi tunnel.
 *
 * Supported Cloudflare Worker Environment Variables (all optional):
 *   - MAINTENANCE_MODE    : "true" | "false" (default: "false")
 *   - MAINTENANCE_TITLE   : Custom heading during planned maintenance
 *   - MAINTENANCE_MESSAGE : Custom body text during planned maintenance
 *   - MAINTENANCE_ETA     : Optional ETA pill (e.g. "Back around 14:00 UTC")
 *   - BYPASS_TOKEN        : Optional secret token for admin live preview
 */

const originFailureStatuses = new Set([
  502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 530,
]);

const bypassCookieName = "m76_maint_bypass";
const bypassCookieMaxAge = 21600; // 6 hours
const themeCookieName = "terminal76_theme";
const defaultThemeKey = "vaultTec";

// Base dark background per selectable theme for zero white-flash before CSS finishes loading
const themeBaseBackgroundMap = {
  vaultTec: "#0d141c",
  pipBoy: "#07100a",
  wasteland: "#131110",
  seasonal: "#0c1726",
};

// Routes that mount the interactive Leaflet Appalachia map (benefit from early CDN preconnect)
const mapPreconnectRoutes = new Set(["/map", "/challenges", "/kitchen"]);

// Route-aware OpenGraph / Discord embed metadata (injected via Cloudflare HTMLRewriter)
const defaultSocialMeta = {
  title: "Terminal76.trade - Fallout 76 Market Terminal & Companion",
  description:
    "Free, ad-free Fallout 76 companion for PC, PlayStation & Xbox: 90-day market analytics, private My Stash & Trade Tracker (PC mod & OCR import), Daily/Weekly Challenges, interactive Appalachia Spawn Map, Builds Generator, Wasteland Kitchen, Nuke Codes, Minerva, Events & Atomic Shop.",
};

const routeSocialMetaMap = {
  "/stash": {
    title: "My Stash & Trade Tracker - Terminal76.trade",
    description:
      "Track your private Fallout 76 inventory across 3 accounts & 5 characters per platform. Import via PC mod export or Screenshot OCR (Beta), set Leaders/Caps asking prices, and generate 1-click Discord/Reddit WTS lists.",
  },
  "/minerva": {
    title: "Minerva's Emporium Tracker - Terminal76.trade",
    description:
      "Search every Fallout 76 Minerva plan, check Gold Bullion prices, and see the exact next sale dates and locations across her 24-list rotation.",
  },
  "/events": {
    title: "Fallout 76 Seasons & Community Events - Terminal76.trade",
    description:
      "Track the live Fallout 76 Season, active & upcoming Double XP / Scrip / Seasonal events with countdowns, and download .ics calendar reminders.",
  },
  "/atomic-shop": {
    title: "Fallout 76 Atomic Shop Deals & Schedule - Terminal76.trade",
    description:
      "Browse active Atomic Shop discounts, daily deals, featured bundles, and weekly schedules with countdowns.",
  },
  "/challenges": {
    title: "Daily & Weekly Challenges & Spawn Map - Terminal76.trade",
    description:
      "Track today's Fallout 76 Daily & Weekly S.C.O.R.E. Challenges with smart target detection, auto-resetting checklists, and an interactive Appalachia spawn map.",
  },
  "/map": {
    title: "Appalachia Interactive Spawn Map - Terminal76.trade",
    description:
      "Search curated Fallout 76 enemy spawns, collectibles, challenge items, scrap spots, flora, and named locations on an interactive Burning Springs map.",
  },
  "/builds": {
    title: "Fallout 76 Builds & Synergy Generator - Terminal76.trade",
    description:
      "Generate live 2026 Fallout 76 Human & Ghoul builds with exact 56-point S.P.E.C.I.A.L., 6 Legendary Perks, 1*-4* weapon & armor mods, BiS Power Armor rankings, mutations, and consumables.",
  },
  "/kitchen": {
    title: "Wasteland Kitchen & Buff Recipes - Terminal76.trade",
    description:
      "Plan Fallout 76 XP, AP Regen, Critical Damage, Carry Weight, and S.P.E.C.I.A.L. buff recipes with Herbivore/Carnivore scaling, multi-step crafting trees, total base ingredient counts, and clickable Appalachia spawn maps.",
  },
  "/status": {
    title: "Server & Feed Status - Terminal76.trade",
    description:
      "Live Terminal76.trade data feed health, Fallout 76 maintenance notices, and quick links to official Bethesda Server Status.",
  },
};

function resolveRequestThemeKey(request) {
  const rawCookieTheme = getCookieValue(request, themeCookieName).trim();
  if (Object.prototype.hasOwnProperty.call(themeBaseBackgroundMap, rawCookieTheme)) {
    return rawCookieTheme;
  }
  return defaultThemeKey;
}

function getStaticAssetCachePolicy(request, urlObj) {
  if (request.method !== "GET" && request.method !== "HEAD") {
    return null;
  }
  const pathLower = urlObj.pathname.toLowerCase();

  // Streamlit's Vite content-hashed core bundles (/static/js/*, /static/css/*, /static/media/*)
  if (pathLower.startsWith("/static/")) {
    if (pathLower.endsWith(".html") || pathLower.endsWith("/manifest.json")) {
      return null;
    }
    return {
      edgeTTL: 2592000, // 30 days at Cloudflare Edge
      browserCacheControl: "public, max-age=31536000, immutable",
    };
  }

  // App-served static assets (/app/static/themes/*.css, /app/static/map_assets/*.webp)
  if (pathLower.startsWith("/app/static/")) {
    const hasVersionParam = urlObj.searchParams.has("v");
    if (hasVersionParam) {
      return {
        edgeTTL: 2592000, // 30 days at Cloudflare Edge (cache-busted via ?v=<hash|mtime>)
        browserCacheControl: "public, max-age=31536000, immutable",
      };
    }
    // Unversioned Frame-0 theme stylesheet: short fresh window + long stale-while-revalidate
    return {
      edgeTTL: 600, // 10 min at Cloudflare Edge
      browserCacheControl: "public, max-age=300, stale-while-revalidate=86400",
    };
  }

  return null;
}

function enhanceHTMLResponse(originResponse, request) {
  const contentType = (originResponse.headers.get("Content-Type") || "").toLowerCase();
  if (!contentType.includes("text/html") || typeof HTMLRewriter === "undefined") {
    return originResponse;
  }

  const urlObj = new URL(request.url);
  const cleanPath = urlObj.pathname.replace(/\/+$/, "") || "/";
  const cleanPathLower = cleanPath.toLowerCase();
  const metaCfg = routeSocialMetaMap[cleanPathLower] || defaultSocialMeta;
  const canonicalURL = `https://terminal76.trade${cleanPath === "/" ? "/" : cleanPath}`;
  const safeTitle = escapeHTML(metaCfg.title);
  const safeDesc = escapeHTML(metaCfg.description);
  const safeURL = escapeHTML(canonicalURL);

  const activeThemeKey = resolveRequestThemeKey(request);
  const themeBgHex = themeBaseBackgroundMap[activeThemeKey] || themeBaseBackgroundMap.vaultTec;
  const mapPreconnectHTML = mapPreconnectRoutes.has(cleanPathLower)
    ? `\n  <link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin />`
    : "";

  // Preload active theme CSS right in <head> so header height, container padding, and dark
  // styling apply before Streamlit React paints (reducing CLS & white-flash on cold loads).
  const headAdditionsHTML =
    `\n  <meta name="description" content="${safeDesc}" />` +
    `\n  <meta name="theme-color" content="#f2c14e" />` +
    `\n  <meta property="og:type" content="website" />` +
    `\n  <meta property="og:site_name" content="Terminal76.trade" />` +
    `\n  <meta property="og:url" content="${safeURL}" />` +
    `\n  <meta property="og:title" content="${safeTitle}" />` +
    `\n  <meta property="og:description" content="${safeDesc}" />` +
    `\n  <meta name="twitter:card" content="summary" />` +
    `\n  <meta name="twitter:title" content="${safeTitle}" />` +
    `\n  <meta name="twitter:description" content="${safeDesc}" />` +
    mapPreconnectHTML +
    `\n  <style>html,body{background-color:${themeBgHex};}</style>` +
    `\n  <link rel="stylesheet" href="/app/static/themes/${activeThemeKey}.css" />\n`;

  return new HTMLRewriter()
    .on("title", {
      element(el) {
        el.setInnerContent(metaCfg.title);
      },
    })
    .on("head", {
      element(el) {
        el.append(headAdditionsHTML, { html: true });
      },
    })
    .transform(originResponse);
}

function escapeHTML(rawText) {
  return String(rawText ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function getCookieValue(request, cookieName) {
  const cookieHeader = request.headers.get("Cookie") || "";
  const pairs = cookieHeader.split(";");
  for (const pair of pairs) {
    const eqIdx = pair.indexOf("=");
    if (eqIdx === -1) continue;
    const key = pair.slice(0, eqIdx).trim();
    if (key === cookieName) {
      const rawVal = pair.slice(eqIdx + 1).trim();
      try {
        return decodeURIComponent(rawVal);
      } catch (_err) {
        return rawVal;
      }
    }
  }
  return "";
}

function isHTMLNavigation(request) {
  if (request.method !== "GET" && request.method !== "HEAD") {
    return false;
  }
  const urlObj = new URL(request.url);
  const pathLower = urlObj.pathname.toLowerCase();
  // Never replace internal Streamlit health/stream endpoints, sync APIs, or static assets with HTML
  if (
    pathLower.startsWith("/_stcore/") ||
    pathLower.startsWith("/api/") ||
    pathLower.startsWith("/static/") ||
    pathLower.startsWith("/app/static/") ||
    pathLower.startsWith("/media/") ||
    /\.(?:js|css|json|svg|png|jpg|jpeg|webp|ico|woff2?|map)$/.test(pathLower)
  ) {
    return false;
  }
  const acceptHeader = (request.headers.get("Accept") || "").toLowerCase();
  return acceptHeader.includes("text/html") || acceptHeader === "" || acceptHeader.includes("*/*");
}

function buildFallbackHTML({ mode, title, message, etaText, retrySeconds }) {
  const isPlanned = mode === "maintenance";
  const pillLabel = isPlanned ? "SCHEDULED MAINTENANCE" : "TERMINAL OFFLINE";
  const pillClass = isPlanned ? "pill-maint" : "pill-down";
  const safeTitle = escapeHTML(title);
  const safeMessage = escapeHTML(message);
  const etaBadgeHTML = etaText
    ? `<div class="eta-box"><span class="eta-label">Estimated Return</span><span class="eta-val">${escapeHTML(etaText)}</span></div>`
    : "";

  const autoRetryScript = retrySeconds > 0
    ? `<script>
        (function () {
          var remaining = ${Number(retrySeconds)};
          var timerEl = document.getElementById("retryTimer");
          var tick = setInterval(function () {
            remaining -= 1;
            if (remaining <= 0) {
              clearInterval(tick);
              if (timerEl) timerEl.textContent = "Reconnecting now...";
              window.location.reload();
              return;
            }
            if (timerEl) timerEl.textContent = "Auto-retrying in " + remaining + "s...";
          }, 1000);
        })();
      </script>`
    : "";

  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="robots" content="noindex, nofollow" />
  <title>${safeTitle} - Terminal76.trade</title>
  <style>
    :root {
      --bg: #0d141c;
      --surface-top: rgba(20, 30, 41, 0.96);
      --surface-bot: rgba(15, 24, 34, 0.96);
      --border: #243447;
      --text: #e6edf3;
      --muted: #94a7bc;
      --gold: #f2c14e;
      --gold-ink: #0d141c;
      --blue: #4ea8de;
      --red: #f87171;
      --green: #38d975;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 1.25rem;
      background-color: var(--bg);
      background-image:
        radial-gradient(circle at 22% 10%, rgba(78, 168, 222, 0.13), transparent 46%),
        radial-gradient(circle at 82% 88%, rgba(242, 193, 78, 0.08), transparent 44%),
        linear-gradient(rgba(78, 168, 222, 0.045) 1px, transparent 1px),
        linear-gradient(90deg, rgba(78, 168, 222, 0.045) 1px, transparent 1px);
      background-size: 100% 100%, 100% 100%, 28px 28px, 28px 28px;
      color: var(--text);
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      -webkit-font-smoothing: antialiased;
    }
    .card {
      width: 100%;
      max-width: 560px;
      background: linear-gradient(180deg, var(--surface-top), var(--surface-bot));
      border: 1px solid var(--border);
      border-top: 3px solid ${isPlanned ? "var(--gold)" : "var(--red)"};
      border-radius: 16px;
      padding: 2rem 1.85rem 1.75rem;
      box-shadow: 0 18px 48px rgba(0, 0, 0, 0.48);
    }
    .brand {
      display: flex;
      align-items: center;
      justify-content: center;
      margin-bottom: 1.4rem;
    }
    .brand svg {
      height: 36px;
      width: auto;
      max-width: 100%;
    }
    .pill-wrap {
      display: flex;
      justify-content: center;
      margin-bottom: 0.9rem;
    }
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 0.45rem;
      padding: 0.3rem 0.85rem;
      border-radius: 999px;
      font-size: 0.76rem;
      font-weight: 700;
      letter-spacing: 0.07em;
      text-transform: uppercase;
    }
    .pill-maint {
      background: rgba(242, 193, 78, 0.14);
      border: 1px solid rgba(242, 193, 78, 0.45);
      color: var(--gold);
    }
    .pill-down {
      background: rgba(239, 68, 68, 0.16);
      border: 1px solid rgba(248, 113, 113, 0.5);
      color: #fca5a5;
    }
    .dot {
      width: 8px;
      height: 8px;
      border-radius: 999px;
      background: currentColor;
      box-shadow: 0 0 8px currentColor;
    }
    h1 {
      margin: 0 0 0.65rem;
      text-align: center;
      font-size: 1.55rem;
      line-height: 1.25;
      letter-spacing: -0.02em;
      color: #ffffff;
    }
    p.desc {
      margin: 0 auto 1.25rem;
      text-align: center;
      font-size: 0.96rem;
      line-height: 1.55;
      color: var(--muted);
      max-width: 46ch;
    }
    .eta-box {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 0.75rem;
      padding: 0.65rem 0.95rem;
      margin-bottom: 1.25rem;
      border-radius: 10px;
      background: rgba(242, 193, 78, 0.08);
      border: 1px solid rgba(242, 193, 78, 0.28);
      font-size: 0.88rem;
    }
    .eta-label {
      color: var(--muted);
      font-weight: 600;
    }
    .eta-val {
      color: var(--gold);
      font-weight: 700;
    }
    .actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 0.65rem;
      margin-bottom: 1rem;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 0.4rem;
      padding: 0.62rem 1.2rem;
      border-radius: 10px;
      font-size: 0.9rem;
      font-weight: 700;
      text-decoration: none;
      cursor: pointer;
      border: 1px solid transparent;
      transition: transform 0.12s ease, opacity 0.15s ease, border-color 0.15s ease;
    }
    .btn:active { transform: scale(0.98); }
    .btn-primary {
      background: var(--gold);
      color: var(--gold-ink);
    }
    .btn-primary:hover { opacity: 0.92; }
    .btn-secondary {
      background: rgba(255, 255, 255, 0.04);
      border-color: var(--border);
      color: var(--text);
    }
    .btn-secondary:hover { border-color: var(--gold); }
    .retry-note {
      text-align: center;
      font-size: 0.82rem;
      color: var(--muted);
      min-height: 1.2em;
      margin-bottom: 1.15rem;
    }
    .footer {
      border-top: 1px solid var(--border);
      padding-top: 0.95rem;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 0.5rem;
      font-size: 0.78rem;
      color: var(--muted);
    }
    .footer a {
      color: #6ec1f7;
      text-decoration: none;
    }
    .footer a:hover { text-decoration: underline; }
    @media (max-width: 480px) {
      .card { padding: 1.5rem 1.2rem 1.35rem; }
      h1 { font-size: 1.3rem; }
      .eta-box { flex-direction: column; align-items: flex-start; gap: 0.2rem; }
      .btn { width: 100%; }
      .footer { justify-content: center; text-align: center; }
    }
  </style>
</head>
<body>
  <main class="card" role="main">
    <div class="brand">
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 532 56" role="img" aria-label="Terminal76.trade">
        <defs>
          <linearGradient id="vaultGold" x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stop-color="#ffd56b"/>
            <stop offset="100%" stop-color="#e5a935"/>
          </linearGradient>
        </defs>
        <g transform="translate(28, 28)">
          <g fill="url(#vaultGold)">
            <rect x="-4.5" y="-24" width="9" height="8" rx="1.8"/>
            <rect x="-4.5" y="16" width="9" height="8" rx="1.8"/>
            <rect x="-24" y="-4.5" width="8" height="9" rx="1.8"/>
            <rect x="16" y="-4.5" width="8" height="9" rx="1.8"/>
            <rect x="-4.5" y="-24" width="9" height="8" rx="1.8" transform="rotate(45)"/>
            <rect x="-4.5" y="16" width="9" height="8" rx="1.8" transform="rotate(45)"/>
            <rect x="-24" y="-4.5" width="8" height="9" rx="1.8" transform="rotate(45)"/>
            <rect x="16" y="-4.5" width="8" height="9" rx="1.8" transform="rotate(45)"/>
          </g>
          <circle cx="0" cy="0" r="18.5" fill="url(#vaultGold)"/>
          <circle cx="0" cy="0" r="13.5" fill="#0d141c"/>
          <polyline points="-8,6 -2.5,0.5 1.5,4 8,-5" fill="none" stroke="#f2c14e" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>
          <polyline points="3.5,-5.2 8.2,-5.2 8.2,-0.5" fill="none" stroke="#f2c14e" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
        </g>
        <text x="64" y="48.5" font-family="system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif" font-size="56" font-weight="800" letter-spacing="-1.2">
          <tspan fill="#eef4fa">Terminal</tspan><tspan fill="#f2c14e">76</tspan><tspan fill="#9fb5cc" font-weight="600">.trade</tspan>
        </text>
      </svg>
    </div>

    <div class="pill-wrap">
      <span class="pill ${pillClass}"><span class="dot"></span>${pillLabel}</span>
    </div>

    <h1>${safeTitle}</h1>
    <p class="desc">${safeMessage}</p>
    ${etaBadgeHTML}

    <div class="actions">
      <button type="button" class="btn btn-primary" onclick="window.location.reload()">
        Retry Connection
      </button>
      <a class="btn btn-secondary" href="https://status.bethesda.net/en" target="_blank" rel="noopener noreferrer">
        Bethesda Status &#8599;
      </a>
    </div>

    <div id="retryTimer" class="retry-note">
      ${retrySeconds > 0 ? `Auto-retrying in ${Number(retrySeconds)}s...` : "Please check back again shortly."}
    </div>

    <div class="footer">
      <span>Unofficial Fallout 76 Community Terminal</span>
      <span>
        <a href="https://github.com/chipnstein/chips-fo76-market-terminal" target="_blank" rel="noopener noreferrer">GitHub</a>
        &nbsp;&bull;&nbsp;
        <a href="https://github.com/chipnstein/chips-fo76-market-terminal/issues" target="_blank" rel="noopener noreferrer">Report an Issue</a>
      </span>
    </div>
  </main>
  ${autoRetryScript}
</body>
</html>`;
}

function serveFallbackPage(options) {
  const retryAfterVal = options.mode === "maintenance" ? "1800" : "30";
  return new Response(buildFallbackHTML(options), {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
      "Retry-After": retryAfterVal,
      "X-Robots-Tag": "noindex, nofollow",
    },
  });
}

export default {
  async fetch(request, env) {
    const urlObj = new URL(request.url);
    const configuredBypass = String(env?.BYPASS_TOKEN || "").trim();
    const isMaintenanceMode =
      String(env?.MAINTENANCE_MODE || "false").trim().toLowerCase() === "true";

    // Optional Admin preview bypass (?m76_bypass=<SECRET> or ?m76_bypass=clear)
    const bypassParam = urlObj.searchParams.get("m76_bypass");
    if (bypassParam !== null) {
      urlObj.searchParams.delete("m76_bypass");
      if (bypassParam === "clear") {
        return new Response(null, {
          status: 302,
          headers: {
            Location: urlObj.toString(),
            "Set-Cookie": `${bypassCookieName}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax`,
          },
        });
      }
      if (configuredBypass && bypassParam === configuredBypass) {
        return new Response(null, {
          status: 302,
          headers: {
            Location: urlObj.toString(),
            "Set-Cookie": `${bypassCookieName}=${encodeURIComponent(configuredBypass)}; Path=/; Max-Age=${bypassCookieMaxAge}; HttpOnly; Secure; SameSite=Lax`,
          },
        });
      }
    }

    const hasValidBypass = Boolean(
      configuredBypass && getCookieValue(request, bypassCookieName) === configuredBypass
    );
    const isWebSocket = (request.headers.get("Upgrade") || "").toLowerCase() === "websocket";

    // 1. Planned Maintenance Mode (runs purely at Cloudflare's edge — origin can be powered off)
    if (isMaintenanceMode && !hasValidBypass) {
      if (isWebSocket || !isHTMLNavigation(request)) {
        return new Response("Terminal76.trade is currently undergoing scheduled maintenance.", {
          status: 503,
          headers: {
            "Content-Type": "text/plain; charset=utf-8",
            "Cache-Control": "no-store",
            "Retry-After": "1800",
          },
        });
      }
      return serveFallbackPage({
        mode: "maintenance",
        title: String(env?.MAINTENANCE_TITLE || "").trim() || "Scheduled Maintenance in Progress",
        message:
          String(env?.MAINTENANCE_MESSAGE || "").trim() ||
          "Terminal76.trade is temporarily offline for planned updates or host maintenance. All trade history and listings are safe; we'll be right back online shortly!",
        etaText: String(env?.MAINTENANCE_ETA || "").trim(),
        retrySeconds: 0,
      });
    }

    // 2. WebSocket passthrough (Streamlit /_stcore/stream) — zero buffering overhead
    if (isWebSocket) {
      return fetch(request);
    }

    // 3. Static asset edge caching (/static/* and /app/static/*) to offload the Pi tunnel
    const staticCachePolicy = getStaticAssetCachePolicy(request, urlObj);
    if (staticCachePolicy) {
      try {
        const assetResp = await fetch(request, {
          cf: {
            cacheEverything: true,
            cacheTtlByStatus: {
              "200-299": staticCachePolicy.edgeTTL,
              "404": 60,
              "500-599": 0,
            },
          },
        });
        if (!assetResp.ok) {
          return assetResp;
        }
        const cachedHeaders = new Headers(assetResp.headers);
        cachedHeaders.set("Cache-Control", staticCachePolicy.browserCacheControl);
        return new Response(assetResp.body, {
          status: assetResp.status,
          statusText: assetResp.statusText,
          headers: cachedHeaders,
        });
      } catch (_err) {
        return new Response("Static asset temporarily unreachable.", {
          status: 503,
          headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
        });
      }
    }

    // 4. Normal origin proxy with automatic "Site Down" failover on 502/503/504/520-530
    try {
      const originResponse = await fetch(request);
      if (originFailureStatuses.has(originResponse.status) && isHTMLNavigation(request)) {
        return serveFallbackPage({
          mode: "down",
          title: "Vault-Tec Terminal Temporarily Offline",
          message:
            "We couldn't reach the Terminal76.trade server right now; it may be restarting or experiencing a brief hiccup. This page will automatically retry your connection.",
          etaText: "",
          retrySeconds: 30,
        });
      }
      if (originResponse.ok && isHTMLNavigation(request)) {
        return enhanceHTMLResponse(originResponse, request);
      }
      return originResponse;
    } catch (_err) {
      if (!isHTMLNavigation(request)) {
        return new Response("Origin temporarily unreachable.", {
          status: 503,
          headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
        });
      }
      return serveFallbackPage({
        mode: "down",
        title: "Vault-Tec Terminal Temporarily Offline",
        message:
          "We couldn't reach the Terminal76.trade server right now; it may be restarting or experiencing a brief hiccup. This page will automatically retry your connection.",
        etaText: "",
        retrySeconds: 30,
      });
    }
  },
};
