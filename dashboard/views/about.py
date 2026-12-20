import os

import streamlit as st

from dashboard.icons import renderPageHeading

renderPageHeading(
    "about",
    "About & Data Credits",
    "Free, community-built Fallout 76 market analytics, personal stash tools, and daily utilities.",
)

with st.container(border=True):
    st.subheader("About Terminal76.trade")
    st.markdown(
        "**Terminal76.trade** is an independent, **free-to-use**, open-source (MIT-licensed) Fallout 76 community project, "
        "built and **personally hosted** for fellow Wastelanders to explore live 90-day market analytics, manage a private "
        "multi-character stash & trade tracker (with PC export and screenshot OCR support), plan characters and buff recipes "
        "with the Builds & Synergy Generator (BETA) and Wasteland Kitchen, locate spawns on the interactive Appalachia Map, "
        "and track Daily & Weekly Challenges, Nuke Codes, Minerva's Emporium, Seasons & Events, and Atomic Shop deals."
    )
    st.markdown(
        "- **100% Free:** No ads, no paywalls, and no tracking cookies.\n"
        "- **Built for Transparency:** Open-source codebase under the [MIT License](https://github.com/chipnstein/chips-fo76-market-terminal/blob/main/LICENSE) "
        "so anyone curious can inspect exactly how data, privacy, and sessions are handled.\n"
        "- **Community First:** Designed to complement existing Fallout 76 trading communities with cleaner price context and easier inventory management."
    )

st.divider()

st.subheader("Data Sources, Licenses & Community Credits")
st.caption("Terminal76.trade wouldn't be possible without these Fallout 76 community resources and open-source tools:")

row1Left, row1Right = st.columns(2)
with row1Left:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Weekly Nuke Codes & Community Guides")
        st.markdown(
            "- **[NukaCrypt](https://nukacrypt.com/)** - Primary source for weekly Alpha, Bravo, and Charlie silo launch codes.\n"
            "- **[Nuka Knights](https://nukaknights.com/fallout-76-nuke-codes)** - Community Fallout 76 news, Atomic Shop galleries, and synced schedules.\n"
            "- **[snooptodd (Lemmy](https://lemmy.world/u/snooptodd) & [r/fo76)](https://www.reddit.com/r/fo76/)** - Daily & Weekly S.C.O.R.E. Challenges and Daily Ops updates."
        )
with row1Right:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Item Catalog, Minerva, Events & Atomic Shop")
        st.markdown(
            "- **[Fallout Wiki (fallout.wiki)](https://fallout.wiki/)** - Item catalog names, tradeable flags, direct wiki links, "
            "Minerva's Emporium plan lists, live perk/mod/mutation mechanics for the Builds Generator, and the Burning Springs Appalachia map artwork. Extracted wiki data and map artwork are used under **[CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)** "
            "(Share-Alike applies to adapted wiki content).\n"
            "- **[Mappalachia (AHeroicLlama)](https://github.com/AHeroicLlama/Mappalachia)** - Open-source Fallout 76 datamining reference providing the curated worldspace spawn coordinates and POI positions powering the Appalachia Map.\n"
            "- **[FWDekker / fo76-dumps](https://github.com/FWDekker/fo76-dumps)** - Automated Fallout 76 game-file data dumps powering live weapon, armor, mod, and cooking recipe tables in Builds, Kitchen, and the Stash/OCR catalog.\n"
            "- **[Bethesda Fallout 76 News & Seasons](https://fallout.bethesda.net/en-EU/games/fallout-76/seasons)** - Official Season overview, "
            "Community Event calendar, and Monthly Atomic Shop schedules *(Fallout 76 trademarks & game content © ZeniMax Media Inc. / Bethesda Softworks LLC)*."
        )

row2Left, row2Right = st.columns(2)
with row2Left:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Market History & Analytics")
        st.markdown(
            "- **[r/Market76](https://www.reddit.com/r/Market76/)** - Public community trade posts across PC, PlayStation, and Xbox.\n"
            "- **[Arctic Shift](https://arctic-shift.photon-reddit.com/)** - Community Reddit archive powering historical market backfills."
        )
with row2Right:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Open-Source Libraries & Quick Links")
        donationURL = os.getenv("DONATION_URL", "").strip()
        supportLine = (
            f"- **Support Hosting:** [Buy Chipnstein a Nuka-Cola on Ko-fi]({donationURL}) *(100% voluntary)*"
            if donationURL
            else "- **Support Hosting:** Voluntary tip jar *(opening soon)*"
        )
        st.markdown(
            "- **Core Stack:** Built with **[Streamlit](https://streamlit.io/)** (Apache 2.0), **[Leaflet](https://leafletjs.com/)** (BSD-2-Clause), **[Tesseract OCR](https://github.com/tesseract-ocr/tesseract)** (Apache 2.0), "
            "**[RapidFuzz](https://github.com/rapidfuzz/RapidFuzz)** (MIT), and **[Pillow](https://python-pillow.org/)**.\n"
            "- **Source Code:** [GitHub - chips-fo76-market-terminal](https://github.com/chipnstein/chips-fo76-market-terminal)\n"
            "- **Report a Bug / Suggestions:** [Open a GitHub Issue](https://github.com/chipnstein/chips-fo76-market-terminal/issues)\n"
            + supportLine
        )

st.divider()

with st.container(border=True):
    st.subheader("Development & AI Transparency (Google Gemini / Antigravity)")
    st.markdown(
        "In the spirit of full openness for anyone curious or cautious about AI in community projects: "
        "**Terminal76.trade is human-conceived, planned, designed, tested, and self-hosted by Chipnstein.**"
    )
    st.markdown(
        "Because my own hands-on experience in Python is limited, **Google Gemini** (via **Antigravity**) was used as an "
        "AI coding assistant throughout development to help write, debug, refactor, and review Python, SQLite, CSS, and "
        "JavaScript code under direct human direction and testing. No AI-generated content is used to fabricate market prices "
        "or trade data; every price, schedule, and stat comes straight from real community and official sources listed above."
    )

st.caption(
    "© 2026 Terminal76.trade (Chipnstein) - Licensed under the "
    "[MIT License](https://github.com/chipnstein/chips-fo76-market-terminal/blob/main/LICENSE). "
    "Extracted Fallout Wiki data remains under CC BY-SA 3.0; all Fallout 76 trademarks belong to Bethesda Softworks / ZeniMax Media."
)
