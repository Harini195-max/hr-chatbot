
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from .utils import last_working_day, working_days


class HRError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


SCHEMA = """
CREATE TABLE IF NOT EXISTS employees (
    id TEXT PRIMARY KEY, name TEXT, email TEXT UNIQUE, department TEXT, title TEXT,
    manager_id TEXT, start_date TEXT, salary REAL);
CREATE TABLE IF NOT EXISTS leave_balances (
    employee_id TEXT, leave_type TEXT, entitled REAL, used_before REAL,
    PRIMARY KEY (employee_id, leave_type));
CREATE TABLE IF NOT EXISTS leave_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, leave_type TEXT,
    start_date TEXT, end_date TEXT, days REAL, status TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS payslips (
    employee_id TEXT, month TEXT, pay_date TEXT, gross REAL, income_tax REAL,
    social_security REAL, retirement REAL, benefits REAL, net REAL,
    PRIMARY KEY (employee_id, month));
CREATE TABLE IF NOT EXISTS benefit_plans (
    benefit TEXT, tier TEXT, monthly_cost REAL, description TEXT, PRIMARY KEY (benefit, tier));
CREATE TABLE IF NOT EXISTS enrollments (
    employee_id TEXT, benefit TEXT, tier TEXT, since TEXT, PRIMARY KEY (employee_id, benefit));
CREATE TABLE IF NOT EXISTS holidays (day TEXT PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS policies (key TEXT PRIMARY KEY, title TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS onboarding_tasks (
    employee_id TEXT, step INTEGER, title TEXT, detail TEXT, done INTEGER,
    PRIMARY KEY (employee_id, step));
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id TEXT, subject TEXT, transcript TEXT,
    status TEXT, created_at TEXT);
"""

LEAVE_ENTITLEMENT = {"annual": 25, "sick": 10, "parental": 20}
LEAVE_TYPES = (*LEAVE_ENTITLEMENT, "unpaid")

BENEFIT_LABELS = {"health": "Health insurance", "dental": "Dental", "vision": "Vision",
                  "retirement": "401(k) retirement plan", "life": "Life insurance",
                  "wellness": "Wellness & gym"}

_PLANS = [
    ("health", "basic", 0, "Employer-paid cover for GP visits, hospital stays and prescriptions."),
    ("health", "premium", 1500, "Basic cover plus private rooms, physiotherapy and mental-health therapy."),
    ("dental", "standard", 500, "Two check-ups a year, 80% of fillings and 50% of major work."),
    ("vision", "standard", 250, "Annual eye test and ₹10,000 towards glasses or contacts every 2 years."),
    ("retirement", "standard", 0, "Contribute 5% of salary; Acme matches it 100%. Vests immediately."),
    ("life", "standard", 0, "Employer-paid life cover of 3x annual salary."),
    ("wellness", "standard", 800, "Gym network membership plus a ₹15,000/yr wellbeing allowance."),
]

_POLICIES = [
    ("remote_work", "Hybrid & remote work",
     "Hybrid by default: up to 3 days a week from home, with Tuesday and Thursday as office anchor "
     "days. Fully remote arrangements need manager and HR approval."),
    ("dress_code", "Dress code",
     "Smart casual in the office. Dress for your audience when meeting clients."),
    ("expenses", "Expenses & reimbursement",
     "Submit receipts in the Expenses portal within 30 days. Claims under ₹10,000 are auto-approved "
     "and reimbursed in the next payroll run."),
    ("overtime", "Overtime",
     "Non-exempt staff earn 1.5x for hours over 40 a week, with manager pre-approval. Exempt staff "
     "can agree time off in lieu with their manager."),
    ("notice_period", "Notice period & resignation",
     "The notice period is 4 weeks (8 weeks for managers). Send written notice to your manager and "
     "HR. Unused annual leave is paid out."),
    ("sick_leave", "Sick leave & medical certs",
     "Self-certification is accepted for absences up to 2 consecutive working days. For 3 days or more, "
     "a doctor's medical certificate must be uploaded to the HR portal."),
    ("parental_leave", "Parental & family leave",
     "20 days of fully paid parental leave available to all new parents (birth, adoption, or surrogacy), "
     "to be taken within the first 12 months."),
    ("equipment", "Home office & equipment",
     "Acme provides a standard MacBook or ThinkPad, plus a one-time ₹25,000 home office equipment stipend "
     "for monitor, chair, or desk accessories."),
    ("referral", "Employee referral bonus",
     "Refer a candidate who is hired: earn a ₹1,00,000 bonus for engineering and product roles, or ₹50,000 "
     "for all other roles, paid after the new hire completes 90 days."),
    ("bereavement", "Bereavement & compassionate leave",
     "Up to 5 consecutive paid days off for the loss of an immediate family member, and 3 paid days for "
     "extended family. Additional unpaid leave may be requested."),
    ("performance", "Performance & promotions",
     "Performance reviews take place bi-annually in June and December. Compensation reviews and "
     "promotion cycles align with the December review cycle."),
]

