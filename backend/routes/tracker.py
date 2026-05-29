from flask import Blueprint


def create_tracker_blueprint() -> Blueprint:
    bp = Blueprint("tracker_bp", __name__)
    from app import submit_tracker

    bp.add_url_rule("/api/tracker", view_func=submit_tracker, methods=["POST"])
    return bp
