import asyncio
import io
import json
import os
import re
import secrets
import uuid
import hashlib
import logging
from contextlib import suppress
from datetime import datetime, timezone, timedelta, date, time
from pathlib import Path
from typing import Any, Optional, List, Literal

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

from fastapi import FastAPI, APIRouter, Query, Header, HTTPException, UploadFile, File, Depends, Response, Form, Request
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument, UpdateOne
from pydantic import BaseModel, Field, field_validator
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
import bcrypt
import jwt
import razorpay
from PIL import Image, ImageDraw, ImageFont

import storage
import importer
import monthly_sheet
from seed import seed, USERS as SEED_USERS

client = AsyncIOMotorClient(os.environ.get('MONGO_URL', 'mongodb://localhost:27017'))
db = client[os.environ.get('DB_NAME', 'myvolt_db')]
APP_NAME = os.environ.get('APP_NAME', 'myvolt')
IST = timezone(timedelta(hours=5, minutes=30))
logger = logging.getLogger(__name__)

RZP_KEY = os.environ.get("RAZORPAY_KEY_ID") or ""
RZP_SECRET = os.environ.get("RAZORPAY_KEY_SECRET") or ""
RZP_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET") or ""
rzp_client = razorpay.Client(auth=(RZP_KEY, RZP_SECRET)) if (RZP_KEY and RZP_SECRET) else None

INDEXES: dict[str, list[IndexModel]] = {
    "users": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("mobile", ASCENDING)], name="mobile", unique=True,
                   partialFilterExpression={"mobile": {"$type": "string", "$gt": ""}}),
    ],
    "drivers": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("driver_code", ASCENDING)], name="driver_code", unique=True,
                   partialFilterExpression={"driver_code": {"$type": "string"}}),
        IndexModel([("mobile", ASCENDING)], name="mobile", unique=True,
                   partialFilterExpression={"mobile": {"$type": "string", "$gt": ""}}),
        IndexModel([("current_vehicle_id", ASCENDING)], name="current_vehicle", unique=True,
                   partialFilterExpression={"current_vehicle_id": {"$type": "string"}}),
        IndexModel([("city", ASCENDING)], name="driver_city"),
        IndexModel([("status", ASCENDING)], name="driver_status"),
        IndexModel([("city", ASCENDING), ("status", ASCENDING)], name="driver_city_status"),
        IndexModel([("name", ASCENDING)], name="driver_name"),
    ],
    "transactions": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("driver_id", ASCENDING), ("payment_date", ASCENDING)], name="driver_date"),
        IndexModel([("status", ASCENDING), ("submitted_at", DESCENDING)], name="status_submitted"),
        IndexModel([("utr", ASCENDING)], name="utr"),
        IndexModel([("payment_date", ASCENDING)], name="payment_date"),
        IndexModel([("city", ASCENDING)], name="txn_city"),
        IndexModel([("city", ASCENDING), ("payment_date", ASCENDING)], name="txn_city_date"),
        IndexModel([("status", ASCENDING), ("payment_date", ASCENDING)], name="txn_status_date"),
        IndexModel([("vehicle_id", ASCENDING)], name="txn_vehicle_id"),
        IndexModel([("driver_code", ASCENDING)], name="txn_driver_code"),
    ],
    "audit_logs": [IndexModel([("ts", DESCENDING)], name="ts"), IndexModel([("entity_id", ASCENDING)], name="entity")],
    "notifications": [IndexModel([("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_created")],
    "files": [IndexModel([("id", ASCENDING)], name="id", unique=True)],
    "vehicles": [
        IndexModel([("vehicle_id", ASCENDING)], name="vehicle_id", unique=True),
        IndexModel([("reg_key", ASCENDING)], name="reg_key", unique=True),
        IndexModel([("vin", ASCENDING)], name="vin", unique=True,
                   partialFilterExpression={"vin": {"$type": "string", "$gt": ""}}),
        IndexModel([("city", ASCENDING)], name="veh_city"),
        IndexModel([("status", ASCENDING)], name="veh_status"),
        IndexModel([("city", ASCENDING), ("status", ASCENDING)], name="veh_city_status"),
    ],
    "vehicle_assignments": [IndexModel([("driver_id", ASCENDING), ("start_at", DESCENDING)], name="driver_start"),
                            IndexModel([("vehicle_id", ASCENDING)], name="vehicle")],
    "counters": [IndexModel([("id", ASCENDING)], name="id", unique=True)],
    "user_state": [IndexModel([("user_id", ASCENDING), ("key", ASCENDING)], name="user_key", unique=True)],
}


async def ensure_indexes() -> None:
    for collection, models in INDEXES.items():
        for model in models:
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:
                logger.error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)


app = FastAPI()
api = APIRouter(prefix="/api")
P = {"_id": 0}
USER_P = {"_id": 0, "password_hash": 0}
JWT_SECRET = os.environ.get("JWT_SECRET", "route39-myvolt-jwt-secret-key-2026")
JWT_ALG = "HS256"
DEFAULT_PASSWORD = os.environ.get("DEFAULT_USER_PASSWORD", "route39@123")


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_token(user: dict) -> str:
    return jwt.encode(
        {
            "sub": user["id"],
            "mobile": user.get("mobile", ""),
            "email": user.get("email", ""),
            "role": user["role"],
            "exp": datetime.now(timezone.utc) + timedelta(days=7),
        },
        JWT_SECRET,
        algorithm=JWT_ALG,
    )


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def today_ist() -> date:
    return datetime.now(IST).date()


def ist_day_start_utc(d: date) -> str:
    return datetime.combine(d, time(0), IST).astimezone(timezone.utc).isoformat()


def inr(v):
    return f"₹{v:,.0f}"


# ---------- auth (JWT bearer only) ----------
async def current_user(authorization: Optional[str] = Header(None)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in to continue")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except Exception:
        raise HTTPException(401, "Invalid or expired session. Please sign in again.")
    if payload.get("type") == "driver_access" or payload.get("role") == "driver":
        raise HTTPException(401, "Invalid session token for staff portal")
    uid = payload.get("sub")
    if not uid:
        raise HTTPException(401, "Sign in to continue")
    u = await db.users.find_one({"id": uid, "active": True}, USER_P)
    if not u:
        raise HTTPException(401, "Unknown or inactive user")
    return u


def require(*roles):
    async def dep(user=Depends(current_user)):
        if user["role"] not in roles:
            raise HTTPException(403, "You do not have permission for this action")
        return user
    return dep


async def audit(user, action, entity, entity_id, prev=None, new=None, driver_id=None):
    await db.audit_logs.insert_one({
        "id": str(uuid.uuid4()), "user_id": user["id"], "user_name": user["name"], "user_role": user["role"],
        "action": action, "entity": entity, "entity_id": entity_id, "driver_id": driver_id,
        "prev": None if prev is None else str(prev), "new": None if new is None else str(new), "ts": now_iso()})


async def get_settings():
    s = await db.settings.find_one({"id": "global"}, P)
    defaults = {
        "id": "global",
        "allow_future_dates": False,
        "allow_multiple_per_date": False,
        "delayed_days": 1,
        "app_launch_date": "2026-12-01",
        "free_rent_enabled": False,
        "free_rent_date": today_ist().isoformat(),
        "free_rent_from_date": today_ist().isoformat(),
        "free_rent_to_date": today_ist().isoformat(),
        "free_rent_until": False,
        "free_rent_reason": "App Launch Celebration - Free Rent Day!",
        "free_rent_image_fid": None,
        "free_rent_image_url": None,
    }
    if not s:
        return defaults
    for k, v in defaults.items():
        if k not in s or s[k] is None and k in ("app_launch_date",):
            s[k] = v
    return s


def _is_date_in_free_rent(d_str: str, settings: dict) -> bool:
    if not settings.get("free_rent_enabled"):
        return False
    from_d = settings.get("free_rent_from_date") or settings.get("free_rent_date")
    to_d = settings.get("free_rent_to_date") or settings.get("free_rent_date") or from_d
    if not from_d:
        return False
    if not to_d:
        to_d = from_d
    if from_d > to_d:
        from_d, to_d = to_d, from_d
    return from_d <= d_str <= to_d


# ---------- models ----------
class LoginIn(BaseModel):
    mobile: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    password: str


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=4)


class UserIn(BaseModel):
    name: str = Field(min_length=2)
    mobile: str = ""
    email: str = ""
    role: Literal["staff", "accounts", "admin"]
    active: bool = True
    password: Optional[str] = None


class SettingsIn(BaseModel):
    allow_future_dates: Optional[bool] = None
    allow_multiple_per_date: Optional[bool] = None
    delayed_days: Optional[int] = Field(default=None, ge=0, le=30)
    app_launch_date: Optional[str] = None
    free_rent_enabled: Optional[bool] = None
    free_rent_date: Optional[str] = None
    free_rent_from_date: Optional[str] = None
    free_rent_to_date: Optional[str] = None
    free_rent_until: Optional[bool] = None
    free_rent_reason: Optional[str] = None
    free_rent_image_fid: Optional[str] = None
    free_rent_image_url: Optional[str] = None


class DriverIn(BaseModel):
    name: str = Field(min_length=2)
    mobile: str = Field(min_length=10, max_length=10)
    city: str = Field(min_length=2)
    joining_date: str
    handover_date: Optional[str] = None
    rent_start_date: Optional[str] = None
    daily_rent: Optional[float] = 0.0
    payment_type: Literal["rent", "commission", "salary"] = "rent"
    salary: Optional[float] = None
    commission_pct: Optional[float] = None
    status: Literal["Active", "Inactive", "Suspended"] = "Active"
    rent_free_dates: List[str] = []


class DriverCreate(DriverIn):
    driver_code: Optional[str] = None
    current_vehicle_id: Optional[str] = None
    vehicle_no: Optional[str] = ""


class DriverUpdate(DriverIn):
    driver_code: Optional[str] = None
    current_vehicle_id: Optional[str] = None
    vehicle_no: Optional[str] = None


class DayStatusIn(BaseModel):
    date: str
    type: Literal["week_off", "ev_issue", "other_issue"]
    replacement_given: Optional[bool] = None
    replacement_vehicle_id: Optional[str] = None
    reason: str = ""


class CalendarSheetCommitIn(BaseModel):
    rows: List[dict]


class VehicleIn(BaseModel):
    vehicle_id: Optional[str] = None
    reg_no: str = Field(min_length=4)
    city: str = Field(min_length=2)
    vehicle_type: str = ""
    vin: str = Field("", max_length=17)
    rental_ends: str = ""
    rental_status: str = ""
    status: Literal["Active", "Inactive", "Maintenance"] = "Active"
    details: str = ""

    @field_validator("vin", mode="before")
    def clean_vin(cls, v):
        if not v:
            return ""
        s = re.sub(r"[^A-Za-z0-9]", "", str(v).strip().upper())
        return s[:17]


class AssignIn(BaseModel):
    vehicle_id: Optional[str] = None
    reason: str = ""


class AdjustmentIn(BaseModel):
    date: str
    amount: float = Field(gt=0)
    reason: str = Field(min_length=3)


class TxnIn(BaseModel):
    driver_id: str
    payment_date: str
    amount: float = Field(gt=0)
    utr: str = ""
    method: Literal["UPI", "Bank Transfer", "Cash", "Razorpay"]
    file_id: Optional[str] = None
    remarks: str = ""
    is_split: bool = False
    vehicle_id: Optional[str] = None
    payment_type: Literal["rent", "commission", "salary"] = "rent"
    earnings: Optional[float] = None


class TxnEdit(BaseModel):
    amount: float = Field(gt=0)
    utr: str = ""
    method: Literal["UPI", "Bank Transfer", "Cash", "Razorpay"]
    file_id: Optional[str] = None
    remarks: str = ""
    reason: str = ""
    vehicle_id: Optional[str] = None
    payment_date: Optional[str] = None
    payment_type: Optional[Literal["rent", "commission", "salary"]] = None
    earnings: Optional[float] = None


class RejectIn(BaseModel):
    remarks: str = Field(min_length=3)


class UtrUpdateIn(BaseModel):
    utr: str = ""
    reason: Optional[str] = "Corrected by Accounts"


class ImportRowIn(BaseModel):
    vehicle_id: Optional[str] = None
    name: str = ""
    mobile: str = ""
    city: str = "Bangalore"
    daily_rent: float = 850.0
    joining_date: str = ""
    handover_date: Optional[str] = None
    rent_start_date: Optional[str] = None
    driver_code: Optional[str] = None
    reg_no: str = ""
    vehicle_type: str = ""
    vin: str = ""
    rental_ends: str = ""
    rental_status: str = ""
    status: str = "Active"
    details: str = ""
    has_daily_rent: Optional[bool] = None
    has_joining_date: Optional[bool] = None


class ImportCommitIn(BaseModel):
    mode: Literal["drivers_and_vehicles", "drivers", "vehicles"] = "drivers_and_vehicles"
    update_existing: bool = True
    rows: List[ImportRowIn]


# ---------- users & settings ----------
@api.get("/")
async def root():
    return {"message": "Route39 MyVolt Fleet API", "app": "MyVolt", "version": "1.0.0"}


def clean_user_mobile(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    digits = importer.clean_mobile(s)
    if len(digits) != 10:
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    return digits


@api.post("/auth/login")
async def login(body: LoginIn):
    raw_mobile = (body.mobile or body.phone or "").strip()
    if raw_mobile:
        mob = importer.clean_mobile(raw_mobile)
        if len(mob) != 10:
            raise HTTPException(400, "Enter a valid 10-digit mobile number")
        u = await db.users.find_one({"mobile": mob}, P)
    elif (body.email or "").strip():
        u = await db.users.find_one({"email": body.email.strip().lower()}, P)
    else:
        raise HTTPException(400, "Enter your mobile number and password")
    if not u:
        raise HTTPException(404, "No staff account found with this mobile number. Please ask your Admin to create your account.")
    if not u.get("active", True):
        raise HTTPException(403, "This staff account is inactive. Please contact your Admin.")
    if not u.get("password_hash"):
        u["password_hash"] = hash_password(DEFAULT_PASSWORD)
        await db.users.update_one({"id": u["id"]}, {"$set": {"password_hash": u["password_hash"]}})
    if not verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "Incorrect password. Please try again or ask your Admin to reset your password.")
    await audit(u, "User signed in", "user", u["id"], None, u.get("mobile") or u.get("email") or u["id"])
    clean_user = {k: v for k, v in u.items() if k != "password_hash"}
    return {"token": create_token(u), "user": clean_user}


@api.post("/auth/logout")
async def logout(user=Depends(current_user)):
    await audit(user, "User signed out", "user", user["id"], None, user.get("mobile") or user.get("email") or user["id"])
    return {"ok": True}


@api.post("/auth/change-password")
async def change_password(body: ChangePasswordIn, user=Depends(current_user)):
    full = await db.users.find_one({"id": user["id"]}, P)
    current_hash = (full or {}).get("password_hash") or hash_password(DEFAULT_PASSWORD)
    if not verify_password(body.current_password, current_hash):
        raise HTTPException(400, "Current password is incorrect")
    await db.users.update_one({"id": user["id"]}, {"$set": {"password_hash": hash_password(body.new_password)}})
    await audit(user, "Password changed", "user", user["id"], None, "Password updated")
    return {"ok": True, "message": "Password updated successfully"}


@api.get("/users/switcher")
async def users_switcher(user=Depends(require("admin"))):
    return await db.users.find({"active": True}, {"_id": 0, "id": 1, "name": 1, "mobile": 1, "email": 1, "role": 1}).sort("role", 1).to_list(200)


@api.get("/me")
async def me(user=Depends(current_user)):
    return user


class UserStateIn(BaseModel):
    value: Any


@api.get("/user/state/{key}")
async def get_user_state(key: str, user=Depends(current_user)):
    doc = await db.user_state.find_one({"user_id": user["id"], "key": key}, {"_id": 0, "value": 1})
    return {"key": key, "value": doc["value"] if doc else {}}


@api.put("/user/state/{key}")
async def set_user_state(key: str, body: UserStateIn, user=Depends(current_user)):
    await db.user_state.update_one(
        {"user_id": user["id"], "key": key},
        {"$set": {"user_id": user["id"], "key": key, "value": body.value, "updated_at": now_iso()}},
        upsert=True
    )
    return {"ok": True, "key": key, "value": body.value}


@api.delete("/user/state/{key}")
async def delete_user_state(key: str, user=Depends(current_user)):
    await db.user_state.delete_one({"user_id": user["id"], "key": key})
    return {"ok": True, "key": key}


@api.get("/users")
async def list_users(user=Depends(require("admin"))):
    return await db.users.find({}, USER_P).sort("name", 1).to_list(500)


@api.get("/users/staff")
async def list_staff(user=Depends(current_user)):
    return await db.users.find({"role": {"$in": ["staff", "admin"]}}, {"_id": 0, "id": 1, "name": 1}).to_list(500)


@api.post("/users")
async def create_user(body: UserIn, user=Depends(require("admin"))):
    mobile = clean_user_mobile(body.mobile)
    if mobile and await db.users.find_one({"mobile": mobile}):
        raise HTTPException(409, "A user with this mobile number already exists")
    email = (body.email or "").strip().lower()
    if email and await db.users.find_one({"email": email}):
        raise HTTPException(409, "A user with this email already exists")
    raw_pw = (body.password or "").strip()
    if raw_pw and len(raw_pw) < 4:
        raise HTTPException(400, "Password must be at least 4 characters")
    data = body.model_dump(exclude={"password"})
    doc = {
        "id": f"u-{uuid.uuid4().hex[:8]}",
        **data,
        "mobile": mobile,
        "email": email,
        "password_hash": hash_password(raw_pw or DEFAULT_PASSWORD),
        "created_at": now_iso(),
    }
    await db.users.insert_one(doc)
    await audit(user, "User created", "user", doc["id"], None, f"{doc['name']} · {mobile} ({doc['role']})")
    doc.pop("_id", None)
    doc.pop("password_hash", None)
    return doc


@api.put("/users/{uid}")
async def update_user(uid: str, body: UserIn, user=Depends(require("admin"))):
    old = await db.users.find_one({"id": uid}, USER_P)
    if not old:
        raise HTTPException(404, "User not found")
    if uid == user["id"] and (not body.active or body.role != "admin"):
        raise HTTPException(400, "You cannot deactivate or demote yourself")
    mobile = clean_user_mobile(body.mobile)
    if mobile != old.get("mobile") and await db.users.find_one({"mobile": mobile, "id": {"$ne": uid}}):
        raise HTTPException(409, "A user with this mobile number already exists")
    email = (body.email or "").strip().lower()
    if email and email != old.get("email") and await db.users.find_one({"email": email, "id": {"$ne": uid}}):
        raise HTTPException(409, "A user with this email already exists")
    raw_pw = (body.password or "").strip()
    if raw_pw and len(raw_pw) < 4:
        raise HTTPException(400, "Password must be at least 4 characters")
    new = {**body.model_dump(exclude={"password"}), "mobile": mobile, "email": email}
    update_set = dict(new)
    if raw_pw:
        update_set["password_hash"] = hash_password(raw_pw)
    await db.users.update_one({"id": uid}, {"$set": update_set})
    for k in ["name", "mobile", "email", "role", "active"]:
        if old.get(k) != new[k]:
            await audit(user, "User information changed", "user", uid, f"{k}: {old.get(k)}", f"{k}: {new[k]}")
    if raw_pw:
        await audit(user, "User password reset", "user", uid, None, "Password reset by admin")
    return await db.users.find_one({"id": uid}, USER_P)


@api.get("/settings")
async def read_settings(user=Depends(current_user)):
    return await get_settings()


@api.put("/settings")
async def write_settings(body: SettingsIn, user=Depends(require("admin"))):
    old = await get_settings()
    patch = body.model_dump(exclude_unset=True)
    # Only overwrite non-None fields, except explicitly cleared banner fields
    merged = {
        k: v for k, v in patch.items()
        if v is not None or k in ("free_rent_image_fid", "free_rent_image_url", "free_rent_reason")
    }
    if merged:
        await db.settings.update_one({"id": "global"}, {"$set": {"id": "global", **merged}}, upsert=True)
        for k, v in merged.items():
            if old.get(k) != v:
                await audit(user, "Rent rule changed", "settings", "global", f"{k}: {old.get(k)}", f"{k}: {v}")
    return await get_settings()


# ---------- drivers ----------
def rent_start(d):
    return d.get("rent_start_date") or d.get("handover_date") or d.get("joining_date") or today_ist().isoformat()


def joining_is_free_day(drv) -> bool:
    """Joining date is rent-free ONLY when rent_start_date is explicitly after joining_date."""
    join = drv.get("joining_date")
    if not join:
        return False
    return rent_start(drv) > join


def is_legacy_month_date(ds: str, settings: Optional[dict] = None) -> bool:
    """Unrestricted historical calendar backfill ONLY for Oct & Nov 2026 (before Dec 1 launch)."""
    launch = (settings or {}).get("app_launch_date") or "2026-12-01"
    return bool(ds and "2026-10-01" <= ds < launch)


def expected_between(drv, start: date, end: date) -> float:
    if (drv.get("payment_type") or "rent") == "salary":
        return 0.0
    rs_dt = date.fromisoformat(rent_start(drv))
    if joining_is_free_day(drv):
        join_dt = date.fromisoformat(drv.get("joining_date"))
        base_start = max(rs_dt, join_dt + timedelta(days=1))
    else:
        base_start = rs_dt

    s = max(start, base_start)
    if end < s:
        return 0.0
    free = set(drv.get("rent_free_dates") or [])
    if joining_is_free_day(drv):
        free.add(drv.get("joining_date"))
    over = drv.get("day_expected") or {}
    total = 0.0
    for i in range((end - s).days + 1):
        d = (s + timedelta(days=i)).isoformat()
        if d not in free:
            total += float(over[d]) if d in over else float(drv.get("daily_rent"))
    adj = sum(a["amount"] for a in drv.get("adjustments") or [] if s.isoformat() <= a["date"] <= end.isoformat())
    return max(total - adj, 0.0)


def summarize(drv, txns, start: date, end: date):
    end = min(end, today_ist())
    s, e = start.isoformat(), end.isoformat()
    join_str = drv.get("joining_date") or s
    inrange = [t for t in txns if min(join_str, s) <= t["payment_date"] <= e]
    verified = sum(t["amount"] for t in inrange if t["status"] == "approved")
    pending = sum(t["amount"] for t in inrange if t["status"] == "pending")
    expected = expected_between(drv, start, end)
    return {"expected": expected, "submitted": verified + pending, "verified": verified, "pending": pending,
            "rejected_count": sum(1 for t in inrange if t["status"] == "rejected"),
            "outstanding": max(expected - verified, 0.0),
            "start_date": s}


def natural_sort_key(s: Any) -> list:
    if s is None:
        return []
    s = str(s).strip()
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r"(\d+)", s)]


async def get_driver_or_404(did):
    d = await db.drivers.find_one({"id": did}, P)
    if not d:
        raise HTTPException(404, "Driver not found")
    return d


@api.get("/drivers")
async def list_drivers(q: str = "", city: str = "", status: str = "", sort: str = "driver_code", order: str = "asc", format: str = "json", user=Depends(current_user)):
    f = driver_filter(q)
    if city and city != "all":
        f["city"] = city_query_filter(city)
    if status and status != "all":
        f["status"] = status
    drivers = await db.drivers.find(f, P).to_list(20000)
    rev = (order.lower() == "desc")
    if sort == "name":
        drivers.sort(key=lambda d: (d.get("name") or "").lower(), reverse=rev)
    elif sort == "created_at":
        drivers.sort(key=lambda d: d.get("created_at") or "", reverse=rev)
    elif sort == "joining_date":
        drivers.sort(key=lambda d: d.get("joining_date") or "", reverse=rev)
    elif sort in ("rent", "daily_rent"):
        drivers.sort(key=lambda d: float(d.get("daily_rent") or 0), reverse=rev)
    elif sort == "mobile":
        drivers.sort(key=lambda d: d.get("mobile") or "", reverse=rev)
    elif sort == "city":
        drivers.sort(key=lambda d: (d.get("city") or "").lower(), reverse=rev)
    else:
        drivers.sort(key=lambda d: natural_sort_key(d.get("driver_code") or d.get("id") or ""), reverse=rev)
    if format == "xlsx":
        headers = ["DRIVER ID", "DRIVER NAME", "PHONE NUMBER", "CITY", "JOINING DATE", "RENT"]
        rows = [
            [
                d.get("driver_code"),
                d.get("name"),
                d.get("mobile"),
                d.get("city"),
                d.get("joining_date"),
                d.get("daily_rent"),
            ]
            for d in drivers
        ]
        return await xlsx_response(
            "drivers",
            "Drivers Master",
            headers,
            rows,
            user,
        )
    return drivers


async def enrich_driver(drv):
    drv["current_vehicle"] = (await db.vehicles.find_one({"vehicle_id": drv.get("current_vehicle_id")}, P)
                              if drv.get("current_vehicle_id") else None)
    drv["assignments"] = await db.vehicle_assignments.find({"driver_id": drv.get("id")}, P).sort("start_at", -1).to_list(200)
    return drv


@api.get("/drivers/{did}")
async def get_driver(did: str, user=Depends(current_user)):
    drv = await get_driver_or_404(did)
    txns = await db.transactions.find({"driver_id": did}, P).to_list(5000)
    drv["summary"] = summarize(drv, txns, date.fromisoformat(rent_start(drv)), today_ist())
    return await enrich_driver(drv)


DRIVER_CODE_RX = re.compile(r"^[A-Z0-9]{2,12}-[A-Z0-9-]{1,20}$")
STD_DRIVER_CODE_RX = re.compile(r"^[A-Z]{2,5}-D-\d{3,}$")


