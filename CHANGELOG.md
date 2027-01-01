# Changelog

All notable changes to **Terminal76.trade** (`terminal76.trade`) are documented here.

## [1.14.2] - 2027-01-01

### Added
- **Admin-Only Site Alerts / Known Issues Banner (`utils/site_alert.py`, `dashboard/layout.py`, `dashboard/theme.py`, `dashboard/views/moderation.py`):**
  - Added an Admin-only **Site Alerts** tab inside **Moderation Console** (`isAdmin` only, hidden from regular Moderators) storing alerts atomically in gitignored `data/site_alert.json` (`<1 ms` reads) with 3 severity styles (**Warning / Yellow**, **Important / Orange**, **Critical / Red**), optional **All pages** or **Selected pages** targeting, optional title, multi-line message, live visitor preview, Audit Log tracking (`ALERT_SET` / `ALERT_CLEAR`), and silent auto-clear scheduling (`Manual`, `Hours`, `Days`, or browser-local `Specific date & time`, with zero countdown or expiry shown publicly).
  - Renders right below the top nav bar and above Nuke Codes / Minerva when active, and renders nothing at all (zero layout space) when inactive or auto-expired.
- **Style B Satellite Map Layer (`scripts/build_satellite_map.py`, `/map`, `/challenges`, `/kitchen`):**
  - Added an alignment & WebP export script (`scripts/build_satellite_map.py`) that resamples clean-room top-down `fo76utils` (MIT) Fallout 76 worldspace renders into the exact 4096x4096 Burning Springs calibration frame (`scaleX = 0.00708`, `scaleY = -0.00728`), unlocking the lazy-loaded **Style A: Classic | Style B: Satellite** toggle across `/map`, `/challenges`, and `/kitchen` with pinpoint marker alignment across Appalachia, Skyline Valley, and Burning Springs.

### Changed
- **Page Load Speed, Core Web Vitals (LCP/CLS) & Edge Caching Optimizations:**
  - **Eliminated Blocking External Fetches on Page Load (`dashboard/layout.py`, `dashboard/views/atomic_shop.py`, `dashboard/views/events.py`):** Switched Nuke Codes, Atomic Shop, and Seasons & Community Events page loaders to read cron-synced local JSON caches (`<1 ms`) keyed by file `mtime`, falling back to a live network fetch only when a cache file does not exist.
  - **Cached DB Handles & Trading Analytics (`dashboard/auth.py`, `dashboard/views/trading.py`):** Cached SQLite DB managers (`DatabaseManager`, `ArchiveDB`, `ListingsDB`) via `@st.cache_resource` so schema checks run once per process, raised deprecated native-listing cache TTL from `5 s` to `3600 s`, and cached combined platform datasets plus filtered KPI / Market Summary / Daily Median Trend aggregations (`computeTradingAnalyticsBundle`) for `<2 ms` warm loads.
  - **Static Theme CSS Delivery & Overlay Ordering (`dashboard/theme.py`, `dashboard/app.py`, `.gitignore`):** Generated hash-versioned static stylesheets (`dashboard/static/themes/*.css`, gitignored and written only when contents change) served via Streamlit's zero-height `st.html()` event container instead of streaming ~88.5 KB of inline CSS over WebSocket on every rerun, added `.stApp::after` reset rules for smooth switching off Pip-Boy CRT, and moved fixed top-nav overlays below `pg.run()` to eliminate empty top flex containers.
  - **Cloudflare Edge Caching & Frame-0 Head Hints (`infra/cloudflare-failover-worker.js`):** Added Cloudflare edge + immutable browser caching for `/static/*` bundles and `?v=`-versioned `/app/static/*` assets (theme CSS and Appalachia map WebP), injected each visitor's active theme stylesheet and base dark background into `<head>` at Frame 0, and added `cdn.jsdelivr.net` preconnect hints on map routes (`/map`, `/challenges`, `/kitchen`).
  - **Map Height Reservation & Reduced Challenges Reruns (`dashboard/map_component.py`, `dashboard/views/challenges.py`):** Reserved explicit pixel `height` on the Leaflet map component wrapper so page content never jumps while Leaflet loads, skipped unnecessary `localStorage` hydration reruns when no active-cycle ticks exist, and removed a redundant `st.rerun()` during checklist hydration.
  - Bumped Global Footer version to `v1.14.2`.

### Fixed
- **Multi-Language Lifetime Challenge Catalog Isolation (`database/personal_challenges_db.py`):**
  - Replaced the single global `challenge_catalog` write target with a locale-partitioned `challenge_catalog_localized` table (`PRIMARY KEY (locale_code, challenge_id)`) plus automatic pure-Python client-language detection (`detectSnapshotLocale` covering `en`, `es`, `de`, `fr`, `it`, `pt`, `pl`, `ru`, `ja`, `ko`, `zh`, and safe fallback) so non-English Fallout 76 players importing `Terminal76_Challenges.json` keep their own language without overwriting challenge titles for English or other-language users (preserving legacy `challenge_catalog` as a non-destructive read fallback).

## [1.14.1] - 2027-01-01

### Added
- **Browser-Local 24-Hour Timezone Display (`utils/timezone_helper.py`):**
  - Added a lightweight stdlib (`zoneinfo`) helper resolving each visitor's local timezone via Streamlit's `st.context.timezone` (with automatic `st.context.timezone_offset` and `UTC` fallbacks) while keeping all server caches and SQLite/JSON storage strictly in UTC.
  - Updated all user-facing game reset windows, schedules, and timestamps across the Global Header (`dashboard/layout.py`), Minerva Tracker (`dashboard/views/minerva.py`), Seasons & Events (`dashboard/views/events.py`), Atomic Shop (`dashboard/views/atomic_shop.py`), Daily/Weekly & Lifetime Challenges (`dashboard/views/challenges.py`, `dashboard/views/lifetime_challenges_panel.py`), Server Status (`dashboard/views/status.py`), Moderation Console (`dashboard/views/moderation.py`), and My Stash Trade History (`dashboard/views/stash.py`) to render cleanly in each visitor's local 24-hour clock (including DST shifts and cross-day Asia/Oceania schedules).

