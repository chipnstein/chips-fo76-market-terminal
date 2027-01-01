import streamlit as st

from dashboard.icons import renderPageHeading

renderPageHeading(
    "disclaimer",
    "Disclaimer, Privacy & Terms",
    "Unofficial fan project notice, data privacy details, licensing, and community guidelines.",
)

with st.container(border=True):
    st.subheader("Unofficial Fan Project & Intellectual Property")
    st.markdown(
        "**Terminal76.trade** is an independent, unofficial, fan-made Fallout 76 community web app. "
        "It is **not affiliated with, endorsed by, or sponsored by** Bethesda Softworks LLC, "
        "ZeniMax Media Inc., Microsoft Corporation, Discord Inc., Reddit Inc., or the moderators of r/Market76."
    )
    st.markdown(
        "- **Game Trademarks & IP:** All Fallout 76 trademarks, item names, lore references, and game "
        "intellectual property belong strictly to their respective owners (Bethesda Softworks / ZeniMax Media).\n"
        "- **Community Wiki Data (`CC BY-SA 3.0`):** Extracted Fallout 76 item catalog entries, Minerva "
        "plan lists, Builds mechanics data, and Burning Springs Appalachia map artwork sourced from "
        "[Fallout Wiki (fallout.wiki)](https://fallout.wiki/) are used and attributed "
        "under the [Creative Commons Attribution-ShareAlike 3.0 (CC BY-SA 3.0)](https://creativecommons.org/licenses/by-sa/3.0/) license.\n"
        "- **As-Is / Zero Liability:** Terminal76.trade is provided free of charge, **\"as-is\"**, without "
        "warranty of any kind (express or implied), including uninterrupted uptime, pricing accuracy, or "
        "preservation of browser-cached data. Use of this site and any exported trade lists is strictly at your own discretion."
    )

st.divider()

with st.container(border=True):
    st.subheader("Scope of Tools & Peer-to-Peer Trading")
    st.markdown(
        "Terminal76.trade provides **read-only 90-day market analytics** (aggregated from public r/Market76 posts), "
        "a **private Personal Stash & Trade Tracker** with PC mod/OCR import and WTS list formatting, "
        "**gameplay planners & maps** (Builds & Synergy Generator, Wasteland Kitchen, Interactive Appalachia Spawn Map, "
        "and Daily, Weekly & Lifetime Challenges), and **daily Wasteland utilities** (Nuke Codes, Minerva's Emporium, "
        "Seasons & Community Events, and Atomic Shop deals)."
    )
    st.markdown(
        "- **No Escrow or Mediation:** All actual item exchanges happen directly inside Fallout 76 (or on "
        "community platforms such as Reddit and Discord) between players. Terminal76.trade never mediates, "
        "escrows, or insures in-game trades. Always use standard trading precautions or verified community couriers for high-value items.\n"
        "- **Fair Play:** Please do not attempt to scrape, overload, or abuse the site or OCR scanner so it remains fast and free for everyone."
    )

st.divider()

with st.container(border=True):
    st.subheader("Privacy, Data Storage & Essential Cookies")
    st.markdown(
        "- **Guest Mode (Not Signed In, 100% Local):** When using **My Stash & Trade Tracker** or **Lifetime Challenges Tracker** without signing in, "
        "all inventory items, character names, asking prices, logged trades, and imported challenge snapshots stay **100% local to your browser/device "
        "(`localStorage`)**, never sent to or stored on our server. Export a JSON backup anytime if you plan to clear browser data.\n"
        "- **Optional Discord Sign-In (Private Cloud Sync):** Signing in with Discord stores only your Discord user ID, "
        "username/display name, optional Fallout 76 **IGN** / **Reddit username**, and your private Stash, Trade Tracker, and Lifetime Challenges records "
        "in isolated databases (`personal_stash.db`, `personal_challenges.db`) scoped strictly to your account. Your private data is **never visible to other users** "
        "and **never feeds into public Trading analytics**. Connections are encrypted in transit (`HTTPS/TLS`) and off-site "
        "backups are encrypted at rest.\n"
        "- **Why No Separate \"Vault Passphrase\" (End-to-End Encryption):** We carefully reviewed requiring a user-memorized "
        "passphrase for client-side zero-knowledge encryption and chose not to enforce one. Requiring a separate passphrase adds "
        "friction across devices and creates the risk of players permanently losing access to their stash if forgotten, and "
        "gently put, Terminal76.trade only tracks Fallout 76 in-game items and public gaming handles (never PII, passwords, "
        "payment details, or sensitive personal data). Anyone who prefers zero server storage can use Guest Mode anytime.\n"
        "- **Screenshot OCR Uploads:** Screenshots and photos uploaded to the OCR scanner are processed strictly in memory "
        "(RAM) to extract item names and quantities, and are **immediately discarded** (never saved to disk, logged, or shared).\n"
        "- **Strictly Necessary Functional Cookies Only:** We set only four functional cookies: "
        "`terminal76_session` (keeps you signed in across refreshes), `terminal76_theme` "
        "(remembers your selected visual theme), `terminal76_guide_dismissed` (remembers if you dismissed the floating Page Guide pill), "
        "and `terminal76_cookie_ack` (remembers that you acknowledged the cookie notice). "
        "**No advertising, analytics, or third-party tracking cookies are used.**"
    )

st.divider()

st.caption(
    "© 2026 Terminal76.trade (Chipnstein). Application source code is licensed under the "
    "[MIT License](https://github.com/chipnstein/chips-fo76-market-terminal/blob/main/LICENSE). "
    "Third-party wiki extracts retain their CC BY-SA 3.0 license; Fallout 76 IP belongs to Bethesda Softworks / ZeniMax Media."
)
