"""
Pure-Python Missing Weapon & Armor Plan Resolver for Lifetime Challenges.

Compares known craftables captured from Fallout 76 workbenches (`workbench_recipes`
in `Terminal76_Challenges.json`, exported by Terminal76Challenges v0.3.0+) against a
curated catalog of learnable base Weapon and Armor plans, enriched with live Minerva
Gold Bullion list lookups (`data/minerva_lists.json`) and direct Fallout Wiki links.

Crucially tracks which workbench categories the player has actually scrolled so
unscanned categories are reported honestly instead of creating false-positive misses.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from urllib.parse import quote_plus

rootDir = Path(__file__).resolve().parent.parent
minervaListsPath = rootDir / "data" / "minerva_lists.json"

glyphCleanPat = re.compile(r"[¬§¢¼]+")
normSpacePat = re.compile(r"\s+")


def normalizeCraftName(rawName: str) -> str:
    """Strips Scaleform star/ATX glyphs, punctuation noise, and casing for reliable matching."""
    cleaned = glyphCleanPat.sub("", str(rawName or "")).strip().lower()
    cleaned = cleaned.replace("’", "'").replace("-", " ")
    cleaned = normSpacePat.sub(" ", cleaned).strip()
    return cleaned


def _buildWikiURL(planName: str) -> str:
    return f"https://fallout.wiki/wiki/Special:Search?search={quote_plus(planName)}"


# Format: (planName, workbenchCategory, matchCraftNamesTuple, acquisitionHint)
weaponPlanCatalog: list[tuple[str, str, tuple[str, ...], str]] = [
    # --- RANGED - MACHINED GUNS ---
    ("Plan: 10mm Pistol", "RANGED - MACHINED GUNS", ("10mm Pistol",), "Quest / NPC Vendors"),
    ("Plan: 10mm SMG", "RANGED - MACHINED GUNS", ("Short 10mm Submachine Gun", "10mm Submachine Gun"), "NPC Vendors (Whitespring / Train Stations)"),
    ("Plan: .44", "RANGED - MACHINED GUNS", ("Snubnosed .44 Pistol", ".44 Pistol"), "NPC Vendors (Whitespring / Train Stations)"),
    ("Plan: Assault Rifle", "RANGED - MACHINED GUNS", ("Short Assault Rifle", "Assault Rifle"), "Mutated Party Packs / Bog & Mire Events"),
    ("Plan: Black Powder Pistol", "RANGED - MACHINED GUNS", ("Black Powder Pistol",), "Whitespring Mall (Black Powder / Raider Vendor)"),
    ("Plan: Black Powder Rifle", "RANGED - MACHINED GUNS", ("Black Powder Rifle",), "Whitespring Mall (Black Powder / Raider Vendor)"),
    ("Plan: Combat Rifle", "RANGED - MACHINED GUNS", ("Short Combat Rifle", "Combat Rifle"), "Quest (The Motherlode) / Events"),
    ("Plan: Combat Shotgun", "RANGED - MACHINED GUNS", ("Combat Shotgun",), "NPC Vendors / Events"),
    ("Plan: Crusader Pistol", "RANGED - MACHINED GUNS", ("Crusader Pistol",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Double-Barrel Shotgun", "RANGED - MACHINED GUNS", ("Short Double-Barrel Shotgun", "Double-Barrel Shotgun"), "NPC Vendors (Whitespring / Train Stations)"),
    ("Plan: Handmade Gun", "RANGED - MACHINED GUNS", ("Short Handmade", "Handmade"), "Whitespring Mall (Free States / Watoga Vendor)"),
    ("Plan: Hunting Rifle", "RANGED - MACHINED GUNS", ("Short Hunting Rifle", "Hunting Rifle"), "Quest / NPC Vendors"),
    ("Plan: Lever Gun", "RANGED - MACHINED GUNS", ("Short Lever Action Rifle", "Lever Action Rifle"), "Whitespring Mall (Responder / Grafton Vendor)"),
    ("Plan: Pump Action Shotgun", "RANGED - MACHINED GUNS", ("Short Pump Action Shotgun", "Pump Action Shotgun"), "Responder Events / Forest Quests"),
    ("Plan: Radium Rifle", "RANGED - MACHINED GUNS", ("Short Radium Rifle", "Radium Rifle"), "Whitespring Mall (Raider / Watoga Vendor)"),
    ("Plan: Railway Rifle", "RANGED - MACHINED GUNS", ("Railway Rifle",), "Whitespring Mall (Watoga / Raider Vendor)"),
    ("Plan: Single Action Revolver", "RANGED - MACHINED GUNS", ("Single Action Revolver",), "NPC Vendors (Raider / Responder)"),
    ("Plan: Submachine Gun", "RANGED - MACHINED GUNS", ("Submachine Gun",), "Whitespring Mall (Raider / Watoga Vendor)"),
    ("Plan: The Fixer", "RANGED - MACHINED GUNS", ("The Fixer",), "Encryptid Event / Mutated Party Packs"),
    ("Plan: Western Revolver", "RANGED - MACHINED GUNS", ("Short Western Revolver", "Western Revolver"), "Whitespring Mall (Raider / Responder Vendor)"),
    ("Plan: Medical Malpractice", "RANGED - MACHINED GUNS", ("Medical Malpractice",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Sole Survivor", "RANGED - MACHINED GUNS", ("Sole Survivor",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Whistle in the Dark", "RANGED - MACHINED GUNS", ("Whistle in the Dark",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Lickety-Split", "RANGED - MACHINED GUNS", ("Lickety-Split",), "Gleaming Depths Raid"),

    # --- RANGED - ENERGY GUNS ---
    ("Plan: Alien Blaster", "RANGED - ENERGY GUNS", ("Alien Blaster",), "Invaders from Beyond Event"),
    ("Plan: Alien Disintegrator", "RANGED - ENERGY GUNS", ("Alien Disintegrator",), "Invaders from Beyond Event"),
    ("Plan: Assaultron Head", "RANGED - ENERGY GUNS", ("Salvaged Assaultron Head", "Assaultron Head"), "Events / Treasure Maps"),
    ("Plan: Gamma Gun", "RANGED - ENERGY GUNS", ("Short Gamma Gun", "Gamma Gun"), "Grahm / Mutated Party Packs"),
    ("Plan: Gauss Pistol", "RANGED - ENERGY GUNS", ("Gauss Pistol",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Gauss Rifle", "RANGED - ENERGY GUNS", ("Gauss Rifle",), "Whitespring Bunker (MODUS Armory) / BoS Vendor"),
    ("Plan: Gauss Shotgun", "RANGED - ENERGY GUNS", ("Tactical Gauss Shotgun", "Gauss Shotgun"), "Samuel (Foundation Ally) / Minerva (Gold Bullion)"),
    ("Plan: Laser Gun", "RANGED - ENERGY GUNS", ("Short Laser Pistol", "Laser Pistol", "Laser Gun"), "Whitespring Mall (BoS Vendor) / Events"),
    ("Plan: Plasma Gun", "RANGED - ENERGY GUNS", ("Short Plasma Pistol", "Plasma Pistol", "Plasma Gun"), "Whitespring Mall (BoS / Enclave Vendor)"),
    ("Plan: Tesla Rifle", "RANGED - ENERGY GUNS", ("Tesla Rifle",), "Whitespring Mall (BoS Vendor)"),
    ("Plan: Ultracite Laser Gun", "RANGED - ENERGY GUNS", ("Short Ultracite Laser Pistol", "Ultracite Laser Pistol"), "Whitespring Mall (BoS Vendor) / Bog Events"),
    ("Plan: Flatliner", "RANGED - ENERGY GUNS", ("Flatliner",), "Gleaming Depths Raid"),

    # --- RANGED - PIPE GUNS ---
    ("Plan: Pipe Bolt-Action", "RANGED - PIPE GUNS", ("Pipe Bolt-Action Pistol", "Pipe Bolt-Action"), "Forest Events / NPC Vendors"),
    ("Plan: Pipe Gun", "RANGED - PIPE GUNS", ("Pipe Pistol", "Pipe Gun"), "Forest Events / NPC Vendors"),
    ("Plan: Pipe Revolver", "RANGED - PIPE GUNS", ("Pipe Revolver",), "Forest Events / NPC Vendors"),

    # --- RANGED - SURVIVAL ---
    ("Plan: Bow", "RANGED - SURVIVAL", ("Bow",), "Wayward Quest / Sunny (Foundation) / Ae-Ri (Crater)"),
    ("Plan: Compound Bow", "RANGED - SURVIVAL", ("Compound Bow",), "Sunny (Foundation Ally) / Ae-Ri (Crater Ally)"),
    ("Plan: Crossbow", "RANGED - SURVIVAL", ("Crossbow",), "Pioneer Scout Camp Archery Range (Free Table Spawn)"),
    ("Plan: Meat Cleaver", "RANGED - SURVIVAL", ("Meat Cleaver",), "Grahm's Meat-Cook Event"),
    ("Plan: Sheepsquatch Shard", "RANGED - SURVIVAL", ("Sheepsquatch Shard",), "Free Range Event"),
    ("Plan: Tomahawk", "RANGED - SURVIVAL", ("Tomahawk",), "Forest Events / Holiday Gifts"),

    # --- RANGED - HEAVY GUNS ---
    ("Plan: .50 Cal Machine Gun", "RANGED - HEAVY GUNS", (".50 Cal Machine Gun", "50 Cal Machine Gun"), "Whitespring Mall (Raider / Watoga Vendor)"),
    ("Plan: Auto Grenade Launcher", "RANGED - HEAVY GUNS", ("Auto Grenade Launcher",), "Whitespring Mall (BoS / Raider Vendor)"),
    ("Plan: Broadsider", "RANGED - HEAVY GUNS", ("Broadsider",), "Whitespring Mall (BoS / Responder Vendor)"),
    ("Plan: Cremator", "RANGED - HEAVY GUNS", ("Cremator",), "Mortimer (Crater Ally - Gold Bullion)"),
    ("Plan: Cryolator", "RANGED - HEAVY GUNS", ("Cryolator",), "Whitespring Mall (BoS / Watoga Vendor)"),
    ("Plan: Fat Man", "RANGED - HEAVY GUNS", ("Fat Man",), "Whitespring Mall (BoS Vendor) / Events"),
    ("Plan: Flamer", "RANGED - HEAVY GUNS", ("Flamer",), "Whitespring Mall (BoS / Raider Vendor)"),
    ("Plan: Gatling Gun", "RANGED - HEAVY GUNS", ("Gatling Gun",), "Whitespring Mall (BoS / Watoga Vendor)"),
    ("Plan: Gatling Laser", "RANGED - HEAVY GUNS", ("Gatling Laser",), "Whitespring Mall (BoS Vendor)"),
    ("Plan: Gatling Plasma", "RANGED - HEAVY GUNS", ("Gatling Plasma",), "Whitespring Bunker (MODUS Armory)"),
    ("Plan: Gauss Minigun", "RANGED - HEAVY GUNS", ("Gauss Minigun",), "Mortimer (Crater Ally) / Minerva (Gold Bullion)"),
    ("Plan: Harpoon Gun", "RANGED - HEAVY GUNS", ("Harpoon Gun",), "Whitespring Mall (BoS / Free States Vendor)"),
    ("Plan: Hellstorm Missile Launcher", "RANGED - HEAVY GUNS", ("Hellstorm Missile Launcher",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Light Machine Gun", "RANGED - HEAVY GUNS", ("Light Machine Gun",), "Whitespring Mall (Raider / Watoga Vendor)"),
    ("Plan: M79 Grenade Launcher", "RANGED - HEAVY GUNS", ("M79 Grenade Launcher",), "Whitespring Mall (Raider / BoS Vendor)"),
    ("Plan: Minigun", "RANGED - HEAVY GUNS", ("Minigun",), "Whitespring Mall (BoS / Raider Vendor)"),
    ("Plan: Missile Launcher", "RANGED - HEAVY GUNS", ("Missile Launcher",), "Whitespring Mall (BoS Vendor)"),
    ("Plan: Pepper Shaker", "RANGED - HEAVY GUNS", ("Pepper Shaker",), "Grahm's Meat-Cook Event"),
    ("Plan: Plasma Caster", "RANGED - HEAVY GUNS", ("Plasma Caster",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Ultracite Gatling Laser", "RANGED - HEAVY GUNS", ("Ultracite Gatling Laser",), "Cranberry Bog Events / Census Violence"),
    ("Plan: Boiling Point", "RANGED - HEAVY GUNS", ("Boiling Point",), "Gleaming Depths Raid"),
    ("Plan: Resolve Breaker", "RANGED - HEAVY GUNS", ("Resolve Breaker",), "Gleaming Depths Raid"),
    ("Plan: Valkyrie", "RANGED - HEAVY GUNS", ("Valkyrie",), "Gleaming Depths Raid"),

    # --- MELEE - BLUNT WEAPONS ---
    ("Plan: Baseball Bat", "MELEE - BLUNT WEAPONS", ("Baseball Bat",), "NPC Vendors (Whitespring / Raider)"),
    ("Plan: Cattle Prod", "MELEE - BLUNT WEAPONS", ("Electrified Cattleprod", "Cattle Prod"), "Samuel (Foundation) / Minerva (Gold Bullion)"),
    ("Plan: Electro Enforcer", "MELEE - BLUNT WEAPONS", ("Electro Enforcer",), "Invaders from Beyond Event"),
    ("Plan: Golf Club", "MELEE - BLUNT WEAPONS", ("Golf Club",), "Whitespring / Savage Divide Spawns"),
    ("Plan: Gulper Smacker", "MELEE - BLUNT WEAPONS", ("Gulper Smacker",), "Moonshine Jamboree Event"),
    ("Plan: Lead Pipe", "MELEE - BLUNT WEAPONS", ("Lead Pipe",), "Events / World Plan Spawns"),
    ("Plan: Mechanic's Best Friend", "MELEE - BLUNT WEAPONS", ("Mechanic's Best Friend",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Pipe Wrench", "MELEE - BLUNT WEAPONS", ("Pipe Wrench",), "NPC Vendors / Events"),
    ("Plan: Pool Cue", "MELEE - BLUNT WEAPONS", ("Pool Cue",), "NPC Vendors / World Spawns"),
    ("Plan: Rolling Pin", "MELEE - BLUNT WEAPONS", ("Rolling Pin",), "NPC Vendors / World Spawns"),
    ("Plan: Security Baton", "MELEE - BLUNT WEAPONS", ("Security Baton",), "NPC Vendors / World Spawns"),
    ("Plan: Sheepsquatch Club", "MELEE - BLUNT WEAPONS", ("Sheepsquatch Club",), "Free Range Event"),
    ("Plan: Sheepsquatch Staff", "MELEE - BLUNT WEAPONS", ("Sheepsquatch Staff",), "Free Range Event"),
    ("Plan: Shepherd's Crook", "MELEE - BLUNT WEAPONS", ("Shepherd's Crook",), "Free Range Event"),
    ("Plan: Sledgehammer", "MELEE - BLUNT WEAPONS", ("Sledgehammer",), "NPC Vendors (Whitespring / Raider)"),
    ("Plan: Super Sledge", "MELEE - BLUNT WEAPONS", ("Super Sledge",), "Whitespring Mall (BoS / Raider Vendor)"),
    ("Plan: The Tenderizer", "MELEE - BLUNT WEAPONS", ("The Tenderizer",), "Grahm's Meat-Cook Event"),
    ("Plan: Tire Iron", "MELEE - BLUNT WEAPONS", ("Tire Iron",), "NPC Vendors / World Spawns"),
    ("Plan: Walking Cane", "MELEE - BLUNT WEAPONS", ("Walking Cane",), "Events / World Plan Spawns"),
    ("Plan: War Drum", "MELEE - BLUNT WEAPONS", ("War Drum",), "Whitespring Mall (Raider / Grahm Vendor)"),

    # --- MELEE - FIST WEAPONS ---
    ("Plan: Bear Arm", "MELEE - FIST WEAPONS", ("Bear Arm",), "Project Paradise Event / Mutated Party Packs"),
    ("Plan: Boxing Glove", "MELEE - FIST WEAPONS", ("Boxing Glove",), "Events / World Plan Spawns"),
    ("Plan: Death Tambo", "MELEE - FIST WEAPONS", ("Death Tambo",), "Whitespring Mall (Raider / Responder Vendor)"),
    ("Plan: Deathclaw Gauntlet", "MELEE - FIST WEAPONS", ("Deathclaw Gauntlet",), "Ash Heap / Mutated Party Packs / Safes"),
    ("Plan: Drill Fist", "MELEE - FIST WEAPONS", ("Drill Fist",), "Gleaming Depths Raid"),
    ("Plan: Face Breaker", "MELEE - FIST WEAPONS", ("Face Breaker",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Gauntlet", "MELEE - FIST WEAPONS", ("Gauntlet",), "Samuel (Foundation) / Minerva (Gold Bullion)"),
    ("Plan: Knuckles", "MELEE - FIST WEAPONS", ("Knuckles",), "NPC Vendors / Events"),
    ("Plan: Meat Hook", "MELEE - FIST WEAPONS", ("Meat Hook",), "NPC Vendors / Events"),
    ("Plan: Mole Miner Gauntlet", "MELEE - FIST WEAPONS", ("Mole Miner Gauntlet",), "Mole Miners (Very Common Drop)"),
    ("Plan: Power Fist", "MELEE - FIST WEAPONS", ("Power Fist",), "Whitespring Mall (BoS / Watoga Vendor)"),
    ("Plan: Unstoppable Monster", "MELEE - FIST WEAPONS", ("Unstoppable Monster",), "Daily Ops / Minerva (Gold Bullion)"),

    # --- MELEE - BLADED WEAPONS ---
    ("Plan: Assaultron Blade", "MELEE - BLADED WEAPONS", ("Assaultron Blade",), "NPC Vendors (Whitespring / Watoga)"),
    ("Plan: Auto Axe", "MELEE - BLADED WEAPONS", ("Auto Axe",), "Giuseppe (Whitespring Refuge - Stamps)"),
    ("Plan: Bowie Knife", "MELEE - BLADED WEAPONS", ("Bowie Knife",), "NPC Vendors / World Spawns"),
    ("Plan: Chinese Officer Sword", "MELEE - BLADED WEAPONS", ("Chinese Officer Sword",), "NPC Vendors / World Spawns"),
    ("Plan: Combat Knife", "MELEE - BLADED WEAPONS", ("Combat Knife",), "NPC Vendors / World Spawns"),
    ("Plan: Cultist Blade", "MELEE - BLADED WEAPONS", ("Cultist Blade",), "NPC Vendors / World Spawns"),
    ("Plan: Cultist Dagger", "MELEE - BLADED WEAPONS", ("Cultist Dagger",), "NPC Vendors / World Spawns"),
    ("Plan: Guitar Sword", "MELEE - BLADED WEAPONS", ("Guitar Sword",), "NPC Vendors (Whitespring / Responder)"),
    ("Plan: Hatchet", "MELEE - BLADED WEAPONS", ("Hatchet",), "NPC Vendors / Events"),
    ("Plan: Machete", "MELEE - BLADED WEAPONS", ("Machete",), "NPC Vendors / Events"),
    ("Plan: Mr. Handy Buzz Blade", "MELEE - BLADED WEAPONS", ("Mr. Handy Buzz Blade",), "Events / World Spawns (Common)"),
    ("Plan: Multi-Purpose Axe", "MELEE - BLADED WEAPONS", ("Multi-Purpose Axe",), "NPC Vendors / World Spawns"),
    ("Plan: Pickaxe", "MELEE - BLADED WEAPONS", ("Pickaxe",), "NPC Vendors / World Spawns"),
    ("Plan: Pitchfork", "MELEE - BLADED WEAPONS", ("Pitchfork",), "NPC Vendors / World Spawns"),
    ("Plan: Plasma Cutter", "MELEE - BLADED WEAPONS", ("Plasma Cutter",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Pole Hook", "MELEE - BLADED WEAPONS", ("Pole Hook",), "NPC Vendors / Events"),
    ("Plan: Revolutionary Sword", "MELEE - BLADED WEAPONS", ("Revolutionary Sword",), "Whitespring Mall (Black Powder Vendor)"),
    ("Plan: Ripper", "MELEE - BLADED WEAPONS", ("Ripper",), "Whitespring Mall (BoS / Raider Vendor)"),
    ("Plan: Shishkebab", "MELEE - BLADED WEAPONS", ("Shishkebab",), "Whitespring Mall (BoS / Raider Vendor)"),
    ("Plan: Shovel", "MELEE - BLADED WEAPONS", ("Shovel",), "NPC Vendors / World Spawns"),
    ("Plan: Sickle", "MELEE - BLADED WEAPONS", ("Sickle",), "NPC Vendors / World Spawns"),
    ("Plan: Ski Sword", "MELEE - BLADED WEAPONS", ("Ski Sword",), "Whitespring Mall (Raider / Pleasant Valley Vendor)"),
    ("Plan: Spear", "MELEE - BLADED WEAPONS", ("Spear",), "NPC Vendors / World Spawns"),
    ("Plan: Switchblade", "MELEE - BLADED WEAPONS", ("Switchblade",), "NPC Vendors / World Spawns"),
    ("Plan: War Glaive", "MELEE - BLADED WEAPONS", ("War Glaive",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Cauterizer", "MELEE - BLADED WEAPONS", ("Cauterizer",), "Gleaming Depths Raid"),
    ("Plan: Venomous Fang", "MELEE - BLADED WEAPONS", ("Venomous Fang",), "Gleaming Depths Raid"),
]

armorPlanCatalog: list[tuple[str, str, tuple[str, ...], str]] = [
    # --- ARMOR - LIGHT ---
    ("Plan: Light Combat Arms", "ARMOR - LIGHT", ("Combat Armor Left Arm", "Combat Armor Right Arm"), "NPC Vendors (Grafton / Whitespring)"),
    ("Plan: Light Combat Legs", "ARMOR - LIGHT", ("Combat Armor Left Leg", "Combat Armor Right Leg"), "NPC Vendors (Grafton / Whitespring)"),
    ("Plan: Light Combat Torso", "ARMOR - LIGHT", ("Combat Armor Chest Piece",), "NPC Vendors (Grafton / Whitespring)"),
    ("Plan: Light Leather Arms", "ARMOR - LIGHT", ("Leather Left Arm", "Leather Right Arm"), "Forest Events / Responder Vendors"),
    ("Plan: Light Leather Legs", "ARMOR - LIGHT", ("Leather Left Leg", "Leather Right Leg"), "Forest Events / Responder Vendors"),
    ("Plan: Light Leather Torso", "ARMOR - LIGHT", ("Leather Chest Piece",), "Forest Events / Responder Vendors"),
    ("Plan: Light Metal Arms", "ARMOR - LIGHT", ("Metal Left Arm", "Metal Right Arm"), "NPC Vendors / Treasure Maps"),
    ("Plan: Light Metal Legs", "ARMOR - LIGHT", ("Metal Left Leg", "Metal Right Leg"), "NPC Vendors / Treasure Maps"),
    ("Plan: Light Metal Torso", "ARMOR - LIGHT", ("Metal Chest Piece",), "NPC Vendors / Treasure Maps"),
    ("Plan: Light Raider Arms", "ARMOR - LIGHT", ("Raider Left Arm", "Raider Right Arm"), "Savage Divide Events / Treasure Maps"),
    ("Plan: Light Raider Legs", "ARMOR - LIGHT", ("Raider Left Leg", "Raider Right Leg"), "Savage Divide Events / Treasure Maps"),
    ("Plan: Light Raider Torso", "ARMOR - LIGHT", ("Raider Chest Piece",), "Savage Divide Events / Treasure Maps"),
    ("Plan: Light Robot Arms", "ARMOR - LIGHT", ("Robot Left Arm", "Robot Right Arm"), "Treasure Maps / World Plan Spawns"),
    ("Plan: Light Robot Legs", "ARMOR - LIGHT", ("Robot Left Leg", "Robot Right Leg"), "Treasure Maps / World Plan Spawns"),
    ("Plan: Light Robot Torso", "ARMOR - LIGHT", ("Robot Chest Piece",), "Treasure Maps / World Plan Spawns"),
    ("Plan: Covert Scout Armor Chest Piece", "ARMOR - LIGHT", ("Covert Scout Armor Chest Piece",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Covert Scout Armor Left Arm", "ARMOR - LIGHT", ("Covert Scout Armor Left Arm",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Covert Scout Armor Right Arm", "ARMOR - LIGHT", ("Covert Scout Armor Right Arm",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Covert Scout Armor Left Leg", "ARMOR - LIGHT", ("Covert Scout Armor Left Leg",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Covert Scout Armor Right Leg", "ARMOR - LIGHT", ("Covert Scout Armor Right Leg",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Solar Armor Chest Piece", "ARMOR - LIGHT", ("Solar Armor Chest Piece",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Solar Armor Left Arm", "ARMOR - LIGHT", ("Solar Armor Left Arm",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Solar Armor Right Arm", "ARMOR - LIGHT", ("Solar Armor Right Arm",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Solar Armor Left Leg", "ARMOR - LIGHT", ("Solar Armor Left Leg",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Solar Armor Right Leg", "ARMOR - LIGHT", ("Solar Armor Right Leg",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Thorn Armor Chest Piece", "ARMOR - LIGHT", ("Thorn Armor Chest Piece",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Thorn Armor Left Arm", "ARMOR - LIGHT", ("Thorn Armor Left Arm",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Thorn Armor Right Arm", "ARMOR - LIGHT", ("Thorn Armor Right Arm",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Thorn Armor Left Leg", "ARMOR - LIGHT", ("Thorn Armor Left Leg",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Thorn Armor Right Leg", "ARMOR - LIGHT", ("Thorn Armor Right Leg",), "Regs (Vault 79) / Minerva (Gold Bullion)"),

    # --- ARMOR - MEDIUM ---
    ("Plan: Sturdy Combat Arms", "ARMOR - MEDIUM", ("Sturdy Combat Armor Left Arm", "Sturdy Combat Armor Right Arm"), "NPC Vendors (Whitespring / Watoga)"),
    ("Plan: Sturdy Combat Legs", "ARMOR - MEDIUM", ("Sturdy Combat Armor Left Leg", "Sturdy Combat Armor Right Leg"), "NPC Vendors (Whitespring / Watoga)"),
    ("Plan: Sturdy Combat Torso", "ARMOR - MEDIUM", ("Sturdy Combat Armor Chest Piece",), "NPC Vendors (Whitespring / Watoga)"),
    ("Plan: Sturdy Leather Arms", "ARMOR - MEDIUM", ("Sturdy Leather Left Arm", "Sturdy Leather Right Arm"), "NPC Vendors / Treasure Maps"),
    ("Plan: Sturdy Leather Legs", "ARMOR - MEDIUM", ("Sturdy Leather Left Leg", "Sturdy Leather Right Leg"), "NPC Vendors / Treasure Maps"),
    ("Plan: Sturdy Leather Torso", "ARMOR - MEDIUM", ("Sturdy Leather Chest Piece",), "NPC Vendors / Treasure Maps"),
    ("Plan: Sturdy Metal Arms", "ARMOR - MEDIUM", ("Sturdy Metal Left Arm", "Sturdy Metal Right Arm"), "NPC Vendors / Treasure Maps"),
    ("Plan: Sturdy Metal Legs", "ARMOR - MEDIUM", ("Sturdy Metal Left Leg", "Sturdy Metal Right Leg"), "NPC Vendors / Treasure Maps"),
    ("Plan: Sturdy Metal Torso", "ARMOR - MEDIUM", ("Sturdy Metal Chest Piece",), "NPC Vendors / Treasure Maps"),
    ("Plan: Sturdy Raider Arms", "ARMOR - MEDIUM", ("Sturdy Raider Left Arm", "Sturdy Raider Right Arm"), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Sturdy Raider Legs", "ARMOR - MEDIUM", ("Sturdy Raider Left Leg", "Sturdy Raider Right Leg"), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Sturdy Raider Torso", "ARMOR - MEDIUM", ("Sturdy Raider Chest Piece",), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Sturdy Robot Arms", "ARMOR - MEDIUM", ("Sturdy Robot Left Arm", "Sturdy Robot Right Arm"), "Events / World Plan Spawns"),
    ("Plan: Sturdy Robot Legs", "ARMOR - MEDIUM", ("Sturdy Robot Left Leg", "Sturdy Robot Right Leg"), "Events / World Plan Spawns"),
    ("Plan: Sturdy Robot Torso", "ARMOR - MEDIUM", ("Sturdy Robot Chest Piece",), "Events / World Plan Spawns"),
    ("Plan: Trapper Arms", "ARMOR - MEDIUM", ("Trapper Left Arm", "Trapper Right Arm"), "World Plan Spawns / Events"),
    ("Plan: Trapper Legs", "ARMOR - MEDIUM", ("Trapper Left Leg", "Trapper Right Leg"), "World Plan Spawns / Events"),
    ("Plan: Trapper Torso", "ARMOR - MEDIUM", ("Trapper Chest Piece",), "World Plan Spawns / Events"),
    ("Plan: Marine Arms", "ARMOR - MEDIUM", ("Marine Armor Left Arm", "Marine Armor Right Arm"), "Cranberry Bog World Spawns / Vendors"),
    ("Plan: Marine Legs", "ARMOR - MEDIUM", ("Marine Armor Left Leg", "Marine Armor Right Leg"), "Cranberry Bog World Spawns / Vendors"),
    ("Plan: Marine Torso", "ARMOR - MEDIUM", ("Marine Armor Chest Piece",), "Cranberry Bog World Spawns / Vendors"),
    ("Plan: Arctic Marine Torso", "ARMOR - MEDIUM", ("Arctic Marine Armor Chest Piece",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Arctic Marine Left Arm", "ARMOR - MEDIUM", ("Arctic Marine Armor Left Arm",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Arctic Marine Right Arm", "ARMOR - MEDIUM", ("Arctic Marine Armor Right Arm",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Arctic Marine Left Leg", "ARMOR - MEDIUM", ("Arctic Marine Armor Left Leg",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Arctic Marine Right Leg", "ARMOR - MEDIUM", ("Arctic Marine Armor Right Leg",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Civil Engineer Armor Chest Piece", "ARMOR - MEDIUM", ("Civil Engineer Armor Chest Piece",), "Atlantic City Main Questline (Rose Room)"),
    ("Plan: Civil Engineer Armor Left Arm", "ARMOR - MEDIUM", ("Civil Engineer Armor Left Arm",), "Atlantic City Main Questline (Rose Room)"),
    ("Plan: Civil Engineer Armor Right Arm", "ARMOR - MEDIUM", ("Civil Engineer Armor Right Arm",), "Atlantic City Main Questline (Rose Room)"),
    ("Plan: Civil Engineer Armor Left Leg", "ARMOR - MEDIUM", ("Civil Engineer Armor Left Leg",), "Atlantic City Main Questline (Rose Room)"),
    ("Plan: Civil Engineer Armor Right Leg", "ARMOR - MEDIUM", ("Civil Engineer Armor Right Leg",), "Atlantic City Main Questline (Rose Room)"),

    # --- ARMOR - HEAVY ---
    ("Plan: Heavy Combat Arms", "ARMOR - HEAVY", ("Heavy Combat Armor Left Arm", "Heavy Combat Armor Right Arm"), "Whitespring Mall (BoS / Watoga Vendor)"),
    ("Plan: Heavy Combat Legs", "ARMOR - HEAVY", ("Heavy Combat Armor Left Leg", "Heavy Combat Armor Right Leg"), "Whitespring Mall (BoS / Watoga Vendor)"),
    ("Plan: Heavy Combat Torso", "ARMOR - HEAVY", ("Heavy Combat Armor Chest Piece",), "Whitespring Mall (BoS / Watoga Vendor)"),
    ("Plan: Heavy Leather Arms", "ARMOR - HEAVY", ("Heavy Leather Left Arm", "Heavy Leather Right Arm"), "Whitespring Mall (Raider / Responder Vendor)"),
    ("Plan: Heavy Leather Legs", "ARMOR - HEAVY", ("Heavy Leather Left Leg", "Heavy Leather Right Leg"), "Whitespring Mall (Raider / Responder Vendor)"),
    ("Plan: Heavy Leather Torso", "ARMOR - HEAVY", ("Heavy Leather Chest Piece",), "Whitespring Mall (Raider / Responder Vendor)"),
    ("Plan: Heavy Metal Arms", "ARMOR - HEAVY", ("Heavy Metal Left Arm", "Heavy Metal Right Arm"), "Treasure Maps / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Metal Legs", "ARMOR - HEAVY", ("Heavy Metal Left Leg", "Heavy Metal Right Leg"), "Treasure Maps / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Metal Torso", "ARMOR - HEAVY", ("Heavy Metal Chest Piece",), "Treasure Maps / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Raider Arms", "ARMOR - HEAVY", ("Heavy Raider Left Arm", "Heavy Raider Right Arm"), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Raider Legs", "ARMOR - HEAVY", ("Heavy Raider Left Leg", "Heavy Raider Right Leg"), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Raider Torso", "ARMOR - HEAVY", ("Heavy Raider Chest Piece",), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Robot Arms", "ARMOR - HEAVY", ("Heavy Robot Left Arm", "Heavy Robot Right Arm"), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Robot Legs", "ARMOR - HEAVY", ("Heavy Robot Left Leg", "Heavy Robot Right Leg"), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Heavy Robot Torso", "ARMOR - HEAVY", ("Heavy Robot Chest Piece",), "Events / Holiday Gifts / Mutated Packs"),
    ("Plan: Botsmith Chest Piece", "ARMOR - HEAVY", ("Botsmith Chest Piece",), "Test Your Metal Event"),
    ("Plan: Botsmith Left Arm", "ARMOR - HEAVY", ("Botsmith Left Arm",), "Test Your Metal Event"),
    ("Plan: Botsmith Right Arm", "ARMOR - HEAVY", ("Botsmith Right Arm",), "Test Your Metal Event"),
    ("Plan: Botsmith Left Leg", "ARMOR - HEAVY", ("Botsmith Left Leg",), "Test Your Metal Event"),
    ("Plan: Botsmith Right Leg", "ARMOR - HEAVY", ("Botsmith Right Leg",), "Test Your Metal Event"),
    ("Plan: Brotherhood Recon Chest Piece", "ARMOR - HEAVY", ("Brotherhood Recon Chest Piece",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Brotherhood Recon Left Arm", "ARMOR - HEAVY", ("Brotherhood Recon Left Arm",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Brotherhood Recon Right Arm", "ARMOR - HEAVY", ("Brotherhood Recon Right Arm",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Brotherhood Recon Left Leg", "ARMOR - HEAVY", ("Brotherhood Recon Left Leg",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Brotherhood Recon Right Leg", "ARMOR - HEAVY", ("Brotherhood Recon Right Leg",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Secret Service Chest Piece", "ARMOR - HEAVY", ("Secret Service Chest Piece",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Secret Service Left Arm", "ARMOR - HEAVY", ("Secret Service Left Arm",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Secret Service Right Arm", "ARMOR - HEAVY", ("Secret Service Right Arm",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Secret Service Left Leg", "ARMOR - HEAVY", ("Secret Service Left Leg",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Secret Service Right Leg", "ARMOR - HEAVY", ("Secret Service Right Leg",), "Regs (Vault 79) / Minerva (Gold Bullion)"),

    # --- HELMETS ---
    ("Plan: Arctic Marine Armor Helmet", "HELMETS", ("Arctic Marine Armor Helmet",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Brotherhood Recon Helmet", "HELMETS", ("Brotherhood Recon Helmet",), "Daily Ops / Minerva (Gold Bullion)"),
    ("Plan: Civil Engineer Armor Helmet", "HELMETS", ("Civil Engineer Armor Helmet",), "Atlantic City Main Questline (Rose Room)"),
    ("Plan: Marine Armor Helmet", "HELMETS", ("Marine Armor Helmet",), "Treasure Hunter Mole Miner Pails"),
    ("Plan: Marine Tactical Helmet", "HELMETS", ("Marine Tactical Helmet",), "Cranberry Bog World Spawns"),
    ("Plan: Secret Service Helmet", "HELMETS", ("Secret Service Helmet",), "Regs (Vault 79) / Minerva (Gold Bullion)"),

    # --- UNDERARMOR ---
    ("Plan: BOS Knight Uniform", "UNDERARMOR", ("BOS Knight Suit", "BOS Knight Uniform"), "Cranberry Bog World Spawns / BoS Vendor"),
    ("Plan: BOS Officer Uniform", "UNDERARMOR", ("BOS Officer Suit", "BOS Officer Uniform"), "Cranberry Bog World Spawns / BoS Vendor"),
    ("Plan: BOS Soldier Uniform", "UNDERARMOR", ("BOS Soldier Suit", "BOS Soldier Uniform"), "Cranberry Bog World Spawns / BoS Vendor"),
    ("Plan: Marine Wetsuit", "UNDERARMOR", ("Marine Wetsuit",), "Cranberry Bog World Spawns"),
    ("Plan: Secret Service Underarmor", "UNDERARMOR", ("Secret Service Underarmor",), "Regs (Vault 79) / Minerva (Gold Bullion)"),
    ("Plan: Harness", "UNDERARMOR", ("Harness",), "Raider Vendors (Whitespring / Pleasant Valley)"),
    ("Plan: Long Johns", "UNDERARMOR", ("Long Johns",), "Raider Vendors (Whitespring / Pleasant Valley)"),
    ("Plan: Raider Leathers", "UNDERARMOR", ("Raider Leathers",), "Raider Vendors (Whitespring / Pleasant Valley)"),
    ("Plan: Road Leathers", "UNDERARMOR", ("Road Leathers",), "Raider Vendors (Whitespring / Pleasant Valley)"),
    ("Plan: Flannel Shirt and Jeans", "UNDERARMOR", ("Flannel Shirt and Jeans",), "Responder Vendors (Whitespring / Grafton)"),
    ("Plan: Undershirt & Jeans", "UNDERARMOR", ("Undershirt & Jeans",), "Responder Vendors (Whitespring / Grafton)"),
]


def _loadMinervaPlanLookup() -> dict[str, str]:
    """Maps normalized Plan names to concise Minerva List & Bullion tags from data/minerva_lists.json."""
    if not minervaListsPath.exists():
        return {}
    try:
        raw = json.loads(minervaListsPath.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

    listsMap = raw.get("lists") if isinstance(raw, dict) else None
    if not isinstance(listsMap, dict):
        return {}

    tempByPlan: dict[str, dict] = {}
    for listNumStr, items in listsMap.items():
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            pName = str(item.get("name") or "").strip()
            if not pName:
                continue
            key = normalizeCraftName(pName)
            entry = tempByPlan.setdefault(
                key,
                {"lists": [], "price": item.get("minerva_price") or item.get("base_price")},
            )
            if str(listNumStr) not in entry["lists"]:
                entry["lists"].append(str(listNumStr))

    out: dict[str, str] = {}
    for key, info in tempByPlan.items():
        listTag = ", ".join(f"#{n}" for n in info["lists"][:2])
        priceVal = info.get("price")
        if priceVal:
            out[key] = f"Minerva List {listTag} ({int(priceVal):,} Bullion)"
        else:
            out[key] = f"Minerva List {listTag}"
    return out


def analyzePlanGap(planKind: str, workbenchRecipes: dict | None) -> dict:
    """
    Compares captured `workbench_recipes` against either the curated Weapon or Armor plan catalog.

    Returns:
      {
        "hasWorkbenchData": bool,
        "scannedCategories": list[str],
        "unscannedCategories": list[str],
        "knownCount": int,
        "missingPlans": list[dict],   # Only from SCANNED categories (zero false positives!)
        "capturedAtUTC": str,
      }
    """
    catalog = weaponPlanCatalog if planKind == "weapon" else armorPlanCatalog
    expectedCats: list[str] = []
    for _, catName, _, _ in catalog:
        if catName not in expectedCats:
            expectedCats.append(catName)

    if not isinstance(workbenchRecipes, dict) or not isinstance(workbenchRecipes.get("categories"), dict):
        return {
            "hasWorkbenchData": False,
            "scannedCategories": [],
            "unscannedCategories": expectedCats,
            "knownCount": 0,
            "missingPlans": [],
            "capturedAtUTC": "",
        }

    wbCatsRaw: dict[str, list[str]] = workbenchRecipes.get("categories") or {}
    wbCatsUpper = {str(k).strip().upper(): v for k, v in wbCatsRaw.items() if isinstance(v, list)}

    scannedExpected = [c for c in expectedCats if c.upper() in wbCatsUpper]
    unscannedExpected = [c for c in expectedCats if c.upper() not in wbCatsUpper]

    if not scannedExpected:
        return {
            "hasWorkbenchData": False,
            "scannedCategories": [],
            "unscannedCategories": expectedCats,
            "knownCount": 0,
            "missingPlans": [],
            "capturedAtUTC": str(workbenchRecipes.get("captured_at_utc") or ""),
        }

    # Build a normalized set of every known craftable across all captured categories
    # (cross-category lookup prevents false misses if Bethesda moves unique items into UNIQUE - *)
    allKnownNorm: set[str] = set()
    for items in wbCatsUpper.values():
        for itemName in items:
            normStr = normalizeCraftName(itemName)
            if normStr:
                allKnownNorm.add(normStr)

    minervaLookup = _loadMinervaPlanLookup()
    knownCount = 0
    missingPlans: list[dict] = []

    for planName, wbCat, matchTargets, sourceHint in catalog:
        if wbCat.upper() not in wbCatsUpper:
            # Never mark plans from an unscanned workbench category as "missing"
            continue

        isKnown = any(normalizeCraftName(t) in allKnownNorm for t in matchTargets)
        if isKnown:
            knownCount += 1
        else:
            minervaTag = minervaLookup.get(normalizeCraftName(planName), "")
            missingPlans.append(
                {
                    "plan_name": planName,
                    "workbench_category": wbCat,
                    "source": minervaTag if minervaTag else sourceHint,
                    "wiki_url": _buildWikiURL(planName),
                }
            )

    return {
        "hasWorkbenchData": True,
        "scannedCategories": scannedExpected,
        "unscannedCategories": unscannedExpected,
        "knownCount": knownCount,
        "missingPlans": missingPlans,
        "capturedAtUTC": str(workbenchRecipes.get("captured_at_utc") or ""),
    }
