import sqlite3
import io
import csv
from datetime import datetime  # for local date/time
import os  # <<< NEW: for environment variables
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    Response,
)

DB_NAME = "feedback.db"
STATUS_OPTIONS = ["New", "In Progress", "Resolved", "Dropped"]

# ----- CONFIG: CHANGE THESE FOR YOUR COMPANY -----
# Now read from environment if available (safe for Render),
# but keep your current defaults so it still works locally.
DASHBOARD_PASSWORD = os.getenv("DASHBOARD_PASSWORD", "gn-ambassador-2025")
SECRET_KEY = os.getenv("SECRET_KEY", "change-this-secret-key")
# -------------------------------------------------

# Static topic & urgency options (for filters)
TOPIC_OPTIONS = [
    "All",
    "Bathroom",
    "Lunchroom / Kitchen",
    "Warehouse",
    "Parking Lot / Outside Areas",
    "Safety",
    "Tools & Equipment",
    "Processes / Workflow",
    "Management / Communication",
    "New Idea / Improvement",
    "Other",
]

URGENCY_OPTIONS = ["All", "High", "Medium", "Low"]


def init_db():
    """Create the database and table if they don't exist."""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            department TEXT,
            topic TEXT,
            description TEXT,
            urgency TEXT,
            status TEXT DEFAULT 'New'
        )
        """
    )
    conn.commit()
    conn.close()


def get_db_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row  # access columns by name
    return conn


app = Flask(__name__)
app.secret_key = SECRET_KEY
init_db()  # make sure DB + table exist when app starts


# ----- BASIC ROUTES ----------------------------------------------------------


@app.route("/")
def home():
    # redirect to the submission form
    return redirect(url_for("submit_feedback"))


@app.route("/submit", methods=["GET", "POST"])
def submit_feedback():
    if request.method == "POST":
        department = request.form.get("department")
        topic = request.form.get("topic")
        description = request.form.get("description")
        urgency = request.form.get("urgency")

        # Use local time from this machine instead of SQLite UTC
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn = get_db_connection()
        conn.execute(
            """
            INSERT INTO feedback (created_at, department, topic, description, urgency)
            VALUES (?, ?, ?, ?, ?)
            """,
            (created_at, department, topic, description, urgency),
        )
        conn.commit()
        conn.close()

        return render_template("thank_you.html")

    return render_template("submit.html")


# ----- DASHBOARD LOGIN / PASSWORD PROTECTION ---------------------------------


@app.route("/dashboard-login", methods=["GET", "POST"])
def dashboard_login():
    """
    Simple password gate for dashboard.
    No usernames, just one shared password for ambassadors + HR.
    """
    error = None
    if request.method == "POST":
        password = request.form.get("password", "")
        if password == DASHBOARD_PASSWORD:
            session["dashboard_auth"] = True
            return redirect(url_for("dashboard"))
        else:
            error = (
                "Incorrect password. Access is for authorized ambassador team "
                "members and HR only."
            )

    return render_template("dashboard_login.html", error=error)


@app.route("/dashboard-logout")
def dashboard_logout():
    session.pop("dashboard_auth", None)
    return redirect(url_for("dashboard_login"))


def require_dashboard_auth():
    return bool(session.get("dashboard_auth"))


# ----- DASHBOARD VIEW + FILTERS + STATS --------------------------------------


@app.route("/dashboard")
def dashboard():
    """Dashboard with filters, table, stats and charts."""
    if not require_dashboard_auth():
        return redirect(url_for("dashboard_login"))

    # Filters from query string
    topic_filter = request.args.get("topic", "All")
    urgency_filter = request.args.get("urgency", "All")

    conn = get_db_connection()

    # --- Data for table (respect filters) --- #
    base_query = """
        SELECT id, created_at, department, topic, description, urgency, status
        FROM feedback
        WHERE 1=1
    """
    params = []

    if topic_filter != "All":
        base_query += " AND topic = ?"
        params.append(topic_filter)

    if urgency_filter != "All":
        base_query += " AND urgency = ?"
        params.append(urgency_filter)

    base_query += " ORDER BY created_at DESC"

    feedback_list = conn.execute(base_query, params).fetchall()

    # Stats from filtered list
    total_feedback = len(feedback_list)
    open_count = sum(
        1 for row in feedback_list
        if row["status"] not in ("Resolved", "Dropped")
    )
    resolved_count = sum(
        1 for row in feedback_list
        if row["status"] == "Resolved"
    )

    # --- Chart data: counts per topic (respect urgency filter only) --- #
    topic_query = """
        SELECT COALESCE(topic, 'Unspecified') AS topic,
               COUNT(*) AS count
        FROM feedback
        WHERE 1=1
    """
    topic_params = []
    if urgency_filter != "All":
        topic_query += " AND urgency = ?"
        topic_params.append(urgency_filter)
    topic_query += " GROUP BY topic ORDER BY count DESC"

    topic_rows = conn.execute(topic_query, topic_params).fetchall()
    topic_labels = [row["topic"] for row in topic_rows]
    topic_values = [row["count"] for row in topic_rows]

    # --- Chart data: counts per month (respect both filters) --- #
    month_query = """
        SELECT strftime('%Y-%m', created_at) AS month,
               COUNT(*) AS count
        FROM feedback
        WHERE 1=1
    """
    month_params = []
    if topic_filter != "All":
        month_query += " AND topic = ?"
        month_params.append(topic_filter)
    if urgency_filter != "All":
        month_query += " AND urgency = ?"
        month_params.append(urgency_filter)
    month_query += " GROUP BY month ORDER BY month"

    month_rows = conn.execute(month_query, month_params).fetchall()
    month_labels = [row["month"] for row in month_rows]
    month_values = [row["count"] for row in month_rows]

    latest_month = month_labels[-1] if month_labels else None

    # --- Chart data: counts by urgency (respect topic filter only) --- #
    urg_query = """
        SELECT COALESCE(urgency, 'Unspecified') AS urgency,
               COUNT(*) AS count
        FROM feedback
        WHERE 1=1
    """
    urg_params = []
    if topic_filter != "All":
        urg_query += " AND topic = ?"
        urg_params.append(topic_filter)
    urg_query += " GROUP BY urgency ORDER BY urgency"

    urgency_rows = conn.execute(urg_query, urg_params).fetchall()
    urgency_labels = [row["urgency"] for row in urgency_rows]
    urgency_values = [row["count"] for row in urgency_rows]

    conn.close()

    return render_template(
        "dashboard.html",
        feedback_list=feedback_list,
        status_options=STATUS_OPTIONS,
        total_feedback=total_feedback,
        open_count=open_count,
        resolved_count=resolved_count,
        topic_labels=topic_labels,
        topic_values=topic_values,
        month_labels=month_labels,
        month_values=month_values,
        urgency_labels=urgency_labels,
        urgency_values=urgency_values,
        topic_options=TOPIC_OPTIONS,
        urgency_options=URGENCY_OPTIONS,
        current_topic=topic_filter,
        current_urgency=urgency_filter,
        latest_month=latest_month,
    )


@app.route("/update_status/<int:feedback_id>", methods=["POST"])
def update_status(feedback_id):
    """Update the status of a feedback item from the dashboard."""
    if not require_dashboard_auth():
        return redirect(url_for("dashboard_login"))

    new_status = request.form.get("status")
    if new_status not in STATUS_OPTIONS:
        return redirect(url_for("dashboard"))

    conn = get_db_connection()
    conn.execute(
        "UPDATE feedback SET status = ? WHERE id = ?",
        (new_status, feedback_id),
    )
    conn.commit()
    conn.close()
    return redirect(url_for("dashboard"))


# ----- MONTHLY EXPORT TO CSV -------------------------------------------------


@app.route("/export/monthly")
def export_monthly():
    """
    Download a CSV summary for a given month, grouped by topic & urgency.

    URL examples:
    - /export/monthly          -> latest month in DB
    - /export/monthly?month=2026-01
    """
    if not require_dashboard_auth():
        return redirect(url_for("dashboard_login"))

    month = request.args.get("month")

    conn = get_db_connection()

    # If no month given, pick the most recent month present in data
    if not month:
        row = conn.execute(
            """
            SELECT strftime('%Y-%m', created_at) AS month
            FROM feedback
            ORDER BY month DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.close()
            return "No feedback data available for export yet.", 400
        month = row["month"]

    summary_rows = conn.execute(
        """
        SELECT COALESCE(topic, 'Unspecified') AS topic,
               COALESCE(urgency, 'Unspecified') AS urgency,
               COUNT(*) AS count
        FROM feedback
        WHERE strftime('%Y-%m', created_at) = ?
        GROUP BY topic, urgency
        ORDER BY topic, urgency
        """,
        (month,),
    ).fetchall()
    conn.close()

    # Build CSV in memory
    buffer = io.StringIO()
    writer = csv.writer(buffer)

    writer.writerow(["Month", month])
    writer.writerow([])
    writer.writerow(["Topic", "Urgency", "Count"])

    total = 0
    for row in summary_rows:
        writer.writerow([row["topic"], row["urgency"], row["count"]])
        total += row["count"]

    writer.writerow([])
    writer.writerow(["TOTAL", "", total])

    csv_data = buffer.getvalue()
    buffer.close()

    filename = f"feedback-summary-{month}.csv"
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


if __name__ == "__main__":
    app.run(
        debug=False,      # turn off debug in “real” use
        host="0.0.0.0",   # listen on the network, not just localhost
        port=5000
    )
