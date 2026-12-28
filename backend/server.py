from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from fastapi import FastAPI, APIRouter, HTTPException, Depends, Response, Body
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import asyncio
import hmac
import httpx
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
import razorpay
import socketio
import uuid
from pydantic import BaseModel, EmailStr, Field

# Import local modules
import email_utils
import nutritionist
from food_images import find_food_image, placeholder_image
from models import (
    Bill, Canteen, CrewLogin, GymGoalInput, ManagementLogin, MenuItem, MenuItemCreate, MenuItemUpdate,
    Order, OrderBatchDelete, OrderCreate, OrderRating, OrderStatusUpdate, PaymentVerification,
    RateOrderInput, RecommendationInput, SendOtpRequest, StudentLogin, StudentRegister, SymptomInput, User,
)
from auth_utils import (
    hash_password, verify_password, create_jwt_token, get_current_user, generate_token_number,
    jwt_secret, verify_jwt_token,
)
from ai_service import ai_service, ask_gemini
from order_service import (
    STATUS_TRANSITIONS, expire_unpaid_orders, price_order, release_stock, reserve_stock,
    with_item_details,
)
from recommendation_apriori import get_apriori_recommendations, get_frequent_combos
from settings import (
    APP_TIMEZONE, cors_origins, env_flag, env_value, local_day_start, parse_stored_date, to_utc_iso,
)

jwt_secret()  # Refuse to start with a missing or publicly known secret

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Razorpay: simulated payments unless RAZORPAY_ENABLED=true
RAZORPAY_ENABLED = env_flag('RAZORPAY_ENABLED')
RAZORPAY_KEY_ID = env_value('RAZORPAY_KEY_ID')
razorpay_client = None
if RAZORPAY_ENABLED:
    if not (RAZORPAY_KEY_ID and env_value('RAZORPAY_KEY_SECRET')):
        raise RuntimeError("RAZORPAY_ENABLED=true needs RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET")
    razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, env_value('RAZORPAY_KEY_SECRET')))

# Socket.IO setup
CORS_ORIGINS = cors_origins()
sio = socketio.AsyncServer(async_mode='asgi', cors_allowed_origins=CORS_ORIGINS)

# Create the main app
app = FastAPI()

# Assignment form routes (login required)
from assignment_routes import get_assignment_router
app.include_router(get_assignment_router(db), dependencies=[Depends(get_current_user)])

# Mount static folder for local images
if os.path.isdir(os.path.join(ROOT_DIR, "static")):
    app.mount("/static", StaticFiles(directory=os.path.join(ROOT_DIR, "static")), name="static")

background_tasks = []  # Keeps references so the tasks are not garbage collected

@app.on_event("startup")
async def startup_db_client():
    try:
        await db.otps.create_index("expires_at", expireAfterSeconds=0)
        await db.orders.create_index("order_id")
        await db.orders.create_index("token_number")
    except Exception as e:
        logging.error(f"Failed to create indexes: {e}")

    async def _expire_orders():
        while True:
            try:
                for order in await expire_unpaid_orders(db):
                    await emit_order_update({**order, "status": "CANCELLED"})
            except Exception as e:
                logging.error(f"Expiring unpaid orders failed: {e}")
            await asyncio.sleep(60)

    background_tasks.append(asyncio.create_task(_expire_orders()))

    # ── Keep-Alive: self-ping to prevent Render free tier sleep ──

    async def _keep_alive():
        # Wait 10s after startup before first ping (let server fully initialize)
        await asyncio.sleep(10)
        PING_INTERVAL = 10  # 10 seconds as requested
        SELF_URL = os.environ.get("RENDER_EXTERNAL_URL", "")
        if not SELF_URL:
            logging.info("Keep-alive: RENDER_EXTERNAL_URL not set — skipping (local dev)")
            return
        health_url = f"{SELF_URL}/api/health"
        logging.info(f"Keep-alive started — pinging {health_url} every {PING_INTERVAL}s")
        while True:
            try:
                async with httpx.AsyncClient(timeout=10) as c:
                    r = await c.get(health_url)
                    logging.info(f"Keep-alive ping → {r.status_code}")
            except Exception as e:
                logging.warning(f"Keep-alive ping failed: {e}")
            await asyncio.sleep(PING_INTERVAL)

    background_tasks.append(asyncio.create_task(_keep_alive()))

# Socket.IO app
socket_app = socketio.ASGIApp(sio, app)

# Create API router
api_router = APIRouter(prefix="/api")

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# CORS: only the frontend URLs listed in CORS_ORIGINS may call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def log_requests(request, call_next):
    import time
    start_time = time.time()
    response = await call_next(request)
    process_time = time.time() - start_time
    logging.info(f"REQUEST: {request.method} {request.url.path} - Status: {response.status_code} - Time: {process_time:.4f}s")
    return response

# ── Health check endpoint (used by Render + keep-alive pinger) ──────────────
@app.get("/api/health")
async def health_check():
    return {"status": "ok", "message": "Campus Bites backend is running 🚀"}

