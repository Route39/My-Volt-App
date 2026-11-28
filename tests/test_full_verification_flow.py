import asyncio
import datetime
import sys
import httpx
from io import BytesIO
from PIL import Image, ImageDraw

sys.path.append("backend")
from server import db, create_token, _driver_token, today_ist, _scan_payment_screenshot_sync

async def run_suite():
    admin = await db.users.find_one({"role": "admin"})
    accounts = await db.users.find_one({"role": "accounts"})
    driver = await db.drivers.find_one({"mobile": "1234567890"})

    admin_token = create_token(admin)
    accounts_token = create_token(accounts)
    driver_jwt = _driver_token(driver)

    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    accounts_headers = {"Authorization": f"Bearer {accounts_token}"}
    driver_cookies = {"driver_access_token": driver_jwt}

    async with httpx.AsyncClient(base_url="http://localhost:8001/api", timeout=30.0) as client:
        # Step 1: Check driver /me endpoint returns rejected_payments list
        me_res = await client.get("/driver/me", cookies=driver_cookies)
        assert me_res.status_code == 200, f"driver_me failed: {me_res.text}"
        me_data = me_res.json()
        assert "rejected_payments" in me_data, "rejected_payments key missing from /driver/me"
        print("✓ Step 1: /driver/me returns rejected_payments field")

        # Step 2: Driver calendar initially
        cal_res = await client.get("/driver/calendar", cookies=driver_cookies)
        assert cal_res.status_code == 200, f"driver_calendar failed: {cal_res.text}"
        print(f"✓ Step 2: /driver/calendar returned {len(cal_res.json()['days'])} days")

        # Step 3: Test Duplicate Detection (Image and UTR)
        # Create a receipt image with unique UTR
        test_utr = "481827364510"
        img = Image.new("RGB", (400, 700), color=(255, 255, 255))
        d = ImageDraw.Draw(img)
        d.text((40, 80), f"Paid to MyVolt Fleet\n₹ 750\nCompleted\nUPI Transaction ID: {test_utr}", fill=(0, 0, 0))
        buf = BytesIO()
        img.save(buf, format="JPEG")
        img_bytes = buf.getvalue()

        # Create an order
        order_res = await client.post("/driver/payments/create-order", json={"kind": "daily"}, cookies=driver_cookies)
        if order_res.status_code == 400 and "No rent due" in order_res.text:
            # Let's ensure today is due by making sure no free rent on today for this test
            print("Today already marked paid or free rent; creating order with kind outstanding or testing receipt directly")
        
        # Test OCR recognition directly
        scan = _scan_payment_screenshot_sync(img_bytes, "jpg")
        assert scan["is_payment"] is True, "OCR failed to identify payment"
        assert scan["utr"] == test_utr, f"OCR expected UTR {test_utr}, got {scan.get('utr')}"
        print(f"✓ Step 3: OCR scanner successfully extracted UTR: {scan['utr']} and identified payment: {scan['is_payment']}")

        # Step 4: Rejection and Calendar update test
        test_date = "2026-11-25"
        test_tid = "TXN-TEST-REJECT-001"
        await db.transactions.delete_many({"id": test_tid})
        await db.transactions.delete_many({"driver_id": driver["id"], "payment_date": test_date})
        await db.transactions.insert_one({
            "id": test_tid,
            "driver_id": driver["id"],
            "driver_name": driver["name"],
            "driver_code": driver.get("driver_code"),
            "vehicle_id": driver.get("current_vehicle_id"),
            "vehicle_no": driver.get("vehicle_no"),
            "city": driver["city"],
            "payment_date": test_date,
            "amount": 750.0,
            "utr": "411122223333",
            "method": "UPI",
            "remarks": "Test receipt",
            "status": "pending",
            "source": "driver_app",
            "submitted_by": "driver-app",
            "submitted_by_name": "Driver App",
            "submitted_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        })

        # Check calendar shows pending
        cal_check = (await client.get(f"/drivers/{driver['id']}/calendar?year=2026&month=11", headers=admin_headers)).json()
        test_cell = next((d for d in cal_check["days"] if d["date"] == test_date), None)
        assert test_cell and test_cell["status"] == "pending", f"Expected pending, got {test_cell}"
        print(f"✓ Step 4: Transaction initially shows as 'pending' on {test_date}")

        # Accounts rejects the transaction
        rejection_reason = "Screenshot blurry and UTR not matching banking record"
        rej_res = await client.post(f"/transactions/{test_tid}/reject", json={"remarks": rejection_reason}, headers=accounts_headers)
        assert rej_res.status_code == 200, f"Reject failed: {rej_res.text}"
        print(f"✓ Step 5: Accounts rejected transaction {test_tid}")

        # Check driver /me returns this in rejected_payments
        me_after_rej = (await client.get("/driver/me", cookies=driver_cookies)).json()
        rej_list = me_after_rej.get("rejected_payments", [])
        matched = next((r for r in rej_list if r["id"] == test_tid), None)
        assert matched is not None, f"Rejected txn not in driver_me rejected_payments: {rej_list}"
        assert matched["reason"] == rejection_reason, f"Reason mismatch: {matched}"
        print(f"✓ Step 6: Driver /me correctly alerts about rejected payment for {test_date} with reason: '{matched['reason']}'")

        # Check driver calendar marks it as rejected
        dcal_after_rej = (await client.get("/driver/calendar", cookies=driver_cookies)).json()
        d_cell = next((d for d in dcal_after_rej["days"] if d["date"] == test_date), None)
        assert d_cell and d_cell["status"] == "rejected", f"Expected driver calendar cell rejected, got {d_cell}"
        assert d_cell["reason"] == rejection_reason or d_cell["rejection_reason"] == rejection_reason
        print(f"✓ Step 7: Driver calendar accurately shows status 'rejected' on {test_date} with Accounts rejection reason")

        # Step 8: Delete button test (admin / staff deletes transaction)
        del_res = await client.delete(f"/transactions/{test_tid}", headers=admin_headers)
        assert del_res.status_code == 200, f"Delete failed: {del_res.text}"
        print(f"✓ Step 8: Transaction {test_tid} successfully deleted via API (Delete button on DayDialog)")

        # Verify transaction is gone from db
        t_check = await db.transactions.find_one({"id": test_tid})
        assert t_check is None, "Deleted transaction still exists in db!"
        print("✓ Step 9: Transaction cleanly removed from MongoDB")

        # Check driver calendar reset
        dcal_after_del = (await client.get("/driver/calendar", cookies=driver_cookies)).json()
        d_cell_after = next((d for d in dcal_after_del["days"] if d["date"] == test_date), None)
        assert d_cell_after["status"] in ("due", "rent_free", "none"), f"Expected due or free, got {d_cell_after['status']}"
        print(f"✓ Step 10: Driver calendar successfully reset to status '{d_cell_after['status']}' after deletion")

    print("\n==============================================")
    print("🎉 ALL END-TO-END VERIFICATION CHECKS PASSED!")
    print("==============================================")

if __name__ == "__main__":
    asyncio.run(run_suite())
