from datetime import date
import hashlib
import sqlite3

DB_NAME = "hotel_management_m2.db"
ROOM_RATES = {"deluxe": 4000, "standard": 2500, "economical": 1500}  # price per night
VALID_ROOM_TYPES = tuple(ROOM_RATES)
TAX_RATE = 0.12  # 12% GST
INT_ERROR = "....................ERROR..........ONLY INTEGERS ARE ALLOWED...................."


def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()


# username -> (password hash, role)
# Demo logins:  admin / admin123    reception / hotel123
USERS = {
    "admin": (hash_password("admin123"), "admin"),
    "reception": (hash_password("hotel123"), "receptionist"),
}


def print_table(rows, headers):
    if not rows:
        print("No records found.")
        return

    str_rows = [["" if cell is None else str(cell) for cell in row] for row in rows]
    widths = [
        max(len(str(headers[col_idx])), *(len(r[col_idx]) for r in str_rows))
        for col_idx in range(len(headers))
    ]

    border = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    header_line = "| " + " | ".join(f"{str(h):<{widths[i]}}" for i, h in enumerate(headers)) + " |"

    print(border)
    print(header_line)
    print(border)
    for row in str_rows:
        print("| " + " | ".join(f"{row[i]:<{widths[i]}}" for i in range(len(headers))) + " |")
    print(border)


def prompt_int(prompt_text, error_msg=INT_ERROR, minimum=None):
    while True:
        try:
            value = int(input(prompt_text))
        except ValueError:
            print(error_msg)
            continue
        if minimum is not None and value < minimum:
            print(f"..............ERROR.....ENTER A NUMBER OF {minimum} OR MORE...............")
            continue
        return value


def prompt_text(prompt_text):
    while True:
        value = input(prompt_text).strip()
        if value:
            return value
        print("..............ERROR.....THIS FIELD CANNOT BE EMPTY...............")


def prompt_mobile(prompt_text="Enter Customer Mobile number (10 digits): "):
    while True:
        mobile = input(prompt_text).strip()
        if mobile.isdigit() and len(mobile) == 10:
            return mobile
        print("..............ERROR.....MOBILE NUMBER MUST BE EXACTLY 10 DIGITS...............")


def prompt_date(prompt_text="Enter Date of booking: "):
    while True:
        print("....................ENTER DATE IN YYYY-MM-DD FORMAT...................")
        parts = input(prompt_text).strip().split("-")
        if len(parts) != 3:
            print("..............ERROR.....USE YYYY-MM-DD FORMAT...............")
            continue
        try:
            year, month, day = (int(item) for item in parts)
            return str(date(year, month, day))
        except ValueError:
            print("..............ERROR.....ENTER A VALID CALENDAR DATE...............")


def prompt_room_type(prompt_text="Enter the type of room you want: Deluxe/Standard/Economical:"):
    while True:
        room_type = input(prompt_text).strip().lower()
        if room_type in VALID_ROOM_TYPES:
            return room_type
        print("..........WRONG ROOM TYPE.....ENTER AGAIN..........")


def record_exists(cursor, table, column, value):
    cursor.execute(f"SELECT 1 FROM {table} WHERE {column} = ?", (value,))
    return cursor.fetchone() is not None


def room_is_available(cursor, room_no, booking_date, days, ignore_bid=0):
    cursor.execute(
        """SELECT 1 FROM book_room
           WHERE Rno = ? AND Bid != ?
             AND Date_of_booking < date(?, '+' || ? || ' days')
             AND date(Date_of_booking, '+' || No_of_days || ' days') > ?
           LIMIT 1""",
        (room_no, ignore_bid, booking_date, days, booking_date),
    )
    return cursor.fetchone() is None


