from fastapi import FastAPI, APIRouter, HTTPException, UploadFile, File, Form
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional
import uuid
from datetime import datetime, timedelta
from enum import Enum
import base64

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# Enums
class MembershipStatus(str, Enum):
    active = "active"
    expired = "expired"
    cancelled = "cancelled"

# Models
class MembershipPlan(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    duration_days: int
    price: float
    description: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)

class MembershipPlanCreate(BaseModel):
    name: str
    duration_days: int
    price: float
    description: str = ""

class Member(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: str
    phone: str
    photo: Optional[str] = None  # Base64 encoded photo (required for new members)
    birth_date: Optional[str] = None  # Format: YYYY-MM-DD
    plan_id: Optional[str] = None
    plan_name: Optional[str] = None
    membership_start: Optional[datetime] = None
    membership_end: Optional[datetime] = None
    status: MembershipStatus = MembershipStatus.active
    # Workout & Diet fields
    workout_type: Optional[str] = None  # Predefined workout type
    workout_file: Optional[str] = None  # Base64 encoded file (for custom uploads)
    workout_filename: Optional[str] = None
    diet_file: Optional[str] = None  # Base64 encoded file
    diet_filename: Optional[str] = None
    workout_paid: bool = False
    workout_paid_until: Optional[datetime] = None
    diet_paid: bool = False
    diet_paid_until: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)

# Admin Model
class Admin(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    email: str
    phone: str
    password: str  # Simple password for admin
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)

class AdminCreate(BaseModel):
    name: str
    email: str
    phone: str
    password: str

class AdminLogin(BaseModel):
    email: str
    password: str

# Predefined workout types
WORKOUT_TYPES = {
    "beginners": "Beginners Workout",
    "preadvance": "Pre-Advance Workout",
    "advance2": "Advance 2 Workout",
    "fatburning": "Fat Burning Workout",
    "fatloss_strength": "Fat Loss with Strength",
    "gvt": "GVT (German Volume Training)",
    "push_pull_legs": "Push Pull Legs",
    "all_in_one": "All in One",
}

class MemberCreate(BaseModel):
    name: str
    email: str
    phone: str
    photo: str  # Required - Base64 encoded photo
    birth_date: Optional[str] = None
    plan_id: Optional[str] = None

class MemberUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    photo: Optional[str] = None
    birth_date: Optional[str] = None
    plan_id: Optional[str] = None
    status: Optional[MembershipStatus] = None