# Cache Control Middleware
@app.middleware("http")
async def add_cache_control_header(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=86400"
        return response
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

# ============================================
# AUTH ENDPOINTS
# ============================================
@api_router.post("/auth/student/send-otp")
async def send_otp(request: SendOtpRequest):
    """Email a one-time code to a student who is registering"""
    if await db.users.find_one({"email": request.email}):
        raise HTTPException(status_code=400, detail="Email already registered")

    now = datetime.now(timezone.utc)
    previous = await db.otps.find_one({"email": request.email})
    if previous and parse_stored_date(previous["sent_at"]) > now - timedelta(seconds=30):
        raise HTTPException(status_code=429, detail="Please wait 30 seconds before requesting another OTP")

    otp = str(secrets.randbelow(900000) + 100000)
    try:
        delivery = await email_utils.send_otp(request.email, otp)
    except Exception as e:
        logging.error(f"OTP email failed: {e}")
        raise HTTPException(status_code=502, detail="Could not send the OTP email. Please try again later.")

    await db.otps.update_one(
        {"email": request.email},
        {"$set": {
            "otp_hash": hash_password(otp),
            "attempts": 0,
            "sent_at": now,
            "expires_at": now + timedelta(minutes=10),
        }},
        upsert=True,
    )

    if delivery == "terminal":
        return {"message": "OTP printed in the backend terminal (email is not configured)", "delivery": delivery}
    return {"message": "OTP sent! Please check your email.", "delivery": delivery}


async def check_otp(email: str, otp: str):
    """Raise unless the OTP is correct. Allows 5 attempts per code."""
    record = await db.otps.find_one_and_update({"email": email}, {"$inc": {"attempts": 1}})
    if not record or parse_stored_date(record["expires_at"]) < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Invalid or expired OTP")
    if record["attempts"] >= 5:
        raise HTTPException(status_code=429, detail="Too many wrong attempts. Please request a new OTP.")
    if not verify_password(otp, record["otp_hash"]):
        raise HTTPException(status_code=400, detail="Invalid or expired OTP")


def check_signup_code(env_name: str, code: str):
    """Staff accounts need the invite code that is set on the server."""
    expected = env_value(env_name)
    if not expected:
        raise HTTPException(status_code=403, detail="Staff signup is disabled. Ask the administrator for an account.")
    if not hmac.compare_digest(expected.encode(), code.strip().encode()):
        raise HTTPException(status_code=403, detail="Invalid invite code")

@api_router.post("/auth/student/register")
async def student_register(data: StudentRegister):
    """Register a new student"""
    if await db.users.find_one({"roll_number": data.roll_number}):
        raise HTTPException(status_code=400, detail="Roll number already registered")
    if await db.users.find_one({"email": data.email}):
        raise HTTPException(status_code=400, detail="Email already registered")
    await check_otp(data.email, data.otp)
    
    # Create user
    user = User(
        roll_number=data.roll_number,
        password_hash=hash_password(data.password),
        name=data.name,
        email=data.email,
        role="student"
    )
    
    user_dict = user.model_dump()
    user_dict['created_at'] = user_dict['created_at'].isoformat()
    
    await db.users.insert_one(user_dict)
    
    # Clear the used OTP
    await db.otps.delete_one({"email": data.email})
    
    # Create JWT token
    token = create_jwt_token(user.user_id, user.role)
    
    return {
        "user": {
            "user_id": user.user_id,
            "name": user.name,
            "roll_number": user.roll_number,
            "role": user.role
        },
        "token": token
    }

@api_router.post("/auth/student/login")
async def student_login(data: StudentLogin, response: Response):
    """Student login"""
    user_doc = await db.users.find_one({"roll_number": data.roll_number, "role": "student"}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not verify_password(data.password, user_doc.get('password_hash')):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    # Create JWT token
    token = create_jwt_token(user_doc['user_id'], user_doc['role'])
    
    # Set httpOnly cookie
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7*24*60*60,
        path="/"
    )
    
    return {
        "user": {
            "user_id": user_doc['user_id'],
            "name": user_doc['name'],
            "roll_number": user_doc['roll_number'],
            "role": user_doc['role']
        },
        "token": token
    }

@api_router.get("/auth/google/callback")
async def google_auth_callback(session_id: str):
    """Google OAuth callback. Only signs in staff accounts that already exist."""
    async with httpx.AsyncClient() as http_client:
        response = await http_client.get(
            "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data",
            headers={"X-Session-ID": session_id}
        )
    if response.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid session")

    user_doc = await db.users.find_one({"email": response.json()['email']}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=403, detail="No account exists for this email")

    return {
        "user_id": user_doc['user_id'],
        "email": user_doc['email'],
        "name": user_doc['name'],
        "role": user_doc['role'],
        "session_token": create_jwt_token(user_doc['user_id'], user_doc['role'], user_doc.get('canteen_id'))
    }

@api_router.post("/auth/crew/login")
async def crew_login(data: CrewLogin, response: Response):
    """Crew login with email and password"""
    user_doc = await db.users.find_one({"email": data.email, "role": "crew"}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not verify_password(data.password, user_doc.get('password_hash')):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    token = create_jwt_token(user_doc['user_id'], user_doc['role'], user_doc.get('canteen_id'))
    
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7*24*60*60,
        path="/"
    )
    
    return {
        "user": {
            "user_id": user_doc['user_id'],
            "name": user_doc['name'],
            "email": user_doc['email'],
            "role": user_doc['role'],
            "canteen_id": user_doc.get('canteen_id')
        },
        "token": token
    }

@api_router.post("/auth/management/login")
async def management_login(data: ManagementLogin, response: Response):
    """Management login with email and password"""
    user_doc = await db.users.find_one({"email": data.email, "role": "management"}, {"_id": 0})
    if not user_doc:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not verify_password(data.password, user_doc.get('password_hash')):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    token = create_jwt_token(user_doc['user_id'], user_doc['role'])
    
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        secure=True,
        samesite="none",
        max_age=7*24*60*60,
        path="/"
    )
    
    return {
        "user": {
            "user_id": user_doc['user_id'],
            "name": user_doc['name'],
            "email": user_doc['email'],
            "role": user_doc['role'],
            "canteen_id": user_doc.get('canteen_id')
        },
        "token": token
    }

# Crew Signup
@api_router.post("/auth/crew/signup")
async def crew_signup(
    email: EmailStr = Body(...), password: str = Body(..., min_length=6), name: str = Body(...),
    canteen_id: str = Body(...), invite_code: str = Body("")
):
    """Crew signup endpoint (needs CREW_SIGNUP_CODE)"""
    check_signup_code("CREW_SIGNUP_CODE", invite_code)
    if not await db.canteens.find_one({"canteen_id": canteen_id}):
        raise HTTPException(status_code=400, detail="Unknown canteen")
    # Check if user already exists
    existing_user = await db.users.find_one({"email": email})
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    # Create new crew user
    user = User(
        email=email,
        name=name,
        role="crew",
        canteen_id=canteen_id
    )
    user_dict = user.model_dump()
    user_dict['created_at'] = user_dict['created_at'].isoformat()
    user_dict['password_hash'] = hash_password(password)
    
    await db.users.insert_one(user_dict)
    
    # Generate token with canteen_id
    token = create_jwt_token(user.user_id, "crew", canteen_id)
    
    return {
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
            "canteen_id": user.canteen_id
        },
        "token": token
    }

# Management Signup
@api_router.post("/auth/management/signup")
async def management_signup(
    email: EmailStr = Body(...), password: str = Body(..., min_length=6), name: str = Body(...),
    invite_code: str = Body("")
):
    """Management signup endpoint (needs MANAGEMENT_SIGNUP_CODE)"""
    check_signup_code("MANAGEMENT_SIGNUP_CODE", invite_code)
    # Check if user already exists
    existing_user = await db.users.find_one({"email": email})
    if existing_user:
        raise HTTPException(status_code=400, detail="Email already registered")
    
    # Create new management user
    user = User(
        email=email,
        name=name,
        role="management"
    )
    user_dict = user.model_dump()
    user_dict['created_at'] = user_dict['created_at'].isoformat()
    user_dict['password_hash'] = hash_password(password)
    
    await db.users.insert_one(user_dict)
    
    # Generate token
    token = create_jwt_token(user.user_id, "management")
    
    return {
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "name": user.name,
            "role": user.role
        },
        "token": token
    }

@api_router.get("/auth/me")
async def get_me(user: dict = Depends(get_current_user)):
    """Get current user info"""
    user_doc = await db.users.find_one({"user_id": user['user_id']}, {"_id": 0, "password_hash": 0})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    return user_doc

@api_router.post("/auth/logout")
async def logout(response: Response):
    """Logout user"""
    response.delete_cookie("session_token")
    return {"message": "Logged out successfully"}

# ============================================
# CANTEEN ENDPOINTS
# ============================================

@api_router.get("/canteens", response_model=List[Canteen])
async def get_canteens():
    """Get all canteens"""
    canteens = await db.canteens.find({}, {"_id": 0}).to_list(10)
    return canteens

# ============================================
# MENU ENDPOINTS
# ============================================

@api_router.get("/menu/{canteen_id}", response_model=List[MenuItem])
async def get_menu(canteen_id: str):
    """Get menu for a specific canteen"""
    items = await db.menu_items.find({"canteen_id": canteen_id}, {"_id": 0}).to_list(100)
    return items

@api_router.get("/menu/item/{item_id}", response_model=MenuItem)
async def get_menu_item(item_id: str):
    """Get specific menu item details"""
    item = await db.menu_items.find_one({"item_id": item_id}, {"_id": 0})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item

