# ==============================================================================
# OBSOLETE / DEPRECATED FEATURE (Archived for Reference Only)
# ------------------------------------------------------------------------------
# Native public trade listings were retired in favor of read-only 90-day market
# analytics and the private My Stash & Trade Tracker (/stash) with 1-click
# Discord/Reddit WTS export. This view is no longer registered in dashboard/app.py
# and is retained in the repository solely for historical reference.
# ==============================================================================

import json
import math
import time
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote
import pandas as pd
import streamlit as st

from dashboard.auth import (
    handle_discord_callback,
    isApproverUser,
    isInviteGateEnabled,
    logout_discord,
    renderDiscordLoginButton,
)
from dashboard.icons import renderPageHeading
from dashboard.layout import renderGlobalFooter
from dashboard.theme import buildPillHTML, buildPlatformPillHTML, isMobileRequest
from database.archive_db import ArchiveDB
from database.listings_db import ListingsDB, resolveUnitPrice
from utils.notifier import dispatchNotificationAsync
from utils.price_guard import buildMarketReferenceMap, evaluateDraftPricing

archiveDB = ArchiveDB()
db = ListingsDB(archiveDB=archiveDB)
user = handle_discord_callback()

# Configurable grace period before a newly submitted listing locks into listings.db
publishGraceSeconds = 30

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
WIKI_CACHE_PATH = ROOT_DIR / "data" / "fandom_cache.json"

# Staples that may not be in fandom_cache.json yet
EXTRA_CATALOG_ITEMS = [
    "Canned Coffee",
    "Tattered Field Jacket",
    "Forest Camo Jumpsuit",
    "Traveling Leather Coat",
    "Leather Coat",
    "White Powder Jumpsuit",
    "Brotherhood of Steel Jumpsuit",
    "Responder Fireman Uniform",
    "Responder Fireman Helmet",
    "Red Asylum Worker Uniform",
    "Urban Scout Armor Mask",
    "Forest Scout Armor Mask",
]


@st.cache_data(ttl=86400)
def load_item_catalog() -> list[str]:
    """Builds a sorted list of canonical item names from fandom_cache.json."""
    items = set(EXTRA_CATALOG_ITEMS)
    if WIKI_CACHE_PATH.exists():
        raw = json.loads(WIKI_CACHE_PATH.read_text(encoding="utf-8"))
        for name in raw.keys():
            if name.startswith("-"):
                continue
            clean_name = name.lstrip("¬ ").strip()
            if clean_name:
                items.add(clean_name)
    return sorted(items)

renderPageHeading("listing", "Listings", "Post structured Fallout 76 buy/sell listings.")

# --- Closed Beta Invite Code Gate ---
# When REQUIRE_INVITE_CODE=true, visitors must either have an already-approved account
# or supply a valid single-use invite passphrase alongside Discord sign-in.
if isInviteGateEnabled():
    isApprovedUser = bool(user and int(user.get("is_beta_approved") or 0) == 1)
    if not isApprovedUser:
        authErrText = st.session_state.pop("authErrorMessage", None)
        with st.container(border=True):
            st.subheader("🔒 Closed Beta Access")
            st.markdown(
                "Listings are currently in **Closed Beta**. Enter your one-time invite passphrase "
                "and sign in with Discord to activate your account permanently across devices."
            )
            if authErrText:
                st.error(authErrText)

            colCodeInput, colVerifyBtn = st.columns([3.6, 1.1], vertical_alignment="bottom")
            with colCodeInput:
                rawInviteInput = st.text_input(
                    "Invite Code (one-time passphrase)",
                    placeholder="Paste passphrase & press Enter (or leave blank if already approved)",
                    key="betaInviteCodeInput",
                )
            with colVerifyBtn:
                st.button("Verify Code", width="stretch", key="btnVerifyInviteCode")

            validatedCodeID: int | None = None
            if rawInviteInput.strip():
                matchedInvite = db.getUnusedInviteCode(rawInviteInput)
                if matchedInvite:
                    validatedCodeID = int(matchedInvite["id"])
                    st.success(
                        "✅ Valid invite code! Click **Activate & Sign in with Discord** below to unlock your account."
                    )
                else:
                    st.error("❌ That invite code is invalid or has already been used.")
            else:
                st.caption(
                    "Already activated previously? Leave the invite code blank and sign in directly below."
                )

            if user:
                st.caption(
                    f"Signed in as **{user.get('global_name') or user.get('username')}** — "
                    "enter an invite code above to activate Listings beta access for your account."
                )
                if validatedCodeID is not None:
                    if st.button(
                        "🔓 Activate Closed Beta Access",
                        type="primary",
                        key="btnActivateBetaSignedIn",
                    ):
                        if db.redeemInviteCodeForUser(validatedCodeID, user["discord_id"]):
                            st.session_state["discord_user"] = (
                                db.getUserByID(user["discord_id"]) or user
                            )
                            st.session_state["betaWelcomeToast"] = True
                            st.rerun()
                        else:
                            st.error("Invite code could not be redeemed. Please try another.")
            else:
                signInLabel = (
                    "🔐 Activate & Sign in with Discord"
                    if validatedCodeID is not None
                    else "🔐 Sign in with Discord"
                )
                renderDiscordLoginButton(
                    signInLabel,
                    inviteCodeID=validatedCodeID,
                    returnTarget="listing",
                )
        renderGlobalFooter()
        st.stop()

if st.session_state.pop("betaWelcomeToast", False):
    st.toast("🎉 Closed Beta access activated! You can now sign in from any device without a code.")

if "draft_listings" not in st.session_state:
    st.session_state.draft_listings = []
if "pendingListing" not in st.session_state:
    st.session_state["pendingListing"] = None
if "reopenDraftDialog" not in st.session_state:
    st.session_state["reopenDraftDialog"] = False
if "dialogNonce" not in st.session_state:
    st.session_state["dialogNonce"] = 0


def sanitizeDraftItems(itemsDF: pd.DataFrame) -> list[dict]:
    """Converts edited DataFrame rows into clean Python dicts without NaN values."""
    cleanItemRows: list[dict] = []
    for rawRow in itemsDF.to_dict(orient="records"):
        rawItemName = str(rawRow.get("Item") or "").strip()
        if not rawItemName:
            continue

        rawQty = rawRow.get("Quantity")
        safeQty = 1 if (rawQty is None or pd.isna(rawQty)) else max(1, int(rawQty))

        rawEach = rawRow.get("Price Each")
        safeEach = None if (rawEach is None or pd.isna(rawEach)) else float(rawEach)

        rawLot = rawRow.get("Price Lot")
        safeLot = None if (rawLot is None or pd.isna(rawLot)) else float(rawLot)

        cleanItemRows.append(
            {
                "Item": rawItemName,
                "Quantity": safeQty,
                "Price Each": safeEach,
                "Price Lot": safeLot,
            }
        )
    return cleanItemRows


@st.cache_data(ttl=600)
def getCachedMarketRefMap(platformCode: str) -> dict:
    """Caches 90-day IQR market reference bounds per platform for instant price checks."""
    return buildMarketReferenceMap(platformCode)


def notifyModerationQueueSubmission(
    userInfo: dict,
    platformCode: str,
    tradeType: str,
    currencyCode: str,
    itemsList: list[dict],
    flagSummary: str | None,
    isResubmission: bool = False,
) -> None:
    """Sends a non-blocking Telegram/email ping when a listing enters PENDING_APPROVAL."""
    posterHandle = userInfo.get("global_name") or userInfo.get("username") or "Unknown"
    posterIGN = (userInfo.get("ign") or "").strip()
    posterLine = f"{posterHandle} (IGN: {posterIGN})" if posterIGN else posterHandle

    previewLines: list[str] = []
    for itemRow in itemsList[:4]:
        qtyVal = int(itemRow.get("Quantity") or 1)
        itemLabel = str(itemRow.get("Item") or "Item")
        priceEach = itemRow.get("Price Each")
        priceLot = itemRow.get("Price Lot")
        if priceEach is not None:
            priceTag = f"{priceEach:g} {currencyCode} ea"
        elif priceLot is not None:
            priceTag = f"{priceLot:g} {currencyCode} lot"
        else:
            priceTag = currencyCode
        previewLines.append(f"  - {qtyVal:,}x {itemLabel} ({priceTag})")
    if len(itemsList) > 4:
        previewLines.append(f"  - ...and {len(itemsList) - 4} more item(s)")

    actionLabel = "Resubmitted" if isResubmission else "New"
    subjectText = f"🛡️ [MODERATION] {actionLabel} {platformCode} {tradeType} Listing Pending Approval"
    bodyLines = [
        f"Poster: {posterLine}",
        f"Listing: {platformCode} • {tradeType} ({len(itemsList)} item(s))",
    ]
    if flagSummary:
        bodyLines.append(f"Flagged: {flagSummary}")
    bodyLines.append("")
    bodyLines.append("Items:")
    bodyLines.extend(previewLines)
    bodyLines.append("")
    bodyLines.append("Review queue: https://terminal76.trade/moderation")
    dispatchNotificationAsync(subjectText, "\n".join(bodyLines))


