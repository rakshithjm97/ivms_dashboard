from flask import Flask, request, jsonify, make_response, send_from_directory, has_app_context, Response
from datetime import datetime, timezone, timedelta
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
import os
import sys
import json
import uuid
import logging
import secrets
import hashlib
import re
import threading
import time
import smtplib
import io
import csv
from pathlib import Path
from urllib.parse import quote_plus
from collections import defaultdict
from email.message import EmailMessage
from zoneinfo import ZoneInfo
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import Workbook
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from config import validate_runtime_config
from services.variance import compute_variance_rows
from services.insights import summarize_capacity, detect_anomalies
from services.notifications import (
    build_missing_user_message,
    build_teamlead_escalation_message,
)
from flask_jwt_extended import (
    JWTManager,
    create_access_token,
    create_refresh_token,
    decode_token,
    jwt_required,
    get_jwt_identity,
    get_jwt,
)

from dotenv import load_dotenv


_backend_dir = Path(__file__).resolve().parent


def _dotenv_file_sets_database_url(path: Path) -> bool:
    """True if this .env file contains an explicit DATABASE_URL= line (not commented)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return False
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.upper().startswith("DATABASE_URL"):
            return True
    return False


# Pick which dotenv file to load. Set BACKEND_ENV_FILE in your shell (absolute path or
# path relative to backend/) to point at a non-default env file like `.env_rds`. When
# unset, behaviour is unchanged: load backend/.env.
_env_override = (os.environ.get("BACKEND_ENV_FILE") or "").strip().strip('"').strip("'")
if _env_override:
    _override_path = Path(_env_override).expanduser()
    if not _override_path.is_absolute():
        _override_path = (_backend_dir / _override_path).resolve()
    _dotenv_path = _override_path
else:
    _dotenv_path = _backend_dir / ".env"
# Load the chosen dotenv with override so DB_* in the file beat stale Windows user/system env.
# If DATABASE_URL is inherited from the environment but NOT listed in the file, drop it so we
# build the URL from DB_* (avoids "wrong password" when only DB_PASS in the file was updated).
# In Docker, keep compose-injected DATABASE_URL unless the file explicitly defines one.
if _dotenv_path.is_file():
    load_dotenv(_dotenv_path, encoding="utf-8-sig", override=True)
    _in_docker = os.path.exists("/.dockerenv")
    if not _in_docker and not _dotenv_file_sets_database_url(_dotenv_path):
        os.environ.pop("DATABASE_URL", None)
elif _env_override:
    raise SystemExit(
        f"BACKEND_ENV_FILE points at {_dotenv_path}, but that file does not exist."
    )


def _env_str(key: str, default: str) -> str:
    raw = os.environ.get(key)
    if raw is None:
        return default
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        v = v[1:-1].strip()
    return v if v else default


# -----------------------
# Logging
# -----------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
validate_runtime_config(logger)

# -----------------------
# App + CORS
# -----------------------
app = Flask(__name__)
CORS(app, resources={r"/api/*": {"origins": "*"}}, supports_credentials=True)
limiter = Limiter(get_remote_address, app=app, default_limits=[])

# -----------------------
# Database config
# -----------------------
# NOTE: In production, set DATABASE_URL (or DB_* vars) via env — do not rely on defaults.
# Defaults match local Postgres from ivms3/docker-compose.yml (host DB on 127.0.0.1:5432).
DB_USER = _env_str("DB_USER", "postgres")
DB_PASS = _env_str("DB_PASS", "password")
DB_HOST = _env_str("DB_HOST", "127.0.0.1")
DB_PORT = _env_str("DB_PORT", "5432")
DB_NAME = _env_str("DB_NAME", "postgres")

_u = quote_plus(DB_USER or "")
_p = quote_plus(DB_PASS or "")
_n = quote_plus(DB_NAME or "", safe="")
_default_local_pg = (
    f"postgresql://{_u}:{_p}@{DB_HOST}:{DB_PORT}/{_n}?sslmode=disable"
)

_env_url = os.environ.get("DATABASE_URL")
DATABASE_URL = (_env_url.strip() if _env_url else "") or _default_local_pg
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

if _dotenv_path.is_file():
    logger.info("Using database settings from %s", _dotenv_path)
else:
    logger.warning(
        "No %s — default user postgres / password 'password'. If auth fails, copy .env.example to .env and set DB_PASS to your pgAdmin password.",
        _dotenv_path,
    )
logger.info(
    "Postgres connection target: user=%s host=%s port=%s db=%s (password from env, not logged)",
    DB_USER,
    DB_HOST,
    DB_PORT,
    DB_NAME,
)

app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

# Build engine options based on database type
engine_options = {
    "pool_pre_ping": True,
    "pool_recycle": 1200,
    "pool_size": 10,
    "max_overflow": 20,
}

# SQLite does not support connect_timeout; only add for postgres
if not DATABASE_URL.startswith("sqlite"):
    engine_options["connect_args"] = {"connect_timeout": 3}

app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_options

# -----------------------
# JWT config
# -----------------------
app.config["JWT_SECRET_KEY"] = os.environ.get("JWT_SECRET_KEY", "change-this-secret-in-prod")
jwt = JWTManager(app)

# Password reset expiry
RESET_TOKEN_MINUTES = int(os.environ.get("RESET_TOKEN_MINUTES", "30"))

db = SQLAlchemy(app)

# Running `python app.py` loads this file as __main__. Blueprints import `from app import …`,
# which would otherwise load app.py *again* as module `app` (second Flask app + second db).
# Alias __main__ as `app` so all code shares one app and one SQLAlchemy instance.
if __name__ == "__main__":
    sys.modules.setdefault("app", sys.modules[__name__])

# First-time sign-in (seed + optional POST /api/bootstrap-default-admin); override via .env
DEFAULT_ADMIN_EMAIL = _env_str("DEFAULT_ADMIN_EMAIL", "admin@aidash.com")
DEFAULT_ADMIN_PASSWORD_PLAIN = _env_str("DEFAULT_ADMIN_PASSWORD", "password123")
APP_TIMEZONE = _env_str("APP_TIMEZONE", "Asia/Kolkata")
REMINDER_HOUR_24 = int(_env_str("RESOURCE_REMINDER_HOUR", "22"))
REMINDER_MINUTE = int(_env_str("RESOURCE_REMINDER_MINUTE", "0"))
REMINDER_STAGE_1_HOUR = int(_env_str("RESOURCE_REMINDER_STAGE1_HOUR", "18"))
REMINDER_STAGE_1_MINUTE = int(_env_str("RESOURCE_REMINDER_STAGE1_MINUTE", "0"))
REMINDER_STAGE_2_HOUR = int(_env_str("RESOURCE_REMINDER_STAGE2_HOUR", "21"))
REMINDER_STAGE_2_MINUTE = int(_env_str("RESOURCE_REMINDER_STAGE2_MINUTE", "30"))
SMTP_HOST = _env_str("SMTP_HOST", "")
SMTP_PORT = int(_env_str("SMTP_PORT", "587"))
SMTP_USERNAME = _env_str("SMTP_USERNAME", "")
SMTP_PASSWORD = _env_str("SMTP_PASSWORD", "")
SMTP_USE_TLS = _env_str("SMTP_USE_TLS", "true").lower() in ("1", "true", "yes")
NOTIFICATION_FROM_EMAIL = _env_str("NOTIFICATION_FROM_EMAIL", SMTP_USERNAME or "no-reply@aidash.com")
INAPP_RETENTION_DAYS = int(_env_str("INAPP_RETENTION_DAYS", "30"))
_resource_reminder_thread_started = False

# All data consolidated into single database

# -----------------------
# Helpers
# -----------------------
def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def require_admin() -> bool:
    claims = get_jwt()
    return claims.get("role") == "Admin"

def require_admin_like() -> bool:
    claims = get_jwt()
    return claims.get("role") in ("Admin", "Internal Admin")

# ✅ RBAC map: keys must match user_key_from_email()
# Recommended: use full emails as keys (more reliable than prefix).
# POD strings must match metadata.json uiOptions.podNames (and values stored on tracker rows).
TEAM_ACCESS = {
    "Manager": {
        "manager1": ["POD-1 (Aryabhata)", "POD-2 (Crawlers)"],
        "manager2": ["POD-3 (Marte)", "POD-4 (Gaganyaan)"],
        "manager3": ["POD-5 (Swift)", "POD-6 (Imagery)"],
    },
    "Team Lead": {
        "team_lead1": ["POD-1 (Aryabhata)"],
        "team_lead2": ["POD-2 (Crawlers)"],
        "team_lead3": ["POD-3 (Marte)"],
        "team_lead4": ["POD-4 (Gaganyaan)"],
        "team_lead5": ["POD-5 (Swift)"],
        "team_lead6": ["POD-6 (Imagery)"],
    },
}

def user_key_from_email(email: str) -> str:
    """
    Extract user key from email (before @ symbol).
    """
    return (email or "").split("@")[0].strip().lower()

# -----------------------
# Models
# -----------------------
class User(db.Model):
    __tablename__ = "users_table"
    id = db.Column(db.String(50), primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=False)  # hashed
    name = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    pod_name = db.Column(db.String(100), nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"
    id = db.Column(db.String(50), primary_key=True)
    user_id = db.Column(db.String(50), db.ForeignKey("users_table.id"), nullable=False)

    token_hash = db.Column(db.String(64), unique=True, nullable=False)  # sha256 hex length 64
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime, nullable=True)

    # No backref on User — avoids lazy loads on DELETE /api/users/:id against legacy DB schemas.
    user = db.relationship("User")

class DailyTracker(db.Model):
    __tablename__ = "daily_tracker_table"
    id = db.Column(db.String(50), primary_key=True)
    email = db.Column(db.String(255), nullable=False)
    date = db.Column(db.String(50), nullable=False)
    mode_of_functioning = db.Column(db.String(50), nullable=True)
    pod_name = db.Column(db.String(100), nullable=True)
    product = db.Column(db.String(100), nullable=True)
    project_name = db.Column(db.String(255), nullable=True)
    nature_of_work = db.Column(db.String(255), nullable=True)
    task = db.Column(db.String(255), nullable=True)
    dedicated_hours = db.Column(db.Numeric(10, 2), nullable=True)
    remarks = db.Column(db.Text, nullable=True)

    # AIMS specific fields
    conductor_lines = db.Column(db.Numeric(10, 2), nullable=True)
    number_of_points = db.Column(db.Numeric(10, 2), nullable=True)

    # IVMS specific fields
    benchmark_for_task = db.Column(db.Numeric(10, 2), nullable=True)
    line_miles = db.Column(db.Numeric(10, 2), nullable=True)
    line_miles_h1v1 = db.Column(db.Numeric(10, 2), nullable=True)
    dedicated_hours_h1v1 = db.Column(db.Numeric(10, 2), nullable=True)
    line_miles_h1v0 = db.Column(db.Numeric(10, 2), nullable=True)
    dedicated_hours_h1v0 = db.Column(db.Numeric(10, 2), nullable=True)

    # Vendor POC specific fields (stored as NUMERIC: 0 or 1)
    tracker_updating = db.Column(db.Numeric(10, 2), nullable=True)
    data_quality_checking = db.Column(db.Numeric(10, 2), nullable=True)
    training_feedback = db.Column(db.Numeric(10, 2), nullable=True)
    trn_remarks = db.Column(db.Text, nullable=True)
    documentation = db.Column(db.Numeric(10, 2), nullable=True)
    doc_remark = db.Column(db.Text, nullable=True)
    others_misc = db.Column(db.Text, nullable=True)
    updated_in_prod_qc_tracker = db.Column(db.Numeric(10, 2), nullable=True)

    # ISMS specific fields
    site_name = db.Column(db.String(255), nullable=True)
    area_hectares = db.Column(db.Numeric(10, 2), nullable=True)
    polygon_feature_count = db.Column(db.Numeric(10, 2), nullable=True)
    polyline_feature_count = db.Column(db.Numeric(10, 2), nullable=True)
    point_feature_count = db.Column(db.Numeric(10, 2), nullable=True)
    spent_hours_on_above_task = db.Column(db.Numeric(10, 2), nullable=True)
    density = db.Column(db.Numeric(10, 2), nullable=True)

    # RSMS specific fields
    time_field = db.Column(db.Numeric(10, 2), nullable=True)

    metadata_json = db.Column(db.Text, nullable=True)
    submitted_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))



class ResourceTable(db.Model):
    __tablename__ = "resource_planning_table"
    id = db.Column(db.String(50), primary_key=True)
    email = db.Column(db.String(255), nullable=False)
    date = db.Column(db.String(50), nullable=False)
    pod_name = db.Column(db.String(100), nullable=True)
    mode_of_functioning = db.Column(db.String(100), nullable=True)
    product = db.Column(db.String(100), nullable=True)
    project_name = db.Column(db.String(255), nullable=True)
    nature_of_work = db.Column(db.String(255), nullable=True)
    task = db.Column(db.String(255), nullable=True)
    submitted_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

class DailyActivity(db.Model):
    __tablename__ = "daily_activity"
    id = db.Column(db.String(50), primary_key=True)
    email = db.Column(db.String(255), nullable=False)
    name = db.Column(db.Text, nullable=True)
    mode_of_functioning = db.Column(db.Text, nullable=True)
    pod_name = db.Column(db.Text, nullable=True)
    product = db.Column(db.Text, nullable=True)
    project_name = db.Column(db.Text, nullable=True)
    nature_of_work = db.Column(db.Text, nullable=True)
    task = db.Column(db.Text, nullable=True)
    dedicated_hours = db.Column(db.Numeric(10, 2), nullable=True)
    dedicated_hours_h1v1 = db.Column(db.Numeric(10, 2), nullable=True)
    dedicated_hours_h1v0 = db.Column(db.Numeric(10, 2), nullable=True)
    line_miles = db.Column(db.Numeric(10, 2), nullable=True)
    line_miles_h1v1 = db.Column(db.Text, nullable=True)
    line_miles_h1v0 = db.Column(db.Text, nullable=True)
    benchmark_for_task = db.Column(db.Text, nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    activity_date = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.Text, nullable=True)
    less_worked_hours = db.Column(db.Text, nullable=True)

class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.String(50), primary_key=True)
    user_email = db.Column(db.String(255), nullable=False, index=True)
    category = db.Column(db.String(50), nullable=False, default="general")
    title = db.Column(db.String(255), nullable=False)
    message = db.Column(db.Text, nullable=False)
    payload_json = db.Column(db.Text, nullable=True)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    read_at = db.Column(db.DateTime, nullable=True)

class NotificationDeliveryLog(db.Model):
    __tablename__ = "notification_delivery_logs"
    id = db.Column(db.String(50), primary_key=True)
    channel = db.Column(db.String(30), nullable=False)  # email/inapp
    recipient = db.Column(db.String(255), nullable=False, index=True)
    subject = db.Column(db.String(255), nullable=True)
    body_preview = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(30), nullable=False)  # sent/failed/skipped
    error_message = db.Column(db.Text, nullable=True)
    metadata_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)

class ReminderDispatchLog(db.Model):
    __tablename__ = "reminder_dispatch_logs"
    id = db.Column(db.String(50), primary_key=True)
    target_date = db.Column(db.String(10), nullable=False, index=True)
    stage = db.Column(db.String(30), nullable=False, index=True)
    dispatched_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)
    summary_json = db.Column(db.Text, nullable=True)

class AuditLog(db.Model):
    __tablename__ = "audit_logs"
    id = db.Column(db.String(50), primary_key=True)
    actor_email = db.Column(db.String(255), nullable=True, index=True)
    action = db.Column(db.String(100), nullable=False, index=True)
    entity_type = db.Column(db.String(100), nullable=True)
    entity_id = db.Column(db.String(100), nullable=True)
    details_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)


class ChatbotMessage(db.Model):
    __tablename__ = "chatbot_messages"
    id = db.Column(db.String(50), primary_key=True)
    session_id = db.Column(db.String(50), nullable=False, index=True)
    actor_email = db.Column(db.String(255), nullable=False, index=True)
    role = db.Column(db.String(20), nullable=False)  # user / assistant
    content = db.Column(db.Text, nullable=False)
    metadata_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), index=True)


# -----------------------
# DB init
# -----------------------
_tables_verified = False
_db_init_logged = False
_db_init_last_public = ""
_login_attempts = {}


def _public_db_init_message(exc: BaseException) -> str:
    """Safe, user-facing hint for login when initialize_rds() fails (no secrets)."""
    low = str(exc).lower()
    if "not registered with this" in low and "sqlalchemy" in low:
        return (
            "Server misconfiguration: multiple Flask/SQLAlchemy instances. "
            "Run the backend with `flask run` from the backend folder, or use `python app.py` with the latest app.py fix. "
            "Restart after upgrading."
        )
    if "password authentication failed" in low:
        return (
            f"PostgreSQL rejected the password for user '{DB_USER}'. "
            "In backend/.env set DB_PASS to match that user in pgAdmin (native install), "
            "or use DB_PASS=password if you use this repo's Docker Postgres on port "
            f"{DB_PORT}. Remove a stale DATABASE_URL from Windows user/system environment if you rely on DB_* in .env. "
            "Restart Flask after editing .env."
        )
    if "connection refused" in low or "could not connect to server" in low:
        return (
            f"Cannot reach PostgreSQL at {DB_HOST}:{DB_PORT}. Start Postgres or run "
            "`docker compose up -d db` from the project folder, then retry."
        )
    if "timeout" in low or "timed out" in low:
        return (
            f"PostgreSQL connection timed out ({DB_HOST}:{DB_PORT}). "
            "Check that the server is running and reachable."
        )
    snippet = str(exc).strip()
    if len(snippet) > 240:
        snippet = snippet[:240] + "…"
    return (
        "Database setup failed: "
        + snippet
        + " Check the Flask console and backend/.env (DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASS)."
    )


def ensure_users_schema():
    """
    Tables created via backend/sql/create_tables.sql may omit columns the ORM expects.
    Without this, inserts (e.g. default admin) can fail silently or abort init.
    """
    if DATABASE_URL.startswith("sqlite"):
        return
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE users_table ADD COLUMN IF NOT EXISTS pod_name VARCHAR(100)")
            )
    except Exception as e:
        logger.warning("ensure_users_schema (non-fatal): %s", e)


def ensure_password_reset_tokens_schema():
    """
    Legacy create_tables.sql used (email, token); the app expects (user_id, token_hash, used_at).
    Add missing columns and backfill user_id from email when possible.
    """
    if DATABASE_URL.startswith("sqlite"):
        return
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE password_reset_tokens ADD COLUMN IF NOT EXISTS user_id VARCHAR(50)")
            )
            conn.execute(
                text("ALTER TABLE password_reset_tokens ADD COLUMN IF NOT EXISTS token_hash VARCHAR(64)")
            )
            conn.execute(
                text(
                    "ALTER TABLE password_reset_tokens ADD COLUMN IF NOT EXISTS used_at TIMESTAMP WITH TIME ZONE"
                )
            )
            conn.execute(
                text(
                    """
                    DO $prt_mig$
                    BEGIN
                      IF EXISTS (
                          SELECT 1 FROM information_schema.columns
                          WHERE table_schema = current_schema()
                            AND table_name = 'password_reset_tokens'
                            AND column_name = 'email'
                      ) THEN
                        UPDATE password_reset_tokens AS prt
                        SET user_id = u.id
                        FROM users_table AS u
                        WHERE prt.user_id IS NULL
                          AND prt.email IS NOT NULL
                          AND LOWER(TRIM(prt.email)) = LOWER(TRIM(u.email));
                      END IF;
                    END
                    $prt_mig$;
                    """
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_password_reset_tokens_user_id ON password_reset_tokens(user_id)"
                )
            )
    except Exception as e:
        logger.warning("ensure_password_reset_tokens_schema (non-fatal): %s", e)


def _purge_password_reset_tokens_for_user(user_id: str, user_email: str) -> None:
    """Remove reset rows without triggering User.reset_tokens lazy load."""
    uid = user_id.strip()
    em = (user_email or "").strip()
    with db.engine.begin() as conn:
        conn.execute(text("DELETE FROM password_reset_tokens WHERE user_id = :uid"), {"uid": uid})
        if em:
            try:
                conn.execute(
                    text(
                        "DELETE FROM password_reset_tokens WHERE LOWER(TRIM(email)) = LOWER(TRIM(:em))"
                    ),
                    {"em": em},
                )
            except Exception:
                pass


def _seed_default_admin():
    """Insert default admin if missing (plain password hashed once)."""
    if User.query.filter_by(email=DEFAULT_ADMIN_EMAIL).first():
        return False
    admin = User(
        id=str(uuid.uuid4()),
        email=DEFAULT_ADMIN_EMAIL,
        password=generate_password_hash(DEFAULT_ADMIN_PASSWORD_PLAIN),
        name="System Admin",
        role="Admin",
    )
    db.session.add(admin)
    db.session.commit()
    logger.info("Seeded default admin user %s", DEFAULT_ADMIN_EMAIL)
    return True


def initialize_rds():
    global _tables_verified, _db_init_logged, _db_init_last_public
    if _tables_verified:
        return True

    try:
        # ✅ Ensure we have an application context
        if not has_app_context():
            with app.app_context():
                return initialize_rds()

        db.create_all()
        ensure_users_schema()
        ensure_password_reset_tokens_schema()

        # Ensure default admin exists (needed for first-time login)
        _seed_default_admin()

        # Seed sample users if none exist
        if User.query.count() == 1:  # Only admin exists
            sample_users = [
                User(id=str(uuid.uuid4()), email="user1@aidash.com", password=generate_password_hash("password123"), name="User One", role="User"),
                User(id=str(uuid.uuid4()), email="user2@aidash.com", password=generate_password_hash("password123"), name="User Two", role="User"),
                User(id=str(uuid.uuid4()), email="manager1@aidash.com", password=generate_password_hash("password123"), name="Manager One", role="Manager"),
                User(id=str(uuid.uuid4()), email="lead1@aidash.com", password=generate_password_hash("password123"), name="Team Lead One", role="Team Lead"),
            ]
            db.session.add_all(sample_users)
            db.session.commit()

        _tables_verified = True
        _db_init_last_public = ""
        _db_init_logged = False
        return True

    except Exception as e:
        _db_init_last_public = _public_db_init_message(e)
        if not _db_init_logged:
            _db_init_logged = True
            logger.error("DB Init Error: %s", e)
            if "password authentication failed" in str(e).lower():
                logger.error(
                    "Set DB_PASS or DATABASE_URL in %s; use the same password as pgAdmin or Docker postgres.",
                    _backend_dir / ".env",
                )
        return False
# -----------------------
# Static routes (React build)
# -----------------------
@app.route("/", methods=["GET"])
def index():
    resp = make_response(send_from_directory("dist", "index.html"))
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp

@app.route("/assets/<path:filename>")
def assets(filename):
    return send_from_directory("dist/assets", filename)

# -----------------------
# API
# -----------------------
@app.route("/api/health", methods=["GET"])
def health_check():
    ts = datetime.now(timezone.utc).isoformat()
    if not initialize_rds():
        return (
            jsonify(
                {
                    "status": "error",
                    "database": False,
                    "timestamp": ts,
                    "hint": "Postgres unreachable or password rejected — fix backend/.env (DB_PASS or DATABASE_URL).",
                }
            ),
            503,
        )
    try:
        with db.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        logger.error("Health DB ping failed: %s", e)
        return jsonify({"status": "error", "database": False, "timestamp": ts, "message": str(e)}), 503
    return jsonify({"status": "ok", "database": True, "timestamp": ts}), 200


@app.route("/api/bootstrap-default-admin", methods=["POST"])
def bootstrap_default_admin():
    """
    One-time setup when users_table exists but admin row is missing.
    Disable in production if needed: ALLOW_DB_BOOTSTRAP=0
    """
    allow = os.environ.get("ALLOW_DB_BOOTSTRAP", "true").strip().lower()
    if allow in ("0", "false", "no"):
        return jsonify({"status": "error", "message": "Bootstrap disabled (ALLOW_DB_BOOTSTRAP)."}), 403
    if not initialize_rds():
        return jsonify({"status": "error", "message": "Database not available."}), 503
    try:
        ensure_users_schema()
        if User.query.filter_by(email=DEFAULT_ADMIN_EMAIL).first():
            return (
                jsonify(
                    {
                        "status": "success",
                        "alreadyExists": True,
                        "email": DEFAULT_ADMIN_EMAIL,
                        "message": "Admin already exists — use Forgot password or sign in.",
                    }
                ),
                200,
            )
        _seed_default_admin()
        return (
            jsonify(
                {
                    "status": "success",
                    "alreadyExists": False,
                    "email": DEFAULT_ADMIN_EMAIL,
                    "password": DEFAULT_ADMIN_PASSWORD_PLAIN,
                    "message": "Default admin created. Sign in, then change the password.",
                }
            ),
            201,
        )
    except Exception as e:
        logger.exception("bootstrap_default_admin")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/debug/daily-activity-count", methods=["GET"])
def debug_daily_activity_count():
    """Debug endpoint to check data in database"""
    try:
        initialize_rds()
        count = DailyTracker.query.count()
        return jsonify({"status": "success", "daily_tracker_count": count}), 200
    except Exception as e:
        logger.error(f"Error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/ui-options", methods=["GET"])
def ui_options():
    try:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        metadata_path = os.path.join(base_dir, "metadata.json")
        with open(metadata_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        return jsonify({"status": "success", "data": meta.get("uiOptions", {})}), 200
    except Exception as e:
        logger.error(f"UI options load error: {e}")
        return jsonify({"status": "error", "message": "Could not load uiOptions"}), 500

@limiter.limit("10/minute")
def login():
    if not initialize_rds():
        return jsonify(
            {
                "status": "error",
                "message": _db_init_last_public
                or "Database is unavailable. Check backend/.env and the Flask console, then restart Flask.",
            }
        ), 503

    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    password = data.get("password")
    client_key = f"{request.remote_addr}:{email.lower()}"
    now_utc = datetime.now(timezone.utc)
    block_info = _login_attempts.get(client_key)
    if block_info and block_info.get("blocked_until") and block_info["blocked_until"] > now_utc:
        return jsonify({"status": "error", "message": "Too many failed login attempts. Try again later."}), 429

    if not email or not password:
        return jsonify({"status": "error", "message": "email and password required"}), 400

    try:
        user = User.query.filter_by(email=email).first()
    except OperationalError as e:
        logger.error("Login DB error: %s", e)
        return jsonify(
            {
                "status": "error",
                "message": "Database error during login. Check backend/.env DB_* and that Postgres is running.",
            }
        ), 503
    if not user or not check_password_hash(user.password, password):
        fail = _login_attempts.get(client_key, {"count": 0})
        fail["count"] = int(fail.get("count", 0)) + 1
        if fail["count"] >= 5:
            fail["blocked_until"] = now_utc + timedelta(minutes=15)
            fail["count"] = 0
        _login_attempts[client_key] = fail
        return jsonify({"status": "error", "message": "Invalid credentials"}), 401
    _login_attempts.pop(client_key, None)

    access_token = create_access_token(
        identity=user.email,
        additional_claims={"role": user.role, "id": user.id},
    )
    refresh_token = create_refresh_token(identity=user.email)
    return jsonify(
        {
            "status": "success",
            "access_token": access_token,
            "refresh_token": refresh_token,
            "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role},
        }
    ), 200


def refresh_token_route():
    """Accepts a refresh token (in JSON body or Authorization header) and returns a new access token."""
    initialize_rds()
    token = None
    auth = request.headers.get("Authorization", "")
    if auth and auth.startswith("Bearer "):
        token = auth.split(" ", 1)[1].strip()
    else:
        data = request.json or {}
        token = data.get("refresh_token")

    if not token:
        return jsonify({"status": "error", "message": "Refresh token required"}), 401

    try:
        decoded = decode_token(token)
        identity = decoded.get("sub") or decoded.get("identity")
        if not identity:
            return jsonify({"status": "error", "message": "Invalid refresh token"}), 401

        user = User.query.filter_by(email=identity).first()
        if not user:
            return jsonify({"status": "error", "message": "User not found"}), 401

        new_access = create_access_token(identity=identity, additional_claims={"role": user.role, "id": user.id})
        return jsonify({"status": "success", "access_token": new_access}), 200

    except Exception as e:
        logger.warning(f"Refresh token decode failed: {e}")
        return jsonify({"status": "error", "message": "Invalid refresh token"}), 401

# -----------------------
# Forgot / Reset Password
# -----------------------
@limiter.limit("5/minute")
def forgot_password():
    """
    Generates a reset token and stores only its hash with expiry.
    Always returns a generic message to prevent email enumeration.
    """
    initialize_rds()
    data = request.json or {}
    email = (data.get("email") or "").strip().lower()

    generic_msg = "If this email exists, a reset link has been sent."

    if not email:
        return jsonify({"status": "success", "message": generic_msg}), 200

    user = User.query.filter_by(email=email).first()
    if not user:
        return jsonify({"status": "success", "message": generic_msg}), 200

    raw_token = secrets.token_urlsafe(32)
    token_hash = sha256_hex(raw_token)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=RESET_TOKEN_MINUTES)

    # Invalidate previous unused tokens (optional)
    PasswordResetToken.query.filter_by(user_id=user.id, used_at=None).update(
        {"used_at": datetime.now(timezone.utc)}
    )
    db.session.commit()

    prt = PasswordResetToken(
        id=str(uuid.uuid4()),
        user_id=user.id,
        token_hash=token_hash,
        expires_at=expires_at,
    )
    db.session.add(prt)
    db.session.commit()

    # In production: send email. For dev: log token.
    logger.info(f"[DEV] Password reset token for {email}: {raw_token} (expires {expires_at.isoformat()})")

    return jsonify({"status": "success", "message": generic_msg}), 200

@limiter.limit("10/minute")
def reset_password():
    """
    Resets password using token. Checks: exists, not used, not expired.
    """
    initialize_rds()
    data = request.json or {}
    token = (data.get("token") or "").strip()
    new_password = (data.get("new_password") or "").strip()

    if not token or not new_password:
        return jsonify({"status": "error", "message": "token and new_password required"}), 400

    if len(new_password) < 8:
        return jsonify({"status": "error", "message": "Password must be at least 8 characters"}), 400

    token_hash = sha256_hex(token)
    now = datetime.now(timezone.utc)

    prt = PasswordResetToken.query.filter_by(token_hash=token_hash).first()
    if not prt or prt.used_at is not None or prt.expires_at < now:
        return jsonify({"status": "error", "message": "Invalid or expired token"}), 400

    user = User.query.get(prt.user_id)
    if not user:
        return jsonify({"status": "error", "message": "Invalid token"}), 400

    user.password = generate_password_hash(new_password)
    prt.used_at = now
    db.session.commit()

    return jsonify({"status": "success", "message": "Password updated successfully. Please login."}), 200

# -----------------------
# Users (Admin only)
# -----------------------
@app.route("/api/users", methods=["GET"])
@jwt_required()


def get_users():
    initialize_rds()
    # Allow Admins, Managers and Team Leads to list users (Admin gets full access)
    identity = get_jwt_identity()
    role = (get_jwt() or {}).get("role", "User")

    if role not in ("Admin", "Manager", "Team Lead"):
        return jsonify({"status": "error", "message": "Admin/Manager only"}), 403

    q = User.query
    # Managers/Team Leads should only see users from their allowed PODs
    if role in ("Manager", "Team Lead"):
        key = user_key_from_email(identity)
        allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
        if not allowed_pods:
            return jsonify({"status": "success", "data": []}), 200
        q = q.filter(User.pod_name.in_(allowed_pods))

    users = q.order_by(User.created_at.desc()).all()
    return jsonify(
        {
            "status": "success",
            "data": [{"id": u.id, "email": u.email, "name": u.name, "role": u.role, "pod": u.pod_name} for u in users],
        }
    ), 200

@app.route("/api/users", methods=["POST"])
@jwt_required()
def create_user():
    try:
        initialize_rds()
        if not require_admin_like():
            return jsonify({"status": "error", "message": "Admin only"}), 403

        data = request.json or {}
        email = (data.get("email") or "").strip()
        raw_password = data.get("password")
        name = (data.get("name") or "").strip()
        role = (data.get("role") or "").strip()
        pod = (data.get("pod") or data.get("pod_name") or "").strip() or None

        if not email:
            return jsonify({"status": "error", "message": "email is required"}), 400
        if not raw_password:
            return jsonify({"status": "error", "message": "password is required"}), 400
        if not name:
            return jsonify({"status": "error", "message": "name is required"}), 400
        if not role:
            return jsonify({"status": "error", "message": "role is required"}), 400

        hashed = generate_password_hash(raw_password)
        new_user = User(id=str(uuid.uuid4()), email=email, password=hashed, name=name, role=role, pod_name=pod)
        db.session.add(new_user)
        db.session.commit()
        _append_audit(
            action="create_user",
            entity_type="user",
            entity_id=new_user.id,
            details={"email": new_user.email, "role": new_user.role, "pod": new_user.pod_name},
            actor_email=get_jwt_identity() or "",
        )

        return jsonify({"status": "success", "message": "User created successfully"}), 201

    except IntegrityError:
        db.session.rollback()
        return jsonify({"status": "error", "message": "Email already exists"}), 409
    except Exception as e:
        logger.error(f"Error creating user: {e}")
        db.session.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/users/<user_id>", methods=["DELETE"])
@jwt_required()
def delete_user(user_id):
    initialize_rds()
    if not require_admin_like():
        return jsonify({"status": "error", "message": "Admin only"}), 403

    actor = (get_jwt_identity() or "").strip().lower()
    user = User.query.get(user_id)
    if not user:
        return jsonify({"status": "success", "deleted": False}), 200

    if (user.email or "").strip().lower() == actor:
        return jsonify({"status": "error", "message": "You cannot delete your own account"}), 400

    _purge_password_reset_tokens_for_user(user_id, user.email or "")
    _append_audit(
        action="delete_user",
        entity_type="user",
        entity_id=user.id,
        details={"email": user.email, "role": user.role},
        actor_email=get_jwt_identity() or "",
    )
    db.session.delete(user)
    db.session.commit()
    return jsonify({"status": "success", "deleted": True}), 200


def _parse_date(d: str):
    if not d:
        return None
    try:
        if len(d) == 10:
            return datetime.fromisoformat(d).replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(d)
    except Exception:
        try:
            return datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except Exception:
            return None


def _now_local():
    return datetime.now(ZoneInfo(APP_TIMEZONE))


def _append_audit(action: str, entity_type: str = "", entity_id: str = "", details=None, actor_email: str = ""):
    try:
        row = AuditLog(
            id=str(uuid.uuid4()),
            actor_email=actor_email or None,
            action=action,
            entity_type=entity_type or None,
            entity_id=entity_id or None,
            details_json=json.dumps(details or {}),
        )
        db.session.add(row)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.warning("Audit append failed (%s): %s", action, e)


def _log_delivery(channel: str, recipient: str, status: str, subject: str = "", body: str = "", error: str = "", metadata=None):
    try:
        row = NotificationDeliveryLog(
            id=str(uuid.uuid4()),
            channel=channel,
            recipient=recipient,
            subject=subject or None,
            body_preview=(body[:500] if body else None),
            status=status,
            error_message=error or None,
            metadata_json=json.dumps(metadata or {}),
        )
        db.session.add(row)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.warning("Delivery log insert failed: %s", e)


def _create_inapp_notification(user_email: str, title: str, message: str, category: str = "general", payload=None):
    try:
        n = Notification(
            id=str(uuid.uuid4()),
            user_email=(user_email or "").strip().lower(),
            category=category,
            title=title,
            message=message,
            payload_json=json.dumps(payload or {}),
        )
        db.session.add(n)
        db.session.commit()
        _log_delivery("inapp", user_email, "sent", title, message, metadata={"category": category})
        return n.id
    except Exception as e:
        db.session.rollback()
        _log_delivery("inapp", user_email, "failed", title, message, error=str(e), metadata={"category": category})
        return None


def _prune_old_inapp_notifications():
    cutoff = datetime.now(timezone.utc) - timedelta(days=INAPP_RETENTION_DAYS)
    Notification.query.filter(Notification.created_at < cutoff).delete(synchronize_session=False)
    db.session.commit()


def _send_email(to_email: str, subject: str, body: str, metadata=None) -> bool:
    if not SMTP_HOST:
        logger.warning("SMTP_HOST not configured, skipping notification email to %s", to_email)
        _log_delivery("email", to_email, "skipped", subject, body, error="SMTP_HOST missing", metadata=metadata or {})
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = NOTIFICATION_FROM_EMAIL
    msg["To"] = to_email
    msg.set_content(body)

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
            if SMTP_USE_TLS:
                server.starttls()
            if SMTP_USERNAME:
                server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(msg)
        _log_delivery("email", to_email, "sent", subject, body, metadata=metadata or {})
        return True
    except Exception as e:
        logger.error("Failed to send email to %s: %s", to_email, e)
        _log_delivery("email", to_email, "failed", subject, body, error=str(e), metadata=metadata or {})
        return False


def _compute_missing_resource_entries(target_date: str):
    """
    Returns:
      {
        "<pod_name>": {
          "team_leads": [User, ...],
          "missing_users": [User, ...]
        },
        ...
      }
    """
    users = (
        User.query.filter(User.pod_name.isnot(None), User.pod_name != "")
        .order_by(User.pod_name.asc(), User.name.asc())
        .all()
    )
    expected_by_pod = defaultdict(list)
    leads_by_pod = defaultdict(list)

    for u in users:
        pod = (u.pod_name or "").strip()
        if not pod:
            continue
        if u.role == "User":
            expected_by_pod[pod].append(u)
        if u.role == "Team Lead":
            leads_by_pod[pod].append(u)

    submitted_rows = (
        ResourceTable.query.filter(ResourceTable.date == target_date)
        .with_entities(ResourceTable.email, ResourceTable.pod_name)
        .all()
    )
    submitted_by_pod = defaultdict(set)
    for email, pod_name in submitted_rows:
        pod = (pod_name or "").strip()
        em = (email or "").strip().lower()
        if pod and em:
            submitted_by_pod[pod].add(em)

    missing_by_pod = {}
    for pod, expected_users in expected_by_pod.items():
        submitted_emails = submitted_by_pod.get(pod, set())
        missing_users = [u for u in expected_users if (u.email or "").strip().lower() not in submitted_emails]
        if missing_users:
            missing_by_pod[pod] = {
                "team_leads": leads_by_pod.get(pod, []),
                "missing_users": missing_users,
            }

    return missing_by_pod


def _dispatch_user_reminders(target_date: str, stage: str):
    missing_by_pod = _compute_missing_resource_entries(target_date)
    details = []
    emails_sent = 0
    for pod_name, payload in missing_by_pod.items():
        missing_users = payload["missing_users"]
        for user in missing_users:
            title = f"Reminder: Fill Daily Resource Plan ({target_date})"
            message = build_missing_user_message(target_date, APP_TIMEZONE)
            _create_inapp_notification(
                user.email,
                title,
                message,
                category="resource-reminder",
                payload={"date": target_date, "stage": stage, "podName": pod_name},
            )
            sent = _send_email(
                user.email,
                title,
                message,
                metadata={"date": target_date, "stage": stage, "podName": pod_name, "recipientRole": "User"},
            )
            if sent:
                emails_sent += 1
        details.append(
            {
                "podName": pod_name,
                "missingCount": len(missing_users),
                "missingNames": [u.name or u.email for u in missing_users],
            }
        )
    return {"date": target_date, "stage": stage, "emailsSent": emails_sent, "details": details}


def send_resource_planning_missing_notifications(target_date: str, stage: str = "escalation_2200"):
    missing_by_pod = _compute_missing_resource_entries(target_date)
    if not missing_by_pod:
        return {"date": target_date, "stage": stage, "pods": 0, "emailsSent": 0, "details": []}

    details = []
    emails_sent = 0
    for pod_name, payload in missing_by_pod.items():
        missing_users = payload["missing_users"]
        team_leads = payload["team_leads"]
        missing_lines = [
            f"- {u.name} ({u.email})" if u.name else f"- {u.email}" for u in missing_users
        ]
        body = build_teamlead_escalation_message(pod_name, target_date, missing_lines, APP_TIMEZONE)
        subject = f"[Action Required] Missing Daily Resource Planning - {pod_name} - {target_date}"

        sent_to = []
        for lead in team_leads:
            if not lead.email:
                continue
            _create_inapp_notification(
                lead.email,
                subject,
                f"{len(missing_users)} team members in {pod_name} have not submitted the plan for {target_date}.",
                category="resource-escalation",
                payload={"date": target_date, "podName": pod_name, "missingNames": [u.name or u.email for u in missing_users], "stage": stage},
            )
            if _send_email(lead.email, subject, body, metadata={"date": target_date, "stage": stage, "podName": pod_name, "recipientRole": "Team Lead"}):
                sent_to.append(lead.email)
                emails_sent += 1

        details.append(
            {
                "podName": pod_name,
                "missingCount": len(missing_users),
                "missingNames": [u.name or u.email for u in missing_users],
                "teamLeadEmails": [tl.email for tl in team_leads if tl.email],
                "sentTo": sent_to,
            }
        )

    return {"date": target_date, "stage": stage, "pods": len(details), "emailsSent": emails_sent, "details": details}


def _stage_due(now_local: datetime, h: int, m: int):
    return now_local.hour > h or (now_local.hour == h and now_local.minute >= m)


def _is_stage_dispatched(target_date: str, stage: str) -> bool:
    return (
        ReminderDispatchLog.query.filter_by(target_date=target_date, stage=stage).first()
        is not None
    )


def _mark_stage_dispatched(target_date: str, stage: str, summary):
    row = ReminderDispatchLog(
        id=str(uuid.uuid4()),
        target_date=target_date,
        stage=stage,
        summary_json=json.dumps(summary or {}),
    )
    db.session.add(row)
    db.session.commit()


def _resource_reminder_scheduler_loop():
    while True:
        try:
            with app.app_context():
                initialize_rds()
                _prune_old_inapp_notifications()
                now_local = _now_local()
                today = now_local.date().isoformat()
                if _stage_due(now_local, REMINDER_STAGE_1_HOUR, REMINDER_STAGE_1_MINUTE) and not _is_stage_dispatched(today, "reminder_1800"):
                    summary = _dispatch_user_reminders(today, "reminder_1800")
                    _mark_stage_dispatched(today, "reminder_1800", summary)
                    logger.info("Resource reminder stage-1 summary: %s", summary)
                if _stage_due(now_local, REMINDER_STAGE_2_HOUR, REMINDER_STAGE_2_MINUTE) and not _is_stage_dispatched(today, "reminder_2130"):
                    summary = _dispatch_user_reminders(today, "reminder_2130")
                    _mark_stage_dispatched(today, "reminder_2130", summary)
                    logger.info("Resource reminder stage-2 summary: %s", summary)
                is_due = _stage_due(now_local, REMINDER_HOUR_24, REMINDER_MINUTE)
                if is_due and not _is_stage_dispatched(today, "escalation_2200"):
                    summary = send_resource_planning_missing_notifications(today, stage="escalation_2200")
                    _mark_stage_dispatched(today, "escalation_2200", summary)
                    logger.info("Resource reminder escalation summary: %s", summary)
        except Exception as e:
            logger.error("Resource reminder scheduler error: %s", e)
        time.sleep(60)


def start_resource_reminder_scheduler():
    global _resource_reminder_thread_started
    if _resource_reminder_thread_started:
        return
    t = threading.Thread(target=_resource_reminder_scheduler_loop, daemon=True, name="resource-reminder")
    t.start()
    _resource_reminder_thread_started = True
    logger.info(
        "Started resource reminder scheduler at %02d:%02d %s",
        REMINDER_HOUR_24,
        REMINDER_MINUTE,
        APP_TIMEZONE,
    )


# -----------------------
# Performance (RBAC)
# -----------------------
@app.route("/api/performance", methods=["GET"])
@jwt_required()
def get_performance():
    initialize_rds()

    identity = get_jwt_identity()          # email from token
    role = (get_jwt() or {}).get("role", "User")

    # optional email query param (Admin / Manager / Team Lead may narrow to one user)
    req_email = request.args.get("email")

    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    start_dt = _parse_date(start_date) if start_date else None
    end_dt = _parse_date(end_date) if end_date else None

    q = DailyTracker.query

    # Server-side enforcement of visibility (JWT only — never trust client role query params)
    if role == "User":
        q = q.filter(DailyTracker.email == identity)

    elif role in ["Manager", "Team Lead"]:
        key = user_key_from_email(identity)
        allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
        if not allowed_pods:
            return jsonify({"status": "success", "data": []}), 200
        q = q.filter(DailyTracker.pod_name.in_(allowed_pods))
        if req_email:
            q = q.filter(DailyTracker.email == req_email)

    elif role in ("Admin", "Internal Admin"):
        if req_email:
            q = q.filter(DailyTracker.email == req_email)

    else:
        q = q.filter(DailyTracker.email == identity)

    if start_dt:
        q = q.filter(DailyTracker.submitted_at >= start_dt)
    if end_dt:
        q = q.filter(DailyTracker.submitted_at <= (end_dt + timedelta(days=1) - timedelta(seconds=1)))

    row_limit = 10000 if (start_dt or end_dt) else 2000
    entries = q.order_by(DailyTracker.submitted_at.desc()).limit(row_limit).all()

    return jsonify(
        {
            "status": "success",
            "data": [
                {
                    "id": e.id,
                    "email": e.email,
                    "podName": e.pod_name,
                    "product": e.product,
                    "projectName": e.project_name,
                    "natureOfWork": e.nature_of_work,
                    "task": e.task,
                    "hours": float(e.dedicated_hours) if e.dedicated_hours is not None else None,
                    "dedicatedHours": float(e.dedicated_hours) if e.dedicated_hours is not None else None,
                    "submitted_at": e.submitted_at.isoformat() if e.submitted_at else None,
                    "submittedAt": e.submitted_at.isoformat() if e.submitted_at else None,
                }
                for e in entries
            ],
        }
    ), 200

# -----------------------
# Tracker submit (JWT protected) ✅ force email from token
# -----------------------
@jwt_required()
def submit_tracker():
    initialize_rds()
    data = request.json or {}

    identity = get_jwt_identity()
    email = identity  # ✅ lock submitter

    mode = data.get("modeOfFunctioning")
    pod = data.get("podName")
    product = data.get("product")
    tracker_date = data.get("date")
    projects = data.get("projects") or []

    # Create an entry for EACH project
    created_ids = []
    for proj in projects:
        # Helper to convert empty strings to None for numeric fields
        def to_numeric(val):
            if val is None or val == '' or val == 'undefined':
                return None
            try:
                return float(val)
            except (ValueError, TypeError):
                return None
        
        def to_text(val):
            if val is None or val == '' or val == 'undefined':
                return None
            return str(val).strip() if str(val).strip() else None
        
        def to_int(val):
            """Convert boolean to int (0 or 1) for numeric columns"""
            # Handle boolean first (before None check, since None is also falsy)
            if isinstance(val, bool):
                return 1 if val else 0
            # Handle None, empty strings, undefined
            if val is None or val == '' or val == 'undefined':
                return 0  # Default to 0 for false values
            # Try to convert to int
            try:
                result = int(val)
                return result
            except (ValueError, TypeError):
                return 0  # Default to 0 on error
        
        entry = DailyTracker(
            id=str(uuid.uuid4()),
            email=email,
            date=tracker_date or "",
            mode_of_functioning=mode,
            pod_name=pod,
            product=product,
            project_name=proj.get("projectName"),
            nature_of_work=proj.get("natureOfWork"),
            task=proj.get("task") or proj.get("subTask"),
            dedicated_hours=to_numeric(proj.get("dedicatedHours")),
            remarks=to_text(
                (
                    (proj.get("remarks") or "").strip()
                    + (
                        f"\nAnomaly reason: {(proj.get('anomalyReason') or '').strip()}"
                        if (proj.get("anomalyReason") or "").strip()
                        else ""
                    )
                ).strip()
            ),

            # AIMS
            conductor_lines=to_numeric(proj.get("conductorLines")),
            number_of_points=to_numeric(proj.get("numberOfPoints")),

            # IVMS
            benchmark_for_task=to_numeric(proj.get("benchmarkForTask")),
            line_miles=to_numeric(proj.get("lineMiles")),
            line_miles_h1v1=to_numeric(proj.get("lineMilesH1V1")),
            dedicated_hours_h1v1=to_numeric(proj.get("dedicatedHoursH1V1")),
            line_miles_h1v0=to_numeric(proj.get("lineMilesH1V0")),
            dedicated_hours_h1v0=to_numeric(proj.get("dedicatedHoursH1V0")),

            # Vendor POC (numeric booleans: 0 or 1)
            tracker_updating=to_int(proj.get("trackerUpdating")),
            data_quality_checking=to_int(proj.get("dataQualityChecking")),
            training_feedback=to_int(proj.get("trainingFeedback")),
            trn_remarks=to_text(proj.get("trnRemarks")),
            documentation=to_int(proj.get("documentation")),
            doc_remark=to_text(proj.get("docRemark")),
            others_misc=to_text(proj.get("othersMisc")),
            updated_in_prod_qc_tracker=proj.get("updatedInProdQCTracker"),

            # ISMS
            site_name=to_text(proj.get("siteName")),
            area_hectares=to_numeric(proj.get("areaHectares")),
            polygon_feature_count=to_numeric(proj.get("polygonFeatureCount")),
            polyline_feature_count=to_numeric(proj.get("polylineFeatureCount")),
            point_feature_count=to_numeric(proj.get("pointFeatureCount")),
            spent_hours_on_above_task=to_numeric(proj.get("spentHoursOnAboveTask")),
            density=to_numeric(proj.get("density")),

            # RSMS
            time_field=to_numeric(proj.get("timeField")),

            metadata_json=json.dumps(data),
        )
        db.session.add(entry)
        created_ids.append(entry.id)
    
    db.session.commit()
    _append_audit(
        action="submit_tracker",
        entity_type="daily_tracker_table",
        entity_id=",".join(created_ids[:5]),
        details={"count": len(created_ids), "date": tracker_date, "podName": pod, "product": product},
        actor_email=identity,
    )
    return jsonify({"status": "success", "count": len(created_ids), "ids": created_ids}), 201



# -----------------------
# Resource table (JWT create + public list)
# -----------------------
@jwt_required()
def create_resource():
    try:
        initialize_rds()
        data = request.json or {}

        identity = get_jwt_identity()
        email = identity  # ✅ lock submitter

        date = data.get("date")
        if not date:
            return jsonify({"status": "error", "message": "date is required"}), 400

        entry = ResourceTable(
            id=str(uuid.uuid4()),
            email=email,
            date=date,
            pod_name=data.get("podName") or data.get("pod_name"),
            mode_of_functioning=data.get("modeOfFunctioning") or data.get("mode_of_functioning"),
            product=data.get("product"),
            project_name=data.get("projectName") or data.get("project_name"),
            nature_of_work=data.get("natureOfWork") or data.get("nature_of_work"),
            task=data.get("task"),
        )

        db.session.add(entry)
        db.session.commit()
        _append_audit(
            action="create_resource_plan",
            entity_type="resource_planning_table",
            entity_id=entry.id,
            details={"email": email, "date": date, "podName": entry.pod_name},
            actor_email=identity,
        )
        return jsonify({"status": "success", "id": entry.id}), 201
    except IntegrityError:
        db.session.rollback()
        return jsonify({"status": "error", "message": "Duplicate entry or constraint error"}), 409
    except Exception as e:
        logger.error(f"Error creating resource entry: {e}")
        db.session.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500

@jwt_required()
def list_resources():
    try:
        initialize_rds()
        identity = get_jwt_identity()
        role = (get_jwt() or {}).get("role", "User")
        req_email = request.args.get("email")
        date_from = request.args.get("date_from")
        date_to = request.args.get("date_to")
        pod_name = request.args.get("pod_name")

        query = ResourceTable.query

        if role == "User":
            query = query.filter_by(email=identity)
        elif role in ("Manager", "Team Lead"):
            key = user_key_from_email(identity)
            allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
            if not allowed_pods:
                return jsonify({"status": "success", "data": []}), 200
            query = query.filter(ResourceTable.pod_name.in_(allowed_pods))
            if req_email:
                query = query.filter_by(email=req_email)
        elif role in ("Admin", "Internal Admin"):
            if req_email:
                query = query.filter_by(email=req_email)
            elif pod_name:
                query = query.filter_by(pod_name=pod_name)
        else:
            query = query.filter_by(email=identity)

        if date_from:
            query = query.filter(ResourceTable.date >= date_from)
        if date_to:
            query = query.filter(ResourceTable.date <= date_to)

        entries = query.order_by(ResourceTable.date.desc()).limit(500).all()
        data = [
            {
                "id": e.id,
                "email": e.email,
                "date": e.date,
                "podName": e.pod_name,
                "modeOfFunctioning": e.mode_of_functioning,
                "product": e.product,
                "projectName": e.project_name,
                "natureOfWork": e.nature_of_work,
                "task": e.task,
                "submitted_at": e.submitted_at.isoformat() if e.submitted_at else None,
            }
            for e in entries
        ]

        return jsonify({"status": "success", "data": data}), 200
    except Exception as e:
        logger.error(f"Error listing resources: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


_MAX_RESOURCE_COPY_ROWS = 80


@jwt_required()
def copy_resource_day():
    """Copy the signed-in user's resource plan rows from one calendar date to another."""
    try:
        initialize_rds()
        data = request.json or {}
        identity = get_jwt_identity()
        from_date = (data.get("fromDate") or data.get("from_date") or "").strip()
        to_date = (data.get("toDate") or data.get("to_date") or "").strip()
        replace = bool(data.get("replace", False))

        if not from_date or not to_date:
            return jsonify({"status": "error", "message": "fromDate and toDate are required"}), 400
        if from_date == to_date:
            return jsonify({"status": "error", "message": "Source and target date must differ"}), 400

        sources = (
            ResourceTable.query.filter_by(email=identity, date=from_date)
            .order_by(ResourceTable.submitted_at.asc())
            .all()
        )
        if not sources:
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": "No plan rows found for that source date",
                        "copied": 0,
                    }
                ),
                404,
            )
        if len(sources) > _MAX_RESOURCE_COPY_ROWS:
            return (
                jsonify(
                    {
                        "status": "error",
                        "message": f"Too many rows to copy (max {_MAX_RESOURCE_COPY_ROWS})",
                        "copied": 0,
                    }
                ),
                400,
            )

        if replace:
            ResourceTable.query.filter_by(email=identity, date=to_date).delete(
                synchronize_session=False
            )

        new_ids = []
        for s in sources:
            entry = ResourceTable(
                id=str(uuid.uuid4()),
                email=identity,
                date=to_date,
                pod_name=s.pod_name,
                mode_of_functioning=s.mode_of_functioning,
                product=s.product,
                project_name=s.project_name,
                nature_of_work=s.nature_of_work,
                task=s.task,
            )
            db.session.add(entry)
            new_ids.append(entry.id)

        db.session.commit()
        _append_audit(
            action="copy_resource_plan_day",
            entity_type="resource_planning_table",
            entity_id=to_date,
            details={
                "fromDate": from_date,
                "toDate": to_date,
                "copied": len(new_ids),
                "replace": replace,
            },
            actor_email=identity,
        )
        return (
            jsonify(
                {
                    "status": "success",
                    "copied": len(new_ids),
                    "ids": new_ids,
                    "replace": replace,
                }
            ),
            200,
        )
    except Exception as e:
        logger.error("Error copying resource day: %s", e)
        db.session.rollback()
        return jsonify({"status": "error", "message": str(e), "copied": 0}), 500


