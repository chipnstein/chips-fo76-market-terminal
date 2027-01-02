"""
Unified Dual-Storage Adapter & Importer for Lifetime Challenges Tracker.

- Signed-in users (Discord): persisted server-side in isolated SQLite (data/personal_challenges.db)
  so imported progress, pins, manual ticks, and notes sync across devices.
- Guest users (no login): persisted locally in the visitor's browser localStorage via a
  zero-dependency native Streamlit v2 JS component (terminal76_lifetime_challenges_storage).
- Detects unsynced guest localStorage data after Discord sign-in so players can migrate
  their browser snapshot into their Discord account cleanly.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
import secrets

from database.personal_challenges_db import PersonalChallengesDB

lifetimeStorageKey = "terminal76_lifetime_challenges_v1"
maxUploadBytes = 5 * 1024 * 1024  # 5 MB hard guard against malformed uploads
maxCategoriesAllowed = 30
maxChallengesAllowed = 2500

# Reward enum types verified from GlobalFunc.as
rewardTypeAtoms = 0
rewardTypePossumBadges = 19
rewardTypeTadpoleBadges = 20

# Exclude Daily (0) and Weekly (1) defensively even if an older/edited JSON includes them
excludedCategoryTypes = {0, 1}

# Repeatable Character challenges that never permanently complete (e.g., "Level up 5 more times!")
excludedRepeatableChallengeIDs = {4432268}
excludedRepeatableTextPatterns = (
    re.compile(r"^level\s+up\s+\d+\s+more\s+times!?$", re.IGNORECASE),
)


def isExcludedRepeatableLifetimeChallenge(challengeID: int, challengeText: str) -> bool:
    """Returns True for infinitely repeatable Character challenges that clutter lifetime tracking."""
    try:
        if int(challengeID or 0) in excludedRepeatableChallengeIDs:
            return True
    except (ValueError, TypeError):
        pass
    cleanText = str(challengeText or "").strip()
    return any(pat.search(cleanText) for pat in excludedRepeatableTextPatterns)

lifetimeChallengesBridgeJS = f"""
export default function(component) {{
    const {{ data, setTriggerValue }} = component;
    if (!data) return;
    const keyName = {json.dumps(lifetimeStorageKey)};

    // 1. Apply queued write or clear op (deduped by opID)
    if (data.opID && window.__t76LastLifetimeChalOpID !== data.opID) {{
        window.__t76LastLifetimeChalOpID = data.opID;
        try {{
            if (data.action === "set" && typeof data.payload === "string") {{
                window.localStorage.setItem(keyName, data.payload);
            }} else if (data.action === "clear") {{
                window.localStorage.removeItem(keyName);
            }}
        }} catch (_err) {{
            // Ignore browser quota or private-mode storage exceptions cleanly
        }}
        setTriggerValue("ackedOpID", data.opID);
        return;
    }}

    // 2. One-time hydration read per mount nonce
    if (data.readNonce && window.__t76LastLifetimeChalReadNonce !== data.readNonce) {{
        window.__t76LastLifetimeChalReadNonce = data.readNonce;
        let rawVal = "";
        try {{
            rawVal = window.localStorage.getItem(keyName) || "";
        }} catch (_err) {{
            rawVal = "";
        }}
        setTriggerValue("loaded", {{ nonce: data.readNonce, rawJSON: rawVal }});
    }}
}}
"""

_lifetimeChallengesBridge = None


def _getLifetimeChallengesBridge():
    """Lazily initializes the Streamlit v2 bridge so headless services can import parsers without Streamlit."""
    global _lifetimeChallengesBridge
    if _lifetimeChallengesBridge is None:
        import streamlit as st

        _lifetimeChallengesBridge = st.components.v2.component(
            "terminal76_lifetime_challenges_storage",
            js=lifetimeChallengesBridgeJS,
        )
    return _lifetimeChallengesBridge


def _utcNowISO() -> str:
    return datetime.now(timezone.utc).isoformat()


def _toCleanNumber(rawVal: object, defaultVal: int = 0) -> int | float:
    if isinstance(rawVal, bool) or rawVal is None:
        return defaultVal
    try:
        num = float(rawVal)
    except (ValueError, TypeError):
        return defaultVal
    if num.is_integer():
        return int(num)
    return round(num, 2)


def createEmptyUserState() -> dict:
    return {
        "pinned_ids": [],
        "manual_done_ids": [],
        "manual_done_sub_keys": [],
        "notes": {},
    }


def normalizeUserState(rawState: dict | None) -> dict:
    base = createEmptyUserState()
    if not isinstance(rawState, dict):
        return base

    pinnedSet: list[int] = []
    seenPins: set[int] = set()
    for rawID in rawState.get("pinned_ids") or []:
        try:
            cid = int(rawID)
        except (ValueError, TypeError):
            continue
        if cid > 0 and cid not in seenPins:
            seenPins.add(cid)
            pinnedSet.append(cid)

    doneIDs: list[int] = []
    seenDone: set[int] = set()
    for rawID in rawState.get("manual_done_ids") or []:
        try:
            cid = int(rawID)
        except (ValueError, TypeError):
            continue
        if cid > 0 and cid not in seenDone:
            seenDone.add(cid)
            doneIDs.append(cid)

    subKeys: list[str] = []
    seenSubKeys: set[str] = set()
    for rawKey in rawState.get("manual_done_sub_keys") or []:
        keyStr = str(rawKey or "").strip()[:64]
        if keyStr and keyStr not in seenSubKeys:
            seenSubKeys.add(keyStr)
            subKeys.append(keyStr)

    notesClean: dict[str, str] = {}
    rawNotes = rawState.get("notes")
    if isinstance(rawNotes, dict):
        for rawKey, rawNote in list(rawNotes.items())[:500]:
            kStr = str(rawKey or "").strip()[:32]
            vStr = str(rawNote or "").strip()[:280]
            if kStr and vStr:
                notesClean[kStr] = vStr

    base["pinned_ids"] = pinnedSet
    base["manual_done_ids"] = doneIDs
    base["manual_done_sub_keys"] = subKeys
    base["notes"] = notesClean
    return base


def buildSubChallengeKey(challengeID: int, subIndex: int, subID: int = 0) -> str:
    """Stable key for sub-challenge ticks (prefers native game sub-challenge ID when present)."""
    if subID and int(subID) > 0:
        return f"sub:{int(subID)}"
    return f"idx:{int(challengeID)}:{int(subIndex)}"


def computeSnapshotSummary(categories: list[dict]) -> dict:
    """Computes total/completed/incomplete counts plus remaining earnable Atoms & Scout Badges."""
    totalChallenges = 0
    completedCount = 0
    incompleteCount = 0
    remainingAtoms = 0
    remainingTadpole = 0
    remainingPossum = 0

    for cat in categories:
        catChallenges = cat.get("challenges") or []
        catDone = 0
        for chal in catChallenges:
            totalChallenges += 1
            isDone = bool(chal.get("completed"))
            if isDone:
                completedCount += 1
                catDone += 1
            else:
                incompleteCount += 1
                for rew in chal.get("rewards") or []:
                    rType = int(rew.get("type", -1))
                    rCount = int(rew.get("count") or 0)
                    if rType == rewardTypeAtoms and rCount > 0:
                        remainingAtoms += rCount
                    elif rType == rewardTypeTadpoleBadges and rCount > 0:
                        remainingTadpole += rCount
                    elif rType == rewardTypePossumBadges and rCount > 0:
                        remainingPossum += rCount
        cat["total_count"] = len(catChallenges)
        cat["completed_count"] = catDone
        cat["incomplete_count"] = len(catChallenges) - catDone

    return {
        "category_count": len(categories),
        "total_challenge_count": totalChallenges,
        "completed_count": completedCount,
        "incomplete_count": incompleteCount,
        "remaining_atoms": remainingAtoms,
        "remaining_tadpole_badges": remainingTadpole,
        "remaining_possum_badges": remainingPossum,
    }


def normalizeWorkbenchRecipes(rawWB: dict | None) -> dict | None:
    """Normalizes the optional workbench_recipes section captured by Terminal76Challenges v0.3.0+."""
    if not isinstance(rawWB, dict):
        return None
    rawCats = rawWB.get("categories")
    if not isinstance(rawCats, dict) or not rawCats:
        return None

    cleanCats: dict[str, list[str]] = {}
    totalRecipes = 0
    glyphStripPat = re.compile(r"[¬§¢¼]+")

    for rawCatName, rawItems in list(rawCats.items())[:80]:
        catKey = " ".join(str(rawCatName or "").strip().split())[:64]
        if not catKey or not isinstance(rawItems, list):
            continue
        seenItems: set[str] = set()
        cleanItems: list[str] = []
        for rawItem in rawItems[:500]:
            cleaned = " ".join(glyphStripPat.sub("", str(rawItem or "")).split())[:120]
            if cleaned and cleaned.lower() not in seenItems:
                seenItems.add(cleaned.lower())
                cleanItems.append(cleaned)
        if cleanItems:
            cleanItems.sort()
            cleanCats[catKey] = cleanItems
            totalRecipes += len(cleanItems)

    if not cleanCats:
        return None

    return {
        "captured_at_utc": str(rawWB.get("captured_at_utc") or "")[:40],
        "category_count": len(cleanCats),
        "recipe_count": totalRecipes,
        "categories": cleanCats,
    }


def parseModExportJSON(rawText: str | bytes) -> tuple[dict, dict | None]:
    """
    Validates and normalizes either:
    1) A live xScal Terminal76_Challenges.json export (schema_version == 1), or
    2) A Terminal76 Lifetime Challenges Backup JSON (containing snapshot + user_state).

    Returns (normalizedSnapshot, optionalRestoredUserState).
    Raises ValueError on malformed or unsupported files.
    """
    if isinstance(rawText, bytes):
        if len(rawText) > maxUploadBytes:
            raise ValueError("File exceeds the 5 MB upload limit.")
        textVal = rawText.decode("utf-8-sig", errors="strict")
    else:
        textVal = str(rawText or "")
        if len(textVal.encode("utf-8")) > maxUploadBytes:
            raise ValueError("File exceeds the 5 MB upload limit.")

    try:
        parsed = json.loads(textVal)
    except json.JSONDecodeError as err:
        raise ValueError(f"Invalid JSON file: {err.msg}") from err

    if not isinstance(parsed, dict):
        raise ValueError("JSON root must be an object.")

    restoredUserState: dict | None = None
    sourceObj = parsed
    if parsed.get("backup_type") == "terminal76_lifetime_challenges" and isinstance(parsed.get("snapshot"), dict):
        sourceObj = parsed["snapshot"]
        if isinstance(parsed.get("user_state"), dict):
            restoredUserState = normalizeUserState(parsed["user_state"])

    rawCategories = sourceObj.get("categories")
    if not isinstance(rawCategories, list) or not rawCategories:
        raise ValueError("Missing 'categories' list. Please upload Terminal76_Challenges.json from the xScal mod.")

    if len(rawCategories) > maxCategoriesAllowed:
        raise ValueError(f"Too many categories in file (max {maxCategoriesAllowed}).")

    normalizedCategories: list[dict] = []
    runningChallengeCount = 0

    for rawCat in rawCategories:
        if not isinstance(rawCat, dict):
            continue
        catType = int(rawCat.get("type") if rawCat.get("type") is not None else 2)
        if catType in excludedCategoryTypes:
            continue

        catName = str(rawCat.get("name") or "").strip()[:64] or "Uncategorized"
        catEnabled = bool(rawCat.get("enabled", True))
        rawChallenges = rawCat.get("challenges")
        if not isinstance(rawChallenges, list):
            rawChallenges = []

        normChallenges: list[dict] = []
        for idx, rawChal in enumerate(rawChallenges):
            if not isinstance(rawChal, dict):
                continue
            runningChallengeCount += 1
            if runningChallengeCount > maxChallengesAllowed:
                raise ValueError(f"Too many challenges in file (max {maxChallengesAllowed}).")

            chalText = str(rawChal.get("text") or "").strip()[:240]
            if not chalText:
                continue

            chalID = int(rawChal.get("id") or 0)
            if isExcludedRepeatableLifetimeChallenge(chalID, chalText):
                continue
            if chalID <= 0:
                # Stable fallback ID if a custom export omits numeric ID
                chalID = abs(hash((catName.lower(), chalText.lower(), idx))) % 1_000_000_000

            currVal = _toCleanNumber(rawChal.get("current_value"), 0)
            targetVal = _toCleanNumber(rawChal.get("threshold_value"), 0)
            isDone = bool(rawChal.get("completed")) or (targetVal > 0 and currVal >= targetVal)

            normRewards: list[dict] = []
            for rawRew in rawChal.get("rewards") or []:
                if not isinstance(rawRew, dict):
                    continue
                normRewards.append(
                    {
                        "type": int(rawRew.get("type") if rawRew.get("type") is not None else 999),
                        "type_name": str(rawRew.get("type_name") or "Other").strip()[:48],
                        "count": _toCleanNumber(rawRew.get("count"), 0),
                        "name": str(rawRew.get("name") or "").strip()[:80],
                        "icon_name": str(rawRew.get("icon_name") or "").strip()[:64],
                    }
                )

            normSubs: list[dict] = []
            for subIdx, rawSub in enumerate(rawChal.get("sub_challenges") or []):
                if not isinstance(rawSub, dict):
                    continue
                subText = str(rawSub.get("text") or "").strip()[:240]
                if not subText:
                    continue
                subID = int(rawSub.get("id") or 0)
                subCurr = _toCleanNumber(rawSub.get("current_value"), 0)
                subTarget = _toCleanNumber(rawSub.get("threshold_value"), 0)
                subDone = bool(rawSub.get("completed")) or (subTarget > 0 and subCurr >= subTarget)
                normSubs.append(
                    {
                        "id": subID,
                        "sub_key": buildSubChallengeKey(chalID, subIdx, subID),
                        "text": subText,
                        "current_value": subTarget if subDone and subTarget > 0 else subCurr,
                        "threshold_value": subTarget,
                        "completed": subDone,
                    }
                )

            normChallenges.append(
                {
                    "id": chalID,
                    "category": catName,
                    "text": chalText,
                    "current_value": targetVal if isDone and targetVal > 0 else currVal,
                    "threshold_value": targetVal,
                    "completed": isDone,
                    "tracked": bool(rawChal.get("tracked", False)),
                    "is_fo1st": bool(rawChal.get("is_fo1st", False)),
                    "sort_value": _toCleanNumber(rawChal.get("sort_value"), 0),
                    "tooltip": str(rawChal.get("tooltip") or "").strip()[:320],
                    "rewards": normRewards,
                    "sub_challenges": normSubs,
                }
            )

        normalizedCategories.append(
            {
                "name": catName,
                "type": catType,
                "enabled": catEnabled,
                "challenges": normChallenges,
            }
        )

    if not normalizedCategories or runningChallengeCount == 0:
        raise ValueError("No non-Daily/non-Weekly lifetime challenges were found in this file.")

    playerRaw = sourceObj.get("player") if isinstance(sourceObj.get("player"), dict) else {}
    playerClean: dict = {}
    if playerRaw.get("name"):
        playerClean["name"] = str(playerRaw.get("name")).strip()[:48]
    if playerRaw.get("level"):
        try:
            playerClean["level"] = max(0, int(playerRaw.get("level")))
        except (ValueError, TypeError):
            pass

    summaryObj = computeSnapshotSummary(normalizedCategories)
    workbenchObj = normalizeWorkbenchRecipes(sourceObj.get("workbench_recipes"))
    normalizedSnapshot = {
        "schema_version": 1,
        "exporter": str(sourceObj.get("exporter") or "Terminal76Challenges")[:48],
        "exporter_version": str(sourceObj.get("exporter_version") or "")[:24],
        "exported_at_utc": str(sourceObj.get("exported_at_utc") or "")[:40],
        "imported_at_utc": _utcNowISO(),
        "platform": str(sourceObj.get("platform") or "PC").upper()[:8],
        "player": playerClean,
        "summary": summaryObj,
        "categories": normalizedCategories,
    }
    if workbenchObj is not None:
        normalizedSnapshot["workbench_recipes"] = workbenchObj
    return normalizedSnapshot, restoredUserState


def computeImportDiff(prevSnapshot: dict | None, newSnapshot: dict) -> dict:
    """Computes human-friendly progress changes between a previous snapshot and a new mod export."""
    if not prevSnapshot or not isinstance(prevSnapshot.get("categories"), list):
        summary = newSnapshot.get("summary") or {}
        return {
            "is_first_import": True,
            "total_imported": int(summary.get("total_challenge_count") or 0),
            "newly_completed": [],
            "progress_advanced": 0,
            "newly_completed_subs": 0,
            "new_challenges_added": 0,
        }

    prevByID: dict[int, dict] = {}
    prevSubsByKey: dict[str, bool] = {}
    for cat in prevSnapshot.get("categories") or []:
        for chal in cat.get("challenges") or []:
            cid = int(chal.get("id") or 0)
            prevByID[cid] = chal
            for sub in chal.get("sub_challenges") or []:
                sKey = str(sub.get("sub_key") or buildSubChallengeKey(cid, 0, int(sub.get("id") or 0)))
                prevSubsByKey[sKey] = bool(sub.get("completed"))

    newlyCompleted: list[str] = []
    progressAdvanced = 0
    newlyCompletedSubs = 0
    newChallengesAdded = 0

    for cat in newSnapshot.get("categories") or []:
        for chal in cat.get("challenges") or []:
            cid = int(chal.get("id") or 0)
            prevChal = prevByID.get(cid)
            if prevChal is None:
                newChallengesAdded += 1
            else:
                wasDone = bool(prevChal.get("completed"))
                nowDone = bool(chal.get("completed"))
                if not wasDone and nowDone:
                    newlyCompleted.append(str(chal.get("text") or ""))
                elif not nowDone:
                    prevCurr = float(prevChal.get("current_value") or 0)
                    nowCurr = float(chal.get("current_value") or 0)
                    if nowCurr > prevCurr:
                        progressAdvanced += 1

            for sub in chal.get("sub_challenges") or []:
                sKey = str(sub.get("sub_key") or "")
                if bool(sub.get("completed")) and sKey in prevSubsByKey and not prevSubsByKey[sKey]:
                    newlyCompletedSubs += 1

    return {
        "is_first_import": False,
        "total_imported": int((newSnapshot.get("summary") or {}).get("total_challenge_count") or 0),
        "newly_completed": newlyCompleted,
        "progress_advanced": progressAdvanced,
        "newly_completed_subs": newlyCompletedSubs,
        "new_challenges_added": newChallengesAdded,
    }


def _reconcileUserStateWithSnapshot(userState: dict, snapshot: dict) -> dict:
    """Auto-clears manual completion ticks once the in-game export confirms them completed."""
    cleanState = normalizeUserState(userState)
    gameDoneChalIDs: set[int] = set()
    gameDoneSubKeys: set[str] = set()
    for cat in snapshot.get("categories") or []:
        for chal in cat.get("challenges") or []:
            if chal.get("completed"):
                gameDoneChalIDs.add(int(chal.get("id") or 0))
            for sub in chal.get("sub_challenges") or []:
                if sub.get("completed") and sub.get("sub_key"):
                    gameDoneSubKeys.add(str(sub["sub_key"]))

    cleanState["manual_done_ids"] = [
        cid for cid in cleanState["manual_done_ids"] if cid not in gameDoneChalIDs
    ]
    cleanState["manual_done_sub_keys"] = [
        sk for sk in cleanState["manual_done_sub_keys"] if sk not in gameDoneSubKeys
    ]
    return cleanState


def _createEmptyGuestEnvelope() -> dict:
    return {
        "backup_type": "terminal76_lifetime_challenges",
        "schema_version": 1,
        "snapshot": None,
        "user_state": createEmptyUserState(),
    }


def syncBrowserLifetimeChallenges(isSignedIn: bool) -> dict | None:
    """
    Mounts the zero-height localStorage bridge once per page run on /challenges.
    - For guests: hydrates st.session_state["guestLifetimeChallenges"] from browser localStorage.
    - For signed-in Discord users: detects any leftover guest localStorage snapshot so the UI
      can offer a 1-click migration into their Discord-synced SQLite profile.
    """
    import streamlit as st

    bridgeComp = _getLifetimeChallengesBridge()
    if "lifetimeBrowserHydrated" not in st.session_state:
        st.session_state["lifetimeBrowserHydrated"] = False
    if "lifetimeBrowserReadNonce" not in st.session_state:
        st.session_state["lifetimeBrowserReadNonce"] = secrets.token_hex(6)
    if "guestLifetimeChallenges" not in st.session_state:
        st.session_state["guestLifetimeChallenges"] = _createEmptyGuestEnvelope()
    if "unsyncedLifetimeBrowserData" not in st.session_state:
        st.session_state["unsyncedLifetimeBrowserData"] = None
    if "pendingLifetimeBrowserOp" not in st.session_state:
        st.session_state["pendingLifetimeBrowserOp"] = None

    pendingOp = st.session_state.get("pendingLifetimeBrowserOp")
    if isinstance(pendingOp, dict) and pendingOp.get("opID"):
        res = bridgeComp(
            data=pendingOp,
            key="t76LifetimeChallengesBridge",
            on_ackedOpID_change=lambda: None,
            on_loaded_change=lambda: None,
        )
        if res and getattr(res, "ackedOpID", None) == pendingOp["opID"]:
            st.session_state["pendingLifetimeBrowserOp"] = None
            if pendingOp.get("action") == "clear":
                st.session_state["unsyncedLifetimeBrowserData"] = None
                st.session_state["guestLifetimeChallenges"] = _createEmptyGuestEnvelope()
    elif not st.session_state["lifetimeBrowserHydrated"]:
        readNonce = st.session_state["lifetimeBrowserReadNonce"]
        res = bridgeComp(
            data={"readNonce": readNonce},
            key="t76LifetimeChallengesBridge",
            on_ackedOpID_change=lambda: None,
            on_loaded_change=lambda: None,
        )
        loadedVal = getattr(res, "loaded", None) if res else None
        if isinstance(loadedVal, dict) and loadedVal.get("nonce") == readNonce:
            st.session_state["lifetimeBrowserHydrated"] = True
            rawText = str(loadedVal.get("rawJSON") or "").strip()
            if rawText:
                try:
                    parsed = json.loads(rawText)
                    if isinstance(parsed, dict) and isinstance(parsed.get("snapshot"), dict):
                        snapObj, _ = parseModExportJSON(json.dumps(parsed["snapshot"]))
                        stateObj = normalizeUserState(parsed.get("user_state"))
                        envelope = {
                            "backup_type": "terminal76_lifetime_challenges",
                            "schema_version": 1,
                            "snapshot": snapObj,
                            "user_state": stateObj,
                        }
                        if isSignedIn:
                            st.session_state["unsyncedLifetimeBrowserData"] = envelope
                        else:
                            st.session_state["guestLifetimeChallenges"] = envelope
                            st.rerun()
                except (ValueError, TypeError):
                    pass

    return st.session_state.get("unsyncedLifetimeBrowserData")


def queueClearBrowserLifetimeChallenges() -> None:
    """Queues removal of the guest localStorage snapshot after syncing to a Discord account."""
    import streamlit as st

    st.session_state["unsyncedLifetimeBrowserData"] = None
    st.session_state["pendingLifetimeBrowserOp"] = {
        "opID": secrets.token_hex(8),
        "action": "clear",
    }


class LifetimeChallengeStore:
    """
    Unified interface over PersonalChallengesDB (Discord signed-in) and
    browser localStorage (Guest mode).
    """

    def __init__(self, ownerDiscordID: str | None = None, db: PersonalChallengesDB | None = None):
        self.ownerID = str(ownerDiscordID) if ownerDiscordID else None
        self.isCloudSynced = bool(self.ownerID)
        self.db = db if db is not None else (PersonalChallengesDB() if self.isCloudSynced else None)

    def _guestEnvelope(self) -> dict:
        import streamlit as st

        if "guestLifetimeChallenges" not in st.session_state:
            st.session_state["guestLifetimeChallenges"] = _createEmptyGuestEnvelope()
        return st.session_state["guestLifetimeChallenges"]

    def _saveGuestEnvelope(self, envelope: dict) -> None:
        import streamlit as st

        st.session_state["guestLifetimeChallenges"] = envelope
        st.session_state["pendingLifetimeBrowserOp"] = {
            "opID": secrets.token_hex(8),
            "action": "set",
            "payload": json.dumps(envelope, separators=(",", ":"), ensure_ascii=False),
        }

    def loadData(self) -> tuple[dict | None, dict]:
        """Returns (snapshotOrNone, normalizedUserState)."""
        if self.isCloudSynced and self.db and self.ownerID:
            profile = self.db.getProfile(self.ownerID)
            if not profile or not profile.get("snapshot"):
                return None, createEmptyUserState()
            return profile["snapshot"], normalizeUserState(profile.get("user_state"))

        env = self._guestEnvelope()
        snap = env.get("snapshot") if isinstance(env.get("snapshot"), dict) else None
        return snap, normalizeUserState(env.get("user_state"))

    def importModOrBackupJSON(self, rawText: str | bytes) -> dict:
        """
        Parses Terminal76_Challenges.json (or a Terminal76 backup JSON), reconciles manual ticks,
        persists to SQLite (signed in) or browser localStorage (guest), and returns diff summary.
        """
        prevSnapshot, prevState = self.loadData()
        newSnapshot, restoredState = parseModExportJSON(rawText)
        mergedState = restoredState if restoredState is not None else prevState
        reconciledState = _reconcileUserStateWithSnapshot(mergedState, newSnapshot)
        diffSummary = computeImportDiff(prevSnapshot, newSnapshot)

        if self.isCloudSynced and self.db and self.ownerID:
            self.db.saveProfile(self.ownerID, newSnapshot, reconciledState)
        else:
            self._saveGuestEnvelope(
                {
                    "backup_type": "terminal76_lifetime_challenges",
                    "schema_version": 1,
                    "snapshot": newSnapshot,
                    "user_state": reconciledState,
                }
            )
        return diffSummary

    def migrateGuestEnvelopeToAccount(self, guestEnvelope: dict) -> dict:
        """Migrates a guest browser localStorage snapshot into the signed-in Discord SQLite profile."""
        if not (self.isCloudSynced and self.db and self.ownerID):
            raise RuntimeError("Sign in with Discord to sync guest data.")
        snap = guestEnvelope.get("snapshot")
        if not isinstance(snap, dict):
            raise ValueError("Guest browser snapshot is empty.")
        stateObj = normalizeUserState(guestEnvelope.get("user_state"))
        prevSnap, _ = self.loadData()
        diffSummary = computeImportDiff(prevSnap, snap)
        reconciled = _reconcileUserStateWithSnapshot(stateObj, snap)
        self.db.saveProfile(self.ownerID, snap, reconciled)
        queueClearBrowserLifetimeChallenges()
        return diffSummary

    def _persistUserState(self, newState: dict) -> None:
        clean = normalizeUserState(newState)
        if self.isCloudSynced and self.db and self.ownerID:
            self.db.saveUserState(self.ownerID, clean)
        else:
            env = dict(self._guestEnvelope())
            env["user_state"] = clean
            self._saveGuestEnvelope(env)

    def togglePin(self, challengeID: int) -> bool:
        _, stateObj = self.loadData()
        cid = int(challengeID)
        pins = list(stateObj["pinned_ids"])
        if cid in pins:
            pins.remove(cid)
            isNowPinned = False
        else:
            pins.append(cid)
            isNowPinned = True
        stateObj["pinned_ids"] = pins
        self._persistUserState(stateObj)
        return isNowPinned

    def toggleManualChallengeDone(self, challengeID: int) -> bool:
        _, stateObj = self.loadData()
        cid = int(challengeID)
        doneList = list(stateObj["manual_done_ids"])
        if cid in doneList:
            doneList.remove(cid)
            isNowDone = False
        else:
            doneList.append(cid)
            isNowDone = True
        stateObj["manual_done_ids"] = doneList
        self._persistUserState(stateObj)
        return isNowDone

    def toggleManualSubDone(self, subKey: str) -> bool:
        _, stateObj = self.loadData()
        cleanKey = str(subKey or "").strip()
        if not cleanKey:
            return False
        subList = list(stateObj["manual_done_sub_keys"])
        if cleanKey in subList:
            subList.remove(cleanKey)
            isNowDone = False
        else:
            subList.append(cleanKey)
            isNowDone = True
        stateObj["manual_done_sub_keys"] = subList
        self._persistUserState(stateObj)
        return isNowDone

    def setChallengeNote(self, challengeID: int, noteText: str) -> None:
        _, stateObj = self.loadData()
        keyStr = str(int(challengeID))
        cleanNote = str(noteText or "").strip()[:280]
        notesMap = dict(stateObj["notes"])
        if cleanNote:
            notesMap[keyStr] = cleanNote
        else:
            notesMap.pop(keyStr, None)
        stateObj["notes"] = notesMap
        self._persistUserState(stateObj)

    def exportBackupJSON(self) -> str:
        snap, stateObj = self.loadData()
        payload = {
            "backup_type": "terminal76_lifetime_challenges",
            "schema_version": 1,
            "exported_at": _utcNowISO(),
            "snapshot": snap,
            "user_state": stateObj,
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def clearAll(self) -> None:
        if self.isCloudSynced and self.db and self.ownerID:
            self.db.deleteProfile(self.ownerID)
        else:
            queueClearBrowserLifetimeChallenges()
