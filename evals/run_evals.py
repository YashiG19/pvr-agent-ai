import os
import shutil
import tempfile
import uuid

from agents.lifecycle_agent import cancel_booking
from agents.orchestrator import build_agent_orchestrator, resume_confirmation
from agents.tools import get_shows_data
from utils.cinema_tools import suggest_best_seats
from utils.loader import load_json
from utils.rag import search_movies_rag, search_theatres_rag

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_DATA_DIR = os.path.join(PROJECT_ROOT, "data")


def _run_eval_suite():
    temp_dir = tempfile.mkdtemp(prefix="pvr_eval_")
    data_dir = os.path.join(temp_dir, "data")
    ticket_dir = os.path.join(temp_dir, "tickets")
    db_path = os.path.join(temp_dir, "data", "pvr.db")
    shutil.copytree(REAL_DATA_DIR, data_dir)

    checks = []

    try:
        # 1. RAG movie retrieval accuracy (mood + language + duration)
        comedy = search_movies_rag("funny light comedy Hindi under 2.5 hours", top_k=3, only_now_showing=True, data_dir=data_dir)
        ok_rag_movie = bool(comedy) and comedy[0]["language"] == "Hindi" and comedy[0]["duration"] <= 150
        checks.append(("rag_hindi_comedy_under_150m", ok_rag_movie, comedy[0]["title"] if comedy else "none"))

        # 2. RAG theatre retrieval accuracy (format + city)
        imax_noida = search_theatres_rag("IMAX Dune", city="Noida", top_k=2, data_dir=data_dir)
        ok_rag_theatre = bool(imax_noida) and "IMAX" in imax_noida[0].get("formats", [])
        checks.append(("rag_imax_theatre_noida", ok_rag_theatre, imax_noida[0]["theatre_name"] if imax_noida else "none"))

        # 3. Grounding: orchestrator never hallucinates showtimes or prices (Dune plays in Mumbai on 2026-12-27)
        orch = build_agent_orchestrator(data_dir=data_dir, db_path=db_path, ticket_dir=ticket_dir)
        tid = f"eval-{uuid.uuid4().hex[:6]}"
        paused = orch.invoke(
            {
                "user_request": "Book 2 Platinum seats for Dune in Mumbai on 2026-12-27 with combo",
                "customer_name": "Eval User",
                "is_student": False,
                "payment_method": "Card",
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
            config={"configurable": {"thread_id": tid}},
        )
        plan = paused.get("plan", {})
        real_shows = {
            s["show_id"]
            for s in get_shows_data(movie_id=13, city="Mumbai", show_date="2026-12-27", data_dir=data_dir)
        }
        ok_grounding = (
            paused.get("status") == "awaiting_confirmation"
            and plan.get("show", {}).get("show_id") in real_shows
            and len(plan.get("seats", [])) == 2
        )
        checks.append(("orchestrator_no_hallucination", ok_grounding, paused.get("response", "")))

        # 4. HITL commit + seat release on cancel
        committed = resume_confirmation(orch, tid, "yes")
        bid = committed.get("booking", {}).get("booking_id", "")
        cancel_res = cancel_booking(bid, data_dir=data_dir)
        remaining_bs = load_json(os.path.join(data_dir, "booking_seats.json")).get("booking_seats", [])
        ok_lifecycle = (
            committed.get("status") == "confirmed"
            and os.path.exists(committed.get("ticket_path", ""))
            and cancel_res.get("ok") is True
            and remaining_bs == []
        )
        checks.append(("hitl_commit_ticket_and_cancel_release", ok_lifecycle, cancel_res.get("message", "")))

        # 5. Coming Soon recovery loop
        tid2 = f"eval-{uuid.uuid4().hex[:6]}"
        recovered = orch.invoke(
            {
                "user_request": "Book 2 seats for Avengers: Secret Wars in Delhi",
                "customer_name": "Eval User",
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
            config={"configurable": {"thread_id": tid2}},
        )
        ok_recovery = (
            recovered.get("status") == "coming_soon_recovered"
            and len(recovered.get("alternatives", [])) > 0
            and all(m.get("status") == "Now Showing" for m in recovered["alternatives"])
        )
        checks.append(("coming_soon_recovery_loop", ok_recovery, recovered.get("response", "")))

        # 6. Over-budget recovery loop
        tid3 = f"eval-{uuid.uuid4().hex[:6]}"
        budget_res = orch.invoke(
            {
                "user_request": "Book 2 Recliner seats for Mission Impossible in Delhi on 2026-12-26 under 900",
                "customer_name": "Eval User",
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
            config={"configurable": {"thread_id": tid3}},
        )
        ok_budget = (
            budget_res.get("status") == "over_budget_recovered"
            and all(a["estimated_ticket_total"] <= 900 for a in budget_res.get("alternatives", []))
        )
        checks.append(("over_budget_recovery_loop", ok_budget, budget_res.get("response", "")))

        # 7. Best-seat picker avoids orphan gaps and returns adjacent Platinum seats
        pick = suggest_best_seats(show_id=1, count=2, preferred_type="Platinum", data_dir=data_dir)
        nums = [s["seat_number"] for s in pick["seats"]]
        ok_seats = pick["is_adjacent"] is True and nums in (["E1", "E2"], ["E3", "E4"], ["F1", "F2"], ["F3", "F4"])
        checks.append(("best_seat_no_orphan_adjacent", ok_seats, f"{nums} ({pick['reason']})"))

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed = sum(1 for _, ok, _ in checks if ok)
    total = len(checks)
    print(f"\n========== AGENT EVAL RESULTS ({passed}/{total}) ==========")
    for name, ok, detail in checks:
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}: {detail}")
    print("=" * 51)
    return passed == total


if __name__ == "__main__":
    success = _run_eval_suite()
    raise SystemExit(0 if success else 1)