# -----------------------
# Old Data + Filters (combined sources)
# -----------------------
@app.route("/api/daily_activity", methods=["GET"])
@jwt_required()
def get_daily_activity():
    try:
        initialize_rds()

        # Get role and email from JWT claims
        identity = get_jwt_identity()
        claims = get_jwt()
        role = claims.get("role", "User")

        # Optional filters
        pod_name = request.args.get("pod_name")
        product = request.args.get("product")
        project_name = request.args.get("project_name")
        nature_of_work = request.args.get("nature_of_work")
        task = request.args.get("task")

        # Build query from DailyActivity (old data) table
        q = DailyActivity.query

        # ✅ ROLE BASED ACCESS
        if role == "User":
            q = q.filter(DailyActivity.email == identity)

        elif role in ["Manager", "Team Lead"]:
            key = user_key_from_email(identity)
            allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
            if not allowed_pods:
                return jsonify({"status": "success", "data": []}), 200
            q = q.filter(DailyActivity.pod_name.in_(allowed_pods))

            # Optional: if user chooses a pod filter, allow only within allowed pods
            if pod_name:
                if pod_name not in allowed_pods:
                    return jsonify({"status": "success", "data": []}), 200
                q = q.filter(DailyActivity.pod_name == pod_name)

        elif role in ["Admin", "Internal Admin"]:
            if pod_name:
                q = q.filter(DailyActivity.pod_name == pod_name)

        # Apply other filters
        if product:
            q = q.filter(DailyActivity.product == product)
        if project_name:
            q = q.filter(DailyActivity.project_name == project_name)
        if nature_of_work:
            q = q.filter(DailyActivity.nature_of_work == nature_of_work)
        if task:
            q = q.filter(DailyActivity.task == task)

        # Date range filtering
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        if start_date:
            q = q.filter(DailyActivity.activity_date >= start_date)
        if end_date:
            q = q.filter(DailyActivity.activity_date <= end_date)

        entries = q.order_by(DailyActivity.activity_date.desc()).limit(50).all()

        result_data = []
        for e in entries:
            result_data.append({
                "id": e.id,
                "email": e.email,
                "name": e.name,
                "podName": e.pod_name,
                "modeOfFunctioning": e.mode_of_functioning,
                "product": e.product,
                "projectName": e.project_name,
                "natureOfWork": e.nature_of_work,
                "task": e.task,
                "dedicatedHours": float(e.dedicated_hours) if e.dedicated_hours is not None else None,
                "remarks": e.remarks,
                "activityDate": e.activity_date.isoformat() if e.activity_date else None,
            })

        return jsonify({"status": "success", "data": result_data}), 200

    except Exception as e:
        logger.error(f"Error fetching daily_activity: {str(e)}")
        return jsonify({"status": "error", "message": f"Error fetching data: {str(e)}"}), 500

