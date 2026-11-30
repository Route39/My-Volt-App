import asyncio
import hashlib
import hmac
import io
import json
import os
import sys
import time
import urllib.error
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


def make_png(text="PAID RS 850"):
    im = Image.new("RGB", (400, 260), (240, 253, 244))
    d = ImageDraw.Draw(im)
    d.text((30, 40), text, fill=(5, 150, 105))
    d.text((30, 90), f"UTR: {int(time.time() * 100) % 10**12}", fill=(15, 23, 42))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def auth_hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def rzp_sig(order_id, pay_id):
    msg = f"{order_id}|{pay_id}".encode("utf-8")
    return hmac.new(RZP_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def ist_today():
    ist = timezone(timedelta(hours=5, minutes=30))
    return datetime.now(ist).date()


async def main():
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]

    created_driver_id = None
    created_vehicle_id = None
    tag = uuid.uuid4().hex[:6].upper()
    today_dt = ist_today()
    today_str = today_dt.isoformat()
    prev_day = (today_dt - timedelta(days=1)).isoformat()
    join_day = (today_dt - timedelta(days=5)).isoformat()
    rent_start_day = (today_dt - timedelta(days=4)).isoformat()

    try:
        # 1. Health + Frontend
        st, h = http_req("GET", f"{BASE}/")
        assert st == 200 and h, f"Health failed: {st} {h}"
        st_f, _ = http_req("GET", FRONT, is_bytes=True)
        assert st_f == 200, f"Frontend failed: {st_f}"
        print("[1/8] Backend & frontend healthy (200)")

        # 2. Logins
        st, adm_login = http_req("POST", f"{BASE}/auth/login", {"mobile": "9845000001", "password": "route39@123"})
        assert st == 200, f"Admin login failed: {st} {adm_login}"
        adm_tok = adm_login["token"]

        st, acc_login = http_req("POST", f"{BASE}/auth/login", {"mobile": "9845000002", "password": "route39@123"})
        assert st == 200, f"Accounts login failed: {st} {acc_login}"
        acc_tok = acc_login["token"]

        # 3. Create temp vehicle & rental driver (₹850/day)
        created_vehicle_id = f"QA_VEH_{tag}"
        reg_no = f"KA05QA{tag[:4]}"
        st, vres = http_req("POST", f"{BASE}/vehicles", {
            "vehicle_id": created_vehicle_id,
            "reg_no": reg_no,
            "city": "Bengaluru",
            "status": "Active",
        }, headers=auth_hdr(adm_tok))
        assert st == 200, f"Create vehicle failed: {st} {vres}"

        test_mobile = f"999{str(int(time.time() * 1000))[-7:]}"
        st, dres = http_req("POST", f"{BASE}/drivers", {
            "name": f"QA Verify {tag}",
            "mobile": test_mobile,
            "city": "Bengaluru",
            "payment_type": "rent",
            "daily_rent": 850,
            "joining_date": join_day,
            "rent_start_date": rent_start_day,
            "vehicle_id": created_vehicle_id,
            "status": "Active",
        }, headers=auth_hdr(adm_tok))
        assert st == 200, f"Create driver failed: {st} {dres}"
        created_driver_id = dres["id"]
        print(f"[2/8] Onboarded QA Rental driver {created_driver_id} (₹850/day)")

        # 4. Driver login
        st, d_login = http_req("POST", f"{BASE}/driver/auth/login", {"phone": test_mobile})
        assert st == 200, f"Driver login failed: {st} {d_login}"
        d_tok = d_login["token"]

        # Capture baseline summary
        st, sum_before = http_req("GET", f"{BASE}/accounts/summary", headers=auth_hdr(acc_tok))
        assert st == 200, f"Summary failed: {st} {sum_before}"

        # 5. Driver pays today via Razorpay create-order + verify
        st, ord1 = http_req("POST", f"{BASE}/driver/payments/create-order", {
            "kind": "daily",
            "amount": 850,
            "payment_date": today_str,
        }, headers=auth_hdr(d_tok))
        assert st == 200, f"Create order 1 failed: {st} {ord1}"
        rzp_pay1 = f"pay_qa_{uuid.uuid4().hex[:10]}"
        verify_body1 = {"payment_id": ord1["payment_id"]}
        if ord1.get("gateway") == "razorpay":
            verify_body1.update({
                "razorpay_order_id": ord1["order_id"],
                "razorpay_payment_id": rzp_pay1,
                "razorpay_signature": rzp_sig(ord1["order_id"], rzp_pay1),
            })
        else:
            verify_body1["sandbox_token"] = ord1["sandbox_token"]

        st, v1 = http_req("POST", f"{BASE}/driver/payments/verify", verify_body1, headers=auth_hdr(d_tok))
        assert st == 200 and v1.get("ok"), f"Verify 1 failed: {st} {v1}"
        assert v1.get("txn_status") == "pending" and v1.get("pending_verification") is True, f"Expected pending verification: {v1}"
        assert v1.get("file_id") and v1.get("receipt_url"), f"Expected auto receipt: {v1}"

        # Verify receipt PNG dimensions 600x1020
        st_img, raw_img = http_req("GET", f"{BASE}/driver/files/{v1['file_id']}", headers=auth_hdr(d_tok), is_bytes=True)
        assert st_img == 200, f"Fetch driver receipt failed: {st_img}"
        im = Image.open(io.BytesIO(raw_img))
        assert im.size == (600, 1020), f"Unexpected receipt size: {im.size}"

        # Verify transaction appears in Accounts Verification -> Pending tab
        st, pend = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&driver_name={urllib.parse.quote('QA Verify ' + tag)}", headers=auth_hdr(acc_tok))
        assert st == 200 and len(pend.get("items", [])) == 1, f"Expected 1 pending txn for driver: {st} {pend}"
        txn1 = pend["items"][0]
        assert txn1["source"] == "driver_app" and txn1["amount"] == 850, f"Unexpected txn1: {txn1}"

        st, sum_after = http_req("GET", f"{BASE}/accounts/summary", headers=auth_hdr(acc_tok))
        assert sum_after["pending_count"] >= sum_before["pending_count"] + 1, f"Summary pending_count didn't increment: {sum_before} -> {sum_after}"

        # Verify Driver /me + /calendar reflect Pending Accounts Verification
        st, dme1 = http_req("GET", f"{BASE}/driver/me", headers=auth_hdr(d_tok))
        assert dme1["account"]["today_pending_verification"] is True, f"Expected today_pending_verification True: {dme1['account']}"
        assert dme1["rejected_payments"] == [], f"Expected no rejections: {dme1['rejected_payments']}"

        st, dcal1 = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(d_tok))
        day1 = next(d for d in dcal1["days"] if d["date"] == today_str)
        assert day1["status"] == "pending" and day1["utr"] and day1["receipt_url"], f"Calendar today not pending: {day1}"
        print(f"[3/8] Driver payment {txn1['id']} landed cleanly in Accounts Pending Verification + Driver pending calendar state")

        # 6. Strict Rejected-Only Guard Check on non-rejected date (prev_day)
        png_bytes = make_png("PROOF 850")
        st_guard, guard_body = multipart_req(
            f"{BASE}/driver/payments/reject-proof",
            {"payment_date": prev_day, "amount": "850"},
            {"screenshot": ("proof.png", png_bytes, "image/png")},
            headers=auth_hdr(d_tok),
        )
        assert st_guard == 403, f"Expected 403 on non-rejected date, got {st_guard}: {guard_body}"
        print("[4/8] Strict Rejected-Only guard verified: upload on non-rejected date rejected with 403")

        # 7. Accounts team Rejects payment 1
        rej_reason = "Amount mismatch — send exact ₹850 or payment proof"
        st, rej_res = http_req("POST", f"{BASE}/transactions/{txn1['id']}/reject", {
            "remarks": rej_reason,
        }, headers=auth_hdr(acc_tok))
        assert st == 200 and rej_res["status"] == "rejected", f"Accounts reject failed: {st} {rej_res}"

        # Driver /me & /calendar immediately show Rejected state + exact reason + rejected_txn_id
        st, dme2 = http_req("GET", f"{BASE}/driver/me", headers=auth_hdr(d_tok))
        assert len(dme2["rejected_payments"]) == 1, f"Expected 1 unresolved rejected payment: {dme2['rejected_payments']}"
        assert dme2["rejected_payments"][0]["reason"] == rej_reason
        assert dme2["account"]["today_paid"] is False
        assert dme2["account"]["today_pending_verification"] is False

        st, dcal2 = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(d_tok))
        day2 = next(d for d in dcal2["days"] if d["date"] == today_str)
        assert day2["status"] == "rejected" and day2["rejected_txn_id"] == txn1["id"], f"Calendar today not rejected: {day2}"
        print(f"[5/8] Accounts rejected {txn1['id']}; Driver App shows rejected alert & calendar state with exact reason")

        # 8. Resolution Path A: Driver submits completed payment screenshot ONLY for rejected date
        st, prf_res = multipart_req(
            f"{BASE}/driver/payments/reject-proof",
            {
                "payment_date": today_str,
                "rejected_txn_id": txn1["id"],
                "amount": "850",
                "utr": f"QA850{tag}",
                "remarks": "Paid exact ₹850 screenshot",
            },
            {"screenshot": ("completed_proof.png", png_bytes, "image/png")},
            headers=auth_hdr(d_tok),
        )
        assert st == 200 and prf_res.get("ok") and prf_res.get("status") == "pending", f"Reject proof submit failed: {st} {prf_res}"
        proof_txn_id = prf_res["txn_id"]

        # Verify rejected banner clears & calendar goes back to Pending Verification
        st, dme3 = http_req("GET", f"{BASE}/driver/me", headers=auth_hdr(d_tok))
        assert dme3["rejected_payments"] == [], f"Expected rejected banner to clear on resubmission: {dme3['rejected_payments']}"
        assert dme3["account"]["today_pending_verification"] is True

        st, pend2 = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&driver_name={urllib.parse.quote('QA Verify ' + tag)}", headers=auth_hdr(acc_tok))
        assert len(pend2.get("items", [])) == 1 and pend2["items"][0]["id"] == proof_txn_id
        assert pend2["items"][0]["source"] == "driver_reject_proof"
        assert pend2["items"][0]["replaces_txn_id"] == txn1["id"]
        print(f"[6/8] Driver submitted completed proof screenshot ({proof_txn_id}) -> back in Accounts Pending tab; rejected alert cleared")

        # 9. Accounts Approves resubmitted proof -> Driver calendar = paid, Admin board = verified
        st, app_res = http_req("POST", f"{BASE}/transactions/{proof_txn_id}/approve", {}, headers=auth_hdr(acc_tok))
        assert st == 200 and app_res["status"] == "approved", f"Accounts approve failed: {st} {app_res}"

        st, dme4 = http_req("GET", f"{BASE}/driver/me", headers=auth_hdr(d_tok))
        assert dme4["account"]["today_paid"] is True and dme4["account"]["today_pending_verification"] is False

        st, dcal4 = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(d_tok))
        day4 = next(d for d in dcal4["days"] if d["date"] == today_str)
        assert day4["status"] == "paid", f"Calendar today should be paid after approve: {day4}"

        st, board = http_req("GET", f"{BASE}/board?date_str={today_str}&city=all", headers=auth_hdr(adm_tok))
        row_b = next(r for r in board["rows"] if r["id"] == created_driver_id)
        assert row_b["status"] == "verified", f"Admin board today should be verified: {row_b}"
        print(f"[7/8] Accounts approved proof {proof_txn_id} -> Driver Calendar = paid, Admin Board = verified")

        # 10. Resolution Path B: Reject previous date -> Driver pays exact amount again online -> Accounts approves
        st, ord2 = http_req("POST", f"{BASE}/driver/payments/create-order", {
            "kind": "daily",
            "amount": 800,
            "payment_date": prev_day,
        }, headers=auth_hdr(d_tok))
        assert st == 200, f"Order 2 failed: {st} {ord2}"
        rzp_pay2 = f"pay_qa2_{uuid.uuid4().hex[:9]}"
        vb2 = {"payment_id": ord2["payment_id"]}
        if ord2.get("gateway") == "razorpay":
            vb2.update({
                "razorpay_order_id": ord2["order_id"],
                "razorpay_payment_id": rzp_pay2,
                "razorpay_signature": rzp_sig(ord2["order_id"], rzp_pay2),
            })
        else:
            vb2["sandbox_token"] = ord2["sandbox_token"]
        st, v2 = http_req("POST", f"{BASE}/driver/payments/verify", vb2, headers=auth_hdr(d_tok))
        assert st == 200

        st, pend_prev = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&payment_date={prev_day}&driver_name={urllib.parse.quote('QA Verify ' + tag)}", headers=auth_hdr(acc_tok))
        txn2_id = pend_prev["items"][0]["id"]
        st, _ = http_req("POST", f"{BASE}/transactions/{txn2_id}/reject", {"remarks": "Short ₹50, pay exact ₹850"}, headers=auth_hdr(acc_tok))
        assert st == 200

        # Driver resolves by paying exact ₹850 online
        st, ord3 = http_req("POST", f"{BASE}/driver/payments/create-order", {
            "kind": "daily",
            "amount": 850,
            "payment_date": prev_day,
        }, headers=auth_hdr(d_tok))
        assert st == 200
        rzp_pay3 = f"pay_qa3_{uuid.uuid4().hex[:9]}"
        vb3 = {"payment_id": ord3["payment_id"]}
        if ord3.get("gateway") == "razorpay":
            vb3.update({
                "razorpay_order_id": ord3["order_id"],
                "razorpay_payment_id": rzp_pay3,
                "razorpay_signature": rzp_sig(ord3["order_id"], rzp_pay3),
            })
        else:
            vb3["sandbox_token"] = ord3["sandbox_token"]
        st, v3 = http_req("POST", f"{BASE}/driver/payments/verify", vb3, headers=auth_hdr(d_tok))
        assert st == 200 and v3.get("pending_verification") is True

        st, pend_prev2 = http_req("GET", f"{BASE}/transactions?status=pending&page=1&page_size=25&payment_date={prev_day}&driver_name={urllib.parse.quote('QA Verify ' + tag)}", headers=auth_hdr(acc_tok))
        txn3_id = pend_prev2["items"][0]["id"]
        st, app3 = http_req("POST", f"{BASE}/transactions/{txn3_id}/approve", {}, headers=auth_hdr(acc_tok))
        assert st == 200 and app3["status"] == "approved"

        st, dcal_final = http_req("GET", f"{BASE}/driver/calendar?year={today_dt.year}&month={today_dt.month}", headers=auth_hdr(d_tok))
        day_prev_final = next(d for d in dcal_final["days"] if d["date"] == prev_day)
        assert day_prev_final["status"] == "paid", f"Prev day should be paid after retry approve: {day_prev_final}"
        print("[8/8] Resolution Path B verified: Rejected -> Pay Exact Amount Online -> Pending -> Accounts Approve -> Paid")
        print("ALL_ACCOUNTS_VERIFICATION_CHECKS_PASSED")
    finally:
        if created_driver_id:
            txns = await db.transactions.find({"driver_id": created_driver_id}, {"_id": 0, "id": 1}).to_list(100)
            txn_ids = [t["id"] for t in txns]
            await db.transactions.delete_many({"driver_id": created_driver_id})
            await db.driver_payment_orders.delete_many({"driver_id": created_driver_id})
            await db.notifications.delete_many({"driver_id": created_driver_id})
            await db.audit_logs.delete_many({"$or": [{"driver_id": created_driver_id}, {"entity_id": {"$in": [created_driver_id, *txn_ids]}}]})
            files = await db.files.find({"owner_driver_id": created_driver_id}, {"_id": 0, "storage_path": 1}).to_list(100)
            for f in files:
                p = os.path.join(ROOT, "backend", "uploads", f.get("storage_path", ""))
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            await db.files.delete_many({"owner_driver_id": created_driver_id})
            await db.drivers.delete_many({"id": created_driver_id})
        if created_vehicle_id:
            await db.vehicles.delete_many({"vehicle_id": created_vehicle_id})
            await db.audit_logs.delete_many({"entity_id": created_vehicle_id})
        client.close()


if __name__ == "__main__":
    import urllib.parse
    asyncio.run(main())
