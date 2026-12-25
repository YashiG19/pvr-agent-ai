from utils.cinema_tools import suggest_best_seats
from utils.loader import load_json

PREFERRED_SEAT_ORDER = ["Silver", "Gold", "Platinum", "Recliner"]


def get_booked_seat_ids(show_id, booking_seats_path="data/booking_seats.json"):
    """Return seat_ids already booked specifically for this show_id."""
    data = load_json(booking_seats_path)
    return {
        entry["seat_id"]
        for entry in data.get("booking_seats", [])
        if entry.get("show_id") == show_id
    }


def _get_ordered_seat_types(screen_seats):
    found = {
        seat["seat_type"]
        for seat in screen_seats
        if seat.get("seat_type")
    }
    ordered = [s for s in PREFERRED_SEAT_ORDER if s in found]
    extras = sorted(found - set(ordered))
    return ordered + extras


def _prompt_tickets():
    while True:
        raw = input("\n🎟️ How many tickets do you want? ").strip()
        try:
            tickets = int(raw)
            if tickets > 0:
                return tickets
            print("❌ Please enter a valid number greater than 0.")
        except ValueError:
            print("❌ Please enter a valid number.")


def seat_agent(state):
    seats_data = load_json("data/seats.json")
    show = state["show"]
    show_id = show["show_id"]
    screen_id = show["screen_id"]

    customer = state.get("customer", {})
    tickets = customer.get("tickets")
    if not isinstance(tickets, int) or tickets <= 0:
        tickets = _prompt_tickets()

    preferred_type = customer.get("seat_type", "").strip()

    # seats.json is static layout only; ignore legacy status="Booked" flags
    screen_seats = [
        s for s in seats_data.get("seats", [])
        if s.get("screen_id") == screen_id
    ]

    # Per-show availability comes strictly from booking_seats.json
    booked_seat_ids = get_booked_seat_ids(show_id)

    screen_label = show.get("screen_name", f"Screen {screen_id}")
    print(f"\n========== 🎭 SEAT MAP ({screen_label} | Show #{show_id}) ==========\n")
    if preferred_type:
        print(f"  Preferred Seat Type: {preferred_type}\n")

    seat_types_order = _get_ordered_seat_types(screen_seats)
    available_seats_map = {}

    for stype in seat_types_order:
        type_seats = [s for s in screen_seats if s.get("seat_type") == stype]
        if not type_seats:
            continue
        price = type_seats[0]["price"]
        marker = " ⭐" if preferred_type and stype.lower() == preferred_type.lower() else ""
        print(f"  {stype.upper()} (₹{price}){marker}:")

        row = []
        for seat in type_seats:
            is_available = seat["seat_id"] not in booked_seat_ids
            symbol = "✅" if is_available else "❌"
            if is_available:
                available_seats_map[seat["seat_number"].lower()] = seat
            row.append(f"[{seat['seat_number']} {symbol}]")
            if len(row) == 4:
                print("    " + "  ".join(row))
                row = []
        if row:
            print("    " + "  ".join(row))
        print()

    print("  ✅ = Available  |  ❌ = Booked (for this show)")
    print("=" * 50)

    if len(available_seats_map) < tickets:
        print(
            f"\n❌ Only {len(available_seats_map)} seat(s) available for this show, "
            f"cannot book {tickets} ticket(s)."
        )
        state["seats"] = []
        state["message"] = "Not enough seats available for the selected show."
        return state

    selected_seats = []

    while len(selected_seats) < tickets:
        seat_input = input(
            f"\nEnter {tickets} comma-separated seat number(s) (e.g. A1, B2) or 'auto' for best adjacent seats: "
        ).strip()

        if seat_input.lower() == "auto":
            suggestion = suggest_best_seats(
                show_id=show_id,
                count=tickets,
                preferred_type=preferred_type or None,
                booked_seat_ids=booked_seat_ids,
            )
            if suggestion["seats"]:
                selected_seats = suggestion["seats"]
                print(f"✨ Auto-picked: {', '.join(s['seat_number'] for s in selected_seats)} — {suggestion['reason']}")
                continue
            print(f"❌ Could not auto-pick: {suggestion['reason']}")
            continue

        seat_tokens = [s.strip().lower() for s in seat_input.split(",") if s.strip()]

        if len(seat_tokens) != tickets:
            print(f"❌ Please enter exactly {tickets} seat(s).")
            continue

        if len(set(seat_tokens)) != len(seat_tokens):
            print("❌ You entered duplicate seats.")
            continue

        valid = True
        temp_selected = []
        for token in seat_tokens:
            if token not in available_seats_map:
                print(f"❌ Seat {token.upper()} is either invalid or already booked for this show!")
                valid = False
                break
            temp_selected.append(available_seats_map[token])

        if valid:
            selected_seats = temp_selected

    # Hold seats in memory only; booking_agent persists atomically after confirmation
    print("\n⏳ Seats Held (pending booking confirmation):\n")
    for seat in selected_seats:
        print(f"  🎫 {seat['seat_number']} ({seat['seat_type']}) - ₹{seat['price']}")

    state["seats"] = selected_seats
    return state