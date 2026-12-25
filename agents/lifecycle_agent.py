import copy
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import os

from utils.loader import load_json, save_json

TWO_PLACES = Decimal("0.01")


def _money(val):
    return Decimal(str(val)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _paths(data_dir="data"):
    return {
        "bookings": os.path.join(data_dir, "bookings.json"),
        "booking_seats": os.path.join(data_dir, "booking_seats.json"),
        "payments": os.path.join(data_dir, "payments.json"),
        "shows": os.path.join(data_dir, "shows.json"),
        "screens": os.path.join(data_dir, "screens.json"),
        "theatres": os.path.join(data_dir, "theatres.json"),
        "seats": os.path.join(data_dir, "seats.json"),
        "food": os.path.join(data_dir, "food.json"),
        "offers": os.path.join(data_dir, "offers.json"),
        "movies": os.path.join(data_dir, "movies.json"),
    }


def _atomic_commit_three(paths, payloads, originals):
    written = []
    try:
        for key in ("bookings", "booking_seats", "payments"):
            save_json(paths[key], payloads[key])
            written.append((paths[key], originals[key]))
    except Exception:
        for path, orig in reversed(written):
            save_json(path, orig)
        raise


def get_booking_history(customer_name=None, booking_id=None, data_dir="data"):
    paths = _paths(data_dir)
    bookings = load_json(paths["bookings"]).get("bookings", [])
    results = []
    name_norm = (customer_name or "").strip().lower()
    bid_norm = (booking_id or "").strip().upper()
    for b in bookings:
        if bid_norm and str(b.get("booking_id", "")).upper() != bid_norm:
            continue
        if name_norm and name_norm not in str(b.get("customer", "")).strip().lower():
            continue
        results.append(b)
    return results


def calculate_refund_amount(booking, now=None):
    """Cancellation policy: 100% (>=24h before show), 75% (>=2h), 50% (<2h)."""
    amount = _money(booking.get("amount", 0))
    date_str = booking.get("date", "")
    time_str = booking.get("time", "")
    ref_now = now or datetime.now()
    percent = Decimal("50")
    policy_label = "50% refund (<2h before show)"

    if date_str and time_str:
        try:
            show_dt = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
            hours_left = (show_dt - ref_now).total_seconds() / 3600.0
            if hours_left >= 24:
                percent = Decimal("100")
                policy_label = "100% refund (24h+ before show)"
            elif hours_left >= 2:
                percent = Decimal("75")
                policy_label = "75% refund (2h–24h before show)"
        except ValueError:
            pass

    refund = (amount * percent / Decimal("100")).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    return float(refund), float(percent), policy_label


def cancel_booking(booking_id, now=None, data_dir="data"):
    """Cancel a confirmed booking, release its show seats, and record refund atomically."""
    paths = _paths(data_dir)
    bookings_data = load_json(paths["bookings"])
    bs_data = load_json(paths["booking_seats"])
    payments_data = load_json(paths["payments"])

    originals = {
        "bookings": copy.deepcopy(bookings_data),
        "booking_seats": copy.deepcopy(bs_data),
        "payments": copy.deepcopy(payments_data),
    }

    target_id = (booking_id or "").strip().upper()
    booking = next(
        (b for b in bookings_data.get("bookings", []) if str(b.get("booking_id", "")).upper() == target_id),
        None,
    )
    if booking is None:
        return {"ok": False, "message": f"Booking '{booking_id}' not found."}
    if str(booking.get("status", "")).lower() == "cancelled":
        return {"ok": False, "message": f"Booking '{target_id}' is already cancelled."}

    refund_amount, refund_percent, policy_label = calculate_refund_amount(booking, now=now)
    cancelled_at = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")

    # Release seats in booking_seats.json
    orig_seat_count = len(bs_data.get("booking_seats", []))
    bs_data["booking_seats"] = [
        row for row in bs_data.get("booking_seats", [])
        if str(row.get("booking_id", "")).upper() != target_id
    ]
    released_seats = orig_seat_count - len(bs_data["booking_seats"])

    # Update booking record
    booking["status"] = "Cancelled"
    booking["refund_amount"] = refund_amount
    booking["cancelled_at"] = cancelled_at

    # Update matching payment record
    for p in payments_data.get("payments", []):
        if str(p.get("booking_id", "")).upper() == target_id:
            p["status"] = "Refunded"
            p["refund_amount"] = refund_amount
            p["refunded_at"] = cancelled_at

    _atomic_commit_three(
        paths,
        {"bookings": bookings_data, "booking_seats": bs_data, "payments": payments_data},
        originals,
    )

    return {
        "ok": True,
        "booking_id": target_id,
        "refund_amount": refund_amount,
        "refund_percent": refund_percent,
        "policy": policy_label,
        "released_seats": released_seats,
        "booking": booking,
        "message": f"Booking {target_id} cancelled. Refund ₹{refund_amount:.2f} ({policy_label}). Released {released_seats} seat(s).",
    }


def modify_booking(booking_id, new_show_id=None, new_seat_numbers=None, add_food_ids=None, data_dir="data"):
    """Modify an existing confirmed booking (change show, swap seats, and/or add food) atomically."""
    paths = _paths(data_dir)
    bookings_data = load_json(paths["bookings"])
    bs_data = load_json(paths["booking_seats"])
    payments_data = load_json(paths["payments"])

    originals = {
        "bookings": copy.deepcopy(bookings_data),
        "booking_seats": copy.deepcopy(bs_data),
        "payments": copy.deepcopy(payments_data),
    }

    target_id = (booking_id or "").strip().upper()
    booking = next(
        (b for b in bookings_data.get("bookings", []) if str(b.get("booking_id", "")).upper() == target_id),
        None,
    )
    if booking is None:
        return {"ok": False, "message": f"Booking '{booking_id}' not found."}
    if str(booking.get("status", "")).lower() != "confirmed":
        return {"ok": False, "message": f"Only Confirmed bookings can be modified (current: {booking.get('status')})."}

    shows = {s["show_id"]: s for s in load_json(paths["shows"]).get("shows", [])}
    screens = {s["screen_id"]: s for s in load_json(paths["screens"]).get("screens", [])}
    theatres = {t["theatre_id"]: t for t in load_json(paths["theatres"]).get("theatres", [])}
    movies = {m["movie_id"]: m for m in load_json(paths["movies"]).get("movies", [])}
    seats_all = load_json(paths["seats"]).get("seats", [])
    food_by_id = {f["food_id"]: f for f in load_json(paths["food"]).get("food", [])}
    offers_all = load_json(paths["offers"]).get("offers", [])

    target_show_id = new_show_id if new_show_id is not None else booking.get("show_id")
    target_show = shows.get(target_show_id)
    if not target_show:
        return {"ok": False, "message": f"Show {target_show_id} not found."}

    target_screen = screens[target_show["screen_id"]]
    target_theatre = theatres[target_screen["theatre_id"]]
    target_movie = movies[target_show["movie_id"]]

    desired_numbers = (
        [s.strip().upper() for s in new_seat_numbers if s.strip()]
        if new_seat_numbers is not None
        else [s.upper() for s in booking.get("seats", [])]
    )
    if not desired_numbers:
        return {"ok": False, "message": "At least one seat must be selected."}
    if len(set(desired_numbers)) != len(desired_numbers):
        return {"ok": False, "message": "Duplicate seat numbers are not allowed."}

    screen_seat_map = {
        s["seat_number"].upper(): s
        for s in seats_all
        if s["screen_id"] == target_show["screen_id"]
    }
    resolved_seats = []
    for num in desired_numbers:
        seat = screen_seat_map.get(num)
        if seat is None:
            return {"ok": False, "message": f"Seat '{num}' does not exist on {target_screen['screen_name']}."}
        resolved_seats.append(seat)

    # Check conflicts excluding THIS booking's current seats
    other_booked = {
        row["seat_id"]
        for row in bs_data.get("booking_seats", [])
        if row.get("show_id") == target_show_id and str(row.get("booking_id", "")).upper() != target_id
    }
    conflicts = [s["seat_number"] for s in resolved_seats if s["seat_id"] in other_booked]
    if conflicts:
        return {"ok": False, "message": f"Seats already booked for show {target_show_id}: {', '.join(conflicts)}."}

    # Food list: keep existing + append any new valid available food IDs
    food_names = list(booking.get("food", []))
    food_by_name = {f["item_name"]: f for f in food_by_id.values()}
    if add_food_ids:
        for fid in add_food_ids:
            item = food_by_id.get(fid)
            if item is None or not item.get("available", 1):
                return {"ok": False, "message": f"Food ID {fid} is invalid or unavailable."}
            food_names.append(item["item_name"])

    # Recalculate exact Decimal totals preserving existing offer percent if still valid
    ticket_total = sum((_money(s["price"]) for s in resolved_seats), Decimal("0.00"))
    food_total = sum(
        (_money(food_by_name[name]["price"]) for name in food_names if name in food_by_name),
        Decimal("0.00"),
    )
    subtotal = (ticket_total + food_total).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    discount = Decimal("0.00")
    offer_name = booking.get("offer", "")
    if offer_name:
        offer_obj = next((o for o in offers_all if o["offer_name"] == offer_name), None)
        if offer_obj and subtotal >= _money(offer_obj.get("minimum_amount", 0)):
            pct = Decimal(str(offer_obj.get("discount_percent", 0)))
            discount = (subtotal * pct / Decimal("100")).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
        else:
            offer_name = ""

    old_amount = _money(booking.get("amount", 0))
    new_amount = (subtotal - discount).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    delta = (new_amount - old_amount).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)

    # Replace seat rows for this booking
    bs_data["booking_seats"] = [
        row for row in bs_data.get("booking_seats", [])
        if str(row.get("booking_id", "")).upper() != target_id
    ] + [
        {
            "booking_id": target_id,
            "show_id": target_show_id,
            "seat_id": s["seat_id"],
            "seat_number": s["seat_number"],
            "seat_type": s["seat_type"],
            "price": float(_money(s["price"])),
        }
        for s in resolved_seats
    ]

    booking.update({
        "movie": target_movie["title"],
        "theatre": target_theatre["theatre_name"],
        "city": target_theatre["city"],
        "show_id": target_show_id,
        "date": target_show["show_date"],
        "time": target_show["start_time"],
        "screen": target_screen["screen_name"],
        "seats": [s["seat_number"] for s in resolved_seats],
        "food": food_names,
        "offer": offer_name,
        "discount": float(discount),
        "amount": float(new_amount),
        "modified_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })

    for p in payments_data.get("payments", []):
        if str(p.get("booking_id", "")).upper() == target_id:
            p["amount"] = float(new_amount)

    _atomic_commit_three(
        paths,
        {"bookings": bookings_data, "booking_seats": bs_data, "payments": payments_data},
        originals,
    )

    return {
        "ok": True,
        "booking_id": target_id,
        "booking": booking,
        "old_amount": float(old_amount),
        "new_amount": float(new_amount),
        "amount_delta": float(delta),
        "message": (
            f"Booking {target_id} updated: {booking['movie']} on {booking['date']} {booking['time']} "
            f"| Seats: {', '.join(booking['seats'])} | New Total: ₹{float(new_amount):.2f} "
            f"(Δ ₹{float(delta):+.2f})."
        ),
    }
