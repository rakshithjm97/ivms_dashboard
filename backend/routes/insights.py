from flask import Blueprint


def create_insights_blueprint() -> Blueprint:
    bp = Blueprint("insights_bp", __name__)
    from app import (
        insights_anomalies,
        insights_capacity,
        insights_suggestions,
        ai_autofill_suggestions,
        ai_hours_anomaly_check,
    )

    bp.add_url_rule("/api/insights/anomalies", view_func=insights_anomalies, methods=["GET"])
    bp.add_url_rule("/api/insights/pod-capacity", view_func=insights_capacity, methods=["GET"])
    bp.add_url_rule("/api/insights/suggestions", view_func=insights_suggestions, methods=["GET"])
    bp.add_url_rule("/api/ai/autofill-suggestions", view_func=ai_autofill_suggestions, methods=["GET"])
    bp.add_url_rule("/api/ai/hours-anomaly-check", view_func=ai_hours_anomaly_check, methods=["POST"])
    return bp