def commitPendingListing(forcePublish: bool = False) -> bool:
    """
    Publishes the staged pendingListing into listings.db once its grace window expires
    (or immediately when forcePublish=True via the Post Now button).
    Pops session state before inserting to prevent accidental duplicate commits across reruns.
    """
    stagedListing = st.session_state.get("pendingListing")
    if not stagedListing:
        return False
    if not forcePublish:
        if stagedListing.get("paused"):
            return False
        if time.time() < stagedListing["publishAt"]:
            return False

    st.session_state["pendingListing"] = None
    commitQuota = db.getUserPostingQuota(
        stagedListing["discordID"],
        isExempt=isApproverUser(user),
    )
    if not commitQuota["canPost"]:
        st.error(commitQuota["blockReason"])
        return False

    db.create_listing(
        discord_id=stagedListing["discordID"],
        platform=stagedListing["platform"],
        trade_type=stagedListing["tradeType"],
        currency=stagedListing["currencyCode"],
        items=stagedListing["items"],
        bundle_price=stagedListing["bundlePrice"],
    )
    st.toast("✅ Listing published!")
    return True


def buildCountdownRingSVG(remainingSeconds: float, totalSeconds: int) -> str:
    """Builds a clockwise-fading circular SVG countdown ring."""
    ringRadius = 34
    ringCircumference = 2.0 * math.pi * ringRadius
    clampedRemaining = max(0.0, min(float(totalSeconds), remainingSeconds))
    progressRatio = clampedRemaining / float(totalSeconds) if totalSeconds > 0 else 0.0
    # Negative dashoffset shifts the dash start clockwise from 12 o'clock as time runs out.
    dashOffset = -ringCircumference * (1.0 - progressRatio)

    if clampedRemaining <= 5:
        ringColor = "#ef4444"
    elif clampedRemaining <= 10:
        ringColor = "#f59e0b"
    else:
        ringColor = "#22c55e"

    displaySeconds = max(0, math.ceil(clampedRemaining))
    return f"""
    <div style="display:flex; justify-content:center; align-items:center; margin:0.25rem 0 0.5rem 0;">
        <svg width="88" height="88" viewBox="0 0 88 88" role="img" aria-label="Publishing in {displaySeconds} seconds">
            <circle cx="44" cy="44" r="{ringRadius}" fill="none"
                    stroke="rgba(255,255,255,0.12)" stroke-width="6" />
            <circle cx="44" cy="44" r="{ringRadius}" fill="none"
                    stroke="{ringColor}" stroke-width="6" stroke-linecap="round"
                    stroke-dasharray="{ringCircumference:.2f}"
                    stroke-dashoffset="{dashOffset:.2f}"
                    transform="rotate(-90 44 44)"
                    style="transition: stroke-dashoffset 0.9s linear, stroke 0.3s ease;" />
            <text x="44" y="49" text-anchor="middle" fill="currentColor"
                  font-size="22" font-weight="700" font-family="sans-serif">
                {displaySeconds}s
            </text>
        </svg>
    </div>
    """


@st.dialog("Create New Listing", width="large")
def new_listing_dialog(draftData: dict | None = None) -> None:
    nonceVal = st.session_state["dialogNonce"]
    resubmitID = draftData.get("resubmitListingID") if draftData else None
    rejectionNote = draftData.get("rejectionNote") if draftData else None
    defaultType = draftData["tradeType"] if draftData else "WTS"
    defaultCurrency = draftData["currencyLabel"] if draftData else "Leaders (L)"
    defaultPlatform = draftData["platform"] if draftData else "PC"
    defaultBundle = (
        int(draftData["bundlePrice"])
        if (draftData and draftData.get("bundlePrice") is not None)
        else None
    )

    if resubmitID is not None:
        noteText = f" — **Moderator note:** {rejectionNote}" if rejectionNote else ""
        st.info(
            f"✏️ Editing rejected listing **#{resubmitID}**{noteText}. "
            "Adjust your price(s) into normal range to publish immediately, or resubmit for review.",
            icon="✏️",
        )

    col_type, col_curr, col_plat = st.columns(3)
    with col_type:
        trade_type = st.segmented_control(
            "Type",
            options=["WTS", "WTB"],
            default=defaultType,
            key=f"dlg_type_{nonceVal}",
        ) or "WTS"
    with col_curr:
        currency = st.segmented_control(
            "Currency",
            options=["Leaders (L)", "Caps (c)"],
            default=defaultCurrency,
            key=f"dlg_curr_{nonceVal}",
        ) or "Leaders (L)"
    with col_plat:
        platform = st.segmented_control(
            "Platform",
            options=["PC", "PS", "XB"],
            default=defaultPlatform,
            key=f"dlg_plat_{nonceVal}",
        ) or "PC"

    curr_code = "L" if "Leaders" in currency else "c"

    # Static column_config labels prevent resets when toggling currency
    item_options = load_item_catalog()

    st.markdown(f"**Items** *(Prices in **{curr_code}** — click the bottom row to add more)*")
    if draftData and draftData.get("items"):
        starter_df = pd.DataFrame(draftData["items"])
    else:
        starter_df = pd.DataFrame(
            [{"Item": None, "Quantity": 1, "Price Each": None, "Price Lot": None}]
        )

    edited_df = st.data_editor(
        starter_df,
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        column_config={
            "Item": st.column_config.SelectboxColumn(
                "Item",
                options=item_options,
                help="Click and start typing to search official Fallout 76 items",
                required=True,
            ),
            "Quantity": st.column_config.NumberColumn(
                "Qty",
                min_value=1,
                step=1,
                default=1,
                format="%d",
            ),
            "Price Each": st.column_config.NumberColumn(
                "Price Each",
                min_value=0.0,
                step=0.1,
                help="Unit price for a single item",
            ),
            "Price Lot": st.column_config.NumberColumn(
                "Price Lot",
                min_value=0.0,
                step=1.0,
                help="Optional discounted total if buying the full quantity of this item",
            ),
        },
        key=f"dlg_items_editor_{nonceVal}",
    )

    # Filter out blank rows
    valid_items = edited_df[edited_df["Item"].fillna("").str.strip() != ""].copy()

    # --- Compact Totals Row ---
    total_qty = 0
    total_each_val = 0.0
    total_lot_val = 0.0
    effective_bundle_base = 0.0

    if not valid_items.empty:
        qty_series = pd.to_numeric(valid_items["Quantity"], errors="coerce").fillna(1)
        each_series = pd.to_numeric(valid_items["Price Each"], errors="coerce")
        lot_series = pd.to_numeric(valid_items["Price Lot"], errors="coerce")

        row_each_totals = qty_series * each_series.fillna(0.0)
        # Use Price Lot when entered; fall back to Qty * Price Each for bundle math
        effective_row_totals = lot_series.where(lot_series.notna(), row_each_totals)

        total_qty = int(qty_series.sum())
        total_each_val = float(row_each_totals.sum())
        total_lot_val = float(lot_series.fillna(0.0).sum())
        effective_bundle_base = float(effective_row_totals.sum())

        c1, c2, c3 = st.columns(3)
        c1.caption(f"**Total Qty:** {total_qty:,}")
        c2.caption(f"**Total (Qty × Each):** {total_each_val:,.2f} {curr_code}")
        c3.caption(f"**Total Lot:** {total_lot_val:,.2f} {curr_code}")

    # Optional bundle discount when listing multiple items
    bundle_price = None
    if len(valid_items) > 1:
        rec_bundle = int(effective_bundle_base * 0.9 + 0.5) if effective_bundle_base > 0 else None
        rec_hint = f" — Recommended (-10%): {rec_bundle:,} {curr_code}" if rec_bundle is not None else ""

        bundle_price = st.number_input(
            f"Bundle Price for All Items ({curr_code}){rec_hint}",
            min_value=0,
            value=defaultBundle,
            step=1,
            format="%d",
            placeholder=f"e.g. {rec_bundle:,}" if rec_bundle is not None else "Leave blank if no bundle discount",
            key=f"dlg_bundle_price_{nonceVal}",
        )

    if user and not user.get("ign"):
        st.info(
            "Tip: Add your Fallout 76 **IGN** in **👤 Profile** so buyers know who to find in-game.",
            icon="💡",
        )

    # --- Three-Tier Market Price Integrity Check (90-day IQR reference) ---
    cleanPreviewItems = sanitizeDraftItems(valid_items)
    priceCheck = (
        evaluateDraftPricing(
            cleanItems=cleanPreviewItems,
            currencyCode=curr_code,
            referenceMap=getCachedMarketRefMap(platform),
        )
        if cleanPreviewItems
        else {"overallStatus": "OK", "approvalFlags": [], "softWarnings": [], "flagReasonSummary": ""}
    )
    priceStatus = priceCheck["overallStatus"]
    softConfirmChecked = True

    if priceStatus == "APPROVAL_REQUIRED":
        flagLines = "\n".join(f"- {flag['message']}" for flag in priceCheck["approvalFlags"])
        st.warning(
            "🛡️ **Moderator Approval Required**\n\n"
            "One or more item prices fall outside the 90-day historical Min/Max market range:\n"
            f"{flagLines}\n\n"
            "You can adjust your price(s) above, or click **Submit for Approval** to send this "
            "listing to our moderation queue before it appears publicly.",
            icon="🛡️",
        )
    elif priceStatus == "SOFT_WARNING":
        warnLines = "\n".join(f"- {warn['message']}" for warn in priceCheck["softWarnings"])
        st.warning(
            "⚠️ **Price Check — Are you sure?**\n\n"
            "One or more prices differ by more than **±40%** from the 90-day median:\n"
            f"{warnLines}",
            icon="⚠️",
        )
        softConfirmChecked = st.checkbox(
            "I have double-checked my price(s) and want to proceed",
            value=False,
            key=f"dlg_confirm_soft_{nonceVal}",
        )
    else:
        if resubmitID is not None:
            st.caption("✅ Price(s) are within normal market range — clicking **Publish Listing** will make it live immediately.")
        else:
            st.caption(
                f"⏱️ Listings enter a **{publishGraceSeconds}-second grace window** before publishing so you can review or fix mistakes."
            )

    st.divider()
    cancelLabel = "Cancel" if resubmitID is not None else ("Discard Draft" if draftData else "Cancel")
    if priceStatus == "APPROVAL_REQUIRED":
        submitLabel = "🛡️ Resubmit for Approval" if resubmitID is not None else "🛡️ Submit for Approval"
    else:
        submitLabel = "✅ Publish Listing" if resubmitID is not None else "Post Listing"

    col_cancel, col_submit = st.columns([1, 1])
    with col_cancel:
        if st.button(cancelLabel, width="stretch"):
            if draftData and resubmitID is None:
                st.session_state["pendingListing"] = None
            st.rerun()
    with col_submit:
        if st.button(
            submitLabel,
            type="primary",
            width="stretch",
            disabled=(priceStatus == "SOFT_WARNING" and not softConfirmChecked),
        ):
            cleanItems = sanitizeDraftItems(valid_items)
            if not cleanItems:
                st.error("Add at least one item before posting.")
                return

            userExempt = isApproverUser(user)
            liveQuota = db.getUserPostingQuota(
                user["discord_id"],
                isExempt=userExempt,
            )

            if resubmitID is not None:
                # Resubmitting updates the existing row in place: enforce 3-slot concurrent cap,
                # but do not double-charge the rolling 24h creation counter.
                if not userExempt and liveQuota["activeAndPending"] >= liveQuota["maxConcurrent"]:
                    st.error(
                        f"You already have {liveQuota['activeAndPending']}/{liveQuota['maxConcurrent']} "
                        "active or pending listings. Complete or cancel one before resubmitting."
                    )
                    return

                targetStatus = "PENDING_APPROVAL" if priceStatus == "APPROVAL_REQUIRED" else "ACTIVE"
                updatedOK = db.resubmitRejectedListing(
                    listingID=int(resubmitID),
                    discordID=user["discord_id"],
                    platform=platform,
                    tradeType=trade_type,
                    currency=curr_code,
                    items=cleanItems,
                    bundlePrice=bundle_price,
                    status=targetStatus,
                    flagReason=priceCheck["flagReasonSummary"] if targetStatus == "PENDING_APPROVAL" else None,
                )
                if updatedOK:
                    if targetStatus == "ACTIVE":
                        st.toast("✅ Updated listing published to Active!")
                    else:
                        notifyModerationQueueSubmission(
                            userInfo=user,
                            platformCode=platform,
                            tradeType=trade_type,
                            currencyCode=curr_code,
                            itemsList=cleanItems,
                            flagSummary=priceCheck["flagReasonSummary"],
                            isResubmission=True,
                        )
                        st.toast("🛡️ Resubmitted for moderator approval!")
                else:
                    st.warning("This listing is no longer in rejected status.")
                st.rerun()

            if not liveQuota["canPost"]:
                st.error(liveQuota["blockReason"])
                return

            if priceStatus == "APPROVAL_REQUIRED":
                st.session_state["pendingListing"] = None
                db.create_listing(
                    discord_id=user["discord_id"],
                    platform=platform,
                    trade_type=trade_type,
                    currency=curr_code,
                    items=cleanItems,
                    bundle_price=bundle_price,
                    status="PENDING_APPROVAL",
                    flagReason=priceCheck["flagReasonSummary"],
                )
                notifyModerationQueueSubmission(
                    userInfo=user,
                    platformCode=platform,
                    tradeType=trade_type,
                    currencyCode=curr_code,
                    itemsList=cleanItems,
                    flagSummary=priceCheck["flagReasonSummary"],
                    isResubmission=False,
                )
                st.toast("🛡️ Submitted for moderator approval!")
                st.rerun()

            st.session_state["pendingListing"] = {
                "discordID": user["discord_id"],
                "platform": platform,
                "tradeType": trade_type,
                "currencyCode": curr_code,
                "currencyLabel": currency,
                "items": cleanItems,
                "bundlePrice": bundle_price,
                "durationSeconds": publishGraceSeconds,
                "publishAt": time.time() + publishGraceSeconds,
                "paused": False,
            }
            st.rerun()


