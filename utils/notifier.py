"""
Shared lightweight notification dispatcher for Terminal76.trade.

Supports Telegram Bot API (primary) and SMTP Email (automatic fallback or dual delivery)
using zero extra dependencies beyond stdlib + requests. Safe to call from both
background cron scripts (sync) and Streamlit UI events (async daemon thread).
"""

from email.message import EmailMessage
from html import escape
import os
from pathlib import Path
import smtplib
import threading

import requests
from dotenv import load_dotenv

rootDir = Path(__file__).resolve().parent.parent
load_dotenv(rootDir / ".env")

telegramAPIBase = "https://api.telegram.org"
telegramMaxTextChars = 3900


def _parseCSVEnv(envKey: str) -> list[str]:
    rawVal = os.getenv(envKey, "").strip()
    return [part.strip() for part in rawVal.split(",") if part.strip()]


def isTelegramConfigured() -> bool:
    """Returns True when both ALERT_TELEGRAM_BOT_TOKEN and ALERT_TELEGRAM_CHAT_ID are set."""
    botToken = os.getenv("ALERT_TELEGRAM_BOT_TOKEN", "").strip()
    chatIDs = _parseCSVEnv("ALERT_TELEGRAM_CHAT_ID")
    return bool(botToken and chatIDs)


def isEmailConfigured() -> bool:
    """Returns True when minimum SMTP credentials are present in environment."""
    smtpHost = os.getenv("ALERT_SMTP_HOST", "smtp.gmail.com").strip()
    smtpUser = os.getenv("ALERT_SMTP_USER", "").strip()
    smtpPassword = os.getenv("ALERT_SMTP_PASSWORD", "").replace(" ", "").strip()
    recipients = _parseCSVEnv("ALERT_EMAIL_TO") or ([smtpUser] if smtpUser else [])
    return bool(smtpHost and smtpUser and smtpPassword and recipients)


def getConfiguredChannels() -> list[str]:
    """Lists active notification channels configured in .env in priority order."""
    channels: list[str] = []
    if isTelegramConfigured():
        channels.append("telegram")
    if isEmailConfigured():
        channels.append("email")
    return channels


def getChannelMode() -> str:
    """
    Resolves ALERT_CHANNEL_MODE from .env:
      - 'fallback' (default): Telegram first; falls back to SMTP if Telegram is unset or fails.
      - 'all': Send to every configured channel (Telegram + SMTP).
      - 'telegram': Telegram only.
      - 'email' / 'smtp': SMTP email only.
    """
    rawMode = os.getenv("ALERT_CHANNEL_MODE", "fallback").strip().lower()
    if rawMode == "smtp":
        return "email"
    if rawMode in ("fallback", "all", "telegram", "email"):
        return rawMode
    return "fallback"


def formatTelegramHTML(subjectText: str, bodyText: str) -> str:
    """Builds a clean, HTML-escaped Telegram message safely under Telegram's 4096-char limit."""
    safeSubject = escape(subjectText.strip())
    rawBody = bodyText.strip()
    if len(rawBody) > telegramMaxTextChars:
        rawBody = rawBody[:telegramMaxTextChars].rstrip() + "\n... [truncated]"
    safeBody = escape(rawBody)
    if safeSubject and safeBody:
        return f"<b>{safeSubject}</b>\n\n{safeBody}"
    return f"<b>{safeSubject}</b>" if safeSubject else safeBody


