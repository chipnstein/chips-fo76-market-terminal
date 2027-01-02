"""
Lifetime Challenges Tracker tab rendered inside /challenges (dashboard/views/challenges.py).

Features:
- Imports Terminal76_Challenges.json exported by the PC xScal plugin (Terminal76Challenges.dll)
  or Terminal76 Backup JSON files, displaying progress diffs on re-import.
- Dual persistence matching My Stash: Guest browser localStorage (zero sign-in) or
  Discord-linked isolated SQLite (data/personal_challenges.db) with 1-click guest migration.
- Filterable progress dashboard (Category, Status, Reward type, debounced 300ms live search)
  with expandable sub-challenge checklists, manual ticks between exports, pins, and notes.
- Actionable completion steps, Fallout Wiki deep-links, and 1-click Show on Map buttons for
  both parent challenges and individual sub-challenges driving an embedded Appalachia Map.
"""

from __future__ import annotations

import hashlib
from html import escape
import math
from urllib.parse import urlencode

import streamlit as st

from dashboard.auth import (
    encodeSyncLinkTag,
    getCurrentUser,
    getSharedListingsDB,
    logout_discord,
    renderDiscordLoginButton,
)
from dashboard.map_component import renderAppalachiaMap
from dashboard.theme import buildPillHTML
from database.map_spawns_db import MapSpawnsDB
from database.personal_challenges_db import PersonalChallengesDB
from utils.challenge_storage import (
    LifetimeChallengeStore,
    isExcludedRepeatableLifetimeChallenge,
    queueClearBrowserLifetimeChallenges,
    rewardTypeAtoms,
    rewardTypePossumBadges,
    rewardTypeTadpoleBadges,
    syncBrowserLifetimeChallenges,
)
from utils.lifetime_challenge_helper import (
    analyzeLifetimeChallenge,
    loadPOICatalog,
    resolveLifetimeMarkersAndTopSpots,
)
from utils.plan_gap_helper import analyzePlanGap
from utils.timezone_helper import formatLocalDateTime

# Live Nexus Mods URL for Terminal76 Lifetime Challenge Exporter (xScal plugin)
nexusModURL = "https://www.nexusmods.com/fallout76/mods/4740"
xscalNexusURL = "https://www.nexusmods.com/fallout76/mods/4183"

# One-shot localhost redirect bridge triggered strictly after explicit user approval
# when linking the optional Terminal76 Sync companion tray app.
syncLinkRedirectJS = r"""
export default function(component) {
    const { data } = component;
    if (!data || !data.callbackURL || !data.nonce) return;
    if (!String(data.callbackURL).startsWith("http://127.0.0.1:")) return;
    if (window.__t76LastSyncRedirectNonce === data.nonce) return;
    window.__t76LastSyncRedirectNonce = data.nonce;
    window.location.assign(data.callbackURL);
}
"""

syncLinkRedirectComponent = st.components.v2.component(
    "terminal76_sync_link_redirect",
    js=syncLinkRedirectJS,
)


@st.cache_resource
def _getSharedPersonalChallengesDB() -> PersonalChallengesDB:
    return PersonalChallengesDB()


def _renderPendingSyncLinkCard(ownerDiscordID: str | None, displayName: str) -> None:
    """
    Hidden companion-app device-link approval card. Renders ONLY when opened via the
    tray app (`?link_port=...&link_nonce=...`) so regular visitors see zero UI change.
    """
    completedLink = st.session_state.get("completedSyncLink")
    if isinstance(completedLink, dict) and completedLink.get("callbackURL"):
        callbackURL = str(completedLink["callbackURL"])
        rawToken = str(completedLink.get("rawToken") or "")
        syncLinkRedirectComponent(
            data={"callbackURL": callbackURL, "nonce": str(completedLink.get("nonce") or "")},
            key="t76SyncLinkRedirectBridge",
        )
        with st.container(border=True):
            st.markdown(
                f"<div style='margin-bottom:0.35rem;'>{buildPillHTML('SYNC APP LINKED', 'completed')} "
                f"<strong>Sending credentials to Terminal76 Sync App...</strong></div>"
                f"<div style='font-size:0.88rem; opacity:0.86;'>"
                f"Your browser should redirect to your local tray app automatically. "
                f"If it did not redirect, <a href='{escape(callbackURL, quote=True)}'>click here to complete linking</a> "
                f"or paste this token manually in the app's Settings window:</div>",
                unsafe_allow_html=True,
            )
            if rawToken:
                st.code(rawToken, language=None)
            if st.button("Done", key="btnSyncLinkDone"):
                st.session_state.pop("completedSyncLink", None)
                st.rerun()
        return

    pendingLink = st.session_state.get("pendingSyncLink")
    if not isinstance(pendingLink, dict) or not pendingLink.get("port") or not pendingLink.get("nonce"):
        return

    portVal = int(pendingLink["port"])
    nonceVal = str(pendingLink["nonce"])

    with st.container(border=True):
        if ownerDiscordID:
            st.markdown(
                f"<div style='margin-bottom:0.35rem;'>{buildPillHTML('LINK REQUEST', 'bundle')} "
                f"<strong>Connect Terminal76 Sync App to {escape(displayName)}?</strong></div>"
                f"<div style='font-size:0.88rem; opacity:0.86; margin-bottom:0.65rem;'>"
                f"Approving creates a revocable sync token scoped strictly to updating your own Lifetime Challenges "
                f"and My Stash exports on <code>terminal76.trade</code> and sends it to your local app on "
                f"<code>127.0.0.1:{portVal}</code>. You can revoke access anytime from this page.</div>",
                unsafe_allow_html=True,
            )
            colApprove, colCancel = st.columns([1.4, 0.9])
            with colApprove:
                if st.button(
                    "Approve & Connect",
                    type="primary",
                    width="stretch",
                    key="btnApproveSyncLink",
                ):
                    challengesDB = _getSharedPersonalChallengesDB()
                    rawToken, _ = challengesDB.createSyncToken(
                        ownerDiscordID=ownerDiscordID,
                        ownerDisplayName=displayName,
                        label="Terminal76 Sync App",
                        scopes="challenges:write,stash:write",
                    )
                    queryStr = urlencode(
                        {
                            "token": rawToken,
                            "user": displayName,
                            "nonce": nonceVal,
                        }
                    )
                    st.session_state.pop("pendingSyncLink", None)
                    st.session_state["completedSyncLink"] = {
                        "callbackURL": f"http://127.0.0.1:{portVal}/callback?{queryStr}",
                        "rawToken": rawToken,
                        "nonce": nonceVal,
                    }
                    st.rerun()
            with colCancel:
                if st.button("Cancel", width="stretch", key="btnCancelSyncLink"):
                    st.session_state.pop("pendingSyncLink", None)
                    st.rerun()
        else:
            linkTag = encodeSyncLinkTag(portVal, nonceVal)
            st.markdown(
                f"<div style='margin-bottom:0.35rem;'>{buildPillHTML('LINK REQUEST', 'bundle')} "
                f"<strong>Sign in with Discord to Connect Terminal76 Sync App</strong></div>"
                f"<div style='font-size:0.88rem; opacity:0.86; margin-bottom:0.65rem;'>"
                f"Sign in with Discord below and you will return right here to approve linking your local sync app.</div>",
                unsafe_allow_html=True,
            )
            colSign, colCancelGuest = st.columns([1.5, 0.8])
            with colSign:
                renderDiscordLoginButton(
                    "Sign in with Discord & Continue",
                    fullWidth=True,
                    returnTarget="challenges",
                    syncLinkTag=linkTag,
                )
            with colCancelGuest:
                if st.button("Cancel", width="stretch", key="btnCancelSyncLinkGuest"):
                    st.session_state.pop("pendingSyncLink", None)
                    st.rerun()


