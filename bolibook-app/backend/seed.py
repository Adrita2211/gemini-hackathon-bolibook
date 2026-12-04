"""Mock mandi data for the BoliBook prototype.

All numbers here are DEMO values. Replace with real market rules, MSPs and
buyer records before any real use.
"""

# Rules used to price a sale slip (mock formula, see tools.book_sale).
RULES = {
    "commission_pct": 2.5,        # arhtiya commission, charged to the farmer
    "market_fee_pct": 1.0,        # market fee, charged to the buyer
    "labour_per_quintal": 2.0,    # rupees per quintal, charged to the farmer
    "advance_pct": 50,            # "approve with advance" asks for this share up front
    "qty_tolerance_pct": 5,       # allowed excess over the declared quantity
    "qty_short_pct": 10,          # this far under the declared quantity is confirmed separately
    "overdue_days_limit": 30,     # overdue beyond this needs the arhtiya's approval
    "rate_band": (0.6, 1.6),      # rate outside typical * band is read back for confirmation
}

# Per-crop demo values. msp=None means no MSP applies.
CROPS = {
    "1121 Basmati": {"msp": None, "typical_rate": 4000},
    "Paddy (common)": {"msp": 2369, "typical_rate": 2450},
    "Wheat": {"msp": 2425, "typical_rate": 2500},
    "Maize": {"msp": 2400, "typical_rate": 2300},
}

BUYERS = {
    "Garg Traders": {"limit": 500000, "outstanding": 480000, "overdue_amount": 120000, "overdue_days": 34},
    "Mittal & Sons": {"limit": 800000, "outstanding": 300000, "overdue_amount": 140000, "overdue_days": 41},
    "R.K. Foods": {"limit": 300000, "outstanding": 90000, "overdue_amount": 80000, "overdue_days": 33},
    "Singh Brothers": {"limit": 600000, "outstanding": 100000, "overdue_amount": 0, "overdue_days": 0},
    "Sharma Grain Co": {"limit": 400000, "outstanding": 50000, "overdue_amount": 0, "overdue_days": 0},
    "Kaur Agro": {"limit": 250000, "outstanding": 20000, "overdue_amount": 0, "overdue_days": 0},
}

FARMERS = {
    "Gurpreet Singh": "+91-90000-00001",
    "Harjinder Kaur": "+91-90000-00002",
    "Balwinder Singh": "+91-90000-00003",
    "Jaswant Singh": "+91-90000-00004",
    "Manpreet Kaur": "+91-90000-00005",
}

_LOT_ROWS = [
    # lot, farmer, crop, declared quintal
    (1, "Harjinder Kaur", "Wheat", 30),
    (2, "Balwinder Singh", "Paddy (common)", 55),
    (3, "Jaswant Singh", "Maize", 25),
    (4, "Manpreet Kaur", "1121 Basmati", 18),
    (5, "Gurpreet Singh", "Wheat", 60),
    (6, "Balwinder Singh", "1121 Basmati", 22),
    (7, "Harjinder Kaur", "Paddy (common)", 40),
    (8, "Jaswant Singh", "1121 Basmati", 35),
    (9, "Manpreet Kaur", "Wheat", 28),
    (10, "Gurpreet Singh", "Paddy (common)", 10),
    (11, "Harjinder Kaur", "Maize", 15),
    (12, "Balwinder Singh", "Wheat", 45),
    (13, "Jaswant Singh", "Paddy (common)", 50),
    (14, "Gurpreet Singh", "1121 Basmati", 42),
    (15, "Manpreet Kaur", "1121 Basmati", 30),
    (16, "Harjinder Kaur", "1121 Basmati", 10),
    (17, "Balwinder Singh", "Maize", 20),
    (18, "Jaswant Singh", "Wheat", 33),
    (19, "Manpreet Kaur", "Paddy (common)", 38),
    (20, "Gurpreet Singh", "Wheat", 27),
]

LOTS = {
    n: {"lot": n, "farmer": farmer, "crop": crop, "declared_qty": qty, "status": "unsold"}
    for n, farmer, crop, qty in _LOT_ROWS
}
