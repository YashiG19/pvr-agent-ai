from datetime import datetime, timedelta
import json
import os
import sqlite3

from utils.loader import load_json

DEFAULT_DB_PATH = "data/pvr.db"
DEFAULT_HOLD_TTL_SECONDS = 300  # 5 minutes

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS movies (
    movie_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    language TEXT,
    genre TEXT,
    duration INTEGER,
    rating TEXT,
    release_date TEXT,
    status TEXT,
    synopsis TEXT,
    tags_json TEXT
);

CREATE TABLE IF NOT EXISTS theatres (
    theatre_id INTEGER PRIMARY KEY,
    theatre_name TEXT NOT NULL,
    city TEXT NOT NULL,
    address TEXT,
    amenities_json TEXT
);

CREATE TABLE IF NOT EXISTS screens (
    screen_id INTEGER PRIMARY KEY,
    theatre_id INTEGER NOT NULL,
    screen_name TEXT NOT NULL,
    total_seats INTEGER,
    format TEXT,
    FOREIGN KEY (theatre_id) REFERENCES theatres(theatre_id)
);

CREATE TABLE IF NOT EXISTS seats (
    seat_id INTEGER PRIMARY KEY,
    screen_id INTEGER NOT NULL,
    seat_number TEXT NOT NULL,
    seat_type TEXT NOT NULL,
    price REAL NOT NULL,
    FOREIGN KEY (screen_id) REFERENCES screens(screen_id)
);

