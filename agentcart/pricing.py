"""Prices in integer minor units, and the two places where rounding can lose money."""

from __future__ import annotations

# Decimal places per ISO 4217. The amounts themselves are always whole minor units.
MINOR_DIGITS = {"JPY": 0, "USD": 2, "INR": 2, "KWD": 3}
RATES = {"USD": 1_000, "JPY": 150_000, "INR": 85_000, "KWD": 307}  # invented, per 1,000 US dollars

DISCOUNTS = {"10OFF": ("percentage", 10), "WELCOME20": ("percentage", 20), "FIXED500": ("fixed", 500)}


def split(amount: int, weights: list[int]) -> list[int]:
    """Share an amount by weight so that the parts add up exactly (largest remainder)."""
    total = sum(weights)
    if total == 0:
        return [0] * len(weights)
    parts = [amount * w // total for w in weights]
    order = sorted(range(len(weights)), key=lambda i: (-(amount * weights[i] % total), i))
    for i in order[: amount - sum(parts)]:
        parts[i] += 1
    return parts


def applied_discounts(subtotal: int, codes: list[str]) -> list[tuple[str, int]]:
    """Each known code once, in the order given, with the amount it takes off."""
    left, out = subtotal, []
    for code in dict.fromkeys(c.upper() for c in codes):
        kind, value = DISCOUNTS.get(code, ("fixed", 0))
        cut = min(left, (left * value + 50) // 100 if kind == "percentage" else value)
        if cut:
            out.append((code, cut))
            left -= cut
    return out


def convert(usd_cents: int, currency: str) -> int:
    """A price in another currency, rounded half up to that currency's own minor unit."""
    top = usd_cents * RATES[currency] * 10 ** MINOR_DIGITS[currency]
    return (2 * top + 100_000) // 200_000


def price_lines(
    wanted: list[tuple[str, int]], prices: list[int], codes: list[str], step: int = 1
) -> tuple[list[dict], list[dict]]:
    """Return priced lines and checkout totals. `charged` is what a line really costs the buyer.

    The total is rounded down to a multiple of `step`, and the lines share what that takes off.
    """
    gross = [price * quantity for (_, quantity), price in zip(wanted, prices, strict=True)]
    subtotal = sum(gross)
    discount = sum(cut for _, cut in applied_discounts(subtotal, codes))
    rounding = (subtotal - discount) % step
    lines = []
    for (sku, quantity), price, line_gross, cut in zip(wanted, prices, gross, split(discount + rounding, gross), strict=True):
        totals = [{"type": "subtotal", "amount": line_gross}]
        if cut:
            totals.append({"type": "items_discount", "amount": -cut})
        totals.append({"type": "total", "amount": line_gross - cut})
        lines.append({"sku": sku, "quantity": quantity, "price": price, "totals": totals, "charged": line_gross - cut})
    totals = [{"type": "subtotal", "amount": subtotal}]
    if discount:
        totals.append({"type": "items_discount", "amount": -discount})
    if rounding:
        totals.append({"type": "rounding", "display_text": "Rounded down to a payable amount", "amount": -rounding})
    totals.append({"type": "total", "amount": subtotal - discount - rounding})
    return lines, totals


def refund_for_missing(charged: int, quantity: int, missing: int) -> int:
    """Refund for units not sent, rounded once and in the buyer's favour."""
    return charged - charged * (quantity - missing) // quantity
