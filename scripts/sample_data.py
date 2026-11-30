"""Synthetic sample data. Every name, number and claim here is made up."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")

HEADER = {
    "carrier": "Example Mutual Insurance",
    "insured_name": "Jordan Sample",
    "claim_number": "EX-2026-004417",
    "policy_number": "HO-000-123456",
    "date_of_loss": "4/12/2026",
    "type_of_loss": "Wind/Hail",
    "price_list": "OHDA8X_APR26",
}

# (line, page, section, description, qty, unit, unit price, tax, depreciation)
_ROWS = [
    (1, 1, "Roof", "Remove Laminated - comp. shingle rfg. - w/out felt", "28.67", "SQ", "62.14", "0.00", "0.00"),
    (2, 1, "Roof", "Laminated - comp. shingle rfg. - w/out felt", "31.67", "SQ", "265.40", "211.23", "2584.94"),
    (3, 1, "Roof", "Roofing felt - 15 lb.", "28.67", "SQ", "34.87", "14.10", "304.15"),
    (4, 1, "Roof", "Drip edge", "242.00", "LF", "3.12", "9.44", "229.34"),
    (5, 1, "Roof", "Ridge cap - composition shingles", "64.00", "LF", "7.85", "6.78", "152.75"),
    (6, 2, "Exterior", "R&R Gutter / downspout - aluminum - up to 5 in.", "120.00", "LF", "9.46", "22.70", "231.58"),
    (7, 2, "Exterior", "R&R Flashing - pipe jack", "3.00", "EA", "58.20", "2.61", "0.00"),
    (8, 2, "Exterior", "Dumpster load - Approx. 20 yards", "1.00", "EA", "612.00", "0.00", "0.00"),
]


def _q(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def lines() -> list[dict]:
    out = []
    for number, page, section, description, qty, unit, price, tax, dep in _ROWS:
        rcv = _q(Decimal(qty) * Decimal(price) + Decimal(tax))
        out.append(
            {
                "line_number": number,
                "page": page,
                "section": section,
                "description": description,
                "quantity": qty,
                "unit": unit,
                "unit_price": price,
                "tax": tax,
                "rcv": str(rcv),
                "depreciation": dep,
                "acv": str(_q(rcv - Decimal(dep))),
            }
        )
    return out


DEDUCTIBLE = Decimal("1000.00")


def totals() -> dict:
    rows = lines()
    rcv = sum(Decimal(r["rcv"]) for r in rows)
    dep = sum(Decimal(r["depreciation"]) for r in rows)
    acv = sum(Decimal(r["acv"]) for r in rows)
    return {
        "rcv_total": str(rcv),
        "depreciation_total": str(dep),
        "acv_total": str(acv),
        "deductible": str(DEDUCTIBLE),
        "net_claim": str(acv - DEDUCTIBLE),
    }


def page_payload(page: int) -> dict:
    """What a correct extraction of one sample page looks like."""
    items = [{k: v for k, v in row.items() if k != "page"} for row in lines() if row["page"] == page]
    payload: dict = {"line_items": items}
    if page == 1:
        payload["header"] = dict(HEADER)
    if page == 2:
        payload["totals"] = totals()
    return payload


POLICY_PAGES = [
    (
        "SAMPLE POLICY LANGUAGE. Written for software testing. Not a real policy form.",
        [
            "SECTION 1. LOSS SETTLEMENT",
            "Covered loss to the dwelling is settled at replacement cost without deduction for "
            "depreciation, subject to the terms below. Until actual repair or replacement is complete, "
            "we will pay only the actual cash value of the damaged property.",
            "You may make a claim for the withheld depreciation if you complete the repair or "
            "replacement and notify us within 180 days after the date of the actual cash value payment.",
            "SECTION 2. DEDUCTIBLE",
            "We pay only that part of a covered loss that exceeds the deductible shown on the "
            "Declarations page. For loss caused by windstorm or hail, the Wind/Hail deductible applies "
            "in place of the All Other Perils deductible.",
        ],
    ),
    (
        "SAMPLE POLICY LANGUAGE. Written for software testing. Not a real policy form.",
        [
            "SECTION 3. MATCHING OF UNDAMAGED PROPERTY",
            "We do not pay to repair or replace undamaged roofing or siding solely because the new "
            "material does not match the remaining material in color, texture or size.",
            "SECTION 4. ORDINANCE OR LAW",
            "You may use up to 10 percent of the Coverage A limit for the increased cost you incur "
            "because of the enforcement of a building code that requires upgraded construction during "
            "repair of covered damage.",
            "SECTION 5. YOUR DUTIES AFTER LOSS",
            "You must give prompt notice to us, protect the property from further damage, and send us "
            "a signed, sworn proof of loss within 60 days after our request.",
            "SECTION 6. APPRAISAL",
            "If you and we fail to agree on the amount of loss, either party may demand an appraisal. "
            "Each party will choose a competent and impartial appraiser within 20 days of the demand.",
        ],
    ),
]
