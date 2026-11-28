import asyncio
import sys
import httpx
from io import BytesIO
from PIL import Image, ImageDraw

sys.path.append("backend")
from server import db, create_token, _driver_token, today_ist

async def test_duplicate_rejection():
    admin = await db.users.find_one({"role": "admin"})
    driver1 = await db.drivers.find_one({"mobile": "1234567890"})
    driver2 = await db.drivers.find_one({"mobile": "9876543210"})

    admin_token = create_token(admin)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    d1_cookies = {"driver_access_token": _driver_token(driver1)}
    d2_cookies = {"driver_access_token": _driver_token(driver2)}

    async with httpx.AsyncClient(base_url="http://localhost:8001/api", timeout=30.0) as client:
        # Create an existing transaction with a specific UTR
        fixed_utr = "498877665544"
        await db.transactions.delete_many({"utr": fixed_utr})
        await db.transactions.insert_one({
            "id": "TXN-ORIGINAL-001",
            "driver_id": driver1["id"],
            "driver_name": driver1["name"],
            "driver_code": driver1.get("driver_code"),
            "vehicle_id": driver1.get("current_vehicle_id"),
            "vehicle_no": driver1.get("vehicle_no"),
            "city": driver1["city"],
            "payment_date": "2026-11-20",
            "amount": 750.0,
            "utr": fixed_utr,
            "method": "UPI",
            "status": "approved",
            "source": "driver_app",
            "submitted_by": "driver-app",
            "submitted_by_name": "Driver App",
            "submitted_at": "2026-11-20T10:00:00+05:30",
        })

        # Now Driver 2 creates an order
        order_res = await client.post("/driver/payments/create-order", json={"kind": "daily"}, cookies=d2_cookies)
        if order_res.status_code != 200:
            print("Create order returned:", order_res.status_code, order_res.text)
            # Create dummy awaiting_receipt order directly
            oid = "DPO-TEST-DUP-01"
            await db.driver_payment_orders.delete_many({"id": oid})
            await db.driver_payment_orders.insert_one({
                "id": oid, "driver_id": driver2["id"], "kind": "daily", "amount": 750.0,
                "covers_dates": ["2026-11-29"], "covers_amounts": {"2026-11-29": 750.0},
                "status": "awaiting_receipt", "created_at": "2026-11-29T00:00:00+05:30"
            })
            payment_id = oid
        else:
            payment_id = order_res.json()["payment_id"]

        # Driver 2 tries to submit screenshot with duplicate UTR
        img = Image.new("RGB", (400, 700), color=(255, 255, 255))
        d = ImageDraw.Draw(img)
        d.text((40, 80), f"Paid to MyVolt\nRs. 750\nCompleted\nUPI Ref: {fixed_utr}", fill=(0, 0, 0))
        buf = BytesIO()
        img.save(buf, format="JPEG")
        img_bytes = buf.getvalue()

        dup_res = await client.post(
            "/driver/payments/receipt",
            data={"payment_id": payment_id, "utr_input": fixed_utr},
            files={"image": ("receipt.jpg", img_bytes, "image/jpeg")},
            cookies=d2_cookies
        )
        print("Duplicate upload response status:", dup_res.status_code)
        assert dup_res.status_code == 409, f"Expected 409 Conflict, got {dup_res.status_code}: {dup_res.text}"
        detail = dup_res.json().get("detail", "")
        print("Duplicate blocked message:", detail)
        assert "Duplicate" in detail or "Blocked" in detail

        # Check fake_screenshots table has the alert
        fake_rec = await db.fake_screenshots.find_one({"utr": fixed_utr})
        assert fake_rec is not None, "Fake screenshot record was not saved to db.fake_screenshots"
        print(f"✓ Fake alert logged: Driver {fake_rec['driver_name']} ({fake_rec['driver_code']}) tried submitting duplicate UTR of {fake_rec['original_driver_name']}")

        # Clean up test records
        await db.transactions.delete_many({"id": "TXN-ORIGINAL-001"})
        await db.fake_screenshots.delete_many({"utr": fixed_utr})
        print("✓ All test records cleaned up")
        print("\n🎉 DUPLICATE VERIFICATION AND BLOCKING PASSED 100%!")

if __name__ == "__main__":
    asyncio.run(test_duplicate_rejection())
