"""
SportSphere: Cloud-Based Sports Event Management and Ticketing Platform.

Single-file Flask application integrating AWS EC2 (IAM Instance Profile),
Amazon DynamoDB (Users, Events, Bookings), and Amazon SNS notifications.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps
import hmac
import logging
import os
import re
import secrets
import time
import uuid

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# ---------------------------------------------------------------------------
# Application & AWS Configuration
# ---------------------------------------------------------------------------
app = Flask(__name__)

_configured_secret = os.environ.get("FLASK_SECRET_KEY", "").strip()
if _configured_secret:
    app.secret_key = _configured_secret
else:
    # Ephemeral fallback for single-process testing; set FLASK_SECRET_KEY in EC2.
    app.secret_key = secrets.token_hex(32)
    logging.warning(
        "FLASK_SECRET_KEY is not set; using an ephemeral key for this process."
    )

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip() or "us-east-1"
USERS_TABLE_NAME = os.environ.get("USERS_TABLE", "SportSphere_Users").strip()
EVENTS_TABLE_NAME = os.environ.get("EVENTS_TABLE", "SportSphere_Events").strip()
BOOKINGS_TABLE_NAME = os.environ.get("BOOKINGS_TABLE", "SportSphere_Bookings").strip()
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()
ADMIN_SETUP_CODE = os.environ.get("ADMIN_SETUP_CODE", "").strip()

VALID_ROLES = ("attendee", "organizer", "admin")
VALID_EVENT_STATUSES = ("OPEN", "CLOSED", "CANCELLED")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_TICKETS_PER_BOOKING = 10

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sportsphere")

# Boto3 clients automatically read credentials from the EC2 IAM Instance Role
# (or local AWS CLI/environment credentials during development).
dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
sns_client = boto3.client("sns", region_name=AWS_REGION)

users_table = dynamodb.Table(USERS_TABLE_NAME)
events_table = dynamodb.Table(EVENTS_TABLE_NAME)
bookings_table = dynamodb.Table(BOOKINGS_TABLE_NAME)


# ---------------------------------------------------------------------------
# Security Helpers (CSRF, Authentication, Role & Ownership Checks)
# ---------------------------------------------------------------------------
def get_csrf_token():
    """Return the session CSRF token, creating one if absent."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


@app.context_processor
def inject_template_globals():
    """Expose CSRF token and current user context to all Jinja2 templates."""
    return {
        "csrf_token": get_csrf_token(),
        "current_user": {
            "email": session.get("user_email"),
            "name": session.get("user_name"),
            "role": session.get("role"),
        },
        "aws_region": AWS_REGION,
        "sns_configured": bool(SNS_TOPIC_ARN),
    }


@app.before_request
def verify_csrf_on_post():
    """Enforce CSRF token verification on all state-changing POST requests."""
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not submitted or not hmac.compare_digest(expected, submitted):
            abort(403, description="Invalid or missing CSRF token.")


def login_required(view_func):
    """Require an authenticated user session."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_email"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def roles_required(*allowed_roles):
    """Require the logged-in user to hold one of the specified roles."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user_role = session.get("role")
            if user_role not in allowed_roles:
                flash("You do not have permission to perform that action.", "error")
                return redirect(url_for("dashboard"))
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


