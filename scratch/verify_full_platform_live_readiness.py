import asyncio
import hashlib
import hmac
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from PIL import Image, ImageDraw

ROOT = "/Users/admin/Desktop/My-Volt-App"
load_dotenv(os.path.join(ROOT, "backend", ".env"))

BASE = "http://localhost:8001/api"
FRONT = "http://localhost:3001"
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
RZP_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")


def http_req(method, url, payload=None, headers=None, is_bytes=False):
    hdrs = dict(headers or {})
    data = None
    if payload is not None:
        if isinstance(payload, (bytes, bytearray)):
            data = payload
        else:
            data = json.dumps(payload).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            if is_bytes:
                return resp.status, raw
            ct = resp.headers.get("Content-Type", "")
            if "application/json" in ct or raw.startswith((b"{", b"[")):
                return resp.status, json.loads(raw.decode("utf-8"))
            return resp.status, raw.decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")
        try:
            body = json.loads(raw)
        except Exception:
            body = raw
        return e.code, body


def multipart_req(url, fields, files, headers=None):
    boundary = f"----Volte2e{uuid.uuid4().hex}"
    body = bytearray()
    for k, v in fields.items():
        if v is None:
            continue
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
        body.extend(f"{v}\r\n".encode())
    for k, (fname, fbytes, ctype) in files.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'.encode())
        body.extend(f"Content-Type: {ctype}\r\n\r\n".encode())
        body.extend(fbytes)
        body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())
    hdrs = dict(headers or {})
    hdrs["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    return http_req("POST", url, payload=bytes(body), headers=hdrs)


def make_png(label="TEST RECEIPT"):
    im = Image.new("RGB", (360, 240), (240, 253, 244))
    d = ImageDraw.Draw(im)
    d.text((24, 30), label, fill=(5, 150, 105))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def auth_hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def rzp_sig(order_id, pay_id):
    return hmac.new(RZP_SECRET.encode("utf-8"), f"{order_id}|{pay_id}".encode("utf-8"), hashlib.sha256).hexdigest()


def ist_today():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def verify_order(d_tok, ord_res, tag_suffix):
    pay_id = f"pay_liveqa_{tag_suffix}"
    body = {"payment_id": ord_res["payment_id"]}
    if ord_res.get("gateway") == "razorpay":
        body.update({
            "razorpay_order_id": ord_res["order_id"],
            "razorpay_payment_id": pay_id,
            "razorpay_signature": rzp_sig(ord_res["order_id"], pay_id),
        })
    else:
        body["sandbox_token"] = ord_res["sandbox_token"]
    st, v = http_req("POST", f"{BASE}/driver/payments/verify", body, headers=auth_hdr(d_tok))
    assert st == 200 and v.get("ok"), f"Payment verify failed: {st} {v}"
    return v


async def main():
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]

    created_driver_ids = []
    created_vehicle_ids = []
    tag = uuid.uuid4().hex[:5].upper()
    today_dt = ist_today()
    today_str = today_dt.isoformat()
    prev_day = (today_dt - timedelta(days=1)).isoformat()
    join_day = (today_dt - timedelta(days=6)).isoformat()
    start_day = (today_dt - timedelta(days=5)).isoformat()
    png_bytes = make_png(f"QA {tag}")

    try:
        # 1. Health + Frontend
        st, _ = http_req("GET", f"{BASE}/")
        assert st == 200, f"Backend root failed: {st}"
        st_f, _ = http_req("GET", FRONT, is_bytes=True)
        assert st_f == 200, f"Frontend failed: {st_f}"
        print("[1/7] Backend (/api/) & Frontend (3001) both HTTP 200")

        # 2. Role Logins + Admin Page APIs + Security Checks
        _, adm = http_req("POST", f"{BASE}/auth/login", {"mobile": "9845000001", "password": "route39@123"})
        _, acc = http_req("POST", f"{BASE}/auth/login", {"mobile": "9845000002", "password": "route39@123"})
        _, stf = http_req("POST", f"{BASE}/auth/login", {"mobile": "9845000004", "password": "route39@123"})
        adm_tok, acc_tok, stf_tok = adm["token"], acc["token"], stf["token"]

        admin_gets = [
            f"/overview",
            f"/payments/recent-app?limit=10",
            f"/board?date_str={today_str}&city=all",
            f"/accounts/summary",
            f"/transactions?status=pending&page=1&page_size=25",
            f"/transactions?status=all&page=1&page_size=25",
            f"/drivers",
            f"/vehicles",
            f"/reports/daily?date={today_str}",
            f"/reports/pending",
            f"/reports/verified",
            f"/reports/rejected",
            f"/reports/staff_performance",
            f"/users",
            f"/settings",
            f"/audit-logs",
        ]
        for ep in admin_gets:
            s_code, body = http_req("GET", f"{BASE}{ep}", headers=auth_hdr(adm_tok))
            assert s_code == 200, f"Admin GET {ep} failed: {s_code} {body}"

        s_xlsx, raw_xlsx = http_req("GET", f"{BASE}/board?date_str={today_str}&city=all&format=xlsx", headers=auth_hdr(adm_tok), is_bytes=True)
        assert s_xlsx == 200 and len(raw_xlsx) > 500, f"Board xlsx failed: {s_xlsx}"

        # Security gates
        s_unauth, _ = http_req("GET", f"{BASE}/drivers")
        assert s_unauth in (401, 403), f"Unauth /drivers allowed: {s_unauth}"
        s_sw, _ = http_req("GET", f"{BASE}/users/switcher", headers=auth_hdr(stf_tok))
        assert s_sw == 403, f"Staff allowed on /users/switcher: {s_sw}"
        s_wh, _ = http_req("POST", f"{BASE}/driver/payments/webhook", {"event": "payment.captured"})
        assert s_wh in (400, 503), f"Unsigned webhook accepted: {s_wh}"

        # Check launch date
        _, sett = http_req("GET", f"{BASE}/settings", headers=auth_hdr(adm_tok))
        assert sett.get("app_launch_date") == "2026-12-01", f"Launch date mismatch: {sett}"
        print("[2/7] All 16 Admin APIs + Excel Export + Security Gates + 2026-12-01 launch date verified")

        # Helper to create temp vehicle + driver
        def create_temp_driver(label, scheme_fields, mob_suffix):
            vid = f"QAV_{tag}_{label}"
            reg = f"KA05{tag[:2]}{label[:2]}"
            sv, vr = http_req("POST", f"{BASE}/vehicles", {"vehicle_id": vid, "reg_no": reg, "city": "Bengaluru", "status": "Active"}, headers=auth_hdr(adm_tok))
            assert sv == 200, f"Vehicle create failed: {sv} {vr}"
            created_vehicle_ids.append(vid)
            mob = f"998{str(int(time.time() * 100))[-5:]}{mob_suffix}"
            payload = {
                "name": f"QA {label} {tag}",
                "mobile": mob,
                "city": "Bengaluru",
                "joining_date": join_day,
                "rent_start_date": start_day,
                "vehicle_id": vid,
                "status": "Active",
                **scheme_fields,
            }
            sd, dr = http_req("POST", f"{BASE}/drivers", payload, headers=auth_hdr(adm_tok))
            assert sd == 200, f"Driver create failed: {sd} {dr}"
            created_driver_ids.append(dr["id"])
            sl, dl = http_req("POST", f"{BASE}/driver/auth/login", {"phone": mob})
            assert sl == 200, f"Driver login failed: {sl} {dl}"
            # Verify driver token cannot access admin API
            s_priv, _ = http_req("GET", f"{BASE}/drivers", headers=auth_hdr(dl["token"]))
            assert s_priv in (401, 403), f"Driver accessed admin API: {s_priv}"
            return dr["id"], dl["token"], mob

        # 3. SCHEME 1: RENTAL (₹850) + Accounts Pending -> Reject -> Proof Screenshot -> Approve
        r_id, r_tok, _ = create_temp_driver("RENT", {"payment_type": "rent", "daily_rent": 850}, "01")
        st, dme = http_req("GET", f"{BASE}/driver/me", headers=auth_hdr(r_tok))
        assert dme["driver"]["daily_rent"] == 850 and dme["account"]["rent_due"] == 850
        st, ord_r = http_req("POST", f"{BASE}/driver/payments/create-order", {"kind": "daily", "amount": 850, "payment_date": today_str}, headers=auth_hdr(r_tok))
        vr = verify_order(r_tok, ord_r, f"R{tag}")
        assert vr["pending_verification"] is True
        st_i, raw_i = http_req("GET", f"{BASE}/driver/files/{vr['file_id']}", headers=auth_hdr(r_tok), is_bytes=True)
        assert st_i == 200 and Image.open(io.BytesIO(raw_i)).size == (600, 1020)
        _, p_r = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&driver_name={urllib.parse.quote('QA RENT ' + tag)}", headers=auth_hdr(acc_tok))
        r_tid = p_r["items"][0]["id"]
        # Strict 403 check before rejection
        sg, _ = multipart_req(f"{BASE}/driver/payments/reject-proof", {"payment_date": prev_day, "amount": "850"}, {"screenshot": ("p.png", png_bytes, "image/png")}, headers=auth_hdr(r_tok))
        assert sg == 403
        # Reject then Proof then Approve
        st, _ = http_req("POST", f"{BASE}/transactions/{r_tid}/reject", {"remarks": "Verify exact ₹850"}, headers=auth_hdr(acc_tok))
        assert st == 200
        st, dme_rej = http_req("GET", f"{BASE}/driver/me", headers=auth_hdr(r_tok))
        assert len(dme_rej["rejected_payments"]) == 1 and dme_rej["rejected_payments"][0]["reason"] == "Verify exact ₹850"
        st, prf = multipart_req(f"{BASE}/driver/payments/reject-proof", {"payment_date": today_str, "rejected_txn_id": r_tid, "amount": "850", "utr": f"PRFR{tag}"}, {"screenshot": ("prf.png", png_bytes, "image/png")}, headers=auth_hdr(r_tok))
        assert st == 200 and prf["status"] == "pending"
        st, app_r = http_req("POST", f"{BASE}/transactions/{prf['txn_id']}/approve", {}, headers=auth_hdr(acc_tok))
        assert st == 200 and app_r["status"] == "approved"
        st, rcal = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(r_tok))
        assert next(d for d in rcal["days"] if d["date"] == today_str)["status"] == "paid"
        print("[3/7] Scheme 1 (Rental ₹850 + Pending -> Reject -> Proof Screenshot -> Approve -> Paid) PASSED")

        # 4. SCHEME 2: COMMISSION (50/50) + Rapido/Ola/Uber Screenshots + Pending -> Approve
        c_id, c_tok, _ = create_temp_driver("COMM", {"payment_type": "commission", "commission_pct": 50}, "02")
        plat_shots = {}
        for p in ("rapido", "ola", "uber"):
            sp, pr = multipart_req(f"{BASE}/driver/payments/platform-screenshot", {"platform": p}, {"file": (f"{p}.png", png_bytes, "image/png")}, headers=auth_hdr(c_tok))
            assert sp == 200 and pr.get("file_id"), f"Platform screenshot {p} failed: {sp} {pr}"
            plat_shots[p] = pr["file_id"]
        st, ord_c = http_req("POST", f"{BASE}/driver/payments/create-order", {
            "kind": "commission", "amount": 600, "payment_type": "commission", "payment_date": today_str, "platform_screenshots": plat_shots,
        }, headers=auth_hdr(c_tok))
        assert st == 200, f"Comm order failed: {st} {ord_c}"
        vc = verify_order(c_tok, ord_c, f"C{tag}")
        assert vc["pending_verification"] is True
        _, p_c = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&driver_name={urllib.parse.quote('QA COMM ' + tag)}", headers=auth_hdr(acc_tok))
        c_tid = p_c["items"][0]["id"]
        assert set(p_c["items"][0].get("platform_screenshots", {}).keys()) == {"rapido", "ola", "uber"}
        st, _ = http_req("POST", f"{BASE}/transactions/{c_tid}/approve", {}, headers=auth_hdr(acc_tok))
        assert st == 200
        st, ccal = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(c_tok))
        cday = next(d for d in ccal["days"] if d["date"] == today_str)
        assert cday["status"] == "paid" and set(cday["platform_screenshot_urls"].keys()) == {"rapido", "ola", "uber"}
        print("[4/7] Scheme 2 (Commission 50/50 + Rapido/Ola/Uber + Pending -> Approve -> Paid) PASSED")

        # 5. SCHEME 3: SALARY BASIS + Daily Earnings Collection + Pending -> Approve
        s_id, s_tok, _ = create_temp_driver("SAL", {"payment_type": "salary", "salary": 18000}, "03")
        sp_s, pr_s = multipart_req(f"{BASE}/driver/payments/platform-screenshot", {"platform": "uber"}, {"file": ("uber.png", png_bytes, "image/png")}, headers=auth_hdr(s_tok))
        assert sp_s == 200
        st, ord_s = http_req("POST", f"{BASE}/driver/payments/create-order", {
            "kind": "salary", "amount": 1200, "payment_type": "salary", "payment_date": today_str, "platform_screenshots": {"uber": pr_s["file_id"]},
        }, headers=auth_hdr(s_tok))
        assert st == 200
        vs = verify_order(s_tok, ord_s, f"S{tag}")
        assert vs["pending_verification"] is True
        _, p_s = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&driver_name={urllib.parse.quote('QA SAL ' + tag)}", headers=auth_hdr(acc_tok))
        s_tid = p_s["items"][0]["id"]
        st, _ = http_req("POST", f"{BASE}/transactions/{s_tid}/approve", {}, headers=auth_hdr(acc_tok))
        assert st == 200
        st, scal = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(s_tok))
        assert next(d for d in scal["days"] if d["date"] == today_str)["status"] == "paid"
        print("[5/7] Scheme 3 (Salary Basis + Earnings Collection + Pending -> Approve -> Paid) PASSED")

        # 6. Admin Board & Calendar summary consistency check across all 3 schemes
        st, brd = http_req("GET", f"{BASE}/board?date_str={today_str}&city=all", headers=auth_hdr(adm_tok))
        assert st == 200
        by_id = {r["id"]: r for r in brd["rows"]}
        assert by_id[r_id]["status"] == "verified" and by_id[c_id]["status"] == "verified" and by_id[s_id]["status"] == "verified"
        print("[6/7] Admin All Drivers Board shows Verified across Rent, Commission, and Salary drivers")

        # 7. Oct/Nov 2026 Unrestricted Backfill vs Dec 1, 2026 Strict check
        # Create Oct 15 backfill without UTR on r_id? r_id joined 6 days ago, so check Dec 1 vs Nov 25 on a fresh driver or r_id (rent_start 5 days ago = Nov 25)
        st_nov, nov_res = http_req("POST", f"{BASE}/transactions", {
            "driver_id": r_id, "payment_date": prev_day, "amount": 850, "method": "UPI", "utr": "", "remarks": "Legacy Nov test",
        }, headers=auth_hdr(adm_tok))
        assert st_nov == 200 and nov_res["status"] == "approved", f"Nov backfill should auto-approve without UTR: {st_nov} {nov_res}"

        # Future/Dec 1 strictness check (without UTR & screenshot -> must reject 400)
        st_dec, dec_res = http_req("POST", f"{BASE}/transactions", {
            "driver_id": r_id, "payment_date": "2026-12-01", "amount": 850, "method": "UPI", "utr": "", "remarks": "Dec strict test",
        }, headers=auth_hdr(adm_tok))
        assert st_dec == 400, f"Dec 1 entry without UTR/screenshot must be blocked (400), got {st_dec}: {dec_res}"
        print("[7/7] Nov 2026 unrestricted auto-approve vs Dec 1, 2026 strict validation verified")
        print("FULL_PLATFORM_API_AND_SCHEME_CHECK_PASSED")
    finally:
        if created_driver_ids:
            txns = await db.transactions.find({"driver_id": {"$in": created_driver_ids}}, {"_id": 0, "id": 1}).to_list(500)
            tids = [t["id"] for t in txns]
            await db.transactions.delete_many({"driver_id": {"$in": created_driver_ids}})
            await db.driver_payment_orders.delete_many({"driver_id": {"$in": created_driver_ids}})
            await db.notifications.delete_many({"driver_id": {"$in": created_driver_ids}})
            await db.audit_logs.delete_many({"$or": [{"driver_id": {"$in": created_driver_ids}}, {"entity_id": {"$in": [*created_driver_ids, *tids]}}]})
            files = await db.files.find({"owner_driver_id": {"$in": created_driver_ids}}, {"_id": 0, "storage_path": 1}).to_list(200)
            for f in files:
                p = os.path.join(ROOT, "backend", "uploads", f.get("storage_path", ""))
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            await db.files.delete_many({"owner_driver_id": {"$in": created_driver_ids}})
            await db.drivers.delete_many({"id": {"$in": created_driver_ids}})
        if created_vehicle_ids:
            await db.vehicles.delete_many({"vehicle_id": {"$in": created_vehicle_ids}})
            await db.audit_logs.delete_many({"entity_id": {"$in": created_vehicle_ids}})
        client.close()


if __name__ == "__main__":
    asyncio.run(main())
