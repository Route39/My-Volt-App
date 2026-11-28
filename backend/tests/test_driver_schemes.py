import requests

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

    # 2. Test Rental Driver with Custom Daily Rent (e.g. ₹650, NOT 850)
    drv_resp = session.get(f"{BASE_URL}/drivers", headers=staff_headers)
    assert drv_resp.status_code == 200
    drivers = drv_resp.json()
    target_drv = next((d for d in drivers if d.get("mobile") == "9876543210"), drivers[0])
    did = target_drv["id"]

    update_rental = {
        "name": target_drv["name"],
        "mobile": target_drv["mobile"],
        "city": target_drv.get("city", "Bangalore"),
        "joining_date": target_drv.get("joining_date", "2026-11-01"),
        "handover_date": target_drv.get("handover_date", "2026-11-01"),
        "rent_start_date": target_drv.get("rent_start_date", "2026-11-02"),
        "payment_type": "rent",
        "daily_rent": 650.0,
        "status": "Active"
    }
    u_resp = session.put(f"{BASE_URL}/drivers/{did}", json=update_rental, headers=staff_headers)
    assert u_resp.status_code == 200, f"Driver update failed: {u_resp.text}"
    updated_drv = u_resp.json()
    assert updated_drv["payment_type"] == "rent"
    assert updated_drv["daily_rent"] == 650.0
    print("PASS: Driver updated to Rental Basis with custom daily_rent = 650.0")

    # Driver login
    drv_login_resp = session.post(f"{BASE_URL}/driver/auth/login", json={"phone": target_drv["mobile"], "otp": "123456"})
    assert drv_login_resp.status_code == 200, f"Driver login failed: {drv_login_resp.text}"
    drv_token = drv_login_resp.json()["token"]
    drv_headers = {"Authorization": f"Bearer {drv_token}"}

    # Check driver me endpoint
    me_resp = session.get(f"{BASE_URL}/driver/me", headers=drv_headers)
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["driver"]["payment_type"] == "rent"
    assert me_data["driver"]["daily_rent"] == 650.0
    print("PASS: Driver /me reflects rental basis and ₹650 rent")

    # Test Driver creating order with flexible amount (e.g. 650)
    order_resp = session.post(
        f"{BASE_URL}/driver/payments/create-order",
        json={"purpose": "daily", "amount": 650.0, "payment_type": "rent"},
        headers=drv_headers
    )
    assert order_resp.status_code == 200, f"Create order failed: {order_resp.text}"
    order_data = order_resp.json()
    assert order_data["amount"] == 650.0
    print("PASS: Driver order created with custom amount ₹650")

    # 3. Test Driver on Salary Basis (₹0 rent)
    update_salary = {
        "name": target_drv["name"],
        "mobile": target_drv["mobile"],
        "city": target_drv.get("city", "Bangalore"),
        "joining_date": target_drv.get("joining_date", "2026-11-01"),
        "handover_date": target_drv.get("handover_date", "2026-11-01"),
        "rent_start_date": target_drv.get("rent_start_date", "2026-11-02"),
        "payment_type": "salary",
        "salary": 22000.0,
        "daily_rent": 0.0,
        "status": "Active"
    }
    u_resp2 = session.put(f"{BASE_URL}/drivers/{did}", json=update_salary, headers=staff_headers)
    assert u_resp2.status_code == 200, f"Driver salary update failed: {u_resp2.text}"
    updated_drv2 = u_resp2.json()
    assert updated_drv2["payment_type"] == "salary"
    assert updated_drv2["salary"] == 22000.0
    assert updated_drv2["daily_rent"] == 0.0
    print("PASS: Driver updated to Salary Basis (salary=₹22,000, daily_rent=0)")

    # Check /driver/me for salary driver
    me_resp2 = session.get(f"{BASE_URL}/driver/me", headers=drv_headers)
    assert me_resp2.status_code == 200
    me_data2 = me_resp2.json()
    assert me_data2["driver"]["payment_type"] == "salary"
    assert me_data2["driver"]["salary"] == 22000.0
    # Salary driver should have today_due == 0 and today_paid == True
    assert me_data2["account"]["today_due"] == 0.0
    assert me_data2["account"]["today_paid"] == True
    assert me_data2["account"]["rent_due"] == 0.0
    print("PASS: Salary driver has ₹0 vehicle rent due and today_paid=True")

    # Check driver calendar for salary driver: should NOT mark days as 'due'
    cal_resp = session.get(f"{BASE_URL}/driver/calendar", headers=drv_headers)
    assert cal_resp.status_code == 200
    cal_data = cal_resp.json()
    assert cal_data["payment_type"] == "salary"
    for day in cal_data["days"][:10]:
        assert day["status"] != "due", f"Salary driver day {day['date']} should not be 'due', got {day['status']}"
    print("PASS: Salary driver calendar does not have 'due' rent days")

    # Test salary driver submitting daily collection with flexible amount (e.g. ₹1400)
    coll_order = session.post(
        f"{BASE_URL}/driver/payments/create-order",
        json={"purpose": "daily", "amount": 1400.0, "payment_type": "salary"},
        headers=drv_headers
    )
    assert coll_order.status_code == 200
    assert coll_order.json()["amount"] == 1400.0
    print("PASS: Salary driver successfully created collection submission for ₹1,400")

    # Test salary driver submitting daily collection receipt with custom amount (e.g. ₹1350)
    pid = coll_order.json()["payment_id"]
    from PIL import Image, ImageDraw
    import io, uuid
    unique_run = uuid.uuid4().hex[:8]
    unique_utr = f"432{uuid.uuid4().int % 1000000000:09d}"
    img = Image.new("RGB", (600, 800), color=(255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((50, 50), f"Paid successfully to Route39 - {unique_run}", fill=(0, 0, 0))
    d.text((50, 100), "₹1,350.00", fill=(0, 0, 0))
    d.text((50, 150), f"UPI Transaction ID: {unique_utr}", fill=(0, 0, 0))
    d.text((50, 200), "Payment Status: Completed / Success", fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    fake_png = buf.getvalue()

    receipt_resp = session.post(
        f"{BASE_URL}/driver/payments/receipt",
        data={"payment_id": pid, "amount_input": 1350.0, "utr_input": unique_utr},
        files={"image": (f"salary_receipt_{unique_run}.png", fake_png, "image/png")},
        headers=drv_headers
    )
    assert receipt_resp.status_code == 200, f"Receipt upload failed: {receipt_resp.text}"
    receipt_data = receipt_resp.json()
    assert receipt_data["ok"] == True
    assert receipt_data["amount"] == 1350.0
    print("PASS: Salary driver submitted receipt with custom amount ₹1,350 recorded accurately")

    # 4. Test Driver on Commission Basis (e.g. 45%)
    update_comm = {
        "name": target_drv["name"],
        "mobile": target_drv["mobile"],
        "city": target_drv.get("city", "Bangalore"),
        "joining_date": target_drv.get("joining_date", "2026-11-01"),
        "handover_date": target_drv.get("handover_date", "2026-11-01"),
        "rent_start_date": target_drv.get("rent_start_date", "2026-11-02"),
        "payment_type": "commission",
        "commission_pct": 45.0,
        "daily_rent": 0.0,
        "status": "Active"
    }
    u_resp3 = session.put(f"{BASE_URL}/drivers/{did}", json=update_comm, headers=staff_headers)
    assert u_resp3.status_code == 200
    assert u_resp3.json()["payment_type"] == "commission"
    assert u_resp3.json()["commission_pct"] == 45.0
    print("PASS: Driver updated to Commission Basis (45%)")

    # Restore driver to rental with custom rent (₹750)
    await_put = session.put(f"{BASE_URL}/drivers/{did}", json={
        "name": target_drv["name"],
        "mobile": target_drv["mobile"],
        "city": target_drv.get("city", "Bangalore"),
        "joining_date": target_drv.get("joining_date", "2026-11-01"),
        "handover_date": target_drv.get("handover_date", "2026-11-01"),
        "rent_start_date": target_drv.get("rent_start_date", "2026-11-02"),
        "payment_type": "rent",
        "daily_rent": 750.0,
        "status": "Active"
    }, headers=staff_headers)
    assert await_put.status_code == 200
    print("PASS: Restored driver to Rental Basis (₹750)")

    print("\nALL DRIVER SCHEME & FLEXIBLE PAYMENT TESTS PASSED 100%!")

if __name__ == "__main__":
    run_tests()
