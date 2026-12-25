from utils.loader import load_json


def theatre_agent(state):
    theatres_data = load_json("data/theatres.json")
    screens_data = load_json("data/screens.json")
    shows_data = load_json("data/shows.json")

    customer = state.get("customer", {})
    city = customer.get("city", "").strip()
    selected_date = customer.get("date", "").strip()
    movie = state.get("movie", {})
    movie_id = movie.get("movie_id")

    # Map screen_id -> theatre_id
    screen_to_theatre = {
        s["screen_id"]: s["theatre_id"]
        for s in screens_data.get("screens", [])
    }

    # Find theatre IDs that actually have shows for this movie (and date, if set)
    active_theatre_ids = set()
    for show in shows_data.get("shows", []):
        if movie_id is not None and show.get("movie_id") != movie_id:
            continue
        if selected_date and show.get("show_date") != selected_date:
            continue
        tid = screen_to_theatre.get(show.get("screen_id"))
        if tid is not None:
            active_theatre_ids.add(tid)

    available = [
        theatre
        for theatre in theatres_data.get("theatres", [])
        if theatre.get("city", "").lower() == city.lower()
        and theatre.get("theatre_id") in active_theatre_ids
    ]

    if not available:
        date_info = f" on {selected_date}" if selected_date else ""
        movie_info = f" for '{movie.get('title', '')}'" if movie.get("title") else ""
        print(f"\n❌ No theatres found in {city}{movie_info}{date_info}.")
        state["theatre"] = {}
        state["message"] = f"No theatres available in {city}{movie_info}{date_info}."
        return state

    print(f"\n========== 🏛️ AVAILABLE THEATRES ({city}) ==========\n")
    for i, theatre in enumerate(available, start=1):
        address = theatre.get("address", "")
        suffix = f" — {address}" if address else ""
        print(f"  {i}. {theatre['theatre_name']}{suffix}")

    while True:
        choice = input("\nSelect Theatre Number: ").strip()
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(available):
                state["theatre"] = available[idx - 1]
                print(f"\n✅ Theatre Selected: {state['theatre']['theatre_name']}")
                return state
        print("❌ Invalid choice! Please enter a valid theatre number.")