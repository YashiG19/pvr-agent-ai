from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import os

from langchain_core.tools import tool

from agents.booking_agent import _next_id
from agents.lifecycle_agent import cancel_booking, get_booking_history, modify_booking
from agents.offer_agent import _is_offer_eligible, _parse_date
from utils.cinema_tools import find_booking_alternatives, suggest_best_seats
from utils.loader import load_json, save_json
from utils.rag import search_movies_rag, search_theatres_rag
from utils.ticket_generator import generate_html_ticket

TWO_PLACES = Decimal("0.01")


def search_movies_data(query="", only_now_showing=False, language=None, max_duration=None, data_dir="data"):
    if query:
        return search_movies_rag(
            query,
            top_k=5,
            only_now_showing=only_now_showing,
            language=language,
            max_duration=max_duration,
            data_dir=data_dir,
        )
    movies = load_json(os.path.join(data_dir, "movies.json")).get("movies", [])
    if only_now_showing:
        movies = [m for m in movies if m.get("status", "").lower() == "now showing"]
    return movies


def list_theatres_data(city=None, movie_id=None, show_date=None, data_dir="data"):
    theatres = load_json(os.path.join(data_dir, "theatres.json")).get("theatres", [])
    screens = load_json(os.path.join(data_dir, "screens.json")).get("screens", [])
    shows = load_json(os.path.join(data_dir, "shows.json")).get("shows", [])
    screen_to_theatre = {s["screen_id"]: s["theatre_id"] for s in screens}

    active_tids = None
    if movie_id is not None or show_date:
        active_tids = set()
        for sh in shows:
            if movie_id is not None and sh["movie_id"] != movie_id:
                continue
            if show_date and sh["show_date"] != show_date:
                continue
            tid = screen_to_theatre.get(sh["screen_id"])
            if tid is not None:
                active_tids.add(tid)

    city_norm = (city or "").strip().lower()
    return [
        t for t in theatres
        if (not city_norm or t["city"].lower() == city_norm)
        and (active_tids is None or t["theatre_id"] in active_tids)
    ]


def get_shows_data(movie_id, theatre_id=None, city=None, show_date=None, data_dir="data"):
    shows = load_json(os.path.join(data_dir, "shows.json")).get("shows", [])
    screens = {s["screen_id"]: s for s in load_json(os.path.join(data_dir, "screens.json")).get("screens", [])}
    theatres = {t["theatre_id"]: t for t in load_json(os.path.join(data_dir, "theatres.json")).get("theatres", [])}
    city_norm = (city or "").strip().lower()

    results = []
    for sh in shows:
        if sh["movie_id"] != movie_id:
            continue
        if show_date and sh["show_date"] != show_date:
            continue
        sc = screens.get(sh["screen_id"])
        if not sc:
            continue
        th = theatres.get(sc["theatre_id"])
        if not th:
            continue
        if theatre_id is not None and th["theatre_id"] != theatre_id:
            continue
        if city_norm and th["city"].lower() != city_norm:
            continue
        item = dict(sh)
        item["screen_name"] = sc["screen_name"]
        item["format"] = sc.get("format", "2D")
        item["theatre_id"] = th["theatre_id"]
        item["theatre_name"] = th["theatre_name"]
        item["city"] = th["city"]
        results.append(item)
    results.sort(key=lambda x: (x["show_date"], x["start_time"]))
    return results


def get_available_seats_data(show_id, seat_type=None, data_dir="data"):
    shows = load_json(os.path.join(data_dir, "shows.json")).get("shows", [])
    show = next((s for s in shows if s["show_id"] == show_id), None)
    if not show:
        return []
    seats = load_json(os.path.join(data_dir, "seats.json")).get("seats", [])
    booked = {
        row["seat_id"]
        for row in load_json(os.path.join(data_dir, "booking_seats.json")).get("booking_seats", [])
        if row.get("show_id") == show_id
    }
    type_norm = (seat_type or "").strip().lower()
    return [
        s for s in seats
        if s["screen_id"] == show["screen_id"]
        and s["seat_id"] not in booked
        and (not type_norm or s["seat_type"].lower() == type_norm)
    ]


