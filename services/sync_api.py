"""
Lightweight Companion Auto-Sync HTTP API for Terminal76.trade.

Runs as a tiny standalone Starlette + Uvicorn service (default 127.0.0.1:8502, ~25 MB RAM
on Raspberry Pi 4, using packages already installed alongside Streamlit 1.67+).
Routed by Cloudflare Tunnel on `/api/sync/*` -> `http://127.0.0.1:8502`.

Endpoints:
  - GET  /api/sync/health     : Liveness check
  - GET  /api/sync/me         : Verify Bearer sync token & return linked account metadata
  - POST /api/sync/challenges : Accepts raw or gzip-compressed Terminal76_Challenges.json
                                (<= 5 MB uncompressed), reconciles manual ticks, and saves
                                into isolated data/personal_challenges.db.
"""

from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import time
import zlib

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.personal_challenges_db import PersonalChallengesDB
from utils.challenge_storage import (
    _reconcileUserStateWithSnapshot,
    computeImportDiff,
    maxUploadBytes,
    normalizeUserState,
    parseModExportJSON,
)

# Per-token upload cooldown (protects Pi 4 CPU & SD card against misbehaving loops)
minUploadIntervalSeconds: float = 15.0
maxCompressedBodyBytes: int = maxUploadBytes

_rateLimitLock = threading.Lock()
_lastUploadMonoByTokenID: dict[int, float] = {}


def _noStoreJSON(payload: dict, statusCode: int = 200, extraHeaders: dict | None = None) -> JSONResponse:
    headers = {"Cache-Control": "no-store, no-cache, must-revalidate"}
    if extraHeaders:
        headers.update(extraHeaders)
    return JSONResponse(payload, status_code=statusCode, headers=headers)


def _extractBearerToken(request: Request) -> str:
    authHeader = str(request.headers.get("authorization") or "").strip()
    if not authHeader.lower().startswith("bearer "):
        return ""
    return authHeader[7:].strip()


