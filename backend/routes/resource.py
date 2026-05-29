from flask import Blueprint


def create_resource_blueprint() -> Blueprint:
    bp = Blueprint("resource_bp", __name__)
    from app import copy_resource_day, create_resource, list_resources

    bp.add_url_rule("/api/resource", view_func=create_resource, methods=["POST"])
    bp.add_url_rule("/api/resource", view_func=list_resources, methods=["GET"])
    bp.add_url_rule("/api/resource/copy-day", view_func=copy_resource_day, methods=["POST"])
    return bp
