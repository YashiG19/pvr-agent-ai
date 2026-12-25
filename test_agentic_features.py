from datetime import datetime, timedelta
import os
import shutil
import sqlite3
import tempfile
import unittest
import uuid

from agents.lifecycle_agent import calculate_refund_amount, cancel_booking, get_booking_history, modify_booking
from agents.orchestrator import build_agent_orchestrator, resume_confirmation
from agents.tools import LANGCHAIN_TOOLS, commit_booking_data, compute_bill_data, get_shows_data
from utils.cinema_tools import find_booking_alternatives, suggest_best_seats
from utils.db import (
    get_active_held_seat_ids,
    get_user_profile,
    release_expired_holds,
    reserve_seat_hold,
    sync_json_to_sqlite,
    upsert_user_profile,
)
from utils.loader import load_json
from utils.rag import search_movies_rag, search_theatres_rag
from utils.ticket_generator import generate_html_ticket

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
REAL_DATA_DIR = os.path.join(PROJECT_ROOT, "data")


class TestAgenticFeatures(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="pvr_agentic_")
        self.data_dir = os.path.join(self.temp_dir, "data")
        self.ticket_dir = os.path.join(self.temp_dir, "tickets")
        self.db_path = os.path.join(self.data_dir, "pvr.db")
        shutil.copytree(REAL_DATA_DIR, self.data_dir)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_sqlite_sync_unique_constraint_and_holds(self):
        sync_json_to_sqlite(data_dir=self.data_dir, db_path=self.db_path)

        # Verify UNIQUE(show_id, seat_id) prevents double-booking at DB level
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO bookings (booking_id, customer, amount, status) VALUES (?, ?, ?, ?)",
                    ("BK1001", "Alice", 500.0, "Confirmed"),
                )
                conn.execute(
                    "INSERT INTO booking_seats (booking_id, show_id, seat_id, seat_number, seat_type, price) VALUES (?, ?, ?, ?, ?, ?)",
                    ("BK1001", 1, 17, "E1", "Platinum", 500.0),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                with conn:
                    conn.execute(
                        "INSERT INTO booking_seats (booking_id, show_id, seat_id, seat_number, seat_type, price) VALUES (?, ?, ?, ?, ?, ?)",
                        ("BK1001", 1, 17, "E1", "Platinum", 500.0),
                    )
        finally:
            conn.close()

        # Verify TTL seat hold reservation & expiry
        t0 = datetime(2026, 12, 26, 9, 0, 0)
        ok, conflicts = reserve_seat_hold(1, [18, 19], holder="u1", ttl_seconds=60, now=t0, db_path=self.db_path)
        self.assertTrue(ok)
        self.assertEqual(conflicts, [])

        ok2, conflicts2 = reserve_seat_hold(1, [18], holder="u2", ttl_seconds=60, now=t0, db_path=self.db_path)
        self.assertFalse(ok2)
        self.assertEqual(conflicts2, [18])

        self.assertEqual(get_active_held_seat_ids(1, exclude_holder="u2", now=t0, db_path=self.db_path), {18, 19})
        expired = release_expired_holds(now=t0 + timedelta(seconds=120), db_path=self.db_path)
        self.assertEqual(expired, 2)
        self.assertEqual(get_active_held_seat_ids(1, now=t0 + timedelta(seconds=120), db_path=self.db_path), set())

    def test_user_profile_long_term_memory(self):
        profile = upsert_user_profile(
            "Priya",
            city="Bangalore",
            seat_type="Platinum",
            is_student=True,
            payment_method="Card",
            favorite_genres=["Sci-Fi"],
            db_path=self.db_path,
        )
        self.assertEqual(profile["preferred_city"], "Bangalore")
        loaded = get_user_profile("priya", db_path=self.db_path)
        self.assertEqual(loaded["preferred_seat_type"], "Platinum")
        self.assertTrue(loaded["is_student"])
        self.assertIn("Sci-Fi", loaded["favorite_genres"])

    def test_best_seat_picker_and_alternatives(self):
        pick = suggest_best_seats(1, 2, preferred_type="Platinum", data_dir=self.data_dir)
        self.assertTrue(pick["is_adjacent"])
        # On a 4-seat row, E1/E2 (or E3/E4) avoids creating two single orphan seats
        self.assertIn([s["seat_number"] for s in pick["seats"]], (["E1", "E2"], ["E3", "E4"], ["F1", "F2"], ["F3", "F4"]))

        # If E1 and E4 are booked? No, book E2 so E1 is isolated — picker should choose F2, F3
        alts = find_booking_alternatives(
            movie_id=1,
            city="Delhi",
            show_date="2026-12-26",
            tickets=2,
            max_budget=600,
            data_dir=self.data_dir,
        )
        self.assertTrue(len(alts) > 0)
        self.assertTrue(all(a["estimated_ticket_total"] <= 600 for a in alts))

    def test_booking_lifecycle_create_modify_cancel_and_ticket(self):
        shows = get_shows_data(movie_id=1, city="Delhi", show_date="2026-12-26", data_dir=self.data_dir)
        show1 = shows[0]
        seats = suggest_best_seats(show1["show_id"], 2, preferred_type="Silver", data_dir=self.data_dir)["seats"]
        bill = compute_bill_data(seats, [], None)
        customer = {"name": "Riya", "city": "Delhi", "payment_method": "Card"}
        movie = {"movie_id": 1, "title": "Mission Impossible: The Final Reckoning"}
        theatre = {"theatre_id": 1, "theatre_name": "PVR Vegas", "city": "Delhi"}

        res = commit_booking_data(
            customer, movie, theatre, show1, seats, [], {}, bill,
            data_dir=self.data_dir, ticket_dir=self.ticket_dir,
        )
        self.assertTrue(res["ok"])
        bid = res["booking"]["booking_id"]
        self.assertTrue(os.path.exists(res["ticket_path"]))

        # History lookup
        hist = get_booking_history(customer_name="riya", data_dir=self.data_dir)
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["booking_id"], bid)

        # Modify: add food ID 4 (Coke ₹180) and swap to E1, E2
        mod = modify_booking(bid, new_seat_numbers=["E1", "E2"], add_food_ids=[4], data_dir=self.data_dir)
        self.assertTrue(mod["ok"])
        self.assertEqual(mod["booking"]["seats"], ["E1", "E2"])
        self.assertEqual(mod["booking"]["food"], ["Coke"])
        self.assertGreater(mod["amount_delta"], 0)

        # Refund policy check (>=24h -> 100%, 2-24h -> 75%, <2h -> 50%)
        amt = mod["new_amount"]
        r100, p100, _ = calculate_refund_amount(mod["booking"], now=datetime(2026, 12, 24, 10, 0))
        r75, p75, _ = calculate_refund_amount(mod["booking"], now=datetime(2026, 12, 26, 5, 0))
        r50, p50, _ = calculate_refund_amount(mod["booking"], now=datetime(2026, 12, 26, 9, 30))
        self.assertEqual((p100, p75, p50), (100.0, 75.0, 50.0))
        self.assertAlmostEqual(r100, amt, places=2)
        self.assertLess(r50, r75)

        # Cancel & verify seats released + payment refunded
        cancel_res = cancel_booking(bid, now=datetime(2026, 12, 24, 10, 0), data_dir=self.data_dir)
        self.assertTrue(cancel_res["ok"])
        self.assertEqual(cancel_res["released_seats"], 2)
        self.assertEqual(load_json(os.path.join(self.data_dir, "booking_seats.json"))["booking_seats"], [])
        payments = load_json(os.path.join(self.data_dir, "payments.json"))["payments"]
        self.assertEqual(payments[-1]["status"], "Refunded")

        # Duplicate cancel rejected
        self.assertFalse(cancel_booking(bid, data_dir=self.data_dir)["ok"])

        # Re-generate HTML ticket explicitly and verify QR markup present
        tpath = generate_html_ticket(cancel_res["booking"], output_dir=self.ticket_dir)
        with open(tpath, encoding="utf-8") as f:
            html_text = f.read()
        self.assertIn("Ticket QR", html_text)
        self.assertIn("Cancelled", html_text)

    def test_rag_and_langchain_tools_and_orchestrator_hitl(self):
        self.assertGreaterEqual(len(LANGCHAIN_TOOLS), 7)

        movies = search_movies_rag("space sci-fi IMAX", top_k=3, only_now_showing=True, data_dir=self.data_dir)
        self.assertTrue(any("Dune" in m["title"] or "Interstellar" in m["title"] for m in movies))

        theatres = search_theatres_rag("IMAX Dolby", city="Mumbai", top_k=2, data_dir=self.data_dir)
        self.assertEqual(theatres[0]["city"], "Mumbai")

        orch = build_agent_orchestrator(data_dir=self.data_dir, db_path=self.db_path, ticket_dir=self.ticket_dir)

        # Cancel path via HITL interrupt (War 2 plays in Mumbai on 2026-12-26)
        t_cancel = f"t-{uuid.uuid4().hex[:6]}"
        paused = orch.invoke(
            {
                "user_request": "Book 2 Gold seats for War 2 in Mumbai on 2026-12-26",
                "customer_name": "Karan",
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
            config={"configurable": {"thread_id": t_cancel}},
        )
        self.assertEqual(paused["status"], "awaiting_confirmation")
        self.assertEqual(len(paused["plan"]["seats"]), 2)
        cancelled = resume_confirmation(orch, t_cancel, "no")
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(load_json(os.path.join(self.data_dir, "bookings.json"))["bookings"], [])

        # Confirm path saves booking + e-ticket + long-term memory (Dune plays in Mumbai on 2026-12-27)
        t_ok = f"t-{uuid.uuid4().hex[:6]}"
        orch.invoke(
            {
                "user_request": "Book 2 Platinum seats for Dune in Mumbai on 2026-12-27 with combo",
                "customer_name": "Karan",
                "is_student": True,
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
            config={"configurable": {"thread_id": t_ok}},
        )
        confirmed = resume_confirmation(orch, t_ok, "yes")
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertTrue(os.path.exists(confirmed["ticket_path"]))
        profile = get_user_profile("Karan", db_path=self.db_path)
        self.assertEqual(profile["preferred_city"], "Mumbai")
        self.assertEqual(profile["preferred_seat_type"], "Platinum")


if __name__ == "__main__":
    unittest.main(verbosity=2)
