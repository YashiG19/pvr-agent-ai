from utils.loader import load_json


def _is_now_showing(movie):
    return movie.get("status", "").strip().lower() == "now showing"


def _reject_unavailable_movie(state, movie):
    status = movie.get("status", "Unavailable")
    release = movie.get("release_date", "TBA")
    print(
        f"\n❌ '{movie['title']}' is currently '{status}' "
        f"(Releasing: {release}) and cannot be booked yet."
    )
    state["movie"] = {}
    state["message"] = f"'{movie['title']}' is {status} and cannot be booked."
    return state


def movie_agent(state):
    data = load_json("data/movies.json")
    all_movies = data.get("movies", [])

    now_showing = [m for m in all_movies if _is_now_showing(m)]
    coming_soon = [m for m in all_movies if not _is_now_showing(m)]

    print("\n========== 🎬 NOW SHOWING ==========\n")

    for i, movie in enumerate(now_showing, start=1):
        print(
            f"  {i}. {movie['title']} "
            f"({movie['language']}) | "
            f"{movie['genre']} | "
            f"{movie['duration']} min | "
            f"Rating: {movie['rating']}"
        )

    if coming_soon:
        print("\n---------- Coming Soon ----------\n")
        for movie in coming_soon:
            print(
                f"  ★ {movie['title']} "
                f"({movie['language']}) | "
                f"Releasing: {movie.get('release_date', 'TBA')}"
            )

    print("\n" + "=" * 40)

    if not now_showing:
        print("\n❌ No movies currently showing!")
        state["movie"] = {}
        state["message"] = "No movies currently showing."
        return state

    while True:
        choice = input("\nSelect Movie (number or name): ").strip()

        if not choice:
            print("❌ Please enter a movie number or name.")
            continue

        if choice.lower() in ("cancel", "exit", "quit"):
            state["movie"] = {}
            state["message"] = "Movie selection cancelled."
            return state

        # Try number first
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(now_showing):
                selected = now_showing[idx - 1]
                state["movie"] = selected
                print(f"\n✅ Movie Selected : {selected['title']}")
                return state
            print("❌ Invalid number! Try again.")
            continue

        # Search across all movies so Coming Soon movies can be cleanly rejected
        query = choice.lower()
        exact_matches = [m for m in all_movies if m["title"].lower() == query]
        matches = exact_matches or [
            m for m in all_movies if query in m["title"].lower()
        ]

        if not matches:
            print("❌ Movie Not Found! Try again.")
            continue

        if len(matches) == 1:
            selected = matches[0]
        else:
            print("\nMultiple matching movies found:")
            for i, movie in enumerate(matches, start=1):
                print(
                    f"  {i}. {movie['title']} "
                    f"({movie.get('language', '')}) [{movie.get('status', 'Unknown')}]"
                )
            while True:
                sub_choice = input("\nChoose movie number: ").strip()
                if sub_choice.isdigit():
                    sub_idx = int(sub_choice)
                    if 1 <= sub_idx <= len(matches):
                        selected = matches[sub_idx - 1]
                        break
                print("❌ Invalid choice! Enter a valid number from the list.")

        if not _is_now_showing(selected):
            return _reject_unavailable_movie(state, selected)

        state["movie"] = selected
        print(f"\n✅ Movie Selected : {selected['title']}")
        return state