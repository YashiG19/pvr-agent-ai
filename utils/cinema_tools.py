from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import os
import re

from utils.loader import load_json

ROW_PREFERENCE_ORDER = ["E", "F", "C", "D", "G", "H", "B", "A"]
TWO_PLACES = Decimal("0.01")


def _parse_seat_coord(seat_number):
    match = re.match(r"^([A-Za-z]+)(\d+)$", str(seat_number).strip())
    if not match:
        return ("", 0)
    return (match.group(1).upper(), int(match.group(2)))


def suggest_best_seats(show_id, count, preferred_type=None, booked_seat_ids=None, data_dir="data"):
    """Pick the best adjacent seats prioritizing preferred tier, center rows, middle cols, and no orphan gaps."""
    if count <= 0:
        return {"seats": [], "is_adjacent": False, "reason": "Requested seat count must be positive."}

    shows = load_json(os.path.join(data_dir, "shows.json")).get("shows", [])
    show = next((s for s in shows if s["show_id"] == show_id), None)
    if not show:
        return {"seats": [], "is_adjacent": False, "reason": f"Show {show_id} not found."}

    screen_id = show["screen_id"]
    seats_data = load_json(os.path.join(data_dir, "seats.json")).get("seats", [])
    screen_seats = [s for s in seats_data if s["screen_id"] == screen_id]

    if booked_seat_ids is None:
        bs_data = load_json(os.path.join(data_dir, "booking_seats.json")).get("booking_seats", [])
        booked_seat_ids = {e["seat_id"] for e in bs_data if e.get("show_id") == show_id}

    available = [s for s in screen_seats if s["seat_id"] not in booked_seat_ids]
    if len(available) < count:
        return {
            "seats": [],
            "is_adjacent": False,
            "reason": f"Only {len(available)} seat(s) available for show {show_id}.",
        }

    # Group by row label
    all_rows = defaultdict(list)
    avail_rows = defaultdict(list)
    for s in screen_seats:
        row_label, col = _parse_seat_coord(s["seat_number"])
        all_rows[row_label].append((col, s))
        if s["seat_id"] not in booked_seat_ids:
            avail_rows[row_label].append((col, s))

    pref = (preferred_type or "").strip().lower()
    best_score = None
    best_block = None
    best_reason = ""

    for row_label, row_entries in avail_rows.items():
        row_entries.sort(key=lambda item: item[0])
        full_cols = [c for c, _ in all_rows[row_label]]
        center_col = (min(full_cols) + max(full_cols)) / 2.0 if full_cols else 2.5
        avail_col_set = {c for c, _ in row_entries}

        row_rank = ROW_PREFERENCE_ORDER.index(row_label) if row_label in ROW_PREFERENCE_ORDER else len(ROW_PREFERENCE_ORDER)

        # Evaluate every contiguous window of length `count`
        for i in range(len(row_entries) - count + 1):
            block = row_entries[i : i + count]
            cols = [c for c, _ in block]
            if cols[-1] - cols[0] != count - 1:
                continue  # not contiguous

            block_seats = [s for _, s in block]
            tier_match = 1 if (pref and all(s["seat_type"].lower() == pref for s in block_seats)) else 0

            avg_col = sum(cols) / len(cols)
            center_dist = abs(avg_col - center_col)

            # Orphan single-seat gap penalty
            orphan_penalty = 0
            left_free = (cols[0] - 1) in avail_col_set
            left_after_free = (cols[0] - 2) in avail_col_set
            if left_free and not left_after_free:
                orphan_penalty += 1

            right_free = (cols[-1] + 1) in avail_col_set
            right_after_free = (cols[-1] + 2) in avail_col_set
            if right_free and not right_after_free:
                orphan_penalty += 1

            # Higher score is better
            score = (
                tier_match * 100
                - orphan_penalty * 15
                - row_rank * 4
                - center_dist * 3
            )
            if best_score is None or score > best_score:
                best_score = score
                best_block = block_seats
                tier_note = f"matching {block_seats[0]['seat_type']} tier" if tier_match else f"in {block_seats[0]['seat_type']} tier"
                best_reason = (
                    f"Adjacent center seats in row {row_label} ({tier_note})"
                    + (" without leaving a single-seat gap." if orphan_penalty == 0 else ".")
                )

    if best_block:
        return {"seats": best_block, "is_adjacent": True, "reason": best_reason}

    # Fallback: prefer matching tier first, then center rows
    available.sort(
        key=lambda s: (
            0 if (pref and s["seat_type"].lower() == pref) else 1,
            ROW_PREFERENCE_ORDER.index(_parse_seat_coord(s["seat_number"])[0])
            if _parse_seat_coord(s["seat_number"])[0] in ROW_PREFERENCE_ORDER
            else 99,
            _parse_seat_coord(s["seat_number"])[1],
        )
    )
    chosen = available[:count]
    return {
        "seats": chosen,
        "is_adjacent": False,
        "reason": "No contiguous block left; picked best available seats across rows.",
    }