_ONBOARDING = [
    ("Sign your employment contract", "Check your inbox for the e-signature link from People Ops."),
    ("Submit tax and bank details", "Open the Payroll portal and fill in My Details so you're paid on time."),
    ("Collect your laptop and badge", "The IT desk on floor 2 is open 9:00-11:00 every weekday."),
    ("Complete compliance training", "Security Awareness and Code of Conduct on the Learning Hub (about 45 min)."),
    ("Meet your manager", "Your manager, {manager}, has a 1:1 booked with you this week."),
    ("Choose your benefits", "You have 30 days to enroll. Ask me 'what benefits do I get?' to compare plans."),
]


def _nearest_weekday(d: date) -> date:
    """US rule: a holiday on Saturday is observed Friday, on Sunday it's observed Monday."""
    return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def company_holidays(year: int) -> list[tuple[date, str]]:
    return [
        (_nearest_weekday(date(year, 1, 1)), "New Year's Day"),
        (_last_weekday(year, 5, 0), "Memorial Day"),
        (_nearest_weekday(date(year, 7, 4)), "Independence Day"),
        (_nth_weekday(year, 9, 0, 1), "Labor Day"),
        (_nth_weekday(year, 10, 4, 3), "Company Wellbeing Day"),
        (_nth_weekday(year, 11, 3, 4), "Thanksgiving"),
        (_nearest_weekday(date(year, 12, 25)), "Christmas Day"),
    ]


