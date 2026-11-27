from functools import wraps
import time
from datetime import datetime, timedelta, timezone
from io import StringIO
import csv

from flask import Blueprint, current_app, jsonify, Response
from flask_login import current_user, login_required
from sqlalchemy import delete, or_, select

from .extensions import db, socketio
from .models import (
    Alert,
    AuditLog,
    Incident,
    MonitoringObservation,
    NetworkDevice,
    NetworkLink,
    RecoveryVerification,
    Role,
    TopologySnapshot,
    User,
    utcnow,
)
from .network import NetworkEngine
from .auth import require_csrf


api_bp = Blueprint("api", __name__)


@api_bp.before_request
def csrf_guard():
    return require_csrf()


def roles_required(*allowed_roles):
    def decorator(view):
        @wraps(view)
        @login_required
        def guarded(*args, **kwargs):
            if not current_user.is_active:
                return jsonify({"error": "Account is inactive"}), 401
            if not current_user.has_role(*allowed_roles):
                return jsonify({"error": "Insufficient permissions"}), 403
            return view(*args, **kwargs)

        return guarded

    return decorator


@api_bp.get("/health")
def health():
    return jsonify({"status": "ok", "database": "connected"})


@api_bp.get("/network-mode")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def network_mode_status():
    mode = current_app.extensions["friday_network_mode"]
    adapter = current_app.extensions["friday_adapters"][mode]
    return jsonify({"network_mode": adapter.status()})


@api_bp.post("/network-mode/simulation")
@roles_required("ADMINISTRATOR")
def activate_simulation_mode():
    current_app.extensions["friday_network_mode"] = "SIMULATION"
    adapter = current_app.extensions["friday_adapters"]["SIMULATION"]
    return jsonify({"network_mode": adapter.status()})


@api_bp.post("/network-mode/real-network")
@roles_required("ADMINISTRATOR")
def activate_real_network_mode():
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or payload.get("authorization_confirmed") is not True:
        return jsonify({
            "error": "Explicit authorization confirmation is required.",
            "network_mode": current_app.extensions["friday_adapters"]["REAL_NETWORK"].status(),
        }), 400
    return jsonify({
        "error": "Real-network integration is not implemented.",
        "network_mode": current_app.extensions["friday_adapters"]["REAL_NETWORK"].status(),
    }), 501


@api_bp.get("/monitoring/status")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def monitoring_status():
    service = current_app.extensions["friday_monitoring"]
    return jsonify({"monitoring": service.status()})


@api_bp.post("/monitoring/start")
@roles_required("ADMINISTRATOR")
def monitoring_start():
    service = current_app.extensions["friday_monitoring"]
    started = service.start()
    return jsonify({"started": started, "monitoring": service.status()}), 200


@api_bp.post("/monitoring/stop")
@roles_required("ADMINISTRATOR")
def monitoring_stop():
    service = current_app.extensions["friday_monitoring"]
    service.stop()
    return jsonify({"stopped": True, "monitoring": service.status()}), 200


@api_bp.post("/monitoring/check")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def monitoring_check():
    service = current_app.extensions["friday_monitoring"]
    observations = service.check_once()
    return jsonify({"observations": observations}), 200