def sendTelegramMessage(subjectText: str, bodyText: str, timeoutSeconds: int = 10) -> None:
    """Delivers a notification to one or more Telegram chat IDs via the Bot API."""
    botToken = os.getenv("ALERT_TELEGRAM_BOT_TOKEN", "").strip()
    chatIDs = _parseCSVEnv("ALERT_TELEGRAM_CHAT_ID")
    if not botToken or not chatIDs:
        raise RuntimeError(
            "Missing Telegram settings in .env. Required: ALERT_TELEGRAM_BOT_TOKEN, ALERT_TELEGRAM_CHAT_ID."
        )

    endpointURL = f"{telegramAPIBase}/bot{botToken}/sendMessage"
    htmlPayload = formatTelegramHTML(subjectText, bodyText)
    errorsList: list[str] = []

    for chatID in chatIDs:
        try:
            resp = requests.post(
                endpointURL,
                json={
                    "chat_id": chatID,
                    "text": htmlPayload,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=timeoutSeconds,
            )
            if not resp.ok:
                errorsList.append(f"chat {chatID}: HTTP {resp.status_code} ({resp.text[:160]})")
            else:
                respJSON = resp.json()
                if not respJSON.get("ok"):
                    errorsList.append(f"chat {chatID}: {respJSON.get('description', 'unknown API error')}")
        except (requests.RequestException, ValueError) as err:
            errorsList.append(f"chat {chatID}: {err}")

    if len(errorsList) == len(chatIDs):
        raise RuntimeError("Telegram delivery failed: " + "; ".join(errorsList))


def sendEmailMessage(subjectText: str, bodyText: str, timeoutSeconds: int = 15) -> None:
    """Delivers a plain-text alert email via SMTP (supports STARTTLS 587 and SSL 465)."""
    smtpHost = os.getenv("ALERT_SMTP_HOST", "smtp.gmail.com").strip()
    smtpPort = int(os.getenv("ALERT_SMTP_PORT", "587").strip() or "587")
    smtpUser = os.getenv("ALERT_SMTP_USER", "").strip()
    # Gmail displays 16-char App Passwords with spaces; strip whitespace safely
    smtpPassword = os.getenv("ALERT_SMTP_PASSWORD", "").replace(" ", "").strip()
    emailFrom = os.getenv("ALERT_EMAIL_FROM", smtpUser).strip() or smtpUser
    recipients = _parseCSVEnv("ALERT_EMAIL_TO") or ([smtpUser] if smtpUser else [])

    if not smtpHost or not smtpUser or not smtpPassword or not recipients:
        raise RuntimeError(
            "Missing SMTP settings in .env. Required: ALERT_SMTP_USER, ALERT_SMTP_PASSWORD "
            "(and optional ALERT_SMTP_HOST, ALERT_SMTP_PORT, ALERT_EMAIL_TO)."
        )

    emailMsg = EmailMessage()
    emailMsg["Subject"] = subjectText
    emailMsg["From"] = emailFrom
    emailMsg["To"] = ", ".join(recipients)
    emailMsg.set_content(bodyText)

    if smtpPort == 465:
        with smtplib.SMTP_SSL(smtpHost, smtpPort, timeout=timeoutSeconds) as smtpConn:
            smtpConn.login(smtpUser, smtpPassword)
            smtpConn.send_message(emailMsg)
    else:
        with smtplib.SMTP(smtpHost, smtpPort, timeout=timeoutSeconds) as smtpConn:
            smtpConn.ehlo()
            smtpConn.starttls()
            smtpConn.ehlo()
            smtpConn.login(smtpUser, smtpPassword)
            smtpConn.send_message(emailMsg)


def dispatchNotification(
    subjectText: str,
    bodyText: str,
    channelMode: str | None = None,
    raiseOnFailure: bool = True,
) -> list[str]:
    """
    Sends a notification according to channelMode ('fallback', 'all', 'telegram', 'email').
    Returns the list of channel names that succeeded (e.g. ['telegram'] or ['telegram', 'email']).
    """
    activeMode = (channelMode or getChannelMode()).strip().lower()
    if activeMode == "smtp":
        activeMode = "email"

    deliveredChannels: list[str] = []
    channelErrors: list[str] = []

    def _tryChannel(channelName: str) -> bool:
        try:
            if channelName == "telegram":
                sendTelegramMessage(subjectText, bodyText)
            elif channelName == "email":
                sendEmailMessage(subjectText, bodyText)
            else:
                return False
            deliveredChannels.append(channelName)
            return True
        except Exception as err:
            channelErrors.append(f"{channelName}: {err}")
            return False

    if activeMode == "telegram":
        _tryChannel("telegram")
    elif activeMode == "email":
        _tryChannel("email")
    elif activeMode == "all":
        if isTelegramConfigured():
            _tryChannel("telegram")
        if isEmailConfigured():
            _tryChannel("email")
        if not deliveredChannels and not channelErrors:
            channelErrors.append("No notification channels configured in .env")
    else:
        # Default 'fallback' mode: try Telegram first, seamlessly fall back to SMTP on absence/error
        if isTelegramConfigured() and _tryChannel("telegram"):
            return deliveredChannels
        if isEmailConfigured():
            _tryChannel("email")
        elif not channelErrors:
            channelErrors.append(
                "No notification channels configured in .env "
                "(set ALERT_TELEGRAM_BOT_TOKEN + ALERT_TELEGRAM_CHAT_ID or ALERT_SMTP_*)."
            )

    if not deliveredChannels and raiseOnFailure:
        raise RuntimeError("Notification delivery failed — " + " | ".join(channelErrors))

    return deliveredChannels


def dispatchNotificationAsync(
    subjectText: str,
    bodyText: str,
    channelMode: str | None = None,
) -> bool:
    """
    Fires a notification in a lightweight background daemon thread so interactive
    Streamlit UI actions never block or error if an external messaging API is slow.
    Returns True if at least one channel is configured and the thread was started.
    """
    if not getConfiguredChannels():
        return False

    def _worker() -> None:
        dispatchNotification(
            subjectText,
            bodyText,
            channelMode=channelMode,
            raiseOnFailure=False,
        )

    bgThread = threading.Thread(target=_worker, name="m76-notifier", daemon=True)
    bgThread.start()
    return True
