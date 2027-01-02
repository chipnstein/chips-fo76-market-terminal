import hashlib
import hmac
from html import escape
import os
import re
import secrets
import time
from urllib.parse import unquote, urlencode

import requests
import streamlit as st

from database.listings_db import ListingsDB

DISCORD_API = "https://discord.com/api/v10"
sessionCookieName = "terminal76_session"
cookieAckName = "terminal76_cookie_ack"
# Bump cookiePolicyVersion whenever a new cookie is added or cookie scope changes;
# visitors who accepted an older version will automatically see the updated notice once
# without losing their signed-in session.
# History: "1" = session + cookie_ack | "2" = added theme cookie | "3" = added Quick Guide dismissal cookie
cookiePolicyVersion = "3"
themeCookieName = "terminal76_theme"
guideDismissCookieName = "terminal76_guide_dismissed"
sessionTTLDays = 30
sessionMaxAgeSeconds = sessionTTLDays * 86400
cookieAckMaxAgeSeconds = 365 * 86400
themeCookieMaxAgeSeconds = 365 * 86400
guideDismissMaxAgeSeconds = 365 * 86400
oauthStateTTLSeconds = 900  # 15 minutes
validThemeKeys = ("vaultTec", "pipBoy", "wasteland", "seasonal")


def isInviteGateEnabled() -> bool:
    """
    Controls whether Closed Beta invite code approval is required to access Listings.
    Defaults to True for safety; set REQUIRE_INVITE_CODE=false in .env for open public launch.
    """
    return os.getenv("REQUIRE_INVITE_CODE", "true").strip().lower() in ("1", "true", "yes")


def getAdminDiscordIDs() -> set[str]:
    """
    Reads comma-separated site owner / Admin Discord IDs from ADMIN_DISCORD_IDS in .env.
    Admins hold permanent moderation + Approver-management privileges that cannot be locked out.
    """
    rawIDs = os.getenv("ADMIN_DISCORD_IDS", "")
    return {part.strip() for part in rawIDs.split(",") if part.strip()}


def isAdminUser(userDict: dict | None) -> bool:
    """Returns True if the signed-in user's Discord ID is listed in ADMIN_DISCORD_IDS."""
    if not userDict or not userDict.get("discord_id"):
        return False
    return str(userDict["discord_id"]) in getAdminDiscordIDs()


def isApproverUser(userDict: dict | None) -> bool:
    """Returns True if the signed-in user is an Admin or has DB-granted Approver access."""
    if not userDict:
        return False
    return isAdminUser(userDict) or bool(userDict.get("is_approver"))

# Native Streamlit v2 component that sets/deletes document.cookie on the main DOM
# (no third-party cookie packages needed; lightweight and cross-platform compatible).
cookieBridgeJS = """
export default function(component) {
    const { data, setTriggerValue } = component;
    if (!data || !data.opID) return;
    if (window.__m76LastCookieOpID === data.opID) return;
    window.__m76LastCookieOpID = data.opID;

    const secureFlag = window.location.protocol === "https:" ? "; Secure" : "";
    if (data.action === "set") {
        document.cookie = `${data.name}=${encodeURIComponent(data.value)}; Path=/; Max-Age=${data.maxAge}; SameSite=Lax${secureFlag}`;
    } else if (data.action === "delete") {
        document.cookie = `${data.name}=; Path=/; Max-Age=0; SameSite=Lax${secureFlag}`;
    }
    setTriggerValue("ackedOpID", data.opID);
}
"""

cookieBridgeComponent = st.components.v2.component(
    "market76_cookie_bridge",
    js=cookieBridgeJS,
)


def getSessionSigningSecret() -> bytes:
    """
    Returns the HMAC-SHA256 key used to sign session cookies and OAuth state tokens.
    Prefers [session].secret_key in secrets.toml; falls back deterministically to
    the Discord client secret so existing configs work immediately without edits.
    """
    sessionCfg = st.secrets.get("session") if hasattr(st, "secrets") else None
    if sessionCfg and sessionCfg.get("secret_key"):
        return str(sessionCfg["secret_key"]).encode("utf-8")

    discordSecret = str(st.secrets["discord"]["client_secret"]).encode("utf-8")
    return hmac.new(b"market76-session-key-v1", discordSecret, hashlib.sha256).digest()


