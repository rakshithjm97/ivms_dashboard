from jobs.celery_app import celery_app
from app import app as flask_app, initialize_rds, _dispatch_user_reminders, send_resource_planning_missing_notifications, _now_local


@celery_app.task(name="resource_reminder.stage1")
def send_stage1(date_text: str | None = None):
    with flask_app.app_context():
        initialize_rds()
        d = date_text or _now_local().date().isoformat()
        return _dispatch_user_reminders(d, "reminder_1800")


@celery_app.task(name="resource_reminder.stage2")
def send_stage2(date_text: str | None = None):
    with flask_app.app_context():
        initialize_rds()
        d = date_text or _now_local().date().isoformat()
        return _dispatch_user_reminders(d, "reminder_2130")


@celery_app.task(name="resource_reminder.escalation")
def send_escalation(date_text: str | None = None):
    with flask_app.app_context():
        initialize_rds()
        d = date_text or _now_local().date().isoformat()
        return send_resource_planning_missing_notifications(d, stage="escalation_2200")
