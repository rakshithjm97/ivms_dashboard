"""Blueprint route package."""

from .auth import create_auth_blueprint
from .tracker import create_tracker_blueprint
from .resource import create_resource_blueprint
from .insights import create_insights_blueprint
from .notifications import create_notifications_blueprint

__all__ = [
    "create_auth_blueprint",
    "create_tracker_blueprint",
    "create_resource_blueprint",
    "create_insights_blueprint",
    "create_notifications_blueprint",
]