def hashSessionToken(rawToken: str) -> str:
    """Computes SHA-256 hex digest stored in SQLite (plaintext tokens are never stored)."""
    return hashlib.sha256(rawToken.encode("utf-8")).hexdigest()


def signSessionToken(rawToken: str, signingSecret: bytes | None = None) -> str:
    secretKey = signingSecret if signingSecret is not None else getSessionSigningSecret()
    sigHex = hmac.new(secretKey, rawToken.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{rawToken}.{sigHex}"


def verifySignedSessionToken(
    cookieVal: str | None, signingSecret: bytes | None = None
) -> str | None:
    """Verifies HMAC signature on a signed cookie value and returns rawToken if valid."""
    if not cookieVal or "." not in cookieVal:
        return None
    decodedVal = unquote(str(cookieVal)).strip()
    parts = decodedVal.rsplit(".", 1)
    if len(parts) != 2:
        return None
    rawToken, providedSig = parts
    if not rawToken or not providedSig:
        return None

    secretKey = signingSecret if signingSecret is not None else getSessionSigningSecret()
    expectedSig = hmac.new(secretKey, rawToken.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(providedSig, expectedSig):
        return None
    return rawToken


_syncLinkNonceRegex = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def parseSyncLinkParams(rawPort: object, rawNonce: object) -> dict | None:
    """
    Validates localhost companion-app link parameters (`link_port`, `link_nonce`).
    Restricts ports strictly to unprivileged ephemeral range (1024-65535) and
    alphanumeric nonces to prevent open-redirect or injection issues.
    """
    try:
        portVal = int(str(rawPort or "").strip())
    except (ValueError, TypeError):
        return None
    if portVal < 1024 or portVal > 65535:
        return None
    nonceVal = str(rawNonce or "").strip()
    if not _syncLinkNonceRegex.fullmatch(nonceVal):
        return None
    return {"port": portVal, "nonce": nonceVal}


def encodeSyncLinkTag(portVal: int, nonceVal: str) -> str:
    parsed = parseSyncLinkParams(portVal, nonceVal)
    if not parsed:
        return ""
    return f"{parsed['port']}_{parsed['nonce']}"


def decodeSyncLinkTag(rawTag: str | None) -> dict | None:
    tagStr = str(rawTag or "").strip()
    if "_" not in tagStr:
        return None
    portPart, noncePart = tagStr.split("_", 1)
    return parseSyncLinkParams(portPart, noncePart)


def buildOAuthState(
    providerName: str,
    inviteCodeID: int | None = None,
    returnTarget: str = "listing",
    signingSecret: bytes | None = None,
    syncLinkTag: str = "",
) -> str:
    """
    Creates a stateless, HMAC-signed OAuth state parameter tagged with the auth provider
    ('discord' or 'reddit'), optional validated inviteCodeID for Closed Beta activation,
    returnTarget ('listing', 'stash', or 'challenges'), and optional companion-app
    syncLinkTag ('<port>_<nonce>'). Survives full-page browser redirects cleanly.
    """
    secretKey = signingSecret if signingSecret is not None else getSessionSigningSecret()
    issuedEpoch = int(time.time())
    nonceVal = secrets.token_urlsafe(8)
    inviteTag = str(int(inviteCodeID)) if inviteCodeID is not None else "0"
    safeTarget = returnTarget if returnTarget in ("listing", "stash", "challenges") else "listing"
    cleanLinkTag = ""
    if syncLinkTag:
        decoded = decodeSyncLinkTag(syncLinkTag)
        if decoded:
            cleanLinkTag = f"{decoded['port']}_{decoded['nonce']}"
    if cleanLinkTag:
        payloadStr = f"{providerName}:{issuedEpoch}:{nonceVal}:{inviteTag}:{safeTarget}:{cleanLinkTag}"
    else:
        payloadStr = f"{providerName}:{issuedEpoch}:{nonceVal}:{inviteTag}:{safeTarget}"
    sigHex = hmac.new(secretKey, payloadStr.encode("utf-8"), hashlib.sha256).hexdigest()[:20]
    return f"{payloadStr}:{sigHex}"


def verifyOAuthState(
    stateVal: str | None,
    signingSecret: bytes | None = None,
    maxAgeSeconds: int = oauthStateTTLSeconds,
) -> tuple[str, int | None, str, str] | None:
    """
    Validates an OAuth state token and returns (providerName, inviteCodeID_or_None, returnTarget, syncLinkTag).
    Returns None if missing, tampered, or expired.
    """
    if not stateVal:
        return None
    parts = str(stateVal).split(":")
    returnTarget = "listing"
    syncLinkTag = ""
    if len(parts) == 4:
        providerName, epochStr, nonceVal, providedSig = parts
        inviteTag = None
        payloadStr = f"{providerName}:{epochStr}:{nonceVal}"
    elif len(parts) == 5:
        providerName, epochStr, nonceVal, inviteTag, providedSig = parts
        payloadStr = f"{providerName}:{epochStr}:{nonceVal}:{inviteTag}"
    elif len(parts) == 6:
        providerName, epochStr, nonceVal, inviteTag, rawTarget, providedSig = parts
        returnTarget = rawTarget if rawTarget in ("listing", "stash", "challenges") else "listing"
        payloadStr = f"{providerName}:{epochStr}:{nonceVal}:{inviteTag}:{rawTarget}"
    elif len(parts) == 7:
        providerName, epochStr, nonceVal, inviteTag, rawTarget, rawLinkTag, providedSig = parts
        returnTarget = rawTarget if rawTarget in ("listing", "stash", "challenges") else "listing"
        syncLinkTag = rawLinkTag if decodeSyncLinkTag(rawLinkTag) else ""
        payloadStr = f"{providerName}:{epochStr}:{nonceVal}:{inviteTag}:{rawTarget}:{rawLinkTag}"
    else:
        return None

    if providerName not in ("discord", "reddit"):
        return None
    try:
        issuedEpoch = int(epochStr)
    except ValueError:
        return None

    nowEpoch = int(time.time())
    if issuedEpoch > nowEpoch + 60 or (nowEpoch - issuedEpoch) > maxAgeSeconds:
        return None

    secretKey = signingSecret if signingSecret is not None else getSessionSigningSecret()
    expectedSig = hmac.new(secretKey, payloadStr.encode("utf-8"), hashlib.sha256).hexdigest()[:20]
    if not hmac.compare_digest(providedSig, expectedSig):
        return None

    inviteCodeID: int | None = None
    if inviteTag is not None and inviteTag != "0":
        try:
            inviteCodeID = int(inviteTag)
        except ValueError:
            return None

    return providerName, inviteCodeID, returnTarget, syncLinkTag


def _enqueueCookieOp(cookieOp: dict) -> None:
    """Appends a cookie write/delete op to a FIFO queue so concurrent ops never clobber each other."""
    opsQueue = list(st.session_state.get("pendingCookieOps") or [])
    opsQueue.append(cookieOp)
    st.session_state["pendingCookieOps"] = opsQueue


def _queueCookieSet(signedCookieVal: str) -> None:
    _enqueueCookieOp(
        {
            "opID": secrets.token_hex(8),
            "action": "set",
            "name": sessionCookieName,
            "value": signedCookieVal,
            "maxAge": sessionMaxAgeSeconds,
        }
    )


def _queueCookieDelete() -> None:
    _enqueueCookieOp(
        {
            "opID": secrets.token_hex(8),
            "action": "delete",
            "name": sessionCookieName,
            "value": "",
            "maxAge": 0,
        }
    )


def hasAcknowledgedCookies() -> bool:
    """Returns True only if the visitor accepted the current cookiePolicyVersion."""
    if st.session_state.get("cookieNoticeAckedVersion") == cookiePolicyVersion:
        return True
    return str(st.context.cookies.get(cookieAckName) or "") == cookiePolicyVersion


def acknowledgeEssentialCookies() -> None:
    """Persists the current cookiePolicyVersion acknowledgment for 1 year via the native cookie bridge."""
    st.session_state["cookieNoticeAckedVersion"] = cookiePolicyVersion
    _enqueueCookieOp(
        {
            "opID": secrets.token_hex(8),
            "action": "set",
            "name": cookieAckName,
            "value": cookiePolicyVersion,
            "maxAge": cookieAckMaxAgeSeconds,
        }
    )


def hasDismissedQuickGuide() -> bool:
    """Returns True if the visitor dismissed the floating Quick Guide pill in this session or cookie."""
    if st.session_state.get("quickGuideDismissed") is True:
        return True
    return str(st.context.cookies.get(guideDismissCookieName) or "") == "1"


def dismissQuickGuide() -> None:
    """Persists Quick Guide dismissal for 1 year via the native functional cookie bridge."""
    st.session_state["quickGuideDismissed"] = True
    _enqueueCookieOp(
        {
            "opID": secrets.token_hex(8),
            "action": "set",
            "name": guideDismissCookieName,
            "value": "1",
            "maxAge": guideDismissMaxAgeSeconds,
        }
    )


def getActiveThemeKey() -> str:
    """
    Returns the visitor's active theme key ('vaultTec', 'pipBoy', 'wasteland', or 'seasonal').
    Defaults to 'vaultTec' for first-time visitors; restores smoothly from terminal76_theme cookie.
    """
    sessionChoice = st.session_state.get("activeThemeKey")
    if sessionChoice in validThemeKeys:
        return str(sessionChoice)
    try:
        cookieChoice = str(st.context.cookies.get(themeCookieName) or "").strip()
    except Exception:
        cookieChoice = ""
    if cookieChoice in validThemeKeys:
        st.session_state["activeThemeKey"] = cookieChoice
        return cookieChoice
    return "vaultTec"


def setActiveThemeKey(themeKey: str) -> str:
    """Validates and persists the visitor's selected theme via the native cookie bridge."""
    resolvedKey = themeKey if themeKey in validThemeKeys else "vaultTec"
    st.session_state["activeThemeKey"] = resolvedKey
    _enqueueCookieOp(
        {
            "opID": secrets.token_hex(8),
            "action": "set",
            "name": themeCookieName,
            "value": resolvedKey,
            "maxAge": themeCookieMaxAgeSeconds,
        }
    )
    return resolvedKey


def flushPendingCookieOp() -> None:
    """
    Mounts the invisible v2 cookie bridge whenever one or more cookie ops are queued,
    advancing the queue as each op is acknowledged by the browser DOM.
    """
    opsQueue = list(st.session_state.get("pendingCookieOps") or [])
    if not opsQueue:
        return

    activeOp = opsQueue[0]
    bridgeResult = cookieBridgeComponent(
        data=activeOp,
        key="m76CookieBridge",
        on_ackedOpID_change=lambda: None,
    )
    if bridgeResult and bridgeResult.ackedOpID == activeOp["opID"]:
        remainingOps = opsQueue[1:]
        st.session_state["pendingCookieOps"] = remainingOps
        if activeOp["action"] == "delete" and activeOp["name"] == sessionCookieName:
            st.session_state["justLoggedOut"] = False
        if remainingOps:
            st.rerun()


@st.cache_resource
def getSharedListingsDB() -> ListingsDB:
    """Reuses one initialized ListingsDB handle per process so DDL migrations don't re-run per request."""
    return ListingsDB()


def restoreSessionFromCookie() -> dict | None:
    """Restores a logged-in user natively from st.context.cookies + SQLite sessions table."""
    if st.session_state.get("justLoggedOut"):
        return None
    if "discord_user" in st.session_state and st.session_state["discord_user"]:
        return st.session_state["discord_user"]

    cookieVal = st.context.cookies.get(sessionCookieName)
    rawToken = verifySignedSessionToken(cookieVal)
    if not rawToken:
        return None

    tokenHash = hashSessionToken(rawToken)
    userData = getSharedListingsDB().getUserBySessionTokenHash(tokenHash)
    if not userData:
        return None

    st.session_state["discord_user"] = userData
    st.session_state["activeSessionTokenHash"] = tokenHash
    return userData


def get_discord_login_url(
    inviteCodeID: int | None = None,
    returnTarget: str = "listing",
    syncLinkTag: str = "",
) -> str:
    cfg = st.secrets["discord"]
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "response_type": "code",
        "scope": "identify",
        "state": buildOAuthState(
            "discord",
            inviteCodeID=inviteCodeID,
            returnTarget=returnTarget,
            syncLinkTag=syncLinkTag,
        ),
    }
    return f"https://discord.com/api/oauth2/authorize?{urlencode(params)}"


def _completeDiscordOAuth(
    authCode: str,
    inviteCodeID: int | None = None,
    returnTarget: str = "listing",
    syncLinkTag: str = "",
) -> dict | None:
    cfg = st.secrets["discord"]
    tokenResp = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "grant_type": "authorization_code",
            "code": authCode,
            "redirect_uri": cfg["redirect_uri"],
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    if not tokenResp.ok:
        st.session_state["authErrorMessage"] = "Discord login failed. Please try again."
        st.query_params.clear()
        st.rerun()
        return None

    accessToken = tokenResp.json()["access_token"]
    userResp = requests.get(
        f"{DISCORD_API}/users/@me",
        headers={"Authorization": f"Bearer {accessToken}"},
        timeout=15,
    )
    if not userResp.ok:
        st.session_state["authErrorMessage"] = "Could not fetch Discord profile. Please try again."
        st.query_params.clear()
        st.rerun()
        return None

    profileJSON = userResp.json()
    avatarHash = profileJSON.get("avatar")
    avatarURL = (
        f"https://cdn.discordapp.com/avatars/{profileJSON['id']}/{avatarHash}.png"
        if avatarHash
        else None
    )

    userData = {
        "discord_id": profileJSON["id"],
        "username": profileJSON["username"],
        "global_name": profileJSON.get("global_name") or profileJSON["username"],
        "avatar_url": avatarURL,
        "auth_provider": "discord",
    }

    listingsDB = getSharedListingsDB()
    listingsDB.upsert_user(
        discord_id=userData["discord_id"],
        username=userData["username"],
        global_name=userData["global_name"],
        avatar_url=userData["avatar_url"],
        authProvider="discord",
    )
    # Hydrate saved profile fields & beta approval status into the active session
    hydratedUser = listingsDB.getUserByID(userData["discord_id"]) or userData

    # Enforce Closed Beta Invite Gate ONLY when authenticating for Listings:
    # - Public /stash sign-ins are always allowed so anyone can sync their personal stash across devices.
    # - Listings sign-ins require prior approval or a valid single-use invite code when REQUIRE_INVITE_CODE=true.
    if returnTarget == "listing" and isInviteGateEnabled() and not int(hydratedUser.get("is_beta_approved") or 0):
        redeemedOK = (
            inviteCodeID is not None
            and listingsDB.redeemInviteCodeForUser(inviteCodeID, hydratedUser["discord_id"])
        )
        if not redeemedOK:
            st.session_state.pop("discord_user", None)
            st.session_state["authErrorMessage"] = "You do not have access to this page yet."
            st.session_state["routeAfterAuthTarget"] = "listing"
            st.query_params.clear()
            st.rerun()
            return None

        hydratedUser = listingsDB.getUserByID(hydratedUser["discord_id"]) or hydratedUser
        st.session_state["betaWelcomeToast"] = True

    # Mint a fresh persistent server-side session and queue the signed browser cookie
    rawToken = secrets.token_urlsafe(32)
    tokenHash = hashSessionToken(rawToken)
    listingsDB.createSession(hydratedUser["discord_id"], tokenHash, ttlDays=sessionTTLDays)
    listingsDB.purgeExpiredSessions()

    st.session_state["discord_user"] = hydratedUser
    st.session_state["activeSessionTokenHash"] = tokenHash
    st.session_state["justLoggedOut"] = False
    st.session_state["routeAfterAuthTarget"] = returnTarget
    decodedLink = decodeSyncLinkTag(syncLinkTag)
    if decodedLink:
        st.session_state["pendingSyncLink"] = decodedLink
    _queueCookieSet(signSessionToken(rawToken))

    st.query_params.clear()
    st.rerun()


def handleAuthSession() -> dict | None:
    """
    Central auth entry point (called once per run in dashboard/app.py before pg.run()):
    1. Flushes any queued login/logout cookie write to the browser DOM.
    2. Completes incoming OAuth2 redirects (?code=...&state=...).
    3. Restores an existing session cleanly from the signed browser cookie.
    """
    flushPendingCookieOp()

    authCode = st.query_params.get("code")
    if authCode:
        stateParam = st.query_params.get("state")
        if stateParam:
            verifiedState = verifyOAuthState(stateParam)
            if verifiedState is None:
                st.session_state["authErrorMessage"] = "Login session expired or invalid. Please sign in again."
                st.session_state["routeAfterAuthTarget"] = "listing"
                st.query_params.clear()
                st.rerun()
                return None
            providerName, inviteCodeID, returnTarget, syncLinkTag = verifiedState
        else:
            providerName, inviteCodeID, returnTarget, syncLinkTag = "discord", None, "listing", ""

        if providerName == "discord":
            return _completeDiscordOAuth(
                authCode,
                inviteCodeID=inviteCodeID,
                returnTarget=returnTarget,
                syncLinkTag=syncLinkTag,
            )

    return restoreSessionFromCookie()


def getCurrentUser() -> dict | None:
    """Returns the currently authenticated user dict (or None) without remounting the cookie bridge."""
    if st.session_state.get("justLoggedOut"):
        return None
    if "discord_user" in st.session_state and st.session_state["discord_user"]:
        return st.session_state["discord_user"]
    return restoreSessionFromCookie()


def handle_discord_callback() -> dict | None:
    """Backward-compatible wrapper for pages calling the original auth helper."""
    return getCurrentUser()


def logoutUser() -> None:
    """Revokes the server-side SQLite session immediately and expires the browser cookie."""
    tokenHash = st.session_state.pop("activeSessionTokenHash", None)
    if not tokenHash:
        cookieVal = st.context.cookies.get(sessionCookieName)
        rawToken = verifySignedSessionToken(cookieVal)
        if rawToken:
            tokenHash = hashSessionToken(rawToken)

    if tokenHash:
        getSharedListingsDB().deleteSessionByTokenHash(tokenHash)

    st.session_state.pop("discord_user", None)
    st.session_state["justLoggedOut"] = True
    _queueCookieDelete()
    st.rerun()


def logout_discord() -> None:
    logoutUser()


def renderDiscordLoginButton(
    labelText: str,
    inviteCodeID: int | None = None,
    fullWidth: bool = False,
    returnTarget: str = "listing",
    syncLinkTag: str = "",
) -> None:
    """
    Renders a same-tab (target="_self") Discord OAuth2 sign-in button styled to match
    the active Vault-Tec primary button so OAuth completes cleanly in the current tab
    without opening an extra browser tab.
    """
    loginURL = get_discord_login_url(
        inviteCodeID=inviteCodeID,
        returnTarget=returnTarget,
        syncLinkTag=syncLinkTag,
    )
    widthClass = " m76-oauth-btn-full" if fullWidth else ""
    st.markdown(
        f"<div style='margin-bottom:1rem;'>"
        f"<a href='{escape(loginURL, quote=True)}' target='_self' class='m76-oauth-btn{widthClass}'>"
        f"{escape(labelText)}</a></div>",
        unsafe_allow_html=True,
    )