CREATE TABLE IF NOT EXISTS food (
    food_id INTEGER PRIMARY KEY,
    item_name TEXT NOT NULL,
    category TEXT,
    price REAL NOT NULL,
    available INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS offers (
    offer_id INTEGER PRIMARY KEY,
    offer_name TEXT NOT NULL,
    discount_percent REAL NOT NULL,
    minimum_amount REAL NOT NULL,
    expiry_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS shows (
    show_id INTEGER PRIMARY KEY,
    movie_id INTEGER NOT NULL,
    screen_id INTEGER NOT NULL,
    show_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT,
    FOREIGN KEY (movie_id) REFERENCES movies(movie_id),
    FOREIGN KEY (screen_id) REFERENCES screens(screen_id)
);

CREATE TABLE IF NOT EXISTS bookings (
    booking_id TEXT PRIMARY KEY,
    customer TEXT NOT NULL,
    city TEXT,
    movie TEXT,
    theatre TEXT,
    show_id INTEGER,
    date TEXT,
    time TEXT,
    screen TEXT,
    seats_json TEXT,
    food_json TEXT,
    offer TEXT,
    discount REAL DEFAULT 0,
    amount REAL NOT NULL,
    refund_amount REAL DEFAULT 0,
    payment_id TEXT,
    payment_method TEXT,
    status TEXT NOT NULL,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS booking_seats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id TEXT NOT NULL,
    show_id INTEGER NOT NULL,
    seat_id INTEGER NOT NULL,
    seat_number TEXT NOT NULL,
    seat_type TEXT,
    price REAL,
    UNIQUE(show_id, seat_id),
    FOREIGN KEY (booking_id) REFERENCES bookings(booking_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id TEXT PRIMARY KEY,
    booking_id TEXT NOT NULL,
    customer TEXT NOT NULL,
    amount REAL NOT NULL,
    refund_amount REAL DEFAULT 0,
    payment_method TEXT,
    status TEXT NOT NULL,
    paid_at TEXT,
    refunded_at TEXT,
    FOREIGN KEY (booking_id) REFERENCES bookings(booking_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS seat_holds (
    show_id INTEGER NOT NULL,
    seat_id INTEGER NOT NULL,
    holder TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    PRIMARY KEY (show_id, seat_id)
);

CREATE TABLE IF NOT EXISTS user_profiles (
    customer_key TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    preferred_city TEXT DEFAULT '',
    preferred_seat_type TEXT DEFAULT '',
    is_student INTEGER DEFAULT 0,
    preferred_payment_method TEXT DEFAULT '',
    favorite_genres_json TEXT DEFAULT '[]',
    updated_at TEXT NOT NULL
);
"""


def _connect(db_path=DEFAULT_DB_PATH):
    abs_path = os.path.abspath(db_path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    conn = sqlite3.connect(abs_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path=DEFAULT_DB_PATH):
    conn = _connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def sync_json_to_sqlite(data_dir="data", db_path=DEFAULT_DB_PATH):
    """Idempotently sync data/*.json into SQLite while preserving UNIQUE(show_id, seat_id)."""
    init_db(db_path)
    conn = _connect(db_path)
    try:
        with conn:
            movies = load_json(os.path.join(data_dir, "movies.json")).get("movies", [])
            for m in movies:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO movies
                    (movie_id, title, language, genre, duration, rating, release_date, status, synopsis, tags_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        m["movie_id"],
                        m["title"],
                        m.get("language", ""),
                        m.get("genre", ""),
                        m.get("duration", 0),
                        m.get("rating", ""),
                        m.get("release_date", ""),
                        m.get("status", "Now Showing"),
                        m.get("synopsis", ""),
                        json.dumps(m.get("tags", [])),
                    ),
                )

            theatres = load_json(os.path.join(data_dir, "theatres.json")).get("theatres", [])
            for t in theatres:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO theatres
                    (theatre_id, theatre_name, city, address, amenities_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        t["theatre_id"],
                        t["theatre_name"],
                        t["city"],
                        t.get("address", ""),
                        json.dumps(t.get("amenities", [])),
                    ),
                )

            screens = load_json(os.path.join(data_dir, "screens.json")).get("screens", [])
            for sc in screens:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO screens
                    (screen_id, theatre_id, screen_name, total_seats, format)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        sc["screen_id"],
                        sc["theatre_id"],
                        sc["screen_name"],
                        sc.get("total_seats", 0),
                        sc.get("format", "2D"),
                    ),
                )

            seats = load_json(os.path.join(data_dir, "seats.json")).get("seats", [])
            for s in seats:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO seats
                    (seat_id, screen_id, seat_number, seat_type, price)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (s["seat_id"], s["screen_id"], s["seat_number"], s["seat_type"], float(s["price"])),
                )

            food = load_json(os.path.join(data_dir, "food.json")).get("food", [])
            for f in food:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO food
                    (food_id, item_name, category, price, available)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (f["food_id"], f["item_name"], f.get("category", ""), float(f["price"]), int(f.get("available", 1))),
                )

            offers = load_json(os.path.join(data_dir, "offers.json")).get("offers", [])
            for o in offers:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO offers
                    (offer_id, offer_name, discount_percent, minimum_amount, expiry_date)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (o["offer_id"], o["offer_name"], float(o["discount_percent"]), float(o["minimum_amount"]), o["expiry_date"]),
                )

            shows = load_json(os.path.join(data_dir, "shows.json")).get("shows", [])
            for sh in shows:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO shows
                    (show_id, movie_id, screen_id, show_date, start_time, end_time)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (sh["show_id"], sh["movie_id"], sh["screen_id"], sh["show_date"], sh["start_time"], sh.get("end_time", "")),
                )

            # Sync transactional tables from JSON (source of truth during dual-write mode)
            conn.execute("DELETE FROM booking_seats")
            conn.execute("DELETE FROM payments")
            conn.execute("DELETE FROM bookings")

            bookings = load_json(os.path.join(data_dir, "bookings.json")).get("bookings", [])
            for b in bookings:
                conn.execute(
                    """
                    INSERT INTO bookings
                    (booking_id, customer, city, movie, theatre, show_id, date, time, screen,
                     seats_json, food_json, offer, discount, amount, refund_amount,
                     payment_id, payment_method, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        b["booking_id"],
                        b.get("customer", ""),
                        b.get("city", ""),
                        b.get("movie", ""),
                        b.get("theatre", ""),
                        b.get("show_id"),
                        b.get("date", ""),
                        b.get("time", ""),
                        b.get("screen", ""),
                        json.dumps(b.get("seats", [])),
                        json.dumps(b.get("food", [])),
                        b.get("offer", ""),
                        float(b.get("discount", 0.0)),
                        float(b.get("amount", 0.0)),
                        float(b.get("refund_amount", 0.0)),
                        b.get("payment_id", ""),
                        b.get("payment_method", ""),
                        b.get("status", "Confirmed"),
                        b.get("created_at", ""),
                    ),
                )

            booking_seats = load_json(os.path.join(data_dir, "booking_seats.json")).get("booking_seats", [])
            for bs in booking_seats:
                conn.execute(
                    """
                    INSERT INTO booking_seats
                    (booking_id, show_id, seat_id, seat_number, seat_type, price)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bs["booking_id"],
                        bs["show_id"],
                        bs["seat_id"],
                        bs["seat_number"],
                        bs.get("seat_type", ""),
                        float(bs.get("price", 0.0)),
                    ),
                )

            payments = load_json(os.path.join(data_dir, "payments.json")).get("payments", [])
            for p in payments:
                conn.execute(
                    """
                    INSERT INTO payments
                    (payment_id, booking_id, customer, amount, refund_amount, payment_method, status, paid_at, refunded_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        p["payment_id"],
                        p["booking_id"],
                        p.get("customer", ""),
                        float(p.get("amount", 0.0)),
                        float(p.get("refund_amount", 0.0)),
                        p.get("payment_method", ""),
                        p.get("status", "Success"),
                        p.get("paid_at", ""),
                        p.get("refunded_at", ""),
                    ),
                )
    finally:
        conn.close()


def release_expired_holds(now=None, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    now_str = (now or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute("DELETE FROM seat_holds WHERE expires_at <= ?", (now_str,))
            return cur.rowcount
    finally:
        conn.close()


def get_active_held_seat_ids(show_id, exclude_holder=None, now=None, db_path=DEFAULT_DB_PATH):
    release_expired_holds(now=now, db_path=db_path)
    conn = _connect(db_path)
    try:
        if exclude_holder:
            rows = conn.execute(
                "SELECT seat_id FROM seat_holds WHERE show_id = ? AND holder != ?",
                (show_id, exclude_holder),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT seat_id FROM seat_holds WHERE show_id = ?",
                (show_id,),
            ).fetchall()
        return {row["seat_id"] for row in rows}
    finally:
        conn.close()


def reserve_seat_hold(show_id, seat_ids, holder, ttl_seconds=DEFAULT_HOLD_TTL_SECONDS, now=None, db_path=DEFAULT_DB_PATH):
    """Atomically reserve temporary seat holds with TTL. Returns (ok: bool, conflicts: list)."""
    if not seat_ids:
        return True, []
    current_time = now or datetime.now()
    release_expired_holds(now=current_time, db_path=db_path)
    created_at = current_time.strftime("%Y-%m-%d %H:%M:%S")
    expires_at = (current_time + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%d %H:%M:%S")

    conn = _connect(db_path)
    try:
        with conn:
            placeholders = ",".join("?" for _ in seat_ids)
            booked = conn.execute(
                f"SELECT seat_id FROM booking_seats WHERE show_id = ? AND seat_id IN ({placeholders})",
                [show_id, *seat_ids],
            ).fetchall()
            held = conn.execute(
                f"SELECT seat_id FROM seat_holds WHERE show_id = ? AND holder != ? AND seat_id IN ({placeholders})",
                [show_id, holder, *seat_ids],
            ).fetchall()
            conflicts = sorted({r["seat_id"] for r in booked} | {r["seat_id"] for r in held})
            if conflicts:
                return False, conflicts

            for seat_id in seat_ids:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO seat_holds (show_id, seat_id, holder, created_at, expires_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (show_id, seat_id, holder, created_at, expires_at),
                )
        return True, []
    finally:
        conn.close()


def release_seat_hold(show_id, seat_ids=None, holder=None, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    conn = _connect(db_path)
    try:
        with conn:
            if seat_ids and holder:
                placeholders = ",".join("?" for _ in seat_ids)
                conn.execute(
                    f"DELETE FROM seat_holds WHERE show_id = ? AND holder = ? AND seat_id IN ({placeholders})",
                    [show_id, holder, *seat_ids],
                )
            elif holder:
                conn.execute("DELETE FROM seat_holds WHERE show_id = ? AND holder = ?", (show_id, holder))
            elif seat_ids:
                placeholders = ",".join("?" for _ in seat_ids)
                conn.execute(
                    f"DELETE FROM seat_holds WHERE show_id = ? AND seat_id IN ({placeholders})",
                    [show_id, *seat_ids],
                )
    finally:
        conn.close()


def get_user_profile(customer_name, db_path=DEFAULT_DB_PATH):
    init_db(db_path)
    key = (customer_name or "").strip().lower()
    if not key:
        return {}
    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM user_profiles WHERE customer_key = ?", (key,)).fetchone()
        if not row:
            return {}
        return {
            "customer_name": row["customer_name"],
            "preferred_city": row["preferred_city"],
            "preferred_seat_type": row["preferred_seat_type"],
            "is_student": bool(row["is_student"]),
            "preferred_payment_method": row["preferred_payment_method"],
            "favorite_genres": json.loads(row["favorite_genres_json"] or "[]"),
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def upsert_user_profile(
    customer_name,
    city=None,
    seat_type=None,
    is_student=None,
    payment_method=None,
    favorite_genres=None,
    db_path=DEFAULT_DB_PATH,
):
    init_db(db_path)
    clean_name = (customer_name or "").strip()
    if not clean_name:
        return {}
    key = clean_name.lower()
    existing = get_user_profile(clean_name, db_path=db_path)
    merged_genres = list(existing.get("favorite_genres", []))
    for g in (favorite_genres or []):
        if g and g not in merged_genres:
            merged_genres.append(g)

    profile = {
        "customer_name": clean_name,
        "preferred_city": city if city is not None else existing.get("preferred_city", ""),
        "preferred_seat_type": seat_type if seat_type is not None else existing.get("preferred_seat_type", ""),
        "is_student": bool(is_student) if is_student is not None else existing.get("is_student", False),
        "preferred_payment_method": (
            payment_method if payment_method is not None else existing.get("preferred_payment_method", "")
        ),
        "favorite_genres": merged_genres[-5:],
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

    conn = _connect(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO user_profiles
                (customer_key, customer_name, preferred_city, preferred_seat_type,
                 is_student, preferred_payment_method, favorite_genres_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    profile["customer_name"],
                    profile["preferred_city"],
                    profile["preferred_seat_type"],
                    int(profile["is_student"]),
                    profile["preferred_payment_method"],
                    json.dumps(profile["favorite_genres"]),
                    profile["updated_at"],
                ),
            )
    finally:
        conn.close()
    return profile