async def next_driver_id():
    last = await db.drivers.find({}, {"_id": 0, "id": 1}).to_list(20000)
    nums = [int((d.get("id") or "").split("-")[-1]) for d in last if (d.get("id") or "").split("-")[-1].isdigit()]
    max_num = max(nums) if nums else 1000
    while True:
        c = await db.counters.find_one_and_update(
            {"id": "driver_id_seq"},
            {"$inc": {"seq": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER
        )
        seq = max(c.get("seq", 1000), max_num + 1)
        if seq > c.get("seq", 0):
            await db.counters.update_one({"id": "driver_id_seq"}, {"$set": {"seq": seq}})
        did = f"R39-DRV-{seq}"
        if not await db.drivers.find_one({"id": did}):
            return did
        max_num = seq


@api.post("/drivers")
async def create_driver(body: DriverCreate, user=Depends(require("staff", "accounts", "admin"))):
    new_driver_id = await next_driver_id()
    data = body.model_dump(exclude={"driver_code", "current_vehicle_id"})
    data["handover_date"] = data["handover_date"] or data["joining_date"]
    data["rent_start_date"] = data["rent_start_date"] or data["handover_date"]
    
    # Strictly enforce 100% unique mobile number
    mobile = importer.clean_mobile(data.get("mobile"))
    if not mobile or len(mobile) != 10:
        raise HTTPException(400, "Mobile number must be exactly 10 digits")
    data["mobile"] = mobile
    existing_mob = await db.drivers.find_one({"mobile": mobile})
    if existing_mob:
        raise HTTPException(409, f"A driver with mobile number {mobile} already exists ({existing_mob.get('name')})")

    if body.current_vehicle_id:
        await check_assignable(body.current_vehicle_id, None)
    code = (body.driver_code or "").strip().upper()
    if code:
        if not STD_DRIVER_CODE_RX.match(code):
            raise HTTPException(400, "Driver ID must look like BLR-D-001")
        if await db.drivers.find_one({"driver_code": code}):
            raise HTTPException(409, f"Driver ID {code} is already used")
    else:
        code = await next_code("driver", city_prefix(data["city"]))
    stored_veh_no = (body.vehicle_no or "").strip().upper() if body.vehicle_no else ""
    doc = {"id": new_driver_id, "driver_code": code, **data, "vehicle_no": stored_veh_no,
           "current_vehicle_id": None, "adjustments": [], "created_at": now_iso()}
    await db.drivers.insert_one(doc)
    doc.pop("_id", None)
    await audit(user, "Driver created", "driver", doc["id"], None,
                f"{code} · {doc['name']} · {inr(doc['daily_rent'])}/day{' · ID override' if body.driver_code else ''}", doc["id"])
    if body.current_vehicle_id:
        await assign_vehicle(doc, body.current_vehicle_id, user, "Initial assignment")
    return await get_driver(doc["id"], user)


@api.put("/drivers/{did}")
async def update_driver(did: str, body: DriverUpdate, user=Depends(require("staff", "accounts", "admin"))):
    old = await get_driver_or_404(did)
    vehicle_field_provided = "current_vehicle_id" in body.model_fields_set
    new = body.model_dump()
    target_vid = (new.pop("current_vehicle_id", None) or "").strip().upper() or None
    if new.get("vehicle_no") is None:
        new.pop("vehicle_no", None)
    new["handover_date"] = new["handover_date"] or new["joining_date"]
    new["rent_start_date"] = new["rent_start_date"] or new["handover_date"]
    for dk in ("joining_date", "handover_date", "rent_start_date"):
        if new.get(dk):
            try:
                date.fromisoformat(new[dk])
            except ValueError:
                raise HTTPException(400, "Invalid date format; expected YYYY-MM-DD")

    # Clear stale custom package label so live daily_rent / scheme is always reflected in Driver App
    new["app_package_name"] = None

    # Strictly enforce 100% unique mobile number on update
    if "mobile" in new:
        mobile = importer.clean_mobile(new.get("mobile"))
        if not mobile or len(mobile) != 10:
            raise HTTPException(400, "Mobile number must be exactly 10 digits")
        new["mobile"] = mobile
        existing_mob = await db.drivers.find_one({"mobile": mobile, "id": {"$ne": did}})
        if existing_mob:
            raise HTTPException(409, f"Mobile number {mobile} is already used by driver {existing_mob.get('name')} ({existing_mob.get('driver_code')})")

    if vehicle_field_provided and target_vid and target_vid != old.get("current_vehicle_id"):
        await check_assignable(target_vid, did)

    code = (new.pop("driver_code", None) or "").strip().upper()
    if code and code != old.get("driver_code"):
        if not STD_DRIVER_CODE_RX.match(code):
            raise HTTPException(400, "Driver ID must look like BLR-D-001")
        clash = await db.drivers.find_one({"driver_code": code, "id": {"$ne": did}})
        if clash:
            raise HTTPException(409, f"Driver ID {code} is already used by {clash.get('name')}")
        new["driver_code"] = code
        await db.transactions.update_many({"driver_id": did}, {"$set": {"driver_code": code}})
    await db.drivers.update_one({"id": did}, {"$set": new})
    for k, v in new.items():
        if k == "app_package_name":
            continue
        if old.get(k) != v:
            action = "Rental amount changed" if k == "daily_rent" else "Driver information changed"
            await audit(user, action, "driver", did, f"{k}: {old.get(k)}", f"{k}: {v}", did)
    if vehicle_field_provided and target_vid != old.get("current_vehicle_id"):
        drv_now = await get_driver_or_404(did)
        await assign_vehicle(drv_now, target_vid, user, "Updated from Driver Profile")
    return await get_driver(did, user)


@api.delete("/drivers/{did}")
async def delete_driver(did: str, user=Depends(require("admin"))):
    drv = await get_driver_or_404(did)
    ts = now_iso()
    vid = drv.get("current_vehicle_id")
    if vid:
        await db.vehicles.update_one({"vehicle_id": vid}, {"$set": {"rental_status": "available"}})
    await db.vehicle_assignments.update_many({"driver_id": did, "end_at": None}, {"$set": {"end_at": ts, "ended_by_name": user["name"]}})
    await db.drivers.delete_one({"id": did})
    await db.transactions.delete_many({"driver_id": did})
    await db.notifications.delete_many({"driver_id": did})
    await audit(user, "Driver deleted", "driver", did, drv.get("name"), f"{drv.get('driver_code')} · {drv.get('name')}", did)
    return {"message": f"Driver {drv.get('name')} deleted", "id": did}


# ---------- vehicles & assignments ----------
CITY_PREFIX = {"bengaluru": "BLR", "bangalore": "BLR", "chennai": "CHN", "coimbatore": "CBE",
               "tiruppur": "TPR", "tirupur": "TPR", "hyderabad": "HYD"}


def city_prefix(city):
    return CITY_PREFIX.get(city.strip().lower()) or (re.sub(r"[^A-Z]", "", city.upper())[:3] or "GEN")


def normalize_city_name(city: Optional[str]) -> str:
    c = (city or "").strip()
    if not c:
        return "Other"
    cl = c.lower()
    if cl in ("bengaluru", "bangalore", "blr"):
        return "Bangalore"
    if cl in ("tirupur", "tiruppur"):
        return "Tiruppur"
    if cl in ("chennai", "madras", "chn"):
        return "Chennai"
    if cl in ("coimbatore", "cbe"):
        return "Coimbatore"
    if cl in ("hyderabad", "hyd"):
        return "Hyderabad"
    return c


def city_query_filter(city: str):
    c = (city or "").strip()
    if not c or c.lower() == "all":
        return None
    cl = c.lower()
    if cl in ("bengaluru", "bangalore", "blr"):
        return {"$in": ["Bengaluru", "Bangalore"]}
    if cl in ("tirupur", "tiruppur"):
        return {"$in": ["Tiruppur", "Tirupur"]}
    if cl in ("chennai", "madras", "chn"):
        return {"$in": ["Chennai", "Madras"]}
    if cl in ("coimbatore", "cbe"):
        return {"$in": ["Coimbatore"]}
    return c


def reg_key(reg):
    return re.sub(r"[^A-Z0-9]", "", reg.upper())


async def next_code(kind, prefix):
    while True:
        c = await db.counters.find_one_and_update({"id": f"{kind}:{prefix}"}, {"$inc": {"seq": 1}}, upsert=True,
                                                  return_document=ReturnDocument.AFTER)
        if kind == "driver":
            code = f"{prefix}-D-{c['seq']:03d}"
            if not await db.drivers.find_one({"driver_code": code}):
                return code
        else:
            code = f"{prefix}-{c['seq']:03d}"
            if not await db.vehicles.find_one({"vehicle_id": code}):
                return code


async def insert_vehicle(reg_no, city, vehicle_type="", status="Active", details="", vin="", rental_ends="", rental_status="", vehicle_id=None):
    rk = reg_key(reg_no)
    if not rk:
        raise HTTPException(400, "Registration number is required")
    if await db.vehicles.find_one({"reg_key": rk}):
        raise HTTPException(409, f"A vehicle with registration {reg_no.upper()} already exists")
    vin_raw = vin.strip().upper() if vin else ""
    vin_clean = re.sub(r"[^A-Za-z0-9]", "", vin_raw)[:17] if vin_raw and vin_raw not in ("—", "(BLANK)", "NONE", "N/A") else vin_raw
    if vin_clean and vin_clean not in ("", "—", "(BLANK)"):
        existing_vin = await db.vehicles.find_one({"vin": vin_clean})
        if existing_vin:
            raise HTTPException(409, f"A vehicle with VIN {vin_clean} already exists ({existing_vin.get('reg_no')})")
    stored_reg = reg_no.strip() if " - " in reg_no else reg_no.strip().upper()
    vid = (vehicle_id or "").strip()
    if vid:
        if await db.vehicles.find_one({"vehicle_id": vid}):
            raise HTTPException(409, f"A vehicle with ID {vid} already exists")
    else:
        vid = await next_code("vehicle", city_prefix(city))
    doc = {
        "vehicle_id": vid,
        "reg_no": stored_reg,
        "reg_key": rk,
        "city": city.strip(),
        "vehicle_type": vehicle_type,
        "vin": vin_clean,
        "rental_ends": rental_ends.strip(),
        "rental_status": rental_status or "available",
        "status": status,
        "details": details,
        "created_at": now_iso(),
    }
    await db.vehicles.insert_one(doc)
    doc.pop("_id", None)
    return doc


async def check_assignable(vehicle_id, driver_id):
    veh = await db.vehicles.find_one({"vehicle_id": vehicle_id}, P)
    if not veh:
        raise HTTPException(404, f"Vehicle {vehicle_id} not found")
    if veh["status"] == "Inactive":
        raise HTTPException(400, f"Vehicle {vehicle_id} is inactive")
    other = await db.drivers.find_one({"current_vehicle_id": vehicle_id, "id": {"$ne": driver_id}}, P)
    if other:
        raise HTTPException(409, f"{vehicle_id} is currently assigned to {other['name']} ({other.get('driver_code')}). "
                                 "Change that driver's vehicle first.")
    return veh


async def assign_vehicle(drv, vehicle_id, user, reason):
    prev = drv.get("current_vehicle_id")
    if vehicle_id == prev:
        raise HTTPException(400, "This vehicle is already assigned to the driver")
    veh = await check_assignable(vehicle_id, drv.get("id")) if vehicle_id else None
    ts = now_iso()
    await db.vehicle_assignments.update_many({"driver_id": drv.get("id"), "end_at": None},
                                             {"$set": {"end_at": ts, "ended_by_name": user["name"]}})
    if veh:
        await db.vehicle_assignments.insert_one({
            "id": str(uuid.uuid4()), "driver_id": drv.get("id"), "vehicle_id": veh["vehicle_id"], "reg_no": veh["reg_no"],
            "prev_vehicle_id": prev, "start_at": ts, "end_at": None, "changed_by": user["id"],
            "changed_by_name": user["name"], "reason": reason.strip()})
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"current_vehicle_id": vehicle_id,
                                                         "vehicle_no": veh["reg_no"] if veh else ""}})
    await audit(user, "Vehicle assignment changed", "driver", drv.get("id"), prev or "none",
                f"{vehicle_id or 'none'}{' · ' + reason.strip() if reason.strip() else ''}", drv.get("id"))


@api.post("/drivers/{did}/assign-vehicle")
async def assign_vehicle_route(did: str, body: AssignIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    await assign_vehicle(drv, (body.vehicle_id or "").strip().upper() or None, user, body.reason)
    return await get_driver(did, user)


@api.get("/vehicles")
async def list_vehicles(q: str = "", city: str = "", status: str = "", assignment: str = "", sort: str = "vehicle_id", order: str = "asc", format: str = "json", user=Depends(current_user)):
    f = {}
    if q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        matched_drvs = await db.drivers.find(
            {"current_vehicle_id": {"$ne": None}, "$or": [{"name": rx}, {"driver_code": rx}, {"mobile": rx}]},
            {"_id": 0, "current_vehicle_id": 1},
        ).to_list(500)
        matched_vids = [d["current_vehicle_id"] for d in matched_drvs if d.get("current_vehicle_id")]
        ors = [
            {"vehicle_id": rx},
            {"reg_no": rx},
            {"reg_key": {"$regex": re.escape(reg_key(q)) or ".", "$options": "i"}},
            {"city": rx},
            {"vehicle_type": rx},
            {"vin": rx},
            {"details": rx},
        ]
        if matched_vids:
            ors.append({"vehicle_id": {"$in": matched_vids}})
        f = {"$or": ors}
    if city and city != "all":
        f["city"] = city_query_filter(city)
    if status and status not in ("all", "available", "rented"):
        f["status"] = status
    vehicles = await db.vehicles.find(f, P).to_list(20000)
    drivers = await db.drivers.find(
        {"current_vehicle_id": {"$ne": None}},
        {"_id": 0, "id": 1, "name": 1, "driver_code": 1, "mobile": 1, "daily_rent": 1, "current_vehicle_id": 1},
    ).to_list(20000)
    by_vid = {d["current_vehicle_id"]: d for d in drivers}
    for v in vehicles:
        v["current_driver"] = by_vid.get(v.get("vehicle_id"))
        v["daily_rent"] = (v["current_driver"] or {}).get("daily_rent") or v.get("daily_rent") or 0
        v["rental_status"] = "rented" if v.get("current_driver") else (v.get("rental_status") or "available")
    if status == "available":
        vehicles = [v for v in vehicles if v.get("status") == "Active" and not v.get("current_driver") and v.get("rental_status") == "available"]
    elif status == "rented":
        vehicles = [v for v in vehicles if v.get("status") == "Active" and (v.get("current_driver") or v.get("rental_status") == "rented")]
    if assignment == "assigned":
        vehicles = [v for v in vehicles if v.get("current_driver")]
    elif assignment == "unassigned":
        vehicles = [v for v in vehicles if not v.get("current_driver")]
    rev = (order.lower() == "desc")
    if sort == "reg_no":
        vehicles.sort(key=lambda v: (v.get("reg_no") or "").lower(), reverse=rev)
    elif sort == "vin":
        vehicles.sort(key=lambda v: (v.get("vin") or "").lower(), reverse=rev)
    elif sort == "city":
        vehicles.sort(key=lambda v: (v.get("city") or "").lower(), reverse=rev)
    elif sort == "created_at":
        vehicles.sort(key=lambda v: v.get("created_at") or "", reverse=rev)
    else:
        vehicles.sort(key=lambda v: natural_sort_key(v.get("vehicle_id") or ""), reverse=rev)
    if format == "xlsx":
        rows = [
            [
                v.get("vehicle_id"),
                v.get("reg_no"),
                v.get("vin") or "",
                v.get("city"),
            ]
            for v in vehicles
        ]
        return await xlsx_response(
            "vehicles",
            "Vehicles Master",
            ["VEHICLE ID", "VEHICLE NUMBER", "VIN NUMBER", "CITY"],
            rows,
            user,
        )
    return vehicles


@api.post("/vehicles")
async def create_vehicle(body: VehicleIn, user=Depends(require("staff", "accounts", "admin"))):
    doc = await insert_vehicle(
        body.reg_no,
        body.city,
        body.vehicle_type,
        body.status,
        body.details,
        body.vin,
        body.rental_ends,
        body.rental_status,
        body.vehicle_id,
    )
    await audit(user, "Vehicle created", "vehicle", doc["vehicle_id"], None, f"{doc['reg_no']} · {doc['city']}")
    return doc


@api.put("/vehicles/{vid}")
async def update_vehicle(vid: str, body: VehicleIn, user=Depends(require("staff", "accounts", "admin"))):
    old = await db.vehicles.find_one({"vehicle_id": vid}, P)
    if not old:
        raise HTTPException(404, "Vehicle not found")
    stored_reg = body.reg_no.strip() if " - " in body.reg_no else body.reg_no.strip().upper()
    dump = body.model_dump()
    if not dump.get("vehicle_id"):
        dump["vehicle_id"] = vid
    new = {
        **dump,
        "reg_no": stored_reg,
        "reg_key": reg_key(stored_reg),
        "vin": re.sub(r"[^A-Za-z0-9]", "", (body.vin or "").strip().upper())[:17] if (body.vin or "").strip() not in ("", "—", "(BLANK)", "NONE", "N/A") else (body.vin or "").strip().upper(),
        "rental_ends": (body.rental_ends or "").strip(),
    }
    if new["reg_key"] != old["reg_key"] and await db.vehicles.find_one({"reg_key": new["reg_key"], "vehicle_id": {"$ne": vid}}):
        raise HTTPException(409, f"A vehicle with registration {new['reg_no']} already exists")
    if new["vin"] and new["vin"] not in ("", "—", "(BLANK)"):
        other_vin = await db.vehicles.find_one({"vin": new["vin"], "vehicle_id": {"$ne": vid}})
        if other_vin:
            raise HTTPException(409, f"A vehicle with VIN {new['vin']} already exists ({other_vin.get('reg_no')})")
    if new["status"] == "Inactive" and old["status"] != "Inactive":
        holder = await db.drivers.find_one({"current_vehicle_id": vid}, P)
        if holder:
            raise HTTPException(409, f"{vid} is assigned to {holder['name']} ({holder.get('driver_code')}). Change that driver's vehicle before marking it inactive.")
    await db.vehicles.update_one({"vehicle_id": vid}, {"$set": new})
    for k in ["reg_no", "city", "vehicle_type", "vin", "rental_ends", "status", "details"]:
        if old.get(k) != new[k]:
            await audit(user, "Vehicle information changed", "vehicle", vid, f"{k}: {old.get(k)}", f"{k}: {new[k]}")
    if new["reg_no"] != old["reg_no"]:
        await db.drivers.update_many({"current_vehicle_id": vid}, {"$set": {"vehicle_no": new["reg_no"]}})
    return await db.vehicles.find_one({"vehicle_id": vid}, P)


@api.delete("/vehicles/{vid}")
async def delete_vehicle(vid: str, user=Depends(require("admin"))):
    veh = await db.vehicles.find_one({"vehicle_id": vid}, P)
    if not veh:
        raise HTTPException(404, "Vehicle not found")
    ts = now_iso()
    await db.vehicle_assignments.update_many({"vehicle_id": vid, "end_at": None}, {"$set": {"end_at": ts}})
    await db.drivers.update_many({"current_vehicle_id": vid}, {"$set": {"current_vehicle_id": None, "vehicle_no": ""}})
    await db.vehicles.delete_one({"vehicle_id": vid})
    await audit(user, "Vehicle deleted", "vehicle", vid, veh.get("reg_no"), f"{veh.get('vehicle_id')} · {veh.get('reg_no')}")
    return {"message": f"Vehicle {vid} deleted", "vehicle_id": vid}


@api.get("/import/template")
async def import_template(mode: str = "drivers_and_vehicles", user=Depends(require("staff", "accounts", "admin"))):
    wb = Workbook()
    ws = wb.active
    if mode == "drivers":
        ws.title = "Drivers Template"
        cols = ["DRIVER ID", "DRIVER NAME", "PHONE NUMBER", "CITY", "JOINING DATE", "RENT"]
        ws.append(cols)
        ws.append(["R39D-TUP001", "varshini", "7904800475", "Tiruppur", "2026-10-03", 850])
        fname = "myvolt_drivers_template.xlsx"
    elif mode == "vehicles":
        ws.title = "Vehicles Template"
        cols = ["VEHICLE ID", "VEHICLE NUMBER", "VIN NUMBER", "CITY"]
        ws.append(cols)
        ws.append(["141", "KA51AJ2624", "MBX0007EF2B266083", "Bangalore"])
        fname = "myvolt_vehicles_template.xlsx"
    else:
        ws.title = "Import Template"
        cols = ["Driver", "ID", "Phone", "Vehicle", "City", "Joining Date", "VIN", "Rental Ends", "Daily Rent (₹)", "Status"]
        ws.append(cols)
        ws.append(["varshini", "R39D-TUP001", "7904800475", "TUP001 - hjjhjjhj", "Tiruppur", "2026-10-03", "MBX0007EF2B260000", "2026-11-25", 800, "Active"])
        ws.append(["Not Assigned", "", "", "141 - KA51AJ2624", "Bangalore", "", "MBX0007EF2B266083", "(blank)", 850, "available"])
        fname = "myvolt_import_template.xlsx"
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="DC2626")
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = max(14, min(32, max(len(str(c.value or "")) for c in col) + 3))
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@api.post("/import/parse")
async def import_parse(file: UploadFile = File(...), user=Depends(require("staff", "accounts", "admin"))):
    filename = file.filename or "upload.pdf"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("pdf", "xlsx", "xlsm", "csv", "png", "jpg", "jpeg", "webp"):
        raise HTTPException(400, "Only PDF, Excel (.xlsx), CSV, or image (PNG/JPG/WEBP) files are supported")
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "Import file must be under 20 MB")
    try:
        return await asyncio.to_thread(importer.parse_import_file, filename, data, today_ist().isoformat())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        logger.error("import_parse failed: %s", exc)
        raise HTTPException(400, f"Could not read file: {exc}")


@api.post("/import/commit")
async def import_commit(body: ImportCommitIn, user=Depends(require("staff", "accounts", "admin"))):
    today_str = today_ist().isoformat()
    ts = now_iso()

    all_vehicles = await db.vehicles.find({}, P).to_list(50000)
    veh_by_rk = {v["reg_key"]: v for v in all_vehicles if v.get("reg_key")}
    veh_by_id = {v.get("vehicle_id"): v for v in all_vehicles if v.get("vehicle_id")}
    veh_by_vin = {v["vin"].strip().upper(): v for v in all_vehicles if v.get("vin") and v.get("vin").strip().upper() not in ("", "—", "(BLANK)", "(blank)")}

    all_drivers = await db.drivers.find({}, P).to_list(50000)
    drv_by_id = {d.get("id"): d for d in all_drivers if d.get("id")}
    drv_by_code = {d["driver_code"]: d for d in all_drivers if d.get("driver_code")}
    drv_by_mob = {d["mobile"]: d for d in all_drivers if d.get("mobile") and len(d.get("mobile", "")) == 10}
    drv_by_name_mob = {}
    drv_by_name_exact = {}
    holder_by_vid = {}
    nums = []
    for d in all_drivers:
        if not d.get("id"):
            continue
        if d.get("id").split("-")[-1].isdigit():
            nums.append(int(d.get("id").split("-")[-1]))
        nm = (d.get("name") or "").strip().lower()
        mob = d.get("mobile") or ""
        if nm:
            drv_by_name_mob.setdefault((nm, mob), d)
            drv_by_name_exact.setdefault(nm, d)
        if d.get("current_vehicle_id"):
            holder_by_vid[d["current_vehicle_id"]] = d
    next_drv_num = (max(nums) if nums else 1000) + 1

    all_counters = await db.counters.find({"id": {"$exists": True}}, P).to_list(5000)
    counter_seq = {c["id"]: int(c.get("seq", 0)) for c in all_counters if c.get("id")}
    dirty_counters = set()

    def alloc_code(kind: str, prefix: str) -> str:
        key = f"{kind}:{prefix}"
        seq = counter_seq.get(key, 0)
        while True:
            seq += 1
            if kind == "driver":
                code = f"{prefix}-D-{seq:03d}"
                if code not in drv_by_code:
                    counter_seq[key] = seq
                    dirty_counters.add(key)
                    return code
            else:
                code = f"{prefix}-{seq:03d}"
                if code not in veh_by_id:
                    counter_seq[key] = seq
                    dirty_counters.add(key)
                    return code

    new_vehicles_by_id = {}
    veh_patch_by_id = {}
    new_drivers_by_id = {}
    drv_patch_by_id = {}
    unassign_driver_ids = set()
    close_assign_driver_ids = set()
    new_assignments = []
    last_batch_assign_by_drv = {}

    drivers_created = 0
    drivers_updated = 0
    vehicles_created = 0
    vehicles_updated = 0
    assignments_created = 0
    errors: List[str] = []

    def link_driver_to_vehicle(target_drv: dict, target_veh: dict) -> bool:
        nonlocal assignments_created
        if not target_veh or target_veh.get("status") == "Inactive":
            return False
        vid_ = target_veh["vehicle_id"]
        if target_drv.get("current_vehicle_id") == vid_:
            return False
        other = holder_by_vid.get(vid_)
        if other and other["id"] != target_drv["id"]:
            return False
        did_ = target_drv["id"]
        prev_vid = target_drv.get("current_vehicle_id")
        if prev_vid:
            if (holder_by_vid.get(prev_vid) or {}).get("id") == did_:
                holder_by_vid.pop(prev_vid, None)
            if did_ not in new_drivers_by_id:
                close_assign_driver_ids.add(did_)
                unassign_driver_ids.add(did_)
        if did_ in last_batch_assign_by_drv:
            last_batch_assign_by_drv[did_]["end_at"] = ts

        target_drv["current_vehicle_id"] = vid_
        target_drv["vehicle_no"] = target_veh["reg_no"]
        holder_by_vid[vid_] = target_drv
        if did_ not in new_drivers_by_id:
            drv_patch_by_id.setdefault(did_, {}).update(
                {"current_vehicle_id": vid_, "vehicle_no": target_veh["reg_no"]}
            )
        target_veh["rental_status"] = "rented"
        if vid_ not in new_vehicles_by_id:
            veh_patch_by_id.setdefault(vid_, {})["rental_status"] = "rented"

        asgn = {
            "id": str(uuid.uuid4()),
            "driver_id": did_,
            "vehicle_id": vid_,
            "reg_no": target_veh["reg_no"],
            "prev_vehicle_id": prev_vid,
            "start_at": ts,
            "end_at": None,
            "changed_by": user["id"],
            "changed_by_name": user["name"],
            "reason": "Imported from file",
        }
        new_assignments.append(asgn)
        last_batch_assign_by_drv[did_] = asgn
        assignments_created += 1
        return True

    for idx, row in enumerate(body.rows):
        try:
            city = importer.clean_city(row.city, default="Bangalore")
            veh_doc = None
            reg_clean = importer.clean_reg_no(row.reg_no)
            raw_name = re.sub(r"\s+", " ", (row.name or "").strip())
            if importer._is_unassigned_driver(raw_name):
                raw_name = ""
            vin_clean = "" if importer._is_blank(row.vin) else re.sub(r"\s+", "", row.vin.strip().upper())
            rental_ends_clean = "" if importer._is_blank(row.rental_ends) else importer.clean_date(row.rental_ends, row.rental_ends.strip())
            raw_rental_st = (row.rental_status or "").strip().lower()
            if not raw_rental_st and (row.status or "").strip().lower() in ("available", "rented"):
                raw_rental_st = row.status.strip().lower()
            rental_status_clean = raw_rental_st if raw_rental_st in ("available", "rented") else ("rented" if raw_name else "available")

            if body.mode in ("vehicles", "drivers_and_vehicles") and reg_clean:
                rk = reg_key(reg_clean)
                veh_doc = veh_by_rk.get(rk)
                if not veh_doc and vin_clean:
                    veh_doc = veh_by_vin.get(vin_clean)
                veh_status = importer.clean_status(row.status, kind="vehicle")
                veh_rent = max(float(row.daily_rent or 0), 0.0)
                if not veh_doc:
                    vid = (row.vehicle_id or "").strip()
                    if not vid or vid in veh_by_id:
                        vid = alloc_code("vehicle", city_prefix(city))
                    stored_reg = reg_clean.strip() if " - " in reg_clean else reg_clean.strip().upper()
                    veh_doc = {
                        "vehicle_id": vid,
                        "reg_no": stored_reg,
                        "reg_key": rk,
                        "city": city.strip(),
                        "vehicle_type": row.vehicle_type.strip(),
                        "vin": vin_clean,
                        "rental_ends": rental_ends_clean,
                        "rental_status": rental_status_clean or "available",
                        "status": veh_status,
                        "details": row.details.strip(),
                        "created_at": ts,
                    }
                    if veh_rent > 0:
                        veh_doc["daily_rent"] = veh_rent
                    veh_by_rk[rk] = veh_doc
                    veh_by_id[vid] = veh_doc
                    if vin_clean:
                        veh_by_vin[vin_clean] = veh_doc
                    new_vehicles_by_id[vid] = veh_doc
                    vehicles_created += 1
                elif body.update_existing:
                    vid = veh_doc["vehicle_id"]
                    upd_v = {"city": city, "rental_status": rental_status_clean}
                    if row.vehicle_type.strip():
                        upd_v["vehicle_type"] = row.vehicle_type.strip()
                    if row.details.strip():
                        upd_v["details"] = row.details.strip()
                    if vin_clean:
                        upd_v["vin"] = vin_clean
                    if rental_ends_clean or importer._is_blank(row.rental_ends):
                        upd_v["rental_ends"] = rental_ends_clean
                    if row.has_daily_rent is not False and veh_rent > 0:
                        upd_v["daily_rent"] = veh_rent
                    veh_doc.update(upd_v)
                    if vid not in new_vehicles_by_id:
                        veh_patch_by_id.setdefault(vid, {}).update(upd_v)
                    if raw_name == "" and rental_status_clean == "available":
                        holder = holder_by_vid.pop(vid, None)
                        if holder:
                            hid = holder["id"]
                            holder["current_vehicle_id"] = None
                            holder["vehicle_no"] = ""
                            if hid not in new_drivers_by_id:
                                unassign_driver_ids.add(hid)
                                close_assign_driver_ids.add(hid)
                                drv_patch_by_id.setdefault(hid, {}).update({"current_vehicle_id": None, "vehicle_no": ""})
                            if hid in last_batch_assign_by_drv:
                                last_batch_assign_by_drv.pop(hid)["end_at"] = ts
                    vehicles_updated += 1

                if body.mode == "vehicles" and not raw_name and rental_status_clean == "rented" and veh_doc and not holder_by_vid.get(veh_doc["vehicle_id"]):
                    unassigned_reg_matches = [
                        d for d in drv_by_id.values()
                        if not d.get("current_vehicle_id") and d.get("vehicle_no") and reg_key(d["vehicle_no"]) == rk
                    ]
                    if len(unassigned_reg_matches) == 1:
                        link_driver_to_vehicle(unassigned_reg_matches[0], veh_doc)

            if raw_name and body.mode in ("drivers", "drivers_and_vehicles", "vehicles"):
                name = raw_name
                mobile_raw = importer.clean_mobile(row.mobile)
                has_mobile = bool(mobile_raw and len(mobile_raw) >= 10)
                if len(mobile_raw) > 10:
                    mobile = mobile_raw[-10:]
                elif len(mobile_raw) == 10:
                    mobile = mobile_raw
                else:
                    mobile = ""

                joining = importer.clean_date(row.joining_date, today_str)
                handover = importer.clean_date(row.handover_date, joining) if (row.handover_date or "").strip() else joining
                rent_start_dt = importer.clean_date(row.rent_start_date, handover) if (row.rent_start_date or "").strip() else handover
                daily_rent = max(float(row.daily_rent or 850.0), 1.0)
                drv_status = importer.clean_status(row.status, kind="driver")

                code_in = re.sub(r"\s*-\s*", "-", (row.driver_code or "").strip().upper())
                drv_doc = None
                if code_in and DRIVER_CODE_RX.match(code_in):
                    drv_doc = drv_by_code.get(code_in)
                if not drv_doc and has_mobile:
                    drv_doc = drv_by_mob.get(mobile)
                if not drv_doc and has_mobile:
                    drv_doc = drv_by_name_mob.get((name.lower(), mobile))
                if not drv_doc and not has_mobile:
                    drv_doc = drv_by_name_exact.get(name.lower())
                    if not drv_doc:
                        rx_pref = re.compile(rf"^{re.escape(name)}(\s|$)", re.IGNORECASE)
                        prefix_matches = [d for d in drv_by_id.values() if rx_pref.match(d.get("name") or "")]
                        if len(prefix_matches) == 1:
                            drv_doc = prefix_matches[0]

                if veh_doc is None and body.mode == "drivers" and reg_clean:
                    veh_doc = veh_by_rk.get(reg_key(reg_clean))

                if not drv_doc:
                    if code_in and DRIVER_CODE_RX.match(code_in) and code_in not in drv_by_code:
                        code = code_in
                    else:
                        code = alloc_code("driver", city_prefix(city))
                    drv_id = f"R39-DRV-{next_drv_num}"
                    next_drv_num += 1
                    stored_drv_veh_no = reg_clean if (body.mode == "drivers" and reg_clean) else ""
                    drv_doc = {
                        "id": drv_id,
                        "driver_code": code,
                        "name": name,
                        "mobile": mobile,
                        "city": city,
                        "joining_date": joining,
                        "handover_date": handover,
                        "rent_start_date": rent_start_dt,
                        "daily_rent": daily_rent,
                        "status": drv_status,
                        "rent_free_dates": [],
                        "vehicle_no": stored_drv_veh_no,
                        "current_vehicle_id": None,
                        "adjustments": [],
                        "created_at": ts,
                    }
                    drv_by_id[drv_id] = drv_doc
                    drv_by_code[code] = drv_doc
                    if has_mobile:
                        drv_by_mob[mobile] = drv_doc
                    drv_by_name_mob.setdefault((name.lower(), mobile), drv_doc)
                    drv_by_name_exact.setdefault(name.lower(), drv_doc)
                    new_drivers_by_id[drv_id] = drv_doc
                    drivers_created += 1
                elif body.update_existing:
                    did = drv_doc["id"]
                    upd_d = {"city": city, "status": drv_status}
                    if row.has_daily_rent is not False:
                        upd_d["daily_rent"] = daily_rent
                    if row.has_joining_date is not False and (row.joining_date or "").strip():
                        upd_d["joining_date"] = joining
                        upd_d["handover_date"] = handover
                        upd_d["rent_start_date"] = rent_start_dt
                    if has_mobile:
                        upd_d["mobile"] = mobile
                        drv_by_mob[mobile] = drv_doc
                        drv_by_name_mob[(drv_doc.get("name", "").strip().lower(), mobile)] = drv_doc
                    if body.mode == "drivers" and not veh_doc and not drv_doc.get("current_vehicle_id"):
                        if reg_clean:
                            upd_d["vehicle_no"] = reg_clean
                    drv_doc.update(upd_d)
                    if did not in new_drivers_by_id:
                        drv_patch_by_id.setdefault(did, {}).update(upd_d)
                    drivers_updated += 1

                if veh_doc:
                    link_driver_to_vehicle(drv_doc, veh_doc)
        except HTTPException as exc:
            errors.append(f"Row {idx + 1} ({row.name or row.reg_no}): {exc.detail}")
        except Exception as exc:
            errors.append(f"Row {idx + 1} ({row.name or row.reg_no}): {exc}")

    if dirty_counters:
        await db.counters.bulk_write(
            [UpdateOne({"id": k}, {"$set": {"seq": counter_seq[k]}}, upsert=True) for k in dirty_counters],
            ordered=False,
        )
    if new_vehicles_by_id:
        await db.vehicles.insert_many(list(new_vehicles_by_id.values()), ordered=False)
    if veh_patch_by_id:
        await db.vehicles.bulk_write(
            [UpdateOne({"vehicle_id": vid}, {"$set": p}) for vid, p in veh_patch_by_id.items()],
            ordered=False,
        )
    unassign_existing = [did for did in unassign_driver_ids if did not in new_drivers_by_id]
    if unassign_existing:
        await db.drivers.bulk_write(
            [UpdateOne({"id": did}, {"$set": {"current_vehicle_id": None, "vehicle_no": ""}}) for did in unassign_existing],
            ordered=False,
        )
    if new_drivers_by_id:
        await db.drivers.insert_many(list(new_drivers_by_id.values()), ordered=False)
    if drv_patch_by_id:
        await db.drivers.bulk_write(
            [UpdateOne({"id": did}, {"$set": p}) for did, p in drv_patch_by_id.items()],
            ordered=False,
        )
    if close_assign_driver_ids:
        await db.vehicle_assignments.update_many(
            {"driver_id": {"$in": list(close_assign_driver_ids)}, "end_at": None},
            {"$set": {"end_at": ts, "ended_by_name": user["name"]}},
        )
    if new_assignments:
        await db.vehicle_assignments.insert_many(new_assignments, ordered=False)

    await audit(
        user,
        "Bulk data imported",
        "import",
        body.mode,
        None,
        f"Drivers +{drivers_created}/~{drivers_updated} · Vehicles +{vehicles_created}/~{vehicles_updated} · Assigned {assignments_created}",
    )
    return {
        "drivers_created": drivers_created,
        "drivers_updated": drivers_updated,
        "vehicles_created": vehicles_created,
        "vehicles_updated": vehicles_updated,
        "assignments_created": assignments_created,
        "errors": errors,
    }


