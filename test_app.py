from datetime import date
import os
import tempfile
import unittest

from app import app


class HotelPortalApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        app.config["DB_PATH"] = self.tmp.name
        app.config["TESTING"] = True
        self.client = app.test_client()

    def tearDown(self):
        if os.path.exists(self.tmp.name):
            os.remove(self.tmp.name)

    def login(self, username, password):
        return self.client.post("/api/login", json={"username": username, "password": password})

    def test_frontend_and_meta(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn("Hotel Management Portal", html)
        self.assertIn("Employee Details", html)
        self.assertIn("Payment Details", html)

        js_res = self.client.get("/static/app.js")
        self.assertEqual(js_res.status_code, 200)
        self.assertIn("openInvoiceModal", js_res.get_data(as_text=True))

        css_res = self.client.get("/static/styles.css")
        self.assertEqual(css_res.status_code, 200)
        self.assertIn(".invoice-sheet", css_res.get_data(as_text=True))

        meta = self.client.get("/api/meta").get_json()
        self.assertEqual(meta["room_rates"]["deluxe"], 4000)
        self.assertEqual(meta["tax_rate"], 0.12)

    def test_auth_and_employee_role_guard(self):
        self.assertFalse(self.client.get("/api/session").get_json()["authenticated"])
        self.assertEqual(self.client.get("/api/employees").status_code, 401)

        bad = self.login("admin", "wrong")
        self.assertEqual(bad.status_code, 401)

        rec = self.login("reception", "hotel123")
        self.assertEqual(rec.status_code, 200)
        self.assertEqual(rec.get_json()["role"], "receptionist")
        self.assertTrue(self.client.get("/api/session").get_json()["authenticated"])
        self.assertEqual(self.client.get("/api/employees").status_code, 403)
        self.assertIsNone(self.client.get("/api/dashboard").get_json()["employees_count"])

        adm = self.login("admin", "admin123")
        self.assertEqual(adm.status_code, 200)
        self.assertEqual(adm.get_json()["role"], "admin")
        self.assertEqual(self.client.get("/api/employees").status_code, 200)
        self.assertEqual(self.client.get("/api/dashboard").get_json()["employees_count"], 0)

        self.assertEqual(self.client.post("/api/logout").status_code, 200)
        self.assertFalse(self.client.get("/api/session").get_json()["authenticated"])

    def test_employee_crud(self):
        self.login("admin", "admin123")
        r = self.client.post("/api/employees", json={
            "eid": "1", "ename": "Asha Rao", "designation": "Manager", "salary": 50000
        })
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.client.post("/api/employees", json={
            "eid": "1", "ename": "Dup", "designation": "Staff", "salary": 10000
        }).status_code, 409)

        got = self.client.get("/api/employees/1")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.get_json()["Ename"], "Asha Rao")

        upd = self.client.put("/api/employees/1", json={"salary": 55000, "designation": "GM"})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.get_json()["salary"], 55000)
        self.assertEqual(upd.get_json()["Designation"], "GM")

        self.assertEqual(self.client.delete("/api/employees/1").status_code, 200)
        self.assertEqual(self.client.get("/api/employees/1").status_code, 404)

    def test_customer_booking_payment_invoice_and_reports_flow(self):
        self.login("reception", "hotel123")
        today = str(date.today())

        # Customer create & mobile validation
        bad_mob = self.client.post("/api/customers", json={
            "cid": "101", "cname": "Vikram", "address": "Delhi", "mobile": "123",
            "id_type": "Aadhaar", "id_no": "111122223333"
        })
        self.assertEqual(bad_mob.status_code, 400)

        c1 = self.client.post("/api/customers", json={
            "cid": "101", "cname": "Vikram Sen", "address": "Delhi", "mobile": "9876543210",
            "id_type": "Aadhaar", "id_no": "111122223333"
        })
        self.assertEqual(c1.status_code, 201)

        # Booking create + overlap prevention
        b1 = self.client.post("/api/bookings", json={
            "room_no": "201", "cid": "101", "room_type": "deluxe",
            "no_of_days": 2, "booking_date": today
        })
        self.assertEqual(b1.status_code, 201)
        bid = b1.get_json()["Bid"]
        self.assertEqual(b1.get_json()["room_charges"], 8000)

        avail_no = self.client.get(
            f"/api/bookings/check-availability?room_no=201&booking_date={today}&no_of_days=1"
        ).get_json()
        self.assertFalse(avail_no["available"])

        overlap = self.client.post("/api/bookings", json={
            "room_no": "201", "cid": "101", "room_type": "deluxe",
            "no_of_days": 1, "booking_date": today
        })
        self.assertEqual(overlap.status_code, 409)

        # Customer name update syncs book_room
        self.assertEqual(
            self.client.put("/api/customers/101", json={"cname": "Vikram S."}).status_code, 200
        )
        self.assertEqual(self.client.get(f"/api/bookings/{bid}").get_json()["Cname"], "Vikram S.")

        # Cannot delete customer with bookings
        self.assertEqual(self.client.delete("/api/customers/101").status_code, 409)

        # Update booking before payment
        upd_b = self.client.put(f"/api/bookings/{bid}", json={"no_of_days": 3, "room_type": "standard"})
        self.assertEqual(upd_b.status_code, 200)
        self.assertEqual(upd_b.get_json()["room_charges"], 7500)

        # Generate payment & invoice
        pay = self.client.post("/api/payments", json={
            "bid": bid, "additional_services": "Spa", "service_charge": 500, "mode_of_payment": "UPI"
        })
        self.assertEqual(pay.status_code, 201)
        pay_data = pay.get_json()
        self.assertEqual(pay_data["Total_Bill"], 8000)
        self.assertEqual(pay_data["Tax_applied"], 960)
        self.assertEqual(pay_data["grand_total"], 8960)

        # Update/cancel booking blocked once billed
        self.assertEqual(self.client.put(f"/api/bookings/{bid}", json={"no_of_days": 4}).status_code, 409)
        self.assertEqual(self.client.delete(f"/api/bookings/{bid}").status_code, 409)

        # Update payment service charge recalculates automatically
        upd_p = self.client.put(f"/api/payments/{bid}", json={"service_charge": 1000, "mode_of_payment": "Card"})
        self.assertEqual(upd_p.status_code, 200)
        self.assertEqual(upd_p.get_json()["Total_Bill"], 8500)
        self.assertEqual(upd_p.get_json()["Tax_applied"], 1020)
        self.assertEqual(upd_p.get_json()["grand_total"], 9520)

        inv = self.client.get(f"/api/payments/{bid}/invoice").get_json()
        self.assertEqual(inv["room_charges"], 7500)
        self.assertEqual(inv["Mode_of_payment"], "Card")

        # Reports
        occ = self.client.get("/api/reports/occupied-today").get_json()
        self.assertEqual(len(occ["rooms"]), 1)
        self.assertEqual(occ["rooms"][0]["Rno"], "201")

        rev = self.client.get("/api/reports/revenue").get_json()
        self.assertEqual(rev["bills_count"], 1)
        self.assertEqual(rev["total_revenue"], 9520)

        cust_rep = self.client.get("/api/reports/customer-bookings?cid=101").get_json()
        self.assertEqual(cust_rep["customer"]["Cname"], "Vikram S.")
        self.assertEqual(len(cust_rep["bookings"]), 1)

        # Cleanup order: payment -> booking -> customer
        self.assertEqual(self.client.delete(f"/api/payments/{bid}").status_code, 200)
        self.assertEqual(self.client.delete(f"/api/bookings/{bid}").status_code, 200)
        self.assertEqual(self.client.delete("/api/customers/101").status_code, 200)


if __name__ == "__main__":
    unittest.main()