def find_booking_alternatives(
    movie_id=None,
    city=None,
    show_date=None,
    tickets=1,
    max_budget=None,
    exclude_show_id=None,
    data_dir="data",
):
    """Find alternative shows, theatres, and cheaper seat tiers when full or over budget."""
    shows = load_json(os.path.join(data_dir, "shows.json")).get("shows", [])
    screens = {s["screen_id"]: s for s in load_json(os.path.join(data_dir, "screens.json")).get("screens", [])}
    theatres = {t["theatre_id"]: t for t in load_json(os.path.join(data_dir, "theatres.json")).get("theatres", [])}
    movies = {m["movie_id"]: m for m in load_json(os.path.join(data_dir, "movies.json")).get("movies", [])}
    seats = load_json(os.path.join(data_dir, "seats.json")).get("seats", [])
    booking_seats = load_json(os.path.join(data_dir, "booking_seats.json")).get("booking_seats", [])

    seats_by_screen = defaultdict(list)
    for s in seats:
        seats_by_screen[s["screen_id"]].append(s)

    booked_by_show = defaultdict(set)
    for bs in booking_seats:
        booked_by_show[bs["show_id"]].add(bs["seat_id"])

    city_norm = (city or "").strip().lower()
    budget_dec = Decimal(str(max_budget)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP) if max_budget else None

    alternatives = []
    for sh in shows:
        if exclude_show_id and sh["show_id"] == exclude_show_id:
            continue
        if movie_id is not None and sh["movie_id"] != movie_id:
            continue
        sc = screens.get(sh["screen_id"])
        if not sc:
            continue
        th = theatres.get(sc["theatre_id"])
        if not th:
            continue
        if city_norm and th["city"].lower() != city_norm:
            continue

        free_seats = [s for s in seats_by_screen[sh["screen_id"]] if s["seat_id"] not in booked_by_show[sh["show_id"]]]
        if len(free_seats) < tickets:
            continue

        # Cheapest seat tier that can satisfy `tickets`
        by_tier = defaultdict(list)
        for s in free_seats:
            by_tier[s["seat_type"]].append(s)

        tier_options = []
        for tier, tier_seats in by_tier.items():
            if len(tier_seats) >= tickets:
                price = Decimal(str(tier_seats[0]["price"]))
                total = (price * tickets).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
                if budget_dec is None or total <= budget_dec:
                    tier_options.append((float(total), tier))

        if not tier_options:
            continue
        tier_options.sort(key=lambda x: x[0])
        est_total, best_tier = tier_options[0]

        same_date_score = 0 if (show_date and sh["show_date"] == show_date) else 1
        alternatives.append(
            {
                "show_id": sh["show_id"],
                "movie_id": sh["movie_id"],
                "movie_title": movies.get(sh["movie_id"], {}).get("title", ""),
                "theatre_name": th["theatre_name"],
                "city": th["city"],
                "screen_name": sc["screen_name"],
                "format": sc.get("format", "2D"),
                "show_date": sh["show_date"],
                "start_time": sh["start_time"],
                "available_count": len(free_seats),
                "recommended_tier": best_tier,
                "estimated_ticket_total": est_total,
                "_sort": (same_date_score, est_total, sh["show_date"], sh["start_time"]),
            }
        )

    alternatives.sort(key=lambda x: x["_sort"])
    for alt in alternatives:
        alt.pop("_sort", None)
    return alternatives[:5]