@st.cache_data(ttl=300)
def _getCachedPOICatalog(dbPathStr: str) -> list[dict]:
    return loadPOICatalog(MapSpawnsDB(dbPathStr))


def _formatRewardBadges(rewards: list[dict]) -> list[str]:
    """Formats a challenge's reward list into concise themed HTML pills."""
    pills: list[str] = []
    seenLabels: set[str] = set()
    for rew in rewards or []:
        rType = int(rew.get("type", 999))
        rCount = rew.get("count") or 0
        rName = str(rew.get("name") or "").strip()
        rTypeName = str(rew.get("type_name") or "Reward").strip()

        if rType == rewardTypeAtoms and rCount:
            label = f"{int(rCount):,} Atoms"
            variant = "currency"
        elif rType == rewardTypeTadpoleBadges:
            label = f"{int(rCount) if rCount else 1} Tadpole Badge"
            variant = "completed"
        elif rType == rewardTypePossumBadges:
            label = f"{int(rCount) if rCount else 1} Possum Badge"
            variant = "completed"
        elif rName:
            label = rName
            variant = "bundle" if "title:" in rName.lower() else "platform"
        elif rCount and rCount > 1:
            label = f"{int(rCount):,} {rTypeName}"
            variant = "platform"
        else:
            label = rTypeName
            variant = "platform"

        if label not in seenLabels:
            seenLabels.add(label)
            pills.append(buildPillHTML(label, variant))
    return pills


def _matchesRewardFilter(chal: dict, rewardFilter: str, guide: dict) -> bool:
    if rewardFilter == "All":
        return True
    if rewardFilter == "Has Map Pin":
        return bool(guide.get("isMappable"))
    if rewardFilter == "Has Sub-Challenges":
        return bool(chal.get("sub_challenges"))

    rewards = chal.get("rewards") or []
    if rewardFilter == "Atoms":
        return any(int(r.get("type", -1)) == rewardTypeAtoms for r in rewards)
    if rewardFilter == "Scout Badges":
        return any(
            int(r.get("type", -1)) in (rewardTypeTadpoleBadges, rewardTypePossumBadges)
            or "badge" in str(r.get("name") or "").lower()
            for r in rewards
        )
    if rewardFilter == "Perk Packs / Coins":
        return any(
            int(r.get("type", -1)) in (1, 34)
            or "perk" in str(r.get("name") or "").lower()
            for r in rewards
        )
    if rewardFilter == "Player Titles":
        return any(
            int(r.get("type", -1)) == 39
            or "title:" in str(r.get("name") or "").lower()
            for r in rewards
        )
    return True


def _formatImportDiffBanner(diffInfo: dict) -> str:
    totalImp = int(diffInfo.get("total_imported") or 0)
    if diffInfo.get("is_first_import"):
        return f"Imported {totalImp:,} lifetime challenges cleanly!"
    parts: list[str] = [f"Updated {totalImp:,} lifetime challenges"]
    newlyDone = diffInfo.get("newly_completed") or []
    if newlyDone:
        parts.append(f"+{len(newlyDone)} newly completed")
    progAdv = int(diffInfo.get("progress_advanced") or 0)
    if progAdv > 0:
        parts.append(f"{progAdv} progress updated")
    subDone = int(diffInfo.get("newly_completed_subs") or 0)
    if subDone > 0:
        parts.append(f"+{subDone} sub-steps done")
    addedCnt = int(diffInfo.get("new_challenges_added") or 0)
    if addedCnt > 0:
        parts.append(f"+{addedCnt} new game challenges")
    if len(parts) == 1:
        parts.append("all progress already up to date")
    return " - ".join(parts)


