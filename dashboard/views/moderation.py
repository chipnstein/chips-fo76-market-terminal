from html import escape
from urllib.parse import quote

import streamlit as st

from dashboard.auth import (
    getAdminDiscordIDs,
    handle_discord_callback,
    isAdminUser,
    isApproverUser,
)
from dashboard.icons import getIconSVG, renderPageHeading
from dashboard.theme import buildPillHTML, buildPlatformPillHTML
from database.archive_db import ArchiveDB
from database.listings_db import ListingsDB

archiveDB = ArchiveDB()
db = ListingsDB(archiveDB=archiveDB)
sessionUser = handle_discord_callback()

# Always re-verify live DB role status so revoking an Approver takes effect immediately
liveUser = db.getUserByID(sessionUser["discord_id"]) if sessionUser else None
if liveUser:
    st.session_state["discord_user"] = liveUser

if not isApproverUser(liveUser):
    st.error("Access denied — Admin or Approver privileges are required to view this page.")
    st.stop()

isAdmin = isAdminUser(liveUser)
adminIDs = getAdminDiscordIDs()


def formatPriceText(priceVal: float | None, currCode: str) -> str:
    if priceVal is None:
        return "—"
    roundedVal = round(float(priceVal), 2)
    if roundedVal.is_integer():
        return f"{int(roundedVal):,} {currCode}"
    return f"{roundedVal:,.2f}".rstrip("0").rstrip(".") + f" {currCode}"


def formatTimestampUTC(isoText: str | None) -> str:
    if not isoText:
        return "—"
    return isoText[:16].replace("T", " ") + " UTC"


def formatPosterHTML(record: dict) -> str:
    rawUserID = str(record.get("discord_id") or "")
    rawDisplay = str(record.get("global_name") or record.get("username") or "Unknown")

    if rawUserID.isdigit():
        primaryHTML = (
            f"<a href='https://discord.com/users/{rawUserID}' target='_blank' rel='noopener noreferrer'>"
            f"{escape(rawDisplay)}</a>"
        )
    else:
        primaryHTML = f"<strong>{escape(rawDisplay)}</strong>"

    parts = [primaryHTML]
    rawIGN = (record.get("ign") or "").strip()
    if rawIGN:
        parts.append(f"<strong>(IGN: {escape(rawIGN)})</strong>")

    rawReddit = (record.get("reddit_username") or "").strip()
    if rawReddit:
        redditURL = f"https://www.reddit.com/u/{quote(rawReddit, safe='')}"
        parts.append(
            f"• <a href='{redditURL}' target='_blank' rel='noopener noreferrer'>"
            f"u/{escape(rawReddit)}</a>"
        )
    return " ".join(parts)


def buildModItemsTableHTML(itemRows: list[dict], currCode: str) -> str:
    """Renders listing items using our responsive Vault-Tec table/mobile-card CSS grid."""
    headerHTML = (
        "<div class='m76-active-grid m76-table-hdr m76-desktop-only'>"
        "<div>Item</div><div>Quantity</div><div>Price Each</div><div>Price Lot</div>"
        "</div>"
    )
    rowChunks: list[str] = []
    for itemRow in itemRows:
        safeName = escape(str(itemRow["item_name"]))
        qtyVal = int(itemRow.get("quantity") or itemRow.get("original_qty") or 1)
        safeEach = escape(formatPriceText(itemRow.get("price_each"), currCode))
        safeLot = escape(formatPriceText(itemRow.get("price_lot"), currCode))
        rowChunks.append(
            "<div class='m76-active-grid m76-item-row'>"
            f"<div class='m76-item-name'><strong>{safeName}</strong></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Quantity</span>"
            f"<span class='m76-cell-val'>{qtyVal:,}</span></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Price Each</span>"
            f"<span class='m76-cell-val'>{safeEach}</span></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Price Lot</span>"
            f"<span class='m76-cell-val'>{safeLot}</span></div>"
            "</div>"
        )
    return f"<div class='m76-listing-table'>{headerHTML}{''.join(rowChunks)}</div>"


def buildRoleBadgeHTML(isAdminRole: bool, isApproverRole: bool) -> str:
    if isAdminRole:
        return (
            f"<span class='m76-pill m76-pill-bundle'>{getIconSVG('admin', 14)}"
            f"<span>ADMIN</span></span>"
        )
    if isApproverRole:
        return (
            f"<span class='m76-pill m76-pill-completed'>{getIconSVG('moderation', 14)}"
            f"<span>APPROVER</span></span>"
        )
    return buildPillHTML("USER", "platform")


