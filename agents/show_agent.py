from utils.loader import load_json


def show_agent(state):
    shows_data = load_json("data/shows.json")
    screens_data = load_json("data/screens.json")

    movie_id = state["movie"]["movie_id"]
    theatre = state.get("theatre") or {}
    theatre_id = theatre.get("theatre_id")
    selected_date = state.get("customer", {}).get("date", "").strip()

    # Map screens belonging to the selected theatre
    theatre_screens = {
        s["screen_id"]: s
        for s in screens_data.get("screens", [])
        if theatre_id is None or s.get("theatre_id") == theatre_id
    }

    # Filter shows for this movie + theatre
    movie_shows = [
        s for s in shows_data.get("shows", [])
        if s.get("movie_id") == movie_id and s.get("screen_id") in theatre_screens
    ]

    if not movie_shows:
        print("\n❌ No Shows Available for this movie at the selected theatre!")
        state["show"] = {}
        state["message"] = "No shows available at the selected theatre."
        return state

    # If customer already selected a date, filter by it; otherwise ask
    if selected_date:
        date_shows = [s for s in movie_shows if s.get("show_date") == selected_date]
        if not date_shows:
            print(f"\n❌ No Shows Available on {selected_date} at {theatre.get('theatre_name', 'selected theatre')}!")
            state["show"] = {}
            state["message"] = f"No shows available on {selected_date}."
            return state
    else:
        unique_dates = sorted({s["show_date"] for s in movie_shows})
        print("\n========== 📅 SELECT DATE ==========\n")
        for i, date in enumerate(unique_dates, start=1):
            print(f"  {i}. {date}")

        while True:
            raw = input("\nChoose Date Number: ").strip()
            if raw.isdigit():
                idx = int(raw)
                if 1 <= idx <= len(unique_dates):
                    selected_date = unique_dates[idx - 1]
                    break
            print("❌ Invalid choice! Please enter a valid number.")

        date_shows = [s for s in movie_shows if s.get("show_date") == selected_date]

    available_shows = []
    for show in sorted(date_shows, key=lambda x: (x.get("start_time", ""), x.get("screen_id", 0))):
        screen = theatre_screens[show["screen_id"]]
        temp = show.copy()
        temp["screen_name"] = screen["screen_name"]
        if theatre:
            temp["theatre_id"] = theatre.get("theatre_id")
            temp["theatre_name"] = theatre.get("theatre_name")
        available_shows.append(temp)

    theatre_label = f" AT {theatre['theatre_name'].upper()}" if theatre.get("theatre_name") else ""
    print(f"\n========== 🕒 SHOWS ON {selected_date}{theatre_label} ==========\n")
    for i, show in enumerate(available_shows, start=1):
        print(f"  {i}. Time: {show['start_time']} | Screen: {show['screen_name']}")

    while True:
        raw = input("\nChoose Show Number: ").strip()
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(available_shows):
                selected_show = available_shows[idx - 1]
                break
        print("❌ Invalid choice! Please enter a valid number.")

    state["show"] = selected_show
    print(
        f"\n✅ Selected Show: {selected_show['start_time']} on "
        f"{selected_show['show_date']} ({selected_show['screen_name']})"
    )
    return state