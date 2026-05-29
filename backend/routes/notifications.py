from flask import Blueprint


def create_notifications_blueprint() -> Blueprint:
    bp = Blueprint("notifications_bp", __name__)
    from app import (
        trigger_missing_resource_notifications,
        get_notification_feed,
        get_unread_notification_count,
        mark_notification_read,
        mark_all_notifications_read,
    )

    bp.add_url_rule(
        "/api/notifications/resource-planning/missing",
        view_func=trigger_missing_resource_notifications,
        methods=["POST"],
    )
    bp.add_url_rule("/api/notifications/feed", view_func=get_notification_feed, methods=["GET"])
    bp.add_url_rule(
        "/api/notifications/unread-count",
        view_func=get_unread_notification_count,
        methods=["GET"],
    )
    bp.add_url_rule(
        "/api/notifications/<notification_id>/read",
        view_func=mark_notification_read,
        methods=["POST"],
    )
    bp.add_url_rule(
        "/api/notifications/mark-all-read",
        view_func=mark_all_notifications_read,
        methods=["POST"],
    )
    return bp
