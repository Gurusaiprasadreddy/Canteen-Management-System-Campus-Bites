from datetime import datetime, timedelta, timezone

import pytest


@pytest.fixture
def manager(auth):
    return auth("M", "management")


@pytest.fixture
def history(db):
    """20 completed biryani + coffee orders today"""
    now = datetime.now(timezone.utc).isoformat()
    db.orders.insert_many([{
        "order_id": f"o{i}", "student_id": "A", "canteen_id": "mba", "status": "COMPLETED", "token_number": i,
        "total_amount": 190.0, "created_at": now, "updated_at": now,
        "items": [
            {"item_id": "biryani", "item_name": "Chicken Biryani", "quantity": 1, "price_at_order": 150.0},
            {"item_id": "coffee", "item_name": "Cold Coffee", "quantity": 1, "price_at_order": 40.0},
        ]} for i in range(20)])


def test_management_dashboard(client, db, manager, history):
    get = lambda name: client.get(f"/api/management/analytics/{name}", headers=manager).json()
    combo = get("combos")["combos"][0]
    assert {combo["item1"], combo["item2"]} == {"Chicken Biryani", "Cold Coffee"}
    assert combo["frequency"] == 20 and combo["confidence"] == 100 and combo["suggestion"]
    top = {i["name"]: i["revenue"] for i in get("top-items")}
    assert top == {"Chicken Biryani": 3000, "Cold Coffee": 800}
    assert get("daily-summary") == {"total_orders": 20, "total_revenue": 3800}
    week = get("weekly-revenue")
    assert len(week) == 7 and week[-1]["revenue"] == 3800
    assert sum(get("peak-hours")["peak_hours"].values()) == 20


def test_peak_hours_use_campus_time(client, db, manager, history):
    db.orders.update_many({}, {"$set": {"created_at": "2026-01-05T07:00:00+00:00"}})
    peak = client.get("/api/management/analytics/peak-hours", headers=manager).json()
    assert peak["peak_hours"] == {"12:00": 20}


def test_ai_insights_use_real_data(client, db, manager, history):
    data = client.post("/api/management/ai-insights", headers=manager).json()
    text = str(data)
    assert "3800.00" in text and "Chicken Biryani (5 left)" in text
    empty = client.post("/api/management/ai-insights?canteen_id=sopanam", headers=manager).json()
    assert empty["insights"] == []


def test_no_combos_without_history(client, db, manager):
    assert client.get("/api/management/analytics/combos", headers=manager).json()["combos"] == []


def test_student_spending_by_category(client, db, auth, history):
    rows = client.get("/api/spending/category-breakdown", headers=auth("A", "student")).json()
    assert {r["category"]: r["amount"] for r in rows} == {"Meals": 3000, "Beverages": 800, "Snacks": 0}


def test_cart_and_apriori_suggestions(client, db, auth, history):
    body = {"current_items": ["Chicken Biryani"], "canteen_id": "mba"}
    cart = client.post("/api/ai/recommendations/cart", json=body, headers=auth("A", "student")).json()
    assert "Cold Coffee" in [r["name"] for r in cart["recommendations"]]
    rules = client.post("/api/recommendations/apriori", json=body, headers=auth("A", "student")).json()
    assert rules["recommendations"][0]["item_name"] == "Cold Coffee"


@pytest.mark.parametrize("text,powered_by", [
    ("hello", "greeting"),
    ("thanks", "acknowledgement"),
    ("solve my maths homework", "off-topic"),
    ("I have a headache", "smart-rules"),
    ("hi I have a headache", "smart-rules"),
    ("stressed about my maths exam", "smart-rules"),
])
def test_wellness_chat(client, db, auth, text, powered_by):
    reply = client.post("/api/ai/recommendations/symptom", json={"symptom": text}, headers=auth("A", "student"))
    assert reply.json()["powered_by"] == powered_by


def test_diet_plan_without_gemini(client, db, auth):
    goals = {"goal": "custom", "protein_goal": 90, "carbs_goal": 240, "calories_goal": 2100}
    plan = client.post("/api/ai/diet-plan", json=goals, headers=auth("A", "student")).json()
    assert plan["daily_calories"] == 2100 and plan["protein_target"] == 90
    assert len(plan["weekly_plan"]) == 7
    assert all(set(day) == {"breakfast", "lunch", "dinner"} for day in plan["weekly_plan"].values())


def test_diet_plan_checks_gemini_reply(client, db, auth, monkeypatch):
    import json
    import ai_service
    days = {d: {"breakfast": "dosa", "lunch": "biryani", "dinner": "biryani"} for d in ai_service.DAYS}

    def reply_with(plan):
        async def fake(prompt):
            return "```json\n" + json.dumps({"tips": ["Eat well"], "weekly_plan": plan}) + "\n```"
        monkeypatch.setattr(ai_service, "ask_gemini", fake)
        return client.post("/api/ai/diet-plan", json={"goal": "custom"}, headers=auth("A", "student")).json()

    good = reply_with(days)
    assert good["tips"] == ["Eat well"] and good["weekly_plan"]["Monday"]["lunch"]["price"] == 150
    invented = reply_with({**days, "Friday": {"breakfast": "x", "lunch": "x", "dinner": "x"}})
    assert len(invented["weekly_plan"]) == 7 and "x" not in str(invented["weekly_plan"]["Friday"]["lunch"]["item_id"])


def test_protein_planner(client, db, auth):
    url = "/api/recommendations/protein-knapsack"
    assert client.post(url, json={"proteinGoal": 40}).status_code == 401
    assert client.post(url, json={"proteinGoal": -5}, headers=auth("A", "student")).status_code == 422
    assert client.post(url, json={"proteinGoal": 40}, headers=auth("A", "student")).json()["totalProtein"] == 40


def test_crew_chat_verifies_tokens(client, db, auth, history):
    db.orders.update_one({"order_id": "o1"}, {"$set": {"token_number": 1234567, "status": "READY"}})
    ask = lambda canteen: client.post("/api/crew/chat", json={"message": "verify 1234567"},
                                      headers=auth("C", "crew", canteen)).json()["response"]
    assert "Chicken Biryani x1" in ask("mba")
    assert "NOT Found" in ask("sopanam")


def test_new_menu_item_gets_a_portable_image(client, db, manager):
    item = {"name": "Masala Dosa", "canteen_id": "mba", "price": 50, "ingredients": "", "allergens": "",
            "stock_qty": 5, "category": "Breakfast", "veg_type": "veg", "prep_time": 5,
            "nutrition": {"calories": 1, "carbs": 1, "protein": 1, "fat": 1, "fiber": 1, "vitamins": "", "sodium": 1}}
    created = client.post("/api/menu", json=item, headers=manager).json()
    assert created["image_url"] == "/static/food_images/masala dosa.jpg"