async def migrate_ids():
    drivers = await db.drivers.find({}, P).sort("id", 1).to_list(10000)
    for d in drivers:
        if not d.get("driver_code"):
            d["driver_code"] = await next_code("driver", city_prefix(d["city"]))
            await db.drivers.update_one({"id": d.get("id")}, {"$set": {"driver_code": d["driver_code"]}})
        if "current_vehicle_id" not in d:
            vid = None
            if d.get("vehicle_no"):
                veh = await db.vehicles.find_one({"reg_key": reg_key(d["vehicle_no"])}, P)
                veh = veh or await insert_vehicle(d["vehicle_no"], d["city"])
                vid = veh["vehicle_id"]
                start = d.get("handover_date") or d["joining_date"]
                await db.vehicle_assignments.insert_one({
                    "id": str(uuid.uuid4()), "driver_id": d.get("id"), "vehicle_id": vid, "reg_no": veh["reg_no"],
                    "prev_vehicle_id": None, "start_at": f"{start}T00:00:00+05:30", "end_at": None, "changed_by": None,
                    "changed_by_name": "System migration", "reason": "Migrated from existing driver record"})
            await db.drivers.update_one({"id": d.get("id")}, {"$set": {"current_vehicle_id": vid}})
        await db.transactions.update_many({"driver_id": d.get("id"), "driver_code": {"$exists": False}},
                                          {"$set": {"driver_code": d["driver_code"]}})
    await db.transactions.update_many({"vehicle_id": {"$exists": False}}, {"$set": {"vehicle_id": None}})


@api.post("/drivers/{did}/adjustments")
async def add_adjustment(did: str, body: AdjustmentIn, user=Depends(require("staff", "accounts", "admin"))):
    await get_driver_or_404(did)
    adj = {"id": str(uuid.uuid4()), **body.model_dump(), "by": user["name"], "at": now_iso()}
    await db.drivers.update_one({"id": did}, {"$push": {"adjustments": adj}})
    await audit(user, "Rental adjustment approved", "driver", did, None, f"{body.date}: -{inr(body.amount)} ({body.reason})", did)
    return await get_driver(did, user)


@api.get("/drivers/{did}/calendar")
async def driver_calendar(did: str, year: int = Query(ge=2000, le=2100), month: int = Query(ge=1, le=12),
                          user=Depends(current_user)):
    drv = await get_driver_or_404(did)
    settings = await get_settings()
    first = date(year, month, 1)
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1))
    txns = await db.transactions.find({"driver_id": did}, P).sort("submitted_at", 1).to_list(5000)
    by_date = {}
    for t in txns:
        by_date.setdefault(t["payment_date"], []).append(t)
    rs, today = rent_start(drv), today_ist()
    free = set(drv.get("rent_free_dates") or [])
    free_enabled = bool(settings.get("free_rent_enabled"))
    free_date_str = settings.get("free_rent_date") or today.isoformat()
    free_until = bool(settings.get("free_rent_until", True))
    free_reason = settings.get("free_rent_reason") or "No Rent Day"
    adj_dates = {a["date"] for a in drv.get("adjustments") or []}
    day_statuses = drv.get("day_statuses") or {}
    ym_prefix = f"{year:04d}-{month:02d}"
    week_offs_used = sum(1 for k, v in day_statuses.items() if k.startswith(ym_prefix) and v.get("type") == "week_off")

    joining_date_str = drv.get("joining_date")
    join_free = joining_is_free_day(drv)
    joining_dt = date.fromisoformat(joining_date_str) if joining_date_str else None
    rent_calc_start = max(date.fromisoformat(rs), joining_dt + timedelta(days=1)) if (join_free and joining_dt) else date.fromisoformat(rs)
    rent_calc_start_str = rent_calc_start.isoformat()

    days = []
    for i in range(last.day):
        d = first + timedelta(days=i)
        ds = d.isoformat()
        is_legacy = is_legacy_month_date(ds, settings)
        is_joining_free = False if is_legacy else bool(join_free and joining_date_str and ds == joining_date_str)
        day_txns = by_date.get(ds, [])
        active = [t for t in day_txns if t["status"] != "rejected"]
        approved = sum(t["amount"] for t in active if t["status"] == "approved")
        ds_info = day_statuses.get(ds)

        is_global_free = _is_date_in_free_rent(ds, settings)

        pt = drv.get("payment_type") or "rent"
        daily_rent = float(drv.get("daily_rent", 0.0) or 0.0) if pt == "rent" else 0.0

        if is_joining_free:
            # Joining date: NO rent charged only when rent_start_date > joining_date
            status = "joining" if not active else ("verified" if approved else "pending")
        elif any(t["status"] == "pending" for t in active):
            status = "pending"
        elif approved:
            status = "verified" if (pt == "salary" or is_legacy or approved >= daily_rent) else "partial"
        elif day_txns:
            status = "rejected"
        elif ds_info and ds_info.get("no_ride"):
            status = ds_info["type"]
        elif is_global_free:
            status = "rent_free"
        elif pt == "salary":
            status = "salary"
        else:
            status = "none"

        disabled, reason = False, None
        if is_global_free:
            reason = free_reason
        elif not is_legacy and ds < rs and not is_joining_free:
            disabled, reason = True, "Before rent start date"
        elif not is_legacy and d > today and not settings["allow_future_dates"] and not day_txns:
            disabled, reason = True, "Future date"
        days.append({
            "date": ds, "status": status, "disabled": disabled, "reason": reason,
            "is_joining": is_joining_free,
            "rent_free": is_joining_free or (ds in free) or is_global_free, "adjusted": ds in adj_dates,
            "day_status": ds_info,
            "amount": sum(t["amount"] for t in active) if active else (day_txns[-1]["amount"] if day_txns else 0),
            "txns": [{k: t.get(k) for k in ["id", "amount", "status", "utr", "method", "is_split", "submitted_by_name",
                                            "verified_by_name", "verified_at", "file_id", "razorpay_payment_id", "razorpay_order_id",
                                            "payment_type", "earnings", "remarks", "rejection_reason", "submitted_by",
                                            "vehicle_id", "vehicle_no", "platform_screenshots"]} for t in day_txns],
        })
    await enrich_driver(drv)
    return {"driver": {k: v for k, v in drv.items() if k != "adjustments"}, "settings": settings, "days": days,
            "rent_calc_start": rent_calc_start_str,
            "week_offs_used": week_offs_used, "week_off_limit": 3,
            "month_summary": summarize(drv, txns, first, last),
            "overall_summary": summarize(drv, txns, rent_calc_start, today)}


@api.post("/drivers/{did}/day-status")
async def mark_driver_day_status(did: str, body: DayStatusIn, user=Depends(require("staff", "accounts", "admin"))):
    try:
        d_obj = date.fromisoformat(body.date)
    except ValueError:
        raise HTTPException(400, "Invalid date format; expected YYYY-MM-DD")
    drv = await get_driver_or_404(did)
    settings = await get_settings()
    is_legacy = is_legacy_month_date(body.date, settings)
    if not is_legacy:
        if joining_is_free_day(drv) and body.date <= drv.get("joining_date"):
            raise HTTPException(400, "Joining date and earlier dates are rent-free")
        if body.date < rent_start(drv):
            raise HTTPException(400, "Date is before driver's rent start date")
        if d_obj > today_ist() and not settings["allow_future_dates"]:
            raise HTTPException(400, "Future dates are not enabled")
    day_statuses = drv.get("day_statuses") or {}
    if body.type == "week_off":
        ym_prefix = body.date[:7]
        used = sum(1 for k, v in day_statuses.items() if k.startswith(ym_prefix) and v.get("type") == "week_off" and k != body.date)
        if not is_legacy and used >= 3:
            raise HTTPException(400, "Week off limit reached: maximum 3 week off days are allowed per month.")
        no_ride = True
        reason_text = body.reason.strip() or "Week Off"
    elif body.type == "ev_issue":
        rep_given = body.replacement_given
        if rep_given is None:
            if is_legacy:
                rep_given = False
            else:
                raise HTTPException(400, "Please specify whether a replacement vehicle was given")
        if rep_given is False:
            no_ride = True
            reason_text = body.reason.strip() or "EV issue — no replacement vehicle given (did not ride)"
        else:
            no_ride = False
            reason_text = body.reason.strip() or "EV issue — replacement vehicle given"
    else:
        reason_text = body.reason.strip()
        if not is_legacy and len(reason_text) < 2:
            raise HTTPException(400, "Please enter a brief reason for the issue")
        reason_text = reason_text or "Other Issue"
        no_ride = True

    if no_ride:
        existing_txn = await db.transactions.find_one({"driver_id": did, "payment_date": body.date, "status": {"$ne": "rejected"}})
        if existing_txn:
            if is_legacy:
                await db.transactions.delete_many({"driver_id": did, "payment_date": body.date})
            else:
                raise HTTPException(400, "A payment is already recorded for this date")

    entry = {
        "type": body.type,
        "replacement_given": body.replacement_given if body.type != "ev_issue" else rep_given,
        "replacement_vehicle_id": body.replacement_vehicle_id,
        "reason": reason_text,
        "no_ride": no_ride,
        "marked_by": user["id"],
        "marked_by_name": user["name"],
        "marked_at": now_iso(),
    }
    if no_ride:
        await db.drivers.update_one({"id": did}, {"$set": {f"day_statuses.{body.date}": entry}, "$addToSet": {"rent_free_dates": body.date}})
    else:
        await db.drivers.update_one({"id": did}, {"$set": {f"day_statuses.{body.date}": entry}, "$pull": {"rent_free_dates": body.date}})

    await audit(user, f"Calendar day marked ({body.type})", "driver", did, None, f"{body.date} · {reason_text}", did)
    updated_statuses = {**day_statuses, body.date: entry}
    ym_prefix = body.date[:7]
    week_offs_used = sum(1 for k, v in updated_statuses.items() if k.startswith(ym_prefix) and v.get("type") == "week_off")
    return {"ok": True, "date": body.date, "day_status": entry, "week_offs_used": week_offs_used, "week_off_limit": 3}


@api.delete("/drivers/{did}/day-status/{ds}")
async def delete_driver_day_status(did: str, ds: str, user=Depends(require("staff", "accounts", "admin"))):
    try:
        date.fromisoformat(ds)
    except ValueError:
        raise HTTPException(400, "Invalid date format; expected YYYY-MM-DD")
    drv = await get_driver_or_404(did)
    existing = (drv.get("day_statuses") or {}).get(ds)
    if not existing:
        raise HTTPException(404, "No status marked for this date")
    upd = {"$unset": {f"day_statuses.{ds}": ""}}
    if existing.get("no_ride"):
        upd["$pull"] = {"rent_free_dates": ds}
    await db.drivers.update_one({"id": did}, upd)
    await audit(user, "Calendar day status removed", "driver", did, f"{ds} · {existing.get('type')}", None, did)
    return {"ok": True, "date": ds}


# ---------- monthly calendar excel export & bulk upload ----------
_METHOD_MAP = {"upi": "UPI", "bank transfer": "Bank Transfer", "bank": "Bank Transfer", "neft": "Bank Transfer", "imps": "Bank Transfer", "cash": "Cash", "razorpay": "Razorpay"}


def _utr_key(u: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (u or "").strip().upper())


async def find_duplicate_utr(utr: str, exclude_id: Optional[str] = None):
    k = _utr_key(utr)
    if not k:
        return None
    q: dict[str, Any] = {"status": {"$ne": "rejected"}}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    exact = await db.transactions.find_one({**q, "utr": utr.strip().upper()}, P)
    if exact:
        return exact
    rx = {"$regex": r"^\s*" + r"[\s\-]*".join(re.escape(ch) for ch in k) + r"\s*$", "$options": "i"}
    return await db.transactions.find_one({**q, "utr": rx}, P)


def _dup_utr_msg(utr: str, dup: dict) -> str:
    who = dup.get("driver_name") or "another driver"
    code = dup.get("driver_code") or ""
    city = dup.get("city") or "Unknown city"
    who_str = f"{who} ({code} · {city})" if code else f"{who} ({city})"
    return f"Duplicate UTR {utr} — already used in {dup['id']} by {who_str} on {dup.get('payment_date')}"


@api.get("/utr/check")
async def check_utr_unique(utr: str = "", exclude_id: Optional[str] = None, user=Depends(require("staff", "accounts", "admin"))):
    clean = (utr or "").strip().upper()
    k = _utr_key(clean)
    if len(k) < 6:
        return {"valid": False, "duplicate": False, "message": "UTR / transaction reference is required (min 6 alphanumeric characters)"}
    dup = await find_duplicate_utr(clean, exclude_id=exclude_id)
    if dup:
        return {"valid": False, "duplicate": True, "message": _dup_utr_msg(clean, dup)}
    return {"valid": True, "duplicate": False, "message": "UTR is available"}


async def _validate_calendar_sheet_rows(raw_rows: list[dict], default_driver_id: Optional[str] = None):
    settings = await get_settings()
    today = today_ist()
    all_drivers = await db.drivers.find({}, P).to_list(20000)
    drv_by_id = {d.get("id"): d for d in all_drivers}
    drv_by_code = {(d.get("driver_code") or "").strip().upper(): d for d in all_drivers if d.get("driver_code")}
    name_counts: dict[str, int] = {}
    for d in all_drivers:
        nk = (d.get("name") or "").strip().lower()
        if nk:
            name_counts[nk] = name_counts.get(nk, 0) + 1
    drv_by_name = {
        (d.get("name") or "").strip().lower(): d
        for d in all_drivers
        if (d.get("name") or "").strip() and name_counts.get((d.get("name") or "").strip().lower(), 0) == 1
    }
    all_vehicles = await db.vehicles.find({}, P).to_list(20000)
    veh_by_id = {(v.get("vehicle_id") or "").strip().upper(): v for v in all_vehicles if v.get("vehicle_id")}
    veh_by_rk = {v["reg_key"]: v for v in all_vehicles if v.get("reg_key")}

    active_txns = await db.transactions.find(
        {"status": {"$ne": "rejected"}},
        {"_id": 0, "id": 1, "driver_id": 1, "driver_name": 1, "driver_code": 1, "city": 1,
         "payment_date": 1, "utr": 1, "method": 1, "amount": 1, "status": 1},
    ).to_list(200000)
    active_by_drv_date: dict[tuple[str, str], list[dict]] = {}
    db_utrs: dict[str, dict] = {}
    for t in active_txns:
        active_by_drv_date.setdefault((t["driver_id"], t["payment_date"]), []).append(t)
        uk = _utr_key(t.get("utr"))
        if uk:
            db_utrs[uk] = t

    seen_utrs: dict[str, tuple[int, str, str]] = {}
    batch_pay_dates: set[tuple[str, str]] = set()
    batch_wo_counts: dict[tuple[str, str], int] = {}
    validated: list[dict] = []

    for idx, r in enumerate(raw_rows):
        row_num = int(r.get("row_num") or (idx + 1))
        ds_raw = str(r.get("date") or "").strip()
        ds = monthly_sheet.parse_cell_date(ds_raw)
        d_code = str(r.get("driver_code") or "").strip().upper()
        d_id_in = str(r.get("driver_id") or "").strip()
        d_name_in = str(r.get("driver_name") or "").strip()
        drv = (
            drv_by_id.get(d_id_in)
            or drv_by_code.get(d_code)
            or drv_by_id.get(d_code)
            or (drv_by_name.get(d_name_in.lower()) if d_name_in else None)
        )
        if not drv and default_driver_id and not d_code and not d_name_in:
            drv = drv_by_id.get(default_driver_id)

        act_raw = r.get("action") if r.get("action") is not None else r.get("action_raw")
        action = monthly_sheet.normalize_action(act_raw)
        utr = monthly_sheet._clean_utr_cell(r.get("utr"))
        meth_in = str(r.get("method") or "").strip()
        meth = _METHOD_MAP.get(meth_in.lower(), meth_in) if meth_in else ""
        veh_in = str(r.get("vehicle_id") or "").strip().upper()
        remarks = str(r.get("remarks") or "").strip()
        amt_raw = r.get("amount") if r.get("amount") is not None else r.get("amount_raw")

        base = {
            "row_num": row_num,
            "date": ds or ds_raw,
            "driver_id": drv.get("id") if drv else d_id_in,
            "driver_code": (drv.get("driver_code") if drv else d_code) or "",
            "driver_name": (drv.get("name") if drv else d_name_in) or "",
            "joining_date": (drv.get("joining_date") or "") if drv else str(r.get("joining_date") or ""),
            "daily_rent": float(drv.get("daily_rent") or 850) if drv else float(r.get("daily_rent") or 850),
            "city": drv.get("city", "") if drv else "",
            "action": action,
            "action_label": monthly_sheet.ACTION_LABELS.get(action, str(act_raw or "")),
            "amount": amt_raw,
            "utr": utr,
            "method": meth or "UPI",
            "vehicle_id": veh_in or (drv.get("current_vehicle_id") or "" if drv else ""),
            "remarks": remarks,
            "state": "error",
            "message": "",
        }

        if not action or action == "not_paid":
            if not action and drv and ds and utr and not active_by_drv_date.get((drv.get("id"), ds)):
                action = "paid"
                base["action"] = "paid"
                base["action_label"] = monthly_sheet.ACTION_LABELS["paid"]
            else:
                base["state"] = "skipped"
                base["message"] = "Marked Not Paid (no payment)" if action == "not_paid" else "No action selected"
                validated.append(base)
                continue

        if action not in monthly_sheet.ACTION_LABELS:
            base["message"] = f"Unknown action '{act_raw}'. Use Paid, Week Off, EV Issue (No Ride), EV Issue (Replacement Given), or Other Issue."
            validated.append(base)
            continue

        if not drv:
            base["message"] = f"Driver '{d_code or d_id_in}' not found"
            validated.append(base)
            continue
        if not ds:
            base["message"] = f"Invalid date '{ds_raw}'"
            validated.append(base)
            continue
        d_obj = date.fromisoformat(ds)
        is_legacy = is_legacy_month_date(ds, settings)
        if not is_legacy:
            if joining_is_free_day(drv) and ds == drv.get("joining_date"):
                base["state"] = "skipped"
                base["message"] = "Joining date is already rent-free"
                validated.append(base)
                continue
            if ds < rent_start(drv):
                base["message"] = "Date is before driver's rent start date"
                validated.append(base)
                continue
            if d_obj > today and not settings["allow_future_dates"]:
                base["message"] = "Future dates are not enabled"
                validated.append(base)
                continue

        existing_txns = active_by_drv_date.get((drv.get("id"), ds), [])
        existing_ds = (drv.get("day_statuses") or {}).get(ds)

        if action in ("paid", "ev_issue_replacement"):
            # Skip unchanged rows already present in DB
            if existing_txns:
                same_utr = utr and any((t.get("utr") or "").strip().upper() == utr for t in existing_txns)
                if same_utr:
                    base["state"] = "skipped"
                    base["message"] = "Already recorded in system"
                    validated.append(base)
                    continue
                if not settings["allow_multiple_per_date"]:
                    base["message"] = "A payment already exists for this date"
                    validated.append(base)
                    continue
            if (drv.get("id"), ds) in batch_pay_dates and not settings["allow_multiple_per_date"]:
                base["message"] = "Duplicate date for same driver in this upload"
                validated.append(base)
                continue

            try:
                amt = float(drv.get("daily_rent")) if (amt_raw is None or str(amt_raw).strip() == "") else float(amt_raw)
            except (TypeError, ValueError):
                base["message"] = f"Invalid amount '{amt_raw}'"
                validated.append(base)
                continue
            if amt <= 0:
                base["message"] = "Amount must be greater than 0"
                validated.append(base)
                continue
            base["amount"] = round(amt, 2)

            use_method = meth or "UPI"
            if use_method not in ("UPI", "Bank Transfer", "Cash", "Razorpay"):
                base["message"] = f"Invalid payment method '{meth_in}'. Use UPI, Bank Transfer, Cash, or Razorpay."
                validated.append(base)
                continue
            base["method"] = use_method

            utr_k = _utr_key(utr)
            if not is_legacy:
                if len(utr_k) < 6:
                    base["message"] = "UTR / Ref No. is required (min 6 alphanumeric characters)"
                    validated.append(base)
                    continue
                if utr_k in db_utrs:
                    base["message"] = _dup_utr_msg(utr, db_utrs[utr_k])
                    validated.append(base)
                    continue
                if utr_k in seen_utrs:
                    prev_r, prev_drv, prev_city = seen_utrs[utr_k]
                    base["message"] = f"Duplicate UTR {utr} — already entered in row {prev_r} ({prev_drv} · {prev_city})"
                    validated.append(base)
                    continue
                seen_utrs[utr_k] = (row_num, drv.get("driver_code") or drv.get("name"), drv.get("city") or "")

            veh_obj = veh_by_id.get(veh_in) or veh_by_rk.get(reg_key(veh_in)) if veh_in else veh_by_id.get((drv.get("current_vehicle_id") or "").upper())
            if not veh_obj and not is_legacy:
                base["message"] = f"Vehicle '{veh_in or 'none'}' not found — select a valid Vehicle ID"
                validated.append(base)
                continue
            base["vehicle_id"] = veh_obj["vehicle_id"] if veh_obj else None
            if action == "ev_issue_replacement" and not remarks:
                base["remarks"] = "EV Issue · Replacement vehicle given"

            batch_pay_dates.add((drv.get("id"), ds))
            base["state"] = "ready"
            base["message"] = f"Ready · ₹{int(round(amt)) if amt.is_integer() else amt} ({use_method})"
            validated.append(base)
            continue

        # Day-status actions (no_ride: week_off, ev_issue_no_ride, other_issue)
        target_type = "ev_issue" if action == "ev_issue_no_ride" else action
        if existing_ds and existing_ds.get("type") == target_type and existing_ds.get("no_ride"):
            base["state"] = "skipped"
            base["message"] = f"Already marked as {monthly_sheet.ACTION_LABELS[action]}"
            validated.append(base)
            continue
        if not is_legacy and (existing_txns or (drv.get("id"), ds) in batch_pay_dates):
            base["message"] = "A payment already exists for this date"
            validated.append(base)
            continue
        if action == "week_off":
            ym = ds[:7]
            db_wo = sum(
                1 for k, v in (drv.get("day_statuses") or {}).items()
                if k.startswith(ym) and v.get("type") == "week_off" and k != ds
            )
            cur_wo = db_wo + batch_wo_counts.get((drv.get("id"), ym), 0)
            if not is_legacy and cur_wo >= 3:
                base["message"] = f"Week off limit reached (max 3/month for {drv.get('driver_code') or drv['name']})"
                validated.append(base)
                continue
            batch_wo_counts[(drv.get("id"), ym)] = batch_wo_counts.get((drv.get("id"), ym), 0) + 1
            base["remarks"] = remarks or "Week Off"
        elif action == "ev_issue_no_ride":
            base["remarks"] = remarks or "EV issue — no replacement vehicle given (did not ride)"
        elif action == "other_issue":
            if not is_legacy and len(remarks) < 2:
                base["message"] = "Reason is required for Other Issue (min 2 chars)"
                validated.append(base)
                continue
            base["remarks"] = remarks or "Other Issue"

        base["amount"] = 0
        base["state"] = "ready"
        base["message"] = f"Ready · {monthly_sheet.ACTION_LABELS[action]} (₹0 rent)"
        validated.append(base)

    summary = {
        "total_rows": len(validated),
        "ready": sum(1 for r in validated if r["state"] == "ready"),
        "ready_payments": sum(1 for r in validated if r["state"] == "ready" and r["action"] in ("paid", "ev_issue_replacement")),
        "ready_week_offs": sum(1 for r in validated if r["state"] == "ready" and r["action"] == "week_off"),
        "ready_ev_issues": sum(1 for r in validated if r["state"] == "ready" and r["action"] == "ev_issue_no_ride"),
        "ready_other_issues": sum(1 for r in validated if r["state"] == "ready" and r["action"] == "other_issue"),
        "skipped": sum(1 for r in validated if r["state"] == "skipped"),
        "errors": sum(1 for r in validated if r["state"] == "error"),
    }
    return {"summary": summary, "rows": validated}


async def _load_calendar_sheet_context(scope: str, driver_id: Optional[str], city: Optional[str], year: int, month: int, date_from: Optional[str], date_to: Optional[str]):
    for dv in (date_from, date_to):
        if dv:
            try:
                date.fromisoformat(dv)
            except ValueError:
                raise HTTPException(400, "Invalid date filter; expected YYYY-MM-DD")

    if scope == "driver":
        if not driver_id:
            raise HTTPException(400, "driver_id is required when scope=driver")
        drivers = [await get_driver_or_404(driver_id)]
        label = f"{drivers[0].get('driver_code') or drivers[0]['id']} · {drivers[0]['name']}"
        fname_part = re.sub(r"[^A-Za-z0-9_-]+", "_", drivers[0].get("driver_code") or drivers[0]["id"])
    else:
        f: dict[str, Any] = {"status": "Active"}
        if city and city.lower() != "all":
            f["city"] = city_query_filter(city)
        drivers = await db.drivers.find(f, P).to_list(20000)
        if not drivers:
            raise HTTPException(404, f"No active drivers found for {city or 'selected filter'}")
        label = f"{city} Fleet" if city and city.lower() != "all" else "All Cities Fleet"
        fname_part = re.sub(r"[^A-Za-z0-9_-]+", "_", city if city and city.lower() != "all" else "all_cities")

    d_ids = [d.get("id") for d in drivers]
    ym_prefix = f"{year:04d}-{month:02d}"
    txns = await db.transactions.find(
        {"driver_id": {"$in": d_ids}, "payment_date": {"$regex": f"^{ym_prefix}"}},
        P,
    ).sort("submitted_at", 1).to_list(200000)
    by_dd: dict[tuple[str, str], list[dict]] = {}
    for t in txns:
        by_dd.setdefault((t["driver_id"], t["payment_date"]), []).append(t)
    settings = await get_settings()
    return drivers, by_dd, settings, label, fname_part, ym_prefix


@api.get("/calendar-sheet/export")
async def export_calendar_sheet(
    scope: Literal["driver", "city"] = "driver",
    driver_id: Optional[str] = None,
    city: Optional[str] = None,
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    group_by: Literal["date", "driver", "joining_date"] = "date",
    only_unpaid: bool = False,
    status_filter: Literal["all", "not_paid", "paid", "issues"] = "all",
    user=Depends(require("staff", "accounts", "admin")),
):
    drivers, by_dd, settings, label, fname_part, ym_prefix = await _load_calendar_sheet_context(
        scope, driver_id, city, year, month, date_from, date_to
    )
    vf: dict[str, Any] = {"status": {"$ne": "Inactive"}}
    if scope == "driver" and drivers and drivers[0].get("city"):
        vf["city"] = city_query_filter(drivers[0]["city"])
    elif scope == "city" and city and city.lower() != "all":
        vf["city"] = city_query_filter(city)
    vehicles = await db.vehicles.find(vf, P).to_list(20000)

    title = f"MyVolt Monthly Rent Sheet — {label} ({ym_prefix})"
    xlsx_bytes = monthly_sheet.build_monthly_workbook(
        title=title,
        drivers=drivers,
        txns_by_driver_date=by_dd,
        year=year,
        month=month,
        today_dt=today_ist(),
        allow_future=bool(settings.get("allow_future_dates")),
        rent_start_fn=rent_start,
        expected_between_fn=expected_between,
        summarize_fn=summarize,
        date_from=date_from,
        date_to=date_to,
        group_by=group_by,
        only_unpaid=only_unpaid,
        status_filter=status_filter,
        vehicles=vehicles,
    )
    await audit(user, "Monthly rent sheet exported", "report", fname_part, None, title)
    fname = f"myvolt_rent_{fname_part}_{ym_prefix}.xlsx".lower()
    return Response(
        xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@api.get("/calendar-sheet/preview-rows")
async def preview_calendar_sheet_rows(
    scope: Literal["driver", "city"] = "driver",
    driver_id: Optional[str] = None,
    city: Optional[str] = None,
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    group_by: Literal["date", "driver", "joining_date"] = "date",
    only_unpaid: bool = False,
    status_filter: Literal["all", "not_paid", "paid", "issues"] = "all",
    user=Depends(require("staff", "accounts", "admin")),
):
    drivers, by_dd, settings, label, _, ym_prefix = await _load_calendar_sheet_context(
        scope, driver_id, city, year, month, date_from, date_to
    )
    first = date(year, month, 1)
    last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    d_start = max(first, date.fromisoformat(date_from)) if date_from else first
    d_end = min(last, date.fromisoformat(date_to)) if date_to else last
    if d_end < d_start:
        d_start, d_end = first, last

    today_dt = today_ist()
    allow_future = bool(settings.get("allow_future_dates"))
    date_list = [d_start + timedelta(days=i) for i in range((d_end - d_start).days + 1)]
    sorted_drivers, pairs = monthly_sheet.build_driver_date_pairs(drivers, date_list, group_by, rent_start)

    out_rows = []
    r_num = 1
    for d_obj, drv in pairs:
        ds = d_obj.isoformat()
        day_txns = by_dd.get((drv.get("id"), ds), [])
        st_label, act_v, amt_v, utr_v, meth_v, veh_v, rem_v = monthly_sheet._day_status_snapshot(
            drv, ds, d_obj, day_txns, today_dt, allow_future, rent_start
        )
        if not monthly_sheet.matches_status_filter(st_label, status_filter, only_unpaid):
            continue
        act_code = monthly_sheet.normalize_action(act_v)
        already = st_label not in ("Not Paid", "Partial", "Rejected")
        out_rows.append({
            "row_num": r_num,
            "date": ds,
            "driver_id": drv.get("id"),
            "driver_code": drv.get("driver_code") or drv.get("id"),
            "driver_name": drv.get("name") or "",
            "joining_date": drv.get("joining_date") or "",
            "city": drv.get("city") or "",
            "daily_rent": float(drv.get("daily_rent") or 0),
            "current_status": st_label,
            "action": act_code,
            "action_label": act_v,
            "amount": amt_v if amt_v is not None else "",
            "utr": utr_v,
            "method": meth_v or "UPI",
            "vehicle_id": veh_v,
            "remarks": rem_v,
            "state": "skipped",
            "message": st_label if already else "Select action or enter UTR",
        })
        r_num += 1

    summary = {
        "total_rows": len(out_rows),
        "ready": 0,
        "ready_payments": 0,
        "ready_week_offs": 0,
        "ready_ev_issues": 0,
        "ready_other_issues": 0,
        "skipped": len(out_rows),
        "errors": 0,
    }
    return {"label": f"{label} ({ym_prefix})", "summary": summary, "rows": out_rows}


@api.post("/calendar-sheet/parse")
async def parse_calendar_sheet(
    file: UploadFile = File(...),
    driver_id: Optional[str] = Form(None),
    user=Depends(require("staff", "accounts", "admin")),
):
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if ext not in ("xlsx", "xlsm", "csv"):
        raise HTTPException(400, "Please upload an Excel (.xlsx / .xlsm) or CSV file")
    data = await file.read()
    if not data or len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "File must be under 20 MB")
    try:
        raw_rows = monthly_sheet.extract_sheet_rows(data, file.filename or "sheet.xlsx")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"Could not read Excel file: {e}")

    res = await _validate_calendar_sheet_rows(raw_rows, default_driver_id=driver_id)
    return {"filename": file.filename, **res}


