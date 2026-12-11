import os
import re
import csv
import io
import sqlite3
import smtplib
import shutil
from datetime import datetime, date
from email.message import EmailMessage
from functools import wraps
from pathlib import Path
from uuid import uuid4

from fpdf import FPDF

from flask import (
    Flask,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
STRANDS = [
    "STEM",
    "HUMMS",
    "GAS",
    "TVL",
    "ABM",
]
SENIOR_HIGH_YEARS = ("Grade 11", "Grade 12")
YEAR_LEVELS = [
    "Grade 1",
    "Grade 2",
    "Grade 3",
    "Grade 4",
    "Grade 5",
    "Grade 6",
    "Grade 7",
    "Grade 8",
    "Grade 9",
    "Grade 10",
    "Grade 11",
    "Grade 12",
]

SCHOOL = {
    "name": "Arandia College",
    "short_name": "Arandia",
    "tagline": (
        "A private educational institution committed to quality values-oriented, "
        "and technology-driven education for a progressive future."
    ),
    "address": "Lot 1 Blk 1 Balarao St Airport Village",
    "academic_year": "2026 - 2027",
    "semester": "1st Semester",
    "founded": "1999",
    "email": "registrar@arandia.edu.ph",
    "phone": "(02) 8822 4710",
}


def create_app():
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "arandia-portal-dev-key"),
        DATABASE=os.environ.get("PORTAL_DB", str(BASE_DIR / "data" / "portal.db")),
    )

    def get_db():
        if "db" not in g:
            Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
        return g.db

    def query_db(sql, args=(), one=False):
        rows = get_db().execute(sql, args).fetchall()
        return (rows[0] if rows else None) if one else rows

    def get_school_settings():
        settings = dict(SCHOOL)
        for row in query_db("SELECT key, value FROM settings"):
            if row["key"] in settings:
                settings[row["key"]] = row["value"]
        return settings

    def init_db():
        db = get_db()
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                student_id TEXT NOT NULL UNIQUE,
                lrn TEXT NOT NULL DEFAULT '',
                photo TEXT NOT NULL DEFAULT '',
                program TEXT NOT NULL,
                year_level TEXT NOT NULL,
                section TEXT NOT NULL,
                contact_number TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Active',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS statements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending',
                FOREIGN KEY (user_id) REFERENCES users (id)
            );

            CREATE TABLE IF NOT EXISTS cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                case_no TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                FOREIGN KEY (user_id) REFERENCES users (id)
            );

            CREATE TABLE IF NOT EXISTS staff (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                faculty_id TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL,
                position TEXT NOT NULL DEFAULT 'Faculty Staff',
                department TEXT NOT NULL DEFAULT '',
                contact_number TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                photo TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'Faculty',
                status TEXT NOT NULL DEFAULT 'Active',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_statements_user ON statements (user_id);
            CREATE INDEX IF NOT EXISTS idx_cases_user ON cases (user_id);
            """
        )

        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        if "lrn" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN lrn TEXT NOT NULL DEFAULT ''")

        db.execute("UPDATE users SET program = 'HUMMS' WHERE program = 'HUMSS'")
        db.execute("UPDATE users SET program = 'TVL' WHERE program LIKE 'TVL %'")

        staff_columns = {row["name"] for row in db.execute("PRAGMA table_info(staff)")}
        if "email" in staff_columns:
            db.execute("DELETE FROM staff WHERE email = ?", ("admin@arandia.edu.ph",))

        if "faculty_id" not in staff_columns:
            db.executescript(
                """
                ALTER TABLE staff RENAME TO staff_old;
                CREATE TABLE staff (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    full_name TEXT NOT NULL,
                    faculty_id TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    position TEXT NOT NULL DEFAULT 'Faculty Staff',
                    department TEXT NOT NULL DEFAULT '',
                    contact_number TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL DEFAULT '',
                    photo TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'Faculty',
                    status TEXT NOT NULL DEFAULT 'Active',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            db.execute(
                """
                INSERT INTO staff
                    (full_name, faculty_id, password_hash, position, department,
                     contact_number, address, status, created_at)
                SELECT full_name, 'FAC-' || printf('%04d', id), password_hash,
                       position, department, '', '', status, created_at
                FROM staff_old
                """
            )
            db.execute("DROP TABLE staff_old")

        staff_columns = {row["name"] for row in db.execute("PRAGMA table_info(staff)")}
        if "photo" not in staff_columns:
            db.execute("ALTER TABLE staff ADD COLUMN photo TEXT NOT NULL DEFAULT ''")
        if "role" not in staff_columns:
            db.execute("ALTER TABLE staff ADD COLUMN role TEXT NOT NULL DEFAULT 'Faculty'")

        if "photo" not in {row["name"] for row in db.execute("PRAGMA table_info(users)")}:
            db.execute("ALTER TABLE users ADD COLUMN photo TEXT NOT NULL DEFAULT ''")

        db.execute("UPDATE staff SET role = 'Super Admin' WHERE role = 'Principal'")
        if db.execute(
            "SELECT id FROM staff WHERE faculty_id = 'SUPER-ADMIN' COLLATE NOCASE"
        ).fetchone() is None:
            db.execute(
                """INSERT INTO staff (full_name, faculty_id, password_hash, position, department,
                   contact_number, address, photo, role, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                ("Principal", "SUPER-ADMIN", generate_password_hash("SuperAdmin123"),
                 "Principal", "Administration", "", "", "", "Super Admin", "Active"),
            )

        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_staff_faculty_id ON staff (faculty_id)"
        )

        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS grades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                subject TEXT NOT NULL,
                grade REAL NOT NULL,
                term TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users (id)
            );
            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Present',
                FOREIGN KEY (user_id) REFERENCES users (id)
            );
            CREATE TABLE IF NOT EXISTS tuition (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'Unpaid',
                date TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users (id)
            );
            CREATE TABLE IF NOT EXISTS allowed_faculty_ids (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                faculty_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS allowed_lrns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lrn TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        demo = db.execute(
            "SELECT id FROM users WHERE email = ?", ("angelo@arandia.edu.ph",)
        ).fetchone()
        if demo:
            db.execute("DELETE FROM statements WHERE user_id = ?", (demo["id"],))
            db.execute("DELETE FROM cases WHERE user_id = ?", (demo["id"],))
            db.execute("DELETE FROM users WHERE id = ?", (demo["id"],))

        for key, value in SCHOOL.items():
            db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

        db.execute(
            "UPDATE settings SET value = ? WHERE key = 'address' AND value = ?",
            (SCHOOL["address"], "123 Education St., Manila, Philippines"),
        )
        db.execute(
            "UPDATE settings SET value = ? WHERE key = 'phone' AND value = ?",
            (SCHOOL["phone"], "(02) 8123 4567"),
        )

        db.commit()

    def close_db(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    app.teardown_appcontext(close_db)

    UPLOAD_DIR = BASE_DIR / "static" / "uploads"

    def save_photo(file_storage):
        if file_storage is None or not file_storage.filename:
            return None
        ext = file_storage.filename.rsplit(".", 1)[-1].lower()
        if ext not in ("jpg", "jpeg", "png"):
            raise ValueError("Use a JPG or PNG picture.")
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{uuid4().hex}.{ext}"
        file_storage.save(UPLOAD_DIR / name)
        return name

    @app.before_request
    def load_logged_in_user():
        g.user = None
        g.staff = None

        user_id = session.get("user_id")
        if user_id is not None:
            row = query_db("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
            if row is None or row["status"] != "Active":
                session.pop("user_id", None)
            else:
                g.user = dict(row)
                g.user["initials"] = "".join(
                    part[0] for part in g.user["full_name"].split()[:2]
                ).upper()

        staff_id = session.get("staff_id")
        if staff_id is not None:
            row = query_db("SELECT * FROM staff WHERE id = ?", (staff_id,), one=True)
            if row is None or row["status"] != "Active":
                session.pop("staff_id", None)
            else:
                g.staff = dict(row)
                g.staff["initials"] = "".join(
                    part[0] for part in g.staff["full_name"].split()[:2]
                ).upper()

    @app.context_processor
    def inject_globals():
        return {
            "school": get_school_settings(),
            "strands": STRANDS,
            "senior_high_years": SENIOR_HIGH_YEARS,
            "year_levels": YEAR_LEVELS,
            "current_year": datetime.now().year,
            "user": g.get("user"),
            "staff": g.get("staff"),
            "pending_staff": (
                query_db("SELECT COUNT(*) FROM staff WHERE status = 'Pending'", one=True)[0]
                if g.get("staff") and g.staff.get("role") == "Super Admin"
                else 0
            ),
        }

    @app.template_filter("peso")
    def peso(value):
        return f"₱{float(value or 0):,.2f}"

    @app.template_filter("status_class")
    def status_class(value):
        return str(value).lower().replace(" ", "-")

    @app.template_filter("strand")
    def strand_label(value):
        return value or "Not applicable"

    def login_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash("Please log in to open the student portal.", "info")
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.staff is None:
                flash("Please log in to open the admin station.", "info")
                return redirect(url_for("admin_login", next=request.path))
            return view(*args, **kwargs)

        return wrapped

    def principal_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.staff is None:
                flash("Please log in to open the admin station.", "info")
                return redirect(url_for("admin_login", next=request.path))
            if g.staff.get("role") != "Super Admin":
                flash("Only the super admin can do this.", "error")
                return redirect(url_for("admin_dashboard"))
            return view(*args, **kwargs)

        return wrapped

    def next_student_id():
        db = get_db()
        sequence = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM users").fetchone()[0]
        candidate = f"{datetime.now().year}-{sequence:05d}"
        while db.execute(
            "SELECT id FROM users WHERE student_id = ?", (candidate,)
        ).fetchone():
            sequence += 1
            candidate = f"{datetime.now().year}-{sequence:05d}"
        return candidate

    def next_case_number():
        sequence = get_db().execute("SELECT COALESCE(MAX(id), 0) + 1 FROM cases").fetchone()[0]
        return f"CASE-{datetime.now().year}-{sequence:04d}"

    def safe_next(target):
        return bool(target) and target.startswith("/") and not target.startswith("//")

    def get_balance(user_id):
        row = query_db(
            """
            SELECT
                COALESCE(SUM(CASE WHEN status = 'Paid' THEN amount ELSE 0 END), 0) AS paid,
                COALESCE(SUM(CASE WHEN status <> 'Paid' THEN amount ELSE 0 END), 0) AS outstanding,
                COUNT(*) AS count
            FROM statements
            WHERE user_id = ?
            """,
            (user_id,),
            one=True,
        )
        return row

    def get_notifications(user_id, outstanding):
        latest_case = query_db(
            "SELECT * FROM cases WHERE user_id = ? ORDER BY date DESC LIMIT 1",
            (user_id,),
            one=True,
        )
        notes = []
        if outstanding:
            notes.append(
                {
                    "title": "Account balance posted",
                    "body": f"Your current balance is {'₱{:,.2f}'.format(outstanding)}.",
                    "time": "Just now",
                }
            )
        if latest_case:
            notes.append(
                {
                    "title": "Case record updated",
                    "body": f"{latest_case['case_no']} is marked {latest_case['status'].lower()}.",
                    "time": latest_case["date"],
                }
            )
        return notes[:2]

    @app.route("/")
    def index():
        return render_template("landing.html")

    @app.route("/login", methods=("GET", "POST"))
    def login():
        if g.user:
            return redirect(url_for("dashboard"))

        next_url = request.values.get("next", "")

        if request.method == "POST":
            identifier = request.form.get("identifier", "").strip()
            password = request.form.get("password", "")
            user = query_db(
                """
                SELECT * FROM users
                WHERE email = ? COLLATE NOCASE OR student_id = ?
                """,
                (identifier, identifier),
                one=True,
            )

            if user is None or not check_password_hash(user["password_hash"], password):
                flash("The email, student ID or password is not correct.", "error")
            elif user["status"] != "Active":
                flash("This student account is inactive. Contact the registrar.", "error")
            else:
                session.clear()
                session["user_id"] = user["id"]
                flash(f"Welcome back, {user['full_name'].split()[0]}.", "success")
                if safe_next(next_url):
                    return redirect(next_url)
                return redirect(url_for("dashboard"))

        return render_template("login.html", next_url=next_url)

    @app.route("/register", methods=("GET", "POST"))
    def register():
        if g.user:
            return redirect(url_for("dashboard"))

        form = request.form if request.method == "POST" else {}

        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            lrn = request.form.get("lrn", "").strip()
            strand = request.form.get("strand", "").strip()
            year_level = request.form.get("year_level", "").strip()
            section = request.form.get("section", "").strip().upper()
            contact = request.form.get("contact_number", "").strip()
            address = request.form.get("address", "").strip()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            errors = []
            photo = None
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as error:
                errors.append(str(error))
            if len(full_name) < 3:
                errors.append("Enter your full name.")
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
                errors.append("Enter a valid email address.")
            if not re.match(r"^\d{12}$", lrn):
                errors.append("Enter your 12-digit LRN.")
            else:
                if not query_db("SELECT id FROM allowed_lrns WHERE lrn = ?", (lrn,), one=True):
                    errors.append("That LRN is not approved by the super admin.")
                if query_db("SELECT id FROM users WHERE lrn = ?", (lrn,), one=True):
                    errors.append("That LRN is already registered.")
            if year_level not in YEAR_LEVELS:
                errors.append("Choose your year level.")
            if year_level in SENIOR_HIGH_YEARS and strand not in STRANDS:
                errors.append("Choose a strand.")
            if not section:
                errors.append("Enter your section.")
            if len(password) < 8:
                errors.append("Use at least 8 characters for the password.")
            if password != confirm:
                errors.append("The two passwords do not match.")
            if query_db("SELECT id FROM users WHERE email = ? COLLATE NOCASE", (email,), one=True):
                errors.append("That email address is already registered.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                if year_level not in SENIOR_HIGH_YEARS:
                    strand = ""
                get_db().execute("BEGIN")
                try:
                    next_id = get_db().execute(
                        "SELECT COALESCE(MAX(id), 0) + 1 FROM users"
                    ).fetchone()[0]
                    student_id = f"{datetime.now().year}-{next_id:05d}"
                    cursor = get_db().execute(
                        """
                        INSERT INTO users
                            (full_name, email, password_hash, student_id, lrn, program,
                             year_level, section, contact_number, address, photo, status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Active')
                        """,
                        (
                            full_name,
                            email,
                            generate_password_hash(password),
                            student_id,
                            lrn,
                            strand,
                            year_level,
                            section,
                            contact,
                            address,
                            photo or "",
                        ),
                    )
                    get_db().commit()
                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    flash("Your student account is ready. Welcome to the portal.", "success")
                    return redirect(url_for("dashboard"))
                except sqlite3.IntegrityError:
                    get_db().rollback()
                    flash("That email address is already registered.", "error")

        return render_template("register.html", form=form)

    @app.route("/logout")
    def logout():
        session.clear()
        flash("You have logged out of the student portal.", "info")
        return redirect(url_for("login"))

    @app.route("/dashboard")
    @login_required
    def dashboard():
        user_id = g.user["id"]
        totals = get_balance(user_id)
        statements = query_db(
            "SELECT * FROM statements WHERE user_id = ? ORDER BY date DESC LIMIT 5",
            (user_id,),
        )
        cases = query_db(
            "SELECT * FROM cases WHERE user_id = ? ORDER BY date DESC LIMIT 4",
            (user_id,),
        )
        case_count = query_db(
            "SELECT COUNT(*) FROM cases WHERE user_id = ?", (user_id,), one=True
        )[0]
        notifications = get_notifications(user_id, totals["outstanding"])
        return render_template(
            "dashboard.html",
            statements=statements,
            cases=cases,
            balance=totals["outstanding"],
            case_count=case_count,
            notifications=notifications,
        )

    @app.route("/statement")
    @login_required
    def statement():
        user_id = g.user["id"]
        totals = get_balance(user_id)
        statements = query_db(
            "SELECT * FROM statements WHERE user_id = ? ORDER BY date DESC", (user_id,)
        )
        notifications = get_notifications(user_id, totals["outstanding"])
        return render_template(
            "statement.html",
            statements=statements,
            totals=totals,
            notifications=notifications,
        )

    @app.route("/cases")
    @login_required
    def cases():
        user_id = g.user["id"]
        cases = query_db(
            "SELECT * FROM cases WHERE user_id = ? ORDER BY date DESC", (user_id,)
        )
        totals = get_balance(user_id)
        notifications = get_notifications(user_id, totals["outstanding"])
        return render_template(
            "cases.html",
            cases=cases,
            case_count=len(cases),
            notifications=notifications,
        )

    @app.route("/school")
    @login_required
    def school_info():
        totals = get_balance(g.user["id"])
        notifications = get_notifications(g.user["id"], totals["outstanding"])
        return render_template("school.html", notifications=notifications)

    @app.route("/account", methods=("GET", "POST"))
    @login_required
    def account():
        if request.method == "POST":
            contact = request.form.get("contact_number", "").strip()
            address = request.form.get("address", "").strip()
            if not contact or not address:
                flash("Add both a contact number and an address.", "error")
            else:
                photo = None
                try:
                    photo = save_photo(request.files.get("photo"))
                except ValueError as error:
                    flash(str(error), "error")
                db = get_db()
                db.execute(
                    "UPDATE users SET contact_number = ?, address = ?, photo = ? WHERE id = ?",
                    (contact, address, photo or g.user["photo"], g.user["id"]),
                )
                db.commit()
                flash("Your details were updated.", "success")
                return redirect(url_for("account"))

        totals = get_balance(g.user["id"])
        notifications = get_notifications(g.user["id"], totals["outstanding"])
        return render_template("account.html", notifications=notifications)

    @app.route("/search")
    @login_required
    def search():
        q = request.args.get("q", "").strip()
        statements = []
        cases = []
        links = []

        if q:
            like = f"%{q}%"
            statements = query_db(
                """
                SELECT * FROM statements
                WHERE user_id = ?
                  AND (description LIKE ? OR date LIKE ? OR status LIKE ?)
                ORDER BY date DESC
                LIMIT 10
                """,
                (g.user["id"], like, like, like),
            )
            cases = query_db(
                """
                SELECT * FROM cases
                WHERE user_id = ?
                  AND (case_no LIKE ? OR description LIKE ? OR date LIKE ? OR status LIKE ?)
                ORDER BY date DESC
                LIMIT 10
                """,
                (g.user["id"], like, like, like, like),
            )
            for label, endpoint in (
                ("School Information", "school_info"),
                ("Account Information", "account"),
                ("Account Statement", "statement"),
                ("Cases", "cases"),
            ):
                if q.lower() in label.lower():
                    links.append((label, endpoint))

        totals = get_balance(g.user["id"])
        notifications = get_notifications(g.user["id"], totals["outstanding"])
        return render_template(
            "search.html",
            q=q,
            statements=statements,
            cases=cases,
            links=links,
            notifications=notifications,
        )

    @app.route("/admin/register", methods=("GET", "POST"))
    def admin_register():
        if g.staff:
            return redirect(url_for("admin_dashboard"))

        form = request.form if request.method == "POST" else {}

        if request.method == "POST":
            values = {
                "full_name": request.form.get("full_name", "").strip(),
                "faculty_id": request.form.get("faculty_id", "").strip(),
                "role": request.form.get("role", "Faculty").strip(),
                "department": request.form.get("department", "").strip(),
                "contact_number": request.form.get("contact_number", "").strip(),
                "address": request.form.get("address", "").strip(),
            }
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")
            errors = []
            photo = None
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as error:
                errors.append(str(error))
            if len(values["full_name"]) < 3:
                errors.append("Enter your full name.")
            if not re.match(r"^[A-Za-z0-9-]{3,20}$", values["faculty_id"]):
                errors.append("Use 3 to 20 letters, numbers, or hyphens for the faculty ID.")
            if len(values["address"]) < 5:
                errors.append("Enter your address.")
            if len(values["contact_number"]) < 7:
                errors.append("Enter your phone number.")
            if len(password) < 8:
                errors.append("Use at least 8 characters for the password.")
            if password != confirm:
                errors.append("The two passwords do not match.")
            if query_db(
                "SELECT id FROM staff WHERE faculty_id = ? COLLATE NOCASE",
                (values["faculty_id"],), one=True
            ):
                errors.append("That faculty ID is already registered.")
            allowed = query_db(
                "SELECT id FROM allowed_faculty_ids WHERE faculty_id = ? COLLATE NOCASE",
                (values["faculty_id"],), one=True
            )
            if not allowed:
                errors.append("That faculty ID is not approved by the super admin.")
            values["role"] = "Faculty"

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                status = "Pending"
                role = "Faculty"
                db = get_db()
                db.execute(
                    """
                    INSERT INTO staff
                        (full_name, faculty_id, password_hash, position, department,
                         contact_number, address, photo, role, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        values["full_name"], values["faculty_id"],
                        generate_password_hash(password), role,
                        values["department"], values["contact_number"], values["address"],
                        photo or "", role, status,
                    ),
                )
                db.commit()
                if status == "Pending":
                    flash("Your account is waiting for the principal's approval.", "info")
                else:
                    flash("Your principal account is ready. Log in with your faculty ID.", "success")
                return redirect(url_for("admin_login"))

        return render_template("admin_register.html", form=form)

    @app.route("/admin/login", methods=("GET", "POST"))
    def admin_login():
        if g.staff:
            return redirect(url_for("admin_dashboard"))

        next_url = request.values.get("next", "")

        if request.method == "POST":
            faculty_id = request.form.get("faculty_id", "").strip()
            password = request.form.get("password", "")
            member = query_db(
                "SELECT * FROM staff WHERE faculty_id = ? COLLATE NOCASE",
                (faculty_id,), one=True
            )

            if member is None or not check_password_hash(member["password_hash"], password):
                flash("The faculty ID or password is not correct.", "error")
            elif member["status"] == "Pending":
                flash("Your account is waiting for the principal's approval.", "info")
            elif member["status"] != "Active":
                flash("This staff account is inactive. Contact the portal administrator.", "error")
            else:
                session.clear()
                session["staff_id"] = member["id"]
                flash(f"Welcome to the admin station, {member['full_name'].split()[0]}.", "success")
                if safe_next(next_url):
                    return redirect(next_url)
                return redirect(url_for("admin_dashboard"))

        return render_template("admin_login.html", next_url=next_url)

    @app.route("/admin/logout")
    def admin_logout():
        session.clear()
        flash("You have logged out of the admin station.", "info")
        return redirect(url_for("admin_login"))

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        students = query_db(
            """
            SELECT u.*,
                   COALESCE(SUM(CASE WHEN s.status <> 'Paid' THEN s.amount ELSE 0 END), 0) AS balance,
                   (SELECT COUNT(*) FROM cases c WHERE c.user_id = u.id) AS case_count
            FROM users u
            LEFT JOIN statements s ON s.user_id = u.id
            GROUP BY u.id
            ORDER BY u.id DESC
            """
        )
        total_students = len(students)
        active_students = sum(1 for row in students if row["status"] == "Active")
        total_outstanding = query_db(
            "SELECT COALESCE(SUM(amount), 0) FROM statements WHERE status <> 'Paid'", one=True
        )[0]
        total_cases = query_db("SELECT COUNT(*) FROM cases", one=True)[0]
        total_staff = query_db(
            "SELECT COUNT(*) FROM staff WHERE status = 'Active'", one=True
        )[0]
        recent_students = query_db(
            """
            SELECT u.*,
                   COALESCE(SUM(CASE WHEN s.status <> 'Paid' THEN s.amount ELSE 0 END), 0) AS balance
            FROM users u
            LEFT JOIN statements s ON s.user_id = u.id
            GROUP BY u.id
            ORDER BY u.id DESC
            LIMIT 5
            """
        )
        recent_cases = query_db(
            """
            SELECT c.*, u.full_name, u.student_id
            FROM cases c
            JOIN users u ON u.id = c.user_id
            ORDER BY c.date DESC, c.id DESC
            LIMIT 5
            """
        )
        balances = sorted(students, key=lambda row: row["balance"], reverse=True)
        balances = [row for row in balances if row["balance"] > 0][:5]
        return render_template(
            "admin/dashboard.html",
            total_students=total_students,
            active_students=active_students,
            total_outstanding=total_outstanding,
            total_cases=total_cases,
            total_staff=total_staff,
            recent_students=recent_students,
            recent_cases=recent_cases,
            balances=balances,
        )

    @app.route("/admin/students")
    @admin_required
    def admin_students():
        q = request.args.get("q", "").strip()
        selected_status = request.args.get("status", "").strip()
        sql = """
            SELECT u.*,
                   COALESCE(SUM(CASE WHEN s.status <> 'Paid' THEN s.amount ELSE 0 END), 0) AS balance,
                   (SELECT COUNT(*) FROM cases c WHERE c.user_id = u.id) AS case_count
            FROM users u
            LEFT JOIN statements s ON s.user_id = u.id
        """
        clauses = []
        args = []
        if q:
            clauses.append(
                "(u.full_name LIKE ? OR u.email LIKE ? OR u.student_id LIKE ? OR u.lrn LIKE ? OR u.program LIKE ?)"
            )
            like = f"%{q}%"
            args.extend([like, like, like, like, like])
        if selected_status in ("Active", "Inactive"):
            clauses.append("u.status = ?")
            args.append(selected_status)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " GROUP BY u.id ORDER BY u.full_name COLLATE NOCASE"
        students = query_db(sql, tuple(args))
        return render_template(
            "admin/students.html",
            students=students,
            q=q,
            selected_status=selected_status,
        )

    @app.route("/admin/students/new", methods=("GET", "POST"))
    @principal_required
    def admin_student_new():
        form = request.form if request.method == "POST" else {}

        if request.method == "POST":
            values = {
                "full_name": request.form.get("full_name", "").strip(),
                "email": request.form.get("email", "").strip().lower(),
                "student_id": request.form.get("student_id", "").strip(),
                "lrn": request.form.get("lrn", "").strip(),
                "strand": request.form.get("strand", "").strip(),
                "year_level": request.form.get("year_level", "").strip(),
                "section": request.form.get("section", "").strip().upper(),
                "contact_number": request.form.get("contact_number", "").strip(),
                "address": request.form.get("address", "").strip(),
                "status": request.form.get("status", "Active").strip(),
            }
            password = request.form.get("password", "")
            errors = []
            photo = None
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as error:
                errors.append(str(error))
            if len(values["full_name"]) < 3:
                errors.append("Enter the student's full name.")
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", values["email"]):
                errors.append("Enter a valid email address.")
            if not re.match(r"^\d{12}$", values["lrn"]):
                errors.append("Enter the 12-digit LRN.")
            if values["year_level"] not in YEAR_LEVELS:
                errors.append("Choose a valid year level.")
            if values["year_level"] in SENIOR_HIGH_YEARS and values["strand"] not in STRANDS:
                errors.append("Choose a valid strand for Senior High School.")
            if not values["section"]:
                errors.append("Enter the section.")
            if values["status"] not in ("Active", "Inactive"):
                errors.append("Choose a valid account status.")
            if len(password) < 8:
                errors.append("Use at least 8 characters for the temporary password.")
            if query_db("SELECT id FROM users WHERE email = ? COLLATE NOCASE", (values["email"],), one=True):
                errors.append("That email address is already registered.")
            if values["student_id"] and query_db(
                "SELECT id FROM users WHERE student_id = ?", (values["student_id"],), one=True
            ):
                errors.append("That student ID is already in use.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                if values["year_level"] not in SENIOR_HIGH_YEARS:
                    values["strand"] = ""
                if not values["student_id"]:
                    values["student_id"] = next_student_id()
                db = get_db()
                db.execute(
                    """
                    INSERT INTO users
                        (full_name, email, password_hash, student_id, lrn, program,
                         year_level, section, contact_number, address, photo, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        values["full_name"], values["email"], generate_password_hash(password),
                        values["student_id"], values["lrn"], values["strand"],
                        values["year_level"], values["section"], values["contact_number"],
                        values["address"], photo or "", values["status"],
                    ),
                )
                db.commit()
                flash(f"Student {values['full_name']} was created.", "success")
                return redirect(url_for("admin_students"))

        return render_template(
            "admin/student_form.html",
            form=form,
            student=None,
            suggested_student_id=next_student_id(),
            balance=0,
            case_count=0,
        )

    @app.route("/admin/students/<int:user_id>", methods=("GET", "POST"))
    @principal_required
    def admin_student_edit(user_id):
        row = query_db("SELECT * FROM users WHERE id = ?", (user_id,), one=True)
        if row is None:
            abort(404)
        student = dict(row)
        student["initials"] = "".join(
            part[0] for part in student["full_name"].split()[:2]
        ).upper()

        if request.method == "POST":
            values = {
                "full_name": request.form.get("full_name", "").strip(),
                "email": request.form.get("email", "").strip().lower(),
                "student_id": request.form.get("student_id", "").strip(),
                "lrn": request.form.get("lrn", "").strip(),
                "strand": request.form.get("strand", "").strip(),
                "year_level": request.form.get("year_level", "").strip(),
                "section": request.form.get("section", "").strip().upper(),
                "contact_number": request.form.get("contact_number", "").strip(),
                "address": request.form.get("address", "").strip(),
                "status": request.form.get("status", "Active").strip(),
            }
            password = request.form.get("password", "")
            errors = []
            photo = None
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as error:
                errors.append(str(error))
            if len(values["full_name"]) < 3:
                errors.append("Enter the student's full name.")
            if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", values["email"]):
                errors.append("Enter a valid email address.")
            if not values["student_id"]:
                errors.append("Enter the student ID.")
            if not re.match(r"^\d{12}$", values["lrn"]):
                errors.append("Enter the 12-digit LRN.")
            if values["year_level"] not in YEAR_LEVELS:
                errors.append("Choose a valid year level.")
            if values["year_level"] in SENIOR_HIGH_YEARS and values["strand"] not in STRANDS:
                errors.append("Choose a valid strand for Senior High School.")
            if not values["section"]:
                errors.append("Enter the section.")
            if values["status"] not in ("Active", "Inactive"):
                errors.append("Choose a valid account status.")
            if password and len(password) < 8:
                errors.append("Use at least 8 characters for the new password.")
            if query_db(
                "SELECT id FROM users WHERE email = ? COLLATE NOCASE AND id <> ?",
                (values["email"], user_id), one=True
            ):
                errors.append("That email address belongs to another student.")
            if query_db(
                "SELECT id FROM users WHERE student_id = ? AND id <> ?",
                (values["student_id"], user_id), one=True
            ):
                errors.append("That student ID belongs to another student.")

            if errors:
                for message in errors:
                    flash(message, "error")
                form = request.form
            else:
                if values["year_level"] not in SENIOR_HIGH_YEARS:
                    values["strand"] = ""
                db = get_db()
                db.execute(
                    """
                    UPDATE users
                    SET full_name = ?, email = ?, student_id = ?, lrn = ?, program = ?,
                        year_level = ?, section = ?, contact_number = ?, address = ?,
                        photo = ?, status = ?
                    WHERE id = ?
                    """,
                    (
                        values["full_name"], values["email"], values["student_id"],
                        values["lrn"], values["strand"], values["year_level"],
                        values["section"], values["contact_number"], values["address"],
                        photo or student["photo"], values["status"], user_id,
                    ),
                )
                if password:
                    db.execute(
                        "UPDATE users SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(password), user_id),
                    )
                db.commit()
                flash("Student information was updated.", "success")
                return redirect(url_for("admin_student_edit", user_id=user_id))
        else:
            form = dict(student)

        totals = get_balance(user_id)
        return render_template(
            "admin/student_form.html",
            form=form,
            student=student,
            suggested_student_id=student["student_id"],
            balance=totals["outstanding"],
            case_count=query_db(
                "SELECT COUNT(*) FROM cases WHERE user_id = ?", (user_id,), one=True
            )[0],
        )

    @app.route("/admin/statements")
    @principal_required
    def admin_statements():
        q = request.args.get("q", "").strip()
        student_id = request.args.get("student_id", type=int)
        sql = """
            SELECT s.*, u.full_name, u.student_id AS student_number
            FROM statements s
            JOIN users u ON u.id = s.user_id
            WHERE 1 = 1
        """
        args = []
        if q:
            like = f"%{q}%"
            sql += " AND (u.full_name LIKE ? OR u.student_id LIKE ? OR s.description LIKE ? OR s.status LIKE ?)"
            args.extend([like, like, like, like])
        if student_id:
            sql += " AND s.user_id = ?"
            args.append(student_id)
        sql += " ORDER BY s.date DESC, s.id DESC"
        statements = query_db(sql, tuple(args))
        all_students = query_db(
            "SELECT id, full_name, student_id FROM users ORDER BY full_name COLLATE NOCASE"
        )
        return render_template(
            "admin/statements.html", statements=statements, q=q,
            selected_student=student_id, all_students=all_students,
        )

    @app.route("/admin/statements/new", methods=("GET", "POST"))
    @principal_required
    def admin_statement_new():
        form = request.form if request.method == "POST" else {
            "student_id": request.args.get("student_id", ""),
            "date": datetime.now().strftime("%Y-%m-%d"),
            "status": "Pending",
        }
        if request.method == "POST":
            student_id = request.form.get("student_id", type=int)
            date = request.form.get("date", "").strip()
            description = request.form.get("description", "").strip()
            status = request.form.get("status", "Pending").strip()
            try:
                amount = float(request.form.get("amount", ""))
            except ValueError:
                amount = 0
            errors = []
            if not query_db("SELECT id FROM users WHERE id = ?", (student_id,), one=True):
                errors.append("Choose a student.")
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError:
                errors.append("Enter a valid date.")
            if not description:
                errors.append("Enter a description.")
            if amount <= 0:
                errors.append("Enter an amount greater than zero.")
            if status not in ("Paid", "Pending"):
                errors.append("Choose a valid payment status.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                db.execute(
                    """
                    INSERT INTO statements (user_id, date, description, amount, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (student_id, date, description, amount, status),
                )
                db.commit()
                flash("Account entry was added.", "success")
                return redirect(url_for("admin_statements", student_id=student_id))

        all_students = query_db(
            "SELECT id, full_name, student_id FROM users ORDER BY full_name COLLATE NOCASE"
        )
        return render_template(
            "admin/statement_form.html", form=form, entry=None, all_students=all_students
        )

    @app.route("/admin/statements/<int:statement_id>/edit", methods=("GET", "POST"))
    @principal_required
    def admin_statement_edit(statement_id):
        row = query_db("SELECT * FROM statements WHERE id = ?", (statement_id,), one=True)
        if row is None:
            abort(404)
        entry = dict(row)
        form = request.form if request.method == "POST" else dict(entry)
        if request.method != "POST":
            form["student_id"] = entry["user_id"]

        if request.method == "POST":
            student_id = request.form.get("student_id", type=int)
            date = request.form.get("date", "").strip()
            description = request.form.get("description", "").strip()
            status = request.form.get("status", "Pending").strip()
            try:
                amount = float(request.form.get("amount", ""))
            except ValueError:
                amount = 0
            errors = []
            if not query_db("SELECT id FROM users WHERE id = ?", (student_id,), one=True):
                errors.append("Choose a student.")
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError:
                errors.append("Enter a valid date.")
            if not description:
                errors.append("Enter a description.")
            if amount <= 0:
                errors.append("Enter an amount greater than zero.")
            if status not in ("Paid", "Pending"):
                errors.append("Choose a valid payment status.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                db.execute(
                    """
                    UPDATE statements
                    SET user_id = ?, date = ?, description = ?, amount = ?, status = ?
                    WHERE id = ?
                    """,
                    (student_id, date, description, amount, status, statement_id),
                )
                db.commit()
                flash("Account entry was updated.", "success")
                return redirect(url_for("admin_statements", student_id=student_id))

        all_students = query_db(
            "SELECT id, full_name, student_id FROM users ORDER BY full_name COLLATE NOCASE"
        )
        return render_template(
            "admin/statement_form.html", form=form, entry=entry, all_students=all_students
        )

    @app.route("/admin/statements/<int:statement_id>/delete", methods=("POST",))
    @principal_required
    def admin_statement_delete(statement_id):
        row = query_db("SELECT * FROM statements WHERE id = ?", (statement_id,), one=True)
        if row is None:
            abort(404)
        db = get_db()
        db.execute("DELETE FROM statements WHERE id = ?", (statement_id,))
        db.commit()
        flash("Account entry was deleted.", "info")
        return redirect(url_for("admin_statements", student_id=row["user_id"]))

    @app.route("/admin/cases")
    @admin_required
    def admin_cases():
        q = request.args.get("q", "").strip()
        student_id = request.args.get("student_id", type=int)
        sql = """
            SELECT c.*, u.full_name, u.student_id AS student_number
            FROM cases c
            JOIN users u ON u.id = c.user_id
            WHERE 1 = 1
        """
        args = []
        if q:
            like = f"%{q}%"
            sql += " AND (u.full_name LIKE ? OR u.student_id LIKE ? OR c.case_no LIKE ? OR c.description LIKE ? OR c.status LIKE ?)"
            args.extend([like, like, like, like, like])
        if student_id:
            sql += " AND c.user_id = ?"
            args.append(student_id)
        sql += " ORDER BY c.date DESC, c.id DESC"
        cases = query_db(sql, tuple(args))
        all_students = query_db(
            "SELECT id, full_name, student_id FROM users ORDER BY full_name COLLATE NOCASE"
        )
        return render_template(
            "admin/cases.html", cases=cases, q=q,
            selected_student=student_id, all_students=all_students,
        )

    @app.route("/admin/cases/new", methods=("GET", "POST"))
    @admin_required
    def admin_case_new():
        form = request.form if request.method == "POST" else {
            "student_id": request.args.get("student_id", ""),
            "date": datetime.now().strftime("%Y-%m-%d"),
            "case_no": next_case_number(),
            "status": "Open",
        }
        if request.method == "POST":
            student_id = request.form.get("student_id", type=int)
            date = request.form.get("date", "").strip()
            case_no = request.form.get("case_no", "").strip()
            description = request.form.get("description", "").strip()
            status = request.form.get("status", "Open").strip()
            errors = []
            if not query_db("SELECT id FROM users WHERE id = ?", (student_id,), one=True):
                errors.append("Choose a student.")
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError:
                errors.append("Enter a valid date.")
            if not case_no:
                errors.append("Enter a case number.")
            if not description:
                errors.append("Enter a case description.")
            if status not in ("Open", "Resolved", "Dismissed"):
                errors.append("Choose a valid case status.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                db.execute(
                    """
                    INSERT INTO cases (user_id, date, case_no, description, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (student_id, date, case_no, description, status),
                )
                db.commit()
                flash("Case record was added.", "success")
                return redirect(url_for("admin_cases", student_id=student_id))

        all_students = query_db(
            "SELECT id, full_name, student_id FROM users ORDER BY full_name COLLATE NOCASE"
        )
        return render_template(
            "admin/case_form.html", form=form, entry=None, all_students=all_students
        )

    @app.route("/admin/cases/<int:case_id>/edit", methods=("GET", "POST"))
    @admin_required
    def admin_case_edit(case_id):
        row = query_db("SELECT * FROM cases WHERE id = ?", (case_id,), one=True)
        if row is None:
            abort(404)
        entry = dict(row)
        form = request.form if request.method == "POST" else dict(entry)
        if request.method != "POST":
            form["student_id"] = entry["user_id"]

        if request.method == "POST":
            student_id = request.form.get("student_id", type=int)
            date = request.form.get("date", "").strip()
            case_no = request.form.get("case_no", "").strip()
            description = request.form.get("description", "").strip()
            status = request.form.get("status", "Open").strip()
            errors = []
            if not query_db("SELECT id FROM users WHERE id = ?", (student_id,), one=True):
                errors.append("Choose a student.")
            try:
                datetime.strptime(date, "%Y-%m-%d")
            except ValueError:
                errors.append("Enter a valid date.")
            if not case_no:
                errors.append("Enter a case number.")
            if not description:
                errors.append("Enter a case description.")
            if status not in ("Open", "Resolved", "Dismissed"):
                errors.append("Choose a valid case status.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                db.execute(
                    """
                    UPDATE cases
                    SET user_id = ?, date = ?, case_no = ?, description = ?, status = ?
                    WHERE id = ?
                    """,
                    (student_id, date, case_no, description, status, case_id),
                )
                db.commit()
                flash("Case record was updated.", "success")
                return redirect(url_for("admin_cases", student_id=student_id))

        all_students = query_db(
            "SELECT id, full_name, student_id FROM users ORDER BY full_name COLLATE NOCASE"
        )
        return render_template(
            "admin/case_form.html", form=form, entry=entry, all_students=all_students
        )

    @app.route("/admin/cases/<int:case_id>/delete", methods=("POST",))
    @principal_required
    def admin_case_delete(case_id):
        row = query_db("SELECT * FROM cases WHERE id = ?", (case_id,), one=True)
        if row is None:
            abort(404)
        db = get_db()
        db.execute("DELETE FROM cases WHERE id = ?", (case_id,))
        db.commit()
        flash("Case record was deleted.", "info")
        return redirect(url_for("admin_cases", student_id=row["user_id"]))

    @app.route("/admin/school", methods=("GET", "POST"))
    @admin_required
    def admin_school():
        if request.method == "POST":
            keys = ["name", "tagline", "address", "academic_year", "semester", "founded", "email", "phone"]
            values = {key: request.form.get(key, "").strip() for key in keys}
            errors = []
            if not values["name"]:
                errors.append("Enter the school name.")
            if not values["address"]:
                errors.append("Enter the school address.")
            if not values["academic_year"]:
                errors.append("Enter the academic year.")
            if not values["semester"]:
                errors.append("Enter the current semester.")
            if not values["email"]:
                errors.append("Enter the school email address.")
            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                for key, value in values.items():
                    db.execute(
                        """
                        INSERT INTO settings (key, value) VALUES (?, ?)
                        ON CONFLICT(key) DO UPDATE SET value = excluded.value
                        """,
                        (key, value),
                    )
                db.commit()
                flash("School information was updated across the portal.", "success")
                return redirect(url_for("admin_school"))
        return render_template("admin/school.html")

    @app.route("/admin/staff", methods=("GET", "POST"))
    @principal_required
    def admin_staff():
        form = request.form if request.method == "POST" else {}
        if request.method == "POST":
            values = {
                "full_name": request.form.get("full_name", "").strip(),
                "faculty_id": request.form.get("faculty_id", "").strip(),
                "position": request.form.get("position", "").strip(),
                "department": request.form.get("department", "").strip(),
                "contact_number": request.form.get("contact_number", "").strip(),
                "address": request.form.get("address", "").strip(),
            }
            password = request.form.get("password", "")
            errors = []
            photo = None
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as error:
                errors.append(str(error))
            if len(values["full_name"]) < 3:
                errors.append("Enter the staff member's full name.")
            if not re.match(r"^[A-Za-z0-9-]{3,20}$", values["faculty_id"]):
                errors.append("Use 3 to 20 letters, numbers, or hyphens for the faculty ID.")
            if not values["position"]:
                errors.append("Enter the staff position.")
            if not values["department"]:
                errors.append("Enter the department.")
            if len(password) < 8:
                errors.append("Use at least 8 characters for the password.")
            if query_db("SELECT id FROM staff WHERE faculty_id = ? COLLATE NOCASE", (values["faculty_id"],), one=True):
                errors.append("That faculty ID is already registered.")
            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                db.execute(
                    """
                    INSERT INTO staff
                        (full_name, faculty_id, password_hash, position, department,
                         contact_number, address, photo, role, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Faculty', ?)
                    """,
                    (
                        values["full_name"], values["faculty_id"], generate_password_hash(password),
                        values["position"], values["department"],
                        values["contact_number"], values["address"], photo or "",
                        "Active" if g.staff["role"] == "Principal" else "Pending",
                    ),
                )
                db.commit()
                if g.staff["role"] == "Principal":
                    flash(f"Staff account for {values['full_name']} was created.", "success")
                else:
                    flash(
                        f"Staff account for {values['full_name']} is waiting for the principal's approval.",
                        "info",
                    )
                return redirect(url_for("admin_staff"))

        members = query_db("SELECT * FROM staff ORDER BY full_name COLLATE NOCASE")
        return render_template("admin/staff.html", members=members, form=form)

    @app.route("/admin/staff/<int:staff_id>/edit", methods=("GET", "POST"))
    @admin_required
    def admin_staff_edit(staff_id):
        if g.staff.get("role") != "Super Admin" and staff_id != g.staff.get("id"):
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        row = query_db("SELECT * FROM staff WHERE id = ?", (staff_id,), one=True)
        if row is None:
            abort(404)
        member = dict(row)
        form = request.form if request.method == "POST" else dict(member)

        if request.method == "POST":
            values = {
                "full_name": request.form.get("full_name", "").strip(),
                "faculty_id": request.form.get("faculty_id", "").strip(),
                "position": request.form.get("position", "").strip(),
                "department": request.form.get("department", "").strip(),
                "contact_number": request.form.get("contact_number", "").strip(),
                "address": request.form.get("address", "").strip(),
                "status": request.form.get("status", "Active").strip(),
            }
            role = request.form.get("role", member["role"]).strip()
            if g.staff["role"] != "Principal":
                role = member["role"]
            password = request.form.get("password", "")
            errors = []
            photo = None
            try:
                photo = save_photo(request.files.get("photo"))
            except ValueError as error:
                errors.append(str(error))
            if len(values["full_name"]) < 3:
                errors.append("Enter the staff member's full name.")
            if not re.match(r"^[A-Za-z0-9-]{3,20}$", values["faculty_id"]):
                errors.append("Use 3 to 20 letters, numbers, or hyphens for the faculty ID.")
            if not values["position"]:
                errors.append("Enter the staff position.")
            if not values["department"]:
                errors.append("Enter the department.")
            if values["status"] not in ("Active", "Pending", "Inactive"):
                errors.append("Choose a valid account status.")
            if role not in ("Super Admin", "Faculty"):
                errors.append("Choose a valid rank.")
            if role == "Super Admin" and staff_id != g.staff["id"]:
                existing = query_db(
                    "SELECT id FROM staff WHERE role = 'Super Admin' AND id <> ?", (staff_id,), one=True
                )
                if existing:
                    errors.append("Only one super admin is allowed.")
            if staff_id == g.staff["id"] and values["status"] != "Active":
                errors.append("You cannot deactivate your own account.")
            if staff_id == g.staff["id"] and role != g.staff["role"]:
                errors.append("You cannot change your own rank.")
            if password and len(password) < 8:
                errors.append("Use at least 8 characters for the new password.")
            if query_db(
                "SELECT id FROM staff WHERE faculty_id = ? COLLATE NOCASE AND id <> ?",
                (values["faculty_id"], staff_id), one=True
            ):
                errors.append("That faculty ID belongs to another account.")
            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                db.execute(
                    """
                                            UPDATE staff
                        SET full_name = ?, faculty_id = ?, position = ?, department = ?,
                            contact_number = ?, address = ?, photo = ?, role = ?, status = ?
                        WHERE id = ?
                        """,
                    (
                        values["full_name"], values["faculty_id"], values["position"],
                        values["department"], values["contact_number"],
                        values["address"], photo or member["photo"], role,
                        values["status"], staff_id,
                    ),
                )
                if password:
                    db.execute(
                        "UPDATE staff SET password_hash = ? WHERE id = ?",
                        (generate_password_hash(password), staff_id),
                    )
                db.commit()
                flash("Staff information was updated.", "success")
                return redirect(url_for("admin_staff_edit", staff_id=staff_id))

        return render_template("admin/staff_form.html", member=member, form=form)

    @app.route("/admin/approvals")
    @principal_required
    def admin_approvals():
        pending = query_db("SELECT * FROM staff WHERE status = 'Pending' ORDER BY id")
        return render_template("admin/approvals.html", pending=pending)

    @app.route("/admin/staff/<int:staff_id>/approve", methods=("POST",))
    @principal_required
    def admin_staff_approve(staff_id):
        row = query_db("SELECT * FROM staff WHERE id = ?", (staff_id,), one=True)
        if row is None:
            abort(404)
        db = get_db()
        db.execute("UPDATE staff SET status = 'Active' WHERE id = ?", (staff_id,))
        db.commit()
        flash(f"{row['full_name']} can now open the admin station.", "success")
        return redirect(request.referrer or url_for("admin_approvals"))

    @app.route("/admin/staff/<int:staff_id>/reject", methods=("POST",))
    @principal_required
    def admin_staff_reject(staff_id):
        row = query_db("SELECT * FROM staff WHERE id = ?", (staff_id,), one=True)
        if row is None:
            abort(404)
        db = get_db()
        db.execute("UPDATE staff SET status = 'Inactive' WHERE id = ?", (staff_id,))
        db.commit()
        flash(f"{row['full_name']} was not approved.", "info")
        return redirect(request.referrer or url_for("admin_approvals"))

    # ---- helper functions ----
    def send_email_alert(to_addr, subject, body):
        host = os.environ.get("SMTP_HOST")
        if not host:
            return False
        port = int(os.environ.get("SMTP_PORT", "587"))
        user = os.environ.get("SMTP_USER")
        pwd = os.environ.get("SMTP_PASS")
        sender = os.environ.get("SMTP_FROM", user or "noreply@arandia.edu.ph")
        try:
            msg = EmailMessage()
            msg["From"] = sender
            msg["To"] = to_addr
            msg["Subject"] = subject
            msg.set_content(body)
            with smtplib.SMTP(host, port) as s:
                s.starttls()
                if user and pwd:
                    s.login(user, pwd)
                s.send_message(msg)
            return True
        except Exception:
            return False

    def avg_grade(user_id):
        row = query_db(
            "SELECT AVG(grade) AS a FROM grades WHERE user_id = ?", (user_id,), one=True
        )
        return round(row["a"], 2) if row and row["a"] is not None else None

    # ---- CSV export ----
    @app.route("/admin/export/students.csv")
    def export_students_csv():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        rows = query_db("SELECT full_name, email, student_id, lrn, year_level, section, program, status FROM users")
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["full_name", "email", "student_id", "lrn", "year_level", "section", "program", "status"])
        for r in rows:
            w.writerow([r["full_name"], r["email"], r["student_id"], r["lrn"], r["year_level"], r["section"], r["program"], r["status"]])
        from flask import Response

        return Response(
            out.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=students.csv"},
        )

    @app.route("/admin/export/staff.csv")
    def export_staff_csv():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        rows = query_db("SELECT full_name, faculty_id, position, department, role, status FROM staff")
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["full_name", "faculty_id", "position", "department", "role", "status"])
        for r in rows:
            w.writerow([r["full_name"], r["faculty_id"], r["position"], r["department"], r["role"], r["status"]])
        from flask import Response

        return Response(
            out.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=staff.csv"},
        )

    # ---- DB backup ----
    @app.route("/admin/backup")
    def admin_backup():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        db_path = Path(app.config["DATABASE"])
        from flask import send_file

        return send_file(db_path, as_attachment=True, download_name="portal_backup.db")

    # ---- PDF reports ----
    @app.route("/admin/reports/attendance.pdf")
    def report_attendance_pdf():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        rows = query_db(
            """SELECT u.full_name, a.date, a.status FROM attendance a
               JOIN users u ON u.id = a.user_id ORDER BY a.date DESC"""
        )
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.cell(0, 10, "Attendance Report", ln=True)
        for r in rows:
            pdf.cell(0, 8, f"{r['full_name']} - {r['date']} - {r['status']}", ln=True)
        out = BASE_DIR / "data" / "attendance_report.pdf"
        out.parent.mkdir(parents=True, exist_ok=True)
        pdf.output(str(out))
        from flask import send_file

        return send_file(out, as_attachment=True, download_name="attendance_report.pdf")

    @app.route("/admin/reports/grades.pdf")
    def report_grades_pdf():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        rows = query_db(
            """SELECT u.full_name, g.subject, g.grade, g.term FROM grades g
               JOIN users u ON u.id = g.user_id ORDER BY u.full_name"""
        )
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.cell(0, 10, "Grades Report", ln=True)
        for r in rows:
            pdf.cell(0, 8, f"{r['full_name']} - {r['subject']} - {r['grade']} - {r['term']}", ln=True)
        out = BASE_DIR / "data" / "grades_report.pdf"
        out.parent.mkdir(parents=True, exist_ok=True)
        pdf.output(str(out))
        from flask import send_file

        return send_file(out, as_attachment=True, download_name="grades_report.pdf")

    @app.route("/admin/reports/fees.pdf")
    def report_fees_pdf():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        rows = query_db(
            """SELECT u.full_name, t.description, t.amount, t.status, t.date FROM tuition t
               JOIN users u ON u.id = t.user_id ORDER BY u.full_name"""
        )
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.cell(0, 10, "Fee Summary Report", ln=True)
        for r in rows:
            pdf.cell(0, 8, f"{r['full_name']} - {r['description']} - {r['amount']} - {r['status']} - {r['date']}", ln=True)
        out = BASE_DIR / "data" / "fees_report.pdf"
        out.parent.mkdir(parents=True, exist_ok=True)
        pdf.output(str(out))
        from flask import send_file

        return send_file(out, as_attachment=True, download_name="fees_report.pdf")

    # ---- grades & attendance admin (simple) ----
    @app.route("/admin/grades", methods=["GET", "POST"])
    def admin_grades():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        if request.method == "POST":
            user_id = request.form.get("user_id")
            subject = request.form.get("subject")
            grade = request.form.get("grade")
            term = request.form.get("term")
            get_db().execute(
                "INSERT INTO grades (user_id, subject, grade, term) VALUES (?,?,?,?)",
                (user_id, subject, float(grade), term or ""),
            )
            get_db().commit()
            flash("Grade added.", "success")
            return redirect(url_for("admin_grades"))
        users = query_db("SELECT id, full_name FROM users ORDER BY full_name")
        grades = query_db(
            """SELECT g.id, u.full_name, g.subject, g.grade, g.term FROM grades g
               JOIN users u ON u.id = g.user_id ORDER BY g.id DESC"""
        )
        return render_template("admin/grades.html", users=users, grades=grades)

    @app.route("/admin/attendance", methods=["GET", "POST"])
    def admin_attendance():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        if request.method == "POST":
            user_id = request.form.get("user_id")
            d = request.form.get("date")
            status = request.form.get("status")
            get_db().execute(
                "INSERT INTO attendance (user_id, date, status) VALUES (?,?,?)",
                (user_id, d, status),
            )
            get_db().commit()
            flash("Attendance added.", "success")
            return redirect(url_for("admin_attendance"))
        users = query_db("SELECT id, full_name FROM users ORDER BY full_name")
        rows = query_db(
            """SELECT a.id, u.full_name, a.date, a.status FROM attendance a
               JOIN users u ON u.id = a.user_id ORDER BY a.id DESC"""
        )
        return render_template("admin/attendance.html", users=users, rows=rows)

    # ---- tuition admin ----
    @app.route("/admin/tuition", methods=["GET", "POST"])
    def admin_tuition():
        if session.get("staff_id") is None or not g.staff or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        if request.method == "POST":
            user_id = request.form.get("user_id")
            description = request.form.get("description")
            amount = request.form.get("amount")
            status = request.form.get("status")
            get_db().execute(
                "INSERT INTO tuition (user_id, description, amount, status, date) VALUES (?,?,?,?,?)",
                (user_id, description, float(amount), status, date.today().isoformat()),
            )
            get_db().commit()
            flash("Tuition added.", "success")
            return redirect(url_for("admin_tuition"))
        users = query_db("SELECT id, full_name FROM users ORDER BY full_name")
        rows = query_db(
            """SELECT t.id, u.full_name, t.description, t.amount, t.status, t.date FROM tuition t
               JOIN users u ON u.id = t.user_id ORDER BY t.id DESC"""
        )
        return render_template("admin/tuition.html", users=users, rows=rows)

    # ---- allowed faculty IDs (super admin) ----
    @app.route("/admin/faculty-ids", methods=("GET", "POST"))
    def admin_faculty_ids():
        if g.staff is None or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        if request.method == "POST":
            fid = request.form.get("faculty_id", "").strip()
            if not re.match(r"^[A-Za-z0-9-]{3,20}$", fid):
                flash("Use 3 to 20 letters, numbers, or hyphens.", "error")
            elif query_db("SELECT id FROM allowed_faculty_ids WHERE faculty_id = ? COLLATE NOCASE", (fid,), one=True):
                flash("That faculty ID is already allowed.", "error")
            else:
                get_db().execute("INSERT INTO allowed_faculty_ids (faculty_id) VALUES (?)", (fid,))
                get_db().commit()
                flash("Faculty ID added.", "success")
            return redirect(url_for("admin_faculty_ids"))
        rows = query_db("SELECT * FROM allowed_faculty_ids ORDER BY id DESC")
        return render_template("admin/faculty_ids.html", rows=rows)

    @app.route("/admin/faculty-ids/<int:fid>/delete", methods=("POST",))
    def admin_faculty_ids_delete(fid):
        if g.staff is None or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        get_db().execute("DELETE FROM allowed_faculty_ids WHERE id = ?", (fid,))
        get_db().commit()
        flash("Removed.", "info")
        return redirect(url_for("admin_faculty_ids"))

    # ---- allowed LRNs (super admin) ----
    @app.route("/admin/lrns", methods=("GET", "POST"))
    def admin_lrns():
        if g.staff is None or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        if request.method == "POST":
            lrn = request.form.get("lrn", "").strip()
            if not re.match(r"^\d{12}$", lrn):
                flash("Enter a 12-digit LRN.", "error")
            elif query_db("SELECT id FROM allowed_lrns WHERE lrn = ?", (lrn,), one=True):
                flash("That LRN is already allowed.", "error")
            else:
                get_db().execute("INSERT INTO allowed_lrns (lrn) VALUES (?)", (lrn,))
                get_db().commit()
                flash("LRN added.", "success")
            return redirect(url_for("admin_lrns"))
        rows = query_db("SELECT * FROM allowed_lrns ORDER BY id DESC")
        return render_template("admin/lrns.html", rows=rows)

    @app.route("/admin/lrns/<int:lid>/delete", methods=("POST",))
    def admin_lrns_delete(lid):
        if g.staff is None or g.staff.get("role") != "Super Admin":
            flash("Super admin access only.", "error")
            return redirect(url_for("admin_dashboard"))
        get_db().execute("DELETE FROM allowed_lrns WHERE id = ?", (lid,))
        get_db().commit()
        flash("Removed.", "info")
        return redirect(url_for("admin_lrns"))

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("404.html"), 404

    with app.app_context():
        init_db()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 3001)),
        debug=os.environ.get("FLASK_DEBUG") == "1",
    )