# --- Page Header ---
rolePill = buildRoleBadgeHTML(isAdmin, True)
renderPageHeading("moderation", "Moderation Console")
st.markdown(
    f"Signed in as <strong>{escape(str(liveUser.get('global_name') or liveUser.get('username')))}</strong> "
    f"&nbsp;{rolePill}",
    unsafe_allow_html=True,
)

pendingCount = db.countPendingApprovals()
sectionOptions = [f"Pending Queue ({pendingCount})", "Review Log"]
if isAdmin:
    sectionOptions.append("Manage Approvers")

selectedSection = (
    st.segmented_control(
        "Moderation View",
        options=sectionOptions,
        default=sectionOptions[0],
        key="moderationSectionControl",
        label_visibility="collapsed",
    )
    or sectionOptions[0]
)

st.divider()

# --- Section 1: Pending Approval Queue ---
if selectedSection.startswith("Pending Queue"):
    pendingListings = db.getPendingApprovalListings(limit=100)
    if not pendingListings:
        st.success("✅ Approval queue is clear — no listings awaiting price review.")
    else:
        st.caption(
            f"Showing **{len(pendingListings)}** listing(s) awaiting price review (oldest first). "
            "Flagged listings stay hidden from public Active feeds and Trading analytics until approved."
        )

        for entry in pendingListings:
            listingID = int(entry["id"])
            currCode = entry["currency"]
            statusPill = buildPillHTML("⏳ PENDING APPROVAL", "partial")
            tradeVariant = "wts" if entry["trade_type"] == "WTS" else "wtb"
            tradePill = buildPillHTML(entry["trade_type"], tradeVariant)
            platPill = buildPlatformPillHTML(entry["platform"])
            currPill = buildPillHTML(currCode, "currency")
            posterHTML = formatPosterHTML(entry)
            headerHTML = (
                f"{statusPill} {tradePill} {platPill} {currPill} "
                f"&nbsp;Posted by {posterHTML}"
            )
            if entry.get("bundle_price") is not None:
                bundlePill = buildPillHTML(
                    f"🎁 Bundle All: {formatPriceText(entry['bundle_price'], currCode)}",
                    "bundle",
                )
                headerHTML += f" &nbsp;{bundlePill}"

            with st.container(border=True):
                st.markdown(
                    f"<div class='m76-listing-header'>{headerHTML}</div>",
                    unsafe_allow_html=True,
                )
                st.caption(
                    f"Listing #{listingID} • Submitted {formatTimestampUTC(entry.get('created_at'))}"
                )

                if entry.get("flag_reason"):
                    st.warning(f"**Price Flag:** {entry['flag_reason']}", icon="🚩")

                st.markdown(
                    buildModItemsTableHTML(entry["items"], currCode),
                    unsafe_allow_html=True,
                )

                reviewNote = st.text_input(
                    "Review note (optional — shown to the poster if rejected)",
                    placeholder="e.g. Verified rare roll / Looks like a price typo, please repost",
                    key=f"modReviewNote_{listingID}",
                )

                colApprove, colReject, _ = st.columns([1.4, 1.2, 3.4])
                with colApprove:
                    if st.button(
                        "✅ Approve & Publish",
                        type="primary",
                        width="stretch",
                        key=f"btnApprove_{listingID}",
                    ):
                        if db.approvePendingListing(listingID, liveUser["discord_id"], reviewNote):
                            st.toast(f"✅ Listing #{listingID} approved and published!")
                        else:
                            st.warning("This listing was already reviewed or withdrawn.")
                        st.rerun()
                with colReject:
                    if st.button(
                        "✖ Reject",
                        width="stretch",
                        key=f"btnReject_{listingID}",
                    ):
                        if db.rejectPendingListing(listingID, liveUser["discord_id"], reviewNote):
                            st.toast(f"Listing #{listingID} rejected.")
                        else:
                            st.warning("This listing was already reviewed or withdrawn.")
                        st.rerun()