def find_best_offer_data(subtotal, show_date_str, customer, data_dir="data"):
    offers = load_json(os.path.join(data_dir, "offers.json")).get("offers", [])
    bookings = load_json(os.path.join(data_dir, "bookings.json")).get("bookings", [])
    total = Decimal(str(subtotal))
    show_date = _parse_date(show_date_str)
    best = {}
    max_pct = Decimal("0")
    for offer in offers:
        expiry = _parse_date(offer.get("expiry_date"))
        if expiry is None or show_date is None or expiry < show_date:
            continue
        if total < Decimal(str(offer.get("minimum_amount", 0))):
            continue
        if not _is_offer_eligible(offer, show_date, customer, bookings):
            continue
        pct = Decimal(str(offer.get("discount_percent", 0)))
        if pct > max_pct:
            max_pct = pct
            best = offer
    return best


def compute_bill_data(seats, food, offer=None):
    ticket_total = sum((Decimal(str(s["price"])) for s in seats), Decimal("0.00")).quantize(TWO_PLACES, ROUND_HALF_UP)
    food_total = sum((Decimal(str(f["price"])) for f in food), Decimal("0.00")).quantize(TWO_PLACES, ROUND_HALF_UP)
    subtotal = (ticket_total + food_total).quantize(TWO_PLACES, ROUND_HALF_UP)
    discount = Decimal("0.00")
    if offer:
        pct = Decimal(str(offer.get("discount_percent", 0)))
        discount = (subtotal * pct / Decimal("100")).quantize(TWO_PLACES, ROUND_HALF_UP)
    final_amount = (subtotal - discount).quantize(TWO_PLACES, ROUND_HALF_UP)
    return {
        "ticket_total": float(ticket_total),
        "food_total": float(food_total),
        "subtotal": float(subtotal),
        "discount": float(discount),
        "final_amount": float(final_amount),
    }


def commit_booking_data(customer, movie, theatre, show, seats, food, offer, bill, data_dir="data", ticket_dir="tickets"):
    """Commit a booking atomically to bookings.json, booking_seats.json, payments.json + HTML ticket."""
    bookings_path = os.path.join(data_dir, "bookings.json")
    bs_path = os.path.join(data_dir, "booking_seats.json")
    payments_path = os.path.join(data_dir, "payments.json")

    bookings_data = load_json(bookings_path)
    bs_data = load_json(bs_path)
    payments_data = load_json(payments_path)

    already_booked = {
        r["seat_id"]
        for r in bs_data.get("booking_seats", [])
        if r.get("show_id") == show["show_id"]
    }
    conflicts = [s["seat_number"] for s in seats if s["seat_id"] in already_booked]
    if conflicts:
        return {"ok": False, "message": f"Seat conflict on show {show['show_id']}: {', '.join(conflicts)}."}

    booking_id = _next_id(bookings_data.get("bookings", []), "booking_id", "BK", base=1000)
    payment_id = _next_id(payments_data.get("payments", []), "payment_id", "PAY", base=1000)
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payment_method = customer.get("payment_method", "Card")

    booking = {
        "booking_id": booking_id,
        "customer": customer.get("name", ""),
        "city": customer.get("city", theatre.get("city", "")),
        "movie": movie["title"],
        "theatre": theatre.get("theatre_name", show.get("theatre_name", "")),
        "show_id": show["show_id"],
        "date": show["show_date"],
        "time": show["start_time"],
        "screen": show["screen_name"],
        "seats": [s["seat_number"] for s in seats],
        "food": [f["item_name"] for f in food],
        "offer": (offer or {}).get("offer_name", ""),
        "discount": bill["discount"],
        "amount": bill["final_amount"],
        "payment_id": payment_id,
        "payment_method": payment_method,
        "status": "Confirmed",
        "created_at": now_str,
    }
    seat_rows = [
        {
            "booking_id": booking_id,
            "show_id": show["show_id"],
            "seat_id": s["seat_id"],
            "seat_number": s["seat_number"],
            "seat_type": s.get("seat_type", ""),
            "price": float(s["price"]),
        }
        for s in seats
    ]
    payment = {
        "payment_id": payment_id,
        "booking_id": booking_id,
        "customer": customer.get("name", ""),
        "amount": bill["final_amount"],
        "payment_method": payment_method,
        "status": "Success",
        "paid_at": now_str,
    }

    orig_b = load_json(bookings_path)
    orig_bs = load_json(bs_path)
    orig_p = load_json(payments_path)

    bookings_data.setdefault("bookings", []).append(booking)
    bs_data.setdefault("booking_seats", []).extend(seat_rows)
    payments_data.setdefault("payments", []).append(payment)

    written = []
    try:
        save_json(bookings_path, bookings_data)
        written.append((bookings_path, orig_b))
        save_json(bs_path, bs_data)
        written.append((bs_path, orig_bs))
        save_json(payments_path, payments_data)
        written.append((payments_path, orig_p))
    except Exception:
        for path, orig in reversed(written):
            save_json(path, orig)
        raise

    ticket_path = generate_html_ticket(booking, payment=payment, bill=bill, output_dir=ticket_dir)
    return {"ok": True, "booking": booking, "payment": payment, "ticket_path": ticket_path}


