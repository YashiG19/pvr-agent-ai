import copy
import json
import os
import shutil
import tempfile
import unittest
from io import StringIO
from unittest.mock import patch

import app
from agents.bill_agent import bill_agent
from agents.booking_agent import _next_id, booking_agent
from agents.customer_agent import customer_agent, get_available_seat_types
from agents.food_agent import food_agent
from agents.movie_agent import movie_agent
from agents.notification_agent import notification_agent
from agents.offer_agent import offer_agent
from agents.seat_agent import seat_agent
from agents.show_agent import show_agent
from agents.theatre_agent import theatre_agent
from utils.loader import load_json, save_json

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
REAL_DATA_DIR = os.path.join(PROJECT_ROOT, "data")


class TestBugFixes(unittest.TestCase):
    def setUp(self):
        self.orig_cwd = os.getcwd()
        self.temp_dir = tempfile.mkdtemp(prefix="pvr_test_")
        shutil.copytree(REAL_DATA_DIR, os.path.join(self.temp_dir, "data"))
        os.chdir(self.temp_dir)

    def tearDown(self):
        os.chdir(self.orig_cwd)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _base_state(self):
        return {
            "customer": {
                "name": "Test User",
                "city": "Delhi",
                "date": "2026-12-26",
                "tickets": 1,
                "seat_type": "Platinum",
                "is_student": False,
                "payment_method": "UPI",
            },
            "movie": {"movie_id": 1, "title": "Mission Impossible: The Final Reckoning"},
            "theatre": {"theatre_id": 1, "theatre_name": "PVR Vegas", "city": "Delhi"},
            "show": {
                "show_id": 1,
                "movie_id": 1,
                "screen_id": 1,
                "show_date": "2026-12-26",
                "start_time": "10:00",
                "screen_name": "Screen 1",
                "theatre_id": 1,
                "theatre_name": "PVR Vegas",
            },
            "seats": [],
            "food": [],
            "offer": {},
            "bill": {},
            "booking": {},
            "payment": {},
            "message": "",
        }

    def test_1_dynamic_platinum_seat_type_and_validation(self):
        seat_types = get_available_seat_types()
        self.assertIn("Platinum", seat_types)
        self.assertEqual(seat_types, ["Silver", "Gold", "Platinum", "Recliner"])

        # Invalid date, negative tickets, invalid seat type, invalid yes/no, invalid payment
        inputs = iter([
            "Alice",
            "Delhi",
            "2026-02-30",     # invalid calendar date
            "not-a-date",     # invalid format
            "2026-12-26",     # valid date
            "-2",             # negative tickets
            "abc",            # non-numeric tickets
            "2",              # valid tickets
            "Diamond",        # invalid seat type
            "Platinum",       # valid seat type
            "maybe",          # invalid student flag
            "yes",            # valid student flag
            "99",             # invalid payment option
            "Card",           # valid payment option
        ])
        with patch("builtins.input", side_effect=lambda _: next(inputs)), patch("sys.stdout", new=StringIO()):
            state = customer_agent(self._base_state())

        self.assertEqual(state["customer"]["date"], "2026-12-26")
        self.assertEqual(state["customer"]["tickets"], 2)
        self.assertEqual(state["customer"]["seat_type"], "Platinum")
        self.assertTrue(state["customer"]["is_student"])
        self.assertEqual(state["customer"]["payment_method"], "Card")

    def test_2_theatre_and_show_filtering(self):
        # Verify an unsupported city returns no theatres
        empty_city_state = self._base_state()
        empty_city_state["customer"]["city"] = "Atlantis"
        empty_city_state["theatre"] = {}
        with patch("sys.stdout", new=StringIO()):
            result = theatre_agent(empty_city_state)
        self.assertEqual(result["theatre"], {})

        # Verify movie 1 on 2026-12-26 in Delhi shows PVR Vegas and filters only its shows
        delhi_state = self._base_state()
        delhi_state["theatre"] = {}
        delhi_state["show"] = {}
        with patch("builtins.input", side_effect=["1"]), patch("sys.stdout", new=StringIO()):
            delhi_state = theatre_agent(delhi_state)
        self.assertEqual(delhi_state["theatre"]["theatre_id"], 1)

        with patch("builtins.input", side_effect=["1"]), patch("sys.stdout", new=StringIO()):
            delhi_state = show_agent(delhi_state)
        self.assertEqual(delhi_state["show"]["show_id"], 1)
        self.assertEqual(delhi_state["show"]["screen_name"], "Screen 1")

        # Verify Mumbai (newly added city) also works end-to-end with theatres
        mumbai_state = self._base_state()
        mumbai_state["customer"]["city"] = "Mumbai"
        mumbai_state["movie"] = {}
        mumbai_state["theatre"] = {}
        with patch("builtins.input", side_effect=["1"]), patch("sys.stdout", new=StringIO()):
            mumbai_state = theatre_agent(mumbai_state)
        self.assertEqual(mumbai_state["theatre"]["city"], "Mumbai")

        # Verify graph connects theatre between movie and show
        graph_edges = {(e.source, e.target) for e in app.workflow.get_graph().edges}
        self.assertIn(("movie", "theatre"), graph_edges)
        self.assertIn(("theatre", "show"), graph_edges)
        self.assertIn(("booking", "notification"), graph_edges)

    def test_3_cancel_does_not_write_files_and_releases_seats(self):
        before_bookings = load_json("data/bookings.json")
        before_booking_seats = load_json("data/booking_seats.json")
        before_payments = load_json("data/payments.json")
        before_seats = load_json("data/seats.json")

        state = self._base_state()
        state["seats"] = [
            {"seat_id": 17, "screen_id": 1, "seat_number": "E1", "seat_type": "Platinum", "price": 500}
        ]
        state["bill"] = {
            "ticket_total": 500.0,
            "food_total": 0.0,
            "subtotal": 500.0,
            "discount": 0.0,
            "final_amount": 500.0,
        }

        with patch("builtins.input", side_effect=["no"]), patch("sys.stdout", new=StringIO()):
            state = booking_agent(state)

        self.assertEqual(state["seats"], [])
        self.assertEqual(state["booking"], {})
        self.assertEqual(state["payment"], {})
        self.assertEqual(load_json("data/bookings.json"), before_bookings)
        self.assertEqual(load_json("data/booking_seats.json"), before_booking_seats)
        self.assertEqual(load_json("data/payments.json"), before_payments)
        self.assertEqual(load_json("data/seats.json"), before_seats)

    def test_4_per_show_seat_isolation(self):
        # Explicitly mark B1 as legacy "Booked" in temp seats.json to prove legacy flags are ignored
        seats_data = load_json("data/seats.json")
        for s in seats_data["seats"]:
            if s["screen_id"] == 1 and s["seat_number"] == "B1":
                s["status"] = "Booked"
                s["booking_id"] = "BK_LEGACY"
        save_json("data/seats.json", seats_data)
        seats_before = copy.deepcopy(load_json("data/seats.json"))
        booking_seats_before = copy.deepcopy(load_json("data/booking_seats.json"))

        # Book B1 for show 1 (10:00 AM on screen 1) — succeeds despite legacy seats.json flag
        s1 = self._base_state()
        with patch("builtins.input", side_effect=["B1"]), patch("sys.stdout", new=StringIO()):
            s1 = seat_agent(s1)
        self.assertEqual([x["seat_number"] for x in s1["seats"]], ["B1"])
        # seat_agent must NOT write to seats.json or booking_seats.json yet
        self.assertEqual(load_json("data/seats.json"), seats_before)
        self.assertEqual(load_json("data/booking_seats.json"), booking_seats_before)

        s1 = bill_agent(s1)
        with patch("builtins.input", side_effect=["yes"]), patch("sys.stdout", new=StringIO()):
            s1 = booking_agent(s1)
        self.assertTrue(s1["booking"]["booking_id"].startswith("BK"))
        self.assertEqual(load_json("data/seats.json"), seats_before)

        # Now B1 MUST still be available for show 2 (18:30 PM on the SAME screen 1)
        s2 = self._base_state()
        s2["show"] = dict(s2["show"], show_id=2, start_time="18:30")
        with patch("builtins.input", side_effect=["B1"]), patch("sys.stdout", new=StringIO()):
            s2 = seat_agent(s2)
        self.assertEqual([x["seat_number"] for x in s2["seats"]], ["B1"])

        # And B1 (just booked) MUST be rejected for show 1
        s1_dup = self._base_state()
        with patch("builtins.input", side_effect=["B1", "B2"]), patch("sys.stdout", new=StringIO()):
            s1_dup = seat_agent(s1_dup)
        self.assertEqual([x["seat_number"] for x in s1_dup["seats"]], ["B2"])

    def test_5_atomic_write_and_receipt(self):
        state = self._base_state()
        state["seats"] = [
            {"seat_id": 17, "screen_id": 1, "seat_number": "E1", "seat_type": "Platinum", "price": 500}
        ]
        state["food"] = [{"food_id": 2, "item_name": "Large Popcorn", "price": 420, "available": 1}]
        state["offer"] = {}
        state = bill_agent(state)

        with patch("builtins.input", side_effect=["yes"]), patch("sys.stdout", new=StringIO()):
            state = booking_agent(state)

        bookings = load_json("data/bookings.json")["bookings"]
        booking_seats = load_json("data/booking_seats.json")["booking_seats"]
        payments = load_json("data/payments.json")["payments"]

        bid = state["booking"]["booking_id"]
        pid = state["payment"]["payment_id"]

        self.assertEqual(bookings[-1]["booking_id"], bid)
        self.assertEqual(bookings[-1]["payment_id"], pid)
        self.assertEqual(booking_seats[-1]["booking_id"], bid)
        self.assertEqual(booking_seats[-1]["show_id"], 1)
        self.assertEqual(booking_seats[-1]["seat_id"], 17)
        self.assertEqual(payments[-1]["payment_id"], pid)
        self.assertEqual(payments[-1]["booking_id"], bid)

        # Ensure no leftover temp files
        leftovers = [f for f in os.listdir("data") if f.startswith(".tmp_")]
        self.assertEqual(leftovers, [])

        # Verify receipt contains key details
        buf = StringIO()
        with patch("sys.stdout", new=buf):
            state = notification_agent(state)
        output = buf.getvalue()
        self.assertIn(bid, output)
        self.assertIn(pid, output)
        self.assertIn("PVR Vegas", output)
        self.assertIn("Screen 1", output)
        self.assertIn("Final Amount", output)

    def test_6_offer_expiry_and_eligibility(self):
        # Seed a prior booking in temp copy so repeat-customer rules are tested
        save_json("data/bookings.json", {"bookings": [{"booking_id": "BK1001", "customer": "yashi", "amount": 500.0}]})

        # 2026-12-28 is a Monday (not weekend)
        # Repeat customer ("yashi"), non-student, Cash -> no offer -> {}
        s_none = self._base_state()
        s_none["show"]["show_date"] = "2026-12-28"
        s_none["customer"].update(name="yashi", date="2026-12-28", is_student=False, payment_method="Cash")
        s_none["seats"] = [{"seat_id": 1, "seat_number": "A1", "price": 1200}]
        s_none = offer_agent(s_none)
        self.assertIsInstance(s_none["offer"], dict)
        self.assertEqual(s_none["offer"], {})

        # Repeat customer + Student -> Student Offer (20%)
        s_student = copy.deepcopy(s_none)
        s_student["customer"]["is_student"] = True
        s_student = offer_agent(s_student)
        self.assertEqual(s_student["offer"]["offer_name"], "Student Offer")

        # Repeat customer + Card (non-student, weekday) -> Credit Card Cashback (10%)
        s_card = copy.deepcopy(s_none)
        s_card["customer"]["payment_method"] = "Card"
        s_card = offer_agent(s_card)
        self.assertEqual(s_card["offer"]["offer_name"], "Credit Card Cashback")

        # Repeat customer + Weekend (2026-12-26 is Saturday) -> Weekend Offer (15%)
        s_weekend = copy.deepcopy(s_none)
        s_weekend["show"]["show_date"] = "2026-12-26"
        s_weekend["customer"]["date"] = "2026-12-26"
        s_weekend = offer_agent(s_weekend)
        self.assertEqual(s_weekend["offer"]["offer_name"], "Weekend Offer")

        # New customer -> First Booking (25%)
        s_first = copy.deepcopy(s_none)
        s_first["customer"]["name"] = "Brand New User"
        s_first = offer_agent(s_first)
        self.assertEqual(s_first["offer"]["offer_name"], "First Booking")

        # Expired offer must be ignored
        offers = load_json("data/offers.json")
        for o in offers["offers"]:
            o["expiry_date"] = "2026-12-01"
        save_json("data/offers.json", offers)
        s_expired = offer_agent(copy.deepcopy(s_first))
        self.assertEqual(s_expired["offer"], {})

    def test_7_collision_safe_ids_and_decimal_rounding(self):
        # Gap in IDs: BK1001, BK1005 -> len=2, but next ID must be BK1006
        records = [{"booking_id": "BK1001"}, {"booking_id": "BK1005"}]
        self.assertEqual(_next_id(records, "booking_id", "BK", base=1000), "BK1006")
        self.assertEqual(_next_id([], "payment_id", "PAY", base=1000), "PAY1001")

        # Decimal ROUND_HALF_UP: 100.05 * 10% = 10.005 -> 10.01 (not banker's 10.00)
        state = self._base_state()
        state["seats"] = [{"seat_id": 1, "seat_number": "A1", "price": 100.05}]
        state["food"] = []
        state["offer"] = {"offer_name": "Test 10%", "discount_percent": 10}
        state = bill_agent(state)
        self.assertEqual(state["bill"]["discount"], 10.01)
        self.assertEqual(state["bill"]["final_amount"], 90.04)

    def test_8_coming_soon_rejection_and_food_validation(self):
        # Verify real Coming Soon movie (Spider-Man: Brand New Day) is rejected cleanly
        state = self._base_state()
        state["movie"] = {}
        with patch("builtins.input", side_effect=["Spider-Man: Brand New Day"]), patch("sys.stdout", new=StringIO()):
            state = movie_agent(state)
        self.assertEqual(state["movie"], {})
        self.assertIn("Coming Soon", state["message"])

        # Mark food item 1 unavailable and verify invalid/non-numeric/unavailable rejected
        food_data = load_json("data/food.json")
        for item in food_data["food"]:
            if item["food_id"] == 1:
                item["available"] = 0
        save_json("data/food.json", food_data)

        food_state = self._base_state()
        food_state["seats"] = [{"seat_id": 1, "seat_number": "A1", "price": 220}]
        inputs = iter([
            "abc",   # invalid menu choice
            "9",     # out of range menu choice
            "2",     # customize
            "1",     # unavailable food ID
            "999",   # non-existent food ID
            "x",     # non-numeric food ID
            "2,4",   # valid available food IDs
        ])
        with patch("builtins.input", side_effect=lambda _: next(inputs)), patch("sys.stdout", new=StringIO()):
            food_state = food_agent(food_state)
        self.assertEqual([f["food_id"] for f in food_state["food"]], [2, 4])


if __name__ == "__main__":
    unittest.main(verbosity=2)
