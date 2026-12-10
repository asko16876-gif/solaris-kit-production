"""
Demo data for ``python manage.py seed_warehouse`` (owner: Architect).

``RAW_MATERIAL_NAMES`` is the canonical list from docs/INTEGRATION_CONTRACTS.md, section 11.1.
``seed_production`` builds its recipes from exactly these names, so they must not be renamed.
Units are the codes of ``RawMaterial.Unit`` (kg, g, l, pcs).
"""
from decimal import Decimal

SUPPLIERS = (
    {
        "name": "ChemPharma GmbH",
        "country": "Германия",
        "phone": "+49 30 5550 1201",
        "email": "sales@chempharma.example",
    },
    {
        "name": "BioVita Ingredients Co.",
        "country": "Китай",
        "phone": "+86 21 5550 7788",
        "email": "export@biovita.example",
    },
    {
        "name": "Mineral Pro Ltd",
        "country": "Турция",
        "phone": "+90 212 555 0134",
        "email": "orders@mineralpro.example",
    },
    {
        "name": "Nordic Omega AS",
        "country": "Норвегия",
        "phone": "+47 22 55 01 45",
        "email": "info@nordicomega.example",
    },
    {
        "name": "Tashkent Pharm Supply",
        "country": "Узбекистан",
        "phone": "+998 71 555 01 99",
        "email": "zakaz@tps.example",
    },
)

# name, unit, supplier, quantity received, minimum stock, price in USD per unit,
# days until expiry (counted from today).
# Materials 3, 7 and 12 are deliberately below their minimum ("Заканчивается");
# materials 4, 5 and 9 expire within 30 days ("Истекает срок годности").
# Every material keeps enough stock (>= 100 units, bottles >= 5000) for the demo batches.
RAW_MATERIALS = (
    {"name": "Аскорбиновая кислота (витамин C)", "unit": "kg", "supplier": "ChemPharma GmbH",
     "quantity": Decimal("500"), "min": Decimal("100"), "price": Decimal("6.5000"), "expiry_days": 540},
    {"name": "Холекальциферол (витамин D3)", "unit": "g", "supplier": "BioVita Ingredients Co.",
     "quantity": Decimal("800"), "min": Decimal("200"), "price": Decimal("18.5000"), "expiry_days": 400},
    {"name": "Магния цитрат", "unit": "kg", "supplier": "Mineral Pro Ltd",
     "quantity": Decimal("300"), "min": Decimal("400"), "price": Decimal("9.8000"), "expiry_days": 365},
    {"name": "Магния оксид", "unit": "kg", "supplier": "Mineral Pro Ltd",
     "quantity": Decimal("250"), "min": Decimal("50"), "price": Decimal("4.2000"), "expiry_days": 20},
    {"name": "Рыбий жир (омега-3)", "unit": "l", "supplier": "Nordic Omega AS",
     "quantity": Decimal("200"), "min": Decimal("60"), "price": Decimal("28.0000"), "expiry_days": 25},
    {"name": "Цинка глюконат", "unit": "kg", "supplier": "Mineral Pro Ltd",
     "quantity": Decimal("150"), "min": Decimal("30"), "price": Decimal("12.4000"), "expiry_days": 600},
    {"name": "Цианокобаламин (витамин B12)", "unit": "g", "supplier": "BioVita Ingredients Co.",
     "quantity": Decimal("120"), "min": Decimal("150"), "price": Decimal("520.0000"), "expiry_days": 380},
    {"name": "Фолиевая кислота", "unit": "g", "supplier": "BioVita Ingredients Co.",
     "quantity": Decimal("400"), "min": Decimal("100"), "price": Decimal("14.5000"), "expiry_days": 450},
    {"name": "Биотин", "unit": "g", "supplier": "ChemPharma GmbH",
     "quantity": Decimal("350"), "min": Decimal("80"), "price": Decimal("120.0000"), "expiry_days": 28},
    {"name": "Кальция карбонат", "unit": "kg", "supplier": "Mineral Pro Ltd",
     "quantity": Decimal("600"), "min": Decimal("150"), "price": Decimal("1.8000"), "expiry_days": 720},
    {"name": "Железа фумарат", "unit": "kg", "supplier": "ChemPharma GmbH",
     "quantity": Decimal("180"), "min": Decimal("40"), "price": Decimal("7.9000"), "expiry_days": 500},
    {"name": "Желатин (капсулы)", "unit": "kg", "supplier": "Tashkent Pharm Supply",
     "quantity": Decimal("450"), "min": Decimal("500"), "price": Decimal("5.6000"), "expiry_days": 300},
    {"name": "Микрокристаллическая целлюлоза", "unit": "kg", "supplier": "Tashkent Pharm Supply",
     "quantity": Decimal("700"), "min": Decimal("100"), "price": Decimal("3.1000"), "expiry_days": 800},
    {"name": "Сорбитол", "unit": "kg", "supplier": "ChemPharma GmbH",
     "quantity": Decimal("320"), "min": Decimal("80"), "price": Decimal("2.4000"), "expiry_days": 650},
    {"name": "Упаковочные флаконы", "unit": "pcs", "supplier": "Tashkent Pharm Supply",
     "quantity": Decimal("20000"), "min": Decimal("3000"), "price": Decimal("0.0900"), "expiry_days": 1000},
)

RAW_MATERIAL_NAMES = tuple(item["name"] for item in RAW_MATERIALS)

# Demo exchange rate (sums for 1 USD) used for the seeded receipts only.
DEMO_EXCHANGE_RATE = Decimal("12600.00")
# The seeded receipts are dated a week ago.
RECEIVED_DAYS_AGO = 7
