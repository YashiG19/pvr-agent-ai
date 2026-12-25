def notification_agent(state):
    booking = state.get("booking") or {}
    if not booking:
        if not state.get("message"):
            state["message"] = "Booking was not completed."
        return state

    payment = state.get("payment") or {}
    customer = state.get("customer") or {}
    movie = state.get("movie") or {}
    theatre = state.get("theatre") or {}
    show = state.get("show") or {}
    seats = state.get("seats") or []
    food = state.get("food") or []
    offer = state.get("offer") or {}
    bill = state.get("bill") or {}

    print("\n==========================================")
    print("🎉 BOOKING CONFIRMED 🎉")
    print("==========================================\n")
    print(f"🎫 Booking ID     : {booking.get('booking_id', 'N/A')}")
    print(f"💳 Payment ID     : {payment.get('payment_id', booking.get('payment_id', 'N/A'))}")
    print(f"👤 Customer       : {customer.get('name', '')} ({customer.get('city', '')})")
    print(f"🎬 Movie          : {movie.get('title', '')}")

    theatre_name = theatre.get("theatre_name") or booking.get("theatre") or show.get("theatre_name", "")
    if theatre_name:
        print(f"🏛️ Theatre        : {theatre_name}")

    print(f"📺 Screen         : {show.get('screen_name', booking.get('screen', ''))}")
    print(f"📅 Date           : {show.get('show_date', booking.get('date', ''))}")
    print(f"🕒 Time           : {show.get('start_time', booking.get('time', ''))}")

    seat_details = ", ".join(
        f"{s['seat_number']} ({s.get('seat_type', '')})" if isinstance(s, dict) else str(s)
        for s in seats
    )
    print(f"💺 Seats          : {seat_details}")

    if food:
        food_details = ", ".join(f["item_name"] for f in food)
        print(f"🍿 Food           : {food_details}")
    else:
        print("🍿 Food           : None")

    if offer:
        print(f"🎁 Offer          : {offer['offer_name']} ({offer['discount_percent']}% off)")
    else:
        print("🎁 Offer          : None")

    print("\n---------- Bill Breakdown ----------")
    print(f"  Ticket Total    : ₹ {bill.get('ticket_total', 0):.2f}")
    print(f"  Food Total      : ₹ {bill.get('food_total', 0):.2f}")
    print(f"  Subtotal        : ₹ {bill.get('subtotal', 0):.2f}")
    print(f"  Discount        : -₹ {bill.get('discount', 0):.2f}")
    print(f"  Final Amount    : ₹ {bill.get('final_amount', 0):.2f}")
    payment_method = payment.get("payment_method") or customer.get("payment_method", "")
    if payment_method:
        print(f"  Paid Via        : {payment_method}")
    print("\n==========================================\n")

    state["message"] = "Booking Successful!"
    return state