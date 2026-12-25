# 🎬 PVR-Agent-AI

A multi-agent movie ticket booking application built with **Python**, **LangGraph**, **SQLite**, and **local TF-IDF RAG**. It supports both a **guided booking workflow** and a **natural-language AI Assistant** with memory, recovery/re-planning loops, Human-in-the-Loop confirmation (`interrupt()`), full booking lifecycle (create/modify/cancel/refund/history), HTML QR e-tickets, and automated evals.

---

## 🚀 Key Features

- **Dual Booking Modes:**
  - **Guided Workflow (`LangGraph StateGraph`):** `customer → movie → theatre → show → seat → food → offer → bill → booking → notification` with conditional edges.
  - **AI Assistant Orchestrator (`agents/orchestrator.py`):** Natural-language constraint extraction (uses OpenAI when `OPENAI_API_KEY` is set, with a deterministic offline NLP fallback), **short-term memory** (`MemorySaver`), **long-term user profiles** (`user_profiles`), **re-planning/recovery loops**, and **HITL `interrupt()`** confirmation.
- **Per-Show Seat Integrity:**
  - Availability is tracked strictly per `(show_id, seat_id)` in `booking_seats.json` (and enforced by `UNIQUE(show_id, seat_id)` in SQLite).
  - `seats.json` is static layout only (`Silver`, `Gold`, `Platinum`, `Recliner` across 18 screens / 12 theatres / 10 cities).
- **Smart Seat Picker & Budget Optimizer (`utils/cinema_tools.py`):**
  - Type `auto` in seat selection to pick the best adjacent center seats without leaving single-seat orphan gaps.
  - Automatically finds alternate showtimes, theatres, or cheaper seat tiers when a show is full or over budget.
- **Full Booking Lifecycle (`agents/lifecycle_agent.py`):**
  - **Booking History** lookup by name or `booking_id`.
  - **Modify / Reschedule** (switch showtime, swap seats, add food) with exact `Decimal` delta calculation.
  - **Cancel & Refund** policy (`100%` ≥24h before show, `75%` ≥2h, `50%` <2h), releasing seats atomically.
- **Local RAG Search (`utils/rag.py`):**
  - Pure-Python TF-IDF retrieval over movie synopses, genres, languages, durations, ratings, tags, and theatre formats (`IMAX`, `Dolby Atmos`, `4DX`, `2D`) & amenities.
- **SQLite Layer (`utils/db.py`):**
  - Syncs `data/*.json` into `data/pvr.db` with foreign keys, `UNIQUE(show_id, seat_id)`, TTL-based `seat_holds`, and persistent `user_profiles`.
- **Atomic Persistence & Financial Accuracy:**
  - `save_json` uses temp file + `fsync` + `os.replace`, with rollback protection across `bookings.json`, `booking_seats.json`, and `payments.json`.
  - Exact `Decimal` + `ROUND_HALF_UP` billing, offer expiry (`expiry_date >= show_date`), and real eligibility checks (Weekend, Student, First Booking, Credit Card).
- **Printable HTML E-Tickets (`utils/ticket_generator.py`):**
  - Generates `tickets/<booking_id>.html` with an embedded QR code (uses `qrcode` PNG when installed, else deterministic SVG matrix).
- **Security Hygiene (`export_json.py`):**
  - Reads MySQL credentials from env / `.env` (see `.env.example`), enforces table allowlist, atomic writes, and `finally` connection cleanup.

---

## 🏗️ Architecture

```text
Guided Workflow:
  START → customer → movie → theatre → show → seat → food → offer → bill → booking → notification → END

AI Assistant Orchestrator (MemorySaver + HITL interrupt):
  START → parse (long-term profile + NLP/OpenAI) → plan & recover (RAG / alternatives / best seats / offers)
        → confirm_and_commit (interrupt() → atomic commit + HTML ticket + profile update) → END
```

---

## 📂 Project Structure

```text
pvr-agent-ai/
├── agents/
│   ├── bill_agent.py
│   ├── booking_agent.py
│   ├── customer_agent.py
│   ├── food_agent.py
│   ├── lifecycle_agent.py
│   ├── movie_agent.py
│   ├── notification_agent.py
│   ├── offer_agent.py
│   ├── orchestrator.py
│   ├── seat_agent.py
│   ├── show_agent.py
│   ├── theatre_agent.py
│   └── tools.py
├── data/
│   ├── bookings.json
│   ├── booking_seats.json
│   ├── food.json
│   ├── movies.json
│   ├── offers.json
│   ├── payments.json
│   ├── screens.json
│   ├── seats.json
│   ├── shows.json
│   └── theatres.json
├── evals/
│   └── run_evals.py
├── utils/
│   ├── cinema_tools.py
│   ├── db.py
│   ├── loader.py
│   ├── rag.py
│   └── ticket_generator.py
├── .github/workflows/tests.yml
├── .env.example
├── app.py
├── export_json.py
├── requirements.txt
├── state.py
├── test_agentic_features.py
└── test_bug_fixes.py
```

---

## ⚡ Quick Start

```bash
pip install -r requirements.txt
python app.py
```

Optional: set `OPENAI_API_KEY` (and optionally `OPENAI_MODEL`, default `gpt-4o-mini`) to enable LLM-powered constraint parsing in the AI Assistant. Without it, the deterministic local NLP parser works fully offline.

---

## 🧪 Tests & Agent Evals

```bash
python -m unittest discover -p "test_*.py" -v
python -m evals.run_evals
```

GitHub Actions (`.github/workflows/tests.yml`) runs syntax checks, all unit tests, and the agent eval suite automatically on push/PR.