@api.post("/calendar-sheet/validate")
async def validate_calendar_sheet(body: CalendarSheetCommitIn, user=Depends(require("staff", "accounts", "admin"))):
    return await _validate_calendar_sheet_rows(body.rows)


@api.post("/calendar-sheet/commit")
async def commit_calendar_sheet(body: CalendarSheetCommitIn, user=Depends(require("staff", "accounts", "admin"))):
    checked = await _validate_calendar_sheet_rows(body.rows)
    err_count = checked["summary"]["errors"]
    if err_count > 0:
        raise HTTPException(400, f"Fix or remove {err_count} error row(s) before applying (e.g. duplicate or missing UTR).")
    drivers_map = {d.get("id"): d for d in await db.drivers.find({}, P).to_list(20000)}
    vehicles_map = {v.get("vehicle_id"): v for v in await db.vehicles.find({}, P).to_list(20000)}

    payments_created = 0
    week_offs_marked = 0
    ev_issues_marked = 0
    other_issues_marked = 0
    errors: list[str] = []
    txn_count = await db.transactions.count_documents({})

    settings = await get_settings()
    for r in checked["rows"]:
        if r["state"] == "error":
            errors.append(f"Row {r['row_num']} ({r['date']} · {r['driver_code']}): {r['message']}")
            continue
        if r["state"] != "ready":
            continue

        drv = drivers_map.get(r["driver_id"])
        if not drv:
            continue
        act = r["action"]
        ds = r["date"]
        is_legacy = is_legacy_month_date(ds, settings)

        if act in ("paid", "ev_issue_replacement"):
            veh = vehicles_map.get(r["vehicle_id"]) if r.get("vehicle_id") else None
            if not veh and not is_legacy:
                errors.append(f"Row {r['row_num']}: Vehicle {r['vehicle_id']} not found")
                continue
            utr_store = r["utr"]
            txn_count += 1
            ts_now = now_iso()
            txn = {
                "id": f"TXN-{100001 + txn_count + uuid.uuid4().int % 1000}",
                "driver_id": drv.get("id"),
                "driver_name": drv.get("name"),
                "driver_code": drv.get("driver_code"),
                "vehicle_id": veh["vehicle_id"] if veh else None,
                "vehicle_no": veh["reg_no"] if veh else (drv.get("vehicle_no") or ""),
                "city": drv.get("city"),
                "payment_date": ds,
                "amount": float(r["amount"]),
                "utr": utr_store,
                "method": r["method"],
                "file_id": None,
                "remarks": r["remarks"] or ("EV Issue · Replacement vehicle given" if act == "ev_issue_replacement" else ("Historical entry (Oct/Nov)" if is_legacy else "Bulk Excel upload")),
                "is_split": False,
                "status": "pending",
                "source": "monthly_excel",
                "submitted_by": user["id"],
                "submitted_by_name": user["name"],
                "submitted_at": ts_now,
                "verified_by": user["id"] if is_legacy else None,
                "verified_by_name": user["name"] if is_legacy else None,
                "verified_at": ts_now if is_legacy else None,
                "rejection_reason": None,
                "rejection_history": [],
                "corrections": [],
                "version": 1,
            }
            if is_legacy:
                await db.drivers.update_one({"id": drv.get("id")}, {"$unset": {f"day_statuses.{ds}": ""}, "$pull": {"rent_free_dates": ds}})
            while await db.transactions.find_one({"id": txn["id"]}):
                txn["id"] = f"TXN-{uuid.uuid4().hex[:6].upper()}"
            await db.transactions.insert_one(txn)
            await audit(
                user,
                "Transaction submitted (Excel)",
                "transaction",
                txn["id"],
                None,
                f"{inr(txn['amount'])} · UTR {utr_store or '—'} · {r['method']} · {veh['vehicle_id'] if veh else 'No vehicle'}",
                drv.get("id"),
            )
            payments_created += 1
            if act == "ev_issue_replacement":
                entry = {
                    "type": "ev_issue",
                    "replacement_given": True,
                    "replacement_vehicle_id": veh["vehicle_id"] if veh else None,
                    "reason": txn["remarks"],
                    "no_ride": False,
                    "marked_by": user["id"],
                    "marked_by_name": user["name"],
                    "marked_at": ts_now,
                }
                await db.drivers.update_one({"id": drv.get("id")}, {"$set": {f"day_statuses.{ds}": entry}, "$pull": {"rent_free_dates": ds}})
                ev_issues_marked += 1
        else:
            if is_legacy:
                await db.transactions.delete_many({"driver_id": drv.get("id"), "payment_date": ds})
            st_type = "ev_issue" if act == "ev_issue_no_ride" else act
            entry = {
                "type": st_type,
                "replacement_given": False if st_type == "ev_issue" else None,
                "replacement_vehicle_id": None,
                "reason": r["remarks"],
                "no_ride": True,
                "marked_by": user["id"],
                "marked_by_name": user["name"],
                "marked_at": now_iso(),
            }
            await db.drivers.update_one(
                {"id": drv.get("id")},
                {"$set": {f"day_statuses.{ds}": entry}, "$addToSet": {"rent_free_dates": ds}},
            )
            await audit(user, f"Calendar day marked ({st_type}, Excel)", "driver", drv.get("id"), None, f"{ds} · {r['remarks']}", drv.get("id"))
            if st_type == "week_off":
                week_offs_marked += 1
            elif st_type == "ev_issue":
                ev_issues_marked += 1
            else:
                other_issues_marked += 1

    return {
        "ok": True,
        "payments_created": payments_created,
        "week_offs_marked": week_offs_marked,
        "ev_issues_marked": ev_issues_marked,
        "other_issues_marked": other_issues_marked,
        "skipped": checked["summary"]["skipped"],
        "errors": errors,
    }


# ---------- files ----------
ALLOWED = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


@api.post("/upload")
async def upload(file: UploadFile = File(...), user=Depends(require("staff", "accounts", "admin"))):
    ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else ""
    if ext not in ALLOWED:
        raise HTTPException(400, "Only JPG, JPEG, PNG or WEBP images are allowed")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Screenshot must be under 10 MB")
    path = f"{APP_NAME}/screenshots/{user['id']}/{uuid.uuid4()}.{ext}"
    try:
        res = await asyncio.to_thread(storage.put_object, path, data, ALLOWED[ext])
    except Exception as e:
        logger.error("upload failed: %s", e)
        raise HTTPException(502, "Screenshot upload failed, please try again")
    fid = str(uuid.uuid4())
    await db.files.insert_one({"id": fid, "storage_path": res["path"], "content_type": ALLOWED[ext],
                               "original_filename": file.filename, "size": len(data), "uploaded_by": user["id"],
                               "is_deleted": False, "created_at": now_iso()})
    return {"file_id": fid, "filename": file.filename}


@api.get("/files/{fid}")
async def get_file(fid: str, user=Depends(current_user)):
    rec = await db.files.find_one({"id": fid, "is_deleted": False}, P)
    if not rec:
        raise HTTPException(404, "File not found")
    try:
        data, _ = await asyncio.to_thread(storage.get_object, rec["storage_path"])
    except Exception:
        raise HTTPException(404, "File content not found on disk")
    return Response(content=data, media_type=rec.get("content_type") or "image/jpeg",
                    headers={"Content-Disposition": 'inline; filename="%s"' % ((rec.get("original_filename") or "screenshot").encode("ascii", "ignore").decode().replace('"', '') or "screenshot")})


@api.get("/public/files/{fid}")
async def get_public_file(fid: str):
    rec = await db.files.find_one({"id": fid, "is_deleted": False}, P)
    if not rec:
        raise HTTPException(404, "File not found")
    settings = await get_settings()
    if not (bool(rec.get("is_public")) or settings.get("free_rent_image_fid") == fid):
        raise HTTPException(404, "File not found")
    try:
        data, _ = await asyncio.to_thread(storage.get_object, rec["storage_path"])
    except Exception:
        raise HTTPException(404, "File content not found on disk")
    return Response(
        content=data,
        media_type=rec.get("content_type") or "image/jpeg",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Access-Control-Allow-Origin": "*",
            "Content-Disposition": 'inline; filename="%s"' % ((rec.get("original_filename") or "image").encode("ascii", "ignore").decode().replace('"', '') or "image")
        }
    )


# ---------- payment screenshot scan (offline OCR: checks it is a payment receipt + reads the UTR) ----------
import tempfile
import threading as _threading

_PAY_OCR_ENGINE = None
_PAY_OCR_LOCK = _threading.Lock()

# label groups in priority order: the bank-side reference (UTR / UPI Ref) is preferred over app-side IDs
_PAY_LABELS = [
    r"UTR(?:\s*(?:No|Number))?",
    r"UPI\s*(?:Ref(?:erence)?(?:\s*(?:No|ID|Number))?|transaction\s*ID)",
    r"Ref(?:erence)?\s*(?:No|ID|Number)",
    r"(?:Transaction|Txn)\s*(?:ID|No|Number)",
    r"Payment\s*(?:ID|No|Number)",
]
_PAY_VAL = r"([A-Za-z0-9][A-Za-z0-9\-]{7,39})"
# words that normally appear on a payment receipt; a real receipt matches several of them
_PAY_WORDS = [
    r"paid", r"payment", r"success(?:ful(?:ly)?)?", r"completed", r"transaction", r"\btxn\b", r"\bUPI\b", r"\bUTR\b",
    r"\bref(?:erence)?\b", r"debited", r"credited", r"transferred", r"\bsent\b", r"beneficiary", r"\bbank\b",
    r"google\s*pay|gpay|phonepe|paytm|bhim|amazon\s*pay|\bcred\b", r"\bfrom\b", r"\bto\b",
    r"செலுத்த", r"பரிவர்த்தனை", r"வங்கி", r"வெற்றி", r"भुगतान", r"सफल", r"लेन-?देन",
    r"\b(?:pvt|private|ltd|limited)\b", r"\b\d{1,2}:\d{2}\s*(?:am|pm)\b",
]


def _read_payment_text(lines):
    """Text logic: do the OCR lines look like a payment receipt, and what is the UTR / transaction ref?"""
    text = "\n".join(lines)
    parts = []                                                # rejoin ids split across lines (digit-only lines)
    for ln in lines:
        t = (ln or "").strip()
        if parts and re.fullmatch(r"\d+", t) and re.fullmatch(r"\d+", parts[-1]):
            parts[-1] += t
        else:
            parts.append(t)
    joined = "\n".join(parts)
    txn = None
    for g in _PAY_LABELS:                                     # 1) value written after a known label
        for m in re.finditer(g + r"\.?\s*[:#\-]?\s*\n?\s*" + _PAY_VAL, text, re.I):
            if re.search(r"\d{4,}", m.group(1)) or len(m.group(1)) >= 10:
                txn = m.group(1)
                break
        if txn:
            break
    if not txn:                                               # 2) standalone 12-digit UPI ref, 3) PhonePe-style id
        m = re.search(r"(?<!\d)(\d{12})(?!\d)", text) or re.search(r"(?<!\d)(\d{12})(?!\d)", joined) or re.search(r"\b(T\d{15,25})\b", joined)
        txn = m.group(1) if m else None
    hits = sum(1 for w in _PAY_WORDS if re.search(w, text, re.I))
    has_amount = bool(re.search(r"(?:₹|Rs\.?|INR|\?)\s*\d", text, re.I)) or any(
        re.fullmatch(r"\s*[^\w\s]?\s*\d{1,3}(?:,\d{2,3})*(?:\.\d{1,2})?\s*", ln) for ln in lines)
    is_payment = bool((txn and (hits >= 2 or (has_amount and hits >= 1))) or (has_amount and hits >= 3))
    return {"is_payment": is_payment, "utr": txn.upper() if (is_payment and txn) else None}


def _scan_payment_screenshot_sync(data, ext):
    global _PAY_OCR_ENGINE
    # 1. Native macOS Vision OCR via importer
    try:
        pages = importer._run_vision_ocr("image", data, "." + ext)
        tokens = []
        for p in pages:
            tokens.extend(p.get("tokens") or [])
        if tokens:
            tokens_sorted = sorted(tokens, key=lambda t: (t.get("bbox", [0, 0])[1], t.get("bbox", [0, 0])[0]))
            lines = [t["text"] for t in tokens_sorted if t.get("text")]
            if lines:
                return _read_payment_text(lines)
    except Exception as e:
        logger.debug("Native Vision OCR failed: %s", e)

    # 2. RapidOCR fallback
    fd, tmp = tempfile.mkstemp(suffix="." + ext)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        with _PAY_OCR_LOCK:                                   # one scan at a time; the model loads once, on first use
            if _PAY_OCR_ENGINE is None:
                import importlib
                rapid_mod = importlib.import_module("rapidocr_onnxruntime")
                _PAY_OCR_ENGINE = getattr(rapid_mod, "RapidOCR")()
            res, _ = _PAY_OCR_ENGINE(tmp)
        lines = [r[1] for r in sorted(res or [], key=lambda r: r[0][0][1])]      # top-to-bottom
        return _read_payment_text(lines)
    except Exception as e:
        logger.debug("RapidOCR failed: %s", e)
    finally:
        with suppress(OSError):
            os.remove(tmp)
    return {"is_payment": False, "utr": None}


class ScanIn(BaseModel):
    file_id: str


@api.post("/upload/scan")
async def scan_uploaded_screenshot(body: ScanIn, user=Depends(require("staff", "accounts", "admin"))):
    rec = await db.files.find_one({"id": body.file_id, "is_deleted": False}, P)
    if not rec:
        raise HTTPException(400, "Screenshot not found, please upload again")
    ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(rec.get("content_type"), "jpg")
    try:
        data, _ = await asyncio.to_thread(storage.get_object, rec["storage_path"])
        res = await asyncio.wait_for(asyncio.to_thread(_scan_payment_screenshot_sync, data, ext), timeout=90)
    except Exception as e:                                    # scanner missing / crashed: never block the payment form
        logger.warning("Payment screenshot scan failed: %s", e)
        return {"scanned": False, "is_payment": None, "utr": None}
    return {"scanned": True, **res}


# ---------- transactions ----------
async def get_txn_or_404(tid):
    t = await db.transactions.find_one({"id": tid}, P)
    if not t:
        raise HTTPException(404, "Transaction not found")
    return t


async def validate_payment(method, utr, file_id, exclude_id=None):
    utr = (utr or "").strip().upper()
    utr_k = _utr_key(utr)
    if len(utr_k) < 6:
        raise HTTPException(400, "UTR / transaction reference is required (min 6 alphanumeric characters)")
    dup = await find_duplicate_utr(utr, exclude_id=exclude_id)
    if dup:
        raise HTTPException(409, _dup_utr_msg(utr, dup))
    if file_id and not await db.files.find_one({"id": file_id, "is_deleted": False}):
        raise HTTPException(400, "Screenshot not found, please upload again")
    return utr


