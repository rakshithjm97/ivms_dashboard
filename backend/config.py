import os


def validate_runtime_config(logger):
    required_for_prod = ["JWT_SECRET_KEY"]
    missing = [k for k in required_for_prod if not os.environ.get(k)]
    if missing:
        logger.warning("Missing recommended env vars: %s", ", ".join(missing))

    if os.environ.get("FLASK_ENV", "").lower() == "production":
        if not os.environ.get("SMTP_HOST"):
            logger.warning("SMTP_HOST is not set in production; email notifications will be skipped.")