@api_router.post("/menu", response_model=MenuItem)
async def create_menu_item(item: MenuItemCreate, user: dict = Depends(get_current_user)):
    """Create new menu item (Management only)"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    if not item.image_url:
        item.image_url = find_food_image(item.name) or placeholder_image(item.name)

    menu_item = MenuItem(**item.model_dump())
    item_dict = menu_item.model_dump()
    item_dict['created_at'] = item_dict['created_at'].isoformat()
    await db.menu_items.insert_one(item_dict)
    return menu_item

def menu_scope(item_id: str, user: dict) -> dict:
    """Crew can only change items of their own canteen"""
    scope = {"item_id": item_id}
    if user['role'] == 'crew':
        scope["canteen_id"] = user.get('canteen_id')
    return scope

@api_router.patch("/menu/{item_id}")
async def update_menu_item(item_id: str, update: MenuItemUpdate, user: dict = Depends(get_current_user)):
    """Update menu item (Management/Crew)"""
    if user['role'] not in ['management', 'crew']:
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    update_data = {k: v for k, v in update.model_dump().items() if v is not None}
    if user['role'] == 'crew':
        update_data.pop('canteen_id', None)
    if not update_data:
        raise HTTPException(status_code=400, detail="No update data provided")
    
    result = await db.menu_items.update_one(menu_scope(item_id, user), {"$set": update_data})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Item not found")
    
    return {"message": "Item updated successfully"}

@api_router.delete("/menu/{item_id}")
async def delete_menu_item(item_id: str, user: dict = Depends(get_current_user)):
    """Delete menu item (Management/Crew)"""
    if user['role'] not in ['management', 'crew']:
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    result = await db.menu_items.delete_one(menu_scope(item_id, user))
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Item not found")
    
    return {"message": "Item deleted successfully"}

# ============================================
# MANAGEMENT ANALYTICS ENDPOINTS
# ============================================

@api_router.get("/management/analytics/revenue")
async def get_revenue_analytics(canteen_id: str = None, user: dict = Depends(get_current_user)):
    """Get revenue analytics"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    try:
        match_filter = {"status": "COMPLETED"}
        if canteen_id:
            match_filter["canteen_id"] = canteen_id
        
        # Get total revenue
        pipeline = [
            {"$match": match_filter},
            {"$group": {
                "_id": None,
                "total_revenue": {"$sum": "$total_amount"},
                "total_orders": {"$sum": 1},
                "avg_order_value": {"$avg": "$total_amount"}
            }}
        ]
        
        result = await db.orders.aggregate(pipeline).to_list(1)
        
        if result:
            return {
                "total_revenue": result[0]["total_revenue"],
                "total_orders": result[0]["total_orders"],
                "avg_order_value": result[0]["avg_order_value"]
            }
        else:
            return {
                "total_revenue": 0,
                "total_orders": 0,
                "avg_order_value": 0
            }
    except Exception as e:
        logging.error(f"Revenue analytics error: {e}")
        return {
            "total_revenue": 0,
            "total_orders": 0,
            "avg_order_value": 0
        }

@api_router.get("/management/analytics/top-items")
async def get_top_items(canteen_id: str = None, user: dict = Depends(get_current_user)):
    """Get top selling items"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    try:
        match_filter = {"status": "COMPLETED"}
        if canteen_id:
            match_filter["canteen_id"] = canteen_id
        
        pipeline = [
            {"$match": match_filter},
            {"$unwind": "$items"},
            {"$group": {
                "_id": "$items.item_id",
                "name": {"$first": {"$ifNull": ["$items.item_name", "$items.name"]}},
                "quantity": {"$sum": "$items.quantity"},
                "revenue": {"$sum": {"$multiply": [{"$ifNull": ["$items.price_at_order", "$items.price"]}, "$items.quantity"]}}
            }},
            {"$sort": {"quantity": -1}},
            {"$limit": 10}
        ]
        
        items = await db.orders.aggregate(pipeline).to_list(10)
        return items
    except Exception as e:
        logging.error(f"Top items error: {e}")
        return []

@api_router.get("/management/analytics/daily-summary")
async def get_daily_summary(canteen_id: str = None, user: dict = Depends(get_current_user)):
    """Get daily summary"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    try:
        
        match_filter = {
            "created_at": {"$gte": to_utc_iso(local_day_start())},
            "status": "COMPLETED"
        }
        if canteen_id:
            match_filter["canteen_id"] = canteen_id
        
        pipeline = [
            {"$match": match_filter},
            {"$group": {
                "_id": None,
                "total_orders": {"$sum": 1},
                "total_revenue": {"$sum": "$total_amount"}
            }}
        ]
        
        result = await db.orders.aggregate(pipeline).to_list(1)
        
        if result:
            return {
                "total_orders": result[0]["total_orders"],
                "total_revenue": result[0]["total_revenue"]
            }
        else:
            return {
                "total_orders": 0,
                "total_revenue": 0
            }
    except Exception as e:
        logging.error(f"Daily summary error: {e}")
        return {
            "total_orders": 0,
            "total_revenue": 0
        }

@api_router.get("/management/analytics/peak-hours")
async def get_peak_hours(canteen_id: str = None, user: dict = Depends(get_current_user)):
    """Get peak hours analysis"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    try:
        match_filter = {"status": "COMPLETED"}
        if canteen_id:
            match_filter["canteen_id"] = canteen_id
        
        # Group by hour
        pipeline = [
            {"$match": match_filter},
            {"$group": {
                "_id": {"$hour": {"date": {"$toDate": "$created_at"}, "timezone": APP_TIMEZONE}},
                "order_count": {"$sum": 1}
            }},
            {"$sort": {"order_count": -1}}
        ]
        
        hours = await db.orders.aggregate(pipeline).to_list(24)
        
        if hours:
            peak_hour = hours[0]["_id"]
            # Convert to dictionary for frontend: "12:00": 5
            peak_hours_dict = {f"{h['_id']:02d}:00": h['order_count'] for h in hours}
            
            return {
                "peak_hour": f"{peak_hour:02d}:00 - {(peak_hour + 1) % 24:02d}:00",
                "peak_hour_orders": hours[0]["order_count"],
                "busiest_hour": f"{peak_hour:02d}:00",
                "busiest_hour_orders": hours[0]["order_count"],
                "peak_hours": peak_hours_dict,
                "hours_data": hours
            }
        else:
            return {
                "peak_hour": "12:00 - 13:00",
                "peak_hour_orders": 0,
                "busiest_hour": "12:00",
                "busiest_hour_orders": 0,
                "peak_hours": {},
                "hours_data": []
            }
    except Exception as e:
        logging.error(f"Peak hours error: {e}")
        return {
            "peak_hour": "12:00 - 13:00",
            "peak_hour_orders": 0, 
            "peak_hours": {},
            "hours_data": []
        }

@api_router.get("/management/analytics/combos")
async def management_frequent_combos(canteen_id: str = None, user: dict = Depends(get_current_user)):
    """Get frequent item combinations using Apriori algorithm"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    try:
        # Fetch all COMPLETED orders
        match_filter = {"status": "COMPLETED"}
        if canteen_id:
            match_filter["canteen_id"] = canteen_id

        all_orders = await db.orders.find(match_filter, {"_id": 0, "items": 1}).to_list(length=2000)

        # Build transaction list of item name lists
        transactions = []
        for order in all_orders:
            names = [item.get("item_name") or item.get("name") for item in order.get("items", [])]
            names = [n for n in names if n]  # filter None
            if len(names) >= 2:
                transactions.append(names)

        combos = get_frequent_combos(transactions, min_support=0.03, min_confidence=0.25, top_n=10)

        return {"combos": combos, "algorithm": "apriori", "orders_analysed": len(transactions)}
    except Exception as e:
        logging.error(f"Combos (Apriori) error: {e}")
        return {"combos": [], "algorithm": "apriori", "orders_analysed": 0}