@api.post("/transactions")
async def create_txn(body: TxnIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(body.driver_id)
    settings = await get_settings()
    try:
        pd = date.fromisoformat(body.payment_date)
    except ValueError:
        raise HTTPException(400, "Invalid payment date")
    is_legacy = is_legacy_month_date(body.payment_date, settings)
    if not is_legacy:
        if joining_is_free_day(drv) and body.payment_date <= drv.get("joining_date"):
            raise HTTPException(400, "Joining date is rent-free — rent starts on the rent start date")
        if body.payment_date < rent_start(drv):
            raise HTTPException(400, "Payment date is before the driver's rent start date")
        if pd > today_ist() and not settings["allow_future_dates"]:
            raise HTTPException(400, "Future dates are not enabled")
    ds_info = (drv.get("day_statuses") or {}).get(body.payment_date)
    if ds_info and ds_info.get("no_ride"):
        if is_legacy:
            await db.drivers.update_one({"id": drv.get("id")}, {"$unset": {f"day_statuses.{body.payment_date}": ""}, "$pull": {"rent_free_dates": body.payment_date}})
        else:
            raise HTTPException(400, f"This date is marked as {ds_info.get('type')} (No Ride). Remove that day status first before recording a payment.")
    existing = await db.transactions.find({"driver_id": drv.get("id"), "payment_date": body.payment_date}, P).to_list(50)
    active = [t for t in existing if t["status"] != "rejected"]
    if active and not body.is_split and not settings["allow_multiple_per_date"]:
        raise HTTPException(409, "A payment already exists for this driver and date. Mark it as a split payment to add another.")
    if not active and existing and not body.is_split:
        raise HTTPException(409, "A rejected payment exists for this date. Use 'Correct & Resubmit' instead.")
    if is_legacy:
        utr = (body.utr or "").strip().upper()
        if body.file_id and not await db.files.find_one({"id": body.file_id, "is_deleted": False}):
            raise HTTPException(400, "Screenshot not found, please upload again")
    else:
        utr = await validate_payment(body.method, body.utr, body.file_id)

    target_vid = body.vehicle_id or (drv.get("current_vehicle_id") if is_legacy else None)
    veh = None
    if target_vid:
        veh = await db.vehicles.find_one({"vehicle_id": target_vid}, P)
        if not veh and not is_legacy:
            raise HTTPException(400, f"Vehicle {target_vid} not found")
    elif not is_legacy:
        raise HTTPException(400, "Select the Vehicle ID used for this payment")

    ptype, due = body.payment_type, None
    if ptype != "rent":
        if not is_legacy and (not body.earnings or body.earnings <= 0):
            raise HTTPException(400, "Enter today's earnings" if ptype == "commission" else "Enter today's total collection")
        if body.earnings and body.earnings > 0:
            due = round(body.earnings * (0.5 if ptype == "commission" else 1.0), 2)
    count = await db.transactions.count_documents({})
    ts_now = now_iso()
    txn = {
        "id": f"TXN-{100001 + count + uuid.uuid4().int % 1000}", "driver_id": drv.get("id"), "driver_name": drv.get("name"),
        "driver_code": drv.get("driver_code"),
        "vehicle_id": veh["vehicle_id"] if veh else None,
        "vehicle_no": veh["reg_no"] if veh else (drv.get("vehicle_no") or ""),
        "city": drv.get("city"), "payment_date": body.payment_date,
        "amount": body.amount, "utr": utr, "method": body.method, "file_id": body.file_id,
        "remarks": body.remarks.strip() or ("Historical entry (Oct/Nov)" if is_legacy else ""),
        "is_split": body.is_split, "status": "pending",
        "payment_type": ptype, "earnings": body.earnings if (ptype != "rent" and body.earnings) else None, "due_amount": due,
        "submitted_by": user["id"], "submitted_by_name": user["name"], "submitted_at": ts_now,
        "verified_by": user["id"] if is_legacy else None,
        "verified_by_name": user["name"] if is_legacy else None,
        "verified_at": ts_now if is_legacy else None,
        "rejection_reason": None,
        "rejection_history": [], "corrections": [], "version": 1,
    }
    while await db.transactions.find_one({"id": txn["id"]}):
        txn["id"] = f"TXN-{uuid.uuid4().hex[:6].upper()}"
    await db.transactions.insert_one(txn)
    if due is not None:
        await db.drivers.update_one({"id": drv.get("id")}, {"$set": {f"day_expected.{body.payment_date}": due}})
    await audit(user, "Transaction submitted", "transaction", txn["id"], None,
                f"{inr(body.amount)} · UTR {utr or '—'} · {body.method} · {veh['vehicle_id'] if veh else 'No vehicle'}{' · split' if body.is_split else ''}", drv.get("id"))
    txn.pop("_id", None)
    return txn


@api.get("/transactions")
async def list_txns(status: Optional[str] = None, driver_id: Optional[str] = None, q: str = "",
                    driver_name: str = "", vehicle: str = "", utr: str = "", payment_date: str = "",
                    city: str = "", staff_id: str = "", date_from: str = "", date_to: str = "", month: str = "", summary: bool = False,
                    page: Optional[int] = Query(None, ge=1), page_size: int = Query(25, ge=1, le=200),
                    sort: str = "submitted_at", dir: str = "desc", format: str = "json", user=Depends(current_user)):
    f = {}
    if status and status != "all":
        f["status"] = status
    if driver_id:
        f["driver_id"] = driver_id
    for field, val in [("utr", utr)]:
        if val.strip():
            f[field] = {"$regex": re.escape(val.strip()), "$options": "i"}
    if city and city != "all":
        cq = city_query_filter(city)
        if isinstance(cq, dict):
            f["city"] = cq
        else:
            f["city"] = {"$regex": re.escape(city.strip()), "$options": "i"}
    ands = []
    if driver_name.strip():
        nrx = {"$regex": re.escape(driver_name.strip()), "$options": "i"}
        ands.append({"$or": [{"driver_name": nrx}, {"driver_code": nrx}, {"driver_id": nrx}]})
    if vehicle.strip():
        vrx = {"$regex": re.escape(vehicle.strip()), "$options": "i"}
        ands.append({"$or": [{"vehicle_no": vrx}, {"vehicle_id": vrx}]})
    if payment_date:
        f["payment_date"] = payment_date
    elif month:
        f["payment_date"] = {"$regex": "^" + re.escape(month.strip())}
    elif date_from or date_to:
        f["payment_date"] = {k: v for k, v in [("$gte", date_from), ("$lte", date_to)] if v}
    if staff_id and staff_id != "all":
        f["submitted_by"] = staff_id
    if q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        ands.append({"$or": [{"driver_name": rx}, {"driver_id": rx}, {"driver_code": rx}, {"vehicle_no": rx},
                             {"vehicle_id": rx}, {"utr": rx}, {"id": rx}]})
    if ands:
        f["$and"] = ands
    if summary:
        f.pop("status", None)
        out = {k: {"count": 0, "amount": 0} for k in ("pending", "approved", "rejected")}
        try:
            async for g in db.transactions.aggregate([{"$match": f}, {"$group": {"_id": "$status", "count": {"$sum": 1}, "amount": {"$sum": "$amount"}}}]):
                if g["_id"] in out:
                    out[g["_id"]] = {"count": g["count"], "amount": g["amount"]}
            return out
        except Exception:
            pass
        async for t in db.transactions.find(f, {"_id": 0, "status": 1, "amount": 1}):
            st = t.get("status")
            if st in out:
                out[st]["count"] += 1
                out[st]["amount"] += t.get("amount", 0)
        return out
    sort_key = sort if sort in {"submitted_at", "payment_date", "amount", "driver_name", "status", "verified_at"} else "submitted_at"
    cur = db.transactions.find(f, P).sort([(sort_key, 1 if dir == "asc" else -1), ("id", -1)])
    if format == "xlsx":
        cols, rows = txn_rows(await cur.to_list(50000), [("rejection_reason", "Rejection Reason")])
        return await xlsx_response("ledger", "Payment Ledger", cols, rows, user)
    if page:
        total = await db.transactions.count_documents(f)
        return {"items": await cur.skip((page - 1) * page_size).limit(page_size).to_list(page_size), "total": total}
    return await cur.to_list(1000)


@api.get("/transactions/{tid}")
async def get_txn(tid: str, user=Depends(current_user)):
    t = await get_txn_or_404(tid)
    t["driver"] = await db.drivers.find_one({"id": t["driver_id"]}, {"_id": 0, "adjustments": 0})
    t["vehicle"] = await db.vehicles.find_one({"vehicle_id": t["vehicle_id"]}, P) if t.get("vehicle_id") else None
    t["audit"] = await db.audit_logs.find({"entity_id": tid}, P).sort("ts", -1).to_list(200)
    return t


@api.post("/transactions/{tid}/approve")
async def approve_txn(tid: str, user=Depends(require("accounts", "admin"))):
    t = await get_txn_or_404(tid)
    if t["status"] != "pending":
        raise HTTPException(400, f"Only pending payments can be approved (current: {t['status']})")
    if user["id"] == t["submitted_by"]:
        raise HTTPException(403, "You cannot approve a payment you entered yourself")
    if user["id"] == t.get("amount_modified_by"):
        raise HTTPException(403, "You cannot approve a payment where you changed the payment amount")
    if len(_utr_key(t.get("utr"))) < 6:
        raise HTTPException(400, "Cannot approve: valid UTR / transaction reference (min 6 alphanumeric characters) is required")
    dup = await find_duplicate_utr(t["utr"], exclude_id=tid)
    if dup and not (t.get("group_id") and isinstance(dup, dict) and dup.get("group_id") == t["group_id"]):
        raise HTTPException(409, _dup_utr_msg(t["utr"], dup))
    upd = {"status": "approved", "verified_by": user["id"], "verified_by_name": user["name"], "verified_at": now_iso()}
    if not await db.transactions.find_one_and_update({"id": tid, "status": "pending"}, {"$set": upd}):
        raise HTTPException(409, "This payment was already processed by someone else")
    await audit(user, "Transaction approved", "transaction", tid, "pending", "approved", t["driver_id"])
    if t.get("group_id"):
        await db.transactions.update_many({"group_id": t["group_id"], "status": "pending", "id": {"$ne": tid}}, {"$set": upd})
    return await get_txn(tid, user)


@api.post("/transactions/{tid}/reject")
async def reject_txn(tid: str, body: RejectIn, user=Depends(require("accounts", "admin"))):
    t = await get_txn_or_404(tid)
    if t["status"] != "pending":
        raise HTTPException(400, f"Only pending payments can be rejected (current: {t['status']})")
    if user["id"] == t["submitted_by"]:
        raise HTTPException(403, "You cannot reject a payment you entered yourself")
    reason = body.remarks.strip()
    upd = {"status": "rejected", "verified_by": user["id"], "verified_by_name": user["name"],
           "verified_at": now_iso(), "rejection_reason": reason}
    done = await db.transactions.find_one_and_update({"id": tid, "status": "pending"}, {"$set": upd, "$push": {"rejection_history": {
        "reason": reason, "by": user["name"], "at": upd["verified_at"], "amount": t["amount"], "utr": t["utr"]}}})
    if not done:
        raise HTTPException(409, "This payment was already processed by someone else")
    if t.get("payment_type") in ("commission", "salary"):
        still = await db.transactions.find_one({"driver_id": t["driver_id"], "payment_date": t["payment_date"], "id": {"$ne": tid},
                                                "status": {"$ne": "rejected"}, "payment_type": {"$in": ["commission", "salary"]}})
        if not still:
            await db.drivers.update_one({"id": t["driver_id"]}, {"$unset": {f"day_expected.{t['payment_date']}": ""}})
    await audit(user, "Transaction rejected", "transaction", tid, "pending", f"rejected: {reason}", t["driver_id"])
    if t.get("group_id"):
        await db.transactions.update_many({"group_id": t["group_id"], "status": "pending", "id": {"$ne": tid}},
            {"$set": upd, "$push": {"rejection_history": {"reason": reason, "by": user["name"], "at": upd["verified_at"], "amount": t["amount"], "utr": t["utr"]}}})
    pd = date.fromisoformat(t["payment_date"]).strftime("%d %b %Y")
    await db.notifications.insert_one({
        "id": str(uuid.uuid4()), "user_id": t["submitted_by"], "txn_id": tid, "driver_id": t["driver_id"],
        "payment_date": t["payment_date"], "read": False, "created_at": now_iso(),
        "message": f"Payment rejected for {t['driver_name']} ({pd}): {reason}"})
    return await get_txn(tid, user)


async def apply_edit(t, body: TxnEdit, user, label):
    settings = await get_settings()
    eff_date = body.payment_date or t.get("payment_date") or ""
    is_legacy = is_legacy_month_date(eff_date, settings)
    if is_legacy and not (body.utr or "").strip():
        utr = ""
        if (body.file_id or t.get("file_id")) and not await db.files.find_one({"id": body.file_id or t.get("file_id"), "is_deleted": False}):
            raise HTTPException(400, "Screenshot not found, please upload again")
    else:
        utr = await validate_payment(body.method, body.utr, body.file_id or t.get("file_id"), exclude_id=t["id"])
    changes = {}
    if body.amount != t["amount"]:
        changes["amount"] = body.amount
        await audit(user, f"Amount changed{label}", "transaction", t["id"], inr(t["amount"]), inr(body.amount), t["driver_id"])
    if utr != t["utr"]:
        changes["utr"] = utr
        await audit(user, f"UTR changed{label}", "transaction", t["id"], t["utr"], utr, t["driver_id"])
    if body.method != t["method"]:
        changes["method"] = body.method
        await audit(user, f"Payment method changed{label}", "transaction", t["id"], t["method"], body.method, t["driver_id"])
    if body.file_id and body.file_id != t.get("file_id"):
        changes["file_id"] = body.file_id
        await audit(user, f"Screenshot replaced{label}", "transaction", t["id"], t.get("file_id"), body.file_id, t["driver_id"])
    if body.remarks.strip() != (t.get("remarks") or ""):
        changes["remarks"] = body.remarks.strip()
    if body.vehicle_id and body.vehicle_id != t.get("vehicle_id"):
        veh = await db.vehicles.find_one({"vehicle_id": body.vehicle_id}, P)
        if not veh:
            raise HTTPException(400, f"Vehicle {body.vehicle_id} not found")
        changes.update({"vehicle_id": veh["vehicle_id"], "vehicle_no": veh["reg_no"]})
        await audit(user, f"Vehicle ID changed{label}", "transaction", t["id"],
                    f"{t.get('vehicle_id') or 'not recorded'} ({t.get('vehicle_no')})", f"{veh['vehicle_id']} ({veh['reg_no']})", t["driver_id"])
    if body.payment_date and body.payment_date != t.get("payment_date"):
        try:
            pd = date.fromisoformat(body.payment_date)
        except ValueError:
            raise HTTPException(400, "Invalid payment date")
        drv = await get_driver_or_404(t["driver_id"])
        if not is_legacy:
            if joining_is_free_day(drv) and body.payment_date <= drv.get("joining_date"):
                raise HTTPException(400, "Joining date is rent-free — rent starts on the rent start date")
            if body.payment_date < rent_start(drv):
                raise HTTPException(400, "Payment date is before the driver's rent start date")
            if pd > today_ist() and not settings["allow_future_dates"]:
                raise HTTPException(400, "Future dates are not enabled")
        ds_info = (drv.get("day_statuses") or {}).get(body.payment_date)
        if ds_info and ds_info.get("no_ride"):
            if is_legacy:
                await db.drivers.update_one({"id": drv.get("id")}, {"$unset": {f"day_statuses.{body.payment_date}": ""}, "$pull": {"rent_free_dates": body.payment_date}})
            else:
                raise HTTPException(400, f"Target date is marked as {ds_info.get('type')} (No Ride). Remove that day status first.")
        if not t.get("is_split") and not settings["allow_multiple_per_date"]:
            other = await db.transactions.find_one({
                "driver_id": t["driver_id"],
                "payment_date": body.payment_date,
                "id": {"$ne": t["id"]},
                "status": {"$ne": "rejected"},
            })
            if other:
                raise HTTPException(409, "A payment already exists for this driver on the target date")
        changes["payment_date"] = body.payment_date
        await audit(user, f"Payment date changed{label}", "transaction", t["id"], t.get("payment_date"), body.payment_date, t["driver_id"])
    if body.payment_type and body.payment_type != (t.get("payment_type") or "rent"):
        changes["payment_type"] = body.payment_type
        await audit(user, f"Payment type changed{label}", "transaction", t["id"], t.get("payment_type") or "rent", body.payment_type, t["driver_id"])
    eff_ptype = body.payment_type or t.get("payment_type") or "rent"
    if eff_ptype == "rent":
        if t.get("earnings") is not None or t.get("due_amount") is not None:
            changes["earnings"] = None
            changes["due_amount"] = None
    elif body.earnings is not None and body.earnings != t.get("earnings"):
        changes["earnings"] = body.earnings
        due = round(body.earnings * (0.5 if eff_ptype == "commission" else 1.0), 2)
        changes["due_amount"] = due
        eff_date = changes.get("payment_date") or t["payment_date"]
        await db.drivers.update_one({"id": t["driver_id"]}, {"$set": {f"day_expected.{eff_date}": due}})
        await audit(user, f"Earnings changed{label}", "transaction", t["id"], t.get("earnings"), body.earnings, t["driver_id"])
    return changes


@api.put("/transactions/{tid}/resubmit")
async def resubmit_txn(tid: str, body: TxnEdit, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    if t["status"] != "rejected":
        raise HTTPException(400, "Only rejected payments can be corrected and resubmitted")
    if user["role"] == "staff" and t["submitted_by"] != user["id"]:
        raise HTTPException(403, "Only the staff member who entered this payment can resubmit it")
    changes = await apply_edit(t, body, user, "")
    changes.update({"status": "pending", "verified_by": None, "verified_by_name": None, "verified_at": None,
                    "version": t.get("version", 1) + 1, "resubmitted_at": now_iso(), "last_modified_by": user["id"]})
    if "amount" in changes:
        changes["amount_modified_by"] = user["id"]
    await db.transactions.update_one({"id": tid}, {"$set": changes})
    await audit(user, "Transaction resubmitted", "transaction", tid, "rejected", "pending", t["driver_id"])
    return await get_txn(tid, user)


@api.put("/transactions/{tid}/edit")
async def edit_txn(tid: str, body: TxnEdit, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    changes = await apply_edit(t, body, user, " (edit)")
    if not changes:
        return await get_txn(tid, user)
    fields = list(changes.keys())
    changes.update({"version": t.get("version", 1) + 1, "edited_by": user["id"],
                    "edited_by_name": user["name"], "edited_at": now_iso()})
    await db.transactions.update_one({"id": tid}, {"$set": changes, "$push": {"corrections": {
        "reason": body.reason.strip() or f"Edited by {user['role']}", "by": user["name"], "at": now_iso(), "fields": fields}}})
    await audit(user, "Transaction edited", "transaction", tid, ", ".join(fields), t["status"], t["driver_id"])
    return await get_txn(tid, user)


@api.delete("/transactions/{tid}")
async def delete_txn(tid: str, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    amt = t.get("amount", 0)
    driver_id = t.get("driver_id")
    await db.transactions.delete_one({"id": tid})
    await db.notifications.delete_many({"txn_id": tid})
    if t.get("app_payment_id"):
        await db.driver_payment_orders.update_one(
            {"id": t["app_payment_id"]},
            {"$set": {"status": "cancelled", "deleted_at": now_iso()}}
        )
    await audit(user, "Transaction deleted", "transaction", tid, str(amt),
                f"Deleted collection record by {user['role']} ({user['name']})", driver_id)
    return {"ok": True, "message": "Collection report deleted successfully", "id": tid}


@api.put("/transactions/{tid}/utr")
async def update_txn_utr(tid: str, body: UtrUpdateIn, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    new_utr = (body.utr or "").strip().upper()
    if len(_utr_key(new_utr)) < 6:
        raise HTTPException(400, "Valid UTR / transaction reference is required (min 6 alphanumeric characters)")
    if new_utr != (t.get("utr") or "").strip().upper():
        dup = await find_duplicate_utr(new_utr, exclude_id=tid)
        if dup:
            raise HTTPException(409, _dup_utr_msg(new_utr, dup))
        old_utr = t.get("utr")
        reason_str = (body.reason or "").strip() or "UTR updated by Accounts"
        update_fields = {
            "utr": new_utr,
            "utr_updated_by": user["id"],
            "utr_updated_by_name": user["name"],
            "utr_updated_at": now_iso(),
            "utr_only_update": True,
        }
        update_op = {
            "$set": update_fields,
            "$push": {
                "corrections": {
                    "reason": reason_str,
                    "by": user["name"],
                    "at": now_iso(),
                    "prev_utr": old_utr,
                    "new_utr": new_utr
                }
            }
        }
        if t.get("last_modified_by") == user["id"] and not any("prev_amount" in c for c in (t.get("corrections") or [])):
            update_op["$unset"] = {"last_modified_by": ""}

        await db.transactions.update_one({"id": tid}, update_op)
        await audit(user, "UTR updated", "transaction", tid, old_utr, new_utr, t["driver_id"])
    return await get_txn(tid, user)


@api.put("/transactions/{tid}/correct")
async def correct_txn(tid: str, body: TxnEdit, user=Depends(require("accounts", "admin"))):
    t = await get_txn_or_404(tid)
    if len(body.reason.strip()) < 5:
        raise HTTPException(400, "A correction reason is required (min 5 characters)")
    if t["status"] == "rejected":
        raise HTTPException(400, "Use resubmit for rejected payments")
    changes = await apply_edit(t, body, user, " (admin correction)")
    if not changes:
        raise HTTPException(400, "No changes to correct")
    prev_status = t["status"]
    changes.update({"status": "pending", "verified_by": None, "verified_by_name": None, "verified_at": None,
                    "version": t.get("version", 1) + 1, "last_modified_by": user["id"]})
    if "amount" in changes:
        changes["amount_modified_by"] = user["id"]
    await db.transactions.update_one({"id": tid}, {"$set": changes, "$push": {"corrections": {
        "reason": body.reason.strip(), "by": user["name"], "at": now_iso(), "prev_status": prev_status,
        "prev_amount": t["amount"], "prev_utr": t["utr"]}}})
    await audit(user, "Correction authorised", "transaction", tid, prev_status,
                f"pending re-verification · reason: {body.reason.strip()}", t["driver_id"])
    return await get_txn(tid, user)


@api.get("/accounts/summary")
async def accounts_summary(user=Depends(current_user)):
    start = ist_day_start_utc(today_ist())
    pending = await db.transactions.find({"status": "pending"}, {"_id": 0, "amount": 1, "source": 1}).to_list(10000)
    approved_total = await db.transactions.count_documents({"status": "approved"})
    rejected_total = await db.transactions.count_documents({"status": "rejected"})
    return {
        "pending_count": len(pending),
        "pending_amount": sum(float(t.get("amount") or 0) for t in pending),
        "driver_app_pending": sum(1 for t in pending if t.get("source") in ("driver_app", "driver_reject_proof")),
        "approved_today": await db.transactions.count_documents({"status": "approved", "verified_at": {"$gte": start}}),
        "rejected_today": await db.transactions.count_documents({"status": "rejected", "verified_at": {"$gte": start}}),
        "approved_total": approved_total,
        "rejected_total": rejected_total,
        "all_total": len(pending) + approved_total + rejected_total,
    }


@api.get("/payments/recent-app")
async def recent_app_payments(limit: int = Query(20, ge=1, le=100), user=Depends(current_user)):
    q = {"$or": [{"source": {"$in": ["driver_app", "driver_reject_proof"]}}, {"method": "Razorpay"}]}
    items = await db.transactions.find(q, P).sort("submitted_at", DESCENDING).to_list(limit)
    today_str = today_ist().isoformat()
    start = ist_day_start_utc(today_ist())
    today_txns = await db.transactions.find(
        {**q, "status": {"$in": ["approved", "pending"]}, "$or": [{"payment_date": today_str}, {"submitted_at": {"$gte": start}}]},
        {"_id": 0, "amount": 1},
    ).to_list(5000)
    return {
        "items": items,
        "today_count": len(today_txns),
        "today_amount": round(sum(float(t.get("amount") or 0) for t in today_txns), 2),
    }


# ---------- notifications ----------
@api.get("/notifications")
async def notifications(user=Depends(current_user)):
    items = await db.notifications.find({"user_id": user["id"]}, P).sort("created_at", -1).to_list(50)
    # Hide notifications whose linked payment was deleted (prevents "Transaction not found" clicks)
    linked = [n["txn_id"] for n in items if n.get("txn_id")]
    if linked:
        alive = {t["id"] for t in await db.transactions.find({"id": {"$in": linked}}, {"_id": 0, "id": 1}).to_list(len(linked))}
        stale = [n["id"] for n in items if n.get("txn_id") and n["txn_id"] not in alive]
        if stale:
            await db.notifications.delete_many({"id": {"$in": stale}})
            items = [n for n in items if n["id"] not in stale]
    return {"items": items, "unread": sum(1 for n in items if not n["read"])}


@api.post("/notifications/{nid}/read")
async def read_notification(nid: str, user=Depends(current_user)):
    await db.notifications.update_one({"id": nid, "user_id": user["id"]}, {"$set": {"read": True}})
    return {"ok": True}


@api.post("/notifications/read-all")
async def read_all(user=Depends(current_user)):
    await db.notifications.update_many({"user_id": user["id"]}, {"$set": {"read": True}})
    return {"ok": True}


# ---------- audit ----------
@api.get("/audit-logs")
async def audit_logs(q: str = "", action: str = "", user=Depends(require("admin"))):
    f = {}
    if action:
        f["action"] = action
    if q.strip():
        rx = {"$regex": re.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"user_name": rx}, {"entity_id": rx}, {"prev": rx}, {"new": rx}, {"driver_id": rx}]
    return await db.audit_logs.find(f, P).sort("ts", -1).to_list(500)


# ---------- reports ----------
def fmt_ts(s):
    return datetime.fromisoformat(s).astimezone(IST).strftime("%d %b %Y %H:%M") if s else ""


TXN_COLS = [("id", "Txn ID"), ("payment_date", "Payment Date"), ("driver_code", "Driver ID"), ("driver_name", "Driver"),
            ("vehicle_id", "Vehicle ID"), ("vehicle_no", "Vehicle Reg. No."), ("city", "City"), ("amount", "Amount (₹)"), ("utr", "UTR"),
            ("method", "Method"), ("submitted_by_name", "Entered By"), ("submitted_at", "Submitted At"),
            ("status", "Status"), ("verified_by_name", "Verified By"), ("verified_at", "Verified At")]


def cell(t, k):
    if k.endswith("_at"):
        return fmt_ts(t.get(k))
    if k == "vehicle_id":
        return t.get(k) or "Vehicle ID not recorded"
    return t.get(k)


def txn_rows(txns, extra=()):
    cols = TXN_COLS + list(extra)
    rows = [[cell(t, k) for k, _ in cols] for t in txns]
    return [c[1] for c in cols], rows


async def build_report(kind, report_date, driver_id, date_from, date_to, city=""):
    rng = {k: v for k, v in [("$gte", date_from), ("$lte", date_to)] if v}
    base = {"payment_date": rng} if rng else {}
    if city and city != "all":
        base["city"] = city_query_filter(city)
    sort = [("payment_date", -1), ("submitted_at", -1)]
    if kind == "daily":
        d = report_date or today_ist().isoformat()
        txns = await db.transactions.find({**base, "payment_date": d}, P).sort("submitted_at", 1).to_list(5000)
        return f"Daily Rent Collection – {d}", *txn_rows(txns)
    if kind in ("pending", "verified", "rejected"):
        st = {"verified": "approved"}.get(kind, kind)
        txns = await db.transactions.find({**base, "status": st}, P).sort(sort).to_list(10000)
        title = {"pending": "Pending Accounts Verification", "verified": "Verified Payments", "rejected": "Rejected Payments"}[kind]
        extra = [("rejection_reason", "Rejection Reason")] if kind == "rejected" else []
        return title, *txn_rows(txns, extra)
    if kind == "driver_history":
        if not driver_id:
            raise HTTPException(400, "Select a driver")
        drv = await get_driver_or_404(driver_id)
        txns = await db.transactions.find({**base, "driver_id": driver_id}, P).sort(sort).to_list(10000)
        return f"Driver Payment History – {drv['name']} ({drv.get('driver_code')})", *txn_rows(txns, [("rejection_reason", "Rejection Reason")])
    if kind == "staff_performance":
        settings = await get_settings()
        txns = await db.transactions.find(base, P).to_list(20000)
        staff = await db.users.find({"role": {"$in": ["staff", "admin"]}}, P).to_list(500)
        rows = []
        for s in staff:
            mine = [t for t in txns if t["submitted_by"] == s["id"]]
            if not mine and s["role"] == "admin":
                continue
            delayed = sum(1 for t in mine if (datetime.fromisoformat(t["submitted_at"]).astimezone(IST).date()
                                              - date.fromisoformat(t["payment_date"])).days > settings["delayed_days"])
            rows.append([s["name"], len(mine), sum(t["amount"] for t in mine),
                         sum(1 for t in mine if t["status"] == "pending"),
                         sum(1 for t in mine if t["status"] == "approved"),
                         sum(1 for t in mine if t["status"] == "rejected"), delayed])
        return "Staff Performance", ["Staff", "Transactions Entered", "Total Amount (₹)", "Pending Verification",
                                     "Approved", "Rejected", f"Delayed (> {settings['delayed_days']} day)"], rows
    raise HTTPException(404, "Unknown report")


@api.get("/reports/{kind}")
async def report(kind: str, date: str = Query("", alias="date"), driver_id: str = "", date_from: str = "",
                 date_to: str = "", city: str = "", format: str = "json", user=Depends(require("accounts", "admin"))):
    title, cols, rows = await build_report(kind, date, driver_id, date_from, date_to, city)
    if format != "xlsx":
        return {"title": title, "columns": cols, "rows": rows}
    return await xlsx_response(kind, title, cols, rows, user)


async def xlsx_response(kind, title, cols, rows, user):
    wb = Workbook()
    ws = wb.active
    ws.title = kind[:30]
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([f"Generated {datetime.now(IST).strftime('%d %b %Y %H:%M')} IST by {user['name']}"])
    ws.append([])
    ws.append(cols)
    for c in ws[4]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="DC2626")
    for r in rows:
        ws.append(r)
    for col in ws.columns:
        ws.column_dimensions[col[3].column_letter].width = max(12, min(40, max(len(str(c.value or "")) for c in col[3:]) + 2))
    buf = io.BytesIO()
    wb.save(buf)
    await audit(user, "Report exported", "report", kind, None, title)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="myvolt_{kind}_{today_ist().isoformat()}.xlsx"'})


# ---------- dashboards ----------
def day_row(drv, txns, d: date, settings: Optional[dict] = None):
    ds = d.isoformat()
    ptype = drv.get("payment_type") or "rent"
    is_active = drv.get("status") == "Active"
    rs = rent_start(drv)
    if joining_is_free_day(drv) and drv.get("joining_date"):
        join_next = (date.fromisoformat(drv.get("joining_date")) + timedelta(days=1)).isoformat()
        started = ds >= max(rs, join_next)
    else:
        started = ds >= rs
    global_free = _is_date_in_free_rent(ds, settings) if settings else False
    free = global_free or (ds in (drv.get("rent_free_dates") or []))
    eligible = is_active and started and not free
    adj = sum(a["amount"] for a in drv.get("adjustments") or [] if a["date"] == ds)
    expected = max(float(drv.get("daily_rent") or 0) - adj, 0.0) if (eligible and ptype == "rent") else 0.0
    act = [t for t in txns if t["status"] != "rejected"]
    verified = sum(float(t["amount"]) for t in act if t["status"] == "approved")
    if not is_active:
        st = "inactive"
    elif not started:
        st = "not_started"
    elif free:
        ds_info = (drv.get("day_statuses") or {}).get(ds)
        st = ds_info["type"] if (ds_info and ds_info.get("no_ride")) else "rent_free"
    elif any(t["status"] == "pending" for t in act):
        st = "pending"
    elif verified:
        st = "verified" if (ptype in ("commission", "salary") or verified >= expected) else "partial"
    else:
        st = "rejected" if txns else "unpaid"
    latest_act = act[-1] if act else (txns[-1] if txns else {})
    return {
        "id": drv.get("id"),
        "name": drv.get("name"),
        "driver_code": drv.get("driver_code"),
        "mobile": drv.get("mobile"),
        "city": drv.get("city"),
        "current_vehicle_id": drv.get("current_vehicle_id"),
        "vehicle_no": drv.get("vehicle_no"),
        "payment_type": ptype,
        "commission_pct": float(drv.get("commission_pct") or 50.0) if ptype == "commission" else None,
        "salary": float(drv.get("salary") or 0.0) if ptype == "salary" else None,
        "daily_rent": float(drv.get("daily_rent") or 0.0),
        "driver_status": drv.get("status"),
        "eligible": eligible,
        "expected": expected,
        "submitted": sum(float(t["amount"]) for t in act),
        "verified": verified,
        "outstanding": max(expected - verified, 0.0),
        "status": st,
        "utr": latest_act.get("utr") or "",
        "method": latest_act.get("method") or "",
        "file_id": latest_act.get("file_id"),
        "latest_txn_id": latest_act.get("id"),
        "staff": latest_act.get("submitted_by_name"),
        "staff_id": latest_act.get("submitted_by"),
        "txn_count": len(txns),
    }


def driver_filter(q):
    if not q.strip():
        return {}
    rx = {"$regex": re.escape(q.strip()), "$options": "i"}
    compact = re.sub(r"[^A-Za-z0-9]", "", q)
    ors = [{"name": rx}, {"mobile": rx}, {"vehicle_no": rx}, {"id": rx}, {"driver_code": rx}, {"current_vehicle_id": rx}, {"city": rx}]
    if compact:
        ors.append({"vehicle_no": {"$regex": r"\s*".join(compact), "$options": "i"}})
    return {"$or": ors}


BOARD_COLS = [("name", "Driver"), ("driver_code", "Driver ID"), ("mobile", "Mobile"), ("city", "City"),
              ("current_vehicle_id", "Vehicle ID"), ("vehicle_no", "Reg. No."), ("payment_type", "Plan"),
              ("daily_rent", "Daily Rent (₹)"), ("expected", "Expected (₹)"), ("submitted", "Submitted (₹)"),
              ("verified", "Verified (₹)"), ("outstanding", "Outstanding (₹)"), ("status", "Status"), ("staff", "Staff")]


@api.get("/board")
async def board(day: str = Query("", alias="date"), q: str = "", city: str = "", status: str = "", staff_id: str = "",
                payment_type: str = "", active: str = "all", sort: str = "name", dir: str = "asc",
                page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=500), format: str = "json",
                user=Depends(current_user)):
    try:
        d = date.fromisoformat(day) if day else today_ist()
    except ValueError:
        raise HTTPException(400, "Invalid date")
    f = driver_filter(q)
    if city and city != "all":
        f["city"] = city_query_filter(city)
    if active == "active":
        f["status"] = "Active"
    elif active == "inactive":
        f["status"] = {"$ne": "Active"}
    drivers = await db.drivers.find(f, P).to_list(20000)
    settings = await get_settings()
    by = {}
    async for t in db.transactions.find({"payment_date": d.isoformat()}, P).sort("submitted_at", 1):
        by.setdefault(t["driver_id"], []).append(t)
    rows = [day_row(x, by.get(x.get("id") or str(x.get("_id")), []), d, settings) for x in drivers]
    el = [r for r in rows if r["eligible"]]
    cnt = lambda s: sum(1 for r in rows if r["status"] == s)
    exp, ver = sum(r["expected"] for r in el), sum(r["verified"] for r in el)

    rental_rows = [r for r in rows if r["payment_type"] == "rent"]
    comm_rows = [r for r in rows if r["payment_type"] == "commission"]
    sal_rows = [r for r in rows if r["payment_type"] == "salary"]
    pend_statuses = ("unpaid", "partial", "pending", "rejected")

    kpis = {
        "total_drivers": len(rows),
        "eligible": len(el),
        "paid": cnt("verified"),
        "partial": cnt("partial"),
        "unpaid": cnt("unpaid"),
        "pending": cnt("pending"),
        "rejected": cnt("rejected"),
        "week_off": cnt("week_off"),
        "ev_issue": cnt("ev_issue"),
        "other_issue": cnt("other_issue"),
        "issues_total": cnt("week_off") + cnt("ev_issue") + cnt("other_issue"),
        "expected": exp,
        "verified": ver,
        "submitted": sum(r["submitted"] for r in rows),
        "outstanding": sum(r["outstanding"] for r in el),
        "rental_total": len(rental_rows),
        "rental_paid": sum(1 for r in rental_rows if r["status"] == "verified"),
        "rental_pending": sum(1 for r in rental_rows if r["eligible"] and r["status"] in pend_statuses),
        "rental_outstanding": sum(r["outstanding"] for r in rental_rows if r["eligible"]),
        "commission_total": len(comm_rows),
        "commission_paid": sum(1 for r in comm_rows if r["status"] == "verified"),
        "commission_pending": sum(1 for r in comm_rows if r["eligible"] and r["status"] in ("unpaid", "pending", "rejected")),
        "salary_total": len(sal_rows),
        "salary_paid": sum(1 for r in sal_rows if r["status"] == "verified"),
        "salary_pending": sum(1 for r in sal_rows if r["eligible"] and r["status"] in ("unpaid", "pending", "rejected")),
    }
    if payment_type and payment_type != "all":
        rows = [r for r in rows if r["payment_type"] == payment_type]
    if status and status != "all":
        if status == "issues":
            rows = [r for r in rows if r["status"] in ("week_off", "ev_issue", "other_issue")]
        elif status == "pending_all":
            rows = [r for r in rows if r["status"] in pend_statuses]
        else:
            rows = [r for r in rows if r["status"] == status]
    if staff_id and staff_id != "all":
        rows = [r for r in rows if r["staff_id"] == staff_id]
    if sort in {k for k, _ in BOARD_COLS}:
        rows.sort(key=lambda r: (r.get(sort) is None, str(r.get(sort)).lower() if isinstance(r.get(sort), str) else (r.get(sort) or 0)),
                  reverse=dir == "desc")
    if format == "xlsx":
        return await xlsx_response("all_drivers", f"All Drivers – {d.isoformat()}", [c for _, c in BOARD_COLS],
                                   [[r.get(k) for k, _ in BOARD_COLS] for r in rows], user)
    return {"date": d.isoformat(), "kpis": kpis, "total": len(rows), "page": page, "page_size": page_size,
            "rows": rows[(page - 1) * page_size: page * page_size]}


@api.get("/overview/fleet")
async def overview_fleet(date: Optional[str] = None, user=Depends(current_user)):
    day = date or today_ist().isoformat()
    try:
        d0 = type(today_ist()).fromisoformat(day)
    except ValueError:
        raise HTTPException(400, "Invalid date format; expected YYYY-MM-DD")
    drivers = await db.drivers.find({"status": "Active"}, {"_id": 0, "id": 1, "city": 1, "status": 1, "daily_rent": 1,
        "rent_start_date": 1, "joining_date": 1, "rent_free_dates": 1, "adjustments": 1, "day_expected": 1, "current_vehicle_id": 1}).to_list(20000)
    vehicles = await db.vehicles.find({}, {"_id": 0, "vehicle_id": 1, "city": 1, "rental_status": 1}).to_list(20000)
    approved_amt = {}
    has_pending = set()
    for t in await db.transactions.find({"payment_date": day}, {"_id": 0, "driver_id": 1, "status": 1, "amount": 1}).to_list(100000):
        did = t.get("driver_id")
        if not did:
            continue
        if t.get("status") == "approved":
            approved_amt[did] = approved_amt.get(did, 0.0) + float(t.get("amount") or 0)
        elif t.get("status") == "pending":
            has_pending.add(did)
    assigned = {d["current_vehicle_id"] for d in drivers if d.get("current_vehicle_id")}
    cities = {}
    def C(n):
        n = normalize_city_name(n)
        return cities.setdefault(n, {"city": n, "vehicles": 0, "rented": 0, "available": 0, "drivers": 0, "paid": 0,
            "pending": 0, "unpaid": 0, "drivers_without_vehicle": 0, "vehicles_without_driver": 0})
    for v in vehicles:
        c = C(v.get("city")); c["vehicles"] += 1
        on = v.get("vehicle_id") in assigned or v.get("rental_status") == "rented"
        c["rented" if on else "available"] += 1
        if v.get("vehicle_id") not in assigned: c["vehicles_without_driver"] += 1
    for d in drivers:
        c = C(d.get("city")); c["drivers"] += 1
        if not d.get("current_vehicle_id"): c["drivers_without_vehicle"] += 1
        exp = expected_between(d, d0, d0)
        if exp > 0:
            if approved_amt.get(d.get("id"), 0.0) >= exp - 0.01:
                c["paid"] += 1
            elif d.get("id") in has_pending:
                c["pending"] += 1
            else:
                c["unpaid"] += 1
    rows = sorted(cities.values(), key=lambda x: x["city"])
    tot = {k: sum(r[k] for r in rows) for k in rows[0] if k != "city"} if rows else {}
    return {"date": day, "totals": tot, "cities": rows}


@api.get("/overview")
async def overview(days: int = Query(14, ge=7, le=60), user=Depends(current_user)):
    today = today_ist()
    start, month_start = today - timedelta(days=days - 1), today.replace(day=1)
    first = min(start, month_start).isoformat()
    DRV_PROJ = {"_id": 0, "id": 1, "name": 1, "city": 1, "status": 1, "daily_rent": 1,
                "rent_start_date": 1, "joining_date": 1, "rent_free_dates": 1, "adjustments": 1, "day_expected": 1, "current_vehicle_id": 1}
    drivers = await db.drivers.find({"status": "Active"}, DRV_PROJ).to_list(20000)
    txns = await db.transactions.find({"payment_date": {"$gte": first, "$lte": today.isoformat()}},
                                      {"_id": 0, "driver_id": 1, "city": 1, "payment_date": 1, "amount": 1, "status": 1}).to_list(200000)
    by = {}
    for t in txns:
        by.setdefault(t["payment_date"], []).append(t)
    sums = lambda ts, s: sum(t["amount"] for t in ts if t["status"] == s)
    series = []
    for i in range(days):
        dd = start + timedelta(days=i)
        ts = by.get(dd.isoformat(), [])
        series.append({"date": dd.isoformat(), "expected": sum(expected_between(x, dd, dd) for x in drivers),
                       "verified": sums(ts, "approved"), "pending": sums(ts, "pending")})
    mts = [t for t in txns if t["payment_date"] >= month_start.isoformat()]
    m_exp = sum(expected_between(x, month_start, today) for x in drivers)
    m_ver = sums(mts, "approved")

    all_vehicles = await db.vehicles.find({}, {"_id": 0, "vehicle_id": 1, "city": 1, "status": 1, "rental_status": 1}).to_list(20000)
    assigned_vids = {d["current_vehicle_id"] for d in drivers if d.get("current_vehicle_id")}
    drv_city_by_id = {d.get("id"): d.get("city") for d in drivers if d.get("city")}
    city_map = {}

    def _c(c):
        name = c or "Other"
        if name not in city_map:
            city_map[name] = {
                "city": name,
                "active_drivers": 0,
                "vehicles_total": 0,
                "vehicles_rented": 0,
                "vehicles_available": 0,
                "expected": 0.0,
                "verified": 0.0,
            }
        return city_map[name]

    for d in drivers:
        entry = _c(d.get("city"))
        entry["active_drivers"] += 1
        entry["expected"] += expected_between(d, month_start, today)
    for v in all_vehicles:
        entry = _c(v.get("city"))
        entry["vehicles_total"] += 1
        if v.get("status") == "Active":
            if v.get("vehicle_id") in assigned_vids or v.get("rental_status") == "rented":
                entry["vehicles_rented"] += 1
            else:
                entry["vehicles_available"] += 1
    for t in mts:
        if t["status"] == "approved":
            c = drv_city_by_id.get(t.get("driver_id")) or t.get("city") or "Other"
            _c(c)["verified"] += t["amount"]

    by_city = sorted(city_map.values(), key=lambda x: x["city"])
    return {"series": series, "month": {"expected": m_exp, "verified": m_ver, "pending": sums(mts, "pending"),
                                         "outstanding": max(m_exp - m_ver, 0.0)},
            "counts": {"active_drivers": len(drivers), "vehicles": len(all_vehicles),
                       "vehicles_active": sum(1 for v in all_vehicles if v.get("status") == "Active"),
                       "pending_txns": await db.transactions.count_documents({"status": "pending"})},
            "by_city": by_city}
# ================== DRIVER APP (direct mobile login) ==================
# Drivers created in MyVolt (db.drivers, matched by 10-digit mobile) log into
# the driver app directly with their registered 10-digit mobile number.
# Driver tokens carry type "driver_access" and a driver id (R39-DRV-...),
# so they never open admin APIs.
from fastapi import Request as _Request

DRIVER_TOKEN_DAYS = 365


def _driver_mobile(raw):
    m = importer.clean_mobile(raw or "")
    return m[-10:] if len(m) >= 10 else m


async def _driver_lockout(key):
    rec = await db.login_attempts.find_one({"identifier": key}, P)
    if rec and rec.get("count", 0) >= 5 and (rec.get("locked_until") or "") > now_iso():
        raise HTTPException(429, "Too many failed attempts. Please try again in a few minutes.")


def _driver_token(drv):
    return jwt.encode({"sub": drv.get("id"), "mobile": drv.get("mobile", ""), "role": "driver", "type": "driver_access",
                       "exp": datetime.now(timezone.utc) + timedelta(days=DRIVER_TOKEN_DAYS)}, JWT_SECRET, algorithm=JWT_ALG)


async def current_app_driver(request: _Request):
    token = request.cookies.get("driver_access_token")
    auth = request.headers.get("Authorization", "")
    if not token and auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(401, "Not authenticated")
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except Exception:
        raise HTTPException(401, "Session expired. Please log in again.")
    if payload.get("type") != "driver_access":
        raise HTTPException(401, "Invalid token type")
    drv = await db.drivers.find_one({"id": payload.get("sub")}, P)
    if not drv:
        raise HTTPException(401, "Driver not found")
    if drv.get("status") == "Inactive":
        raise HTTPException(403, "Your account is inactive. Please contact Route39.")
    return drv


class DriverMobileLogin(BaseModel):
    phone: str


@api.post("/driver/auth/login")
async def driver_login(body: DriverMobileLogin, response: Response):
    mob = _driver_mobile(body.phone)
    if len(mob) != 10:
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    key = "driver:" + mob
    await _driver_lockout(key)
    drv = await db.drivers.find_one({"mobile": mob}, P)
    if not drv:
        await db.login_attempts.update_one(
            {"identifier": key},
            {"$inc": {"count": 1}, "$set": {"locked_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}},
            upsert=True)
        raise HTTPException(401, "Mobile number not registered. Please contact Route39 Admin.")
    if drv.get("status") == "Inactive":
        raise HTTPException(403, "Your account is inactive. Please contact Route39.")
    await db.login_attempts.delete_one({"identifier": key})
    token = _driver_token(drv)
    response.set_cookie("driver_access_token", token, httponly=True, secure=True, samesite="none",
                        max_age=DRIVER_TOKEN_DAYS * 86400, path="/")
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"last_app_login": now_iso()}})
    return {"token": token, "driver": {"id": drv.get("id"), "name": drv.get("name"), "phone": drv.get("mobile"),
                                       "driver_code": drv.get("driver_code"), "city": drv.get("city")}}


@api.post("/driver/auth/logout")
async def driver_logout(response: Response):
    response.delete_cookie("driver_access_token", path="/")
    return {"ok": True}


# ---------- driver app: rent account (computed from MyVolt rent rules) ----------
def _driver_day_due(drv, ds):
    if joining_is_free_day(drv):
        join = drv.get("joining_date")
        try:
            join_dt = date.fromisoformat(join)
            calc_start = (join_dt + timedelta(days=1)).isoformat()
            if ds < calc_start:
                return 0.0
        except Exception:
            pass
    rs = rent_start(drv)
    if ds < rs:
        return 0.0

    ptype = drv.get("payment_type") or "rent"
    if ptype == "salary":
        return 0.0
    if ptype == "commission":
        expected = (drv.get("day_expected") or {}).get(ds)
        if expected is not None:
            return float(expected)
        return float(drv.get("daily_rent") or 0.0)
    adj = sum(a["amount"] for a in drv.get("adjustments") or [] if a["date"] == ds)
    return max(float(drv.get("daily_rent") or 0.0) - adj, 0.0)


async def _driver_account(drv):
    today = today_ist()
    today_str = today.isoformat()
    settings = await get_settings()
    launch_date_str = settings.get("app_launch_date") or "2026-12-01"
    join = drv.get("joining_date")
    join_free = joining_is_free_day(drv)
    start = date.fromisoformat(rent_start(drv)) if (drv.get("rent_start_date") or drv.get("handover_date") or join) else today
    if join_free and join:
        start = max(start, date.fromisoformat(join) + timedelta(days=1))
    if today_str >= launch_date_str:
        try:
            start = max(start, date.fromisoformat(launch_date_str))
        except ValueError:
            pass
    free = set(drv.get("rent_free_dates") or [])
    if join_free and join:
        free.add(join)

    free_enabled = bool(settings.get("free_rent_enabled"))
    free_date_str = settings.get("free_rent_date") or today_str
    free_until = bool(settings.get("free_rent_until", True))
    free_reason = settings.get("free_rent_reason") or "No Rent Day"
    free_image_url = settings.get("free_rent_image_url") or ""

    is_today_free = _is_date_in_free_rent(today_str, settings)
    if free_enabled:
        cur = start
        while cur <= today:
            cur_str = cur.isoformat()
            if _is_date_in_free_rent(cur_str, settings):
                free.add(cur_str)
            cur += timedelta(days=1)

    ptype = drv.get("payment_type") or "rent"

    txns = await db.transactions.find({"driver_id": drv.get("id"), "status": {"$ne": "rejected"}},
                                      {"_id": 0, "payment_date": 1, "amount": 1, "status": 1}).to_list(20000)
    paid = {}
    today_pending_verification = False
    has_today_approved = False
    for t in txns:
        paid[t["payment_date"]] = paid.get(t["payment_date"], 0.0) + float(t["amount"])
        if t.get("payment_date") == today_str:
            if t.get("status") == "pending":
                today_pending_verification = True
            elif t.get("status") == "approved":
                has_today_approved = True
    if has_today_approved:
        today_pending_verification = False
    unpaid, by_date, applied = [], {}, 0.0
    d = start
    while d <= today:
        ds = d.isoformat()
        if ds not in free:
            due_d = _driver_day_due(drv, ds)
            applied += min(paid.get(ds, 0.0), due_d)
            short = round(due_d - paid.get(ds, 0.0), 2)
            if short > 0:
                unpaid.append(ds)
                by_date[ds] = short
        d += timedelta(days=1)

    lo = min(join or start.isoformat(), start.isoformat())
    credit = round(sum(v for k, v in paid.items() if lo <= k <= today.isoformat()) - applied, 2)
    for ds in list(unpaid):
        if credit <= 0:
            break
        take = min(credit, by_date[ds])
        by_date[ds] = round(by_date[ds] - take, 2)
        credit = round(credit - take, 2)
        if by_date[ds] <= 0:
            del by_date[ds]
            unpaid.remove(ds)
    due = round(sum(by_date.values()), 2)
    overdue_days = sum(1 for x in unpaid if x < today.isoformat())

    # Daily App Rental / Shift status:
    # If driver is on salary basis, no vehicle daily rent is owed
    if ptype == "salary":
        today_is_free = (today_str in free) or is_today_free or (today < start)
        today_due = 0.0
        today_paid_amt = paid.get(today_str, 0.0)
        today_short = 0.0
        today_paid = today_is_free or (today_paid_amt > 0)
        app_rent_due = 0.0
        app_unpaid_dates = []
        app_rent_by_date = {}
    elif ptype == "commission":
        today_is_free = (today_str in free) or is_today_free or (today < start)
        today_due = 0.0 if today_is_free else _driver_day_due(drv, today_str)
        today_paid_amt = paid.get(today_str, 0.0)
        today_short = max(round(today_due - today_paid_amt, 2), 0.0) if not today_is_free else 0.0
        today_paid = today_is_free or (today_paid_amt > 0)
        app_rent_due = today_short
        app_unpaid_dates = [today_str] if today_short > 0 else []
        app_rent_by_date = {today_str: today_short} if today_short > 0 else {}
    else:
        today_is_free = (today_str in free) or is_today_free or (today < start)
        today_due = 0.0 if today_is_free else _driver_day_due(drv, today_str)
        today_paid_amt = paid.get(today_str, 0.0)
        today_short = max(round(today_due - today_paid_amt, 2), 0.0) if not today_is_free else 0.0
        today_paid = today_is_free or (today_short <= 0.0)
        app_rent_due = today_short
        app_unpaid_dates = [today_str] if today_short > 0 else []
        app_rent_by_date = {today_str: today_short} if today_short > 0 else {}

    return {
        "status": "blocked" if drv.get("status") == "Suspended" else ("overdue" if not today_paid else "active"),
        "payment_type": ptype,
        "scheme_label": "Salary Basis" if ptype == "salary" else ("Commission Basis" if ptype == "commission" else "Rental Basis"),
        "salary": float(drv.get("salary") or 0.0),
        "commission_pct": float(drv.get("commission_pct") or 50.0),
        "rent_due": app_rent_due,
        "outstanding_amount": app_rent_due,
        "extra_km_due": 0,
        "unpaid_dates": app_unpaid_dates,
        "rent_by_date": app_rent_by_date,
        "overdue_days": 0,
        "today_date": today_str,
        "today_due": today_due,
        "today_paid": today_paid,
        "today_pending_verification": today_pending_verification,
        "today_paid_amount": round(today_paid_amt, 2),
        "daily_rent": float(drv.get("daily_rent") or 0),
        "pending_catchup": False,
        "rent_popup_locked": False,
        "historical_rent_due": due,
        "historical_unpaid_dates": unpaid,
        "is_free_today": today_is_free,
        "free_rent_active": is_today_free,
        "free_rent_reason": free_reason if is_today_free else None,
        "free_rent_image_url": free_image_url if is_today_free else None,
        "free_rent_date": free_date_str if is_today_free else None,
    }


def _driver_rental(drv):
    ptype = drv.get("payment_type") or "rent"
    if ptype == "salary":
        pkg = "Salary Basis Driver"
    elif ptype == "commission":
        pct = drv.get("commission_pct") or 50
        pkg = f"Commission ({pct}%)"
    else:
        pkg = drv.get("app_package_name") or (f"Daily Rent ({inr(drv.get('daily_rent') or 0)})" if drv.get("daily_rent") else "Daily Rent")
    return {
        "package_name": pkg,
        "package_category": ptype,
        "payment_type": ptype,
        "daily_rate": float(drv.get("daily_rent") or 0) if ptype == "rent" else 0.0,
        "salary": float(drv.get("salary") or 0.0),
        "commission_pct": float(drv.get("commission_pct") or 50.0),
        "start_date": rent_start(drv),
        "start": rent_start(drv),
        "vehicle_reg": drv.get("vehicle_no"),
        "vehicle_number": drv.get("vehicle_no"),
        "vehicle_id": drv.get("current_vehicle_id"),
    }


@api.get("/driver/me")
async def driver_me(drv=Depends(current_app_driver)):
    today_dt = today_ist()
    today_str = today_dt.isoformat()
    suspended = drv.get("status") == "Suspended"

    settings = await get_settings()
    free_enabled = bool(settings.get("free_rent_enabled"))
    free_date_str = settings.get("free_rent_date") or today_str
    free_until = bool(settings.get("free_rent_until", True))
    is_free_today = _is_date_in_free_rent(today_str, settings)
    from_d = settings.get("free_rent_from_date") or settings.get("free_rent_date") or today_str
    to_d = settings.get("free_rent_to_date") or settings.get("free_rent_date") or from_d

    free_rent_info = {
        "enabled": free_enabled,
        "is_free_today": is_free_today,
        "from_date": from_d,
        "to_date": to_d,
        "date": from_d,
        "reason": settings.get("free_rent_reason") or "App Launch Celebration - Free Rent Day!",
        "image_url": settings.get("free_rent_image_url") or "",
        "banner_url": settings.get("free_rent_image_url") or "",
        "time_text": f"From 12:00 AM on {from_d} to 11:59 PM on {to_d} (Daily rent resumes at 12:00 AM midnight)",
    }

    # Find unresolved rejected payments (where accounts team rejected payment and no subsequent pending/approved payment exists)
    rejected_txns = await db.transactions.find({"driver_id": drv.get("id"), "status": "rejected"}, P).sort("verified_at", -1).to_list(20)
    unresolved_rejected = []
    seen_rejected_dates = set()
    for rt in rejected_txns:
        rdate = rt.get("payment_date")
        if rdate and rdate not in seen_rejected_dates:
            has_active = await db.transactions.find_one({
                "driver_id": drv.get("id"),
                "payment_date": rdate,
                "status": {"$in": ["approved", "pending"]},
            })
            if not has_active:
                seen_rejected_dates.add(rdate)
                unresolved_rejected.append({
                    "id": rt["id"],
                    "payment_date": rdate,
                    "amount": float(rt.get("amount") or 0),
                    "daily_rent": float(drv.get("daily_rent") or 0),
                    "payment_type": rt.get("payment_type") or drv.get("payment_type") or "rent",
                    "reason": rt.get("rejection_reason") or "Payment rejected by accounts",
                    "utr": rt.get("utr"),
                    "rejected_at": rt.get("verified_at"),
                })

    return {
        "driver": {
            "id": drv.get("id"), "driver_code": drv.get("driver_code"), "name": drv.get("name"),
            "phone": drv.get("mobile"), "city": drv.get("city"), "status": drv.get("status"),
            "payment_type": drv.get("payment_type") or "rent",
            "daily_rent": float(drv.get("daily_rent") or 0),
            "salary": float(drv.get("salary") or 0),
            "commission_pct": float(drv.get("commission_pct") or 50),
            "scheme_label": "Salary Basis" if (drv.get("payment_type") == "salary") else ("Commission Basis" if (drv.get("payment_type") == "commission") else "Rental Basis"),
            "kyc_status": "approved",
            "kyc_approved_seen": True,
            "kyc_snoozed_until": None,
            "vehicle_id": drv.get("current_vehicle_id"),
            "vehicle_reg": drv.get("vehicle_no"), "vehicle_plate": drv.get("vehicle_no"),
            "package_name": drv.get("app_package_name") or (
                "Salary Basis Driver" if drv.get("payment_type") == "salary" else (
                    f"Commission ({drv.get('commission_pct') or 50}%)" if drv.get("payment_type") == "commission" else (
                        f"Daily Rent ({inr(drv.get('daily_rent') or 0)})" if drv.get("daily_rent") else "Daily Rent"
                    )
                )
            ),
            "package_rate": float(drv.get("daily_rent") or 0) if (drv.get("payment_type") or "rent") == "rent" else 0.0,
            "joining_date": drv.get("joining_date"), "rent_start_date": drv.get("rent_start_date"),
            "paid_leaves": drv.get("paid_leaves", []),
        },
        "rental": _driver_rental(drv), "account": await _driver_account(drv), "deposit": None,
        "free_rent": free_rent_info,
        "rejected_payments": unresolved_rejected,
        "admin_block": "temporary" if suspended else None,
        "admin_block_reason": (drv.get("app_admin_block_reason") or "Suspended by Route39") if suspended else None,
        "week_off": None, "package_due": None,
        "checked_in_today": bool((drv.get("app_checkins") or {}).get(today_str, {}).get("check_in")),
    }


# ---------- driver app: payments (Razorpay Gateway -> Verified in Admin & Ledger) ----------
DRIVER_APP_USER = {"id": "driver-app", "name": "Driver App", "role": "system"}
RAZORPAY_VERIFIER = {"id": "razorpay-gateway", "name": "Razorpay Gateway", "role": "system"}
_STATUS_FOR_APP = {"pending": "submitted", "approved": "paid", "rejected": "rejected"}


class DriverOrderIn(BaseModel):
    kind: str = "daily"
    reading: Optional[int] = None
    next_payment_date: Optional[str] = None
    amount: Optional[float] = None
    payment_type: Optional[str] = None
    earnings: Optional[float] = None
    payment_date: Optional[str] = None
    platform_screenshots: Optional[dict] = None


class DriverVerifyIn(BaseModel):
    payment_id: str
    razorpay_order_id: Optional[str] = None
    razorpay_payment_id: Optional[str] = None
    razorpay_signature: Optional[str] = None
    sandbox_token: Optional[str] = None


COMMISSION_PLATFORMS = ("rapido", "ola", "uber")


@api.get("/driver/payments")
async def driver_payments(drv=Depends(current_app_driver)):
    txns = await db.transactions.find({"driver_id": drv.get("id")}, P).sort("submitted_at", -1).to_list(2000)
    groups = {}
    for t in txns:
        fid = t.get("file_id")
        t_ptype = t.get("payment_type") or drv.get("payment_type") or "rent"
        t_kind = "commission" if t_ptype == "commission" else ("salary" if t_ptype == "salary" else "daily")
        g = groups.setdefault(t.get("app_payment_id") or t["id"], {
            "id": t.get("app_payment_id") or t["id"], "kind": t_kind, "amount": 0.0, "covers_dates": [],
            "created_at": t.get("submitted_at"), "paid_at": t.get("verified_at") or t.get("submitted_at"),
            "payment_method": t.get("method"), "transaction_id": t.get("utr"), "receipt_txn_id": t.get("utr"),
            "razorpay_payment_id": t.get("razorpay_payment_id"),
            "file_id": fid,
            "receipt_url": f"/api/driver/files/{fid}" if fid else None,
            "platform_screenshots": {},
            "platform_screenshot_urls": {},
            "payment_type": t_ptype,
            "payment_status": _STATUS_FOR_APP.get(t["status"], t["status"]),
            "rejection_reason": t.get("rejection_reason"), "daily_rate": drv.get("daily_rent")})
        g["amount"] = round(g["amount"] + float(t["amount"]), 2)
        g["covers_dates"].append(t["payment_date"])
        for p_k, p_fid in (t.get("platform_screenshots") or {}).items():
            if p_k in COMMISSION_PLATFORMS and p_fid:
                g["platform_screenshots"][p_k] = p_fid
                g["platform_screenshot_urls"][p_k] = f"/api/driver/files/{p_fid}"
        if not g.get("file_id") and fid:
            g["file_id"] = fid
            g["receipt_url"] = f"/api/driver/files/{fid}"
        if t["status"] == "pending":
            g["payment_status"] = "submitted"
    out = list(groups.values())
    for g in out:
        g["covers_dates"].sort()
        g["base_rent"], g["extra_charge"] = g["amount"], 0
    return out


@api.post("/driver/payments/platform-screenshot")
async def driver_upload_platform_screenshot(
    platform: str = Form(...),
    file: UploadFile = File(...),
    drv=Depends(current_app_driver),
):
    plat = (platform or "").strip().lower()
    if plat not in COMMISSION_PLATFORMS:
        raise HTTPException(400, "Platform must be rapido, ola, or uber")
    ct = (file.content_type or "").lower()
    if ct and not ct.startswith("image/"):
        raise HTTPException(400, "Only image files are allowed")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Uploaded file is empty")
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(400, "Image must be under 10 MB")
    def _verify_img(raw: bytes):
        with Image.open(io.BytesIO(raw)) as im:
            im.verify()
    try:
        await asyncio.to_thread(_verify_img, data)
    except Exception:
        raise HTTPException(400, "Invalid or corrupted image file")
    ext = (file.filename or "png").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "png"
    if ext not in ("png", "jpg", "jpeg", "webp"):
        ext = "png"
    storage_path = f"{APP_NAME}/screenshots/platforms/{drv['id']}/{plat}_{uuid.uuid4().hex[:10]}.{ext}"
    put_res = await asyncio.to_thread(storage.put_object, storage_path, data, ct or "image/png")
    fid = str(uuid.uuid4())
    await db.files.insert_one({
        "id": fid,
        "storage_path": put_res["path"],
        "content_type": ct or "image/png",
        "original_filename": file.filename or f"{plat}.{ext}",
        "size": len(data),
        "uploaded_by": DRIVER_APP_USER["id"],
        "owner_driver_id": drv.get("id"),
        "platform": plat,
        "sha256": hashlib.sha256(data).hexdigest(),
        "is_deleted": False,
        "created_at": now_iso(),
    })
    return {"file_id": fid, "platform": plat, "url": f"/api/driver/files/{fid}"}


@api.post("/driver/payments/reject-proof")
async def driver_submit_reject_proof(
    payment_date: str = Form(...),
    screenshot: UploadFile = File(...),
    rejected_txn_id: Optional[str] = Form(None),
    amount: Optional[float] = Form(None),
    utr: Optional[str] = Form(""),
    remarks: Optional[str] = Form(""),
    drv=Depends(current_app_driver),
):
    pd_str = (payment_date or "").strip()
    try:
        date.fromisoformat(pd_str)
    except ValueError:
        raise HTTPException(400, "Invalid payment date (expected YYYY-MM-DD)")

    # STRICT GUARD: Screenshot upload is ONLY allowed for dates with an active rejected transaction
    rej_q = {"driver_id": drv.get("id"), "payment_date": pd_str, "status": "rejected"}
    if rejected_txn_id and rejected_txn_id.strip():
        rej_q["id"] = rejected_txn_id.strip()
    rejected_txn = await db.transactions.find_one(rej_q, P, sort=[("verified_at", -1)])
    if not rejected_txn and rejected_txn_id:
        rejected_txn = await db.transactions.find_one({"driver_id": drv.get("id"), "payment_date": pd_str, "status": "rejected"}, P, sort=[("verified_at", -1)])
    if not rejected_txn:
        raise HTTPException(403, "Payment proof screenshot upload is only allowed for dates rejected by the Accounts team")

    already_active = await db.transactions.find_one({
        "driver_id": drv.get("id"),
        "payment_date": pd_str,
        "status": {"$in": ["approved", "pending"]},
    }, P)
    if already_active:
        raise HTTPException(409, "A payment or proof for this date is already pending verification or approved")

    ct = (screenshot.content_type or "").lower()
    if ct and not ct.startswith("image/"):
        raise HTTPException(400, "Only image files are allowed")
    raw = await screenshot.read()
    if not raw:
        raise HTTPException(400, "Screenshot file is empty")
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(400, "Image must be under 10 MB")
    def _verify_img(buf: bytes):
        with Image.open(io.BytesIO(buf)) as im:
            im.verify()
    try:
        await asyncio.to_thread(_verify_img, raw)
    except Exception:
        raise HTTPException(400, "Invalid or corrupted image file")

    ext = (screenshot.filename or "png").rsplit(".", 1)[-1].lower() if "." in (screenshot.filename or "") else "png"
    if ext not in ("png", "jpg", "jpeg", "webp"):
        ext = "png"
    storage_path = f"{APP_NAME}/screenshots/reject_proof/{drv['id']}/{uuid.uuid4().hex[:12]}.{ext}"
    put_res = await asyncio.to_thread(storage.put_object, storage_path, raw, ct or "image/png")
    fid = str(uuid.uuid4())
    now = now_iso()
    await db.files.insert_one({
        "id": fid,
        "storage_path": put_res["path"],
        "content_type": ct or "image/png",
        "original_filename": screenshot.filename or f"reject_proof_{pd_str}.{ext}",
        "size": len(raw),
        "uploaded_by": DRIVER_APP_USER["id"],
        "owner_driver_id": drv.get("id"),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "is_deleted": False,
        "created_at": now,
    })

    final_amount = round(float(amount), 2) if (amount is not None and float(amount) > 0) else round(float(rejected_txn.get("amount") or drv.get("daily_rent") or 0), 2)
    if final_amount <= 0:
        raise HTTPException(400, "Please enter a valid paid amount greater than ₹0")

    clean_utr = (utr or "").strip().upper()
    if len(_utr_key(clean_utr)) >= 6:
        dup = await find_duplicate_utr(clean_utr)
        if dup:
            raise HTTPException(409, _dup_utr_msg(clean_utr, dup))
    else:
        extracted_utr = ""
        try:
            scan_res = await asyncio.wait_for(asyncio.to_thread(_scan_payment_screenshot_sync, raw, ext), timeout=15)
            cand = (scan_res or {}).get("utr") or ""
            if len(_utr_key(cand)) >= 6 and not await find_duplicate_utr(cand):
                extracted_utr = cand.strip().upper()
        except Exception:
            extracted_utr = ""
        clean_utr = extracted_utr or f"PROOF-{uuid.uuid4().hex[:8].upper()}"

    veh = await db.vehicles.find_one({"vehicle_id": drv.get("current_vehicle_id")}, P) if drv.get("current_vehicle_id") else None
    ptype = rejected_txn.get("payment_type") or drv.get("payment_type") or "rent"
    txn_id = f"TXN-PRF-{uuid.uuid4().hex[:6].upper()}"
    while await db.transactions.find_one({"id": txn_id}):
        txn_id = f"TXN-PRF-{uuid.uuid4().hex[:6].upper()}"

    note = (remarks or "").strip()
    full_remarks = f"Resubmitted payment screenshot for rejected {rejected_txn['id']}" + (f" · {note}" if note else "")

    txn = {
        "id": txn_id,
        "driver_id": drv.get("id"),
        "driver_name": drv.get("name"),
        "driver_code": drv.get("driver_code"),
        "vehicle_id": veh["vehicle_id"] if veh else None,
        "vehicle_no": veh["reg_no"] if veh else drv.get("vehicle_no"),
        "city": drv.get("city"),
        "payment_date": pd_str,
        "amount": final_amount,
        "utr": clean_utr,
        "method": "Payment Proof Screenshot",
        "file_id": fid,
        "remarks": full_remarks,
        "payment_type": ptype,
        "earnings": rejected_txn.get("earnings"),
        "platform_screenshots": rejected_txn.get("platform_screenshots") or {},
        "is_split": False,
        "status": "pending",
        "source": "driver_reject_proof",
        "replaces_txn_id": rejected_txn["id"],
        "submitted_by": DRIVER_APP_USER["id"],
        "submitted_by_name": "Driver App (Proof)",
        "submitted_at": now,
        "verified_by": None,
        "verified_by_name": None,
        "verified_at": None,
        "rejection_reason": None,
        "rejection_history": [],
        "corrections": [],
        "version": 1,
    }
    await db.transactions.insert_one(txn)
    await audit(
        DRIVER_APP_USER,
        "Rejected payment proof submitted",
        "transaction",
        txn_id,
        rejected_txn["id"],
        f"{inr(final_amount)} · UTR {clean_utr} · screenshot proof for {pd_str} (Pending Accounts)",
        drv.get("id"),
    )

    try:
        fmt_d = date.fromisoformat(pd_str).strftime("%d %b %Y")
    except Exception:
        fmt_d = pd_str
    admin_users = await db.users.find({"role": {"$in": ["admin", "accounts", "staff"]}, "is_active": True}, {"_id": 0, "id": 1}).to_list(100)
    if admin_users:
        await db.notifications.insert_many([
            {
                "id": str(uuid.uuid4()),
                "user_id": au["id"],
                "type": "driver_payment_received",
                "txn_id": txn_id,
                "driver_id": drv.get("id"),
                "driver_name": drv.get("name"),
                "driver_code": drv.get("driver_code"),
                "amount": final_amount,
                "payment_date": pd_str,
                "utr": clean_utr,
                "method": "Payment Proof Screenshot",
                "file_id": fid,
                "read": False,
                "created_at": now,
                "message": f"{drv['name']} ({drv.get('driver_code') or drv.get('mobile')}) uploaded payment proof of {inr(final_amount)} for rejected {fmt_d} · Pending Accounts Verification",
            }
            for au in admin_users
        ])

    return {
        "ok": True,
        "txn_id": txn_id,
        "payment_date": pd_str,
        "amount": final_amount,
        "utr": clean_utr,
        "file_id": fid,
        "receipt_url": f"/api/driver/files/{fid}",
        "status": "pending",
        "pending_verification": True,
        "account": await _driver_account(drv),
    }


@api.post("/driver/payments/create-order")
async def driver_create_order(body: DriverOrderIn, drv=Depends(current_app_driver)):
    if body.kind not in ("daily", "outstanding", "salary", "commission", "extra_km", "deposit"):
        raise HTTPException(400, "This payment type is not available.")
    acct = await _driver_account(drv)
    ptype = body.kind if body.kind in ("salary", "commission") else (body.payment_type or drv.get("payment_type") or "rent")

    req_amt = float(body.amount) if (body.amount is not None and float(body.amount) > 0) else None
    if req_amt is not None:
        order_amount = round(req_amt, 2)
    elif acct["rent_due"] > 0:
        order_amount = round(float(acct["rent_due"]), 2)
    elif ptype == "rent" and float(drv.get("daily_rent") or 0) > 0:
        order_amount = round(float(drv.get("daily_rent")), 2)
    else:
        order_amount = 0.0

    if order_amount <= 0:
        raise HTTPException(400, "Please enter a valid payment amount greater than ₹0.")

    clean_platform_shots = {}
    for p_k, p_fid in (body.platform_screenshots or {}).items():
        plat = str(p_k or "").strip().lower()
        fid_str = str(p_fid or "").strip()
        if plat in COMMISSION_PLATFORMS and fid_str:
            frec = await db.files.find_one({"id": fid_str, "owner_driver_id": drv.get("id"), "is_deleted": False}, {"_id": 0, "id": 1})
            if not frec:
                raise HTTPException(400, f"Uploaded {plat.title()} screenshot not found, please upload again")
            clean_platform_shots[plat] = fid_str

    if body.payment_date:
        try:
            date.fromisoformat(body.payment_date)
        except ValueError:
            raise HTTPException(400, "Invalid payment_date format (expected YYYY-MM-DD)")
        dates = [body.payment_date]
        covers_amounts = {body.payment_date: order_amount}
    else:
        dates = acct["unpaid_dates"] or [today_ist().isoformat()]
        covers_amounts = acct["rent_by_date"] if acct["unpaid_dates"] else {today_ist().isoformat(): order_amount}

    oid_ = f"DPO-{uuid.uuid4().hex[:10].upper()}"
    amount_paise = int(round(order_amount * 100))
    gateway = "razorpay" if rzp_client else "sandbox"
    order_doc = {
        "id": oid_, "driver_id": drv.get("id"), "kind": body.kind, "amount": order_amount,
        "amount_paise": amount_paise, "payment_type": ptype, "earnings": body.earnings,
        "platform_screenshots": clean_platform_shots,
        "covers_dates": dates, "covers_amounts": covers_amounts,
        "gateway": gateway, "status": "pending", "created_at": now_iso(),
    }
    await db.driver_payment_orders.insert_one(order_doc)

    resp = {
        "payment_id": oid_, "amount": order_amount, "amount_paise": amount_paise,
        "kind": body.kind, "payment_type": ptype, "covers_dates": dates, "gateway": gateway,
    }
    if rzp_client:
        try:
            rzp_order = await asyncio.to_thread(
                rzp_client.order.create,
                {
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": oid_[:40],
                    "notes": {
                        "driver_id": drv.get("id"),
                        "driver_code": drv.get("driver_code") or "",
                        "driver_name": drv.get("name") or "",
                        "payment_id": oid_,
                        "dates": ",".join(dates[:5]),
                    },
                },
            )
        except Exception as exc:
            logger.error("Razorpay order creation failed for %s: %s", oid_, exc)
            await db.driver_payment_orders.update_one({"id": oid_}, {"$set": {"status": "failed", "error": str(exc)}})
            raise HTTPException(502, "Could not create Razorpay payment order. Please try again.")
        await db.driver_payment_orders.update_one({"id": oid_}, {"$set": {"gateway_order_id": rzp_order["id"]}})
        resp["order_id"] = rzp_order["id"]
        resp["key_id"] = RZP_KEY
    else:
        tok = secrets.token_hex(16)
        await db.driver_payment_orders.update_one({"id": oid_}, {"$set": {"sandbox_token": tok}})
        resp["sandbox_token"] = tok
    return resp


def _load_receipt_font(size: int, bold: bool = False):
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/Library/Fonts/Arial Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _generate_razorpay_receipt_png(
    drv: dict,
    veh: Optional[dict],
    payment_date: str,
    amount: float,
    utr: str,
    rzp_payment_id: str,
    rzp_order_id: Optional[str],
    paid_at_iso: str,
    rzp_method: Optional[str] = None,
    rzp_vpa: Optional[str] = None,
    payment_type: str = "rent",
    commission_pct: Optional[float] = None,
) -> bytes:
    w, h = 600, 1020
    img = Image.new("RGB", (w, h), (248, 250, 252))
    d = ImageDraw.Draw(img)

    # Emerald header banner
    d.rectangle([0, 0, w, 215], fill=(5, 150, 105))
    d.ellipse([262, 32, 338, 108], fill=(255, 255, 255))
    # Draw crisp checkmark inside circle
    d.line([(283, 72), (296, 85), (320, 56)], fill=(5, 150, 105), width=6)

    f_title = _load_receipt_font(28, bold=True)
    f_sub = _load_receipt_font(16, bold=False)
    f_brand = _load_receipt_font(13, bold=True)
    f_amt = _load_receipt_font(48, bold=True)
    f_lbl = _load_receipt_font(15, bold=False)
    f_val = _load_receipt_font(19, bold=True)

    d.text((w // 2, 136), "Payment Successful", fill=(255, 255, 255), font=f_title, anchor="mm")
    sub_hdr = (
        f"Commission ({int(round(commission_pct or 50))}% Split) · Verified by Razorpay"
        if payment_type == "commission"
        else ("Daily Collection · Verified by Razorpay" if payment_type == "salary" else "Secured & Verified by Razorpay")
    )
    d.text((w // 2, 168), sub_hdr, fill=(209, 250, 229), font=f_sub, anchor="mm")
    d.text((w // 2, 196), "ROUTE39 MOBILITY · MYVOLT EV", fill=(167, 243, 208), font=f_brand, anchor="mm")

    # Amount banner
    amt_str = f"Rs. {amount:,.2f}" if (amount % 1) else f"Rs. {amount:,.0f}"
    d.text((w // 2, 265), amt_str, fill=(15, 23, 42), font=f_amt, anchor="mm")
    d.text((w // 2, 304), "STATUS: PAID & VERIFIED", fill=(5, 150, 105), font=_load_receipt_font(15, bold=True), anchor="mm")

    # White receipt card
    d.rounded_rectangle([28, 332, w - 28, h - 32], radius=18, fill=(255, 255, 255), outline=(226, 232, 240), width=2)

    try:
        paid_ist = datetime.fromisoformat(paid_at_iso).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
    except Exception:
        paid_ist = paid_at_iso
    try:
        rent_dt = date.fromisoformat(payment_date).strftime("%d %b %Y")
    except Exception:
        rent_dt = payment_date

    veh_str = f"{veh['vehicle_id']} · {veh['reg_no']}" if veh else (drv.get("vehicle_no") or "Not assigned")
    mode_str = f"Razorpay · {rzp_method.upper()}" if rzp_method else "Razorpay Online"
    if payment_type == "commission":
        mode_str += f" · Comm {int(round(commission_pct or 50))}%"
    if rzp_vpa:
        mode_str += f" ({rzp_vpa})"

    date_label = "Commission Date" if payment_type == "commission" else ("Collection Date" if payment_type == "salary" else "Rent Date")
    rows = [
        ("Bank UTR / RRN", str(utr or rzp_payment_id), True),
        ("Razorpay Payment ID", str(rzp_payment_id or "—"), False),
        ("Razorpay Order ID", str(rzp_order_id or "—"), False),
        ("Driver Name", str(drv.get("name") or "—"), False),
        ("Driver ID", str(drv.get("driver_code") or drv.get("mobile") or "—"), False),
        ("Vehicle", str(veh_str), False),
        (date_label, rent_dt, False),
        ("Paid At", paid_ist, False),
        ("Payment Mode", mode_str, False),
    ]

    y = 352
    for idx, (label, val, highlight) in enumerate(rows):
        d.text((52, y), label, fill=(100, 116, 139), font=f_lbl)
        val_color = (5, 150, 105) if highlight else (15, 23, 42)
        d.text((52, y + 22), val[:46], fill=val_color, font=f_val)
        if idx < len(rows) - 1:
            d.line([52, y + 56, w - 52, y + 56], fill=(241, 245, 249), width=2)
        y += 68

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


async def _finalize_driver_payment(
    order: dict,
    drv: dict,
    gateway_txn_id: str,
    method_label: str = "Razorpay",
    rzp_order_id: Optional[str] = None,
    rzp_signature: Optional[str] = None,
) -> dict:
    paid_at = now_iso()
    claimed = await db.driver_payment_orders.find_one_and_update(
        {"id": order["id"], "status": {"$ne": "paid"}},
        {"$set": {
            "status": "paid",
            "verified_at": paid_at,
            "razorpay_payment_id": gateway_txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_signature": rzp_signature,
            "transaction_id": gateway_txn_id,
            "method": method_label,
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        existing = await db.driver_payment_orders.find_one({"id": order["id"]}, P) or {}
        efid = existing.get("file_id")
        ep_shots = existing.get("platform_screenshots") or {}
        return {
            "already": True,
            "transaction_id": existing.get("utr") or existing.get("transaction_id") or gateway_txn_id,
            "utr": existing.get("utr") or existing.get("transaction_id") or gateway_txn_id,
            "razorpay_payment_id": existing.get("razorpay_payment_id") or gateway_txn_id,
            "file_id": efid,
            "receipt_url": f"/api/driver/files/{efid}" if efid else None,
            "platform_screenshots": ep_shots,
            "platform_screenshot_urls": {k: f"/api/driver/files/{v}" for k, v in ep_shots.items() if v},
            "paid_at": existing.get("verified_at") or paid_at,
            "amount": existing.get("amount") or order.get("amount"),
            "method": existing.get("method") or method_label,
            "payment_date": (existing.get("paid_dates") or [None])[0],
        }

    # Fetch exact Bank UTR / RRN and payment mode from Razorpay Payment API when available
    exact_utr = gateway_txn_id
    rzp_sub_method = None
    rzp_vpa = None
    if rzp_client and gateway_txn_id and str(gateway_txn_id).startswith("pay_"):
        try:
            rzp_payment = await asyncio.to_thread(rzp_client.payment.fetch, gateway_txn_id)
            acq = (rzp_payment or {}).get("acquirer_data") or {}
            cand = acq.get("rrn") or acq.get("upi_transaction_id") or acq.get("bank_transaction_id") or acq.get("auth_code")
            if cand and len(_utr_key(str(cand))) >= 6:
                exact_utr = str(cand).strip().upper()
            rzp_sub_method = (rzp_payment or {}).get("method")
            rzp_vpa = (rzp_payment or {}).get("vpa")
        except Exception as exc:
            logger.info("Razorpay payment.fetch skipped/fallback for %s: %s", gateway_txn_id, exc)

    dates = order.get("covers_dates") or [today_ist().isoformat()]
    covers_amounts = order.get("covers_amounts") or {}
    order_amount = float(order.get("amount") or drv.get("daily_rent") or 0.0)
    per_day_amt = round(order_amount / max(len(dates), 1), 2)
    veh = await db.vehicles.find_one({"vehicle_id": drv.get("current_vehicle_id")}, P) if drv.get("current_vehicle_id") else None
    platform_screenshots = order.get("platform_screenshots") or {}
    order_ptype = order.get("payment_type") or drv.get("payment_type") or "rent"

    admin_users = await db.users.find({"active": True, "role": {"$in": ["admin", "accounts", "staff"]}}, {"_id": 0, "id": 1}).to_list(200)

    total = 0.0
    created_ids = []
    first_fid = None
    for idx, d in enumerate(dates):
        amt = float(covers_amounts.get(d)) if (len(dates) > 1 and covers_amounts.get(d) is not None) else (per_day_amt if len(dates) > 1 else order_amount)
        amt = round(amt, 2)
        prior = await db.transactions.find_one({"driver_id": drv.get("id"), "payment_date": d, "status": {"$ne": "rejected"}})
        utr_val = exact_utr if len(dates) == 1 else f"{exact_utr}-{idx + 1}"

        # Auto-generate official Razorpay Payment Receipt Screenshot PNG and store in files
        fid = None
        try:
            png_bytes = await asyncio.to_thread(
                _generate_razorpay_receipt_png,
                drv,
                veh,
                d,
                amt,
                utr_val,
                gateway_txn_id,
                rzp_order_id,
                paid_at,
                rzp_sub_method,
                rzp_vpa,
                order_ptype,
                drv.get("commission_pct"),
            )
            storage_path = f"{APP_NAME}/screenshots/razorpay/{drv['id']}/{uuid.uuid4()}.png"
            put_res = await asyncio.to_thread(storage.put_object, storage_path, png_bytes, "image/png")
            fid = str(uuid.uuid4())
            await db.files.insert_one({
                "id": fid,
                "storage_path": put_res["path"],
                "content_type": "image/png",
                "original_filename": f"razorpay_{d}_{utr_val}.png",
                "size": len(png_bytes),
                "uploaded_by": RAZORPAY_VERIFIER["id"],
                "owner_driver_id": drv.get("id"),
                "sha256": hashlib.sha256(png_bytes).hexdigest(),
                "is_deleted": False,
                "created_at": paid_at,
            })
            if first_fid is None:
                first_fid = fid
        except Exception as exc:
            logger.error("Failed to generate Razorpay receipt image for %s: %s", order["id"], exc)

        txn_id = f"TXN-APP-{uuid.uuid4().hex[:6].upper()}"
        while await db.transactions.find_one({"id": txn_id}):
            txn_id = f"TXN-APP-{uuid.uuid4().hex[:6].upper()}"
        txn = {
            "id": txn_id,
            "driver_id": drv.get("id"),
            "driver_name": drv.get("name"),
            "driver_code": drv.get("driver_code"),
            "vehicle_id": veh["vehicle_id"] if veh else None,
            "vehicle_no": veh["reg_no"] if veh else drv.get("vehicle_no"),
            "city": drv.get("city"),
            "payment_date": d,
            "amount": amt,
            "utr": utr_val,
            "method": method_label,
            "file_id": fid,
            "remarks": f"Online payment via {method_label}" + (f" ({rzp_sub_method.upper()})" if rzp_sub_method else "") + (f" · Order {rzp_order_id}" if rzp_order_id else ""),
            "payment_type": order_ptype,
            "earnings": order.get("earnings"),
            "platform_screenshots": platform_screenshots,
            "is_split": bool(prior),
            "status": "pending",
            "source": "driver_app",
            "app_payment_id": order["id"],
            "razorpay_payment_id": gateway_txn_id,
            "razorpay_order_id": rzp_order_id,
            "razorpay_utr": exact_utr,
            "razorpay_method": rzp_sub_method,
            "razorpay_vpa": rzp_vpa,
            "submitted_by": DRIVER_APP_USER["id"],
            "submitted_by_name": DRIVER_APP_USER["name"],
            "submitted_at": paid_at,
            "verified_by": None,
            "verified_by_name": None,
            "verified_at": None,
            "rejection_reason": None,
            "rejection_history": [],
            "corrections": [],
            "version": 1,
        }
        await db.transactions.insert_one(txn)
        created_ids.append(txn_id)
        await audit(
            DRIVER_APP_USER,
            "Payment submitted via Driver App (Pending Accounts)",
            "transaction",
            txn_id,
            None,
            f"{inr(amt)} · UTR {utr_val} · {gateway_txn_id} · {method_label} · driver app ({txn['payment_type']}) · pending accounts verification",
            drv.get("id"),
        )

        # Notify admin / accounts / staff users in real time
        try:
            fmt_d = date.fromisoformat(d).strftime("%d %b %Y")
        except Exception:
            fmt_d = d
        notif_msg = f"{drv['name']} ({drv.get('driver_code') or drv.get('mobile')}) paid {inr(amt)} for {fmt_d} via Razorpay · UTR {utr_val} — Pending Accounts Verification"
        if admin_users:
            await db.notifications.insert_many([
                {
                    "id": str(uuid.uuid4()),
                    "user_id": au["id"],
                    "type": "driver_payment_received",
                    "txn_id": txn_id,
                    "driver_id": drv.get("id"),
                    "driver_name": drv.get("name"),
                    "driver_code": drv.get("driver_code"),
                    "amount": amt,
                    "payment_date": d,
                    "utr": utr_val,
                    "method": method_label,
                    "file_id": fid,
                    "read": False,
                    "created_at": paid_at,
                    "message": notif_msg,
                }
                for au in admin_users
            ])
        total += amt

    await db.driver_payment_orders.update_one(
        {"id": order["id"]},
        {"$set": {
            "txn_ids": created_ids,
            "paid_dates": dates,
            "utr": exact_utr,
            "file_id": first_fid,
            "receipt_url": f"/api/driver/files/{first_fid}" if first_fid else None,
        }},
    )
    return {
        "already": False,
        "transaction_id": exact_utr,
        "utr": exact_utr,
        "razorpay_payment_id": gateway_txn_id,
        "file_id": first_fid,
        "receipt_url": f"/api/driver/files/{first_fid}" if first_fid else None,
        "platform_screenshots": platform_screenshots,
        "platform_screenshot_urls": {k: f"/api/driver/files/{v}" for k, v in platform_screenshots.items() if v},
        "paid_at": paid_at,
        "amount": round(total, 2),
        "method": method_label,
        "txn_ids": created_ids,
        "payment_date": dates[0] if dates else None,
    }


@api.post("/driver/payments/verify")
async def driver_payments_verify(body: DriverVerifyIn, drv=Depends(current_app_driver)):
    order = await db.driver_payment_orders.find_one({"id": body.payment_id, "driver_id": drv.get("id")}, P)
    if not order:
        raise HTTPException(404, "Payment order not found")
    if order.get("status") == "paid":
        efid = order.get("file_id")
        ep_shots = order.get("platform_screenshots") or {}
        first_tid = (order.get("txn_ids") or [None])[0]
        first_txn = await db.transactions.find_one({"id": first_tid}, {"_id": 0, "status": 1}) if first_tid else None
        t_st = (first_txn or {}).get("status") or "pending"
        return {
            "ok": True,
            "already": True,
            "status": "paid",
            "txn_status": t_st,
            "pending_verification": t_st == "pending",
            "payment_status": _STATUS_FOR_APP.get(t_st, t_st),
            "transaction_id": order.get("utr") or order.get("transaction_id") or order.get("razorpay_payment_id"),
            "utr": order.get("utr") or order.get("transaction_id") or order.get("razorpay_payment_id"),
            "razorpay_payment_id": order.get("razorpay_payment_id") or order.get("transaction_id"),
            "file_id": efid,
            "receipt_url": f"/api/driver/files/{efid}" if efid else None,
            "platform_screenshots": ep_shots,
            "platform_screenshot_urls": {k: f"/api/driver/files/{v}" for k, v in ep_shots.items() if v},
            "paid_at": order.get("verified_at"),
            "kind": order.get("kind"),
            "amount": order.get("amount"),
            "method": order.get("method") or "Razorpay",
            "payment_date": (order.get("paid_dates") or order.get("covers_dates") or [None])[0],
            "account": await _driver_account(drv),
        }

    if order.get("gateway") == "razorpay":
        if not (body.razorpay_order_id and body.razorpay_payment_id and body.razorpay_signature):
            raise HTTPException(400, "Missing Razorpay payment verification parameters")
        if order.get("gateway_order_id") and body.razorpay_order_id != order["gateway_order_id"]:
            raise HTTPException(400, "Razorpay order ID mismatch")
        try:
            await asyncio.to_thread(
                rzp_client.utility.verify_payment_signature,
                {
                    "razorpay_order_id": body.razorpay_order_id,
                    "razorpay_payment_id": body.razorpay_payment_id,
                    "razorpay_signature": body.razorpay_signature,
                },
            )
        except Exception:
            await db.driver_payment_orders.update_one({"id": order["id"]}, {"$set": {"status": "failed"}})
            raise HTTPException(400, "Payment signature verification failed")
        res = await _finalize_driver_payment(
            order,
            drv,
            body.razorpay_payment_id,
            "Razorpay",
            rzp_order_id=body.razorpay_order_id,
            rzp_signature=body.razorpay_signature,
        )
    else:
        if not body.sandbox_token or body.sandbox_token != order.get("sandbox_token"):
            raise HTTPException(403, "Invalid confirmation token")
        txn_ref = "SBX-" + secrets.token_hex(6).upper()
        res = await _finalize_driver_payment(order, drv, txn_ref, "Razorpay")

    return {
        "ok": True,
        "already": res.get("already", False),
        "status": "paid",
        "txn_status": "pending",
        "pending_verification": True,
        "payment_status": "submitted",
        "transaction_id": res["transaction_id"],
        "utr": res.get("utr") or res["transaction_id"],
        "razorpay_payment_id": res.get("razorpay_payment_id") or res["transaction_id"],
        "file_id": res.get("file_id"),
        "receipt_url": res.get("receipt_url"),
        "platform_screenshots": res.get("platform_screenshots") or {},
        "platform_screenshot_urls": res.get("platform_screenshot_urls") or {},
        "paid_at": res["paid_at"],
        "kind": order["kind"],
        "amount": order["amount"],
        "method": res["method"],
        "payment_date": res.get("payment_date"),
        "account": await _driver_account(drv),
    }


@api.post("/driver/payments/webhook")
async def driver_payments_webhook(request: Request):
    if not rzp_client or not RZP_WEBHOOK_SECRET:
        raise HTTPException(503, "Webhook secret not configured")
    payload = await request.body()
    sig = request.headers.get("X-Razorpay-Signature", "")
    if not sig:
        raise HTTPException(400, "Missing webhook signature")
    try:
        await asyncio.to_thread(rzp_client.utility.verify_webhook_signature, payload.decode(), sig, RZP_WEBHOOK_SECRET)
    except Exception:
        raise HTTPException(400, "Invalid webhook signature")
    try:
        data = json.loads(payload.decode() or "{}")
    except Exception:
        data = {}
    if data.get("event") not in ("payment.captured", "order.paid"):
        return {"status": "ignored"}
    entity = (((data.get("payload") or {}).get("payment") or {}).get("entity") or {})
    if (entity.get("status") or "").lower() != "captured":
        return {"status": "ignored"}
    order_id = entity.get("order_id")
    pay_id = entity.get("id")
    if order_id:
        order = await db.driver_payment_orders.find_one({"gateway_order_id": order_id}, P)
        if order and order.get("status") != "paid":
            drv = await db.drivers.find_one({"id": order["driver_id"]}, P)
            if drv:
                await _finalize_driver_payment(order, drv, pay_id or f"WH-{order_id}", "Razorpay", rzp_order_id=order_id)
    return {"status": "ok"}


@api.get("/driver/files/{fid}")
async def driver_file(fid: str, drv=Depends(current_app_driver)):
    rec = await db.files.find_one({"id": fid, "owner_driver_id": drv.get("id"), "is_deleted": False}, P)
    if not rec:
        ids = [x for x in (drv.get("id"), drv.get("driver_code")) if x]
        if await db.transactions.find_one({"file_id": fid, "driver_id": {"$in": ids}}, {"_id": 1}):
            rec = await db.files.find_one({"id": fid, "is_deleted": False}, P)
    if not rec:
        raise HTTPException(404, "File not found")
    data, _ = await asyncio.to_thread(storage.get_object, rec["storage_path"])
    return Response(content=data, media_type=rec["content_type"])
@api.post("/driver/kyc/ack-approved")
async def driver_kyc_ack_approved(drv=Depends(current_app_driver)):
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"kyc_approved_seen": True}})
    return {"ok": True}


@api.post("/driver/kyc/snooze")
async def driver_kyc_snooze(drv=Depends(current_app_driver)):
    snooze_time = (datetime.now(timezone.utc) + timedelta(hours=6)).isoformat()
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"kyc_snoozed_until": snooze_time}})
    return {"ok": True}


@api.post("/driver/leave")
async def driver_apply_leave(drv=Depends(current_app_driver)):
    raise HTTPException(status_code=403, detail="Paid leave can only be granted by admin")


@api.post("/driver/account-deletion-request")
async def driver_deletion_request(drv=Depends(current_app_driver)):
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"account_deletion_requested": True, "deletion_requested_at": now_iso()}})
    return {"ok": True}


@api.get("/driver/attendance/today")
async def driver_att_today(drv=Depends(current_app_driver)):
    today = today_ist().isoformat()
    rec = await db.driver_attendance.find_one({"driver_id": drv.get("id"), "date": today}, P)
    return {"geofence_enabled": False, "record": rec}


@api.post("/driver/attendance/checkin")
async def driver_att_checkin(
    selfie: UploadFile = File(None),
    lat: Optional[float] = Form(None),
    lng: Optional[float] = Form(None),
    accuracy: Optional[float] = Form(None),
    drv=Depends(current_app_driver),
):
    today = today_ist().isoformat()
    existing = await db.driver_attendance.find_one({"driver_id": drv.get("id"), "date": today})
    if existing:
        raise HTTPException(status_code=400, detail="Already checked in today")
    fid = None
    if selfie:
        data = await selfie.read()
        if data:
            ext = (selfie.filename or "").rsplit(".", 1)[-1].lower() if "." in (selfie.filename or "") else "jpg"
            path = f"driver/{drv['id']}/selfie_{uuid.uuid4().hex[:10]}.{ext}"
            res = await asyncio.to_thread(storage.put_object, path, data, selfie.content_type or "image/jpeg")
            fid = f"selfie_{uuid.uuid4().hex[:12]}"
            await db.files.insert_one({
                "id": fid, "storage_path": res["path"], "content_type": selfie.content_type or "image/jpeg",
                "original_filename": selfie.filename, "size": len(data), "owner_driver_id": drv.get("id"),
                "created_at": now_iso(), "is_deleted": False,
            })
    rec = {
        "id": f"att_{uuid.uuid4().hex[:12]}",
        "driver_id": drv.get("id"),
        "date": today,
        "check_in": now_iso(),
        "lat": lat, "lng": lng,
        "selfie_id": fid,
        "created_at": now_iso(),
    }
    await db.driver_attendance.insert_one(rec)
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {f"app_checkins.{today}.check_in": rec["check_in"]}})
    rec.pop("_id", None)
    return {"ok": True, "record": rec}


@api.post("/driver/attendance/checkout")
async def driver_att_checkout(
    lat: Optional[float] = Form(None),
    lng: Optional[float] = Form(None),
    drv=Depends(current_app_driver),
):
    today = today_ist().isoformat()
    att = await db.driver_attendance.find_one({"driver_id": drv.get("id"), "date": today})
    if not att:
        raise HTTPException(status_code=400, detail="No check-in found for today")
    if att.get("check_out"):
        raise HTTPException(status_code=400, detail="Already checked out today")
    co = now_iso()
    await db.driver_attendance.update_one({"_id": att["_id"]}, {"$set": {"check_out": co, "check_out_lat": lat, "check_out_lng": lng}})
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {f"app_checkins.{today}.check_out": co}})
    return {"ok": True}


@api.get("/driver/odometer-images")
async def driver_odometer_images(drv=Depends(current_app_driver)):
    imgs = await db.driver_odometer_images.find({"driver_id": drv.get("id"), "is_deleted": {"$ne": True}}, P).sort("created_at", -1).to_list(100)
    return imgs


@api.post("/driver/odometer-images")
async def driver_odometer_image_upload(photo: UploadFile = File(...), reading: Optional[int] = Form(None), drv=Depends(current_app_driver)):
    data = await photo.read()
    if not data:
        raise HTTPException(400, "Photo is required")
    ext = (photo.filename or "").rsplit(".", 1)[-1].lower() if "." in (photo.filename or "") else "jpg"
    path = f"driver/{drv['id']}/odo_{uuid.uuid4().hex[:10]}.{ext}"
    res = await asyncio.to_thread(storage.put_object, path, data, photo.content_type or "image/jpeg")
    fid = f"file_{uuid.uuid4().hex[:12]}"
    await db.files.insert_one({
        "id": fid, "storage_path": res["path"], "content_type": photo.content_type or "image/jpeg",
        "original_filename": photo.filename, "size": len(data), "owner_driver_id": drv.get("id"),
        "created_at": now_iso(), "is_deleted": False,
    })
    doc = {
        "id": f"odo_{uuid.uuid4().hex[:12]}", "driver_id": drv.get("id"), "file_id": fid,
        "url": f"/api/driver/files/{fid}", "reading": reading, "created_at": now_iso(),
    }
    await db.driver_odometer_images.insert_one(doc)
    doc.pop("_id", None)
    return doc


@api.delete("/driver/odometer-images/{image_id}")
async def driver_odometer_image_delete(image_id: str, drv=Depends(current_app_driver)):
    await db.driver_odometer_images.update_one({"id": image_id, "driver_id": drv.get("id")}, {"$set": {"is_deleted": True}})
    return {"ok": True}


@api.post("/driver/odometer")
async def driver_odometer_submit(photo: UploadFile = File(None), reading: Optional[int] = Form(None), drv=Depends(current_app_driver)):
    today = today_ist().isoformat()
    fid = None
    if photo:
        data = await photo.read()
        if data:
            ext = (photo.filename or "").rsplit(".", 1)[-1].lower() if "." in (photo.filename or "") else "jpg"
            path = f"driver/{drv['id']}/odo_{uuid.uuid4().hex[:10]}.{ext}"
            res = await asyncio.to_thread(storage.put_object, path, data, photo.content_type or "image/jpeg")
            fid = f"file_{uuid.uuid4().hex[:12]}"
            await db.files.insert_one({
                "id": fid, "storage_path": res["path"], "content_type": photo.content_type or "image/jpeg",
                "original_filename": photo.filename, "size": len(data), "owner_driver_id": drv.get("id"),
                "created_at": now_iso(), "is_deleted": False,
            })
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {
        "last_odometer_reading": reading,
        "last_odometer_date": today,
        "last_odometer_photo_id": fid,
    }})
    return {"ok": True, "reading": reading, "date": today}