@app.route("/api/daily_activity/filters", methods=["GET"])
@jwt_required()
def get_daily_activity_filters():
    """Get filter values from metadata.json with role-based filtering."""
    try:
        initialize_rds()

        # Load metadata
        base_dir = os.path.dirname(os.path.abspath(__file__))
        metadata_path = os.path.join(base_dir, "metadata.json")
        
        ui_options = {}
        try:
            with open(metadata_path, "r", encoding="utf-8") as f:
                metadata = json.load(f)
                ui_options = metadata.get("uiOptions", {})
        except Exception as e:
            logger.warning(f"Could not load metadata.json: {e}")

        # Get from metadata or empty
        all_products = ui_options.get("products", [])
        all_project_names = ui_options.get("projectNames", [])
        all_nature_of_work = ui_options.get("natureOfWork", [])
        all_tasks = ui_options.get("tasks", [])
        all_pod_names = ui_options.get("podNames", [])

        identity = get_jwt_identity()
        role = (get_jwt() or {}).get("role", "User")
        key = user_key_from_email(identity)

        pod_names = all_pod_names
        if role in ["Manager", "Team Lead"]:
            allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
            if not allowed_pods:
                return jsonify(
                    {
                        "products": [],
                        "projectNames": [],
                        "natureOfWork": [],
                        "tasks": [],
                        "podNames": [],
                    }
                ), 200
            pod_names = allowed_pods

        return jsonify(
            {
                "products": all_products,
                "projectNames": all_project_names,
                "natureOfWork": all_nature_of_work,
                "tasks": all_tasks,
                "podNames": pod_names,
            }
        ), 200

    except Exception as e:
        logger.error(f"Error fetching filters: {str(e)}")
        return jsonify(
            {
                "products": [], 
                "projectNames": [], 
                "natureOfWork": [], 
                "tasks": [], 
                "podNames": []
            }
        ), 200