def init_db(db_path=DB_NAME):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")  # SQLite ignores foreign keys unless this is on

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS Employee (
            Eid TEXT PRIMARY KEY,
            Ename TEXT NOT NULL,
            Designation TEXT NOT NULL,
            salary INTEGER NOT NULL CHECK (salary > 0)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS Customer (
            Cid TEXT PRIMARY KEY,
            Cname TEXT NOT NULL,
            Address TEXT NOT NULL,
            Mobile TEXT NOT NULL CHECK (length(Mobile) = 10),
            Id_type TEXT NOT NULL,
            IdNo TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS book_room (
            Bid INTEGER PRIMARY KEY,
            Rno TEXT NOT NULL,
            Cid TEXT NOT NULL REFERENCES Customer(Cid),
            Cname TEXT NOT NULL,
            RoomType TEXT NOT NULL,
            No_of_days INTEGER NOT NULL CHECK (No_of_days > 0),
            Date_of_booking TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            Bid INTEGER PRIMARY KEY REFERENCES book_room(Bid),
            Additional_Services TEXT,
            Service_Charge INTEGER NOT NULL DEFAULT 0,
            Mode_of_payment TEXT NOT NULL,
            Total_Bill INTEGER NOT NULL,
            Tax_applied INTEGER NOT NULL,
            grand_total INTEGER NOT NULL
        )
    """)
    conn.commit()
    return conn, cursor


def login():
    print("....................STAFF LOGIN....................")
    for attempt in range(3):
        username = input("Username: ").strip()
        password = input("Password: ")
        user = USERS.get(username)
        if user and user[0] == hash_password(password):
            print(f"....................LOGIN SUCCESSFUL.....ROLE: {user[1]}....................")
            return user[1]
        print(f"..........WRONG USERNAME OR PASSWORD.....{2 - attempt} ATTEMPT(S) LEFT..........")
    return None


def employee_menu(conn, cursor):
    headers = ["Eid", "Ename", "Designation", "salary"]
    while True:
        print("................SUB-MENU.................")
        print("\n1. ADD EMPLOYEE DETAILS \n"
              "2. UPDATE EMPLOYEE DETAILS \n"
              "3. REMOVE EMPLOYEE DETAILS\n"
              "4. VIEW DETAILS OF SELECTED EMPLOYEE \n"
              "5. VIEW ALL THE EMPLOYEE DETAILS \n"
              "6. RETURN TO MAIN MENU")
        opt = prompt_int("Enter your choice: ", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")

        if opt == 1:
            print("....................ENTER EMPLOYEE DETAILS....................")
            eid = str(prompt_int("Enter employee ID: ", minimum=1))
            if record_exists(cursor, "Employee", "Eid", eid):
                print("..........THAT EMPLOYEE ID ALREADY EXISTS..........")
                continue
            ename = prompt_text("Enter employee name: ")
            designation = prompt_text("Enter employee designation: ")
            salary = prompt_int("Enter employee salary: ", minimum=1)
            cursor.execute(
                "INSERT INTO Employee (Eid, Ename, Designation, salary) VALUES (?, ?, ?, ?)",
                (eid, ename, designation, salary),
            )
            conn.commit()
            print("....................EMPLOYEE DETAILS ADDED SUCCESSFULLY....................")

        elif opt == 2:
            print(".....................UPDATE EMPLOYEE DETAILS......................")
            eid = str(prompt_int("Enter employee ID whose details you want to change: ",
                                 ".................ERROR........ONLY INTEGERS ARE ALLOWED........................"))
            if not record_exists(cursor, "Employee", "Eid", eid):
                print("..........EMPLOYEE NOT FOUND..........")
                continue
            print("1. UPDATE EMPLOYEE NAME \n"
                  "2. UPDATE EMPLOYEE DESIGNATION \n"
                  "3. UPDATE EMPLOYEE SALARY \n"
                  "4. EXIT")
            op = prompt_int("ENTER YOUR CHOICE (1/2/3): ", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")
            if op == 1:
                ename = prompt_text("Enter Employee Name: ")
                cursor.execute("UPDATE Employee SET Ename = ? WHERE Eid = ?", (ename, eid))
            elif op == 2:
                designation = prompt_text("Enter employee designation: ")
                cursor.execute("UPDATE Employee SET Designation = ? WHERE Eid = ?", (designation, eid))
            elif op == 3:
                salary = prompt_int("Enter employee salary: ", minimum=1)
                cursor.execute("UPDATE Employee SET salary = ? WHERE Eid = ?", (salary, eid))
            else:
                continue
            conn.commit()
            print("........................EMPLOYEE DETAILS UPDATED SUCCESSFULLY....................")

        elif opt == 3:
            print(".................REMOVE EMPLOYEE DETAILS....................")
            eid = str(prompt_int("Enter employee ID whose details you want to delete: ",
                                 ".................ERROR........ONLY INTEGERS ARE ALLOWED........................"))
            cursor.execute("DELETE FROM Employee WHERE Eid = ?", (eid,))
            conn.commit()
            print("record removed successfully" if cursor.rowcount else "..........EMPLOYEE NOT FOUND..........")

        elif opt == 4:
            eid = input("enter employee id whose details you want to view: ")
            cursor.execute("SELECT * FROM Employee WHERE Eid = ?", (eid,))
            print_table(cursor.fetchall(), headers)

        elif opt == 5:
            cursor.execute("SELECT * FROM Employee")
            print_table(cursor.fetchall(), headers)

        elif opt == 6:
            break


def customer_menu(conn, cursor):
    headers = ["Cid", "Cname", "Address", "Mobile", "IDType", "IDNo"]
    while True:
        print("................SUB-MENU.................")
        print("\n1. ADD CUSTOMER DETAILS \n"
              "2. UPDATE CUSTOMER DETAILS \n"
              "3. REMOVE CUSTOMER DETAILS\n"
              "4. VIEW DETAILS OF SELECTED CUSTOMER \n"
              "5. VIEW ALL THE CUSTOMER DETAILS \n"
              "6. RETURN TO MAIN MENU")
        opt = prompt_int("Enter your choice: ", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")

        if opt == 1:
            print("....................ENTER CUSTOMER DETAILS....................")
            cid = str(prompt_int("Enter Customer ID: ", minimum=1))
            if record_exists(cursor, "Customer", "Cid", cid):
                print("..........THAT CUSTOMER ID ALREADY EXISTS..........")
                continue
            cname = prompt_text("Enter Customer Name: ")
            address = prompt_text("Enter Customer Address: ")
            mobile = prompt_mobile()
            id_type = prompt_text("Enter the type of ID: ")
            id_no = prompt_text("Enter Customer id number: ")
            cursor.execute(
                "INSERT INTO Customer (Cid, Cname, Address, Mobile, Id_type, IdNo) VALUES (?, ?, ?, ?, ?, ?)",
                (cid, cname, address, mobile, id_type, id_no),
            )
            conn.commit()
            print("....................CUSTOMER DETAILS ADDED SUCCESSFULLY....................")

        elif opt == 2:
            print(".....................UPDATE CUSTOMER DETAILS......................")
            cid = str(prompt_int("enter Customer ID whose details you want to change: "))
            if not record_exists(cursor, "Customer", "Cid", cid):
                print("..........CUSTOMER NOT FOUND..........")
                continue
            print("choose what  you want to  update")
            print("1. UPDATE CUSTOMER NAME \n"
                  "2. UPDATE CUSTOMER ADDRESS \n"
                  "3. UPDATE CUSTOMER MOBILE \n"
                  "4. UPDATE CUSTOMER ID TYPE\n"
                  "5. UPDATE CUSTOMER IDNo\n"
                  "6. EXIT")
            op = prompt_int("ENTER YOUR CHOICE (1/2/3/4/5/6): ", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")
            if op == 1:
                cname = prompt_text("Enter Customer Name: ")
                cursor.execute("UPDATE Customer SET Cname = ? WHERE Cid = ?", (cname, cid))
                cursor.execute("UPDATE book_room SET Cname = ? WHERE Cid = ?", (cname, cid))  # keep bookings in sync
            elif op == 2:
                address = prompt_text("Enter new customer address: ")
                cursor.execute("UPDATE Customer SET Address = ? WHERE Cid = ?", (address, cid))
            elif op == 3:
                mobile = prompt_mobile("Enter customer mobile No (10 digits): ")
                cursor.execute("UPDATE Customer SET Mobile = ? WHERE Cid = ?", (mobile, cid))
            elif op == 4:
                id_type = prompt_text("Enter Customer ID type: ")
                cursor.execute("UPDATE Customer SET Id_type = ? WHERE Cid = ?", (id_type, cid))
            elif op == 5:
                id_no = prompt_text("Enter customer id no: ")
                cursor.execute("UPDATE Customer SET IdNo = ? WHERE Cid = ?", (id_no, cid))
            else:
                continue
            conn.commit()
            print("....................CUSTOMER DETAILS UPDATED SUCCESSFULLY.....................")

        elif opt == 3:
            cid = str(prompt_int("Enter Customer's ID whose details need to be removed: ",
                                 "................Error.....ONLY INTEGERS ARE ALLOWED..................."))
            try:
                cursor.execute("DELETE FROM Customer WHERE Cid = ?", (cid,))
                conn.commit()
            except sqlite3.IntegrityError:
                print("..........CANNOT REMOVE: THIS CUSTOMER HAS BOOKINGS. REMOVE THOSE FIRST..........")
                continue
            print("Record Removed Successfully" if cursor.rowcount else "..........CUSTOMER NOT FOUND..........")

        elif opt == 4:
            cid = input("Enter Customer ID whose details you want to view: ")
            cursor.execute("SELECT * FROM Customer WHERE Cid = ?", (cid,))
            print_table(cursor.fetchall(), headers)

        elif opt == 5:
            cursor.execute("SELECT * FROM Customer")
            print_table(cursor.fetchall(), headers)

        elif opt == 6:
            break


def booking_menu(conn, cursor):
    headers = ["Bid", "Rno", "Cid", "Cname", "RoomType", "No_of_days", "Date_of_booking"]
    while True:
        print("................SUB-MENU.................")
        print("\n1. ADD BOOKING DETAILS \n"
              "2. UPDATE BOOKING DETAILS \n"
              "3. REMOVE BOOKING DETAILS \n"
              "4. VIEW SELECTED BOOKING DETAILS \n"
              "5. VIEW ALL THE BOOKING DETAILS \n"
              "6. RETURN TO MAIN MENU \n")
        opt = prompt_int("Enter your choice:", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")

        if opt == 1:
            print("..................ENTER BOOKING DETAILS....................")
            cursor.execute("SELECT MAX(Bid) FROM book_room")
            next_bid = (cursor.fetchone()[0] or 0) + 1
            print("Booking Id: ", next_bid)

            room_no = prompt_text("Enter Room Number:")
            cid = input("Enter Customer ID: ")
            cursor.execute("SELECT Cname FROM Customer WHERE Cid = ?", (cid,))
            customer_record = cursor.fetchone()
            if not customer_record:
                print("Customer not found!")
                continue
            cname = customer_record[0]

            room_type = prompt_room_type()
            no_of_days = prompt_int("Enter number of days of Booking: ",
                                    "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............", minimum=1)
            booking_date = prompt_date()

            if not room_is_available(cursor, room_no, booking_date, no_of_days):
                print(f"..........ROOM {room_no} IS ALREADY BOOKED FOR THOSE DATES.....TRY ANOTHER ROOM OR DATE..........")
                continue

            cursor.execute(
                "INSERT INTO book_room (Bid, Rno, Cid, Cname, RoomType, No_of_days, Date_of_booking) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (next_bid, room_no, cid, cname, room_type, no_of_days, booking_date),
            )
            conn.commit()
            print("....................ROOM DETAILS ADDED SUCCESSFULLY....................")
            print(f"Room charges: Rs {no_of_days * ROOM_RATES[room_type]}")

        elif opt == 2:
            print("................UPDATE BOOKING DETAILS................")
            bid = prompt_int("Enter booking id whose details you want to change:",
                             "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")
            cursor.execute("SELECT Rno, No_of_days, Date_of_booking FROM book_room WHERE Bid = ?", (bid,))
            booking = cursor.fetchone()
            if not booking:
                print("..........BOOKING NOT FOUND..........")
                continue
            if record_exists(cursor, "payments", "Bid", bid):
                print("..........CANNOT UPDATE: A BILL ALREADY EXISTS. REMOVE THE PAYMENT FIRST..........")
                continue
            room_no, no_of_days, booking_date = booking
            print("choose what you want to update")
            print("1. UPDATE ROOM TYPE\n"
                  "2. UPDATE NUMBER OF DAYS BOOKING\n"
                  "3. UPDATE DATE OF BOOKING\n"
                  "4. EXIT")
            op = prompt_int("Enter your choice 1/2/3/4:", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")
            if op == 1:
                room_type = prompt_room_type("Enter type of room you want: deluxe/standard/economical:")
                cursor.execute("UPDATE book_room SET RoomType = ? WHERE Bid = ?", (room_type, bid))
            elif op in (2, 3):
                if op == 2:
                    no_of_days = prompt_int("Enter number of days of booking: ",
                                            "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............", minimum=1)
                else:
                    booking_date = prompt_date()
                if not room_is_available(cursor, room_no, booking_date, no_of_days, ignore_bid=bid):
                    print("..........UPDATE REJECTED: THE ROOM IS NOT FREE FOR THOSE DATES..........")
                    continue
                cursor.execute("UPDATE book_room SET No_of_days = ?, Date_of_booking = ? WHERE Bid = ?",
                               (no_of_days, booking_date, bid))
            else:
                continue
            conn.commit()
            print("...................BOOKING DETAILS UPDATED SUCCESSFULLY......................")

        elif opt == 3:
            bid = prompt_int("enter booking ID whose details need to be removed: ",
                             "..............OOPS ONLY INTEGERS ALLOWED.................")
            try:
                cursor.execute("DELETE FROM book_room WHERE Bid = ?", (bid,))
                conn.commit()
            except sqlite3.IntegrityError:
                print("..........CANNOT CANCEL: A BILL ALREADY EXISTS. REMOVE THE PAYMENT FIRST..........")
                continue
            print("Record removed successfully" if cursor.rowcount else "..........BOOKING NOT FOUND..........")

        elif opt == 4:
            bid = input("Enter Booking id whose details you want to view: ")
            cursor.execute("SELECT * FROM book_room WHERE Bid = ?", (bid,))
            print_table(cursor.fetchall(), headers)

        elif opt == 5:
            cursor.execute("SELECT * FROM book_room")
            print_table(cursor.fetchall(), headers)

        elif opt == 6:
            break


def recalculate_bill(conn, cursor, bid, service_charge):
    cursor.execute("SELECT RoomType, No_of_days FROM book_room WHERE Bid = ?", (bid,))
    room_type, no_of_days = cursor.fetchone()
    total_bill = no_of_days * ROOM_RATES[room_type] + service_charge
    tax_applied = round(total_bill * TAX_RATE)
    cursor.execute(
        "UPDATE payments SET Service_Charge = ?, Total_Bill = ?, Tax_applied = ?, grand_total = ? WHERE Bid = ?",
        (service_charge, total_bill, tax_applied, total_bill + tax_applied, bid),
    )
    conn.commit()


def show_invoice(cursor, bid):
    cursor.execute(
        """SELECT b.Cname, b.Cid, b.Rno, b.RoomType, b.No_of_days, b.Date_of_booking,
                  date(b.Date_of_booking, '+' || b.No_of_days || ' days'),
                  p.Additional_Services, p.Service_Charge, p.Total_Bill, p.Tax_applied, p.grand_total,
                  p.Mode_of_payment
           FROM payments p JOIN book_room b ON p.Bid = b.Bid WHERE p.Bid = ?""",
        (bid,),
    )
    row = cursor.fetchone()
    if not row:
        print("..........PAYMENT NOT FOUND..........")
        return
    cname, cid, rno, room_type, days, start, end, services, service_charge, total, tax, grand, mode = row
    print("\n" + "=" * 44 + "\n              HOTEL INVOICE\n" + "=" * 44)
    print(f"Booking ID   : {bid}")
    print(f"Guest        : {cname} ({cid})")
    print(f"Room         : {rno} ({room_type.title()})")
    print(f"Stay         : {start} to {end} ({days} nights)")
    print("-" * 44)
    print(f"Room charges : Rs {total - service_charge}")
    print(f"Services     : Rs {service_charge} ({services})")
    print(f"Tax (12%)    : Rs {tax}")
    print(f"GRAND TOTAL  : Rs {grand}")
    print(f"Paid via     : {mode}")
    print("=" * 44)


def payment_menu(conn, cursor):
    headers = ["Bid", "Additional_Services", "Service_Charge", "Mode_of_payment", "Total_Bill", "Tax_applied", "grand_total"]
    while True:
        print("................SUB-MENU.................")
        print("\n1.GENERATE BILL FOR A BOOKING\n"
              "2. UPDATE PAYMENT DETAILS\n"
              "3. REMOVE PAYMENT DETAILS\n"
              "4. PRINT INVOICE\n"
              "5. VIEW ALL PAYMENT DETAILS\n"
              "6. RETURN TO MAIN MENU")
        opt = prompt_int("Enter your choice: ", "..............OOPS ONLY INTEGERS ALLOWED.................")

        if opt == 1:
            print(".......................ENTER PAYMENT DETAILS....................")
            bid = prompt_int("enter booking ID: ", "..............OOPS ONLY INTEGERS ALLOWED.................", minimum=1)
            if not record_exists(cursor, "book_room", "Bid", bid):
                print("..........BOOKING NOT FOUND..........")
                continue
            if record_exists(cursor, "payments", "Bid", bid):
                print("..........A BILL ALREADY EXISTS FOR THIS BOOKING.....USE UPDATE INSTEAD..........")
                continue
            additional_services = prompt_text("enter additional services taken (or None): ")
            service_charge = prompt_int("enter service charge (0 if none): ",
                                        "..............OOPS ONLY INTEGERS ALLOWED.................", minimum=0)
            mode_of_payment = prompt_text("Enter mode of payment:")
            cursor.execute(
                "INSERT INTO payments (Bid, Additional_Services, Service_Charge, Mode_of_payment, Total_Bill, Tax_applied, grand_total) "
                "VALUES (?, ?, 0, ?, 0, 0, 0)",
                (bid, additional_services, mode_of_payment),
            )
            recalculate_bill(conn, cursor, bid, service_charge)
            print("......................BILL GENERATED AUTOMATICALLY..................")
            show_invoice(cursor, bid)

        elif opt == 2:
            bid = prompt_int("enter booking id: ", "..............OOPS ONLY INTEGERS ALLOWED.................")
            if not record_exists(cursor, "payments", "Bid", bid):
                print("Payment record not found!")
                continue
            print("choose what you want to update")
            print("1. UPDATE ADDITIONAL SERVICE TAKEN\n"
                  "2. UPDATE MODE OF PAYMENT\n"
                  "3. UPDATE SERVICE CHARGE\n"
                  "4. EXIT")
            op = prompt_int("ENTER YOUR CHOICE 1/2/3/4:", "..............OOPS ONLY INTEGERS ARE ALLOWED.................")

            if op == 1:
                additional_services = prompt_text("enter additional service taken: ")
                cursor.execute("UPDATE payments SET Additional_Services = ? WHERE Bid = ?",
                               (additional_services, bid))
            elif op == 2:
                mode_of_payment = prompt_text("enter mode of payment: ")
                cursor.execute("UPDATE payments SET Mode_of_payment = ? WHERE Bid = ?",
                               (mode_of_payment, bid))
            elif op == 3:
                service_charge = prompt_int("Enter new service charge: ",
                                            "..............OOPS ONLY INTEGERS ARE ALLOWED.................", minimum=0)
                recalculate_bill(conn, cursor, bid, service_charge)  # total, tax and grand total update automatically
            else:
                continue

            conn.commit()
            print("Record updated successfully.")

        elif opt == 3:
            bid = prompt_int("Enter Booking ID: ", "..............OOPS ONLY INTEGERS ARE ALLOWED.................")
            cursor.execute("DELETE FROM payments WHERE Bid = ?", (bid,))
            conn.commit()
            print("Record removed successfully" if cursor.rowcount else "..........PAYMENT NOT FOUND..........")

        elif opt == 4:
            bid = prompt_int("Enter Booking ID whose invoice you want to print: ",
                             "..............OOPS ONLY INTEGERS ARE ALLOWED.................")
            show_invoice(cursor, bid)

        elif opt == 5:
            cursor.execute("SELECT * FROM payments")
            print_table(cursor.fetchall(), headers)

        elif opt == 6:
            break


def report_menu(conn, cursor):
    while True:
        print("................REPORTS.................")
        print("\n1. ROOMS OCCUPIED TODAY \n"
              "2. REVENUE SUMMARY \n"
              "3. BOOKINGS OF A CUSTOMER \n"
              "4. RETURN TO MAIN MENU")
        opt = prompt_int("Enter your choice: ", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")

        if opt == 1:
            cursor.execute(
                """SELECT Rno, RoomType, Cname, date(Date_of_booking, '+' || No_of_days || ' days')
                   FROM book_room
                   WHERE date('now', 'localtime') >= Date_of_booking
                     AND date('now', 'localtime') < date(Date_of_booking, '+' || No_of_days || ' days')"""
            )
            print_table(cursor.fetchall(), ["Rno", "RoomType", "Guest", "Check-out"])

        elif opt == 2:
            cursor.execute("SELECT COUNT(*), COALESCE(SUM(grand_total), 0), COALESCE(SUM(Tax_applied), 0) FROM payments")
            count, total, tax = cursor.fetchone()
            print(f"Bills generated : {count}")
            print(f"Total revenue   : Rs {total} (including Rs {tax} tax)")
            cursor.execute(
                """SELECT b.RoomType, COUNT(*), SUM(p.grand_total)
                   FROM payments p JOIN book_room b ON p.Bid = b.Bid GROUP BY b.RoomType"""
            )
            print_table(cursor.fetchall(), ["RoomType", "Bills", "Revenue"])

        elif opt == 3:
            cid = input("Enter Customer ID: ")
            cursor.execute(
                "SELECT Bid, Rno, RoomType, No_of_days, Date_of_booking FROM book_room WHERE Cid = ?", (cid,)
            )
            print_table(cursor.fetchall(), ["Bid", "Rno", "RoomType", "No_of_days", "Date_of_booking"])

        elif opt == 4:
            break


def main():
    conn, cursor = init_db()
    try:
        print("|.........................................................................|")
        print("|...................WELCOME TO HOTEL MANAGEMENT PORTAL....................|")
        print("|.........................................................................|")

        role = login()
        if role is None:
            print("..........TOO MANY FAILED ATTEMPTS.....EXITING..........")
            return

        while True:
            print("..........MENU............")
            print("\n1. EMPLOYEE DETAILS \n"
                  "2. CUSTOMER DETAILS \n"
                  "3. BOOKING DETAILS\n"
                  "4. PAYMENT DETAILS \n"
                  "5. REPORTS \n"
                  "6. EXIT")
            ch = prompt_int("Enter your choice: ", "..............ERROR.....ONLY INTEGERS ARE ALLOWED...............")

            if ch == 1:
                if role == "admin":
                    employee_menu(conn, cursor)
                else:
                    print("..........ACCESS DENIED.....ONLY ADMIN CAN VIEW EMPLOYEE DETAILS..........")
            elif ch == 2:
                customer_menu(conn, cursor)
            elif ch == 3:
                booking_menu(conn, cursor)
            elif ch == 4:
                payment_menu(conn, cursor)
            elif ch == 5:
                report_menu(conn, cursor)
            elif ch == 6:
                break
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    main()
