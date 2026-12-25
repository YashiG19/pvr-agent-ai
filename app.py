import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from langgraph.graph import StateGraph, START, END

from state import PVRState

from agents.customer_agent import customer_agent
from agents.movie_agent import movie_agent
from agents.theatre_agent import theatre_agent
from agents.show_agent import show_agent
from agents.seat_agent import seat_agent
from agents.food_agent import food_agent
from agents.offer_agent import offer_agent
from agents.bill_agent import bill_agent
from agents.booking_agent import booking_agent
from agents.notification_agent import notification_agent


# -----------------------------
# Conditional Functions
# -----------------------------

def check_movie(state):
    return "theatre" if state.get("movie") else "end"


def check_theatre(state):
    return "show" if state.get("theatre") else "end"


def check_show(state):
    return "seat" if state.get("show") else "end"


def check_seats(state):
    return "food" if state.get("seats") else "end"


def check_booking(state):
    return "notification" if state.get("booking") else "end"


# -----------------------------
# Graph Builder
# -----------------------------

def build_workflow():
    builder = StateGraph(PVRState)

    # Nodes
    builder.add_node("customer", customer_agent)
    builder.add_node("movie", movie_agent)
    builder.add_node("theatre", theatre_agent)
    builder.add_node("show", show_agent)
    builder.add_node("seat", seat_agent)
    builder.add_node("food", food_agent)
    builder.add_node("offer", offer_agent)
    builder.add_node("bill", bill_agent)
    builder.add_node("booking", booking_agent)
    builder.add_node("notification", notification_agent)

    # Workflow
    builder.add_edge(START, "customer")
    builder.add_edge("customer", "movie")

    builder.add_conditional_edges(
        "movie",
        check_movie,
        {
            "theatre": "theatre",
            "end": END,
        },
    )

    builder.add_conditional_edges(
        "theatre",
        check_theatre,
        {
            "show": "show",
            "end": END,
        },
    )

    builder.add_conditional_edges(
        "show",
        check_show,
        {
            "seat": "seat",
            "end": END,
        },
    )

    builder.add_conditional_edges(
        "seat",
        check_seats,
        {
            "food": "food",
            "end": END,
        },
    )

    builder.add_edge("food", "offer")
    builder.add_edge("offer", "bill")
    builder.add_edge("bill", "booking")

    builder.add_conditional_edges(
        "booking",
        check_booking,
        {
            "notification": "notification",
            "end": END,
        },
    )

    builder.add_edge("notification", END)

    return builder.compile()


workflow = build_workflow()


import uuid

from agents.lifecycle_agent import cancel_booking, get_booking_history, modify_booking
from agents.orchestrator import build_agent_orchestrator, resume_confirmation
from utils.db import sync_json_to_sqlite
from utils.rag import search_movies_rag, search_theatres_rag
from utils.ticket_generator import generate_html_ticket


def _run_guided_booking(session):
    print("\n")
    print("🎬" * 25)
    print(f"        PVR CINEMAS — Session #{session}")
    print("🎬" * 25)

    initial_state = {
        "customer": {},
        "movie": {},
        "theatre": {},
        "show": {},
        "seats": [],
        "food": [],
        "offer": {},
        "bill": {},
        "booking": {},
        "payment": {},
        "message": "",
    }

    result = workflow.invoke(initial_state)

    if result.get("booking"):
        ticket_path = generate_html_ticket(
            result["booking"],
            payment=result.get("payment"),
            bill=result.get("bill"),
        )
        print(f"🎟️  E-Ticket saved: {ticket_path}")

    print("\n" + "=" * 50)
    print(result.get("message", "Workflow Finished"))
    print("=" * 50 + "\n")


def _run_ai_assistant():
    name = input("\nEnter Your Name (for personalized memory): ").strip() or "Guest"
    query = input("Describe your booking (e.g. 'Book 2 Platinum seats for Dune in Mumbai on 2026-12-26 with combo'): ").strip()
    if not query:
        print("❌ Request cannot be empty.")
        return

    orchestrator = build_agent_orchestrator()
    thread_id = f"cli-{uuid.uuid4().hex[:8]}"
    config = {"configurable": {"thread_id": thread_id}}

    state = orchestrator.invoke(
        {
            "user_request": query,
            "customer_name": name,
            "is_student": False,
            "payment_method": "",
            "city": "",
            "movie_query": "",
            "show_date": "",
            "tickets": 0,
            "seat_type": "",
            "max_budget": 0.0,
            "include_food": False,
            "plan": {},
            "alternatives": [],
            "status": "",
            "response": "",
            "booking": {},
            "payment": {},
            "ticket_path": "",
        },
        config=config,
    )

    print("\n🤖 Assistant:", state.get("response", ""))
    if state.get("alternatives"):
        print("\nSuggested Alternatives:")
        for i, alt in enumerate(state["alternatives"], start=1):
            if "title" in alt:
                print(f"  {i}. {alt['title']} ({alt.get('language', '')} | {alt.get('genre', '')})")
            else:
                print(
                    f"  {i}. {alt['movie_title']} — {alt['theatre_name']} ({alt['city']}) | "
                    f"{alt['show_date']} {alt['start_time']} | {alt['recommended_tier']} ₹{alt['estimated_ticket_total']:.2f}"
                )

    if state.get("status") == "awaiting_confirmation":
        ans = input("\nConfirm Booking? (yes/no): ").strip().lower()
        final_state = resume_confirmation(orchestrator, thread_id, ans)
        print("\n🤖 Assistant:", final_state.get("response", ""))


