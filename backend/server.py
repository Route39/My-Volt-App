import asyncio
from fastapi.responses import JSONResponse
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
from pymongo import ASCENDING, DESCENDING, IndexModel, ReturnDocument, UpdateOne, UpdateMany
from pymongo.errors import DuplicateKeyError, BulkWriteError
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
        IndexModel(
            [("utr_key", ASCENDING)],
            name="utr_key_unique",
            unique=True,
            partialFilterExpression={"utr_key": {"$type": "string", "$gt": ""}},
        ),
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
    "driver_payment_orders": [
        IndexModel([("id", ASCENDING)], name="dpo_id", unique=True),
        IndexModel([("driver_id", ASCENDING), ("status", ASCENDING), ("created_at", DESCENDING)], name="dpo_drv_status"),
        IndexModel([("gateway_order_id", ASCENDING)], name="dpo_gw_order"),
    ],
}


async def ensure_indexes() -> None:
    try:
        await migrate_utr_keys()
    except Exception as exc:
        logger.error("migrate_utr_keys failed: %s", exc)
    for collection, models in INDEXES.items():
        for model in models:
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:
                logger.error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)


app = FastAPI()


@app.middleware("http")
async def _catch_all_errors(request, call_next):
    try:
        return await call_next(request)
    except Exception:
        import logging
        logging.getLogger("myvolt").exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. Please try again."})
api = APIRouter(prefix="/api")
P = {"_id": 0}
USER_P = {"_id": 0, "password_hash": 0, "sessions": 0}
JWT_SECRET = os.environ.get("JWT_SECRET", "").strip()
if not JWT_SECRET or JWT_SECRET == "route39-myvolt-jwt-secret-key-2026":
    raise RuntimeError("JWT_SECRET missing or insecure in backend/.env")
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
SESSION_COOKIE = "r39_session"
SESSION_DAYS = 7
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "1") != "0"


def _sid_hash(sid: str) -> str:
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()


async def create_session(user: dict) -> str:
    sid = secrets.token_urlsafe(32)
    rec = {"sid_hash": _sid_hash(sid), "created_at": now_iso(), "revoked": False,
           "expires_at": (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat()}
    # Stored inside the user's own record (users.sessions) - keeps the last 10 logins
    await db.users.update_one({"id": user["id"]}, {"$push": {"sessions": {"$each": [rec], "$slice": -10}}})
    return sid


def set_session_cookie(response: Response, sid: str):
    response.set_cookie(SESSION_COOKIE, sid, httponly=True, secure=COOKIE_SECURE, samesite="lax",
                        max_age=SESSION_DAYS * 86400, path="/")


async def current_user(request: Request, authorization: Optional[str] = Header(None)):
    sid = request.cookies.get(SESSION_COOKIE)
    if sid:
        su = await db.users.find_one({"sessions": {"$elemMatch": {"sid_hash": _sid_hash(sid), "revoked": False}}},
                                     {"_id": 0, "id": 1, "sessions.$": 1})
        sess = ((su or {}).get("sessions") or [None])[0]
        if not sess or (sess.get("expires_at") or "") < now_iso():
            raise HTTPException(401, "Session expired. Please sign in again.")
        uid = su.get("id")
    else:
        raise HTTPException(401, "Sign in to continue")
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
        "free_rent_reason": "No Rent Day",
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
    new_password: str = Field(min_length=8)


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
    relieving_date: Optional[str] = None
    relieving_reason: Optional[str] = None
    rejoin_reason: Optional[str] = None
    rejoin_date: Optional[str] = None
    daily_rent: Optional[float] = 0.0
    payment_type: Literal["rent", "commission", "salary"] = "rent"
    salary: Optional[float] = None
    commission_pct: Optional[float] = None
    status: Literal["Active", "Inactive", "Suspended"] = "Active"
    rent_free_dates: List[str] = []
    supervisor_id: Optional[str] = None


    @field_validator("name", mode="before")
    def _upper_name(cls, v):
        return re.sub(r"\s+", " ", str(v or "").strip()).upper()


class DriverCreate(DriverIn):
    driver_code: Optional[str] = None
    current_vehicle_id: Optional[str] = None
    vehicle_no: Optional[str] = ""

    @field_validator("driver_code", "current_vehicle_id", "vehicle_no", mode="before")
    def _upper_codes(cls, v):
        return str(v).strip().upper() if isinstance(v, str) else v


class DriverUpdate(DriverIn):
    driver_code: Optional[str] = None
    current_vehicle_id: Optional[str] = None
    vehicle_no: Optional[str] = None

    @field_validator("driver_code", "current_vehicle_id", "vehicle_no", mode="before")
    def _upper_codes(cls, v):
        return str(v).strip().upper() if isinstance(v, str) else v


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
    supervisor_id: Optional[str] = None

    @field_validator("reg_no", "vehicle_id", mode="before")
    def _upper_reg(cls, v):
        return str(v).strip().upper() if isinstance(v, str) else v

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
    payment_type: Literal["rent", "commission", "salary", "vehicle_issue"] = "rent"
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
    payment_type: Optional[Literal["rent", "commission", "salary", "vehicle_issue"]] = None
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
    has_status: Optional[bool] = None
    has_rental_status: Optional[bool] = None
    has_rental_ends: Optional[bool] = None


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
async def login(body: LoginIn, response: Response):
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
    attempt_key = "staff:" + u["id"]
    await db.login_attempts.delete_one({"identifier": attempt_key, "locked_until": {"$lte": now_iso()}})
    await db.login_attempts.update_one(
        {"identifier": attempt_key},
        {"$inc": {"count": 1},
         "$setOnInsert": {"locked_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}},
        upsert=True)
    attempt = await db.login_attempts.find_one({"identifier": attempt_key}, P)
    if (attempt or {}).get("count", 0) > 5:
        raise HTTPException(429, "Too many failed attempts. Please try again in 15 minutes.")
    if not verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "Incorrect password. Please try again or ask your Admin to reset your password.")
    await db.login_attempts.delete_one({"identifier": attempt_key})
    await audit(u, "User signed in", "user", u["id"], None, u.get("mobile") or u.get("email") or u["id"])
    clean_user = {k: v for k, v in u.items() if k not in ("password_hash", "sessions")}
    set_session_cookie(response, await create_session(u))
    return {"user": clean_user}


@api.post("/auth/logout")
async def logout(request: Request, response: Response, user=Depends(current_user)):
    sid = request.cookies.get(SESSION_COOKIE)
    if sid:
        await db.users.update_one({"sessions.sid_hash": _sid_hash(sid)},
                                  {"$set": {"sessions.$.revoked": True, "sessions.$.revoked_at": now_iso()}})
    response.delete_cookie(SESSION_COOKIE, path="/")
    await audit(user, "User signed out", "user", user["id"], None, user.get("mobile") or user.get("email") or user["id"])
    return {"ok": True}


@api.post("/auth/change-password")
async def change_password(body: ChangePasswordIn, request: Request, user=Depends(current_user)):
    full = await db.users.find_one({"id": user["id"]}, P)
    current_hash = (full or {}).get("password_hash") or hash_password(DEFAULT_PASSWORD)
    if not verify_password(body.current_password, current_hash):
        raise HTTPException(400, "Current password is incorrect")
    await db.users.update_one({"id": user["id"]}, {"$set": {"password_hash": hash_password(body.new_password)}})
    current_sid_hash = _sid_hash(request.cookies.get(SESSION_COOKIE))
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"sessions.$[s].revoked": True, "sessions.$[s].revoked_at": now_iso()}},
        array_filters=[{"s.sid_hash": {"$ne": current_sid_hash}, "s.revoked": False}],
    )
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
    if raw_pw and len(raw_pw) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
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
async def update_user(uid: str, body: UserIn, request: Request, user=Depends(require("admin"))):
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
    if raw_pw and len(raw_pw) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    new = {**body.model_dump(exclude={"password"}), "mobile": mobile, "email": email}
    update_set = dict(new)
    if raw_pw:
        update_set["password_hash"] = hash_password(raw_pw)
    await db.users.update_one({"id": uid}, {"$set": update_set})
    for k in ["name", "mobile", "email", "role", "active"]:
        if old.get(k) != new[k]:
            await audit(user, "User information changed", "user", uid, f"{k}: {old.get(k)}", f"{k}: {new[k]}")
    if raw_pw:
        current_sid_hash = _sid_hash(request.cookies.get(SESSION_COOKIE) or "")
        await db.users.update_one(
            {"id": uid, "sessions": {"$exists": True}},
            {"$set": {"sessions.$[s].revoked": True, "sessions.$[s].revoked_at": now_iso()}},
            array_filters=[{"s.sid_hash": {"$ne": current_sid_hash}, "s.revoked": False}],
        )
        await audit(user, "User password reset", "user", uid, None, "Password reset by admin")
    return await db.users.find_one({"id": uid}, USER_P)


@api.delete("/users/{uid}")
async def delete_user(uid: str, user=Depends(require("admin"))):
    if uid == user["id"]:
        raise HTTPException(400, "You cannot delete your own admin account")
    target = await db.users.find_one({"id": uid}, USER_P)
    if not target:
        raise HTTPException(404, "User not found")
    if target.get("role") == "admin" and target.get("active", True):
        other_admins = await db.users.count_documents({"id": {"$ne": uid}, "role": "admin", "active": True})
        if other_admins == 0:
            raise HTTPException(400, "Cannot delete the last active admin user")
    await db.users.delete_one({"id": uid})
    await db.user_state.delete_many({"user_id": uid})
    await audit(user, "User deleted", "user", uid, f"{target.get('name')} · {target.get('mobile')} ({target.get('role')})", None)
    return {"ok": True, "id": uid}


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


def _is_driver_relieved_on(drv, ds: str) -> bool:
    if not ds:
        return False
    for p in (drv.get("inactive_periods") or []):
        r0 = p.get("relieving_date")
        r1 = p.get("rejoin_date")
        if r0 and ds >= r0 and (not r1 or ds < r1):
            return True
    if drv.get("status") == "Inactive":
        rel = (drv.get("relieving_date") or "").strip() or (drv.get("inactive_since") or "").strip()[:10] or today_ist().isoformat()
        rej = (drv.get("rejoin_date") or "").strip()
        if ds >= rel and (not rej or rej <= rel or ds < rej):
            return True
    return False


ATTENDANCE_START = "2026-12-17"  # from this date, a day is Absent unless a supervisor marks Present


ATTENDANCE_ENABLED = True  # attendance-based rent enabled


def _absent_dates(drv) -> set:
    if not ATTENDANCE_ENABLED:
        return set()
    att = drv.get("attendance") or {}
    # Default = Present. Only explicitly marked Absent days are rent-free.
    return {k for k, v in att.items() if k >= ATTENDANCE_START and (v or {}).get("status") == "absent"}


def _attendance_unmarked(drv, ds) -> bool:
    # Default = Present, so nothing is "unmarked" any more.
    return False
    if not ATTENDANCE_ENABLED:
        return False
    if ds < ATTENDANCE_START or ds > today_ist().isoformat():
        return False
    if ((drv.get("attendance") or {}).get(ds) or {}).get("status"):
        return False
    if ds in (drv.get("week_off_dates") or []) or ds in (drv.get("rent_free_dates") or []):
        return False
    return ((drv.get("day_statuses") or {}).get(ds) or {}).get("type") is None


def _driver_free_dates(drv) -> set:
    free = set(drv.get("rent_free_dates") or [])
    free.update(_absent_dates(drv))
    free.update(drv.get("week_off_dates") or [])
    for k, v in (drv.get("day_statuses") or {}).items():
        if isinstance(v, dict) and v.get("no_ride"):
            free.add(k)
    if joining_is_free_day(drv) and drv.get("joining_date"):
        free.add(drv["joining_date"])
    return free


def _driver_started_on(drv, ds: str) -> bool:
    rs = rent_start(drv)
    if joining_is_free_day(drv) and drv.get("joining_date"):
        try:
            join_next = (date.fromisoformat(drv["joining_date"]) + timedelta(days=1)).isoformat()
            return ds >= max(rs, join_next)
        except ValueError:
            pass
    return ds >= rs



class _RentTxnView:
    """Transactions view for RENT maths: hides Vehicle Issue charges (verified separately in Accounts)."""
    _EXCL = {"payment_type": {"$ne": "vehicle_issue"}}

    def _f(self, f):
        return {"$and": [f, self._EXCL]} if f else dict(self._EXCL)

    def find(self, f=None, *a, **k):
        return db.transactions.find(self._f(f), *a, **k)

    def aggregate(self, pipeline, *a, **k):
        return db.transactions.aggregate([{"$match": self._EXCL}] + list(pipeline), *a, **k)


rent_txns = _RentTxnView()

def _plan_on(drv, ds: str) -> str:
    cur = drv.get("payment_type") or "rent"
    hist = sorted(drv.get("plan_history") or [], key=lambda h: h.get("from") or "")
    if not hist:
        return cur
    plan = hist[0].get("prev") or cur
    for h in hist:
        if (h.get("from") or "") <= ds:
            plan = h.get("plan") or plan
    return plan


def expected_between(drv, start: date, end: date, settings: Optional[dict] = None) -> float:
    if (drv.get("payment_type") or "rent") != "rent" and not drv.get("plan_history"):
        return 0.0
    if drv.get("status") == "Suspended":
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
    free = _driver_free_dates(drv)
    over = drv.get("day_expected") or {}
    adj_by_date = {}
    for a in drv.get("adjustments") or []:
        ad = a.get("date")
        if ad:
            adj_by_date[ad] = adj_by_date.get(ad, 0.0) + float(a.get("amount") or 0.0)
    daily_rate = float(drv.get("daily_rent") or 0.0)
    total = 0.0
    for i in range((end - s).days + 1):
        d = (s + timedelta(days=i)).isoformat()
        if d in free or _is_driver_relieved_on(drv, d) or (settings and _is_date_in_free_rent(d, settings)):
            continue
        if _plan_on(drv, d) != "rent":
            day_base = float(over.get(d, 0.0))
        else:
            day_base = float(over[d]) if d in over else daily_rate
        total += max(day_base - adj_by_date.get(d, 0.0), 0.0)
    return round(total, 2)


def summarize(drv, txns, start: date, end: date, settings: Optional[dict] = None):
    end = min(end, today_ist())
    s, e = start.isoformat(), end.isoformat()
    join_str = drv.get("joining_date") or s
    inrange = [t for t in txns if min(join_str, s) <= t["payment_date"] <= e]
    verified = sum(t["amount"] for t in inrange if t["status"] == "approved")
    pending = sum(t["amount"] for t in inrange if t["status"] == "pending")
    expected = expected_between(drv, start, end, settings)
    return {"expected": expected, "submitted": verified + pending, "verified": verified, "pending": pending,
            "rejected_count": sum(1 for t in inrange if t["status"] == "rejected"),
            "outstanding": round(max(expected - verified, 0.0), 2),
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
    await renumber_driver_codes()
    f = driver_filter(q)
    cq = city_query_filter(city)
    if cq:
        f["city"] = cq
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
        headers = [
            "DRIVER ID", "DRIVER NAME", "PHONE NUMBER", "CITY", "STATUS", "PLAN",
            "VEHICLE", "JOINING DATE", "RELIEVING DATE", "RELIEVING REASON", "REJOIN DATE", "DAILY RENT (₹)",
        ]
        rows = [
            [
                d.get("driver_code"),
                d.get("name"),
                d.get("mobile"),
                d.get("city"),
                d.get("status") or "Active",
                d.get("payment_type") or "rent",
                d.get("current_vehicle_id") or d.get("vehicle_no") or "—",
                d.get("joining_date"),
                d.get("relieving_date") or "—",
                d.get("relieving_reason") or "—",
                d.get("rejoin_date") or "—",
                d.get("daily_rent"),
            ]
            for d in drivers
        ]
        kind_name = "inactive_drivers" if status == "Inactive" else "drivers"
        title_str = f"Inactive Drivers List – {len(drivers)} drivers" if status == "Inactive" else "Drivers Master"
        return await xlsx_response(
            kind_name,
            title_str,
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
    txns = await rent_txns.find({"driver_id": did}, P).to_list(5000)
    drv["summary"] = summarize(drv, txns, date.fromisoformat(rent_start(drv)), today_ist())
    return await enrich_driver(drv)


DRIVER_CODE_RX = re.compile(r"^[A-Z0-9][A-Z0-9/_-]{1,29}$")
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
    data["relieving_date"] = (data.get("relieving_date") or "").strip() or None
    data["relieving_reason"] = (data.get("relieving_reason") or "").strip() or None
    data["rejoin_date"] = (data.get("rejoin_date") or "").strip() or None
    data.update(await _supervisor_fields(data.get("supervisor_id")))
    for dk in ("joining_date", "handover_date", "rent_start_date", "relieving_date", "rejoin_date"):
        if data.get(dk):
            try:
                date.fromisoformat(data[dk])
            except ValueError:
                raise HTTPException(400, f"Invalid {dk.replace('_', ' ')} format; expected YYYY-MM-DD")
    if data["relieving_date"]:
        if not data["relieving_reason"] or len(data["relieving_reason"]) < 2:
            raise HTTPException(400, "Relieving reason is required when relieving date is entered")
        if data.get("status") != "Inactive":
            raise HTTPException(400, "Please mark this driver as Inactive before saving with a relieving date")
        data["inactive_since"] = now_iso()
    elif data.get("status") == "Inactive":
        data["relieving_date"] = today_ist().isoformat()
        data["inactive_since"] = now_iso()
        if not data["relieving_reason"]:
            data["relieving_reason"] = "Marked Inactive"
    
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
        if not DRIVER_CODE_RX.match(code):
            raise HTTPException(400, "Driver ID must be 2–30 characters (letters, numbers, -, _, / — e.g. DR0001)")
        if await db.drivers.find_one({"driver_code": code}):
            raise HTTPException(409, f"Driver ID {code} is already used")
    else:
        code = await next_code("driver", city_prefix(data["city"]))
    stored_veh_no = (body.vehicle_no or "").strip().upper() if body.vehicle_no else ""
    doc = {"id": new_driver_id, "driver_code": code, **({"custom_driver_code": True} if body.driver_code else {}),
           **data, "vehicle_no": stored_veh_no, "current_vehicle_id": None, "adjustments": [], "inactive_periods": [], "created_at": now_iso()}
    await db.drivers.insert_one(doc)
    doc.pop("_id", None)
    await audit(user, "Driver created", "driver", doc["id"], None,
                f"{code} · {doc['name']} · {inr(doc['daily_rent'])}/day{' · ID override' if body.driver_code else ''}", doc["id"])
    if body.current_vehicle_id:
        await assign_vehicle(doc, body.current_vehicle_id, user, "Initial assignment")
    await renumber_driver_codes()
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
    new["relieving_date"] = (new.get("relieving_date") or "").strip() or None
    new["relieving_reason"] = (new.get("relieving_reason") or "").strip() or None
    new["rejoin_date"] = (new.get("rejoin_date") or "").strip() or None
    new["rejoin_reason"] = (new.get("rejoin_reason") or "").strip() or None
    new.update(await _supervisor_fields(new.get("supervisor_id")))
    for dk in ("joining_date", "handover_date", "rent_start_date", "relieving_date", "rejoin_date"):
        if new.get(dk):
            try:
                date.fromisoformat(new[dk])
            except ValueError:
                raise HTTPException(400, f"Invalid {dk.replace('_', ' ')} format; expected YYYY-MM-DD")

    old_status = old.get("status")
    was_inactive = old_status == "Inactive"
    inactive_periods = list(old.get("inactive_periods") or [])
    rejoin_dt_val = new.get("rejoin_date")
    is_rejoining = bool(rejoin_dt_val and (was_inactive or rejoin_dt_val != old.get("rejoin_date")))
    activating_from_inactive = bool(was_inactive and new.get("status") == "Active")

    if is_rejoining:
        if new.get("status") != "Active":
            raise HTTPException(400, "Please mark this driver as Active before saving with a rejoin date")
        last_rel_hist = inactive_periods[-1].get("relieving_date") if inactive_periods else None
        rel_ref = new.get("relieving_date") or old.get("relieving_date") or old.get("last_relieving_date") or last_rel_hist
        if was_inactive and rel_ref and rejoin_dt_val < rel_ref:
            raise HTTPException(400, "Rejoin date cannot be earlier than relieving date")
        if was_inactive:
            rel_prev = old.get("relieving_date") or new.get("relieving_date") or ((old.get("inactive_since") or "").strip()[:10] or None)
            if rel_prev:
                entry = {
                    "relieving_date": rel_prev,
                    "relieving_reason": old.get("relieving_reason") or new.get("relieving_reason") or "",
                    "rejoin_date": rejoin_dt_val,
                    "rejoin_reason": new.get("rejoin_reason") or "",
                    "rejoined_at": now_iso(),
                }
                if not any(p.get("relieving_date") == rel_prev and p.get("rejoin_date") == rejoin_dt_val for p in inactive_periods):
                    inactive_periods.append(entry)
            new["last_relieving_date"] = rel_prev
            new["last_relieving_reason"] = old.get("relieving_reason") or new.get("relieving_reason")
            new["relieving_date"] = None
            new["relieving_reason"] = None
        elif inactive_periods:
            prev_rel = inactive_periods[-1].get("relieving_date")
            if prev_rel and rejoin_dt_val < prev_rel:
                raise HTTPException(400, "Rejoin date cannot be earlier than relieving date")
            inactive_periods[-1] = {
                **inactive_periods[-1],
                "rejoin_date": rejoin_dt_val,
                "rejoin_reason": new.get("rejoin_reason") or "",
                "rejoined_at": now_iso(),
            }
    elif activating_from_inactive:
        # Activated without explicit rejoin_date -> archive open relieving period if present using today's IST date
        rel_prev = old.get("relieving_date") or new.get("relieving_date") or ((old.get("inactive_since") or "").strip()[:10] or None)
        if rel_prev:
            eff_rejoin = today_ist().isoformat()
            entry = {
                "relieving_date": rel_prev,
                "relieving_reason": old.get("relieving_reason") or new.get("relieving_reason") or "",
                "rejoin_date": eff_rejoin,
                "rejoin_reason": new.get("rejoin_reason") or "",
                "rejoined_at": now_iso(),
            }
            if not any(p.get("relieving_date") == rel_prev and p.get("rejoin_date") == eff_rejoin for p in inactive_periods):
                inactive_periods.append(entry)
            new["last_relieving_date"] = rel_prev
            new["last_relieving_reason"] = old.get("relieving_reason") or new.get("relieving_reason")
            new["rejoin_date"] = eff_rejoin
            new["relieving_date"] = None
            new["relieving_reason"] = None
    elif new["relieving_date"]:
        if not new["relieving_reason"] or len(new["relieving_reason"]) < 2:
            raise HTTPException(400, "Relieving reason is required when relieving date is entered")
        if new.get("status") != "Inactive":
            raise HTTPException(400, "Please mark this driver as Inactive before saving with a relieving date")
        new["inactive_since"] = old.get("inactive_since") or now_iso()
        if not was_inactive and new.get("rejoin_date") == old.get("rejoin_date"):
            # Clear prior cycle rejoin_date when starting a fresh relieving period
            new["rejoin_date"] = None
    elif new.get("status") == "Inactive":
        new["relieving_date"] = old.get("relieving_date") or today_ist().isoformat()
        new["inactive_since"] = old.get("inactive_since") or now_iso()
        if not new["relieving_reason"]:
            new["relieving_reason"] = old.get("relieving_reason") or "Marked Inactive"
        if not was_inactive and new.get("rejoin_date") == old.get("rejoin_date"):
            new["rejoin_date"] = None

    new["inactive_periods"] = inactive_periods

    old_pt = old.get("payment_type") or "rent"
    new_pt = new.get("payment_type") or old_pt
    if new_pt != old_pt:
        plan_from = rejoin_dt_val if (is_rejoining and rejoin_dt_val) else today_ist().isoformat()
        hist = list(old.get("plan_history") or [])
        hist.append({"from": plan_from, "plan": new_pt, "prev": old_pt, "at": now_iso(), "by": user.get("name")})
        new["plan_history"] = hist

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
        if not DRIVER_CODE_RX.match(code):
            raise HTTPException(400, "Driver ID must be 2–30 characters (letters, numbers, -, _, / — e.g. DR0001)")
        clash = await db.drivers.find_one({"driver_code": code, "id": {"$ne": did}})
        if clash:
            raise HTTPException(409, f"Driver ID {code} is already used by {clash.get('name')}")
        new["driver_code"] = code
        new["custom_driver_code"] = True
        await db.transactions.update_many({"driver_id": did}, {"$set": {"driver_code": code}})
    elif "driver_code" in body.model_fields_set and not code and old.get("custom_driver_code"):
        new["custom_driver_code"] = False
    await db.drivers.update_one({"id": did}, {"$set": new})
    if new.get("status") == "Inactive" and not was_inactive and old.get("current_vehicle_id"):
        released_vid = old["current_vehicle_id"]
        await db.vehicle_assignments.update_many(
            {"driver_id": did, "end_at": None},
            {"$set": {"end_at": now_iso(), "ended_by_name": user.get("name"), "reason": "Driver marked inactive"}},
        )
        await db.drivers.update_one({"id": did}, {"$set": {"current_vehicle_id": None, "vehicle_no": ""}})
        await audit(user, "Vehicle released (driver inactive)", "driver", did, released_vid, "none", did)
    for k, v in new.items():
        if k in ("app_package_name", "inactive_periods"):
            continue
        if old.get(k) != v:
            action = "Rental amount changed" if k == "daily_rent" else "Driver information changed"
            await audit(user, action, "driver", did, f"{k}: {old.get(k)}", f"{k}: {v}", did)
    if new.get("status") == "Inactive" and (old_status != "Inactive" or (new.get("relieving_date") and new.get("relieving_date") != old.get("relieving_date"))):
        await audit(user, "Driver relieved / marked inactive", "driver", did, old_status,
                    f"Inactive from {new.get('relieving_date') or 'today'} · Reason: {new.get('relieving_reason') or '—'}", did)
    elif was_inactive and new.get("status") == "Active":
        await audit(user, "Driver rejoined", "driver", did, f"Inactive ({old.get('relieving_date') or '—'})",
                    f"Active · Rejoin Date: {new.get('rejoin_date') or 'today'}", did)
    if vehicle_field_provided and target_vid != old.get("current_vehicle_id"):
        drv_now = await get_driver_or_404(did)
        await assign_vehicle(drv_now, target_vid, user, "Updated from Driver Profile")
    await renumber_driver_codes()
    return await get_driver(did, user)


class InactivePeriodIn(BaseModel):
    relieving_date: str
    relieving_reason: Optional[str] = ""
    rejoin_date: str
    rejoin_reason: Optional[str] = ""


class InactivePeriodsBody(BaseModel):
    periods: list[InactivePeriodIn]


@api.put("/drivers/{did}/inactive-periods")
async def update_inactive_periods(did: str, body: InactivePeriodsBody, user=Depends(require("staff", "accounts", "admin"))):
    await get_driver_or_404(did)
    who = (user.get("name") or user.get("email")) if isinstance(user, dict) else None
    out, prev_end = [], None
    for x in sorted(body.periods, key=lambda q: q.relieving_date):
        r0, r1 = x.relieving_date.strip(), x.rejoin_date.strip()
        for v in (r0, r1):
            try:
                date.fromisoformat(v)
            except ValueError:
                raise HTTPException(400, f"Invalid date {v}; expected YYYY-MM-DD")
        if r1 < r0:
            raise HTTPException(400, f"Rejoin date {r1} is before inactive date {r0}")
        if len((x.relieving_reason or "").strip()) < 2 or len((x.rejoin_reason or "").strip()) < 2:
            raise HTTPException(400, "Inactive reason and rejoin reason are required")
        if prev_end and r0 < prev_end:
            raise HTTPException(400, f"Inactive period starting {r0} overlaps the previous one")
        prev_end = r1
        out.append({"relieving_date": r0, "relieving_reason": (x.relieving_reason or "").strip(),
                    "rejoin_date": r1, "rejoin_reason": (x.rejoin_reason or "").strip(),
                    "edited_at": now_iso(), "edited_by": who})
    await db.drivers.update_one({"id": did}, {"$set": {"inactive_periods": out}})
    return {"ok": True, "inactive_periods": out}


@api.delete("/drivers/{did}")
async def delete_driver(did: str, user=Depends(require("staff", "admin"))):
    drv = await get_driver_or_404(did)
    ts = now_iso()
    vid = drv.get("current_vehicle_id")
    if vid:
        await db.vehicles.update_one({"vehicle_id": vid}, {"$set": {"rental_status": "available"}})
    await db.vehicle_assignments.update_many({"driver_id": did, "end_at": None}, {"$set": {"end_at": ts, "ended_by_name": user["name"]}})
    await db.drivers.delete_one({"id": did})
    await db.transactions.delete_many({"driver_id": did})
    await db.notifications.delete_many({"driver_id": did})
    await renumber_driver_codes()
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
        return {"$regex": r"^\s*(bengaluru|bangalore|blr)\s*$", "$options": "i"}
    if cl in ("tirupur", "tiruppur"):
        return {"$regex": r"^\s*(tiruppur|tirupur)\s*$", "$options": "i"}
    if cl in ("chennai", "madras", "chn"):
        return {"$regex": r"^\s*(chennai|madras|chn)\s*$", "$options": "i"}
    if cl in ("coimbatore", "cbe"):
        return {"$regex": r"^\s*(coimbatore|cbe)\s*$", "$options": "i"}
    if cl in ("hyderabad", "hyd"):
        return {"$regex": r"^\s*(hyderabad|hyd)\s*$", "$options": "i"}
    return {"$regex": r"^\s*" + re.escape(c) + r"\s*$", "$options": "i"}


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


async def renumber_driver_codes():
    drivers = await db.drivers.find(
        {},
        {"_id": 0, "id": 1, "city": 1, "joining_date": 1, "created_at": 1, "driver_code": 1, "legacy_driver_code": 1, "custom_driver_code": 1},
    ).to_list(50000)
    global_custom = {d["driver_code"] for d in drivers if d.get("custom_driver_code") and d.get("driver_code")}
    groups = {}
    for d in drivers:
        groups.setdefault(city_prefix(d.get("city") or ""), []).append(d)
    for prefix, lst in groups.items():
        std_rx = re.compile(rf"^(?:{re.escape(prefix)}|BLR|CHN|CBE|TPR|HYD|BEN|GEN)-(?:D-)?\d*$", re.IGNORECASE)
        std_lst = [
            d for d in lst
            if not d.get("custom_driver_code") and (not d.get("driver_code") or std_rx.match((d.get("driver_code") or "").strip()))
        ]
        if not std_lst:
            continue
        taken = global_custom | {d["driver_code"] for d in lst if d not in std_lst and d.get("driver_code")}
        std_lst.sort(key=lambda d: (d.get("joining_date") or "9999-12-31", d.get("created_at") or "", d["id"]))
        target = {}
        seq = 0
        for d in std_lst:
            while True:
                seq += 1
                cand = f"{prefix}-D-{seq:03d}"
                if cand not in taken:
                    taken.add(cand)
                    target[d["id"]] = cand
                    break
        todo = [d for d in std_lst if d.get("driver_code") != target[d["id"]]]
        for d in todo:
            st = {"driver_code": f"TMP-{d['id']}"}
            if not d.get("legacy_driver_code"):
                st["legacy_driver_code"] = d.get("driver_code") or ""
            await db.drivers.update_one({"id": d["id"]}, {"$set": st})
        for d in todo:
            code = target[d["id"]]
            await db.drivers.update_one({"id": d["id"]}, {"$set": {"driver_code": code}})
            await db.transactions.update_many({"driver_id": d["id"]}, {"$set": {"driver_code": code}})
            await db.tickets.update_many({"driver_id": d["id"]}, {"$set": {"driver_code": code}})
            await db.driver_messages.update_many({"driver_id": d["id"]}, {"$set": {"driver_code": code}})
        await db.counters.update_one({"id": f"driver:{prefix}"}, {"$set": {"seq": seq}}, upsert=True)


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
    stored_reg = reg_no.strip().upper()
    vid = (vehicle_id or "").strip().upper()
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
            "id": str(uuid.uuid4()), "driver_id": drv.get("id"), "vehicle_id": veh.get("vehicle_id"), "reg_no": veh.get("reg_no", ""),
            "prev_vehicle_id": prev, "start_at": ts, "end_at": None, "changed_by": user["id"],
            "changed_by_name": user["name"], "reason": reason.strip()})
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"current_vehicle_id": vehicle_id,
                                                         "vehicle_no": veh.get("reg_no", "") if veh else ""}})
    await audit(user, "Vehicle assignment changed", "driver", drv.get("id"), prev or "none",
                f"{vehicle_id or 'none'}{' · ' + reason.strip() if reason.strip() else ''}", drv.get("id"))