### Changed
- **Lifetime Challenges Performance & Polish (`utils/lifetime_challenge_helper.py`, `utils/challenge_detector.py`, `dashboard/views/lifetime_challenges_panel.py`):**
  - Pre-indexed the 463 Appalachia POIs, added fast substring pre-checks before word-boundary regexes, replaced repeated SQLite lookups with in-memory lookups, and added lightweight in-memory memoization (cutting repeat load times on Raspberry Pi 4 from ~60s+ to `<5 ms`).
  - Aligned the **Earnable Atoms Left** KPI card height with sibling metrics and linked the published Nexus Mods page for **Terminal76 Lifetime Challenge Exporter** (`mods/4740`).
  - Bumped Global Footer version to `v1.14.1`.

## [1.14.0] - 2027-01-01

### Added
- **Lifetime Challenges Tracker & PC xScal Companion Integration (`/challenges`, `dashboard/views/lifetime_challenges_panel.py`, `database/personal_challenges_db.py`, `utils/challenge_storage.py`, `utils/lifetime_challenge_helper.py`):**
  - Added a top-level mode switcher inside `/challenges` (`Daily & Weekly (S.C.O.R.E.)` | `Lifetime Tracker (xScal Import)`) supporting `Terminal76_Challenges.json` exports from the signed patch-proof PC xScal plugin (**Terminal76 Challenge Exporter**) across all 9 permanent categories (`Character`, `Survival`, `Combat`, `Social`, `Pets`, `Appalachia`, `Fishing`, `Burning Springs`, and `Skyline Valley`), excluding Daily, Weekly, and repeatable `"Level up 5 more times!"`.
  - Implemented dual persistence matching **My Stash**: 100% browser-local Guest Mode (`localStorage`, with JSON Backup/Restore and 1-click guest-to-account migration) and optional Discord-linked private cloud sync in an isolated SQLite database (`data/personal_challenges.db`).
  - Built a compact shared-catalog + `zlib`-compressed per-user delta storage engine in `database/personal_challenges_db.py` (storing static Bethesda challenge metadata once in `challenge_catalog` and only per-player completion/partial-progress deltas + workbench scans in `progress_blob`, cutting storage by **~30x** with 100% lossless round-trip fidelity).
  - Added remaining **Atoms** and **Pioneer Scout Badges** KPIs, Category / Status / Reward filters, debounced live search, persistent expandable sub-challenge checklists with manual tick-offs between exports, pins, personal notes, actionable completion steps, direct `fallout.wiki` links, and 1-click **Show on Map** pins across 463 POIs and 226 creature/resource spawn groups.
- **Missing Weapon & Armor Plans Workbench Gap Resolver (`utils/plan_gap_helper.py`):**
  - Compares known craftables captured passively from Weapons & Armor Workbenches (`workbench_recipes` in `Terminal76_Challenges.json`) against curated base Weapon and Armor plan catalogs inside the **Learn Weapon Plans** and **Learn Armor Plans** cards, enriched with live Minerva Gold Bullion list numbers & discounted prices (`data/minerva_lists.json`), NPC vendor hints, `fallout.wiki` links, and honest unscanned-category tracking to avoid false-positive misses.
- **Local-Timezone New Year's Day Celebration Burst (`dashboard/new_year_effect.py`, `dashboard/layout.py`):**
  - Added a lightweight, zero-dependency, non-blocking `<canvas>` Vault-Tec confetti burst + greeting pill active strictly on each visitor's local Jan 1 (`00:00` to `23:59`, once per session, `prefers-reduced-motion` aware, zero JS mounted outside Dec 31 to Jan 2 UTC).

### Changed
- **Atomic Shop Daily Freebies (`utils/atomic_freebies.py`):** Added `Nuka-Cola Twist` to `dailyUtilityPresets`.
- **OAuth Return Routing & Page Guide (`dashboard/auth.py`, `dashboard/app.py`, `dashboard/quick_guide.py`):** Added `"challenges"` as a post-Discord-login return target landing directly on the Lifetime Tracker tab, and added a 3rd spotlight step to the `/challenges` Page Guide.
- **Privacy Copy & Version Bump (`dashboard/views/disclaimer.py`, `dashboard/layout.py`, `README.md`):** Documented Lifetime Challenges local/cloud persistence and bumped Global Footer version to `v1.14.0`.

## [1.13.1] - 2026-12-25