async def _readBoundedBody(request: Request, maxBytes: int) -> bytes:
    """Streams request body up to maxBytes so oversized payloads are rejected early."""
    chunks: list[bytes] = []
    totalSize = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        totalSize += len(chunk)
        if totalSize > maxBytes:
            raise ValueError("Payload exceeds 5 MB limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def _safeDecompressGzip(rawBytes: bytes, maxOutputBytes: int) -> bytes:
    """Decompresses gzip payloads with a strict output ceiling to prevent gzip bombs."""
    decompObj = zlib.decompressobj(16 + zlib.MAX_WBITS)
    outParts: list[bytes] = []
    totalOut = 0
    view = memoryview(rawBytes)
    stepSize = 65536
    for offset in range(0, len(view), stepSize):
        piece = decompObj.decompress(view[offset : offset + stepSize], maxOutputBytes - totalOut + 1)
        totalOut += len(piece)
        if totalOut > maxOutputBytes:
            raise ValueError("Decompressed payload exceeds 5 MB limit.")
        outParts.append(piece)
    tail = decompObj.flush(maxOutputBytes - totalOut + 1)
    totalOut += len(tail)
    if totalOut > maxOutputBytes:
        raise ValueError("Decompressed payload exceeds 5 MB limit.")
    outParts.append(tail)
    return b"".join(outParts)


def _checkAndRecordRateLimit(tokenID: int) -> float:
    """Returns 0.0 if allowed, or remaining cooldown seconds if rate-limited."""
    nowMono = time.monotonic()
    with _rateLimitLock:
        prevMono = _lastUploadMonoByTokenID.get(tokenID)
        if prevMono is not None:
            elapsed = nowMono - prevMono
            if elapsed < minUploadIntervalSeconds:
                return max(1.0, minUploadIntervalSeconds - elapsed)
        _lastUploadMonoByTokenID[tokenID] = nowMono
        # Prune old entries periodically so memory stays bounded indefinitely
        if len(_lastUploadMonoByTokenID) > 5000:
            cutoff = nowMono - 3600.0
            staleKeys = [k for k, ts in _lastUploadMonoByTokenID.items() if ts < cutoff]
            for k in staleKeys:
                _lastUploadMonoByTokenID.pop(k, None)
    return 0.0


def createSyncApp(challengesDB: PersonalChallengesDB | None = None) -> Starlette:
    """Factory creating the Starlette ASGI app (accepts custom DB path for isolated testing)."""
    dbHandle = challengesDB if challengesDB is not None else PersonalChallengesDB()

    async def healthEndpoint(_request: Request) -> JSONResponse:
        return _noStoreJSON({"ok": True, "service": "terminal76-sync-api", "version": 1})

    async def meEndpoint(request: Request) -> JSONResponse:
        bearerToken = _extractBearerToken(request)
        tokenInfo = dbHandle.verifySyncToken(bearerToken, requiredScope="challenges:write", touchLastUsed=False)
        if not tokenInfo:
            return _noStoreJSON({"ok": False, "error": "unauthorized"}, statusCode=401)

        profile = dbHandle.getProfile(tokenInfo["owner_discord_id"])
        hasProfile = bool(profile and profile.get("snapshot"))
        return _noStoreJSON(
            {
                "ok": True,
                "discord_id": tokenInfo["owner_discord_id"],
                "display_name": tokenInfo["owner_display_name"] or tokenInfo["owner_discord_id"],
                "label": tokenInfo["label"],
                "has_profile": hasProfile,
                "last_imported_at_utc": str(profile.get("imported_at_utc") or "") if profile else "",
            }
        )

    async def syncChallengesEndpoint(request: Request) -> JSONResponse:
        bearerToken = _extractBearerToken(request)
        tokenInfo = dbHandle.verifySyncToken(bearerToken, requiredScope="challenges:write", touchLastUsed=True)
        if not tokenInfo:
            return _noStoreJSON({"ok": False, "error": "unauthorized"}, statusCode=401)

        retryAfterSec = _checkAndRecordRateLimit(tokenInfo["id"])
        if retryAfterSec > 0.0:
            retryInt = int(retryAfterSec + 0.99)
            return _noStoreJSON(
                {
                    "ok": False,
                    "error": "rate_limited",
                    "retry_after_seconds": retryInt,
                },
                statusCode=429,
                extraHeaders={"Retry-After": str(retryInt)},
            )

        try:
            rawBody = await _readBoundedBody(request, maxCompressedBodyBytes)
        except ValueError as sizeErr:
            return _noStoreJSON({"ok": False, "error": str(sizeErr)}, statusCode=413)

        if not rawBody:
            return _noStoreJSON({"ok": False, "error": "Request body is empty."}, statusCode=400)

        contentEncoding = str(request.headers.get("content-encoding") or "").strip().lower()
        if contentEncoding == "gzip" or (len(rawBody) >= 2 and rawBody[0] == 0x1F and rawBody[1] == 0x8B):
            try:
                rawBody = _safeDecompressGzip(rawBody, maxUploadBytes)
            except (zlib.error, ValueError) as gzErr:
                return _noStoreJSON({"ok": False, "error": f"Invalid gzip payload: {gzErr}"}, statusCode=400)

        try:
            newSnapshot, restoredState = parseModExportJSON(rawBody)
        except ValueError as parseErr:
            return _noStoreJSON({"ok": False, "error": str(parseErr)}, statusCode=400)

        ownerDiscordID = tokenInfo["owner_discord_id"]
        prevProfile = dbHandle.getProfile(ownerDiscordID)
        prevSnapshot = prevProfile.get("snapshot") if prevProfile else None
        prevState = normalizeUserState(prevProfile.get("user_state")) if prevProfile else normalizeUserState(None)

        mergedState = restoredState if restoredState is not None else prevState
        reconciledState = _reconcileUserStateWithSnapshot(mergedState, newSnapshot)
        diffSummary = computeImportDiff(prevSnapshot, newSnapshot)

        savedProfile = dbHandle.saveProfile(ownerDiscordID, newSnapshot, reconciledState)
        savedSnap = savedProfile.get("snapshot") or newSnapshot
        summaryObj = savedSnap.get("summary") or {}

        return _noStoreJSON(
            {
                "ok": True,
                "imported_at_utc": str(savedSnap.get("imported_at_utc") or ""),
                "locale": str(savedSnap.get("locale") or "en"),
                "total_challenges": int(summaryObj.get("total_challenge_count") or 0),
                "completed_count": int(summaryObj.get("completed_challenge_count") or 0),
                "incomplete_count": int(summaryObj.get("incomplete_challenge_count") or 0),
                "is_first_import": bool(diffSummary.get("is_first_import", False)),
                "newly_completed_count": len(diffSummary.get("newly_completed") or []),
                "progress_advanced": int(diffSummary.get("progress_advanced") or 0),
                "newly_completed_subs": int(diffSummary.get("newly_completed_subs") or 0),
            }
        )

    routes = [
        Route("/api/sync/health", healthEndpoint, methods=["GET"]),
        Route("/api/sync/me", meEndpoint, methods=["GET"]),
        Route("/api/sync/challenges", syncChallengesEndpoint, methods=["POST"]),
    ]
    return Starlette(debug=False, routes=routes)


app = createSyncApp()


if __name__ == "__main__":
    import uvicorn

    bindHost = os.getenv("SYNC_API_HOST", "127.0.0.1").strip() or "127.0.0.1"
    bindPort = int(os.getenv("SYNC_API_PORT", "8502"))
    uvicorn.run(app, host=bindHost, port=bindPort, log_level="info", access_log=False)
