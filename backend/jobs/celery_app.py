import os
from celery import Celery


def make_celery() -> Celery:
    broker = os.environ.get("CELERY_BROKER_URL", "redis://localhost:6379/0")
    backend = os.environ.get("CELERY_RESULT_BACKEND", broker)
    app = Celery("daily_tracker_jobs", broker=broker, backend=backend)
    app.conf.update(
        timezone=os.environ.get("APP_TIMEZONE", "Asia/Kolkata"),
        enable_utc=True,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
    )
    return app


celery_app = make_celery()
