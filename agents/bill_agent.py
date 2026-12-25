from decimal import Decimal, ROUND_HALF_UP

TWO_PLACES = Decimal("0.01")


def _round_money(value):
    return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def bill_agent(state):
    ticket_total = sum(
        (Decimal(str(seat["price"])) for seat in state.get("seats", [])),
        Decimal("0.00"),
    ).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    food_total = sum(
        (Decimal(str(item["price"])) for item in state.get("food", [])),
        Decimal("0.00"),
    ).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    subtotal = (ticket_total + food_total).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    offer = state.get("offer") or {}
    discount = Decimal("0.00")
    if offer:
        discount_percent = Decimal(str(offer.get("discount_percent", 0)))
        discount = _round_money(subtotal * discount_percent / Decimal("100"))

    final_amount = (subtotal - discount).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    state["bill"] = {
        "ticket_total": float(ticket_total),
        "food_total": float(food_total),
        "subtotal": float(subtotal),
        "discount": float(discount),
        "final_amount": float(final_amount),
    }

    return state