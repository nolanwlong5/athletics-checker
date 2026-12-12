"""
Every query the website runs lives in this file.

All user input goes into queries as ? parameters, never pasted into
the SQL string. The tables are built by rebuild.py from migrations/.
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from rebuild import DB_PATH, apply_pending, rebuild

ROLES = ["Student", "Faculty", "Guest"]

# Codespaces run on UTC time, so we make Eastern timestamps ourselves
# instead of trusting SQLite's clock.
LOCAL_TZ = ZoneInfo("America/New_York")


def now_local():
    return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S")


def today_local():
    return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")   # SQLite needs this every time
    return conn


def init_db():
    """Builds project.db with rebuild.py if it doesn't exist yet.

    If it does exist, runs any new migrations (like the rentals tables)
    without erasing what's already saved.
    """
    if not DB_PATH.exists():
        rebuild(verbose=False)
    else:
        apply_pending(verbose=False)


def normalize_id(raw_id):
    """' 024817 ' -> '24817'. Returns None if it isn't all digits.

    Leading zeros are dropped so '024817' and '24817' can't become two
    different people.
    """
    raw_id = (raw_id or "").strip()
    if not raw_id.isdigit() or len(raw_id) > 9 or int(raw_id) == 0:
        return None
    return str(int(raw_id))


def _blank_if_missing(series):
    return series.apply(lambda v: "—" if pd.isna(v) else str(int(v)))


def _format_time(series, fmt):
    return pd.to_datetime(series, errors="coerce").dt.strftime(fmt).fillna("—")


# ---------------------------------------------------------------
# Roster page
# ---------------------------------------------------------------
def get_overview():
    """(total people, currently inside, missing waivers)"""
    with closing(get_connection()) as conn:
        return conn.execute("""
            SELECT
                COUNT(*),
                COALESCE(SUM(inside_now), 0),
                COALESCE(SUM(waiver_status = 'Missing'), 0)
            FROM person_summary;
        """).fetchone()


def get_people_table(search="", role="All"):
    """Roster from the person_summary view, filtered by name/ID and role."""
    pattern = f"%{search.strip()}%"
    query = """
        SELECT
            name           AS "Name",
            person_id      AS "ID Number",
            role           AS "Role",
            waiver_status  AS "Waiver Status",
            CASE WHEN inside_now > 0 THEN 'Inside' ELSE 'Checked Out' END
                           AS "Attendance",
            total_visits   AS "Total Visits",
            last_visit     AS "Last Visit"
        FROM person_summary
        WHERE (name LIKE ? OR person_id LIKE ?)
    """
    params = [pattern, pattern]

    if role != "All":
        query += " AND role = ?"
        params.append(role)

    query += " ORDER BY name;"

    with closing(get_connection()) as conn:
        df = pd.read_sql_query(query, conn, params=params)

    df["Last Visit"] = _format_time(df["Last Visit"], "%b %d, %Y")
    return df


def add_person(person_id, name, role, waiver):
    """Returns True if added, False if the ID already exists."""
    try:
        with closing(get_connection()) as conn:
            conn.execute(
                "INSERT INTO people (person_id, name, role) VALUES (?, ?, ?);",
                (person_id, name, role)
            )
            if waiver:
                conn.execute(
                    "INSERT INTO waivers (person_id, signed_date) VALUES (?, ?);",
                    (person_id, today_local())
                )
            conn.commit()   # person and waiver are saved together
        return True
    except sqlite3.IntegrityError:
        return False


def get_person(person_id):
    """One person (with waiver status and visit totals) as a dict, or None."""
    with closing(get_connection()) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM person_summary WHERE person_id = ?;",
            (person_id,)
        ).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------
# Check-in page
# ---------------------------------------------------------------
def check_in_person(person_id):
    """Returns (success, message)."""
    person = get_person(person_id)
    if person is None:
        return False, "No one with that ID. Add them on the roster page first."
    if person["waiver_status"] == "Missing":
        return False, f"{person['name']} hasn't signed a waiver yet."
    if person["inside_now"]:
        return False, f"{person['name']} is already checked in."

    with closing(get_connection()) as conn:
        conn.execute(
            "INSERT INTO visits (person_id, check_in_time) VALUES (?, ?);",
            (person_id, now_local())
        )
        conn.commit()
    return True, f"{person['name']} is checked in."


def check_out_person(person_id):
    """Returns (success, message)."""
    with closing(get_connection()) as conn:
        cur = conn.execute(
            """
            UPDATE visits
            SET check_out_time = ?
            WHERE person_id = ? AND check_out_time IS NULL;
            """,
            (now_local(), person_id)
        )
        conn.commit()

    if cur.rowcount == 0:
        return False, "That person isn't checked in."
    person = get_person(person_id)
    return True, f"{person['name']} is checked out."


# ---------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------
def get_dashboard_stats():
    """(inside now, visits today, completed waivers, missing waivers)"""
    with closing(get_connection()) as conn:
        inside = conn.execute(
            "SELECT COUNT(*) FROM current_occupancy;"
        ).fetchone()[0]

        visits_today = conn.execute(
            "SELECT COUNT(*) FROM visits WHERE date(check_in_time) = ?;",
            (today_local(),)
        ).fetchone()[0]

        completed, missing = conn.execute("""
            SELECT
                COALESCE(SUM(waiver_status = 'Signed'), 0),
                COALESCE(SUM(waiver_status = 'Missing'), 0)
            FROM person_summary;
        """).fetchone()

    return inside, visits_today, completed, missing


def get_people_inside():
    """Who's in the gym now (current_occupancy view: 3 tables, LEFT JOIN)."""
    with closing(get_connection()) as conn:
        df = pd.read_sql_query("""
            SELECT
                name           AS "Name",
                person_id      AS "ID Number",
                role           AS "Role",
                check_in_time  AS "Check-In Time",
                waiver_status  AS "Waiver"
            FROM current_occupancy
            ORDER BY check_in_time;
        """, conn)

    df["Check-In Time"] = _format_time(df["Check-In Time"], "%I:%M %p").str.lstrip("0")
    return df


