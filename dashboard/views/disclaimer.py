import streamlit as st

from dashboard.icons import renderPageHeading

renderPageHeading(
    "disclaimer",
    "Disclaimer & Fair Play Terms",
    "Unofficial fan project notice, community guidelines, and cookie privacy details.",
)

with st.container(border=True):
    st.subheader("Unofficial Fan Project Disclaimer")
    st.markdown(
        "**Terminal76.trade** is an independent, unofficial, fan-made Fallout 76 community tool. "
        "It is **not affiliated with, endorsed by, or sponsored by** Bethesda Softworks, "
        "ZeniMax Media, Microsoft, or the moderators of r/Market76."
    )
    st.markdown(
        "All Fallout 76 trademarks, item names, lore references, and game intellectual property "
        "belong strictly to their respective owners. This site is provided free of charge, "
        "**as-is**, with no warranty of uninterrupted uptime or pricing accuracy."
    )

st.divider()

with st.container(border=True):
    st.subheader("Fair Play & Community Guidelines")
    st.markdown(
        "This platform is built for everyone to enjoy—we simply ask all traders to **play nice** "
        "and help keep market data accurate and trustworthy:"
    )
    st.markdown(
        "- **Honest Listings:** Post genuine buy/sell listings with real quantities and fair, good-faith pricing.\n"
        "- **No Price Manipulation or Abuse:** Users suspected of intentionally skewing market prices, "
        "posting fake completed sales, spamming, or abusing the platform **may have their listings removed "
        "and their accounts restricted or banned**.\n"
        "- **Peer-to-Peer Trades:** All actual item exchanges happen directly inside Fallout 76 between players. "
        "Terminal76.trade only provides analytics and listing tools—we do not mediate, escrow, or insure in-game trades. "
        "Always use standard in-game trading precautions (or verified community couriers for high-value trades)."
    )

st.divider()

with st.container(border=True):
    st.subheader("Privacy & Essential Cookies")
    st.markdown(
        "We collect only the minimum information required for listings to work:"
    )
    st.markdown(
        "- **Account Data:** Your Discord user ID, username/display name, and any Fallout 76 **IGN** "
        "or optional **Reddit username** you choose to add in your profile.\n"
        "- **Listing & Trade History:** Active listings you post and finalized trade snapshots stored in the archive.\n"
        "- **Strictly Necessary & Functional Cookies Only:** We set only three functional cookies—"
        "`terminal76_session` (keeps you signed in across refreshes), `terminal76_theme` "
        "(remembers your selected visual theme), and `terminal76_cookie_ack` (remembers that you dismissed the cookie notice). "
        "**No advertising, analytics, or third-party tracking cookies are used.**"
    )
