"""
Unified Dual-Storage Adapter for Personal Stash & Trade Tracker.

- Signed-in users (Discord): persisted server-side in isolated SQLite (data/personal_stash.db)
  so inventory and trade history sync automatically across all devices.
- Guest users (no login): persisted locally in the visitor's browser localStorage via a
  zero-dependency native Streamlit v2 JS component (terminal76_stash_storage).
- Also detects unsynced localStorage data after a user signs in so they can migrate their
  guest stash into their Discord account immediately or later via a persistent button.
"""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import sqlite3

import streamlit as st

from config import DB_PATH as marketHistoryDBPath
from database.personal_stash_db import (
    PersonalStashDB,
    buildStashItemKey,
    maxAccountSlots,
    maxAskingPrice,
    maxCharacterSlots,
    sanitizeAskingCurrency,
    sanitizeAskingPrice,
    validAskingCurrencies,
    validCurrencies,
    validPlatforms,
    validTradeTypes,
)

localStorageKey = "terminal76_personal_stash_v1"

stashStorageBridgeJS = f"""
export default function(component) {{
    const {{ data, setTriggerValue }} = component;
    if (!data) return;
    const keyName = {json.dumps(localStorageKey)};

    // 1. Apply queued write or clear op (deduped by opID)
    if (data.opID && window.__t76LastStashOpID !== data.opID) {{
        window.__t76LastStashOpID = data.opID;
        try {{
            if (data.action === "set" && typeof data.payload === "string") {{
                window.localStorage.setItem(keyName, data.payload);
            }} else if (data.action === "clear") {{
                window.localStorage.removeItem(keyName);
            }}
        }} catch (_err) {{
            // Ignore storage quota or private-mode exceptions cleanly
        }}
        setTriggerValue("ackedOpID", data.opID);
        return;
    }}

    // 2. One-time hydration read per mount nonce
    if (data.readNonce && window.__t76LastStashReadNonce !== data.readNonce) {{
        window.__t76LastStashReadNonce = data.readNonce;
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

stashStorageBridge = st.components.v2.component(
    "terminal76_stash_storage",
    js=stashStorageBridgeJS,
)


def _utcNowISO() -> str:
    return datetime.now(timezone.utc).isoformat()


def createEmptyGuestPayload() -> dict:
    return {
        "schema_version": 1,
        "next_item_id": 1,
        "next_trade_id": 1,
        "settings": {
            "reddit_auto_track": False,
            "reddit_username": "",
            "default_platform": "PC",
        },
        "characters": [
            {"platform": "PC", "account_slot": 1, "char_slot": 1, "char_name": "Main"},
            {"platform": "PS", "account_slot": 1, "char_slot": 1, "char_name": "Main"},
            {"platform": "XB", "account_slot": 1, "char_slot": 1, "char_name": "Main"},
        ],
        "items": [],
        "trades": [],
    }


def _normalizeGuestPayload(rawObj: dict | None) -> dict:
    base = createEmptyGuestPayload()
    if not isinstance(rawObj, dict):
        return base

    settingsRaw = rawObj.get("settings") if isinstance(rawObj.get("settings"), dict) else {}
    base["settings"] = {
        "reddit_auto_track": bool(settingsRaw.get("reddit_auto_track", False)),
        "reddit_username": str(settingsRaw.get("reddit_username") or ""),
        "default_platform": (
            str(settingsRaw.get("default_platform") or "PC")
            if str(settingsRaw.get("default_platform") or "PC") in validPlatforms
            else "PC"
        ),
    }

    charsList: list[dict] = []
    seenCharKeys: set[tuple[str, int, int]] = set()
    for ch in rawObj.get("characters") or []:
        plat = str(ch.get("platform") or "PC").upper()
        if plat not in validPlatforms:
            continue
        accSlot = max(1, min(maxAccountSlots, int(ch.get("account_slot") or 1)))
        charSlot = max(1, min(maxCharacterSlots, int(ch.get("char_slot") or 1)))
        key = (plat, accSlot, charSlot)
        if key in seenCharKeys:
            continue
        seenCharKeys.add(key)
        cName = str(ch.get("char_name") or ("Main" if charSlot == 1 else f"Character {charSlot}")).strip()[:32]
        charsList.append(
            {
                "platform": plat,
                "account_slot": accSlot,
                "char_slot": charSlot,
                "char_name": cName or "Main",
            }
        )
    for plat in validPlatforms:
        if (plat, 1, 1) not in seenCharKeys:
            charsList.append({"platform": plat, "account_slot": 1, "char_slot": 1, "char_name": "Main"})
    base["characters"] = charsList

    itemsList: list[dict] = []
    maxItemID = 0
    for idx, it in enumerate(rawObj.get("items") or [], start=1):
        plat = str(it.get("platform") or "PC").upper()
        itemName = str(it.get("item_name") or "").strip()
        if plat not in validPlatforms or not itemName:
            continue
        itemID = int(it.get("id") or idx)
        maxItemID = max(maxItemID, itemID)
        stars = max(0, min(4, int(it.get("star_count") or 0)))
        itemsList.append(
            {
                "id": itemID,
                "platform": plat,
                "account_slot": max(1, min(maxAccountSlots, int(it.get("account_slot") or 1))),
                "char_slot": max(1, min(maxCharacterSlots, int(it.get("char_slot") or 1))),
                "item_key": str(it.get("item_key") or buildStashItemKey(itemName, stars)),
                "item_name": itemName,
                "item_type": str(it.get("item_type") or "Other").strip() or "Other",
                "star_count": stars,
                "qty": max(1, int(it.get("qty") or 1)),
                "asking_price": sanitizeAskingPrice(it.get("asking_price")),
                "asking_currency": sanitizeAskingCurrency(it.get("asking_currency")),
                "notes": str(it.get("notes") or "").strip()[:240],
                "created_at": str(it.get("created_at") or _utcNowISO()),
                "updated_at": str(it.get("updated_at") or _utcNowISO()),
            }
        )
    base["items"] = itemsList
    base["next_item_id"] = max(int(rawObj.get("next_item_id") or 1), maxItemID + 1)

    tradesList: list[dict] = []
    maxTradeID = 0
    for idx, tr in enumerate(rawObj.get("trades") or [], start=1):
        plat = str(tr.get("platform") or "PC").upper()
        itemName = str(tr.get("item_name") or "").strip()
        if plat not in validPlatforms or not itemName:
            continue
        tradeID = int(tr.get("id") or idx)
        maxTradeID = max(maxTradeID, tradeID)
        tType = str(tr.get("trade_type") or "SOLD").upper()
        if tType not in validTradeTypes:
            tType = "SOLD"
        curr = str(tr.get("currency") or "L")
        if curr not in validCurrencies:
            curr = "L"
        priceRaw = tr.get("price_total")
        priceVal = float(priceRaw) if priceRaw is not None and str(priceRaw).strip() != "" else None
        tradesList.append(
            {
                "id": tradeID,
                "platform": plat,
                "account_slot": max(1, min(maxAccountSlots, int(tr.get("account_slot") or 1))),
                "char_slot": int(tr["char_slot"]) if tr.get("char_slot") else None,
                "trade_type": tType,
                "item_name": itemName,
                "qty": max(1, int(tr.get("qty") or 1)),
                "price_total": priceVal,
                "currency": curr,
                "counterparty": str(tr.get("counterparty") or "").strip()[:80],
                "source": str(tr.get("source") or "MANUAL").strip().upper(),
                "external_post_id": str(tr["external_post_id"]).strip() if tr.get("external_post_id") else None,
                "notes": str(tr.get("notes") or "").strip()[:240],
                "traded_at": str(tr.get("traded_at") or _utcNowISO()),
            }
        )
    base["trades"] = tradesList
    base["next_trade_id"] = max(int(rawObj.get("next_trade_id") or 1), maxTradeID + 1)
    return base


def pumpBrowserStashBridge(isSignedIn: bool) -> dict | None:
    """
    Mounts the invisible localStorage bridge cleanly:
    - Flushes any queued localStorage write/clear op.
    - Hydrates browser localStorage once per session so Guest Mode restores saved items,
      and Signed-In Mode can detect unsynced local browser items to offer migration.
    Returns the cached browser payload dict if any unsynced browser data exists, else None.
    """
    if "stashBrowserReadNonce" not in st.session_state:
        st.session_state["stashBrowserReadNonce"] = secrets.token_hex(6)
    if "stashBrowserHydrated" not in st.session_state:
        st.session_state["stashBrowserHydrated"] = False
    if "guestStashPayload" not in st.session_state:
        st.session_state["guestStashPayload"] = createEmptyGuestPayload()

    pendingOp = st.session_state.get("pendingStashBrowserOp")
    if pendingOp:
        res = stashStorageBridge(
            data=pendingOp,
            key="t76StashStorageBridge",
            on_ackedOpID_change=lambda: None,
            on_loaded_change=lambda: None,
        )
        if res and getattr(res, "ackedOpID", None) == pendingOp["opID"]:
            st.session_state["pendingStashBrowserOp"] = None
            if pendingOp.get("action") == "clear":
                st.session_state["unsyncedBrowserSnapshot"] = None
                st.session_state["guestStashPayload"] = createEmptyGuestPayload()
    elif not st.session_state["stashBrowserHydrated"]:
        readNonce = st.session_state["stashBrowserReadNonce"]
        res = stashStorageBridge(
            data={"readNonce": readNonce},
            key="t76StashStorageBridge",
            on_ackedOpID_change=lambda: None,
            on_loaded_change=lambda: None,
        )
        loadedVal = getattr(res, "loaded", None) if res else None
        if isinstance(loadedVal, dict) and loadedVal.get("nonce") == readNonce:
            st.session_state["stashBrowserHydrated"] = True
            rawText = str(loadedVal.get("rawJSON") or "").strip()
            if rawText:
                try:
                    parsed = _normalizeGuestPayload(json.loads(rawText))
                    if isSignedIn:
                        if parsed["items"] or parsed["trades"]:
                            st.session_state["unsyncedBrowserSnapshot"] = parsed
                    else:
                        st.session_state["guestStashPayload"] = parsed
                except (ValueError, TypeError):
                    pass

    return st.session_state.get("unsyncedBrowserSnapshot")


def queueClearBrowserStash() -> None:
    """Queues removal of the guest localStorage snapshot after syncing to a Discord account."""
    st.session_state["unsyncedBrowserSnapshot"] = None
    st.session_state["pendingStashBrowserOp"] = {
        "opID": secrets.token_hex(8),
        "action": "clear",
    }


class StashStore:
    """
    Unified interface over PersonalStashDB (when signed in via Discord) and
    browser localStorage (when browsing as a guest).
    """

    def __init__(self, ownerDiscordID: str | None = None, db: PersonalStashDB | None = None):
        self.ownerID = str(ownerDiscordID) if ownerDiscordID else None
        self.isCloudSynced = bool(self.ownerID)
        self.db = db if db is not None else (PersonalStashDB() if self.isCloudSynced else None)

    def _guestData(self) -> dict:
        if "guestStashPayload" not in st.session_state:
            st.session_state["guestStashPayload"] = createEmptyGuestPayload()
        return st.session_state["guestStashPayload"]

    def _saveGuestData(self, payload: dict) -> None:
        st.session_state["guestStashPayload"] = payload
        st.session_state["pendingStashBrowserOp"] = {
            "opID": secrets.token_hex(8),
            "action": "set",
            "payload": json.dumps(payload, separators=(",", ":")),
        }

    # --- Settings ---
    def getSettings(self) -> dict:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.getSettings(self.ownerID)
        return dict(self._guestData().get("settings") or {})

    def saveSettings(
        self,
        redditAutoTrack: bool,
        redditUsername: str,
        defaultPlatform: str = "PC",
    ) -> dict:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.saveSettings(
                self.ownerID,
                redditAutoTrack=redditAutoTrack,
                redditUsername=redditUsername,
                defaultPlatform=defaultPlatform,
            )
        cleanReddit = str(redditUsername or "").strip().removeprefix("u/").removeprefix("/u/").strip()
        safePlatform = defaultPlatform if defaultPlatform in validPlatforms else "PC"
        data = self._guestData()
        data["settings"] = {
            "reddit_auto_track": bool(redditAutoTrack),
            "reddit_username": cleanReddit,
            "default_platform": safePlatform,
        }
        self._saveGuestData(data)
        return dict(data["settings"])

    # --- Characters ---
    def getCharacters(self, platform: str, accountSlot: int) -> list[dict]:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.getCharacters(self.ownerID, platform, accountSlot)
        safePlat = platform if platform in validPlatforms else "PC"
        safeAcc = max(1, min(maxAccountSlots, int(accountSlot)))
        data = self._guestData()
        chars = [
            c
            for c in data["characters"]
            if c["platform"] == safePlat and int(c["account_slot"]) == safeAcc
        ]
        if not any(int(c["char_slot"]) == 1 for c in chars):
            mainRow = {"platform": safePlat, "account_slot": safeAcc, "char_slot": 1, "char_name": "Main"}
            data["characters"].append(mainRow)
            chars.append(mainRow)
        chars.sort(key=lambda c: int(c["char_slot"]))
        return [{"char_slot": int(c["char_slot"]), "char_name": c["char_name"]} for c in chars]

    def addCharacter(
        self, platform: str, accountSlot: int, charName: str | None = None
    ) -> dict | None:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.addCharacter(self.ownerID, platform, accountSlot, charName=charName)
        safePlat = platform if platform in validPlatforms else "PC"
        safeAcc = max(1, min(maxAccountSlots, int(accountSlot)))
        existing = self.getCharacters(safePlat, safeAcc)
        usedSlots = {int(c["char_slot"]) for c in existing}
        nextSlot = next((s for s in range(1, maxCharacterSlots + 1) if s not in usedSlots), None)
        if nextSlot is None:
            return None
        cleanName = (str(charName or "").strip() or f"Character {nextSlot}")[:32]
        data = self._guestData()
        data["characters"].append(
            {
                "platform": safePlat,
                "account_slot": safeAcc,
                "char_slot": nextSlot,
                "char_name": cleanName,
            }
        )
        self._saveGuestData(data)
        return {"char_slot": nextSlot, "char_name": cleanName}

    def renameCharacter(
        self, platform: str, accountSlot: int, charSlot: int, newName: str
    ) -> bool:
        cleanName = str(newName or "").strip()[:32]
        if not cleanName:
            return False
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.renameCharacter(self.ownerID, platform, accountSlot, charSlot, cleanName)
        safePlat = platform if platform in validPlatforms else "PC"
        safeAcc = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        self.getCharacters(safePlat, safeAcc)
        data = self._guestData()
        updated = False
        for c in data["characters"]:
            if c["platform"] == safePlat and int(c["account_slot"]) == safeAcc and int(c["char_slot"]) == safeChar:
                c["char_name"] = cleanName
                updated = True
                break
        if updated:
            self._saveGuestData(data)
        return updated

    # --- Stash Items ---
    def listStashItems(
        self,
        platform: str,
        accountSlot: int | None = None,
        charSlot: int | None = None,
    ) -> list[dict]:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.listStashItems(self.ownerID, platform, accountSlot=accountSlot, charSlot=charSlot)
        safePlat = platform if platform in validPlatforms else "PC"
        out = []
        for it in self._guestData()["items"]:
            if it["platform"] != safePlat:
                continue
            if accountSlot is not None and int(it["account_slot"]) != int(accountSlot):
                continue
            if charSlot is not None and int(it["char_slot"]) != int(charSlot):
                continue
            out.append(dict(it))
        out.sort(key=lambda r: (r["item_name"].lower(), -int(r.get("star_count") or 0)))
        return out

    def addOrMergeStashItem(
        self,
        platform: str,
        accountSlot: int,
        charSlot: int,
        itemName: str,
        qty: int = 1,
        itemType: str = "Other",
        starCount: int = 0,
        notes: str = "",
        askingPrice: int | None = None,
        askingCurrency: str = "L",
    ) -> int:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.addOrMergeStashItem(
                self.ownerID,
                platform=platform,
                accountSlot=accountSlot,
                charSlot=charSlot,
                itemName=itemName,
                qty=qty,
                itemType=itemType,
                starCount=starCount,
                notes=notes,
                askingPrice=askingPrice,
                askingCurrency=askingCurrency,
            )
        cleanName = str(itemName or "").strip()
        if not cleanName:
            raise ValueError("Item name cannot be empty.")
        safePlat = platform if platform in validPlatforms else "PC"
        safeAcc = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        safeQty = max(1, int(qty or 1))
        safeStars = max(0, min(4, int(starCount or 0)))
        safeType = str(itemType or "Other").strip() or "Other"
        cleanNotes = str(notes or "").strip()[:240]
        safeAsking = sanitizeAskingPrice(askingPrice)
        safeAskCurr = sanitizeAskingCurrency(askingCurrency)
        itemKey = buildStashItemKey(cleanName, safeStars)
        nowISO = _utcNowISO()

        self.getCharacters(safePlat, safeAcc)
        data = self._guestData()
        for existing in data["items"]:
            if (
                existing["platform"] == safePlat
                and int(existing["account_slot"]) == safeAcc
                and int(existing["char_slot"]) == safeChar
                and existing["item_key"] == itemKey
            ):
                existing["qty"] = int(existing["qty"]) + safeQty
                existing["item_type"] = safeType
                if safeAsking is not None:
                    existing["asking_price"] = safeAsking
                    existing["asking_currency"] = safeAskCurr
                if cleanNotes and cleanNotes not in (existing.get("notes") or ""):
                    existing["notes"] = f"{existing.get('notes') or ''} | {cleanNotes}".strip(" |")[:240]
                existing["updated_at"] = nowISO
                self._saveGuestData(data)
                return int(existing["id"])

        newID = int(data.get("next_item_id") or 1)
        data["next_item_id"] = newID + 1
        data["items"].append(
            {
                "id": newID,
                "platform": safePlat,
                "account_slot": safeAcc,
                "char_slot": safeChar,
                "item_key": itemKey,
                "item_name": cleanName,
                "item_type": safeType,
                "star_count": safeStars,
                "qty": safeQty,
                "asking_price": safeAsking,
                "asking_currency": safeAskCurr,
                "notes": cleanNotes,
                "created_at": nowISO,
                "updated_at": nowISO,
            }
        )
        self._saveGuestData(data)
        return newID

    def updateItemAskingPrice(self, itemID: int, askingPrice: int | None) -> bool:
        """Updates only the user's expected unit sale price (0..40000 or None) for a stash row."""
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.updateItemAskingPrice(self.ownerID, itemID, askingPrice)
        safeAsking = sanitizeAskingPrice(askingPrice)
        data = self._guestData()
        for it in data["items"]:
            if int(it["id"]) == int(itemID):
                it["asking_price"] = safeAsking
                it["updated_at"] = _utcNowISO()
                self._saveGuestData(data)
                return True
        return False

    def updateItemAskingCurrency(self, itemID: int, askingCurrency: str) -> bool:
        """Updates only the user's expected sale currency ('L' or 'c') for a stash row."""
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.updateItemAskingCurrency(self.ownerID, itemID, askingCurrency)
        safeCurr = sanitizeAskingCurrency(askingCurrency)
        data = self._guestData()
        for it in data["items"]:
            if int(it["id"]) == int(itemID):
                it["asking_currency"] = safeCurr
                it["updated_at"] = _utcNowISO()
                self._saveGuestData(data)
                return True
        return False

    def adjustItemQty(self, itemID: int, delta: int) -> int:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.adjustItemQty(self.ownerID, itemID, delta)
        data = self._guestData()
        for idx, it in enumerate(data["items"]):
            if int(it["id"]) == int(itemID):
                newQty = int(it["qty"]) + int(delta)
                if newQty <= 0:
                    data["items"].pop(idx)
                    self._saveGuestData(data)
                    return 0
                it["qty"] = newQty
                it["updated_at"] = _utcNowISO()
                self._saveGuestData(data)
                return newQty
        return 0

    def updateStashItem(
        self,
        itemID: int,
        qty: int,
        starCount: int,
        itemType: str,
        notes: str,
        askingPrice: int | None = None,
        updateAskingPrice: bool = False,
        askingCurrency: str | None = None,
    ) -> bool:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.updateStashItem(
                self.ownerID,
                itemID,
                qty,
                starCount,
                itemType,
                notes,
                askingPrice=askingPrice,
                updateAskingPrice=updateAskingPrice,
                askingCurrency=askingCurrency,
            )
        if int(qty) <= 0:
            return self.deleteStashItem(itemID)
        data = self._guestData()
        target = next((it for it in data["items"] if int(it["id"]) == int(itemID)), None)
        if not target:
            return False
        safeStars = max(0, min(4, int(starCount or 0)))
        resolvedAsking = (
            sanitizeAskingPrice(askingPrice) if updateAskingPrice else target.get("asking_price")
        )
        resolvedCurr = (
            sanitizeAskingCurrency(askingCurrency)
            if askingCurrency is not None
            else sanitizeAskingCurrency(target.get("asking_currency"))
        )
        newKey = buildStashItemKey(target["item_name"], safeStars)
        nowISO = _utcNowISO()
        collision = next(
            (
                it
                for it in data["items"]
                if int(it["id"]) != int(itemID)
                and it["platform"] == target["platform"]
                and int(it["account_slot"]) == int(target["account_slot"])
                and int(it["char_slot"]) == int(target["char_slot"])
                and it["item_key"] == newKey
            ),
            None,
        )
        if collision:
            collision["qty"] = int(collision["qty"]) + int(qty)
            if resolvedAsking is not None:
                collision["asking_price"] = resolvedAsking
                collision["asking_currency"] = resolvedCurr
            collision["notes"] = str(notes or "").strip()[:240]
            collision["updated_at"] = nowISO
            data["items"] = [it for it in data["items"] if int(it["id"]) != int(itemID)]
        else:
            target["item_key"] = newKey
            target["star_count"] = safeStars
            target["item_type"] = str(itemType or "Other").strip() or "Other"
            target["qty"] = int(qty)
            target["asking_price"] = resolvedAsking
            target["asking_currency"] = resolvedCurr
            target["notes"] = str(notes or "").strip()[:240]
            target["updated_at"] = nowISO
        self._saveGuestData(data)
        return True

    def moveStashItem(
        self,
        itemID: int,
        targetAccountSlot: int,
        targetCharSlot: int,
        moveQty: int | None = None,
    ) -> bool:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.moveStashItem(self.ownerID, itemID, targetAccountSlot, targetCharSlot, moveQty=moveQty)
        data = self._guestData()
        target = next((it for it in data["items"] if int(it["id"]) == int(itemID)), None)
        if not target:
            return False
        safeTargetAcc = max(1, min(maxAccountSlots, int(targetAccountSlot)))
        safeTargetChar = max(1, min(maxCharacterSlots, int(targetCharSlot)))
        if int(target["account_slot"]) == safeTargetAcc and int(target["char_slot"]) == safeTargetChar:
            return True

        curQty = int(target["qty"])
        qtyToMove = curQty if moveQty is None else max(1, min(curQty, int(moveQty)))
        nowISO = _utcNowISO()

        # Ensure destination character exists
        destChars = self.getCharacters(target["platform"], safeTargetAcc)
        if not any(int(c["char_slot"]) == safeTargetChar for c in destChars):
            data["characters"].append(
                {
                    "platform": target["platform"],
                    "account_slot": safeTargetAcc,
                    "char_slot": safeTargetChar,
                    "char_name": "Main" if safeTargetChar == 1 else f"Character {safeTargetChar}",
                }
            )

        destStack = next(
            (
                it
                for it in data["items"]
                if it["platform"] == target["platform"]
                and int(it["account_slot"]) == safeTargetAcc
                and int(it["char_slot"]) == safeTargetChar
                and it["item_key"] == target["item_key"]
            ),
            None,
        )
        if destStack:
            destStack["qty"] = int(destStack["qty"]) + qtyToMove
            if destStack.get("asking_price") is None and target.get("asking_price") is not None:
                destStack["asking_price"] = target.get("asking_price")
                destStack["asking_currency"] = sanitizeAskingCurrency(target.get("asking_currency"))
            destStack["updated_at"] = nowISO
        else:
            newID = int(data.get("next_item_id") or 1)
            data["next_item_id"] = newID + 1
            data["items"].append(
                {
                    "id": newID,
                    "platform": target["platform"],
                    "account_slot": safeTargetAcc,
                    "char_slot": safeTargetChar,
                    "item_key": target["item_key"],
                    "item_name": target["item_name"],
                    "item_type": target["item_type"],
                    "star_count": target["star_count"],
                    "qty": qtyToMove,
                    "asking_price": target.get("asking_price"),
                    "asking_currency": sanitizeAskingCurrency(target.get("asking_currency")),
                    "notes": target.get("notes") or "",
                    "created_at": nowISO,
                    "updated_at": nowISO,
                }
            )

        remaining = curQty - qtyToMove
        if remaining <= 0:
            data["items"] = [it for it in data["items"] if int(it["id"]) != int(itemID)]
        else:
            target["qty"] = remaining
            target["updated_at"] = nowISO
        self._saveGuestData(data)
        return True

    def deleteStashItem(self, itemID: int) -> bool:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.deleteStashItem(self.ownerID, itemID)
        data = self._guestData()
        beforeCount = len(data["items"])
        data["items"] = [it for it in data["items"] if int(it["id"]) != int(itemID)]
        if len(data["items"]) != beforeCount:
            self._saveGuestData(data)
            return True
        return False

    def clearCharacterItems(
        self,
        platform: str,
        accountSlot: int,
        charSlot: int,
        removeCharTab: bool = False,
    ) -> dict:
        """Clears all stash items for one character slot (and optionally removes extra slot 2-5 tab)."""
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.clearCharacterItems(
                self.ownerID,
                platform=platform,
                accountSlot=accountSlot,
                charSlot=charSlot,
                removeCharTab=removeCharTab,
            )
        safePlat = platform if platform in validPlatforms else "PC"
        safeAcc = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        data = self._guestData()
        beforeItems = len(data["items"])
        data["items"] = [
            it
            for it in data["items"]
            if not (
                it["platform"] == safePlat
                and int(it["account_slot"]) == safeAcc
                and int(it["char_slot"]) == safeChar
            )
        ]
        deletedCount = beforeItems - len(data["items"])
        removedTab = False
        if removeCharTab and safeChar > 1:
            beforeChars = len(data["characters"])
            data["characters"] = [
                ch
                for ch in data["characters"]
                if not (
                    ch["platform"] == safePlat
                    and int(ch["account_slot"]) == safeAcc
                    and int(ch["char_slot"]) == safeChar
                )
            ]
            removedTab = len(data["characters"]) != beforeChars
        if deletedCount > 0 or removedTab:
            self._saveGuestData(data)
        return {"deletedItems": deletedCount, "removedTab": removedTab}

    def importCharacterItems(
        self,
        platform: str,
        accountSlot: int,
        charSlot: int,
        itemsList: list[dict],
        replaceExisting: bool = False,
    ) -> dict:
        """Bulk-imports items into one character slot with a single DB txn or localStorage write."""
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.importCharacterItems(
                self.ownerID,
                platform=platform,
                accountSlot=accountSlot,
                charSlot=charSlot,
                itemsList=itemsList,
                replaceExisting=replaceExisting,
            )

        safePlat = platform if platform in validPlatforms else "PC"
        safeAcc = max(1, min(maxAccountSlots, int(accountSlot)))
        safeChar = max(1, min(maxCharacterSlots, int(charSlot)))
        nowISO = _utcNowISO()

        dedupedBatch: dict[str, dict] = {}
        for rawItem in itemsList or []:
            cleanName = str(rawItem.get("item_name") or "").strip()
            qtyVal = int(rawItem.get("qty") or 0)
            if not cleanName or qtyVal <= 0:
                continue
            stars = max(0, min(4, int(rawItem.get("star_count") or 0)))
            itemType = str(rawItem.get("item_type") or "Other").strip() or "Other"
            notes = str(rawItem.get("notes") or "").strip()[:240]
            itemKey = buildStashItemKey(cleanName, stars)
            if itemKey in dedupedBatch:
                dedupedBatch[itemKey]["qty"] += qtyVal
            else:
                dedupedBatch[itemKey] = {
                    "item_key": itemKey,
                    "item_name": cleanName,
                    "item_type": itemType,
                    "star_count": stars,
                    "qty": qtyVal,
                    "notes": notes,
                }

        data = self._guestData()
        existingChars = self.getCharacters(safePlat, safeAcc)
        if not any(int(c["char_slot"]) == safeChar for c in existingChars):
            data["characters"].append(
                {
                    "platform": safePlat,
                    "account_slot": safeAcc,
                    "char_slot": safeChar,
                    "char_name": "Main" if safeChar == 1 else f"Character {safeChar}",
                }
            )

        addedCount = 0
        updatedCount = 0
        removedCount = 0
        existingByKey: dict[str, dict] = {}
        retainedItems: list[dict] = []

        for it in data["items"]:
            inTargetChar = (
                it["platform"] == safePlat
                and int(it["account_slot"]) == safeAcc
                and int(it["char_slot"]) == safeChar
            )
            if not inTargetChar:
                retainedItems.append(it)
                continue
            if replaceExisting and it["item_key"] not in dedupedBatch:
                removedCount += 1
                continue
            existingByKey[it["item_key"]] = it
            retainedItems.append(it)

        for itemKey, rec in dedupedBatch.items():
            if itemKey in existingByKey:
                target = existingByKey[itemKey]
                target["qty"] = rec["qty"] if replaceExisting else (int(target["qty"]) + rec["qty"])
                target["item_type"] = rec["item_type"]
                if not target.get("notes") and rec["notes"]:
                    target["notes"] = rec["notes"]
                target["updated_at"] = nowISO
                updatedCount += 1
            else:
                newID = int(data.get("next_item_id") or 1)
                data["next_item_id"] = newID + 1
                retainedItems.append(
                    {
                        "id": newID,
                        "platform": safePlat,
                        "account_slot": safeAcc,
                        "char_slot": safeChar,
                        "item_key": itemKey,
                        "item_name": rec["item_name"],
                        "item_type": rec["item_type"],
                        "star_count": rec["star_count"],
                        "qty": rec["qty"],
                        "asking_price": None,
                        "asking_currency": "L",
                        "notes": rec["notes"],
                        "created_at": nowISO,
                        "updated_at": nowISO,
                    }
                )
                addedCount += 1

        data["items"] = retainedItems
        self._saveGuestData(data)
        return {"added": addedCount, "updated": updatedCount, "removed": removedCount}

    # --- Trade Ledger ---
    def logTrade(
        self,
        platform: str,
        accountSlot: int,
        tradeType: str,
        itemName: str,
        qty: int = 1,
        priceTotal: float | None = None,
        currency: str = "L",
        counterparty: str = "",
        source: str = "MANUAL",
        externalPostID: str | None = None,
        notes: str = "",
        charSlot: int | None = None,
        tradedAt: str | None = None,
    ) -> int | None:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.logTrade(
                self.ownerID,
                platform=platform,
                accountSlot=accountSlot,
                tradeType=tradeType,
                itemName=itemName,
                qty=qty,
                priceTotal=priceTotal,
                currency=currency,
                counterparty=counterparty,
                source=source,
                externalPostID=externalPostID,
                notes=notes,
                charSlot=charSlot,
                tradedAt=tradedAt,
            )
        cleanName = str(itemName or "").strip()
        if not cleanName:
            raise ValueError("Item name cannot be empty.")
        data = self._guestData()
        extID = str(externalPostID).strip() if externalPostID else None
        if extID and any(tr.get("external_post_id") == extID for tr in data["trades"]):
            return None
        newID = int(data.get("next_trade_id") or 1)
        data["next_trade_id"] = newID + 1
        data["trades"].append(
            {
                "id": newID,
                "platform": platform if platform in validPlatforms else "PC",
                "account_slot": max(1, min(maxAccountSlots, int(accountSlot or 1))),
                "char_slot": charSlot,
                "trade_type": tradeType if tradeType in validTradeTypes else "SOLD",
                "item_name": cleanName,
                "qty": max(1, int(qty or 1)),
                "price_total": float(priceTotal) if priceTotal is not None else None,
                "currency": currency if currency in validCurrencies else "L",
                "counterparty": str(counterparty or "").strip()[:80],
                "source": str(source or "MANUAL").strip().upper(),
                "external_post_id": extID,
                "notes": str(notes or "").strip()[:240],
                "traded_at": tradedAt or _utcNowISO(),
            }
        )
        self._saveGuestData(data)
        return newID

    def sellFromStash(
        self,
        itemID: int,
        soldQty: int,
        priceTotal: float | None,
        currency: str = "L",
        counterparty: str = "",
        notes: str = "",
    ) -> tuple[bool, int]:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.sellFromStash(
                self.ownerID,
                itemID=itemID,
                soldQty=soldQty,
                priceTotal=priceTotal,
                currency=currency,
                counterparty=counterparty,
                notes=notes,
            )
        data = self._guestData()
        target = next((it for it in data["items"] if int(it["id"]) == int(itemID)), None)
        if not target:
            return False, 0
        curQty = int(target["qty"])
        qtySold = max(1, min(curQty, int(soldQty or 1)))
        remaining = curQty - qtySold
        nowISO = _utcNowISO()

        if remaining <= 0:
            data["items"] = [it for it in data["items"] if int(it["id"]) != int(itemID)]
        else:
            target["qty"] = remaining
            target["updated_at"] = nowISO

        newTradeID = int(data.get("next_trade_id") or 1)
        data["next_trade_id"] = newTradeID + 1
        data["trades"].append(
            {
                "id": newTradeID,
                "platform": target["platform"],
                "account_slot": int(target["account_slot"]),
                "char_slot": int(target["char_slot"]),
                "trade_type": "SOLD",
                "item_name": target["item_name"],
                "qty": qtySold,
                "price_total": float(priceTotal) if priceTotal is not None else None,
                "currency": currency if currency in validCurrencies else "L",
                "counterparty": str(counterparty or "").strip()[:80],
                "source": "STASH",
                "external_post_id": None,
                "notes": str(notes or "").strip()[:240],
                "traded_at": nowISO,
            }
        )
        self._saveGuestData(data)
        return True, remaining

    def listTrades(
        self,
        platform: str | None = None,
        accountSlot: int | None = None,
        tradeType: str | None = None,
    ) -> list[dict]:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.listTrades(
                self.ownerID,
                platform=platform,
                accountSlot=accountSlot,
                tradeType=tradeType,
            )
        out = []
        for tr in self._guestData()["trades"]:
            if platform in validPlatforms and tr["platform"] != platform:
                continue
            if accountSlot is not None and int(tr["account_slot"]) != int(accountSlot):
                continue
            if tradeType in validTradeTypes and tr["trade_type"] != tradeType:
                continue
            out.append(dict(tr))
        out.sort(key=lambda r: (str(r.get("traded_at") or ""), int(r.get("id") or 0)), reverse=True)
        return out

    def deleteTrade(self, tradeID: int) -> bool:
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.deleteTrade(self.ownerID, tradeID)
        data = self._guestData()
        beforeCount = len(data["trades"])
        data["trades"] = [tr for tr in data["trades"] if int(tr["id"]) != int(tradeID)]
        if len(data["trades"]) != beforeCount:
            self._saveGuestData(data)
            return True
        return False

    # --- JSON Backup Export / Import ---
    def exportSnapshotJSON(self) -> str:
        if self.isCloudSynced and self.db and self.ownerID:
            snap = self.db.exportSnapshot(self.ownerID)
        else:
            raw = self._guestData()
            snap = {
                "schema_version": 1,
                "exported_at": _utcNowISO(),
                "settings": dict(raw.get("settings") or {}),
                "characters": list(raw.get("characters") or []),
                "items": list(raw.get("items") or []),
                "trades": list(raw.get("trades") or []),
            }
        return json.dumps(snap, indent=2)

    def importSnapshotJSON(self, rawText: str, replaceExisting: bool = False) -> dict:
        parsed = json.loads(rawText)
        if not isinstance(parsed, dict):
            raise ValueError("Backup JSON must be a valid Terminal76 stash object.")
        if self.isCloudSynced and self.db and self.ownerID:
            return self.db.importSnapshot(self.ownerID, parsed, replaceExisting=replaceExisting)

        if replaceExisting:
            normalized = _normalizeGuestPayload(parsed)
            self._saveGuestData(normalized)
            return {
                "characters": len(normalized["characters"]),
                "items": len(normalized["items"]),
                "trades": len(normalized["trades"]),
            }

        # Merge into guest browser payload
        itemsAdded = 0
        tradesAdded = 0
        for ch in parsed.get("characters") or []:
            plat = str(ch.get("platform") or "PC").upper()
            if plat not in validPlatforms:
                continue
            accSlot = max(1, min(maxAccountSlots, int(ch.get("account_slot") or 1)))
            charSlot = max(1, min(maxCharacterSlots, int(ch.get("char_slot") or 1)))
            cName = str(ch.get("char_name") or "").strip()[:32]
            if cName:
                existingChars = self.getCharacters(plat, accSlot)
                if any(int(c["char_slot"]) == charSlot for c in existingChars):
                    self.renameCharacter(plat, accSlot, charSlot, cName)
                else:
                    self._guestData()["characters"].append(
                        {"platform": plat, "account_slot": accSlot, "char_slot": charSlot, "char_name": cName}
                    )

        for it in parsed.get("items") or []:
            itemName = str(it.get("item_name") or "").strip()
            if not itemName:
                continue
            self.addOrMergeStashItem(
                platform=str(it.get("platform") or "PC").upper(),
                accountSlot=int(it.get("account_slot") or 1),
                charSlot=int(it.get("char_slot") or 1),
                itemName=itemName,
                qty=int(it.get("qty") or 1),
                itemType=str(it.get("item_type") or "Other"),
                starCount=int(it.get("star_count") or 0),
                notes=str(it.get("notes") or ""),
                askingPrice=it.get("asking_price"),
                askingCurrency=sanitizeAskingCurrency(it.get("asking_currency")),
            )
            itemsAdded += 1

        for tr in parsed.get("trades") or []:
            itemName = str(tr.get("item_name") or "").strip()
            if not itemName:
                continue
            priceRaw = tr.get("price_total")
            priceVal = float(priceRaw) if priceRaw is not None and str(priceRaw).strip() != "" else None
            inserted = self.logTrade(
                platform=str(tr.get("platform") or "PC").upper(),
                accountSlot=int(tr.get("account_slot") or 1),
                tradeType=str(tr.get("trade_type") or "SOLD").upper(),
                itemName=itemName,
                qty=int(tr.get("qty") or 1),
                priceTotal=priceVal,
                currency=str(tr.get("currency") or "L"),
                counterparty=str(tr.get("counterparty") or ""),
                source=str(tr.get("source") or "MANUAL"),
                externalPostID=tr.get("external_post_id"),
                notes=str(tr.get("notes") or ""),
                charSlot=tr.get("char_slot"),
                tradedAt=tr.get("traded_at"),
            )
            if inserted is not None:
                tradesAdded += 1

        return {"characters": 0, "items": itemsAdded, "trades": tradesAdded}


