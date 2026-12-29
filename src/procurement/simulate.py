"""Simulate two years of purchasing, with no errors in it yet.

Money is held in paise (whole numbers) so that amounts are exact.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from procurement.config import AS_OF_DATE, START_DATE
from procurement.masters import (
    CATEGORIES,
    CITIES,
    DEPARTMENTS,
    ITEM_FAMILIES,
    VENDOR_FIRST,
    VENDOR_LAST,
)

VENDORS_PER_CATEGORY = 7
REQUESTS_PER_WORKING_DAY = 9.0
TENDER_LIMIT_RUPEES = 500_000  # larger purchases must go to tender
YEARLY_INFLATION = 0.045

# Tender evaluation takes longer where the technical comparison is harder.
EVALUATION_DAYS = {"ITE": 34, "MEC": 28, "ELE": 22}
DEFAULT_EVALUATION_DAYS = 15


@dataclass
class Vendor:
    code: str
    category: str
    price_factor: float
    late_chance: float
    mean_days_late: float
    weight: float


@dataclass
class Item:
    code: str
    category: str
    price: float  # rupees
    typical_quantity: int


@dataclass
class Simulation:
    rng: np.random.Generator
    vendors: dict[str, list[Vendor]] = field(default_factory=dict)
    items: dict[str, list[Item]] = field(default_factory=dict)
    rows: dict[str, list[dict]] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)

    def add(self, table: str, **row: object) -> None:
        self.rows.setdefault(table, []).append(row)

    def next_number(self, prefix: str, day: date) -> str:
        """Numbers look like PO2425-00017: prefix, fiscal year, running number."""
        first = day.year if day.month >= 4 else day.year - 1
        key = f"{prefix}{first % 100:02d}{(first + 1) % 100:02d}"
        self.counters[key] = self.counters.get(key, 0) + 1
        return f"{key}-{self.counters[key]:05d}"

    def days(self, mean: float, shape: float = 4.0, least: int = 1) -> timedelta:
        return timedelta(days=max(least, round(self.rng.gamma(shape, mean / shape))))


def _build_masters(sim: Simulation) -> None:
    rng = sim.rng
    first_names = list(rng.permutation(VENDOR_FIRST))
    vendor_number = item_number = 0
    for category, (category_name, _, _) in CATEGORIES.items():
        sim.vendors[category] = []
        # Rank 0 is the usual supplier: most orders and ordinary behaviour. The second is cheap
        # but unreliable and the third is dependable but expensive.
        late = [0.17, 0.46, 0.08, *rng.uniform(0.08, 0.32, VENDORS_PER_CATEGORY - 3)]
        price = [1.00, 0.95, 1.16, *rng.uniform(0.96, 1.12, VENDORS_PER_CATEGORY - 3)]
        for rank in range(VENDORS_PER_CATEGORY):
            vendor_number += 1
            code = f"V{vendor_number:04d}"
            name = f"{first_names[vendor_number - 1]} {rng.choice(VENDOR_LAST[category])}"
            sim.vendors[category].append(
                Vendor(
                    code=code,
                    category=category,
                    price_factor=price[rank] * rng.uniform(0.985, 1.015),
                    late_chance=late[rank] * rng.uniform(0.85, 1.15),
                    mean_days_late=rng.uniform(5, 14),
                    weight=1 / (rank + 1) ** 0.9,
                )
            )
            sim.add(
                "vendors",
                vendor_code=code,
                vendor_name=name,
                city=str(rng.choice(CITIES)),
                category=category_name,
                payment_terms_days=int(rng.choice([15, 30, 45, 60], p=[0.1, 0.45, 0.35, 0.1])),
                is_msme="Y" if rng.random() < 0.6 else "N",
                onboarded_date=START_DATE - timedelta(days=int(rng.integers(200, 3000))),
            )
        sim.items[category] = []
        for family in ITEM_FAMILIES[category]:
            for step, variant in enumerate(family.variants):
                item_number += 1
                item = Item(
                    code=f"ITM-{item_number:04d}",
                    category=category,
                    price=round(family.base_price * (1 + 0.35 * step), 2),
                    typical_quantity=max(1, round(family.typical_quantity / (1 + 0.25 * step))),
                )
                sim.items[category].append(item)
                sim.add(
                    "items",
                    item_code=item.code,
                    item_name=f"{family.name} {variant}",
                    category=category_name,
                    unit=family.unit,
                    standard_price=round(item.price * 100),
                )
    for code, name, site, _, _ in DEPARTMENTS:
        sim.add("departments", department_code=code, department_name=name, site=site)


def _inflation(day: date) -> float:
    return (1 + YEARLY_INFLATION) ** ((day - START_DATE).days / 365)


def _price_paise(sim: Simulation, item: Item, day: date, factor: float, noise: float) -> int:
    return max(1, round(item.price * 100 * _inflation(day) * factor * sim.rng.lognormal(0, noise)))


def _run_tender(
    sim: Simulation, category: str, department: str, request_day: date, estimate: int
) -> tuple[str, Vendor, date, date, float, int] | None:
    """Returns the tender number, winner, closing date, award date, price factor and the row
    index of the winning bid.

    None means that no order follows: the tender was cancelled or is still open.
    """
    rng = sim.rng
    published = request_day + sim.days(9)
    if published > AS_OF_DATE:
        return None
    number = sim.next_number("TN", published)
    closing = published + timedelta(days=int(rng.choice([14, 21, 28], p=[0.3, 0.5, 0.2])))
    vendors = sim.vendors[category]
    bid_count = min(len(vendors), 1 + int(rng.binomial(6, 0.42)))
    evaluation_days = EVALUATION_DAYS.get(category, DEFAULT_EVALUATION_DAYS)
    awarded = closing + sim.days(evaluation_days * (1.35 if bid_count == 1 else 1.0))
    if awarded > AS_OF_DATE:
        status = "Open"
    else:
        status = "Cancelled" if rng.random() < 0.08 else "Awarded"

    weights = np.array([v.weight for v in vendors])
    picks = rng.choice(len(vendors), bid_count, replace=False, p=weights / weights.sum())
    # Fewer rivals means less pressure on price.
    pressure = {1: 1.09, 2: 1.04, 3: 1.0}.get(bid_count, 0.97)
    factors = [vendors[i].price_factor * pressure * rng.lognormal(0, 0.025) for i in picks]
    compliant = rng.random(bid_count) > 0.08
    if not compliant.any():
        compliant[0] = True
    best = min((i for i in range(bid_count) if compliant[i]), key=lambda i: factors[i])
    winner = vendors[picks[best]]

    winning_row = -1
    if closing <= AS_OF_DATE:
        for i, pick in enumerate(picks):
            if i == best:
                winning_row = len(sim.rows.get("tender_bids", []))
            sim.add(
                "tender_bids",
                bid_number=f"{number}/B{i + 1}",
                tender_number=number,
                vendor_code=vendors[pick].code,
                bid_date=closing - timedelta(days=int(rng.integers(0, 6))),
                bid_amount=round(estimate * _inflation(closing) * factors[i]),
                is_compliant="Y" if compliant[i] else "N",
            )
    is_awarded = status == "Awarded"
    sim.add(
        "tenders",
        tender_number=number,
        category=CATEGORIES[category][0],
        department_code=department,
        request_date=request_day,
        published_date=published,
        closing_date=closing,
        award_date=awarded if is_awarded else None,
        awarded_vendor_code=winner.code if is_awarded else None,
        estimated_value=round(estimate * _inflation(request_day)),
        status=status,
    )
    if not is_awarded:
        return None
    return number, winner, closing, awarded, factors[best], winning_row


def _deliver_and_invoice(
    sim: Simulation,
    po: str,
    line: int,
    vendor: Vendor,
    gst: int,
    promised: date,
    ordered: date,
    quantity: int,
    price: int,
) -> None:
    rng = sim.rng
    monsoon = 1.35 if promised.month in (7, 8, 9) else 1.0
    if rng.random() < vendor.late_chance * monsoon:
        arrival = promised + sim.days(vendor.mean_days_late, shape=2.0)
    else:
        arrival = max(
            ordered + timedelta(days=1), promised - timedelta(days=int(rng.integers(0, 5)))
        )

    parts = [(arrival, quantity)]
    if quantity >= 10 and rng.random() < 0.12:
        first = int(quantity * rng.uniform(0.4, 0.8))
        earlier = max(ordered + timedelta(days=1), arrival - sim.days(6))
        parts = [(earlier, first), (arrival, quantity - first)]

    for day, received in parts:
        if day > AS_OF_DATE:
            continue
        rejected = 0
        if rng.random() < 0.03:
            rejected = max(1, int(received * rng.uniform(0.02, 0.15)))
        sim.add(
            "deliveries",
            receipt_number=sim.next_number("GR", day),
            po_number=po,
            line_number=line,
            receipt_date=day,
            quantity_received=received,
            quantity_rejected=rejected,
        )
        billed_day = day + timedelta(days=int(rng.integers(2, 21)))
        billed_quantity = received - rejected
        if billed_quantity == 0 or billed_day > AS_OF_DATE:
            continue
        billed_price = price
        if rng.random() < 0.03:
            billed_price = round(price * rng.uniform(1.02, 1.08))
        _add_invoice(sim, vendor, po, line, billed_day, billed_quantity, billed_price, gst)
        # The same delivery billed again under a new invoice number.
        again = billed_day + timedelta(days=int(rng.integers(15, 45)))
        if rng.random() < 0.004 and again <= AS_OF_DATE:
            _add_invoice(sim, vendor, po, line, again, billed_quantity, billed_price, gst)


def _add_invoice(
    sim: Simulation,
    vendor: Vendor,
    po: str,
    line: int,
    day: date,
    quantity: int,
    price: int,
    gst: int,
) -> None:
    amount = quantity * price
    sim.add(
        "invoices",
        invoice_number=sim.next_number("INV", day),
        vendor_code=vendor.code,
        po_number=po,
        line_number=line,
        invoice_date=day,
        quantity_billed=quantity,
        unit_price_billed=price,
        amount=amount,
        gst_amount=round(amount * gst / 100),
    )


def _purchase(sim: Simulation, request_day: date) -> None:
    """One need, from request through to invoice."""
    rng = sim.rng
    shares = np.array([d[3] for d in DEPARTMENTS])
    department, _, _, _, mix = DEPARTMENTS[rng.choice(len(DEPARTMENTS), p=shares / shares.sum())]
    weights = np.array(list(mix.values()))
    category = str(rng.choice(list(mix), p=weights / weights.sum()))
    _, gst, lead_days = CATEGORIES[category]

    count = 1 + int(rng.binomial(5, 0.3))
    items = [sim.items[category][i] for i in rng.choice(len(sim.items[category]), count, False)]
    # A few needs are much larger than usual, such as project or annual orders.
    scale = rng.uniform(4, 9) if rng.random() < 0.06 else 1.0
    quantities = [
        max(1, round(item.typical_quantity * scale * rng.lognormal(-0.25, 0.55))) for item in items
    ]
    employee = f"E{rng.integers(1001, 1060)}"
    refused = rng.random() < 0.035
    requests = []
    for item, quantity in zip(items, quantities, strict=True):
        requests.append(sim.next_number("PR", request_day))
        sim.add(
            "purchase_requests",
            request_number=requests[-1],
            request_date=request_day,
            department_code=department,
            requested_by=employee,
            item_code=item.code,
            quantity=quantity,
            needed_by_date=request_day + timedelta(days=lead_days + int(rng.integers(10, 40))),
            status="Rejected" if refused else "Approved",
        )
    if refused:
        return

    estimate = sum(round(i.price * 100) * q for i, q in zip(items, quantities, strict=True))
    tender_number, winning_row = None, -1
    if estimate >= TENDER_LIMIT_RUPEES * 100:
        result = _run_tender(sim, category, department, request_day, estimate)
        if result is None:
            return
        tender_number, vendor, priced_on, awarded, factor, winning_row = result
        ordered = awarded + sim.days(6)
        noise = 0.0  # the bid fixes the prices
    else:
        pool = sim.vendors[category]
        odds = np.array([v.weight for v in pool])
        vendor = pool[rng.choice(len(pool), p=odds / odds.sum())]
        ordered = priced_on = request_day + sim.days(5)
        factor, noise = vendor.price_factor, 0.035
        # Hosur maintenance often buys at short notice and pays for it.
        if department == "MNT-HSR" and rng.random() < 0.45:
            factor *= rng.uniform(1.10, 1.24)
    if ordered > AS_OF_DATE:
        return

    po = sim.next_number("PO", ordered)
    cancelled = rng.random() < 0.02
    sim.add(
        "purchase_orders",
        po_number=po,
        po_date=ordered,
        vendor_code=vendor.code,
        department_code=department,
        tender_number=tender_number,
        status="Cancelled" if cancelled else "Issued",
    )
    promised = ordered + timedelta(days=max(3, round(lead_days * rng.uniform(0.75, 1.35))))
    total = 0
    for line, (item, quantity, request) in enumerate(
        zip(items, quantities, requests, strict=True), start=1
    ):
        price = _price_paise(sim, item, priced_on, factor, noise)
        total += price * quantity
        sim.add(
            "purchase_order_lines",
            po_number=po,
            line_number=line,
            request_number=request,
            item_code=item.code,
            quantity=quantity,
            unit_price=price,
            promised_date=promised,
        )
        if not cancelled:
            _deliver_and_invoice(sim, po, line, vendor, gst, promised, ordered, quantity, price)
    if winning_row >= 0:
        # The winning bid is what was ordered.
        sim.rows["tender_bids"][winning_row]["bid_amount"] = total


def simulate(seed: int) -> dict[str, pd.DataFrame]:
    """Return one clean table per source file."""
    sim = Simulation(np.random.default_rng(seed))
    _build_masters(sim)
    day = START_DATE
    while day <= AS_OF_DATE:
        if day.weekday() < 6:  # Monday to Saturday
            busy = {3: 1.45, 2: 1.15, 10: 0.85}.get(day.month, 1.0)  # year-end rush, festival lull
            growth = 1.08 if day >= date(2025, 4, 1) else 1.0
            for _ in range(sim.rng.poisson(REQUESTS_PER_WORKING_DAY * busy * growth)):
                _purchase(sim, day)
        day += timedelta(days=1)
    return {name: pd.DataFrame(rows) for name, rows in sim.rows.items()}
