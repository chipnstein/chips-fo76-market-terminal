import streamlit as st

from dashboard.icons import renderPageHeading

renderPageHeading(
    "about",
    "About & Data Credits",
    "Free, community-built Fallout 76 market analytics and trade tools.",
)

with st.container(border=True):
    st.subheader("About Terminal76.trade")
    st.markdown(
        "**Terminal76.trade** is an independent, **free-to-use**, open-source Fallout 76 community project, "
        "built and **personally hosted** for fellow Wastelanders to track live market trends, post structured "
        "buy/sell listings, and check weekly utilities like Nuke Codes and Minerva's rotation."
    )
    st.markdown(
        "- **100% Free:** No ads, no paywalls, and no locked features.\n"
        "- **Built for Transparency:** Open-source codebase so anyone curious can inspect how data and sessions are handled.\n"
        "- **Community First:** Designed to complement existing Fallout 76 trading communities with cleaner pricing and verified trade history."
    )

st.divider()

st.subheader("Data Sources & Community Credits")
st.caption("Terminal76.trade wouldn't be possible without these awesome Fallout 76 community resources:")

row1Left, row1Right = st.columns(2)
with row1Left:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Weekly Nuke Codes")
        st.markdown(
            "- **[NukaCrypt](https://nukacrypt.com/)** — Primary source for weekly Alpha, Bravo, and Charlie silo launch codes.\n"
            "- **[Nuka Knights](https://nukaknights.com/fallout-76-nuke-codes)** — Community news, schedules, and synced NukeCrypt feed."
        )
with row1Right:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Item Catalog, Minerva, Events & Atomic Shop")
        st.markdown(
            "- **[Fallout Wiki (fallout.wiki)](https://fallout.wiki/)** — Official item names, tradeable filtering, direct wiki links, and Minerva's Emporium plan lists.\n"
            "- **[Bethesda Fallout 76 News & Seasons](https://fallout.bethesda.net/en-EU/games/fallout-76/seasons)** — Official Season overview, Community Event calendar, and Monthly Atomic Shop schedules."
        )

row2Left, row2Right = st.columns(2)
with row2Left:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Market History & Analytics")
        st.markdown(
            "- **[r/Market76](https://www.reddit.com/r/Market76/)** — Public community trade listings across PC, PlayStation, and Xbox.\n"
            "- **[Arctic Shift](https://arctic-shift.photon-reddit.com/)** — Community Reddit archive powering historical backfills."
        )
with row2Right:
    with st.container(border=True, height="stretch"):
        st.markdown("#### Quick Links & Feedback")
        st.markdown(
            "- **Source Code:** [GitHub — chips-fo76-market-terminal](https://github.com/chipnstein/chips-fo76-market-terminal)\n"
            "- **Report a Bug / Suggestions:** [Open a GitHub Issue](https://github.com/chipnstein/chips-fo76-market-terminal/issues)\n"
            "- **Support Hosting:** Voluntary tip jar *(opening before full launch)*"
        )
