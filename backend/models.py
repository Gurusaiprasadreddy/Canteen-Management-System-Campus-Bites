from pydantic import BaseModel, Field, EmailStr, ConfigDict
from typing import List, Literal, Optional, Dict, Any
from datetime import datetime, timezone
import uuid


def utc_now() -> datetime:
    """Timezone-aware, so browsers do not mistake stored UTC times for local time."""
    return datetime.now(timezone.utc)

# User Models
class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str = Field(default_factory=lambda: f"user_{uuid.uuid4().hex[:12]}")
    roll_number: Optional[str] = None
    email: Optional[EmailStr] = None
    password_hash: Optional[str] = None
    name: str
    role: str  # "student", "crew", "management"
    canteen_id: Optional[str] = None  # For crew members
    picture: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)

class SendOtpRequest(BaseModel):
    email: EmailStr

class StudentRegister(BaseModel):
    roll_number: str = Field(min_length=1)
    password: str = Field(min_length=6)
    name: str = Field(min_length=1)
    email: EmailStr
    otp: str

class StudentLogin(BaseModel):
    roll_number: str
    password: str

class CrewLogin(BaseModel):
    email: EmailStr
    password: str

class ManagementLogin(BaseModel):
    email: EmailStr
    password: str

# Canteen Model
class Canteen(BaseModel):
    model_config = ConfigDict(extra="ignore")
    canteen_id: str
    name: str
    description: str
    operating_hours: str
    image_url: str

# Menu Item Models
class Nutrition(BaseModel):
    calories: int
    carbs: float
    protein: float
    fat: float
    fiber: float
    vitamins: str
    sodium: float

class MenuItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    item_id: str = Field(default_factory=lambda: f"item_{uuid.uuid4().hex[:12]}")
    name: str
    canteen_id: str
    price: float
    nutrition: Nutrition
    ingredients: str
    allergens: str
    stock_qty: int
    category: str
    image_url: str
    veg_type: str  # "veg", "non-veg"
    prep_time: int  # in minutes
    available: bool = True
    rating_average: float = 0.0
    rating_count: int = 0
    created_at: datetime = Field(default_factory=utc_now)

class MenuItemCreate(BaseModel):
    name: str
    canteen_id: str
    price: float = Field(gt=0)
    nutrition: Nutrition
    ingredients: str
    allergens: str
    stock_qty: int = Field(ge=0)
    category: str
    image_url: str = ""
    veg_type: str
    prep_time: int

class MenuItemUpdate(BaseModel):
    name: Optional[str] = None
    canteen_id: Optional[str] = None
    price: Optional[float] = Field(default=None, gt=0)
    nutrition: Optional[Nutrition] = None
    ingredients: Optional[str] = None
    allergens: Optional[str] = None
    stock_qty: Optional[int] = Field(default=None, ge=0)
    category: Optional[str] = None
    image_url: Optional[str] = None
    veg_type: Optional[str] = None
    prep_time: Optional[int] = None
    available: Optional[bool] = None

# Order Models
class OrderItem(BaseModel):
    item_id: str
    item_name: str
    quantity: int
    price_at_order: float
    category: Optional[str] = None
    nutrition: Optional[Dict[str, Any]] = None

class Order(BaseModel):
    model_config = ConfigDict(extra="ignore")
    order_id: str = Field(default_factory=lambda: f"order_{uuid.uuid4().hex[:12]}")
    student_id: str
    items: List[OrderItem]
    canteen_id: str
    token_number: int
    status: str  # "PENDING_PAYMENT", "REQUESTED", "PREPARING", "READY", "COMPLETED", "CANCELLED"
    payment_id: Optional[str] = None
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    total_amount: float
    is_rated: bool = False
    stock_reserved: bool = False
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime

class OrderItemInput(BaseModel):
    item_id: str
    quantity: int = Field(ge=1, le=50)

class OrderCreate(BaseModel):
    items: List[OrderItemInput]
    canteen_id: str
    total_amount: Optional[float] = None  # What the student saw; only used to detect price changes

class OrderBatchDelete(BaseModel):
    order_ids: List[str]

class OrderStatusUpdate(BaseModel):
    status: str

class PaymentVerification(BaseModel):
    payment_id: str
    signature: str

# Rating Models
class OrderItemRating(BaseModel):
    item_id: str
    rating: int = Field(ge=1, le=5)

class RateOrderInput(BaseModel):
    delivery_time_rating: int = Field(ge=1, le=5)
    items: List[OrderItemRating] = []

class OrderRating(BaseModel):
    model_config = ConfigDict(extra="ignore")
    rating_id: str = Field(default_factory=lambda: f"rating_{uuid.uuid4().hex[:12]}")
    order_id: str
    student_id: str
    canteen_id: str
    delivery_time_rating: int  # 1-5
    items: List[OrderItemRating]
    created_at: datetime = Field(default_factory=utc_now)

# AI Recommendation Models
class AIRecommendation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    recommendation_id: str = Field(default_factory=lambda: f"rec_{uuid.uuid4().hex[:12]}")
    student_id: str
    recommendation_type: str  # "collaborative", "symptom", "gym"
    recommendations: List[Dict[str, Any]]
    input_data: Optional[Dict[str, Any]] = None
    generated_at: datetime = Field(default_factory=utc_now)

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=2000)
    item_ids: List[str] = []  # Dishes shown with an assistant message

class SymptomInput(BaseModel):
    symptom: str = Field(min_length=1, max_length=500)
    canteen_id: Optional[str] = None
    history: List[ChatMessage] = Field(default=[], max_length=50)

class GymGoalInput(BaseModel):
    goal: str  # "weight_loss", "muscle_gain", "maintenance"
    current_weight: Optional[float] = None
    target_weight: Optional[float] = None
    protein_goal: Optional[float] = Field(default=None, gt=0)  # grams per day
    carbs_goal: Optional[float] = Field(default=None, gt=0)  # grams per day
    calories_goal: Optional[float] = Field(default=None, gt=0)  # per day
    dietary_preference: Optional[str] = None
    
class RecommendationInput(BaseModel):
    current_items: List[str] = [] # List of item names
    canteen_id: Optional[str] = None

# Bill Model
class Bill(BaseModel):
    model_config = ConfigDict(extra="ignore")
    bill_id: str = Field(default_factory=lambda: f"bill_{uuid.uuid4().hex[:12]}")
    student_id: str
    order_id: str
    amount: float
    items: List[OrderItem]
    timestamp: datetime = Field(default_factory=utc_now)
