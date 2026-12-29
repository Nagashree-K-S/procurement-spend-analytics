"""Hand-written reference data for the generator. Every name here is made up."""

from __future__ import annotations

from typing import NamedTuple


class ItemFamily(NamedTuple):
    name: str
    variants: tuple[str, ...]
    unit: str
    base_price: float  # rupees, for the first variant; later variants cost more
    typical_quantity: int


# category code -> (name, GST percent, normal lead time in days)
CATEGORIES: dict[str, tuple[str, int, int]] = {
    "RAW": ("Raw Materials", 18, 18),
    "ELE": ("Electrical", 18, 14),
    "MEC": ("Mechanical Spares", 18, 21),
    "PKG": ("Packaging", 12, 10),
    "SAF": ("Safety Equipment", 12, 9),
    "OFF": ("Office Supplies", 12, 6),
    "ITE": ("IT Equipment", 18, 16),
    "CHE": ("Chemicals", 18, 12),
}

ITEM_FAMILIES: dict[str, list[ItemFamily]] = {
    "RAW": [
        ItemFamily("MS Plate", ("6 mm", "10 mm", "16 mm"), "KG", 62, 2400),
        ItemFamily("SS 304 Sheet", ("1.5 mm", "2 mm", "3 mm"), "KG", 235, 700),
        ItemFamily("Aluminium Bar", ("20 mm", "32 mm", "50 mm"), "KG", 268, 450),
        ItemFamily("MS Round Bar", ("12 mm", "25 mm", "40 mm"), "KG", 58, 1800),
        ItemFamily("Copper Strip", ("3 mm", "5 mm"), "KG", 790, 140),
        ItemFamily("GI Pipe", ("1 inch", "2 inch", "3 inch"), "MTR", 210, 350),
        ItemFamily("Brass Rod", ("10 mm", "16 mm"), "KG", 560, 160),
        ItemFamily("Rubber Sheet", ("3 mm", "6 mm"), "KG", 145, 200),
    ],
    "ELE": [
        ItemFamily("Copper Cable 3 Core", ("1.5 sqmm", "2.5 sqmm", "4 sqmm"), "MTR", 78, 500),
        ItemFamily("MCB", ("16 A", "32 A", "63 A"), "NOS", 265, 40),
        ItemFamily("LED High Bay Light", ("100 W", "150 W"), "NOS", 2350, 18),
        ItemFamily("Contactor", ("18 A", "40 A", "80 A"), "NOS", 1450, 12),
        ItemFamily("Induction Motor", ("2 HP", "5 HP", "10 HP"), "NOS", 9800, 3),
        ItemFamily("Variable Frequency Drive", ("5 HP", "10 HP"), "NOS", 21500, 2),
        ItemFamily("Cable Tray", ("100 mm", "200 mm"), "MTR", 310, 80),
        ItemFamily("Proximity Sensor", ("8 mm", "12 mm", "18 mm"), "NOS", 640, 25),
    ],
    "MEC": [
        ItemFamily("Ball Bearing", ("6204", "6206", "6308"), "NOS", 240, 45),
        ItemFamily("V Belt", ("B52", "B68", "C96"), "NOS", 330, 30),
        ItemFamily("Hydraulic Hose", ("1/2 inch", "3/4 inch"), "MTR", 460, 40),
        ItemFamily("Gearbox", ("20:1", "40:1", "60:1"), "NOS", 18500, 2),
        ItemFamily("Centrifugal Pump", ("3 HP", "7.5 HP"), "NOS", 26800, 2),
        ItemFamily("Pneumatic Cylinder", ("50 mm", "80 mm", "100 mm"), "NOS", 3150, 8),
        ItemFamily("Mechanical Seal", ("25 mm", "35 mm"), "NOS", 1980, 10),
        ItemFamily("Conveyor Roller", ("400 mm", "600 mm"), "NOS", 870, 40),
        ItemFamily("Solenoid Valve", ("1/4 inch", "1/2 inch", "1 inch"), "NOS", 1240, 14),
    ],
    "PKG": [
        ItemFamily("Corrugated Box", ("5 ply S", "5 ply M", "7 ply L"), "NOS", 28, 3200),
        ItemFamily("Stretch Film", ("23 micron", "30 micron"), "KG", 158, 260),
        ItemFamily("BOPP Tape", ("48 mm", "72 mm"), "ROLL", 42, 600),
        ItemFamily("Wooden Pallet", ("1000x1200", "1200x1200"), "NOS", 940, 110),
        ItemFamily("PET Strap", ("12 mm", "16 mm"), "KG", 132, 220),
        ItemFamily("Bubble Wrap", ("10 mm", "20 mm"), "ROLL", 780, 45),
        ItemFamily("Printed Label", ("50x75", "100x150"), "ROLL", 365, 90),
        ItemFamily("Desiccant Pack", ("50 g", "100 g"), "NOS", 9, 2500),
    ],
    "SAF": [
        ItemFamily("Safety Helmet", ("Ratchet", "Vented"), "NOS", 215, 70),
        ItemFamily("Nitrile Gloves", ("M", "L", "XL"), "PAIR", 62, 400),
        ItemFamily("Safety Shoes", ("Size 7", "Size 8", "Size 9"), "PAIR", 890, 45),
        ItemFamily("Safety Goggles", ("Clear", "Anti Fog"), "NOS", 98, 120),
        ItemFamily("Full Body Harness", ("Single Lanyard", "Double Lanyard"), "NOS", 1680, 15),
        ItemFamily("Fire Extinguisher", ("ABC 4 kg", "ABC 6 kg", "CO2 4.5 kg"), "NOS", 1750, 14),
        ItemFamily("Ear Muff", ("NRR 25", "NRR 31"), "NOS", 420, 40),
        ItemFamily("Reflective Jacket", ("Green", "Orange"), "NOS", 145, 90),
    ],
    "OFF": [
        ItemFamily("Copier Paper", ("A4 75 gsm", "A3 75 gsm"), "REAM", 255, 90),
        ItemFamily("Laser Toner", ("Black", "Colour"), "NOS", 3400, 6),
        ItemFamily("Office Chair", ("Mid Back", "High Back"), "NOS", 4600, 7),
        ItemFamily("Box File", ("Standard", "Heavy Duty"), "NOS", 68, 100),
        ItemFamily("Whiteboard", ("3x4 ft", "4x6 ft"), "NOS", 2150, 4),
        ItemFamily("Steel Cupboard", ("2 Door", "4 Door"), "NOS", 9400, 3),
        ItemFamily("Housekeeping Kit", ("Basic", "Full"), "NOS", 1150, 16),
    ],
    "ITE": [
        ItemFamily("Laptop", ("14 inch i5", "15 inch i7"), "NOS", 56500, 5),
        ItemFamily("Desktop PC", ("i3", "i5"), "NOS", 38200, 5),
        ItemFamily("Monitor", ("22 inch", "24 inch", "27 inch"), "NOS", 8900, 9),
        ItemFamily("Network Switch", ("24 Port", "48 Port"), "NOS", 27500, 2),
        ItemFamily("UPS", ("1 kVA", "3 kVA", "10 kVA"), "NOS", 7600, 4),
        ItemFamily("Barcode Scanner", ("Wired", "Wireless"), "NOS", 4950, 8),
        ItemFamily("Label Printer", ("Desktop", "Industrial"), "NOS", 14800, 3),
        ItemFamily("CCTV Camera", ("Dome", "Bullet"), "NOS", 3250, 12),
    ],
    "CHE": [
        ItemFamily("Hydraulic Oil", ("ISO 46", "ISO 68"), "LTR", 168, 420),
        ItemFamily("Cutting Oil", ("Soluble", "Neat"), "LTR", 192, 300),
        ItemFamily("Lithium Grease", ("NLGI 2", "NLGI 3"), "KG", 285, 90),
        ItemFamily("Welding Electrode", ("2.5 mm", "3.15 mm", "4 mm"), "KG", 118, 260),
        ItemFamily("Epoxy Paint", ("Grey", "Green"), "LTR", 410, 120),
        ItemFamily("Thinner", ("General", "Epoxy"), "LTR", 122, 150),
        ItemFamily("Degreaser", ("Water Based", "Solvent"), "LTR", 176, 130),
        ItemFamily("Argon Gas", ("7 cum", "10 cum"), "CYL", 980, 24),
    ],
}

