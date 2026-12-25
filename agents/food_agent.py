from utils.loader import load_json


def _is_available(item):
    return bool(item.get("available", 1))


def food_agent(state):
    food_data = load_json("data/food.json")
    all_food = food_data.get("food", [])
    available_food = [item for item in all_food if _is_available(item)]
    food_by_id = {item["food_id"]: item for item in all_food}

    if not available_food:
        print("\n⚠️  No food items are currently available.")
        state["food"] = []
        return state

    tickets = len(state.get("seats", []))

    # AI Recommendation (from available items only)
    if tickets <= 2:
        rec_names = {"Large Popcorn", "Coke"}
    elif tickets <= 4:
        rec_names = {"Combo 1", "Nachos"}
    else:
        rec_names = {"Combo 2", "Large Popcorn"}

    recommended = [
        item for item in available_food
        if item.get("item_name") in rec_names
    ]

    print("\n========== AI FOOD RECOMMENDATION ==========\n")
    if recommended:
        for item in recommended:
            print(f"  {item['food_id']}. {item['item_name']} - ₹{item['price']}")
    else:
        print("  No recommendations available right now.")

    print("\n1. Accept Recommendation")
    print("2. Customize Order")
    print("3. Skip Food")

    while True:
        raw_choice = input("\nEnter Choice (1/2/3): ").strip()
        if raw_choice in ("1", "2", "3"):
            choice = int(raw_choice)
            break
        print("❌ Invalid choice! Please enter 1, 2, or 3.")

    if choice == 1:
        state["food"] = recommended
        if recommended:
            print("\n✅ Recommended Food Added Successfully!")
        else:
            print("\nNo Food Added.")

    elif choice == 2:
        print("\nAvailable Food:\n")
        for item in available_food:
            print(f"  {item['food_id']}. {item['item_name']} - ₹{item['price']}")

        while True:
            raw_ids = input(
                "\nEnter Food IDs (comma separated, or 'skip' for none): "
            ).strip()

            if not raw_ids or raw_ids.lower() in ("skip", "none", "0"):
                state["food"] = []
                print("\nNo Food Selected.")
                break

            tokens = [t.strip() for t in raw_ids.split(",") if t.strip()]
            if not tokens:
                print("❌ Please enter valid food IDs or 'skip'.")
                continue

            selected = []
            valid = True
            for token in tokens:
                if not token.isdigit():
                    print(f"❌ Invalid Food ID '{token}'! Please enter numbers only.")
                    valid = False
                    break
                fid = int(token)
                item = food_by_id.get(fid)
                if item is None:
                    print(f"❌ Food ID {fid} does not exist.")
                    valid = False
                    break
                if not _is_available(item):
                    print(f"❌ '{item['item_name']}' (ID {fid}) is currently unavailable.")
                    valid = False
                    break
                selected.append(item)

            if valid:
                state["food"] = selected
                print("\n✅ Food Added Successfully!")
                break

    else:
        state["food"] = []
        print("\nNo Food Selected.")

    return state