def get_role_breakdown():
    """Visits and waivers for each role (CTE + GROUP BY + LEFT JOIN)."""
    with closing(get_connection()) as conn:
        return pd.read_sql_query("""
            WITH role_people AS (
                SELECT
                    p.role,
                    COUNT(*)                              AS people,
                    SUM(CASE WHEN w.waiver_id IS NOT NULL
                             THEN 1 ELSE 0 END)           AS signed
                FROM people p
                LEFT JOIN waivers w ON w.person_id = p.person_id
                GROUP BY p.role
            ),
            role_visits AS (
                SELECT p.role, COUNT(v.visit_id) AS visits
                FROM people p
                LEFT JOIN visits v ON v.person_id = p.person_id
                GROUP BY p.role
            )
            SELECT
                rp.role                                   AS "Role",
                rp.people                                 AS "People",
                rv.visits                                 AS "Visits",
                rp.signed                                 AS "Waivers Signed",
                rp.people - rp.signed                     AS "Waivers Missing",
                CAST(ROUND(100.0 * rp.signed / rp.people) AS INTEGER) || '%'
                                                          AS "% Signed"
            FROM role_people rp
            JOIN role_visits rv ON rv.role = rp.role
            ORDER BY rp.people DESC;
        """, conn)


# ---------------------------------------------------------------
# Attendance history page
# ---------------------------------------------------------------
def get_visit_counts():
    """(total visits, still inside, no check-out recorded)"""
    with closing(get_connection()) as conn:
        return conn.execute("""
            SELECT
                COUNT(*),
                COALESCE(SUM(check_out_time IS NULL), 0),
                COALESCE(SUM(auto_closed), 0)
            FROM visits;
        """).fetchone()


def get_visit_history(role="All", status="All", search=""):
    """Visit records, newest first, with optional filters."""
    query = """
        SELECT
            p.name            AS "Name",
            p.person_id       AS "ID Number",
            p.role            AS "Role",
            v.check_in_time   AS "Check In",
            CASE WHEN v.auto_closed = 0 THEN v.check_out_time END
                              AS "Check Out",
            CASE WHEN v.auto_closed = 0 THEN
                CAST(ROUND((julianday(v.check_out_time)
                            - julianday(v.check_in_time)) * 24 * 60) AS INTEGER)
            END               AS "Minutes",
            CASE WHEN v.auto_closed = 1 THEN 'No check-out recorded' ELSE '' END
                              AS "Note"
        FROM visits v
        JOIN people p ON p.person_id = v.person_id
        WHERE (p.name LIKE ? OR p.person_id LIKE ?)
    """
    pattern = f"%{search.strip()}%"
    params = [pattern, pattern]

    if role != "All":
        query += " AND p.role = ?"
        params.append(role)

    if status == "Still Inside":
        query += " AND v.check_out_time IS NULL"
    elif status == "Checked Out":
        query += " AND v.check_out_time IS NOT NULL"

    query += " ORDER BY v.check_in_time DESC;"

    with closing(get_connection()) as conn:
        df = pd.read_sql_query(query, conn, params=params)

    df["Check In"] = _format_time(df["Check In"], "%b %d, %Y - %I:%M %p")
    df["Check Out"] = _format_time(df["Check Out"], "%I:%M %p")
    df["Minutes"] = _blank_if_missing(df["Minutes"])
    return df


# ---------------------------------------------------------------
# Waivers page
# ---------------------------------------------------------------
def get_missing_waivers():
    """People with NO row in waivers (anti join: LEFT JOIN ... IS NULL)."""
    with closing(get_connection()) as conn:
        return pd.read_sql_query("""
            SELECT
                p.name       AS "Name",
                p.person_id  AS "ID Number",
                p.role       AS "Role"
            FROM people p
            LEFT JOIN waivers w ON w.person_id = p.person_id
            WHERE w.person_id IS NULL
            ORDER BY p.name;
        """, conn)