@app.route("/api/daily_activity/edit", methods=["PUT"])
@jwt_required()
def edit_daily_activity_by_keys():
    role = (get_jwt() or {}).get("role", "User")
    if role not in ["Admin", "Internal Admin"]:
        return jsonify({"status": "error", "message": "Forbidden"}), 403

    data = request.json or {}

    required = ["id"]
    for r in required:
        if not data.get(r):
            return jsonify({"status": "error", "message": f"{r} is required"}), 400

    # Allow all editable fields for Admin/Internal Admin
    all_editable_fields = [
        "pod_name",
        "mode_of_functioning",
        "product",
        "project_name",
        "nature_of_work",
        "task",
        "dedicated_hours",
        "remarks",
    ]

    updates = {k: data[k] for k in all_editable_fields if k in data}
    if not updates:
        return jsonify({"status": "error", "message": "No fields to update"}), 400

    # Try DailyActivity first (old data), then DailyTracker (current data)
    entry = DailyActivity.query.get(data["id"])
    if not entry:
        entry = DailyTracker.query.get(data["id"])
    
    if not entry:
        return jsonify({"status": "error", "message": "Entry not found"}), 404

    for field, value in updates.items():
        setattr(entry, field, value)

    db.session.commit()
    _append_audit(
        action="edit_daily_activity",
        entity_type=entry.__tablename__,
        entity_id=str(data["id"]),
        details={"updates": updates},
        actor_email=get_jwt_identity() or "",
    )
    return jsonify({"status": "success", "message": "Row updated"}), 200