# department code, name, site, share of requests, {category: weight}
DEPARTMENTS: list[tuple[str, str, str, float, dict[str, float]]] = [
    ("PRD-BLR", "Production", "Bengaluru", 0.22, {"RAW": 7, "CHE": 2, "MEC": 1}),
    ("PRD-HSR", "Production", "Hosur", 0.17, {"RAW": 7, "CHE": 2, "ELE": 1}),
    ("MNT-BLR", "Maintenance", "Bengaluru", 0.14, {"MEC": 5, "ELE": 4, "CHE": 1}),
    ("MNT-HSR", "Maintenance", "Hosur", 0.13, {"MEC": 5, "ELE": 4, "CHE": 1}),
    ("LOG-MYS", "Logistics", "Mysuru", 0.12, {"PKG": 9, "SAF": 1}),
    ("SAF-BLR", "Safety", "Bengaluru", 0.06, {"SAF": 9, "ELE": 1}),
    ("SAF-HSR", "Safety", "Hosur", 0.04, {"SAF": 9, "ELE": 1}),
    ("ADM-BLR", "Administration", "Bengaluru", 0.06, {"OFF": 9, "ITE": 1}),
    ("ITS-BLR", "IT Services", "Bengaluru", 0.06, {"ITE": 9, "ELE": 1}),
]

# Invented words, so no real company is described as late or expensive.
VENDOR_FIRST = (
    "Zenvika Orbinex Talvori Nirvexa Quorvia Kelvanta Marutexa Suvarnix Pranivo Dhruvaxa "
    "Brivonta Calyndra Fenoriq Girinova Halvenix Ishtavo Jovantis Kritonex Lumiraq Mivantor "
    "Navrexa Oltavia Pelunor Rivontek Sarvexon Tarunova Ulvanix Vyomatra Wexalin Yantrova "
    "Zirconet Adhvexa Bhumitra Chitranox Devoryn Ekavanta Frelonix Gavintra Hemoriva Indravex "
    "Jalvonta Keshoriq Lokavent Mandriva Neelovex Omkarita Pavonix Rudraxel Shilponta Trivexa "
    "Udyomax Varunexa Yashtivo Zorvika Ashvineo Belquora "
).split()
VENDOR_LAST = {
    "RAW": ("Metals", "Steel Traders", "Alloys"),
    "ELE": ("Electricals", "Power Controls", "Switchgear"),
    "MEC": ("Engineering", "Industrial Spares", "Bearings"),
    "PKG": ("Packaging", "Packwell", "Polymers"),
    "SAF": ("Safety Products", "Protective Gear", "Safety Solutions"),
    "OFF": ("Office Mart", "Stationers", "Furniture"),
    "ITE": ("Infotech", "Systems", "Computers"),
    "CHE": ("Chemicals", "Lubricants", "Industrial Gases"),
}
CITIES = ("Bengaluru", "Hosur", "Mysuru", "Chennai", "Coimbatore", "Pune", "Hyderabad", "Mumbai")