def get_waiver_list(search=""):
    """Everyone and their waiver status."""
    pattern = f"%{search.strip()}%"
    with closing(get_connection()) as conn:
        df = pd.read_sql_query("""
            SELECT
                name           AS "Name",
                person_id      AS "ID Number",
                role           AS "Role",
                waiver_status  AS "Waiver Status",
                signed_date    AS "Signed On"
            FROM person_summary
            WHERE name LIKE ? OR person_id LIKE ?
            ORDER BY waiver_status DESC, name;
        """, conn, params=(pattern, pattern))

    df["Signed On"] = _format_time(df["Signed On"], "%b %d, %Y")
    # Waivers from the old sign-in sheet have no date
    df.loc[(df["Waiver Status"] == "Signed") & (df["Signed On"] == "—"),
           "Signed On"] = "On file (no date on old sheet)"
    return df


def sign_waiver(person_id):
    """Returns True if saved, False if they already had one."""
    try:
        with closing(get_connection()) as conn:
            conn.execute(
                "INSERT INTO waivers (person_id, signed_date) VALUES (?, ?);",
                (person_id, today_local())
            )
            conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False


# ---------------------------------------------------------------
# Equipment rentals page
# ---------------------------------------------------------------
def get_equipment_overview():
    """(total equipment, available, checked out, active rentals)"""
    with closing(get_connection()) as conn:
        total, available = conn.execute("""
            SELECT COALESCE(SUM(quantity), 0), COALESCE(SUM(available), 0)
            FROM equipment_status;
        """).fetchone()
        active = conn.execute(
            "SELECT COUNT(*) FROM rentals WHERE return_time IS NULL;"
        ).fetchone()[0]
    return total, available, total - available, active


def get_equipment_inventory():
    """Every item with how many are available (equipment_status view)."""
    with closing(get_connection()) as conn:
        return pd.read_sql_query("""
            SELECT
                equipment_id  AS "ID",
                name          AS "Equipment",
                category      AS "Category",
                quantity      AS "Quantity",
                available     AS "Available"
            FROM equipment_status
            ORDER BY equipment_id;
        """, conn)


def rent_equipment(person_id, equipment_id, quantity):
    """Returns (success, message)."""
    person = get_person(person_id)
    if person is None:
        return False, "No one with that ID. Add them on the roster page first."

    with closing(get_connection()) as conn:
        # BEGIN IMMEDIATE locks the database so two people can't grab
        # the last item at the same moment.
        conn.execute("BEGIN IMMEDIATE;")
        row = conn.execute(
            "SELECT name, available FROM equipment_status WHERE equipment_id = ?;",
            (equipment_id,)
        ).fetchone()

        if row is None:
            conn.rollback()
            return False, "That equipment doesn't exist."

        item_name, available = row
        if quantity > available:
            conn.rollback()
            return False, f"Only {available} {item_name} available."

        conn.execute(
            """
            INSERT INTO rentals (person_id, equipment_id, quantity, checkout_time)
            VALUES (?, ?, ?, ?);
            """,
            (person_id, equipment_id, quantity, now_local())
        )
        conn.commit()

    return True, f"{person['name']} checked out {quantity} × {item_name}."


def get_active_rentals():
    """Rentals not returned yet, oldest first (rentals JOIN people + equipment)."""
    with closing(get_connection()) as conn:
        df = pd.read_sql_query("""
            SELECT
                r.rental_id      AS "Rental ID",
                p.name           AS "Borrower",
                p.person_id      AS "Borrower ID",
                e.name           AS "Equipment",
                r.quantity       AS "Quantity",
                r.checkout_time  AS "Checkout Time"
            FROM rentals r
            JOIN people p    ON p.person_id = r.person_id
            JOIN equipment e ON e.equipment_id = r.equipment_id
            WHERE r.return_time IS NULL
            ORDER BY r.checkout_time;
        """, conn)

    df["Checkout Time"] = _format_time(df["Checkout Time"], "%b %d, %Y - %I:%M %p")
    return df


def return_rental(rental_id):
    """Returns (success, message)."""
    with closing(get_connection()) as conn:
        cur = conn.execute(
            """
            UPDATE rentals
            SET return_time = ?
            WHERE rental_id = ? AND return_time IS NULL;
            """,
            (now_local(), rental_id)
        )
        conn.commit()

    if cur.rowcount == 0:
        return False, "That rental was already returned."
    return True, "Equipment returned successfully!"


# ---------------------------------------------------------------
# Dataset page: show the tables for the showcase
# ---------------------------------------------------------------
TABLES = ["people", "waivers", "visits", "equipment", "rentals", "raw_checkins"]


def get_table(table_name):
    """Whole table. The name must be in TABLES (table names can't be ? params)."""
    if table_name not in TABLES:
        raise ValueError("Unknown table")
    with closing(get_connection()) as conn:
        return pd.read_sql_query(f'SELECT * FROM "{table_name}";', conn)


def get_row_counts():
    with closing(get_connection()) as conn:
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}";').fetchone()[0]
                for t in TABLES}
