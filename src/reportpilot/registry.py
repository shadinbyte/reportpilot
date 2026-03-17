"""Imports every ORM model so Base.metadata holds the full schema.

Only Alembic and tests import this module. Feature code must not.
"""

from reportpilot.features.clients import models as clients_models
from reportpilot.features.delivery import models as delivery_models
from reportpilot.features.metrics import models as metrics_models
from reportpilot.features.reports import models as reports_models
from reportpilot.features.sync import models as sync_models

__all__ = [
    "clients_models",
    "delivery_models",
    "metrics_models",
    "reports_models",
    "sync_models",
]