def syncRedditAutoMatches(
    store: StashStore,
    redditUsername: str,
    defaultAccountSlot: int = 1,
    historyDBPath: Path = marketHistoryDBPath,
) -> tuple[int, str]:
    """
    Opt-in helper: scans cached r/Market76 completed posts in market_history.db (read-only)
    matching the user's Reddit username and logs any newly confirmed completed trades into
    their personal Trade Tracker ledger (deduplicated via external_post_id).
    """
    cleanUser = str(redditUsername or "").strip().removeprefix("u/").removeprefix("/u/").strip()
    if not cleanUser:
        return 0, "Add your Reddit username to enable automatic completed-trade matching."
    if not historyDBPath.exists():
        return 0, "Market history cache is not available locally."

    dbURI = f"{historyDBPath.resolve().as_uri()}?mode=ro"
    conn = None
    try:
        conn = sqlite3.connect(dbURI, uri=True, timeout=3.0)
        conn.row_factory = sqlite3.Row
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(trades)").fetchall()}
        if "author" not in cols:
            return 0, "Collector will begin matching newly completed Reddit posts after its next sync."

        rows = conn.execute(
            """
            SELECT post_id, created_utc, platform, direction, item_name, price, currency, raw_title
            FROM trades
            WHERE is_completed = 1
              AND author IS NOT NULL
              AND LOWER(author) = LOWER(?)
            ORDER BY created_utc DESC
            LIMIT 100
            """,
            (cleanUser,),
        ).fetchall()
    except sqlite3.Error as err:
        return 0, f"Could not read Reddit history cache: {err}"
    finally:
        if conn is not None:
            conn.close()

    if not rows:
        return 0, f"No newly completed cached r/Market76 posts found yet for u/{cleanUser}."

    addedCount = 0
    for r in rows:
        extKey = f"reddit:{r['post_id']}:{r['direction']}:{str(r['item_name']).lower()[:60]}"
        tType = "SOLD" if str(r["direction"]).upper() == "SELL" else "BOUGHT"
        curr = str(r["currency"] or "OTHER")
        if curr not in ("L", "c"):
            curr = "OTHER"
        insertedID = store.logTrade(
            platform=str(r["platform"] or "PC").upper(),
            accountSlot=defaultAccountSlot,
            tradeType=tType,
            itemName=str(r["item_name"]),
            qty=1,
            priceTotal=float(r["price"]) if r["price"] is not None else None,
            currency=curr,
            counterparty=f"r/Market76 ({r['post_id']})",
            source="REDDIT_AUTO",
            externalPostID=extKey,
            notes=f"Auto-matched completed Reddit post: {str(r['raw_title'] or '')[:140]}",
            tradedAt=str(r["created_at"] if "created_at" in r.keys() else r["created_utc"]),
        )
        if insertedID is not None:
            addedCount += 1

    if addedCount > 0:
        return addedCount, f"Synced {addedCount} confirmed Reddit trade(s) for u/{cleanUser}!"
    return 0, f"All cached completed r/Market76 trades for u/{cleanUser} are already up to date."
