"""Authoritative alert creation and deduplication helpers for FRIDAY AI."""

from sqlalchemy import select

from ..extensions import db
from ..models import Alert
from .state import emit_network_event


def create_alert_if_unique(
    *,
    category,
    severity,
    title,
    description,
    affected_component,
    recommended_action,
    incident_id=None,
    status="OPEN",
    emit_event=True,
):
    """Persist an alert only if an active (non-resolved) duplicate does not already exist."""
    existing = db.session.scalar(
        select(Alert).where(
            Alert.category == category,
            Alert.affected_component == affected_component,
            Alert.incident_id == incident_id,
            Alert.status != "RESOLVED",
        )
    )
    if existing is not None:
        return existing, False

    alert = Alert(
        incident_id=incident_id,
        category=category,
        severity=severity,
        title=title,
        description=description,
        affected_component=affected_component,
        recommended_action=recommended_action,
        status=status,
    )
    db.session.add(alert)
    db.session.flush()
    if emit_event:
        emit_network_event(
            "security.alert.created",
            "ALERT",
            alert.id,
            {
                "category": category,
                "severity": severity,
                "affected_component": affected_component,
                "incident_id": incident_id,
                "status": status,
            },
        )
    return alert, True