@api.get("/driver/week-off")
async def driver_week_off(drv=Depends(current_app_driver)):
    today_iso = today_ist().isoformat()
    month = today_iso[:7]
    reqs = await db.week_off_requests.find({"driver_id": drv.get("id"), "month": month}, P).sort("created_at", -1).to_list(100)
    taken = sorted(x for x in (drv.get("week_off_dates") or []) if x.startswith(month))
    return {
        "today": today_iso, "max_days": 4, "taken_dates": taken,
        "leave_dates": sorted(x for x in (drv.get("paid_leaves") or []) if x.startswith(month)),
        "pending_dates": sorted({x for r in reqs if r.get("status") == "pending" for x in r.get("dates", [])}),
        "requests": reqs,
    }


@api.post("/driver/week-off")
async def driver_apply_week_off(body: dict, drv=Depends(current_app_driver)):
    today_iso = today_ist().isoformat()
    month = today_iso[:7]
    dates = sorted(set(body.get("dates") or []))
    if not dates:
        raise HTTPException(400, "Select at least one date")
    doc = {
        "id": f"wo_{uuid.uuid4().hex[:12]}",
        "driver_id": drv.get("id"), "month": month,
        "dates": dates, "status": "pending", "created_at": now_iso(),
    }
    await db.week_off_requests.insert_one(doc)
    doc.pop("_id", None)
    return {"ok": True, "request": doc}