def injectGraceCardCSS() -> None:
    """Positions the floating grace-period card in the bottom-right corner."""
    st.markdown(
        """
        <style>
        .st-key-graceTimerCard {
            position: fixed;
            bottom: 1rem;
            right: 1rem;
            width: min(340px, calc(100vw - 2rem));
            z-index: 9999;
            background: var(--secondary-background-color, #141e29);
            border: 1px solid rgba(242, 193, 78, 0.35);
            border-radius: 14px;
            padding: 0.9rem 1rem;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def formatPendingSummary(stagedListing: dict) -> str:
    itemCount = len(stagedListing["items"])
    itemLabel = "item" if itemCount == 1 else "items"
    return (
        f"**{stagedListing['tradeType']}** • {stagedListing['platform']} "
        f"• {itemCount} {itemLabel} ({stagedListing['currencyCode']})"
    )


@st.fragment(run_every=1)
def renderGraceTimerOverlay() -> None:
    """
    Renders a lightweight floating bottom-right countdown card during the grace period.
    Buttons are ordered Edit | Discard | Post now to separate Edit and Post now cleanly.
    """
    stagedListing = st.session_state.get("pendingListing")
    if not stagedListing or stagedListing.get("paused"):
        return

    remainingSeconds = stagedListing["publishAt"] - time.time()
    if remainingSeconds <= 0:
        if commitPendingListing():
            st.rerun(scope="app")
        return

    injectGraceCardCSS()
    with st.container(key="graceTimerCard"):
        st.markdown("⏳ **Publishing Listing...**")
        st.caption(formatPendingSummary(stagedListing))
        st.markdown(
            buildCountdownRingSVG(remainingSeconds, int(stagedListing["durationSeconds"])),
            unsafe_allow_html=True,
        )
        colEdit, colDiscard, colPostNow = st.columns([1, 1, 1.15])
        with colEdit:
            if st.button(
                "✏️ Edit",
                width="stretch",
                key="btnEditPendingListing",
            ):
                stagedListing["paused"] = True
                st.session_state["dialogNonce"] += 1
                st.session_state["reopenDraftDialog"] = True
                st.rerun(scope="app")
        with colDiscard:
            if st.button("Discard", width="stretch", key="btnDiscardPendingListing"):
                st.session_state["pendingListing"] = None
                st.rerun(scope="app")
        with colPostNow:
            if st.button(
                "Post now",
                type="primary",
                width="stretch",
                key="btnPostNowPendingListing",
            ):
                if commitPendingListing(forcePublish=True):
                    st.rerun(scope="app")


def renderPausedDraftOverlay() -> None:
    """Static (non-polling) floating card shown when a pending draft is paused for editing."""
    stagedListing = st.session_state.get("pendingListing")
    if not stagedListing or not stagedListing.get("paused"):
        return

    injectGraceCardCSS()
    with st.container(key="graceTimerCard"):
        st.markdown("⏸️ **Listing Draft Paused**")
        st.caption(formatPendingSummary(stagedListing))
        st.caption("Edit and re-submit to start a fresh countdown, or discard.")
        colEdit, colDiscard, colPostNow = st.columns([1, 1, 1.15])
        with colEdit:
            if st.button("✏️ Edit", width="stretch", key="btnResumeDraft"):
                st.session_state["dialogNonce"] += 1
                st.session_state["reopenDraftDialog"] = True
                st.rerun(scope="app")
        with colDiscard:
            if st.button("Discard", width="stretch", key="btnDiscardPausedDraft"):
                st.session_state["pendingListing"] = None
                st.rerun(scope="app")
        with colPostNow:
            if st.button(
                "Post now",
                type="primary",
                width="stretch",
                key="btnPostNowPausedDraft",
            ):
                if commitPendingListing(forcePublish=True):
                    st.rerun(scope="app")


# Auto-commit immediately if a pending listing expired prior to a page reload
if user and st.session_state.get("pendingListing"):
    commitPendingListing()

# Re-open dialog pre-filled if user clicked Edit from the grace timer overlay
if user and st.session_state.get("reopenDraftDialog"):
    st.session_state["reopenDraftDialog"] = False
    if st.session_state.get("pendingListing"):
        new_listing_dialog(draftData=st.session_state["pendingListing"])


def formatPosterAttribution(posterRecord: dict) -> str:
    """
    Formats poster display with clickable Discord/Reddit profile links and Fallout 76 IGN.
    Example: [Chipnstein](https://discord.com/users/...) **(IGN: FalloutGhoul231)** • [u/genericredditor](...)
    """
    rawUserID = str(posterRecord.get("discord_id") or "")
    rawDisplay = str(posterRecord.get("global_name") or posterRecord.get("username") or "Unknown")
    safeDisplay = rawDisplay.replace("[", "").replace("]", "")

    if rawUserID.startswith("reddit:"):
        rawRedditPrimary = str(posterRecord.get("username") or rawDisplay).lstrip("u/")
        primaryLink = f"[u/{rawRedditPrimary}](https://www.reddit.com/u/{quote(rawRedditPrimary, safe='')})"
    elif rawUserID.isdigit():
        primaryLink = f"[{safeDisplay}](https://discord.com/users/{rawUserID})"
    else:
        primaryLink = f"**{safeDisplay}**"

    parts = [primaryLink]
    rawIGN = (posterRecord.get("ign") or "").strip()
    if rawIGN:
        safeIGN = rawIGN.replace("*", "").replace("[", "").replace("]", "")
        parts.append(f"**(IGN: {safeIGN})**")

    rawReddit = (posterRecord.get("reddit_username") or "").strip()
    if rawReddit and not rawUserID.startswith("reddit:"):
        safeReddit = rawReddit.replace("[", "").replace("]", "")
        parts.append(f"• [u/{safeReddit}](https://www.reddit.com/u/{quote(rawReddit, safe='')})")

    return " ".join(parts)


def formatPosterAttributionHTML(posterRecord: dict) -> str:
    """
    HTML-safe variant of formatPosterAttribution for use inside block HTML headers.
    Renders clickable Discord/Reddit links (opening in a new tab) and bold IGN.
    """
    rawUserID = str(posterRecord.get("discord_id") or "")
    rawDisplay = str(posterRecord.get("global_name") or posterRecord.get("username") or "Unknown")

    if rawUserID.startswith("reddit:"):
        rawRedditPrimary = str(posterRecord.get("username") or rawDisplay).lstrip("u/")
        redditURL = f"https://www.reddit.com/u/{quote(rawRedditPrimary, safe='')}"
        primaryHTML = (
            f"<a href='{redditURL}' target='_blank' rel='noopener noreferrer'>"
            f"u/{escape(rawRedditPrimary)}</a>"
        )
    elif rawUserID.isdigit():
        discordURL = f"https://discord.com/users/{rawUserID}"
        primaryHTML = (
            f"<a href='{discordURL}' target='_blank' rel='noopener noreferrer'>"
            f"{escape(rawDisplay)}</a>"
        )
    else:
        primaryHTML = f"<strong>{escape(rawDisplay)}</strong>"

    parts = [primaryHTML]
    rawIGN = (posterRecord.get("ign") or "").strip()
    if rawIGN:
        parts.append(f"<strong>(IGN: {escape(rawIGN)})</strong>")

    rawReddit = (posterRecord.get("reddit_username") or "").strip()
    if rawReddit and not rawUserID.startswith("reddit:"):
        redditURL = f"https://www.reddit.com/u/{quote(rawReddit, safe='')}"
        parts.append(
            f"• <a href='{redditURL}' target='_blank' rel='noopener noreferrer'>"
            f"u/{escape(rawReddit)}</a>"
        )

    return " ".join(parts)


@st.dialog("Profile & Contact Settings", width="medium")
def profileSettingsDialog() -> None:
    if not user:
        return

    st.caption(
        "Set your Fallout 76 **IGN** and optional **Reddit username** so buyers can reach you "
        "on Discord, Reddit, or in-game."
    )
    ignInput = st.text_input(
        "Fallout 76 In-Game Name (IGN)",
        value=user.get("ign") or "",
        max_chars=40,
        placeholder="e.g. FalloutGhoul231",
        key="profileIGNInput",
    )
    redditInput = st.text_input(
        "Reddit Username (optional)",
        value=user.get("reddit_username") or "",
        max_chars=40,
        placeholder="e.g. genericredditor (no u/ needed)",
        key="profileRedditInput",
    )

    cleanRedditPreview = redditInput.strip()
    for prefix in ("https://www.reddit.com/u/", "https://reddit.com/u/", "/u/", "u/", "@"):
        if cleanRedditPreview.lower().startswith(prefix):
            cleanRedditPreview = cleanRedditPreview[len(prefix) :].strip()
            break
    cleanRedditPreview = cleanRedditPreview.strip("/") or None

    previewRecord = {
        "discord_id": user["discord_id"],
        "username": user["username"],
        "global_name": user.get("global_name"),
        "ign": ignInput.strip() or None,
        "reddit_username": cleanRedditPreview,
    }
    st.markdown(f"**Listing preview:** Posted by {formatPosterAttribution(previewRecord)}")

    st.divider()
    colCancel, colSave = st.columns(2)
    with colCancel:
        if st.button("Cancel", width="stretch", key="profileCancelBtn"):
            st.rerun()
    with colSave:
        if st.button("Save Profile", type="primary", width="stretch", key="profileSaveBtn"):
            updatedUser = db.updateUserProfile(
                userID=user["discord_id"],
                userIGN=ignInput,
                redditUsername=redditInput,
            )
            st.session_state["discord_user"] = updatedUser
            st.toast("✅ Profile updated!")
            st.rerun()


# --- Page Header & Auth / Action Bar ---
if user:
    hasPendingListing = st.session_state.get("pendingListing") is not None
    userIsApprover = isApproverUser(user)
    userQuota = db.getUserPostingQuota(user["discord_id"], isExempt=userIsApprover)
    disableNewListing = hasPendingListing or not userQuota["canPost"]
    if hasPendingListing:
        newListingHelp = "Finish or discard your pending draft first"
    elif not userQuota["canPost"]:
        newListingHelp = userQuota["blockReason"]
    else:
        newListingHelp = None

    c_btn, c_user, c_profile, c_out = st.columns([1.8, 3.2, 1.1, 1.0])
    with c_btn:
        if st.button(
            "➕ New Listing",
            type="primary",
            disabled=disableNewListing,
            help=newListingHelp,
        ):
            st.session_state["dialogNonce"] += 1
            new_listing_dialog()
    with c_user:
        ignSummary = f" • IGN: **{user['ign']}**" if user.get("ign") else " • *No IGN set*"
        redditSummary = f" • `u/{user['reddit_username']}`" if user.get("reddit_username") else ""
        quotaSummary = (
            ""
            if userIsApprover
            else f" • Slots: **{userQuota['activeAndPending']}/{userQuota['maxConcurrent']}** "
            f"(24h: {userQuota['createdLast24h']}/{userQuota['maxPer24h']})"
        )
        st.caption(
            f"Logged in as **{user['global_name']}** (`@{user['username']}`){ignSummary}{redditSummary}{quotaSummary}"
        )
    with c_profile:
        if st.button("Profile", width="stretch", key="btnOpenProfile"):
            profileSettingsDialog()
    with c_out:
        if st.button("Log out", width="stretch"):
            st.session_state["pendingListing"] = None
            logout_discord()
    if not userQuota["canPost"]:
        st.info(userQuota["blockReason"], icon="⏳")
else:
    renderDiscordLoginButton("🔐 Login with Discord to Post")

if user and st.session_state.get("pendingListing"):
    if st.session_state["pendingListing"].get("paused"):
        renderPausedDraftOverlay()
    else:
        renderGraceTimerOverlay()

st.divider()

def formatPriceText(priceVal: float | None, currCode: str) -> str:
    """Formats numeric prices cleanly without trailing zeroes; renders None as '—'."""
    if priceVal is None:
        return "—"
    roundedVal = round(float(priceVal), 2)
    if roundedVal.is_integer():
        return f"{int(roundedVal):,} {currCode}"
    return f"{roundedVal:,.2f}".rstrip("0").rstrip(".") + f" {currCode}"


def formatTimestampUTC(isoText: str | None) -> str:
    if not isoText:
        return ""
    return isoText[:16].replace("T", " ") + " UTC"


def formatRelativeTimeAgo(isoText: str | None) -> str:
    """Formats an ISO UTC timestamp as 'just now' or 'X minute(s)/hour(s)/day(s) ago'."""
    if not isoText:
        return ""
    try:
        parsedDT = datetime.fromisoformat(isoText)
        if parsedDT.tzinfo is None:
            parsedDT = parsedDT.replace(tzinfo=timezone.utc)
        elapsedSeconds = max(0, int((datetime.now(timezone.utc) - parsedDT).total_seconds()))
    except ValueError:
        return ""

    if elapsedSeconds < 60:
        return "just now"
    if elapsedSeconds < 3600:
        minsVal = elapsedSeconds // 60
        return f"{minsVal} {'minute' if minsVal == 1 else 'minutes'} ago"
    if elapsedSeconds < 86400:
        hoursVal = elapsedSeconds // 3600
        return f"{hoursVal} {'hour' if hoursVal == 1 else 'hours'} ago"
    daysVal = elapsedSeconds // 86400
    return f"{daysVal} {'day' if daysVal == 1 else 'days'} ago"


def filterAndSortListings(
    listingEntries: list[dict],
    searchQuery: str,
    platformFilter: str,
    tradeTypeFilter: str,
    currencyFilter: str,
    sortOption: str,
    isArchived: bool = False,
) -> list[dict]:
    """Filters listings by metadata + item name and applies timestamp or price sorting."""
    cleanQuery = (searchQuery or "").strip().lower()
    matchedEntries: list[dict] = []

    for entry in listingEntries:
        if platformFilter != "All" and entry["platform"] != platformFilter:
            continue
        if tradeTypeFilter != "All" and entry["trade_type"] != tradeTypeFilter:
            continue
        if currencyFilter != "All" and entry["currency"] != currencyFilter:
            continue
        if cleanQuery:
            hasItemMatch = any(
                cleanQuery in str(itemRow.get("item_name", "")).lower()
                for itemRow in entry.get("items", [])
            )
            if not hasItemMatch:
                continue
        matchedEntries.append(entry)

    if sortOption == "Newest Posted":
        return sorted(matchedEntries, key=lambda e: e.get("created_at") or "", reverse=True)

    if sortOption == "Recently Updated":
        timeField = "archived_at" if isArchived else "updated_at"
        return sorted(
            matchedEntries,
            key=lambda e: e.get(timeField) or e.get("created_at") or "",
            reverse=True,
        )

    priceSortMap = {
        "Price Each: Low → High": ("price_each", False),
        "Price Each: High → Low": ("price_each", True),
        "Price Lot: Low → High": ("price_lot", False),
        "Price Lot: High → Low": ("price_lot", True),
    }
    if sortOption not in priceSortMap:
        return matchedEntries

    priceField, isDescending = priceSortMap[sortOption]

    def _entryPriceSortKey(entry: dict) -> tuple[int, float]:
        candidateItems = entry.get("items", [])
        if not isArchived:
            activeOnly = [r for r in candidateItems if int(r.get("quantity", 0)) > 0]
            if activeOnly:
                candidateItems = activeOnly
        if cleanQuery:
            matchingOnly = [
                r for r in candidateItems if cleanQuery in str(r.get("item_name", "")).lower()
            ]
            if matchingOnly:
                candidateItems = matchingOnly

        numericPrices = [
            float(r[priceField]) for r in candidateItems if r.get(priceField) is not None
        ]
        if not numericPrices:
            # Always place listings lacking the requested price field at the bottom
            return (1, 0.0)
        targetPrice = max(numericPrices) if isDescending else min(numericPrices)
        return (0, -targetPrice if isDescending else targetPrice)

    def _itemPriceSortKey(itemRow: dict) -> tuple[int, float]:
        rawVal = itemRow.get(priceField)
        if rawVal is None:
            return (1, 0.0)
        numVal = float(rawVal)
        return (0, -numVal if isDescending else numVal)

    sortedEntries = sorted(matchedEntries, key=_entryPriceSortKey)
    # Also order items inside each card along the selected price axis without mutating originals
    resultEntries: list[dict] = []
    for entry in sortedEntries:
        copiedEntry = dict(entry)
        copiedEntry["items"] = sorted(entry.get("items", []), key=_itemPriceSortKey)
        resultEntries.append(copiedEntry)
    return resultEntries


@st.dialog("Update Listing — Partial Sale", width="medium")
def partialSaleDialog(listingData: dict, itemData: dict) -> None:
    listingID = int(listingData["id"])
    itemID = int(itemData["item_id"])
    currCode = listingData["currency"]
    currentQty = int(itemData["quantity"])
    originalQty = int(itemData["original_qty"])

    st.markdown(f"**{itemData['item_name']}**")
    st.caption(
        f"Currently active: **{currentQty:,}** (Original: {originalQty:,}) • "
        f"Price Each: **{formatPriceText(itemData['price_each'], currCode)}** • "
        f"Price Lot: **{formatPriceText(itemData['price_lot'], currCode)}**"
    )

    newQty = st.number_input(
        "New Remaining Active Quantity (downward only)",
        min_value=1,
        max_value=currentQty - 1,
        value=currentQty - 1,
        step=1,
        format="%d",
        key=f"partialNewQty_{listingID}_{itemID}",
    )
    st.caption("Selling all remaining units? Close this window and click **✅ Done** instead.")

    soldDelta = currentQty - int(newQty)
    unitPrice, _, _ = resolveUnitPrice(
        priceEach=itemData["price_each"],
        priceLot=itemData["price_lot"],
        itemQty=currentQty,
        pricingMode="AUTO",
    )
    if unitPrice is not None:
        st.info(
            f"Will record **{soldDelta:,} sold** at **{formatPriceText(unitPrice, currCode)}** each "
            f"(Total: **{formatPriceText(unitPrice * soldDelta, currCode)}**) in Trading history. "
            f"**{int(newQty):,}** will remain active."
        )
    else:
        st.info(
            f"Will record **{soldDelta:,} sold** (unpriced) in Trading history. "
            f"**{int(newQty):,}** will remain active."
        )

    # Clear existing bulk price when a lot is split, with a soft warning so user can re-enter one
    newPriceLot = None
    if itemData["price_lot"] is not None:
        st.warning(
            "Bulk lot price was cleared because this sale was split. "
            "Enter a new bulk lot price for the remaining quantity below, or leave blank.",
            icon="⚠️",
        )
        newPriceLot = st.number_input(
            f"New Price Lot for remaining {int(newQty):,} ({currCode}, optional)",
            min_value=0.0,
            value=None,
            step=1.0,
            placeholder="Cleared — leave blank or enter new lot price",
            key=f"partialNewLot_{listingID}_{itemID}",
        )

    st.divider()
    colCancel, colConfirm = st.columns(2)
    with colCancel:
        if st.button("Cancel", width="stretch", key=f"partialCancel_{listingID}_{itemID}"):
            st.rerun()
    with colConfirm:
        if st.button(
            "Confirm Partial Sale",
            type="primary",
            width="stretch",
            key=f"partialConfirm_{listingID}_{itemID}",
        ):
            try:
                db.recordPartialSale(
                    listingID=listingID,
                    itemID=itemID,
                    discordID=user["discord_id"],
                    newQty=int(newQty),
                    newPriceLot=newPriceLot,
                )
            except (PermissionError, ValueError) as err:
                st.error(str(err))
                return
            st.toast(f"📉 Recorded {soldDelta:,}× {itemData['item_name']} sold!")
            st.rerun()


@st.dialog("Mark Item as Completed", width="medium")
def completeItemDialog(listingData: dict, itemData: dict) -> None:
    listingID = int(listingData["id"])
    itemID = int(itemData["item_id"])
    currCode = listingData["currency"]
    remainingQty = int(itemData["quantity"])
    activeItemsLeft = sum(1 for row in listingData["items"] if int(row["quantity"]) > 0)

    st.markdown(f"**{itemData['item_name']}** — **{remainingQty:,}** remaining")
    st.caption(
        f"Price Each: **{formatPriceText(itemData['price_each'], currCode)}** • "
        f"Price Lot: **{formatPriceText(itemData['price_lot'], currCode)}**"
    )

    hasBothPrices = (
        itemData["price_each"] is not None
        and itemData["price_lot"] is not None
        and remainingQty > 1
    )

    pricingMode = "AUTO"
    customTotal = None

    if hasBothPrices:
        bulkUnitVal = float(itemData["price_lot"]) / remainingQty
        midUnitVal = (float(itemData["price_each"]) + bulkUnitVal) / 2.0

        priceChoice = st.radio(
            "How was the remaining quantity sold?",
            options=[
                f"Unit Price ({formatPriceText(itemData['price_each'], currCode)} each)",
                f"Bulk / Lot Price ({formatPriceText(itemData['price_lot'], currCode)} total → {formatPriceText(bulkUnitVal, currCode)} each)",
                f"Mix of Unit & Bulk (default average: {formatPriceText(midUnitVal, currCode)} each)",
            ],
            key=f"compItemMode_{listingID}_{itemID}",
        )

        if priceChoice.startswith("Unit"):
            pricingMode = "UNIT"
        elif priceChoice.startswith("Bulk"):
            pricingMode = "BULK"
        else:
            pricingMode = "MIX"
            customTotal = st.number_input(
                f"Actual Total Received ({currCode}, optional)",
                min_value=0.0,
                value=None,
                step=1.0,
                placeholder=f"Leave blank to use average ({formatPriceText(midUnitVal, currCode)} each)",
                key=f"compItemCustom_{listingID}_{itemID}",
            )

    unitPrice, totalPrice, resolvedMode = resolveUnitPrice(
        priceEach=itemData["price_each"],
        priceLot=itemData["price_lot"],
        itemQty=remainingQty,
        pricingMode=pricingMode,
        customTotal=customTotal,
    )

    if unitPrice is not None:
        st.info(
            f"Logging **{remainingQty:,} completed** at **{formatPriceText(unitPrice, currCode)}** each "
            f"(Total: **{formatPriceText(totalPrice, currCode)}**, mode: `{resolvedMode}`)."
        )
    else:
        st.info(f"Logging **{remainingQty:,} completed** (unpriced).")

    if activeItemsLeft == 1:
        st.caption(
            "🔒 This is the last active item — confirming will auto-archive this listing as **COMPLETED**."
        )

    st.divider()
    colCancel, colConfirm = st.columns(2)
    with colCancel:
        if st.button("Cancel", width="stretch", key=f"compItemCancel_{listingID}_{itemID}"):
            st.rerun()
    with colConfirm:
        if st.button(
            "Confirm Completion",
            type="primary",
            width="stretch",
            key=f"compItemConfirm_{listingID}_{itemID}",
        ):
            try:
                resultInfo = db.markItemCompleted(
                    listingID=listingID,
                    itemID=itemID,
                    discordID=user["discord_id"],
                    pricingMode=pricingMode,
                    customTotal=customTotal,
                )
            except (PermissionError, ValueError) as err:
                st.error(str(err))
                return

            if resultInfo["archived"]:
                st.toast("✅ All items completed — listing archived!")
            else:
                st.toast(f"✅ Marked {itemData['item_name']} completed!")
            st.rerun()


@st.dialog("Complete Entire Trade — Are you sure?", width="medium")
def completeListingDialog(listingData: dict) -> None:
    listingID = int(listingData["id"])
    currCode = listingData["currency"]
    remainingItems = [row for row in listingData["items"] if int(row["quantity"]) > 0]

    st.markdown(
        f"Are you sure you want to mark all **{len(remainingItems)}** remaining item(s) "
        "in this listing as **Completed / Verified**?"
    )

    itemPricingOverrides: dict[int, dict] = {}
    for itemRow in remainingItems:
        itemID = int(itemRow["item_id"])
        remQty = int(itemRow["quantity"])
        hasBothPrices = (
            itemRow["price_each"] is not None
            and itemRow["price_lot"] is not None
            and remQty > 1
        )
        with st.container(border=True):
            st.markdown(
                f"**{itemRow['item_name']}** — **{remQty:,}** remaining • "
                f"Each: {formatPriceText(itemRow['price_each'], currCode)} • "
                f"Lot: {formatPriceText(itemRow['price_lot'], currCode)}"
            )
            if hasBothPrices:
                modeLabel = (
                    st.segmented_control(
                        "Sale pricing",
                        options=["Unit", "Bulk", "Mix"],
                        default="Bulk",
                        key=f"compAllMode_{listingID}_{itemID}",
                    )
                    or "Bulk"
                )
                customVal = None
                if modeLabel == "Mix":
                    customVal = st.number_input(
                        f"Optional Total Received ({currCode})",
                        min_value=0.0,
                        value=None,
                        step=1.0,
                        placeholder="Leave blank to average unit & bulk prices",
                        key=f"compAllCustom_{listingID}_{itemID}",
                    )
                itemPricingOverrides[itemID] = {
                    "pricingMode": modeLabel.upper(),
                    "customTotal": customVal,
                }

    st.caption(
        "🔒 Once confirmed, this listing will be moved permanently to the locked **Archived** history as **COMPLETED**."
    )
    st.divider()
    colCancel, colConfirm = st.columns(2)
    with colCancel:
        if st.button("Cancel", width="stretch", key=f"compAllCancel_{listingID}"):
            st.rerun()
    with colConfirm:
        if st.button(
            "Yes, Complete Trade",
            type="primary",
            width="stretch",
            key=f"compAllConfirm_{listingID}",
        ):
            try:
                db.completeEntireListing(
                    listingID=listingID,
                    discordID=user["discord_id"],
                    itemPricingOverrides=itemPricingOverrides,
                )
            except (PermissionError, ValueError) as err:
                st.error(str(err))
                return
            st.toast("✅ Entire trade completed and archived!")
            st.rerun()


@st.dialog("Cancel Trade — Are you sure?", width="medium")
def cancelListingDialog(listingData: dict) -> None:
    listingID = int(listingData["id"])
    hasSales = bool(listingData.get("has_sales"))
    remainingItems = [row for row in listingData["items"] if int(row["quantity"]) > 0]

    if hasSales:
        st.warning(
            "This listing already has completed sales. Cancelling will archive it as "
            "**PARTIALLY COMPLETE** — completed sales remain preserved in verified trade history, "
            "and all remaining unsold quantities below will be removed.",
            icon="⚠️",
        )
    else:
        st.warning(
            "Are you sure you want to cancel this listing? It will be archived as "
            "**CANCELLED** and all unsold quantities below will be removed from active listings.",
            icon="⚠️",
        )

    for itemRow in remainingItems:
        st.markdown(f"- **{itemRow['item_name']}** ({int(itemRow['quantity']):,} unsold)")

    st.divider()
    colKeep, colCancelTrade = st.columns(2)
    with colKeep:
        if st.button("Keep Active", width="stretch", key=f"cancelKeep_{listingID}"):
            st.rerun()
    with colCancelTrade:
        if st.button(
            "Yes, Cancel Trade",
            type="primary",
            width="stretch",
            key=f"cancelConfirm_{listingID}",
        ):
            try:
                resultInfo = db.cancelListing(
                    listingID=listingID,
                    discordID=user["discord_id"],
                )
            except (PermissionError, ValueError) as err:
                st.error(str(err))
                return
            statusLabel = resultInfo["finalStatus"].replace("_", " ")
            st.toast(f"Archive saved as {statusLabel}.")
            st.rerun()


def buildActiveItemRowHTML(itemRow: dict, currCode: str, isOwnerRow: bool = False) -> str:
    """Builds a responsive HTML row for an Active listing item (table on desktop, labeled card on mobile)."""
    activeQty = int(itemRow["quantity"])
    origQty = int(itemRow["original_qty"])
    compQty = int(itemRow["completed_qty"])
    isItemDone = activeQty == 0

    safeName = escape(str(itemRow["item_name"]))
    safeEach = escape(formatPriceText(itemRow["price_each"], currCode))
    safeLot = escape(formatPriceText(itemRow["price_lot"], currCode))

    if isItemDone:
        nameHTML = f"<s>{safeName}</s>"
        qtyHTML = f"✅ <s>{origQty:,}</s> <span class='m76-muted-note'>(Completed)</span>"
        eachHTML = f"<s>{safeEach}</s>"
        lotHTML = f"<s>{safeLot}</s>"
    else:
        nameHTML = f"<strong>{safeName}</strong>"
        if compQty > 0:
            qtyHTML = (
                f"<strong>{activeQty:,}</strong> left "
                f"<span class='m76-muted-note'>({compQty:,}/{origQty:,} sold)</span>"
            )
        else:
            qtyHTML = f"{activeQty:,}"
        eachHTML = safeEach
        lotHTML = safeLot

    rowClass = "m76-active-grid m76-item-row-owner" if isOwnerRow else "m76-active-grid m76-item-row"
    if isItemDone:
        rowClass += " m76-item-done"

    return (
        f"<div class='{rowClass}'>"
        f"<div class='m76-item-name'>{nameHTML}</div>"
        f"<div class='m76-cell'><span class='m76-cell-label'>Quantity</span>"
        f"<span class='m76-cell-val'>{qtyHTML}</span></div>"
        f"<div class='m76-cell'><span class='m76-cell-label'>Price Each</span>"
        f"<span class='m76-cell-val'>{eachHTML}</span></div>"
        f"<div class='m76-cell'><span class='m76-cell-label'>Price Lot</span>"
        f"<span class='m76-cell-val'>{lotHTML}</span></div>"
        f"</div>"
    )


def buildArchivedItemsTableHTML(archivedItems: list[dict], currCode: str) -> str:
    """Builds a responsive HTML table for Archived listing snapshots (6-col desktop, labeled card mobile)."""
    headerHTML = (
        "<div class='m76-archived-grid m76-table-hdr m76-desktop-only'>"
        "<div>Item</div>"
        "<div>Original</div>"
        "<div>Completed</div>"
        "<div>Cancelled</div>"
        "<div>Price Each</div>"
        "<div>Price Lot</div>"
        "</div>"
    )

    rowChunks: list[str] = []
    for snap in archivedItems:
        origQty = int(snap["original_qty"])
        compQty = int(snap["completed_qty"])
        cancQty = int(snap["cancelled_qty"])
        safeName = escape(str(snap["item_name"]))
        isFullyCompleted = compQty == origQty
        nameHTML = f"<s>{safeName}</s>" if isFullyCompleted else f"<strong>{safeName}</strong>"
        safeEach = escape(formatPriceText(snap["price_each"], currCode))
        safeLot = escape(formatPriceText(snap["price_lot"], currCode))
        rowClass = "m76-archived-grid m76-item-row" + (" m76-item-done" if isFullyCompleted else "")

        rowChunks.append(
            f"<div class='{rowClass}'>"
            f"<div class='m76-item-name'>{nameHTML}</div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Original</span>"
            f"<span class='m76-cell-val'>{origQty:,}</span></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Completed</span>"
            f"<span class='m76-cell-val'>{compQty:,}</span></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Cancelled</span>"
            f"<span class='m76-cell-val'>{cancQty:,}</span></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Price Each</span>"
            f"<span class='m76-cell-val'>{safeEach}</span></div>"
            f"<div class='m76-cell'><span class='m76-cell-label'>Price Lot</span>"
            f"<span class='m76-cell-val'>{safeLot}</span></div>"
            f"</div>"
        )

    return f"<div class='m76-listing-table'>{headerHTML}{''.join(rowChunks)}</div>"


def renderUserModerationStatusPanel() -> None:
    """Shows the signed-in user's own PENDING_APPROVAL and REJECTED listings above the Active feed."""
    if not user:
        return
    userReviewRows = db.getUserPendingAndRejectedListings(user["discord_id"], limit=10)
    if not userReviewRows:
        return

    with st.expander(
        f"🛡️ Your Listings Under Review / Rejected ({len(userReviewRows)})",
        expanded=True,
        key="userReviewStatusExpander",
    ):
        for revListing in userReviewRows:
            revID = int(revListing["id"])
            currCode = revListing["currency"]
            isPending = revListing["status"] == "PENDING_APPROVAL"
            statusPill = (
                buildPillHTML("⏳ PENDING APPROVAL", "partial")
                if isPending
                else buildPillHTML("✕ REJECTED", "cancelled")
            )
            tradeVariant = "wts" if revListing["trade_type"] == "WTS" else "wtb"
            tradePill = buildPillHTML(revListing["trade_type"], tradeVariant)
            platPill = buildPlatformPillHTML(revListing["platform"])
            currPill = buildPillHTML(currCode, "currency")
            postedUTC = formatTimestampUTC(revListing.get("created_at"))

            with st.container(border=True):
                colRevHdr, colRevAct = st.columns([3.6, 2.1], vertical_alignment="center")
                with colRevHdr:
                    st.markdown(
                        f"<div class='m76-listing-header'>{statusPill} {tradePill} {platPill} {currPill}</div>",
                        unsafe_allow_html=True,
                    )
                    st.caption(f"Submitted {postedUTC}")
                with colRevAct:
                    if isPending:
                        if st.button(
                            "✖ Withdraw",
                            width="stretch",
                            help="Cancel this pending listing so you can fix prices and repost",
                            key=f"btnWithdrawPending_{revID}",
                        ):
                            db.withdrawPendingListing(revID, user["discord_id"])
                            st.toast("Pending listing withdrawn.")
                            st.rerun()
                    else:
                        btnEditCol, btnDismissCol = st.columns(2)
                        with btnEditCol:
                            if st.button(
                                "✏️ Edit",
                                type="primary",
                                width="stretch",
                                help="Edit prices and publish immediately (if in range) or resubmit for review",
                                key=f"btnEditRejected_{revID}",
                            ):
                                st.session_state["dialogNonce"] += 1
                                resubmitDraft = {
                                    "resubmitListingID": revID,
                                    "rejectionNote": revListing.get("review_note"),
                                    "tradeType": revListing["trade_type"],
                                    "currencyLabel": "Leaders (L)" if currCode == "L" else "Caps (c)",
                                    "platform": revListing["platform"],
                                    "bundlePrice": revListing.get("bundle_price"),
                                    "items": [
                                        {
                                            "Item": it["item_name"],
                                            "Quantity": int(it.get("original_qty") or it.get("quantity") or 1),
                                            "Price Each": it.get("price_each"),
                                            "Price Lot": it.get("price_lot"),
                                        }
                                        for it in revListing["items"]
                                    ],
                                }
                                new_listing_dialog(draftData=resubmitDraft)
                        with btnDismissCol:
                            if st.button(
                                "✖ Cancel",
                                width="stretch",
                                help="Dismiss and remove this rejected listing from your panel",
                                key=f"btnDismissRejected_{revID}",
                            ):
                                db.dismissRejectedListing(revID, user["discord_id"])
                                st.toast("Rejected listing cancelled.")
                                st.rerun()

                if revListing.get("flag_reason"):
                    st.caption(f"**Price flag:** {revListing['flag_reason']}")
                if not isPending and revListing.get("review_note"):
                    st.error(f"**Moderator note:** {revListing['review_note']}")

                publicHdrHTML = (
                    "<div class='m76-active-grid m76-table-hdr m76-desktop-only'>"
                    "<div>Item</div><div>Quantity</div><div>Price Each</div><div>Price Lot</div>"
                    "</div>"
                )
                publicRowsHTML = "".join(
                    buildActiveItemRowHTML(itemRow, currCode, isOwnerRow=False)
                    for itemRow in revListing["items"]
                )
                st.markdown(
                    f"<div class='m76-listing-table'>{publicHdrHTML}{publicRowsHTML}</div>",
                    unsafe_allow_html=True,
                )


def renderActiveListingsFeed(
    onlyMine: bool,
    searchQuery: str,
    platformFilter: str,
    tradeTypeFilter: str,
    currencyFilter: str,
    sortOption: str,
) -> None:
    renderUserModerationStatusPanel()
    activeListings = db.getActiveListingsDetailed(limit=200)
    if onlyMine and user:
        activeListings = [
            entry for entry in activeListings if str(entry["discord_id"]) == str(user["discord_id"])
        ]

    totalBeforeFilter = len(activeListings)
    filteredListings = filterAndSortListings(
        listingEntries=activeListings,
        searchQuery=searchQuery,
        platformFilter=platformFilter,
        tradeTypeFilter=tradeTypeFilter,
        currencyFilter=currencyFilter,
        sortOption=sortOption,
        isArchived=False,
    )

    if totalBeforeFilter == 0:
        st.info("No active listings found.")
        return
    if not filteredListings:
        st.warning("No active listings match your current filters.")
        return

    st.caption(f"Showing **{len(filteredListings):,}** of **{totalBeforeFilter:,}** active listing(s)")

    for listing in filteredListings:
        listingID = int(listing["id"])
        currCode = listing["currency"]
        isOwner = bool(user and str(user["discord_id"]) == str(listing["discord_id"]))

        tradeVariant = "wts" if listing["trade_type"] == "WTS" else "wtb"
        badgeHTML = buildPillHTML(listing["trade_type"], tradeVariant)
        platHTML = buildPlatformPillHTML(listing["platform"])
        currHTML = buildPillHTML(currCode, "currency")
        posterText = formatPosterAttributionHTML(listing)
        header = f"{badgeHTML} {platHTML} {currHTML} &nbsp;Posted by {posterText}"
        if listing["bundle_price"] is not None:
            bundlePill = buildPillHTML(
                f"🎁 Bundle All: {formatPriceText(listing['bundle_price'], currCode)}",
                "bundle",
            )
            header += f" &nbsp;{bundlePill}"
        if listing.get("has_sales"):
            partialPill = buildPillHTML("Partial sales recorded", "partial")
            header += f" &nbsp;{partialPill}"

        postedUTC = formatTimestampUTC(listing.get("created_at"))
        updatedRaw = listing.get("updated_at") or listing.get("created_at")
        postedAgoText = formatRelativeTimeAgo(listing.get("created_at"))

        with st.container(border=True):
            hdrLeftCol, hdrRightCol = st.columns([3.8, 1.4], vertical_alignment="center")
            with hdrLeftCol:
                st.markdown(f"<div class='m76-listing-header'>{header}</div>", unsafe_allow_html=True)
            with hdrRightCol:
                if postedAgoText:
                    st.markdown(
                        f"<div class='m76-align-right-desktop' style='opacity:0.75; font-size:0.85rem;'>"
                        f"🕒 Posted {postedAgoText}</div>",
                        unsafe_allow_html=True,
                    )

            if updatedRaw and updatedRaw != listing.get("created_at"):
                st.caption(f"Posted {postedUTC} • Last updated {formatTimestampUTC(updatedRaw)}")
            else:
                st.caption(f"Posted {postedUTC}")

            if isOwner:
                # Desktop-only 5-column header aligned with the [7.4, 2.2] owner item rows below
                ownerHdrHTML = (
                    "<div class='m76-owner-hdr-wrap m76-table-hdr m76-desktop-only'>"
                    "<div class='m76-active-grid'>"
                    "<div>Item</div><div>Quantity</div><div>Price Each</div><div>Price Lot</div>"
                    "</div>"
                    "<div>Actions</div>"
                    "</div>"
                )
                st.markdown(ownerHdrHTML, unsafe_allow_html=True)

                for itemRow in listing["items"]:
                    itemID = int(itemRow["item_id"])
                    activeQty = int(itemRow["quantity"])
                    isItemDone = activeQty == 0

                    colItemInfo, colItemActions = st.columns([7.4, 2.2], vertical_alignment="center")
                    with colItemInfo:
                        st.markdown(
                            buildActiveItemRowHTML(itemRow, currCode, isOwnerRow=True),
                            unsafe_allow_html=True,
                        )
                    with colItemActions:
                        if isItemDone:
                            st.markdown(
                                "<div class='m76-item-done-tag'>✅ Completed</div>",
                                unsafe_allow_html=True,
                            )
                        else:
                            btnSplitCol, btnDoneCol = st.columns(2)
                            with btnSplitCol:
                                if st.button(
                                    "📉 Split",
                                    width="stretch",
                                    disabled=activeQty <= 1,
                                    help=(
                                        "Record a partial sale (reduce quantity downward)"
                                        if activeQty > 1
                                        else "Only 1 unit left — use Done to complete"
                                    ),
                                    key=f"btnSplit_{listingID}_{itemID}",
                                ):
                                    partialSaleDialog(listing, itemRow)
                            with btnDoneCol:
                                if st.button(
                                    "✅ Done",
                                    width="stretch",
                                    help="Mark full remaining quantity as completed",
                                    key=f"btnCompleteItem_{listingID}_{itemID}",
                                ):
                                    completeItemDialog(listing, itemRow)
            else:
                publicHdrHTML = (
                    "<div class='m76-active-grid m76-table-hdr m76-desktop-only'>"
                    "<div>Item</div><div>Quantity</div><div>Price Each</div><div>Price Lot</div>"
                    "</div>"
                )
                publicRowsHTML = "".join(
                    buildActiveItemRowHTML(itemRow, currCode, isOwnerRow=False)
                    for itemRow in listing["items"]
                )
                st.markdown(
                    f"<div class='m76-listing-table'>{publicHdrHTML}{publicRowsHTML}</div>",
                    unsafe_allow_html=True,
                )

            if isOwner:
                st.divider()
                _, colCompleteAll, colCancelAll = st.columns([4.5, 2.2, 1.8])
                with colCompleteAll:
                    if st.button(
                        "✅ Complete Entire Trade",
                        type="primary",
                        width="stretch",
                        key=f"btnCompleteAll_{listingID}",
                    ):
                        completeListingDialog(listing)
                with colCancelAll:
                    if st.button(
                        "✖ Cancel Trade",
                        width="stretch",
                        key=f"btnCancelTrade_{listingID}",
                    ):
                        cancelListingDialog(listing)


def renderArchivedListingsFeed(
    onlyMine: bool,
    searchQuery: str,
    platformFilter: str,
    tradeTypeFilter: str,
    currencyFilter: str,
    sortOption: str,
) -> None:
    targetDiscordID = user["discord_id"] if (onlyMine and user) else None
    archivedListings = archiveDB.getArchivedListings(limit=200, discordID=targetDiscordID)
    totalBeforeFilter = len(archivedListings)

    filteredArchived = filterAndSortListings(
        listingEntries=archivedListings,
        searchQuery=searchQuery,
        platformFilter=platformFilter,
        tradeTypeFilter=tradeTypeFilter,
        currencyFilter=currencyFilter,
        sortOption=sortOption,
        isArchived=True,
    )

    if totalBeforeFilter == 0:
        st.info("No archived listings yet.")
        return
    if not filteredArchived:
        st.warning("No archived listings match your current filters.")
        return

    st.caption(f"Showing **{len(filteredArchived):,}** of **{totalBeforeFilter:,}** archived listing(s)")

    statusBadgeMap = {
        "COMPLETED": ("✓ COMPLETED", "completed"),
        "PARTIALLY_COMPLETE": ("PARTIALLY COMPLETE", "partial"),
        "CANCELLED": ("✕ CANCELLED", "cancelled"),
    }

    for entry in filteredArchived:
        currCode = entry["currency"]
        statusLabel, statusVariant = statusBadgeMap.get(
            entry["final_status"], (entry["final_status"], "platform")
        )
        statusPill = buildPillHTML(statusLabel, statusVariant)
        tradeVariant = "wts" if entry["trade_type"] == "WTS" else "wtb"
        tradePill = buildPillHTML(entry["trade_type"], tradeVariant)
        platPill = buildPlatformPillHTML(entry["platform"])
        currPill = buildPillHTML(currCode, "currency")
        posterText = formatPosterAttributionHTML(entry)
        postedTime = formatTimestampUTC(entry.get("created_at"))
        archivedTime = formatTimestampUTC(entry.get("archived_at"))
        postedAgoText = formatRelativeTimeAgo(entry.get("created_at"))

        header = f"{statusPill} {tradePill} {platPill} {currPill} &nbsp;Posted by {posterText}"
        if entry["bundle_price"] is not None:
            bundlePill = buildPillHTML(
                f"🎁 Bundle All: {formatPriceText(entry['bundle_price'], currCode)}",
                "bundle",
            )
            header += f" &nbsp;{bundlePill}"

        with st.container(border=True):
            hdrLeftCol, hdrRightCol = st.columns([3.8, 1.4], vertical_alignment="center")
            with hdrLeftCol:
                st.markdown(f"<div class='m76-listing-header'>{header}</div>", unsafe_allow_html=True)
            with hdrRightCol:
                if postedAgoText:
                    st.markdown(
                        f"<div class='m76-align-right-desktop' style='opacity:0.75; font-size:0.85rem;'>"
                        f"🕒 Posted {postedAgoText}</div>",
                        unsafe_allow_html=True,
                    )
            st.caption(f"🔒 Locked Archive • Posted {postedTime} • Finalized {archivedTime}")

            st.markdown(
                buildArchivedItemsTableHTML(entry["items"], currCode),
                unsafe_allow_html=True,
            )

            salesLog = entry.get("sales") or []
            if salesLog:
                with st.expander(f"Verified Sale Log ({len(salesLog)})"):
                    saleDisplayRows = [
                        {
                            "Sold At": formatTimestampUTC(s["sold_at"]),
                            "Item": s["item_name"],
                            "Sold Qty": int(s["sold_qty"]),
                            "Unit Price": formatPriceText(s["unit_price"], currCode),
                            "Total": formatPriceText(s["total_price"], currCode),
                            "Mode": s["pricing_mode"],
                        }
                        for s in salesLog
                    ]
                    st.dataframe(pd.DataFrame(saleDisplayRows), width="stretch", hide_index=True)


# --- Feed View Toggle (Active vs. Locked Archive) ---
colViewToggle, colMineFilter = st.columns([3, 2], vertical_alignment="center")
with colViewToggle:
    feedView = (
        st.segmented_control(
            "Listings View",
            options=["Active", "Archived"],
            default="Active",
            key="listingFeedView",
            label_visibility="collapsed",
        )
        or "Active"
    )
with colMineFilter:
    onlyMine = (
        st.checkbox("My listings only", value=False, key="listingOnlyMine") if user else False
    )

# --- Search Bar (always visible) + Collapsible Filters & Sort (open on Desktop, collapsed on Mobile) ---
listingSearchQuery = st.text_input(
    "Search item",
    placeholder="e.g. Coffee, Fixer, Plan, Glowing...",
    type="search",
    live="300ms",
    key="listingSearchQuery",
)

activeListingTags: list[str] = []
curListPlat = st.session_state.get("listingPlatformFilter", "All")
curListType = st.session_state.get("listingTypeFilter", "All")
curListCurr = st.session_state.get("listingCurrencyFilter", "All")
curListSort = st.session_state.get("listingSortOption", "Newest Posted")
if curListPlat != "All":
    activeListingTags.append(curListPlat)
if curListType != "All":
    activeListingTags.append(curListType)
if curListCurr != "All":
    activeListingTags.append(curListCurr)

activeListingCount = len(activeListingTags) + (1 if curListSort != "Newest Posted" else 0)
listingSummaryParts = activeListingTags + [curListSort]
listingExpanderLabel = (
    f"🎛️ Filters & Sort ({activeListingCount} active)  •  {' • '.join(listingSummaryParts)}"
    if activeListingCount > 0
    else f"🎛️ Filters & Sort  •  {curListSort}"
)

with st.expander(
    listingExpanderLabel,
    expanded=not isMobileRequest(),
    key="listingFiltersExpander",
):
    colPlatFilter, colTypeFilter, colCurrFilter, colSortBy = st.columns([1.0, 1.0, 1.0, 1.8])
    with colPlatFilter:
        listingPlatformFilter = st.selectbox(
            "Platform",
            options=["All", "PC", "PS", "XB"],
            key="listingPlatformFilter",
        )
    with colTypeFilter:
        listingTypeFilter = st.selectbox(
            "Type",
            options=["All", "WTS", "WTB"],
            key="listingTypeFilter",
        )
    with colCurrFilter:
        listingCurrencyFilter = st.selectbox(
            "Currency",
            options=["All", "L", "c"],
            key="listingCurrencyFilter",
        )
    with colSortBy:
        listingSortOption = st.selectbox(
            "Sort by",
            options=[
                "Newest Posted",
                "Recently Updated",
                "Price Each: Low → High",
                "Price Each: High → Low",
                "Price Lot: Low → High",
                "Price Lot: High → Low",
            ],
            key="listingSortOption",
        )

if feedView == "Active":
    renderActiveListingsFeed(
        onlyMine=onlyMine,
        searchQuery=listingSearchQuery,
        platformFilter=listingPlatformFilter,
        tradeTypeFilter=listingTypeFilter,
        currencyFilter=listingCurrencyFilter,
        sortOption=listingSortOption,
    )
else:
    renderArchivedListingsFeed(
        onlyMine=onlyMine,
        searchQuery=listingSearchQuery,
        platformFilter=listingPlatformFilter,
        tradeTypeFilter=listingTypeFilter,
        currencyFilter=listingCurrencyFilter,
        sortOption=listingSortOption,
    )