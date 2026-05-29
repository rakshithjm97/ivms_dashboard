from flask import Blueprint

teamlead_bp = Blueprint("teamlead_bp", __name__)

# This module is intentionally small for now. Route handlers are being migrated
# incrementally from app.py into blueprints while preserving existing API paths.