# -----------------------
# API: Team report (POD → individuals, same RBAC as performance)
# -----------------------
@app.route("/api/team-report", methods=["GET"])
@jwt_required()
def api_team_report():
    try:
        initialize_rds()
        identity = get_jwt_identity()
        role = (get_jwt() or {}).get("role", "User")
        req_email = request.args.get("email")

        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")
        start_dt = _parse_date(start_date)
        end_dt = _parse_date(end_date)
        # Empty range means all-time data.
        if start_dt and not end_dt:
            end_dt = datetime.now(timezone.utc)
        elif end_dt and not start_dt:
            start_dt = end_dt - timedelta(days=30)

        q_tracker = DailyTracker.query
        q_activity = DailyActivity.query
        allowed_pods = []

        if role == "User":
            q_tracker = q_tracker.filter(DailyTracker.email == identity)
            q_activity = q_activity.filter(DailyActivity.email == identity)
        elif role in ("Manager", "Team Lead"):
            key = user_key_from_email(identity)
            allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
            if not allowed_pods:
                return jsonify({"status": "success", "data": []}), 200
            q_tracker = q_tracker.filter(DailyTracker.pod_name.in_(allowed_pods))
            q_activity = q_activity.filter(DailyActivity.pod_name.in_(allowed_pods))
            if req_email:
                q_tracker = q_tracker.filter(DailyTracker.email == req_email)
                q_activity = q_activity.filter(DailyActivity.email == req_email)
        elif role in ("Admin", "Internal Admin"):
            if req_email:
                q_tracker = q_tracker.filter(DailyTracker.email == req_email)
                q_activity = q_activity.filter(DailyActivity.email == req_email)
        else:
            q_tracker = q_tracker.filter(DailyTracker.email == identity)
            q_activity = q_activity.filter(DailyActivity.email == identity)

        if start_dt:
            q_tracker = q_tracker.filter(DailyTracker.submitted_at >= start_dt)
            q_activity = q_activity.filter(DailyActivity.activity_date >= start_dt)
        if end_dt:
            day_end = end_dt + timedelta(days=1) - timedelta(seconds=1)
            q_tracker = q_tracker.filter(DailyTracker.submitted_at <= day_end)
            q_activity = q_activity.filter(DailyActivity.activity_date <= day_end)

        tracker_rows = q_tracker.order_by(DailyTracker.submitted_at.desc()).limit(10000).all()
        activity_rows = q_activity.order_by(DailyActivity.activity_date.desc()).limit(10000).all()

        agg = defaultdict(lambda: defaultdict(lambda: {"entries": 0, "totalHours": 0.0}))

        for r in tracker_rows:
            pod = (r.pod_name or "").strip() or "Unassigned"
            em = (r.email or "unknown").strip()
            try:
                h = float(r.dedicated_hours or 0)
            except Exception:
                h = 0.0
            agg[pod][em]["entries"] += 1
            agg[pod][em]["totalHours"] += h

        # Include historical old-data rows so pod report is populated across migrated datasets.
        for r in activity_rows:
            pod = (r.pod_name or "").strip() or "Unassigned"
            if allowed_pods and pod not in allowed_pods:
                continue
            em = (r.email or "unknown").strip()
            try:
                h = float(r.dedicated_hours or 0)
            except Exception:
                h = 0.0
            agg[pod][em]["entries"] += 1
            agg[pod][em]["totalHours"] += h

        emails_flat = {e for members in agg.values() for e in members.keys()}
        users_by_email = {}
        if emails_flat:
            for u in User.query.filter(User.email.in_(list(emails_flat))).all():
                users_by_email[u.email.lower()] = u
                users_by_email[u.email] = u

        pods_out = []
        for pod_name in sorted(agg.keys(), key=lambda x: (1 if x == "Unassigned" else 0, x.lower())):
            members = []
            pod_total = 0.0
            for email_key, v in sorted(agg[pod_name].items(), key=lambda item: -item[1]["totalHours"]):
                pod_total += v["totalHours"]
                u = users_by_email.get(email_key.lower()) or users_by_email.get(email_key)
                display_name = u.name if u else (email_key.split("@")[0] if "@" in email_key else email_key)
                members.append(
                    {
                        "email": email_key,
                        "name": display_name,
                        "entries": v["entries"],
                        "totalHours": round(v["totalHours"], 2),
                        "avgHoursPerEntry": round((v["totalHours"] / v["entries"]) if v["entries"] else 0, 2),
                    }
                )
            pods_out.append(
                {
                    "podName": pod_name,
                    "podTotalHours": round(pod_total, 2),
                    "memberCount": len(members),
                    "members": members,
                }
            )

        return jsonify({"status": "success", "data": pods_out})

    except Exception as e:
        logger.exception("team-report API error")
        return jsonify({"status": "error", "message": str(e)}), 500


