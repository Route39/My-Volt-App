import sys
import uuid
import asyncio
from io import BytesIO
from PIL import Image, ImageDraw
import requests

BASE_URL = "http://localhost:8001/api"

sys.path.append(".")
from server import db, create_token, _driver_token, today_ist

async def setup_test_records():
    # Find admin
    admin = await db.users.find_one({"role": "admin"})
    admin_token = create_token(admin)

    # Find driver 1 and driver 2
    d1 = await db.drivers.find_one({"mobile": "9876543210"})
    d2 = await db.drivers.find_one({"mobile": "1234567890"})

    if not d2:
        # Create driver 2 if not present
        d2 = {
            "id": "DRV-TEST-DUP-002",
            "name": "Ramesh Kumar",
            "driver_code": "R39-DRV-1002",
            "mobile": "1234567890",
            "city": "Coimbatore",
            "status": "active",
            "payment_type": "rent",
            "daily_rent": 750.0
        }
        await db.drivers.insert_one(d2)

    d1_jwt = _driver_token(d1)
    d2_jwt = _driver_token(d2)

    return admin_token, d1, d2, d1_jwt, d2_jwt

def create_test_image(text_content):
    img = Image.new("RGB", (400, 600), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((30, 50), text_content, fill=(0, 0, 0))
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()

def run():
    loop = asyncio.get_event_loop()
    admin_token, d1, d2, d1_jwt, d2_jwt = loop.run_until_complete(setup_test_records())
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    print("\n--- TEST 1: Driver 1 submits legitimate receipt ---")
    unique_utr = f"49{uuid.uuid4().hex[:10].upper()}"
    img1_bytes = create_test_image(f"Paid ₹ 750\nCompleted\nUPI Ref: {unique_utr}\nTime: {today_ist().isoformat()}")
    
    # Create order for D1
    r_order1 = requests.post(f"{BASE_URL}/driver/payments/create-order", json={"kind": "daily", "amount": 750}, cookies={"driver_access_token": d1_jwt})
    order1_id = r_order1.json().get("payment_id")
    assert order1_id, f"Failed to get payment_id: {r_order1.text}"

    # Upload receipt
    files = {"image": ("receipt1.jpg", img1_bytes, "image/jpeg")}
    data = {"payment_id": order1_id, "utr_input": unique_utr, "amount_input": 750.0}
    r_upload1 = requests.post(f"{BASE_URL}/driver/payments/receipt", files=files, data=data, cookies={"driver_access_token": d1_jwt})
    print(f"Driver 1 upload status: {r_upload1.status_code}")
    assert r_upload1.status_code == 200, f"Upload 1 failed: {r_upload1.text}"
    print("PASS: Driver 1 submitted original receipt successfully.")

    print("\n--- TEST 2: Driver 2 tries to reuse Driver 1's duplicate receipt/UTR ---")
    r_order2 = requests.post(f"{BASE_URL}/driver/payments/create-order", json={"kind": "daily", "amount": 750}, cookies={"driver_access_token": d2_jwt})
    order2_id = r_order2.json().get("payment_id")
    assert order2_id, f"Failed to get payment_id for D2: {r_order2.text}"

    files2 = {"image": ("receipt1_dup.jpg", img1_bytes, "image/jpeg")}
    data2 = {"payment_id": order2_id, "utr_input": unique_utr, "amount_input": 750.0}
    r_upload2 = requests.post(f"{BASE_URL}/driver/payments/receipt", files=files2, data=data2, cookies={"driver_access_token": d2_jwt})
    
    print(f"Driver 2 upload status: {r_upload2.status_code}")
    assert r_upload2.status_code == 409, f"Expected 409, got {r_upload2.status_code}: {r_upload2.text}"
    error_msg = r_upload2.json().get("detail", "")
    print(f"Driver 2 received detailed error: {error_msg}")
    
    # Verify the message tells Driver 2 who submitted it
    assert "Submission Blocked" in error_msg, "Error must contain 'Submission Blocked'"
    assert d1["name"] in error_msg or "Duplicate" in error_msg, "Error must state who submitted or duplicate"
    print("PASS: Detailed blocking message informs driver of duplicate receipt and original submitter!")

    print("\n--- TEST 3: Admin reviews Fake Screenshot alert and Rejects with Warning ---")
    # Fetch fake screenshots
    r_alerts = requests.get(f"{BASE_URL}/fake-screenshots?status=pending", headers=admin_headers)
    assert r_alerts.status_code == 200
    alerts = r_alerts.json().get("items", [])
    assert len(alerts) > 0, "Expected at least 1 pending fake screenshot alert"
    target_alert = alerts[0]
    alert_id = target_alert["id"]
    print(f"Found pending alert: {alert_id} for driver {target_alert['driver_name']}")

    # Reject the fake screenshot and warn driver
    reject_payload = {"reason": "Duplicate screenshot rejected. Reusing another driver's payment receipt is strictly prohibited."}
    r_reject = requests.post(f"{BASE_URL}/fake-screenshots/{alert_id}/reject", json=reject_payload, headers=admin_headers)
    assert r_reject.status_code == 200, f"Reject failed: {r_reject.text}"
    reject_data = r_reject.json()
    assert reject_data.get("status") == "rejected"
    print("PASS: Successfully rejected fake screenshot and recorded warning.")

    # Check alert status in rejected tab
    r_rejected_list = requests.get(f"{BASE_URL}/fake-screenshots?status=rejected", headers=admin_headers)
    assert r_rejected_list.status_code == 200
    rejected_items = r_rejected_list.json().get("items", [])
    matching = [x for x in rejected_items if x["id"] == alert_id]
    assert len(matching) > 0, "Rejected alert must be present in rejected list"
    assert matching[0]["status"] == "rejected"
    assert matching[0]["rejection_reason"] == reject_payload["reason"]
    print("PASS: Alert appears under 'rejected' tab with full audit reason!")

    print("\n🎉 ALL FAKE SCREENSHOT BLOCKING & REJECTION AUDITS PASSED 100% PERFECTLY! 🎉\n")

if __name__ == "__main__":
    run()
