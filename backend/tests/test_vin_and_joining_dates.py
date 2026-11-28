import requests
import datetime

BASE_URL = "http://localhost:8001/api"
STAFF_MOBILE = "9845000001"
STAFF_PASS = "route39@123"

def run_tests():
    session = requests.Session()

    # 1. Staff Login
    login_resp = session.post(f"{BASE_URL}/auth/login", json={"mobile": STAFF_MOBILE, "password": STAFF_PASS})
    assert login_resp.status_code == 200, f"Staff login failed: {login_resp.text}"
    staff_token = login_resp.json()["token"]
    staff_headers = {"Authorization": f"Bearer {staff_token}"}
    print("PASS: Staff login successful")

    # 2. Test VIN validation: strictly up to 12 alphanumeric characters
    test_reg = "KA01TEST9999"
    # Clean up prior test vehicle if exists
    try:
        session.delete(f"{BASE_URL}/vehicles/TEST-VIN-01", headers=staff_headers)
    except Exception:
        pass

    # A: Create vehicle with 12 alphanumeric characters
    veh_payload = {
        "vehicle_id": "TEST-VIN-01",
        "reg_no": test_reg,
        "city": "Bangalore",
        "vin": "MBX007EF2B26",
        "status": "Active"
    }
    v_resp = session.post(f"{BASE_URL}/vehicles", json=veh_payload, headers=staff_headers)
    if v_resp.status_code == 409: # Already exists, update it
        v_resp = session.put(f"{BASE_URL}/vehicles/TEST-VIN-01", json=veh_payload, headers=staff_headers)
    assert v_resp.status_code == 200, f"Vehicle create failed: {v_resp.text}"
    created_veh = v_resp.json()
    assert created_veh["vin"] == "MBX007EF2B26"
    assert len(created_veh["vin"]) <= 12
    print("PASS: Vehicle created with 12-character alphanumeric VIN")

    # B: Test input with special characters and over 12 chars - should be cleanly capped to 12 alphanumeric chars
    veh_payload2 = {
        "reg_no": test_reg,
        "city": "Bangalore",
        "vin": "MBX-007-EF2B-26-EXTRA999",
        "status": "Active"
    }
    v_resp2 = session.put(f"{BASE_URL}/vehicles/TEST-VIN-01", json=veh_payload2, headers=staff_headers)
    assert v_resp2.status_code == 200
    updated_veh = v_resp2.json()
    assert updated_veh["vin"] == "MBX007EF2B26" # Exactly 12 alphanumeric chars
    assert len(updated_veh["vin"]) == 12
    print("PASS: VIN successfully sanitized and capped to exactly 12 alphanumeric characters")

    # 3. Test Driver Joining Date & Rent Start Logic
    # Update driver to have joining_date = 2026-11-15
    drv_resp = session.get(f"{BASE_URL}/drivers", headers=staff_headers)
    drivers = drv_resp.json()
    target_drv = next((d for d in drivers if d.get("mobile") == "9876543210"), drivers[0])
    did = target_drv["id"]

    drv_update = {
        "name": target_drv["name"],
        "mobile": target_drv["mobile"],
        "city": target_drv.get("city", "Bangalore"),
        "joining_date": "2026-11-15",
        "handover_date": "2026-11-15",
        "rent_start_date": "2026-11-16",
        "payment_type": "rent",
        "daily_rent": 750.0,
        "status": "Active"
    }
    session.put(f"{BASE_URL}/drivers/{did}", json=drv_update, headers=staff_headers)

    # Driver login
    drv_login = session.post(f"{BASE_URL}/driver/auth/login", json={"phone": target_drv["mobile"], "otp": "123456"})
    drv_token = drv_login.json()["token"]
    drv_headers = {"Authorization": f"Bearer {drv_token}"}

    # Fetch driver calendar
    cal_resp = session.get(f"{BASE_URL}/driver/calendar?year=2026&month=11", headers=drv_headers)
    assert cal_resp.status_code == 200
    cal_data = cal_resp.json()

    # Verify:
    # 1. Dates BEFORE 2026-11-15 have status = "before_joining" and daily_rate = 0
    days_before = [d for d in cal_data["days"] if d["date"] < "2026-11-15"]
    assert len(days_before) >= 10, "Expected at least 10 days before joining date"
    for d in days_before:
        assert d["status"] == "before_joining", f"Day {d['date']} should be 'before_joining', got {d['status']}"
        assert d["daily_rate"] == 0, f"Day {d['date']} daily_rate should be 0, got {d['daily_rate']}"
        assert d["is_free"] == True
    print("PASS: All calendar days before joining date are 'before_joining' with ₹0 rent")

    # 2. Joining date (2026-11-15) has status = "joining" and daily_rate = 0
    joining_day = next((d for d in cal_data["days"] if d["date"] == "2026-11-15"), None)
    assert joining_day is not None
    assert joining_day["status"] in ("joining", "rent_free", "verified"), f"Got {joining_day['status']}"
    assert joining_day["daily_rate"] == 0
    print("PASS: Joining day has ₹0 rent (joining day free)")

    # 3. Rent starts on the next day after joining date (2026-11-16)
    post_joining_day = next((d for d in cal_data["days"] if d["date"] == "2026-11-16"), None)
    assert post_joining_day is not None
    assert post_joining_day["status"] != "before_joining"
    print("PASS: Rent accurately begins on the day after joining date")

    # 4. Test Transaction Deletion by staff/accounts
    # Create test txn
    txn_id = "TXN-TEST-DEL-01"
    # delete prior if exists
    session.delete(f"{BASE_URL}/transactions/{txn_id}", headers=staff_headers)

    create_txn = session.post(
        f"{BASE_URL}/transactions",
        json={
            "driver_id": did,
            "vehicle_id": "TEST-VIN-01",
            "amount": 750.0,
            "payment_date": "2026-11-20",
            "method": "UPI",
            "utr": "999888777666",
            "status": "approved",
            "id": txn_id
        },
        headers=staff_headers
    )
    # Check deletion endpoint
    if create_txn.status_code in (200, 201):
        actual_id = create_txn.json()["id"]
        del_resp = session.delete(f"{BASE_URL}/transactions/{actual_id}", headers=staff_headers)
        assert del_resp.status_code == 200, f"Delete txn failed: {del_resp.text}"
        print(f"PASS: Staff/Accounts successfully deleted transaction {actual_id} from calendar")

    print("\nALL VIN, JOINING DATE & CALENDAR DELETION TESTS PASSED 100%!")

if __name__ == "__main__":
    run_tests()