def _run_booking_history():
    name = input("\nFilter by Customer Name (blank for all): ").strip()
    bid = input("Filter by Booking ID (blank for all): ").strip()
    rows = get_booking_history(customer_name=name or None, booking_id=bid or None)
    if not rows:
        print("\nNo bookings found.")
        return
    print(f"\n========== 📋 BOOKING HISTORY ({len(rows)}) ==========\n")
    for b in rows:
        print(
            f"  {b['booking_id']} | {b.get('status', '')} | {b.get('customer', '')} | "
            f"{b.get('movie', '')} | {b.get('date', '')} {b.get('time', '')} | "
            f"Seats: {', '.join(b.get('seats', []))} | ₹{float(b.get('amount', 0)):.2f}"
        )


def _run_modify_booking():
    bid = input("\nEnter Booking ID to modify: ").strip()
    raw_show = input("New Show ID (blank to keep current): ").strip()
    raw_seats = input("New comma-separated Seats (blank to keep current): ").strip()
    raw_food = input("Add Food IDs comma-separated (blank to skip): ").strip()

    new_show_id = int(raw_show) if raw_show.isdigit() else None
    new_seats = [s.strip() for s in raw_seats.split(",") if s.strip()] if raw_seats else None
    add_food = [int(x.strip()) for x in raw_food.split(",") if x.strip().isdigit()] if raw_food else None

    res = modify_booking(bid, new_show_id=new_show_id, new_seat_numbers=new_seats, add_food_ids=add_food)
    print("\n" + ("✅ " if res["ok"] else "❌ ") + res["message"])


def _run_cancel_booking():
    bid = input("\nEnter Booking ID to cancel: ").strip()
    res = cancel_booking(bid)
    print("\n" + ("✅ " if res["ok"] else "❌ ") + res["message"])


def _run_rag_search():
    query = input("\nSearch movies or theatres (e.g. 'funny Hindi under 2.5 hours' or 'IMAX Noida'): ").strip()
    if not query:
        return
    movies = search_movies_rag(query, top_k=5)
    theatres = search_theatres_rag(query, top_k=3)
    print("\n🎬 Matching Movies:")
    for m in movies:
        print(f"  - {m['title']} ({m['language']} | {m['genre']} | {m['duration']} min | {m['status']})")
    print("\n🏛️ Matching Theatres:")
    for t in theatres:
        print(f"  - {t['theatre_name']} ({t['city']}) | Formats: {', '.join(t.get('formats', []))}")


def main():
    session = 0

    while True:
        print("\n========== 🎬 PVR AGENT AI ==========")
        print("  1. Guided Ticket Booking")
        print("  2. AI Assistant Booking (NLP + Memory + RAG)")
        print("  3. View Booking History")
        print("  4. Modify / Reschedule Booking")
        print("  5. Cancel Booking & Refund")
        print("  6. Search Movies & Theatres (RAG)")
        print("  7. Sync Data to SQLite (data/pvr.db)")
        print("  8. Exit")
        print("=" * 37)

        choice = input("\nSelect Option (1-8): ").strip()
        if choice == "1":
            session += 1
            _run_guided_booking(session)
        elif choice == "2":
            _run_ai_assistant()
        elif choice == "3":
            _run_booking_history()
        elif choice == "4":
            _run_modify_booking()
        elif choice == "5":
            _run_cancel_booking()
        elif choice == "6":
            _run_rag_search()
        elif choice == "7":
            sync_json_to_sqlite()
            print("\n✅ Synced all JSON data into SQLite (data/pvr.db).")
        elif choice in ("8", "exit", "quit", "q"):
            print("\nThank you for visiting PVR! 🎬🍿\n")
            return
        else:
            print("❌ Please enter a number from 1 to 8.")


if __name__ == "__main__":
    main()