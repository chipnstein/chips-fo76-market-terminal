"""
CLI utility to toggle or schedule Terminal76.trade's Global Maintenance / Outage Banner.

Examples:
  python scripts/set_maintenance.py --status
  python scripts/set_maintenance.py --tuesday-patch
  python scripts/set_maintenance.py --on --level outage --hours 2 --message "Login servers offline."
  python scripts/set_maintenance.py --off
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

rootDir = Path(__file__).resolve().parent.parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from utils.maintenance import (
    clearMaintenanceBanner,
    getNextTuesdayPatchWindow,
    loadMaintenanceState,
    saveMaintenanceBanner,
    validBannerLevels,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Manage Terminal76.trade global Maintenance / Server Outage banner"
    )
    actionGroup = parser.add_mutually_exclusive_group(required=True)
    actionGroup.add_argument("--status", action="store_true", help="Show current banner status")
    actionGroup.add_argument(
        "--tuesday-patch",
        action="store_true",
        help="Schedule Bethesda's standard Tuesday 10:00 AM - 2:00 PM ET maintenance window",
    )
    actionGroup.add_argument("--on", action="store_true", help="Enable a banner starting now")
    actionGroup.add_argument("--off", action="store_true", help="Clear/disable any active banner")

    parser.add_argument(
        "--level",
        choices=validBannerLevels,
        default="maintenance",
        help="Banner severity style (default: maintenance)",
    )
    parser.add_argument("--title", default="", help="Optional custom banner title")
    parser.add_argument("--message", default="", help="Optional custom banner message")
    parser.add_argument(
        "--hours",
        type=float,
        default=4.0,
        help="Auto-expiry duration in hours when using --on (0 = stay active until --off)",
    )
    args = parser.parse_args()

    nowUTC = datetime.now(timezone.utc)

    if args.status:
        state = loadMaintenanceState(nowUTC=nowUTC)
        print(f"State: {state['state']} (visible={state['isVisible']})")
        if state["isVisible"]:
            print(f"Level: {state['level']} | Title: {state['title']}")
            print(f"Message: {state['message']}")
            if state["startsAtUTC"]:
                print(f"Starts: {state['startsAtUTC'].strftime('%Y-%m-%d %H:%M UTC')}")
            if state["endsAtUTC"]:
                print(f"Ends:   {state['endsAtUTC'].strftime('%Y-%m-%d %H:%M UTC')}")
            if state["countdownText"]:
                prefix = "Starts in" if state["state"] == "scheduled" else "Ends in"
                print(f"Timer:  {prefix} {state['countdownText']}")
        return 0

    if args.off:
        clearMaintenanceBanner(updatedBy="CLI")
        print("Maintenance banner cleared.")
        return 0

    if args.tuesday_patch:
        startUTC, endUTC = getNextTuesdayPatchWindow(nowUTC=nowUTC)
        saveMaintenanceBanner(
            active=True,
            level="maintenance",
            title=args.title or "Scheduled Fallout 76 Patch Maintenance",
            message=args.message
            or "Bethesda scheduled maintenance window (10:00 AM – 2:00 PM ET). Check the Status Portal for live server recovery.",
            startsAtUTC=startUTC,
            endsAtUTC=endUTC,
            updatedBy="CLI",
        )
        print(
            f"Tuesday Patch banner set: {startUTC.strftime('%Y-%m-%d %H:%M UTC')} -> "
            f"{endUTC.strftime('%Y-%m-%d %H:%M UTC')}"
        )
        return 0

    endUTC = (nowUTC + timedelta(hours=args.hours)) if args.hours > 0 else None
    saved = saveMaintenanceBanner(
        active=True,
        level=args.level,
        title=args.title,
        message=args.message,
        startsAtUTC=nowUTC,
        endsAtUTC=endUTC,
        updatedBy="CLI",
    )
    expiryDesc = endUTC.strftime("%Y-%m-%d %H:%M UTC") if endUTC else "manual clear (--off)"
    print(f"Banner enabled [{saved['level']}]: {saved['title']} (expires: {expiryDesc})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