@api_bp.post("/simulation/failure")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def simulate_failure():
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    component_type = str(payload.get("component_type", "")).strip().upper()
    component_id = str(payload.get("component_id", "")).strip()
    if component_type not in ("DEVICE", "LINK"):
        return jsonify({"error": "Component type must be DEVICE or LINK"}), 400
    if not component_id:
        return jsonify({"error": "Component ID is required"}), 400

    existing = db.session.scalar(
        select(Incident).where(
            Incident.affected_component_type == component_type,
            Incident.affected_component_id == component_id,
            Incident.status.in_((
                "FAILURE_SUSPECTED",
                "FAILURE_CONFIRMED",
                "ALERT_GENERATED",
                "RECOVERING",
                "RECOVERY_FAILED",
                "ADMINISTRATOR_INVESTIGATION",
            )),
        )
    )
    if existing:
        return jsonify({"incident": existing.to_dict(), "duplicate_suppressed": True}), 200

    original_engine = NetworkEngine()
    original_route = original_engine.shortest_path("h1", "h2")

    first_ns = time.perf_counter_ns()
    observed_at = utcnow()

    if component_type == "DEVICE":
        device = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == component_id)
        )
        if device is None:
            return jsonify({"error": "Device not found"}), 404
        device.status = "FAILURE_CONFIRMED"
        category = "DEVICE_OFFLINE"
        severity = "CRITICAL"
    else:
        source, separator, target = component_id.partition("-")
        if not separator:
            return jsonify({"error": "Link ID must use source-target format"}), 400
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == source,
                NetworkLink.target_id == target,
            )
        )
        if link is None:
            link = db.session.scalar(
                select(NetworkLink).where(
                    NetworkLink.source_id == target,
                    NetworkLink.target_id == source,
                )
            )
        if link is None:
            return jsonify({"error": "Link not found"}), 404
        link.status = "FAILURE_CONFIRMED"
        category = "LINK_FAILURE"
        severity = "CRITICAL"

    confirmed_ns = time.perf_counter_ns()

    failover_engine = NetworkEngine()
    recovery_started_ns = confirmed_ns
    route_calculation_started_ns = time.perf_counter_ns()
    ranked_routes = failover_engine.ranked_paths("h1", "h2")
    backup_route_calculated_ns = time.perf_counter_ns()

    backup_route = ranked_routes[0]["path"] if ranked_routes else None
    failover_activated_ns = None
    failover_activation_ms = None
    active_route = None

    if backup_route:
        activation_started_ns = time.perf_counter_ns()
        active_route = backup_route
        current_app.extensions["friday_active_route"] = backup_route
        failover_activated_ns = time.perf_counter_ns()
        failover_activation_ms = (
            failover_activated_ns - activation_started_ns
        ) / 1_000_000
        incident_status = "RECOVERING"
    else:
        incident_status = "RECOVERY_FAILED"

    incident = Incident(
        affected_component_type=component_type,
        affected_component_id=component_id,
        category=category,
        severity=severity,
        status=incident_status,
        original_route=original_route["path"] if original_route["available"] else None,
        backup_route=backup_route,
        active_route=active_route,
        failure_first_observed_at=observed_at,
        failure_confirmed_at=utcnow(),
        failure_first_observed_ns=first_ns,
        failure_confirmed_ns=confirmed_ns,
        detection_ms=(confirmed_ns - first_ns) / 1_000_000,
        recovery_started_ns=recovery_started_ns,
        backup_route_calculated_ns=backup_route_calculated_ns,
        failover_activated_ns=failover_activated_ns,
        route_calculation_ms=(backup_route_calculated_ns - route_calculation_started_ns) / 1_000_000,
        failover_activation_ms=failover_activation_ms,
    )
    db.session.add(incident)
    db.session.flush()
    alert_created_ns = time.perf_counter_ns()
    incident.alert_created_ns = alert_created_ns
    incident.alert_created_at = utcnow()
    incident.alert_generation_ms = (
        alert_created_ns - confirmed_ns
    ) / 1_000_000
    db.session.add(
        Alert(
            incident_id=incident.id,
            category=category,
            severity=severity,
            title=f"{category.replace('_', ' ').title()} detected",
            description=f"{component_type.title()} {component_id} entered a confirmed failure state.",
            affected_component=component_id,
            recommended_action="Investigate the affected component and verify the active backup route.",
            status="OPEN",
        )
    )
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="SIMULATE_FAILURE",
            target_type=component_type,
            target_id=component_id,
            details=f"Created confirmed {category.lower()} incident {incident.id}",
        )
    )
    db.session.commit()
    socketio.emit(
        "friday:event",
        {
            "type": "FAILURE_DETECTED",
            "incident_id": incident.id,
            "component": component_id,
            "status": incident.status,
        },
    )
    return jsonify({"incident": incident.to_dict(), "duplicate_suppressed": False}), 201


@api_bp.get("/incidents")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_incidents():
    incidents = db.session.scalars(
        select(Incident).order_by(Incident.created_at.desc()).limit(100)
    ).all()
    return jsonify({"incidents": [incident.to_dict() for incident in incidents]})


@api_bp.get("/incidents/<int:incident_id>")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_incident(incident_id):
    incident = db.session.get(Incident, incident_id)
    if incident is None:
        return jsonify({"error": "Incident not found"}), 404
    return jsonify({"incident": incident.to_dict()})