# ------------------------------------------------------------------
# LangChain @tool wrappers (ready for OpenAI / Gemini tool calling)
# ------------------------------------------------------------------

@tool
def search_movies(query: str = "", only_now_showing: bool = True) -> list:
    """Search movies by title, genre, mood, language, or runtime using local RAG."""
    return search_movies_data(query=query, only_now_showing=only_now_showing)


@tool
def list_theatres(city: str = "", query: str = "") -> list:
    """List cinemas in a city, optionally ranked by format (IMAX/Dolby/4DX) and amenities."""
    if query:
        return search_theatres_rag(query=query, city=city or None)
    return list_theatres_data(city=city or None)


@tool
def get_shows(movie_id: int, city: str = "", show_date: str = "") -> list:
    """Fetch scheduled shows for a movie filtered by city and YYYY-MM-DD date."""
    return get_shows_data(movie_id=movie_id, city=city or None, show_date=show_date or None)


@tool
def pick_best_seats(show_id: int, count: int, preferred_type: str = "") -> dict:
    """Auto-select the best adjacent center seats for a show avoiding orphan gaps."""
    return suggest_best_seats(show_id=show_id, count=count, preferred_type=preferred_type or None)


@tool
def find_alternatives(movie_id: int, city: str, show_date: str, tickets: int, max_budget: float = 0.0) -> list:
    """Find alternative shows, theatres, and cheaper seat tiers when full or over budget."""
    return find_booking_alternatives(
        movie_id=movie_id,
        city=city,
        show_date=show_date,
        tickets=tickets,
        max_budget=max_budget if max_budget > 0 else None,
    )


@tool
def lookup_booking_history(customer_name: str = "", booking_id: str = "") -> list:
    """Look up past movie bookings by customer name or booking ID."""
    return get_booking_history(customer_name=customer_name or None, booking_id=booking_id or None)


@tool
def cancel_existing_booking(booking_id: str) -> dict:
    """Cancel a confirmed booking by booking ID, release seats, and compute refund."""
    return cancel_booking(booking_id=booking_id)


LANGCHAIN_TOOLS = [
    search_movies,
    list_theatres,
    get_shows,
    pick_best_seats,
    find_alternatives,
    lookup_booking_history,
    cancel_existing_booking,
]
