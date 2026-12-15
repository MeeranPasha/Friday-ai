import uuid
from datetime import timezone

import networkx as nx
from sqlalchemy import func, select

from ..extensions import db, socketio
from ..models import (
    Alert,
    AuditLog,
    Incident,
    IncidentResolution,
    MonitoringObservation,
    NetworkDevice,
    NetworkLink,
    RecoveryVerification,
    SystemSetting,
    utcnow,
)


FAILED_STATES = {
    "OFFLINE",
    "FAILED",
    "FAILURE_CONFIRMED",
    "RECOVERY_FAILED",
    "UNRESOLVED",
}
ACTIVE_INCIDENT_STATES = {
    "FAILURE_SUSPECTED",
    "FAILURE_CONFIRMED",
    "ALERT_GENERATED",
    "RECOVERING",
    "RECOVERY_FAILED",
    "ADMINISTRATOR_INVESTIGATION",
}
AUTO_RESOLVE_SETTING = "auto_resolve_incidents"


def calculate_network_health():
    from flask import current_app

    engine = current_app.extensions["friday_network_engine"]
    engine.refresh()
    graph = engine.graph()
    monitoring = current_app.extensions["friday_monitoring"].status()
    devices = db.session.scalars(select(NetworkDevice)).all()
    links = db.session.scalars(select(NetworkLink)).all()
    incidents = db.session.scalars(
        select(Incident).order_by(Incident.created_at.desc())
    ).all()
    latest_observation = db.session.scalar(
        select(func.max(MonitoringObservation.observed_at))
    )
    latest_recovery = db.session.scalar(
        select(func.max(RecoveryVerification.verified_at)).where(
            RecoveryVerification.successful.is_(True)
        )
    )

    failed_devices = [device for device in devices if device.status in FAILED_STATES]
    unobserved_devices = [
        device for device in devices if device.status in {"UNOBSERVED", "UNKNOWN"}
    ]
    active_device_ids = {
        device.device_id for device in devices if device.status not in FAILED_STATES
    }
    active_links = [
        link
        for link in links
        if link.status not in FAILED_STATES
        and link.administrative_state not in {"DOWN", "SHUTDOWN"}
        and link.source_id in active_device_ids
        and link.target_id in active_device_ids
    ]
    failed_links = [
        link
        for link in links
        if (
            link.status in FAILED_STATES
            or link.administrative_state in {"DOWN", "SHUTDOWN"}
            or link.source_id not in active_device_ids
            or link.target_id not in active_device_ids
        )
    ]
    unobserved_links = [
        link for link in links
        if link.status in {"UNOBSERVED", "UNKNOWN"} or link.administrative_state == "UNKNOWN"
    ]

    active_route = current_app.extensions.get("friday_active_route")
    if not active_route:
        active_route = next(
            (
                incident.active_route
                for incident in incidents
                if incident.active_route and len(incident.active_route) >= 2
            ),
            None,
        )

    topology_connected = graph.number_of_nodes() >= 2 and nx.is_connected(graph)
    connectivity_verified = topology_connected and not unobserved_devices and not unobserved_links
    if active_route and len(active_route) >= 2:
        route_operational = bool(
            all(graph.has_node(node) for node in active_route)
            and all(
                graph.has_edge(active_route[index], active_route[index + 1])
                for index in range(len(active_route) - 1)
            )
        )
        if not route_operational and all(
            graph.has_node(node) for node in (active_route[0], active_route[-1])
        ):
            replacement = engine.shortest_path(active_route[0], active_route[-1])
            if replacement["available"]:
                active_route = replacement["path"]
                current_app.extensions["friday_active_route"] = active_route
                route_operational = True
        connectivity_verified = connectivity_verified and route_operational
    elif graph.number_of_nodes() >= 2:
        if connectivity_verified:
            nodes = sorted(graph.nodes)
            route_result = engine.shortest_path(nodes[0], nodes[-1])
            active_route = route_result["path"] if route_result["available"] else None
    else:
        active_route = None

    active_incidents = [
        incident
        for incident in incidents
        if incident.status != "INCIDENT_CLOSED" and incident.incident_closed_at is None
    ]
    critical_incidents = [
        incident for incident in active_incidents
        if incident.status in ACTIVE_INCIDENT_STATES
        and incident.severity == "CRITICAL"
    ]
    recovering = any(incident.status == "RECOVERING" for incident in active_incidents)

    if not devices:
        status = "UNKNOWN"
        reason = "No network topology is configured."
    elif not active_device_ids or not topology_connected:
        status = "OFFLINE"
        reason = "The configured topology does not form a connected route."
    elif recovering:
        status = "RECOVERING"
        reason = "A recovery operation is awaiting verification."
    elif critical_incidents:
        status = "CRITICAL"
        reason = "An unresolved critical incident affects the network."
    elif failed_devices or failed_links:
        status = "DEGRADED"
        reason = "A simulated or observed component failure exists in the configured topology."
    elif unobserved_devices or unobserved_links:
        status = "UNKNOWN"
        reason = "Topology/configuration is imported, but live device and link connectivity is unobserved."
    else:
        last_observed = latest_observation
        if last_observed is not None and last_observed.tzinfo is None:
            last_observed = last_observed.replace(tzinfo=timezone.utc)
        now = utcnow()
        interval = max(1, int(monitoring.get("interval_seconds") or 1))
        max_age_seconds = max(30, interval * 3)
        monitoring_fresh = bool(
            monitoring.get("running")
            and not monitoring.get("last_error")
            and last_observed
            and (now - last_observed).total_seconds() <= max_age_seconds
        )
        status = "HEALTHY" if monitoring_fresh else "UNKNOWN"
        reason = (
            "Connectivity and monitoring checks are current."
            if monitoring_fresh
            else "Monitoring is stopped, unavailable, or its latest check is stale."
        )

    return {
        "status": status,
        "reason": reason,
        "active_devices": len(active_device_ids),
        "active_device_ids": sorted(active_device_ids),
        "failed_devices": len(failed_devices),
        "failed_device_ids": sorted(device.device_id for device in failed_devices),
        "unobserved_devices": len(unobserved_devices),
        "unobserved_device_ids": sorted(device.device_id for device in unobserved_devices),
        "active_links": len(active_links),
        "active_link_ids": sorted(link.id for link in active_links),
        "failed_links": len(failed_links),
        "failed_link_ids": sorted(link.id for link in failed_links),
        "unobserved_links": len(unobserved_links),
        "unobserved_link_ids": sorted(link.id for link in unobserved_links),
        "topology_connected": topology_connected,
        "connectivity_verified": connectivity_verified,
        "active_route": active_route,
        "active_incidents": [
            {
                "id": incident.id,
                "severity": incident.severity,
                "status": incident.status,
                "component_type": incident.affected_component_type,
                "component_id": incident.affected_component_id,
            }
            for incident in active_incidents
        ],
        "monitoring_running": monitoring.get("running", False),
        "monitoring_status": (
            "ERROR"
            if monitoring.get("last_error")
            else "RUNNING"
            if monitoring.get("running")
            else "STOPPED"
        ),
        "monitoring_last_error": monitoring.get("last_error"),
        "last_monitoring_timestamp": (
            latest_observation.isoformat() if latest_observation else None
        ),
        "last_successful_recovery_timestamp": (
            latest_recovery.isoformat() if latest_recovery else None
        ),
        "calculated_at": utcnow().isoformat(),
    }