@api_bp.post("/incidents/<int:incident_id>/close")
@roles_required("ADMINISTRATOR")
def close_incident(incident_id):
    incident = db.session.get(Incident, incident_id)
    if incident is None:
        return jsonify({"error": "Incident not found"}), 404
    if incident.status not in ("RECOVERY_FAILED", "FAILURE_CONFIRMED", "UNRESOLVED", "RECOVERY_VERIFIED"):
        return jsonify({"error": "Incident cannot be closed from its current state"}), 409
    incident.status = "INCIDENT_CLOSED"
    incident.incident_closed_at = utcnow()
    db.session.commit()
    return jsonify({"incident": incident.to_dict()})


@api_bp.post("/incidents/<int:incident_id>/verify")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def verify_recovery(incident_id):
    incident = db.session.get(Incident, incident_id)
    if incident is None:
        return jsonify({"error": "Incident not found"}), 404
    if incident.status not in ("RECOVERING", "RECOVERY_FAILED"):
        return jsonify({"error": "Incident is not awaiting recovery verification"}), 409

    threshold = max(
        1,
        int(current_app.config.get("RECOVERY_SUCCESS_THRESHOLD", 3)),
    )
    verification_started_ns = time.perf_counter_ns()
    incident.recovery_verification_started_ns = verification_started_ns
    incident.status = "RECOVERING"

    route = incident.active_route or incident.backup_route
    consecutive_successes = 0
    records = []

    engine = NetworkEngine()
    engine.refresh()
    graph = engine.graph()

    for check_number in range(1, threshold + 1):
        successful = False
        details = "Active route is unavailable."

        if route and len(route) >= 2:
            route_nodes_exist = all(graph.has_node(node) for node in route)
            route_edges_exist = all(
                graph.has_edge(route[index], route[index + 1])
                for index in range(len(route) - 1)
            )
            source_to_destination = (
                route_nodes_exist
                and route_edges_exist
                and graph.has_node(route[0])
                and graph.has_node(route[-1])
            )
            if source_to_destination:
                successful = True
                details = "All active-route nodes and links are operational."

        if successful:
            consecutive_successes += 1
        else:
            consecutive_successes = 0
            details = "Active route connectivity check failed."

        record = RecoveryVerification(
            incident_id=incident.id,
            check_number=check_number,
            successful=successful,
            details=details,
        )
        db.session.add(record)
        records.append(record)

    if consecutive_successes >= threshold:
        verified_ns = time.perf_counter_ns()
        incident.status = "RECOVERY_VERIFIED"
        incident.recovery_verified_ns = verified_ns
        incident.recovery_verification_ms = (
            verified_ns - verification_started_ns
        ) / 1_000_000
        incident.total_recovery_ms = (
            verified_ns - incident.failure_first_observed_ns
        ) / 1_000_000
        db.session.add(
            Alert(
                incident_id=incident.id,
                category="NETWORK_RECOVERED",
                severity="RECOVERY",
                title="Network recovery verified",
                description="The active route passed all configured consecutive connectivity checks.",
                affected_component=incident.affected_component_id,
                recommended_action="Close the incident after reviewing the recovery timeline.",
                status="OPEN",
            )
        )
    else:
        incident.status = "RECOVERY_FAILED"
        db.session.add(
            Alert(
                incident_id=incident.id,
                category="RECOVERY_FAILED",
                severity="CRITICAL",
                title="Network recovery failed",
                description="The active route did not pass the configured recovery verification checks.",
                affected_component=incident.affected_component_id,
                recommended_action="Escalate for administrator investigation and attempt another available route.",
                status="OPEN",
            )
        )

    db.session.commit()
    socketio.emit(
        "friday:event",
        {
            "type": "RECOVERY_UPDATED",
            "incident_id": incident.id,
            "status": incident.status,
        },
    )
    return jsonify(
        {
            "incident": incident.to_dict(),
            "verification": [record.to_dict() for record in records],
        }
    ), 200


