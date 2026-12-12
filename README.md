# Terminal76.trade — Fallout 76 Market Terminal (Unofficial)

**Live Site:** [https://terminal76.trade](https://terminal76.trade)

> **Disclaimer:** **Terminal76.trade** is an **independent, unofficial, fan-made Fallout 76 community project**. It is not affiliated with, endorsed by, or sponsored by Bethesda Softworks, ZeniMax Media, Microsoft, or the moderators of r/Market76. All game trademarks, item names, and intellectual property belong strictly to their respective owners.

A lightweight, personally hosted Fallout 76 market analytics dashboard, structured trade listings board, and daily utility hub for **PC**, **PlayStation (PS)**, and **Xbox (XB)** — built with Python, Streamlit, SQLite, and Discord OAuth2.

---

## Key Features

### 📈 Market Analytics (`Trading`)
* **Cross-Platform Coverage:** Dedicated views for **PC**, **PlayStation (PS)**, and **Xbox (XB)** combining historical community trade data with live native listings and verified sales.
* **Smart Unit-Price Normalization:** Normalizes casing, plurals, Market76 shorthand (`TFJ`, `FCJS`, `BTats`, `LL3`, etc.), bulk quantities (`500`, `1k`, `x400`), and Leader ratios (`10:1L`) into clean per-unit prices while keeping multi-item bundles separate.
* **Built-In Price Protection:** Vectorized Tukey `1.5 × IQR` outlier filtering (`Filter Outliers`, enabled by default) and per-user daily caps prevent troll/typo entries from skewing Medians or Min/Max.
* **Wiki Links & Trend Charts:** Clickable `fallout.wiki` item links, `Completed Only` & `Source` filtering, Active/Completed quantity tracking, and Daily Median Price Trend charts.

### 🏛️ Structured Community Listings (`Listing`)
* **Tradeable Item Catalog:** Autocomplete item picker synced from `fallout.wiki` and filtered to tradeable Fallout 76 items.
* **30-Second Pre-Publish Grace Timer:** Newly created listings stage in a circular countdown (`Edit | Discard | Post now`) before locking live so typos can be caught cleanly.
* **Three-Tier Price Integrity & Moderation Queue:**
  * **Normal prices:** Flow through the 30-second grace timer directly to Active.
  * **±40% median deviation:** Prompts an explicit *"Are you sure?"* confirmation check.
  * **Outside 90-day IQR Min/Max:** Routes to an in-app **`Moderation`** queue (hidden from public feeds & Trading analytics until approved), with **Edit & Resubmit** or **Cancel** actions if rejected.
* **Immutable Verified Trade Archive:** Separate append-only `listings_archive.db` protected by SQLite `BEFORE UPDATE` / `BEFORE DELETE` triggers recording `COMPLETED`, `PARTIALLY_COMPLETE`, and `CANCELLED` snapshots plus Verified Sale Logs.
* **Direct Trader Attribution:** Persistent signed-cookie Discord sign-in with Fallout 76 **IGN** and optional **Reddit** profile links sending traders straight back to Discord/Reddit to trade.
* **Anti-Spam Guardrails:** Concurrent active/pending limits and rolling 24-hour creation quotas for regular accounts, plus optional Closed Beta invite passphrases (`generate_inv_codes.py`).

### 🧭 Fallout 76 Daily Utilities
* **Global Utility Header:** Live weekly **Nuke Codes** (`Alpha`, `Bravo`, `Charlie` with Tuesday `00:00 UTC` reset countdown) and live **Minerva** location/countdown status across every page.
* **Minerva Tracker (`Minerva`):** Pure-Python US Eastern DST-aware 210-day rotation tracker and searchable 24-list / Big Sale Gold Bullion catalog (`232` plans with `fallout.wiki` links).
* **Seasons & Community Events (`Events`):** Daily-synced Bethesda Season overview and multi-month Community Calendar with live `12:00 PM ET` countdowns and one-click `.ics` calendar invite downloads.
* **Modern Vault-Tec Theme & Custom SVG Icons:** Lightweight, zero-bloat CSS theme with custom duotone Fallout SVG icons, color-coded `PC` / `PS` / `XB` badges, desktop 2K readability scaling, and responsive mobile layouts.

---

## Project Structure

```text
fo76-market-terminal/
├── collectors/
│   ├── backfill_arctic.py           # Historical trade backfill utility
│   ├── backfill_completed.py        # Completed trade (-close / +karma) backfill
│   ├── parser.py                    # Trade title & flair parsing logic
│   ├── reddit_collector.py          # Live community trade collector
│   ├── sync_minerva_lists.py        # Minerva 24-list Gold Bullion catalog sync
│   ├── sync_nuke_codes.py           # Weekly Nuke Codes sync -> data/nuke_codes.json
│   ├── sync_seasons_calendar.py     # Bethesda Seasons & Community Calendar sync
│   └── sync_wiki_catalog.py         # Tradeable Fallout 76 item catalog sync
├── dashboard/
│   ├── app.py                       # Main Streamlit entry point & navigation
│   ├── auth.py                      # Discord OAuth2, signed cookies & Admin/Approver RBAC
│   ├── icons.py                     # Theme-proof duotone Fallout SVG icon library
│   ├── layout.py                    # Global Header, Footer & Essential Cookie Notice
│   ├── theme.py                     # Modular Vault-Tec CSS theme & mobile responsiveness
│   ├── assets/                      # Brand wordmark & favicon SVGs
│   └── views/
│       ├── trading.py               # Market Analytics & price trends
│       ├── listing.py               # Active & Archived listings, grace timer & price guard
│       ├── minerva.py               # Minerva schedule & 24-list Gold Bullion explorer
│       ├── events.py                # Seasons & Community Events calendar (.ics export)
│       ├── moderation.py            # Admin/Approver queue, review log & role management
│       ├── about.py                 # About & community data credits
│       └── disclaimer.py            # Unofficial disclaimer & fair-play guidelines
├── database/
│   ├── db_manager.py                # Market history SQLite manager (WAL mode)
│   ├── listings_db.py               # Users, sessions, invite codes, listings & approval queue
│   └── archive_db.py                # Trigger-locked append-only verified trade archive
├── utils/
│   ├── minerva_schedule.py          # Pure-Python US Eastern DST-aware 210-day rotation engine
│   └── price_guard.py               # 90-day IQR market reference & 3-tier price checker
├── .streamlit/
│   └── config.toml                  # Vault-Tec dark theme & reverse-proxy configuration
├── config.py                        # Polling intervals & shared constants
├── generate_inv_codes.py            # CLI passphrase generator for Closed Beta access
├── run_collector.py                 # Background trade collector loop
├── requirements.txt                 # Lightweight Python dependencies
├── CHANGELOG.md                     # Full release history
└── README.md
```

---

## Running Locally

1. Create a virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   pip install -r requirements.txt
   ```
2. Configure `.streamlit/secrets.toml` (Discord OAuth2 `client_id`, `client_secret`, `redirect_uri`) and `.env` (optional feature flags: `SHOW_LISTINGS_PAGE`, `REQUIRE_INVITE_CODE`, `ADMIN_DISCORD_IDS`, `DONATION_URL`).
3. Run the dashboard:
   ```bash
   streamlit run dashboard/app.py
   ```

---

## Community Data Credits
* **NukaCrypt / Nuka Knights** — Weekly Nuclear Silo Launch Codes
* **Fallout Wiki (`fallout.wiki`)** — Canonical tradeable item & Minerva plan catalogs
* **Bethesda Fallout 76 Seasons** — Official Season & Community Event schedules
* **r/Market76 Community** — Historical public Fallout 76 trade data
