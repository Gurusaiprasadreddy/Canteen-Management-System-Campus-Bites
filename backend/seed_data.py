import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
import os
from dotenv import load_dotenv
from food_images import find_food_image, placeholder_image
from pathlib import Path
from datetime import datetime, timezone
import uuid
from auth_utils import hash_password
import requests
import random

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

async def seed_database():
    print("🌱 Seeding database...")
    
    # Clear existing data
    await db.canteens.delete_many({})
    await db.menu_items.delete_many({})
    await db.users.delete_many({"role": "management"})
    
    print("📸 Generating dynamic unique images for all menu items...")
    
    # Seed Canteens (Explicit Unsplash IDs)
    canteens = [
        {
            "canteen_id": "sopanam",
            "name": "Sopanam Canteen",
            "description": "South Indian breakfast & snacks specialist",
            "operating_hours": "7:00 AM - 10:00 PM",
            "image_url": "/static/canteen_images/sopanam_canteen.jpeg"
        },
        {
            "canteen_id": "mba",
            "name": "MBA Canteen",
            "description": "North Indian meals & premium dining",
            "operating_hours": "8:00 AM - 9:00 PM",
            "image_url": "/static/canteen_images/mba_canteen.jpg"
        },
        {
            "canteen_id": "samudra",
            "name": "Samudra Canteen",
            "description": "Traditional meals & health options",
            "operating_hours": "7:30 AM - 9:30 PM",
            "image_url": "/static/canteen_images/samudra_canteen.jpg"
        }
    ]
    await db.canteens.insert_many(canteens)
    print("✅ Canteens seeded")
    
    # --- IMPROVED GENERATION LOGIC ---
    import random

    # Item generators
    base_items = {
        "sopanam": { # South Indian
            "Breakfast": ["Idli", "Masala Dosa", "Ghee Roast Dosa", "Uzhunnu Vada", "Ven Pongal", "Rava Upma", "Poori Bhaji", "Rava Dosa", "Onion Dosa", "Uttapam"],
            "Main Course": ["Veg Biryani", "Tomato Rice", "Curd Rice", "Lemon Rice", "Sambar Rice", "Veg Pulao", "Fried Rice", "Chapati Curry", "Veg Meals"],
            "Snacks": ["Pazham Pori", "Mulaku Bajji", "Bonda", "Samosa", "Veg Cutlet", "Uzhunnu Vada"],
            "Beverages": ["Filter Coffee", "Masala Tea", "Horlicks", "Badam Milk", "Lime Juice"]
        },
        "mba": { # North Indian / Premium
            "Breakfast": ["Aloo Paratha", "Gobhi Paratha", "Paneer Paratha", "Chole Bhature", "Veg Sandwich", "Pancakes"],
            "Main Course": ["Chicken Biryani", "Veg Biryani", "Butter Naan", "Paneer Butter Masala", "Chicken Tikka Masala", "Dal Makhani", "Chicken Fried Rice", "Schezwan Noodles", "Chilli Chicken", "Kadai Paneer"],
            "Snacks": ["Chicken Roll", "Veg Roll", "French Fries", "Chicken Nuggets", "Momos"],
            "Beverages": ["Mango Lassi", "Sweet Lassi", "Cold Coffee", "Chocolate Shake", "Oreo Shake", "Coke"]
        },
        "samudra": { # Traditional / Meals
            "Breakfast": ["Puttu Kadala", "Appam Stew", "Idiyappam", "Ghee Dosa", "Thatte Idli"],
            "Main Course": ["Full Meals", "Fish Curry Meals", "Chicken Curry", "Beef Fry", "Tapioca & Fish Curry", "Chapati Dal", "Ghee Rice"],
            "Snacks": ["Fish Cutlet", "Chicken Cutlet", "Egg Puffs", "Meat Puffs"],
            "Beverages": ["Black Tea", "Black Coffee", "Spiced Buttermilk", "Fresh Lime Soda", "Mint Lime"]
        }
    }
    
    modifiers = ["Special", "Mini", "Family", "Spicy", "Roasted", "Butter", "Ghee", "Masala"]

    # Words in item names that should never receive certain modifiers
    # Key = modifier (lowercase), Value = set of keywords in item names that block the modifier
    MODIFIER_BLOCKLIST = {
        "spicy":   {"tea", "coffee", "juice", "milk", "lassi", "shake", "coke", "soda", "lime", "horlicks", "boost"},
        "butter":  {"tea", "coffee", "juice", "milk", "lassi", "shake", "coke", "soda", "lime", "horlicks", "boost"},
        "masala":  {"tea", "coffee", "juice", "milk", "lassi", "shake", "coke", "soda", "lime", "horlicks", "boost",
                    "masala"},   # avoids "Masala Masala …"
        "ghee":    {"tea", "coffee", "juice", "milk", "lassi", "shake", "coke", "soda", "lime", "horlicks", "boost"},
        "roasted": {"tea", "coffee", "juice", "milk", "lassi", "shake", "coke", "soda", "lime", "horlicks", "boost"},
    }

    def is_valid_combination(modifier: str, item_name: str) -> bool:
        """Return False if the modifier makes no sense with the item."""
        blocked_keywords = MODIFIER_BLOCKLIST.get(modifier.lower(), set())
        item_lower = item_name.lower()
        return not any(kw in item_lower for kw in blocked_keywords)

    def generate_menu_for_canteen(canteen_id, base_dict):
        menu_list = []
        count = 1
        
        # 1. Add Base Items First
        for category, items in base_dict.items():
            for name in items:
                 menu_list.append(create_item(canteen_id, count, name, category))
                 count += 1
        
        # 2. Generate Variations to reach 60+
        target_count = 65
        max_attempts = 500  # guard against infinite loops
        attempts = 0

        while count <= target_count and attempts < max_attempts:
            attempts += 1
            # Pick random category and item
            cat = random.choice(list(base_dict.keys()))
            item_name = random.choice(base_dict[cat])
            modifier = random.choice(modifiers)

            # Skip nonsensical combinations
            if not is_valid_combination(modifier, item_name):
                continue

            new_name = f"{modifier} {item_name}"

            if not any(i['name'] == new_name for i in menu_list):
                 menu_list.append(create_item(canteen_id, count, new_name, cat, is_variant=True))
                 count += 1
                 
        return menu_list

    def create_item(canteen_id, index, name, category, is_variant=False):
        # Determine price
        base_price = 30
        if category == "Main Course": base_price = 100
        elif category == "Snacks": base_price = 20
        elif category == "Beverages": base_price = 15
        elif category == "Breakfast": base_price = 40
        
        # Determine Veg Type - STRICT Logic
        name_lower = name.lower()
        non_veg_keywords = ["chicken", "fish", "beef", "meat", "prawn", "egg", "non-veg", "omelette"]
        if any(kw in name_lower for kw in non_veg_keywords):
            base_price += 40
            veg_type = "non-veg"
        else:
            veg_type = "veg"
            
        if is_variant:
            base_price += random.randint(10, 30)
            
        # Select Smart Image
        img = find_food_image(name) or placeholder_image(name)
        
        return {
            "item_id": f"item_{canteen_id}_{index:03d}",
            "name": name,
            "canteen_id": canteen_id,
            "price": float(base_price),
            "nutrition": {
                "calories": random.randint(100, 800),
                "carbs": random.randint(10, 100),
                "protein": random.randint(2, 40),
                "fat": random.randint(2, 30),
                "fiber": random.randint(1, 10),
                "vitamins": "A, B, C",
                "sodium": random.randint(50, 500)
            },
            "ingredients": "Secret Chef's Ingredients",
            "allergens": "None" if veg_type == "veg" else "Non-Veg",
            "stock_qty": random.randint(50, 200),
            "category": category,
            "image_url": img,
            "veg_type": veg_type,
            "prep_time": random.randint(5, 20),
            "available": True,
            "created_at": datetime.now(timezone.utc).isoformat()
        }

    # Generate lists
    sopanam_items = generate_menu_for_canteen("sopanam", base_items["sopanam"])
    mba_items = generate_menu_for_canteen("mba", base_items["mba"])
    samudra_items = generate_menu_for_canteen("samudra", base_items["samudra"])

    # Insert items
    await db.menu_items.insert_many(sopanam_items)
    print(f"✅ Sopanam menu seeded ({len(sopanam_items)} items)")
    
    await db.menu_items.insert_many(mba_items)
    print(f"✅ MBA Canteen menu seeded ({len(mba_items)} items)")
    
    await db.menu_items.insert_many(samudra_items)
    print(f"✅ Samudra menu seeded ({len(samudra_items)} items)")

    
    # Seed pre-configured management accounts
    management_users = [
        {
            "user_id": "mgmt_superadmin",
            "email": "canteenmanager@amrita.edu",
            "password_hash": hash_password("admin123"),
            "name": "Super Admin",
            "role": "management",
            "canteen_id": None,
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "user_id": "mgmt_sopanam",
            "email": "sopanam-admin@amrita.edu",
            "password_hash": hash_password("sopanam123"),
            "name": "Sopanam Manager",
            "role": "management",
            "canteen_id": "sopanam",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "user_id": "mgmt_mba",
            "email": "mba-admin@amrita.edu",
            "password_hash": hash_password("mba123"),
            "name": "MBA Manager",
            "role": "management",
            "canteen_id": "mba",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "user_id": "mgmt_samudra",
            "email": "samudra-admin@amrita.edu",
            "password_hash": hash_password("samudra123"),
            "name": "Samudra Manager",
            "role": "management",
            "canteen_id": "samudra",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
    ]
    await db.users.insert_many(management_users)
    print("✅ Management accounts seeded")
    
    # Seed crew accounts
    await db.users.delete_many({"role": "crew"})
    crew_users = [
        {
            "user_id": "crew_sopanam",
            "email": "crew-sopanam@campusbites.com",
            "password_hash": hash_password("crew123"),
            "name": "Sopanam Crew",
            "role": "crew",
            "canteen_id": "sopanam",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "user_id": "crew_mba",
            "email": "crew-mba@campusbites.com",
            "password_hash": hash_password("crew123"),
            "name": "MBA Crew",
            "role": "crew",
            "canteen_id": "mba",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        },
        {
            "user_id": "crew_samudra",
            "email": "crew-samudra@campusbites.com",
            "password_hash": hash_password("crew123"),
            "name": "Samudra Crew",
            "role": "crew",
            "canteen_id": "samudra",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
    ]
    await db.users.insert_many(crew_users)
    print("✅ Crew accounts seeded")
    
    # Seed one demo student (existing students are kept)
    await db.users.update_one(
        {"roll_number": "CB.SC.U4CSE23001"},
        {"$setOnInsert": {
            "user_id": "student_demo",
            "roll_number": "CB.SC.U4CSE23001",
            "email": "demo.student@campusbites.com",
            "password_hash": hash_password("test123"),
            "name": "Demo Student",
            "role": "student",
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    print("✅ Demo student seeded")

    # Seed demo orders for crew dashboard
    await db.orders.delete_many({})
    from datetime import timedelta
    import random
    
    # Get some menu items for orders
    menu_items = await db.menu_items.find().to_list(500)
    
    demo_orders = []
    token_counter = 101
    
    # Create orders for each canteen with different statuses
    canteen_ids = ["sopanam", "mba", "samudra"]
    statuses = ["REQUESTED", "PREPARING", "READY"]
    
    for canteen_id in canteen_ids:
        # Get menu items for this canteen
        canteen_items = [item for item in menu_items if item.get('canteen_id') == canteen_id]
        if not canteen_items:
            canteen_items = menu_items[:3]  # Fallback
        
        # Create 2-3 orders per canteen with different statuses
        for i, status in enumerate(statuses):
            # Select 1-3 random items
            num_items = random.randint(1, 3)
            selected_items = random.sample(canteen_items, min(num_items, len(canteen_items)))
            
            order_items = []
            total_amount = 0
            for item in selected_items:
                quantity = random.randint(1, 2)
                price = item.get('price', 50.0)
                order_items.append({
                    "item_id": item['item_id'],
                    "item_name": item['name'],
                    "quantity": quantity,
                    "price_at_order": price
                })
                total_amount += price * quantity
            
            # Create order with different timestamps for priority testing
            created_time = datetime.now(timezone.utc)
            if status == "REQUESTED" and i == 0:
                # Make first REQUESTED order older (for priority highlighting)
                created_time = datetime.now(timezone.utc) - timedelta(minutes=15)
            elif status == "PREPARING":
                created_time = datetime.now(timezone.utc) - timedelta(minutes=8)
            elif status == "READY":
                created_time = datetime.now(timezone.utc) - timedelta(minutes=3)
            
            order = {
                "order_id": f"order_{uuid.uuid4().hex[:12]}",
                "student_id": "demo_student",
                "items": order_items,
                "canteen_id": canteen_id,
                "token_number": random.randint(1000000, 9999999),
                "status": status,
                "payment_id": f"pay_{uuid.uuid4().hex[:8]}",
                "razorpay_order_id": f"order_{uuid.uuid4().hex[:8]}",
                "razorpay_payment_id": f"pay_{uuid.uuid4().hex[:8]}",
                "total_amount": total_amount,
                "created_at": created_time.isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
            }
            demo_orders.append(order)
            token_counter += 1
    
    if demo_orders:
        await db.orders.insert_many(demo_orders)
        print(f"✅ {len(demo_orders)} demo orders seeded")

    # ─────────────────────────────────────────────────────────────────────────
    # SEED HISTORICAL COMPLETED ORDERS FOR APRIORI TRAINING
    # ─────────────────────────────────────────────────────────────────────────
    # Each list below defines a *combo pattern*: (probability, [item_names])
    # The seeder repeats these combos with slight randomness so Apriori can
    # discover meaningful association rules immediately on a fresh database.

    sopanam_patterns = [
        (0.25, ["Masala Dosa", "Filter Coffee"]),
        (0.20, ["Idli", "Filter Coffee"]),
        (0.18, ["Ghee Roast Dosa", "Masala Tea"]),
        (0.15, ["Ven Pongal", "Filter Coffee"]),
        (0.12, ["Samosa", "Masala Tea"]),
        (0.10, ["Veg Biryani", "Lime Juice"]),
        (0.08, ["Uzhunnu Vada", "Filter Coffee"]),
        (0.08, ["Poori Bhaji", "Masala Tea"]),
        (0.07, ["Pazham Pori", "Filter Coffee"]),
        (0.06, ["Rava Upma", "Horlicks"]),
        (0.06, ["Bonda", "Masala Tea"]),
        (0.05, ["Uttapam", "Filter Coffee"]),
        (0.05, ["Samosa", "Lime Juice"]),
        (0.04, ["Masala Dosa", "Lime Juice"]),
        (0.04, ["Veg Meals", "Badam Milk"]),
        (0.10, ["Masala Dosa", "Filter Coffee", "Uzhunnu Vada"]),
        (0.08, ["Idli", "Samosa", "Filter Coffee"]),
        (0.06, ["Rava Dosa", "Masala Tea"]),
    ]

    mba_patterns = [
        (0.25, ["Chicken Biryani", "Cold Coffee"]),
        (0.20, ["Paneer Butter Masala", "Butter Naan"]),
        (0.18, ["Chicken Biryani", "Mango Lassi"]),
        (0.16, ["Dal Makhani", "Butter Naan"]),
        (0.14, ["Momos", "Cold Coffee"]),
        (0.12, ["Chilli Chicken", "Fried Rice"]),
        (0.11, ["French Fries", "Coke"]),
        (0.10, ["Chicken Roll", "Coke"]),
        (0.09, ["Chicken Tikka Masala", "Butter Naan"]),
        (0.08, ["Schezwan Noodles", "Cold Coffee"]),
        (0.07, ["Momos", "Coke"]),
        (0.07, ["Aloo Paratha", "Sweet Lassi"]),
        (0.06, ["Chole Bhature", "Mango Lassi"]),
        (0.06, ["Veg Biryani", "Sweet Lassi"]),
        (0.05, ["Kadai Paneer", "Butter Naan"]),
        (0.10, ["Chicken Biryani", "Cold Coffee", "French Fries"]),
        (0.08, ["Paneer Butter Masala", "Butter Naan", "Sweet Lassi"]),
        (0.06, ["Chicken Fried Rice", "Cold Coffee"]),
    ]

    samudra_patterns = [
        (0.25, ["Full Meals", "Spiced Buttermilk"]),
        (0.22, ["Fish Curry Meals", "Black Tea"]),
        (0.18, ["Puttu Kadala", "Black Tea"]),
        (0.15, ["Appam Stew", "Black Coffee"]),
        (0.12, ["Chicken Curry", "Ghee Rice"]),
        (0.11, ["Beef Fry", "Ghee Rice"]),
        (0.10, ["Egg Puffs", "Black Tea"]),
        (0.09, ["Fish Cutlet", "Fresh Lime Soda"]),
        (0.08, ["Idiyappam", "Black Tea"]),
        (0.07, ["Meat Puffs", "Black Coffee"]),
        (0.07, ["Tapioca & Fish Curry", "Black Tea"]),
        (0.06, ["Chapati Dal", "Spiced Buttermilk"]),
        (0.06, ["Chicken Cutlet", "Mint Lime"]),
        (0.05, ["Ghee Dosa", "Black Coffee"]),
        (0.05, ["Full Meals", "Fresh Lime Soda"]),
        (0.09, ["Fish Curry Meals", "Spiced Buttermilk", "Black Tea"]),
        (0.07, ["Chicken Curry", "Ghee Rice", "Spiced Buttermilk"]),
    ]

    historical_orders = []
    # Generate ~85 orders per canteen (≈255 total) based on weighted patterns
    ORDERS_PER_CANTEEN = 85

    for canteen_id, patterns in [
        ("sopanam", sopanam_patterns),
        ("mba", mba_patterns),
        ("samudra", samudra_patterns),
    ]:
        # Get canteen menu items for price lookup
        canteen_menu = await db.menu_items.find({"canteen_id": canteen_id}, {"_id": 0, "name": 1, "item_id": 1, "price": 1}).to_list(200)
        price_map = {item["name"]: item for item in canteen_menu}

        # Build weighted list of patterns for random selection
        weighted_patterns = []
        for prob, items in patterns:
            count = max(1, round(prob * ORDERS_PER_CANTEEN))
            weighted_patterns.extend([items] * count)

        random.shuffle(weighted_patterns)
        # Trim / extend to exactly ORDERS_PER_CANTEEN
        while len(weighted_patterns) < ORDERS_PER_CANTEEN:
            weighted_patterns.append(random.choice([p[1] for p in patterns]))
        weighted_patterns = weighted_patterns[:ORDERS_PER_CANTEEN]

        for i, item_names in enumerate(weighted_patterns):
            order_items = []
            total_amount = 0.0
            for name in item_names:
                menu_item = price_map.get(name)
                price = menu_item["price"] if menu_item else 50.0
                item_id = menu_item["item_id"] if menu_item else f"item_{canteen_id}_unknown"
                order_items.append({
                    "item_id": item_id,
                    "item_name": name,
                    "quantity": 1,
                    "price_at_order": price,
                })
                total_amount += price

            # Spread over last 30 days for realistic time distribution
            days_ago = random.randint(0, 30)
            hours_ago = random.randint(0, 23)
            created_time = datetime.now(timezone.utc) - timedelta(days=days_ago, hours=hours_ago)

            historical_orders.append({
                "order_id": f"order_hist_{uuid.uuid4().hex[:12]}",
                "student_id": f"student_{random.randint(1, 50):03d}",
                "items": order_items,
                "canteen_id": canteen_id,
                "token_number": random.randint(1000000, 9999999),
                "status": "COMPLETED",
                "payment_id": f"pay_{uuid.uuid4().hex[:8]}",
                "razorpay_order_id": f"order_{uuid.uuid4().hex[:8]}",
                "razorpay_payment_id": f"pay_{uuid.uuid4().hex[:8]}",
                "total_amount": total_amount,
                "created_at": created_time.isoformat(),
                "updated_at": created_time.isoformat(),
                "expires_at": (created_time + timedelta(hours=1)).isoformat(),
            })

    if historical_orders:
        await db.orders.insert_many(historical_orders)
        print(f"✅ {len(historical_orders)} historical COMPLETED orders seeded (Apriori training data)")
    
    
    
    print("\n🎉 Database seeded successfully!")
    print("\n📋 Management Login Credentials:")
    print("1. Super Admin: canteenmanager@amrita.edu / admin123")
    print("2. Sopanam Manager: sopanam-admin@amrita.edu / sopanam123")
    print("3. MBA Manager: mba-admin@amrita.edu / mba123")
    print("4. Samudra Manager: samudra-admin@amrita.edu / samudra123")
    print("\n👥 Crew Login Credentials:")
    print("1. Sopanam Crew: crew-sopanam@campusbites.com / crew123")
    print("2. MBA Crew: crew-mba@campusbites.com / crew123")
    print("3. Samudra Crew: crew-samudra@campusbites.com / crew123")
    print("\n🎓 Student Login: CB.SC.U4CSE23001 / test123 (new databases only)")

if __name__ == "__main__":
    asyncio.run(seed_database())