@api_bp.get("/analytics/trends")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def analytics_trends():
    from flask import request

    try:
        days = min(365, max(1, int(request.args.get("days", "30"))))
    except ValueError:
        return jsonify({"error": "Days must be an integer"}), 400

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    incidents = db.session.scalars(
        select(Incident)
        .where(Incident.created_at >= cutoff)
        .order_by(Incident.created_at.asc())
    ).all()

    severity_distribution = {}
    recovery_trends = {}
    for incident in incidents:
        severity_distribution[incident.severity] = severity_distribution.get(incident.severity, 0) + 1
        date_key = incident.created_at.date().isoformat()
        trend = recovery_trends.setdefault(
            date_key,
            {"incidents": 0, "verified": 0, "failed": 0},
        )
        trend["incidents"] += 1
        if incident.status == "RECOVERY_VERIFIED":
            trend["verified"] += 1
        if incident.status == "RECOVERY_FAILED":
            trend["failed"] += 1

    monitoring = db.session.scalars(
        select(MonitoringObservation)
        .where(MonitoringObservation.observed_at >= cutoff)
        .order_by(MonitoringObservation.observed_at.asc())
    ).all()
    health_history = [
        observation.to_dict()
        for observation in monitoring
    ]

    return jsonify(
        {
            "days": days,
            "severity_distribution": severity_distribution,
            "recovery_trends": recovery_trends,
            "health_history": health_history,
        }
    )


@api_bp.get("/reports/incidents.csv")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def export_incidents_csv():
    incidents = db.session.scalars(
        select(Incident).order_by(Incident.created_at.desc())
    ).all()

    output = StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "incident_id",
        "component_type",
        "component_id",
        "category",
        "severity",
        "status",
        "detection_ms",
        "route_calculation_ms",
        "failover_activation_ms",
        "recovery_verification_ms",
        "total_recovery_ms",
        "created_at",
    ])
    for incident in incidents:
        writer.writerow([
            incident.id,
            incident.affected_component_type,
            incident.affected_component_id,
            incident.category,
            incident.severity,
            incident.status,
            incident.detection_ms,
            incident.route_calculation_ms,
            incident.failover_activation_ms,
            incident.recovery_verification_ms,
            incident.total_recovery_ms,
            incident.created_at.isoformat(),
        ])

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=friday-incidents.csv"},
    )


@api_bp.get("/alerts")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_alerts():
    from flask import request

    status = request.args.get("status")
    category = request.args.get("category")
    statement = select(Alert).order_by(Alert.created_at.desc()).limit(200)
    if status:
        statement = statement.where(Alert.status == status.upper())
    if category:
        statement = statement.where(Alert.category == category.upper())
    alerts = db.session.scalars(statement).all()
    return jsonify({"alerts": [alert.to_dict() for alert in alerts]})


@api_bp.post("/alerts/<int:alert_id>/acknowledge")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def acknowledge_alert(alert_id):
    alert = db.session.get(Alert, alert_id)
    if alert is None:
        return jsonify({"error": "Alert not found"}), 404
    if alert.status == "OPEN":
        alert.status = "ACKNOWLEDGED"
        alert.acknowledged_at = utcnow()
        db.session.commit()
    return jsonify({"alert": alert.to_dict()})


@api_bp.post("/alerts/<int:alert_id>/resolve")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def resolve_alert(alert_id):
    alert = db.session.get(Alert, alert_id)
    if alert is None:
        return jsonify({"error": "Alert not found"}), 404
    alert.status = "RESOLVED"
    alert.resolved_at = utcnow()
    db.session.commit()
    return jsonify({"alert": alert.to_dict()})


@api_bp.get("/recovery/metrics")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def recovery_metrics():
    incidents = db.session.scalars(
        select(Incident).order_by(Incident.created_at.asc())
    ).all()

    def average(values):
        valid = [value for value in values if value is not None]
        return round(sum(valid) / len(valid), 3) if valid else None

    detection_times = [incident.detection_ms for incident in incidents]
    route_times = [incident.route_calculation_ms for incident in incidents]
    failover_times = [incident.failover_activation_ms for incident in incidents]
    successful = [incident for incident in incidents if incident.status == "RECOVERY_VERIFIED"]
    successful_recovery_times = [incident.total_recovery_ms for incident in successful]

    terminal_failures = [
        incident
        for incident in incidents
        if incident.status in ("RECOVERY_FAILED", "RECOVERY_VERIFIED")
    ]
    recovery_success_rate = (
        round(len(successful) / len(terminal_failures) * 100, 2)
        if terminal_failures
        else None
    )

    activated_failovers = [
        incident for incident in incidents if incident.active_route is not None
    ]
    failover_success_rate = (
        round(
            len([
                incident
                for incident in activated_failovers
                if incident.status in ("RECOVERING", "RECOVERY_VERIFIED")
            ]) / len(activated_failovers) * 100,
            2,
        )
        if activated_failovers
        else None
    )

    observed_times = [
        incident.failure_first_observed_at
        for incident in incidents
        if incident.failure_first_observed_at is not None
    ]
    mttf_ms = None
    if len(observed_times) >= 2:
        intervals = [
            (observed_times[index] - observed_times[index - 1]).total_seconds() * 1000
            for index in range(1, len(observed_times))
        ]
        mttf_ms = round(sum(intervals) / len(intervals), 3)

    return jsonify(
        {
            "mttd_ms": average(detection_times),
            "average_detection_ms": average(detection_times),
            "average_route_calculation_ms": average(route_times),
            "average_failover_ms": average(failover_times),
            "mttr_ms": average(successful_recovery_times),
            "mttf_ms": mttf_ms,
            "recovery_success_rate": recovery_success_rate,
            "failover_success_rate": failover_success_rate,
            "successful_recoveries": len(successful),
            "failed_recoveries": len([
                incident
                for incident in incidents
                if incident.status == "RECOVERY_FAILED"
            ]),
            "unfinished_incidents": len([
                incident
                for incident in incidents
                if incident.status not in (
                    "RECOVERY_VERIFIED",
                    "RECOVERY_FAILED",
                    "INCIDENT_CLOSED",
                )
            ]),
        }
    )