# ---------------------------------------------------------------------------
# AWS Helper Functions (DynamoDB & SNS)
# ---------------------------------------------------------------------------
def utc_now_str():
    """Return current UTC timestamp string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def scan_all_items(table):
    """Scan all items from a DynamoDB table with pagination."""
    items = []
    response = table.scan()
    items.extend(response.get("Items", []))
    while "LastEvaluatedKey" in response:
        response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        items.extend(response.get("Items", []))
    return items


def publish_sns_notification(subject, message):
    """
    Publish an operational notification to the shared SNS topic.

    Note: Never include private user details (emails, passwords, PII) in SNS
    messages because every confirmed topic subscriber receives the broadcast.
    """
    if not SNS_TOPIC_ARN:
        return False, "SNS_TOPIC_ARN is not set; notification skipped."

    try:
        response = sns_client.publish(
            TopicArn=SNS_TOPIC_ARN,
            Subject=subject[:100],
            Message=message,
        )
        return True, response.get("MessageId", "sent")
    except (ClientError, BotoCoreError) as exc:
        logger.error("SNS publish failed: %s", exc)
        return False, f"SNS publish error: {exc}"


def format_aws_error(action, exc):
    """Return a beginner-friendly error message without leaking secrets."""
    logger.error("AWS error during %s: %s", action, exc)
    return (
        f"AWS error while {action}. Verify that your DynamoDB tables exist in "
        f"'{AWS_REGION}' and your EC2 IAM role has the required permissions."
    )


def normalize_event(item):
    """Convert DynamoDB Decimal fields to clean template-friendly values."""
    return {
        "event_id": item.get("event_id", ""),
        "title": item.get("title", ""),
        "sport": item.get("sport", ""),
        "venue": item.get("venue", ""),
        "event_date": item.get("event_date", ""),
        "ticket_price": f"{Decimal(str(item.get('ticket_price', 0))):.2f}",
        "total_tickets": int(item.get("total_tickets", 0)),
        "available_tickets": int(item.get("available_tickets", 0)),
        "status": item.get("status", "OPEN"),
        "organizer_email": item.get("organizer_email", ""),
        "created_at": item.get("created_at", ""),
    }


def normalize_booking(item):
    """Convert DynamoDB booking record to template-friendly dictionary."""
    return {
        "booking_id": item.get("booking_id", ""),
        "event_id": item.get("event_id", ""),
        "event_title": item.get("event_title", ""),
        "user_email": item.get("user_email", ""),
        "attendee_name": item.get("attendee_name", ""),
        "quantity": int(item.get("quantity", 0)),
        "total_amount": f"{Decimal(str(item.get('total_amount', 0))):.2f}",
        "status": item.get("status", "CONFIRMED"),
        "created_at": item.get("created_at", ""),
    }


# ---------------------------------------------------------------------------
# Public & Health Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Public landing page listing sports events and live seat availability."""
    selected_sport = request.args.get("sport", "").strip()
    events = []
    sports_list = []

    try:
        raw_events = scan_all_items(events_table)
        all_events = [normalize_event(e) for e in raw_events]
        all_events.sort(key=lambda e: e["event_date"])
        sports_list = sorted({e["sport"] for e in all_events if e["sport"]})
        if selected_sport:
            events = [
                e for e in all_events if e["sport"].lower() == selected_sport.lower()
            ]
        else:
            events = all_events
    except (ClientError, BotoCoreError) as exc:
        flash(format_aws_error("loading sports events", exc), "error")

    return render_template(
        "index.html",
        events=events,
        sports_list=sports_list,
        selected_sport=selected_sport,
    )


@app.route("/health")
def health():
    """Health and DynamoDB latency check endpoint for uptime verification."""
    start = time.perf_counter()
    db_ok = False
    db_error = None

    try:
        events_table.scan(Limit=1)
        db_ok = True
    except (ClientError, BotoCoreError) as exc:
        db_error = str(exc)

    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    status_code = 200 if db_ok else 503

    return (
        jsonify(
            {
                "status": "ok" if db_ok else "degraded",
                "aws_region": AWS_REGION,
                "tables": {
                    "users": USERS_TABLE_NAME,
                    "events": EVENTS_TABLE_NAME,
                    "bookings": BOOKINGS_TABLE_NAME,
                },
                "sns_configured": bool(SNS_TOPIC_ARN),
                "dynamodb_reachable": db_ok,
                "dynamodb_latency_ms": latency_ms,
                "error": db_error,
            }
        ),
        status_code,
    )