def auto_resolve_enabled():
    setting = db.session.get(SystemSetting, AUTO_RESOLVE_SETTING)
    return setting is not None and setting.value.lower() == "true"


def _health_signature(health):
    return (
        health["status"],
        health["active_devices"],
        health["failed_devices"],
        health["active_links"],
        health["failed_links"],
        health["connectivity_verified"],
        tuple(health["active_route"] or []),
        tuple(
            (incident["id"], incident["status"])
            for incident in health["active_incidents"]
        ),
    )


def resolve_incident(incident, method, note, resolved_by_id=None):
    if method not in ("AUTO", "MANUAL"):
        raise ValueError("Unsupported incident resolution method")
    incident.status = "INCIDENT_CLOSED"
    incident.incident_closed_at = utcnow()
    incident.resolution = IncidentResolution(
        method=method,
        note=note,
        resolved_by_id=resolved_by_id,
    )
    for alert in db.session.scalars(
        select(Alert).where(Alert.incident_id == incident.id)
    ).all():
        if alert.status != "RESOLVED":
            alert.status = "RESOLVED"
            alert.resolved_at = utcnow()


def emit_network_event(event_type, entity_type=None, entity_id=None, details=None):
    from flask import current_app

    health = calculate_network_health()
    current_app.extensions["friday_last_network_health"] = _health_signature(health)
    event = {
        "event_id": uuid.uuid4().hex,
        "occurred_at": utcnow().isoformat(),
        "type": event_type,
        "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id is not None else None,
        "details": details or {},
        "network_health": health,
    }
    socketio.emit("friday:event", event, to="authenticated")
    return event


def emit_network_health_if_changed():
    health = calculate_network_health()
    signature = _health_signature(health)
    from flask import current_app

    if current_app.extensions.get("friday_last_network_health") == signature:
        return None
    current_app.extensions["friday_last_network_health"] = signature
    event = {
        "event_id": uuid.uuid4().hex,
        "occurred_at": utcnow().isoformat(),
        "type": "network.health.updated",
        "entity_type": "NETWORK",
        "entity_id": None,
        "details": {},
        "network_health": health,
    }
    socketio.emit("friday:event", event)
    return event


def record_auto_resolution(incident):
    if auto_resolve_enabled():
        note = "Automatically resolved after the active route passed consecutive connectivity checks."
        resolve_incident(incident, "AUTO", note)
        db.session.add(
            AuditLog(
                action="INCIDENT_AUTO_RESOLVED",
                target_type="INCIDENT",
                target_id=str(incident.id),
                details=note,
            )
        )
        return True
    return False
