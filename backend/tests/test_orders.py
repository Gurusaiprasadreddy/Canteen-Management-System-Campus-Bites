from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

PAY = {"payment_id": "pay_1", "signature": "sig"}


def place(client, headers, items=(("biryani", 2),), canteen="mba", **extra):
    return client.post("/api/orders", headers=headers, json={
        "canteen_id": canteen, "items": [{"item_id": i, "quantity": q} for i, q in items], **extra})


def stock(db, item="biryani"):
    return db.menu_items.find_one({"item_id": item})["stock_qty"]


@pytest.fixture
def student(auth):
    return auth("A", "student")


@pytest.fixture
def crew(auth):
    return auth("C", "crew", "mba")


@pytest.fixture
def paid(client, db, student):
    order_id = place(client, student).json()["order_id"]
    assert client.post(f"/api/orders/{order_id}/verify-payment", json=PAY, headers=student).status_code == 200
    return order_id


def move(client, headers, order_id, status):
    return client.patch(f"/api/orders/{order_id}/status", json={"status": status}, headers=headers).status_code


def test_server_sets_the_price(client, db, student):
    assert place(client, student, total_amount=0.01).status_code == 409
    response = place(client, student, total_amount=300)
    assert response.json()["amount"] == 300
    order = db.orders.find_one()
    assert order["items"][0]["price_at_order"] == 150 and order["items"][0]["category"] == "Main Course"


def test_invalid_orders_are_refused(client, db, student, crew):
    assert place(client, student, [("biryani", 6)]).status_code == 409
    assert place(client, student, [("biryani", 3), ("biryani", 3)]).status_code == 409
    assert place(client, student, [("biryani", -1)]).status_code == 422
    assert place(client, student, [("biryani", 1), ("dosa", 1)]).status_code == 400
    assert place(client, student, [("ghost", 1)]).status_code == 409
    assert place(client, student, []).status_code == 400
    assert place(client, crew).status_code == 403
    db.menu_items.update_one({"item_id": "coffee"}, {"$set": {"available": False}})
    assert place(client, student, [("coffee", 1)]).status_code == 409
    assert stock(db) == 5 and db.orders.count_documents({}) == 0


def test_last_items_are_not_oversold(client, db, student):
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: place(client, student, [("biryani", 1)]).status_code, range(12)))
    assert codes.count(200) == 5 and codes.count(409) == 7
    assert stock(db) == 0


def test_payment_belongs_to_the_student_and_counts_once(client, db, auth, student, crew, paid):
    url = f"/api/orders/{paid}/verify-payment"
    assert client.post(url, json=PAY, headers=auth("B", "student")).status_code == 404
    for status in ("PREPARING", "READY", "COMPLETED"):
        assert move(client, crew, paid, status) == 200
    assert client.post(url, json=PAY, headers=student).json()["status"] == "COMPLETED"
    assert db.orders.find_one()["status"] == "COMPLETED"
    assert db.bills.count_documents({}) == 1


def test_crew_can_work_at_every_canteen(client, db, auth, student, paid):
    crew = auth("D", "crew", "sopanam")
    for canteen in ("mba", "sopanam"):
        for kind in ("pending", "recent", "alerts", "stats"):
            assert client.get(f"/api/orders/{kind}/{canteen}", headers=crew).status_code == 200
            assert client.get(f"/api/orders/{kind}/{canteen}", headers=student).status_code == 403
    assert move(client, crew, paid, "PREPARING") == 200
    assert move(client, student, paid, "READY") == 403


def test_token_is_checked_against_the_selected_canteen(client, db, auth, paid):
    crew = auth("D", "crew", "sopanam")
    token = db.orders.find_one()["token_number"]
    check = lambda canteen: client.post(
        "/api/orders/verify-token", json={"token": token, "canteen_id": canteen}, headers=crew)
    assert check("mba").status_code == 200
    assert check("sopanam").status_code == 409 and "token is for" in check("sopanam").json()["detail"]