class HRDatabase:
    def __init__(self, path: str, today: date | None = None):
        self.path = str(path)
        self.today = today or date.today()
        with self._conn() as c:
            c.executescript(SCHEMA)
            if not c.execute("SELECT COUNT(*) FROM employees").fetchone()[0]:
                self._seed(c)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ seed data
    def _seed(self, c: sqlite3.Connection) -> None:
        t = self.today
        employees = [
            ("E1001", "Priya Sharma", "priya.sharma@acme.com", "Engineering", "Senior Software Engineer", "E1003", "2021-03-15", 1800000),
            ("E1002", "James Carter", "james.carter@acme.com", "Marketing", "Marketing Associate", "E1004", (t - timedelta(days=3)).isoformat(), 840000),
            ("E1003", "Maria Lopez", "maria.lopez@acme.com", "Engineering", "Engineering Manager", "E1005", "2018-06-01", 2800000),
            ("E1004", "Tom Nguyen", "tom.nguyen@acme.com", "Marketing", "Head of Marketing", "E1005", "2019-09-09", 2400000),
            ("E1005", "Aisha Khan", "aisha.khan@acme.com", "People & HR", "HR Business Partner", None, "2020-01-20", 1600000),
            ("E1006", "Rahul Verma", "rahul.verma@acme.com", "Engineering", "Staff Frontend Engineer", "E1003", "2021-08-10", 2100000),
            ("E1007", "Ananya Iyer", "ananya.iyer@acme.com", "Product & Design", "Senior Product Manager", "E1005", "2022-01-15", 2250000),
            ("E1008", "Vikram Patel", "vikram.patel@acme.com", "Finance & Accounting", "Financial Analyst", "E1005", "2023-04-01", 1200000),
            ("E1009", "Sneha Reddy", "sneha.reddy@acme.com", "Customer Operations", "Customer Success Lead", "E1004", "2022-09-20", 1450000),
            ("E1010", "Arjun Nair", "arjun.nair@acme.com", "Engineering", "DevOps & Cloud Engineer", "E1003", "2023-11-01", 1700000),
            ("E1011", "Pooja Deshmukh", "pooja.deshmukh@acme.com", "Marketing", "Content Specialist", "E1004", "2024-02-15", 950000),
            ("E1012", "Rohan Mehta", "rohan.mehta@acme.com", "Product & Design", "Lead UI/UX Designer", "E1007", "2021-11-12", 1900000),
            ("E1013", "Kavita Krishnan", "kavita.krishnan@acme.com", "People & HR", "Talent Acquisition Lead", "E1005", "2022-05-18", 1500000),
            ("E1014", "Daniel Kim", "daniel.kim@acme.com", "Engineering", "Backend Engineer", "E1003", "2023-03-22", 1650000),
            ("E1015", "Neha Gupta", "neha.gupta@acme.com", "Finance & Accounting", "Senior Accountant", "E1008", "2022-07-01", 1350000),
        ]
        c.executemany("INSERT INTO employees VALUES (?,?,?,?,?,?,?,?)", employees)
        c.executemany("INSERT INTO benefit_plans VALUES (?,?,?,?)", _PLANS)
        c.executemany("INSERT INTO policies VALUES (?,?,?)", _POLICIES)
        for year in (t.year - 1, t.year, t.year + 1):
            c.executemany("INSERT OR IGNORE INTO holidays VALUES (?,?)",
                          [(d.isoformat(), name) for d, name in company_holidays(year)])
        holidays = self._holiday_dates(c)

        enrollments = {
            "E1001": [("health", "basic"), ("retirement", "standard"), ("wellness", "standard")],
            "E1002": [("health", "basic")],
            "E1003": [("health", "premium"), ("dental", "standard"), ("retirement", "standard")],
            "E1004": [("health", "premium"), ("retirement", "standard")],
            "E1005": [("health", "basic"), ("dental", "standard"), ("vision", "standard")],
            "E1006": [("health", "premium"), ("wellness", "standard"), ("retirement", "standard")],
            "E1007": [("health", "premium"), ("vision", "standard"), ("retirement", "standard")],
            "E1008": [("health", "basic"), ("dental", "standard")],
            "E1009": [("health", "basic"), ("wellness", "standard")],
            "E1010": [("health", "premium"), ("retirement", "standard")],
            "E1011": [("health", "basic")],
            "E1012": [("health", "premium"), ("dental", "standard"), ("retirement", "standard")],
            "E1013": [("health", "basic"), ("wellness", "standard")],
            "E1014": [("health", "premium"), ("retirement", "standard")],
            "E1015": [("health", "basic"), ("dental", "standard"), ("retirement", "standard")],
        }
        used_before = {
            "E1001": {"annual": 10, "sick": 1},
            "E1003": {"annual": 8},
            "E1004": {"annual": 15, "sick": 3},
            "E1006": {"annual": 5, "sick": 2},
            "E1007": {"annual": 12},
            "E1008": {"annual": 4},
            "E1010": {"annual": 7, "sick": 1},
        }
        for emp_id, name, _, _, _, manager, start, salary in employees:
            start_d = date.fromisoformat(start)
            for benefit, tier in enrollments[emp_id]:
                c.execute("INSERT INTO enrollments VALUES (?,?,?,?)", (emp_id, benefit, tier, start))
            for leave_type, days in LEAVE_ENTITLEMENT.items():
                if leave_type == "annual" and start_d.year == t.year:     # pro-rated for new joiners
                    days = round(days * (12 - start_d.month + 1) / 12)
                c.execute("INSERT INTO leave_balances VALUES (?,?,?,?)",
                          (emp_id, leave_type, days, used_before.get(emp_id, {}).get(leave_type, 0)))
            manager_name = next((e[1] for e in employees if e[0] == manager), "your manager")
            done_steps = 6 if start_d < t - timedelta(days=60) else 1
            for step, (title, detail) in enumerate(_ONBOARDING, start=1):
                c.execute("INSERT INTO onboarding_tasks VALUES (?,?,?,?,?)",
                          (emp_id, step, title, detail.format(manager=manager_name), int(step <= done_steps)))
            self._seed_payslips(c, emp_id, start_d, salary, enrollments[emp_id], holidays)

        # Priya: one approved holiday in the summer and one pending request next month.
        summer = date(t.year, 7, 20)
        pending_start = t + timedelta(days=28 + (7 - (t + timedelta(days=28)).weekday()) % 7)
        for leave_type, s, e, status in [("annual", summer, summer + timedelta(days=4), "approved"),
                                         ("annual", pending_start, pending_start + timedelta(days=4), "pending")]:
            c.execute("INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, status, created_at)"
                      " VALUES (?,?,?,?,?,?,?)", ("E1001", leave_type, s.isoformat(), e.isoformat(),
                                                   working_days(s, e, holidays), status, t.isoformat()))

    def _seed_payslips(self, c, emp_id, start_d, salary, enrolled, holidays):
        t = self.today
        costs = {(b, tier): cost for b, tier, cost, _ in _PLANS}
        year, month = max((t.year, 1), (start_d.year, start_d.month))
        while (year, month) <= (t.year, t.month):
            pay_date = last_working_day(year, month, holidays)
            if pay_date > t:
                break
            if pay_date - start_d < timedelta(days=14):     # joined too late for this cycle
                year, month = (year + 1, 1) if month == 12 else (year, month + 1)
                continue
            gross = round(salary / 12, 2)
            retirement = round(gross * 0.05, 2) if any(b == "retirement" for b, _ in enrolled) else 0.0
            benefits = float(sum(costs[(b, tier)] for b, tier in enrolled))
            tax = round((gross - retirement) * (0.15 if salary < 1500000 else 0.22), 2)
            social = round(gross * 0.0765, 2)
            net = round(gross - tax - social - retirement - benefits, 2)
            c.execute("INSERT INTO payslips VALUES (?,?,?,?,?,?,?,?,?)",
                      (emp_id, f"{year}-{month:02d}", pay_date.isoformat(), gross, tax, social, retirement, benefits, net))
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _holiday_dates(c) -> set[date]:
        return {date.fromisoformat(r["day"]) for r in c.execute("SELECT day FROM holidays")}

    def _require_employee(self, c, emp_id: str) -> sqlite3.Row:
        row = c.execute("SELECT * FROM employees WHERE id = ?", (emp_id.upper(),)).fetchone()
        if not row:
            raise HRError(404, f"No employee with ID {emp_id}")
        return row

    @staticmethod
    def _employee_dict(c, row) -> dict:
        emp = dict(row)
        emp.pop("salary")
        mgr = c.execute("SELECT name, email FROM employees WHERE id = ?", (row["manager_id"],)).fetchone()
        emp["manager"] = dict(mgr) if mgr else None
        return emp

    # ------------------------------------------------------------------ employees
    def list_employees(self) -> list[dict]:
        with self._conn() as c:
            return [self._employee_dict(c, r) for r in c.execute("SELECT * FROM employees ORDER BY id")]

    def get_employee(self, emp_id: str) -> dict:
        with self._conn() as c:
            return self._employee_dict(c, self._require_employee(c, emp_id))

    def find_employee(self, query: str) -> dict:
        """Look up by ID, email or full name."""
        with self._conn() as c:
            row = c.execute("SELECT * FROM employees WHERE upper(id) = upper(?) OR lower(email) = lower(?) "
                            "OR lower(name) = lower(?)", (query, query, query)).fetchone()
            if not row:
                raise HRError(404, f"No employee matching '{query}'")
            return self._employee_dict(c, row)

    # ------------------------------------------------------------------ leave
    def leave_balance(self, emp_id: str) -> dict:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            result = {}
            for row in c.execute("SELECT * FROM leave_balances WHERE employee_id = ?", (emp_id,)):
                taken = c.execute("SELECT status, SUM(days) d FROM leave_requests WHERE employee_id = ? "
                                  "AND leave_type = ? GROUP BY status", (emp_id, row["leave_type"])).fetchall()
                by_status = {r["status"]: r["d"] for r in taken}
                used = row["used_before"] + by_status.get("approved", 0)
                pending = by_status.get("pending", 0)
                result[row["leave_type"]] = {"entitled": row["entitled"], "used": used, "pending": pending,
                                             "available": row["entitled"] - used - pending}
            return result

    def leave_requests(self, emp_id: str) -> list[dict]:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            rows = c.execute("SELECT * FROM leave_requests WHERE employee_id = ? ORDER BY start_date", (emp_id,))
            return [{**dict(r), "id": f"LR-{r['id']:04d}"} for r in rows]

    def create_leave_request(self, emp_id: str, leave_type: str, start: str, end: str) -> dict:
        if leave_type not in LEAVE_TYPES:
            raise HRError(400, f"Unknown leave type '{leave_type}'")
        try:
            s, e = date.fromisoformat(start), date.fromisoformat(end)
        except (TypeError, ValueError):
            raise HRError(400, "Dates must be in YYYY-MM-DD format")
        if e < s:
            raise HRError(400, "The end date is before the start date")
        if s < self.today:
            raise HRError(400, "Leave can't start in the past")
        balance = self.leave_balance(emp_id)
        with self._conn() as c:
            emp = self._require_employee(c, emp_id)
            days = working_days(s, e, self._holiday_dates(c))
            if days == 0:
                raise HRError(400, "That period contains no working days")
            clash = c.execute("SELECT id, start_date, end_date FROM leave_requests WHERE employee_id = ? AND "
                              "status != 'rejected' AND NOT (end_date < ? OR start_date > ?)",
                              (emp_id, start, end)).fetchone()
            if clash:
                raise HRError(409, f"This overlaps your existing request LR-{clash['id']:04d} "
                                   f"({clash['start_date']} to {clash['end_date']})")
            if leave_type != "unpaid" and days > balance[leave_type]["available"]:
                raise HRError(422, f"Insufficient {leave_type} balance: {days} days requested, "
                                   f"{balance[leave_type]['available']:g} available")
            status = "approved" if leave_type == "sick" and days <= 2 else "pending"
            cur = c.execute("INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, status, "
                            "created_at) VALUES (?,?,?,?,?,?,?)",
                            (emp_id, leave_type, start, end, days, status, datetime.now().isoformat(timespec="seconds")))
            manager = c.execute("SELECT name FROM employees WHERE id = ?", (emp["manager_id"],)).fetchone()
            return {"id": f"LR-{cur.lastrowid:04d}", "employee_id": emp_id, "leave_type": leave_type,
                    "start_date": start, "end_date": end, "days": days, "status": status,
                    "approver": manager["name"] if manager else "HR"}

    def cancel_leave_request(self, emp_id: str, request_id: str) -> dict:
        import re
        m = re.search(r"\d+", str(request_id))
        if not m:
            raise HRError(400, f"Invalid request ID '{request_id}'")
        num = int(m.group())
        with self._conn() as c:
            emp = self._require_employee(c, emp_id)
            row = c.execute("SELECT * FROM leave_requests WHERE id = ? AND employee_id = ?",
                            (num, emp_id.upper())).fetchone()
            if not row:
                raise HRError(404, f"No leave request LR-{num:04d} found for {emp['name']}")
            if row["status"] in ("cancelled", "rejected"):
                raise HRError(400, f"Leave request LR-{num:04d} is already {row['status']}")
            if date.fromisoformat(row["start_date"]) < self.today:
                raise HRError(400, f"Cannot cancel LR-{num:04d} because its start date ({row['start_date']}) has already passed")
            c.execute("UPDATE leave_requests SET status = 'cancelled' WHERE id = ?", (num,))
            return {
                "id": f"LR-{num:04d}",
                "employee_id": emp_id,
                "leave_type": row["leave_type"],
                "start_date": row["start_date"],
                "end_date": row["end_date"],
                "days": row["days"],
                "status": "cancelled",
                "refunded_days": row["days"],
            }

    def holidays(self, upcoming_only: bool = False) -> list[dict]:
        with self._conn() as c:
            sql = "SELECT day AS date, name FROM holidays" + (" WHERE day >= ?" if upcoming_only else "") + " ORDER BY day"
            return [dict(r) for r in c.execute(sql, (self.today.isoformat(),) if upcoming_only else ())]

    # ------------------------------------------------------------------ payroll
    def payslips(self, emp_id: str) -> list[dict]:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            return [dict(r) for r in c.execute("SELECT * FROM payslips WHERE employee_id = ? ORDER BY month", (emp_id,))]

    def payslip(self, emp_id: str, month: str) -> dict:
        slips = self.payslips(emp_id)
        if month == "latest" and slips:
            return slips[-1]
        for slip in slips:
            if slip["month"] == month:
                return slip
        raise HRError(404, f"No payslip for {month}")

    def next_payday(self) -> dict:
        with self._conn() as c:
            holidays = self._holiday_dates(c)
        year, month = self.today.year, self.today.month
        pay = last_working_day(year, month, holidays)
        if pay < self.today:
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            pay = last_working_day(year, month, holidays)
        return {"date": pay.isoformat(), "days_until": (pay - self.today).days,
                "frequency": "monthly, on the last working day"}

    # ------------------------------------------------------------------ benefits
    def benefit_plans(self, benefit: str | None = None) -> list[dict]:
        with self._conn() as c:
            sql = "SELECT * FROM benefit_plans" + (" WHERE benefit = ?" if benefit else "") + " ORDER BY benefit, monthly_cost"
            return [{**dict(r), "label": BENEFIT_LABELS[r["benefit"]]} for r in c.execute(sql, (benefit,) if benefit else ())]

    def enrollments(self, emp_id: str) -> list[dict]:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            rows = c.execute("SELECT e.benefit, e.tier, e.since, p.monthly_cost FROM enrollments e JOIN benefit_plans p "
                             "ON p.benefit = e.benefit AND p.tier = e.tier WHERE employee_id = ? ORDER BY e.benefit", (emp_id,))
            return [{**dict(r), "label": BENEFIT_LABELS[r["benefit"]]} for r in rows]

    def enroll(self, emp_id: str, benefit: str, tier: str) -> dict:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            plan = c.execute("SELECT * FROM benefit_plans WHERE benefit = ? AND tier = ?", (benefit, tier)).fetchone()
            if not plan:
                raise HRError(400, f"There is no {tier} {benefit} plan")
            current = c.execute("SELECT tier FROM enrollments WHERE employee_id = ? AND benefit = ?", (emp_id, benefit)).fetchone()
            if current and current["tier"] == tier:
                raise HRError(409, f"You're already enrolled in the {tier} {BENEFIT_LABELS[benefit]} plan")
            first_of_next = (self.today.replace(day=1) + timedelta(days=32)).replace(day=1)
            c.execute("INSERT OR REPLACE INTO enrollments VALUES (?,?,?,?)", (emp_id, benefit, tier, first_of_next.isoformat()))
            return {"benefit": benefit, "label": BENEFIT_LABELS[benefit], "tier": tier,
                    "monthly_cost": plan["monthly_cost"], "effective": first_of_next.isoformat(),
                    "changed_from": current["tier"] if current else None}

    # ------------------------------------------------------------------ policies, onboarding, tickets
    def policy(self, key: str) -> dict:
        with self._conn() as c:
            row = c.execute("SELECT * FROM policies WHERE key = ?", (key,)).fetchone()
            if not row:
                raise HRError(404, f"No policy '{key}'")
            return dict(row)

    def policies(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT key, title FROM policies ORDER BY title")]

    def onboarding(self, emp_id: str) -> list[dict]:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            rows = c.execute("SELECT step, title, detail, done FROM onboarding_tasks WHERE employee_id = ? ORDER BY step", (emp_id,))
            return [{**dict(r), "done": bool(r["done"])} for r in rows]

    def complete_onboarding_step(self, emp_id: str, step: int) -> dict:
        with self._conn() as c:
            cur = c.execute("UPDATE onboarding_tasks SET done = 1 WHERE employee_id = ? AND step = ?", (emp_id, step))
            if not cur.rowcount:
                raise HRError(404, f"No onboarding step {step} for {emp_id}")
        return {"employee_id": emp_id, "step": step, "done": True}

    def create_ticket(self, emp_id: str, subject: str, transcript: str) -> dict:
        with self._conn() as c:
            cur = c.execute("INSERT INTO tickets (employee_id, subject, transcript, status, created_at) VALUES (?,?,?,?,?)",
                            (emp_id, subject, transcript, "open", datetime.now().isoformat(timespec="seconds")))
            return {"id": f"HR-{cur.lastrowid:05d}", "status": "open", "sla": "1 business day"}

    def tickets(self, emp_id: str) -> list[dict]:
        with self._conn() as c:
            self._require_employee(c, emp_id)
            rows = c.execute("SELECT * FROM tickets WHERE upper(employee_id) = upper(?) OR employee_id = 'anonymous' ORDER BY id DESC",
                             (emp_id,)).fetchall()
            return [{"id": f"HR-{r['id']:05d}", "employee_id": r["employee_id"], "subject": r["subject"],
                     "status": r["status"], "created_at": r["created_at"], "sla": "1 business day"} for r in rows]

    def team(self, emp_id: str) -> dict:
        with self._conn() as c:
            emp = self._require_employee(c, emp_id)
            mgr_id = emp["manager_id"]
            mgr = c.execute("SELECT id, name, title, email, department FROM employees WHERE id = ?", (mgr_id,)).fetchone() if mgr_id else None
            if mgr_id:
                peers = c.execute("SELECT id, name, title, email, department FROM employees WHERE manager_id = ? AND id != ? ORDER BY name",
                                  (mgr_id, emp["id"])).fetchall()
            else:
                peers = c.execute("SELECT id, name, title, email, department FROM employees WHERE department = ? AND id != ? ORDER BY name",
                                  (emp["department"], emp["id"])).fetchall()
            reports = c.execute("SELECT id, name, title, email, department FROM employees WHERE manager_id = ? ORDER BY name",
                                (emp["id"],)).fetchall()
            return {
                "department": emp["department"],
                "manager": dict(mgr) if mgr else None,
                "teammates": [dict(p) for p in peers],
                "reports": [dict(r) for r in reports],
            }

    def verification_letter(self, emp_id: str) -> dict:
        with self._conn() as c:
            row = self._require_employee(c, emp_id)
            tenure_days = (self.today - date.fromisoformat(row["start_date"])).days
            years = tenure_days // 365
            months = (tenure_days % 365) // 30
            tenure_str = f"{years}y {months}m" if years > 0 else f"{months}m"
            ref = f"EV-{row['id']}-{self.today.strftime('%Y%m%d')}"
            return {
                "reference": ref,
                "date": self.today.isoformat(),
                "employee_id": row["id"],
                "name": row["name"],
                "title": row["title"],
                "department": row["department"],
                "start_date": row["start_date"],
                "tenure": tenure_str,
                "status": "Full-Time Permanent",
                "employer": "Acme Corporation",
                "address": "100 Tech Way, San Francisco, CA",
                "signatory": "Aisha Khan, People Operations",
                "salary": row["salary"],
            }

    def search_policies(self, query: str) -> list[dict]:
        import re
        words = set(re.findall(r"[a-z]+", query.lower()))
        with self._conn() as c:
            rows = c.execute("SELECT key, title, summary FROM policies").fetchall()
            scored = []
            for r in rows:
                text = f"{r['key']} {r['title']} {r['summary']}".lower()
                score = sum(1 for w in words if w in text)
                if score > 0:
                    scored.append((score, dict(r)))
            scored.sort(key=lambda x: -x[0])
            return [item for _, item in scored]

