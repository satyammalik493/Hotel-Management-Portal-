from datetime import date
from functools import wraps
import os
import re
import sqlite3
from flask import Flask, jsonify, render_template, request, session
from hotel_management_m2_no_docstrings import (
    DB_NAME,
    ROOM_RATES,
    TAX_RATE,
    USERS,
    hash_password,
    init_db,
    recalculate_bill,
    record_exists,
    room_is_available,
)

app = Flask(__name__)
app.secret_key = os.environ.get("HOTEL_SECRET_KEY", "hotel-management-m2-secret-key")
DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), DB_NAME)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get_db():
    """Open a database connection with Row factory and foreign keys enabled."""
    db_path = app.config.get("DB_PATH", DEFAULT_DB_PATH)
    conn, cursor = init_db(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    return conn, cursor


def json_payload():
    """Return parsed JSON object or empty dict on malformed/missing body."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def parse_int_field(value, label, minimum=None):
    """Parse an integer input and enforce optional minimum value."""
    if value is None or isinstance(value, bool) or str(value).strip() == "":
        raise ValueError(f"{label} is required and must be an integer.")
    try:
        parsed = int(str(value).strip())
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid integer.") from exc
    if minimum is not None and parsed < minimum:
        raise ValueError(f"{label} must be {minimum} or more.")
    return parsed


def parse_text_field(value, label):
    """Require a non-empty stripped string."""
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} cannot be empty.")
    return text


def parse_date_field(value, label="Booking date"):
    """Validate YYYY-MM-DD calendar dates matching SQLite date() format."""
    text = str(value or "").strip()
    if not DATE_RE.match(text):
        raise ValueError(f"{label} must use YYYY-MM-DD format.")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid calendar date.") from exc
    return text


def parse_mobile_field(value):
    """Validate an exact 10-digit mobile number."""
    mobile = str(value or "").strip()
    if not (mobile.isdigit() and len(mobile) == 10):
        raise ValueError("Mobile number must be exactly 10 digits.")
    return mobile


def require_auth(fn):
    """Ensure the request has an authenticated staff session."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("username"):
            return jsonify({"error": "Authentication required. Please sign in."}), 401
        return fn(*args, **kwargs)
    return wrapper


def require_admin(fn):
    """Ensure the authenticated staff member holds the admin role."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("username"):
            return jsonify({"error": "Authentication required. Please sign in."}), 401
        if session.get("role") != "admin":
            return jsonify({"error": "Access denied: only admin can access employee details."}), 403
        return fn(*args, **kwargs)
    return wrapper


def fetch_booking_row(cursor, bid):
    """Fetch a booking enriched with checkout date, room charges, and payment status."""
    return cursor.execute(
        """SELECT b.Bid, b.Rno, b.Cid, b.Cname, b.RoomType, b.No_of_days, b.Date_of_booking,
                  date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date,
                  p.Bid IS NOT NULL AS has_payment,
                  p.grand_total AS paid_grand_total,
                  p.Mode_of_payment AS mode_of_payment
           FROM book_room b
           LEFT JOIN payments p ON p.Bid = b.Bid
           WHERE b.Bid = ?""",
        (bid,),
    ).fetchone()


def serialize_booking(row):
    """Convert a booking sqlite3.Row into a JSON-serializable dict with room_charges."""
    item = dict(row)
    rate = ROOM_RATES.get(str(item.get("RoomType", "")).lower(), 0)
    item["room_rate"] = rate
    item["room_charges"] = int(item.get("No_of_days", 0)) * rate
    item["has_payment"] = bool(item.get("has_payment"))
    return item


def fetch_invoice_data(cursor, bid):
    """Return joined booking and payment fields for invoice rendering."""
    row = cursor.execute(
        """SELECT b.Bid, b.Cname, b.Cid, b.Rno, b.RoomType, b.No_of_days, b.Date_of_booking,
                  date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date,
                  p.Additional_Services, p.Service_Charge, p.Total_Bill, p.Tax_applied,
                  p.grand_total, p.Mode_of_payment
           FROM payments p
           JOIN book_room b ON p.Bid = b.Bid
           WHERE p.Bid = ?""",
        (bid,),
    ).fetchone()
    if not row:
        return None
    data = dict(row)
    data["room_charges"] = data["Total_Bill"] - data["Service_Charge"]
    data["tax_rate"] = TAX_RATE
    return data


@app.route("/")
def home():
    return render_template("index.html")


@app.get("/api/meta")
def api_meta():
    return jsonify({
        "room_rates": ROOM_RATES,
        "tax_rate": TAX_RATE,
        "id_types": ["Aadhaar", "Passport", "Driving License", "Voter ID", "PAN Card"],
        "payment_modes": ["Cash", "UPI", "Credit Card", "Debit Card", "Net Banking"],
    })


@app.get("/api/session")
def api_session():
    username = session.get("username")
    role = session.get("role")
    if not username:
        return jsonify({"authenticated": False})
    return jsonify({"authenticated": True, "username": username, "role": role})


@app.post("/api/login")
def api_login():
    data = json_payload()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    user = USERS.get(username)
    if user and user[0] == hash_password(password):
        session["username"] = username
        session["role"] = user[1]
        return jsonify({"ok": True, "username": username, "role": user[1]})
    return jsonify({"ok": False, "error": "Invalid username or password"}), 401


@app.post("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/dashboard")
@require_auth
def api_dashboard():
    conn, cursor = get_db()
    try:
        customers_count = cursor.execute("SELECT COUNT(*) FROM Customer").fetchone()[0]
        bookings_count = cursor.execute("SELECT COUNT(*) FROM book_room").fetchone()[0]
        unbilled_count = cursor.execute(
            "SELECT COUNT(*) FROM book_room b LEFT JOIN payments p ON p.Bid = b.Bid WHERE p.Bid IS NULL"
        ).fetchone()[0]
        bills_count, total_revenue, total_tax = cursor.execute(
            "SELECT COUNT(*), COALESCE(SUM(grand_total), 0), COALESCE(SUM(Tax_applied), 0) FROM payments"
        ).fetchone()
        occupied_rows = cursor.execute(
            """SELECT Bid, Rno, RoomType, Cid, Cname, Date_of_booking,
                      date(Date_of_booking, '+' || No_of_days || ' days') AS checkout_date
               FROM book_room
               WHERE date('now', 'localtime') >= Date_of_booking
                 AND date('now', 'localtime') < date(Date_of_booking, '+' || No_of_days || ' days')
               ORDER BY Rno"""
        ).fetchall()
        recent_bookings = cursor.execute(
            """SELECT b.Bid, b.Rno, b.Cid, b.Cname, b.RoomType, b.No_of_days, b.Date_of_booking,
                      date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date,
                      p.Bid IS NOT NULL AS has_payment,
                      p.grand_total AS paid_grand_total,
                      p.Mode_of_payment AS mode_of_payment
               FROM book_room b
               LEFT JOIN payments p ON p.Bid = b.Bid
               ORDER BY b.Bid DESC LIMIT 6"""
        ).fetchall()
        employees_count = None
        if session.get("role") == "admin":
            employees_count = cursor.execute("SELECT COUNT(*) FROM Employee").fetchone()[0]

        return jsonify({
            "employees_count": employees_count,
            "customers_count": customers_count,
            "bookings_count": bookings_count,
            "unbilled_count": unbilled_count,
            "bills_count": bills_count,
            "total_revenue": total_revenue,
            "total_tax": total_tax,
            "occupied_today_count": len(occupied_rows),
            "occupied_today": [dict(r) for r in occupied_rows],
            "recent_bookings": [serialize_booking(r) for r in recent_bookings],
        })
    finally:
        conn.close()


# -------------------- Employee Management (Admin Only) --------------------

@app.get("/api/employees")
@require_admin
def list_employees():
    query = (request.args.get("q") or "").strip().lower()
    conn, cursor = get_db()
    try:
        rows = cursor.execute(
            "SELECT Eid, Ename, Designation, salary FROM Employee ORDER BY CAST(Eid AS INTEGER), Eid"
        ).fetchall()
        items = [dict(r) for r in rows]
        if query:
            items = [
                r for r in items
                if query in r["Eid"].lower()
                or query in r["Ename"].lower()
                or query in r["Designation"].lower()
            ]
        return jsonify(items)
    finally:
        conn.close()


@app.get("/api/employees/<eid>")
@require_admin
def get_employee(eid):
    conn, cursor = get_db()
    try:
        row = cursor.execute(
            "SELECT Eid, Ename, Designation, salary FROM Employee WHERE Eid = ?", (str(eid).strip(),)
        ).fetchone()
        if not row:
            return jsonify({"error": "Employee not found"}), 404
        return jsonify(dict(row))
    finally:
        conn.close()


@app.post("/api/employees")
@require_admin
def create_employee():
    data = json_payload()
    try:
        eid = str(parse_int_field(data.get("eid"), "Employee ID", minimum=1))
        ename = parse_text_field(data.get("ename"), "Employee Name")
        designation = parse_text_field(data.get("designation"), "Designation")
        salary = parse_int_field(data.get("salary"), "Salary", minimum=1)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    conn, cursor = get_db()
    try:
        if record_exists(cursor, "Employee", "Eid", eid):
            return jsonify({"error": f"Employee ID {eid} already exists"}), 409
        cursor.execute(
            "INSERT INTO Employee (Eid, Ename, Designation, salary) VALUES (?, ?, ?, ?)",
            (eid, ename, designation, salary),
        )
        conn.commit()
        return jsonify({"Eid": eid, "Ename": ename, "Designation": designation, "salary": salary}), 201
    finally:
        conn.close()


@app.put("/api/employees/<eid>")
@require_admin
def update_employee(eid):
    eid = str(eid).strip()
    data = json_payload()
    conn, cursor = get_db()
    try:
        existing = cursor.execute(
            "SELECT Eid, Ename, Designation, salary FROM Employee WHERE Eid = ?", (eid,)
        ).fetchone()
        if not existing:
            return jsonify({"error": "Employee not found"}), 404

        try:
            ename = parse_text_field(data.get("ename", existing["Ename"]), "Employee Name")
            designation = parse_text_field(data.get("designation", existing["Designation"]), "Designation")
            salary = parse_int_field(data.get("salary", existing["salary"]), "Salary", minimum=1)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        cursor.execute(
            "UPDATE Employee SET Ename = ?, Designation = ?, salary = ? WHERE Eid = ?",
            (ename, designation, salary, eid),
        )
        conn.commit()
        return jsonify({"Eid": eid, "Ename": ename, "Designation": designation, "salary": salary})
    finally:
        conn.close()


@app.delete("/api/employees/<eid>")
@require_admin
def delete_employee(eid):
    eid = str(eid).strip()
    conn, cursor = get_db()
    try:
        cursor.execute("DELETE FROM Employee WHERE Eid = ?", (eid,))
        conn.commit()
        if not cursor.rowcount:
            return jsonify({"error": "Employee not found"}), 404
        return jsonify({"ok": True, "deleted_eid": eid})
    finally:
        conn.close()


# -------------------- Customer Management --------------------

@app.get("/api/customers")
@require_auth
def list_customers():
    query = (request.args.get("q") or "").strip().lower()
    conn, cursor = get_db()
    try:
        rows = cursor.execute(
            """SELECT c.Cid, c.Cname, c.Address, c.Mobile, c.Id_type, c.IdNo,
                      COUNT(b.Bid) AS booking_count
               FROM Customer c
               LEFT JOIN book_room b ON b.Cid = c.Cid
               GROUP BY c.Cid
               ORDER BY CAST(c.Cid AS INTEGER), c.Cid"""
        ).fetchall()
        items = [dict(r) for r in rows]
        if query:
            items = [
                r for r in items
                if query in r["Cid"].lower()
                or query in r["Cname"].lower()
                or query in r["Mobile"].lower()
                or query in r["Address"].lower()
                or query in r["IdNo"].lower()
            ]
        return jsonify(items)
    finally:
        conn.close()


@app.get("/api/customers/<cid>")
@require_auth
def get_customer(cid):
    cid = str(cid).strip()
    conn, cursor = get_db()
    try:
        row = cursor.execute(
            "SELECT Cid, Cname, Address, Mobile, Id_type, IdNo FROM Customer WHERE Cid = ?", (cid,)
        ).fetchone()
        if not row:
            return jsonify({"error": "Customer not found"}), 404
        bookings = cursor.execute(
            """SELECT b.Bid, b.Rno, b.Cid, b.Cname, b.RoomType, b.No_of_days, b.Date_of_booking,
                      date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date,
                      p.Bid IS NOT NULL AS has_payment,
                      p.grand_total AS paid_grand_total,
                      p.Mode_of_payment AS mode_of_payment
               FROM book_room b
               LEFT JOIN payments p ON p.Bid = b.Bid
               WHERE b.Cid = ?
               ORDER BY b.Bid DESC""",
            (cid,),
        ).fetchall()
        data = dict(row)
        data["bookings"] = [serialize_booking(b) for b in bookings]
        data["booking_count"] = len(bookings)
        return jsonify(data)
    finally:
        conn.close()


@app.post("/api/customers")
@require_auth
def create_customer():
    data = json_payload()
    try:
        cid = str(parse_int_field(data.get("cid"), "Customer ID", minimum=1))
        cname = parse_text_field(data.get("cname"), "Customer Name")
        address = parse_text_field(data.get("address"), "Address")
        mobile = parse_mobile_field(data.get("mobile"))
        id_type = parse_text_field(data.get("id_type"), "ID Type")
        id_no = parse_text_field(data.get("id_no"), "ID Number")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    conn, cursor = get_db()
    try:
        if record_exists(cursor, "Customer", "Cid", cid):
            return jsonify({"error": f"Customer ID {cid} already exists"}), 409
        cursor.execute(
            "INSERT INTO Customer (Cid, Cname, Address, Mobile, Id_type, IdNo) VALUES (?, ?, ?, ?, ?, ?)",
            (cid, cname, address, mobile, id_type, id_no),
        )
        conn.commit()
        return jsonify({
            "Cid": cid,
            "Cname": cname,
            "Address": address,
            "Mobile": mobile,
            "Id_type": id_type,
            "IdNo": id_no,
            "booking_count": 0,
        }), 201
    finally:
        conn.close()


@app.put("/api/customers/<cid>")
@require_auth
def update_customer(cid):
    cid = str(cid).strip()
    data = json_payload()
    conn, cursor = get_db()
    try:
        existing = cursor.execute(
            "SELECT Cid, Cname, Address, Mobile, Id_type, IdNo FROM Customer WHERE Cid = ?", (cid,)
        ).fetchone()
        if not existing:
            return jsonify({"error": "Customer not found"}), 404

        try:
            cname = parse_text_field(data.get("cname", existing["Cname"]), "Customer Name")
            address = parse_text_field(data.get("address", existing["Address"]), "Address")
            mobile = parse_mobile_field(data.get("mobile", existing["Mobile"]))
            id_type = parse_text_field(data.get("id_type", existing["Id_type"]), "ID Type")
            id_no = parse_text_field(data.get("id_no", existing["IdNo"]), "ID Number")
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        cursor.execute(
            "UPDATE Customer SET Cname = ?, Address = ?, Mobile = ?, Id_type = ?, IdNo = ? WHERE Cid = ?",
            (cname, address, mobile, id_type, id_no, cid),
        )
        if cname != existing["Cname"]:
            cursor.execute("UPDATE book_room SET Cname = ? WHERE Cid = ?", (cname, cid))
        conn.commit()
        return jsonify({
            "Cid": cid,
            "Cname": cname,
            "Address": address,
            "Mobile": mobile,
            "Id_type": id_type,
            "IdNo": id_no,
        })
    finally:
        conn.close()


@app.delete("/api/customers/<cid>")
@require_auth
def delete_customer(cid):
    cid = str(cid).strip()
    conn, cursor = get_db()
    try:
        cursor.execute("DELETE FROM Customer WHERE Cid = ?", (cid,))
        conn.commit()
        if not cursor.rowcount:
            return jsonify({"error": "Customer not found"}), 404
        return jsonify({"ok": True, "deleted_cid": cid})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Cannot remove: this customer has bookings. Remove those first."}), 409
    finally:
        conn.close()


# -------------------- Room Booking Management --------------------

@app.get("/api/bookings")
@require_auth
def list_bookings():
    query = (request.args.get("q") or "").strip().lower()
    status = (request.args.get("status") or "all").strip().lower()
    conn, cursor = get_db()
    try:
        rows = cursor.execute(
            """SELECT b.Bid, b.Rno, b.Cid, b.Cname, b.RoomType, b.No_of_days, b.Date_of_booking,
                      date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date,
                      p.Bid IS NOT NULL AS has_payment,
                      p.grand_total AS paid_grand_total,
                      p.Mode_of_payment AS mode_of_payment
               FROM book_room b
               LEFT JOIN payments p ON p.Bid = b.Bid
               ORDER BY b.Bid DESC"""
        ).fetchall()
        items = [serialize_booking(r) for r in rows]
        if status == "billed":
            items = [r for r in items if r["has_payment"]]
        elif status == "unbilled":
            items = [r for r in items if not r["has_payment"]]
        if query:
            items = [
                r for r in items
                if query in str(r["Bid"])
                or query in r["Rno"].lower()
                or query in r["Cid"].lower()
                or query in r["Cname"].lower()
                or query in r["RoomType"].lower()
            ]
        return jsonify(items)
    finally:
        conn.close()


@app.get("/api/bookings/check-availability")
@require_auth
def check_room_availability():
    room_no = (request.args.get("room_no") or "").strip()
    booking_date = (request.args.get("booking_date") or "").strip()
    no_of_days_raw = request.args.get("no_of_days")
    ignore_bid_raw = request.args.get("ignore_bid", "0")
    try:
        room_no = parse_text_field(room_no, "Room number")
        booking_date = parse_date_field(booking_date)
        no_of_days = parse_int_field(no_of_days_raw, "Number of days", minimum=1)
        ignore_bid = parse_int_field(ignore_bid_raw, "Ignore booking ID", minimum=0)
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    conn, cursor = get_db()
    try:
        available = room_is_available(cursor, room_no, booking_date, no_of_days, ignore_bid=ignore_bid)
        return jsonify({"available": available})
    finally:
        conn.close()


@app.get("/api/bookings/<int:bid>")
@require_auth
def get_booking(bid):
    conn, cursor = get_db()
    try:
        row = fetch_booking_row(cursor, bid)
        if not row:
            return jsonify({"error": "Booking not found"}), 404
        return jsonify(serialize_booking(row))
    finally:
        conn.close()


@app.post("/api/bookings")
@require_auth
def create_booking():
    data = json_payload()
    try:
        room_no = parse_text_field(data.get("room_no"), "Room number")
        cid = parse_text_field(data.get("cid"), "Customer ID")
        room_type = str(data.get("room_type", "")).strip().lower()
        if room_type not in ROOM_RATES:
            raise ValueError("Room type must be deluxe, standard, or economical.")
        no_of_days = parse_int_field(data.get("no_of_days"), "Number of days", minimum=1)
        booking_date = parse_date_field(data.get("booking_date"))
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    conn, cursor = get_db()
    try:
        cust = cursor.execute("SELECT Cname FROM Customer WHERE Cid = ?", (cid,)).fetchone()
        if not cust:
            return jsonify({"error": "Customer not found"}), 404

        if not room_is_available(cursor, room_no, booking_date, no_of_days):
            return jsonify({"error": f"Room {room_no} is already booked for those dates"}), 409

        next_bid = (cursor.execute("SELECT MAX(Bid) FROM book_room").fetchone()[0] or 0) + 1
        cursor.execute(
            """INSERT INTO book_room (Bid, Rno, Cid, Cname, RoomType, No_of_days, Date_of_booking)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (next_bid, room_no, cid, cust["Cname"], room_type, no_of_days, booking_date),
        )
        conn.commit()
        created = serialize_booking(fetch_booking_row(cursor, next_bid))
        created["bid"] = next_bid
        return jsonify(created), 201
    finally:
        conn.close()