# ---------------------------------------------------------------------------
# Authentication Routes
# ---------------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    """Register a new attendee, organizer, or authorized admin account."""
    if session.get("user_email"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "attendee").strip().lower()
        setup_code = request.form.get("admin_setup_code", "").strip()

        if not full_name or len(full_name) < 2:
            flash("Please enter your full name (at least 2 characters).", "error")
            return render_template("register.html")

        if not EMAIL_REGEX.match(email):
            flash("Please enter a valid email address.", "error")
            return render_template("register.html")

        if len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return render_template("register.html")

        if role not in VALID_ROLES:
            flash("Invalid role selected.", "error")
            return render_template("register.html")

        if role == "admin":
            if not ADMIN_SETUP_CODE or not hmac.compare_digest(
                setup_code, ADMIN_SETUP_CODE
            ):
                flash(
                    "Invalid or unconfigured Admin Setup Code. Select Attendee or Organizer, or configure ADMIN_SETUP_CODE on the server.",
                    "error",
                )
                return render_template("register.html")

        user_item = {
            "email": email,
            "full_name": full_name,
            "password_hash": generate_password_hash(password),
            "role": role,
            "is_active": True,
            "created_at": utc_now_str(),
        }

        try:
            users_table.put_item(
                Item=user_item,
                ConditionExpression="attribute_not_exists(email)",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                flash("An account with that email already exists.", "error")
                return render_template("register.html")
            flash(format_aws_error("creating user account", exc), "error")
            return render_template("register.html")
        except BotoCoreError as exc:
            flash(format_aws_error("creating user account", exc), "error")
            return render_template("register.html")

        flash("Registration successful! You can now log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate user against DynamoDB and start a Flask session."""
    if session.get("user_email"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "error")
            return render_template("login.html")

        try:
            response = users_table.get_item(Key={"email": email})
            user = response.get("Item")
        except (ClientError, BotoCoreError) as exc:
            flash(format_aws_error("verifying login credentials", exc), "error")
            return render_template("login.html")

        if not user or not check_password_hash(user.get("password_hash", ""), password):
            flash("Invalid email or password.", "error")
            return render_template("login.html")

        if not user.get("is_active", True):
            flash("This account has been deactivated by an administrator.", "error")
            return render_template("login.html")

        session.clear()
        session["user_email"] = user["email"]
        session["user_name"] = user["full_name"]
        session["role"] = user["role"]
        session["csrf_token"] = secrets.token_urlsafe(32)

        flash(f"Welcome back, {user['full_name']}!", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    """Clear the user session and redirect to the login page."""
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Role-Based Dashboard
# ---------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    """Unified role-aware dashboard for attendees, organizers, and admins."""
    user_email = session["user_email"]
    role = session["role"]

    events = []
    bookings = []
    users = []
    db_latency_ms = 0.0

    start = time.perf_counter()
    try:
        raw_events = scan_all_items(events_table)
        events = [normalize_event(e) for e in raw_events]
        events.sort(key=lambda e: e["event_date"])

        raw_bookings = scan_all_items(bookings_table)
        all_bookings = [normalize_booking(b) for b in raw_bookings]
        all_bookings.sort(key=lambda b: b["created_at"], reverse=True)

        if role == "admin":
            bookings = all_bookings
            raw_users = scan_all_items(users_table)
            users = sorted(
                [
                    {
                        "email": u.get("email", ""),
                        "full_name": u.get("full_name", ""),
                        "role": u.get("role", "attendee"),
                        "is_active": bool(u.get("is_active", True)),
                        "created_at": u.get("created_at", ""),
                    }
                    for u in raw_users
                ],
                key=lambda u: u["email"],
            )
        elif role == "organizer":
            my_event_ids = {
                e["event_id"] for e in events if e["organizer_email"] == user_email
            }
            bookings = [
                b
                for b in all_bookings
                if b["event_id"] in my_event_ids or b["user_email"] == user_email
            ]
        else:
            bookings = [b for b in all_bookings if b["user_email"] == user_email]

    except (ClientError, BotoCoreError) as exc:
        flash(format_aws_error("loading dashboard data", exc), "error")

    db_latency_ms = round((time.perf_counter() - start) * 1000, 2)

    organizer_events = [e for e in events if e["organizer_email"] == user_email]
    open_events = [e for e in events if e["status"] == "OPEN"]
    confirmed_bookings = [b for b in bookings if b["status"] == "CONFIRMED"]
    total_tickets_sold = sum(b["quantity"] for b in confirmed_bookings)

    metrics = {
        "total_events": len(events),
        "open_events": len(open_events),
        "total_bookings": len(bookings),
        "confirmed_tickets": total_tickets_sold,
        "db_latency_ms": db_latency_ms,
        "users_count": len(users),
    }

    return render_template(
        "dashboard.html",
        events=events,
        organizer_events=organizer_events,
        open_events=open_events,
        bookings=bookings,
        users=users,
        metrics=metrics,
    )


# ---------------------------------------------------------------------------
# Event Management Routes (Organizer & Admin)
# ---------------------------------------------------------------------------
@app.route("/events/create", methods=["POST"])
@login_required
@roles_required("organizer", "admin")
def create_event():
    """Create a new sports event in DynamoDB and notify SNS subscribers."""
    title = request.form.get("title", "").strip()
    sport = request.form.get("sport", "").strip()
    venue = request.form.get("venue", "").strip()
    event_date = request.form.get("event_date", "").strip()
    total_tickets_raw = request.form.get("total_tickets", "").strip()
    ticket_price_raw = request.form.get("ticket_price", "").strip()

    if not all([title, sport, venue, event_date]):
        flash("All event fields are required.", "error")
        return redirect(url_for("dashboard"))

    try:
        total_tickets = int(total_tickets_raw)
        if total_tickets < 1 or total_tickets > 100000:
            raise ValueError("Out of range")
    except ValueError:
        flash("Total tickets must be a whole number between 1 and 100,000.", "error")
        return redirect(url_for("dashboard"))

    try:
        ticket_price = Decimal(ticket_price_raw).quantize(Decimal("0.01"))
        if ticket_price < Decimal("0.00"):
            raise ValueError("Negative price")
    except (InvalidOperation, ValueError):
        flash("Ticket price must be a valid non-negative amount.", "error")
        return redirect(url_for("dashboard"))

    event_id = f"EVT-{uuid.uuid4().hex[:8].upper()}"
    event_item = {
        "event_id": event_id,
        "title": title,
        "sport": sport,
        "venue": venue,
        "event_date": event_date,
        "ticket_price": ticket_price,
        "total_tickets": total_tickets,
        "available_tickets": total_tickets,
        "status": "OPEN",
        "organizer_email": session["user_email"],
        "created_at": utc_now_str(),
    }

    try:
        events_table.put_item(
            Item=event_item,
            ConditionExpression="attribute_not_exists(event_id)",
        )
    except (ClientError, BotoCoreError) as exc:
        flash(format_aws_error("creating the event", exc), "error")
        return redirect(url_for("dashboard"))

    sns_ok, sns_info = publish_sns_notification(
        subject=f"SportSphere New Event: {title}",
        message=(
            f"A new sports event is now open for booking on SportSphere.\n"
            f"Event ID: {event_id}\n"
            f"Title: {title}\n"
            f"Sport: {sport}\n"
            f"Venue: {venue}\n"
            f"Date: {event_date}\n"
            f"Tickets Available: {total_tickets}\n"
            f"Ticket Price: ${ticket_price}"
        ),
    )

    if sns_ok:
        flash(
            f"Event '{title}' created ({event_id}) and SNS alert sent (ID: {sns_info}).",
            "success",
        )
    else:
        flash(f"Event '{title}' created ({event_id}). Note: {sns_info}", "success")

    return redirect(url_for("dashboard"))


@app.route("/events/<event_id>/status", methods=["POST"])
@login_required
@roles_required("organizer", "admin")
def update_event_status(event_id):
    """Change event status (OPEN, CLOSED, CANCELLED) after ownership check."""
    new_status = request.form.get("status", "").strip().upper()
    if new_status not in VALID_EVENT_STATUSES:
        flash("Invalid event status.", "error")
        return redirect(url_for("dashboard"))

    try:
        response = events_table.get_item(Key={"event_id": event_id})
        event = response.get("Item")
        if not event:
            flash("Event not found.", "error")
            return redirect(url_for("dashboard"))

        if (
            session["role"] != "admin"
            and event.get("organizer_email") != session["user_email"]
        ):
            flash("You can only update events that you created.", "error")
            return redirect(url_for("dashboard"))

        events_table.update_item(
            Key={"event_id": event_id},
            UpdateExpression="SET #st = :new_status",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":new_status": new_status},
        )
    except (ClientError, BotoCoreError) as exc:
        flash(format_aws_error("updating event status", exc), "error")
        return redirect(url_for("dashboard"))

    flash(f"Event {event_id} status updated to {new_status}.", "success")
    return redirect(url_for("dashboard"))


@app.route("/events/<event_id>/delete", methods=["POST"])
@login_required
@roles_required("organizer", "admin")
def delete_event(event_id):
    """Delete an event after verifying ownership or admin privileges."""
    try:
        response = events_table.get_item(Key={"event_id": event_id})
        event = response.get("Item")
        if not event:
            flash("Event not found.", "error")
            return redirect(url_for("dashboard"))

        if (
            session["role"] != "admin"
            and event.get("organizer_email") != session["user_email"]
        ):
            flash("You can only delete events that you created.", "error")
            return redirect(url_for("dashboard"))

        events_table.delete_item(Key={"event_id": event_id})
    except (ClientError, BotoCoreError) as exc:
        flash(format_aws_error("deleting event", exc), "error")
        return redirect(url_for("dashboard"))

    flash(f"Event {event_id} deleted.", "success")
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Ticket Booking Routes (All Authenticated Users)
# ---------------------------------------------------------------------------
@app.route("/bookings/create", methods=["POST"])
@login_required
def create_booking():
    """Atomically reserve tickets in DynamoDB and publish an SNS alert."""
    event_id = request.form.get("event_id", "").strip()
    quantity_raw = request.form.get("quantity", "1").strip()

    if not event_id:
        flash("Please select an event to book.", "error")
        return redirect(url_for("dashboard"))

    try:
        quantity = int(quantity_raw)
        if quantity < 1 or quantity > MAX_TICKETS_PER_BOOKING:
            raise ValueError("Invalid quantity")
    except ValueError:
        flash(
            f"Ticket quantity must be between 1 and {MAX_TICKETS_PER_BOOKING}.",
            "error",
        )
        return redirect(url_for("dashboard"))

    try:
        event_resp = events_table.get_item(Key={"event_id": event_id})
        event = event_resp.get("Item")
        if not event:
            flash("Selected event no longer exists.", "error")
            return redirect(url_for("dashboard"))
    except (ClientError, BotoCoreError) as exc:
        flash(format_aws_error("looking up event details", exc), "error")
        return redirect(url_for("dashboard"))

    # Atomic conditional decrement prevents overselling under concurrent bookings.
    try:
        events_table.update_item(
            Key={"event_id": event_id},
            UpdateExpression="SET available_tickets = available_tickets - :qty",
            ConditionExpression="available_tickets >= :qty AND #st = :open_status",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":qty": quantity,
                ":open_status": "OPEN",
            },
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            flash(
                "Booking failed: event is closed or does not have enough tickets left.",
                "error",
            )
            return redirect(url_for("dashboard"))
        flash(format_aws_error("reserving tickets", exc), "error")
        return redirect(url_for("dashboard"))
    except BotoCoreError as exc:
        flash(format_aws_error("reserving tickets", exc), "error")
        return redirect(url_for("dashboard"))

    booking_id = f"BKG-{uuid.uuid4().hex[:8].upper()}"
    unit_price = Decimal(str(event.get("ticket_price", 0)))
    total_amount = (unit_price * quantity).quantize(Decimal("0.01"))

    booking_item = {
        "booking_id": booking_id,
        "event_id": event_id,
        "event_title": event.get("title", ""),
        "user_email": session["user_email"],
        "attendee_name": session["user_name"],
        "quantity": quantity,
        "total_amount": total_amount,
        "status": "CONFIRMED",
        "created_at": utc_now_str(),
    }

    try:
        bookings_table.put_item(
            Item=booking_item,
            ConditionExpression="attribute_not_exists(booking_id)",
        )
    except (ClientError, BotoCoreError) as exc:
        # Roll back reserved inventory if booking record creation fails.
        try:
            events_table.update_item(
                Key={"event_id": event_id},
                UpdateExpression="SET available_tickets = available_tickets + :qty",
                ExpressionAttributeValues={":qty": quantity},
            )
        except (ClientError, BotoCoreError) as rollback_exc:
            logger.error("Inventory rollback failed for %s: %s", event_id, rollback_exc)
        flash(format_aws_error("saving booking record", exc), "error")
        return redirect(url_for("dashboard"))

    sns_ok, sns_info = publish_sns_notification(
        subject=f"SportSphere Booking Confirmed: {booking_id}",
        message=(
            f"Ticket booking confirmed on SportSphere.\n"
            f"Booking ID: {booking_id}\n"
            f"Event: {event.get('title', '')} ({event_id})\n"
            f"Tickets Booked: {quantity}\n"
            f"Total Amount: ${total_amount}\n"
            f"Status: CONFIRMED"
        ),
    )

    if sns_ok:
        flash(
            f"Booking {booking_id} confirmed for {quantity} ticket(s)! SNS alert sent.",
            "success",
        )
    else:
        flash(
            f"Booking {booking_id} confirmed for {quantity} ticket(s). Note: {sns_info}",
            "success",
        )

    return redirect(url_for("dashboard"))


@app.route("/bookings/<booking_id>/cancel", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    """Cancel a confirmed booking after ownership check and restore tickets."""
    try:
        resp = bookings_table.get_item(Key={"booking_id": booking_id})
        booking = resp.get("Item")
        if not booking:
            flash("Booking not found.", "error")
            return redirect(url_for("dashboard"))

        if (
            session["role"] != "admin"
            and booking.get("user_email") != session["user_email"]
        ):
            flash("You can only cancel your own bookings.", "error")
            return redirect(url_for("dashboard"))

        # Conditional update guarantees tickets are restored at most once.
        bookings_table.update_item(
            Key={"booking_id": booking_id},
            UpdateExpression="SET #st = :cancelled",
            ConditionExpression="#st = :confirmed",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":cancelled": "CANCELLED",
                ":confirmed": "CONFIRMED",
            },
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            flash("This booking is already cancelled.", "error")
            return redirect(url_for("dashboard"))
        flash(format_aws_error("cancelling booking", exc), "error")
        return redirect(url_for("dashboard"))
    except BotoCoreError as exc:
        flash(format_aws_error("cancelling booking", exc), "error")
        return redirect(url_for("dashboard"))

    qty = int(booking.get("quantity", 0))
    event_id = booking.get("event_id", "")

    if qty > 0 and event_id:
        try:
            events_table.update_item(
                Key={"event_id": event_id},
                UpdateExpression="SET available_tickets = available_tickets + :qty",
                ConditionExpression="attribute_exists(event_id)",
                ExpressionAttributeValues={":qty": qty},
            )
        except (ClientError, BotoCoreError) as exc:
            logger.warning("Could not restore tickets for %s: %s", event_id, exc)

    publish_sns_notification(
        subject=f"SportSphere Booking Cancelled: {booking_id}",
        message=(
            f"Ticket booking cancelled on SportSphere.\n"
            f"Booking ID: {booking_id}\n"
            f"Event: {booking.get('event_title', '')} ({event_id})\n"
            f"Tickets Released: {qty}\n"
            f"Status: CANCELLED"
        ),
    )

    flash(f"Booking {booking_id} cancelled and tickets released.", "success")
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Administrator Controls (Sample Data, User Roles, SNS Verification)
# ---------------------------------------------------------------------------
@app.route("/admin/seed-events", methods=["POST"])
@login_required
@roles_required("admin")
def seed_events():
    """Insert synthetic sample sports events without duplicating existing IDs."""
    sample_events = [
        {
            "event_id": "EVT-DEMO01",
            "title": "City Premier Football Derby",
            "sport": "Football",
            "venue": "Metro Olympic Stadium",
            "event_date": "2026-08-15 18:00",
            "ticket_price": Decimal("35.00"),
            "total_tickets": 120,
            "available_tickets": 120,
            "status": "OPEN",
            "organizer_email": session["user_email"],
            "created_at": utc_now_str(),
        },
        {
            "event_id": "EVT-DEMO02",
            "title": "National T20 Cricket Qualifier",
            "sport": "Cricket",
            "venue": "Greenfield Cricket Arena",
            "event_date": "2026-08-22 19:30",
            "ticket_price": Decimal("25.00"),
            "total_tickets": 200,
            "available_tickets": 200,
            "status": "OPEN",
            "organizer_email": session["user_email"],
            "created_at": utc_now_str(),
        },
        {
            "event_id": "EVT-DEMO03",
            "title": "East Coast Basketball Invitational",
            "sport": "Basketball",
            "venue": "Harbor Indoor Court",
            "event_date": "2026-09-05 17:00",
            "ticket_price": Decimal("20.00"),
            "total_tickets": 80,
            "available_tickets": 80,
            "status": "OPEN",
            "organizer_email": session["user_email"],
            "created_at": utc_now_str(),
        },
        {
            "event_id": "EVT-DEMO04",
            "title": "Autumn Open Tennis Finals",
            "sport": "Tennis",
            "venue": "Central Racquet Club",
            "event_date": "2026-09-18 15:00",
            "ticket_price": Decimal("30.00"),
            "total_tickets": 60,
            "available_tickets": 60,
            "status": "OPEN",
            "organizer_email": session["user_email"],
            "created_at": utc_now_str(),
        },
    ]

    inserted = 0
    for item in sample_events:
        try:
            events_table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(event_id)",
            )
            inserted += 1
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                continue
            flash(format_aws_error("seeding sample events", exc), "error")
            return redirect(url_for("dashboard"))
        except BotoCoreError as exc:
            flash(format_aws_error("seeding sample events", exc), "error")
            return redirect(url_for("dashboard"))

    flash(
        f"Seeded {inserted} new synthetic sample event(s) (existing demo IDs skipped).",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/admin/users/role", methods=["POST"])
@login_required
@roles_required("admin")
def update_user_role():
    """Allow administrators to update another user's role or active status."""
    target_email = request.form.get("target_email", "").strip().lower()
    new_role = request.form.get("role", "").strip().lower()
    is_active = request.form.get("is_active", "true").strip().lower() == "true"

    if not target_email or new_role not in VALID_ROLES:
        flash("Invalid user or role specified.", "error")
        return redirect(url_for("dashboard"))

    if target_email == session["user_email"] and (new_role != "admin" or not is_active):
        flash("You cannot demote or deactivate your own admin account.", "error")
        return redirect(url_for("dashboard"))

    try:
        users_table.update_item(
            Key={"email": target_email},
            UpdateExpression="SET #rl = :role, is_active = :active",
            ConditionExpression="attribute_exists(email)",
            ExpressionAttributeNames={"#rl": "role"},
            ExpressionAttributeValues={":role": new_role, ":active": is_active},
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            flash("User account not found.", "error")
            return redirect(url_for("dashboard"))
        flash(format_aws_error("updating user permissions", exc), "error")
        return redirect(url_for("dashboard"))
    except BotoCoreError as exc:
        flash(format_aws_error("updating user permissions", exc), "error")
        return redirect(url_for("dashboard"))

    flash(
        f"Updated {target_email} -> role: {new_role}, active: {is_active}.",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/admin/test-sns", methods=["POST"])
@login_required
@roles_required("admin")
def test_sns():
    """Send a test notification to verify Amazon SNS topic delivery."""
    sns_ok, sns_info = publish_sns_notification(
        subject="SportSphere Test Alert",
        message=(
            f"This is a test notification from SportSphere.\n"
            f"Region: {AWS_REGION}\n"
            f"Timestamp: {utc_now_str()}\n"
            f"Status: Amazon SNS integration is working."
        ),
    )

    if sns_ok:
        flash(f"Test SNS alert sent! MessageId: {sns_info}", "success")
    else:
        flash(sns_info, "error")

    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    # For local testing only; on EC2 run: gunicorn --bind 0.0.0.0:8000 app:app
    app.run(host="127.0.0.1", port=8000, debug=False)
