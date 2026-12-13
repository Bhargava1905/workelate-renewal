"""Extract the agreement clauses and charge lines used in the participant data."""

import re

from .storage import parse_time


_SCHEDULE = re.compile(r"^Schedule\s+(\S+)\.", re.IGNORECASE | re.MULTILINE)
_SUPPLIER = re.compile(r"^Only offers from\s+(\S+)\s+count\.", re.IGNORECASE | re.MULTILINE)
_BOOKING = re.compile(r"^Write to\s+(\S+)\s+before\s+(\S+)", re.IGNORECASE | re.MULTILINE)
_HOLD = re.compile(r"\bto keep\s+([\d,]+)\s+buses available until\s+(\S+)", re.IGNORECASE)
_AMENDMENT = re.compile(r"^Change\s+([^.\r\n]+)\.", re.IGNORECASE | re.MULTILINE)
_AMOUNT = re.compile(r"INR\s+([+-]?\d[\d,]*)", re.IGNORECASE)


def contract_terms(text):
    schedule = _SCHEDULE.search(text)
    supplier = _SUPPLIER.search(text)
    booking = _BOOKING.search(text)
    if not all((schedule, supplier, booking)):
        raise ValueError("The signed agreement is missing its schedule, supplier, or booking cutoff")
    hold = _HOLD.search(booking.string[booking.end():].partition("\n")[0])
    return {
        "lot": schedule[1],
        "supplier": supplier[1],
        "desk": booking[1],
        "cutoff": parse_time(booking[2].rstrip(".")),
        "hold_until": parse_time(hold[2].rstrip(".")) if hold else None,
        "quantity": int(hold[1].replace(",", "")) if hold else None,
    }


def amendment_series(text):
    match = _AMENDMENT.search(text)
    return match[1].strip() if match else None


def charges(text):
    """Return label totals in whole rupees, annualizing monthly charges only."""
    totals = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) != 3 or not cells[1].casefold().startswith("inr "):
            continue
        label, amount, term = cells
        match = _AMOUNT.fullmatch(amount)
        term = term.casefold()
        if not match or term not in {"month", "year", "once"}:
            raise ValueError("A charge line has an invalid INR amount or billing term")
        label = " ".join(label.casefold().split())
        rupees = int(match[1].replace(",", ""))
        totals[label] = totals.get(label, 0) + rupees * (12 if term == "month" else 1)
    return totals