@api.post("/drivers/{did}/assign-vehicle")
async def assign_vehicle_route(did: str, body: AssignIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    await assign_vehicle(drv, (body.vehicle_id or "").strip().upper() or None, user, body.reason)
    return await get_driver(did, user)


@api.get("/vehicles/next-id")
async def vehicle_next_id(city: str = "", user=Depends(current_user)):
    prefix = city_prefix(city or "")
    c = await db.counters.find_one({"id": f"vehicle:{prefix}"}) or {}
    seq = c.get("seq", 0) + 1
    while await db.vehicles.find_one({"vehicle_id": f"{prefix}-{seq:03d}"}):
        seq += 1
    return {"vehicle_id": f"{prefix}-{seq:03d}"}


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
    cq = city_query_filter(city)
    if cq:
        f["city"] = cq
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
    sup = await _supervisor_fields(body.supervisor_id)
    if sup["supervisor_id"]:
        await db.vehicles.update_one({"vehicle_id": doc["vehicle_id"]}, {"$set": sup})
        doc.update(sup)
    await audit(user, "Vehicle created", "vehicle", doc["vehicle_id"], None, f"{doc['reg_no']} · {doc['city']}")
    return doc


@api.put("/vehicles/{vid}")
async def update_vehicle(vid: str, body: VehicleIn, user=Depends(require("staff", "accounts", "admin"))):
    old = await db.vehicles.find_one({"vehicle_id": vid}, P)
    if not old:
        raise HTTPException(404, "Vehicle not found")
    stored_reg = body.reg_no.strip().upper()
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
    new.update(await _supervisor_fields(body.supervisor_id))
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
    for k in ["reg_no", "city", "vehicle_type", "vin", "rental_ends", "status", "details", "supervisor_name"]:
        if old.get(k) != new[k]:
            await audit(user, "Vehicle information changed", "vehicle", vid, f"{k}: {old.get(k)}", f"{k}: {new[k]}")
    if new["reg_no"] != old["reg_no"]:
        await db.drivers.update_many({"current_vehicle_id": vid}, {"$set": {"vehicle_no": new["reg_no"]}})
    return await db.vehicles.find_one({"vehicle_id": vid}, P)


async def _supervisor_fields(sid):
    sid = (sid or "").strip() or None
    if not sid:
        return {"supervisor_id": None, "supervisor_name": ""}
    u = await db.users.find_one({"id": sid}, {"_id": 0, "id": 1, "name": 1})
    if not u:
        raise HTTPException(400, "Selected supervisor not found")
    return {"supervisor_id": u["id"], "supervisor_name": u.get("name") or ""}


@api.get("/vehicles/{vid}/details")
async def vehicle_details(vid: str, user=Depends(current_user)):
    veh = await db.vehicles.find_one({"vehicle_id": vid}, P)
    if not veh:
        raise HTTPException(404, "Vehicle not found")
    if veh.get("supervisor_id"):
        su = await db.users.find_one({"id": veh["supervisor_id"]}, {"_id": 0, "name": 1})
        if su:
            veh["supervisor_name"] = su.get("name") or veh.get("supervisor_name") or ""
    asgs = await db.vehicle_assignments.find({"vehicle_id": vid}, P).sort("start_at", -1).to_list(1000)
    dids = list({a["driver_id"] for a in asgs if a.get("driver_id")})
    drivers = await db.drivers.find({"id": {"$in": dids}}, {"_id": 0, "id": 1, "name": 1, "driver_code": 1, "mobile": 1, "day_statuses": 1}).to_list(1000)
    dmap = {d["id"]: d for d in drivers}
    today = today_ist().isoformat()

    def in_window(did, ds):
        return any(((a.get("start_at") or "")[:10]) <= ds <= (((a.get("end_at") or "")[:10]) or today)
                   for a in asgs if a.get("driver_id") == did)

    txns = await db.transactions.find(
        {"$or": [{"vehicle_id": vid}, {"vehicle_id": None, "driver_id": {"$in": dids}}], "status": {"$ne": "rejected"}}, P
    ).to_list(50000)
    txns = [t for t in txns if t.get("vehicle_id") == vid or in_window(t.get("driver_id"), t.get("payment_date") or "")]
    starts = [(a.get("start_at") or "")[:10] for a in asgs if a.get("start_at")]
    joining = min([x for x in [(veh.get("created_at") or "")[:10]] + starts if x] or [today])
    rent = [t for t in txns if t.get("payment_type") != "vehicle_issue" and (t.get("payment_date") or "") >= joining]
    vi = [t for t in txns if t.get("payment_type") == "vehicle_issue"]

    history = []
    for a in asgs:
        d = dmap.get(a.get("driver_id"), {})
        s, e = (a.get("start_at") or "")[:10], (a.get("end_at") or "")[:10]
        amt = sum(float(t.get("amount") or 0) for t in rent
                  if t.get("driver_id") == a.get("driver_id") and s <= (t.get("payment_date") or "") <= (e or today))
        history.append({
            "driver_id": a.get("driver_id"), "driver_name": d.get("name") or "—", "driver_code": d.get("driver_code") or "",
            "mobile": d.get("mobile") or "", "from": s, "to": e or None, "current": not a.get("end_at"),
            "amount": round(amt, 2), "assigned_by": a.get("changed_by_name") or "", "reason": a.get("reason") or "",
        })

    ev = []
    for did in dids:
        d = dmap.get(did, {})
        for ds, info in (d.get("day_statuses") or {}).items():
            if (info or {}).get("type") == "ev_issue" and in_window(did, ds):
                ev.append({"date": ds, "driver_name": d.get("name"), "driver_code": d.get("driver_code"),
                           "replacement_given": bool(info.get("replacement_given")),
                           "replacement_vehicle_id": info.get("replacement_vehicle_id"),
                           "reason": info.get("reason") or "", "marked_by": info.get("marked_by_name") or ""})
    ev.sort(key=lambda x: x["date"], reverse=True)

    vehicle_issues = sorted([{
        "date": t.get("payment_date"), "driver_name": dmap.get(t.get("driver_id"), {}).get("name") or t.get("driver_name"),
        "driver_code": t.get("driver_code"), "amount": float(t.get("amount") or 0), "status": t.get("status"),
        "reason": t.get("remarks") or "", "recorded_by": t.get("submitted_by_name") or "",
    } for t in vi], key=lambda x: x["date"] or "", reverse=True)

    daily = sorted([{
        "date": t.get("payment_date"),
        "driver_name": dmap.get(t.get("driver_id"), {}).get("name") or t.get("driver_name") or "—",
        "driver_code": dmap.get(t.get("driver_id"), {}).get("driver_code") or t.get("driver_code") or "",
        "amount": float(t.get("amount") or 0), "status": t.get("status"), "payment_type": t.get("payment_type") or "rent",
    } for t in rent], key=lambda x: x["date"] or "", reverse=True)

    return {
        "vehicle": veh,
        "daily": daily,
        "summary": {
            "joining_date": joining,
            "total_revenue": round(sum(float(t.get("amount") or 0) for t in rent if t.get("status") == "approved"), 2),
            "pending_revenue": round(sum(float(t.get("amount") or 0) for t in rent if t.get("status") != "approved"), 2),
            "paid_days": len({(t.get("driver_id"), t.get("payment_date")) for t in rent}),
            "drivers_count": len(dids),
            "ev_issue_days": len(ev),
            "vehicle_issue_count": len(vi),
            "vehicle_issue_amount": round(sum(float(t.get("amount") or 0) for t in vi), 2),
        },
        "drivers": history,
        "ev_issues": ev,
        "vehicle_issues": vehicle_issues,
    }


@api.delete("/vehicles/{vid}")
async def delete_vehicle(vid: str, user=Depends(require("staff", "admin"))):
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
        ws.append(["R39D-TUP001", "varshini", "9000000001", "Tiruppur", "2026-10-03", 850])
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
        ws.append(["varshini", "R39D-TUP001", "9000000001", "TUP001 - hjjhjjhj", "Tiruppur", "2026-10-03", "MBX0007EF2B260000", "2026-11-25", 800, "Active"])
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
    veh_by_id = {(v.get("vehicle_id") or "").strip().upper(): v for v in all_vehicles if v.get("vehicle_id")}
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
    renamed_driver_codes = []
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
        vid_ = target_veh.get("vehicle_id")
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
        target_drv["vehicle_no"] = target_veh.get("reg_no", "")
        holder_by_vid[vid_] = target_drv
        if did_ not in new_drivers_by_id:
            drv_patch_by_id.setdefault(did_, {}).update(
                {"current_vehicle_id": vid_, "vehicle_no": target_veh.get("reg_no", "")}
            )
        target_veh["rental_status"] = "rented"
        if vid_ not in new_vehicles_by_id:
            veh_patch_by_id.setdefault(vid_, {})["rental_status"] = "rented"

        asgn = {
            "id": str(uuid.uuid4()),
            "driver_id": did_,
            "vehicle_id": vid_,
            "reg_no": target_veh.get("reg_no", ""),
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
            raw_name = re.sub(r"\s+", " ", (row.name or "").strip()).upper()
            if importer._is_unassigned_driver(raw_name):
                raw_name = ""
            vin_clean = "" if importer._is_blank(row.vin) else re.sub(r"[^A-Za-z0-9]", "", row.vin.strip().upper())
            rental_ends_clean = "" if importer._is_blank(row.rental_ends) else importer.clean_date(row.rental_ends, row.rental_ends.strip())
            raw_rental_st = (row.rental_status or "").strip().lower()
            if not raw_rental_st and (row.status or "").strip().lower() in ("available", "rented"):
                raw_rental_st = row.status.strip().lower()
            explicit_rental_status = (row.has_rental_status is True) or (
                row.has_rental_status is None and raw_rental_st in ("available", "rented") and body.mode != "vehicles"
            )
            explicit_status = row.has_status is True
            rental_status_clean = raw_rental_st if raw_rental_st in ("available", "rented") else ("rented" if raw_name else "available")

            if body.mode in ("vehicles", "drivers_and_vehicles") and reg_clean:
                vid_in = (row.vehicle_id or "").strip().upper()
                rk = reg_key(reg_clean)
                veh_doc = veh_by_id.get(vid_in) if vid_in else None
                if body.mode == "vehicles" and vid_in and not veh_doc:
                    if rk in veh_by_rk:
                        errors.append(f"Row {idx + 1} ({vid_in} / {reg_clean}): Vehicle number {reg_clean} already belongs to {veh_by_rk[rk]['vehicle_id']}")
                        continue
                    if vin_clean and vin_clean in veh_by_vin:
                        errors.append(f"Row {idx + 1} ({vid_in} / {reg_clean}): VIN {vin_clean} already belongs to {veh_by_vin[vin_clean]['vehicle_id']}")
                        continue
                if not veh_doc:
                    veh_doc = veh_by_rk.get(rk)
                if not veh_doc and vin_clean:
                    veh_doc = veh_by_vin.get(vin_clean)
                veh_status = importer.clean_status(row.status, kind="vehicle")
                veh_rent = max(float(row.daily_rent or 0), 0.0)
                if not veh_doc:
                    vid = vid_in if (vid_in and vid_in not in veh_by_id) else alloc_code("vehicle", city_prefix(city))
                    stored_reg = reg_clean.strip().upper()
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
                    if veh_rent > 0 and body.mode != "vehicles":
                        veh_doc["daily_rent"] = veh_rent
                    veh_by_rk[rk] = veh_doc
                    veh_by_id[vid.upper()] = veh_doc
                    if vin_clean:
                        veh_by_vin[vin_clean] = veh_doc
                    new_vehicles_by_id[vid] = veh_doc
                    vehicles_created += 1
                elif body.update_existing:
                    vid = veh_doc["vehicle_id"]
                    stored_reg = reg_clean.strip().upper()
                    old_rk = veh_doc.get("reg_key") or ""
                    if rk != old_rk and rk in veh_by_rk and veh_by_rk[rk]["vehicle_id"] != vid:
                        errors.append(f"Row {idx + 1} ({vid} / {stored_reg}): Vehicle number {stored_reg} already belongs to {veh_by_rk[rk]['vehicle_id']}")
                        continue
                    old_vin = (veh_doc.get("vin") or "").strip().upper()
                    if vin_clean and vin_clean != old_vin and vin_clean in veh_by_vin and veh_by_vin[vin_clean]["vehicle_id"] != vid:
                        errors.append(f"Row {idx + 1} ({vid} / {stored_reg}): VIN {vin_clean} already belongs to {veh_by_vin[vin_clean]['vehicle_id']}")
                        continue
                    upd_v = {"city": city}
                    if rk != old_rk or stored_reg != (veh_doc.get("reg_no") or ""):
                        if old_rk and (veh_by_rk.get(old_rk) or {}).get("vehicle_id") == vid:
                            veh_by_rk.pop(old_rk, None)
                        upd_v["reg_no"] = stored_reg
                        upd_v["reg_key"] = rk
                        veh_by_rk[rk] = veh_doc
                        holder_reg = holder_by_vid.get(vid)
                        if holder_reg:
                            holder_reg["vehicle_no"] = stored_reg
                            if holder_reg["id"] not in new_drivers_by_id:
                                drv_patch_by_id.setdefault(holder_reg["id"], {})["vehicle_no"] = stored_reg
                    if vin_clean and vin_clean != old_vin:
                        if old_vin and (veh_by_vin.get(old_vin) or {}).get("vehicle_id") == vid:
                            veh_by_vin.pop(old_vin, None)
                        upd_v["vin"] = vin_clean
                        veh_by_vin[vin_clean] = veh_doc
                    if row.vehicle_type.strip():
                        upd_v["vehicle_type"] = row.vehicle_type.strip()
                    if row.details.strip():
                        upd_v["details"] = row.details.strip()
                    if rental_ends_clean or row.has_rental_ends is True:
                        upd_v["rental_ends"] = rental_ends_clean
                    if row.has_daily_rent is not False and veh_rent > 0 and body.mode != "vehicles":
                        upd_v["daily_rent"] = veh_rent
                    if explicit_status and veh_status != veh_doc.get("status"):
                        if veh_status == "Inactive" and holder_by_vid.get(vid):
                            errors.append(f"Row {idx + 1} ({vid} / {stored_reg}): Assigned to {holder_by_vid[vid]['name']} — change driver's vehicle before marking inactive")
                            continue
                        upd_v["status"] = veh_status
                    if explicit_rental_status and raw_rental_st in ("available", "rented"):
                        upd_v["rental_status"] = raw_rental_st
                    elif raw_name:
                        upd_v["rental_status"] = "rented"
                    veh_doc.update(upd_v)
                    if vid not in new_vehicles_by_id:
                        veh_patch_by_id.setdefault(vid, {}).update(upd_v)
                    if explicit_rental_status and raw_name == "" and raw_rental_st == "available":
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

                if body.mode == "vehicles" and explicit_rental_status and not raw_name and raw_rental_st == "rented" and veh_doc and not holder_by_vid.get(veh_doc["vehicle_id"]):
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
                    if code_in and DRIVER_CODE_RX.match(code_in) and code_in != drv_doc.get("driver_code") and code_in not in drv_by_code:
                        old_code = drv_doc.get("driver_code")
                        if old_code and (drv_by_code.get(old_code) or {}).get("id") == did:
                            drv_by_code.pop(old_code, None)
                        upd_d["driver_code"] = code_in
                        drv_by_code[code_in] = drv_doc
                        if did not in new_drivers_by_id:
                            renamed_driver_codes.append((did, code_in))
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
        try:
            await db.vehicles.insert_many(list(new_vehicles_by_id.values()), ordered=False)
        except BulkWriteError as bwe:
            for we in (bwe.details or {}).get("writeErrors", []):
                errors.append(f"Vehicle insert conflict: {we.get('errmsg', 'duplicate key')}")
    if veh_patch_by_id:
        try:
            await db.vehicles.bulk_write(
                [UpdateOne({"vehicle_id": vid}, {"$set": p}) for vid, p in veh_patch_by_id.items()],
                ordered=False,
            )
        except BulkWriteError as bwe:
            for we in (bwe.details or {}).get("writeErrors", []):
                errors.append(f"Vehicle update conflict: {we.get('errmsg', 'duplicate key')}")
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
    if renamed_driver_codes:
        await db.transactions.bulk_write(
            [UpdateMany({"driver_id": did}, {"$set": {"driver_code": new_c}}) for did, new_c in renamed_driver_codes],
            ordered=False,
        )
    if close_assign_driver_ids:
        await db.vehicle_assignments.update_many(
            {"driver_id": {"$in": list(close_assign_driver_ids)}, "end_at": None},
            {"$set": {"end_at": ts, "ended_by_name": user["name"]}},
        )
    if new_assignments:
        await db.vehicle_assignments.insert_many(new_assignments, ordered=False)
    if drivers_created or drivers_updated:
        await renumber_driver_codes()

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
                vid = veh.get("vehicle_id")
                start = d.get("handover_date") or d["joining_date"]
                await db.vehicle_assignments.insert_one({
                    "id": str(uuid.uuid4()), "driver_id": d.get("id"), "vehicle_id": vid, "reg_no": veh.get("reg_no", ""),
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
    try:
        await _repair_driver_paid_orders(driver_id=did, lookback_days=90)
    except Exception as exc:
        logger.warning("Driver calendar repair skipped for %s: %s", did, exc)
    try:
        await asyncio.wait_for(_reconcile_razorpay_orders(driver_id=did, lookback_days=45, max_orders=25), timeout=4.0)
    except Exception as exc:
        logger.warning("Driver calendar reconcile skipped for %s: %s", did, exc)
    now_mono = _time.monotonic()
    if now_mono - _CAL_GW_SWEEP_AT.get(did, 0.0) >= 30.0:
        _CAL_GW_SWEEP_AT[did] = now_mono
        try:
            await asyncio.wait_for(
                _reconcile_razorpay_gateway_payments(lookback_days=14, driver_id=did, max_pages=1),
                timeout=4.0,
            )
        except Exception as exc:
            logger.warning("Driver calendar gateway sweep skipped for %s: %s", did, exc)
    txns = await rent_txns.find({"driver_id": did}, P).sort("submitted_at", 1).to_list(5000)
    by_date = {}
    for t in txns:
        by_date.setdefault(t["payment_date"], []).append(t)
    rs, today = rent_start(drv), today_ist()
    free = _driver_free_dates(drv)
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
        is_relieved = _is_driver_relieved_on(drv, ds)

        pt = drv.get("payment_type") or "rent"
        day_due = _driver_day_due(drv, ds) if pt == "rent" else 0.0

        if is_joining_free:
            # Joining date: NO rent charged only when rent_start_date > joining_date
            status = "joining" if not active else ("verified" if approved else "pending")
        elif any(t["status"] == "pending" for t in active):
            status = "pending"
        elif approved:
            status = "verified" if (pt in ("salary", "commission") or is_legacy or approved >= day_due) else "partial"
        elif day_txns:
            status = "rejected"
        elif is_relieved:
            status = "inactive"
        elif ds_info and ds_info.get("no_ride"):
            status = ds_info["type"]
        elif is_global_free or (ds in free):
            status = "rent_free"
        elif pt == "salary":
            status = "salary"
        else:
            status = "none"

        disabled, reason = False, None
        if is_relieved:
            reason = f"Relieved ({drv.get('relieving_reason') or drv.get('last_relieving_reason') or 'Inactive'})"
            disabled = not bool(day_txns)
        elif is_global_free:
            reason = free_reason
        elif not is_legacy and ds < rs and not is_joining_free:
            reason = "Before rent start date"
            disabled = not bool(day_txns)
        elif not is_legacy and d > today and not settings["allow_future_dates"] and not day_txns and not (ds_info and ds_info.get("type") == "week_off"):
            disabled, reason = True, "Future date"
        days.append({
            "date": ds, "status": status, "disabled": disabled, "reason": reason,
            "is_joining": is_joining_free,
            "rent_free": is_joining_free or is_relieved or (ds in free) or is_global_free, "adjusted": ds in adj_dates,
            "day_status": ds_info,
            "amount": sum(t["amount"] for t in active) if active else (day_txns[-1]["amount"] if day_txns else 0),
            "txns": [{k: t.get(k) for k in ["id", "amount", "status", "utr", "method", "is_split", "submitted_by_name",
                                            "verified_by_name", "verified_at", "file_id", "razorpay_payment_id", "razorpay_order_id",
                                            "payment_type", "earnings", "remarks", "rejection_reason", "submitted_by",
                                            "vehicle_id", "vehicle_no", "platform_screenshots",
                                            "group_id", "group_dates", "group_total", "group_primary", "group_anchor"]} for t in day_txns],
        })
    await enrich_driver(drv)
    return {"driver": {k: v for k, v in drv.items() if k != "adjustments"}, "settings": settings, "days": days,
            "rent_calc_start": rent_calc_start_str,
            "week_offs_used": week_offs_used, "week_off_limit": 3,
            "month_summary": summarize(drv, txns, first, last, settings),
            "overall_summary": summarize(drv, txns, rent_calc_start, today, settings)}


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
    if no_ride and body.type == "week_off":
        await db.drivers.update_one({"id": did}, {"$set": {f"day_statuses.{body.date}": entry}, "$addToSet": {"rent_free_dates": body.date, "week_off_dates": body.date}})
    elif no_ride:
        await db.drivers.update_one({"id": did}, {"$set": {f"day_statuses.{body.date}": entry}, "$addToSet": {"rent_free_dates": body.date}, "$pull": {"week_off_dates": body.date}})
    else:
        await db.drivers.update_one({"id": did}, {"$set": {f"day_statuses.{body.date}": entry}, "$pull": {"rent_free_dates": body.date, "week_off_dates": body.date}})

    await audit(user, f"Calendar day marked ({body.type})", "driver", did,
                f"{body.date} · {(day_statuses.get(body.date) or {}).get('type') or ('payment' if no_ride and existing_txn else 'no status')}",
                f"{body.date} · {reason_text}", did)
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
    upd = {"$unset": {f"day_statuses.{ds}": ""}, "$pull": {"rent_free_dates": ds, "week_off_dates": ds}}
    await db.drivers.update_one({"id": drv["id"]}, upd)
    if existing.get("type") == "week_off":
        await db.week_off_requests.update_many({"driver_id": drv["id"], "dates": ds}, {"$pull": {"dates": ds}})
    await audit(user, "Calendar day status removed", "driver", did, f"{ds} · {existing.get('type')}", None, did)
    return {"ok": True, "date": ds}


# ---------- monthly calendar excel export & bulk upload ----------
_METHOD_MAP = {"upi": "UPI", "bank transfer": "Bank Transfer", "bank": "Bank Transfer", "neft": "Bank Transfer", "imps": "Bank Transfer", "cash": "Cash", "razorpay": "Razorpay"}


def _utr_key(u: Optional[str]) -> str:
    return re.sub(r"[^A-Z0-9]", "", (u or "").strip().upper())


def _active_utr_key(u: Optional[str]) -> Optional[str]:
    k = _utr_key(u)
    return k if len(k) >= 6 else None


def _utr_regex(k: str) -> dict:
    return {"$regex": r"^\s*" + r"[\s\-]*".join(re.escape(ch) for ch in k) + r"\s*$", "$options": "i"}


def _txn_unit_key(x: dict) -> tuple:
    if x.get("group_id"):
        return ("grp", x["group_id"])
    if x.get("app_payment_id"):
        return ("app", x["app_payment_id"])
    return ("txn", x["id"])


async def _promote_sole_duplicate_utr(utr: Optional[str]) -> None:
    """When one side of a duplicate pair is rejected/deleted, restore utr_key on the sole surviving unit."""
    k = _active_utr_key(utr)
    if not k:
        return
    docs = await db.transactions.find(
        {"status": {"$ne": "rejected"}, "$or": [{"utr_key": k}, {"utr": _utr_regex(k)}]},
        {"_id": 0, "id": 1, "utr_key": 1, "group_id": 1, "app_payment_id": 1, "group_primary": 1,
         "payment_date": 1, "duplicate_utr_flag": 1, "duplicate_of_txn_id": 1},
    ).to_list(100)
    if not docs:
        return
    units: dict[tuple, list[dict]] = {}
    for d in docs:
        units.setdefault(_txn_unit_key(d), []).append(d)
    if len(units) == 1:
        grp = next(iter(units.values()))
        grp.sort(key=lambda x: (0 if x.get("group_primary") else 1, x.get("payment_date") or "", x.get("id") or ""))
        canon = grp[0] if not any(x.get("group_primary") for x in grp) else next(x for x in grp if x.get("group_primary"))
        if not any(x.get("group_primary") for x in grp):
            grp.sort(key=lambda x: (x.get("payment_date") or "", x.get("id") or ""), reverse=True)
            canon = grp[0]
        for sib in grp:
            if sib["id"] != canon["id"] and ("utr_key" in sib or sib.get("duplicate_utr_flag") or sib.get("duplicate_of_txn_id")):
                await db.transactions.update_one(
                    {"id": sib["id"]},
                    {"$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
                )
        if canon.get("utr_key") != k or canon.get("duplicate_utr_flag") or canon.get("duplicate_of_txn_id"):
            try:
                await db.transactions.update_one(
                    {"id": canon["id"]},
                    {"$set": {"utr_key": k}, "$unset": {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
                )
            except DuplicateKeyError:
                pass


async def migrate_utr_keys() -> None:
    """Backfill normalized utr_key on active transactions (1 key per combined group/app order) and flag true duplicates."""
    await db.transactions.update_many(
        {
            "status": "rejected",
            "$or": [
                {"utr_key": {"$exists": True}},
                {"duplicate_utr_flag": {"$exists": True}},
                {"duplicate_of_txn_id": {"$exists": True}},
            ],
        },
        {"$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
    )
    docs = await db.transactions.find(
        {"status": {"$ne": "rejected"}},
        {"_id": 0, "id": 1, "utr": 1, "utr_key": 1, "status": 1, "source": 1, "file_id": 1,
         "submitted_at": 1, "payment_date": 1, "amount": 1, "group_id": 1, "app_payment_id": 1,
         "group_primary": 1, "duplicate_utr_flag": 1, "duplicate_of_txn_id": 1},
    ).to_list(500000)

    by_k: dict[str, list[dict]] = {}
    clear_ops = []
    set_ops = []
    for t in docs:
        k = _active_utr_key(t.get("utr"))
        if not k:
            if "utr_key" in t or t.get("duplicate_utr_flag") or t.get("duplicate_of_txn_id"):
                clear_ops.append(
                    UpdateOne(
                        {"id": t["id"]},
                        {"$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
                    )
                )
            continue
        by_k.setdefault(k, []).append(t)

    def _pick_unit_primary(u_docs: list[dict]) -> dict:
        prim = [x for x in u_docs if x.get("group_primary")]
        if prim:
            return prim[0]
        return sorted(u_docs, key=lambda x: (x.get("payment_date") or "", x.get("id") or ""), reverse=True)[0]

    def _legacy_group_meta(u_docs: list[dict], canon_doc: dict) -> Optional[dict]:
        if len(u_docs) <= 1 or all(x.get("group_id") for x in u_docs):
            return None
        app_id = next((x.get("app_payment_id") for x in u_docs if x.get("app_payment_id")), None)
        if not app_id:
            return None
        return {
            "group_id": f"CMB-APP-{app_id[-8:].upper()}",
            "group_dates": sorted({x.get("payment_date") for x in u_docs if x.get("payment_date")}),
            "group_total": round(sum(float(x.get("amount") or 0) for x in u_docs), 2),
            "canon_id": canon_doc["id"],
        }

    for k, grp in by_k.items():
        units_map: dict[tuple, list[dict]] = {}
        for x in grp:
            units_map.setdefault(_txn_unit_key(x), []).append(x)
        unit_list = list(units_map.values())

        if len(unit_list) == 1:
            u_docs = unit_list[0]
            canon = _pick_unit_primary(u_docs)
            lmeta = _legacy_group_meta(u_docs, canon)
            for sib in u_docs:
                if sib["id"] != canon["id"]:
                    upd_doc: dict[str, Any] = {}
                    if "utr_key" in sib or sib.get("duplicate_utr_flag") or sib.get("duplicate_of_txn_id"):
                        upd_doc["$unset"] = {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}
                    if lmeta and sib.get("group_id") != lmeta["group_id"]:
                        upd_doc["$set"] = {
                            "group_id": lmeta["group_id"], "group_dates": lmeta["group_dates"],
                            "group_total": lmeta["group_total"], "group_primary": False,
                        }
                    if upd_doc:
                        clear_ops.append(UpdateOne({"id": sib["id"]}, upd_doc))
            canon_set: dict[str, Any] = {}
            if canon.get("utr_key") != k:
                canon_set["utr_key"] = k
            if lmeta and canon.get("group_id") != lmeta["group_id"]:
                canon_set.update({
                    "group_id": lmeta["group_id"], "group_dates": lmeta["group_dates"],
                    "group_total": lmeta["group_total"], "group_primary": True,
                })
            if canon_set or canon.get("duplicate_utr_flag") or canon.get("duplicate_of_txn_id"):
                canon_op: dict[str, Any] = {"$unset": {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}}
                if canon_set:
                    canon_op["$set"] = canon_set
                set_ops.append(UpdateOne({"id": canon["id"]}, canon_op))
            continue

        unit_list.sort(key=lambda u_docs: min(
            (
                0 if x.get("status") == "approved" else 1,
                0 if x.get("source") == "driver_app" else 1,
                0 if x.get("file_id") else 1,
                x.get("submitted_at") or "",
                x.get("id") or "",
            )
            for x in u_docs
        ))
        canon_unit = unit_list[0]
        canon = _pick_unit_primary(canon_unit)
        lmeta_c = _legacy_group_meta(canon_unit, canon)
        for sib in canon_unit:
            if sib["id"] != canon["id"]:
                upd_doc2: dict[str, Any] = {}
                if "utr_key" in sib or sib.get("duplicate_utr_flag") or sib.get("duplicate_of_txn_id"):
                    upd_doc2["$unset"] = {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}
                if lmeta_c and sib.get("group_id") != lmeta_c["group_id"]:
                    upd_doc2["$set"] = {
                        "group_id": lmeta_c["group_id"], "group_dates": lmeta_c["group_dates"],
                        "group_total": lmeta_c["group_total"], "group_primary": False,
                    }
                if upd_doc2:
                    clear_ops.append(UpdateOne({"id": sib["id"]}, upd_doc2))
        for dup_unit in unit_list[1:]:
            for dup in dup_unit:
                if "utr_key" in dup or not dup.get("duplicate_utr_flag") or dup.get("duplicate_of_txn_id") != canon["id"]:
                    clear_ops.append(
                        UpdateOne(
                            {"id": dup["id"]},
                            {
                                "$unset": {"utr_key": ""},
                                "$set": {"duplicate_utr_flag": True, "duplicate_of_txn_id": canon["id"]},
                            },
                        )
                    )
        canon_set2: dict[str, Any] = {}
        if canon.get("utr_key") != k:
            canon_set2["utr_key"] = k
        if lmeta_c and canon.get("group_id") != lmeta_c["group_id"]:
            canon_set2.update({
                "group_id": lmeta_c["group_id"], "group_dates": lmeta_c["group_dates"],
                "group_total": lmeta_c["group_total"], "group_primary": True,
            })
        if canon_set2 or canon.get("duplicate_utr_flag") or canon.get("duplicate_of_txn_id"):
            canon_op2: dict[str, Any] = {"$unset": {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}}
            if canon_set2:
                canon_op2["$set"] = canon_set2
            set_ops.append(UpdateOne({"id": canon["id"]}, canon_op2))

    if clear_ops:
        await db.transactions.bulk_write(clear_ops, ordered=True)
    if set_ops:
        await db.transactions.bulk_write(set_ops, ordered=True)


async def find_duplicate_utr(utr: str, exclude_id: Optional[str] = None, exclude_group_id: Optional[str] = None):
    k = _utr_key(utr)
    if not k:
        return None
    q: dict[str, Any] = {"status": {"$ne": "rejected"}}
    if exclude_id:
        q["id"] = {"$ne": exclude_id}
    if exclude_group_id:
        q["group_id"] = {"$ne": exclude_group_id}
    if len(k) >= 6:
        by_key = await db.transactions.find_one({**q, "utr_key": k}, P)
        if by_key:
            return by_key
    exact = await db.transactions.find_one({**q, "utr": utr.strip().upper()}, P)
    if exact:
        return exact
    return await db.transactions.find_one({**q, "utr": _utr_regex(k)}, P)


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
    excl_gid = None
    if exclude_id:
        excl_doc = await db.transactions.find_one({"id": exclude_id}, {"_id": 0, "group_id": 1})
        excl_gid = (excl_doc or {}).get("group_id")
    dup = await find_duplicate_utr(clean, exclude_id=exclude_id, exclude_group_id=excl_gid)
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

    active_txns = await rent_txns.find(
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
        cq = city_query_filter(city)
        if cq:
            f["city"] = cq
        drivers = await db.drivers.find(f, P).to_list(20000)
        if not drivers:
            raise HTTPException(404, f"No active drivers found for {city or 'selected filter'}")
        label = f"{city} Fleet" if city and city.lower() != "all" else "All Cities Fleet"
        fname_part = re.sub(r"[^A-Za-z0-9_-]+", "_", city if city and city.lower() != "all" else "all_cities")

    d_ids = [d.get("id") for d in drivers]
    ym_prefix = f"{year:04d}-{month:02d}"
    pd_q = {"$gte": date_from, "$lte": date_to} if (date_from and date_to) else {"$regex": f"^{ym_prefix}"}
    txns = await rent_txns.find(
        {"driver_id": {"$in": d_ids}, "payment_date": pd_q},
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
    if date_from and date_to:
        ym_prefix = f"{date_from}_to_{date_to}"
    vf: dict[str, Any] = {"status": {"$ne": "Inactive"}}
    if scope == "driver" and drivers and drivers[0].get("city"):
        cq = city_query_filter(drivers[0]["city"])
        if cq:
            vf["city"] = cq
    elif scope == "city":
        cq = city_query_filter(city)
        if cq:
            vf["city"] = cq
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
        is_relieved_fn=_is_driver_relieved_on,
        day_fn=lambda drv, txns, d: day_row(drv, txns, d, settings),
    )
    import io as _io
    from openpyxl import load_workbook as _load_wb
    _wb = _load_wb(_io.BytesIO(xlsx_bytes))
    if "Rent Entries" in _wb.sheetnames:
        for _n in [n for n in _wb.sheetnames if n != "Rent Entries"]:
            del _wb[_n]
    _buf = _io.BytesIO()
    _wb.save(_buf)
    xlsx_bytes = _buf.getvalue()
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
            drv, ds, d_obj, day_txns, today_dt, allow_future, rent_start, is_relieved_fn=_is_driver_relieved_on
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
            if utr_store and _active_utr_key(utr_store):
                dup = await find_duplicate_utr(utr_store)
                if dup:
                    errors.append(f"Row {r['row_num']} ({ds} · {r['driver_code']}): {_dup_utr_msg(utr_store, dup)}")
                    continue
            txn_count += 1
            ts_now = now_iso()
            txn = {
                "id": f"TXN-{100001 + txn_count + uuid.uuid4().int % 1000}",
                "driver_id": drv.get("id"),
                "driver_name": drv.get("name"),
                "driver_code": drv.get("driver_code"),
                "vehicle_id": veh.get("vehicle_id") if veh else None,
                "vehicle_no": veh.get("reg_no", "") if veh else (drv.get("vehicle_no") or ""),
                "city": drv.get("city"),
                "payment_date": ds,
                "amount": float(r["amount"]),
                "utr": utr_store,
                **({"utr_key": _active_utr_key(utr_store)} if _active_utr_key(utr_store) else {}),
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
                await db.drivers.update_one({"id": drv.get("id")}, {"$unset": {f"day_statuses.{ds}": ""}, "$pull": {"rent_free_dates": ds, "week_off_dates": ds}})
            while await db.transactions.find_one({"id": txn["id"]}):
                txn["id"] = f"TXN-{uuid.uuid4().hex[:6].upper()}"
            try:
                await db.transactions.insert_one(txn)
            except DuplicateKeyError:
                dup = await find_duplicate_utr(utr_store)
                errors.append(f"Row {r['row_num']} ({ds} · {r['driver_code']}): {_dup_utr_msg(utr_store, dup) if dup else f'Duplicate UTR {utr_store}'}")
                continue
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
                    "replacement_vehicle_id": veh.get("vehicle_id") if veh else None,
                    "reason": txn["remarks"],
                    "no_ride": False,
                    "marked_by": user["id"],
                    "marked_by_name": user["name"],
                    "marked_at": ts_now,
                }
                await db.drivers.update_one({"id": drv.get("id")}, {"$set": {f"day_statuses.{ds}": entry}, "$pull": {"rent_free_dates": ds, "week_off_dates": ds}})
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
            if st_type == "week_off":
                await db.drivers.update_one(
                    {"id": drv.get("id")},
                    {"$set": {f"day_statuses.{ds}": entry}, "$addToSet": {"rent_free_dates": ds, "week_off_dates": ds}},
                )
            else:
                await db.drivers.update_one(
                    {"id": drv.get("id")},
                    {"$set": {f"day_statuses.{ds}": entry}, "$addToSet": {"rent_free_dates": ds}, "$pull": {"week_off_dates": ds}},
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


async def validate_payment(method, utr, file_id, exclude_id=None, exclude_group_id=None):
    utr = (utr or "").strip().upper()
    utr_k = _utr_key(utr)
    if (method or "").strip().lower() == "cash" and not utr_k:
        if file_id and not await db.files.find_one({"id": file_id, "is_deleted": False}):
            raise HTTPException(400, "Screenshot not found, please upload again")
        return ""
    if not (12 <= len(utr_k) <= 17):
        raise HTTPException(400, "UTR must be 12 to 17 letters/digits (e.g. MBX0007EF2B267298)")
    dup = await find_duplicate_utr(utr, exclude_id=exclude_id, exclude_group_id=exclude_group_id)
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
    is_vi = body.payment_type == "vehicle_issue"
    if is_vi and not (body.remarks or "").strip():
        raise HTTPException(400, "Enter the vehicle issue reason")
    if is_vi and not is_legacy and pd > today_ist() and not settings["allow_future_dates"]:
        raise HTTPException(400, "Future dates are not enabled")
    if not is_legacy and not is_vi:
        if _is_driver_relieved_on(drv, body.payment_date):
            raise HTTPException(400, f"Driver is inactive/relieved on {body.payment_date} — no rent charged")
        if joining_is_free_day(drv) and body.payment_date <= drv.get("joining_date"):
            raise HTTPException(400, "Joining date is rent-free — rent starts on the rent start date")
        if body.payment_date < rent_start(drv):
            raise HTTPException(400, "Payment date is before the driver's rent start date")
        if pd > today_ist() and not settings["allow_future_dates"]:
            raise HTTPException(400, "Future dates are not enabled")
    ds_info = (drv.get("day_statuses") or {}).get(body.payment_date)
    if ds_info and ds_info.get("no_ride") and not is_vi:
        if is_legacy:
            await db.drivers.update_one({"id": drv.get("id")}, {"$unset": {f"day_statuses.{body.payment_date}": ""}, "$pull": {"rent_free_dates": body.payment_date, "week_off_dates": body.payment_date}})
        else:
            raise HTTPException(400, f"This date is marked as {ds_info.get('type')} (No Ride). Remove that day status first before recording a payment.")
    existing = await rent_txns.find({"driver_id": drv.get("id"), "payment_date": body.payment_date}, P).to_list(50)
    active = [t for t in existing if t["status"] != "rejected"]
    if active and not is_vi and not body.is_split and not settings["allow_multiple_per_date"]:
        raise HTTPException(409, "A payment already exists for this driver and date. Mark it as a split payment to add another.")
    if not active and existing and not is_vi and not body.is_split:
        raise HTTPException(409, "A rejected payment exists for this date. Use 'Correct & Resubmit' instead.")
    if active and not is_vi and (body.payment_type or "rent") == "rent":
        _day_due = _driver_day_due(drv, body.payment_date)
        _paid = sum(float(t.get("amount") or 0) for t in active)
        if _day_due > 0 and _paid >= _day_due:
            raise HTTPException(409, "This date is already fully paid/submitted.")
        if _day_due > 0 and float(body.amount) > round(_day_due - _paid, 2) + 0.01:
            raise HTTPException(400, f"Amount exceeds remaining due ₹{round(_day_due - _paid, 2):g} for {body.payment_date}.")
    if is_legacy:
        utr = (body.utr or "").strip().upper()
        if _active_utr_key(utr):
            dup = await find_duplicate_utr(utr)
            if dup:
                raise HTTPException(409, _dup_utr_msg(utr, dup))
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
    if ptype in ("commission", "salary"):
        if not is_legacy and (not body.earnings or body.earnings <= 0):
            raise HTTPException(400, "Enter today's earnings" if ptype == "commission" else "Enter today's total collection")
        if body.earnings and body.earnings > 0:
            due = round(body.earnings * ((float(drv.get("commission_pct") or 50) / 100) if ptype == "commission" else 1.0), 2)
    count = await db.transactions.count_documents({})
    ts_now = now_iso()
    uk = _active_utr_key(utr)
    txn = {
        "id": f"TXN-{100001 + count + uuid.uuid4().int % 1000}", "driver_id": drv.get("id"), "driver_name": drv.get("name"),
        "driver_code": drv.get("driver_code"),
        "vehicle_id": veh.get("vehicle_id") if veh else None,
        "vehicle_no": veh.get("reg_no", "") if veh else (drv.get("vehicle_no") or ""),
        "city": drv["city"], "payment_date": body.payment_date,
        "amount": body.amount, "utr": utr,
        **({"utr_key": uk} if uk else {}),
        "method": body.method, "file_id": body.file_id,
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
    try:
        await db.transactions.insert_one(txn)
    except DuplicateKeyError:
        dup = await find_duplicate_utr(utr)
        raise HTTPException(409, _dup_utr_msg(utr, dup) if dup else f"Duplicate UTR {utr} — already used in another payment")
    if due is not None:
        await db.drivers.update_one({"id": drv.get("id")}, {"$set": {f"day_expected.{body.payment_date}": due}})
    await audit(user, "Transaction submitted", "transaction", txn["id"], None,
                f"{inr(body.amount)} · UTR {utr or '—'} · {body.method} · {veh['vehicle_id'] if veh else 'No vehicle'}{' · split' if body.is_split else ''}", drv.get("id"))
    txn.pop("_id", None)
    return txn


def _collapse_grouped_txns(docs: list[dict], in_range_only: bool = False) -> list[dict]:
    """Collapse multi-day combined transactions sharing group_id+status into ONE single payment row showing total amount and all dates."""
    if not docs:
        return []
    buckets: dict[tuple, list[dict]] = {}
    order: list[tuple] = []
    for t in docs:
        gid = t.get("group_id")
        key = ("grp", gid, t.get("status")) if gid else ("txn", t["id"])
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(t)

    out: list[dict] = []
    for key in order:
        members = buckets[key]
        if len(members) == 1 and not (members[0].get("group_id") and len(members[0].get("group_dates") or []) > 1):
            out.append(members[0])
            continue
        rep = next((m for m in members if m.get("group_primary")), None) or max(members, key=lambda x: (x.get("payment_date") or "", x.get("id") or ""))
        merged = dict(rep)
        dates = sorted({*(m.get("payment_date") for m in members if m.get("payment_date")), *(rep.get("group_dates") or [])})
        sum_amt = round(sum(float(m.get("amount") or 0) for m in members), 2)
        full_total = round(float(rep.get("group_total") or sum_amt), 2)
        merged["amount"] = full_total
        merged["matched_amount"] = sum_amt
        merged["group_dates"] = dates
        merged["group_total"] = full_total
        merged["group_count"] = len(dates)
        merged["group_txn_ids"] = [m["id"] for m in sorted(members, key=lambda x: (x.get("payment_date") or "", x.get("id") or ""))]
        if dates:
            merged["payment_date"] = dates[-1]
        if in_range_only:
            member_dates = sorted({m.get("payment_date") for m in members if m.get("payment_date")})
            merged["amount"] = sum_amt
            if member_dates:
                merged["payment_date"] = member_dates[-1]
        if not merged.get("file_id"):
            merged["file_id"] = next((m.get("file_id") for m in members if m.get("file_id")), None)
        out.append(merged)
    return out


@api.get("/transactions")
async def list_txns(status: Optional[str] = None, driver_id: Optional[str] = None, q: str = "",
                    driver_name: str = "", vehicle: str = "", utr: str = "", payment_date: str = "",
                    city: str = "", staff_id: str = "", date_from: str = "", date_to: str = "", month: str = "", summary: bool = False,
                    grouped: bool = True,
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
        out = {k: {"count": 0, "amount": 0.0} for k in ("pending", "approved", "rejected")}
        seen_units: dict[str, set] = {k: set() for k in ("pending", "approved", "rejected")}
        async for t in db.transactions.find(f, {"_id": 0, "id": 1, "status": 1, "amount": 1, "group_id": 1}):
            st = t.get("status")
            if st in out:
                ukey = ("grp", t["group_id"]) if t.get("group_id") else ("txn", t["id"])
                if ukey not in seen_units[st]:
                    seen_units[st].add(ukey)
                    out[st]["count"] += 1
                out[st]["amount"] = round(out[st]["amount"] + float(t.get("amount") or 0), 2)
        return out
    sort_key = sort if sort in {"submitted_at", "payment_date", "amount", "driver_name", "status", "verified_at"} else "submitted_at"
    cur = db.transactions.find(f, P).sort([(sort_key, 1 if dir == "asc" else -1), ("id", -1)])
    raw_docs = await cur.to_list(50000)
    docs = _collapse_grouped_txns(raw_docs, in_range_only=bool(payment_date or month or date_from or date_to)) if grouped else raw_docs
    if grouped and sort_key in ("amount", "payment_date"):
        docs.sort(key=lambda x: (x.get(sort_key) or 0) if sort_key == "amount" else (x.get(sort_key) or ""), reverse=(dir != "asc"))
    if format == "xlsx":
        cols, rows = await ledger_day_rows(raw_docs)
        return await xlsx_response("ledger", "Payment Ledger", cols, rows, user)
    if page:
        total = len(docs)
        return {"items": docs[(page - 1) * page_size : page * page_size], "total": total}
    return docs[:1000]


@api.get("/transactions/{tid}")
async def get_txn(tid: str, user=Depends(current_user)):
    t = await get_txn_or_404(tid)
    if t.get("group_id"):
        sibs = await db.transactions.find({"group_id": t["group_id"]}, P).sort("payment_date", 1).to_list(100)
        if sibs:
            t["group_txns"] = [{"id": s["id"], "payment_date": s["payment_date"], "amount": s["amount"], "status": s["status"]} for s in sibs]
            t["group_dates"] = sorted({s["payment_date"] for s in sibs if s.get("payment_date")})
            t["group_total"] = round(sum(float(s.get("amount") or 0) for s in sibs), 2)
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
    if (t.get("method") or "").strip().lower() != "cash" and len(_utr_key(t.get("utr"))) < 6:
        raise HTTPException(400, "Cannot approve: valid UTR / transaction reference (min 6 alphanumeric characters) is required")
    gid = t.get("group_id")
    dup = await find_duplicate_utr(t["utr"], exclude_id=tid, exclude_group_id=gid)
    if dup:
        raise HTTPException(409, _dup_utr_msg(t["utr"], dup))
    base_upd = {"status": "approved", "verified_by": user["id"], "verified_by_name": user["name"], "verified_at": now_iso()}
    row_upd = dict(base_upd)
    uk = _active_utr_key(t.get("utr"))
    if uk:
        if gid:
            other_has_key = await db.transactions.find_one(
                {"group_id": gid, "id": {"$ne": tid}, "status": {"$ne": "rejected"}, "utr_key": {"$exists": True}},
                {"_id": 1},
            )
            if not other_has_key:
                row_upd["utr_key"] = uk
        else:
            row_upd["utr_key"] = uk
    try:
        done = await db.transactions.find_one_and_update(
            {"id": tid, "status": "pending"},
            {"$set": row_upd, "$unset": {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
        )
    except DuplicateKeyError:
        dup2 = await find_duplicate_utr(t["utr"], exclude_id=tid, exclude_group_id=gid)
        raise HTTPException(409, _dup_utr_msg(t["utr"], dup2) if dup2 else f"Duplicate UTR {t['utr']}")
    if not done:
        raise HTTPException(409, "This payment was already processed by someone else")
    await audit(user, "Transaction approved", "transaction", tid, "pending", "approved", t["driver_id"])
    if gid:
        await db.transactions.update_many(
            {"group_id": gid, "status": "pending", "id": {"$ne": tid}},
            {"$set": base_upd, "$unset": {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
        )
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
    done = await db.transactions.find_one_and_update(
        {"id": tid, "status": "pending"},
        {
            "$set": upd,
            "$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""},
            "$push": {"rejection_history": {
                "reason": reason, "by": user["name"], "at": upd["verified_at"], "amount": t["amount"], "utr": t["utr"]}},
        },
    )
    if not done:
        raise HTTPException(409, "This payment was already processed by someone else")
    if t.get("payment_type") in ("commission", "salary"):
        still = await db.transactions.find_one({"driver_id": t["driver_id"], "payment_date": t["payment_date"], "id": {"$ne": tid},
                                                "status": {"$ne": "rejected"}, "payment_type": {"$in": ["commission", "salary"]}})
        if not still:
            await db.drivers.update_one({"id": t["driver_id"]}, {"$unset": {f"day_expected.{t['payment_date']}": ""}})
    await audit(user, "Transaction rejected", "transaction", tid, "pending", f"rejected: {reason}", t["driver_id"])
    if t.get("group_id"):
        await db.transactions.update_many(
            {"group_id": t["group_id"], "status": "pending", "id": {"$ne": tid}},
            {"$set": upd,
             "$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""},
             "$push": {"rejection_history": {"reason": reason, "by": user["name"], "at": upd["verified_at"], "amount": t["amount"], "utr": t["utr"]}}},
        )
    await _promote_sole_duplicate_utr(t.get("utr"))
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
        utr = await validate_payment(body.method, body.utr, body.file_id or t.get("file_id"), exclude_id=t["id"], exclude_group_id=t.get("group_id"))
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
        changes.update({"vehicle_id": veh.get("vehicle_id"), "vehicle_no": veh.get("reg_no", "")})
        await audit(user, f"Vehicle ID changed{label}", "transaction", t["id"],
                    f"{t.get('vehicle_id') or 'not recorded'} ({t.get('vehicle_no')})", f"{veh['vehicle_id']} ({veh['reg_no']})", t["driver_id"])
    if body.payment_date and body.payment_date != t.get("payment_date"):
        try:
            pd = date.fromisoformat(body.payment_date)
        except ValueError:
            raise HTTPException(400, "Invalid payment date")
        drv = await get_driver_or_404(t["driver_id"])
        if not is_legacy:
            if _is_driver_relieved_on(drv, body.payment_date):
                raise HTTPException(400, f"Driver is inactive/relieved on {body.payment_date} — no rent charged")
            if joining_is_free_day(drv) and body.payment_date <= drv.get("joining_date"):
                raise HTTPException(400, "Joining date is rent-free — rent starts on the rent start date")
            if body.payment_date < rent_start(drv):
                raise HTTPException(400, "Payment date is before the driver's rent start date")
            if pd > today_ist() and not settings["allow_future_dates"]:
                raise HTTPException(400, "Future dates are not enabled")
        ds_info = (drv.get("day_statuses") or {}).get(body.payment_date)
        if ds_info and ds_info.get("no_ride"):
            if is_legacy:
                await db.drivers.update_one({"id": drv.get("id")}, {"$unset": {f"day_statuses.{body.payment_date}": ""}, "$pull": {"rent_free_dates": body.payment_date, "week_off_dates": body.payment_date}})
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
            await db.drivers.update_one({"id": t["driver_id"]}, {"$unset": {f"day_expected.{t['payment_date']}": ""}})
    elif body.earnings is not None and body.earnings != t.get("earnings"):
        changes["earnings"] = body.earnings
        _pct = float(((await db.drivers.find_one({"id": t["driver_id"]}, {"_id": 0, "commission_pct": 1})) or {}).get("commission_pct") or 50)
        due = round(body.earnings * ((_pct / 100) if eff_ptype == "commission" else 1.0), 2)
        changes["due_amount"] = due
        eff_date = changes.get("payment_date") or t["payment_date"]
        await db.drivers.update_one({"id": t["driver_id"]}, {"$set": {f"day_expected.{eff_date}": due}})
        await audit(user, f"Earnings changed{label}", "transaction", t["id"], t.get("earnings"), body.earnings, t["driver_id"])
    return changes


async def _group_has_other_utr_key(t: dict) -> bool:
    gid = t.get("group_id")
    if not gid:
        return False
    return bool(await db.transactions.find_one(
        {"group_id": gid, "id": {"$ne": t["id"]}, "status": {"$ne": "rejected"}, "utr_key": {"$exists": True}},
        {"_id": 1},
    ))


async def _sync_group_utr(t: dict, new_utr: str) -> None:
    """Keep all rows of a combined group on the exact same UTR without duplicate utr_key entries."""
    gid = t.get("group_id")
    if not gid:
        return
    await db.transactions.update_many(
        {"group_id": gid, "id": {"$ne": t["id"]}},
        {"$set": {"utr": new_utr}, "$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
    )


@api.put("/transactions/{tid}/resubmit")
async def resubmit_txn(tid: str, body: TxnEdit, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    if t["status"] != "rejected":
        raise HTTPException(400, "Only rejected payments can be corrected and resubmitted")
    if user["role"] == "staff" and t["submitted_by"] != user["id"]:
        raise HTTPException(403, "Only the staff member who entered this payment can resubmit it")
    gid = t.get("group_id")
    old_utr = t.get("utr")
    changes = await apply_edit(t, body, user, "")
    changes.update({"status": "pending", "verified_by": None, "verified_by_name": None, "verified_at": None,
                    "rejection_reason": None, "version": t.get("version", 1) + 1, "resubmitted_at": now_iso(),
                    "last_modified_by": user["id"]})
    if "amount" in changes:
        changes["amount_modified_by"] = user["id"]
    new_utr_val = changes.get("utr", old_utr)
    uk = _active_utr_key(new_utr_val)
    unset_map = {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}
    if uk and not await _group_has_other_utr_key(t):
        changes["utr_key"] = uk
    elif not uk:
        unset_map["utr_key"] = ""
    try:
        await db.transactions.update_one({"id": tid}, {"$set": changes, "$unset": unset_map})
    except DuplicateKeyError:
        dup = await find_duplicate_utr(new_utr_val or "", exclude_id=tid, exclude_group_id=gid)
        raise HTTPException(409, _dup_utr_msg(new_utr_val or "", dup) if dup else f"Duplicate UTR {new_utr_val}")
    if gid:
        sib_set = {
            "status": "pending",
            "verified_by": None,
            "verified_by_name": None,
            "verified_at": None,
            "rejection_reason": None,
            "utr": new_utr_val,
            "method": changes.get("method", t["method"]),
            "file_id": changes.get("file_id", t.get("file_id")),
            "remarks": changes.get("remarks", t.get("remarks")),
            "resubmitted_at": changes["resubmitted_at"],
            "last_modified_by": user["id"],
        }
        if "amount_modified_by" in changes:
            sib_set["amount_modified_by"] = changes["amount_modified_by"]
        await db.transactions.update_many(
            {"group_id": gid, "id": {"$ne": tid}, "status": "rejected"},
            {"$set": sib_set, "$unset": {"utr_key": "", "duplicate_utr_flag": "", "duplicate_of_txn_id": ""}},
        )
        sib_docs = await db.transactions.find({"group_id": gid}, {"_id": 0, "amount": 1}).to_list(100)
        new_gtot = round(sum(float(s.get("amount") or 0) for s in sib_docs), 2)
        await db.transactions.update_many({"group_id": gid}, {"$set": {"group_total": new_gtot}})
    if "utr" in changes:
        await _promote_sole_duplicate_utr(old_utr)
    await audit(user, "Transaction resubmitted", "transaction", tid, "rejected", "pending", t["driver_id"])
    return await get_txn(tid, user)


@api.put("/transactions/{tid}/edit")
async def edit_txn(tid: str, body: TxnEdit, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    old_utr = t.get("utr")
    changes = await apply_edit(t, body, user, " (edit)")
    if not changes:
        return await get_txn(tid, user)
    fields = list(changes.keys())
    changes.update({"version": t.get("version", 1) + 1, "edited_by": user["id"],
                    "edited_by_name": user["name"], "edited_at": now_iso()})
    new_utr_val = changes.get("utr", old_utr)
    uk = _active_utr_key(new_utr_val) if t.get("status") != "rejected" else None
    unset_map = {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}
    if uk and ("utr" in changes or not await _group_has_other_utr_key(t)):
        if "utr" in changes and t.get("group_id"):
            await _sync_group_utr(t, new_utr_val)
        changes["utr_key"] = uk
    elif not uk:
        unset_map["utr_key"] = ""
    try:
        await db.transactions.update_one({"id": tid}, {"$set": changes, "$unset": unset_map, "$push": {"corrections": {
            "reason": body.reason.strip() or f"Edited by {user['role']}", "by": user["name"], "at": now_iso(), "fields": fields}}})
    except DuplicateKeyError:
        dup = await find_duplicate_utr(new_utr_val or "", exclude_id=tid, exclude_group_id=t.get("group_id"))
        raise HTTPException(409, _dup_utr_msg(new_utr_val or "", dup) if dup else f"Duplicate UTR {new_utr_val}")
    if "utr" in changes:
        await _promote_sole_duplicate_utr(old_utr)
    await audit(user, "Transaction edited", "transaction", tid, ", ".join(fields), t["status"], t["driver_id"])
    return await get_txn(tid, user)


@api.delete("/transactions/{tid}")
async def delete_txn(tid: str, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    amt = t.get("amount", 0)
    driver_id = t.get("driver_id")
    gid = t.get("group_id")
    del_ids = [tid]
    if gid:
        sibs = await db.transactions.find({"group_id": gid}, {"_id": 0, "id": 1}).to_list(100)
        del_ids = list({tid, *(s["id"] for s in sibs if s.get("id"))})
        await db.transactions.delete_many({"group_id": gid})
        await db.notifications.delete_many({"txn_id": {"$in": del_ids}})
    else:
        await db.transactions.delete_one({"id": tid})
        await db.notifications.delete_many({"txn_id": tid})
    await _promote_sole_duplicate_utr(t.get("utr"))
    if t.get("app_payment_id"):
        await db.driver_payment_orders.update_one(
            {"id": t["app_payment_id"]},
            {"$set": {"status": "cancelled", "deleted_at": now_iso()}}
        )
    await audit(user, "Transaction deleted", "transaction", tid, str(amt),
                f"Deleted collection record by {user['role']} ({user['name']})" + (f" · group {gid} ({len(del_ids)} days)" if gid else ""), driver_id)
    return {"ok": True, "message": "Collection report deleted successfully", "id": tid, "deleted_ids": del_ids}


@api.put("/transactions/{tid}/utr")
async def update_txn_utr(tid: str, body: UtrUpdateIn, user=Depends(require("staff", "accounts", "admin"))):
    t = await get_txn_or_404(tid)
    new_utr = (body.utr or "").strip().upper()
    if not (12 <= len(_utr_key(new_utr)) <= 17):
        raise HTTPException(400, "UTR must be 12 to 17 letters/digits (e.g. MBX0007EF2B267298)")
    if new_utr != (t.get("utr") or "").strip().upper():
        dup = await find_duplicate_utr(new_utr, exclude_id=tid, exclude_group_id=t.get("group_id"))
        if dup:
            raise HTTPException(409, _dup_utr_msg(new_utr, dup))
        old_utr = t.get("utr")
        reason_str = (body.reason or "").strip() or "UTR updated by Accounts"
        uk = _active_utr_key(new_utr) if t.get("status") != "rejected" else None
        if t.get("group_id"):
            await _sync_group_utr(t, new_utr)
        update_fields = {
            "utr": new_utr,
            **({"utr_key": uk} if uk else {}),
            "utr_updated_by": user["id"],
            "utr_updated_by_name": user["name"],
            "utr_updated_at": now_iso(),
            "utr_only_update": True,
        }
        unset_fields = {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}
        if not uk:
            unset_fields["utr_key"] = ""
        update_op = {
            "$set": update_fields,
            "$unset": unset_fields,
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
            update_op["$unset"]["last_modified_by"] = ""

        try:
            await db.transactions.update_one({"id": tid}, update_op)
        except DuplicateKeyError:
            dup2 = await find_duplicate_utr(new_utr, exclude_id=tid, exclude_group_id=t.get("group_id"))
            raise HTTPException(409, _dup_utr_msg(new_utr, dup2) if dup2 else f"Duplicate UTR {new_utr}")
        await _promote_sole_duplicate_utr(old_utr)
        await audit(user, "UTR updated", "transaction", tid, old_utr, new_utr, t["driver_id"])
    return await get_txn(tid, user)


@api.put("/transactions/{tid}/correct")
async def correct_txn(tid: str, body: TxnEdit, user=Depends(require("accounts", "admin"))):
    t = await get_txn_or_404(tid)
    if len(body.reason.strip()) < 5:
        raise HTTPException(400, "A correction reason is required (min 5 characters)")
    if t["status"] == "rejected":
        raise HTTPException(400, "Use resubmit for rejected payments")
    old_utr = t.get("utr")
    changes = await apply_edit(t, body, user, " (admin correction)")
    if not changes:
        raise HTTPException(400, "No changes to correct")
    prev_status = t["status"]
    changes.update({"status": "pending", "verified_by": None, "verified_by_name": None, "verified_at": None,
                    "version": t.get("version", 1) + 1, "last_modified_by": user["id"]})
    if "amount" in changes:
        changes["amount_modified_by"] = user["id"]
    new_utr_val = changes.get("utr", old_utr)
    uk = _active_utr_key(new_utr_val)
    unset_map = {"duplicate_utr_flag": "", "duplicate_of_txn_id": ""}
    if uk and ("utr" in changes or not await _group_has_other_utr_key(t)):
        if "utr" in changes and t.get("group_id"):
            await _sync_group_utr(t, new_utr_val)
        changes["utr_key"] = uk
    elif not uk:
        unset_map["utr_key"] = ""
    try:
        await db.transactions.update_one({"id": tid}, {"$set": changes, "$unset": unset_map, "$push": {"corrections": {
            "reason": body.reason.strip(), "by": user["name"], "at": now_iso(), "prev_status": prev_status,
            "prev_amount": t["amount"], "prev_utr": t["utr"]}}})
    except DuplicateKeyError:
        dup = await find_duplicate_utr(new_utr_val or "", exclude_id=tid, exclude_group_id=t.get("group_id"))
        raise HTTPException(409, _dup_utr_msg(new_utr_val or "", dup) if dup else f"Duplicate UTR {new_utr_val}")
    if "utr" in changes:
        await _promote_sole_duplicate_utr(old_utr)
    await audit(user, "Correction authorised", "transaction", tid, prev_status,
                f"pending re-verification · reason: {body.reason.strip()}", t["driver_id"])
    return await get_txn(tid, user)


@api.get("/admin/transactions/duplicates")
async def list_duplicate_utrs(user=Depends(require("accounts", "admin"))):
    txns = await rent_txns.find(
        {"status": {"$ne": "rejected"}, "utr": {"$type": "string", "$gt": ""}},
        P,
    ).sort("submitted_at", 1).to_list(200000)
    by_k: dict[str, list[dict]] = {}
    for t in txns:
        k = _active_utr_key(t.get("utr"))
        if k:
            by_k.setdefault(k, []).append(t)
    groups = [
        {
            "utr_key": k,
            "utr": grp[0].get("utr"),
            "count": len(grp),
            "txns": [
                {
                    "id": x["id"],
                    "driver_id": x.get("driver_id"),
                    "driver_code": x.get("driver_code"),
                    "driver_name": x.get("driver_name"),
                    "payment_date": x.get("payment_date"),
                    "amount": x.get("amount"),
                    "method": x.get("method"),
                    "status": x.get("status"),
                    "source": x.get("source"),
                    "group_id": x.get("group_id"),
                    "submitted_by_name": x.get("submitted_by_name"),
                    "submitted_at": x.get("submitted_at"),
                    "duplicate_utr_flag": bool(x.get("duplicate_utr_flag")),
                }
                for x in grp
            ],
        }
        for k, grp in by_k.items()
        if len({_txn_unit_key(x) for x in grp}) > 1
    ]
    groups.sort(key=lambda g: g["count"], reverse=True)
    return {"count": len(groups), "groups": groups}


@api.get("/accounts/summary")
async def accounts_summary(user=Depends(current_user)):
    start = ist_day_start_utc(today_ist())
    raw_all = await db.transactions.find(
        {},
        {"_id": 0, "id": 1, "status": 1, "amount": 1, "source": 1, "group_id": 1, "verified_at": 1},
    ).to_list(200000)
    pend_units: set = set()
    pend_app_units: set = set()
    pend_amt = 0.0
    app_units: set = set()
    rej_units: set = set()
    app_today_units: set = set()
    rej_today_units: set = set()
    for t in raw_all:
        st = t.get("status")
        ukey = ("grp", t["group_id"], st) if t.get("group_id") else ("txn", t["id"], st)
        if st == "pending":
            pend_units.add(ukey)
            pend_amt += float(t.get("amount") or 0)
            if t.get("source") in ("driver_app", "driver_reject_proof"):
                pend_app_units.add(ukey)
        elif st == "approved":
            app_units.add(ukey)
            if (t.get("verified_at") or "") >= start:
                app_today_units.add(ukey)
        elif st == "rejected":
            rej_units.add(ukey)
            if (t.get("verified_at") or "") >= start:
                rej_today_units.add(ukey)
    return {
        "pending_count": len(pend_units),
        "pending_amount": round(pend_amt, 2),
        "driver_app_pending": len(pend_app_units),
        "approved_today": len(app_today_units),
        "rejected_today": len(rej_today_units),
        "approved_total": len(app_units),
        "rejected_total": len(rej_units),
        "all_total": len(pend_units) + len(app_units) + len(rej_units),
    }


@api.get("/payments/recent-app")
async def recent_app_payments(limit: int = Query(20, ge=1, le=100), user=Depends(current_user)):
    now_mono = _time.monotonic()
    if now_mono - _RECENT_REC_AT.get("global", 0.0) >= 20.0:
        _RECENT_REC_AT["global"] = now_mono
        try:
            await asyncio.wait_for(_reconcile_razorpay_orders(lookback_days=3, max_orders=15), timeout=2.5)
        except Exception as exc:
            logger.warning("Recent app payments reconcile skipped: %s", exc)
    q = {"$or": [{"source": {"$in": ["driver_app", "driver_reject_proof"]}}, {"method": "Razorpay"}]}
    raw_items = await rent_txns.find(q, P).sort("submitted_at", DESCENDING).to_list(limit * 5)
    items = _collapse_grouped_txns(raw_items)[:limit]
    today_str = today_ist().isoformat()
    start = ist_day_start_utc(today_ist())
    today_txns = await rent_txns.find(
        {**q, "status": {"$in": ["approved", "pending"]}, "$or": [{"payment_date": today_str}, {"submitted_at": {"$gte": start}}]},
        {"_id": 0, "id": 1, "group_id": 1, "amount": 1},
    ).to_list(5000)
    today_units = {("grp", t["group_id"]) if t.get("group_id") else ("txn", t["id"]) for t in today_txns}
    return {
        "items": items,
        "today_count": len(today_units),
        "today_amount": round(sum(float(t.get("amount") or 0) for t in today_txns), 2),
    }


# ---------- supervisor attendance ----------
def _att_status(drv, ds):
    rec = (drv.get("attendance") or {}).get(ds) or {}
    if rec.get("status"):
        return rec["status"]
    if ((drv.get("day_statuses") or {}).get(ds) or {}).get("type") == "week_off":
        return "week_off"
    return "present"  # default = Present


@api.get("/attendance")
async def attendance_list(day: str = Query("", alias="date"), city: str = "", mine: bool = False, user=Depends(require("staff", "accounts", "admin"))):
    ds = day or today_ist().isoformat()
    q = {"status": {"$ne": "Inactive"}}
    if city:
        q["city"] = city
    if mine and user["role"] == "staff":  # optional "my drivers only" filter; default = all drivers
        import re as _re
        uname = (user.get("name") or "").strip()
        q["supervisor_name"] = {"$regex": f"^{_re.escape(uname)}$", "$options": "i"}
    proj = {"_id": 0, "id": 1, "name": 1, "driver_code": 1, "city": 1, "mobile": 1, "supervisor_name": 1, "attendance": 1, "day_statuses": 1}
    drivers = await db.drivers.find(q, proj).sort("name", 1).to_list(5000)
    items = []
    for d in drivers:
        rec = (d.get("attendance") or {}).get(ds) or {}
        items.append({"driver_id": d["id"], "name": d.get("name"), "driver_code": d.get("driver_code"), "city": d.get("city"),
                      "mobile": d.get("mobile"), "supervisor_name": d.get("supervisor_name") or "",
                      "status": "half_day" if rec.get("half") else _att_status(d, ds), "half_amount": rec.get("half_amount"), "marked_by_name": rec.get("by_name"), "marked_at": rec.get("at")})
    counts = {}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    return {"date": ds, "start": ATTENDANCE_START, "items": items, "counts": counts}


@api.post("/attendance")
async def attendance_mark(body: dict, user=Depends(require("staff", "admin"))):
    ds = body.get("date") or ""
    status = body.get("status")
    ids = list({x for x in (body.get("driver_ids") or []) if x})
    try:
        dd = date.fromisoformat(ds)
    except ValueError:
        raise HTTPException(400, "Invalid date")
    today = today_ist()
    if dd > today:
        raise HTTPException(400, "Future dates cannot be marked")
    if dd < today - timedelta(days=62):
        raise HTTPException(400, "Only the last 2 months can be marked")
    if status not in ("present", "absent", "half_day", "clear"):
        raise HTTPException(400, "Status must be present, half_day, absent or clear")
    if not ids:
        raise HTTPException(400, "Select at least one driver")
    q = {"id": {"$in": ids}}
    # Undo any earlier half-day rent on this date before applying the new mark
    await db.drivers.update_many({**q, f"attendance.{ds}.half": True}, {"$unset": {f"day_expected.{ds}": ""}})
    if status == "half_day":
        try:
            half_amt = float(body["amount"]) if body.get("amount") not in (None, "") else None
        except (TypeError, ValueError):
            raise HTTPException(400, "Enter a valid half-day amount")
        if half_amt is not None and half_amt <= 0:
            raise HTTPException(400, "Half-day amount must be more than 0")
        n = 0
        async for d in db.drivers.find(q, {"_id": 0, "id": 1, "daily_rent": 1, "payment_type": 1}):
            rec = {"status": "present", "half": True, "by": user["id"], "by_name": user.get("name"), "at": now_iso()}
            st = {}
            if (d.get("payment_type") or "rent") == "rent" and d.get("daily_rent"):
                full = float(d["daily_rent"])
                amt = round(min(half_amt if half_amt is not None else full / 2, full), 2)
                st[f"day_expected.{ds}"] = amt
                rec["half_amount"] = amt
            st[f"attendance.{ds}"] = rec
            await db.drivers.update_one({"id": d["id"]}, {"$set": st})
            n += 1
        return {"ok": True, "updated": n, "matched": n}
    if status == "clear":
        upd = {"$unset": {f"attendance.{ds}": ""}}
    else:
        upd = {"$set": {f"attendance.{ds}": {"status": status, "by": user["id"], "by_name": user.get("name"), "at": now_iso()}}}
    res = await db.drivers.update_many(q, upd)
    return {"ok": True, "updated": res.modified_count, "matched": res.matched_count}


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


@api.delete("/notifications/{nid}")
async def delete_notification(nid: str, user=Depends(current_user)):
    await db.notifications.delete_one({"id": nid, "user_id": user["id"]})
    return {"ok": True}


@api.delete("/notifications")
async def clear_notifications(user=Depends(current_user)):
    await db.notifications.delete_many({"user_id": user["id"]})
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
    if k == "payment_date":
        gdates = t.get("group_dates") or []
        if len(gdates) > 1:
            return ", ".join(gdates) if len(gdates) <= 3 else f"{gdates[0]} to {gdates[-1]} ({len(gdates)} days)"
        return t.get(k)
    if k == "vehicle_id":
        return t.get(k) or "Vehicle ID not recorded"
    return t.get(k)


def txn_rows(txns, extra=()):
    cols = TXN_COLS + list(extra)
    rows = [[cell(t, k) for k, _ in cols] for t in txns]
    return [c[1] for c in cols], rows


async def ledger_day_rows(docs):
    """Ledger Excel: one row per rent day, with mobile, paid, expected and outstanding."""
    settings = await get_settings()
    ids = list({t.get("driver_id") for t in docs})
    days = list({t.get("payment_date") for t in docs if t.get("payment_date")})
    drvs = {x["id"]: x async for x in db.drivers.find({"id": {"$in": ids}}, P)}
    by = {}
    async for t in rent_txns.find({"driver_id": {"$in": ids}, "payment_date": {"$in": days}}, P).sort("submitted_at", 1):
        by.setdefault((t["driver_id"], t["payment_date"]), []).append(t)
    base = TXN_COLS + [("rejection_reason", "Rejection Reason")]
    cols, rows, seen = [], [], set()
    for k, label in base:
        cols.append("Paid For This Day (₹)" if k == "amount" else label)
        if k == "driver_name":
            cols.append("Mobile")
        if k == "amount":
            cols += ["Expected Rent (₹)", "Outstanding (₹)", "Combined Payment"]
    for t in docs:
        drv, ds = drvs.get(t.get("driver_id")), t.get("payment_date")
        key, exp, out = (t.get("driver_id"), ds), None, None
        # Two payments for the same day: show expected/outstanding once so totals stay right
        if drv and ds and t.get("payment_type") != "vehicle_issue" and key not in seen:
            seen.add(key)
            r = day_row(drv, by.get(key, []), date.fromisoformat(ds), settings)
            exp, out = r["expected"], r["outstanding"]
        g = t.get("group_dates") or []
        combo = f"{inr(t.get('group_total') or 0)} for {cell(t, 'payment_date')}" if len(g) > 1 else None
        row = []
        for k, _ in base:
            row.append(ds if k == "payment_date" else cell(t, k))
            if k == "driver_name":
                row.append((drv or {}).get("mobile"))
            if k == "amount":
                row += [exp, out, combo]
        rows.append(row)
    return cols, rows


async def build_report(kind, report_date, driver_id, date_from, date_to, city=""):
    rng = {k: v for k, v in [("$gte", date_from), ("$lte", date_to)] if v}
    base = {"payment_date": rng} if rng else {}
    cq = city_query_filter(city)
    if cq:
        base["city"] = cq
    sort = [("payment_date", -1), ("submitted_at", -1)]
    if kind == "daily" and rng:
        txns = await rent_txns.find(base, P).sort([("payment_date", 1), ("submitted_at", 1)]).to_list(20000)
        return f"Daily Rent Collection – {date_from or '…'} to {date_to or '…'}", *txn_rows(txns)
    if kind == "daily":
        d = report_date or today_ist().isoformat()
        txns = await rent_txns.find({**base, "payment_date": d}, P).sort("submitted_at", 1).to_list(5000)
        return f"Daily Rent Collection – {d}", *txn_rows(txns)
    if kind in ("pending", "verified", "rejected"):
        st = {"verified": "approved"}.get(kind, kind)
        txns = await rent_txns.find({**base, "status": st}, P).sort(sort).to_list(10000)
        title = {"pending": "Pending Accounts Verification", "verified": "Verified Payments", "rejected": "Rejected Payments"}[kind]
        extra = [("rejection_reason", "Rejection Reason")] if kind == "rejected" else []
        return title, *txn_rows(_collapse_grouped_txns(txns, in_range_only=bool(rng)), extra)
    if kind == "driver_history":
        if not driver_id:
            raise HTTPException(400, "Select a driver")
        drv = await get_driver_or_404(driver_id)
        txns = await rent_txns.find({**base, "driver_id": driver_id}, P).sort(sort).to_list(10000)
        return f"Driver Payment History – {drv['name']} ({drv.get('driver_code')})", *txn_rows(_collapse_grouped_txns(txns), [("rejection_reason", "Rejection Reason")])
    if kind == "staff_performance":
        settings = await get_settings()
        txns = await rent_txns.find(base, P).to_list(20000)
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
    if kind in ("app_usage", "pending_drivers"):
        dq: dict[str, Any] = {}
        cq = city_query_filter(city)
        if cq:
            dq["city"] = cq
        drivers = await db.drivers.find(dq, P).sort("name", 1).to_list(20000)
        settings = await get_settings()
        today_d = today_ist()
        today_s = today_d.isoformat()
        pend_by: dict[str, list] = {}
        txns_by_drv: dict[str, list[dict]] = {}
        drv_ids_list = [d["id"] for d in drivers if d.get("id")]
        if drv_ids_list:
            async for t in rent_txns.find(
                {"driver_id": {"$in": drv_ids_list}, "payment_date": {"$lte": today_s}},
                {"_id": 0, "driver_id": 1, "payment_date": 1, "amount": 1, "status": 1},
            ):
                did_t = t["driver_id"]
                if t.get("status") != "rejected":
                    txns_by_drv.setdefault(did_t, []).append(t)
                if t.get("status") == "pending":
                    e = pend_by.setdefault(did_t, [0, 0.0])
                    e[0] += 1
                    e[1] += float(t.get("amount") or 0)
        now_dt = datetime.now(IST)
        rows, n_login, n_active, n_never, n_due = [], 0, 0, 0, 0
        for d in drivers:
            ll = d.get("last_app_login")
            last_dt = None
            if ll:
                try:
                    last_dt = datetime.fromisoformat(ll).astimezone(IST)
                except Exception:
                    last_dt = None
            days = (now_dt.date() - last_dt.date()).days if last_dt else None
            if last_dt is None:
                activity = "Never logged in"
                n_never += 1
            else:
                n_login += 1
                if days <= 2:
                    activity, n_active = "Active (last 2 days)", n_active + 1
                elif days <= 7:
                    activity = "Low activity (3-7 days)"
                else:
                    activity = "Inactive (7+ days)"
            bal = _compute_driver_balance(d, txns_by_drv.get(d["id"], []), settings, today_d)
            due_amt = float(bal.get("app_rent_due") or 0)
            due_dates = bal.get("app_unpaid_dates") or []
            if due_amt > 0:
                n_due += 1
            pv = pend_by.get(d["id"], [0, 0.0])
            row = [d.get("name"), d.get("driver_code"), d.get("mobile"), d.get("city"),
                   d.get("current_vehicle_id") or d.get("vehicle_no") or "—", d.get("status"),
                   d.get("payment_type") or "rent", d.get("joining_date"),
                   "Yes" if last_dt else "No", last_dt.strftime("%d %b %Y %H:%M") if last_dt else "—",
                   days if days is not None else "—", activity,
                   d.get("app_kyc_status") or d.get("kyc_status") or "—",
                   due_amt, ", ".join(due_dates) if due_dates else "—", pv[0], round(pv[1], 2)]
            if kind == "pending_drivers" and due_amt <= 0 and pv[0] == 0:
                continue
            rows.append(row)
        cols = ["Driver", "Driver ID", "Mobile", "City", "Vehicle", "Driver Status", "Payment Type", "Joining Date",
                "Logged In App", "Last App Login (IST)", "Days Since Login", "App Activity", "KYC",
                "Rent Due (₹)", "Not Paid Dates", "Payments Pending Verification", "Pending Verification Amount (₹)"]
        if kind == "pending_drivers":
            return (f"Drivers With Pending Payments – {len(rows)} of {len(drivers)} drivers", cols, rows)
        return (f"Driver App Usage – Total {len(drivers)} · Logged in {n_login} · Active (2d) {n_active} · "
                f"Never logged in {n_never} · With rent due {n_due}", cols, rows)
    if kind == "inactive_drivers":
        f = {"status": "Inactive"}
        cq = city_query_filter(city)
        if cq:
            f["city"] = cq
        inactive_drvs = await db.drivers.find(f, P).to_list(20000)
        inactive_drvs.sort(key=lambda d: (d.get("relieving_date") or "", natural_sort_key(d.get("driver_code") or d.get("id") or "")))
        rows = [
            [
                d.get("name"),
                d.get("driver_code"),
                d.get("mobile"),
                d.get("city"),
                d.get("current_vehicle_id") or d.get("vehicle_no") or "—",
                d.get("payment_type") or "rent",
                d.get("joining_date") or "—",
                d.get("relieving_date") or "—",
                d.get("relieving_reason") or "—",
                d.get("rejoin_date") or "—",
                d.get("status") or "Inactive",
                float(d.get("daily_rent") or 0),
            ]
            for d in inactive_drvs
        ]
        cols = [
            "Driver", "Driver ID", "Mobile", "City", "Vehicle", "Payment Type",
            "Joining Date", "Relieving Date", "Relieving Reason", "Rejoin Date", "Status", "Daily Rent (₹)",
        ]
        return (f"Inactive Drivers List – {len(rows)} inactive driver{'s' if len(rows) != 1 else ''}", cols, rows)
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


async def _supervisor_fields(sid):
    sid = (sid or "").strip() or None
    if not sid:
        return {"supervisor_id": None, "supervisor_name": ""}
    u = await db.users.find_one({"id": sid}, {"_id": 0, "id": 1, "name": 1})
    if not u:
        raise HTTPException(400, "Selected supervisor not found")
    return {"supervisor_id": u["id"], "supervisor_name": u.get("name") or ""}


@api.get("/supervisor-report")
async def supervisor_report(date_from: str = "", date_to: str = "", city: str = "", supervisor_id: str = "",
                            pay: str = "", format: str = "json", user=Depends(require("accounts", "admin"))):
    try:
        d1 = date.fromisoformat(date_from) if date_from else today_ist()
        d2 = date.fromisoformat(date_to) if date_to else d1
    except ValueError:
        raise HTTPException(400, "Invalid date; expected YYYY-MM-DD")
    if d2 < d1:
        raise HTTPException(400, "End date is before start date")
    if (d2 - d1).days > 92:
        raise HTTPException(400, "Please pick a range of 93 days or less")
    settings = await get_settings()
    q = {}
    cq = city_query_filter(city)
    if cq:
        q["city"] = cq
    if supervisor_id == "none":
        q["supervisor_id"] = {"$in": [None, ""]}
    elif supervisor_id:
        q["supervisor_id"] = supervisor_id
    drivers = await db.drivers.find(q, P).sort("driver_code", 1).to_list(5000)
    ids = [d["id"] for d in drivers]
    txns = await rent_txns.find({"driver_id": {"$in": ids}, "payment_date": {"$gte": d1.isoformat(), "$lte": d2.isoformat()}},
                                P).sort("submitted_at", 1).to_list(100000)
    by_day = {}
    for t in txns:
        by_day.setdefault((t["driver_id"], t["payment_date"]), []).append(t)
    names = {u["id"]: u.get("name") or "" for u in await db.users.find({}, {"_id": 0, "id": 1, "name": 1}).to_list(2000)}
    days = [d1 + timedelta(days=i) for i in range((d2 - d1).days + 1)]
    rows = []
    for drv in drivers:
        pd = ud = nd = 0
        pa = ua = na = 0.0
        for d in days:
            r = day_row(drv, by_day.get((drv["id"], d.isoformat()), []), d, settings)
            st = r["status"]
            if st == "verified":
                pd += 1; pa += r["verified"]
            elif st == "pending":
                nd += 1; na += max(r["submitted"] - r["verified"], 0.0); pa += r["verified"]
            elif st in ("partial", "unpaid", "rejected"):
                ud += 1; ua += r["outstanding"]; pa += r["verified"]
        if pd + ud + nd == 0 and drv.get("status") != "Active":
            continue
        if ud and (pd or nd):
            overall = "Partly paid"
        elif ud:
            overall = "Unpaid"
        elif nd:
            overall = "Pending"
        elif pd:
            overall = "Paid"
        else:
            overall = "No rent due"
        if pay == "paid" and overall != "Paid":
            continue
        if pay == "unpaid" and not ud:
            continue
        if pay == "pending" and not nd:
            continue
        sup = names.get(drv.get("supervisor_id") or "") or drv.get("supervisor_name") or "-"
        rows.append([drv.get("driver_code") or "", drv.get("name") or "", drv.get("city") or "", sup,
                     drv.get("status") or "", pd, round(pa, 2), ud, round(ua, 2), nd, round(na, 2), overall])
    title = f"Supervisor Report - {d1.isoformat()}" + (f" to {d2.isoformat()}" if d2 != d1 else "")
    cols = ["Driver ID", "Driver Name", "City", "Supervisor", "Driver Status", "Paid Days", "Paid (Rs)",
            "Unpaid Days", "Unpaid (Rs)", "Pending Days", "Pending (Rs)", "Overall"]
    if format == "xlsx":
        return await xlsx_response("supervisor", title, cols, rows, user)
    return {"title": title, "columns": cols, "rows": rows}


# ---------- dashboards ----------
def day_row(drv, txns, d: date, settings: Optional[dict] = None):
    ds = d.isoformat()
    ptype = _plan_on(drv, ds)  # plan on that date, not today's plan
    is_suspended = drv.get("status") == "Suspended"
    relieved = _is_driver_relieved_on(drv, ds)
    is_active = (not is_suspended) and (not relieved)
    started = _driver_started_on(drv, ds)
    global_free = _is_date_in_free_rent(ds, settings) if settings else False
    free = global_free or (ds in _driver_free_dates(drv))
    eligible = is_active and not relieved and started and not free
    adj = sum(float(a.get("amount") or 0.0) for a in drv.get("adjustments") or [] if a.get("date") == ds)
    # Same rule as expected_between: a day-specific rent (day_expected) overrides daily_rent
    day_base = float((drv.get("day_expected") or {}).get(ds, drv.get("daily_rent") or 0.0))
    expected = round(max(day_base - adj, 0.0), 2) if (eligible and ptype == "rent") else 0.0
    act = [t for t in txns if t["status"] != "rejected"]
    verified = sum(float(t["amount"]) for t in act if t["status"] == "approved")
    waived_full = eligible and ptype == "rent" and expected <= 0 and not act and not txns
    if waived_full:
        eligible = False
    if not is_active or relieved:
        st = "inactive"
    elif not started:
        st = "not_started"
    elif free or waived_full:
        ds_info = (drv.get("day_statuses") or {}).get(ds)
        st = ds_info["type"] if (ds_info and ds_info.get("no_ride")) else ("joining" if (joining_is_free_day(drv) and drv.get("joining_date") == ds) else "rent_free")
    elif any(t["status"] == "pending" for t in act):
        _submitted_total = sum(float(t["amount"]) for t in act)
        if ptype == "rent" and expected > 0 and _submitted_total + 0.01 < expected:
            st = "partial"
        else:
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
        "verified": round(verified, 2),
        "outstanding": round(max(expected - verified, 0.0), 2) if ptype == "rent" else 0.0,
        "status": st,
        "utr": latest_act.get("utr") or "",
        "method": latest_act.get("method") or "",
        "file_id": latest_act.get("file_id"),
        "latest_txn_id": latest_act.get("id"),
        "staff": latest_act.get("submitted_by_name"),
        "staff_id": latest_act.get("submitted_by"),
        "supervisor_id": drv.get("supervisor_id"),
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


def range_row(drv, byd, days, settings):
    rs = [day_row(drv, byd.get(x.isoformat(), {}).get(drv["id"], []), x, settings) for x in days]
    el = [r for r in rs if r["eligible"]]
    row = dict(rs[-1])
    row["eligible"] = bool(el)
    row["expected"] = round(sum(r["expected"] for r in el), 2)
    row["verified"] = round(sum(r["verified"] for r in rs), 2)
    row["submitted"] = round(sum(r["submitted"] for r in rs), 2)
    row["outstanding"] = round(sum(r["outstanding"] for r in el), 2)
    row["txn_count"] = sum(r["txn_count"] for r in rs)
    if all(r["status"] == "inactive" for r in rs):
        row["status"] = "inactive"
    elif el:
        est = [r["status"] for r in el]
        if "pending" in est:
            row["status"] = "pending"
        elif row["payment_type"] == "rent" and row["outstanding"] <= 0.01:
            row["status"] = "verified"
        elif row["payment_type"] != "rent" and all(x == "verified" for x in est):
            row["status"] = "verified"
        elif row["verified"] > 0:
            row["status"] = "partial"
        elif "rejected" in est:
            row["status"] = "rejected"
        else:
            row["status"] = "unpaid"
    else:
        row["status"] = next((r["status"] for r in reversed(rs) if r["status"] != "inactive"), row["status"])
    return row


@api.get("/board")
async def board(day: str = Query("", alias="date"), date_from: str = "", date_to: str = "", q: str = "", city: str = "", status: str = "", staff_id: str = "",
                payment_type: str = "", active: str = "all", sort: str = "name", dir: str = "asc",
                page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=2000), format: str = "json",
                user=Depends(current_user)):
    if date_from and date_from == date_to:
        day = date_from
    try:
        d = date.fromisoformat(day) if day else today_ist()
    except ValueError:
        raise HTTPException(400, "Invalid date")
    f = driver_filter(q)
    cq = city_query_filter(city)
    if cq:
        f["city"] = cq
    if active == "active":
        f["status"] = "Active"
    elif active == "inactive":
        f["status"] = {"$ne": "Active"}
    drivers = await db.drivers.find(f, P).to_list(20000)
    settings = await get_settings()
    rng_label = None
    if date_from and date_to and date_from != date_to:
        try:
            d1, d2 = date.fromisoformat(date_from), date.fromisoformat(date_to)
        except ValueError:
            raise HTTPException(400, "Invalid date")
        if d2 < d1:
            d1, d2 = d2, d1
        if (d2 - d1).days > 92:
            raise HTTPException(400, "Date range too long (max 93 days)")
        days = [d1 + timedelta(days=k) for k in range((d2 - d1).days + 1)]
        byd = {}
        async for t in rent_txns.find({"payment_date": {"$gte": d1.isoformat(), "$lte": d2.isoformat()}}, P).sort("submitted_at", 1):
            byd.setdefault(t["payment_date"], {}).setdefault(t["driver_id"], []).append(t)
        all_rows = [range_row(x, byd, days, settings) for x in drivers]
        d = d2
        rng_label = f"{d1.isoformat()} to {d2.isoformat()}"
    else:
        by = {}
        async for t in rent_txns.find({"payment_date": d.isoformat()}, P).sort("submitted_at", 1):
            by.setdefault(t["driver_id"], []).append(t)
        all_rows = [day_row(x, by.get(x["id"], []), d, settings) for x in drivers]

    rental_all = [r for r in all_rows if r["payment_type"] == "rent"]
    comm_all = [r for r in all_rows if r["payment_type"] == "commission"]
    sal_all = [r for r in all_rows if r["payment_type"] == "salary"]

    kpi_rows = all_rows
    if payment_type and payment_type != "all":
        kpi_rows = [r for r in kpi_rows if r["payment_type"] == payment_type]
    if staff_id and staff_id != "all":
        kpi_rows = [r for r in kpi_rows if r.get("supervisor_id") == staff_id]  # filter by driver's supervisor

    # Apply the status filter BEFORE the KPIs so cards, city summary and table all match
    pend_statuses = ("unpaid", "partial", "pending", "rejected")
    rows = kpi_rows
    if status and status != "all":
        if status == "issues":
            rows = [r for r in rows if r["status"] in ("week_off", "ev_issue", "other_issue")]
        elif status == "rent_free":
            rows = [r for r in rows if r["status"] in ("rent_free", "joining")]
        elif status == "non_billable":
            rows = [r for r in rows if r["status"] in ("not_started", "rent_free", "joining", "week_off", "ev_issue", "other_issue")]
        elif status == "active_all":
            rows = [r for r in rows if r["status"] != "inactive"]
        elif status == "pending_all":
            rows = [r for r in rows if r["status"] in pend_statuses]
        elif status == "outstanding_rental":
            rows = [r for r in rows if r["payment_type"] == "rent" and r["eligible"] and r["status"] in pend_statuses]
        else:
            rows = [r for r in rows if r["status"] == status]
    table_rows = rows

    active_rows = [r for r in kpi_rows if r["status"] != "inactive"]
    el = [r for r in kpi_rows if r["eligible"]]
    rental_el = [r for r in el if r["payment_type"] == "rent"]
    cnt = lambda s: sum(1 for r in kpi_rows if r["status"] == s)
    paid_cnt = cnt("verified")
    partial_cnt = cnt("partial")
    unpaid_cnt = cnt("unpaid")
    pending_cnt = cnt("pending")
    rejected_cnt = cnt("rejected")
    inactive_cnt = cnt("inactive")
    not_started_cnt = cnt("not_started")
    rent_free_cnt = cnt("rent_free") + cnt("joining")
    issues_total = cnt("week_off") + cnt("ev_issue") + cnt("other_issue")
    non_billable_active = not_started_cnt + rent_free_cnt + issues_total
    el_n = len(el)
    act_n = len(active_rows)
    pct_of = lambda num, den: round((num / den) * 100.0, 1) if den > 0 else 0.0
    exp = round(sum(r["expected"] for r in rental_el), 2)
    rental_ver_applied = round(sum(min(r["verified"], r["expected"]) for r in rental_el), 2)
    rental_ver_raw = round(sum(r["verified"] for r in rental_el), 2)
    ver_all = round(sum(r["verified"] for r in kpi_rows), 2)
    other_ver = round(max(ver_all - rental_ver_raw, 0.0), 2)
    outstanding = round(sum(r["outstanding"] for r in rental_el), 2)
    collection_pct = round((rental_ver_applied / exp) * 100.0, 1) if exp > 0 else 0.0

    pend_statuses = ("unpaid", "partial", "pending", "rejected")
    pending_amount = round(sum(r["submitted"] for r in kpi_rows if r["status"] == "pending"), 2)
    rental_pending_amount = round(sum(r["submitted"] for r in rental_el if r["status"] == "pending"), 2)
    unpaid_amount = round(sum(r["outstanding"] for r in rental_el if r["status"] in ("unpaid", "partial", "rejected")), 2)

    city_bk = {}
    for r in kpi_rows:
        cn = normalize_city_name(r.get("city") or "Other")
        ce = city_bk.setdefault(cn, {
            "city": cn, "total": 0, "active": 0, "inactive": 0, "payable": 0, "non_payable": 0,
            "paid": 0, "partial": 0, "pending": 0, "unpaid": 0, "rejected": 0,
            "expected": 0.0, "verified": 0.0, "pending_amount": 0.0, "unpaid_amount": 0.0, "outstanding": 0.0,
        })
        ce["total"] += 1
        if r["status"] == "inactive":
            ce["inactive"] += 1
            continue
        ce["active"] += 1
        if r["eligible"]:
            ce["payable"] += 1
            if r["status"] == "verified":
                ce["paid"] += 1
            elif r["status"] == "partial":
                ce["partial"] += 1
            elif r["status"] == "pending":
                ce["pending"] += 1
                ce["pending_amount"] = round(ce["pending_amount"] + r["submitted"], 2)
            elif r["status"] == "rejected":
                ce["rejected"] += 1
            else:
                ce["unpaid"] += 1
            if r["payment_type"] == "rent":
                ce["expected"] = round(ce["expected"] + r["expected"], 2)
                ce["verified"] = round(ce["verified"] + min(r["verified"], r["expected"]), 2)
                ce["outstanding"] = round(ce["outstanding"] + r["outstanding"], 2)
                if r["status"] in ("unpaid", "partial", "rejected"):
                    ce["unpaid_amount"] = round(ce["unpaid_amount"] + r["outstanding"], 2)
        else:
            ce["non_payable"] += 1
    by_city_board = sorted(city_bk.values(), key=lambda x: x["city"])

    kpis = {
        "total_drivers": len(kpi_rows),
        "all_total_drivers": len(all_rows),
        "active_drivers": act_n,
        "all_active_drivers": sum(1 for r in all_rows if r["status"] != "inactive"),
        "inactive_drivers": inactive_cnt,
        "not_started": not_started_cnt,
        "rent_free": rent_free_cnt,
        "non_billable_active": non_billable_active,
        "eligible": el_n,
        "rental_eligible": len(rental_el),
        "paid": paid_cnt,
        "partial": partial_cnt,
        "unpaid": unpaid_cnt,
        "pending": pending_cnt,
        "rejected": rejected_cnt,
        "week_off": cnt("week_off"),
        "ev_issue": cnt("ev_issue"),
        "other_issue": cnt("other_issue"),
        "issues_total": issues_total,
        "progress": {
            "billable_total": el_n,
            "active_total": act_n,
            "paid_pct": pct_of(paid_cnt, el_n),
            "partial_pct": pct_of(partial_cnt, el_n),
            "pending_pct": pct_of(pending_cnt, el_n),
            "unpaid_pct": pct_of(unpaid_cnt, el_n),
            "rejected_pct": pct_of(rejected_cnt, el_n),
            "submitted_pct": pct_of(paid_cnt + partial_cnt + pending_cnt, el_n),
            "active_paid_pct": pct_of(paid_cnt, act_n),
            "active_partial_pct": pct_of(partial_cnt, act_n),
            "active_pending_pct": pct_of(pending_cnt, act_n),
            "active_unpaid_pct": pct_of(unpaid_cnt, act_n),
            "active_rejected_pct": pct_of(rejected_cnt, act_n),
            "active_non_billable_pct": pct_of(non_billable_active, act_n),
        },
        "expected": exp,
        "verified": rental_ver_applied,
        "verified_all": ver_all,
        "other_verified": other_ver,
        "pending_amount": pending_amount,
        "rental_pending_amount": rental_pending_amount,
        "unpaid_amount": unpaid_amount,
        "collection_pct": collection_pct,
        "submitted": round(sum(r["submitted"] for r in kpi_rows), 2),
        "outstanding": outstanding,
        "view_pending": sum(1 for r in el if r["status"] in pend_statuses),
        "rental_pending_view": sum(1 for r in rental_el if r["status"] in pend_statuses),
        "rental_total": len(rental_all),
        "rental_paid": sum(1 for r in rental_all if r["status"] == "verified"),
        "rental_pending": sum(1 for r in rental_all if r["eligible"] and r["status"] in pend_statuses),
        "rental_outstanding": round(sum(r["outstanding"] for r in rental_all if r["eligible"]), 2),
        "commission_total": len(comm_all),
        "commission_paid": sum(1 for r in comm_all if r["status"] == "verified"),
        "commission_pending": sum(1 for r in kpi_rows if r["payment_type"] == "commission" and r["eligible"] and r["status"] in pend_statuses) if (staff_id and staff_id != "all") else sum(1 for r in comm_all if r["eligible"] and r["status"] in pend_statuses),
        "salary_total": len(sal_all),
        "salary_paid": sum(1 for r in sal_all if r["status"] == "verified"),
        "salary_pending": sum(1 for r in kpi_rows if r["payment_type"] == "salary" and r["eligible"] and r["status"] in pend_statuses) if (staff_id and staff_id != "all") else sum(1 for r in sal_all if r["eligible"] and r["status"] in pend_statuses),
        "by_city": by_city_board,
    }
    rows = table_rows
    if sort in {k for k, _ in BOARD_COLS}:
        rows.sort(key=lambda r: (r.get(sort) is None, str(r.get(sort)).lower() if isinstance(r.get(sort), str) else (r.get(sort) or 0)),
                  reverse=dir == "desc")
    if format == "xlsx":
        status_labels = {
            "unpaid": "Not paid", "verified": "Verified", "pending": "Pending Verification",
            "partial": "Pending / Partial", "rejected": "Rejected", "week_off": "Week Off",
            "ev_issue": "EV Issue", "other_issue": "Other Issue", "rent_free": "Rent free",
            "joining": "Joining Day (Free)", "not_started": "Not started", "inactive": "Inactive",
        }
        return await xlsx_response(
            "all_drivers",
            f"All Drivers – {rng_label or d.isoformat()}",
            [c for _, c in BOARD_COLS],
            [[status_labels.get(r.get(k), r.get(k)) if k == "status" else r.get(k) for k, _ in BOARD_COLS] for r in rows],
            user,
        )
    return {"date": d.isoformat(), "kpis": kpis, "total": len(rows), "page": page, "page_size": page_size,
            "rows": rows[(page - 1) * page_size: page * page_size]}


@api.get("/overview/fleet")
async def overview_fleet(date: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, user=Depends(current_user)):
    s_str = start or date or today_ist().isoformat()
    e_str = end or start or date or today_ist().isoformat()
    try:
        D = type(today_ist())
        d0, d1 = D.fromisoformat(s_str), D.fromisoformat(e_str)
    except ValueError:
        raise HTTPException(400, "Invalid date format; expected YYYY-MM-DD")
    if d1 < d0:
        d0, d1 = d1, d0
    if (d1 - d0).days > 92:
        raise HTTPException(400, "Date range too long (max 93 days)")
    day = d0.isoformat()
    all_drivers = await db.drivers.find({}, P).to_list(20000)
    active_drivers = [d for d in all_drivers if d.get("status") == "Active"]
    vehicles = await db.vehicles.find({}, {"_id": 0, "vehicle_id": 1, "city": 1, "rental_status": 1, "status": 1}).to_list(20000)
    settings = await get_settings()
    by_drv = {}
    for t in await rent_txns.find({"payment_date": {"$gte": d0.isoformat(), "$lte": d1.isoformat()}}, P).sort("submitted_at", 1).to_list(200000):
        did = t.get("driver_id")
        if did:
            by_drv.setdefault((did, t.get("payment_date")), []).append(t)
    holders = await db.drivers.find({"current_vehicle_id": {"$ne": None}}, {"_id": 0, "current_vehicle_id": 1}).to_list(20000)
    assigned = {d["current_vehicle_id"] for d in holders if d.get("current_vehicle_id")}
    cities = {}
    def C(n):
        n = normalize_city_name(n)
        return cities.setdefault(n, {"city": n, "vehicles": 0, "rented": 0, "available": 0, "drivers": 0, "paid": 0,
            "pending": 0, "unpaid": 0, "partial": 0, "rejected": 0, "payable": 0,
            "drivers_without_vehicle": 0, "vehicles_without_driver": 0,
            "expected": 0.0, "verified": 0.0, "pending_amount": 0.0, "unpaid_amount": 0.0, "outstanding": 0.0})
    for v in vehicles:
        c = C(v.get("city")); c["vehicles"] += 1
        on = v.get("vehicle_id") in assigned
        is_active = v.get("status", "Active") == "Active"
        rs = v.get("rental_status") or "available"
        if is_active and (on or rs == "rented"):
            c["rented"] += 1
        elif is_active and rs == "available":
            c["available"] += 1
        if not on:
            c["vehicles_without_driver"] += 1
    for d in all_drivers:
        c = C(d.get("city"))
        if d.get("status") == "Active":
            c["drivers"] += 1
            if not d.get("current_vehicle_id"): c["drivers_without_vehicle"] += 1
        dd = d0
        while dd <= d1:
            r = day_row(d, by_drv.get((d["id"], dd.isoformat()), []), dd, settings)
            if r["eligible"]:
                c["payable"] += 1
                if r["status"] == "verified":
                    c["paid"] += 1
                elif r["status"] == "pending":
                    c["pending"] += 1
                    c["pending_amount"] = round(c["pending_amount"] + r["submitted"], 2)
                elif r["status"] == "partial":
                    c["partial"] += 1
                elif r["status"] == "rejected":
                    c["rejected"] += 1
                elif r["status"] == "unpaid":
                    c["unpaid"] += 1
                c["expected"] = round(c["expected"] + r["expected"], 2)
                if r["payment_type"] == "rent":
                    c["verified"] = round(c["verified"] + min(r["verified"], r["expected"]), 2)
                    c["outstanding"] = round(c["outstanding"] + r["outstanding"], 2)
                    if r["status"] in ("unpaid", "partial", "rejected"):
                        c["unpaid_amount"] = round(c["unpaid_amount"] + r["outstanding"], 2)
            dd += timedelta(days=1)
    rows = sorted(cities.values(), key=lambda x: x["city"])
    float_keys = ("expected", "verified", "pending_amount", "unpaid_amount", "outstanding")
    tot = {k: round(sum(r[k] for r in rows), 2) if k in float_keys else sum(r[k] for r in rows)
           for k in rows[0] if k != "city"} if rows else {}
    return {"date": day, "start": d0.isoformat(), "end": d1.isoformat(), "days": (d1 - d0).days + 1, "totals": tot, "cities": rows}


@api.get("/overview")
async def overview(days: int = Query(14, ge=7, le=60), date_from: str = "", date_to: str = "", user=Depends(current_user)):
    today = today_ist()
    start, month_start = today - timedelta(days=days - 1), today.replace(day=1)
    if date_from and date_to:
        try:
            d1, d2 = date.fromisoformat(date_from), date.fromisoformat(date_to)
        except ValueError:
            raise HTTPException(400, "Invalid date")
        if d2 < d1:
            d1, d2 = d2, d1
        if (d2 - d1).days > 92:
            raise HTTPException(400, "Date range too long (max 93 days)")
        today, start, month_start = d2, d1, d1
        days = (d2 - d1).days + 1
    first = min(start, month_start).isoformat()
    DRV_PROJ = {"_id": 0, "id": 1, "name": 1, "city": 1, "status": 1, "payment_type": 1, "daily_rent": 1,
                "rent_start_date": 1, "handover_date": 1, "joining_date": 1, "relieving_date": 1, "rejoin_date": 1,
                "inactive_periods": 1, "rent_free_dates": 1, "week_off_dates": 1, "day_statuses": 1,
                "adjustments": 1, "day_expected": 1, "current_vehicle_id": 1}
    all_drivers = await db.drivers.find({}, DRV_PROJ).to_list(20000)
    drivers = [d for d in all_drivers if d.get("status") == "Active"]
    total_drivers = len(all_drivers)
    settings = await get_settings()
    txns = await rent_txns.find({"payment_date": {"$gte": first, "$lte": today.isoformat()}},
                                      {"_id": 0, "driver_id": 1, "city": 1, "payment_date": 1, "amount": 1, "status": 1}).to_list(200000)
    by = {}
    for t in txns:
        by.setdefault(t["payment_date"], []).append(t)
    sums = lambda ts, s: sum(t["amount"] for t in ts if t["status"] == s)
    series = []
    for i in range(days):
        dd = start + timedelta(days=i)
        ts = by.get(dd.isoformat(), [])
        series.append({"date": dd.isoformat(), "expected": round(sum(expected_between(x, dd, dd, settings) for x in all_drivers), 2),
                       "verified": round(sums(ts, "approved"), 2), "pending": round(sums(ts, "pending"), 2)})
    mts = [t for t in txns if month_start.isoformat() <= t["payment_date"] <= today.isoformat()]
    _act_ids = {d["id"] for d in drivers}
    mts_act = [t for t in mts if t.get("driver_id") in _act_ids]
    approved_by_drv = {}
    for t in mts:
        if t.get("status") == "approved" and t.get("driver_id"):
            approved_by_drv[t["driver_id"]] = approved_by_drv.get(t["driver_id"], 0.0) + float(t.get("amount") or 0.0)

    all_vehicles = await db.vehicles.find({}, {"_id": 0, "vehicle_id": 1, "city": 1, "status": 1, "rental_status": 1}).to_list(20000)
    assigned_vids = {d["current_vehicle_id"] for d in drivers if d.get("current_vehicle_id")}
    city_map = {}

    def _c(c):
        name = normalize_city_name(c) if c else "Other"
        if name not in city_map:
            city_map[name] = {
                "city": name,
                "active_drivers": 0,
                "vehicles_total": 0,
                "vehicles_rented": 0,
                "vehicles_available": 0,
                "expected": 0.0,
                "verified": 0.0,
                "outstanding": 0.0,
            }
        return city_map[name]

    m_exp = 0.0
    m_ver_rent_applied = 0.0
    m_outstanding = 0.0
    for d in all_drivers:
        entry = _c(d.get("city"))
        if d.get("status") == "Active":
            entry["active_drivers"] += 1
        if (d.get("payment_type") or "rent") == "rent":
            drv_exp = expected_between(d, month_start, today, settings)
            drv_ver = approved_by_drv.get(d["id"], 0.0)
            drv_ver_app = round(min(drv_ver, drv_exp), 2)
            drv_out = round(max(drv_exp - drv_ver, 0.0), 2)
            entry["expected"] = round(entry["expected"] + drv_exp, 2)
            entry["verified"] = round(entry["verified"] + drv_ver_app, 2)
            entry["outstanding"] = round(entry["outstanding"] + drv_out, 2)
            m_exp += drv_exp
            m_ver_rent_applied += drv_ver_app
            m_outstanding += drv_out
    for v in all_vehicles:
        entry = _c(v.get("city"))
        entry["vehicles_total"] += 1
        if v.get("status") == "Active":
            if v.get("vehicle_id") in assigned_vids or v.get("rental_status") == "rented":
                entry["vehicles_rented"] += 1
            else:
                entry["vehicles_available"] += 1

    m_exp = round(m_exp, 2)
    m_ver_rent_applied = round(m_ver_rent_applied, 2)
    m_outstanding = round(m_outstanding, 2)
    m_ver_all = round(sums(mts, "approved"), 2)
    m_pct = round((m_ver_rent_applied / m_exp) * 100.0, 1) if m_exp > 0 else 0.0
    pending_all_docs = await rent_txns.find({"status": "pending"}, {"_id": 0, "amount": 1}).to_list(20000)

    by_city = sorted(city_map.values(), key=lambda x: x["city"])
    return {"series": series, "month": {"expected": m_exp, "verified": m_ver_rent_applied, "verified_all": m_ver_all,
                                         "pending": round(sums(mts_act, "pending"), 2),
                                         "pending_count": sum(1 for t in mts_act if t.get("status") == "pending"),
                                         "outstanding": m_outstanding, "collection_pct": m_pct},
            "counts": {"active_drivers": len(drivers), "total_drivers": total_drivers,
                       "vehicles": len(all_vehicles),
                       "vehicles_active": sum(1 for v in all_vehicles if v.get("status") == "Active"),
                       "pending_txns": len(pending_all_docs),
                       "pending_amount_total": round(sum(float(t.get("amount") or 0) for t in pending_all_docs), 2)},
            "by_city": by_city}
# ================== DRIVER APP (mobile OTP login) ==================
# Drivers created in MyVolt (db.drivers, matched by 10-digit mobile) log into
# the driver app with mobile + SMS OTP. Driver tokens carry type "driver_access"
# and a driver id (R39-DRV-...), so they never open admin APIs.
import secrets as _secrets
import requests as _requests
from fastapi import Request as _Request

DRIVER_TOKEN_DAYS = 365
REVIEWER_PHONES = {x.strip() for x in os.environ.get("REVIEWER_PHONES", "").split(",") if x.strip()}
REVIEWER_OTP = os.environ.get("REVIEWER_OTP", "").strip()
OTP_TTL_SECONDS = 300
OTP_RESEND_COOLDOWN_SECONDS = 30


def _driver_mobile(raw):
    m = importer.clean_mobile(raw or "")
    return m[-10:] if len(m) >= 10 else m


async def _driver_lockout(key):
    rec = await db.login_attempts.find_one({"identifier": key}, P)
    if rec and rec.get("count", 0) >= 5 and (rec.get("locked_until") or "") > now_iso():
        raise HTTPException(429, "Too many failed attempts. Please try again in a few minutes.")


def _driver_token(drv):
    return jwt.encode({"sub": drv.get("id"), "mobile": drv.get("mobile", ""), "role": "driver", "type": "driver_access", "tv": int(drv.get("token_version") or 0),
                       "exp": datetime.now(timezone.utc) + timedelta(days=DRIVER_TOKEN_DAYS)}, JWT_SECRET, algorithm=JWT_ALG)


async def _resolve_app_driver(request: _Request, allow_inactive: bool = False):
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
    if int(payload.get("tv") or 0) != int(drv.get("token_version") or 0):
        raise HTTPException(401, "Session expired. Please log in again.")
    if drv.get("status") == "Inactive" and not allow_inactive:
        raise HTTPException(403, "Your account is inactive. Contact your field supervisor.")
    return drv


async def current_app_driver(request: _Request):
    return await _resolve_app_driver(request, allow_inactive=False)


async def current_app_driver_allow_inactive(request: _Request):
    return await _resolve_app_driver(request, allow_inactive=True)


def _send_otp_sms(mobile, otp):
    api_id = os.environ.get("BULKSMSPLANS_API_ID")
    if not api_id:
        logger.warning("BULKSMSPLANS_API_ID not set; OTP SMS not sent")
        return
    params = {
        "api_id": api_id,
        "api_password": os.environ.get("BULKSMSPLANS_API_PASSWORD"),
        "sms_type": "Transactional",
        "sms_encoding": "text",
        "sender": os.environ.get("BULKSMSPLANS_SENDER_ID", "ROUTEX"),
        "number": mobile,
        "message": f"Your Route39 app verification OTP is {otp}. Keep it confidential for your security.",
        "template_id": os.environ.get("BULKSMSPLANS_TEMPLATE_ID", ""),
    }
    try:
        res = _requests.post("https://bulksmsplans.com/api/send_sms", params=params, timeout=10)
        logger.info("BulkSMSPlans status=%s response=%s", res.status_code, res.text[:200])
    except Exception as e:
        logger.warning("OTP SMS failed: %s", e)


class DriverOTPRequest(BaseModel):
    phone: str


class DriverOTPLogin(BaseModel):
    phone: str
    otp: str


@api.post("/driver/auth/request-otp")
async def driver_request_otp(body: DriverOTPRequest):
    mob = _driver_mobile(body.phone)
    if len(mob) != 10:
        raise HTTPException(400, "Enter a valid 10-digit mobile number")
    await _driver_lockout("driver:" + mob)
    drv = await db.drivers.find_one({"mobile": mob}, P)
    if not drv:
        raise HTTPException(400, "Driver not found with this mobile number")
    if drv.get("status") == "Inactive":
        raise HTTPException(403, "Your account is inactive. Contact your field supervisor.")
    if mob in REVIEWER_PHONES:
        return {"message": "OTP sent successfully", "expires_in": OTP_TTL_SECONDS, "resend_after": OTP_RESEND_COOLDOWN_SECONDS}

    existing = await db.otp_codes.find_one({"mobile": mob}, P)
    if existing and existing.get("last_sent_at"):
        try:
            last_dt = datetime.fromisoformat(existing["last_sent_at"])
            elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if elapsed < OTP_RESEND_COOLDOWN_SECONDS:
                wait_sec = max(1, int(OTP_RESEND_COOLDOWN_SECONDS - elapsed))
                raise HTTPException(429, f"Please wait {wait_sec}s before requesting another OTP.")
        except ValueError:
            pass

    otp = str(_secrets.randbelow(900000) + 100000)
    now_utc = datetime.now(timezone.utc)
    exp = (now_utc + timedelta(seconds=OTP_TTL_SECONDS)).isoformat()
    await db.otp_codes.update_one(
        {"mobile": mob},
        {"$set": {"otp": otp, "expires_at": exp, "last_sent_at": now_utc.isoformat()}},
        upsert=True,
    )
    await asyncio.to_thread(_send_otp_sms, mob, otp)
    return {"message": "OTP sent successfully", "expires_in": OTP_TTL_SECONDS, "resend_after": OTP_RESEND_COOLDOWN_SECONDS}


@api.post("/driver/auth/login")
async def driver_login(body: DriverOTPLogin, response: Response):
    mob = _driver_mobile(body.phone)
    key = "driver:" + mob
    await _driver_lockout(key)
    drv = await db.drivers.find_one({"mobile": mob}, P) if len(mob) == 10 else None
    if not drv:
        raise HTTPException(401, "Invalid mobile number or OTP")
    if drv.get("status") == "Inactive":
        raise HTTPException(403, "Your account is inactive. Contact your field supervisor.")

    otp_in = (body.otp or "").strip()
    is_valid = bool(REVIEWER_OTP) and mob in REVIEWER_PHONES and _secrets.compare_digest(otp_in, REVIEWER_OTP)
    if not is_valid:
        rec = await db.otp_codes.find_one({"mobile": mob}, P)
        if rec:
            if rec.get("expires_at", "") < now_iso():
                await db.otp_codes.delete_one({"mobile": mob})
                raise HTTPException(401, "OTP has expired. Please request a new one.")
            if _secrets.compare_digest(str(rec.get("otp") or ""), otp_in):
                is_valid = True
                await db.otp_codes.delete_one({"mobile": mob})

    if not is_valid:
        await db.login_attempts.update_one(
            {"identifier": key},
            {"$inc": {"count": 1}, "$set": {"locked_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}},
            upsert=True)
        raise HTTPException(401, "Invalid mobile number or OTP")

    await db.login_attempts.delete_one({"identifier": key})
    token = _driver_token(drv)
    response.set_cookie("driver_access_token", token, httponly=True, secure=True, samesite="none",
                        max_age=DRIVER_TOKEN_DAYS * 86400, path="/")
    await db.drivers.update_one({"id": drv.get("id")}, {"$set": {"last_app_login": now_iso()}})
    return {"token": token, "driver": {"id": drv.get("id"), "name": drv.get("name"), "phone": drv.get("mobile"),
                                       "driver_code": drv.get("driver_code"), "city": drv.get("city")}}


@api.post("/driver/auth/logout")
async def driver_logout(request: _Request, response: Response):
    try:
        drv = await _resolve_app_driver(request, allow_inactive=True)
        await db.drivers.update_one({"id": drv["id"]}, {"$inc": {"token_version": 1}})
    except HTTPException:
        pass
    response.delete_cookie("driver_access_token", path="/")
    return {"ok": True}


# ---------- driver app: rent account (computed from MyVolt rent rules) ----------
def _driver_day_due(drv, ds):
    base = _driver_day_due_base(drv, ds)
    if base <= 0:
        return base
    rec = (drv.get("attendance") or {}).get(ds) or {}
    if rec.get("half"):
        half = (drv.get("day_expected") or {}).get(ds)
        if half is not None:
            return min(base, float(half))
    return base


def _driver_day_due_base(drv, ds):
    if _is_driver_relieved_on(drv, ds):
        return 0.0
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


def _compute_driver_balance(drv: dict, txns: list[dict], settings: dict, today: Optional[date] = None) -> dict:
    today = today or today_ist()
    today_str = today.isoformat()
    launch_date_str = (settings or {}).get("app_launch_date") or "2026-12-01"
    if drv.get("status") == "Inactive":
        return {
            "start": today, "free": set(), "paid": {}, "today_pending_verification": False,
            "by_date": {}, "unpaid": [], "due": 0.0, "overdue_days": 0,
            "today_is_free": True, "today_due": 0.0, "today_paid_amt": 0.0, "today_short": 0.0, "today_paid": True,
            "app_rent_due": 0.0, "app_unpaid_dates": [], "app_rent_by_date": {}, "is_today_free": False,
        }
    join = drv.get("joining_date")
    join_free = joining_is_free_day(drv)
    start = date.fromisoformat(rent_start(drv)) if (drv.get("rent_start_date") or drv.get("handover_date") or join) else today
    if join_free and join:
        start = max(start, date.fromisoformat(join) + timedelta(days=1))
    try:
        start = max(start, date.fromisoformat(launch_date_str))
    except ValueError:
        pass
    free = _driver_free_dates(drv)
    free_enabled = bool((settings or {}).get("free_rent_enabled"))
    is_today_free = _is_date_in_free_rent(today_str, settings)
    if free_enabled:
        cur = start
        while cur <= today:
            cur_str = cur.isoformat()
            if _is_date_in_free_rent(cur_str, settings):
                free.add(cur_str)
            cur += timedelta(days=1)

    ptype = drv.get("payment_type") or "rent"
    paid: dict[str, float] = {}
    today_pending_verification = False
    has_today_approved = False
    for t in txns:
        if t.get("status") == "rejected":
            continue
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
        if ds not in free and not _is_driver_relieved_on(drv, ds):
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
        app_rent_by_date = {dd: v for dd, v in sorted(by_date.items()) if v > 0 and dd <= today_str and dd not in free}
        if today_short > 0 and today_str not in app_rent_by_date and not today_is_free:
            app_rent_by_date[today_str] = today_short
        app_unpaid_dates = sorted(app_rent_by_date)
        app_rent_due = round(sum(app_rent_by_date.values()), 2)

    return {
        "start": start, "free": free, "paid": paid, "today_pending_verification": today_pending_verification,
        "by_date": by_date, "unpaid": unpaid, "due": due, "overdue_days": overdue_days,
        "today_is_free": today_is_free, "today_due": today_due, "today_paid_amt": today_paid_amt,
        "today_short": today_short, "today_paid": today_paid,
        "app_rent_due": app_rent_due, "app_unpaid_dates": app_unpaid_dates, "app_rent_by_date": app_rent_by_date,
        "is_today_free": is_today_free,
    }


async def _driver_account(drv):
    today = today_ist()
    today_str = today.isoformat()
    settings = await get_settings()
    launch_date_str = settings.get("app_launch_date") or "2026-12-01"
    if drv.get("status") == "Inactive":
        ptype = drv.get("payment_type") or "rent"
        return {
            "status": "inactive",
            "payment_type": ptype,
            "scheme_label": "Salary Basis" if ptype == "salary" else ("Commission Basis" if ptype == "commission" else "Rental Basis"),
            "salary": float(drv.get("salary") or 0.0),
            "commission_pct": float(drv.get("commission_pct") or 50.0),
            "rent_due": 0.0,
            "outstanding_amount": 0.0,
            "extra_km_due": 0,
            "unpaid_dates": [],
            "rent_by_date": {},
            "overdue_days": 0,
            "today_date": today_str,
            "today_due": 0.0,
            "today_short": 0.0,
            "today_paid": True,
            "today_is_week_off": False,
            "today_day_status": None,
            "launch_date": launch_date_str,
            "today_pending_verification": False,
            "today_paid_amount": 0.0,
            "daily_rent": float(drv.get("daily_rent") or 0),
            "pending_catchup": False,
            "rent_popup_locked": False,
            "historical_rent_due": 0.0,
            "historical_unpaid_dates": [],
            "is_free_today": True,
            "free_rent_active": False,
            "free_rent_reason": None,
            "free_rent_image_url": None,
            "free_rent_date": None,
        }
    free_date_str = settings.get("free_rent_date") or today_str
    free_reason = settings.get("free_rent_reason") or "No Rent Day"
    free_image_url = settings.get("free_rent_image_url") or ""
    ptype = drv.get("payment_type") or "rent"
    txns = await rent_txns.find({"driver_id": drv.get("id"), "status": {"$ne": "rejected"}},
                                      {"_id": 0, "payment_date": 1, "amount": 1, "status": 1}).to_list(20000)
    bal = _compute_driver_balance(drv, txns, settings, today)
    today_pending_verification = bal["today_pending_verification"]
    due = bal["due"]
    unpaid = bal["unpaid"]
    today_is_free = bal["today_is_free"]
    today_due = bal["today_due"]
    today_paid_amt = bal["today_paid_amt"]
    today_short = bal["today_short"]
    today_paid = bal["today_paid"]
    app_rent_due = bal["app_rent_due"]
    app_unpaid_dates = bal["app_unpaid_dates"]
    app_rent_by_date = bal["app_rent_by_date"]
    is_today_free = bal["is_today_free"]

    today_day_status = ((drv.get("day_statuses") or {}).get(today_str) or {}).get("type")
    today_is_week_off = (today_day_status == "week_off") or (today_str in (drv.get("week_off_dates") or []))

    return {
        "status": "blocked" if drv.get("status") == "Suspended" else ("overdue" if (not today_paid or (app_rent_due > 0 and ptype == "rent")) else "active"),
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
        "today_short": round(today_short, 2),
        "today_paid": today_paid,
        "today_is_week_off": today_is_week_off,
        "today_day_status": today_day_status,
        "launch_date": launch_date_str,
        "today_pending_verification": today_pending_verification,
        "today_paid_amount": round(today_paid_amt, 2),
        "daily_rent": float(drv.get("daily_rent") or 0),
        "pending_catchup": False,
        "rent_popup_locked": False,
        "historical_rent_due": due,
        "historical_unpaid_dates": unpaid,
        "is_free_today": today_is_free,
        "today_attendance_pending": _attendance_unmarked(drv, today_str),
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
async def driver_me(drv=Depends(current_app_driver_allow_inactive)):
    if drv.get("status") != "Inactive":
        await _reconcile_razorpay_orders(driver_id=drv["id"], lookback_days=14)
    today_dt = today_ist()
    today_str = today_dt.isoformat()
    suspended = drv.get("status") == "Suspended"
    is_inactive = drv.get("status") == "Inactive"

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
        "reason": settings.get("free_rent_reason") or "Free Rent Day",
        "image_url": settings.get("free_rent_image_url") or "",
        "banner_url": settings.get("free_rent_image_url") or "",
        "time_text": f"From 12:00 AM on {from_d} to 11:59 PM on {to_d} (Daily rent resumes at 12:00 AM midnight)",
    }

    # Find unresolved rejected payments (where accounts team rejected payment and no subsequent pending/approved payment exists)
    rejected_txns = await rent_txns.find({"driver_id": drv.get("id"), "status": "rejected"}, P).sort("verified_at", -1).to_list(20)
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
            "relieving_date": drv.get("relieving_date"), "relieving_reason": drv.get("relieving_reason"),
            "rejoin_date": drv.get("rejoin_date"),
            "paid_leaves": drv.get("paid_leaves", []),
            "leaves_taken_this_month": sum(1 for k, v in (drv.get("day_statuses") or {}).items() if k.startswith(today_str[:7]) and (v or {}).get("type") == "week_off"),
            "leave_quota": 3,
            "employment_type": drv.get("employment_type"),
            "account_deletion_request": {"requested_at": drv.get("deletion_requested_at")} if drv.get("account_deletion_requested") else None,
        },
        "rental": _driver_rental(drv), "account": await _driver_account(drv), "deposit": None,
        "free_rent": free_rent_info,
        "rejected_payments": unresolved_rejected,
        "inactive_account": is_inactive,
        "inactive_message": "Your account is inactive. Contact your field supervisor." if is_inactive else None,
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
    await _reconcile_razorpay_orders(driver_id=drv["id"], lookback_days=14)
    txns = await rent_txns.find({"driver_id": drv["id"]}, P).sort("submitted_at", -1).to_list(2000)
    groups = {}
    for t in txns:
        fid = t.get("file_id")
        t_ptype = t.get("payment_type") or drv.get("payment_type") or "rent"
        t_kind = "commission" if t_ptype == "commission" else ("salary" if t_ptype == "salary" else "daily")
        g = groups.setdefault(t.get("group_id") or t.get("app_payment_id") or t["id"], {
            "id": t.get("group_id") or t.get("app_payment_id") or t["id"], "kind": t_kind, "amount": 0.0, "covers_dates": [],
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
            if len(_utr_key(cand)) >= 6:
                dup_ocr = await find_duplicate_utr(cand)
                if dup_ocr:
                    raise HTTPException(409, _dup_utr_msg(cand.strip().upper(), dup_ocr))
                extracted_utr = cand.strip().upper()
        except HTTPException:
            raise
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

    uk_proof = _active_utr_key(clean_utr)
    txn = {
        "id": txn_id,
        "driver_id": drv.get("id"),
        "driver_name": drv.get("name"),
        "driver_code": drv.get("driver_code"),
        "vehicle_id": veh.get("vehicle_id") if veh else None,
        "vehicle_no": veh.get("reg_no", "") if veh else drv.get("vehicle_no"),
        "city": drv.get("city"),
        "payment_date": pd_str,
        "amount": final_amount,
        "utr": clean_utr,
        **({"utr_key": uk_proof} if uk_proof else {}),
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
    try:
        await db.transactions.insert_one(txn)
    except DuplicateKeyError:
        dup_r = await find_duplicate_utr(clean_utr)
        raise HTTPException(409, _dup_utr_msg(clean_utr, dup_r) if dup_r else f"Duplicate UTR {clean_utr} already exists")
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
    # Sync any prior completed Razorpay payment for this driver before creating a new order
    await _reconcile_razorpay_orders(driver_id=drv["id"], lookback_days=14, force=True)
    acct = await _driver_account(drv)
    _drv_ptype = drv.get("payment_type") or "rent"
    if body.kind in ("salary", "commission") and _drv_ptype == "rent":
        raise HTTPException(400, "This driver is on a rent plan. Please pay rent instead of salary/commission.")
    ptype = body.kind if body.kind in ("salary", "commission") else (body.payment_type or _drv_ptype)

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

    if body.kind in ("commission", "salary") and not clean_platform_shots:
        raise HTTPException(400, "Ride screenshot required (Rapido / Ola / Uber)")

    if body.payment_date:
        try:
            pd_obj = date.fromisoformat(body.payment_date)
        except ValueError:
            raise HTTPException(400, "Invalid payment_date format (expected YYYY-MM-DD)")
        today_d = today_ist()
        tomorrow_d = today_d + timedelta(days=1)
        if body.kind in ("daily", "outstanding", "salary", "commission"):
            if pd_obj > tomorrow_d:
                raise HTTPException(400, "Advance payment is allowed only for tomorrow (1 day ahead).")
            if ptype == "rent" and ((drv.get("day_statuses") or {}).get(body.payment_date) or {}).get("type") == "week_off":
                raise HTTPException(400, "You are on Week-off on this date — no need to pay.")
            existing_date_txns = await rent_txns.find(
                {"driver_id": drv["id"], "payment_date": body.payment_date, "status": {"$ne": "rejected"}},
                {"_id": 0, "amount": 1},
            ).to_list(50)
            if existing_date_txns:
                if ptype in ("salary", "commission"):
                    raise HTTPException(409, f"Payment for {body.payment_date} is already paid/submitted.")
                day_due_amt = _driver_day_due(drv, body.payment_date)
                paid_on_date = sum(float(t.get("amount") or 0) for t in existing_date_txns)
                if day_due_amt <= 0 or paid_on_date >= day_due_amt:
                    raise HTTPException(409, f"Payment for {body.payment_date} is already paid/submitted.")
                remaining_due = round(day_due_amt - paid_on_date, 2)
                if order_amount > remaining_due + 0.01:
                    raise HTTPException(400, f"Amount exceeds remaining due ₹{remaining_due:g} for {body.payment_date}.")
            if pd_obj == tomorrow_d:
                if ptype == "rent":
                    unpaid_prior = acct.get("unpaid_dates") or []
                else:
                    launch_str = settings_cache_launch = (await get_settings()).get("app_launch_date") or "2026-12-01"
                    join_str = drv.get("joining_date")
                    p_start = date.fromisoformat(rent_start(drv)) if (drv.get("rent_start_date") or drv.get("handover_date") or join_str) else today_d
                    if joining_is_free_day(drv) and join_str:
                        p_start = max(p_start, date.fromisoformat(join_str) + timedelta(days=1))
                    try:
                        p_start = max(p_start, date.fromisoformat(launch_str))
                    except ValueError:
                        pass
                    free_set = _driver_free_dates(drv)
                    prior_txns = await rent_txns.find(
                        {"driver_id": drv["id"], "status": {"$ne": "rejected"}},
                        {"_id": 0, "payment_date": 1},
                    ).to_list(20000)
                    paid_dates_set = {t.get("payment_date") for t in prior_txns}
                    unpaid_prior = []
                    cur_p = p_start
                    cfg = await get_settings()
                    while cur_p <= today_d:
                        pds = cur_p.isoformat()
                        if pds not in free_set and not _is_date_in_free_rent(pds, cfg) and pds not in paid_dates_set:
                            unpaid_prior.append(pds)
                        cur_p += timedelta(days=1)
                if unpaid_prior:
                    raise HTTPException(400, f"Please pay pending date(s) first before paying for tomorrow: {', '.join(unpaid_prior)}")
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
                    "payment_capture": 1,
                    "receipt": oid_[:40],
                    "notes": {
                        "driver_id": drv.get("id"),
                        "driver_code": drv.get("driver_code") or "",
                        "driver_name": drv.get("name") or "",
                        "city": drv.get("city") or "",
                        "payment_id": oid_,
                        **_rzp_dates_to_notes(dates),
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


# Razorpay limits: max 15 note keys, max 256 chars per value. 5 keys are used for driver/order identity,
# so dates are split across "dates", "dates_2" .. "dates_10" (20 dates per key = up to 200 dates, every date kept).
_RZP_DATES_PER_NOTE = 20
_RZP_DATE_NOTE_KEYS = ["dates"] + [f"dates_{i}" for i in range(2, 11)]


def _rzp_dates_to_notes(dates) -> dict:
    clean = sorted({str(d).strip() for d in (dates or []) if d})
    out = {}
    for i, key in enumerate(_RZP_DATE_NOTE_KEYS):
        chunk = clean[i * _RZP_DATES_PER_NOTE:(i + 1) * _RZP_DATES_PER_NOTE]
        if not chunk:
            break
        out[key] = ",".join(chunk)
    if not out:
        out["dates"] = ""
    return out


def _rzp_dates_from_notes(notes) -> list:
    if not isinstance(notes, dict):
        return []
    found = set()
    for key in _RZP_DATE_NOTE_KEYS:
        for x in str(notes.get(key) or "").split(","):
            x = x.strip()
            if not x:
                continue
            try:
                date.fromisoformat(x)
                found.add(x)
            except ValueError:
                pass
    return sorted(found)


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


async def _generate_and_store_rzp_receipt(
    drv: dict,
    veh: Optional[dict],
    pay_date: str,
    amt: float,
    utr_val: str,
    gateway_txn_id: str,
    rzp_order_id: Optional[str],
    paid_at: str,
    rzp_sub_method: Optional[str],
    rzp_vpa: Optional[str],
    order_ptype: str,
) -> Optional[str]:
    try:
        png_bytes = await asyncio.to_thread(
            _generate_razorpay_receipt_png,
            drv, veh, pay_date, amt, utr_val, gateway_txn_id,
            rzp_order_id, paid_at, rzp_sub_method, rzp_vpa,
            order_ptype, drv.get("commission_pct"),
        )
        storage_path = f"{APP_NAME}/screenshots/razorpay/{drv['id']}/{uuid.uuid4()}.png"
        put_res = await asyncio.to_thread(storage.put_object, storage_path, png_bytes, "image/png")
        fid = str(uuid.uuid4())
        await db.files.insert_one({
            "id": fid,
            "storage_path": put_res["path"],
            "content_type": "image/png",
            "original_filename": f"razorpay_{pay_date}_{utr_val}.png",
            "size": len(png_bytes),
            "uploaded_by": RAZORPAY_VERIFIER["id"],
            "owner_driver_id": drv["id"],
            "sha256": hashlib.sha256(png_bytes).hexdigest(),
            "is_deleted": False,
            "created_at": paid_at,
        })
        return fid
    except Exception as exc:
        logger.error("Failed to generate Razorpay receipt image for %s: %s", drv.get("id"), exc)
        return None


async def _resolve_razorpay_duplicate_utr(
    dup: dict,
    drv: dict,
    pay_date: str,
    amt: float,
    utr_val: str,
    exact_utr: str,
    gateway_txn_id: str,
    rzp_order_id: Optional[str],
    paid_at: str,
    rzp_sub_method: Optional[str],
    rzp_vpa: Optional[str],
    order_ptype: str,
    veh: Optional[dict],
    order_id: str,
    platform_screenshots: dict,
) -> tuple[str, str, Optional[str], float]:
    """Prevent duplicate transaction creation when a Razorpay UTR already exists in DB."""
    if dup.get("driver_id") == drv["id"]:
        link_fid = dup.get("file_id")
        if not link_fid:
            link_fid = await _generate_and_store_rzp_receipt(
                drv, veh, dup.get("payment_date") or pay_date, float(dup.get("amount") or amt),
                utr_val, gateway_txn_id, rzp_order_id, paid_at, rzp_sub_method, rzp_vpa, order_ptype,
            )
        patch = {}
        if link_fid and not dup.get("file_id"):
            patch["file_id"] = link_fid
        if gateway_txn_id and not dup.get("razorpay_payment_id"):
            patch["razorpay_payment_id"] = gateway_txn_id
        if rzp_order_id and not dup.get("razorpay_order_id"):
            patch["razorpay_order_id"] = rzp_order_id
        if exact_utr and not dup.get("razorpay_utr"):
            patch["razorpay_utr"] = exact_utr
        if order_id and not dup.get("app_payment_id"):
            patch["app_payment_id"] = order_id
        if platform_screenshots:
            merged_shots = {**(dup.get("platform_screenshots") or {}), **platform_screenshots}
            if merged_shots != (dup.get("platform_screenshots") or {}):
                patch["platform_screenshots"] = merged_shots
        if patch:
            await db.transactions.update_one({"id": dup["id"]}, {"$set": patch})
        await audit(
            DRIVER_APP_USER,
            "Razorpay payment matched existing UTR (duplicate prevented)",
            "transaction",
            dup["id"],
            None,
            f"UTR {utr_val} already recorded in {dup['id']} on {dup.get('payment_date')} · linked receipt {link_fid or 'existing'}",
            drv["id"],
        )
        return ("linked", dup["id"], link_fid, float(dup.get("amount") or amt))

    await audit(
        DRIVER_APP_USER,
        "Razorpay payment blocked: duplicate UTR",
        "transaction",
        dup["id"],
        None,
        f"Blocked duplicate UTR {utr_val} ({gateway_txn_id}) for {drv.get('driver_code')} — already used by {dup.get('driver_name')} ({dup.get('driver_code')})",
        drv["id"],
    )
    return ("blocked", dup["id"], None, 0.0)


async def _finalize_driver_payment(
    order: dict,
    drv: dict,
    gateway_txn_id: str,
    method_label: str = "Razorpay",
    rzp_order_id: Optional[str] = None,
    rzp_signature: Optional[str] = None,
) -> dict:
    paid_at = now_iso()
    stale_cutoff = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()

    # Check if already cleanly finalized (ALL covered dates have non-rejected transaction docs)
    cur_order = await db.driver_payment_orders.find_one({"id": order["id"]}, P) or order
    expected_dates = sorted({str(d).strip() for d in (cur_order.get("covers_dates") or []) if d})
    needs_paid_repair = False
    if cur_order.get("status") == "paid" and cur_order.get("txn_ids"):
        existing_docs = await db.transactions.find(
            {"id": {"$in": cur_order["txn_ids"]}},
            {"_id": 0, "id": 1, "payment_date": 1},
        ).to_list(100)
        covered_now = {d.get("payment_date") for d in existing_docs if d.get("payment_date")}
        all_covered = (all(ed in covered_now for ed in expected_dates) if expected_dates else len(existing_docs) > 0)
        if existing_docs and all_covered:
            efid = cur_order.get("file_id")
            ep_shots = cur_order.get("platform_screenshots") or {}
            return {
                "already": True,
                "transaction_id": cur_order.get("utr") or cur_order.get("transaction_id") or gateway_txn_id,
                "utr": cur_order.get("utr") or cur_order.get("transaction_id") or gateway_txn_id,
                "razorpay_payment_id": cur_order.get("razorpay_payment_id") or gateway_txn_id,
                "file_id": efid,
                "receipt_url": f"/api/driver/files/{efid}" if efid else None,
                "platform_screenshots": ep_shots,
                "platform_screenshot_urls": {k: f"/api/driver/files/{v}" for k, v in ep_shots.items() if v},
                "paid_at": cur_order.get("verified_at") or paid_at,
                "amount": cur_order.get("amount") or order.get("amount"),
                "method": cur_order.get("method") or method_label,
                "txn_ids": cur_order.get("txn_ids") or [],
                "payment_date": (cur_order.get("paid_dates") or [None])[0],
            }
        needs_paid_repair = True

    claim_or = [
        {"status": {"$nin": ["paid", "processing"]}},
        {"status": "processing", "processing_at": {"$lt": stale_cutoff}},
        {"status": "paid", "$or": [{"txn_ids": {"$exists": False}}, {"txn_ids": []}]},
    ]
    if len(expected_dates) > 1:
        claim_or.append({"status": "paid", "$expr": {"$lt": [{"$size": {"$ifNull": ["$txn_ids", []]}}, len(expected_dates)]}})
    if needs_paid_repair:
        claim_or.append({"status": "paid"})

    claimed = await db.driver_payment_orders.find_one_and_update(
        {"id": order["id"], "$or": claim_or},
        {"$set": {
            "status": "processing",
            "processing_at": paid_at,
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
            "txn_ids": existing.get("txn_ids") or [],
            "payment_date": (existing.get("paid_dates") or [None])[0],
        }

    try:
        # Fetch exact Bank UTR / RRN and payment mode from Razorpay Payment API when available
        exact_utr = (order.get("utr") or gateway_txn_id or "").strip().upper()
        if exact_utr == str(order.get("transaction_id") or "").strip().upper() and not exact_utr:
            exact_utr = gateway_txn_id
        rzp_sub_method = None
        rzp_vpa = None
        rzp_captured = (rzp_client is None) and str(gateway_txn_id or "").startswith("SBX-")
        if rzp_client and gateway_txn_id and str(gateway_txn_id).startswith("pay_"):
            try:
                rzp_payment = await asyncio.to_thread(rzp_client.payment.fetch, gateway_txn_id)
                acq = (rzp_payment or {}).get("acquirer_data") or {}
                cand = acq.get("rrn") or acq.get("upi_transaction_id") or acq.get("bank_transaction_id") or acq.get("auth_code")
                if cand and len(_utr_key(str(cand))) >= 6:
                    exact_utr = str(cand).strip().upper()
                rzp_sub_method = (rzp_payment or {}).get("method")
                rzp_vpa = (rzp_payment or {}).get("vpa")
                rzp_captured = str((rzp_payment or {}).get("status") or "").lower() == "captured"
            except Exception as exc:
                logger.info("Razorpay payment.fetch skipped/fallback for %s: %s", gateway_txn_id, exc)

        drv_name = drv.get("name") or "Driver"
        drv_city = normalize_city_name(drv.get("city") or "Bangalore")
        dates = sorted({str(d).strip() for d in (order.get("covers_dates") or [today_ist().isoformat()]) if d})
        is_multi = len(dates) > 1
        gid = f"CMB-APP-{order['id'][-8:].upper()}" if is_multi else None
        raw_ca = order.get("covers_amounts")
        if isinstance(raw_ca, dict):
            covers_amounts = raw_ca
        elif isinstance(raw_ca, list):
            covers_amounts = {dates[i]: raw_ca[i] for i in range(min(len(dates), len(raw_ca)))}
        else:
            covers_amounts = {}
        order_amount = float(order.get("amount") or drv.get("daily_rent") or 0.0)
        per_day_amt = round(order_amount / max(len(dates), 1), 2)
        veh = await db.vehicles.find_one({"vehicle_id": drv.get("current_vehicle_id")}, P) if drv.get("current_vehicle_id") else None
        platform_screenshots = order.get("platform_screenshots") or {}
        order_ptype = order.get("payment_type") or drv.get("payment_type") or "rent"

        admin_users = await db.users.find({"active": True, "role": {"$in": ["admin", "accounts", "staff"]}}, {"_id": 0, "id": 1}).to_list(200)

        # Exact same UTR across every covered date (never append -1/-2 suffixes); 1 row holds unique utr_key.
        utr_val = exact_utr
        uk = _active_utr_key(utr_val)
        # If recovering a partial multi-day order where some existing txn already holds utr_key or lacks group_id, align it cleanly.
        group_key_taken = False
        if is_multi:
            pre_txns = await db.transactions.find(
                {"driver_id": drv["id"], "$or": [{"app_payment_id": order["id"]}, *([{"razorpay_payment_id": gateway_txn_id}] if gateway_txn_id else [])], "status": {"$ne": "rejected"}},
                {"_id": 0, "id": 1, "group_id": 1, "utr_key": 1},
            ).to_list(50)
            for pt in pre_txns:
                if not pt.get("group_id"):
                    await db.transactions.update_one(
                        {"id": pt["id"]},
                        {"$set": {"group_id": gid, "group_dates": dates, "group_total": round(order_amount, 2)}},
                    )
                if pt.get("utr_key") == uk:
                    group_key_taken = True

        # For multi-day combined payments, generate ONE receipt showing the full order amount and all covered dates
        shared_fid = None
        if is_multi:
            try:
                fmt_list = [date.fromisoformat(dx).strftime("%d %b %Y") for dx in dates]
                receipt_date_label = ", ".join(fmt_list) if len(fmt_list) <= 2 else f"{fmt_list[0]} - {fmt_list[-1]} ({len(dates)}d)"
            except Exception:
                receipt_date_label = ", ".join(dates)
            shared_fid = await _generate_and_store_rzp_receipt(
                drv, veh, receipt_date_label, round(order_amount, 2), utr_val, gateway_txn_id, rzp_order_id,
                paid_at, rzp_sub_method, rzp_vpa, order_ptype,
            )

        total = 0.0
        created_ids = []
        new_created_ids = []
        first_fid = shared_fid
        duplicate_blocked_of = None
        for idx, d in enumerate(dates):
            amt = float(covers_amounts.get(d)) if (len(dates) > 1 and covers_amounts.get(d) is not None) else (per_day_amt if len(dates) > 1 else order_amount)
            amt = round(amt, 2)

            # Idempotency guard per payment_date: avoid skipping dates 2..N of a multi-day payment!
            existing_or = [{"app_payment_id": order["id"], "payment_date": d, "status": {"$ne": "rejected"}}]
            if gateway_txn_id:
                existing_or.append({"razorpay_payment_id": gateway_txn_id, "payment_date": d, "status": {"$ne": "rejected"}})
            existing_txn = await db.transactions.find_one({"$or": existing_or}, P)
            if existing_txn:
                if existing_txn["id"] not in created_ids:
                    created_ids.append(existing_txn["id"])
                if first_fid is None and existing_txn.get("file_id"):
                    first_fid = existing_txn["file_id"]
                total += float(existing_txn.get("amount") or amt)
                continue

            prior = await db.transactions.find_one({"driver_id": drv["id"], "payment_date": d, "status": {"$ne": "rejected"}})

            # Strict UTR uniqueness guard before insert (catches duplicate UTR across different payments/drivers)
            dup = await find_duplicate_utr(utr_val, exclude_group_id=gid)
            if dup:
                outcome, ref_id, link_fid, link_amt = await _resolve_razorpay_duplicate_utr(
                    dup, drv, d, amt, utr_val, exact_utr, gateway_txn_id, rzp_order_id,
                    paid_at, rzp_sub_method, rzp_vpa, order_ptype, veh, order["id"], platform_screenshots,
                )
                if outcome == "linked":
                    if ref_id not in created_ids:
                        created_ids.append(ref_id)
                    if first_fid is None and link_fid:
                        first_fid = link_fid
                    total += link_amt
                else:
                    duplicate_blocked_of = duplicate_blocked_of or ref_id
                continue

            # Auto-generate official Razorpay Payment Receipt Screenshot PNG and store in files (shared across multi-day group)
            if is_multi and shared_fid:
                fid = shared_fid
            else:
                fid = await _generate_and_store_rzp_receipt(
                    drv, veh, d, amt, utr_val, gateway_txn_id, rzp_order_id,
                    paid_at, rzp_sub_method, rzp_vpa, order_ptype,
                )
            if first_fid is None and fid:
                first_fid = fid

            txn_id = f"TXN-APP-{uuid.uuid4().hex[:6].upper()}"
            while await db.transactions.find_one({"id": txn_id}):
                txn_id = f"TXN-APP-{uuid.uuid4().hex[:6].upper()}"

            # Only one row per group holds utr_key (last date when fresh, or first un-keyed row if last already exists)
            is_primary = (not is_multi) or (not group_key_taken and idx == len(dates) - 1)
            set_utr_key = bool(uk and (not is_multi or (not group_key_taken and idx == len(dates) - 1)))
            if is_multi and not group_key_taken and not set_utr_key:
                # If all later dates already existed without utr_key, let the current row hold it if nothing else has it
                later_missing = await db.transactions.find_one({"group_id": gid, "utr_key": uk}, {"_id": 1})
                if not later_missing and idx == len(dates) - 1:
                    set_utr_key = bool(uk)
                    is_primary = True

            txn = {
                "id": txn_id,
                "driver_id": drv["id"],
                "driver_name": drv_name,
                "driver_code": drv.get("driver_code"),
                "vehicle_id": veh.get("vehicle_id") if veh else None,
                "vehicle_no": veh.get("reg_no", "") if veh else drv.get("vehicle_no"),
                "city": drv_city,
                "payment_date": d,
                "amount": amt,
                "utr": utr_val,
                **({"utr_key": uk} if set_utr_key else {}),
                **({"group_id": gid, "group_dates": dates, "group_total": round(order_amount, 2), "group_primary": is_primary} if is_multi else {}),
                "method": method_label,
                "file_id": fid,
                "remarks": (f"Combined online payment ({len(dates)} days) via {method_label}" if is_multi else f"Online payment via {method_label}") + (f" ({rzp_sub_method.upper()})" if rzp_sub_method else "") + (f" · Order {rzp_order_id}" if rzp_order_id else ""),
                "payment_type": order_ptype,
                "earnings": order.get("earnings"),
                "platform_screenshots": platform_screenshots,
                "is_split": bool(prior),
                "status": "approved" if rzp_captured else "pending",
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
                "verified_by": RAZORPAY_VERIFIER["id"] if rzp_captured else None,
                "verified_by_name": RAZORPAY_VERIFIER["name"] if rzp_captured else None,
                "verified_at": paid_at if rzp_captured else None,
                "rejection_reason": None,
                "rejection_history": [],
                "corrections": [],
                "version": 1,
            }
            try:
                await db.transactions.insert_one(txn)
                if set_utr_key:
                    group_key_taken = True
            except DuplicateKeyError:
                dup_race = await find_duplicate_utr(utr_val, exclude_group_id=gid)
                if dup_race:
                    outcome, ref_id, link_fid, link_amt = await _resolve_razorpay_duplicate_utr(
                        dup_race, drv, d, amt, utr_val, exact_utr, gateway_txn_id, rzp_order_id,
                        paid_at, rzp_sub_method, rzp_vpa, order_ptype, veh, order["id"], platform_screenshots,
                    )
                    if outcome == "linked":
                        if ref_id not in created_ids:
                            created_ids.append(ref_id)
                        if first_fid is None and link_fid:
                            first_fid = link_fid
                        total += link_amt
                    else:
                        duplicate_blocked_of = duplicate_blocked_of or ref_id
                else:
                    duplicate_blocked_of = duplicate_blocked_of or utr_val
                continue
            created_ids.append(txn_id)
            new_created_ids.append((txn_id, d, amt, fid))
            if order_ptype in ("commission", "salary"):
                await db.drivers.update_one({"id": drv["id"], f"day_expected.{d}": {"$exists": False}}, {"$set": {f"day_expected.{d}": amt}})
            await audit(
                DRIVER_APP_USER,
                "Payment via Driver App (Auto-verified: Razorpay captured)" if rzp_captured else "Payment submitted via Driver App (Pending Accounts)",
                "transaction",
                txn_id,
                None,
                f"{inr(amt)} · UTR {utr_val} · {gateway_txn_id} · {method_label} · driver app ({txn['payment_type']}) · " + ("auto-verified (Razorpay captured)" if rzp_captured else "pending accounts verification"),
                drv["id"],
            )
            total += amt

        if admin_users and new_created_ids:
            if is_multi:
                rep_tid, rep_d, _, rep_fid = new_created_ids[-1]
                try:
                    fmt_all = [date.fromisoformat(dx).strftime("%d %b %Y") for dx in dates]
                    fmt_span = ", ".join(fmt_all) if len(fmt_all) <= 2 else f"{fmt_all[0]}–{fmt_all[-1]} ({len(dates)} days)"
                except Exception:
                    fmt_span = ", ".join(dates)
                notif_amt = round(order_amount, 2)
                notif_msg = f"{drv_name} ({drv.get('driver_code') or drv.get('mobile')}) paid {inr(notif_amt)} combined for {fmt_span} via Razorpay · UTR {utr_val} — Pending Accounts Verification"
                await db.notifications.insert_many([
                    {
                        "id": str(uuid.uuid4()),
                        "user_id": au["id"],
                        "type": "driver_payment_received",
                        "txn_id": rep_tid,
                        "driver_id": drv["id"],
                        "driver_name": drv_name,
                        "driver_code": drv.get("driver_code"),
                        "amount": notif_amt,
                        "payment_date": rep_d,
                        "group_dates": dates,
                        "utr": utr_val,
                        "method": method_label,
                        "file_id": first_fid or rep_fid,
                        "read": False,
                        "created_at": paid_at,
                        "message": notif_msg,
                    }
                    for au in admin_users
                ])
            else:
                for n_tid, n_d, n_amt, n_fid in new_created_ids:
                    try:
                        fmt_d = date.fromisoformat(n_d).strftime("%d %b %Y")
                    except Exception:
                        fmt_d = n_d
                    notif_msg = f"{drv_name} ({drv.get('driver_code') or drv.get('mobile')}) paid {inr(n_amt)} for {fmt_d} via Razorpay · UTR {utr_val} — Pending Accounts Verification"
                    await db.notifications.insert_many([
                        {
                            "id": str(uuid.uuid4()),
                            "user_id": au["id"],
                            "type": "driver_payment_received",
                            "txn_id": n_tid,
                            "driver_id": drv["id"],
                            "driver_name": drv_name,
                            "driver_code": drv.get("driver_code"),
                            "amount": n_amt,
                            "payment_date": n_d,
                            "utr": utr_val,
                            "method": method_label,
                            "file_id": n_fid,
                            "read": False,
                            "created_at": paid_at,
                            "message": notif_msg,
                        }
                        for au in admin_users
                    ])

        if not created_ids and duplicate_blocked_of:
            await db.driver_payment_orders.update_one(
                {"id": order["id"]},
                {"$set": {
                    "status": "duplicate_blocked",
                    "duplicate_of_txn_id": duplicate_blocked_of,
                    "utr": exact_utr,
                }, "$unset": {"processing_at": ""}},
            )
            return {
                "already": True,
                "duplicate_blocked": True,
                "duplicate_of_txn_id": duplicate_blocked_of,
                "transaction_id": exact_utr,
                "utr": exact_utr,
                "razorpay_payment_id": gateway_txn_id,
                "file_id": None,
                "receipt_url": None,
                "platform_screenshots": {},
                "platform_screenshot_urls": {},
                "paid_at": paid_at,
                "amount": round(order_amount, 2),
                "method": method_label,
                "txn_ids": [],
                "payment_date": dates[0] if dates else None,
            }

        await db.driver_payment_orders.update_one(
            {"id": order["id"]},
            {"$set": {
                "status": "paid",
                "verified_at": paid_at,
                "txn_ids": created_ids,
                "paid_dates": dates,
                "utr": exact_utr,
                "file_id": first_fid,
                "receipt_url": f"/api/driver/files/{first_fid}" if first_fid else None,
            }, "$unset": {"processing_at": ""}},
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
    except Exception as exc:
        logger.exception("_finalize_driver_payment failed for order %s: %s", order["id"], exc)
        await db.driver_payment_orders.update_one(
            {"id": order["id"], "status": "processing"},
            {"$set": {"status": "pending", "finalize_error": str(exc)}, "$unset": {"processing_at": ""}},
        )
        raise


@api.post("/driver/payments/verify")
async def driver_payments_verify(body: DriverVerifyIn, drv=Depends(current_app_driver)):
    order = await db.driver_payment_orders.find_one({"id": body.payment_id, "driver_id": drv.get("id")}, P)
    if not order:
        raise HTTPException(404, "Payment order not found")
    if order.get("status") == "paid" and order.get("txn_ids"):
        efid = order.get("file_id")
        ep_shots = order.get("platform_screenshots") or {}
        expected_dates = sorted({str(d).strip() for d in (order.get("covers_dates") or []) if d})
        existing_txns = await db.transactions.find(
            {"id": {"$in": order.get("txn_ids") or []}},
            {"_id": 0, "id": 1, "status": 1, "payment_date": 1},
        ).to_list(100)
        covered_dates = {t.get("payment_date") for t in existing_txns if t.get("payment_date")}
        first_txn = existing_txns[0] if existing_txns else None
        if first_txn and (not expected_dates or all(d in covered_dates for d in expected_dates)):
            t_st = first_txn.get("status") or "pending"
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
        gw_oid = order.get("gateway_order_id")
        sig_ok = False
        if body.razorpay_order_id and body.razorpay_payment_id and body.razorpay_signature:
            if gw_oid and body.razorpay_order_id != gw_oid:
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
                sig_ok = True
            except Exception as sig_exc:
                logger.warning("Razorpay signature verify failed for %s; checking server-side status: %s", order["id"], sig_exc)

        verified_pay_id = body.razorpay_payment_id
        verified_ord_id = body.razorpay_order_id or gw_oid
        if not sig_ok and rzp_client:
            # Server-to-server Razorpay fallback before rejecting (handles Android/UPI response quirks)
            try:
                cand_pay = None
                if verified_pay_id and str(verified_pay_id).startswith("pay_"):
                    fetched = await asyncio.to_thread(rzp_client.payment.fetch, verified_pay_id)
                    if fetched and (not gw_oid or not fetched.get("order_id") or fetched.get("order_id") == gw_oid):
                        cand_pay = fetched
                if not cand_pay and gw_oid:
                    pay_resp = await asyncio.to_thread(rzp_client.order.payments, gw_oid)
                    items = pay_resp.get("items", []) if isinstance(pay_resp, dict) else (pay_resp if isinstance(pay_resp, list) else [])
                    cand_pay = next((p for p in items if (p.get("status") or "").lower() == "captured"), None) or next(
                        (p for p in items if (p.get("status") or "").lower() == "authorized"), None
                    )
                if cand_pay:
                    pst = (cand_pay.get("status") or "").lower()
                    if pst == "authorized":
                        cap_amt = int(cand_pay.get("amount") or order.get("amount_paise") or round(float(order.get("amount") or 0) * 100))
                        try:
                            await asyncio.to_thread(rzp_client.payment.capture, cand_pay["id"], cap_amt)
                            pst = "captured"
                        except Exception as cap_exc:
                            if "already" in str(cap_exc).lower():
                                pst = "captured"
                    if pst == "captured":
                        verified_pay_id = cand_pay.get("id") or verified_pay_id
                        verified_ord_id = cand_pay.get("order_id") or verified_ord_id
                        sig_ok = True
            except Exception as fb_exc:
                logger.warning("Razorpay server fallback verify check failed for %s: %s", order["id"], fb_exc)

        if not sig_ok:
            if not (body.razorpay_order_id and body.razorpay_payment_id and body.razorpay_signature):
                raise HTTPException(400, "Missing Razorpay payment verification parameters")
            await db.driver_payment_orders.update_one({"id": order["id"]}, {"$set": {"status": "failed"}})
            raise HTTPException(400, "Payment signature verification failed")

        res = await _finalize_driver_payment(
            order,
            drv,
            verified_pay_id,
            "Razorpay",
            rzp_order_id=verified_ord_id,
            rzp_signature=body.razorpay_signature,
        )
    else:
        if not body.sandbox_token or body.sandbox_token != order.get("sandbox_token"):
            raise HTTPException(403, "Invalid confirmation token")
        txn_ref = "SBX-" + secrets.token_hex(6).upper()
        res = await _finalize_driver_payment(order, drv, txn_ref, "Razorpay")

    if res.get("duplicate_blocked"):
        raise HTTPException(
            409,
            f"Duplicate UTR {res.get('utr') or ''} — already recorded in another payment",
        )

    auto_ok = bool(await db.transactions.find_one({"app_payment_id": order["id"], "status": "approved"}, {"_id": 1}))
    return {
        "ok": True,
        "already": res.get("already", False),
        "status": "paid",
        "txn_status": "approved" if auto_ok else "pending",
        "pending_verification": not auto_ok,
        "payment_status": "paid" if auto_ok else "submitted",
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
    pay_entity = (((data.get("payload") or {}).get("payment") or {}).get("entity") or {})
    ord_entity = (((data.get("payload") or {}).get("order") or {}).get("entity") or {})
    pay_ok = (pay_entity.get("status") or "").lower() == "captured"
    ord_ok = (ord_entity.get("status") or "").lower() == "paid"
    if not (pay_ok or ord_ok):
        return {"status": "ignored"}
    order_id = pay_entity.get("order_id") or ord_entity.get("id")
    pay_id = pay_entity.get("id")
    if order_id:
        order = await db.driver_payment_orders.find_one({"gateway_order_id": order_id}, P)
        if order and order.get("status") not in ("cancelled", "duplicate_blocked") and not order.get("deleted_at"):
            drv = await db.drivers.find_one({"id": order["driver_id"]}, P)
            if drv:
                await _finalize_driver_payment(order, drv, pay_id or f"WH-{order_id}", "Razorpay", rzp_order_id=order_id)
    return {"status": "ok"}


import weakref
import time as _time

_SWEEP_LOCKS = weakref.WeakKeyDictionary()
_RZP_UNMATCHED_CACHE = {}
_CAL_GW_SWEEP_AT: dict[str, float] = {}
_RECENT_REC_AT: dict[str, float] = {}


def _get_sweep_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _SWEEP_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _SWEEP_LOCKS[loop] = lock
    return lock


async def _rzp_call(fn, *args, timeout: float = 8.0, **kwargs):
    return await asyncio.wait_for(asyncio.to_thread(fn, *args, **kwargs), timeout=timeout)


async def _reconcile_razorpay_orders(
    driver_id: Optional[str] = None,
    payment_id: Optional[str] = None,
    lookback_days: int = 14,
    force: bool = False,
    max_orders: int = 30,
) -> dict:
    if not rzp_client:
        return {"checked": 0, "reconciled": 0, "results": []}
    query: dict = {
        "gateway": "razorpay",
        "gateway_order_id": {"$type": "string", "$gt": ""},
        "status": {"$ne": "cancelled"},
        "deleted_at": {"$exists": False},
        "$or": [
            {"status": {"$ne": "paid"}},
            {"txn_ids": {"$exists": False}},
            {"txn_ids": []},
            {"$expr": {"$lt": [{"$size": {"$ifNull": ["$txn_ids", []]}}, {"$size": {"$ifNull": ["$covers_dates", []]}}]}},
        ],
    }
    if driver_id:
        query["driver_id"] = driver_id
    if payment_id:
        query["id"] = payment_id
    elif lookback_days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
        query["created_at"] = {"$gte": cutoff}

    try:
        candidates = await db.driver_payment_orders.find(query, P).sort("created_at", -1).to_list(max_orders)
    except Exception as exc:
        logger.warning("Reconcile order lookup failed: %s", exc)
        return {"checked": 0, "reconciled": 0, "results": []}

    if not candidates:
        return {"checked": 0, "reconciled": 0, "results": []}

    throttle_cutoff = (datetime.now(timezone.utc) - timedelta(seconds=15)).isoformat()
    to_check = [
        o for o in candidates
        if o.get("gateway_order_id") and (force or (o.get("last_reconciled_at") or "") <= throttle_cutoff)
    ]
    if not to_check:
        return {"checked": 0, "reconciled": 0, "results": []}

    sem = asyncio.Semaphore(8)

    async def _check_one(order):
        gw_oid = order["gateway_order_id"]
        async with sem:
            try:
                await db.driver_payment_orders.update_one(
                    {"id": order["id"]},
                    {"$set": {"last_reconciled_at": now_iso()}},
                )
                pay_resp = await _rzp_call(rzp_client.order.payments, gw_oid, timeout=6.0)
                items = pay_resp.get("items", []) if isinstance(pay_resp, dict) else (pay_resp if isinstance(pay_resp, list) else [])
                captured = next((p for p in items if (p.get("status") or "").lower() == "captured"), None)
                if not captured:
                    auth_p = next((p for p in items if (p.get("status") or "").lower() == "authorized"), None)
                    if auth_p:
                        cap_amt = int(auth_p.get("amount") or order.get("amount_paise") or round(float(order.get("amount") or 0) * 100))
                        try:
                            await _rzp_call(rzp_client.payment.capture, auth_p["id"], cap_amt, timeout=6.0)
                            captured = auth_p
                        except Exception as cap_exc:
                            if "already" in str(cap_exc).lower():
                                captured = auth_p
                            else:
                                logger.warning("Razorpay auto-capture skipped for %s/%s: %s", order["id"], auth_p.get("id"), cap_exc)
                if captured:
                    drv = await db.drivers.find_one({"id": order["driver_id"]}, P)
                    if drv:
                        fin = await _finalize_driver_payment(
                            order,
                            drv,
                            captured.get("id") or f"RZP-{gw_oid}",
                            "Razorpay",
                            rzp_order_id=gw_oid,
                        )
                        return {
                            "payment_id": order["id"],
                            "driver_id": drv["id"],
                            "driver_name": drv.get("name"),
                            "city": drv.get("city"),
                            "amount": fin.get("amount"),
                            "utr": fin.get("utr"),
                            "txn_ids": fin.get("txn_ids") or [],
                            "already": fin.get("already", False),
                            "res": fin,
                        }
            except Exception as exc:
                logger.warning("Reconcile Razorpay order %s (%s) failed: %s", order.get("id"), gw_oid, exc)
            return None

    outcomes = await asyncio.gather(*(_check_one(o) for o in to_check))
    results = [r for r in outcomes if r]
    return {"checked": len(to_check), "reconciled": len(results), "results": results}


async def _reconcile_razorpay_gateway_payments(
    lookback_days: int = 14,
    driver_id: Optional[str] = None,
    max_pages: int = 3,
) -> dict:
    """Two-way Razorpay sweep: pulls recent captured/authorized payments directly from Razorpay
    with batch DB preloading + bounded concurrency so even orphaned payments are recorded quickly."""
    if not rzp_client:
        return {"checked": 0, "reconciled": 0, "results": []}

    lock = _get_sweep_lock()
    async with lock:
        from_ts = int((datetime.now(timezone.utc) - timedelta(days=max(lookback_days, 1))).timestamp())
        try:
            all_items = []
            for page_idx in range(max_pages):
                resp = await _rzp_call(
                    rzp_client.payment.all,
                    {"from": from_ts, "count": 100, "skip": page_idx * 100},
                    timeout=8.0,
                )
                batch = resp.get("items", []) if isinstance(resp, dict) else (resp if isinstance(resp, list) else [])
                if not batch:
                    break
                all_items.extend(batch)
                if len(batch) < 100:
                    break
        except Exception as exc:
            logger.warning("Razorpay gateway sweep payment.all failed: %s", exc)
            return {"checked": 0, "reconciled": 0, "results": []}

        eligible = [
            p for p in all_items
            if p.get("id") and (p.get("status") or "").lower() in ("captured", "authorized")
        ]
        if not eligible:
            return {"checked": 0, "reconciled": 0, "results": []}

        # 3 batch DB queries instead of N+1 sequential queries
        existing_pay_dates: dict[str, set[str]] = {}
        async for t in rent_txns.find(
            {"razorpay_payment_id": {"$type": "string", "$gt": ""}},
            {"_id": 0, "razorpay_payment_id": 1, "payment_date": 1},
        ):
            rpid = t["razorpay_payment_id"]
            if rpid not in existing_pay_dates:
                existing_pay_dates[rpid] = set()
            if t.get("payment_date"):
                existing_pay_dates[rpid].add(t["payment_date"])
        cancelled_pay_ids = set()
        cancelled_gw_oids = set()
        orders_by_gw = {}
        orders_by_id = {}
        async for o in db.driver_payment_orders.find({"gateway": "razorpay"}, P):
            if o.get("status") in ("cancelled", "duplicate_blocked") or o.get("deleted_at"):
                if o.get("razorpay_payment_id"):
                    cancelled_pay_ids.add(o["razorpay_payment_id"])
                if o.get("gateway_order_id"):
                    cancelled_gw_oids.add(o["gateway_order_id"])
            if o.get("gateway_order_id"):
                orders_by_gw[o["gateway_order_id"]] = o
            if o.get("id"):
                orders_by_id[o["id"]] = o

        all_drvs = await db.drivers.find({}, P).to_list(20000)
        drv_by_id = {d["id"]: d for d in all_drvs if d.get("id")}
        drv_by_code = {str(d["driver_code"]).strip().upper(): d for d in all_drvs if d.get("driver_code")}
        drv_by_mobile = {}
        for d in all_drvs:
            digs = re.sub(r"\D+", "", str(d.get("mobile") or ""))
            if len(digs) >= 10:
                drv_by_mobile[digs[-10:]] = d

        target_drv = drv_by_id.get(driver_id) if driver_id else None
        target_code = str((target_drv or {}).get("driver_code") or "").strip().upper()
        target_mob = re.sub(r"\D+", "", str((target_drv or {}).get("mobile") or ""))[-10:]

        now_mono = _time.monotonic()
        pending_items = []
        for p in eligible:
            pay_id = p["id"]
            gw_oid = p.get("order_id")
            if pay_id in existing_pay_dates:
                order_ref = orders_by_gw.get(gw_oid)
                if not order_ref:
                    p_notes = p.get("notes") if isinstance(p.get("notes"), dict) else {}
                    if p_notes.get("payment_id"):
                        order_ref = orders_by_id.get(p_notes["payment_id"])
                exp_dates = {str(d).strip() for d in ((order_ref or {}).get("covers_dates") or []) if d}
                if not exp_dates or exp_dates.issubset(existing_pay_dates[pay_id]):
                    continue
            if pay_id in cancelled_pay_ids or (gw_oid and gw_oid in cancelled_gw_oids):
                continue
            exp_ts = _RZP_UNMATCHED_CACHE.get(pay_id)
            if exp_ts and exp_ts > now_mono:
                continue
            if driver_id:
                p_notes = p.get("notes") if isinstance(p.get("notes"), dict) else {}
                p_digs = re.sub(r"\D+", "", str(p.get("contact") or ""))[-10:]
                if p_notes.get("driver_id") and p_notes["driver_id"] != driver_id:
                    continue
                if not p_notes.get("driver_id") and p_notes.get("driver_code") and target_code and str(p_notes["driver_code"]).strip().upper() != target_code:
                    continue
                if p_digs and target_mob and p_digs != target_mob and not p_notes.get("driver_id") and not p_notes.get("driver_code"):
                    if not (gw_oid and gw_oid in orders_by_gw and orders_by_gw[gw_oid].get("driver_id") == driver_id):
                        continue
            pending_items.append(p)

        if not pending_items:
            return {"checked": len(eligible), "reconciled": 0, "results": []}

        # Fetch missing order notes in parallel only for payments that aren't resolved locally yet
        sem = asyncio.Semaphore(8)

        async def _resolve_order_notes(p):
            gw_oid = p.get("order_id")
            notes = dict(p.get("notes") or {}) if isinstance(p.get("notes"), dict) else {}
            order = orders_by_gw.get(gw_oid) if gw_oid else None
            if not order and notes.get("payment_id"):
                order = orders_by_id.get(notes["payment_id"])
            receipt_id = None
            has_identity = bool(
                order
                or notes.get("driver_id")
                or notes.get("driver_code")
                or (re.sub(r"\D+", "", str(p.get("contact") or ""))[-10:] in drv_by_mobile)
            )
            if not order and gw_oid and (not has_identity or not notes.get("dates")):
                async with sem:
                    try:
                        rzp_ord = await _rzp_call(rzp_client.order.fetch, gw_oid, timeout=5.0)
                        if isinstance(rzp_ord, dict):
                            receipt_id = rzp_ord.get("receipt")
                            ord_notes = rzp_ord.get("notes") or {}
                            if isinstance(ord_notes, dict):
                                notes = {**ord_notes, **notes}
                    except Exception as ord_exc:
                        logger.info("Gateway sweep order.fetch skipped for %s: %s", gw_oid, ord_exc)
                    if not order and (notes.get("payment_id") or receipt_id):
                        cand_oid = notes.get("payment_id") or receipt_id
                        order = orders_by_id.get(cand_oid)
            return p, order, notes, receipt_id

        resolved = await asyncio.gather(*(_resolve_order_notes(p) for p in pending_items))

        reconciled = 0
        results = []
        for p, order, notes, receipt_id in resolved:
            pay_id = p["id"]
            gw_oid = p.get("order_id")
            try:
                if order and (order.get("status") in ("cancelled", "duplicate_blocked") or order.get("deleted_at")):
                    continue

                drv = None
                if order and order.get("driver_id"):
                    drv = drv_by_id.get(order["driver_id"])
                if not drv and notes.get("driver_id"):
                    drv = drv_by_id.get(notes["driver_id"])
                if not drv and p.get("contact"):
                    digits = re.sub(r"\D+", "", str(p["contact"]))
                    if len(digits) >= 10:
                        drv = drv_by_mobile.get(digits[-10:])
                if not drv and not notes.get("driver_id") and notes.get("driver_code"):
                    drv = drv_by_code.get(str(notes["driver_code"]).strip().upper())
                if not drv:
                    _RZP_UNMATCHED_CACHE[pay_id] = _time.monotonic() + 300.0
                    continue
                if driver_id and drv["id"] != driver_id:
                    continue

                pst = (p.get("status") or "").lower()
                if pst == "authorized":
                    cap_amt = int(p.get("amount") or 0)
                    if cap_amt > 0:
                        try:
                            await _rzp_call(rzp_client.payment.capture, pay_id, cap_amt, timeout=6.0)
                            pst = "captured"
                        except Exception as cap_exc:
                            if "already" in str(cap_exc).lower():
                                pst = "captured"
                            else:
                                logger.warning("Gateway sweep auto-capture skipped for %s: %s", pay_id, cap_exc)
                                continue
                    else:
                        continue

                if not order:
                    amt_rs = round(float(p.get("amount") or 0) / 100.0, 2)
                    valid_dates = _rzp_dates_from_notes(notes)
                    if not valid_dates:
                        created_ts = p.get("created_at")
                        if isinstance(created_ts, (int, float)) and created_ts > 0:
                            valid_dates = [datetime.fromtimestamp(created_ts, IST).date().isoformat()]
                        else:
                            valid_dates = [today_ist().isoformat()]
                    per_d = round(amt_rs / max(len(valid_dates), 1), 2)
                    covers_amts = {d: per_d for d in valid_dates}
                    rec_oid = str(notes.get("payment_id") or receipt_id or f"DPO-RZP-{pay_id[-10:].upper()}").strip()
                    if rec_oid in orders_by_id:
                        rec_oid = f"DPO-RZP-{pay_id[-10:].upper()}"
                    ptype_drv = drv.get("payment_type") or "rent"
                    order = {
                        "id": rec_oid,
                        "driver_id": drv["id"],
                        "kind": "commission" if ptype_drv == "commission" else ("salary" if ptype_drv == "salary" else "daily"),
                        "amount": amt_rs,
                        "amount_paise": int(p.get("amount") or 0),
                        "payment_type": ptype_drv,
                        "covers_dates": valid_dates,
                        "covers_amounts": covers_amts,
                        "gateway": "razorpay",
                        "gateway_order_id": gw_oid,
                        "status": "pending",
                        "recovered_from_gateway": True,
                        "created_at": now_iso(),
                    }
                    await db.driver_payment_orders.insert_one(dict(order))
                    orders_by_id[rec_oid] = order

                fin = await _finalize_driver_payment(order, drv, pay_id, "Razorpay", rzp_order_id=gw_oid)
                if fin.get("txn_ids"):
                    reconciled += 1
                    results.append({
                        "payment_id": order["id"],
                        "driver_id": drv["id"],
                        "driver_name": drv.get("name"),
                        "city": drv.get("city"),
                        "amount": fin.get("amount"),
                        "utr": fin.get("utr"),
                        "txn_ids": fin.get("txn_ids") or [],
                        "already": fin.get("already", False),
                        "res": fin,
                    })
            except Exception as exc:
                logger.warning("Gateway sweep failed for payment %s: %s", pay_id, exc)

        return {"checked": len(eligible), "reconciled": reconciled, "results": results}


class DriverReconcileIn(BaseModel):
    payment_id: Optional[str] = None


@api.post("/driver/payments/reconcile")
async def driver_payments_reconcile(body: Optional[DriverReconcileIn] = None, drv=Depends(current_app_driver)):
    pid = body.payment_id if body else None
    rec = await _reconcile_razorpay_orders(driver_id=drv["id"], payment_id=pid, lookback_days=14, force=True)
    if rec["reconciled"] == 0:
        gw_rec = await _reconcile_razorpay_gateway_payments(lookback_days=14, driver_id=drv["id"], max_pages=1)
        if gw_rec["reconciled"]:
            rec = {
                "checked": rec["checked"] + gw_rec["checked"],
                "reconciled": gw_rec["reconciled"],
                "results": rec["results"] + gw_rec["results"],
            }
    order = None
    if pid:
        order = await db.driver_payment_orders.find_one({"id": pid, "driver_id": drv["id"]}, P)
    elif rec["results"]:
        last_pid = rec["results"][0]["payment_id"]
        order = await db.driver_payment_orders.find_one({"id": last_pid, "driver_id": drv["id"]}, P)

    paid = bool(order and order.get("status") == "paid" and order.get("txn_ids"))
    payment_payload = None
    if paid and order:
        efid = order.get("file_id")
        ep_shots = order.get("platform_screenshots") or {}
        first_tid = (order.get("txn_ids") or [None])[0]
        first_txn = await db.transactions.find_one({"id": first_tid}, {"_id": 0, "status": 1}) if first_tid else None
        t_st = (first_txn or {}).get("status") or "pending"
        payment_payload = {
            "ok": True,
            "reconciled": True,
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
        }
    return {
        "ok": True,
        "checked": rec["checked"],
        "reconciled": rec["reconciled"],
        "paid": paid,
        "payment": payment_payload,
        "account": await _driver_account(drv),
    }


async def _repair_driver_paid_orders(driver_id: Optional[str] = None, lookback_days: int = 90) -> dict:
    """Repair paid driver_payment_orders that are missing transaction docs for one or more covered dates."""
    q: dict[str, Any] = {"status": "paid", "deleted_at": {"$exists": False}}
    if driver_id:
        q["driver_id"] = driver_id
    if lookback_days > 0:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).isoformat()
        q["created_at"] = {"$gte": cutoff}

    orders = await db.driver_payment_orders.find(q, P).sort("created_at", -1).to_list(5000)
    if not orders:
        return {"checked": 0, "reconciled": 0, "results": []}

    # Single bulk query across all orders instead of N+1 sequential queries
    all_oids = [o["id"] for o in orders if o.get("id")]
    all_gw_ids = list({
        gw for o in orders
        for gw in (o.get("razorpay_payment_id") or o.get("transaction_id") or o.get("utr") or o["id"],)
        if gw
    })
    bulk_or: list[dict] = []
    if all_oids:
        bulk_or.append({"app_payment_id": {"$in": all_oids}})
    if all_gw_ids:
        bulk_or.append({"razorpay_payment_id": {"$in": all_gw_ids}})
    by_app_id: dict[tuple[str, str], list[dict]] = {}
    by_rzp_id: dict[tuple[str, str], list[dict]] = {}
    if bulk_or:
        async for t in db.transactions.find({"$or": bulk_or}, {"_id": 0, "id": 1, "driver_id": 1, "app_payment_id": 1, "razorpay_payment_id": 1, "payment_date": 1}):
            did_t = t.get("driver_id") or ""
            if t.get("app_payment_id"):
                by_app_id.setdefault((did_t, t["app_payment_id"]), []).append(t)
            if t.get("razorpay_payment_id"):
                by_rzp_id.setdefault((did_t, t["razorpay_payment_id"]), []).append(t)

    drv_cache: dict[str, Optional[dict]] = {}
    repaired = 0
    results = []
    for order in orders:
        expected_dates = sorted({str(d).strip() for d in (order.get("covers_dates") or []) if d})
        if not expected_dates:
            continue
        did = order["driver_id"]
        gw_pay_id = order.get("razorpay_payment_id") or order.get("transaction_id") or order.get("utr") or order["id"]
        seen_tids: set[str] = set()
        existing: list[dict] = []
        for t in by_app_id.get((did, order["id"]), []) + (by_rzp_id.get((did, gw_pay_id), []) if gw_pay_id else []):
            tid = t.get("id")
            if tid and tid not in seen_tids:
                seen_tids.add(tid)
                existing.append(t)
        covered_dates = {t.get("payment_date") for t in existing if t.get("payment_date")}
        missing = [d for d in expected_dates if d not in covered_dates]
        existing_ids = {t.get("id") for t in existing if t.get("id")}
        recorded_ids = set(order.get("txn_ids") or [])
        if not missing and existing_ids <= recorded_ids and len(existing) > 0:
            continue
        if did not in drv_cache:
            drv_cache[did] = await db.drivers.find_one({"id": did}, P)
        drv = drv_cache[did]
        if not drv or not gw_pay_id:
            continue

        fin = await _finalize_driver_payment(
            order,
            drv,
            gw_pay_id,
            order.get("method") or "Razorpay",
            rzp_order_id=order.get("gateway_order_id") or order.get("razorpay_order_id"),
            rzp_signature=order.get("razorpay_signature"),
        )
        if fin.get("txn_ids"):
            repaired += 1
            results.append({
                "payment_id": order["id"],
                "driver_id": did,
                "driver_name": drv.get("name"),
                "city": drv.get("city"),
                "amount": fin.get("amount"),
                "utr": fin.get("utr"),
                "txn_ids": fin.get("txn_ids") or [],
                "repaired": True,
                "already": fin.get("already", False),
                "res": fin,
            })
    return {"checked": len(orders), "reconciled": repaired, "results": results}


@api.post("/admin/razorpay/reconcile")
async def admin_razorpay_reconcile(
    driver_id: str = "",
    days: int = Query(30, ge=1, le=90),
    user=Depends(require("staff", "accounts", "admin")),
):
    did = driver_id.strip() or None
    rep = await _repair_driver_paid_orders(driver_id=did, lookback_days=max(days, 90) if did else days)
    rec1 = await _reconcile_razorpay_orders(
        driver_id=did,
        lookback_days=days,
        force=True,
        max_orders=500,
    )
    rec2 = await _reconcile_razorpay_gateway_payments(
        lookback_days=days,
        driver_id=did,
        max_pages=4 if days <= 14 else 10,
    )
    combined = rep["results"] + rec1["results"] + rec2["results"]
    total_reconciled = rep["reconciled"] + rec1["reconciled"] + rec2["reconciled"]
    total_checked = max(rep["checked"], rec1["checked"], rec2["checked"]) if combined else (rep["checked"] + rec1["checked"] + rec2["checked"])
    summary = [
        {k: v for k, v in r.items() if k != "res"}
        for r in combined
    ]
    if total_reconciled:
        await audit(
            user,
            "Razorpay payments reconciled",
            "payment",
            did or "all",
            None,
            f"Checked {total_checked} order(s)/payment(s), synced {total_reconciled} payment(s)",
            did,
        )
    return {"checked": total_checked, "reconciled": total_reconciled, "repaired": rep["reconciled"], "results": summary}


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
    today_status = (drv.get("day_statuses") or {}).get(today)
    if today_status and today_status.get("no_ride"):
        raise HTTPException(400, "Today is marked as Week-off / No-Ride on your calendar. You cannot start a trip today.")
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
async def driver_week_off(month: Optional[str] = None, drv=Depends(current_app_driver)):
    today_iso = today_ist().isoformat()
    cur = today_iso[:7]
    y, m = int(cur[:4]), int(cur[5:7])
    nxt = f"{y + (m == 12)}-{m % 12 + 1:02d}"
    month = month if month in (cur, nxt) else cur
    reqs = await db.week_off_requests.find({"driver_id": drv["id"], "month": month}, P).sort("created_at", -1).to_list(100)
    full = await db.drivers.find_one({"id": drv["id"]}, P) or drv
    taken = sorted(k for k, v in (full.get("day_statuses") or {}).items()
                   if k.startswith(month) and v.get("type") == "week_off")
    taken_set = set(taken)
    cancellable = [k for k in taken if k > today_iso and ((full.get("day_statuses") or {}).get(k) or {}).get("marked_by") == drv["id"]]
    today_trip_started = bool(full.get("last_odometer_date") == today_iso or full.get("active_trip_id"))
    today_rent_paid = bool(await db.transactions.find_one({"driver_id": drv["id"], "payment_date": today_iso, "status": {"$ne": "rejected"}}))
    clean = []
    for r in reqs:
        if r.get("status") == "approved":
            r["dates"] = [x for x in r.get("dates", []) if x in taken_set]
            if not r["dates"]:
                continue
        clean.append(r)
    reqs = clean
    acct = await _driver_account(full)
    rent_pending = any(d < today_iso for d in (acct.get("unpaid_dates") or []))
    return {
        "rent_pending": rent_pending,
        "today": today_iso, "month": month, "months_allowed": [cur, nxt], "max_days": 3, "taken_dates": taken, "cancellable_dates": cancellable,
        "today_trip_started": today_trip_started, "today_rent_paid": today_rent_paid,
        "leave_dates": sorted(x for x in (drv.get("paid_leaves") or []) if x.startswith(month)),
        "pending_dates": sorted({x for r in reqs if r.get("status") == "pending" for x in r.get("dates", [])}),
        "requests": reqs,
    }


@api.post("/driver/week-off")
async def driver_apply_week_off(body: dict, drv=Depends(current_app_driver)):
    today_iso = today_ist().isoformat()
    cur = today_iso[:7]
    y, m = int(cur[:4]), int(cur[5:7])
    nxt = f"{y + (m == 12)}-{m % 12 + 1:02d}"
    dates = sorted(set(body.get("dates") or []))
    if not dates:
        raise HTTPException(400, "Select at least one date")
    for d in dates:
        try:
            date.fromisoformat(d)
        except ValueError:
            raise HTTPException(400, f"Invalid date: {d}")
        if d[:7] not in (cur, nxt):
            raise HTTPException(400, "Week-off can be applied only for this month or next month")
        if d < today_iso:
            raise HTTPException(400, "Past dates are not allowed")
    full = await db.drivers.find_one({"id": drv["id"]}, P) or drv
    day_statuses = full.get("day_statuses") or {}
    acct = await _driver_account(full)
    if any(d < today_iso for d in (acct.get("unpaid_dates") or [])):
        raise HTTPException(400, "Please pay your pending rent first, then apply for week-off.")
    pending_reqs = await db.week_off_requests.find({"driver_id": drv["id"], "status": "pending"}, P).to_list(100)
    new_dates = []
    for mon in sorted({d[:7] for d in dates}):
        used = {k for k, v in day_statuses.items() if k.startswith(mon) and v.get("type") == "week_off"}
        used |= {x for r in pending_reqs for x in r.get("dates", []) if x.startswith(mon)}
        add = [d for d in dates if d[:7] == mon and d not in used]
        if len(used) + len(add) > 3:
            raise HTTPException(400, f"Week off limit reached for {mon}: maximum 3 per month ({len(used)} already used).")
        new_dates += add
    if not new_dates:
        raise HTTPException(400, "Selected date(s) are already marked as week off")
    # 10-working-day rule: at least 10 days of work between two week-offs
    chain = sorted(
        {k for k, v in day_statuses.items() if v.get("type") == "week_off"}
        | {x for r in pending_reqs for x in r.get("dates", [])}
    )
    joined = str(full.get("joining_date") or "")[:10]
    for d in sorted(new_dates):
        dd = date.fromisoformat(d)
        for p_ in chain:
            if abs((dd - date.fromisoformat(p_)).days) < 11:
                raise HTTPException(400, f"A week-off needs 10 working days after the previous one. {d} is too close to your week-off on {p_}.")
        if joined:
            try:
                if (dd - date.fromisoformat(joined)).days < 10:
                    raise HTTPException(400, "You can apply for a week-off only after completing 10 days of work.")
            except ValueError:
                pass
        chain.append(d)
    if today_iso in new_dates and (full.get("last_odometer_date") == today_iso or full.get("active_trip_id")):
        raise HTTPException(400, "You have already started or recorded a trip today, so today cannot be marked as a week-off.")
    for d in new_dates:
        if d in day_statuses:
            raise HTTPException(400, f"{d} is already marked on the calendar")
        if await db.transactions.find_one({"driver_id": drv["id"], "payment_date": d, "status": {"$ne": "rejected"}}):
            raise HTTPException(400, f"A payment is already recorded for {d}")
    now = now_iso()
    from datetime import datetime as _dt, timezone as _tz
    deadline = (_dt.now(_tz.utc) + timedelta(hours=12)).isoformat()
    doc = {
        "id": f"wo_{uuid.uuid4().hex[:12]}",
        "driver_id": drv["id"], "driver_name": full.get("name"), "driver_code": full.get("driver_code"),
        "city": full.get("city"), "month": new_dates[0][:7],
        "dates": new_dates, "status": "pending", "auto_marked": False, "created_at": now,
        "decision_deadline": deadline,
    }
    await db.week_off_requests.insert_one(doc)
    doc.pop("_id", None)
    admins = []
    sup_name = (full.get("supervisor_name") or "").strip()
    if sup_name:
        admins = await db.users.find({"name": sup_name, "$or": [{"active": True}, {"is_active": True}]}, {"_id": 0, "id": 1}).to_list(20)
    if not admins:  # in-charge user not matched, fall back to office users
        admins = await db.users.find({"role": {"$in": ["admin", "accounts", "staff"]}, "$or": [{"active": True}, {"is_active": True}]}, {"_id": 0, "id": 1}).to_list(100)
    if admins:
        pretty = ", ".join(date.fromisoformat(d).strftime("%d %b") for d in new_dates)
        await db.notifications.insert_many([{
            "id": str(uuid.uuid4()), "user_id": a["id"], "type": "week_off_request",
            "week_off_request_id": doc["id"], "driver_id": drv["id"], "read": False, "created_at": now,
            "message": f"Week-off request from {full.get('name') or 'Driver'} ({full.get('driver_code') or ''}): {pretty}. Please approve or reject within 12 hours.",
        } for a in admins])
    return {"ok": True, "request": doc}


@api.get("/week-off-requests")
async def list_week_off_requests(status: str = "pending", user=Depends(require("staff", "accounts", "admin"))):
    from datetime import datetime as _dt, timezone as _tz
    now_dt = _dt.now(_tz.utc)
    # Auto-reject requests not decided within 12 hours
    for _r in await db.week_off_requests.find({"status": "pending"}, P).to_list(1000):
        try:
            _dl = _r.get("decision_deadline")
            if not _dl:
                _dl = (_dt.fromisoformat(_r["created_at"]) + timedelta(hours=12)).isoformat()
            _dlt = _dt.fromisoformat(_dl)
            if _dlt.tzinfo is None:
                _dlt = _dlt.replace(tzinfo=_tz.utc)
            if now_dt > _dlt:
                await db.week_off_requests.update_one({"id": _r["id"], "status": "pending"}, {"$set": {
                    "status": "rejected", "reject_reason": "Not decided within 12 hours (auto-rejected)",
                    "reviewed_by": None, "reviewed_by_name": "System", "reviewed_at": now_iso(), "auto_rejected": True}})
                await db.notifications.update_many({"week_off_request_id": _r["id"]}, {"$set": {"read": True}})
        except (ValueError, TypeError, KeyError):
            pass
    q = {} if status == "all" else {"status": status}
    items = await db.week_off_requests.find(q, P).sort("created_at", -1).to_list(500)
    for it in items:
        dl = it.get("decision_deadline")
        try:
            it["overdue"] = bool(it.get("status") == "pending" and dl and now_dt > _dt.fromisoformat(dl))
        except ValueError:
            it["overdue"] = False
    return {"items": items}


@api.post("/week-off-requests/{rid}/approve")
async def approve_week_off_request(rid: str, user=Depends(require("staff", "accounts", "admin"))):
    r = await db.week_off_requests.find_one({"id": rid}, P)
    if not r or r.get("status") != "pending":
        raise HTTPException(400, "Request not found or already processed")
    drv = await db.drivers.find_one({"id": r["driver_id"]}, P)
    if not drv:
        raise HTTPException(404, "Driver not found")
    ds_all = drv.get("day_statuses") or {}
    now = now_iso()
    ok, skipped = [], []
    for d in r.get("dates", []):
        if d in ds_all or await db.transactions.find_one({"driver_id": drv["id"], "payment_date": d, "status": {"$ne": "rejected"}}):
            skipped.append(d)
            continue
        entry = {
            "type": "week_off", "replacement_given": None, "replacement_vehicle_id": None,
            "reason": "Week Off (applied by driver)", "no_ride": True,
            "marked_by": drv["id"], "marked_by_name": drv.get("name") or "Driver", "marked_at": now,
            "approved_by": user["id"], "approved_by_name": user.get("name"),
        }
        await db.drivers.update_one({"id": drv["id"]}, {
            "$set": {f"day_statuses.{d}": entry},
            "$addToSet": {"rent_free_dates": d, "week_off_dates": d},
        })
        ok.append(d)
    await db.week_off_requests.update_one({"id": rid}, {"$set": {
        "status": "approved" if ok else "rejected", "dates": ok or r.get("dates", []), "skipped_dates": skipped,
        "reviewed_by": user["id"], "reviewed_by_name": user.get("name"), "reviewed_at": now}})
    await db.notifications.update_many({"week_off_request_id": rid}, {"$set": {"read": True}})
    await audit(user, "Week-off request " + ("approved" if ok else "rejected") + "", "driver", r["driver_id"], "pending", f"approved: {ok}, skipped: {skipped}", r["driver_id"])
    return {"ok": True, "approved": ok, "skipped": skipped}


@api.post("/week-off-requests/{rid}/reject")
async def reject_week_off_request(rid: str, body: dict = None, user=Depends(require("staff", "accounts", "admin"))):
    r = await db.week_off_requests.find_one({"id": rid}, P)
    if not r or r.get("status") != "pending":
        raise HTTPException(400, "Request not found or already processed")
    await db.week_off_requests.update_one({"id": rid}, {"$set": {
        "status": "rejected", "reject_reason": (body or {}).get("reason") or "",
        "reviewed_by": user["id"], "reviewed_by_name": user.get("name"), "reviewed_at": now_iso()}})
    await db.notifications.update_many({"week_off_request_id": rid}, {"$set": {"read": True}})
    await audit(user, "Week-off request rejected", "driver", r["driver_id"], "pending", f"{r.get('dates')} · {(body or {}).get('reason') or ''}", r["driver_id"])
    return {"ok": True}


@api.post("/driver/week-off/cancel")
async def driver_cancel_week_off(body: dict, drv=Depends(current_app_driver)):
    """Cancel one, several or all of the driver's own upcoming week-offs (strictly future: tomorrow or later)."""
    today_iso = today_ist().isoformat()
    dates = sorted(set(body.get("dates") or []))
    if not dates:
        raise HTTPException(400, "Select at least one week-off to cancel")
    full = await db.drivers.find_one({"id": drv["id"]}, P) or drv
    ds_all = full.get("day_statuses") or {}
    for d in dates:
        e = ds_all.get(d)
        if not e or e.get("type") != "week_off":
            raise HTTPException(400, f"{d} is not a week-off")
        if e.get("marked_by") != drv["id"]:
            raise HTTPException(403, f"{d} was marked by the office and cannot be cancelled here")
        if d <= today_iso:
            raise HTTPException(400, f"{d} has already started or passed and cannot be cancelled. Contact Route39 office.")
    await db.drivers.update_one({"id": drv["id"]}, {
        "$unset": {f"day_statuses.{d}": "" for d in dates},
        "$pull": {"rent_free_dates": {"$in": dates}, "week_off_dates": {"$in": dates}},
    })
    for r in await db.week_off_requests.find({"driver_id": drv["id"], "dates": {"$in": dates}}, P).to_list(500):
        left = [x for x in r.get("dates", []) if x not in dates]
        if left:
            await db.week_off_requests.update_one({"id": r["id"]}, {"$set": {"dates": left}})
        else:
            await db.week_off_requests.delete_one({"id": r["id"]})
    await audit({"id": drv["id"], "name": full.get("name") or "Driver", "role": "driver"},
                "Week-off cancelled by driver", "driver", drv["id"], ",".join(dates), None, drv["id"])
    return {"ok": True, "cancelled": dates}


@api.put("/driver/week-off/{rid}")
async def driver_edit_week_off(rid: str, body: dict, drv=Depends(current_app_driver)):
    today_iso = today_ist().isoformat()
    dates = sorted(set(body.get("dates") or []))
    if any(d <= today_iso for d in dates):
        raise HTTPException(400, "Today's and past dates cannot be edited or cancelled once the day starts.")
    full_ = await db.drivers.find_one({"id": drv["id"]}, P) or drv
    others = {k for k, v in (full_.get("day_statuses") or {}).items() if v.get("type") == "week_off"}
    for r_ in await db.week_off_requests.find({"driver_id": drv["id"], "status": "pending", "id": {"$ne": rid}}, P).to_list(100):
        others |= set(r_.get("dates", []))
    for d in dates:
        try:
            dd = date.fromisoformat(d)
        except ValueError:
            raise HTTPException(400, f"Invalid date: {d}")
        for p_ in others:
            if abs((dd - date.fromisoformat(p_)).days) < 11:
                raise HTTPException(400, f"A week-off needs 10 working days after the previous one. {d} is too close to your week-off on {p_}.")
        others.add(d)
    res = await db.week_off_requests.update_one(
        {"id": rid, "driver_id": drv["id"], "status": "pending"},
        {"$set": {"dates": dates}},
    )
    if res.matched_count == 0:
        raise HTTPException(400, "Only pending week-off requests can be edited")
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
    await _reconcile_razorpay_orders(driver_id=drv["id"], lookback_days=14)
    now = today_ist()
    y = year or now.year
    m = month or now.month
    settings = await get_settings()
    first = date(y, m, 1)
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))
    txns = await rent_txns.find({"driver_id": drv.get("id")}, P).sort("submitted_at", 1).to_list(5000)
    by_date = {}
    for t in txns:
        by_date.setdefault(t["payment_date"], []).append(t)
    rs, today = rent_start(drv), today_ist()
    free = _driver_free_dates(drv)
    free_enabled = bool(settings.get("free_rent_enabled"))
    free_date_str = settings.get("free_rent_date") or today.isoformat()
    free_until = bool(settings.get("free_rent_until", True))
    free_reason = settings.get("free_rent_reason") or "No Rent Day"
    
    joining_date_str = drv.get("joining_date")
    join_free = joining_is_free_day(drv)
    launch_date_str = settings.get("app_launch_date") or "2026-12-01"
    tomorrow_str = (today + timedelta(days=1)).isoformat()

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
        active_total = sum(float(t.get("amount") or 0) for t in active)
        
        is_global_free = _is_date_in_free_rent(ds, settings)
        is_relieved = _is_driver_relieved_on(drv, ds)
        day_status_type = ((drv.get("day_statuses") or {}).get(ds) or {}).get("type")
        is_week_off = (day_status_type == "week_off") or (ds in (drv.get("week_off_dates") or []))
        pt = drv.get("payment_type") or "rent"
        base_daily_rent = float(drv.get("daily_rent", 0.0) or 0.0) if pt == "rent" else 0.0
        day_due = _driver_day_due(drv, ds) if pt == "rent" else 0.0
        is_adj_waived = bool(pt == "rent" and base_daily_rent > 0 and day_due <= 0 and not is_before_joining and not is_relieved)
        is_pre_launch_past = bool(ds < launch_date_str and ds < today.isoformat() and not active and not rejected)
        is_paid_day = (pt in ("salary", "commission") and active_total > 0) or (
            pt == "rent" and day_due > 0 and (active_total >= day_due or approved >= day_due)
        )

        if is_before_joining:
            status = "before_joining"
            status_label = "Before Rent Start" if (joining_date_str and ds >= joining_date_str) else "Before Joining (No Rent)"
        elif is_joining_free:
            status = "joining" if not active else ("verified" if approved else "pending")
            status_label = "Joining Day (Free)"
        elif is_relieved and not active and not rejected:
            status = "inactive"
            status_label = "Inactive (Relieved)"
        elif any(t["status"] == "pending" for t in active):
            if pt == "rent" and day_due > 0 and active_total + 0.01 < day_due:
                status = "partial"
                status_label = "Pending / Partial"
            else:
                status = "pending"
                status_label = "Pending Verification"
        elif (pt in ("salary", "commission") and approved > 0) or (pt == "rent" and approved > 0 and (approved >= day_due or day_due <= 0)):
            status = "paid"
            status_label = "Collection Paid" if pt == "salary" else ("Commission Paid" if pt == "commission" else "Rent Paid")
        elif pt == "rent" and approved > 0:
            status = "partial"
            status_label = "Partial Paid"
        elif is_global_free or (ds in free) or is_week_off or is_adj_waived:
            status = "rent_free"
            status_label = "Week-off (No Need to Pay)" if is_week_off else "Attendance Not Marked Yet" if (not is_global_free and _attendance_unmarked(drv, ds)) else "Absent (No Rent)" if ds in _absent_dates(drv) else ("No Rent (Waived)" if (is_adj_waived and not is_global_free and ds not in free) else "No Rent (Free Day)")
        elif not active and rejected:
            status = "rejected"
            status_label = "Payment Rejected"
        elif is_pre_launch_past:
            status = "pre_launch"
            status_label = "Before App Launch"
        elif ds == today.isoformat():
            status = "due"
            status_label = "Today's Collection Due" if pt == "salary" else ("Today's Commission Due" if pt == "commission" else "Today's Rent Due")
        elif ds < today.isoformat():
            status = "due"
            status_label = "Collection Due" if pt == "salary" else ("Commission Due" if pt == "commission" else "Rent Due")
        else:
            status = "upcoming"
            status_label = "Upcoming"

        relieved_reason = None
        if is_relieved:
            for p in (drv.get("inactive_periods") or []):
                r0, r1 = p.get("relieving_date"), p.get("rejoin_date")
                if r0 and ds >= r0 and (not r1 or ds < r1):
                    relieved_reason = p.get("relieving_reason") or None
                    break
            if not relieved_reason:
                relieved_reason = drv.get("relieving_reason") or drv.get("last_relieving_reason") or "Relieved / Inactive period"

        day_reason = ("Before driver's rent start date" if (joining_date_str and ds >= joining_date_str and is_before_joining) else "Before joining date") if is_before_joining else (
            f"App online payments launch on {launch_date_str}" if is_pre_launch_past else (
                f"Relieved ({relieved_reason})" if is_relieved else (
                    free_reason if is_global_free else (
                        rejected[-1].get("rejection_reason") if (status == "rejected" and rejected) else (drv.get("day_statuses") or {}).get(ds, {}).get("reason")
                    )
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
            "attendance_pending": bool(status == "rent_free" and not is_global_free and _attendance_unmarked(drv, ds)),
            "is_free": (False if status in ("paid", "verified", "pending", "partial") else (is_before_joining or is_joining_free or is_relieved or is_global_free or is_pre_launch_past or (ds in free) or is_week_off or is_adj_waived)),
            "is_week_off": (False if status in ("paid", "verified", "pending", "partial") else is_week_off),
            "is_paid": bool(is_paid_day),
            "is_tomorrow": (ds == tomorrow_str),
            "amount": sum(t["amount"] for t in active) if active else 0,
            "daily_rate": 0 if (is_before_joining or is_joining_free or is_relieved or is_global_free or is_pre_launch_past or (ds in free) or is_week_off or is_adj_waived or pt == "salary") else day_due,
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

    pt_drv = drv.get("payment_type") or "rent"
    cal_start_str = rs
    if join_free and joining_date_str:
        join_next_str = (date.fromisoformat(joining_date_str) + timedelta(days=1)).isoformat()
        cal_start_str = max(cal_start_str, join_next_str)
    cal_start_str = max(cal_start_str, launch_date_str)
    unpaid_dates_all = []
    if drv.get("status") != "Inactive":
        cur_u = date.fromisoformat(cal_start_str)
        while cur_u <= today:
            uds = cur_u.isoformat()
            if uds not in free and not _is_driver_relieved_on(drv, uds) and not _is_date_in_free_rent(uds, settings):
                u_act = [t for t in by_date.get(uds, []) if t["status"] != "rejected"]
                u_tot = sum(float(t.get("amount") or 0) for t in u_act)
                if pt_drv in ("salary", "commission"):
                    if u_tot <= 0:
                        unpaid_dates_all.append(uds)
                else:
                    u_due = _driver_day_due(drv, uds)
                    if u_due > 0 and u_tot < u_due:
                        unpaid_dates_all.append(uds)
            cur_u += timedelta(days=1)

    return {
        "year": y,
        "month": m,
        "month_name": first.strftime("%B"),
        "days": days,
        "unpaid_dates": unpaid_dates_all,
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
    txns = await rent_txns.find({"driver_id": drv["id"], "payment_date": {"$gte": first.isoformat(), "$lte": last.isoformat()},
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
    anchor_date: Optional[str] = None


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
        if _is_driver_relieved_on(drv, d):
            raise HTTPException(400, f"{d}: driver is inactive/relieved — no rent charged")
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
    uk = _active_utr_key(utr)
    note = f"Combined payment · {n} days · total {inr(body.amount)}"
    remarks = f"{body.remarks.strip()} · {note}" if body.remarks.strip() else note
    ts_now = now_iso()
    rows = []
    primary_date = body.anchor_date if body.anchor_date in dates else dates[-1]
    for idx, (d, amt) in enumerate(zip(dates, amounts)):
        is_primary = d == primary_date
        tid = f"TXN-{uuid.uuid4().hex[:6].upper()}"
        while await db.transactions.find_one({"id": tid}) or any(r["id"] == tid for r in rows):
            tid = f"TXN-{uuid.uuid4().hex[:6].upper()}"
        rows.append({
            "id": tid, "driver_id": drv.get("id"), "driver_name": drv.get("name"),
            "driver_code": drv.get("driver_code"), "vehicle_id": veh.get("vehicle_id"), "vehicle_no": veh.get("reg_no") or "",
            "city": drv.get("city"), "payment_date": d, "amount": amt, "utr": utr,
            **({"utr_key": uk} if (uk and is_primary) else {}),
            "group_primary": is_primary,
            "method": body.method, "file_id": body.file_id,
            "remarks": remarks, "is_split": False, "status": "pending", "payment_type": "rent", "earnings": None, "due_amount": None,
            "submitted_by": user["id"], "submitted_by_name": user["name"], "submitted_at": ts_now,
            "verified_by": None, "verified_by_name": None, "verified_at": None, "rejection_reason": None,
            "rejection_history": [], "corrections": [], "version": 1,
            "group_id": gid, "group_dates": dates, "group_total": body.amount, "group_anchor": primary_date,
        })
    # Insert primary (last date holding utr_key) first so any DuplicateKeyError aborts cleanly before siblings
    ordered_insert = sorted(rows, key=lambda r: 0 if r["group_primary"] else 1)
    try:
        for txn in ordered_insert:
            await db.transactions.insert_one(txn)
    except DuplicateKeyError:
        await db.transactions.delete_many({"group_id": gid})
        dup2 = await find_duplicate_utr(utr)
        raise HTTPException(409, _dup_utr_msg(utr, dup2) if dup2 else f"Duplicate UTR {utr}")
    out = []
    for txn in rows:
        txn.pop("_id", None)
        out.append(txn)
    await audit(user, "Combined payment submitted", "transaction", out[0]["id"], None,
                f"{inr(body.amount)} · {n} days ({dates[0]} to {dates[-1]}) · UTR {utr} · {body.method} · {gid}", drv.get("id"))
    return {"group_id": gid, "transactions": out}
# =================== end Combined days rent ===================


# =================== Driver inactive / rejoin periods ===================
class InactiveActionIn(BaseModel):
    date: str
    reason: str = Field(min_length=2)


class InactivePeriodIn(BaseModel):
    relieving_date: str
    relieving_reason: str = Field(min_length=2)
    rejoin_date: str
    rejoin_reason: Optional[str] = ""


def _ip_date(v, label):
    v = (v or "").strip()
    try:
        date.fromisoformat(v)
    except ValueError:
        raise HTTPException(400, f"Invalid {label}; expected YYYY-MM-DD")
    return v


def _ip_validate(drv, periods):
    sp = sorted(periods, key=lambda p: p.get("relieving_date") or "")
    join = drv.get("joining_date") or ""
    for p in sp:
        if p["rejoin_date"] <= p["relieving_date"]:
            raise HTTPException(400, f"Rejoin date must be after inactive date ({p['relieving_date']})")
        if join and p["relieving_date"] < join:
            raise HTTPException(400, f"Inactive date cannot be before joining date ({join})")
    for a, b in zip(sp, sp[1:]):
        if b["relieving_date"] < a["rejoin_date"]:
            raise HTTPException(400, f"Periods overlap: {a['relieving_date']} to {a['rejoin_date']} and {b['relieving_date']} to {b['rejoin_date']}")
    cur = (drv.get("relieving_date") or "").strip()
    if drv.get("status") == "Inactive" and cur and sp and sp[-1]["rejoin_date"] > cur:
        raise HTTPException(400, f"A past period cannot end after the current inactive date ({cur})")
    return sp


async def _ip_save(drv, periods, user, note):
    upd = {"inactive_periods": periods}
    if drv.get("status") != "Inactive":
        last = periods[-1] if periods else {}
        upd.update({"rejoin_date": last.get("rejoin_date"), "rejoin_reason": last.get("rejoin_reason"),
                    "last_relieving_date": last.get("relieving_date"), "last_relieving_reason": last.get("relieving_reason")})
    await db.drivers.update_one({"id": drv["id"]}, {"$set": upd})
    await audit(user, "Driver inactive period updated", "driver", drv["id"], None, note, drv["id"])
    return await get_driver(drv["id"], user)


@api.post("/drivers/{did}/mark-inactive")
async def driver_mark_inactive(did: str, body: InactiveActionIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    if drv.get("status") == "Inactive":
        raise HTTPException(400, "Driver is already inactive")
    ds = _ip_date(body.date, "inactive date")
    if drv.get("joining_date") and ds < drv["joining_date"]:
        raise HTTPException(400, f"Inactive date cannot be before joining date ({drv['joining_date']})")
    if any(ds < (p.get("rejoin_date") or "") for p in (drv.get("inactive_periods") or [])):
        raise HTTPException(400, "Inactive date overlaps an earlier inactive period")
    reason = body.reason.strip()
    await db.drivers.update_one({"id": did}, {"$set": {"status": "Inactive", "relieving_date": ds, "relieving_reason": reason,
                                                       "inactive_since": now_iso(), "rejoin_date": None, "rejoin_reason": None}})
    await audit(user, "Driver marked inactive", "driver", did, None, f"From {ds} · {reason}", did)
    return await get_driver(did, user)


@api.post("/drivers/{did}/rejoin")
async def driver_rejoin(did: str, body: InactiveActionIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    if drv.get("status") != "Inactive":
        raise HTTPException(400, "Only inactive drivers can rejoin")
    ds = _ip_date(body.date, "rejoin date")
    rel = (drv.get("relieving_date") or "").strip() or (drv.get("inactive_since") or "")[:10] or today_ist().isoformat()
    if ds <= rel:
        raise HTTPException(400, f"Rejoin date must be after the inactive date ({rel})")
    reason = body.reason.strip()
    periods = list(drv.get("inactive_periods") or [])
    periods.append({"relieving_date": rel, "relieving_reason": drv.get("relieving_reason") or "", "rejoin_date": ds,
                    "rejoin_reason": reason, "rejoined_at": now_iso(), "by": user.get("name")})
    periods = sorted(periods, key=lambda p: p.get("relieving_date") or "")
    await db.drivers.update_one({"id": did}, {"$set": {"status": "Active", "inactive_periods": periods, "relieving_date": None,
        "relieving_reason": None, "last_relieving_date": rel, "last_relieving_reason": drv.get("relieving_reason"),
        "rejoin_date": ds, "rejoin_reason": reason}})
    await audit(user, "Driver rejoined", "driver", did, None, f"Rejoined {ds} (inactive {rel}) · {reason}", did)
    return await get_driver(did, user)


def _ip_from_body(body, user, base=None):
    return {**(base or {}), "relieving_date": _ip_date(body.relieving_date, "inactive date"),
            "relieving_reason": body.relieving_reason.strip(), "rejoin_date": _ip_date(body.rejoin_date, "rejoin date"),
            "rejoin_reason": (body.rejoin_reason or "").strip(), "edited_at": now_iso(), "edited_by": user.get("name")}


@api.post("/drivers/{did}/inactive-periods")
async def driver_add_period(did: str, body: InactivePeriodIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    p = _ip_from_body(body, user)
    periods = _ip_validate(drv, list(drv.get("inactive_periods") or []) + [p])
    return await _ip_save(drv, periods, user, f"Added {p['relieving_date']} to {p['rejoin_date']} · {p['relieving_reason']}")


@api.put("/drivers/{did}/inactive-periods/{idx}")
async def driver_edit_period(did: str, idx: int, body: InactivePeriodIn, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    periods = list(drv.get("inactive_periods") or [])
    if idx < 0 or idx >= len(periods):
        raise HTTPException(404, "Period not found")
    old = periods[idx]
    periods[idx] = _ip_from_body(body, user, old)
    periods = _ip_validate(drv, periods)
    return await _ip_save(drv, periods, user, f"Edited {old.get('relieving_date')} to {old.get('rejoin_date')} -> {body.relieving_date} to {body.rejoin_date}")


@api.delete("/drivers/{did}/inactive-periods/{idx}")
async def driver_delete_period(did: str, idx: int, user=Depends(require("staff", "accounts", "admin"))):
    drv = await get_driver_or_404(did)
    periods = list(drv.get("inactive_periods") or [])
    if idx < 0 or idx >= len(periods):
        raise HTTPException(404, "Period not found")
    old = periods.pop(idx)
    return await _ip_save(drv, periods, user, f"Deleted {old.get('relieving_date')} to {old.get('rejoin_date')}")
@api.get("/drivers/{did}/change-history")
async def driver_change_history(did: str, user=Depends(require("admin"))):
    rows = await db.audit_logs.find({"driver_id": did}, P).sort("ts", -1).to_list(500)
    ids = [x["entity_id"] for x in rows if x.get("entity") == "transaction"]
    tx = await db.transactions.find({"id": {"$in": ids}}, P).to_list(500)
    dates = {t["id"]: t.get("payment_date") for t in tx}
    return [{**x, "payment_date": dates.get(x["entity_id"])} for x in rows]


# =================== end Driver inactive / rejoin periods ===================



app.include_router(api)


@app.middleware("http")
async def no_cache_api_middleware(request: Request, call_next):
    response = await call_next(request)
    p = request.url.path
    if p.startswith("/api/") and not p.startswith(("/api/files/", "/api/public/files/", "/api/driver/files/")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


@app.middleware("http")
async def catch_unhandled_errors(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception:
        logging.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Server error. Please try again."})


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


async def auto_verify_captured_razorpay(limit: int = 3000) -> int:
    """Auto-approve pending app payments whose Razorpay payment status is captured."""
    if not rzp_client:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    q = {
        "status": "pending",
        "razorpay_payment_id": {"$regex": "^pay_"},
        "duplicate_utr_flag": {"$ne": True},
        "$or": [{"rzp_checked_at": {"$exists": False}}, {"rzp_checked_at": {"$lt": cutoff}}],
    }
    docs = await db.transactions.find(q, {"_id": 0, "id": 1, "razorpay_payment_id": 1, "driver_id": 1}).to_list(limit)
    if not docs:
        return 0
    sem = asyncio.Semaphore(5)

    async def _fetch(pid):
        async with sem:
            try:
                pay = await asyncio.to_thread(rzp_client.payment.fetch, pid)
                return pid, str((pay or {}).get("status") or "").lower()
            except Exception as exc:
                logger.info("Razorpay status check failed for %s: %s", pid, exc)
                return pid, ""

    statuses = dict(await asyncio.gather(*(_fetch(x) for x in {d["razorpay_payment_id"] for d in docs})))
    n = 0
    for d in docs:
        now = now_iso()
        if statuses.get(d["razorpay_payment_id"]) == "captured":
            res = await db.transactions.update_one(
                {"id": d["id"], "status": "pending"},
                {"$set": {"status": "approved", "verified_by": RAZORPAY_VERIFIER["id"],
                          "verified_by_name": RAZORPAY_VERIFIER["name"], "verified_at": now, "rzp_checked_at": now}},
            )
            if res.modified_count:
                n += 1
                await audit(RAZORPAY_VERIFIER, "Transaction auto-verified (Razorpay captured)", "transaction", d["id"], "pending", "approved", d.get("driver_id"))
        else:
            await db.transactions.update_one({"id": d["id"]}, {"$set": {"rzp_checked_at": now}})
    return n


async def periodic_razorpay_reconcile():
    await asyncio.sleep(15)
    first_run = True
    while True:
        try:
            r0 = await _repair_driver_paid_orders(lookback_days=90 if first_run else 30)
            r1 = await _reconcile_razorpay_orders(
                lookback_days=45 if first_run else 14,
                max_orders=500 if first_run else 100,
            )
            r2 = await _reconcile_razorpay_gateway_payments(
                lookback_days=45 if first_run else 14,
                max_pages=10 if first_run else 3,
            )
            r3 = await auto_verify_captured_razorpay()
            if r3:
                logger.info("Auto-verified %s captured Razorpay payment(s)", r3)
            first_run = False
            tot = r0.get("reconciled", 0) + r1.get("reconciled", 0) + r2.get("reconciled", 0)
            if tot:
                logger.info("Periodic Razorpay reconciler synced %s payment(s) (repaired=%s, orders=%s, gateway=%s)",
                            tot, r0.get("reconciled", 0), r1.get("reconciled", 0), r2.get("reconciled", 0))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Periodic Razorpay reconciler error: %s", exc)
        await asyncio.sleep(90)


@app.on_event("startup")
async def startup():
    app.state.index_task = asyncio.create_task(ensure_indexes())
    app.state.seed_task = asyncio.create_task(run_seed())
    app.state.rzp_reconcile_task = asyncio.create_task(periodic_razorpay_reconcile())


@app.on_event("shutdown")
async def shutdown_db_client():
    for t in (app.state.index_task, app.state.seed_task, getattr(app.state, "rzp_reconcile_task", None)):
        if not t:
            continue
        t.cancel()
        with suppress(asyncio.CancelledError):
            await t
    client.close()
