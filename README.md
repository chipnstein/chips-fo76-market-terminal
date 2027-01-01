# Terminal76.trade - Fallout 76 Market Terminal & Stash Tracker (Unofficial)

**Live Site:** [https://terminal76.trade](https://terminal76.trade)

> **Disclaimer:** **Terminal76.trade** is an **independent, unofficial, fan-made Fallout 76 community project**. It is not affiliated with, endorsed by, or sponsored by Bethesda Softworks LLC, ZeniMax Media Inc., Microsoft Corporation, Discord Inc., Reddit Inc., or the moderators of r/Market76. All game trademarks, item names, and intellectual property belong strictly to their respective owners.

A lightweight, free, ad-free Fallout 76 market analytics terminal, private multi-character stash & trade tracker, builds & cooking planner, interactive Appalachia spawn map, and daily utility hub for **PC**, **PlayStation (PS)**, and **Xbox (XB)** - built with Python, Streamlit, SQLite, Leaflet, Tesseract OCR, and Discord OAuth2.

---

## Key Features

### 📈 Market Analytics (`Trading`)
* **Live 90-Day Cross-Platform Coverage:** Dedicated views for **PC**, **PlayStation (PS)**, and **Xbox (XB)** powered by public r/Market76 trade posts (with debounced live search and `Completed Only` / currency / time filters).
* **Smart Unit-Price Normalization & Outlier Protection:** Normalizes casing, plurals, Market76 shorthand (`TFJ`, `FCJS`, `BTats`, `LL3`, etc.), bulk quantities (`500`, `1k`, `x400`), and Leader ratios (`10:1L`), with vectorized Tukey `1.5 x IQR` outlier filtering (`Filter Outliers`, on by default) to keep Medians and Min/Max ranges clean.
* **Trend Charts & Recent Feed:** Clickable `fallout.wiki` item links, Sell Ratio, Daily Median Price Trend charts, and a searchable Recent Listings feed.

### 🧰 Personal Stash & Trade Tracker (`My Stash`)
* **100% Browser-Local Guest Mode or Optional Discord Sync:** Use **My Stash** with zero sign-in (everything stays 100% local in your browser's `localStorage`, with JSON Export/Restore anytime), or sign in with Discord to sync privately across devices in an isolated database (`data/personal_stash.db` - never visible to other users and never mixed into public Trading analytics).
* **Multi-Account & Multi-Character Inventory:** Organize gear across **PC / PS / XB**, up to **3 Game Accounts**, and **5 Character Tabs** per account (with inline rename), complete with read-only 90-day **Median / Max** market unit estimates and Potential Value Totals.
* **My Price + Currency & 1-Click WTS Exporter:** Enter expected asking prices (`0-40,000`) with a single-click **`Leaders` / `Caps`** toggle, select items, and copy-paste pre-formatted **Discord (`WTS`)** or **Reddit** trade lists (`- xxxL ea` / `- xxxc ea`, private mule names stripped and duplicate stacks merged).
* **Trade Tracker & Optional Reddit Auto-Match:** Linked directly to your Inventory so marking items sold atomically updates stock and logs profit, with CSV export and opt-in completed r/Market76 trade auto-matching.
* **Fast Import Hub (PC Mod Exports + Screenshot OCR Beta):**
  * **PC Inventory Export Import:** Auto-detecting `JSON`, `CSV`, and `INI` importer for PC inventory extraction mods such as *Invent-O-Matic-Stash (Unofficial)* (Merge or Sync modes, 1★-4★ detection, custom-name resolver).
  * **Console & PC Screenshot OCR (Beta):** Lightweight Tesseract + RapidFuzz scanner supporting single captures, multi-column collages, dual-panel 16:9 screens, 1★ legendary prefix stripping, per-image crop preview, and **Text Block (6)** default tuned for console phone/TV photos. Uploaded screenshots are processed strictly in memory (RAM) and immediately discarded.
* **10,600+ Item Catalog:** Combines curated tradeable items from `fallout.wiki` with automated supplemental extracts from **FWDekker/fo76-dumps** (`collectors/sync_game_dumps.py`) so newer legendary mods, masks, armor limbs, and plans resolve cleanly.

### 🗺️ Appalachia Spawn Map & Challenges (`Challenges`, `Map`)
* **Interactive Appalachia Spawn Map (`Map`):** Clean-room Leaflet (`L.CRS.Simple`) viewer over the 4096x4096 Burning Springs Appalachia Classic map, backed by a curated isolated SQLite spawn database (`data/appalachia_spawns.db`, 226 spawn groups, 18,818 spatial clusters including interior links, and 463 POIs) with **Top Farming Spots** click-to-zoom controls and Minerva camp deep-links.
* **Daily, Weekly & Lifetime Challenges (`Challenges`):**
  * **Daily & Weekly S.C.O.R.E.:** Multi-source sync from Lemmy (`snooptodd`) and Reddit (`u/sn00pt0dd` via Arctic Shift) with DST-safe `12:00 PM ET` reset windows, auto-resetting browser `localStorage` checklists, a Daily Ops summary strip, and smart target detection highlighting spawn pins on an embedded Appalachia map.
  * **Lifetime Challenges Tracker (xScal Import):** Imports `Terminal76_Challenges.json` from the PC **[Terminal76 Lifetime Challenge Exporter](https://www.nexusmods.com/fallout76/mods/4740)** xScal plugin (Guest `localStorage` or Discord-synced compact SQLite `data/personal_challenges.db`), tracking all 9 permanent categories (including Tadpole & Possum Scouts), remaining Atoms & Badges, expandable sub-challenge checklists, completion steps, 1-click Appalachia Map pins, and Missing Weapon & Armor Plan analysis from workbench scans (with live Minerva Gold Bullion hints).

### ⚙️ Builds Generator & Wasteland Kitchen (`Builds`, `Kitchen`)
* **Builds & Synergy Generator (BETA) (`Builds`):** Deterministic pure-Python solver backed by an isolated live game-mechanics SQLite database (`data/builds_mechanics.db`: 243 perks with 2026 rank costs, 28 legendary perks, 244 1★-4★ legendary mods, 251 weapons, 24 armor & 12 Power Armor sets, 3,466 normal mods, 19 mutations, and 757 consumables) plus tracked non-destructive patch overrides (`data/builds_overrides.json`). Enforces exact 56-point base S.P.E.C.I.A.L. and 6 Legendary Perks for Human (Full/Low Health) and Ghoul (High-Feral / 0%-Feral Melee) playstyles, with optional Veteran Examples and copyable Discord build sheets.
* **Wasteland Kitchen (`Kitchen`):** Isolated recipe database (`data/kitchen_recipes.db`: 159 craftable buff recipes, 43 featured meta, across 15 buff categories) with live **Herbivore / Carnivore / Base** + **Strange in Numbers (2.5x)** scaling, **Craft Qty** multipliers, recursive multi-step crafting trees, flattened base ingredient shopping lists, Event/C.A.M.P.-only badges, and 1-click **Show on Map** buttons across 79 map-linked flora, scrap, and creature meat ingredients.

### 🧭 Fallout 76 Daily Utilities & UX
* **Global Utility Header:** Live weekly **Nuke Codes** (`Alpha`, `Bravo`, `Charlie` with Tuesday `00:00 UTC` reset countdown), live **Minerva** location/countdown, active **Community Events** sub-strip, and conditional **Server Maintenance / Outage** banners.
* **Minerva Tracker (`Minerva`):** Pure-Python US Eastern DST-aware 210-day rotation tracker and searchable 24-list / Big Sale Gold Bullion catalog (`232` plans with pricing, next dates, locations, and direct **"View on Map"** deep-links).
* **Seasons & Community Events (`Events`):** Daily-synced Bethesda Season overview and multi-month Community Calendar with live `12:00 PM ET` countdowns and one-click `.ics` calendar reminder downloads.
* **Atomic Shop Tracker (`Atomic Shop`):** Daily-synced active discounts, daily 50% off deals, featured bundles, searchable monthly schedules, and live Today's Daily & Bonus Freebie spotlights.
* **Server & Feed Status (`Info ▾ -> Server Status`):** Live read-only health cards across all Terminal76 data feeds alongside official Bethesda Status links.
* **4 Switchable Fallout Themes & Custom Duotone SVGs:** Cookie-persisted theme switcher (**Modern Vault-Tec**, **Classic Pip-Boy CRT**, **Wasteland Industrial**, and an auto-rotating **Seasonal** slot), 29 custom theme-aware duotone Fallout SVGs, desktop `More ▾` nav overflow auto-collapse, 2K desktop readability scaling, and responsive mobile navigation (`☰ Menu`).
* **Floating Dismissible Page Guide:** Per-page, zero-lag client-side Spotlight Tour across all 9 main pages with a permanent footer re-open link.
* **Streamlined Moderation Console (`Moderation`):** Role-gated Admin & Moderator panel for publishing/clearing global **Site Banners**, reporting **Daily & Bonus Atomic Shop Freebies**, inspecting the operational **Audit Log**, and managing delegated **Moderators**.

---

## Project Structure

```text
fo76-market-terminal/
├── collectors/
│   ├── backfill_arctic.py           # Historical Reddit trade backfill utility
│   ├── backfill_completed.py        # Completed trade (-close / +karma) backfill
│   ├── parser.py                    # Trade title, quantity & flair parsing logic
│   ├── reddit_collector.py          # Live r/Market76 trade & author collector
│   ├── sync_atomic_shop.py          # Bethesda Atomic Shop monthly/weekly schedule sync
│   ├── sync_builds_db.py            # Live Builds & Synergy mechanics SQLite DB sync
│   ├── sync_challenges.py           # Multi-source Daily & Weekly Challenges sync
│   ├── sync_game_dumps.py           # FWDekker/fo76-dumps supplemental item catalog sync
│   ├── sync_kitchen_db.py           # Wasteland Kitchen buff recipes SQLite DB sync
│   ├── sync_map_assets.py           # Burning Springs Appalachia map artwork sync
│   ├── sync_map_spawns.py           # Curated Appalachia spawn coordinates SQLite DB sync
│   ├── sync_minerva_lists.py        # Minerva 24-list Gold Bullion catalog sync
│   ├── sync_nuke_codes.py           # Weekly Nuke Codes sync -> data/nuke_codes.json
│   ├── sync_seasons_calendar.py     # Bethesda Seasons & Community Calendar sync
│   └── sync_wiki_catalog.py         # Tradeable Fallout Wiki item catalog sync
├── dashboard/
│   ├── app.py                       # Main Streamlit entry point & navigation
│   ├── auth.py                      # Discord OAuth2, signed cookies & Admin/Moderator RBAC
│   ├── icons.py                     # 29 theme-proof duotone Fallout SVG icons
│   ├── layout.py                    # Global Header, Footer, Theme Modal, More menu & Cookie Notice
│   ├── map_component.py             # Reusable MIT Leaflet.js (L.CRS.Simple) Appalachia map
│   ├── new_year_effect.py           # Local-timezone Jan 1 celebration confetti burst
│   ├── quick_guide.py               # Floating Page Guide pill & per-page client-side Spotlight Tour
│   ├── theme.py                     # Multi-theme CSS engine & mobile responsiveness
│   ├── assets/                      # Brand wordmark & favicon SVGs
│   └── views/
│       ├── trading.py               # 90-day Market Analytics & price trends
│       ├── stash.py                 # My Stash & Trade Tracker (Inventory, Tracker, Import/OCR)
│       ├── minerva.py               # Minerva schedule & 24-list Gold Bullion explorer
│       ├── events.py                # Seasons & Community Events calendar (.ics export)
│       ├── atomic_shop.py           # Atomic Shop daily/bonus freebies, deals & monthly schedule
│       ├── challenges.py            # Daily, Weekly & Lifetime Challenges + embedded spawn map
│       ├── lifetime_challenges_panel.py # Lifetime Challenges xScal importer, sub-steps & plan gap UI
│       ├── map_explorer.py          # Interactive Appalachia Spawn Finder & POI explorer
│       ├── builds.py                # Builds & Synergy Generator (BETA) + Admin Live Overrides
│       ├── kitchen.py               # Wasteland Kitchen buff planner, trees & shopping lists
│       ├── status.py                # Server & Feed Health Status page
│       ├── moderation.py            # Site Banner, Daily Freebies, Audit Log & Manage Moderators
│       ├── about.py                 # About, data credits & AI transparency
│       ├── disclaimer.py            # Unofficial disclaimer, privacy & cookie policy
│       ├── listing.py               # [Deprecated/Archived] Legacy public listings view
│       └── vendor_shop.py           # [Deprecated/Archived] Legacy admin vendor prototype
├── data/
│   ├── builds_overrides.json        # Tracked non-destructive live patch overrides for /builds
│   ├── builds_synergy_rules.json    # Curated 2026 build synergy ruleset & benchmarks
│   ├── fandom_cache.json            # Tradeable Fallout Wiki item catalog
│   └── minerva_lists.json           # Minerva 24-list Gold Bullion catalog
├── database/
│   ├── db_manager.py                # Market history SQLite manager (WAL mode)
│   ├── personal_stash_db.py         # Isolated private Personal Stash & Trade Tracker DB
│   ├── personal_challenges_db.py    # Isolated compact Lifetime Challenges DB (shared catalog + zlib deltas)
│   ├── map_spawns_db.py             # Isolated Appalachia spawn & POI SQLite reader
│   ├── builds_db.py                 # Isolated Builds & Synergy mechanics SQLite manager
│   ├── kitchen_db.py                # Isolated Wasteland Kitchen recipes SQLite manager
│   ├── listings_db.py               # Discord users, sessions, Moderator roles & Audit Log
│   ├── archive_db.py                # Legacy trigger-locked archive DB
│   └── vendor_shop_db.py            # [Deprecated/Archived] Legacy vendor prototype DB
├── infra/
│   └── cloudflare-failover-worker.js # Edge failover, maintenance mode & OpenGraph tags
├── scripts/
│   ├── health_watchdog.py           # Lightweight service/feed health watchdog (Telegram/SMTP)
│   ├── os_update_manager.py         # Deferred OS/package update notifier
│   └── set_maintenance.py           # CLI for scheduling/clearing site banners
├── tests/
│   ├── test_builds_stage2.py        # Builds DB integrity & live override verification
│   └── test_builds_stage3.py        # Builds solver 5-build benchmark & scenario suite
├── utils/
│   ├── atomic_freebies.py           # Atomic Shop Daily & Bonus Freebies engine (12:00 PM ET reset)
│   ├── build_generator.py           # Deterministic 56-pt SPECIAL & Legendary Perk solver
│   ├── challenge_detector.py        # Pure-Python challenge intent & spawn entity detector
│   ├── challenge_storage.py         # Lifetime Challenges parser, diff engine & dual-storage adapter
│   ├── inventory_parser.py          # Auto-detecting PC inventory export parser (JSON/CSV/INI)
│   ├── lifetime_challenge_helper.py # Lifetime challenge POI/spawn matcher, steps & Wiki helper
│   ├── maintenance.py               # Site-wide maintenance/outage banner engine
│   ├── minerva_schedule.py          # Pure-Python US Eastern DST-aware 210-day rotation engine
│   ├── notifier.py                  # Shared Telegram + SMTP fallback alert dispatcher
│   ├── plan_gap_helper.py           # Curated Weapon & Armor workbench missing-plan resolver + Minerva hints
│   ├── price_guard.py               # 90-day IQR market reference engine
│   ├── screenshot_ocr.py            # Tesseract + RapidFuzz screenshot OCR pipeline
│   ├── stash_storage.py             # Unified SQLite / browser localStorage dual-storage adapter
│   └── timezone_helper.py           # Pure-Python visitor-local 24-hour timezone formatter
├── .streamlit/
│   └── config.toml                  # Vault-Tec dark theme, static serving & reverse-proxy config
├── config.py                        # Polling intervals & shared constants
├── run_collector.py                 # Background trade collector loop
├── requirements.txt                 # Lightweight Python dependencies
├── LICENSE                          # MIT License
├── CHANGELOG.md                     # Full release history
└── README.md
```

---

## Running Locally

1. Create a virtual environment and install dependencies (plus install [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) if testing Screenshot OCR, and `libarchive-tools` / `bsdtar` on Linux if syncing `builds_mechanics.db`):
   ```bash
   python -m venv .venv
   pip install -r requirements.txt
   ```
2. *(Optional)* Sync local catalogs, map assets, challenges, builds, and kitchen databases:
   ```bash
   python collectors/sync_game_dumps.py
   python collectors/sync_map_assets.py
   python collectors/sync_map_spawns.py
   python collectors/sync_challenges.py
   python collectors/sync_builds_db.py
   python collectors/sync_kitchen_db.py
   ```
3. Configure `.streamlit/secrets.toml` (Discord OAuth2 `client_id`, `client_secret`, `redirect_uri`) and `.env` (optional: `ADMIN_DISCORD_IDS`, `DONATION_URL`).
4. Run the dashboard:
   ```bash
   streamlit run dashboard/app.py
   ```

---

## Community Data Credits, Licensing & AI Transparency
* **[Fallout Wiki (`fallout.wiki`)](https://fallout.wiki/)** - Tradeable item catalog, Minerva plan lists, live perk/mod/mutation mechanics for Builds, and Burning Springs Appalachia map artwork, used under **[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)**.
* **[Mappalachia (AHeroicLlama)](https://github.com/AHeroicLlama/Mappalachia)** - Open-source Fallout 76 datamining reference powering the curated Appalachia spawn coordinates and POI locations.
* **[FWDekker / fo76-dumps](https://github.com/FWDekker/fo76-dumps)** - Automated Fallout 76 game-file data dumps powering live weapon, armor, mod, and cooking recipe tables in Builds, Kitchen, and the Stash/OCR catalog.
* **[snooptodd (Lemmy](https://lemmy.world/u/snooptodd) & [r/fo76)](https://www.reddit.com/r/fo76/)** - Daily & Weekly S.C.O.R.E. Challenges and Daily Ops updates.
* **[NukaCrypt](https://nukacrypt.com/) & [Nuka Knights](https://nukaknights.com/)** - Weekly Nuclear Silo Launch Codes and community guides/galleries.
* **[Bethesda Softworks](https://fallout.bethesda.net/en-EU/games/fallout-76/seasons)** - Official Season, Community Event, and Atomic Shop schedules *(Fallout 76 trademarks & IP © ZeniMax Media Inc.)*.
* **[r/Market76](https://www.reddit.com/r/Market76/) & [Arctic Shift](https://arctic-shift.photon-reddit.com/)** - Public community trade data & historical archive.
* **Development & AI Transparency:** Human-conceived, planned, designed, tested, and hosted by **Chipnstein**, with **Google Gemini (via Antigravity)** used as an AI coding assistant to write, debug, and review Python, SQLite, CSS, and JavaScript code.
* **License:** © 2026 Terminal76.trade (Chipnstein) - Application source code licensed under the [MIT License](LICENSE).
