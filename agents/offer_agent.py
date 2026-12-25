from datetime import datetime
from decimal import Decimal
from utils.loader import load_json


def _parse_date(date_str):
    if not date_str:
        return None
    try:
        return datetime.strptime(str(date_str).strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _is_first_booking(customer_name, bookings):
    target = (customer_name or "").strip().lower()
    if not target:
        return False
    for booking in bookings:
        if str(booking.get("customer", "")).strip().lower() == target:
            return False
    return True


def _is_offer_eligible(offer, show_date, customer, bookings):
    name = str(offer.get("offer_name", "")).strip().lower()

    if "weekend" in name:
        # Saturday (5) or Sunday (6)
        return show_date is not None and show_date.weekday() in (5, 6)

    if "student" in name:
        return bool(customer.get("is_student", False))

    if "first booking" in name:
        return _is_first_booking(customer.get("name", ""), bookings)

    if "credit card" in name or "card" in name:
        return str(customer.get("payment_method", "")).strip().lower() == "card"

    return True


def offer_agent(state):
    offers_data = load_json("data/offers.json")
    bookings_data = load_json("data/bookings.json")
    bookings = bookings_data.get("bookings", [])

    ticket_total = sum(
        (Decimal(str(seat["price"])) for seat in state.get("seats", [])),
        Decimal("0"),
    )
    food_total = sum(
        (Decimal(str(item["price"])) for item in state.get("food", [])),
        Decimal("0"),
    )
    total = ticket_total + food_total

    customer = state.get("customer", {})
    show_date_str = state.get("show", {}).get("show_date") or customer.get("date")
    show_date = _parse_date(show_date_str)

    best_offer = {}
    max_discount = Decimal("0")

    for offer in offers_data.get("offers", []):
        # Check expiry_date >= show_date
        expiry_date = _parse_date(offer.get("expiry_date"))
        if expiry_date is None or show_date is None or expiry_date < show_date:
            continue

        min_amount = Decimal(str(offer.get("minimum_amount", 0)))
        if total < min_amount:
            continue

        if not _is_offer_eligible(offer, show_date, customer, bookings):
            continue

        discount_pct = Decimal(str(offer.get("discount_percent", 0)))
        if discount_pct > max_discount:
            max_discount = discount_pct
            best_offer = offer

    # Always keep offer as a dict ({} when no offer applies)
    state["offer"] = best_offer
    return state