### Added
- **Atomic Shop Daily & Bonus Freebies Tracking (`utils/atomic_freebies.py`, `dashboard/views/moderation.py`, `dashboard/views/atomic_shop.py`):**
  - Added a lightweight, zero-dependency state engine storing staff-reported daily utility freebies and optional bonus/weekly freebies atomically in gitignored `data/atomic_shop_freebies.json` (`<1ms` uncached reads, isolated from daily Bethesda syncs) with DST-safe `12:00 PM ET` daily auto-expiry and Tuesday weekly reset helpers.
  - Added a **Daily Freebies** tab in **Moderation Console** (accessible to Admins and Moderators) featuring 8 one-click daily utility presets, a full custom/multi-quantity form, an optional Bonus/Weekly Freebie form (picking from the active week's synced Atomic Shop list or custom entry + optional `http(s)` claim link), and full `FREEBIE_SET` / `FREEBIE_CLEAR` audit logging.
  - Surfaced **Today's Daily Freebie** (with graceful `NOT YET REPORTED` state after daily reset) and any active **Bonus / Weekly Freebie** right at the top of **Free & Discounted Right Now** on `/atomic-shop`.

### Changed
- **Per-Page Client-Side Page Guide (`dashboard/quick_guide.py`, `dashboard/app.py`, `dashboard/layout.py`, `dashboard/views/disclaimer.py`):**
  - Refactored the cross-page Quick Guide into a 100% client-side, per-page **Page Guide** covering all 9 main pages (`Trading`, `My Stash`, `Minerva`, `Events`, `Atomic Shop`, `Challenges`, `Appalachia Map`, `Builds Generator`, and `Wasteland Kitchen`) plus a fallback guide on Info and Moderation pages.
  - Eliminated cross-page switches and Streamlit server reruns while stepping (`Next`, `Back`, `Done`, `Esc`) for instant mobile responsiveness, added inner-container scroll, `ResizeObserver`, and `orientationchange` tracking with viewport clamping, and updated the floating pill and footer re-open button to **Page Guide** (preserving site-wide dismissal via `terminal76_guide_dismissed`).
- **Server Status & Public Copy Polish (`dashboard/views/status.py`, `dashboard/views/about.py`, `dashboard/views/disclaimer.py`, `infra/cloudflare-failover-worker.js`, `README.md`):**
  - Replaced the deprecated **Trade Listings & Archive** card on `/status` with a live **Item Catalog (Wiki + Game Dumps)** health card showing merged unique item counts and freshness in a balanced 5x2 grid.
  - Updated `/about`, `/disclaimer`, `README.md`, and the Cloudflare Worker root `/` OpenGraph description to reflect all `v1.13.0` features and data credits, and cleaned up merge conflict markers in `README.md`.
- **Cookie Policy Alignment (`dashboard/auth.py`):** Bumped `cookiePolicyVersion` to `"3"` to document `terminal76_guide_dismissed` and updated legacy cookie docstring references.

## [1.13.0] - 2026-12-20

### Added
- **Interactive Appalachia Map & Curated Spawn Finder (`/map`, `dashboard/map_component.py`, `dashboard/views/map_explorer.py`, `database/map_spawns_db.py`):**
  - Built a clean-room MIT Leaflet.js (`L.CRS.Simple`) interactive map viewer serving the 4096x4096 Burning Springs Appalachia Classic map (`collectors/sync_map_assets.py` via Fallout Wiki, CC BY-SA 3.0) with automatic Style B satellite toggle support.
  - Added an isolated curated SQLite spawn database (`collectors/sync_map_spawns.py` -> `data/appalachia_spawns.db`, ~1.9 MB, 226 curated spawn groups, 18,818 spatial clusters including 308 door-linked interiors, and 463 POIs), plus 12-hour Mappalachia release update alerts in `scripts/health_watchdog.py`.
  - Added **Top Farming Spots** click-to-zoom controls and direct **"View on Map"** deep-links from Minerva's Emporium (`/minerva`).
- **Daily & Weekly Challenges Tracker (`/challenges`, `collectors/sync_challenges.py`, `utils/challenge_detector.py`, `dashboard/views/challenges.py`):**
  - Added a multi-source challenge sync collector racing Lemmy (`snooptodd`) and Reddit (`u/sn00pt0dd` via Arctic Shift) with DST-safe `12:00 PM ET` reset windows, repeatable weekly filtering, and fast skip-if-current execution.
  - Added a pure-Python smart target detector that recognizes collect, kill, eat/consume, craft, scrap, and region challenges, turning targets into clickable buttons that highlight spawn pins live on an embedded Appalachia map.
  - Added auto-resetting browser `localStorage` checklists, a post-reset updating banner, and a Daily Ops summary strip.
- **Builds & Synergy Generator (BETA) (`/builds`, `database/builds_db.py`, `collectors/sync_builds_db.py`, `utils/build_generator.py`, `dashboard/views/builds.py`):**
  - Added an isolated live game-mechanics SQLite database (`data/builds_mechanics.db`, ~4.3 MB) combining `FWDekker/fo76-dumps` (4 compact tabular files with live ESM 1★-4★ mod backfill) and `fallout.wiki` MediaWiki API (CC BY-SA 3.0): 243 perks with live 2026 rank costs, 28 legendary perks, 244 legendary mods, 251 weapons, 24 armor & all 12 Power Armor sets (plus unique chests `Bulwark` & `Last Stand`), 3,466 functional normal mods, 19 mutations, and 757 consumables.
  - Added tracked Patch 72 live overrides (`data/builds_overrides.json`) and an **Admin: Live Overrides** editor tab inside `/builds` that survives future DB syncs.
  - Added a pure-Python deterministic synergy & 56-point S.P.E.C.I.A.L. + 6 Legendary Perk solver (`data/builds_synergy_rules.json`) supporting Human (Full/Low Health) and Ghoul (High-Feral / 0%-Feral Melee) rules, `General Well-Optimized` vs. `Min/Max` (`15+5=20` stat overflow), 1st/2nd/3rd BiS Armor & Power Armor rankings, Underarmor Styles & Linings, Backpack mods, Mutations, Consumables, Curator-aware Bobbleheads & Magazines, a top-bar **Generate Build** configurator, optional Veteran Examples, and a copyable Discord build sheet.
- **Wasteland Kitchen & Buff Recipe Planner (`/kitchen`, `database/kitchen_db.py`, `collectors/sync_kitchen_db.py`, `dashboard/views/kitchen.py`):**
  - Added an isolated SQLite recipe database (`data/kitchen_recipes.db`, ~176 KB) synced from live `FWDekker/fo76-dumps` (`ALCH`, `COBJ`, `GLOB`, and all 26 `cobj/cooking/*.json` curve tables) covering **159 craftable buff food & drink recipes** (43 featured meta) across 15 buff categories (Bonus XP, AP Regen, Max AP, Crit Damage, Melee/Weapon Damage, Carry Weight, Max HP, all 7 S.P.E.C.I.A.L. stats, and Resistances).
  - Added global **Herbivore / Carnivore / Base** + **Strange in Numbers (2.5x)** live buff scaling, a **Craft Qty** multiplier, visual multi-step recursive crafting trees (such as *Black-Eyed Susan's Soothin'* 5-step hybrid flower tree and *Company Tea*), flattened **Total Base Ingredients Shopping Lists**, clear **Event / C.A.M.P. Only** badges, and 1-click **Show on Map** pins linking 79 flora, scrap, world item, and creature meat sources directly to an embedded Appalachia spawn map with Top Farming Spots zoom buttons.
- **4 New Custom Fallout 76 Duotone SVGs (`dashboard/icons.py`, `dashboard/theme.py`):** Added `map` (Folded Appalachia Map + Target Pin), `challenges` (S.C.O.R.E. Star Crest), `builds` (Stacked S.P.E.C.I.A.L. Perk Card & Blueprint Gear), and `kitchen` (Vault-Tec Cooking Pot with Herbal Steam) across all 4 themes.

### Changed
- **Navigation & Mobile UX (`dashboard/layout.py`, `dashboard/theme.py`):** Upgraded the mobile sidebar trigger into a high-visibility `☰ Menu` pill and added a React-safe desktop top-nav `More ▾` auto-collapse overflow dropdown.
- **Status, Credits & Social Embeds (`dashboard/views/status.py`, `dashboard/views/about.py`, `infra/cloudflare-failover-worker.js`):** Added live operational health cards for Daily & Weekly Challenges, Appalachia Map & Spawn DB, Builds & Synergy Mechanics DB, and Wasteland Kitchen Recipes DB on `/status`; updated `/about` data credits and wired `DONATION_URL` for live Ko-fi support; added `/map`, `/challenges`, `/builds`, and `/kitchen` OpenGraph metadata to the Cloudflare Worker.
- **Public Copy Polish & Version Bump:** Replaced remaining publicly viewable em dashes with clean standard punctuation (`N/A` for missing values) and bumped Global Footer version to `v1.13.0`.

## [1.12.0] - 2026-12-13

### Added
- **My Stash & Trade Tracker (`/stash`, `database/personal_stash_db.py`, `utils/stash_storage.py`, `dashboard/views/stash.py`):**
  - Added a private personal inventory & trade ledger completely isolated from public Trading analytics (`data/personal_stash.db` for Discord cloud sync + Guest browser `localStorage` mode with JSON Export/Restore and one-click browser→account sync).
  - Supports **PC / PS / XB** platforms, **3 Game Accounts**, and up to **5 Character Tabs** per account (with inline top-right `✏️` rename buttons), read-only 90-day **Median / Max** market unit values, **Potential Value Totals** KPIs, and inline **My Price (`0–40,000`)** + single-click **`Leaders` / `Caps`** currency toggle.
  - Added **Trade Tracker** scoped by Platform + Account (`All Accounts` or Account 1–3) with linked Quick-Sell (atomically updates Inventory), CSV export, KPI totals, and opt-in completed r/Market76 Reddit trade auto-matching (via non-destructive `trades.author` capture).
  - Added selection-gated **1-Click Reddit / Discord WTS Export** (stripping private mule names, consolidating stacks across characters, formatting inline `- xxxL ea` / `- xxxc ea` prices, and using a clean `WTS` Discord title).
- **Import Hub (PC Mod File + Screenshot OCR, `utils/screenshot_ocr.py`):**
  - Wired **Invent-O-Matic-Stash** (`JSON` / `CSV` / `INI`) import with Merge/Sync modes, custom-name catalog resolver, and editable review table.
  - Added lightweight server-side **Tesseract + RapidFuzz Screenshot OCR** (5 MB/image, max 5 images/batch, concurrency-locked) with yellow highlight-bar auto-fix, multi-column stitched collage splitting, dual-panel 16:9 Left+Right scanning, 1★ legendary weapon/armor prefix stripping, star-eligible category guard, per-image crop preview, and **Text Block (6)** default tuned for console phone/TV photos.
- **Supplemental Game-File Catalog Sync (`collectors/sync_game_dumps.py`):**
  - Pulls the latest plain-text CSV/wiki release assets (~9 MB, zero 7zip or extra dependencies) from **FWDekker/fo76-dumps**, filters out dev/cut/NPC/Atomic Shop/untradeable records via Fallout 76 Editor IDs & Keywords, cleans up all temp downloads automatically, and writes missing real items (new 1★–4★ legendary mods, masks, armor limbs, plans) to `data/game_catalog_supplement.json` complementing `data/fandom_cache.json`.
- **Floating Dismissible Quick Guide & Cross-Page Spotlight Tour (`dashboard/quick_guide.py`, `dashboard/layout.py`, `dashboard/auth.py`):**
  - Added a floating **`Quick Guide | ✕`** pill (bottom-right on Desktop, centered bottom on Mobile) that follows page scroll across every page until dismissed.
  - Clicking **`Quick Guide`** launches a 9-step cross-page Spotlight Coachmark walkthrough highlighting live controls across the Global Header, Trading, My Stash (Inventory / Trade Tracker / Import), Minerva, Events, Atomic Shop, and Footer/Info.
  - Dismissing via **`✕`** surfaces the Essential Cookie Notice for unconsented visitors (persisting `terminal76_guide_dismissed=1`), with a permanent **`Quick Guide`** re-open button in the Global Footer.
- **5 New Custom Fallout 76 Duotone SVGs (`dashboard/icons.py`, `dashboard/theme.py`):**
  - Added `stashBox` (3D Vault-Tec Stash Crate), `tradeTracker` (Dual-Tube Nixie Counter), `stashImport` (Data Uplink Tray), `robcoTerminal` (Sloped RobCo Terminal), `prosnapOCR` (ProSnap Deluxe Camera + OCR Scan Corners), and `guide` (Vault-Tec Help Badge).
- **Collector Feed Freshness Watchdog (`scripts/health_watchdog.py`):** Added a 6-hour freshness check alerting if the Reddit trade feed stops ingesting new rows.

### Changed
- **Terminal76.trade Rebrand & Navigation Polish:** Rebranded site assets, cookies, and failover worker to **Terminal76.trade**, added `HIDE_LISTINGS_NAV=true` + **`Admin ▾`** dropdown grouping Admin tools, deferred Essential Cookie Notice until post-login, and updated Discord OAuth sign-in to stay in the same browser tab (`target="_self"`).
- **Debounced Live Search (`300ms`):** Upgraded all 11 item search inputs across Trading, My Stash, Minerva, Atomic Shop, Listing, Moderation, and Vendor Shop to filter live without pressing Enter.
- **Streamlit `1.67+` React Aria Compatibility (`dashboard/theme.py`):** Updated tab icon and color-coded `PC` / `PS` / `XB` platform highlight CSS rules for Streamlit `1.67`'s React Aria DOM (`[data-testid="stTab"]` and `[data-selected]`).
- Flushed collector stdout (`flush=True`) for real-time `systemd` logging and bumped Global Footer version to `v1.12.0`.

## [1.11.1] - 2026-12-09

### Added
- **Cloudflare Edge Failover & Planned Maintenance Worker (`infra/cloudflare-failover-worker.js`):**
  - Added a self-contained, WebSocket-safe Cloudflare Worker (zero external assets, inline `Market76.trade` SVG logo) that automatically catches origin/tunnel `502`/`503`/`504`/`520`–`530` failures and serves a branded Vault-Tec **"Terminal Temporarily Offline"** page with a 30-second auto-retry countdown instead of generic error screens.
  - Added one-switch **Planned Maintenance Mode** (`MAINTENANCE_MODE = "true"`, plus optional `MAINTENANCE_TITLE`, `MAINTENANCE_MESSAGE`, `MAINTENANCE_ETA`, and `BYPASS_TOKEN` admin preview cookie) serving SEO-safe `HTTP 503` + `Cache-Control: no-store` responses directly from Cloudflare's edge even when the origin host is offline or migrating.

## [1.11.0] - 2026-12-09

### Added
- **Server & Service Status Page (`Info ▾ → Server Status`, `dashboard/views/status.py`, `dashboard/app.py`):**
  - Displays live active/scheduled maintenance or outage notices alongside direct links to the official **Bethesda.net Status Portal** and **@BethesdaSupport**.
  - Added 6 live read-only **Market76.trade Feed Health** cards checking Market History Feed freshness, Trade Listings & Archive availability, Weekly Nuke Codes, Seasons & Community Events, Atomic Shop Schedule, and Minerva's Emporium Catalog.
  - Added the 18th custom duotone Fallout SVG (`status`, Fallout radio relay tower with broadcast waves) in `dashboard/icons.py` and wired it into `Info ▾` and mobile navigation.
- **Conditional Global Maintenance / Outage Banner (`utils/maintenance.py`, `dashboard/layout.py`, `dashboard/theme.py`):**
  - Reads local gitignored `data/maintenance.json` in `<1ms` and renders a themed site-wide banner (**Maintenance** amber, **Outage** crimson, or **System Notice** blue) right above the Global Header only when active or scheduled, with live countdowns, a direct `Bethesda Status ↗` link, and automatic expiry once `ends_at` passes.
- **Admin-Only In-App `Site Banner` Controls & CLI (`dashboard/views/moderation.py`, `scripts/set_maintenance.py`):**
  - Added an Admin-only **`Site Banner`** tab inside the Moderation Console with 1-click presets (**Tuesday Patch 10am–2pm ET**, **2-Hour Hotfix**, **Live Server Outage**), a custom notice scheduler, and **`✖ Clear Active Banner`**.
  - Added standalone CLI `scripts/set_maintenance.py` (`--status`, `--tuesday-patch`, `--on`, `--off`) for terminal/cron management.

### Changed
- Added `data/maintenance.json` to `.gitignore` and bumped Global Footer version to `v1.11.0`.

## [1.10.0] - 2026-12-09

### Added
- **Dedicated Atomic Shop Tracker (`/atomic-shop`, `dashboard/views/atomic_shop.py`, `collectors/sync_atomic_shop.py`):**
  - Added lightweight daily HTTP sync from Bethesda's official Monthly Atomic Shop Updates (`fallout.bethesda.net`) with automatic month-rollover fallback, Nuka Knights slug discovery, and atomic writes to gitignored `data/atomic_shop.json`.
  - Prioritizes **Free & Discounted Right Now** at the top: **Today's 50%-Off Daily Deal** spotlight + **Tomorrow's Deal** preview with live `12:00 PM ET` countdowns, **Monthly Free Claims** (Fallout 1st & Free Plushie), and active-week discounted offers, followed by **Featured Bundles**, the **7-Day Daily Deal Schedule**, and a **Full Month Preview & Searchable Schedule** with collapsible filters and direct links to `fallout.wiki`, Bethesda's official post, and Nuka Knights' in-game screenshot galleries.
  - Added the 17th custom duotone Fallout SVG (`shop`, glowing Atom nucleus with 3 tilted orbital rings) in `dashboard/icons.py` and wired it across top navigation, mobile drawer, 2K desktop scaling, and page headings.
- **Global Header Live & Upcoming Events Sub-Strip (`dashboard/layout.py`, `dashboard/theme.py`, `dashboard/app.py`):**
  - Added a slim hairline-separated Row 2 inside the Global Header reading local `data/seasons_calendar.json` in `<1ms` to highlight active Fallout 76 events (`Ends in ...`, up to 2 overlapping pills + `+N more` badge) or the next upcoming event (`Next: ... • Starts in ...`) on quiet days, paired with a right-aligned SPA **`View calendar →`** link (automatically hidden on `/events`).
- **Shared Telegram + SMTP Fallback Notifications (`utils/notifier.py`, `scripts/health_watchdog.py`, `dashboard/views/listing.py`):**
  - Built a zero-dependency shared notification dispatcher supporting **Telegram Bot API** (primary) with automatic **SMTP Email fallback** (`ALERT_CHANNEL_MODE=fallback` default, or `all` / `telegram` / `email`) and non-blocking background thread delivery (`dispatchNotificationAsync`).
  - Wired `scripts/health_watchdog.py` (`--test-alert` + `--test-email`) and added a one-time **New Fallout 76 Season** heads-up check comparing `data/seasons_calendar.json` against `seasonalThemeCatalog`.
  - Added instant, non-blocking **Moderation Queue** submission alerts whenever a listing is created or resubmitted in `PENDING_APPROVAL`.

### Changed
- **Trading Page Performance Overhaul (`dashboard/views/trading.py`, `dashboard/app.py`):**
  - Replaced per-group Python `groupby.transform(lambda s: s.quantile(...))` calls in `cleanTradingAnalyticsPrices()` with pre-filtered (`count >= 5`) native Cython `groupby.quantile()` + `join()`, speeding up Market Summary outlier cleaning by **219×–646×** with bit-for-bit identical output.
  - Replaced `lambda` `.map()` calls in `load_platform_data()` with direct dict `.map()` lookups.
  - Moved `renderTopNavThemeButton()` above `pg.run()` so the `Theme` navbar pill renders immediately alongside the Global Header.
- **Versioned Cookie Consent (`dashboard/auth.py`):** Introduced `cookiePolicyVersion = "2"` so returning visitors re-acknowledge once whenever new functional cookies are added without losing their signed-in session.
- Updated **About & Credits** (`dashboard/views/about.py`) to credit Bethesda's Monthly Atomic Shop schedules and bumped Global Footer version to `v1.10.0`.

## [1.9.0] - 2026-12-07

### Added
- **Multi-Theme Switcher & Auto-Rotating Seasonal Theme Engine (`dashboard/theme.py`, `dashboard/icons.py`, `dashboard/auth.py`, `dashboard/layout.py`):**
  - Added cookie-persisted theme switching (`market76_theme`, 1-year functional cookie via native `st.components.v2` bridge; defaults to **Modern Vault-Tec** for first-time visitors).
  - Implemented **3 permanent base themes** (**Modern Vault-Tec**, **Classic Pip-Boy CRT** with pure-CSS CRT scanlines and phosphor-green logo tint, **Wasteland Industrial**) plus an **auto-rotating 4th Seasonal slot** (`seasonalThemeCatalog`, currently **Season 27: You Are S.P.E.C.I.A.L.**, preserving inactive prior seasons cleanly for future reuse).
  - Automatically recolors all **16 custom duotone Fallout SVGs** (including the new Vault-Tec palette dial icon) when switching themes.
  - Added a 2×2 **Choose Terminal Theme** modal accessible from a sleek top-right navbar pill on **Desktop** and cleanly inside the pull-out navigation drawer (`>>`) on **Mobile**.

### Changed
- Updated Essential Cookie Notice and **Disclaimer & T&Cs** to transparently document the `market76_theme` functional cookie.
- Aligned footer **About & Credits** and **Disclaimer & T&Cs** links flush-left with uniform icon spacing on both desktop and mobile.
- Bumped Global Footer version to `v1.9.0`.

## [1.8.2] - 2026-12-07

### Added
- **Server Health Watchdog (`scripts/health_watchdog.py`):** Lightweight cron-ready monitoring script (zero extra dependencies; uses Python stdlib `smtplib`) checking `systemd` services, Streamlit `/_stcore/health`, disk usage, available RAM, CPU temperature, optional hardware throttling flags, and nightly SQLite backup freshness. Sends anti-spam `[ALERT]` (6h cooldown) and `[RECOVERED]` emails via SMTP (with `--dry-run`, `--test-email`, and optional `HEALTHCHECKS_PING_URL` heartbeat).
- Added `data/watchdog_state.json` to `.gitignore`.

## [1.8.1] - 2026-12-07

### Changed
- **Live GitHub Bug Reporting & Open-Source Links (`dashboard/layout.py`, `dashboard/views/about.py`):** Replaced the Global Footer `Report a Bug *(coming soon)*` placeholder with a live clickable **Report a Bug** link to GitHub Issues (with optional `BUG_REPORT_URL` override), and wired live **Source Code**, **GitHub Issues**, and **Bethesda Seasons** credits on **About & Credits**.
- Bumped Global Footer version to `v1.8.1`.

## [1.8.0] - 2026-12-07

### Added
- **Theme-Proof Duotone Fallout SVG Icon Pack (`dashboard/icons.py`):** Replaced generic OS emojis across the site with 15 custom parameterized duotone SVGs (`iconPaletteRegistry`, ready to auto-recolor for future themes):
  - **Navigation & Page Titles:** Pip-Boy ECG Terminal (**Trading**), Leader Bobblehead (**Listing**), Stacked Gold Bullion (**Minerva**), Vault `76` Calendar (**Events**), Ogua Carapace Shield (**Moderation**), FO76 Plans Spiral Binder (**About & Credits**), Brotherhood of Steel Winged Gear-Sword (**Disclaimer & T&Cs**).
  - **Utilities & Controls:** Radiation Trefoil (**Nuke Codes** & Brand), Vault Citizen ID (**Profile**), Serrated Nuka Bottle Cap (**Donate**), Fallout Radroach (**Report a Bug**), and Overseer Gear-Star (**Admin** badge).
- **Color-Coded Platform Icons & Badges (`PC`, `PS`, `XB`):** Added custom duotone **PC** *(Cyan monitor)*, **PlayStation** *(Cobalt Blue controller)*, and **Xbox** *(Emerald Green X-sphere)* icons & colored pills (`buildPlatformPillHTML`) across **Trading**'s platform selector, **Listing** Active/Archived/Pending cards, and **Moderation** cards.

### Changed
- Attached custom SVG data-URIs via pure CSS `::before` rules in `dashboard/theme.py` for top-nav tabs, mobile sidebar menu, `Info` dropdown items, footer links, `Profile`, `Donate`, and Trading's platform segmented control (zero external image requests).
- Added desktop-only (`≥ 1024px`) readability scaling (~125% chrome for nav/header/footer, ~110–115% core content, `1760px` max-width for 2K monitors) while keeping mobile layouts untouched.
- Added **`✏️ Edit` (Edit & Resubmit)** and **`✖ Cancel`** actions on rejected listings (`resubmitRejectedListing` & `dismissRejectedListing`) so users can fix prices to publish immediately/re-queue for review or dismiss rejected cards cleanly.
- Bumped Global Footer version to `v1.8.0`.

## [1.7.0] - 2026-12-07

### Added
- **Three-Tier Price Integrity Engine (`utils/price_guard.py`):** Computes cached 90-day Tukey `1.5 × IQR`-cleaned market reference bounds (`median`, `safeMin`, `safeMax`, `sampleCount >= 5`) from `market_history.db` and verified `listings_archive.db` sales, validating both `Price Each` and effective bulk unit prices (`Price Lot / Qty`):
  - **Soft Warning (`> ±40%` from median inside Min/Max):** Displays an amber *"Are you sure?"* notice requiring explicit checkbox confirmation before posting.
  - **Hard Outlier (`< safeMin` or `> safeMax`):** Routes listings into `PENDING_APPROVAL` (completely isolated from public Active feeds and Trading analytics until approved), while letting posters view status, read moderator notes, or withdraw pending listings cleanly.
- **In-App `🛡️ Moderation` Console (`dashboard/views/moderation.py`):** Dynamically exposed in top navigation **only** to authenticated Admins (`ADMIN_DISCORD_IDS` in `.env`) and DB-delegated Approvers (`users.is_approver`), with a live pending count badge, FIFO **Pending Queue** (Approve & Publish / Reject with optional note), **Review Log** audit trail, and Admin-only **Manage Approvers** user promotion/revocation panel.
- **Anti-Spam Posting Quotas & Trading Analytics Protection:**
  - Enforces **max 3 concurrent Active + Pending listings** and **max 15 listings created per rolling 24h** for regular users (counting cancelled/archived/withdrawn listings so cancellations stay unrestricted without bypassing the 24h cap; Admins/Approvers exempt).
  - Added vectorized **IQR Outlier Filtering** (`Filter Outliers` toggle, enabled by default) and a **2/day per-user analytics cap** per item on **Trading** Market Summary stats (`dashboard/views/trading.py`).

### Changed
- Added non-destructive SQLite migrations to `database/listings_db.py` (`users.is_approver`, `listings.flag_reason`, `reviewed_by`, `reviewed_at`, `review_note`) and read-only `countListingsCreatedSince()` to `database/archive_db.py`.
- Bumped Global Footer version to `v1.7.0`.

## [1.6.1] - 2026-12-07

### Fixed
- **Cold-Boot Subpage Refresh Error (`ModuleNotFoundError: No module named 'dashboard'`):** Renamed `dashboard/pages/` to `dashboard/views/` and updated `st.Page(...)` paths in `dashboard/app.py`. Removing the legacy `pages/` folder prevents Streamlit's Multipage v1 fallback (`PagesManager.uses_pages_directory`) from executing subpages directly and bypassing `dashboard/app.py` when a browser tab refreshes `/listing`, `/minerva`, or `/events` immediately after a server restart.
- Bumped Global Footer version to `v1.6.1`.

## [1.6.0] - 2026-12-07

### Added
- **Seasons & Community Events Collector (`collectors/sync_seasons_calendar.py`):** Lightweight daily HTTP sync from Bethesda's official Fallout 76 Seasons page (`fallout.bethesda.net`) saving atomically to local gitignored `data/seasons_calendar.json` (zero extra dependencies or headless browser). Parses active Season metadata (`latestModule`) and deduplicates multi-month `<event-card>` entries across month boundaries with Base64 `.ics` fallback parsing.
- **Dedicated `🗓️ Events` Page (`dashboard/pages/events.py`):** Added a new top-nav tab displaying:
  - **Active Season Hero Card** with season badge, summary, official Bethesda Seasons link, and last-synced UTC timestamp.
  - **Live Now & Starting Next Highlights** using US Eastern DST-aware `12:00 PM ET` event windows (`easternNoonToUTC`) for exact live countdowns.
  - **Interactive Community Calendar** with gold-pill month selector, mobile-aware collapsible filter drawer (`Event Type` & `Show concluded events`), tailored Vault-Tec event icons/descriptions, and one-click RFC 5545 **`.ics`** calendar invite downloads.

### Changed
- Wired `/events` into `dashboard/app.py` next to `Minerva` and added `.m76-event-*` / `.m76-season-*` typography styles in `dashboard/theme.py`.
- Added `data/seasons_calendar.json` to `.gitignore` and bumped Global Footer version to `v1.6.0`.

## [1.5.0] - 2026-12-07

### Added
- **Modern Vault-Tec Terminal Theme (`dashboard/theme.py`, `.streamlit/config.toml`):** Introduced a locked dark Vault-Tec palette (`#0d141c` navy, `#141e29` elevated cards, `#f2c14e` Vault-Tec Gold) driven by modular `--m76-*` CSS custom properties (`themeRegistry`, ready for future base & seasonal theme switchers), pure-CSS blueprint grid + radial spotlight, semantic KPI top-border accents, high-contrast gold buttons, and minimal client toolbar.
- **Custom Market76.trade SVG Branding (`dashboard/assets/logo.svg`, `dashboard/assets/icon.svg`):** Added custom Vault-Tec gold gear + rising market trend emblem and full-height `Market76.trade` top-nav wordmark + browser tab favicon.
- **Semantic Trade & Status Pill Badges (`buildPillHTML`):** Upgraded `WTS`, `WTB`, platform, currency, `Bundle All`, `COMPLETED`, `PARTIALLY COMPLETE`, `CANCELLED`, and live glowing Minerva banners across Listing cards and the Global Header.
- **Mobile-Aware Collapsible Filter Drawers (`isMobileRequest`):** Added zero-JS HTTP `User-Agent` detection (`st.context.headers`) so **Trading** and **Listing** filters auto-expand in one horizontal row on Desktop and auto-collapse into a compact live-summary bar on Mobile.

### Changed
- **Responsive Mobile Layout Overhaul (`dashboard/theme.py`, `dashboard/layout.py`, `dashboard/pages/listing.py`):**
  - Styled frosted top navigation bar with gold active underline and desktop-proportioned tabs + logo.
  - Updated Global Header Nuke Codes to render inline on desktop and 1-silo-per-row on mobile without splitting codes, with non-wrapping Minerva countdown spans.
  - Converted Active & Archived listing item tables to responsive CSS Grids (aligned tables on desktop, labeled mini-cards on mobile) with HTML-safe clickable Discord & Reddit poster links (`formatPosterAttributionHTML`).
- Bumped Global Footer version to `v1.5.0`.

## [1.4.0] - 2026-12-06

### Added
- **Global Header & Footer (`dashboard/layout.py`):** Added a consistent top utility bar across every page displaying live weekly **Nuke Codes** (`Alpha`, `Bravo`, `Charlie` with reset countdown) and a live **Minerva** location/sale/countdown pill, plus a global footer with Brand & Version, clickable **About & Credits** and **Disclaimer & T&Cs** links, a **Report a Bug** placeholder, and a **☕ Donate** button (`DONATION_URL` or friendly coming-soon modal).
- **Weekly Nuke Codes Sync (`collectors/sync_nuke_codes.py`):** Lightweight HTTP sync from Nuka Knights (NukaCrypt feed) saving atomically to local gitignored `data/nuke_codes.json` with graceful reset fallback.
- **Minerva Tracker Page (`dashboard/pages/minerva.py`):** Dedicated `🧭 Minerva` top-nav page backed by a pure-Python US-DST-aware 210-day rotation engine (`utils/minerva_schedule.py`) and a complete 232-plan `data/minerva_lists.json` catalog synced from `fallout.wiki` (`collectors/sync_minerva_lists.py`, 100% Gold Bullion price coverage including manual overrides for Daily Ops exclusives).
- **About & Credits + Disclaimer & Fair Play Pages:** Added `/about` (`dashboard/pages/about.py`) and `/disclaimer` (`dashboard/pages/disclaimer.py`) under an `Info` top-nav dropdown and linked from the global footer.
- **Forced Essential Cookie Notice:** Added a first-visit essential-cookie acknowledgment dialog (`market76_cookie_ack`) persisted via a FIFO upgrade to the native `st.components.v2` cookie bridge.

### Changed
- Removed the legacy sidebar disclaimer in favor of the global footer and dedicated Disclaimer & T&Cs page.
- Added `data/nuke_codes.json` to `.gitignore`.

## [1.3.0] - 2026-12-05

### Added
- **Persistent Signed-Cookie Sessions (`dashboard/auth.py`):** Implemented HMAC-SHA256 signed `market76_session` cookies using Streamlit's native `st.context.cookies` and a lightweight `st.components.v2` cookie bridge backed by a SQLite `sessions` table (30-day persistence across refreshes and server restarts, with immediate server-side revocation on logout).
- **User Profile & Direct Contact Links:** Added Fallout 76 **IGN** and optional **Reddit username** settings (`👤 Profile` dialog) with automatic handle sanitization, archive snapshots, and clickable Discord (`discord.com/users/<id>`) + `(IGN: ...)` + Reddit (`reddit.com/u/<handle>`) attribution on listing cards.
- **Closed Beta Invite Gate & Passphrase CLI (`generate_inv_codes.py`):** Added env-controlled `REQUIRE_INVITE_CODE` gate on Listings requiring a single-use 6–8 word (4–5 letter) passphrase paired with Discord OAuth2 (via signed OAuth `state`), atomically redeeming codes and permanently approving tester accounts across devices.

### Changed
- Wired `handleAuthSession()` into `dashboard/app.py` for cross-page session restoration and post-OAuth routing back to Listings.

## [1.2.0] - 2026-12-04

### Added
- **Immutable Archive Database (`database/archive_db.py`):** Separate append-only `data/listings_archive.db` enforcing SQLite `BEFORE UPDATE` / `BEFORE DELETE` immutability triggers with `COMPLETED`, `PARTIALLY_COMPLETE`, and `CANCELLED` final status tags.
- **30-Second Pre-Publish Circular Grace Timer:** Newly created listings stage in a floating bottom-right SVG countdown overlay (`Edit | Discard | Post now`) before committing to `listings.db`, allowing mistake fixes prior to publishing.
- **Owner Trade Lifecycle Controls:** Added owner-only per-item **Partial Sale (Split)** (downward-only with soft bulk-price-cleared warning), **Mark Completed** (Unit / Bulk / Mix midpoint or custom total + strikethrough state), **Complete Entire Trade**, **Cancel Trade**, and a read-only **Archived** view with expandable Verified Sale Logs.
- **Live Trading Page Integration:** Merged live `listings.db` (active + in-flight partial sales) and `listings_archive.db` (verified sales) into **Trading** on a 5-second cache alongside Reddit data, adding **Active Qty**, **Completed Qty**, and a **Source** filter (`All`, `Market76.trade`, `Reddit`, `Discord`).
- **Listings Discovery & Timestamps:** Added free-text item search, Platform/Type/Currency filters, Price Each & Price Lot sorting, `updated_at` tracking, exact UTC timestamps, and top-right relative `Posted X ago` labels.
- **Environment Toggle (`SHOW_LISTINGS_PAGE`):** Allows keeping Listings hidden in production while enabled locally via `.env`.
- **Production Linux Server Migration:** Migrated to a dedicated, personally hosted Linux server with `systemd` services, `.streamlit/config.toml`, Cloudflare Tunnel, and nightly WAL-safe SQLite backups.

### Changed
- Deterministic SQLite connection closing (`contextlib.closing`) across `db_manager.py`, `listings_db.py`, and `archive_db.py`.
- Pinned `requests>=2.31.0` in `requirements.txt` and added SQLite WAL sidecar ignores (`*.db-wal`, `*.db-shm`) + `discord_profile/` to `.gitignore`.

## [1.1.0] - 2026-11-29

### Added
- **Unit-Price Normalization & Bulk Merging:** Automatically normalizes item casing, plurals, Market76 slang (`TFJ`, `FCJS`, `BTats`, `LL3`, etc.), bulk quantities (`500`, `1,000`, `1k`, `(400)`, `x500`), and Leader ratios (`10:1`, `10:1L`) into per-unit prices while leaving multi-item bundles untouched.
- **Fallout Wiki Integration:** Added local item lookup (`data/fandom_cache.json`) for canonical item naming and turned Market Summary item names into direct clickable hyperlinks to `fallout.wiki`.
- **Min / Max Price Columns & Best-Match Search:** Added sortable `Min` and `Max` unit-price columns to the Market Summary table and ranked exact/clean matches above multi-item bundles when searching.
- **Sticky Cross-Platform Filters:** Filters now persist when switching between PC, PlayStation, and Xbox.

### Changed
- **Mobile & Safari Performance:** Switched platform navigation to `st.segmented_control` (loading only the active platform), isolated Recent Listings with `st.fragment`, and vectorized Market Summary aggregation.
- **Database Performance:** Enabled SQLite WAL mode, added composite indexing (`idx_trades_platform_created`), and tuned connection timeouts.

### Fixed
- Fixed empty **Daily Median Price Trend** charts by switching to long-format grouping so lines render cleanly across non-consecutive days.

## [1.0.0] - 2026-11-28

### Added
- Live production deployment at [market76.trade](https://market76.trade) on a personally hosted Linux server exposed securely through Cloudflare Tunnel.
- Automated background `systemd` services (`fo76-dashboard` and `fo76-collector`) with unbuffered logging and auto-restart on failure.
- Historical backfill scripts (`collectors/backfill_arctic.py` and `collectors/backfill_completed.py`) for populating past trade data and completed sales.
- Streamlit reverse-proxy configuration (`.streamlit/config.toml`) for tunnel and WebSocket compatibility.

### Changed
- Updated `parser.py`, `reddit_collector.py`, `db_manager.py`, and `dashboard/app.py` for improved trade parsing, completed-sale tracking, and dashboard performance.
- Hardened `.gitignore` to exclude local SQLite databases (`data/*.db`), environment files, and Playwright browser profiles.