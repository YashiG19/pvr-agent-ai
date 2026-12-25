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


def main():
    session = 0

    while True:
        session += 1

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

        print("\n")
        print("=" * 50)
        print(result.get("message", "Workflow Finished"))
        print("=" * 50)
        print("\n")

        while True:
            again = input("🎟️  Book Another Ticket? (yes/no): ").strip().lower()

            if again in ("yes", "y"):
                print("\n🔄 Starting New Session...\n")
                break

            if again in ("no", "n", "exit", "quit"):
                print("\n")
                print("=" * 50)
                print("  Thank you for visiting PVR! 🎬🍿")
                print("  See you next time!")
                print("=" * 50)
                print("\n")
                return

            print("Please enter 'yes' or 'no'")


if __name__ == "__main__":
    main()