def _parse_dates_from_text(question: str):
    """
    Extract up to 2 YYYY-MM-DD dates from question text.
    Returns (from_date, to_date) with chronological ordering.
    """
    matches = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", question or "")
    if not matches:
        return None, None
    if len(matches) == 1:
        return matches[0], None
    a, b = matches[0], matches[1]
    return (a, b) if a <= b else (b, a)


def _chat_scope_tracker_query(identity: str, role: str, requested_email: str = ""):
    q = DailyTracker.query
    if role == "User":
        return q.filter(DailyTracker.email == identity)
    if role in ("Manager", "Team Lead"):
        key = user_key_from_email(identity)
        allowed_pods = TEAM_ACCESS.get(role, {}).get(key, [])
        if not allowed_pods:
            return q.filter(text("1=0"))
        q = q.filter(DailyTracker.pod_name.in_(allowed_pods))
        if requested_email:
            q = q.filter(DailyTracker.email == requested_email)
        return q
    if role in ("Admin", "Internal Admin"):
        if requested_email:
            q = q.filter(DailyTracker.email == requested_email)
        return q
    return q.filter(DailyTracker.email == identity)


def _assistant_reply(
    identity: str,
    role: str,
    question: str,
    from_date: str = "",
    to_date: str = "",
    context_view: str = "",
):
    q_lower = (question or "").strip().lower()
    parsed_from, parsed_to = _parse_dates_from_text(q_lower)
    from_date = (from_date or parsed_from or "").strip()
    to_date = (to_date or parsed_to or "").strip()
    start_dt = _parse_date(from_date) if from_date else None
    end_dt = _parse_date(to_date) if to_date else None
    if start_dt and not end_dt:
        end_dt = datetime.now(timezone.utc)
    if end_dt and not start_dt:
        start_dt = end_dt - timedelta(days=30)

    params = {}
    if from_date:
        params["start_date"] = from_date
    if to_date:
        params["end_date"] = to_date
    export_qs = "&".join([f"{k}={v}" for k, v in params.items()])
    suffix = f"?{export_qs}" if export_qs else ""

    actions = []
    if "export" in q_lower or "download" in q_lower:
        if "variance" in q_lower or "planner" in q_lower:
            if "xlsx" in q_lower or "excel" in q_lower:
                actions.append(
                    {
                        "label": "Download Planner Variance XLSX",
                        "url": f"/api/reports/planner-variance/export.xlsx{suffix}",
                    }
                )
            else:
                actions.append(
                    {
                        "label": "Download Planner Variance CSV",
                        "url": f"/api/reports/planner-variance/export.csv{suffix}",
                    }
                )

    tq = _chat_scope_tracker_query(identity, role)
    if start_dt:
        tq = tq.filter(DailyTracker.submitted_at >= start_dt)
    if end_dt:
        day_end = end_dt + timedelta(days=1) - timedelta(seconds=1)
        tq = tq.filter(DailyTracker.submitted_at <= day_end)
    rows = tq.order_by(DailyTracker.submitted_at.desc()).limit(10000).all()

    total_entries = len(rows)
    total_hours = 0.0
    pods = defaultdict(lambda: {"entries": 0, "hours": 0.0})
    members = set()
    for r in rows:
        pod = (r.pod_name or "").strip() or "Unassigned"
        em = (r.email or "").strip().lower()
        if em:
            members.add(em)
        try:
            h = float(r.dedicated_hours or 0)
        except Exception:
            h = 0.0
        total_hours += h
        pods[pod]["entries"] += 1
        pods[pod]["hours"] += h

    top_pods = sorted(
        [{"podName": k, "entries": v["entries"], "hours": round(v["hours"], 2)} for k, v in pods.items()],
        key=lambda x: x["hours"],
        reverse=True,
    )[:5]
    top_pod_line = ", ".join([f"{p['podName']} ({p['hours']}h)" for p in top_pods]) if top_pods else "No POD data"
    period_label = f"{from_date or 'beginning'} to {to_date or 'today'}"

    context_line = f" Current page context: {context_view}." if context_view else ""
    reply = (
        f"I checked your accessible tracker data for {period_label}.{context_line} "
        f"Entries: {total_entries}, total hours: {round(total_hours, 2)}h, unique members: {len(members)}. "
        f"Top PODs by hours: {top_pod_line}. "
        "You can ask me things like 'export variance csv for 2026-05-01 to 2026-05-08' or "
        "'show summary for this week'."
    )
    return reply, actions