class CheckIn(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    member_id: str
    member_name: str
    check_in_time: datetime = Field(default_factory=datetime.utcnow)
    check_out_time: Optional[datetime] = None

class DashboardStats(BaseModel):
    total_members: int
    active_members: int
    expired_members: int
    today_checkins: int
    total_plans: int

class CustomerLogin(BaseModel):
    email: str

class PaymentUpdate(BaseModel):
    payment_type: str  # "workout" or "diet"

# Root endpoint
@api_router.get("/")
async def root():
    return {"message": "Gym Management API"}

# ==================== MEMBERSHIP PLANS ====================
@api_router.post("/plans", response_model=MembershipPlan)
async def create_plan(plan: MembershipPlanCreate):
    plan_obj = MembershipPlan(**plan.dict())
    await db.plans.insert_one(plan_obj.dict())
    return plan_obj

@api_router.get("/plans", response_model=List[MembershipPlan])
async def get_plans():
    plans = await db.plans.find().to_list(100)
    return [MembershipPlan(**plan) for plan in plans]

@api_router.get("/plans/{plan_id}", response_model=MembershipPlan)
async def get_plan(plan_id: str):
    plan = await db.plans.find_one({"id": plan_id})
    if not plan:
        raise HTTPException(status_code=404, detail="Plan not found")
    return MembershipPlan(**plan)

@api_router.delete("/plans/{plan_id}")
async def delete_plan(plan_id: str):
    result = await db.plans.delete_one({"id": plan_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Plan not found")
    return {"message": "Plan deleted successfully"}

# ==================== MEMBERS ====================
@api_router.post("/members", response_model=Member)
async def create_member(member: MemberCreate):
    member_dict = member.dict()
    
    # If plan_id is provided, get plan details and set membership dates
    if member.plan_id:
        plan = await db.plans.find_one({"id": member.plan_id})
        if plan:
            member_dict["plan_name"] = plan["name"]
            member_dict["membership_start"] = datetime.utcnow()
            member_dict["membership_end"] = datetime.utcnow() + timedelta(days=plan["duration_days"])
    
    member_obj = Member(**member_dict)
    await db.members.insert_one(member_obj.dict())
    return member_obj

@api_router.get("/members", response_model=List[Member])
async def get_members():
    members = await db.members.find().to_list(1000)
    # Update status based on membership end date
    updated_members = []
    for m in members:
        member = Member(**m)
        if member.membership_end and member.membership_end < datetime.utcnow():
            if member.status == MembershipStatus.active:
                member.status = MembershipStatus.expired
                await db.members.update_one({"id": member.id}, {"$set": {"status": "expired"}})
        updated_members.append(member)
    return updated_members

@api_router.get("/members/{member_id}", response_model=Member)
async def get_member(member_id: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    return Member(**member)

@api_router.put("/members/{member_id}", response_model=Member)
async def update_member(member_id: str, update: MemberUpdate):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    update_dict = {k: v for k, v in update.dict().items() if v is not None}
    
    # If plan_id is being updated, update plan details
    if "plan_id" in update_dict and update_dict["plan_id"]:
        plan = await db.plans.find_one({"id": update_dict["plan_id"]})
        if plan:
            update_dict["plan_name"] = plan["name"]
            update_dict["membership_start"] = datetime.utcnow()
            update_dict["membership_end"] = datetime.utcnow() + timedelta(days=plan["duration_days"])
            update_dict["status"] = MembershipStatus.active
    
    await db.members.update_one({"id": member_id}, {"$set": update_dict})
    updated = await db.members.find_one({"id": member_id})
    return Member(**updated)

@api_router.delete("/members/{member_id}")
async def delete_member(member_id: str):
    result = await db.members.delete_one({"id": member_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Member not found")
    return {"message": "Member deleted successfully"}

# ==================== WORKOUT TYPES ====================
@api_router.get("/workout-types")
async def get_workout_types():
    return WORKOUT_TYPES

@api_router.post("/members/{member_id}/assign-workout")
async def assign_workout(member_id: str, workout_type: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    if workout_type not in WORKOUT_TYPES and workout_type != "":
        raise HTTPException(status_code=400, detail="Invalid workout type")
    
    await db.members.update_one(
        {"id": member_id},
        {"$set": {"workout_type": workout_type if workout_type else None}}
    )
    return {"message": f"Workout assigned: {WORKOUT_TYPES.get(workout_type, 'None')}"}

# ==================== WORKOUT & DIET FILE UPLOAD ====================
@api_router.post("/members/{member_id}/workout")
async def upload_workout(member_id: str, file: UploadFile = File(...)):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # Read and encode file as base64
    content = await file.read()
    encoded = base64.b64encode(content).decode('utf-8')
    
    await db.members.update_one(
        {"id": member_id},
        {"$set": {"workout_file": encoded, "workout_filename": file.filename}}
    )
    return {"message": "Workout file uploaded successfully"}

@api_router.post("/members/{member_id}/diet")
async def upload_diet(member_id: str, file: UploadFile = File(...)):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # Read and encode file as base64
    content = await file.read()
    encoded = base64.b64encode(content).decode('utf-8')
    
    await db.members.update_one(
        {"id": member_id},
        {"$set": {"diet_file": encoded, "diet_filename": file.filename}}
    )
    return {"message": "Diet file uploaded successfully"}

@api_router.delete("/members/{member_id}/workout")
async def delete_workout(member_id: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    await db.members.update_one(
        {"id": member_id},
        {"$set": {"workout_file": None, "workout_filename": None}}
    )
    return {"message": "Workout file deleted successfully"}

@api_router.delete("/members/{member_id}/diet")
async def delete_diet(member_id: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    await db.members.update_one(
        {"id": member_id},
        {"$set": {"diet_file": None, "diet_filename": None}}
    )
    return {"message": "Diet file deleted successfully"}

# ==================== PAYMENT MANAGEMENT ====================
@api_router.post("/members/{member_id}/payment")
async def mark_payment(member_id: str, payment: PaymentUpdate):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # Set payment for 3 months
    paid_until = datetime.utcnow() + timedelta(days=90)
    
    if payment.payment_type == "workout":
        await db.members.update_one(
            {"id": member_id},
            {"$set": {"workout_paid": True, "workout_paid_until": paid_until}}
        )
    elif payment.payment_type == "diet":
        await db.members.update_one(
            {"id": member_id},
            {"$set": {"diet_paid": True, "diet_paid_until": paid_until}}
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid payment type")
    
    return {"message": f"{payment.payment_type.capitalize()} payment marked for 3 months"}

@api_router.post("/members/{member_id}/revoke-payment")
async def revoke_payment(member_id: str, payment: PaymentUpdate):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    if payment.payment_type == "workout":
        await db.members.update_one(
            {"id": member_id},
            {"$set": {"workout_paid": False, "workout_paid_until": None}}
        )
    elif payment.payment_type == "diet":
        await db.members.update_one(
            {"id": member_id},
            {"$set": {"diet_paid": False, "diet_paid_until": None}}
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid payment type")
    
    return {"message": f"{payment.payment_type.capitalize()} access revoked"}

# ==================== CUSTOMER LOGIN ====================
@api_router.post("/customer/login")
async def customer_login(login: CustomerLogin):
    member = await db.members.find_one({"email": login.email.lower().strip()})
    if not member:
        raise HTTPException(status_code=404, detail="No membership found with this email")
    
    # Check and update payment expiry
    now = datetime.utcnow()
    updates = {}
    
    if member.get("workout_paid_until") and member["workout_paid_until"] < now:
        updates["workout_paid"] = False
        updates["workout_paid_until"] = None
    
    if member.get("diet_paid_until") and member["diet_paid_until"] < now:
        updates["diet_paid"] = False
        updates["diet_paid_until"] = None
    
    if updates:
        await db.members.update_one({"id": member["id"]}, {"$set": updates})
        member.update(updates)
    
    return Member(**member)

@api_router.get("/customer/{member_id}/profile")
async def get_customer_profile(member_id: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # Check and update payment expiry
    now = datetime.utcnow()
    updates = {}
    
    if member.get("workout_paid_until") and member["workout_paid_until"] < now:
        updates["workout_paid"] = False
        updates["workout_paid_until"] = None
    
    if member.get("diet_paid_until") and member["diet_paid_until"] < now:
        updates["diet_paid"] = False
        updates["diet_paid_until"] = None
    
    if updates:
        await db.members.update_one({"id": member["id"]}, {"$set": updates})
        member.update(updates)
    
    return Member(**member)

# ==================== CHECK-INS ====================
@api_router.post("/checkins/{member_id}", response_model=CheckIn)
async def check_in_member(member_id: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # Check if member already checked in today and hasn't checked out
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    existing_checkin = await db.checkins.find_one({
        "member_id": member_id,
        "check_in_time": {"$gte": today_start},
        "check_out_time": None
    })
    
    if existing_checkin:
        raise HTTPException(status_code=400, detail="Member already checked in")
    
    checkin = CheckIn(member_id=member_id, member_name=member["name"])
    await db.checkins.insert_one(checkin.dict())
    return checkin

@api_router.post("/checkouts/{member_id}", response_model=CheckIn)
async def check_out_member(member_id: str):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    
    # Find active check-in
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    existing_checkin = await db.checkins.find_one({
        "member_id": member_id,
        "check_in_time": {"$gte": today_start},
        "check_out_time": None
    })
    
    if not existing_checkin:
        raise HTTPException(status_code=400, detail="No active check-in found")
    
    await db.checkins.update_one(
        {"id": existing_checkin["id"]},
        {"$set": {"check_out_time": datetime.utcnow()}}
    )
    
    updated = await db.checkins.find_one({"id": existing_checkin["id"]})
    return CheckIn(**updated)

@api_router.get("/checkins/today", response_model=List[CheckIn])
async def get_today_checkins():
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    checkins = await db.checkins.find({"check_in_time": {"$gte": today_start}}).to_list(1000)
    return [CheckIn(**checkin) for checkin in checkins]

@api_router.get("/checkins/active/{member_id}")
async def get_active_checkin(member_id: str):
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    checkin = await db.checkins.find_one({
        "member_id": member_id,
        "check_in_time": {"$gte": today_start},
        "check_out_time": None
    })
    return {"has_active_checkin": checkin is not None}

# ==================== DASHBOARD ====================
@api_router.get("/dashboard/stats", response_model=DashboardStats)
async def get_dashboard_stats():
    total_members = await db.members.count_documents({})
    active_members = await db.members.count_documents({"status": "active"})
    expired_members = await db.members.count_documents({"status": "expired"})
    
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_checkins = await db.checkins.count_documents({"check_in_time": {"$gte": today_start}})
    
    total_plans = await db.plans.count_documents({})
    
    return DashboardStats(
        total_members=total_members,
        active_members=active_members,
        expired_members=expired_members,
        today_checkins=today_checkins,
        total_plans=total_plans
    )

# ==================== ADMIN MANAGEMENT ====================
@api_router.post("/admins")
async def create_admin(admin: AdminCreate):
    # Check if email already exists
    existing = await db.admins.find_one({"email": admin.email.lower().strip()})
    if existing:
        raise HTTPException(status_code=400, detail="Admin with this email already exists")
    
    admin_obj = Admin(
        name=admin.name,
        email=admin.email.lower().strip(),
        phone=admin.phone,
        password=admin.password
    )
    await db.admins.insert_one(admin_obj.dict())
    return {"message": "Admin created successfully", "id": admin_obj.id}

@api_router.get("/admins")
async def get_admins():
    admins = await db.admins.find().to_list(100)
    # Remove password from response
    return [{"id": a["id"], "name": a["name"], "email": a["email"], "phone": a["phone"], "is_active": a.get("is_active", True)} for a in admins]

@api_router.delete("/admins/{admin_id}")
async def delete_admin(admin_id: str):
    # Check if at least one admin remains
    count = await db.admins.count_documents({})
    if count <= 1:
        raise HTTPException(status_code=400, detail="Cannot delete the last admin")
    
    result = await db.admins.delete_one({"id": admin_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Admin not found")
    return {"message": "Admin deleted successfully"}

@api_router.post("/admin/login")
async def admin_login(login: AdminLogin):
    admin = await db.admins.find_one({"email": login.email.lower().strip()})
    if not admin:
        raise HTTPException(status_code=404, detail="Admin not found")
    if admin["password"] != login.password:
        raise HTTPException(status_code=401, detail="Invalid password")
    
    return {"id": admin["id"], "name": admin["name"], "email": admin["email"]}

# ==================== ADMIN REMINDERS ====================
@api_router.get("/admin/reminders")
async def get_admin_reminders():
    now = datetime.utcnow()
    today = now.strftime("%m-%d")  # MM-DD format for birthday matching
    
    # Birthday reminders - members with birthday today
    members = await db.members.find().to_list(1000)
    birthday_reminders = []
    for m in members:
        if m.get("birth_date"):
            # birth_date is in YYYY-MM-DD format
            birth_mm_dd = m["birth_date"][5:]  # Get MM-DD part
            if birth_mm_dd == today:
                birthday_reminders.append({
                    "id": m["id"],
                    "name": m["name"],
                    "phone": m["phone"],
                    "birth_date": m["birth_date"],
                    "type": "birthday"
                })
    
    # Fees pendency - members whose membership is expiring in 7 days or already expired
    fees_pending = []
    for m in members:
        if m.get("membership_end"):
            end_date = m["membership_end"]
            if isinstance(end_date, str):
                end_date = datetime.fromisoformat(end_date.replace('Z', '+00:00'))
            
            days_until_expiry = (end_date - now).days
            
            if days_until_expiry < 0:
                # Already expired
                fees_pending.append({
                    "id": m["id"],
                    "name": m["name"],
                    "phone": m["phone"],
                    "membership_end": m["membership_end"],
                    "days_overdue": abs(days_until_expiry),
                    "status": "expired",
                    "type": "fees"
                })
            elif days_until_expiry <= 7:
                # Expiring within 7 days
                fees_pending.append({
                    "id": m["id"],
                    "name": m["name"],
                    "phone": m["phone"],
                    "membership_end": m["membership_end"],
                    "days_remaining": days_until_expiry,
                    "status": "expiring_soon",
                    "type": "fees"
                })
    
    # Sort fees by urgency (expired first, then by days remaining)
    fees_pending.sort(key=lambda x: x.get("days_overdue", 0) * -1 if x["status"] == "expired" else x.get("days_remaining", 999))
    
    return {
        "birthdays_today": birthday_reminders,
        "fees_pending": fees_pending,
        "total_birthdays": len(birthday_reminders),
        "total_fees_pending": len(fees_pending)
    }

# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
