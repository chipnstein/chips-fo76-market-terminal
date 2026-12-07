import argparse
import secrets
import sys
from pathlib import Path

rootDir = Path(__file__).resolve().parent
if str(rootDir) not in sys.path:
    sys.path.insert(0, str(rootDir))

from database.listings_db import ListingsDB

# Curated 4-5 letter words (Fallout-flavored + cozy everyday nouns/adjectives)
# so every generated passphrase is cute, memorable, and easy to type cleanly.
passphraseWords = (
    "nuka", "cola", "vault", "caps", "mole", "camp", "perk", "atom",
    "scrap", "junk", "plans", "fixer", "tesla", "armor", "gauss", "radio",
    "laser", "steel", "ghoul", "mire", "marsh", "stash", "trade", "lucky",
    "sunny", "fuzzy", "plush", "sugar", "berry", "honey", "moth", "raven",
    "loon", "fiend", "power", "cells", "bolts", "gears", "screw", "acid",
    "lead", "gold", "amber", "glow", "spark", "flare", "steam", "crane",
    "scout", "medic", "craft", "forge", "stove", "bench", "cabin", "lodge",
    "ridge", "creek", "woods", "pines", "hills", "cliff", "river", "trail",
    "watch", "tower", "relay", "radar", "depot", "silo", "mine", "cave",
    "shack", "porch", "patio", "lamp", "chair", "table", "crate", "chest",
    "trunk", "pouch", "packs", "boots", "coats", "masks", "hats", "rings",
    "coins", "token", "badge", "stamp", "notes", "holo", "tapes", "tubes",
    "wires", "coils", "pipes", "valve", "gauge", "meter", "clock", "timer",
    "alarm", "siren", "light", "torch", "flame", "ember", "ashes", "smoke",
    "cloud", "storm", "rain", "frost", "snow", "mist", "wind", "gale",
    "dust", "sand", "rock", "stone", "slate", "iron", "zinc", "rust",
    "brass", "oxide", "serum", "chems", "stims", "herbs", "roots", "flora",
    "bloom", "petal", "leaf", "fern", "moss", "bark", "twig", "seed",
    "corn", "wheat", "grain", "bread", "broth", "stew", "soup", "toast",
    "beans", "steak", "roast", "chili", "cider", "punch", "water", "milk",
    "cream", "spice", "salt", "mint", "sage", "thyme", "clove", "apple",
    "peach", "plum", "pear", "melon", "grape", "lemon", "limes", "mango",
    "acorn", "pecan", "hazel", "birch", "cedar", "maple", "aspen", "alder",
    "holly", "lilac", "daisy", "tulip", "poppy", "lotus", "iris", "rose",
    "frog", "toad", "deer", "stag", "bear", "wolf", "lynx", "hare",
    "crow", "hawk", "wren", "dove", "swan", "duck", "crab", "carp",
    "pike", "bass", "trout", "cozy", "warm", "wild", "calm", "bold",
)


def buildPassphrase(minWords: int = 6, maxWords: int = 8) -> str:
    """Generates a unique passphrase of 6-8 words (each 4-5 letters long)."""
    wordCount = minWords + secrets.randbelow(maxWords - minWords + 1)
    chosenWords: list[str] = []
    while len(chosenWords) < wordCount:
        wordCandidate = secrets.choice(passphraseWords)
        if wordCandidate not in chosenWords:
            chosenWords.append(wordCandidate)
    return " ".join(chosenWords)


def formatStrikethrough(textVal: str) -> str:
    """Applies ANSI strikethrough styling for crossed-off used invite codes."""
    return f"\033[9m{textVal}\033[0m"


def printInviteList(listingsDB: ListingsDB) -> None:
    allCodes = listingsDB.listInviteCodes()
    if not allCodes:
        print("No invite codes in database yet.")
        return

    activeCount = sum(1 for row in allCodes if int(row["is_used"]) == 0)
    usedCount = len(allCodes) - activeCount
    print(f"Invite Codes — {activeCount} active, {usedCount} used/revoked (Total: {len(allCodes)}):\n")

    for row in allCodes:
        codeID = row["id"]
        codeText = row["code"]
        noteTag = f" [{row['note']}]" if row.get("note") else ""
        if int(row["is_used"]) == 1:
            redeemer = (
                row.get("used_by_global_name")
                or row.get("used_by_username")
                or row.get("used_by_discord_id")
                or "unknown"
            )
            usedWhen = (row.get("used_at") or "")[:16].replace("T", " ")
            crossedCode = formatStrikethrough(codeText)
            print(f"  #{codeID:<3} [USED]   {crossedCode}  (by {redeemer} @ {usedWhen} UTC){noteTag}")
        else:
            print(f"  #{codeID:<3} [ACTIVE] {codeText}{noteTag}")


def main() -> None:
    argParser = argparse.ArgumentParser(
        description="Generate and manage single-use Closed Beta passphrase invite codes."
    )
    argParser.add_argument(
        "count",
        type=int,
        nargs="?",
        default=None,
        help="Number of new invite codes to generate (e.g. `python generate_inv_codes.py 6`).",
    )
    argParser.add_argument(
        "--note",
        type=str,
        default=None,
        help="Optional label/wave note attached to generated codes.",
    )
    argParser.add_argument(
        "--list",
        action="store_true",
        help="List all active and crossed-off used invite codes.",
    )
    argParser.add_argument(
        "--revoke",
        type=str,
        default=None,
        help="Revoke an active invite code by ID or passphrase.",
    )
    argParser.add_argument(
        "--approve",
        type=str,
        default=None,
        help="Directly approve an existing user's Discord ID for Closed Beta access.",
    )
    cliArgs = argParser.parse_args()

    listingsDB = ListingsDB()

    if cliArgs.revoke:
        if listingsDB.revokeInviteCode(cliArgs.revoke):
            print(f"[OK] Revoked invite code: {cliArgs.revoke}")
        else:
            print(f"[Warn] No active unused invite code matched: {cliArgs.revoke}")
        return

    if cliArgs.approve:
        if listingsDB.setUserBetaApproved(cliArgs.approve, approved=True):
            print(f"[OK] Approved Discord ID {cliArgs.approve} for Closed Beta access.")
        else:
            print(f"[Warn] User with Discord ID {cliArgs.approve} not found in users table.")
        return

    if cliArgs.count is not None:
        if cliArgs.count <= 0:
            print("[Error] Count must be a positive integer.")
            sys.exit(1)

        generatedList = [buildPassphrase() for _ in range(cliArgs.count)]
        savedRows = listingsDB.addInviteCodes(generatedList, note=cliArgs.note)
        print(f"Generated {len(savedRows)} new invite code(s):\n")
        for row in savedRows:
            print(f"  #{row['id']:<3} {row['code']}")
        print("")
        if cliArgs.list:
            printInviteList(listingsDB)
        return

    if cliArgs.list:
        printInviteList(listingsDB)
        return

    argParser.print_help()


if __name__ == "__main__":
    main()