@app.route("/api/chatbot/ask", methods=["POST"])
@jwt_required()
@limiter.limit("30/minute")
def chatbot_ask():
    initialize_rds()
    identity = (get_jwt_identity() or "").strip().lower()
    role = (get_jwt() or {}).get("role", "User")
    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip()
    if not question:
        return jsonify({"status": "error", "message": "question is required"}), 400

    session_id = (data.get("sessionId") or "").strip() or str(uuid.uuid4())
    from_date = (data.get("fromDate") or "").strip()
    to_date = (data.get("toDate") or "").strip()
    context_view = (data.get("contextView") or "").strip()

    reply, actions = _assistant_reply(identity, role, question, from_date, to_date, context_view)
    now = datetime.now(timezone.utc)
    msg_user = ChatbotMessage(
        id=str(uuid.uuid4()),
        session_id=session_id,
        actor_email=identity,
        role="user",
        content=question,
        metadata_json=json.dumps(
            {"fromDate": from_date or None, "toDate": to_date or None, "contextView": context_view or None}
        ),
        created_at=now,
    )
    msg_assistant = ChatbotMessage(
        id=str(uuid.uuid4()),
        session_id=session_id,
        actor_email=identity,
        role="assistant",
        content=reply,
        metadata_json=json.dumps({"actions": actions}),
        created_at=now,
    )
    db.session.add(msg_user)
    db.session.add(msg_assistant)
    db.session.commit()
    return jsonify({"status": "success", "sessionId": session_id, "answer": reply, "actions": actions}), 200


@app.route("/api/chatbot/history", methods=["GET"])
@jwt_required()
def chatbot_history():
    initialize_rds()
    identity = (get_jwt_identity() or "").strip().lower()
    session_id = (request.args.get("sessionId") or "").strip()
    limit = min(max(int(request.args.get("limit", "100")), 1), 200)

    q = ChatbotMessage.query.filter(ChatbotMessage.actor_email == identity)
    if session_id:
        q = q.filter(ChatbotMessage.session_id == session_id)
    rows = q.order_by(ChatbotMessage.created_at.asc()).limit(limit).all()
    data = []
    for r in rows:
        try:
            meta = json.loads(r.metadata_json or "{}")
        except Exception:
            meta = {}
        data.append(
            {
                "id": r.id,
                "sessionId": r.session_id,
                "role": r.role,
                "content": r.content,
                "metadata": meta,
                "createdAt": r.created_at.isoformat() if r.created_at else None,
            }
        )
    return jsonify({"status": "success", "data": data}), 200


@jwt_required()
@limiter.limit("10/minute")
def trigger_missing_resource_notifications():
    initialize_rds()
    if not require_admin_like():
        return jsonify({"status": "error", "message": "Admin/Internal Admin only"}), 403

    data = request.get_json(silent=True) or {}
    target_date = (data.get("date") or _now_local().date().isoformat()).strip()
    summary = send_resource_planning_missing_notifications(target_date)
    _append_audit(
        action="trigger_missing_resource_notifications",
        entity_type="resource_planning",
        entity_id=target_date,
        details=summary,
        actor_email=get_jwt_identity() or "",
    )
    return jsonify({"status": "success", "summary": summary}), 200


@jwt_required()
def get_notification_feed():
    initialize_rds()
    identity = (get_jwt_identity() or "").strip().lower()
    limit = min(max(int(request.args.get("limit", "50")), 1), 200)
    rows = (
        Notification.query.filter(Notification.user_email == identity)
        .order_by(Notification.created_at.desc())
        .limit(limit)
        .all()
    )
    data = [
        {
            "id": r.id,
            "category": r.category,
            "title": r.title,
            "message": r.message,
            "payload": json.loads(r.payload_json or "{}"),
            "isRead": bool(r.is_read),
            "createdAt": r.created_at.isoformat() if r.created_at else None,
            "readAt": r.read_at.isoformat() if r.read_at else None,
        }
        for r in rows
    ]
    return jsonify({"status": "success", "data": data}), 200


@jwt_required()
def get_unread_notification_count():
    initialize_rds()
    identity = (get_jwt_identity() or "").strip().lower()
    count = Notification.query.filter_by(user_email=identity, is_read=False).count()
    return jsonify({"status": "success", "count": count}), 200


@jwt_required()
def mark_notification_read(notification_id):
    initialize_rds()
    identity = (get_jwt_identity() or "").strip().lower()
    row = Notification.query.filter_by(id=notification_id, user_email=identity).first()
    if not row:
        return jsonify({"status": "error", "message": "Notification not found"}), 404
    row.is_read = True
    row.read_at = datetime.now(timezone.utc)
    db.session.commit()
    return jsonify({"status": "success"}), 200


@jwt_required()
def mark_all_notifications_read():
    initialize_rds()
    identity = (get_jwt_identity() or "").strip().lower()
    Notification.query.filter_by(user_email=identity, is_read=False).update(
        {"is_read": True, "read_at": datetime.now(timezone.utc)}
    )
    db.session.commit()
    return jsonify({"status": "success"}), 200


def _rbac_allowed_pods(identity: str, role: str):
    if role in ("Admin", "Internal Admin"):
        return None
    if role in ("Manager", "Team Lead"):
        return TEAM_ACCESS.get(role, {}).get(user_key_from_email(identity), [])
    return []


@app.route("/api/teamlead/compliance", methods=["GET"])
@jwt_required()
def teamlead_compliance():
    initialize_rds()
    identity = get_jwt_identity()
    role = (get_jwt() or {}).get("role", "User")
    target_date = (request.args.get("date") or _now_local().date().isoformat()).strip()

    allowed_pods = _rbac_allowed_pods(identity, role)
    if role not in ("Team Lead", "Manager", "Admin", "Internal Admin"):
        return jsonify({"status": "error", "message": "Forbidden"}), 403
    if isinstance(allowed_pods, list) and not allowed_pods:
        return jsonify({"status": "success", "data": []}), 200

    base_users_q = User.query.filter(User.role == "User", User.pod_name.isnot(None), User.pod_name != "")
    if isinstance(allowed_pods, list):
        base_users_q = base_users_q.filter(User.pod_name.in_(allowed_pods))
    users = base_users_q.order_by(User.pod_name.asc(), User.name.asc()).all()
    submitted = (
        ResourceTable.query.filter(ResourceTable.date == target_date)
        .with_entities(ResourceTable.email, ResourceTable.pod_name, ResourceTable.submitted_at)
        .all()
    )
    submitted_map = {(e.lower(), (p or "").strip()): ts for e, p, ts in submitted if e}

    pods = defaultdict(lambda: {"podName": "", "total": 0, "submitted": 0, "missing": 0, "members": []})
    for u in users:
        pod = (u.pod_name or "").strip() or "Unassigned"
        key = ((u.email or "").lower(), pod)
        was_submitted = key in submitted_map
        pods[pod]["podName"] = pod
        pods[pod]["total"] += 1
        if was_submitted:
            pods[pod]["submitted"] += 1
        else:
            pods[pod]["missing"] += 1
        pods[pod]["members"].append(
            {
                "name": u.name,
                "email": u.email,
                "submitted": was_submitted,
                "submittedAt": submitted_map.get(key).isoformat() if was_submitted and submitted_map.get(key) else None,
            }
        )

    out = []
    for pod_name in sorted(pods.keys()):
        row = pods[pod_name]
        total = max(1, row["total"])
        row["compliancePct"] = round((row["submitted"] * 100.0) / total, 2)
        out.append(row)
    return jsonify({"status": "success", "date": target_date, "data": out}), 200


@app.route("/api/teamlead/followup", methods=["POST"])
@jwt_required()
def teamlead_followup():
    initialize_rds()
    identity = get_jwt_identity()
    role = (get_jwt() or {}).get("role", "User")
    if role not in ("Team Lead", "Manager", "Admin", "Internal Admin"):
        return jsonify({"status": "error", "message": "Forbidden"}), 403

    data = request.get_json(silent=True) or {}
    target_date = (data.get("date") or _now_local().date().isoformat()).strip()
    pod_name = (data.get("podName") or "").strip()
    if not pod_name:
        return jsonify({"status": "error", "message": "podName is required"}), 400
    missing_by_pod = _compute_missing_resource_entries(target_date)
    payload = missing_by_pod.get(pod_name, {"missing_users": []})
    missing_users = payload.get("missing_users", [])
    sent = 0
    for u in missing_users:
        title = f"Follow-up: Pending Resource Plan for {target_date}"
        msg = f"Team Lead follow-up: please fill your Daily Resource Planning for {target_date}."
        _create_inapp_notification(u.email, title, msg, category="teamlead-followup", payload={"date": target_date, "podName": pod_name})
        if _send_email(u.email, title, msg, metadata={"date": target_date, "podName": pod_name, "action": "teamlead-followup"}):
            sent += 1
    _append_audit(
        action="teamlead_followup",
        entity_type="pod",
        entity_id=pod_name,
        details={"date": target_date, "missingCount": len(missing_users), "sent": sent},
        actor_email=identity or "",
    )
    return jsonify({"status": "success", "sent": sent, "missingCount": len(missing_users)}), 200


def _variance_rows(date_from: str = "", date_to: str = "", email: str = "", pod_name: str = ""):
    plan_q = ResourceTable.query
    actual_q = DailyTracker.query
    if date_from:
        plan_q = plan_q.filter(ResourceTable.date >= date_from)
        actual_q = actual_q.filter(DailyTracker.date >= date_from)
    if date_to:
        plan_q = plan_q.filter(ResourceTable.date <= date_to)
        actual_q = actual_q.filter(DailyTracker.date <= date_to)
    if email:
        plan_q = plan_q.filter(ResourceTable.email == email)
        actual_q = actual_q.filter(DailyTracker.email == email)
    if pod_name:
        plan_q = plan_q.filter(ResourceTable.pod_name == pod_name)
        actual_q = actual_q.filter(DailyTracker.pod_name == pod_name)

    return compute_variance_rows(plan_q.all(), actual_q.all())


@app.route("/api/reports/planner-variance", methods=["GET"])
@jwt_required()
def planner_variance_report():
    initialize_rds()
    identity = get_jwt_identity()
    role = (get_jwt() or {}).get("role", "User")
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    email = (request.args.get("email") or "").strip()
    pod_name = (request.args.get("pod_name") or "").strip()
    allowed_pods = _rbac_allowed_pods(identity, role)
    if isinstance(allowed_pods, list):
        if not allowed_pods:
            return jsonify({"status": "success", "data": []}), 200
        if pod_name and pod_name not in allowed_pods:
            return jsonify({"status": "success", "data": []}), 200
        rows = [r for r in _variance_rows(date_from, date_to, email, pod_name) if r["podName"] in allowed_pods]
    elif role == "User":
        rows = _variance_rows(date_from, date_to, identity, pod_name)
    else:
        rows = _variance_rows(date_from, date_to, email, pod_name)
    return jsonify({"status": "success", "data": rows}), 200


def _build_variance_csv(rows):
    sio = io.StringIO()
    writer = csv.DictWriter(sio, fieldnames=["email", "date", "podName", "plannedEntries", "actualHours", "varianceScore", "slaBreach"])
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return sio.getvalue()

def _variance_rows_for_current_request():
    identity = get_jwt_identity()
    role = (get_jwt() or {}).get("role", "User")
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    email = (request.args.get("email") or "").strip()
    pod_name = (request.args.get("pod_name") or "").strip()
    allowed_pods = _rbac_allowed_pods(identity, role)
    if isinstance(allowed_pods, list):
        if not allowed_pods:
            return []
        if pod_name and pod_name not in allowed_pods:
            return []
        return [r for r in _variance_rows(date_from, date_to, email, pod_name) if r["podName"] in allowed_pods]
    if role == "User":
        return _variance_rows(date_from, date_to, identity, pod_name)
    return _variance_rows(date_from, date_to, email, pod_name)


@app.route("/api/reports/planner-variance/export.csv", methods=["GET"])
@jwt_required()
def planner_variance_export_csv():
    rows = _variance_rows_for_current_request()
    csv_data = _build_variance_csv(rows)
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=planner_variance_{_now_local().date().isoformat()}.csv"},
    )