# --- Section 2: Review Audit Log ---
elif selectedSection == "Review Log":
    reviewedListings = db.getRecentReviewedListings(limit=50)
    if not reviewedListings:
        st.info("No listings have been reviewed yet.")
    else:
        st.caption(f"Showing the latest **{len(reviewedListings)}** reviewed listing(s).")
        for entry in reviewedListings:
            listingID = int(entry["id"])
            currCode = entry["currency"]
            isApproved = entry["status"] == "ACTIVE"
            decisionPill = (
                buildPillHTML("✓ APPROVED", "completed")
                if isApproved
                else buildPillHTML("✕ REJECTED", "cancelled")
            )
            tradeVariant = "wts" if entry["trade_type"] == "WTS" else "wtb"
            tradePill = buildPillHTML(entry["trade_type"], tradeVariant)
            platPill = buildPlatformPillHTML(entry["platform"])
            currPill = buildPillHTML(currCode, "currency")
            posterHTML = formatPosterHTML(entry)
            reviewerName = (
                entry.get("reviewer_global_name")
                or entry.get("reviewer_username")
                or entry.get("reviewed_by")
                or "Unknown"
            )

            with st.container(border=True):
                st.markdown(
                    f"<div class='m76-listing-header'>{decisionPill} {tradePill} {platPill} {currPill} "
                    f"&nbsp;Posted by {posterHTML}</div>",
                    unsafe_allow_html=True,
                )
                st.caption(
                    f"Listing #{listingID} • Reviewed by **{reviewerName}** on "
                    f"{formatTimestampUTC(entry.get('reviewed_at'))}"
                )
                if entry.get("flag_reason"):
                    st.caption(f"**Original flag:** {entry['flag_reason']}")
                if entry.get("review_note"):
                    st.caption(f"**Review note:** {entry['review_note']}")
                st.markdown(
                    buildModItemsTableHTML(entry["items"], currCode),
                    unsafe_allow_html=True,
                )

# --- Section 3: Admin-Only Approver Access Management ---
elif selectedSection == "Manage Approvers":
    if not isAdmin:
        st.error("Only site Admins can manage Approver access.")
        st.stop()

    st.caption(
        "Grant or revoke **Approver** privileges for authenticated users. "
        "Approvers can review and approve/reject flagged listings, while only **Admins** "
        "(configured via `ADMIN_DISCORD_IDS` in `.env`) can promote or demote Approvers."
    )

    userSearch = st.text_input(
        "Search users",
        placeholder="Search by Discord display name, @username, IGN, or Discord ID...",
        key="modUserSearch",
    ).strip().lower()

    allUsers = db.listAllUsersForAdmin(limit=250)
    if userSearch:
        allUsers = [
            u
            for u in allUsers
            if userSearch in str(u.get("global_name") or "").lower()
            or userSearch in str(u.get("username") or "").lower()
            or userSearch in str(u.get("ign") or "").lower()
            or userSearch in str(u.get("discord_id") or "").lower()
        ]

    if not allUsers:
        st.info("No authenticated users match your search.")
    else:
        st.caption(f"Showing **{len(allUsers)}** authenticated user(s).")
        for uRow in allUsers:
            uID = str(uRow["discord_id"])
            uName = uRow.get("global_name") or uRow.get("username") or uID
            isRowAdmin = uID in adminIDs
            isRowApprover = bool(uRow.get("is_approver"))

            uRolePill = buildRoleBadgeHTML(isRowAdmin, isRowApprover)

            ignText = f" • IGN: <strong>{escape(uRow['ign'])}</strong>" if uRow.get("ign") else ""
            redditText = (
                f" • u/{escape(uRow['reddit_username'])}"
                if uRow.get("reddit_username")
                else ""
            )

            with st.container(border=True):
                colUserMeta, colUserAction = st.columns([4.2, 1.5], vertical_alignment="center")
                with colUserMeta:
                    st.markdown(
                        f"<div class='m76-listing-header'>{uRolePill} &nbsp;"
                        f"<strong>{escape(str(uName))}</strong> "
                        f"<span style='opacity:0.75;'>(@{escape(str(uRow.get('username') or ''))})</span>"
                        f"{ignText}{redditText}</div>",
                        unsafe_allow_html=True,
                    )
                    st.caption(
                        f"Discord ID: `{uID}` • Last login: {formatTimestampUTC(uRow.get('last_login'))}"
                    )
                with colUserAction:
                    if isRowAdmin:
                        st.caption("Managed via `.env`")
                    elif isRowApprover:
                        if st.button(
                            "Revoke Approver",
                            width="stretch",
                            key=f"btnRevokeApprover_{uID}",
                        ):
                            db.setUserApproverRole(uID, False)
                            st.toast(f"Revoked Approver access from {uName}.")
                            st.rerun()
                    else:
                        if st.button(
                            "Grant Approver",
                            type="primary",
                            width="stretch",
                            key=f"btnGrantApprover_{uID}",
                        ):
                            db.setUserApproverRole(uID, True)
                            st.toast(f"🛡️ Granted Approver access to {uName}!")
                            st.rerun()