@api_bp.get("/recovery/history")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def recovery_history():
    incidents = db.session.scalars(
        select(Incident).order_by(Incident.created_at.desc()).limit(100)
    ).all()
    return jsonify(
        {
            "history": [
                {
                    "incident": incident.to_dict(),
                    "timings": {
                        "detection_ms": incident.detection_ms,
                        "alert_generation_ms": incident.alert_generation_ms,
                        "route_calculation_ms": incident.route_calculation_ms,
                        "failover_activation_ms": incident.failover_activation_ms,
                        "recovery_verification_ms": incident.recovery_verification_ms,
                        "total_recovery_ms": incident.total_recovery_ms,
                    },
                }
                for incident in incidents
            ]
        }
    )


@api_bp.get("/topology")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_topology():
    devices = db.session.scalars(
        select(NetworkDevice).order_by(NetworkDevice.device_id)
    ).all()
    links = db.session.scalars(select(NetworkLink).order_by(NetworkLink.id)).all()
    engine = NetworkEngine()

    primary = engine.shortest_path("h1", "h2")
    routes = engine.all_paths("h1", "h2")

    return jsonify(
        {
            "mode": "SIMULATION",
            "devices": [device.to_dict() for device in devices],
            "links": [link.to_dict() for link in links],
            "primary_route": primary["path"] if primary["available"] else None,
            "active_route": current_app.extensions["friday_active_route"],
            "available_routes": routes["paths"],
        }
    )


@api_bp.post("/topology/devices")
@roles_required("ADMINISTRATOR")
def create_topology_device():
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    device_id = str(payload.get("device_id", "")).strip()
    name = str(payload.get("name", "")).strip()
    device_type = str(payload.get("device_type", "")).strip().upper()
    ip_address = payload.get("ip_address")
    location = payload.get("location")

    if not 1 <= len(device_id) <= 80:
        return jsonify({"error": "Device ID must contain 1 to 80 characters"}), 400
    if not 1 <= len(name) <= 120:
        return jsonify({"error": "Device name must contain 1 to 120 characters"}), 400
    if device_type not in ("HOST", "SERVER", "SWITCH", "ROUTER", "FIREWALL", "ACCESS_POINT"):
        return jsonify({"error": "Unsupported device type"}), 400
    if db.session.scalar(select(NetworkDevice).where(NetworkDevice.device_id == device_id)):
        return jsonify({"error": "Device ID already exists"}), 409

    device = NetworkDevice(
        device_id=device_id,
        name=name,
        device_type=device_type,
        ip_address=str(ip_address).strip() if ip_address else None,
        location=str(location).strip() if location else None,
        status="HEALTHY",
    )
    db.session.add(device)
    db.session.flush()
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="CREATE_DEVICE",
            target_type="NETWORK_DEVICE",
            target_id=device.device_id,
            details=f"Created {device_type} device {name}",
        )
    )
    db.session.commit()
    return jsonify({"device": device.to_dict()}), 201


