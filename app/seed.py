import json, random
from datetime import timedelta
from sqlalchemy import select, func
from .db import Shelf, Scan, Alert, now
from . import alerts

# aisle, category, code, product, facings in stock today, catalogue item expected on it ("" = any)
SHELVES = [(1, "Beverages", "B2", "Sparkling water", 1, "water_bottle"), (3, "Snacks", "A1", "Potato chips", 3, "pringles"),
           (5, "Dairy", "C3", "Whole milk", 8, "milk_carton"), (7, "Pantry", "D1", "Pasta sauce", 12, ""),
           (2, "Drinks", "A4", "Orange juice", 11, ""), (4, "Bakery", "A2", "Sliced bread", 12, ""),
           (6, "Frozen", "B1", "Ice cream", 10, ""), (8, "Household", "C1", "Dish soap", 12, ""),
           (9, "Produce", "P1", "Bananas", 12, "banana"), (9, "Produce", "P2", "Apples", 12, "apple")]

# The full standing mixed shelf: 6 boards (top to bottom) x 4 slots (left to right)
MIXED = {"aisle": 10, "category": "Mixed grocery", "code": "M1", "product": "Mixed grocery bay", "rows": 6, "sections": 4,
         "planogram": [["cereal_box", "cereal_box", "coffee_bag", "coffee_bag"],
                       ["pringles", "pringles", "chips_bag", "chips_bag"],
                       ["soda_can", "soda_can", "water_bottle", "water_bottle"],
                       ["milk_carton", "milk_carton", "milk_carton", "milk_carton"],
                       ["orange", "orange", "apple", "apple"],
                       ["banana", "banana", "banana", "banana"]]}
OLD_5_ROWS = [["cereal_box", "cereal_box", "coffee_bag", "coffee_bag"], ["pringles", "pringles", "chips_bag", "chips_bag"],
              ["soda_can", "soda_can", "water_bottle", "water_bottle"], ["milk_carton", "milk_carton", "orange", "orange"],
              ["banana", "banana", "apple", "apple"]]

def status_for(o, t=12):
    r = o / t
    return "empty" if r < 0.2 else "low" if r < 0.7 else "in_stock"

def _history(s, sh, rnd, total, today):
    for d in range(6, 0, -1):                       # fake history so Reports has a trend
        for h in (9, 13, 17):
            o = round(total * rnd.choice([1, 1, .92, .83, .75, .66, .33, .17]))
            s.add(Scan(shelf_id=sh.id, ts=now() - timedelta(days=d, hours=24 - h), occupied=o, total=total,
                       status=status_for(o, total), confidence=0.9))
    sc = Scan(shelf_id=sh.id, ts=now() - timedelta(minutes=rnd.randint(2, 30)), occupied=today, total=total,
              status=status_for(today, total), confidence=0.95)
    s.add(sc); s.flush()
    alerts.evaluate(s, sh, sc)
    return sc

def ensure_mixed(s):
    """Adds the mixed full-height shelf to any database that doesn't have it yet (also old databases)."""
    old = s.scalar(select(Shelf).where(Shelf.code == MIXED["code"]))
    if old:   # upgrade the 5-row version from v2 to 6 rows (only if you didn't edit its planogram)
        if old.rows == 5 and json.loads(old.planogram or "[]") == OLD_5_ROWS:
            old.rows, old.planogram = 6, json.dumps(MIXED["planogram"]); s.commit()
        return
    sh = Shelf(**{**MIXED, "planogram": json.dumps(MIXED["planogram"])}, total_facings=8)
    s.add(sh); s.flush()
    _history(s, sh, random.Random(11), 48, 41)
    s.commit()

def seed(s):
    if not s.scalar(select(func.count(Shelf.id))):
        rnd = random.Random(7)
        for aisle, cat, code, prod, today, item in SHELVES:
            sh = Shelf(aisle=aisle, category=cat, code=code, product=prod, planogram=json.dumps([[item]] if item else []))
            s.add(sh); s.flush()
            sc = _history(s, sh, rnd, 12, today)
            if prod == "Pasta sauce":
                s.add(Alert(shelf_id=sh.id, scan_id=sc.id, kind="misplaced", severity="medium", message="Product appears misplaced"))
        s.commit()
    ensure_mixed(s)
