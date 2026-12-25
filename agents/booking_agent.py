import copy
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import re

from utils.loader import load_json, save_json

BOOKINGS_PATH = "data/bookings.json"
BOOKING_SEATS_PATH = "data/booking_seats.json"
PAYMENTS_PATH = "data/payments.json"
TWO_PLACES = Decimal("0.01")


def _next_id(records, field, prefix, base=1000):
    """Generate collision-safe sequential ID using max existing numeric suffix + 1."""
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    max_num = base
    for record in records:
        val = str(record.get(field, ""))
        match = pattern.match(val)
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"{prefix}{max_num + 1}"


def _format_amount(value):
    return float(Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP))


def _print_summary(state):
    customer = state.get("customer", {})
    movie = state.get("movie", {})
    theatre = state.get("theatre", {})
    show = state.get("show", {})
    seats = state.get("seats", [])
    food = state.get("food", [])
    offer = state.get("offer") or {}
    bill = state.get("bill", {})

    print("\n========== 🧾 BOOKING SUMMARY ==========\n")
    print(f"  Customer       : {customer.get('name', '')} ({customer.get('city', '')})")
    print(f"  Movie          : {movie.get('title', '')}")
    if theatre.get("theatre_name"):
        print(f"  Theatre        : {theatre['theatre_name']}")
    print(f"  Screen         : {show.get('screen_name', '')}")
    print(f"  Date / Time    : {show.get('show_date', '')} | {show.get('start_time', '')}")

    seat_text = ", ".join(
        f"{s['seat_number']} ({s.get('seat_type', '')})" for s in seats
    )
    print(f"  Seats          : {seat_text}")

    food_text = ", ".join(f["item_name"] for f in food) if food else "None"
    print(f"  Food           : {food_text}")

    offer_text = (
        f"{offer['offer_name']} ({offer['discount_percent']}% off)"
        if offer
        else "None"
    )
    print(f"  Offer          : {offer_text}")
    print(f"  Payment Method : {customer.get('payment_method', 'N/A')}")
    print("\n  --- Bill Breakdown ---")
    print(f"  Ticket Total   : ₹{_format_amount(bill.get('ticket_total', 0)):.2f}")
    print(f"  Food Total     : ₹{_format_amount(bill.get('food_total', 0)):.2f}")
    print(f"  Subtotal       : ₹{_format_amount(bill.get('subtotal', 0)):.2f}")
    print(f"  Discount       : -₹{_format_amount(bill.get('discount', 0)):.2f}")
    print(f"  Final Amount   : ₹{_format_amount(bill.get('final_amount', 0)):.2f}")
    print("=" * 42)


def _prompt_confirmation():
    while True:
        ans = input("\nConfirm Booking? (yes/no): ").strip().lower()
        if ans in ("yes", "y"):
            return True
        if ans in ("no", "n"):
            return False
        print("❌ Please enter 'yes' or 'no'.")


def booking_agent(state):
    _print_summary(state)

    if not _prompt_confirmation():
        print("\n❌ Booking cancelled. Held seats have been released.")
        state["seats"] = []
        state["booking"] = {}
        state["payment"] = {}
        state["message"] = "Booking cancelled by user. Held seats released."
        return state

    bookings_data = load_json(BOOKINGS_PATH)
    booking_seats_data = load_json(BOOKING_SEATS_PATH)
    payments_data = load_json(PAYMENTS_PATH)

    orig_bookings = copy.deepcopy(bookings_data)
    orig_booking_seats = copy.deepcopy(booking_seats_data)
    orig_payments = copy.deepcopy(payments_data)

    show = state["show"]
    show_id = show["show_id"]
    selected_seats = state.get("seats", [])

    # Re-check per-show seat conflict right before committing
    already_booked = {
        entry["seat_id"]
        for entry in booking_seats_data.get("booking_seats", [])
        if entry.get("show_id") == show_id
    }
    conflicts = [s["seat_number"] for s in selected_seats if s["seat_id"] in already_booked]
    if conflicts:
        conflict_str = ", ".join(conflicts)
        print(f"\n❌ Seat conflict! Already booked for this show: {conflict_str}")
        state["seats"] = []
        state["booking"] = {}
        state["payment"] = {}
        state["message"] = f"Seat conflict for show {show_id}: {conflict_str}"
        return state

    booking_id = _next_id(bookings_data.get("bookings", []), "booking_id", "BK", base=1000)
    payment_id = _next_id(payments_data.get("payments", []), "payment_id", "PAY", base=1000)

    customer = state.get("customer", {})
    theatre = state.get("theatre", {})
    offer = state.get("offer") or {}
    bill = state.get("bill", {})
    final_amount = _format_amount(bill.get("final_amount", 0))
    discount = _format_amount(bill.get("discount", 0))
    payment_method = customer.get("payment_method", "Cash")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    booking = {
        "booking_id": booking_id,
        "customer": customer.get("name", ""),
        "city": customer.get("city", ""),
        "movie": state["movie"]["title"],
        "theatre": theatre.get("theatre_name", show.get("theatre_name", "")),
        "show_id": show_id,
        "date": show["show_date"],
        "time": show["start_time"],
        "screen": show["screen_name"],
        "seats": [s["seat_number"] for s in selected_seats],
        "food": [f["item_name"] for f in state.get("food", [])],
        "offer": offer.get("offer_name", ""),
        "discount": discount,
        "amount": final_amount,
        "payment_id": payment_id,
        "payment_method": payment_method,
        "status": "Confirmed",
    }

    new_seat_rows = [
        {
            "booking_id": booking_id,
            "show_id": show_id,
            "seat_id": seat["seat_id"],
            "seat_number": seat["seat_number"],
            "seat_type": seat.get("seat_type", ""),
            "price": _format_amount(seat["price"]),
        }
        for seat in selected_seats
    ]

    payment = {
        "payment_id": payment_id,
        "booking_id": booking_id,
        "customer": customer.get("name", ""),
        "amount": final_amount,
        "payment_method": payment_method,
        "status": "Success",
        "paid_at": timestamp,
    }

    bookings_data.setdefault("bookings", []).append(booking)
    booking_seats_data.setdefault("booking_seats", []).extend(new_seat_rows)
    payments_data.setdefault("payments", []).append(payment)

    # Atomically write all 3 files with rollback on error
    written = []
    try:
        save_json(BOOKINGS_PATH, bookings_data)
        written.append((BOOKINGS_PATH, orig_bookings))

        save_json(BOOKING_SEATS_PATH, booking_seats_data)
        written.append((BOOKING_SEATS_PATH, orig_booking_seats))

        save_json(PAYMENTS_PATH, payments_data)
        written.append((PAYMENTS_PATH, orig_payments))
    except Exception:
        for path, original in reversed(written):
            save_json(path, original)
        raise

    state["booking"] = booking
    state["payment"] = payment
    return state