@api_bp.patch("/topology/devices/<int:device_database_id>")
@roles_required("ADMINISTRATOR")
def update_topology_device(device_database_id):
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    device = db.session.get(NetworkDevice, device_database_id)
    if device is None:
        return jsonify({"error": "Device not found"}), 404

    if "name" in payload:
        name = str(payload["name"]).strip()
        if not 1 <= len(name) <= 120:
            return jsonify({"error": "Device name must contain 1 to 120 characters"}), 400
        device.name = name
    if "device_type" in payload:
        device_type = str(payload["device_type"]).strip().upper()
        if device_type not in ("HOST", "SERVER", "SWITCH", "ROUTER", "FIREWALL", "ACCESS_POINT"):
            return jsonify({"error": "Unsupported device type"}), 400
        device.device_type = device_type
    if "ip_address" in payload:
        device.ip_address = str(payload["ip_address"]).strip() if payload["ip_address"] else None
    if "location" in payload:
        device.location = str(payload["location"]).strip() if payload["location"] else None
    if "status" in payload:
        status = str(payload["status"]).strip().upper()
        if status not in ("HEALTHY", "DEGRADED", "FAILURE_SUSPECTED", "FAILURE_CONFIRMED", "RECOVERING", "RECOVERED", "RECOVERY_FAILED", "UNRESOLVED"):
            return jsonify({"error": "Unsupported device status"}), 400
        device.status = status

    db.session.commit()
    return jsonify({"device": device.to_dict()})


@api_bp.delete("/topology/devices/<int:device_database_id>")
@roles_required("ADMINISTRATOR")
def delete_topology_device(device_database_id):
    device = db.session.get(NetworkDevice, device_database_id)
    if device is None:
        return jsonify({"error": "Device not found"}), 404

    db.session.execute(
        delete(NetworkLink).where(
            or_(NetworkLink.source_id == device.device_id, NetworkLink.target_id == device.device_id)
        )
    )
    db.session.delete(device)
    db.session.commit()
    return jsonify({"deleted": device_database_id})


@api_bp.post("/topology/links")
@roles_required("ADMINISTRATOR")
def create_topology_link():
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    source = str(payload.get("source", "")).strip()
    target = str(payload.get("target", "")).strip()
    weight = payload.get("weight", 1)

    if not source or not target:
        return jsonify({"error": "Source and target are required"}), 400
    if source == target:
        return jsonify({"error": "A link must connect two different devices"}), 400
    if not db.session.get(NetworkDevice, db.session.scalar(select(NetworkDevice.id).where(NetworkDevice.device_id == source))):
        return jsonify({"error": "Source device not found"}), 404
    if not db.session.get(NetworkDevice, db.session.scalar(select(NetworkDevice.id).where(NetworkDevice.device_id == target))):
        return jsonify({"error": "Target device not found"}), 404
    if not isinstance(weight, int) or isinstance(weight, bool) or not 1 <= weight <= 10000:
        return jsonify({"error": "Weight must be an integer from 1 to 10000"}), 400

    existing = db.session.scalar(
        select(NetworkLink).where(
            or_(
                (NetworkLink.source_id == source) & (NetworkLink.target_id == target),
                (NetworkLink.source_id == target) & (NetworkLink.target_id == source),
            )
        )
    )
    if existing:
        return jsonify({"error": "Link already exists"}), 409

    link = NetworkLink(source_id=source, target_id=target, weight=weight, status="HEALTHY")
    db.session.add(link)
    db.session.commit()
    return jsonify({"link": link.to_dict()}), 201


@api_bp.delete("/topology/links/<int:link_id>")
@roles_required("ADMINISTRATOR")
def delete_topology_link(link_id):
    link = db.session.get(NetworkLink, link_id)
    if link is None:
        return jsonify({"error": "Link not found"}), 404
    db.session.delete(link)
    db.session.commit()
    return jsonify({"deleted": link_id})


@api_bp.post("/topology/snapshots")
@roles_required("ADMINISTRATOR")
def save_topology_snapshot():
    from flask import request

    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "FRIDAY Default")).strip()
    if not 1 <= len(name) <= 120:
        return jsonify({"error": "Snapshot name must contain 1 to 120 characters"}), 400

    devices = db.session.scalars(select(NetworkDevice)).all()
    links = db.session.scalars(select(NetworkLink)).all()
    snapshot = TopologySnapshot(
        name=name,
        configuration={
            "devices": [device.to_dict() for device in devices],
            "links": [link.to_dict() for link in links],
        },
    )
    db.session.add(snapshot)
    db.session.commit()
    return jsonify(
        {
            "snapshot": {
                "id": snapshot.id,
                "name": snapshot.name,
                "created_at": snapshot.created_at.isoformat(),
            }
        }
    ), 201