@api.put("/driver/week-off/{rid}")
async def driver_edit_week_off(rid: str, body: dict, drv=Depends(current_app_driver)):
    dates = sorted(set(body.get("dates") or []))
    await db.week_off_requests.update_one({"id": rid, "driver_id": drv.get("id"), "status": "pending"}, {"$set": {"dates": dates}})
    return {"ok": True}


@api.post("/driver/kyc")
async def driver_submit_kyc(
    dl_front: UploadFile = File(...),
    dl_back: UploadFile = File(...),
    aadhaar: UploadFile = File(...),
    pan: UploadFile = File(...),
    driver_photo: UploadFile = File(None),
    vehicle_photo: UploadFile = File(None),
    lat: str = Form(""),
    lng: str = Form(""),
    address: str = Form(""),
    drv=Depends(current_app_driver),
):
    docs = {}
    for name, file in [("dl_front", dl_front), ("dl_back", dl_back), ("aadhaar", aadhaar), ("pan", pan),
                       ("driver_photo", driver_photo), ("vehicle_photo", vehicle_photo)]:
        if file is None:
            continue
        data = await file.read()
        if not data:
            continue
        ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else "jpg"
        path = f"driver/{drv['id']}/kyc_{name}_{uuid.uuid4().hex[:10]}.{ext}"
        res = await asyncio.to_thread(storage.put_object, path, data, file.content_type or "image/jpeg")
        fid = f"kyc_{uuid.uuid4().hex[:12]}"
        await db.files.insert_one({
            "id": fid, "storage_path": res["path"], "content_type": file.content_type or "image/jpeg",
            "original_filename": file.filename, "size": len(data), "owner_driver_id": drv.get("id"),
            "created_at": now_iso(), "is_deleted": False,
        })
        docs[name] = f"/api/driver/files/{fid}"
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {
        "kyc_status": "submitted", "kyc_submitted_at": now_iso(), "kyc_documents": docs, "address": address or drv.get("address"),
    }})
    return {"ok": True, "kyc_status": "submitted"}