def renderLifetimeChallengesTab(
    *,
    db: MapSpawnsDB,
    entityCatalog: list[dict],
    themeTokens: dict,
    activeThemeKey: str,
    isMobile: bool,
) -> None:
    """Renders the full Lifetime Challenges Tracker tab inside /challenges."""
    sessionUser = getCurrentUser()
    liveUser = getSharedListingsDB().getUserByID(sessionUser["discord_id"]) if sessionUser else None
    if liveUser:
        st.session_state["discord_user"] = liveUser
    ownerDiscordID = str(liveUser["discord_id"]) if liveUser else None
    displayNameForLink = (
        str(liveUser.get("global_name") or liveUser.get("username") or "Vault Dweller")
        if liveUser
        else ""
    )

    # Hidden companion-app link approval card (only shown when opened via ?link_port=...&link_nonce=...)
    _renderPendingSyncLinkCard(ownerDiscordID, displayNameForLink)

    # Mount the invisible localStorage bridge cleanly on every run of this tab
    unsyncedBrowserData = syncBrowserLifetimeChallenges(isSignedIn=bool(ownerDiscordID))
    challengesDB = _getSharedPersonalChallengesDB() if ownerDiscordID else None
    store = LifetimeChallengeStore(ownerDiscordID=ownerDiscordID, db=challengesDB)
    snapshot, userState = store.loadData()

    poiCatalog = _getCachedPOICatalog(str(db.dbPath)) if db.isAvailable() else []

    # --- Storage Mode & Account Strip ---
    with st.container(border=True):
        if ownerDiscordID and liveUser:
            displayName = liveUser.get("global_name") or liveUser.get("username") or "Vault Dweller"
            colStat, colBackup, colClear, colOut = st.columns(
                [2.8, 1.05, 0.85, 0.85],
                vertical_alignment="center",
            )
            with colStat:
                st.markdown(
                    f"<div style='margin-bottom:0.15rem;'>{buildPillHTML('CLOUD SYNCED', 'completed')} "
                    f"<strong>{escape(displayName)}</strong> "
                    f"<span style='opacity:0.74; font-size:0.86rem;'>(Discord-synced in private isolated SQLite)</span></div>",
                    unsafe_allow_html=True,
                )
            with colBackup:
                if snapshot:
                    st.download_button(
                        "Export Backup",
                        data=store.exportBackupJSON(),
                        file_name="terminal76_lifetime_challenges_backup.json",
                        mime="application/json",
                        width="stretch",
                        key="btnLifetimeDownloadBackup",
                    )
            with colClear:
                if snapshot and st.button("Clear", width="stretch", key="btnLifetimeClearCloud"):
                    store.clearAll()
                    st.session_state.pop("lifetimeSelectedTarget", None)
                    st.session_state.pop("lifetimeLastImportSig", None)
                    st.toast("Cleared your saved lifetime challenges.")
                    st.rerun()
            with colOut:
                if st.button("Sign Out", width="stretch", key="btnLifetimeSignOut"):
                    logout_discord()

            # Show discreet Sync App revoke strip ONLY for accounts that have linked the companion app
            activeSyncTokens = challengesDB.listActiveSyncTokens(ownerDiscordID) if challengesDB else []
            if activeSyncTokens:
                latestToken = activeSyncTokens[0]
                lastUsedStr = (
                    formatLocalDateTime(latestToken["last_used_at"], fmt="%b %d, %H:%M", includeTZ=True)
                    if latestToken.get("last_used_at")
                    else "Not synced yet"
                )
                colSyncMeta, colSyncRevoke = st.columns([3.8, 1.2], vertical_alignment="center")
                with colSyncMeta:
                    st.caption(
                        f"Auto-Sync App linked ({len(activeSyncTokens)} active token{'s' if len(activeSyncTokens) != 1 else ''}) • Last upload: {lastUsedStr}"
                    )
                with colSyncRevoke:
                    if st.button("Revoke Sync App", width="stretch", key="btnRevokeSyncTokens"):
                        challengesDB.revokeUserSyncTokens(ownerDiscordID)
                        st.toast("Revoked Sync App access.")
                        st.rerun()
        else:
            colStat, colBackup, colClear, colLogin = st.columns(
                [2.5, 1.0, 0.75, 1.35],
                vertical_alignment="center",
            )
            with colStat:
                st.markdown(
                    f"<div style='margin-bottom:0.15rem;'>{buildPillHTML('BROWSER LOCAL', 'wtb')} "
                    f"<strong>Guest Mode</strong> "
                    f"<span style='opacity:0.74; font-size:0.86rem;'>(stays 100% local in your browser; sign in with Discord to sync across devices)</span></div>",
                    unsafe_allow_html=True,
                )
            with colBackup:
                if snapshot:
                    st.download_button(
                        "Export Backup",
                        data=store.exportBackupJSON(),
                        file_name="terminal76_lifetime_challenges_backup.json",
                        mime="application/json",
                        width="stretch",
                        key="btnLifetimeDownloadBackupGuest",
                    )
            with colClear:
                if snapshot and st.button("Clear", width="stretch", key="btnLifetimeClearGuest"):
                    store.clearAll()
                    st.session_state.pop("lifetimeSelectedTarget", None)
                    st.session_state.pop("lifetimeLastImportSig", None)
                    st.toast("Cleared browser-local lifetime challenges.")
                    st.rerun()
            with colLogin:
                renderDiscordLoginButton(
                    "Sync with Discord",
                    fullWidth=True,
                    returnTarget="challenges",
                )

    # Offer 1-click guest -> Discord migration if browser data was found after login
    if ownerDiscordID and unsyncedBrowserData and unsyncedBrowserData.get("snapshot"):
        guestSummary = (unsyncedBrowserData["snapshot"].get("summary") or {})
        guestCount = int(guestSummary.get("total_challenge_count") or 0)
        with st.container(border=True):
            colMsg, colMig, colDrop = st.columns([2.6, 1.15, 0.9], vertical_alignment="center")
            with colMsg:
                st.markdown(
                    f"**Unsynced browser data detected:** {guestCount:,} lifetime challenges saved locally in this browser. "
                    "Sync them into your Discord account?"
                )
            with colMig:
                if st.button("Sync to Account", type="primary", width="stretch", key="btnLifetimeMigrateGuest"):
                    diffRes = store.migrateGuestEnvelopeToAccount(unsyncedBrowserData)
                    st.session_state["lifetimeImportBanner"] = _formatImportDiffBanner(diffRes)
                    st.rerun()
            with colDrop:
                if st.button("Dismiss", width="stretch", key="btnLifetimeDismissGuest"):
                    queueClearBrowserLifetimeChallenges()
                    st.rerun()

    # Show recent import diff notice once if present
    importNotice = st.session_state.pop("lifetimeImportBanner", None)
    if importNotice:
        st.success(importNotice)

    # --- File Import Strip (expanded when empty, neatly tucked into an expander once imported) ---
    importExpanderTitle = (
        "Import Terminal76_Challenges.json (from PC xScal Mod)"
        if not snapshot
        else "Update Progress - Re-import Terminal76_Challenges.json"
    )
    with st.expander(importExpanderTitle, expanded=(snapshot is None)):
        colUp, colHow = st.columns([1.45, 1.35], vertical_alignment="top")
        with colUp:
            uploadedFile = st.file_uploader(
                "Upload Terminal76_Challenges.json or a Terminal76 Backup JSON",
                type=["json"],
                help="Generated automatically in Documents\\My Games\\Fallout 76\\Terminal76_Challenges.json by the Terminal76 Challenge Exporter xScal plugin.",
                key="lifetimeChallengesUploader",
            )
            if uploadedFile is not None:
                rawBytes = uploadedFile.getvalue()
                fileSig = hashlib.sha256(
                    f"{uploadedFile.name}:{len(rawBytes)}:".encode("utf-8") + rawBytes[:4096] + rawBytes[-1024:]
                ).hexdigest()
                if st.session_state.get("lifetimeLastImportSig") != fileSig:
                    try:
                        diffRes = store.importModOrBackupJSON(rawBytes)
                        st.session_state["lifetimeLastImportSig"] = fileSig
                        st.session_state["lifetimeImportBanner"] = _formatImportDiffBanner(diffRes)
                        st.session_state.pop("lifetimeSelectedTarget", None)
                        st.rerun()
                    except ValueError as err:
                        st.error(f"Could not import file: {err}")

        with colHow:
            modStepText = (
                f"1. Install **[xScal]({xscalNexusURL})** and **[Terminal76 Lifetime Challenge Exporter]({nexusModURL})** "
                "into `Fallout76\\Data\\XSCAL\\Plugins\\`.\n"
                if nexusModURL
                else f"1. Install **[xScal]({xscalNexusURL})** and **Terminal76 Lifetime Challenge Exporter** "
                "*(Nexus Mods link coming soon)* into `Fallout76\\Data\\XSCAL\\Plugins\\`.\n"
            )
            st.markdown(
                "**How to export from Fallout 76 (PC + xScal):**\n"
                + modStepText
                + "2. Load into a world and open the Pause Menu (`Esc` or `Map -> Menu`).\n"
                "3. Your lifetime challenges export automatically to:\n"
                "   `Documents\\My Games\\Fallout 76\\Terminal76_Challenges.json`\n"
                "4. *(Optional)* Browse **Craft** at Weapons & Armor Workbenches (`Q` Toggle Craftable OFF) to also scan missing Weapon & Armor plans.\n"
                "5. Upload `Terminal76_Challenges.json` here to track progress, see completion steps, and pin map locations!"
            )

    if not snapshot:
        with st.container(border=True):
            st.markdown(
                "#### Ready to Track Your Lifetime Fallout 76 Challenges\n"
                "Upload `Terminal76_Challenges.json` above to inspect all **Character, Survival, Combat, Social, Pets, "
                "Appalachia (Tadpole & Possum Scouts), Fishing, Burning Springs, and Skyline Valley** challenges with:\n"
                "- Remaining earnable **Atoms** and **Scout Badges** at a glance\n"
                "- Expandable **sub-challenge checklists** with manual tick-offs between game exports\n"
                "- Practical **completion steps**, direct **Fallout Wiki** links, and 1-click **Appalachia Map** pins"
            )
        return

    # ==============================================================================
    # COMPUTE EFFECTIVE PROGRESS (GAME EXPORT + MANUAL TICKS OVERLAY)
    # ==============================================================================
    pinnedSet = set(userState.get("pinned_ids") or [])
    manualDoneSet = set(userState.get("manual_done_ids") or [])
    manualSubDoneSet = set(userState.get("manual_done_sub_keys") or [])
    notesMap = dict(userState.get("notes") or {})

    categoriesList = snapshot.get("categories") or []
    allChallengesFlat: list[dict] = []
    catRemainingCounts: dict[str, int] = {}
    effCompletedCount = 0
    effIncompleteCount = 0
    effRemainingAtoms = 0
    effRemainingAtomChals = 0
    effRemainingTadpole = 0
    effRemainingPossum = 0

    for cat in categoriesList:
        cName = str(cat.get("name") or "Uncategorized")
        catLeft = 0
        for chal in cat.get("challenges") or []:
            cid = int(chal.get("id") or 0)
            if isExcludedRepeatableLifetimeChallenge(cid, str(chal.get("text") or "")):
                continue
            gameDone = bool(chal.get("completed"))
            manualDone = (not gameDone) and (cid in manualDoneSet)
            effDone = gameDone or manualDone
            if effDone:
                effCompletedCount += 1
            else:
                effIncompleteCount += 1
                catLeft += 1
                hasAtomReward = False
                for rew in chal.get("rewards") or []:
                    rType = int(rew.get("type", -1))
                    rCount = int(rew.get("count") or 0)
                    if rType == rewardTypeAtoms and rCount > 0:
                        effRemainingAtoms += rCount
                        hasAtomReward = True
                    elif rType == rewardTypeTadpoleBadges and rCount > 0:
                        effRemainingTadpole += rCount
                    elif rType == rewardTypePossumBadges and rCount > 0:
                        effRemainingPossum += rCount
                if hasAtomReward:
                    effRemainingAtomChals += 1

            allChallengesFlat.append(
                {
                    "challenge": chal,
                    "category": cName,
                    "id": cid,
                    "gameDone": gameDone,
                    "manualDone": manualDone,
                    "effDone": effDone,
                    "isPinned": cid in pinnedSet,
                }
            )
        catRemainingCounts[cName] = catLeft

    totalChallenges = len(allChallengesFlat)
    pctDone = (effCompletedCount / totalChallenges * 100.0) if totalChallenges > 0 else 0.0
    exportedAtShort = formatLocalDateTime(
        snapshot.get("exported_at_utc"),
        fmt="%Y-%m-%d %H:%M",
        includeTZ=True,
        fallback="",
    )
    playerLevel = int((snapshot.get("player") or {}).get("level") or 0)

    # --- Top Progress KPIs ---
    with st.container(border=True):
        k1, k2, k3, k4 = st.columns(4 if not isMobile else 2)
        with k1:
            st.metric(
                "Lifetime Completed",
                f"{effCompletedCount:,} / {totalChallenges:,}",
                delta=f"{pctDone:.1f}% done",
                delta_color="off",
            )
        with k2:
            st.metric(
                "Remaining Incomplete",
                f"{effIncompleteCount:,}",
                delta=f"{len(pinnedSet)} pinned" if pinnedSet else "All categories",
                delta_color="off",
            )
        with k3:
            st.metric(
                "Earnable Atoms Left",
                f"{effRemainingAtoms:,}",
                delta=f"{effRemainingAtomChals} challenges" if effRemainingAtomChals > 0 else "All claimed",
                delta_color="off",
                help="Total Atoms still available from your incomplete lifetime challenges.",
            )
        with k4:
            scoutBadgeStr = f"{effRemainingTadpole} Tadpole / {effRemainingPossum} Possum"
            st.metric(
                "Scout Badges Left",
                scoutBadgeStr,
                delta=f"Lvl {playerLevel:,}" if playerLevel > 0 else None,
                delta_color="off",
            )
        if exportedAtShort:
            st.caption(
                f"Last game export: **{exportedAtShort}** • "
                f"Categories: **{len(categoriesList)}** • "
                "Manual ticks and pins stay saved across re-imports and auto-clear once completed in-game."
            )

    # --- Search & Filters (Debounced 300ms live search; collapsible filter row on mobile) ---
    searchQuery = st.text_input(
        "Search lifetime challenges, sub-challenges, or locations",
        placeholder="e.g. Tadpole, Possum, Yao Guai, Dino Peaks, Revolver, Magazine, Fishing...",
        type="search",
        live="300ms",
        key="lifetimeChallengeSearch",
    )

    categoryNames = [str(c.get("name") or "Uncategorized") for c in categoriesList]
    categoryOptions = ["All Categories"] + categoryNames
    statusOptions = ["Incomplete", "Pinned / Focus", "All", "Completed"]
    rewardOptions = [
        "All",
        "Atoms",
        "Scout Badges",
        "Perk Packs / Coins",
        "Player Titles",
        "Has Map Pin",
        "Has Sub-Challenges",
    ]

    filterHost = (
        st.expander("Filters", expanded=False, key="lifetimeFiltersExpander")
        if isMobile
        else st.container()
    )
    with filterHost:
        fCol1, fCol2, fCol3 = st.columns([1.3, 1.0, 1.2])
        with fCol1:
            selectedCategory = st.selectbox(
                "Category",
                options=categoryOptions,
                format_func=lambda c: (
                    f"All Categories ({effIncompleteCount} left)"
                    if c == "All Categories"
                    else f"{c} ({catRemainingCounts.get(c, 0)} left)"
                ),
                key="lifetimeCategorySelect",
            )
        with fCol2:
            selectedStatus = st.selectbox(
                "Status",
                options=statusOptions,
                index=0,
                key="lifetimeStatusSelect",
            )
        with fCol3:
            selectedRewardFilter = st.selectbox(
                "Reward / Type",
                options=rewardOptions,
                index=0,
                key="lifetimeRewardSelect",
            )

    # Reset pagination to Page 1 whenever filter controls change
    filterSig = (selectedCategory, selectedStatus, selectedRewardFilter, str(searchQuery or "").strip().lower())
    if st.session_state.get("lifetimeLastFilterSig") != filterSig:
        st.session_state["lifetimeLastFilterSig"] = filterSig
        st.session_state["lifetimeListPage"] = 1
        st.session_state.pop("lifetimeOpenChalID", None)

    # Filter & analyze matching challenges
    cleanSearch = str(searchQuery or "").strip().lower()
    filteredEntries: list[dict] = []

    for row in allChallengesFlat:
        if selectedCategory != "All Categories" and row["category"] != selectedCategory:
            continue
        if selectedStatus == "Incomplete" and row["effDone"]:
            continue
        if selectedStatus == "Completed" and not row["effDone"]:
            continue
        if selectedStatus == "Pinned / Focus" and not row["isPinned"]:
            continue

        chal = row["challenge"]
        if cleanSearch:
            haystackParts = [
                str(chal.get("text") or ""),
                str(row["category"]),
                str(chal.get("tooltip") or ""),
            ]
            for rew in chal.get("rewards") or []:
                haystackParts.append(str(rew.get("name") or ""))
                haystackParts.append(str(rew.get("type_name") or ""))
            for sub in chal.get("sub_challenges") or []:
                haystackParts.append(str(sub.get("text") or ""))
            if cleanSearch not in " ".join(haystackParts).lower():
                continue

        guide = analyzeLifetimeChallenge(
            chal,
            db,
            categoryName=row["category"],
            entityCatalog=entityCatalog,
            poiCatalog=poiCatalog,
        )
        # If parent challenge isn't directly mappable, check whether any incomplete sub-challenge is mappable
        subGuides: dict[str, dict] = {}
        hasAnyMappableSub = False
        for sub in chal.get("sub_challenges") or []:
            sKey = str(sub.get("sub_key") or "")
            sGuide = analyzeLifetimeChallenge(
                sub,
                db,
                categoryName=row["category"],
                entityCatalog=entityCatalog,
                poiCatalog=poiCatalog,
            )
            subGuides[sKey] = sGuide
            if sGuide.get("isMappable"):
                hasAnyMappableSub = True

        effectiveGuide = dict(guide)
        if not effectiveGuide.get("isMappable") and hasAnyMappableSub:
            effectiveGuide["hasMappableSubs"] = True

        if selectedRewardFilter == "Has Map Pin" and not (guide.get("isMappable") or hasAnyMappableSub):
            continue
        if not _matchesRewardFilter(chal, selectedRewardFilter, effectiveGuide):
            continue

        filteredEntries.append(
            {
                **row,
                "guide": guide,
                "subGuides": subGuides,
                "hasMappableSubs": hasAnyMappableSub,
            }
        )

    # Sort pinned first, then incomplete before completed, then closest-to-done percentage first
    filteredEntries.sort(
        key=lambda r: (
            0 if r["isPinned"] else 1,
            1 if r["effDone"] else 0,
            -(
                float(r["challenge"].get("current_value") or 0)
                / max(1.0, float(r["challenge"].get("threshold_value") or 1))
            ),
            str(r["category"]),
            str(r["challenge"].get("text") or ""),
        )
    )

    # Auto-pick a sensible initial map target if none is selected yet
    selectedTarget = st.session_state.get("lifetimeSelectedTarget")
    if selectedTarget is None and filteredEntries:
        for entry in filteredEntries:
            if entry["guide"].get("isMappable"):
                selectedTarget = {
                    "key": f"chal:{entry['id']}",
                    "title": entry["challenge"]["text"],
                    "category": entry["category"],
                    "guide": entry["guide"],
                }
                st.session_state["lifetimeSelectedTarget"] = selectedTarget
                break
            if entry["hasMappableSubs"]:
                for sub in entry["challenge"].get("sub_challenges") or []:
                    sKey = str(sub.get("sub_key") or "")
                    sGuide = entry["subGuides"].get(sKey)
                    if not sub.get("completed") and sGuide and sGuide.get("isMappable"):
                        selectedTarget = {
                            "key": f"sub:{sKey}",
                            "title": f"{entry['challenge']['text']} - {sub['text']}",
                            "category": entry["category"],
                            "guide": sGuide,
                        }
                        st.session_state["lifetimeSelectedTarget"] = selectedTarget
                        break
                if selectedTarget is not None:
                    break

    # ==============================================================================
    # SPLIT WORKSPACE: LIFETIME CHALLENGE LIST (LEFT) + INTERACTIVE MAP & GUIDE (RIGHT)
    # ==============================================================================
    if isMobile:
        colListHost = st.container()
        colMapHost = st.container()
    else:
        colListHost, colMapHost = st.columns([1.35, 1.45], vertical_alignment="top")

    with colListHost:
        if not filteredEntries:
            st.info("No lifetime challenges match your current filters. Try switching Category, Status, or clearing search.")
        else:
            pageSize = 20
            totalMatches = len(filteredEntries)
            totalPages = max(1, math.ceil(totalMatches / pageSize))
            curPage = int(st.session_state.get("lifetimeListPage", 1))
            curPage = max(1, min(totalPages, curPage))
            st.session_state["lifetimeListPage"] = curPage

            startIdx = (curPage - 1) * pageSize
            endIdx = min(totalMatches, startIdx + pageSize)
            pageSlice = filteredEntries[startIdx:endIdx]

            colCount, colPager = st.columns([1.8, 1.4], vertical_alignment="center")
            with colCount:
                st.caption(
                    f"Showing **{startIdx + 1}-{endIdx}** of **{totalMatches:,}** matching challenges"
                )
            with colPager:
                if totalPages > 1:
                    pPrev, pLbl, pNext = st.columns([1, 1.2, 1], vertical_alignment="center")
                    with pPrev:
                        if st.button("Prev", disabled=(curPage <= 1), width="stretch", key="btnLifetimePrevPage"):
                            st.session_state["lifetimeListPage"] = curPage - 1
                            st.rerun()
                    with pLbl:
                        st.markdown(
                            f"<div style='text-align:center; font-size:0.82rem; opacity:0.8;'>Page {curPage}/{totalPages}</div>",
                            unsafe_allow_html=True,
                        )
                    with pNext:
                        if st.button("Next", disabled=(curPage >= totalPages), width="stretch", key="btnLifetimeNextPage"):
                            st.session_state["lifetimeListPage"] = curPage + 1
                            st.rerun()

            activeMapKey = (selectedTarget or {}).get("key", "")

            for entry in pageSlice:
                chal = entry["challenge"]
                cid = entry["id"]
                catName = entry["category"]
                guide = entry["guide"]
                subGuides = entry["subGuides"]
                subsList = chal.get("sub_challenges") or []
                isPinned = entry["isPinned"]
                effDone = entry["effDone"]
                currVal = chal.get("current_value") or 0
                targetVal = chal.get("threshold_value") or 0
                ratio = min(1.0, float(currVal) / float(targetVal)) if targetVal and float(targetVal) > 0 else (1.0 if effDone else 0.0)

                pills: list[str] = [
                    buildPillHTML(catName, "platform"),
                    buildPillHTML(guide["actionLabel"], guide["actionVariant"]),
                ]
                pills.extend(_formatRewardBadges(chal.get("rewards") or []))
                if isPinned:
                    pills.append(buildPillHTML("PINNED", "currency"))
                if entry["manualDone"]:
                    pills.append(buildPillHTML("TICKED", "completed"))
                elif chal.get("tracked"):
                    pills.append(buildPillHTML("TRACKED IN-GAME", "wtb"))

                titleStyle = "text-decoration:line-through; opacity:0.58;" if effDone else ""
                progText = f"{currVal:,} / {targetVal:,}" if targetVal else ("Done" if effDone else "In Progress")
                isSelectedOnMap = activeMapKey == f"chal:{cid}"

                with st.container(border=True):
                    cMain, cActions = st.columns([2.45, 1.05], vertical_alignment="center")
                    with cMain:
                        st.markdown(
                            f"<div style='margin-bottom:0.25rem; display:flex; flex-wrap:wrap; gap:0.24rem;'>"
                            f"{' '.join(pills)}</div>"
                            f"<div style='font-size:0.99rem; font-weight:700; {titleStyle}'>"
                            f"{escape(chal['text'])}</div>"
                            f"<div style='font-size:0.8rem; opacity:0.78; margin-top:0.15rem;'>"
                            f"Progress: <strong>{escape(progText)}</strong>"
                            + (f" • <strong>{len(subsList)}</strong> sub-steps" if subsList else "")
                            + "</div>",
                            unsafe_allow_html=True,
                        )
                        st.progress(ratio)

                    with cActions:
                        btnRow1a, btnRow1b = st.columns(2)
                        with btnRow1a:
                            if st.button(
                                "Unpin" if isPinned else "Pin",
                                type="primary" if isPinned else "secondary",
                                width="stretch",
                                help="Pin this challenge to your focus list",
                                key=f"btnLifePin_{cid}",
                            ):
                                store.togglePin(cid)
                                st.rerun()
                        with btnRow1b:
                            if not entry["gameDone"]:
                                if st.button(
                                    "Undo" if entry["manualDone"] else "Done",
                                    width="stretch",
                                    help="Tick off manually between mod exports (auto-clears once confirmed in-game)",
                                    key=f"btnLifeDone_{cid}",
                                ):
                                    store.toggleManualChallengeDone(cid)
                                    st.rerun()
                            else:
                                st.markdown(
                                    "<div style='text-align:center; font-size:0.75rem; opacity:0.65; padding-top:0.45rem;'>In-game ✓</div>",
                                    unsafe_allow_html=True,
                                )

                        if guide.get("isMappable"):
                            if st.button(
                                "📍 Showing" if isSelectedOnMap else "🗺️ Show on Map",
                                type="primary" if isSelectedOnMap else "secondary",
                                width="stretch",
                                help=f"Highlight {guide['targetLabel']} on the Appalachia Map",
                                key=f"btnLifeMap_{cid}",
                            ):
                                st.session_state["lifetimeSelectedTarget"] = {
                                    "key": f"chal:{cid}",
                                    "title": chal["text"],
                                    "category": catName,
                                    "guide": guide,
                                }
                                st.session_state.pop("lifetimeMapFocusPixel", None)
                                st.rerun()

                    # Expandable Steps, Sub-Challenges, Wiki Link & Personal Note
                    remSubCount = sum(
                        1
                        for s in subsList
                        if not (s.get("completed") or str(s.get("sub_key") or "") in manualSubDoneSet)
                    )
                    chalTextLow = str(chal.get("text") or "").strip().lower()
                    isPlanGapChallenge = chalTextLow in ("learn weapon plans", "learn armor plans")
                    expLabel = (
                        f"Steps, Sub-Challenges ({remSubCount} left of {len(subsList)}) & Wiki"
                        if subsList
                        else (
                            "Missing Plans, Steps, Wiki & Note"
                            if isPlanGapChallenge
                            else "How to Complete, Wiki & Note"
                        )
                    )
                    # Keep the expander mounted by stable challenge ID and stay open after inner interactions
                    # (ticking sub-steps, pinning a sub-step on the map, or saving a note) even as remaining count updates.
                    keepOpen = st.session_state.get("lifetimeOpenChalID") == cid
                    with st.expander(expLabel, expanded=keepOpen, key=f"expLifeChal_{cid}"):
                        if chal.get("tooltip"):
                            st.caption(f"In-game note: {chal['tooltip']}")

                        stepsList = guide.get("steps") or []
                        if stepsList:
                            st.markdown("**Steps & Tips**")
                            for stepTxt in stepsList:
                                st.markdown(f"- {stepTxt}")

                        st.markdown(f"[Search on Fallout Wiki ↗]({guide['wikiURL']})")

                        # Missing Weapon / Armor Plan Gap Explorer (powered by v0.3.0+ workbench capture)
                        if isPlanGapChallenge:
                            planKind = "weapon" if "weapon" in chalTextLow else "armor"
                            kindTitle = "Weapon" if planKind == "weapon" else "Armor"
                            pluralTitle = "Weapons" if planKind == "weapon" else "Armor"
                            benchLabel = "Weapons Workbench" if planKind == "weapon" else "Armor Workbench"
                            gapInfo = analyzePlanGap(planKind, snapshot.get("workbench_recipes"))
                            st.divider()
                            if not gapInfo["hasWorkbenchData"]:
                                st.info(
                                    f"No {benchLabel} recipes captured in this export yet. "
                                    f"In-game, open **Craft** at a **{benchLabel}** (with Toggle Craftable `Q` OFF), "
                                    "scroll down through each category (~0.5s each), exit the workbench, and re-upload `Terminal76_Challenges.json` to see your missing plans.",
                                    icon="🔧",
                                )
                            else:
                                missingList = gapInfo["missingPlans"]
                                st.markdown(
                                    f"**Workbench Scan ({pluralTitle}):** Verified **{gapInfo['knownCount']}** known base plans "
                                    f"across **{len(gapInfo['scannedCategories'])}** scanned category(ies) - "
                                    f"**{len(missingList)}** missing base plan(s) found."
                                )
                                if gapInfo["unscannedCategories"]:
                                    unscannedStr = ", ".join(f"`{c}`" for c in gapInfo["unscannedCategories"])
                                    st.caption(
                                        f"Not scanned yet: {unscannedStr} (scroll these categories in-game to check them too)."
                                    )
                                if not missingList:
                                    st.success(
                                        f"You already know every tracked base {kindTitle.lower()} plan in your scanned categories!"
                                    )
                                else:
                                    for mp in missingList:
                                        st.markdown(
                                            f"- **[{mp['plan_name']}]({mp['wiki_url']})** "
                                            f"(`{mp['workbench_category']}`) - *{mp['source']}*"
                                        )

                        if subsList:
                            st.divider()
                            hideDoneSubs = st.checkbox(
                                "Hide completed sub-steps",
                                value=(remSubCount > 0),
                                key=f"chkHideSubs_{cid}",
                            )
                            for sIdx, sub in enumerate(subsList):
                                sKey = str(sub.get("sub_key") or f"idx:{cid}:{sIdx}")
                                subGameDone = bool(sub.get("completed"))
                                subManualDone = (not subGameDone) and (sKey in manualSubDoneSet)
                                subEffDone = subGameDone or subManualDone
                                if hideDoneSubs and subEffDone:
                                    continue

                                sGuide = subGuides.get(sKey) or {}
                                subTargetVal = sub.get("threshold_value") or 0
                                subCurrVal = sub.get("current_value") or 0
                                subProg = (
                                    f" ({subCurrVal:,}/{subTargetVal:,})"
                                    if subTargetVal and float(subTargetVal) > 1
                                    else ""
                                )
                                subStyle = "text-decoration:line-through; opacity:0.55;" if subEffDone else ""
                                subSelectedOnMap = activeMapKey == f"sub:{sKey}"

                                sChkCol, sTxtCol, sMapCol = st.columns([0.28, 2.35, 0.9], vertical_alignment="center")
                                with sChkCol:
                                    if subGameDone:
                                        st.markdown("✓")
                                    else:
                                        ticked = st.checkbox(
                                            "Sub done",
                                            value=subManualDone,
                                            label_visibility="collapsed",
                                            key=f"chkLifeSub_{cid}_{sKey}",
                                        )
                                        if ticked != subManualDone:
                                            store.toggleManualSubDone(sKey)
                                            st.session_state["lifetimeOpenChalID"] = cid
                                            st.rerun()
                                with sTxtCol:
                                    subHint = (
                                        f"<div style='font-size:0.75rem; opacity:0.72;'>{escape(sGuide['targetLabel'])}</div>"
                                        if sGuide.get("isMappable") and sGuide.get("targetLabel")
                                        else ""
                                    )
                                    st.markdown(
                                        f"<div style='font-size:0.88rem; {subStyle}'>"
                                        f"{escape(sub['text'])}{escape(subProg)}</div>{subHint}",
                                        unsafe_allow_html=True,
                                    )
                                with sMapCol:
                                    if sGuide.get("isMappable"):
                                        if st.button(
                                            "📍" if subSelectedOnMap else "🗺️ Map",
                                            type="primary" if subSelectedOnMap else "secondary",
                                            width="stretch",
                                            help=f"Show {sGuide.get('targetLabel', 'location')} on map",
                                            key=f"btnLifeSubMap_{cid}_{sKey}",
                                        ):
                                            st.session_state["lifetimeSelectedTarget"] = {
                                                "key": f"sub:{sKey}",
                                                "title": f"{chal['text']} - {sub['text']}",
                                                "category": catName,
                                                "guide": sGuide,
                                            }
                                            st.session_state["lifetimeOpenChalID"] = cid
                                            st.session_state.pop("lifetimeMapFocusPixel", None)
                                            st.rerun()

                        # Personal note per challenge
                        curNote = str(notesMap.get(str(cid)) or "")
                        with st.form(key=f"formLifeNote_{cid}", border=False):
                            nCol, sCol = st.columns([2.6, 0.9], vertical_alignment="bottom")
                            with nCol:
                                newNote = st.text_input(
                                    "Personal Note",
                                    value=curNote,
                                    placeholder="Optional reminder (e.g. missing 2 photos)...",
                                    max_chars=280,
                                    key=f"inpLifeNote_{cid}",
                                )
                            with sCol:
                                if st.form_submit_button("Save Note", width="stretch"):
                                    store.setChallengeNote(cid, newNote)
                                    st.session_state["lifetimeOpenChalID"] = cid
                                    st.toast("Note saved!")
                                    st.rerun()

    with colMapHost:
        with st.container(border=True):
            if selectedTarget and isinstance(selectedTarget.get("guide"), dict):
                selGuide = selectedTarget["guide"]
                selTitle = str(selectedTarget.get("title") or "Selected Challenge")
                mapMarkers, topSpots = resolveLifetimeMarkersAndTopSpots(selGuide, db, themeTokens)

                colMapTitle, colOpenFull = st.columns([2.35, 1.05], vertical_alignment="center")
                with colMapTitle:
                    st.markdown(f"#### 🗺️ {escape(selGuide.get('targetLabel') or 'Appalachia Location')}")
                    st.caption(f"For: **{selTitle}** ({len(mapMarkers)} pin(s) shown)")
                with colOpenFull:
                    mapExplorerPage = st.session_state.get("mapExplorerPage")
                    firstSlug = (selGuide.get("targetSlugs") or [""])[0]
                    if mapExplorerPage is not None and firstSlug:
                        if st.button("Full Map ↗", width="stretch", key="btnLifeOpenFullMap"):
                            st.session_state["mapDeepLinkRequest"] = {"entity": firstSlug}
                            st.switch_page(mapExplorerPage)

                selSteps = selGuide.get("steps") or []
                if selSteps:
                    st.info("\n".join(f"• {s}" for s in selSteps), icon="💡")

                focusPixel = st.session_state.get("lifetimeMapFocusPixel")
                focusNonce = st.session_state.get("lifetimeMapFocusNonce", "")

                renderAppalachiaMap(
                    mapMarkers,
                    mapHeightPx=420 if isMobile else 520,
                    defaultStyle="classic",
                    centerPixel=focusPixel,
                    initialZoom=0.0 if focusPixel is not None else None,
                    focusNonce=focusNonce,
                    showGridOverlay=False,
                    themeKey=activeThemeKey,
                    componentKey="t76LifetimeEmbeddedMap",
                )

                if topSpots:
                    st.markdown("**Top Locations** *(click to zoom)*")
                    spotCols = st.columns(2 if not isMobile else 1)
                    for sIdx, spot in enumerate(topSpots):
                        with spotCols[sIdx % len(spotCols)]:
                            iconStr = "🏢" if spot["isInterior"] else "📍"
                            if st.button(
                                f"#{sIdx + 1} {iconStr} {spot['title']}",
                                help=spot["detail"],
                                width="stretch",
                                key=f"btnLifeSpotZoom_{selectedTarget['key']}_{spot['id']}_{sIdx}",
                            ):
                                st.session_state["lifetimeMapFocusPixel"] = (spot["pixelX"], spot["pixelY"])
                                st.session_state["lifetimeMapFocusNonce"] = f"ls_{spot['id']}_{sIdx}"
                                st.rerun()
                            st.markdown(
                                f"<div style='font-size:0.75rem; opacity:0.74; margin:-0.55rem 0 0.4rem 0.2rem;'>"
                                f"{escape(spot['detail'])}</div>",
                                unsafe_allow_html=True,
                            )
            else:
                st.markdown("#### 🗺️ Interactive Lifetime Challenge Map")
                st.caption("Click Show on Map on any challenge or sub-challenge on the left to pin its locations here.")
                renderAppalachiaMap(
                    [],
                    mapHeightPx=400 if isMobile else 500,
                    defaultStyle="classic",
                    themeKey=activeThemeKey,
                    componentKey="t76LifetimeEmbeddedMapEmpty",
                )