@app.put("/api/bookings/<int:bid>")
@require_auth
def update_booking(bid):
    data = json_payload()
    conn, cursor = get_db()
    try:
        existing = cursor.execute(
            "SELECT Bid, Rno, Cid, Cname, RoomType, No_of_days, Date_of_booking FROM book_room WHERE Bid = ?",
            (bid,),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Booking not found"}), 404
        if record_exists(cursor, "payments", "Bid", bid):
            return jsonify({"error": "Cannot update: a bill already exists. Remove the payment first."}), 409

        try:
            room_no = parse_text_field(data.get("room_no", existing["Rno"]), "Room number")
            room_type = str(data.get("room_type", existing["RoomType"])).strip().lower()
            if room_type not in ROOM_RATES:
                raise ValueError("Room type must be deluxe, standard, or economical.")
            no_of_days = parse_int_field(data.get("no_of_days", existing["No_of_days"]), "Number of days", minimum=1)
            booking_date = parse_date_field(data.get("booking_date", existing["Date_of_booking"]))
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        if not room_is_available(cursor, room_no, booking_date, no_of_days, ignore_bid=bid):
            return jsonify({"error": f"Update rejected: Room {room_no} is not free for those dates."}), 409

        cursor.execute(
            """UPDATE book_room
               SET Rno = ?, RoomType = ?, No_of_days = ?, Date_of_booking = ?
               WHERE Bid = ?""",
            (room_no, room_type, no_of_days, booking_date, bid),
        )
        conn.commit()
        return jsonify(serialize_booking(fetch_booking_row(cursor, bid)))
    finally:
        conn.close()


@app.delete("/api/bookings/<int:bid>")
@require_auth
def delete_booking(bid):
    conn, cursor = get_db()
    try:
        cursor.execute("DELETE FROM book_room WHERE Bid = ?", (bid,))
        conn.commit()
        if not cursor.rowcount:
            return jsonify({"error": "Booking not found"}), 404
        return jsonify({"ok": True, "deleted_bid": bid})
    except sqlite3.IntegrityError:
        return jsonify({"error": "Cannot cancel: a bill already exists. Remove the payment first."}), 409
    finally:
        conn.close()


# -------------------- Payments & Billing --------------------

@app.get("/api/payments")
@require_auth
def list_payments():
    query = (request.args.get("q") or "").strip().lower()
    conn, cursor = get_db()
    try:
        rows = cursor.execute(
            """SELECT p.Bid, p.Additional_Services, p.Service_Charge, p.Mode_of_payment,
                      p.Total_Bill, p.Tax_applied, p.grand_total,
                      b.Cname, b.Cid, b.Rno, b.RoomType, b.No_of_days, b.Date_of_booking,
                      date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date
               FROM payments p
               JOIN book_room b ON p.Bid = b.Bid
               ORDER BY p.Bid DESC"""
        ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["room_charges"] = item["Total_Bill"] - item["Service_Charge"]
            items.append(item)
        if query:
            items = [
                r for r in items
                if query in str(r["Bid"])
                or query in r["Cname"].lower()
                or query in r["Rno"].lower()
                or query in r["Mode_of_payment"].lower()
                or query in (r["Additional_Services"] or "").lower()
            ]
        return jsonify(items)
    finally:
        conn.close()


@app.get("/api/payments/<int:bid>")
@require_auth
def get_payment(bid):
    conn, cursor = get_db()
    try:
        invoice = fetch_invoice_data(cursor, bid)
        if not invoice:
            return jsonify({"error": "Payment not found"}), 404
        return jsonify(invoice)
    finally:
        conn.close()


@app.get("/api/payments/<int:bid>/invoice")
@require_auth
def get_invoice(bid):
    conn, cursor = get_db()
    try:
        invoice = fetch_invoice_data(cursor, bid)
        if not invoice:
            return jsonify({"error": "Payment not found"}), 404
        return jsonify(invoice)
    finally:
        conn.close()


@app.post("/api/payments")
@require_auth
def generate_payment():
    data = json_payload()
    try:
        bid = parse_int_field(data.get("bid"), "Booking ID", minimum=1)
        services = str(data.get("additional_services") or "None").strip() or "None"
        service_charge = parse_int_field(data.get("service_charge", 0), "Service charge", minimum=0)
        mode = parse_text_field(data.get("mode_of_payment"), "Mode of payment")
    except ValueError as err:
        return jsonify({"error": str(err)}), 400

    conn, cursor = get_db()
    try:
        booking = cursor.execute("SELECT 1 FROM book_room WHERE Bid = ?", (bid,)).fetchone()
        if not booking:
            return jsonify({"error": "Booking not found"}), 404
        if cursor.execute("SELECT 1 FROM payments WHERE Bid = ?", (bid,)).fetchone():
            return jsonify({"error": "Bill already exists for this booking"}), 409

        cursor.execute(
            """INSERT INTO payments
               (Bid, Additional_Services, Service_Charge, Mode_of_payment, Total_Bill, Tax_applied, grand_total)
               VALUES (?, ?, 0, ?, 0, 0, 0)""",
            (bid, services, mode),
        )
        recalculate_bill(conn, cursor, bid, service_charge)
        return jsonify(fetch_invoice_data(cursor, bid)), 201
    finally:
        conn.close()


@app.put("/api/payments/<int:bid>")
@require_auth
def update_payment(bid):
    data = json_payload()
    conn, cursor = get_db()
    try:
        existing = cursor.execute(
            "SELECT Bid, Additional_Services, Service_Charge, Mode_of_payment FROM payments WHERE Bid = ?",
            (bid,),
        ).fetchone()
        if not existing:
            return jsonify({"error": "Payment record not found"}), 404

        try:
            services = str(data.get("additional_services", existing["Additional_Services"]) or "None").strip() or "None"
            mode = parse_text_field(data.get("mode_of_payment", existing["Mode_of_payment"]), "Mode of payment")
            service_charge = parse_int_field(
                data.get("service_charge", existing["Service_Charge"]), "Service charge", minimum=0
            )
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        cursor.execute(
            "UPDATE payments SET Additional_Services = ?, Mode_of_payment = ? WHERE Bid = ?",
            (services, mode, bid),
        )
        recalculate_bill(conn, cursor, bid, service_charge)
        return jsonify(fetch_invoice_data(cursor, bid))
    finally:
        conn.close()


@app.delete("/api/payments/<int:bid>")
@require_auth
def delete_payment(bid):
    conn, cursor = get_db()
    try:
        cursor.execute("DELETE FROM payments WHERE Bid = ?", (bid,))
        conn.commit()
        if not cursor.rowcount:
            return jsonify({"error": "Payment not found"}), 404
        return jsonify({"ok": True, "deleted_bid": bid})
    finally:
        conn.close()


# -------------------- Reports --------------------

@app.get("/api/reports/occupied-today")
@require_auth
def report_occupied_today():
    conn, cursor = get_db()
    try:
        rows = cursor.execute(
            """SELECT Bid, Rno, RoomType, Cid, Cname, No_of_days, Date_of_booking,
                      date(Date_of_booking, '+' || No_of_days || ' days') AS checkout_date
               FROM book_room
               WHERE date('now', 'localtime') >= Date_of_booking
                 AND date('now', 'localtime') < date(Date_of_booking, '+' || No_of_days || ' days')
               ORDER BY Rno"""
        ).fetchall()
        today = cursor.execute("SELECT date('now', 'localtime')").fetchone()[0]
        return jsonify({"date": today, "rooms": [dict(r) for r in rows]})
    finally:
        conn.close()


@app.get("/api/reports/revenue")
@require_auth
def report_revenue():
    conn, cursor = get_db()
    try:
        bills_count, total_revenue, total_tax, total_subtotal = cursor.execute(
            """SELECT COUNT(*),
                      COALESCE(SUM(grand_total), 0),
                      COALESCE(SUM(Tax_applied), 0),
                      COALESCE(SUM(Total_Bill), 0)
               FROM payments"""
        ).fetchone()
        by_type = cursor.execute(
            """SELECT b.RoomType, COUNT(*) AS bills,
                      COALESCE(SUM(p.Total_Bill), 0) AS subtotal,
                      COALESCE(SUM(p.Tax_applied), 0) AS tax,
                      COALESCE(SUM(p.grand_total), 0) AS revenue
               FROM payments p
               JOIN book_room b ON p.Bid = b.Bid
               GROUP BY b.RoomType
               ORDER BY revenue DESC"""
        ).fetchall()
        return jsonify({
            "bills_count": bills_count,
            "total_subtotal": total_subtotal,
            "total_tax": total_tax,
            "total_revenue": total_revenue,
            "by_room_type": [dict(r) for r in by_type],
        })
    finally:
        conn.close()


@app.get("/api/reports/customer-bookings")
@require_auth
def report_customer_bookings():
    cid = (request.args.get("cid") or "").strip()
    if not cid:
        return jsonify({"error": "Customer ID is required"}), 400
    conn, cursor = get_db()
    try:
        customer = cursor.execute(
            "SELECT Cid, Cname, Address, Mobile, Id_type, IdNo FROM Customer WHERE Cid = ?", (cid,)
        ).fetchone()
        if not customer:
            return jsonify({"error": "Customer not found"}), 404
        rows = cursor.execute(
            """SELECT b.Bid, b.Rno, b.Cid, b.Cname, b.RoomType, b.No_of_days, b.Date_of_booking,
                      date(b.Date_of_booking, '+' || b.No_of_days || ' days') AS checkout_date,
                      p.Bid IS NOT NULL AS has_payment,
                      p.grand_total AS paid_grand_total,
                      p.Mode_of_payment AS mode_of_payment
               FROM book_room b
               LEFT JOIN payments p ON p.Bid = b.Bid
               WHERE b.Cid = ?
               ORDER BY b.Bid DESC""",
            (cid,),
        ).fetchall()
        return jsonify({
            "customer": dict(customer),
            "bookings": [serialize_booking(r) for r in rows],
        })
    finally:
        conn.close()


if __name__ == "__main__":
    app.run(debug=True, port=5000)