@api_bp.get("/admin/dashboard")
@roles_required("ADMINISTRATOR")
def admin_dashboard():
    return jsonify(
        {
            "system": {
                "mode": "SIMULATION",
                "network_engine": "NOT_INITIALIZED",
                "monitoring": "NOT_STARTED",
                "recovery": "NOT_STARTED",
            },
            "metrics": {
                "total_devices": None,
                "online_devices": None,
                "offline_devices": None,
                "total_links": None,
                "active_links": None,
                "failed_links": None,
                "active_incidents": None,
                "successful_recoveries": None,
                "failed_recoveries": None,
                "average_recovery_ms": None,
                "mttd_ms": None,
                "mttr_ms": None,
                "recovery_success_rate": None,
            },
            "topology": None,
            "activity": [],
            "notifications": [],
        }
    )


@api_bp.get("/admin/audit")
@roles_required("ADMINISTRATOR")
def admin_audit():
    logs = db.session.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(100)
    ).all()
    return jsonify({"events": [log.to_dict() for log in logs]})


@api_bp.get("/admin/users")
@roles_required("ADMINISTRATOR")
def admin_users():
    return jsonify({"users": [user.to_dict() for user in db.session.scalars(select(User)).all()]})


@api_bp.post("/admin/users")
@roles_required("ADMINISTRATOR")
def admin_create_user():
    from flask import request

    from .security import validate_email, validate_password, validate_username

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    username = (payload.get("username") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    password = payload.get("password")
    role_name = payload.get("role")

    for error in (
        validate_username(username),
        validate_email(email),
        validate_password(password),
    ):
        if error:
            return jsonify({"error": error}), 400

    if role_name not in ("ADMINISTRATOR", "SECURITY_ANALYST"):
        return jsonify({"error": "Role must be ADMINISTRATOR or SECURITY_ANALYST"}), 400
    if db.session.scalar(select(User).where(or_(User.username == username, User.email == email))):
        return jsonify({"error": "Username or email already exists"}), 409

    role = db.session.scalar(select(Role).where(Role.name == role_name))
    if role is None:
        return jsonify({"error": "Role is not initialized"}), 503

    user = User(username=username, email=email, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="CREATE_USER",
            target_type="USER",
            target_id=str(user.id),
            details=f"Created {role_name} account {username}",
        )
    )
    db.session.commit()
    return jsonify({"user": user.to_dict()}), 201


@api_bp.patch("/admin/users/<int:user_id>")
@roles_required("ADMINISTRATOR")
def admin_update_user(user_id):
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    user = db.session.get(User, user_id)
    if user is None:
        return jsonify({"error": "User not found"}), 404

    changes = []

    if "role" in payload:
        role_name = payload["role"]
        if role_name not in ("ADMINISTRATOR", "SECURITY_ANALYST"):
            return jsonify({"error": "Role must be ADMINISTRATOR or SECURITY_ANALYST"}), 400
        role = db.session.scalar(select(Role).where(Role.name == role_name))
        if role is None:
            return jsonify({"error": "Role is not initialized"}), 503
        if user.role_id != role.id:
            user.role = role
            changes.append(f"role={role_name}")

    if "active" in payload:
        if not isinstance(payload["active"], bool):
            return jsonify({"error": "Active must be a boolean"}), 400
        if user.active != payload["active"]:
            user.active = payload["active"]
            changes.append(f"active={payload['active']}")

    if changes:
        db.session.add(
            AuditLog(
                actor_id=current_user.id,
                action="UPDATE_USER",
                target_type="USER",
                target_id=str(user.id),
                details=", ".join(changes),
            )
        )
        db.session.commit()

    return jsonify({"user": user.to_dict()})


@api_bp.get("/analyst/status")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def analyst_status():
    return jsonify(
        {
            "mode": "SIMULATION",
            "network_engine": "NOT_INITIALIZED",
        }
    )


@api_bp.get("/analyst/dashboard")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def analyst_dashboard():
    return jsonify(
        {
            "system": {
                "mode": "SIMULATION",
                "network_health": "NOT_INITIALIZED",
                "monitoring": "NOT_STARTED",
            },
            "summary": {
                "critical_alerts": None,
                "active_incidents": None,
                "open_alerts": None,
                "recovered_incidents": None,
            },
            "alerts": [],
            "incidents": [],
            "recovery_history": [],
        }
    )
