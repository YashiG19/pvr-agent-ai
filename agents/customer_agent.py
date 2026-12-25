from datetime import datetime
from utils.loader import load_json

PREFERRED_SEAT_ORDER = ["Silver", "Gold", "Platinum", "Recliner"]
PAYMENT_METHODS = ["Card", "UPI", "Cash", "Net Banking"]


def get_available_seat_types(seats_path="data/seats.json"):
    """Load unique seat types dynamically from seats.json."""
    seats_data = load_json(seats_path)
    found = {
        seat["seat_type"].strip()
        for seat in seats_data.get("seats", [])
        if seat.get("seat_type")
    }
    ordered = [s for s in PREFERRED_SEAT_ORDER if s in found]
    extras = sorted(found - set(ordered))
    return ordered + extras


def _prompt_date():
    while True:
        raw = input("Enter Show Date (YYYY-MM-DD): ").strip()
        try:
            datetime.strptime(raw, "%Y-%m-%d")
            return raw
        except ValueError:
            print("❌ Invalid date! Please enter a valid date in YYYY-MM-DD format.")


def _prompt_tickets():
    while True:
        raw = input("Enter Number of Tickets: ").strip()
        try:
            tickets = int(raw)
            if tickets > 0:
                return tickets
            print("❌ Number of tickets must be greater than 0.")
        except ValueError:
            print("❌ Please enter a valid positive number.")


def _prompt_seat_type(seat_types):
    print("\nAvailable Seat Types:")
    for i, stype in enumerate(seat_types, start=1):
        print(f"  {i}. {stype}")

    lookup = {stype.lower(): stype for stype in seat_types}
    while True:
        choice = input("Select Seat Type (number or name): ").strip()
        if not choice:
            print("❌ Please select a seat type.")
            continue
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(seat_types):
                return seat_types[idx - 1]
            print("❌ Invalid number! Try again.")
            continue
        if choice.lower() in lookup:
            return lookup[choice.lower()]
        print(f"❌ Invalid seat type! Choose from: {', '.join(seat_types)}.")


def _prompt_yes_no(prompt_text):
    while True:
        ans = input(prompt_text).strip().lower()
        if ans in ("yes", "y"):
            return True
        if ans in ("no", "n"):
            return False
        print("❌ Please enter 'yes' or 'no'.")


def _prompt_payment_method():
    print("\nPayment Methods:")
    for i, method in enumerate(PAYMENT_METHODS, start=1):
        print(f"  {i}. {method}")

    lookup = {m.lower(): m for m in PAYMENT_METHODS}
    while True:
        choice = input("Select Payment Method (number or name): ").strip()
        if not choice:
            print("❌ Please select a payment method.")
            continue
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(PAYMENT_METHODS):
                return PAYMENT_METHODS[idx - 1]
            print("❌ Invalid number! Try again.")
            continue
        if choice.lower() in lookup:
            return lookup[choice.lower()]
        print(f"❌ Invalid payment method! Choose from: {', '.join(PAYMENT_METHODS)}.")


def customer_agent(state):
    print("\n========== 🎟️ PVR BOOKING ==========\n")

    while True:
        name = input("Enter Your Name : ").strip()
        if name:
            break
        print("❌ Name cannot be empty.")

    while True:
        city = input("Enter City : ").strip()
        if city:
            break
        print("❌ City cannot be empty.")

    show_date = _prompt_date()
    tickets = _prompt_tickets()

    seat_types = get_available_seat_types()
    seat_type = _prompt_seat_type(seat_types) if seat_types else ""

    is_student = _prompt_yes_no("Are you a student? (yes/no): ")
    payment_method = _prompt_payment_method()

    state["customer"] = {
        "name": name,
        "city": city,
        "date": show_date,
        "tickets": tickets,
        "seat_type": seat_type,
        "is_student": is_student,
        "payment_method": payment_method,
    }
    print(f"\n✅ Welcome, {name}!")
    return state