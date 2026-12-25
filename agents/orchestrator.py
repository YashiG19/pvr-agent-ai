from datetime import date, timedelta
import json
import os
import re
from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agents.tools import (
    commit_booking_data,
    compute_bill_data,
    find_best_offer_data,
    get_shows_data,
    search_movies_data,
)
from utils.cinema_tools import find_booking_alternatives, suggest_best_seats
from utils.db import get_user_profile, upsert_user_profile
from utils.loader import load_json
from utils.rag import search_movies_rag, search_theatres_rag


class AssistantState(TypedDict):
    user_request: str
    customer_name: str
    is_student: bool
    payment_method: str
    city: str
    movie_query: str
    show_date: str
    tickets: int
    seat_type: str
    max_budget: float
    include_food: bool
    plan: dict
    alternatives: list
    status: str
    response: str
    booking: dict
    payment: dict
    ticket_path: str


def _parse_with_openai_if_available(text):
    """Optional LLM constraint extractor when OPENAI_API_KEY is configured."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract movie booking constraints as JSON with keys: "
                        "city, movie_query, show_date (YYYY-MM-DD or ''), tickets (int), "
                        "seat_type (Silver/Gold/Platinum/Recliner or ''), max_budget (float or 0), "
                        "include_food (bool), payment_method (Card/UPI/Cash/Net Banking or ''), is_student (bool or null)."
                    ),
                },
                {"role": "user", "content": text},
            ],
        )
        return json.loads(resp.choices[0].message.content)
    except Exception:
        return None


def _next_weekday(target_weekday, ref_date=None):
    base = ref_date or date.today()
    days_ahead = (target_weekday - base.weekday()) % 7
    return (base + timedelta(days=days_ahead)).isoformat()


def parse_booking_request(text, data_dir="data", profile=None):
    """Parse natural-language booking request using OpenAI if configured, else deterministic NLP rules."""
    profile = profile or {}
    parsed = _parse_with_openai_if_available(text)
    if parsed:
        return {
            "city": parsed.get("city") or profile.get("preferred_city", ""),
            "movie_query": parsed.get("movie_query", ""),
            "show_date": parsed.get("show_date", ""),
            "tickets": int(parsed.get("tickets") or 1),
            "seat_type": parsed.get("seat_type") or profile.get("preferred_seat_type", ""),
            "max_budget": float(parsed.get("max_budget") or 0.0),
            "include_food": bool(parsed.get("include_food", False)),
            "payment_method": parsed.get("payment_method") or profile.get("preferred_payment_method", "UPI"),
            "is_student": (
                bool(parsed["is_student"])
                if parsed.get("is_student") is not None
                else bool(profile.get("is_student", False))
            ),
        }

    q = text.lower()
    theatres = load_json(os.path.join(data_dir, "theatres.json")).get("theatres", [])
    movies = load_json(os.path.join(data_dir, "movies.json")).get("movies", [])

    # City
    city = profile.get("preferred_city", "")
    for t in theatres:
        if t["city"].lower() in q:
            city = t["city"]
            break

    # Explicit title match first
    movie_query = ""
    for m in movies:
        if m["title"].lower() in q:
            movie_query = m["title"]
            break
    if not movie_query:
        for keyword in [
            "dune", "interstellar", "stree", "kantara", "deadpool", "superman",
            "saiyaara", "war 2", "pushpa", "singham", "avatar", "jurassic",
            "mission impossible", "spider-man", "avengers", "fantastic four",
            "bhool bhulaiyaa", "sci-fi", "comedy", "horror", "action", "animation",
            "romance", "funny", "family",
        ]:
            if keyword in q:
                movie_query = keyword
                break

    # Date
    show_date = ""
    m_date = re.search(r"(\d{4}-\d{2}-\d{2})", q)
    if m_date:
        show_date = m_date.group(1)
    elif "saturday" in q or "sat " in q:
        show_date = _next_weekday(5)
    elif "sunday" in q or "sun " in q:
        show_date = _next_weekday(6)
    elif "tomorrow" in q:
        show_date = (date.today() + timedelta(days=1)).isoformat()

    # Tickets (handles "2 seats", "2 tickets", "2 Platinum seats", etc.)
    tickets = 1
    m_tix = re.search(
        r"(\d+)\s*(?:(?:silver|gold|platinum|recliner)\s+)?(?:ticket|tickets|seat|seats)",
        q,
    )
    if m_tix:
        tickets = max(1, int(m_tix.group(1)))

    # Seat type
    seat_type = profile.get("preferred_seat_type", "")
    for tier in ["recliner", "platinum", "gold", "silver"]:
        if tier in q:
            seat_type = tier.capitalize()
            break

    # Budget
    max_budget = 0.0
    m_budget = re.search(r"(?:under|below|budget|max)\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)", q)
    if m_budget:
        max_budget = float(m_budget.group(1))

    # Food / student / payment
    include_food = any(w in q for w in ("popcorn", "combo", "food", "nachos", "coke", "snack"))
    is_student = True if "student" in q else bool(profile.get("is_student", False))
    payment_method = profile.get("preferred_payment_method", "UPI")
    if "card" in q or "credit" in q:
        payment_method = "Card"
    elif "cash" in q:
        payment_method = "Cash"
    elif "upi" in q:
        payment_method = "UPI"

    return {
        "city": city,
        "movie_query": movie_query or text,
        "show_date": show_date,
        "tickets": tickets,
        "seat_type": seat_type,
        "max_budget": max_budget,
        "include_food": include_food,
        "payment_method": payment_method,
        "is_student": is_student,
    }


def _select_combo_for_group(tickets, max_food_budget=None, data_dir="data"):
    food_items = [
        f for f in load_json(os.path.join(data_dir, "food.json")).get("food", [])
        if f.get("available", 1)
    ]
    combos = [f for f in food_items if f.get("category") == "Combo"]
    if max_food_budget is not None:
        affordable = [f for f in combos if float(f["price"]) <= max_food_budget]
        if affordable:
            affordable.sort(key=lambda x: x["price"], reverse=True)
            return [affordable[0]]
        cheap = sorted(food_items, key=lambda x: x["price"])
        if cheap and float(cheap[0]["price"]) <= max_food_budget:
            return [cheap[0]]
        return []
    if tickets <= 2:
        preferred = next((f for f in combos if "couple" in f["item_name"].lower()), None)
        return [preferred] if preferred else combos[:1]
    preferred = next((f for f in combos if "family" in f["item_name"].lower()), None)
    return [preferred] if preferred else combos[:1]


def build_agent_orchestrator(data_dir="data", db_path="data/pvr.db", ticket_dir="tickets"):
    """Compile a LangGraph agentic orchestrator with memory, RAG recovery, re-planning, and HITL interrupt."""

    def load_memory_and_parse(state: AssistantState):
        profile = get_user_profile(state.get("customer_name", ""), db_path=db_path) if state.get("customer_name") else {}
        extracted = parse_booking_request(state["user_request"], data_dir=data_dir, profile=profile)
        return {
            "city": state.get("city") or extracted["city"],
            "movie_query": state.get("movie_query") or extracted["movie_query"],
            "show_date": state.get("show_date") or extracted["show_date"],
            "tickets": state.get("tickets") or extracted["tickets"],
            "seat_type": state.get("seat_type") or extracted["seat_type"],
            "max_budget": state.get("max_budget") or extracted["max_budget"],
            "include_food": state.get("include_food") if state.get("include_food") is not None else extracted["include_food"],
            "payment_method": state.get("payment_method") or extracted["payment_method"],
            "is_student": state.get("is_student") if state.get("is_student") is not None else extracted["is_student"],
        }

    def plan_and_recover(state: AssistantState):
        query = state["movie_query"]
        matches = search_movies_rag(query, top_k=3, only_now_showing=False, data_dir=data_dir)
        if not matches:
            return {
                "status": "needs_recovery",
                "plan": {},
                "alternatives": search_movies_data(only_now_showing=True, data_dir=data_dir)[:3],
                "response": f"No movie matched '{query}'. Here are popular Now Showing options.",
            }

        top_movie = matches[0]
        if top_movie.get("status", "").lower() != "now showing":
            similar = search_movies_rag(
                f"{top_movie.get('genre', '')} {top_movie.get('language', '')} {' '.join(top_movie.get('tags', []))}",
                top_k=3,
                only_now_showing=True,
                data_dir=data_dir,
            )
            return {
                "status": "coming_soon_recovered",
                "plan": {},
                "alternatives": similar,
                "response": (
                    f"'{top_movie['title']}' is Coming Soon (releasing {top_movie.get('release_date', 'TBA')}). "
                    f"Similar Now Showing picks: {', '.join(m['title'] for m in similar)}."
                ),
            }

        city = state.get("city", "")
        shows = get_shows_data(
            movie_id=top_movie["movie_id"],
            city=city or None,
            show_date=state.get("show_date") or None,
            data_dir=data_dir,
        )
        if not shows:
            # Re-plan: drop date restriction first, then city restriction
            alts = find_booking_alternatives(
                movie_id=top_movie["movie_id"],
                city=city or None,
                tickets=state["tickets"],
                max_budget=state["max_budget"] or None,
                data_dir=data_dir,
            )
            if not alts:
                alts = find_booking_alternatives(
                    movie_id=top_movie["movie_id"],
                    tickets=state["tickets"],
                    max_budget=state["max_budget"] or None,
                    data_dir=data_dir,
                )
            return {
                "status": "no_shows_recovered",
                "plan": {},
                "alternatives": alts,
                "response": (
                    f"No shows found for '{top_movie['title']}'"
                    f"{' in ' + city if city else ''}"
                    f"{' on ' + state['show_date'] if state.get('show_date') else ''}. "
                    f"Found {len(alts)} alternative show(s)."
                ),
            }

        # Pick best theatre matching format cues (e.g. IMAX/Dolby) if user mentioned any
        theatre_matches = search_theatres_rag(state["user_request"], city=shows[0]["city"], top_k=5, data_dir=data_dir)
        theatre_rank = {t["theatre_id"]: idx for idx, t in enumerate(theatre_matches)}
        shows.sort(key=lambda s: (theatre_rank.get(s["theatre_id"], 99), s["show_date"], s["start_time"]))

        chosen_show = None
        seat_pick = None
        for sh in shows:
            pick = suggest_best_seats(
                sh["show_id"],
                state["tickets"],
                preferred_type=state.get("seat_type") or None,
                data_dir=data_dir,
            )
            if pick["seats"]:
                chosen_show = sh
                seat_pick = pick
                break

        if not chosen_show:
            alts = find_booking_alternatives(
                movie_id=top_movie["movie_id"],
                city=city or None,
                tickets=state["tickets"],
                max_budget=state["max_budget"] or None,
                data_dir=data_dir,
            )
            return {
                "status": "sold_out_recovered",
                "plan": {},
                "alternatives": alts,
                "response": f"Requested shows for '{top_movie['title']}' are full. Found {len(alts)} alternative(s).",
            }

        customer = {
            "name": state.get("customer_name") or "Guest",
            "city": chosen_show["city"],
            "date": chosen_show["show_date"],
            "tickets": state["tickets"],
            "seat_type": seat_pick["seats"][0]["seat_type"],
            "is_student": bool(state.get("is_student", False)),
            "payment_method": state.get("payment_method") or "UPI",
        }
        theatre = {
            "theatre_id": chosen_show["theatre_id"],
            "theatre_name": chosen_show["theatre_name"],
            "city": chosen_show["city"],
        }

        ticket_only_bill = compute_bill_data(seat_pick["seats"], [], None)
        food = []
        if state.get("include_food"):
            rem_budget = (
                state["max_budget"] - ticket_only_bill["subtotal"]
                if state.get("max_budget", 0) > 0
                else None
            )
            food = _select_combo_for_group(state["tickets"], max_food_budget=rem_budget, data_dir=data_dir)

        prelim_bill = compute_bill_data(seat_pick["seats"], food, None)
        offer = find_best_offer_data(prelim_bill["subtotal"], chosen_show["show_date"], customer, data_dir=data_dir)
        bill = compute_bill_data(seat_pick["seats"], food, offer)

        # Budget guardrail recovery
        if state.get("max_budget", 0) > 0 and bill["final_amount"] > state["max_budget"]:
            alts = find_booking_alternatives(
                movie_id=top_movie["movie_id"],
                city=chosen_show["city"],
                show_date=chosen_show["show_date"],
                tickets=state["tickets"],
                max_budget=state["max_budget"],
                exclude_show_id=chosen_show["show_id"],
                data_dir=data_dir,
            )
            return {
                "status": "over_budget_recovered",
                "plan": {},
                "alternatives": alts,
                "response": (
                    f"Best plan total ₹{bill['final_amount']:.2f} exceeds budget ₹{state['max_budget']:.2f}. "
                    f"Suggested {len(alts)} cheaper option(s)."
                ),
            }

        plan = {
            "customer": customer,
            "movie": top_movie,
            "theatre": theatre,
            "show": chosen_show,
            "seats": seat_pick["seats"],
            "seat_reason": seat_pick["reason"],
            "food": food,
            "offer": offer,
            "bill": bill,
        }
        return {
            "status": "awaiting_confirmation",
            "plan": plan,
            "alternatives": [],
            "response": (
                f"Proposed: {top_movie['title']} at {chosen_show['theatre_name']} ({chosen_show['city']}, "
                f"{chosen_show['format']}) on {chosen_show['show_date']} {chosen_show['start_time']} | "
                f"Seats: {', '.join(s['seat_number'] for s in seat_pick['seats'])} | "
                f"Total: ₹{bill['final_amount']:.2f}"
                + (f" (Offer: {offer['offer_name']})" if offer else "")
            ),
        }

    def route_after_plan(state: AssistantState):
        return "confirm_and_commit" if state.get("status") == "awaiting_confirmation" else END

    def confirm_and_commit(state: AssistantState):
        plan = state["plan"]
        decision = interrupt({
            "question": "Confirm this booking? (yes/no)",
            "summary": state["response"],
            "bill": plan["bill"],
        })
        approved = str(decision).strip().lower() in ("yes", "y", "true", "confirm")
        if not approved:
            return {
                "status": "cancelled",
                "booking": {},
                "payment": {},
                "response": "Booking cancelled by user. No seats or payments were committed.",
            }

        result = commit_booking_data(
            customer=plan["customer"],
            movie=plan["movie"],
            theatre=plan["theatre"],
            show=plan["show"],
            seats=plan["seats"],
            food=plan["food"],
            offer=plan["offer"],
            bill=plan["bill"],
            data_dir=data_dir,
            ticket_dir=ticket_dir,
        )
        if not result["ok"]:
            return {"status": "conflict", "response": result["message"]}

        # Save long-term user memory
        upsert_user_profile(
            customer_name=plan["customer"]["name"],
            city=plan["customer"]["city"],
            seat_type=plan["customer"]["seat_type"],
            is_student=plan["customer"]["is_student"],
            payment_method=plan["customer"]["payment_method"],
            favorite_genres=[plan["movie"].get("genre", "")],
            db_path=db_path,
        )
        return {
            "status": "confirmed",
            "booking": result["booking"],
            "payment": result["payment"],
            "ticket_path": result["ticket_path"],
            "response": (
                f"Booking confirmed! ID: {result['booking']['booking_id']} | "
                f"Payment: {result['payment']['payment_id']} | "
                f"E-Ticket: {result['ticket_path']}"
            ),
        }

    builder = StateGraph(AssistantState)
    builder.add_node("parse", load_memory_and_parse)
    builder.add_node("plan", plan_and_recover)
    builder.add_node("confirm_and_commit", confirm_and_commit)

    builder.add_edge(START, "parse")
    builder.add_edge("parse", "plan")
    builder.add_conditional_edges("plan", route_after_plan, {"confirm_and_commit": "confirm_and_commit", END: END})
    builder.add_edge("confirm_and_commit", END)

    return builder.compile(checkpointer=MemorySaver())


def resume_confirmation(orchestrator, thread_id, decision):
    """Resume a paused HITL booking confirmation."""
    return orchestrator.invoke(Command(resume=decision), config={"configurable": {"thread_id": thread_id}})
