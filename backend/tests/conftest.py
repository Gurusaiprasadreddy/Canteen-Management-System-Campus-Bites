"""Tests run against a throwaway database on a LOCAL MongoDB, never the one in .env."""
import os
import sys
import uuid
from pathlib import Path

import pymongo
import pytest

TEST_MONGO_URL = os.environ.get("TEST_MONGO_URL", "mongodb://localhost:27017")
TEST_DB = f"campus_bites_test_{uuid.uuid4().hex[:8]}"

# Set before importing the app: load_dotenv() does not override existing variables
os.environ.update({
    "MONGO_URL": TEST_MONGO_URL,
    "DB_NAME": TEST_DB,
    "JWT_SECRET": "test-secret-that-is-long-enough-for-hs256",
    "CORS_ORIGINS": "http://localhost:3000",
    "CREW_SIGNUP_CODE": "crew-code",
    "MANAGEMENT_SIGNUP_CODE": "mgmt-code",
    "RAZORPAY_ENABLED": "false",
    "GEMINI_API_KEY": "",
    "BREVO_API_KEY": "",
    "SMTP_HOST": "",
    "RENDER_EXTERNAL_URL": "",
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(scope="session")
def mongo():
    client = pymongo.MongoClient(TEST_MONGO_URL, serverSelectionTimeoutMS=3000)
    try:
        client.admin.command("ping")
    except pymongo.errors.PyMongoError:
        pytest.exit(f"Start MongoDB first (tried {TEST_MONGO_URL})", returncode=1)
    yield client
    client.drop_database(TEST_DB)
    client.close()


@pytest.fixture(scope="session")
def client(mongo):
    from fastapi.testclient import TestClient
    import server
    with TestClient(server.app) as test_client:
        yield test_client


@pytest.fixture
def db(mongo):
    database = mongo[TEST_DB]
    for name in database.list_collection_names():
        database[name].delete_many({})
    nutrition = {"calories": 400, "carbs": 50, "protein": 20, "fat": 10, "fiber": 4, "vitamins": "A", "sodium": 100}
    items = [
        ("biryani", "Chicken Biryani", "mba", 150.0, 5, "Main Course"),
        ("coffee", "Cold Coffee", "mba", 40.0, 50, "Beverages"),
        ("paratha", "Aloo Paratha", "mba", 60.0, 50, "Breakfast"),
        ("dosa", "Masala Dosa", "sopanam", 50.0, 50, "Breakfast"),
    ]
    database.canteens.insert_many([
        {"canteen_id": c, "name": c, "description": "", "operating_hours": "", "image_url": ""}
        for c in ("mba", "sopanam")
    ])
    database.menu_items.insert_many([
        {"item_id": i, "name": n, "canteen_id": c, "price": p, "stock_qty": q, "category": cat,
         "available": True, "nutrition": nutrition, "ingredients": "", "allergens": "", "image_url": "",
         "veg_type": "veg", "prep_time": 10}
        for i, n, c, p, q, cat in items
    ])
    return database


@pytest.fixture
def auth():
    from auth_utils import create_jwt_token

    def headers(user_id, role, canteen_id=None):
        return {"Authorization": f"Bearer {create_jwt_token(user_id, role, canteen_id)}"}
    return headers