@api.get("/driver/calendar")
async def app_driver_calendar(year: Optional[int] = Query(None), month: Optional[int] = Query(None),
                              drv=Depends(current_app_driver)):
    now = today_ist()
    y = year or now.year
    m = month or now.month
    settings = await get_settings()
    first = date(y, m, 1)
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    txns = await db.transactions.find({"driver_id": drv.get("id")}, P).sort("submitted_at", 1).to_list(5000)
    by_date = {}
    for t in txns:
        by_date.setdefault(t["payment_date"], []).append(t)
    rs, today = rent_start(drv), today_ist()
    free = set(drv.get("rent_free_dates") or [])
    free_enabled = bool(settings.get("free_rent_enabled"))
    free_date_str = settings.get("free_rent_date") or today.isoformat()
    free_until = bool(settings.get("free_rent_until", True))
    free_reason = settings.get("free_rent_reason") or "No Rent Day"
    
    joining_date_str = drv.get("joining_date")
    join_free = joining_is_free_day(drv)
    launch_date_str = settings.get("app_launch_date") or "2026-12-01"

    days = []
    for i in range(last.day):
        d = first + timedelta(days=i)
        ds = d.isoformat()
        is_joining_free = bool(join_free and joining_date_str and ds == joining_date_str)
        is_before_joining = bool((joining_date_str and ds < joining_date_str) or (ds < rs and not is_joining_free))
        day_txns = by_date.get(ds, [])
        active = [t for t in day_txns if t["status"] != "rejected"]
        rejected = [t for t in day_txns if t["status"] == "rejected"]
        approved = sum(t["amount"] for t in active if t["status"] == "approved")
        
        is_global_free = _is_date_in_free_rent(ds, settings)
        pt = drv.get("payment_type") or "rent"
        daily_rent = float(drv.get("daily_rent", 0.0) or 0.0) if pt == "rent" else 0.0
        is_pre_launch_past = bool(ds < launch_date_str and ds < today.isoformat() and not active and not rejected)

        if is_before_joining:
            status = "before_joining"
            status_label = "Before Rent Start" if (joining_date_str and ds >= joining_date_str) else "Before Joining (No Rent)"
        elif is_joining_free:
            status = "joining" if not active else ("verified" if approved else "pending")
            status_label = "Joining Day (Free)"
        elif is_global_free or (ds in free):
            status = "rent_free"
            status_label = "No Rent (Free Day)"
        elif any(t["status"] == "pending" for t in active):
            status = "pending"
            status_label = "Pending Verification"
        elif pt == "salary":
            if approved > 0:
                status = "paid"
                status_label = "Collection Paid"
            elif not active and rejected:
                status = "rejected"
                status_label = "Payment Rejected"
            elif is_pre_launch_past:
                status = "pre_launch"
                status_label = "Before App Launch"
            elif ds == today.isoformat():
                status = "due"
                status_label = "Today's Collection Due"
            elif ds < today.isoformat():
                status = "due"
                status_label = "Collection Due"
            else:
                status = "upcoming"
                status_label = "Upcoming"
        elif pt == "commission":
            if approved > 0:
                status = "paid"
                status_label = "Commission Paid"
            elif not active and rejected:
                status = "rejected"
                status_label = "Payment Rejected"
            elif is_pre_launch_past:
                status = "pre_launch"
                status_label = "Before App Launch"
            elif ds == today.isoformat():
                status = "due"
                status_label = "Today's Commission Due"
            elif ds < today.isoformat():
                status = "due"
                status_label = "Commission Due"
            else:
                status = "upcoming"
                status_label = "Upcoming"
        elif approved >= daily_rent and daily_rent > 0:
            status = "paid"
            status_label = "Rent Paid"
        elif approved > 0:
            status = "partial"
            status_label = "Partial Paid"
        elif not active and rejected:
            status = "rejected"
            status_label = "Payment Rejected"
        elif is_pre_launch_past:
            status = "pre_launch"
            status_label = "Before App Launch"
        elif ds < today.isoformat():
            status = "due"
            status_label = "Rent Due"
        elif ds == today.isoformat():
            status = "due"
            status_label = "Today's Rent Due"
        else:
            status = "upcoming"
            status_label = "Upcoming"

        day_reason = ("Before driver's rent start date" if (joining_date_str and ds >= joining_date_str and is_before_joining) else "Before joining date") if is_before_joining else (
            f"App online payments launch on {launch_date_str}" if is_pre_launch_past else (
                free_reason if is_global_free else (
                    rejected[-1].get("rejection_reason") if (status == "rejected" and rejected) else (drv.get("day_statuses") or {}).get(ds, {}).get("reason")
                )
            )
        )

        latest_active = active[-1] if active else None
        receipt_txn = next((t for t in reversed(active) if t.get("file_id")), latest_active)
        receipt_fid = receipt_txn.get("file_id") if receipt_txn else None
        day_platform_shots = {}
        for t in active:
            for p_k, p_fid in (t.get("platform_screenshots") or {}).items():
                if p_k in COMMISSION_PLATFORMS and p_fid:
                    day_platform_shots[p_k] = p_fid

        days.append({
            "date": ds,
            "day": d.day,
            "weekday": d.strftime("%a"),
            "status": status,
            "status_label": status_label,
            "payment_type": pt,
            "commission_pct": float(drv.get("commission_pct") or 50.0) if pt == "commission" else None,
            "is_free": is_before_joining or is_joining_free or is_global_free or is_pre_launch_past or (ds in free),
            "amount": sum(t["amount"] for t in active) if active else 0,
            "daily_rate": 0 if (is_before_joining or is_joining_free or is_global_free or is_pre_launch_past or (ds in free) or pt == "salary") else daily_rent,
            "reason": day_reason,
            "rejection_reason": rejected[-1].get("rejection_reason") if rejected else None,
            "rejected_txn_id": rejected[-1]["id"] if rejected else None,
            "rejected_amount": float(rejected[-1].get("amount") or 0) if rejected else None,
            "utr": latest_active.get("utr") if latest_active else None,
            "method": latest_active.get("method") if latest_active else None,
            "file_id": receipt_fid,
            "receipt_url": f"/api/driver/files/{receipt_fid}" if receipt_fid else None,
            "platform_screenshots": day_platform_shots,
            "platform_screenshot_urls": {k: f"/api/driver/files/{v}" for k, v in day_platform_shots.items()},
            "paid_at": (latest_active.get("verified_at") or latest_active.get("submitted_at")) if latest_active else None,
            "txns": [
                {
                    "id": t["id"],
                    "amount": t["amount"],
                    "utr": t.get("utr"),
                    "method": t.get("method"),
                    "status": t["status"],
                    "file_id": t.get("file_id"),
                    "receipt_url": f"/api/driver/files/{t['file_id']}" if t.get("file_id") else None,
                    "platform_screenshots": t.get("platform_screenshots") or {},
                    "platform_screenshot_urls": {k: f"/api/driver/files/{v}" for k, v in (t.get("platform_screenshots") or {}).items() if v},
                    "paid_at": t.get("verified_at") or t.get("submitted_at"),
                }
                for t in active
            ],
        })

    return {
        "year": y,
        "month": m,
        "month_name": first.strftime("%B"),
        "days": days,
        "payment_type": drv.get("payment_type") or "rent",
        "daily_rent": drv.get("daily_rent", 0.0),
        "salary": drv.get("salary"),
        "commission_pct": drv.get("commission_pct"),
        "free_rent_enabled": free_enabled,
        "free_rent_from_date": settings.get("free_rent_from_date") or settings.get("free_rent_date"),
        "free_rent_to_date": settings.get("free_rent_to_date") or settings.get("free_rent_date"),
        "free_rent_date": settings.get("free_rent_from_date") or settings.get("free_rent_date"),
        "free_rent_reason": free_reason,
        "time_window": "12:00 AM – 11:59 PM (resumes 12:00 AM midnight next day)",
    }


# ================== END DRIVER APP ==================


# ===================== Driver Chat (driver <-> support) =====================
import uuid as _cu
from datetime import datetime as _cdt, timezone as _ctz
from pathlib import Path as _CPath
from fastapi.responses import FileResponse as _CFileResponse

CHAT_DIR = _CPath(__file__).parent / "uploads" / "driver_chat"
CHAT_DIR.mkdir(parents=True, exist_ok=True)
CHAT_MAX = 25 * 1024 * 1024
CHAT_TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif",
              "heic": "image/heic", "pdf": "application/pdf", "mp4": "video/mp4", "mov": "video/quicktime",
              "3gp": "video/3gpp", "webm": "video/webm", "m4a": "audio/mp4", "mp3": "audio/mpeg", "aac": "audio/aac",
              "ogg": "audio/ogg", "oga": "audio/ogg", "wav": "audio/wav", "weba": "audio/webm"}


def _chat_now():
    return _cdt.now(_ctz.utc).isoformat()


async def _chat_save(f, voice: bool):
    fname = f.filename or "file"
    ext = fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
    if ext not in CHAT_TYPES:
        raise HTTPException(400, f"File type .{ext} is not allowed")
    data = await f.read()
    if not data:
        raise HTTPException(400, "Empty file")
    if len(data) > CHAT_MAX:
        raise HTTPException(413, "File too large (max 25 MB)")
    mid, mime = str(_cu.uuid4()), CHAT_TYPES[ext]
    if voice and mime.startswith("video/"):
        mime = "audio/" + mime.split("/")[1]
    (CHAT_DIR / f"{mid}.{ext}").write_bytes(data)
    top = mime.split("/")[0]
    kind = "voice" if voice else (top if top in ("image", "video", "audio") else "file")
    return {"id": mid, "name": fname[:120], "ext": ext, "mime": mime, "size": len(data), "kind": kind}


def _chat_out(m):
    md = m.get("media")
    return {"id": m["id"], "sender": m["sender"], "sender_name": m.get("sender_name"), "body": m.get("body", ""),
            "created_at": m["created_at"],
            "read": m.get("read_by_staff") if m["sender"] == "driver" else m.get("read_by_driver"),
            "media": {k: md[k] for k in ("id", "name", "mime", "size", "kind")} if md else None}


def _chat_file(md):
    p = CHAT_DIR / f"{md['id']}.{md['ext']}"
    if not p.exists():
        raise HTTPException(404, "File missing")
    return _CFileResponse(p, media_type=md["mime"], filename=md["name"])


# ---------- Driver app ----------
@api.get("/driver/chat")
async def driver_chat_list(drv=Depends(current_app_driver)):
    msgs = await db.driver_chat.find({"driver_id": drv["id"]}, {"_id": 0}).sort("created_at", 1).to_list(2000)
    await db.driver_chat.update_many({"driver_id": drv["id"], "sender": "staff", "read_by_driver": False},
                                     {"$set": {"read_by_driver": True}})
    return [_chat_out(m) for m in msgs]


@api.get("/driver/chat-unread")
async def driver_chat_unread(drv=Depends(current_app_driver)):
    n = await db.driver_chat.count_documents({"driver_id": drv["id"], "sender": "staff", "read_by_driver": False})
    return {"unread": n}


@api.post("/driver/chat", status_code=201)
async def driver_chat_send(message: str = Form(""), is_voice: bool = Form(False),
                           file: Optional[UploadFile] = File(None), drv=Depends(current_app_driver)):
    text = (message or "").strip()[:5000]
    media = await _chat_save(file, is_voice) if file is not None and file.filename else None
    if not text and not media:
        raise HTTPException(400, "Empty message")
    m = {"id": str(_cu.uuid4()), "driver_id": drv["id"],
         "driver_code": drv.get("driver_code") or drv.get("code"), "driver_name": drv.get("name"),
         "city": drv.get("city"), "sender": "driver", "sender_name": drv.get("name") or "Driver",
         "body": text, "media": media, "created_at": _chat_now(), "read_by_driver": True, "read_by_staff": False}
    await db.driver_chat.insert_one(dict(m))
    return _chat_out(m)


@api.get("/driver/chat/media/{mid}")
async def driver_chat_media(mid: str, drv=Depends(current_app_driver)):
    m = await db.driver_chat.find_one({"media.id": mid, "driver_id": drv["id"]}, {"_id": 0, "media": 1})
    if not m:
        raise HTTPException(404, "Not found")
    return _chat_file(m["media"])


# ---------- Admin / staff ----------
@api.get("/chats")
async def staff_chat_threads(user=Depends(current_user)):
    pipe = [{"$sort": {"created_at": 1}},
            {"$group": {"_id": "$driver_id", "driver_code": {"$last": "$driver_code"},
                        "driver_name": {"$last": "$driver_name"}, "city": {"$last": "$city"},
                        "last_body": {"$last": "$body"}, "last_kind": {"$last": "$media.kind"},
                        "last_sender": {"$last": "$sender"}, "last_at": {"$last": "$created_at"},
                        "unread": {"$sum": {"$cond": [{"$and": [{"$eq": ["$sender", "driver"]},
                                                                 {"$eq": ["$read_by_staff", False]}]}, 1, 0]}}}},
            {"$sort": {"last_at": -1}}, {"$limit": 500}]
    out = []
    async for r in db.driver_chat.aggregate(pipe):
        r["driver_id"] = r.pop("_id")
        out.append(r)
    return out


@api.get("/chats-unread")
async def staff_chat_unread(user=Depends(current_user)):
    return {"unread": await db.driver_chat.count_documents({"sender": "driver", "read_by_staff": False})}


@api.get("/chats/media/{mid}")
async def staff_chat_media(mid: str, user=Depends(current_user)):
    m = await db.driver_chat.find_one({"media.id": mid}, {"_id": 0, "media": 1})
    if not m:
        raise HTTPException(404, "Not found")
    return _chat_file(m["media"])


@api.get("/chats/{driver_id}")
async def staff_chat_thread(driver_id: str, user=Depends(current_user)):
    drv = await db.drivers.find_one({"id": driver_id}, {"_id": 0, "id": 1, "name": 1, "driver_code": 1, "phone": 1, "city": 1})
    if not drv:
        raise HTTPException(404, "Driver not found")
    msgs = await db.driver_chat.find({"driver_id": driver_id}, {"_id": 0}).sort("created_at", 1).to_list(2000)
    await db.driver_chat.update_many({"driver_id": driver_id, "sender": "driver", "read_by_staff": False},
                                     {"$set": {"read_by_staff": True}})
    return {"driver": drv, "messages": [_chat_out(m) for m in msgs]}


@api.post("/chats/{driver_id}", status_code=201)
async def staff_chat_reply(driver_id: str, message: str = Form(""), is_voice: bool = Form(False),
                           file: Optional[UploadFile] = File(None), user=Depends(require("staff", "accounts", "admin"))):
    drv = await db.drivers.find_one({"id": driver_id}, {"_id": 0, "id": 1, "name": 1, "driver_code": 1, "city": 1})
    if not drv:
        raise HTTPException(404, "Driver not found")
    text = (message or "").strip()[:5000]
    media = await _chat_save(file, is_voice) if file is not None and file.filename else None
    if not text and not media:
        raise HTTPException(400, "Empty message")
    m = {"id": str(_cu.uuid4()), "driver_id": driver_id, "driver_code": drv.get("driver_code"),
         "driver_name": drv.get("name"), "city": drv.get("city"), "sender": "staff",
         "sender_name": (user or {}).get("name") or "Route39 Support", "body": text, "media": media,
         "created_at": _chat_now(), "read_by_driver": False, "read_by_staff": True,
         "staff_id": (user or {}).get("id")}
    await db.driver_chat.insert_one(dict(m))
    return _chat_out(m)
# =================== end Driver Chat ===================


# ===================== Driver Tickets =====================
import re as _tre
from pymongo import ReturnDocument as _TRD

TICKET_STATUSES = ["open", "seen", "in_progress", "pending", "resolved", "not_solved"]
TICKET_CLOSED = {"resolved", "not_solved"}
TICKET_CATEGORIES = ["Rent / Payment", "Vehicle", "Charging", "App issue", "Other"]


async def _tkt_next():
    r = await db.counters.find_one_and_update({"id": "driver_ticket_seq"}, {"$inc": {"tkt_seq": 1}},
                                              upsert=True, return_document=_TRD.AFTER)
    return r["tkt_seq"]


def _tkt_hist(status, by, by_name, note=""):
    return {"status": status, "by": by, "by_name": by_name, "note": note, "at": _chat_now()}


def _tkt_out(t, extra=None):
    keys = ("id", "number", "driver_id", "driver_code", "driver_name", "phone", "city", "category", "subject",
            "description", "status", "history", "created_at", "updated_at")
    o = {k: t.get(k) for k in keys}
    o["has_update"] = not t.get("driver_seen_update", True)
    if extra:
        o.update(extra)
    return o


async def _tkt_msgs(tid):
    msgs = await db.driver_chat.find({"ticket_id": tid}, {"_id": 0}).sort("created_at", 1).to_list(2000)
    return [_chat_out(m) for m in msgs]


async def _tkt_add_msg(t, sender, sender_name, text, media, staff_id=None):
    m = {"id": str(_cu.uuid4()), "ticket_id": t["id"], "driver_id": t["driver_id"], "driver_code": t.get("driver_code"),
         "driver_name": t.get("driver_name"), "city": t.get("city"), "sender": sender, "sender_name": sender_name,
         "body": text, "media": media, "created_at": _chat_now(), "read_by_driver": sender == "driver",
         "read_by_staff": sender == "staff", "staff_id": staff_id}
    await db.driver_chat.insert_one(dict(m))
    return m


# ---------- Driver app ----------
@api.get("/driver/tickets")
async def driver_ticket_list(drv=Depends(current_app_driver)):
    ts = await db.driver_tickets.find({"driver_id": drv["id"]}, {"_id": 0}).sort("updated_at", -1).to_list(500)
    return [_tkt_out(t) for t in ts]


@api.get("/driver/tickets-unread")
async def driver_ticket_unread(drv=Depends(current_app_driver)):
    return {"unread": await db.driver_tickets.count_documents({"driver_id": drv["id"], "driver_seen_update": False})}


@api.post("/driver/tickets", status_code=201)
async def driver_ticket_create(category: str = Form(...), subject: str = Form(...), description: str = Form(""),
                               is_voice: bool = Form(False), file: Optional[UploadFile] = File(None),
                               drv=Depends(current_app_driver)):
    subject = (subject or "").strip()[:150]
    if len(subject) < 3:
        raise HTTPException(400, "Please enter a short subject")
    category = category if category in TICKET_CATEGORIES else "Other"
    media = await _chat_save(file, is_voice) if file is not None and file.filename else None
    seq, now_ = await _tkt_next(), _chat_now()
    name = drv.get("name") or "Driver"
    t = {"id": str(_cu.uuid4()), "seq": seq, "number": f"TKT-{seq:05d}", "driver_id": drv["id"],
         "driver_code": drv.get("driver_code") or drv.get("code"), "driver_name": drv.get("name"),
         "phone": drv.get("phone") or drv.get("mobile"), "city": drv.get("city"), "category": category,
         "subject": subject, "description": (description or "").strip()[:5000], "status": "open",
         "history": [_tkt_hist("open", "driver", name, "Ticket raised")], "created_at": now_, "updated_at": now_,
         "driver_seen_update": True, "staff_unread": True}
    await db.driver_tickets.insert_one(dict(t))
    if media:
        await _tkt_add_msg(t, "driver", name, "", media)
    return _tkt_out(t)


@api.get("/driver/tickets/{tid}")
async def driver_ticket_detail(tid: str, drv=Depends(current_app_driver)):
    t = await db.driver_tickets.find_one({"id": tid, "driver_id": drv["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    msgs = await _tkt_msgs(tid)
    await db.driver_chat.update_many({"ticket_id": tid, "sender": "staff", "read_by_driver": False}, {"$set": {"read_by_driver": True}})
    await db.driver_tickets.update_one({"id": tid}, {"$set": {"driver_seen_update": True}})
    return _tkt_out(t, {"messages": msgs, "has_update": False})


@api.post("/driver/tickets/{tid}/messages", status_code=201)
async def driver_ticket_message(tid: str, message: str = Form(""), is_voice: bool = Form(False),
                                file: Optional[UploadFile] = File(None), drv=Depends(current_app_driver)):
    t = await db.driver_tickets.find_one({"id": tid, "driver_id": drv["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    if t["status"] in TICKET_CLOSED:
        raise HTTPException(400, "This ticket is closed. Reopen it to send a message.")
    text = (message or "").strip()[:5000]
    media = await _chat_save(file, is_voice) if file is not None and file.filename else None
    if not text and not media:
        raise HTTPException(400, "Empty message")
    m = await _tkt_add_msg(t, "driver", drv.get("name") or "Driver", text, media)
    await db.driver_tickets.update_one({"id": tid}, {"$set": {"updated_at": m["created_at"], "staff_unread": True}})
    return _chat_out(m)


@api.post("/driver/tickets/{tid}/reopen")
async def driver_ticket_reopen(tid: str, drv=Depends(current_app_driver)):
    t = await db.driver_tickets.find_one({"id": tid, "driver_id": drv["id"]}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    if t["status"] not in TICKET_CLOSED:
        raise HTTPException(400, "Ticket is already open")
    h = _tkt_hist("open", "driver", drv.get("name") or "Driver", "Reopened by driver")
    await db.driver_tickets.update_one({"id": tid}, {"$set": {"status": "open", "updated_at": h["at"], "staff_unread": True},
                                                      "$push": {"history": h}})
    return _tkt_out(await db.driver_tickets.find_one({"id": tid}, {"_id": 0}))


# ---------- Admin / staff ----------
class _TktStatusIn(BaseModel):
    status: str
    note: str = ""


@api.get("/driver-tickets")
async def staff_ticket_list(status: str = "", q: str = "", user=Depends(current_user)):
    f = {}
    if status and status != "all":
        f["status"] = status
    if q.strip():
        rx = {"$regex": _tre.escape(q.strip()), "$options": "i"}
        f["$or"] = [{"number": rx}, {"driver_name": rx}, {"driver_code": rx}, {"phone": rx}, {"subject": rx}]
    ts = await db.driver_tickets.find(f, {"_id": 0}).sort("updated_at", -1).to_list(500)
    counts = {s: await db.driver_tickets.count_documents({"status": s}) for s in TICKET_STATUSES}
    return {"tickets": [_tkt_out(t, {"staff_unread": t.get("staff_unread", False)}) for t in ts], "counts": counts}


@api.get("/driver-tickets/{tid}")
async def staff_ticket_detail(tid: str, user=Depends(current_user)):
    t = await db.driver_tickets.find_one({"id": tid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    upd, push = {"staff_unread": False}, None
    if t["status"] == "open":
        push = _tkt_hist("seen", "staff", (user or {}).get("name") or "Support", "Seen by support")
        upd.update({"status": "seen", "updated_at": push["at"], "driver_seen_update": False})
    await db.driver_tickets.update_one({"id": tid}, {"$set": upd, **({"$push": {"history": push}} if push else {})})
    await db.driver_chat.update_many({"ticket_id": tid, "sender": "driver", "read_by_staff": False}, {"$set": {"read_by_staff": True}})
    t = await db.driver_tickets.find_one({"id": tid}, {"_id": 0})
    return _tkt_out(t, {"messages": await _tkt_msgs(tid), "staff_unread": False})


@api.post("/driver-tickets/{tid}/status")
async def staff_ticket_status(tid: str, body: _TktStatusIn, user=Depends(require("staff", "accounts", "admin"))):
    if body.status not in TICKET_STATUSES:
        raise HTTPException(400, "Invalid status")
    t = await db.driver_tickets.find_one({"id": tid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    h = _tkt_hist(body.status, "staff", (user or {}).get("name") or "Support", (body.note or "").strip()[:500])
    await db.driver_tickets.update_one({"id": tid}, {"$set": {"status": body.status, "updated_at": h["at"], "driver_seen_update": False},
                                                      "$push": {"history": h}})
    return _tkt_out(await db.driver_tickets.find_one({"id": tid}, {"_id": 0}))


@api.post("/driver-tickets/{tid}/messages", status_code=201)
async def staff_ticket_message(tid: str, message: str = Form(""), is_voice: bool = Form(False),
                               file: Optional[UploadFile] = File(None), user=Depends(require("staff", "accounts", "admin"))):
    t = await db.driver_tickets.find_one({"id": tid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "Ticket not found")
    text = (message or "").strip()[:5000]
    media = await _chat_save(file, is_voice) if file is not None and file.filename else None
    if not text and not media:
        raise HTTPException(400, "Empty message")
    m = await _tkt_add_msg(t, "staff", (user or {}).get("name") or "Route39 Support", text, media, (user or {}).get("id"))
    await db.driver_tickets.update_one({"id": tid}, {"$set": {"updated_at": m["created_at"], "driver_seen_update": False}})
    return _chat_out(m)
# =================== end Driver Tickets ===================


# ===================== Combined days rent =====================
from datetime import date as _cdate, timedelta as _ctd


@api.get("/drivers/{did}/unpaid-dates")
async def driver_unpaid_dates(did: str, month: str, user=Depends(current_user)):
    drv = await get_driver_or_404(did)
    try:
        y, m = map(int, month.split("-"))
        first = _cdate(y, m, 1)
    except Exception:
        raise HTTPException(400, "Invalid month (use YYYY-MM)")
    last = (_cdate(y + 1, 1, 1) if m == 12 else _cdate(y, m + 1, 1)) - _ctd(days=1)
    start = first
    try:
        start = max(start, _cdate.fromisoformat(rent_start(drv)))
    except Exception:
        pass
    if joining_is_free_day(drv) and drv.get("joining_date"):
        try:
            start = max(start, _cdate.fromisoformat(drv["joining_date"]) + _ctd(days=1))
        except Exception:
            pass
    end = min(last, today_ist())
    ds = drv.get("day_statuses") or {}
    txns = await db.transactions.find({"driver_id": drv["id"], "payment_date": {"$gte": first.isoformat(), "$lte": last.isoformat()},
                                       "status": {"$ne": "rejected"}}, {"_id": 0, "payment_date": 1}).to_list(5000)
    taken = {t["payment_date"] for t in txns}
    out, d = [], start
    while d <= end:
        s = d.isoformat()
        if s not in taken and not ds.get(s):
            out.append(s)
        d += _ctd(days=1)
    rent = drv.get("daily_rent") or drv.get("rent_amount") or drv.get("rent") or 0
    return {"month": month, "dates": out, "daily_rent": rent, "rent_start": rent_start(drv)}


class _CombinedTxnIn(BaseModel):
    driver_id: str
    dates: list[str]
    amount: float
    utr: str = ""
    method: str = "UPI"
    remarks: str = ""
    file_id: Optional[str] = None
    vehicle_id: Optional[str] = None


@api.post("/transactions/combined")
async def create_combined_txn(body: _CombinedTxnIn, user=Depends(require("staff", "accounts", "admin"))):
    dates = sorted(set(d.strip() for d in body.dates if d and d.strip()))
    if len(dates) < 2:
        raise HTTPException(400, "Pick at least 2 dates to combine")
    if len(dates) > 62:
        raise HTTPException(400, "You can combine at most 62 days")
    if not body.amount or body.amount <= 0:
        raise HTTPException(400, "Enter the payment amount")
    drv = await get_driver_or_404(body.driver_id)
    settings = await get_settings()
    rs = rent_start(drv)
    ds = drv.get("day_statuses") or {}
    for d in dates:
        try:
            pd = _cdate.fromisoformat(d)
        except ValueError:
            raise HTTPException(400, f"Invalid date {d}")
        if joining_is_free_day(drv) and d <= (drv.get("joining_date") or ""):
            raise HTTPException(400, f"{d}: joining date is rent-free")
        if d < rs:
            raise HTTPException(400, f"{d} is before the driver's rent start date")
        if pd > today_ist() and not settings["allow_future_dates"]:
            raise HTTPException(400, f"{d}: future dates are not enabled")
        if ds.get(d):
            raise HTTPException(400, f"{d} is already marked as {ds[d].get('type')}")
        if await db.transactions.find_one({"driver_id": drv["id"], "payment_date": d, "status": {"$ne": "rejected"}}, {"_id": 1}):
            raise HTTPException(409, f"{d} already has a payment")
    utr = await validate_payment(body.method, body.utr, body.file_id)
    vid = body.vehicle_id or drv.get("current_vehicle_id")
    if not vid:
        raise HTTPException(400, "Select the Vehicle ID used for this payment")
    veh = await db.vehicles.find_one({"vehicle_id": vid}, P)
    if not veh:
        raise HTTPException(400, f"Vehicle {vid} not found")
    n = len(dates)
    per = round(body.amount / n, 2)
    amounts = [per] * (n - 1) + [round(body.amount - per * (n - 1), 2)]
    gid = f"CMB-{uuid.uuid4().hex[:8].upper()}"
    note = f"Combined payment · {n} days · total {inr(body.amount)}"
    remarks = f"{body.remarks.strip()} · {note}" if body.remarks.strip() else note
    ts_now = now_iso()
    out = []
    for d, amt in zip(dates, amounts):
        count = await db.transactions.count_documents({})
        txn = {
            "id": f"TXN-{100001 + count + uuid.uuid4().int % 1000}", "driver_id": drv.get("id"), "driver_name": drv.get("name"),
            "driver_code": drv.get("driver_code"), "vehicle_id": veh["vehicle_id"], "vehicle_no": veh.get("reg_no") or "",
            "city": drv.get("city"), "payment_date": d, "amount": amt, "utr": utr, "method": body.method, "file_id": body.file_id,
            "remarks": remarks, "is_split": False, "status": "pending", "payment_type": "rent", "earnings": None, "due_amount": None,
            "submitted_by": user["id"], "submitted_by_name": user["name"], "submitted_at": ts_now,
            "verified_by": None, "verified_by_name": None, "verified_at": None, "rejection_reason": None,
            "rejection_history": [], "corrections": [], "version": 1,
            "group_id": gid, "group_dates": dates, "group_total": body.amount,
        }
        while await db.transactions.find_one({"id": txn["id"]}):
            txn["id"] = f"TXN-{uuid.uuid4().hex[:6].upper()}"
        await db.transactions.insert_one(txn)
        txn.pop("_id", None)
        out.append(txn)
    await audit(user, "Combined payment submitted", "transaction", out[0]["id"], None,
                f"{inr(body.amount)} · {n} days ({dates[0]} to {dates[-1]}) · UTR {utr} · {body.method} · {gid}", drv.get("id"))
    return {"group_id": gid, "transactions": out}
# =================== end Combined days rent ===================


app.include_router(api)
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=[
        "http://localhost",
        "capacitor://localhost",
        "http://localhost:3000",
        "http://localhost:3001",
        "http://localhost:3002",
        "http://localhost:3007",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3001",
        "http://127.0.0.1:3002",
        "http://127.0.0.1:3007",
        "https://myvolt.attendy.in",
        "http://myvolt.attendy.in",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$|^capacitor://.*$",
    allow_methods=["*"],
    allow_headers=["*"],
)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')


async def migrate_passwords():
    default_hash = hash_password(DEFAULT_PASSWORD)
    res = await db.users.update_many(
        {"$or": [{"password_hash": {"$exists": False}}, {"password_hash": None}, {"password_hash": ""}]},
        {"$set": {"password_hash": default_hash}},
    )
    if res.modified_count:
        logger.info("Migrated default passwords for %d user(s)", res.modified_count)
    for su in SEED_USERS:
        await db.users.update_one(
            {"id": su["id"], "$or": [{"mobile": {"$exists": False}}, {"mobile": None}, {"mobile": ""}]},
            {"$set": {"mobile": su["mobile"]}},
        )
    missing = await db.users.find(
        {"$or": [{"mobile": {"$exists": False}}, {"mobile": None}, {"mobile": ""}]},
        {"_id": 0, "id": 1},
    ).to_list(1000)
    seq = 1
    for u in missing:
        while True:
            cand = f"984509{seq:04d}"
            seq += 1
            if not await db.users.find_one({"mobile": cand}):
                await db.users.update_one({"id": u["id"]}, {"$set": {"mobile": cand}})
                break


async def run_seed():
    try:
        await asyncio.to_thread(storage.init_storage)
        await seed(db, storage.put_object, APP_NAME)
        logger.info("Seed complete")
    except Exception as e:
        logger.error("Seed failed: %s", e)
    try:
        await migrate_passwords()
    except Exception as e:
        logger.error("Password migration failed: %s", e)
    try:
        await migrate_ids()
        await db.drivers.update_many({"package": {"$exists": True}}, {"$unset": {"package": ""}})
        logger.info("Driver/vehicle ID migration complete")
    except Exception as e:
        logger.error("ID migration failed: %s", e)


@app.on_event("startup")
async def startup():
    app.state.index_task = asyncio.create_task(ensure_indexes())
    app.state.seed_task = asyncio.create_task(run_seed())


@app.on_event("shutdown")
async def shutdown_db_client():
    for t in (app.state.index_task, app.state.seed_task):
        t.cancel()
        with suppress(asyncio.CancelledError):
            await t
    client.close()