def test_crew_only_edit_their_own_menu(client, db, auth):
    other = auth("D", "crew", "sopanam")
    assert client.patch("/api/menu/biryani", json={"price": 1}, headers=other).status_code == 404
    assert client.delete("/api/menu/biryani", headers=other).status_code == 404


def test_old_order_items_get_names_and_prices(client, db, crew):
    db.orders.insert_one({"order_id": "old", "canteen_id": "mba", "status": "COMPLETED", "created_at": "2026-01-01",
                          "items": [{"item_id": "x", "name": "Dosa", "price": 40, "quantity": 1}]})
    item = client.get("/api/orders/recent/mba", headers=crew).json()[0]["items"][0]
    assert item["item_name"] == "Dosa" and item["price_at_order"] == 40


def test_status_only_moves_forward(client, db, crew, paid):
    assert move(client, crew, paid, "COMPLETED") == 409
    assert move(client, crew, paid, "PREPARING") == 200
    assert move(client, crew, paid, "REQUESTED") == 409
    assert move(client, crew, paid, "READY") == 200
    assert move(client, crew, paid, "COMPLETED") == 200
    assert move(client, crew, paid, "PREPARING") == 409


def test_cancelling_returns_stock_and_spending(client, db, student, crew, paid):
    spent = lambda: client.get("/api/spending/analytics", headers=student).json()["daily_total"]
    assert stock(db) == 3 and spent() == 300
    assert move(client, crew, paid, "CANCELLED") == 200
    assert move(client, crew, paid, "CANCELLED") == 409
    assert stock(db) == 5 and spent() == 0


def test_unpaid_orders_expire(client, db, student):
    import server
    from order_service import expire_unpaid_orders
    order_id = place(client, student).json()["order_id"]
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    db.orders.update_one({}, {"$set": {"expires_at": past}})
    # An order from before stock tracking must not add stock when it expires
    db.orders.insert_one({"order_id": "old", "student_id": "A", "canteen_id": "mba", "status": "PENDING_PAYMENT",
                          "token_number": 1, "expires_at": past, "items": [{"item_id": "biryani", "quantity": 9}]})
    assert client.post(f"/api/orders/{order_id}/verify-payment", json=PAY, headers=student).status_code == 409
    assert len(client.portal.call(expire_unpaid_orders, server.db)) == 2
    assert stock(db) == 5
    assert {o["status"] for o in db.orders.find()} == {"CANCELLED"}


def test_clearing_history_keeps_active_orders_and_revenue(client, db, auth, student, crew, paid):
    my_orders = lambda: client.get("/api/orders/my", headers=student).json()
    assert client.delete("/api/orders/my", headers=student).json()["count"] == 0
    assert len(my_orders()) == 1
    for status in ("PREPARING", "READY", "COMPLETED"):
        move(client, crew, paid, status)
    body = {"order_ids": [paid]}
    assert client.post("/api/orders/batch-delete", json=body, headers=student).json()["count"] == 1
    assert my_orders() == []
    revenue = client.get("/api/management/analytics/revenue", headers=auth("M", "management")).json()
    assert revenue["total_revenue"] == 300


def test_rating(client, db, student, crew, paid):
    rate = lambda item="biryani", stars=4: client.post(
        f"/api/orders/{paid}/rate", headers=student,
        json={"delivery_time_rating": 5, "items": [{"item_id": item, "rating": stars}]}).status_code
    assert rate() == 400
    for status in ("PREPARING", "READY", "COMPLETED"):
        move(client, crew, paid, status)
    assert rate(stars=9) == 422
    assert rate(item="dosa") == 400
    assert rate() == 200
    assert rate() == 400
    assert db.menu_items.find_one({"item_id": "biryani"})["rating_average"] == 4


def test_dates_carry_a_timezone(client, db, student):
    place(client, student)
    assert db.orders.find_one()["created_at"].endswith("+00:00")