@api_router.post("/management/ai-insights")
async def get_ai_insights(canteen_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    """Business insights computed from real orders and stock"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")

    scope = {"canteen_id": canteen_id} if canteen_id else {}
    orders = await db.orders.find({"status": "COMPLETED", **scope}, {"_id": 0}).to_list(10000)

    total_revenue = sum(order['total_amount'] for order in orders)
    sales = {}
    for order in orders:
        for item in order['items']:
            name = item.get('item_name') or item.get('name') or 'Item'
            price = item.get('price_at_order', item.get('price', 0))
            entry = sales.setdefault(item['item_id'], {"item_name": name, "quantity": 0, "revenue": 0})
            entry["quantity"] += item['quantity']
            entry["revenue"] += item['quantity'] * price

    peak_data = await ai_service.predict_peak_hours(orders)
    insights = await ai_service.generate_management_insights({
        "total_orders": len(orders),
        "total_revenue": total_revenue,
        "average_order_value": total_revenue / len(orders) if orders else 0,
        "top_items": sorted(sales.values(), key=lambda s: s["quantity"], reverse=True)[:5],
        "peak_hours": peak_data.get('peak_hours', {})
    })

    low_stock = await db.menu_items.find(
        {"stock_qty": {"$lte": 10}, **scope}, {"_id": 0, "name": 1, "stock_qty": 1, "canteen_id": 1}
    ).sort("stock_qty", 1).to_list(10)
    if low_stock:
        names = ", ".join(f"{i['name']} ({i['stock_qty']} left)" for i in low_stock)
        insights["recommendations"].insert(0, {
            "priority": "high",
            "category": "inventory",
            "title": "Restock Needed",
            "suggestion": f"Low stock: {names}"
        })
    return insights


# ─── Weekly Revenue (last 7 days) ──────────────────────────────────────────
@api_router.get("/management/analytics/weekly-revenue")
async def get_weekly_revenue(canteen_id: str = None, user: dict = Depends(get_current_user)):
    """Return daily revenue for the last 7 days (for area chart)."""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    try:
        days = []
        for i in range(6, -1, -1):
            day_start = local_day_start(i)
            day_end   = day_start + timedelta(days=1)
            match = {"status": "COMPLETED",
                     "created_at": {"$gte": to_utc_iso(day_start), "$lt": to_utc_iso(day_end)}}
            if canteen_id:
                match["canteen_id"] = canteen_id
            pipeline = [{"$match": match},
                        {"$group": {"_id": None, "revenue": {"$sum": "$total_amount"}, "orders": {"$sum": 1}}}]
            result = await db.orders.aggregate(pipeline).to_list(1)
            days.append({
                "day": day_start.strftime("%a"),
                "date": day_start.strftime("%d %b"),
                "revenue": round(result[0]["revenue"], 2) if result else 0,
                "orders":  result[0]["orders"] if result else 0
            })
        return days
    except Exception as e:
        logging.error(f"Weekly revenue error: {e}")
        return []

# ─── Student Spending by Category ──────────────────────────────────────────


# ============================================
# WELLNESS AI ENDPOINTS  (Gemini-powered)
# ============================================

GEMINI_API_KEY = env_value('GEMINI_API_KEY')


@api_router.post("/ai/recommendations/symptom")
async def nutritionist_chat(data: SymptomInput, user: dict = Depends(get_current_user)):
    """AI Nutritionist chat: Gemini when configured, otherwise menu-aware rules"""
    query = {"available": True, "stock_qty": {"$gt": 0}}
    if data.canteen_id:
        query["canteen_id"] = data.canteen_id
    items = await db.menu_items.find(query, {"_id": 0}).to_list(500)
    history = [message.model_dump() for message in data.history[-12:]]
    return await nutritionist.reply(data.symptom.strip(), history, items)


# ============================================
# AI CART RECOMMENDATIONS (Order-History-Aware)
# ============================================

@api_router.post("/ai/recommendations/cart")
async def ai_cart_recommendations(
    data: RecommendationInput,
    user: dict = Depends(get_current_user)
):
    """
    Smart cart recommendations powered by Gemini.
    Reads the user's personal order history + current cart, suggests what to add.
    Falls back to smart category-based suggestions if Gemini is unavailable.
    """
    current_items = data.current_items  # names of items currently in cart
    canteen_id = data.canteen_id

    # 1. Fetch available menu items from this canteen
    query = {"available": True}
    if canteen_id:
        query["canteen_id"] = canteen_id
    available_items = await db.menu_items.find(query, {"_id": 0}).to_list(200)
    if not available_items:
        return {"recommendations": [], "source": "none"}

    # 2. Fetch user's last 15 completed orders
    user_orders = await db.orders.find(
        {"student_id": user["user_id"], "status": "COMPLETED"},
        {"_id": 0, "items": 1}
    ).sort("created_at", -1).limit(15).to_list(15)

    past_items = []
    for order in user_orders:
        for it in order.get("items", []):
            name = it.get("item_name") or it.get("name")
            if name and name not in past_items:
                past_items.append(name)

    # Don't recommend what's already in cart
    cart_set = set(i.lower() for i in current_items)
    exclude = set(i.lower() for i in current_items)

    # Build menu summary (exclude items already in cart)
    available_names = [
        f"{i['name']} ({i.get('category','')})"
        for i in available_items
        if i["name"].lower() not in exclude
    ]
    menu_str = ", ".join(available_names[:80])  # cap for prompt size

    cart_str = ", ".join(current_items) if current_items else "nothing yet"
    history_str = ", ".join(past_items[:20]) if past_items else "no history available"

    # ── Gemini path ──────────────────────────────────────────────────────────
    if GEMINI_API_KEY:
        prompt = f"""You are a smart canteen recommendation AI.

A student has these items in their cart: {cart_str}
Their past orders include: {history_str}
Available menu items (not in cart): {menu_str}

Suggest exactly 3 items from the available list that pair well with their cart items.
Consider what drinks/sides/desserts complement their main dish.
For example: biryani → lime juice / coke / raita; dosa → filter coffee / vada.

Reply ONLY in this JSON format (no markdown):
{{
  "recommendations": ["Item Name 1", "Item Name 2", "Item Name 3"],
  "reason": "One short sentence on why these pair well."
}}"""

        gemini_text = await ask_gemini(prompt)
        if gemini_text:
            try:
                import json as _json, re as _re
                m = _re.search(r'\{[\s\S]*\}', gemini_text)
                if m:
                    parsed = _json.loads(m.group())
                    rec_names = parsed.get("recommendations", [])
                    reason = parsed.get("reason", "")
                    recs = []
                    for name in rec_names:
                        match = next(
                            (i for i in available_items
                             if name.lower() in i["name"].lower() or i["name"].lower() in name.lower()),
                            None
                        )
                        if match:
                            recs.append({
                                "item_id": match["item_id"],
                                "item_name": match["name"],
                                "name": match["name"],
                                "price": match.get("price"),
                                "image_url": match.get("image_url"),
                                "canteen_id": match["canteen_id"],
                                "nutrition": match.get("nutrition", {}),
                                "reason": reason
                            })
                    if recs:
                        return {"recommendations": recs, "source": "gemini"}
            except Exception as e:
                logging.warning(f"AI cart rec parse error: {e}")

    # ── Smart fallback: category-based pairing ────────────────────────────────
    # If cart has main course → prefer beverages; if beverages → prefer snacks/mains
    cart_categories = set()
    for name in current_items:
        match = next((i for i in available_items if i["name"].lower() == name.lower()), None)
        if match:
            cart_categories.add(match.get("category", ""))

    if "Main Course" in cart_categories or "Breakfast" in cart_categories:
        prefer_cats = ["Beverages", "Snacks", "Desserts"]
    elif "Beverages" in cart_categories:
        prefer_cats = ["Snacks", "Main Course", "Breakfast"]
    else:
        prefer_cats = ["Beverages", "Snacks", "Main Course"]

    candidates = [
        i for i in available_items
        if i["name"].lower() not in exclude and i.get("category") in prefer_cats
    ]
    import random as _rand
    _rand.shuffle(candidates)
    top = candidates[:3]

    return {
        "recommendations": [{
            "item_id": i["item_id"],
            "item_name": i["name"],
            "name": i["name"],
            "price": i.get("price"),
            "image_url": i.get("image_url"),
            "canteen_id": i["canteen_id"],
            "nutrition": i.get("nutrition", {}),
            "reason": "Goes great with your order"
        } for i in top],
        "source": "smart-fallback"
    }


# ============================================
# ORDER ENDPOINTS
# ============================================

@api_router.get("/config/payment")
async def get_payment_config():
    """Get payment configuration"""
    return {
        "razorpay_key_id": RAZORPAY_KEY_ID,
        "test_mode": not RAZORPAY_ENABLED
    }

@api_router.post("/orders")
async def create_order(order_data: OrderCreate, user: dict = Depends(get_current_user)):
    """Create new order"""
    if user['role'] != 'student':
        raise HTTPException(status_code=403, detail="Only students can place orders")

    lines = await price_order(db, order_data.canteen_id, order_data.items)
    total_amount = round(sum(line["price_at_order"] * line["quantity"] for line in lines), 2)
    if order_data.total_amount is not None and abs(order_data.total_amount - total_amount) > 0.01:
        raise HTTPException(
            status_code=409,
            detail=f"Prices have changed. The new total is ₹{total_amount:.2f}. Please review your cart."
        )

    token_number = generate_token_number()
    while await db.orders.find_one({"token_number": token_number}, {"_id": 1}):
        token_number = generate_token_number()

    await reserve_stock(db, lines)
    order = Order(
        student_id=user['user_id'],
        items=lines,
        canteen_id=order_data.canteen_id,
        token_number=token_number,
        status="PENDING_PAYMENT",
        stock_reserved=True,
        total_amount=total_amount,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10)
    )
    order_dict = order.model_dump()
    for field in ('created_at', 'updated_at', 'expires_at'):
        order_dict[field] = order_dict[field].isoformat()
    await db.orders.insert_one(order_dict)

    if RAZORPAY_ENABLED:
        try:
            razorpay_order = await asyncio.to_thread(razorpay_client.order.create, {
                "amount": round(total_amount * 100),
                "currency": "INR",
                "payment_capture": 1
            })
            razorpay_order_id = razorpay_order['id']
        except Exception as e:
            logging.error(f"Razorpay order creation failed: {e}")
            await db.orders.update_one({"order_id": order.order_id}, {"$set": {"status": "CANCELLED"}})
            await release_stock(db, order.order_id)
            raise HTTPException(status_code=502, detail="Payment gateway is unavailable. Please try again.")
    else:
        # Test mode - simulate order ID
        razorpay_order_id = f"order_test_{uuid.uuid4().hex[:12]}"
    await db.orders.update_one(
        {"order_id": order.order_id}, {"$set": {"razorpay_order_id": razorpay_order_id}}
    )

    return {
        "order_id": order.order_id,
        "token_number": token_number,
        "razorpay_order_id": razorpay_order_id,
        "razorpay_key_id": RAZORPAY_KEY_ID,
        "amount": total_amount,
        "test_mode": not RAZORPAY_ENABLED
    }

@api_router.post("/orders/{order_id}/verify-payment")
async def verify_payment(order_id: str, verification: PaymentVerification, user: dict = Depends(get_current_user)):
    """Verify Razorpay payment. Safe to call twice: only the first call has any effect."""
    order = await db.orders.find_one({"order_id": order_id, "student_id": user['user_id']}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    if RAZORPAY_ENABLED:
        try:
            razorpay_client.utility.verify_payment_signature({
                'razorpay_order_id': order['razorpay_order_id'],
                'razorpay_payment_id': verification.payment_id,
                'razorpay_signature': verification.signature
            })
        except Exception:
            raise HTTPException(status_code=400, detail="Payment verification failed")

    now = datetime.now(timezone.utc).isoformat()
    payable = [{"status": "PENDING_PAYMENT"}]
    if RAZORPAY_ENABLED:
        # The student really paid, so honour the order even if the window had just closed
        payable.append({"status": "CANCELLED", "cancel_reason": "payment_timeout"})
    else:
        payable[0]["expires_at"] = {"$gte": now}

    paid = await db.orders.find_one_and_update(
        {"order_id": order_id, "$or": payable},
        {"$set": {"status": "REQUESTED", "razorpay_payment_id": verification.payment_id, "updated_at": now},
         "$unset": {"cancel_reason": ""}}
    )
    if not paid:
        current = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
        if current.get("razorpay_payment_id"):
            return {"message": "Payment already verified", "status": current["status"]}
        raise HTTPException(status_code=409, detail="This order has expired. Please place it again.")

    bill = Bill(
        student_id=user['user_id'],
        order_id=order_id,
        amount=order['total_amount'],
        items=order['items']
    )
    bill_dict = bill.model_dump()
    bill_dict['timestamp'] = bill_dict['timestamp'].isoformat()
    await db.bills.insert_one(bill_dict)

    await emit_order_update({**order, "status": "REQUESTED"})
    return {"message": "Payment verified", "status": "REQUESTED"}


async def emit_order_update(order: dict):
    """Tell the canteen's crew and the student that an order changed"""
    payload = {key: order[key] for key in ('order_id', 'status', 'canteen_id', 'student_id', 'token_number')}
    await sio.emit('order_update', payload, room=order['canteen_id'])
    await sio.emit('order_update', payload, room=order['student_id'])


def require_crew(user: dict):
    """Allow only crew. Crew can work at any canteen, chosen on their dashboard."""
    if user['role'] != 'crew':
        raise HTTPException(status_code=403, detail="Unauthorized - Crew only")

@api_router.get("/orders/pending/{canteen_id}")
async def get_pending_orders(canteen_id: str, user: dict = Depends(get_current_user)):
    """Get pending orders for crew dashboard - only PAID orders"""
    require_crew(user)
    
    try:
        # Fetch orders that are PAID but not yet completed
        # Statuses: REQUESTED, PREPARING, READY (exclude PENDING_PAYMENT, COMPLETED, CANCELLED)
        orders = await db.orders.find({
            "canteen_id": canteen_id,
            "status": {"$in": ["REQUESTED", "PREPARING", "READY"]}
        }, {"_id": 0}).sort("created_at", 1).to_list(100)
        
        return orders
    except Exception as e:
        logging.error(f"Error fetching pending orders: {e}")
        return []

@api_router.get("/orders/recent/{canteen_id}")
async def get_recent_orders(canteen_id: str, user: dict = Depends(get_current_user)):
    """Get recent orders including history for crew dashboard"""
    logging.info(f"Fetching recent orders for canteen: '{canteen_id}' Requesting User: {user.get('email')}")
    require_crew(user)
    
    try:
        # 1. Fetch active orders (REQUESTED, PREPARING, READY)
        active_orders = await db.orders.find({
            "canteen_id": canteen_id,
            "status": {"$in": ["REQUESTED", "PREPARING", "READY"]}
        }, {"_id": 0}).sort("created_at", 1).to_list(100)
        logging.info(f"Found {len(active_orders)} active orders for {canteen_id}")

        # 2. Fetch recent COMPLETED/CANCELLED orders (Limit 50)
        history_orders = await db.orders.find({
            "canteen_id": canteen_id,
            "status": {"$in": ["COMPLETED", "CANCELLED"]}
        }, {"_id": 0}).sort("created_at", -1).limit(50).to_list(50)

        results = [with_item_details(o) for o in active_orders + history_orders]
        logging.info(f"Returning total {len(results)} orders for {canteen_id}")
        return results
    except Exception as e:
        logging.error(f"Error fetching recent orders: {e}")
        return []

@api_router.get("/orders/alerts/{canteen_id}")
async def get_priority_orders(canteen_id: str, user: dict = Depends(get_current_user)):
    """Get priority/delayed orders (waiting > 15 minutes)"""
    require_crew(user)
    
    try:
        # Calculate timestamp for 15 minutes ago
        fifteen_mins_ago = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        
        priority_orders = await db.orders.find({
            "canteen_id": canteen_id,
            "status": {"$in": ["REQUESTED", "PREPARING"]},
            "created_at": {"$lt": fifteen_mins_ago}
        }, {"_id": 0}).to_list(50)
        
        return {"priority_orders": priority_orders}
    except Exception as e:
        logging.error(f"Error fetching priority orders: {e}")
        return {"priority_orders": []}

@api_router.get("/orders/stats/{canteen_id}")
async def get_order_stats(canteen_id: str, user: dict = Depends(get_current_user)):
    """Get statistics for crew dashboard (Completed Today, Avg Prep Time)"""
    require_crew(user)
    
    try:
        today_start = to_utc_iso(local_day_start())
        
        
        # 1. Count Completed Today
        completed_count = await db.orders.count_documents({
            "canteen_id": canteen_id,
            "status": "COMPLETED",
            "updated_at": {"$gte": today_start}
        })
        
        # 2. Calculate Avg Prep Time (Mock or Simple Calculation)
        # For now, let's return a static or random value if real data is hard to compute without 'prep_start' timestamp
        # Or just aggregate based on created_at vs updated_at for COMPLETED orders
        
        pipeline = [
            {
                "$match": {
                    "canteen_id": canteen_id,
                    "status": "COMPLETED",
                    "updated_at": {"$gte": today_start}
                }
            },
            {
                "$project": {
                    "duration": {
                        "$subtract": [
                            {"$toDate": "$updated_at"},
                            {"$toDate": "$created_at"}
                        ]
                    }
                }
            },
            {
                "$group": {
                    "_id": None,
                    "avg_duration": {"$avg": "$duration"}
                }
            }
        ]
        
        avg_prep_min = 0
        try:
            agg_res = await db.orders.aggregate(pipeline).to_list(1)
            if agg_res:
                avg_ms = agg_res[0]['avg_duration']
                avg_prep_min = int(avg_ms / 1000 / 60)
        except Exception:
            pass

        return {
            "completed_today": completed_count,
            "avg_prep_time": avg_prep_min
        }
    except Exception as e:
        logging.error(f"Error fetching stats: {e}")
        return {"completed_today": 0, "avg_prep_time": 0}


@api_router.post("/orders/verify-token")
async def verify_token(token_data: dict, user: dict = Depends(get_current_user)):
    """Verify token number and return order details"""
    require_crew(user)
    try:
        token = int(token_data.get('token') or '')
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Token must be numeric")

    order = await db.orders.find_one({"token_number": token}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Invalid token or order not found")
    # Stops a counter from handing over another canteen's order
    canteen_id = token_data.get('canteen_id') or user.get('canteen_id')
    if order['canteen_id'] != canteen_id:
        canteen = await db.canteens.find_one({"canteen_id": order['canteen_id']}) or {}
        raise HTTPException(status_code=409, detail=f"This token is for {canteen.get('name', order['canteen_id'])}")
    return with_item_details(order)

@api_router.patch("/orders/{order_id}/status")
async def update_order_status(order_id: str, status_data: OrderStatusUpdate, user: dict = Depends(get_current_user)):
    """Update order status (crew only)"""
    require_crew(user)
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    new_status = status_data.status
    if new_status not in STATUS_TRANSITIONS.get(order['status'], ()):
        raise HTTPException(status_code=409, detail=f"Cannot change a {order['status']} order to {new_status}")

    result = await db.orders.update_one(
        {"order_id": order_id, "status": order['status']},
        {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=409, detail="Order was just updated by someone else. Please refresh.")

    if new_status == "CANCELLED":
        await release_stock(db, order_id)
        await db.bills.update_many({"order_id": order_id}, {"$set": {"cancelled": True}})

    await emit_order_update({**order, "status": new_status})
    return {"message": "Order status updated successfully", "status": new_status}


@api_router.get("/orders/my")
async def get_my_orders(user: dict = Depends(get_current_user)):
    """Get current user's orders (Last 30 days)"""
    thirty_days_ago = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    orders = await db.orders.find(
        {
            "student_id": user['user_id'],
            "created_at": {"$gte": thirty_days_ago},
            "hidden_by_student": {"$ne": True}
        },
        {"_id": 0}
    ).sort("created_at", -1).to_list(500)
    return [with_item_details(order) for order in orders]


async def hide_finished_orders(student_id: str, extra: Optional[dict] = None) -> int:
    """Remove finished orders from the student's history.

    The records stay for canteen revenue, and active paid orders can't be removed.
    """
    result = await db.orders.update_many(
        {"student_id": student_id, "status": {"$in": ["COMPLETED", "CANCELLED"]}, **(extra or {})},
        {"$set": {"hidden_by_student": True}}
    )
    return result.modified_count

@api_router.delete("/orders/my")
async def clear_order_history(user: dict = Depends(get_current_user)):
    """Clear finished orders from the current user's history"""
    count = await hide_finished_orders(user['user_id'])
    return {"message": f"Removed {count} orders", "count": count}

@api_router.post("/orders/batch-delete")
async def delete_orders_batch(batch: OrderBatchDelete, user: dict = Depends(get_current_user)):
    """Remove specific finished orders from the current user's history"""
    count = await hide_finished_orders(user['user_id'], {"order_id": {"$in": batch.order_ids}})
    return {"message": f"Removed {count} orders", "count": count}

# ============================================
# RATING ENDPOINTS
# ============================================

@api_router.post("/orders/{order_id}/rate")
async def rate_order(order_id: str, payload: RateOrderInput, user: dict = Depends(get_current_user)):
    """Rate an order that is COMPLETED"""
    order = await db.orders.find_one({"order_id": order_id, "student_id": user['user_id']})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    if order['status'] != "COMPLETED":
        raise HTTPException(status_code=400, detail="Only COMPLETED orders can be rated")

    ratings = {r.item_id: r.rating for r in payload.items}
    if not set(ratings) <= {item['item_id'] for item in order['items']}:
        raise HTTPException(status_code=400, detail="You can only rate items from this order")

    marked = await db.orders.update_one(
        {"order_id": order_id, "is_rated": {"$ne": True}}, {"$set": {"is_rated": True}}
    )
    if marked.modified_count == 0:
        raise HTTPException(status_code=400, detail="Order has already been rated")

    rating_dict = OrderRating(
        order_id=order_id,
        student_id=user['user_id'],
        canteen_id=order['canteen_id'],
        delivery_time_rating=payload.delivery_time_rating,
        items=payload.items
    ).model_dump()
    rating_dict['created_at'] = rating_dict['created_at'].isoformat()
    await db.ratings.insert_one(rating_dict)

    for item_id, rating in ratings.items():
        menu_item = await db.menu_items.find_one({"item_id": item_id})
        if menu_item:
            count = menu_item.get('rating_count', 0)
            average = (menu_item.get('rating_average', 0.0) * count + rating) / (count + 1)
            await db.menu_items.update_one(
                {"item_id": item_id},
                {"$set": {"rating_average": round(average, 2), "rating_count": count + 1}}
            )

    return {"message": "Rating submitted successfully"}


# ============================================
# AI RECOMMENDATION ENDPOINTS
# ============================================

@api_router.post("/ai/recommendations/collaborative")
async def get_collaborative_recommendations(data: Optional[RecommendationInput] = None, user: dict = Depends(get_current_user)):
    """Get AI collaborative filtering recommendations"""
    
    order_history = []
    
    # If current items provided, prioritize them
    if data and data.current_items:
        for item_name in data.current_items:
            order_history.append({"item_name": item_name})
            
    # Also fetch past history for better context
    orders = await db.orders.find(
        {"student_id": user['user_id']},
        {"_id": 0, "items": 1}
    ).sort("created_at", -1).to_list(20)
    
    for order in orders:
        order_history.extend(order['items'])
    
    # Get all available items
    query = {"available": True}
    if data and data.canteen_id:
        query["canteen_id"] = data.canteen_id
        
    items = await db.menu_items.find(query, {"_id": 0}).to_list(100)
    
    recommendations = await ai_service.get_collaborative_recommendations(order_history, items)
    
    # Filter out items already in current cart/input
    if data and data.current_items:
        recommendations = [r for r in recommendations if r['name'] not in data.current_items]
    
    return {"recommendations": recommendations}


@api_router.post("/ai/diet-plan")
async def generate_diet_plan(gym_input: GymGoalInput, user: dict = Depends(get_current_user)):
    """Generate weekly diet plan for gym goals"""
    # Get all available items
    items = await db.menu_items.find({"available": True}, {"_id": 0}).to_list(100)
    
    plan = await ai_service.generate_weekly_diet_plan(
        gym_input.goal,
        gym_input.current_weight or 70,
        gym_input.target_weight or 65,
        items,
        protein_goal=gym_input.protein_goal,
        carbs_goal=gym_input.carbs_goal,
        calories_goal=gym_input.calories_goal
    )
    
    return plan

# ============================================
# SPENDING ANALYTICS ENDPOINTS
# ============================================


@api_router.get("/spending/analytics")
async def get_spending_analytics(user: dict = Depends(get_current_user)):
    """Spending totals for the current user, calculated from bills"""
    today = local_day_start()
    starts = {
        "daily_total": today,
        "weekly_total": today - timedelta(days=today.weekday()),
        "monthly_total": today.replace(day=1),
    }
    totals = dict.fromkeys(starts, 0.0)

    bills = await db.bills.find(
        {"student_id": user['user_id'], "cancelled": {"$ne": True}}
    ).to_list(10000)
    for bill in bills:
        try:
            billed_at = parse_stored_date(bill['timestamp'])
            amount = float(bill.get('amount', 0))
        except (KeyError, TypeError, ValueError) as e:
            logging.error(f"Error parsing bill for analytics: {e}")
            continue
        for key, start in starts.items():
            if billed_at >= start:
                totals[key] += amount

    return {"student_id": user['user_id'], **totals, "last_updated": datetime.now(timezone.utc).isoformat()}

@api_router.get("/spending/bills")
async def get_all_bills(user: dict = Depends(get_current_user)):
    """Get all bills for current user"""
    bills = await db.bills.find(
        {"student_id": user['user_id'], "cancelled": {"$ne": True}},
        {"_id": 0}
    ).sort("timestamp", -1).to_list(100)
    return bills


@api_router.get("/spending/category-breakdown")
async def get_category_breakdown(user: dict = Depends(get_current_user)):
    """Break down spending into Meals, Beverages, and Snacks from completed orders"""
    orders = await db.orders.find(
        {"student_id": user['user_id'], "status": "COMPLETED"},
        {"_id": 0, "items": 1}
    ).to_list(10000)

    totals = {"Meals": 0.0, "Beverages": 0.0, "Snacks": 0.0}

    beverage_kw = ["tea", "coffee", "juice", "lime", "lassi", "milk", "water", "soda",
                   "drink", "shake", "smoothie", "lemonade", "buttermilk", "chai",
                   "cola", "sherbet", "cooler", "squash", "filter"]
    snack_kw    = ["cutlet", "samosa", "vada", "pakora", "sandwich", "roll", "wrap",
                   "fries", "chips", "momos", "puff", "bun", "toast", "bread",
                   "popcorn", "nachos", "cake", "brownie", "pastry", "donut", "cookie",
                   "ice cream", "gulab", "halwa", "kheer", "pudding", "sweet", "ladoo",
                   "barfi", "jalebi", "snack", "dessert"]

    for order in orders:
        for item in order.get("items", []):
            name  = (item.get("item_name") or "").lower()
            price = float(item.get("price_at_order", 0)) * int(item.get("quantity", 1))
            cat   = (item.get("category") or "").lower()

            if "beverage" in cat or "drink" in cat or any(k in name for k in beverage_kw):
                totals["Beverages"] += price
            elif "snack" in cat or "dessert" in cat or any(k in name for k in snack_kw):
                totals["Snacks"] += price
            else:
                totals["Meals"] += price

    return [{"category": k, "amount": round(v, 2)} for k, v in totals.items()]


@api_router.get("/spending/flavor-profile")
async def get_flavor_profile(user: dict = Depends(get_current_user)):
    """Return flavor profile percentages (Spicy/Sweet/Savory/Sour/Rich) from ordered items"""
    orders = await db.orders.find(
        {"student_id": user['user_id'], "status": "COMPLETED"},
        {"_id": 0, "items": 1}
    ).to_list(10000)

    flavor_counts = {"Spicy": 0, "Sweet": 0, "Savory": 0, "Sour": 0, "Rich": 0}
    kw_map = {
        "Spicy":  ["spicy", "chilli", "chili", "pepper", "masala", "tikka", "tandoori", "hot", "schezwan", "peri"],
        "Sweet":  ["sweet", "cake", "dessert", "ice cream", "chocolate", "gulab", "halwa", "kheer",
                   "jalebi", "brownie", "pastry", "donut", "cookie", "honey", "mango", "sugar"],
        "Savory": ["biryani", "pulao", "rice", "naan", "roti", "curry", "dal", "paneer",
                   "chicken", "mutton", "fish", "egg", "fried", "gravy", "sabzi", "sambar", "dosa"],
        "Sour":   ["lime", "lemon", "tamarind", "curd", "yogurt", "lassi", "pickle",
                   "raita", "buttermilk", "sour", "tomato"],
        "Rich":   ["cream", "ghee", "cheese", "malai", "cashew", "almond",
                   "special", "premium", "rich", "butter"],
    }

    for order in orders:
        for item in order.get("items", []):
            name = (item.get("item_name") or "").lower()
            qty  = int(item.get("quantity", 1))
            scores = {f: sum(1 for k in kws if k in name) for f, kws in kw_map.items()}
            best_flavor = max(scores, key=scores.get)
            if scores[best_flavor] == 0:
                best_flavor = "Savory"
            flavor_counts[best_flavor] += qty

    total = max(sum(flavor_counts.values()), 1)
    return [
        {"subject": k, "value": round((v / total) * 100, 1)}
        for k, v in flavor_counts.items()
    ]


# ============================================
# CREW ENDPOINTS
# ============================================

class CrewAIQuery(BaseModel):
    query: str
    context: Optional[Dict[str, Any]] = None

@api_router.post("/crew/ai-helper")
async def crew_ai_helper(data: CrewAIQuery, user: dict = Depends(get_current_user)):
    """AI assistant for crew operational guidance"""
    if user['role'] not in ['crew', 'management']:
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    response = await ai_service.get_crew_assistance(data.query, data.context)
    return response

@api_router.get("/orders/{order_id}/verify-token")
async def verify_order_token(order_id: str, user: dict = Depends(get_current_user)):
    """Verify order token for crew"""
    if user['role'] not in ['crew', 'management']:
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    order = await db.orders.find_one({"order_id": order_id}, {"_id": 0})
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    
    # Check if crew belongs to this canteen
    if user['role'] == 'crew' and user.get('canteen_id') != order['canteen_id']:
        raise HTTPException(status_code=403, detail="Unauthorized for this canteen")
    
    return {
        "verified": True,
        "order_id": order['order_id'],
        "token_number": order['token_number'],
        "items": order['items'],
        "total_amount": order['total_amount'],
        "status": order['status'],
        "created_at": order['created_at']
    }


# ============================================
# ENHANCED MANAGEMENT ANALYTICS ENDPOINTS
# ============================================


@api_router.get("/management/analytics/trends")
async def get_analytics_trends(
    days: int = 7,
    canteen_id: Optional[str] = None,
    user: dict = Depends(get_current_user)
):
    """Get historical trends"""
    if user['role'] != 'management':
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    from collections import defaultdict
    
    start_date = datetime.now(timezone.utc) - timedelta(days=days)
    
    query = {
        "status": "COMPLETED",
        "created_at": {"$gte": start_date.isoformat()}
    }
    if canteen_id:
        query["canteen_id"] = canteen_id
    
    orders = await db.orders.find(query, {"_id": 0}).to_list(10000)
    
    # Group by date
    daily_stats = defaultdict(lambda: {"orders": 0, "revenue": 0})
    
    for order in orders:
        created_at = datetime.fromisoformat(order['created_at'].replace('Z', '+00:00'))
        date_key = created_at.strftime('%Y-%m-%d')
        daily_stats[date_key]["orders"] += 1
        daily_stats[date_key]["revenue"] += order['total_amount']
    
    # Format for chart
    trends = []
    for date_key in sorted(daily_stats.keys()):
        trends.append({
            "date": date_key,
            "orders": daily_stats[date_key]["orders"],
            "revenue": daily_stats[date_key]["revenue"]
        })
    
    return {"trends": trends}


# Socket.IO events
@sio.event
async def connect(sid, environ, auth=None):
    """Only logged-in users get live updates"""
    try:
        user = verify_jwt_token((auth or {}).get('token') or '')
    except HTTPException:
        raise socketio.exceptions.ConnectionRefusedError('Not authenticated')
    await sio.save_session(sid, user)

@sio.event
async def join_room(sid, data):
    """Students may join their own room, and crew any canteen's room"""
    user = await sio.get_session(sid)
    room = (data or {}).get('room')
    allowed = bool(room) and room == user['user_id']
    if room and user['role'] == 'crew':
        allowed = allowed or await db.canteens.find_one({"canteen_id": str(room)}) is not None
    if allowed:
        await sio.enter_room(sid, room)
    else:
        logger.warning(f"Refused room {room!r} for user {user['user_id']}")

@sio.event
async def leave_room(sid, data):
    room = (data or {}).get('room')
    if room:
        await sio.leave_room(sid, room)

@app.on_event("shutdown")
async def shutdown_db_client():
    for task in background_tasks:
        task.cancel()
    client.close()

# ============================================
# FITNESS: 0/1 KNAPSACK PROTEIN PLANNER
# ============================================

class ProteinKnapsackInput(BaseModel):
    proteinGoal: float = Field(ge=1, le=2000)
    excludedItems: List[str] = []


@api_router.post("/recommendations/protein-knapsack")
async def protein_knapsack(data: ProteinKnapsackInput, user: dict = Depends(get_current_user)):
    """
    Gym Freak Mode: Uses 0/1 Knapsack to find best protein combo.
    Goal: Maximize protein <= proteinGoal.
    """
    target = int(data.proteinGoal)
    excluded = set(data.excludedItems) if data.excludedItems else set()
    
    # 1. Fetch all available menu items
    cursor = db.menu_items.find({"available": True})
    items_db = await cursor.to_list(length=1000)
    
    # 2. Filter valid items and prepare for Knapsack
    # We convert protein to integer (grams) for the algorithm
    items = []
    for i in items_db:
        # Skip excluded items
        if i['item_id'] in excluded:
            continue
            
        try:
            p = int(round(i['nutrition']['protein']))
            if p > 0:
                items.append({
                    "name": i['name'],
                    "protein": p,
                    "id": i['item_id'],
                    "canteen_id": i['canteen_id'],
                    "price": i['price'],
                    "image_url": i['image_url']
                })
        except (KeyError, TypeError):
            continue
            
    n = len(items)
    # limit target to avoid memory explosion if user enters huge number
    target = min(target, 2000) # Cap at 2000g protein to be safe
    
    # 3. 0/1 Knapsack Algorithm
    # dp[w] = max protein value achievable with capacity w
    # since value = weight (protein), dp[w] will track *if* protein w is possible?
    # Actually, we want to maximize sum(protein) <= Target.
    # Since weight matches value, we can just use a 1D DP array where dp[w] stores the actual max protein <= w.
    # But strictly, if weight=value, then dp[w] = w if achievable.
    # We need to reconstruct the solution, so we need a 2D table or keep track of items.
    
    # Let's use 2D table K[i][w] to be safe and standard for reconstruction
    # K[i][w] = max protein using first i items with limit w
    
    K = [[0 for w in range(target + 1)] for i in range(n + 1)]
    
    for i in range(n + 1):
        for w in range(target + 1):
            if i == 0 or w == 0:
                K[i][w] = 0
            elif items[i-1]['protein'] <= w:
                val = items[i-1]['protein']
                # Maximize protein
                K[i][w] = max(val + K[i-1][w-val], K[i-1][w])
            else:
                K[i][w] = K[i-1][w]
                
    result_protein = K[n][target]
    
    # 4. Traceback to find selected items
    selected_items = []
    w = target
    for i in range(n, 0, -1):
        if result_protein <= 0:
            break
        if result_protein == K[i-1][w]:
            continue
        else:
            # Item was included
            item = items[i-1]
            selected_items.append(item)
            result_protein -= item['protein']
            w -= item['protein']
            
    # Calculate totals
    total_protein = sum(item['protein'] for item in selected_items)
    
    status = "Exact Match" if total_protein == target else "Nearest Possible"
    
    return {
        "selectedItems": [item['name'] for item in selected_items], # Just names as per prompt sample
        "selectedItemsDetails": selected_items, # Full details for UI
        "totalProtein": total_protein,
        "status": status,
        "target": target
    }


@api_router.post("/crew/chat")
async def crew_chat_endpoint(chat_data: dict, user: dict = Depends(get_current_user)):
    """AI Assistant Chat Endpoint for Crew"""
    if user['role'] != 'crew':
        raise HTTPException(status_code=403, detail="Unauthorized")

    message = chat_data.get('message', '')
    canteen_id = user.get('canteen_id')
    
    # 1. Get Intent & Action from AI Service (Rule-based NLP)
    ai_result = await ai_service.get_crew_assistance(message)
    action = ai_result.get('action')
    
    # 2. Execute Action (Database Query) if needed
    final_response = ai_result['response']
    
    if action == "show_orders":
        # Fetch actual pending orders count/details
        pending_orders = await db.orders.find({
            "canteen_id": canteen_id,
            "status": {"$in": ["REQUESTED", "PREPARING"]}
        }).to_list(5)
        
        if pending_orders:
            order_list = "\n".join([
                f"• #{o['token_number']} ({len(o['items'])} items) - {o['status']}" 
                for o in pending_orders
            ])
            final_response = f"You have {len(pending_orders)} pending orders:\n{order_list}\n\nCheck dashboard for full list."
        else:
            final_response = "You have no pending orders right now! Great job keeping up! 🎉"
            
    elif action == "verify_token":
        token = ai_result.get('entity')
        # Check DB
        order = await db.orders.find_one({"token_number": int(token), "canteen_id": canteen_id})
        if order:
            items_desc = ", ".join([f"{i.get('item_name') or i.get('name')} x{i['quantity']}" for i in order['items']])
            status_icon = "✅" if order['status'] == 'READY' else "⚠️"
            final_response = f"{status_icon} **Token {token} Verified**\n\nItems: {items_desc}\nStatus: **{order['status']}**\n\nAction: Hand over items and mark COMPLETED."
        else:
            final_response = f"❌ **Token {token} NOT Found**\nPlease check the number and try again."
            
    elif action == "show_priority":
        # Check for delayed orders
        fifteen_mins_ago = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        delayed_count = await db.orders.count_documents({
            "canteen_id": canteen_id,
            "status": {"$in": ["REQUESTED", "PREPARING"]},
            "created_at": {"$lt": fifteen_mins_ago}
        })
        
        if delayed_count > 0:
            final_response = f"⚠️ Alert: You have **{delayed_count} delayed orders** (older than 15 mins).\nPlease prioritize them immediately!"
        else:
            final_response = "✅ No priority alerts. All orders are within time limits."

    return {
        "response": final_response,
        "action": action,
        "entity": ai_result.get('entity')
    }

# ============================================
# APRIORI FOOD RECOMMENDATION ENDPOINT
# ============================================

@api_router.post("/recommendations/apriori")
async def apriori_food_recommendations(
    input_data: RecommendationInput,
    user: dict = Depends(get_current_user)
):
    """
    Returns Apriori-based food recommendations based on the student's current cart items.

    Request body (RecommendationInput):
      - current_items: list of item names currently in the cart
      - canteen_id: (optional) restrict recommendations to this canteen

    Response:
      - recommendations: list of {item_name, confidence, support, lift}
      - algorithm: "apriori"
      - orders_analysed: number of COMPLETED orders used for training
    """
    try:
        # Fetch completed orders (optionally filtered by canteen)
        match_filter = {"status": "COMPLETED"}
        if input_data.canteen_id:
            match_filter["canteen_id"] = input_data.canteen_id

        all_orders = await db.orders.find(match_filter, {"_id": 0, "items": 1}).to_list(length=2000)

        # Build transaction list — list[list[str]] of item names per order
        transactions = []
        for order in all_orders:
            names = [item.get("item_name") or item.get("name") for item in order.get("items", [])]
            names = [n for n in names if n]
            if names:
                transactions.append(names)

        recommendations = get_apriori_recommendations(
            orders=transactions,
            current_items=input_data.current_items,
            min_support=0.03,
            min_confidence=0.25,
            top_n=5,
        )

        return {
            "recommendations": recommendations,
            "algorithm": "apriori",
            "orders_analysed": len(transactions),
            "cart_items": input_data.current_items,
        }
    except Exception as e:
        logging.error(f"Apriori recommendation error: {e}")
        return {"recommendations": [], "algorithm": "apriori", "orders_analysed": 0}


# Include the router
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:socket_app", host="0.0.0.0", port=8001, reload=True)
    # trigger reload