@app.route("/api/reports/planner-variance/export.xlsx", methods=["GET"])
@jwt_required()
def planner_variance_export_xlsx():
    rows = _variance_rows_for_current_request()
    wb = Workbook()
    ws = wb.active
    ws.title = "PlannerVariance"
    headers = ["email", "date", "podName", "plannedEntries", "actualHours", "varianceScore", "slaBreach"]
    ws.append(headers)
    for r in rows:
        ws.append([r.get(h) for h in headers])
    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return Response(
        bio.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=planner_variance_{_now_local().date().isoformat()}.xlsx"},
    )


@app.route("/api/audit-logs", methods=["GET"])
@jwt_required()
def get_audit_logs():
    initialize_rds()
    role = (get_jwt() or {}).get("role", "User")
    if role not in ("Admin", "Internal Admin"):
        return jsonify({"status": "error", "message": "Forbidden"}), 403
    limit = min(max(int(request.args.get("limit", "100")), 1), 500)
    rows = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(limit).all()
    return jsonify(
        {
            "status": "success",
            "data": [
                {
                    "id": r.id,
                    "actorEmail": r.actor_email,
                    "action": r.action,
                    "entityType": r.entity_type,
                    "entityId": r.entity_id,
                    "details": json.loads(r.details_json or "{}"),
                    "createdAt": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ],
        }
    ), 200


@jwt_required()
def insights_anomalies():
    initialize_rds()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    rows = _variance_rows(date_from, date_to)
    return jsonify({"status": "success", "data": detect_anomalies(rows)}), 200


@jwt_required()
def insights_capacity():
    initialize_rds()
    lookback_days = min(max(int(request.args.get("lookback_days", "28")), 7), 120)
    horizon_days = min(max(int(request.args.get("horizon_days", "7")), 1), 14)

    end_local = _now_local().date()
    start_local = end_local - timedelta(days=lookback_days - 1)
    start_text = start_local.isoformat()
    end_text = end_local.isoformat()

    plans = (
        ResourceTable.query.filter(ResourceTable.date >= start_text, ResourceTable.date <= end_text)
        .with_entities(ResourceTable.pod_name, ResourceTable.date)
        .all()
    )
    tracker_rows = (
        DailyTracker.query.filter(DailyTracker.date >= start_text, DailyTracker.date <= end_text)
        .with_entities(DailyTracker.pod_name, DailyTracker.date, DailyTracker.dedicated_hours)
        .all()
    )

    pod_day_actual = defaultdict(lambda: defaultdict(float))
    pod_day_plan = defaultdict(lambda: defaultdict(float))
    for pod_name, dt in plans:
        pod = (pod_name or "").strip() or "Unassigned"
        if dt:
            pod_day_plan[pod][dt] += 1.0
    for pod_name, dt, hrs in tracker_rows:
        pod = (pod_name or "").strip() or "Unassigned"
        if dt:
            try:
                pod_day_actual[pod][dt] += float(hrs or 0)
            except Exception:
                pod_day_actual[pod][dt] += 0.0

    out = []
    all_pods = sorted(set(list(pod_day_actual.keys()) + list(pod_day_plan.keys())))
    for pod in all_pods:
        hist = [pod_day_actual[pod].get((start_local + timedelta(days=i)).isoformat(), 0.0) for i in range(lookback_days)]
        if not hist:
            continue
        mean_hist = sum(hist) / len(hist)
        variance = sum((x - mean_hist) ** 2 for x in hist) / max(1, len(hist))
        std_hist = variance ** 0.5

        weekly_pattern = defaultdict(list)
        for i in range(lookback_days):
            d = start_local + timedelta(days=i)
            weekly_pattern[d.weekday()].append(pod_day_actual[pod].get(d.isoformat(), 0.0))

        forecast = []
        for j in range(1, horizon_days + 1):
            target = end_local + timedelta(days=j)
            wday = target.weekday()
            season_vals = weekly_pattern.get(wday, [])
            season_avg = (sum(season_vals) / len(season_vals)) if season_vals else mean_hist
            recent_7 = hist[-7:] if len(hist) >= 7 else hist
            moving_avg = (sum(recent_7) / len(recent_7)) if recent_7 else mean_hist
            pred = round((0.6 * moving_avg) + (0.4 * season_avg), 2)
            forecast.append({"date": target.isoformat(), "predictedHours": max(0.0, pred)})

        avg_forecast = sum(x["predictedHours"] for x in forecast) / max(1, len(forecast))
        upper = mean_hist + std_hist
        lower = max(0.0, mean_hist - std_hist)
        if avg_forecast > upper and avg_forecast > 0:
            risk = "overload"
        elif avg_forecast < lower:
            risk = "idle"
        else:
            risk = "normal"

        out.append(
            {
                "podName": pod,
                "historicalAvgHours": round(mean_hist, 2),
                "historicalStdHours": round(std_hist, 2),
                "forecastNext7Days": forecast,
                "risk": risk,
            }
        )
    return jsonify({"status": "success", "data": out, "lookbackDays": lookback_days, "horizonDays": horizon_days}), 200


@jwt_required()
def insights_suggestions():
    initialize_rds()
    identity = get_jwt_identity()
    rows = (
        DailyTracker.query.filter(DailyTracker.email == identity)
        .order_by(DailyTracker.submitted_at.desc())
        .limit(30)
        .all()
    )
    projects = []
    tasks = []
    for r in rows:
        if r.project_name and r.project_name not in projects:
            projects.append(r.project_name)
        if r.task and r.task not in tasks:
            tasks.append(r.task)
    return jsonify({"status": "success", "data": {"projects": projects[:5], "tasks": tasks[:5]}}), 200


@jwt_required()
def ai_autofill_suggestions():
    initialize_rds()
    identity = get_jwt_identity()
    window_days = min(max(int(request.args.get("window_days", "14")), 7), 60)
    product_filter = (request.args.get("product") or "").strip()

    start_local = _now_local().date() - timedelta(days=window_days - 1)
    start_text = start_local.isoformat()

    q = DailyTracker.query.filter(DailyTracker.email == identity, DailyTracker.date >= start_text)
    if product_filter:
        q = q.filter(DailyTracker.product == product_filter)
    rows = q.order_by(DailyTracker.submitted_at.desc()).limit(500).all()

    combo_score = defaultdict(float)
    project_score = defaultdict(float)
    task_score = defaultdict(float)
    nature_score = defaultdict(float)
    now_utc = datetime.now(timezone.utc)

    for r in rows:
        project = (r.project_name or "").strip()
        task = (r.task or "").strip()
        nature = (r.nature_of_work or "").strip()
        if not (project or task or nature):
            continue
        age_days = 0.0
        if r.submitted_at:
            age_days = max(0.0, (now_utc - r.submitted_at.replace(tzinfo=timezone.utc) if r.submitted_at.tzinfo is None else now_utc - r.submitted_at).total_seconds() / 86400.0)
        weight = 1.0 / (1.0 + (age_days / 7.0))
        combo_score[(project, task, nature)] += weight
        if project:
            project_score[project] += weight
        if task:
            task_score[task] += weight
        if nature:
            nature_score[nature] += weight

    combos = [
        {"projectName": k[0], "task": k[1], "natureOfWork": k[2], "score": round(v, 3)}
        for k, v in sorted(combo_score.items(), key=lambda item: item[1], reverse=True)[:8]
    ]
    top_projects = [k for k, _ in sorted(project_score.items(), key=lambda item: item[1], reverse=True)[:8]]
    top_tasks = [k for k, _ in sorted(task_score.items(), key=lambda item: item[1], reverse=True)[:8]]
    top_natures = [k for k, _ in sorted(nature_score.items(), key=lambda item: item[1], reverse=True)[:8]]

    return jsonify(
        {
            "status": "success",
            "data": {
                "windowDays": window_days,
                "combos": combos,
                "topProjects": top_projects,
                "topTasks": top_tasks,
                "topNatureOfWork": top_natures,
            },
        }
    ), 200


@jwt_required()
def ai_hours_anomaly_check():
    initialize_rds()
    identity = get_jwt_identity()
    data = request.get_json(silent=True) or {}
    projects = data.get("projects") or []
    window_days = min(max(int(data.get("windowDays") or 14), 7), 60)

    start_local = _now_local().date() - timedelta(days=window_days - 1)
    base_rows = (
        DailyTracker.query.filter(DailyTracker.email == identity, DailyTracker.date >= start_local.isoformat())
        .order_by(DailyTracker.submitted_at.desc())
        .limit(500)
        .all()
    )

    baseline_hours = []
    task_map = defaultdict(list)
    for r in base_rows:
        try:
            h = float(r.dedicated_hours or 0)
        except Exception:
            h = 0.0
        baseline_hours.append(h)
        key = ((r.project_name or "").strip().lower(), (r.task or "").strip().lower(), (r.nature_of_work or "").strip().lower())
        task_map[key].append(h)

    avg = (sum(baseline_hours) / len(baseline_hours)) if baseline_hours else 0.0
    var = (sum((x - avg) ** 2 for x in baseline_hours) / len(baseline_hours)) if baseline_hours else 0.0
    std = var ** 0.5

    anomalies = []
    for idx, p in enumerate(projects):
        try:
            hours = float(p.get("dedicatedHours") or 0)
        except Exception:
            hours = 0.0
        project = (p.get("projectName") or "").strip()
        task = (p.get("task") or "").strip()
        nature = (p.get("natureOfWork") or "").strip()
        reason = (p.get("anomalyReason") or "").strip()
        key = (project.lower(), task.lower(), nature.lower())
        local_hist = task_map.get(key, [])
        local_avg = (sum(local_hist) / len(local_hist)) if local_hist else avg

        reasons = []
        if hours <= 0:
            reasons.append("zero_or_negative_hours")
        if hours >= 12:
            reasons.append("very_high_hours")
        if local_avg >= 4 and hours < (0.35 * local_avg):
            reasons.append("sudden_drop_vs_pattern")
        if std > 0 and hours > (avg + (2.5 * std)):
            reasons.append("extreme_high_vs_baseline")
        if std > 0 and hours < max(0, avg - (2.5 * std)):
            reasons.append("extreme_low_vs_baseline")

        if reasons:
            anomalies.append(
                {
                    "index": idx,
                    "projectName": project,
                    "task": task,
                    "natureOfWork": nature,
                    "hours": hours,
                    "reasons": reasons,
                    "needsReason": len(reason) == 0,
                }
            )

    all_reason_provided = all(not a["needsReason"] for a in anomalies)
    return jsonify(
        {
            "status": "success",
            "data": {
                "baselineAvg": round(avg, 2),
                "baselineStd": round(std, 2),
                "anomalies": anomalies,
                "requiresReasonBeforeSubmit": len(anomalies) > 0 and (not all_reason_provided),
            },
        }
    ), 200


_feature_blueprints_registered = False


def register_feature_blueprints():
    global _feature_blueprints_registered
    if _feature_blueprints_registered:
        return
    from routes import (
        create_auth_blueprint,
        create_tracker_blueprint,
        create_resource_blueprint,
        create_insights_blueprint,
        create_notifications_blueprint,
    )

    app.register_blueprint(create_auth_blueprint())
    app.register_blueprint(create_tracker_blueprint())
    app.register_blueprint(create_resource_blueprint())
    app.register_blueprint(create_insights_blueprint())
    app.register_blueprint(create_notifications_blueprint())
    _feature_blueprints_registered = True


register_feature_blueprints()

# -----------------------
# CORS headers
# -----------------------
@app.after_request
def add_cors_headers(response):
    origin = request.headers.get("Origin")
    response.headers["Access-Control-Allow-Origin"] = origin if origin else "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type,Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS,PUT,DELETE"
    response.headers["Access-Control-Allow-Credentials"] = "true"
    return response

# -----------------------
# Run
# -----------------------
if __name__ == "__main__":
    with app.app_context():
        initialize_rds()
    start_resource_reminder_scheduler()
    # Reloader watches too many paths on Windows (e.g. conda site-packages) → restarts + ECONNRESET on /api.
    _reload = os.environ.get("FLASK_USE_RELOADER", "").strip().lower() in ("1", "true", "yes")
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=_reload)
