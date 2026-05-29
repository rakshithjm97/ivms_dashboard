from flask import Blueprint


def create_auth_blueprint() -> Blueprint:
    bp = Blueprint("auth_bp", __name__)
    from app import login, refresh_token_route, forgot_password, reset_password

    bp.add_url_rule("/api/login", view_func=login, methods=["POST"])
    bp.add_url_rule("/api/refresh", view_func=refresh_token_route, methods=["POST"])
    bp.add_url_rule("/api/forgot-password", view_func=forgot_password, methods=["POST"])
    bp.add_url_rule("/api/reset-password", view_func=reset_password, methods=["POST"])
    return bp
