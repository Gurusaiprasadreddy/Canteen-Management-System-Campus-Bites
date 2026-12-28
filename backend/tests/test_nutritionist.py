import json

import pytest


def dish(item_id, name, category, price, canteen="mba", veg="veg", **nutrition):
    base = {"calories": 300, "protein": 10, "carbs": 40, "fat": 8, "fiber": 3}
    return {"item_id": item_id, "name": name, "category": category, "price": price, "canteen_id": canteen,
            "veg_type": veg, "nutrition": {**base, **nutrition}}


MENU = [
    dish("tea", "Masala Tea", "Beverages", 15, calories=90, protein=2),
    dish("coffee", "Filter Coffee", "Beverages", 20, "sopanam", calories=80, protein=2),
    dish("cold", "Cold Coffee", "Beverages", 45),
    dish("lime", "Lime Juice", "Beverages", 20, "sopanam", calories=60, protein=0),
    dish("milk", "Badam Milk", "Beverages", 30),
    dish("juice", "Mango Juice", "Beverages", 35),
    dish("dosa", "Masala Dosa", "Breakfast", 40, "sopanam", calories=227),
    dish("biryani", "Chicken Biryani", "Main Course", 140, veg="non-veg", protein=35),
    dish("vegbir", "Veg Biryani", "Main Course", 100, protein=12),
    dish("curd", "Curd Rice", "Main Course", 60, "sopanam", protein=8),
    dish("egg", "Egg Roll", "Snacks", 50, veg="non-veg", protein=18),
    dish("samosa", "Samosa", "Snacks", 20),
]


@pytest.fixture
def chat():
    """A conversation that sends history the way the app does"""
    import nutritionist
    history = []

    def say(text):
        answer = nutritionist.rule_based_reply(text, list(history), MENU)
        history.append({"role": "user", "content": text})
        history.append({"role": "assistant", "content": answer["explanation"],
                        "item_ids": [i["item_id"] for i in answer["recommended_items"]]})
        answer["ids"] = history[-1]["item_ids"]
        return answer
    return say


@pytest.mark.parametrize("text", [
    "I have a headache", "I am feeling stressed", "I feel tired and low energy",
    "I just finished a gym workout", "I have a cold", "I'm hungry",
])
def test_quick_buttons_get_dishes(chat, text):
    answer = chat(text)
    assert answer["powered_by"] == "smart-rules" and answer["ids"]


def test_every_suggestion_chip_works(chat):
    import nutritionist
    chat("I have a headache")
    for chip in nutritionist.START_CHIPS + nutritionist.REFINE_CHIPS:
        assert chat(chip)["powered_by"] in ("smart-rules", "no-match"), chip


def test_cold_drinks_are_not_suggested_for_a_cold(chat):
    assert "cold" not in chat("I have a cold")["ids"]
    assert chat("want cold drink")["explanation"].startswith("🧊")


def test_something_else_gives_new_dishes_for_the_same_topic(chat):
    first = chat("I have a headache")["ids"]
    second = chat("something else")
    assert second["ids"] and not set(first) & set(second["ids"])


def test_filters(chat):
    assert set(chat("non-veg food")["ids"]) == {"biryani", "egg"}
    assert set(chat("veg lunch under 80")["ids"]) == {"curd"}
    assert chat("nothing under 5")["powered_by"] == "no-match"


def test_low_calorie_is_not_read_as_feeling_low(chat):
    answer = chat("low calorie food")
    assert answer["ids"][0] == "lime" and "lowest calories" in answer["explanation"]


def test_diet_is_remembered_but_budget_is_not(chat):
    chat("veg only under 30")
    ids = chat("I just finished a gym workout")["ids"]
    assert "biryani" not in ids and "vegbir" in ids


def test_asking_for_a_meal_drops_the_previous_topic(chat):
    chat("I have a headache")
    assert "vegbir" in chat("veg lunch under 100")["ids"]
    assert chat("what should I eat before my exam")["powered_by"] == "smart-rules"


def test_dish_questions_use_menu_values(chat):
    answer = chat("How many calories in masala dosa?")
    assert "227 kcal" in answer["explanation"] and answer["ids"] == ["dosa"]
    assert set(chat("compare chicken biryani vs veg biryani")["ids"]) == {"biryani", "vegbir"}


@pytest.mark.parametrize("text,kind", [
    ("hello", "greeting"), ("thank you so much", "acknowledgement"), ("solve my maths homework", "off-topic"),
    ("asdf qwer", "help"), ("something else", "help"), ("I am allergic to nuts", "allergy"),
])
def test_small_talk(chat, text, kind):
    answer = chat(text)
    assert answer["powered_by"] == kind and not answer["ids"]


@pytest.mark.parametrize("text,number", [
    ("I have chest pain", "112"), ("I can’t breathe", "112"), ("I want to die", "14416"),
])
def test_emergencies_get_help_instead_of_food(client, db, auth, text, number):
    body = {"symptom": text}
    answer = client.post("/api/ai/recommendations/symptom", json=body, headers=auth("A", "student")).json()
    assert answer["powered_by"] == "safety" and number in answer["explanation"]
    assert answer["recommended_items"] == []


def test_gemini_reply_is_checked_against_the_menu(client, db, auth, monkeypatch):
    import nutritionist
    seen = {}

    async def fake(prompt):
        seen["prompt"] = prompt
        return "```json\n" + json.dumps({"reply": "Try this!", "item_ids": ["dosa", "invented"]}) + "\n```"
    monkeypatch.setattr(nutritionist, "ask_gemini", fake)
    body = {"symptom": "and now?", "history": [{"role": "user", "content": "I love dosa"}]}
    ask = lambda: client.post("/api/ai/recommendations/symptom", json=body, headers=auth("A", "student")).json()
    answer = ask()
    assert answer["powered_by"] == "gemini" and [i["item_id"] for i in answer["recommended_items"]] == ["dosa"]
    assert "I love dosa" in seen["prompt"]

    async def broken(prompt):
        return "sorry"
    monkeypatch.setattr(nutritionist, "ask_gemini", broken)
    assert ask()["powered_by"] == "help"


def test_message_limits(client, db, auth):
    post = lambda text: client.post("/api/ai/recommendations/symptom", json={"symptom": text},
                                    headers=auth("A", "student")).status_code
    assert post("") == 422 and post("x" * 501) == 422
