# Terminal76.trade - Fallout 76 Market Terminal & Stash Tracker (Unofficial)

**Live Site:** [https://terminal76.trade](https://terminal76.trade)

> **Disclaimer:** **Terminal76.trade** is an **independent, unofficial, fan-made Fallout 76 community project**. It is not affiliated with, endorsed by, or sponsored by Bethesda Softworks LLC, ZeniMax Media Inc., Microsoft Corporation, Discord Inc., Reddit Inc., or the moderators of r/Market76. All game trademarks, item names, and intellectual property belong strictly to their respective owners.

A lightweight, free, ad-free Fallout 76 market analytics terminal, private multi-character stash & trade tracker, and daily utility hub for **PC**, **PlayStation (PS)**, and **Xbox (XB)** - built with Python, Streamlit, SQLite, Tesseract OCR, and Discord OAuth2.

---

## Key Features

### 📈 Market Analytics (`Trading`)
* **Live 90-Day Cross-Platform Coverage:** Dedicated views for **PC**, **PlayStation (PS)**, and **Xbox (XB)** powered by public r/Market76 trade posts (with debounced live search and `Completed Only` / currency / time filters).
* **Smart Unit-Price Normalization & Outlier Protection:** Normalizes casing, plurals, Market76 shorthand (`TFJ`, `FCJS`, `BTats`, `LL3`, etc.), bulk quantities (`500`, `1k`, `x400`), and Leader ratios (`10:1L`), with vectorized Tukey `1.5 × IQR` outlier filtering (`Filter Outliers`, on by default) to keep Medians and Min–Max ranges clean.
* **Trend Charts & Recent Feed:** Clickable `fallout.wiki` item links, Sell Ratio, Daily Median Price Trend charts, and a searchable Recent Listings feed.

### 🧰 Personal Stash & Trade Tracker (`My Stash`)
* **100% Browser-Local Guest Mode or Optional Discord Sync:** Use **My Stash** with zero sign-in (everything stays 100% local in your browser's `localStorage`, with JSON Export/Restore anytime), or sign in with Discord to sync privately across devices in an isolated database (`data/personal_stash.db` - never visible to other users and never mixed into public Trading analytics).
* **Multi-Account & Multi-Character Inventory:** Organize gear across **PC / PS / XB**, up to **3 Game Accounts**, and **5 Character Tabs** per account (with inline rename), complete with read-only 90-day **Median / Max** market unit estimates and Potential Value Totals.
* **My Price + Currency & 1-Click WTS Exporter:** Enter expected asking prices (`0–40,000`) with a single-click **`Leaders` / `Caps`** toggle, select items, and copy-paste pre-formatted **Discord (`WTS`)** or **Reddit** trade lists (`- xxxL ea` / `- xxxc ea`, private mule names stripped and duplicate stacks merged).
* **Trade Tracker & Optional Reddit Auto-Match:** Linked directly to your Inventory so marking items sold atomically updates stock and logs profit, with CSV export and opt-in completed r/Market76 trade auto-matching.
* **Fast Import Hub (PC Mod Exports + Screenshot OCR Beta):**
  * **PC Inventory Export Import:** Auto-detecting `JSON`, `CSV`, and `INI` importer for PC inventory extraction mods such as *Invent-O-Matic-Stash (Unofficial)* (Merge or Sync modes, 1★–4★ detection, custom-name resolver).
  * **Console & PC Screenshot OCR (Beta):** Lightweight Tesseract + RapidFuzz scanner supporting single captures, multi-column collages, dual-panel 16:9 screens, 1★ legendary prefix stripping, per-image crop preview, and **Text Block (6)** default tuned for console phone/TV photos. Uploaded screenshots are processed strictly in memory (RAM) and immediately discarded.
* **10,600+ Item Catalog:** Combines curated tradeable items from `fallout.wiki` with automated supplemental extracts from **FWDekker/fo76-dumps** (`collectors/sync_game_dumps.py`) so newer legendary mods, masks, armor limbs, and plans resolve cleanly.

### 🧭 Fallout 76 Daily Utilities & UX
* **Global Utility Header:** Live weekly **Nuke Codes** (`Alpha`, `Bravo`, `Charlie` with Tuesday `00:00 UTC` reset countdown), live **Minerva** location/countdown, active **Community Events** sub-strip, and conditional **Server Maintenance / Outage** banners.
* **Minerva Tracker (`Minerva`):** Pure-Python US Eastern DST-aware 210-day rotation tracker and searchable 24-list / Big Sale Gold Bullion catalog (`232` plans with pricing, next dates, locations, and `fallout.wiki` links).
* **Seasons & Community Events (`Events`):** Daily-synced Bethesda Season overview and multi-month Community Calendar with live `12:00 PM ET` countdowns and one-click `.ics` calendar reminder downloads.
* **Atomic Shop Tracker (`Atomic Shop`):** Daily-synced active discounts, daily deals, featured bundles, and searchable monthly schedules.
* **Server & Feed Status (`Info ▾ → Server Status`):** Live read-only health cards across all Terminal76 data feeds alongside official Bethesda Status links.
* **4 Switchable Fallout Themes & Custom Duotone SVGs:** Cookie-persisted theme switcher (**Modern Vault-Tec**, **Classic Pip-Boy CRT**, **Wasteland Industrial**, and an auto-rotating **Seasonal** slot), 25 custom theme-aware duotone Fallout SVGs, 2K desktop readability scaling, and responsive mobile layouts.
* **Floating Dismissible Quick Guide:** Interactive 9-step cross-page Spotlight Tour with a permanent footer re-open link.
* **Streamlined Moderation Console (`Moderation`):** Role-gated Admin & Moderator panel for publishing/clearing global **Site Banners**, inspecting the operational **Audit Log**, and managing delegated **Moderators**.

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
│   ├── sync_game_dumps.py           # FWDekker/fo76-dumps supplemental item catalog sync
│   ├── sync_minerva_lists.py        # Minerva 24-list Gold Bullion catalog sync
│   ├── sync_nuke_codes.py           # Weekly Nuke Codes sync -> data/nuke_codes.json
│   ├── sync_seasons_calendar.py     # Bethesda Seasons & Community Calendar sync
│   └── sync_wiki_catalog.py         # Tradeable Fallout Wiki item catalog sync
├── dashboard/
│   ├── app.py                       # Main Streamlit entry point & navigation
│   ├── auth.py                      # Discord OAuth2, signed cookies & Admin/Moderator RBAC
│   ├── icons.py                     # 25 theme-proof duotone Fallout SVG icons
│   ├── layout.py                    # Global Header, Footer, Theme Modal & Cookie Notice
│   ├── quick_guide.py               # Floating Quick Guide pill & cross-page Spotlight Tour
│   ├── theme.py                     # Multi-theme CSS engine & mobile responsiveness
│   ├── assets/                      # Brand wordmark & favicon SVGs
│   └── views/
│       ├── trading.py               # 90-day Market Analytics & price trends
│       ├── stash.py                 # My Stash & Trade Tracker (Inventory, Tracker, Import/OCR)
│       ├── minerva.py               # Minerva schedule & 24-list Gold Bullion explorer
│       ├── events.py                # Seasons & Community Events calendar (.ics export)
│       ├── atomic_shop.py           # Atomic Shop deals & monthly schedule
│       ├── status.py                # Server & Feed Health Status page
│       ├── moderation.py            # Site Banner controls, Audit Log & Manage Moderators
│       ├── about.py                 # About, data credits & AI transparency
│       ├── disclaimer.py            # Unofficial disclaimer, privacy & cookie policy
│       ├── listing.py               # [Deprecated/Archived] Legacy public listings view
│       └── vendor_shop.py           # [Deprecated/Archived] Legacy admin vendor prototype
├── database/
│   ├── db_manager.py                # Market history SQLite manager (WAL mode)
│   ├── personal_stash_db.py         # Isolated private Personal Stash & Trade Tracker DB
│   ├── listings_db.py               # Discord users, sessions, Moderator roles & Audit Log
│   └── archive_db.py                # Legacy trigger-locked archive DB
├── infra/
│   └── cloudflare-failover-worker.js # Edge failover, maintenance mode & OpenGraph tags
├── scripts/
│   ├── health_watchdog.py           # Lightweight service/feed health watchdog (Telegram/SMTP)
│   ├── os_update_manager.py         # Deferred OS/package update notifier
│   └── set_maintenance.py           # CLI for scheduling/clearing site banners
├── utils/
│   ├── inventory_parser.py          # Auto-detecting PC inventory export parser (JSON/CSV/INI)
│   ├── maintenance.py               # Site-wide maintenance/outage banner engine
│   ├── minerva_schedule.py          # Pure-Python US Eastern DST-aware 210-day rotation engine
│   ├── notifier.py                  # Shared Telegram + SMTP fallback alert dispatcher
│   ├── price_guard.py               # 90-day IQR market reference engine
│   ├── screenshot_ocr.py            # Tesseract + RapidFuzz screenshot OCR pipeline
│   └── stash_storage.py             # Unified SQLite / browser localStorage dual-storage adapter
├── .streamlit/
│   └── config.toml                  # Vault-Tec dark theme & reverse-proxy configuration
├── config.py                        # Polling intervals & shared constants
├── run_collector.py                 # Background trade collector loop
├── requirements.txt                 # Lightweight Python dependencies
├── LICENSE                          # MIT License
├── CHANGELOG.md                     # Full release history
└── README.md
```

---

## Running Locally

1. Create a virtual environment and install dependencies (plus install [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) if testing Screenshot OCR):
   ```bash
   python -m venv .venv
   pip install -r requirements.txt
   ```
2. *(Optional)* Pull the supplemental game-file item catalog:
   ```bash
   python collectors/sync_game_dumps.py
   ```
3. Configure `.streamlit/secrets.toml` (Discord OAuth2 `client_id`, `client_secret`, `redirect_uri`) and `.env` (optional: `ADMIN_DISCORD_IDS`, `DONATION_URL`).
4. Run the dashboard:
   ```bash
   streamlit run dashboard/app.py
   ```

---

## Community Data Credits, Licensing & AI Transparency
* **[Fallout Wiki (`fallout.wiki`)](https://fallout.wiki/)** - Tradeable item catalog & Minerva plan lists, used under **[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)**.
* **[FWDekker / fo76-dumps](https://github.com/FWDekker/fo76-dumps)** - Automated Fallout 76 game-file data dumps complementing newer items, mods, and plans.
* **[NukaCrypt](https://nukacrypt.com/) & [Nuka Knights](https://nukaknights.com/)** - Weekly Nuclear Silo Launch Codes and community guides/galleries.
* **[Bethesda Softworks](https://fallout.bethesda.net/en-EU/games/fallout-76/seasons)** - Official Season, Community Event, and Atomic Shop schedules *(Fallout 76 trademarks & IP © ZeniMax Media Inc.)*.
* **[r/Market76](https://www.reddit.com/r/Market76/) & [Arctic Shift](https://arctic-shift.photon-reddit.com/)** - Public community trade data & historical archive.
* **Development & AI Transparency:** Human-conceived, planned, designed, tested, and hosted by **Chipnstein**, with **Google Gemini (via Antigravity)** used as an AI coding assistant to write, debug, and review Python, SQLite, CSS, and JavaScript code.
<<<<<<< HEAD
* **License:** © 2026 Terminal76.trade (Chipnstein) - Application source code licensed under the [MIT License](LICENSE).
=======
* **License:** © 2026 Terminal76.trade (Chipnstein) - Application source code licensed under the [MIT License](LICENSE).
>>>>>>> 0f488ace92f9d157a7ee0116f8e2cdffb2bf2f04
