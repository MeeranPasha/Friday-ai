from functools import wraps
import hashlib
import json
import secrets
import time
import os
from datetime import datetime, timedelta, timezone
from io import StringIO
import csv

from flask import Blueprint, current_app, g, jsonify, request, Response
from flask_login import current_user, login_required
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import selectinload

from .extensions import db
from .models import (
    Alert,
    AuditLog,
    AnomalyPrediction,
    DecisionRecord,
    Incident,
    MLEvaluation,
    MonitoringObservation,
    NetworkDevice,
    NetworkLink,
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    RecoveryVerification,
    Role,
    SystemSetting,
    TopologyHistoryEntry,
    TopologySnapshot,
    TrafficObservation,
    User,
    utcnow,
)
from .auth import require_csrf
from .network.state import (
    AUTO_RESOLVE_SETTING,
    auto_resolve_enabled,
    calculate_network_health,
    emit_network_event,
    record_auto_resolution,
    resolve_incident,
)


api_bp = Blueprint("api", __name__)

FAILED_COMPONENT_STATES = (
    "OFFLINE",
    "FAILED",
    "FAILURE_CONFIRMED",
    "RECOVERY_FAILED",
    "UNRESOLVED",
)
ACTIVE_INCIDENT_STATES = (
    "FAILURE_SUSPECTED",
    "FAILURE_CONFIRMED",
    "ALERT_GENERATED",
    "RECOVERING",
    "RECOVERY_FAILED",
    "ADMINISTRATOR_INVESTIGATION",
)


def _network_engine():
    engine = current_app.extensions.get("friday_network_engine")
    if engine is None:
        raise RuntimeError("The NetworkX engine was not initialized during application startup.")
    if current_app.extensions.get("friday_active_route") is None:
        engine.refresh()
        source, destination = _topology_endpoints(engine)
        if source is not None:
            route = _route_between(engine, source, destination)
            if route["available"]:
                current_app.extensions["friday_active_route"] = route["path"]
    return engine


def _topology_endpoints(engine):
    graph = engine.graph()
    nodes = sorted(graph.nodes)
    if len(nodes) < 2:
        return None, None
    endpoint_types = {
        "HOST", "LAPTOP", "WORKSTATION", "SERVER", "FILE_SERVER",
        "WEB_SERVER", "DNS_SERVER", "DHCP_SERVER", "DATABASE_SERVER",
        "APPLICATION_SERVER", "IP_PHONE", "PRINTER", "CAMERA",
        "IOT_DEVICE", "WIRELESS_LAPTOP", "SMARTPHONE", "TABLET",
        "NAS", "DATACENTRE",
    }
    endpoint_candidates = sorted(
        device_id
        for device_id in nodes
        if graph.nodes[device_id].get("type") in endpoint_types
    )
    if len(endpoint_candidates) >= 2:
        return endpoint_candidates[0], endpoint_candidates[-1]
    endpoints = sorted(node for node in nodes if graph.degree(node) == 1)
    candidates = endpoints if len(endpoints) >= 2 else nodes
    return candidates[0], candidates[-1]


def _route_between(engine, source, destination):
    destination_node = engine.graph().nodes.get(destination, {})
    destination_ip = destination_node.get("ip_address")
    if destination_ip:
        import ipaddress

        parsed = (
            ipaddress.ip_interface(destination_ip).ip
            if "/" in destination_ip
            else ipaddress.ip_address(destination_ip)
        )
        return engine.route_to_destination(source, destination, str(parsed))
    return engine.shortest_path(source, destination)


def _topology_route(engine, ranked=False):
    source, destination = _topology_endpoints(engine)
    if source is None:
        return [] if ranked else {"path": [], "available": False}
    return engine.ranked_paths(source, destination) if ranked else _route_between(engine, source, destination)


def _topology_readiness(engine):
    devices = db.session.scalars(select(NetworkDevice)).all()
    links = db.session.scalars(select(NetworkLink)).all()
    issues = []

    if len(devices) < 2:
        issues.append("Topology must contain at least two devices.")
    if not links:
        issues.append("Topology must contain at least one link.")

    seen_addresses = {}
    for device in devices:
        if not device.ip_address:
            if device.device_type not in {"SWITCH", "HUB", "BRIDGE", "ACCESS_POINT"}:
                issues.append(f"{device.name} has no IP address.")
            continue
        try:
            import ipaddress
            address = ipaddress.ip_interface(device.ip_address).ip
        except ValueError:
            issues.append(f"{device.name} has an invalid IP address.")
            continue
        address_key = str(address)
        if address_key in seen_addresses:
            issues.append(
                f"Duplicate IP address {address_key} is configured on "
                f"{seen_addresses[address_key]} and {device.name}."
            )
        else:
            seen_addresses[address_key] = device.name

    for link in links:
        if link.status in FAILED_COMPONENT_STATES or link.administrative_state in {"DOWN", "SHUTDOWN"}:
            continue

    engine.refresh()
    graph = engine.graph()
    if graph.number_of_nodes() >= 2:
        try:
            import networkx as nx
            if not nx.is_connected(graph):
                issues.append("Topology contains disconnected network segments.")
        except Exception:
            issues.append("Topology graph could not be evaluated.")

    endpoint_types = {
        "HOST", "LAPTOP", "WORKSTATION", "SERVER", "FILE_SERVER",
        "WEB_SERVER", "DNS_SERVER", "DHCP_SERVER", "DATABASE_SERVER",
        "APPLICATION_SERVER", "IP_PHONE", "PRINTER", "CAMERA",
        "IOT_DEVICE", "WIRELESS_LAPTOP", "SMARTPHONE", "TABLET",
        "NAS", "DATACENTRE",
    }
    endpoint_devices = [
        device for device in devices
        if device.device_type in endpoint_types and device.ip_address
    ]
    routes = []
    for source_index, source in enumerate(endpoint_devices):
        for destination in endpoint_devices[source_index + 1:]:
            try:
                import ipaddress
                destination_ip = ipaddress.ip_interface(destination.ip_address).ip
                route = engine.route_to_destination(
                    source.device_id,
                    destination.device_id,
                    str(destination_ip),
                )
            except ValueError:
                route = {"available": False, "path": []}
            if route["available"]:
                routes.append({
                    "source": source.device_id,
                    "destination": destination.device_id,
                    "path": route["path"],
                })
            else:
                issues.append(
                    f"No validated route from {source.name} to {destination.name}."
                )

    return {
        "ready": not issues,
        "issues": issues,
        "validated_routes": routes,
        "device_count": len(devices),
        "link_count": len(links),
    }


@api_bp.after_request
def publish_state_change(response):
    if response.status_code < 200 or response.status_code >= 300:
        return response
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return response

    path = request.path
    event_details = {"method": request.method}
    if path.endswith("/restore") and "/api/topology/links/" in path:
        event_type = "network.link.restored"
        entity_type = "NETWORK_LINK"
        entity_id = path.split("/")[-2]
        data = response.get_json(silent=True) or {}
        event_details.update({
            "status": (data.get("link") or {}).get("status"),
            "restored_incident_ids": [
                incident.get("id")
                for incident in data.get("restored_incidents", [])
            ],
        })
    elif path.startswith("/api/topology/"):
        event_type = "network.topology.updated"
        entity_type = "NETWORK"
        entity_id = None
    elif path == "/api/simulation/failure":
        payload = request.get_json(silent=True) or {}
        component_type = str(payload.get("component_type", "")).upper()
        event_type = "network.link.failed" if component_type == "LINK" else "network.device.status.updated"
        entity_type = component_type or "NETWORK"
        entity_id = payload.get("link_id") or payload.get("component_id")
        data = response.get_json(silent=True) or {}
        incident = data.get("incident") or {}
        event_details.update({
            "incident_id": incident.get("id"),
            "status": incident.get("status"),
        })
    elif path.startswith("/api/incidents/"):
        event_type = "incident.updated"
        entity_type = "INCIDENT"
        entity_id = path.split("/")[3] if len(path.split("/")) > 3 else None
        data = response.get_json(silent=True) or {}
        incident = data.get("incident")
        if incident:
            event_type = (
                "incident.resolved"
                if incident.get("status") == "INCIDENT_CLOSED"
                else "recovery.completed"
                if incident.get("status") == "RECOVERY_VERIFIED"
                else "recovery.failed"
                if incident.get("status") == "RECOVERY_FAILED"
                else "incident.updated"
            )
            event_details["status"] = incident.get("status")
    elif path.startswith("/api/alerts/"):
        event_type = "security.alert.updated"
        entity_type = "ALERT"
        entity_id = path.split("/")[3] if len(path.split("/")) > 3 else None
        data = response.get_json(silent=True) or {}
        event_details["status"] = (data.get("alert") or {}).get("status")
    elif path in ("/api/monitoring/start", "/api/monitoring/stop"):
        event_type = "network.health.updated"
        entity_type = "NETWORK"
        entity_id = None
        data = response.get_json(silent=True) or {}
        event_details["monitoring_running"] = (
            data.get("monitoring") or {}
        ).get("running")
    else:
        return response

    emit_network_event(
        event_type,
        entity_type,
        entity_id,
        details=event_details,
    )
    return response


def _route_contains_link(route, source, target):
    return bool(
        route
        and any(
            {route[index], route[index + 1]} == {source, target}
            for index in range(len(route) - 1)
        )
    )


def _topology_version():
    devices = db.session.scalars(
        select(NetworkDevice).order_by(NetworkDevice.device_id)
    ).all()
    links = db.session.scalars(
        select(NetworkLink).order_by(NetworkLink.id)
    ).all()
    configuration = {
        "devices": [
            {
                "device_id": device.device_id,
                "name": device.name,
                "device_type": device.device_type,
                "ip_address": device.ip_address,
                "location": device.location,
                "position": [device.position_x, device.position_y],
                "properties": device.properties or {},
            }
            for device in devices
        ],
        "links": [
            {
                "id": link.id,
                "source": link.source_id,
                "target": link.target_id,
                "weight": link.weight,
                "connection_type": link.connection_type,
                "source_interface": link.source_interface,
                "target_interface": link.target_interface,
                "bandwidth": link.bandwidth,
                "latency_ms": link.latency_ms,
                "packet_loss": link.packet_loss,
                "administrative_state": link.administrative_state,
            }
            for link in links
        ],
    }
    encoded = json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


ACTIVE_NETWORK_SETTING = "active_network_metadata"


def _get_active_network():
    setting = db.session.get(SystemSetting, ACTIVE_NETWORK_SETTING)
    if setting and setting.value:
        try:
            data = json.loads(setting.value)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    device_count = db.session.scalar(select(func.count(NetworkDevice.id))) or 0
    if device_count == 0:
        return None
    version = _topology_version()
    return {
        "network_id": f"persisted:{version[:12]}",
        "template_id": None,
        "name": "Persisted Network Topology",
        "network_type": "Simulation Network",
        "description": "Active persisted topology in FRIDAY AI.",
        "source": "PERSISTED",
        "version": version,
    }


def _set_active_network(metadata):
    setting = db.session.get(SystemSetting, ACTIVE_NETWORK_SETTING)
    serialized = json.dumps(metadata) if metadata is not None else ""
    if setting is None:
        setting = SystemSetting(key=ACTIVE_NETWORK_SETTING, value=serialized)
        db.session.add(setting)
    else:
        setting.value = serialized
        setting.updated_at = utcnow()


def _cancel_active_runs_for_topology_change(reason):
    manager = current_app.extensions.get("friday_simulation_manager")
    if manager is not None:
        manager.shutdown(wait=True, timeout_seconds=3)
    active_runs = db.session.scalars(
        select(PacketSimulationRun).where(
            PacketSimulationRun.status.in_(("QUEUED", "RUNNING", "PAUSED", "STEPPING", "STOPPING"))
        )
    ).all()
    now = utcnow()
    for run in active_runs:
        run.status = "CANCELLED"
        run.error = reason
        run.completed_at = now
        packets = db.session.scalars(
            select(PacketSimulation).where(
                PacketSimulation.simulation_id == run.simulation_id,
                PacketSimulation.status.not_in(("DELIVERED", "FAILED", "DROPPED", "CANCELLED")),
            )
        ).all()
        for packet in packets:
            packet.status = "CANCELLED"
            packet.drop_reason = "TOPOLOGY_CHANGED"
            packet.completed_at = now
    active_incidents = db.session.scalars(
        select(Incident).where(
            Incident.status != "INCIDENT_CLOSED",
            Incident.incident_closed_at.is_(None),
        )
    ).all()
    for incident in active_incidents:
        incident.status = "INCIDENT_CLOSED"
        incident.incident_closed_at = now
        for alert in db.session.scalars(
            select(Alert).where(
                Alert.incident_id == incident.id,
                Alert.status != "RESOLVED",
            )
        ).all():
            alert.status = "RESOLVED"
            alert.resolved_at = now


def _topology_configuration():
    devices = [
        device.to_dict()
        for device in db.session.scalars(
            select(NetworkDevice).order_by(NetworkDevice.device_id)
        ).all()
    ]
    links = [
        link.to_dict()
        for link in db.session.scalars(
            select(NetworkLink).order_by(NetworkLink.id)
        ).all()
    ]
    for item in devices + links:
        item.pop("status", None)
    return {"devices": devices, "links": links}


def _topology_statuses():
    return {
        "devices": {
            device.device_id: device.status
            for device in db.session.scalars(select(NetworkDevice)).all()
        },
        "links": {
            str(link.id): link.status
            for link in db.session.scalars(select(NetworkLink)).all()
        },
    }


def _topology_history_cursor():
    setting = db.session.get(SystemSetting, "topology_history_cursor")
    if setting is None:
        return 0
    try:
        return int(setting.value)
    except ValueError:
        current_app.logger.error("Invalid topology history cursor in system settings.")
        return 0


def _topology_history_state():
    cursor = _topology_history_cursor()
    return {
        "can_undo": db.session.scalar(
            select(TopologyHistoryEntry.id)
            .where(TopologyHistoryEntry.id <= cursor)
            .limit(1)
        ) is not None,
        "can_redo": db.session.scalar(
            select(TopologyHistoryEntry.id)
            .where(TopologyHistoryEntry.id > cursor)
            .limit(1)
        ) is not None,
    }


def _replace_topology_configuration(configuration, saved_statuses):
    from .network.topology_import import normalize_topology

    if not isinstance(configuration, dict):
        raise ValueError("Topology history configuration is invalid.")
    normalized = normalize_topology(configuration)
    current_devices = {
        device.device_id: device.status
        for device in db.session.scalars(select(NetworkDevice)).all()
    }
    current_links = {
        link.id: link.status
        for link in db.session.scalars(select(NetworkLink)).all()
    }
    saved_statuses = saved_statuses if isinstance(saved_statuses, dict) else {}
    saved_device_statuses = saved_statuses.get("devices")
    saved_device_statuses = saved_device_statuses if isinstance(saved_device_statuses, dict) else {}
    saved_link_statuses = saved_statuses.get("links")
    saved_link_statuses = saved_link_statuses if isinstance(saved_link_statuses, dict) else {}
    saved_device_ids = {
        item.get("device_id"): item.get("id")
        for item in configuration.get("devices", [])
        if isinstance(item, dict)
    }
    saved_link_ids = {
        item.get("id"): item
        for item in configuration.get("links", [])
        if isinstance(item, dict)
    }

    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
    restored_devices = []
    for item in normalized["devices"]:
        device = NetworkDevice(
            device_id=item["device_id"],
            name=item["name"],
            device_type=item["device_type"],
            ip_address=item["ip_address"],
            location=item["location"],
            position_x=item["position_x"],
            position_y=item["position_y"],
            properties=item["properties"],
            status=current_devices.get(
                item["device_id"],
                saved_device_statuses.get(item["device_id"], "UNOBSERVED"),
            ),
        )
        database_id = saved_device_ids.get(item["device_id"])
        if isinstance(database_id, int) and not isinstance(database_id, bool) and database_id > 0:
            device.id = database_id
        restored_devices.append(device)
    db.session.add_all(restored_devices)
    db.session.flush()

    restored_links = []
    for item in normalized["links"]:
        saved = next(
            (
                original
                for original in saved_link_ids.values()
                if {
                    original.get("source"),
                    original.get("target"),
                } == {item["source_id"], item["target_id"]}
            ),
            {},
        )
        link = NetworkLink(
            source_id=item["source_id"],
            target_id=item["target_id"],
            weight=item["weight"],
            status=current_links.get(
                saved.get("id"),
                saved_link_statuses.get(str(saved.get("id")), "UNOBSERVED"),
            ),
            connection_type=item["connection_type"],
            source_interface=item["source_interface"],
            target_interface=item["target_interface"],
            bandwidth=item["bandwidth"],
            queue_capacity=item["queue_capacity"],
            latency_ms=item["latency_ms"],
            packet_loss=item["packet_loss"],
            administrative_state=item["administrative_state"],
        )
        link_id = saved.get("id")
        if isinstance(link_id, int) and not isinstance(link_id, bool) and link_id > 0:
            link.id = link_id
        restored_links.append(link)
    db.session.add_all(restored_links)


def _set_topology_history_cursor(cursor):
    setting = db.session.get(SystemSetting, "topology_history_cursor")
    if setting is None:
        setting = SystemSetting(key="topology_history_cursor", value=str(cursor))
        db.session.add(setting)
    else:
        setting.value = str(cursor)


TOPOLOGY_MUTATION_ENDPOINTS = {
    "api.import_topology",
    "api.create_topology_device",
    "api.update_topology_device",
    "api.delete_topology_device",
    "api.create_topology_link",
    "api.delete_topology_link",
    "api.update_topology_link",
    "api.reset_topology",
    "api.restore_topology_link",
    "api.load_topology_snapshot",
}
TOPOLOGY_HISTORY_ENDPOINTS = {"api.undo_topology", "api.redo_topology"}


def _dashboard_metrics():
    devices = db.session.scalars(select(NetworkDevice.status)).all()
    links = db.session.execute(
        select(NetworkLink.status, NetworkLink.administrative_state)
    ).all()
    incidents = db.session.execute(
        select(Incident.status, Incident.detection_ms, Incident.total_recovery_ms)
    ).all()
    open_alerts = db.session.scalar(
        select(func.count(Alert.id)).where(Alert.status != "RESOLVED")
    ) or 0
    traffic_observation_count = db.session.scalar(select(func.count(TrafficObservation.id))) or 0
    packet_results = db.session.execute(
        select(PacketSimulation.status, PacketSimulation.latency_ms)
    ).all()
    anomaly_count = db.session.scalar(
        select(func.count(AnomalyPrediction.id)).where(
            AnomalyPrediction.classification == "ANOMALOUS"
        )
    ) or 0
    successful_recoveries = db.session.scalar(
        select(func.count(func.distinct(RecoveryVerification.incident_id)))
        .join(Incident, Incident.id == RecoveryVerification.incident_id)
        .where(
            RecoveryVerification.successful.is_(True),
            Incident.status.in_(("RECOVERY_VERIFIED", "INCIDENT_CLOSED")),
        )
    ) or 0

    def average(values):
        measured = [value for value in values if value is not None]
        return round(sum(measured) / len(measured), 3) if measured else None

    failed_recoveries = sum(status == "RECOVERY_FAILED" for status, _, _ in incidents)
    completed_recoveries = successful_recoveries + failed_recoveries
    packet_count_observations = db.session.scalar(
        select(func.count(TrafficObservation.id)).where(
            or_(
                TrafficObservation.packets_sent.is_not(None),
                TrafficObservation.packets_received.is_not(None),
            )
        )
    ) or 0
    return {
        "total_devices": len(devices),
        "online_devices": sum(status not in FAILED_COMPONENT_STATES for status in devices),
        "offline_devices": sum(status in FAILED_COMPONENT_STATES for status in devices),
        "total_links": len(links),
        "active_links": sum(
            status not in FAILED_COMPONENT_STATES and administrative_state == "UP"
            for status, administrative_state in links
        ),
        "failed_links": sum(
            status in FAILED_COMPONENT_STATES or administrative_state != "UP"
            for status, administrative_state in links
        ),
        "active_incidents": sum(status in ACTIVE_INCIDENT_STATES for status, _, _ in incidents),
        "successful_recoveries": successful_recoveries,
        "failed_recoveries": failed_recoveries,
        "average_recovery_ms": average(
            duration for status, _, duration in incidents if status == "RECOVERY_VERIFIED"
        ),
        "mttd_ms": average(detection for _, detection, _ in incidents),
        "mttr_ms": average(
            duration for status, _, duration in incidents
            if status == "RECOVERY_VERIFIED"
        ),
        "recovery_success_rate": (
            round(successful_recoveries / completed_recoveries * 100, 2)
            if completed_recoveries
            else None
        ),
        "open_alerts": open_alerts,
        "packet_count_observations": packet_count_observations,
        "traffic_observation_count": traffic_observation_count,
        "packets_sent": len(packet_results),
        "packets_delivered": sum(status in ("SUCCESS", "DELIVERED") for status, _ in packet_results),
        "packets_dropped": sum(status == "DROPPED" for status, _ in packet_results),
        "packets_failed": sum(status in ("FAILED", "CANCELLED") for status, _ in packet_results),
        "packet_delivery_ratio_pct": (
            round(
                sum(status in ("SUCCESS", "DELIVERED") for status, _ in packet_results)
                / len(packet_results)
                * 100,
                2,
            )
            if packet_results
            else None
        ),
        "packet_loss_ratio_pct": (
            round(sum(status == "DROPPED" for status, _ in packet_results) / len(packet_results) * 100, 2)
            if packet_results
            else None
        ),
        "average_packet_latency_ms": (
            round(
                sum(
                    latency
                    for status, latency in packet_results
                    if status in ("SUCCESS", "DELIVERED")
                )
                / sum(status in ("SUCCESS", "DELIVERED") for status, _ in packet_results),
                3,
            )
            if any(status in ("SUCCESS", "DELIVERED") for status, _ in packet_results)
            else None
        ),
        "detected_anomalies": anomaly_count,
    }


@api_bp.before_request
def csrf_guard():
    response = require_csrf()
    if response is not None:
        return response
    expected_version = request.headers.get("If-Match")
    if (
        request.endpoint in TOPOLOGY_MUTATION_ENDPOINTS | TOPOLOGY_HISTORY_ENDPOINTS
        and expected_version is not None
        and expected_version.strip('"') != _topology_version()
    ):
        return jsonify({
            "error": "Topology changed since it was loaded. Refresh before saving changes.",
            "version": _topology_version(),
        }), 409
    if request.endpoint in TOPOLOGY_MUTATION_ENDPOINTS:
        g.topology_history_before = _topology_configuration()
        g.topology_history_before_statuses = _topology_statuses()
    return None


@api_bp.after_request
def record_topology_history(response):
    if (
        response.status_code < 200
        or response.status_code >= 300
        or request.endpoint not in TOPOLOGY_MUTATION_ENDPOINTS
        or not hasattr(g, "topology_history_before")
    ):
        return response

    after_configuration = _topology_configuration()
    before_configuration = g.topology_history_before
    if before_configuration == after_configuration:
        return response
    after_statuses = _topology_statuses()

    cursor = _topology_history_cursor()
    db.session.execute(
        delete(TopologyHistoryEntry).where(TopologyHistoryEntry.id > cursor)
    )
    entry = TopologyHistoryEntry(
        before_configuration=before_configuration,
        after_configuration=after_configuration,
        before_statuses=g.topology_history_before_statuses,
        after_statuses=after_statuses,
        actor_id=current_user.id if current_user.is_authenticated else None,
    )
    db.session.add(entry)
    db.session.flush()
    _set_topology_history_cursor(entry.id)
    expired_ids = db.session.scalars(
        select(TopologyHistoryEntry.id)
        .order_by(TopologyHistoryEntry.id.desc())
        .offset(100)
    ).all()
    if expired_ids:
        db.session.execute(
            delete(TopologyHistoryEntry).where(TopologyHistoryEntry.id.in_(expired_ids))
        )
    db.session.commit()
    return response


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
    try:
        db.session.execute(select(1))
        return jsonify({"status": "ok", "database": "connected"})
    except Exception:
        current_app.logger.exception("Database readiness check failed")
        return jsonify({"status": "error", "database": "disconnected"}), 503


@api_bp.post("/traffic/observations")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def create_traffic_observation():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400
    source_type = str(payload.get("source_type", "")).strip().upper()
    if source_type not in ("CSV_DATASET", "APPLICATION_LOG"):
        return jsonify({"error": "Unsupported observation source type"}), 400

    integer_fields = ("source_port", "destination_port", "total_forward_packets",
                      "total_backward_packets", "packets_sent", "packets_received",
                      "total_bytes", "tcp_flag_count")
    numeric_fields = ("flow_duration_ms", "packet_size_mean", "packet_size_std",
                      "flow_packet_rate", "flow_byte_rate", "inter_arrival_mean_ms")
    values = {}
    for field in integer_fields:
        value = payload.get(field)
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                return jsonify({"error": f"{field} must be a non-negative integer"}), 400
        values[field] = value
    for field in numeric_fields:
        value = payload.get(field)
        if value is not None:
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
                return jsonify({"error": f"{field} must be a non-negative number"}), 400
        values[field] = float(value) if value is not None else None
    if (
        values["packets_sent"] is not None
        and values["packets_received"] is not None
        and values["packets_received"] > values["packets_sent"]
    ):
        return jsonify({"error": "packets_received cannot exceed packets_sent"}), 400

    source_address = payload.get("source_address")
    destination_address = payload.get("destination_address")
    protocol = payload.get("protocol")
    features = payload.get("features")
    if features is not None and not isinstance(features, dict):
        return jsonify({"error": "features must be a JSON object"}), 400

    observation = TrafficObservation(
        source_type=source_type,
        collection_status=str(payload.get("collection_status", "VALID")).strip().upper(),
        source_address=str(source_address).strip() if source_address else None,
        destination_address=str(destination_address).strip() if destination_address else None,
        protocol=str(protocol).strip().upper() if protocol else None,
        features=features or {},
        **values,
    )
    db.session.add(observation)
    db.session.commit()
    emit_network_event("traffic.observation.created", "TRAFFIC_OBSERVATION", observation.id)
    return jsonify({"observation": observation.to_dict()}), 201


@api_bp.post("/simulation/packets/<packet_id>/flow/predict")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def predict_simulated_packet_flow(packet_id):
    packet = db.session.scalar(
        select(PacketSimulation)
        .join(PacketSimulationRun, PacketSimulationRun.simulation_id == PacketSimulation.simulation_id)
        .where(PacketSimulation.packet_id == packet_id)
    )
    if packet is None:
        return jsonify({"error": "Packet simulation not found"}), 404
    run = db.session.scalar(
        select(PacketSimulationRun).where(
            PacketSimulationRun.simulation_id == packet.simulation_id
        )
    )
    is_admin = current_user.role and current_user.role.name == "ADMINISTRATOR"
    if run is None or (not is_admin and run.owner_id != current_user.id):
        return jsonify({"error": "You do not have access to this packet flow"}), 403
    if packet.status not in {"DELIVERED", "SUCCESS", "FAILED", "DROPPED", "CANCELLED"}:
        return jsonify({"error": "The simulated flow is not completed"}), 409

    duration_ms = max(
        0.0,
        (packet.completed_at - packet.started_at).total_seconds() * 1000,
    )
    delivered = packet.status in {"DELIVERED", "SUCCESS"}
    forward_packets = 1
    reverse_packets = 1 if delivered else 0
    total_bytes = packet.packet_size
    flow_packet_rate = (
        (forward_packets + reverse_packets) * 1000 / duration_ms
        if duration_ms > 0
        else float(forward_packets + reverse_packets)
    )
    flow_byte_rate = (
        total_bytes * 1000 / duration_ms
        if duration_ms > 0
        else float(total_bytes)
    )

    observation = TrafficObservation(
        source_type="SIMULATED_FLOW",
        collection_status="VALID",
        source_address=packet.source_ip,
        destination_address=packet.destination_ip,
        protocol=packet.protocol,
        flow_duration_ms=round(duration_ms, 3),
        total_forward_packets=forward_packets,
        total_backward_packets=reverse_packets,
        packets_sent=forward_packets,
        packets_received=reverse_packets,
        total_bytes=total_bytes,
        packet_size_mean=float(packet.packet_size),
        packet_size_std=0.0,
        flow_packet_rate=round(flow_packet_rate, 6),
        flow_byte_rate=round(flow_byte_rate, 6),
        inter_arrival_mean_ms=round(duration_ms, 3),
        tcp_flag_count=0,
        features={
            "packet_id": packet.packet_id,
            "simulation_id": packet.simulation_id,
            "forwarding_path": packet.forwarding_path or [],
            "drop_reason": packet.drop_reason,
            "completed_from_simulation_engine": True,
        },
    )
    db.session.add(observation)
    db.session.flush()
    db.session.commit()
    db.session.refresh(observation)

    from .ml.service import predict
    try:
        prediction = predict(current_app, observation, "SIMULATED_FLOW")
    except ValueError as error:
        return jsonify({
            "error": str(error),
            "observation": observation.to_dict(),
            "supported": False,
            "message": "This flow was recorded, but the existing Isolation Forest model could not process it.",
        }), 409
    except Exception:
        current_app.logger.exception("Simulated flow prediction failed.")
        return jsonify({"error": "Model prediction failed"}), 500

    db.session.commit()
    return jsonify({
        "flow": observation.to_dict(),
        "prediction": prediction,
        "supported": True,
    }), 200


@api_bp.get("/traffic/observations")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def list_traffic_observations():
    limit = min(500, max(1, int(request.args.get("limit", "100"))))
    observations = db.session.scalars(
        select(TrafficObservation).order_by(TrafficObservation.observed_at.desc()).limit(limit)
    ).all()
    return jsonify({"observations": [observation.to_dict() for observation in observations]})


@api_bp.post("/traffic/observations/<int:observation_id>/predict")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def predict_traffic_observation(observation_id):
    observation = db.session.get(TrafficObservation, observation_id)
    if observation is None:
        return jsonify({"error": "Traffic observation not found"}), 404
    from .ml.service import predict
    try:
        prediction = predict(current_app, observation, "API")
    except ValueError as error:
        return jsonify({"error": str(error)}), 409
    except Exception as error:
        current_app.logger.exception("Isolation Forest prediction failed")
        return jsonify({"error": "Model prediction failed"}), 500
    return jsonify({"prediction": prediction}), 200


@api_bp.get("/ml/status")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def ml_status():
    from .ml.service import status
    return jsonify({"ml": status(current_app)}), 200


@api_bp.get("/ml/datasets/cic-ids2017")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def cic_dataset_inventory():
    from pathlib import Path

    root = Path(current_app.root_path).parent.parent / "MachineLearningCSV"
    if not root.exists():
        root = Path(current_app.instance_path).parent / "MachineLearningCSV"
    files = sorted(path for path in root.rglob("*.csv") if path.is_file()) if root.exists() else []
    return jsonify({
        "folder": str(root),
        "available": bool(files),
        "csv_files": [
            {"name": path.name, "relative_path": str(path.relative_to(root)), "bytes": path.stat().st_size}
            for path in files
        ],
    }), 200


@api_bp.post("/ml/train/cic-ids2017")
@roles_required("ADMINISTRATOR")
def train_cic_ids2017():
    from pathlib import Path
    from .ml.dataset import load_cic_folder
    from .ml.service import train

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        payload = {}
    try:
        contamination = float(payload.get("contamination", 0.05))
        random_seed = int(payload.get("random_seed", 42))
        max_training_rows = int(payload.get("max_training_rows", 300000))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid CIC training parameters"}), 400
    if not 0.001 <= contamination <= 0.5:
        return jsonify({"error": "contamination must be from 0.001 to 0.5"}), 400
    if not 10000 <= max_training_rows <= 1000000:
        return jsonify({"error": "max_training_rows must be from 10000 to 1000000"}), 400

    root = Path(current_app.root_path).parent.parent / "MachineLearningCSV"
    if not root.exists():
        root = Path(current_app.instance_path).parent / "MachineLearningCSV"
    try:
        features, labels, metadata = load_cic_folder(
            root,
            max_training_rows=max_training_rows,
            random_seed=random_seed,
        )
        model_metadata, evaluation = train(
            current_app,
            contamination=contamination,
            random_seed=random_seed,
            dataset=(features, labels, metadata),
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="TRAIN_CIC_IDS2017_MODEL",
        target_type="ML_MODEL",
        target_id=model_metadata["model_version"],
        details=f"Trained Isolation Forest using CIC-IDS2017: {metadata['rows_processed']} records",
    ))
    db.session.commit()
    emit_network_event("ml.model.trained", "ML_MODEL", model_metadata["model_version"])
    return jsonify({
        "model": model_metadata,
        "evaluation": evaluation,
        "dataset": metadata,
    }), 201


@api_bp.post("/ml/train")
@roles_required("ADMINISTRATOR")
def train_ml_model():
    from werkzeug.utils import secure_filename
    from .ml.service import train

    payload = request.get_json(silent=True) if request.is_json else {}
    if not isinstance(payload, dict):
        payload = {}
    contamination = payload.get("contamination", 0.05)
    random_seed = payload.get("random_seed", 42)
    try:
        contamination = float(contamination)
        random_seed = int(random_seed)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid training parameters"}), 400
    if not 0.001 <= contamination <= 0.5:
        return jsonify({"error": "contamination must be from 0.001 to 0.5"}), 400

    uploaded = request.files.get("dataset")
    dataset = None
    if uploaded is not None:
        filename = secure_filename(uploaded.filename or "")
        if not filename.lower().endswith(".csv"):
            return jsonify({"error": "Only CSV dataset uploads are supported"}), 400
        data_directory = os.path.join(current_app.instance_path, "datasets")
        os.makedirs(data_directory, exist_ok=True)
        dataset_path = os.path.join(data_directory, filename)
        uploaded.save(dataset_path)
        if os.path.getsize(dataset_path) > 100 * 1024 * 1024:
            os.remove(dataset_path)
            return jsonify({"error": "Dataset exceeds the 100 MB upload limit"}), 413
        from .ml.dataset import validate_and_load_csv
        try:
            features, labels, metadata = validate_and_load_csv(dataset_path)
        except ValueError as error:
            return jsonify({"error": str(error)}), 400
        metadata["dataset_name"] = filename
        dataset = (features, labels, metadata)

    try:
        model_metadata, evaluation = train(
            current_app,
            contamination=contamination,
            random_seed=random_seed,
            dataset=dataset,
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="TRAIN_ML_MODEL",
        target_type="ML_MODEL",
        target_id=model_metadata["model_version"],
        details=f"Trained Isolation Forest using {model_metadata['dataset_name']}",
    ))
    db.session.commit()
    emit_network_event("ml.model.trained", "ML_MODEL", model_metadata["model_version"])
    return jsonify({"model": model_metadata, "evaluation": evaluation}), 201


@api_bp.get("/ml/evaluations")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def ml_evaluations():
    limit = min(100, max(1, int(request.args.get("limit", "20"))))
    evaluations = db.session.scalars(
        select(MLEvaluation).order_by(MLEvaluation.evaluated_at.desc()).limit(limit)
    ).all()
    return jsonify({"evaluations": [evaluation.to_dict() for evaluation in evaluations]})


@api_bp.get("/ml/predictions")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def ml_predictions():
    limit = min(500, max(1, int(request.args.get("limit", "100"))))
    predictions = db.session.scalars(
        select(AnomalyPrediction).order_by(AnomalyPrediction.predicted_at.desc()).limit(limit)
    ).all()
    return jsonify({"predictions": [prediction.to_dict() for prediction in predictions]})


@api_bp.get("/decisions")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def decision_records():
    limit = min(500, max(1, int(request.args.get("limit", "100"))))
    decisions = db.session.scalars(
        select(DecisionRecord).order_by(DecisionRecord.decided_at.desc()).limit(limit)
    ).all()
    return jsonify({"decisions": [decision.to_dict() for decision in decisions]})


@api_bp.post("/decisions")
@roles_required("ADMINISTRATOR")
def create_decision():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400
    classification = str(payload.get("classification", "")).strip().upper()
    severity = str(payload.get("severity", "")).strip().upper()
    evidence = payload.get("evidence")
    likely_cause = str(payload.get("likely_cause", "")).strip()
    recommended_action = str(payload.get("recommended_action", "")).strip()
    if classification not in ("CONNECTIVITY_FAULT", "TRAFFIC_ANOMALY", "UNKNOWN"):
        return jsonify({"error": "Unsupported decision classification"}), 400
    if severity not in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"):
        return jsonify({"error": "Unsupported decision severity"}), 400
    if evidence is not None and not isinstance(evidence, dict):
        return jsonify({"error": "evidence must be a JSON object"}), 400
    if not likely_cause or not recommended_action:
        return jsonify({"error": "likely_cause and recommended_action are required"}), 400
    record = DecisionRecord(
        event_id=str(payload.get("event_id", "")).strip() or None,
        incident_id=payload.get("incident_id"),
        prediction_id=payload.get("prediction_id"),
        classification=classification,
        severity=severity,
        evidence=evidence or {},
        likely_cause=likely_cause,
        confirmed_cause=str(payload.get("confirmed_cause")).strip() if payload.get("confirmed_cause") else None,
        action_permissions="ADMIN_APPROVAL_REQUIRED" if payload.get("disruptive") is True else "SIMULATION_APPROVED",
        recommended_action=recommended_action,
        decision_outcome=str(payload.get("decision_outcome", "PENDING")).strip().upper(),
    )
    db.session.add(record)
    db.session.commit()
    emit_network_event("decision.created", "DECISION", record.id)
    return jsonify({"decision": record.to_dict()}), 201


@api_bp.get("/network/metrics")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def network_metrics():
    recovery = db.session.scalars(
        select(Incident).order_by(Incident.created_at.asc())
    ).all()
    recovery_times = [
        incident.total_recovery_ms
        for incident in recovery
        if incident.total_recovery_ms is not None
        and incident.status in ("RECOVERY_VERIFIED", "INCIDENT_CLOSED")
    ]

    packet_observations = db.session.scalars(
        select(TrafficObservation).where(
            TrafficObservation.packets_sent.is_not(None),
            TrafficObservation.packets_received.is_not(None),
        )
    ).all()
    packet_loss_values = []
    for observation in packet_observations:
        if (
            observation.packets_sent
            and observation.packets_sent > 0
            and observation.packets_received <= observation.packets_sent
        ):
            loss = (
                (observation.packets_sent - observation.packets_received)
                / observation.packets_sent
                * 100
            )
            packet_loss_values.append(max(0.0, min(100.0, loss)))

    observations = db.session.scalars(
        select(MonitoringObservation).order_by(MonitoringObservation.observed_at.asc())
    ).all()
    failed_states = set(FAILED_COMPONENT_STATES)
    uptime_ms = 0.0
    downtime_ms = 0.0
    grouped = {}
    for observation in observations:
        grouped.setdefault(observation.observed_at.isoformat(), []).append(observation.status)
    timestamps = sorted(grouped)
    availability_pct = None
    for index in range(len(timestamps)):
        if index + 1 >= len(timestamps):
            continue
        start = datetime.fromisoformat(timestamps[index])
        end = datetime.fromisoformat(timestamps[index + 1])
        interval_ms = max(0.0, (end - start).total_seconds() * 1000)
        failed = any(status in failed_states for status in grouped[timestamps[index]])
        if failed:
            downtime_ms += interval_ms
        else:
            uptime_ms += interval_ms
    if uptime_ms + downtime_ms > 0:
        availability_pct = round(uptime_ms / (uptime_ms + downtime_ms) * 100, 3)

    latest_evaluation = db.session.scalar(
        select(MLEvaluation).order_by(MLEvaluation.evaluated_at.desc()).limit(1)
    )

    return jsonify({
        "network": {
            "detection_rate": latest_evaluation.detection_rate if latest_evaluation else None,
            "false_positive_rate": latest_evaluation.false_positive_rate if latest_evaluation else None,
            "packet_loss_pct": (
                round(sum(packet_loss_values) / len(packet_loss_values), 3)
                if packet_loss_values
                else None
            ),
            "downtime_ms": round(downtime_ms, 3) if uptime_ms + downtime_ms > 0 else None,
            "availability_pct": availability_pct,
            "recovery_time_ms": (
                round(sum(recovery_times) / len(recovery_times), 3)
                if recovery_times
                else None
            ),
            "source": {
                "packet_loss": "Persisted sent/received packet counts",
                "availability": "Intervals between persisted monitoring observations",
                "recovery_time": "Persisted verified/closed incident recovery timestamps",
            },
        }
    }), 200


@api_bp.get("/network/health")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def network_health():
    return jsonify({"network_health": calculate_network_health()}), 200


@api_bp.get("/settings/auto-resolve")
@roles_required("ADMINISTRATOR")
def get_auto_resolve_setting():
    return jsonify({"enabled": auto_resolve_enabled()}), 200


@api_bp.put("/settings/auto-resolve")
@roles_required("ADMINISTRATOR")
def update_auto_resolve_setting():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("enabled"), bool):
        return jsonify({"error": "enabled must be a boolean"}), 400
    setting = db.session.get(SystemSetting, AUTO_RESOLVE_SETTING)
    if setting is None:
        setting = SystemSetting(
            key=AUTO_RESOLVE_SETTING,
            value=str(payload["enabled"]).lower(),
        )
        db.session.add(setting)
    else:
        setting.value = str(payload["enabled"]).lower()
        setting.updated_at = utcnow()
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="UPDATE_AUTO_RESOLVE_SETTING",
            target_type="SYSTEM_SETTING",
            target_id=AUTO_RESOLVE_SETTING,
            details=f"Automatic incident resolution set to {payload['enabled']}",
        )
    )
    db.session.commit()
    emit_network_event(
        "system.setting.updated",
        "SYSTEM_SETTING",
        AUTO_RESOLVE_SETTING,
        {"auto_resolve_incidents": payload["enabled"]},
    )
    return jsonify({"enabled": payload["enabled"]}), 200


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


@api_bp.get("/monitoring/observations")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def monitoring_observations():
    limit = min(500, max(1, int(request.args.get("limit", "100"))))
    observations = db.session.scalars(
        select(MonitoringObservation)
        .order_by(MonitoringObservation.observed_at.desc())
        .limit(limit)
    ).all()
    return jsonify({"observations": [item.to_dict() for item in observations]})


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
    try:
        service.stop()
    except TimeoutError as error:
        return jsonify({"error": str(error), "monitoring": service.status()}), 503
    return jsonify({"stopped": True, "monitoring": service.status()}), 200


@api_bp.post("/monitoring/check")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def monitoring_check():
    service = current_app.extensions["friday_monitoring"]
    observations = service.check_once()
    return jsonify({"observations": observations}), 200


from .network.demo_topologies import DEMO_TOPOLOGIES


@api_bp.get("/topology/readiness")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def topology_readiness():
    return jsonify(_topology_readiness(_network_engine())), 200


@api_bp.get("/topology/demos")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def list_topology_demos():
    return jsonify({
        "demos": [
            {
                "id": demo_id,
                "name": demo["name"],
                "network_type": demo.get("network_type", "Simulation Network"),
                "description": demo["description"],
                "device_count": len(demo["devices"]),
                "link_count": len(demo["links"]),
            }
            for demo_id, demo in DEMO_TOPOLOGIES.items()
        ]
    }), 200


@api_bp.post("/topology/demos/<demo_id>/load")
@roles_required("ADMINISTRATOR")
def load_topology_demo(demo_id):
    from .network.topology_import import normalize_topology

    demo = DEMO_TOPOLOGIES.get(demo_id)
    if demo is None:
        return jsonify({"error": "Demo topology not found"}), 404
    topology = normalize_topology({"devices": demo["devices"], "links": demo["links"]})

    _cancel_active_runs_for_topology_change("Cancelled when a new topology was loaded.")
    _cancel_active_runs_for_topology_change("Cancelled when a new topology was imported.")
    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
    db.session.flush()
    devices = [
        NetworkDevice(
            device_id=item["device_id"],
            name=item["name"],
            device_type=item["device_type"],
            ip_address=item["ip_address"],
            location=item["location"],
            status="HEALTHY",
            position_x=item["position_x"],
            position_y=item["position_y"],
            properties=item["properties"],
        )
        for item in topology["devices"]
    ]
    db.session.add_all(devices)
    db.session.flush()
    db.session.add_all([
        NetworkLink(
            source_id=item["source_id"],
            target_id=item["target_id"],
            weight=item["weight"],
            status="HEALTHY",
            connection_type=item["connection_type"],
            source_interface=item["source_interface"],
            target_interface=item["target_interface"],
            bandwidth=item["bandwidth"],
            queue_capacity=item["queue_capacity"],
            latency_ms=item["latency_ms"],
            packet_loss=item["packet_loss"],
            administrative_state="UP",
        )
        for item in topology["links"]
    ])
    db.session.flush()
    version = _topology_version()
    active_network = {
        "network_id": f"demo:{demo_id}",
        "template_id": demo_id,
        "name": demo["name"],
        "network_type": demo.get("network_type", "Simulation Network"),
        "description": demo["description"],
        "source": "DEMO_LIBRARY",
        "version": version,
        "loaded_at": utcnow().isoformat(),
    }
    _set_active_network(active_network)
    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="LOAD_DEMO_TOPOLOGY",
        target_type="NETWORK_TOPOLOGY",
        target_id=demo_id,
        details=f"Loaded {demo['name']} with {len(devices)} devices and {len(topology['links'])} links",
    ))
    db.session.commit()
    current_app.extensions["friday_active_route"] = None
    _network_engine().refresh()
    readiness = _topology_readiness(_network_engine())
    return jsonify({
        "demo": {
            "id": demo_id,
            "name": demo["name"],
            "network_type": demo.get("network_type", "Simulation Network"),
            "description": demo["description"],
        },
        "active_network": active_network,
        "topology": {
            "devices": [device.to_dict() for device in devices],
            "links": [link.to_dict() for link in db.session.scalars(select(NetworkLink)).all()],
            "version": version,
            "active_network": active_network,
        },
        "readiness": readiness,
    }), 200


@api_bp.post("/topology/import")
@roles_required("ADMINISTRATOR")
def import_topology():
    from .network.topology_import import normalize_topology

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A topology JSON object is required."}), 400
    try:
        topology = normalize_topology(payload)
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400

    _cancel_active_runs_for_topology_change("Cancelled when a new topology was imported.")
    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
    db.session.flush()
    devices = [
        NetworkDevice(
            device_id=item["device_id"],
            name=item["name"],
            device_type=item["device_type"],
            ip_address=item["ip_address"],
            location=item["location"],
            status=item["status"],
            position_x=item["position_x"],
            position_y=item["position_y"],
            properties=item["properties"],
        )
        for item in topology["devices"]
    ]
    db.session.add_all(devices)
    db.session.flush()
    db.session.add_all([
        NetworkLink(
            source_id=item["source_id"],
            target_id=item["target_id"],
            weight=item["weight"],
            status=item["status"],
            connection_type=item["connection_type"],
            source_interface=item["source_interface"],
            target_interface=item["target_interface"],
            bandwidth=item["bandwidth"],
            queue_capacity=item["queue_capacity"],
            latency_ms=item["latency_ms"],
            packet_loss=item["packet_loss"],
            administrative_state=item["administrative_state"],
        )
        for item in topology["links"]
    ])
    db.session.flush()
    version = _topology_version()
    _set_active_network({
        "network_id": f"import:{version[:12]}",
        "template_id": None,
        "name": "Imported Network Topology",
        "network_type": "Imported Custom Topology",
        "description": "Topology loaded from JSON.",
        "source": "IMPORT",
        "version": version,
        "loaded_at": utcnow().isoformat(),
    })
    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="IMPORT_TOPOLOGY",
        target_type="NETWORK_TOPOLOGY",
        target_id="JSON",
        details=f"Imported {len(devices)} devices and {len(topology['links'])} links",
    ))
    db.session.commit()
    current_app.extensions["friday_active_route"] = None
    _network_engine().refresh()
    emit_network_event(
        "topology.imported",
        "NETWORK_TOPOLOGY",
        "JSON",
        details={
            "device_count": len(devices),
            "link_count": len(topology["links"]),
            "warnings": topology["warnings"],
        },
    )
    return jsonify({
        "topology": {
            "mode": "SIMULATION",
            "device_count": len(devices),
            "link_count": len(topology["links"]),
        },
        "warnings": topology["warnings"],
    }), 201


@api_bp.get("/simulation/packets")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_packet_simulations():
    try:
        limit = int(request.args.get("limit", "25"))
    except ValueError:
        return jsonify({"error": "limit must be an integer from 1 to 100."}), 400
    if not 1 <= limit <= 100:
        return jsonify({"error": "limit must be an integer from 1 to 100."}), 400
    query = (
        select(PacketSimulation)
        .outerjoin(
            PacketSimulationRun,
            PacketSimulationRun.simulation_id == PacketSimulation.simulation_id,
        )
        .options(selectinload(PacketSimulation.events))
        .order_by(PacketSimulation.completed_at.desc())
        .limit(limit)
    )
    if not current_user.role or current_user.role.name != "ADMINISTRATOR":
        query = query.where(PacketSimulationRun.owner_id == current_user.id)
    packets = db.session.scalars(query).unique().all()
    return jsonify({"packets": [packet.to_dict() for packet in packets]}), 200


@api_bp.get("/simulation/runs/<simulation_id>")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_packet_simulation_run(simulation_id):
    run = db.session.get(PacketSimulationRun, simulation_id)
    is_admin = current_user.role and current_user.role.name == "ADMINISTRATOR"
    if run is None or (run.owner_id != current_user.id and not is_admin):
        return jsonify({"error": "Simulation not found or not authorized."}), 404
    packets = db.session.scalars(
        select(PacketSimulation)
        .where(PacketSimulation.simulation_id == simulation_id)
        .options(selectinload(PacketSimulation.events))
        .order_by(PacketSimulation.id)
    ).all()
    return jsonify({
        "run": run.to_dict(),
        "packets": [packet.to_dict(include_events=False) for packet in packets],
    })


@api_bp.get("/simulation/runs/<simulation_id>/events")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_packet_simulation_events(simulation_id):
    run = db.session.get(PacketSimulationRun, simulation_id)
    is_admin = current_user.role and current_user.role.name == "ADMINISTRATOR"
    if run is None or (run.owner_id != current_user.id and not is_admin):
        return jsonify({"error": "Simulation not found or not authorized."}), 404
    try:
        after_sequence = int(request.args.get("after_sequence", "0"))
        limit = int(request.args.get("limit", "250"))
    except ValueError:
        return jsonify({"error": "after_sequence and limit must be integers."}), 400
    if after_sequence < 0 or not 1 <= limit <= 500:
        return jsonify({"error": "after_sequence must be non-negative and limit from 1 to 500."}), 400
    query = (
        select(PacketSimulationEvent)
        .options(selectinload(PacketSimulationEvent.packet))
        .join(PacketSimulation, PacketSimulation.id == PacketSimulationEvent.packet_id)
        .where(
            PacketSimulation.simulation_id == simulation_id,
            PacketSimulationEvent.sequence > after_sequence,
        )
        .order_by(PacketSimulationEvent.sequence)
        .limit(limit + 1)
    )
    events = db.session.scalars(query).all()
    has_more = len(events) > limit
    events = events[:limit]
    return jsonify({
        "events": [event.to_dict() for event in events],
        "has_more": has_more,
        "last_sequence": events[-1].sequence if events else after_sequence,
    })


@api_bp.post("/simulation/runs/<simulation_id>/<action>")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def control_packet_simulation(simulation_id, action):
    if action not in {"pause", "resume", "step", "stop", "speed"}:
        return jsonify({"error": "Unsupported simulation control."}), 404
    run = db.session.get(PacketSimulationRun, simulation_id)
    is_admin = current_user.role and current_user.role.name == "ADMINISTRATOR"
    if run is None or (run.owner_id != current_user.id and not is_admin):
        return jsonify({"error": "Simulation not found or not authorized."}), 404
    speed = None
    if action == "speed":
        payload = request.get_json(silent=True)
        speed = payload.get("speed") if isinstance(payload, dict) else None
        if (
            not isinstance(speed, (int, float))
            or isinstance(speed, bool)
            or not 0.01 <= speed <= 4
        ):
            return jsonify({"error": "speed must be a number from 0.01 to 4."}), 400
    manager = current_app.extensions["friday_simulation_manager"]
    if not manager.control(simulation_id, action, speed):
        return jsonify({"error": f"Simulation cannot perform {action} in its current state."}), 409
    status_updates = {
        "pause": ("PAUSED", ("QUEUED", "RUNNING")),
        "resume": ("RUNNING", ("PAUSED",)),
        "step": ("STEPPING", ("PAUSED",)),
        "stop": ("STOPPING", ("QUEUED", "RUNNING", "PAUSED", "STEPPING")),
    }
    if action in status_updates:
        next_status, allowed_statuses = status_updates[action]
        db.session.execute(
            update(PacketSimulationRun)
            .where(
                PacketSimulationRun.simulation_id == simulation_id,
                PacketSimulationRun.status.in_(allowed_statuses),
            )
            .values(status=next_status)
        )
    elif action == "speed":
        run.request_data = {**(run.request_data or {}), "speed": float(speed)}
    db.session.commit()
    db.session.refresh(run)
    return jsonify({"run": run.to_dict()})


@api_bp.post("/simulation/protocol")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def run_protocol_simulation():
    from .network.protocol_simulation import run_protocol

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required."}), 400
    try:
        result = run_protocol(_network_engine(), payload)
    except LookupError as error:
        return jsonify({"error": str(error)}), 404
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400

    simulation_id = secrets.token_hex(18)
    packet_id = secrets.token_hex(18)
    active_network = _get_active_network()
    run = PacketSimulationRun(
        simulation_id=simulation_id,
        owner_id=current_user.id,
        status="COMPLETED",
        request_data={
            "mode": "protocol",
            "topology_version": _topology_version(),
            "network_version": (active_network or {}).get("version") or _topology_version(),
            "network_id": (active_network or {}).get("network_id"),
            **payload,
        },
        started_at=utcnow(),
        completed_at=utcnow(),
        event_sequence=len(result["events"]),
    )
    packet = PacketSimulation(
        simulation_id=simulation_id,
        packet_id=packet_id,
        source_device_id=str(payload["source_device_id"]).strip(),
        destination_device_id=str(payload["destination_device_id"]).strip(),
        source_ip=result["source_ip"],
        destination_ip=result["destination_ip"],
        protocol=result["protocol"],
        packet_size=int(payload.get("packet_size", 64)),
        initial_ttl=int(payload.get("ttl", 64)),
        remaining_ttl=int(payload.get("ttl", 64)),
        random_seed=int(payload.get("random_seed", 0)),
        status=result["status"],
        forwarding_path=result["forwarding_path"],
        latency_ms=0,
        drop_reason=result.get("drop_reason"),
        started_at=utcnow(),
        completed_at=utcnow(),
    )
    db.session.add(run)
    db.session.add(packet)
    db.session.flush()
    db.session.add_all([
        PacketSimulationEvent(
            packet_id=packet.id,
            sequence=index,
            event_type=event["event_type"],
            device_id=event["device_id"],
            link_id=event["link_id"],
            status=event["status"],
            message=event["message"],
            details=event["details"],
            occurred_at=datetime.fromisoformat(event["occurred_at"]),
        )
        for index, event in enumerate(result["events"], start=1)
    ])
    db.session.commit()
    db.session.refresh(packet)
    return jsonify({"run": run.to_dict(), "packet": packet.to_dict()}), 201


@api_bp.post("/simulation/packets")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def create_packet_simulation():
    from .network.packet_simulation import (
        PacketConfigurationError,
        simulate_packet,
        validate_packet_endpoints,
    )

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required."}), 400
    source_device_id = str(payload.get("source_device_id", "")).strip()
    destination_device_id = str(payload.get("destination_device_id", "")).strip()
    protocol = str(payload.get("protocol", "ICMP")).strip().upper()
    packet_size = payload.get("packet_size", 64)
    ttl = payload.get("ttl", 64)
    count = payload.get("count", 1)
    random_seed = payload.get("random_seed")
    execution_mode = payload.get("execution_mode", "sync")
    speed = payload.get("speed", 1)

    if not source_device_id or not destination_device_id:
        return jsonify({"error": "Source and destination device IDs are required."}), 400
    if not isinstance(execution_mode, str) or execution_mode not in {"sync", "live"}:
        return jsonify({"error": "execution_mode must be sync or live."}), 400
    if protocol != "ICMP":
        return jsonify({"error": "Only basic ICMP reachability simulation is currently supported."}), 400
    for field, value, minimum, maximum in (
        ("packet_size", packet_size, 1, 65535),
        ("ttl", ttl, 1, 255),
        ("count", count, 1, 100),
    ):
        if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
            return jsonify({"error": f"{field} must be an integer from {minimum} to {maximum}."}), 400
    if random_seed is not None and (
        not isinstance(random_seed, int)
        or isinstance(random_seed, bool)
        or not 0 <= random_seed <= 4294967295
    ):
        return jsonify({"error": "random_seed must be an integer from 0 to 4294967295."}), 400
    if not isinstance(speed, (int, float)) or isinstance(speed, bool) or not 0.01 <= speed <= 4:
        return jsonify({"error": "speed must be a number from 0.01 to 4."}), 400
    if execution_mode == "live" and count > 20:
        return jsonify({"error": "Live simulations are limited to 20 packets per run."}), 400

    simulation_id = secrets.token_hex(18)
    base_seed = random_seed if random_seed is not None else secrets.randbits(32)
    active_network = _get_active_network()
    request_data = {
        "source_device_id": source_device_id,
        "destination_device_id": destination_device_id,
        "protocol": protocol,
        "packet_size": packet_size,
        "ttl": ttl,
        "count": count,
        "random_seed": base_seed,
        "speed": float(speed),
        "topology_version": _topology_version(),
        "network_version": (active_network or {}).get("version") or _topology_version(),
        "network_id": (active_network or {}).get("network_id"),
    }

    if execution_mode == "live":
        try:
            source, destination, source_ip, destination_ip = validate_packet_endpoints(
                source_device_id,
                destination_device_id,
            )
        except LookupError as error:
            return jsonify({"error": str(error)}), 404
        except PacketConfigurationError as error:
            return jsonify({"error": str(error)}), 409
        run = PacketSimulationRun(
            simulation_id=simulation_id,
            owner_id=current_user.id,
            status="QUEUED",
            request_data=request_data,
        )
        packets = [
            PacketSimulation(
                simulation_id=simulation_id,
                packet_id=secrets.token_hex(18),
                source_device_id=source.device_id,
                destination_device_id=destination.device_id,
                source_ip=source_ip,
                destination_ip=destination_ip,
                protocol=protocol,
                packet_size=packet_size,
                initial_ttl=ttl,
                remaining_ttl=ttl,
                random_seed=(base_seed + index) % 4294967296,
                status="CREATED",
                forwarding_path=[],
            )
            for index in range(count)
        ]
        db.session.add(run)
        db.session.add_all(packets)
        db.session.commit()
        try:
            current_app.extensions["friday_simulation_manager"].start(
                current_app._get_current_object(),
                simulation_id,
            )
        except (RuntimeError, ValueError):
            db.session.refresh(run)
            run.status = "FAILED"
            run.error = "Simulation could not be scheduled."
            run.completed_at = utcnow()
            for packet in packets:
                db.session.refresh(packet)
                packet.status = "FAILED"
                packet.drop_reason = "SCHEDULER_UNAVAILABLE"
                packet.completed_at = run.completed_at
            db.session.commit()
            return jsonify({"error": run.error, "run": run.to_dict()}), 503
        return jsonify({
            "run": run.to_dict(),
            "simulation_id": simulation_id,
            "packets": [packet.to_dict(include_events=False) for packet in packets],
        }), 202

    engine = _network_engine()
    results = []
    from .network.packet_simulation import LinkScheduler
    scheduler = LinkScheduler()
    try:
        for index in range(count):
            result = simulate_packet(
                engine=engine,
                simulation_id=simulation_id,
                packet_id=secrets.token_hex(18),
                source_device_id=source_device_id,
                destination_device_id=destination_device_id,
                packet_size=packet_size,
                ttl=ttl,
                random_seed=(base_seed + index) % 4294967296,
                scheduler=scheduler,
            )
            run = db.session.get(PacketSimulationRun, simulation_id)
            if run is None:
                run = PacketSimulationRun(
                    simulation_id=simulation_id,
                    owner_id=current_user.id,
                    status="RUNNING",
                    request_data=request_data,
                    started_at=datetime.fromisoformat(result["started_at"]),
                )
                db.session.add(run)
                db.session.flush()
            packet = PacketSimulation(
                simulation_id=simulation_id,
                packet_id=result["packet_id"],
                source_device_id=source_device_id,
                destination_device_id=destination_device_id,
                source_ip=result["source_ip"],
                destination_ip=result["destination_ip"],
                protocol=protocol,
                packet_size=packet_size,
                initial_ttl=ttl,
                remaining_ttl=result["remaining_ttl"],
                random_seed=result["random_seed"],
                status=result["status"],
                forwarding_path=result["forwarding_path"],
                latency_ms=result["latency_ms"],
                drop_reason=result["drop_reason"],
                started_at=datetime.fromisoformat(result["started_at"]),
                completed_at=datetime.fromisoformat(result["completed_at"]),
            )
            db.session.add(packet)
            db.session.flush()
            for event in result["events"]:
                run.event_sequence += 1
                event["sequence"] = run.event_sequence
                db.session.add(PacketSimulationEvent(
                    packet_id=packet.id,
                    sequence=run.event_sequence,
                    event_type=event["event_type"],
                    device_id=event["device_id"],
                    link_id=event["link_id"],
                    status=event["status"],
                    message=event["message"],
                    details=event["details"],
                    occurred_at=datetime.fromisoformat(event["occurred_at"]),
                ))
            results.append(result)
    except LookupError as error:
        db.session.rollback()
        return jsonify({"error": str(error)}), 404
    except PacketConfigurationError as error:
        db.session.rollback()
        return jsonify({"error": str(error)}), 409

    run = db.session.get(PacketSimulationRun, simulation_id)
    run.status = "COMPLETED"
    run.completed_at = utcnow()
    db.session.commit()
    emit_network_event(
        "packet.simulation.completed",
        "PACKET_SIMULATION",
        simulation_id,
        details={
            "packet_count": len(results),
            "delivered": sum(result["status"] == "SUCCESS" for result in results),
            "failed": sum(result["status"] == "FAILED" for result in results),
        },
    )
    return jsonify({"simulation_id": simulation_id, "packets": results}), 201


@api_bp.post("/simulation/failure")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def simulate_failure():
    from flask import request

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    scenario = str(payload.get("scenario", "")).strip().upper()
    if scenario:
        supported_scenarios = {
            "ROUTER_FAILURE",
            "LINK_FAILURE",
            "INTERFACE_SHUTDOWN",
            "DEVICE_UNAVAILABLE",
            "HIGH_LATENCY",
            "PACKET_LOSS",
            "CONGESTION",
            "LINK_RESTORATION",
        }
        if scenario not in supported_scenarios:
            return jsonify({"error": "Unsupported automatic failure scenario"}), 400
        if scenario == "LINK_RESTORATION":
            link = db.session.scalar(
                select(NetworkLink).where(
                    or_(
                        NetworkLink.status.in_(FAILED_COMPONENT_STATES),
                        NetworkLink.administrative_state.in_(("DOWN", "SHUTDOWN")),
                    )
                ).limit(1)
            )
            if link is None:
                return jsonify({"error": "No failed link is available to restore"}), 409
            link.status = "HEALTHY"
            link.administrative_state = "UP"
            link.packet_loss = 0
            link.latency_ms = min(float(link.latency_ms or 10), 10)
            link.queue_capacity = max(int(link.queue_capacity or 50), 50)
            link.bandwidth = "1000Mbps"
            db.session.commit()
            _network_engine().refresh()
            current_app.extensions["friday_active_route"] = None
            return jsonify({
                "restored": True,
                "scenario": scenario,
                "link_id": link.id,
                "link": link.to_dict(),
            }), 200
        if scenario in {"ROUTER_FAILURE", "DEVICE_UNAVAILABLE"}:
            requested_device_id = str(payload.get("component_id") or "").strip()
            if requested_device_id:
                device = db.session.scalar(
                    select(NetworkDevice).where(
                        NetworkDevice.device_id == requested_device_id,
                    )
                )
            else:
                device = db.session.scalar(
                    select(NetworkDevice).where(
                        NetworkDevice.device_type.in_((
                            "ROUTER", "CORE_ROUTER", "EDGE_ROUTER",
                            "WIRELESS_ROUTER", "L3_SWITCH", "CORE_SWITCH",
                        ))
                    ).limit(1)
                )
            if device is None:
                return jsonify({"error": "Selected device was not found"}), 404
            if scenario == "ROUTER_FAILURE" and device.device_type not in {
                "ROUTER", "CORE_ROUTER", "EDGE_ROUTER", "WIRELESS_ROUTER",
                "L3_SWITCH", "CORE_SWITCH",
            }:
                return jsonify({"error": "Router Failure requires a router device"}), 400
            payload["component_type"] = "DEVICE"
            payload["component_id"] = device.device_id
            if scenario == "ROUTER_FAILURE":
                for connected_link in db.session.scalars(
                    select(NetworkLink).where(
                        or_(
                            NetworkLink.source_id == device.device_id,
                            NetworkLink.target_id == device.device_id,
                        )
                    )
                ).all():
                    connected_link.status = "FAILURE_CONFIRMED"
                    connected_link.administrative_state = "SHUTDOWN"
                db.session.commit()
        else:
            requested_link_id = payload.get("link_id")
            link = (
                db.session.get(NetworkLink, requested_link_id)
                if isinstance(requested_link_id, int)
                else None
            )
            if link is None:
                link = db.session.scalar(select(NetworkLink).limit(1))
            if link is None:
                return jsonify({"error": "No link is available for this scenario"}), 404
            payload["component_type"] = "LINK"
            payload["link_id"] = link.id
            payload["component_id"] = f"{link.source_id}-{link.target_id}"
            if scenario == "INTERFACE_SHUTDOWN":
                link.administrative_state = "SHUTDOWN"
            if scenario == "HIGH_LATENCY":
                link.latency_ms = max(float(link.latency_ms or 0), 1000)
            if scenario == "PACKET_LOSS":
                link.packet_loss = 100
            if scenario == "CONGESTION":
                link.queue_capacity = 1
                link.bandwidth = "10kbps"
            db.session.commit()

    component_type = str(payload.get("component_type", "")).strip().upper()
    component_id = str(payload.get("component_id", "")).strip()
    if component_type not in ("DEVICE", "LINK"):
        return jsonify({"error": "Component type must be DEVICE or LINK"}), 400
    requested_link_id = payload.get("link_id")
    if component_type == "LINK" and requested_link_id is not None:
        if not isinstance(requested_link_id, int) or isinstance(requested_link_id, bool):
            return jsonify({"error": "Link ID must be an integer"}), 400
        requested_link = db.session.get(NetworkLink, requested_link_id)
        if requested_link is None:
            return jsonify({"error": "Link not found"}), 404
        component_id = f"{requested_link.source_id}-{requested_link.target_id}"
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
                "RECOVERY_VERIFIED",
                "ADMINISTRATOR_INVESTIGATION",
            )),
        )
    )
    if existing:
        stale = False
        if component_type == "LINK":
            if requested_link_id is not None:
                stale_link = requested_link
            else:
                source, separator, target = component_id.partition("-")
                stale_link = db.session.scalar(
                    select(NetworkLink).where(
                        NetworkLink.source_id == source,
                        NetworkLink.target_id == target,
                    )
                ) if separator else None
                if stale_link is None and separator:
                    stale_link = db.session.scalar(
                        select(NetworkLink).where(
                            NetworkLink.source_id == target,
                            NetworkLink.target_id == source,
                        )
                    )
            stale = not stale_link or stale_link.status not in FAILED_COMPONENT_STATES
        elif component_type == "DEVICE":
            stale_device = db.session.scalar(
                select(NetworkDevice).where(NetworkDevice.device_id == component_id)
            )
            stale = not stale_device or stale_device.status not in FAILED_COMPONENT_STATES
        if not stale:
            return jsonify({"incident": existing.to_dict(), "duplicate_suppressed": True}), 200
        existing.status = "INCIDENT_CLOSED"
        existing.incident_closed_at = utcnow()
        for alert in db.session.scalars(
            select(Alert).where(
                Alert.incident_id == existing.id,
                Alert.status != "RESOLVED",
            )
        ).all():
            alert.status = "RESOLVED"
            alert.resolved_at = utcnow()
        db.session.commit()

    engine = _network_engine()
    engine.refresh()
    req_source = str(payload.get("source_device_id") or "").strip()
    req_dest = str(payload.get("destination_device_id") or "").strip()
    if (
        req_source
        and req_dest
        and req_source != req_dest
        and engine.graph().has_node(req_source)
        and engine.graph().has_node(req_dest)
    ):
        route_endpoints = (req_source, req_dest)
        original_route = _route_between(engine, req_source, req_dest)
    else:
        route_endpoints = _topology_endpoints(engine)
        original_route = _topology_route(engine)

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
        if requested_link_id is not None:
            link = requested_link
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
        active_route = current_app.extensions.get("friday_active_route")
        if not active_route or not all(
            engine.graph().has_edge(active_route[index], active_route[index + 1])
            for index in range(len(active_route) - 1)
        ):
            active_route = original_route["path"] if original_route["available"] else None
        if active_route and _route_contains_link(active_route, link.source_id, link.target_id):
            route_endpoints = (active_route[0], active_route[-1])
            original_route = {"path": active_route, "available": True}
        else:
            route_endpoints = (link.source_id, link.target_id)
        link.status = "FAILURE_CONFIRMED"
        category = "LINK_FAILURE"
        severity = "CRITICAL"

    confirmed_ns = time.perf_counter_ns()

    engine.refresh()
    recovery_started_ns = confirmed_ns
    route_calculation_started_ns = time.perf_counter_ns()
    backup_route = None
    if (
        route_endpoints
        and all(engine.graph().has_node(node) for node in route_endpoints)
    ):
        destination_node = engine.graph().nodes.get(route_endpoints[1], {})
        destination_ip = destination_node.get("ip_address")
        if destination_ip:
            import ipaddress
            parsed = (
                ipaddress.ip_interface(destination_ip).ip
                if "/" in destination_ip
                else ipaddress.ip_address(destination_ip)
            )
            actual_route = engine.route_to_destination(
                route_endpoints[0],
                route_endpoints[1],
                str(parsed),
            )
            backup_route = actual_route["path"] if actual_route["available"] else None
        if backup_route is None:
            ranked_routes = engine.ranked_paths(*route_endpoints)
            backup_route = ranked_routes[0]["path"] if ranked_routes else None
    backup_route_calculated_ns = time.perf_counter_ns()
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
        current_app.extensions["friday_active_route"] = None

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
    from .network.decision_engine import decide_connectivity_fault
    db.session.add(
        decide_connectivity_fault(
            component_type,
            component_id,
            incident_id=incident.id,
            evidence={
                "component_type": component_type,
                "component_id": component_id,
                "backup_route": backup_route,
                "source": "SIMULATED_FAILURE_INJECTION",
            },
        )
    )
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
    if scenario and incident_status == "RECOVERING" and active_route:
        from .network.packet_simulation import PacketConfigurationError, simulate_packet

        incident.recovery_verification_started_ns = time.perf_counter_ns()
        verification_id = secrets.token_hex(18)
        verification_run = PacketSimulationRun(
            simulation_id=verification_id,
            owner_id=current_user.id,
            status="COMPLETED",
            request_data={
                "protocol": "ICMP",
                "packet_size": 64,
                "count": 3,
                "automatic_verification_for_incident": incident.id,
                "active_route": active_route,
            },
            started_at=utcnow(),
        )
        db.session.add(verification_run)
        db.session.flush()
        consecutive_successes = 0
        verification_records = []
        threshold = max(
            1,
            int(current_app.config.get("RECOVERY_SUCCESS_THRESHOLD", 3)),
        )
        for check_number in range(1, threshold + 1):
            packet_id = secrets.token_hex(18)
            try:
                result = simulate_packet(
                    engine=engine,
                    simulation_id=verification_id,
                    packet_id=packet_id,
                    source_device_id=active_route[0],
                    destination_device_id=active_route[-1],
                    packet_size=64,
                    ttl=64,
                    random_seed=secrets.randbits(32),
                )
            except (LookupError, PacketConfigurationError) as error:
                successful = False
                details = f"Automatic verification packet could not be sent: {error}"
            else:
                actual_path = result["forwarding_path"] or []
                successful = (
                    result["status"] == "SUCCESS"
                    and actual_path == active_route
                )
                details = (
                    "Automatic ICMP verification packet delivered along "
                    f"{' -> '.join(result['forwarding_path'])}."
                    if successful
                    else (
                        f"Automatic ICMP verification packet did not use active route "
                        f"{' -> '.join(actual_path)}."
                        if result["status"] == "SUCCESS"
                        else (
                            "Automatic ICMP verification packet failed: "
                            f"{result['drop_reason'] or 'DESTINATION_UNREACHABLE'}."
                        )
                    )
                )
                packet = PacketSimulation(
                    simulation_id=verification_id,
                    packet_id=packet_id,
                    source_device_id=active_route[0],
                    destination_device_id=active_route[-1],
                    source_ip=result["source_ip"],
                    destination_ip=result["destination_ip"],
                    protocol="ICMP",
                    packet_size=64,
                    initial_ttl=64,
                    remaining_ttl=result["remaining_ttl"],
                    random_seed=result["random_seed"],
                    status=result["status"],
                    forwarding_path=result["forwarding_path"],
                    latency_ms=result["latency_ms"],
                    drop_reason=result["drop_reason"],
                    started_at=datetime.fromisoformat(result["started_at"]),
                    completed_at=datetime.fromisoformat(result["completed_at"]),
                )
                db.session.add(packet)
                db.session.flush()
                for event in result["events"]:
                    verification_run.event_sequence += 1
                    db.session.add(PacketSimulationEvent(
                        packet_id=packet.id,
                        sequence=verification_run.event_sequence,
                        event_type=event["event_type"],
                        device_id=event["device_id"],
                        link_id=event["link_id"],
                        status=event["status"],
                        message=event["message"],
                        details=event["details"],
                        occurred_at=datetime.fromisoformat(event["occurred_at"]),
                    ))
            consecutive_successes = consecutive_successes + 1 if successful else 0
            record = RecoveryVerification(
                incident_id=incident.id,
                check_number=check_number,
                successful=successful,
                details=details,
            )
            db.session.add(record)
            verification_records.append(record)

        verification_run.completed_at = utcnow()
        if consecutive_successes >= threshold:
            verified_ns = time.perf_counter_ns()
            incident.status = "RECOVERY_VERIFIED"
            incident.recovery_verified_ns = verified_ns
            incident.recovery_verification_ms = (
                verified_ns - incident.recovery_verification_started_ns
            ) / 1_000_000 if incident.recovery_verification_started_ns else None
            incident.total_recovery_ms = (
                verified_ns - incident.failure_first_observed_ns
            ) / 1_000_000
            for alert in db.session.scalars(
                select(Alert).where(
                    Alert.incident_id == incident.id,
                    Alert.status != "RESOLVED",
                )
            ).all():
                alert.status = "RESOLVED"
                alert.resolved_at = utcnow()
            db.session.add(
                Alert(
                    incident_id=incident.id,
                    category="NETWORK_RECOVERED",
                    severity="RECOVERY",
                    title="Automatic recovery verified",
                    description="Automatic ICMP verification packets reached the destination.",
                    affected_component=incident.affected_component_id,
                    recommended_action="Close the incident after reviewing the recovery timeline.",
                    status="OPEN",
                )
            )
        else:
            incident.status = "RECOVERY_FAILED"
        db.session.commit()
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
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def close_incident(incident_id):
    incident = db.session.get(Incident, incident_id)
    if incident is None:
        return jsonify({"error": "Incident not found"}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object with a resolution note is required"}), 400
    note = payload.get("note")
    if not isinstance(note, str) or not note.strip() or len(note.strip()) > 1000:
        return jsonify({"error": "Resolution note must contain 1 to 1000 characters"}), 400
    if incident.status not in (
        "ALERT_GENERATED",
        "RECOVERY_FAILED",
        "FAILURE_CONFIRMED",
        "UNRESOLVED",
        "RECOVERY_VERIFIED",
        "ADMINISTRATOR_INVESTIGATION",
    ):
        return jsonify({"error": "Incident cannot be closed from its current state"}), 409
    resolve_incident(incident, "MANUAL", note.strip(), current_user.id)
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="INCIDENT_MANUALLY_RESOLVED",
            target_type="INCIDENT",
            target_id=str(incident.id),
            details=note.strip()[:500],
        )
    )
    db.session.commit()
    return jsonify({"incident": incident.to_dict()})


@api_bp.post("/incidents/<int:incident_id>/verify")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def verify_recovery(incident_id):
    from .network.packet_simulation import (
        PacketConfigurationError,
        simulate_packet,
    )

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

    engine = _network_engine()
    engine.refresh()
    verification_id = secrets.token_hex(18)
    verification_run = None

    for check_number in range(1, threshold + 1):
        successful = False
        details = "Active route is unavailable; no verification packet was sent."

        if route and len(route) >= 2:
            packet_id = secrets.token_hex(18)
            try:
                result = simulate_packet(
                    engine=engine,
                    simulation_id=verification_id,
                    packet_id=packet_id,
                    source_device_id=route[0],
                    destination_device_id=route[-1],
                    packet_size=64,
                    ttl=64,
                    random_seed=secrets.randbits(32),
                )
            except (LookupError, PacketConfigurationError) as error:
                details = f"Verification packet could not be sent: {error}"
            else:
                actual_path = result["forwarding_path"] or []
                successful = (
                    result["status"] == "SUCCESS"
                    and actual_path == route
                )
                details = (
                    "ICMP verification packet delivered along "
                    f"{' -> '.join(result['forwarding_path'])}."
                    if successful
                    else (
                        "ICMP verification packet did not follow the active route: "
                        f"{' -> '.join(actual_path)}."
                        if result["status"] == "SUCCESS"
                        else (
                            "ICMP verification packet failed: "
                            f"{result['drop_reason'] or 'DESTINATION_UNREACHABLE'}."
                        )
                    )
                )
                if verification_run is None:
                    verification_run = PacketSimulationRun(
                        simulation_id=verification_id,
                        owner_id=current_user.id,
                        status="RUNNING",
                        request_data={
                            "source_device_id": route[0],
                            "destination_device_id": route[-1],
                            "protocol": "ICMP",
                            "packet_size": 64,
                            "count": threshold,
                            "verification_for_incident": incident.id,
                        },
                        started_at=datetime.fromisoformat(result["started_at"]),
                    )
                    db.session.add(verification_run)
                    db.session.flush()
                packet = PacketSimulation(
                    simulation_id=verification_id,
                    packet_id=packet_id,
                    source_device_id=route[0],
                    destination_device_id=route[-1],
                    source_ip=result["source_ip"],
                    destination_ip=result["destination_ip"],
                    protocol="ICMP",
                    packet_size=64,
                    initial_ttl=64,
                    remaining_ttl=result["remaining_ttl"],
                    random_seed=result["random_seed"],
                    status=result["status"],
                    forwarding_path=result["forwarding_path"],
                    latency_ms=result["latency_ms"],
                    drop_reason=result["drop_reason"],
                    started_at=datetime.fromisoformat(result["started_at"]),
                    completed_at=datetime.fromisoformat(result["completed_at"]),
                )
                db.session.add(packet)
                db.session.flush()
                for event in result["events"]:
                    verification_run.event_sequence += 1
                    event["sequence"] = verification_run.event_sequence
                    db.session.add(PacketSimulationEvent(
                        packet_id=packet.id,
                        sequence=verification_run.event_sequence,
                        event_type=event["event_type"],
                        device_id=event["device_id"],
                        link_id=event["link_id"],
                        status=event["status"],
                        message=event["message"],
                        details=event["details"],
                        occurred_at=datetime.fromisoformat(event["occurred_at"]),
                    ))

        if successful:
            consecutive_successes += 1
        else:
            consecutive_successes = 0

        record = RecoveryVerification(
            incident_id=incident.id,
            check_number=check_number,
            successful=successful,
            details=details,
        )
        db.session.add(record)
        records.append(record)

    if verification_run is not None:
        verification_run.status = "COMPLETED"
        verification_run.completed_at = utcnow()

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
        for alert in db.session.scalars(
            select(Alert).where(
                Alert.incident_id == incident.id,
                Alert.status != "RESOLVED",
            )
        ).all():
            alert.status = "RESOLVED"
            alert.resolved_at = utcnow()
        db.session.add(
            Alert(
                incident_id=incident.id,
                category="NETWORK_RECOVERED",
                severity="RECOVERY",
                title="Network recovery verified",
                description="Actual ICMP verification packets reached the destination on consecutive checks.",
                affected_component=incident.affected_component_id,
                recommended_action="Close the incident after reviewing the recovery timeline.",
                status="OPEN",
            )
        )
        record_auto_resolution(incident)
    else:
        incident.status = "RECOVERY_FAILED"
        db.session.add(
            Alert(
                incident_id=incident.id,
                category="RECOVERY_FAILED",
                severity="CRITICAL",
                title="Network recovery failed",
                description="Actual ICMP verification packets did not reach the destination on every required check.",
                affected_component=incident.affected_component_id,
                recommended_action="Escalate for administrator investigation and attempt another available route.",
                status="OPEN",
            )
        )

    db.session.commit()
    return jsonify(
        {
            "incident": incident.to_dict(),
            "verification": [record.to_dict() for record in records],
            "simulation_id": verification_id if verification_run else None,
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
    simulation_id = str(request.args.get("simulation_id", "")).strip() or None
    network_id = str(request.args.get("network_id", "")).strip() or None
    source_device = str(request.args.get("source", "")).strip() or None
    destination_device = str(request.args.get("destination", "")).strip() or None
    protocol = str(request.args.get("protocol", "")).strip().upper() or None
    device_id = str(request.args.get("device", "")).strip() or None
    link_id = request.args.get("link")
    event_type = str(request.args.get("event_type", "")).strip().upper() or None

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

    packet_query = select(PacketSimulation).join(PacketSimulation.events)
    packet_query = packet_query.where(PacketSimulation.started_at >= cutoff)
    if simulation_id:
        packet_query = packet_query.where(PacketSimulation.simulation_id == simulation_id)
    if network_id:
        matching_runs = [
            r.simulation_id
            for r in db.session.scalars(select(PacketSimulationRun)).all()
            if (r.request_data or {}).get("network_id") == network_id
        ]
        packet_query = packet_query.where(PacketSimulation.simulation_id.in_(matching_runs or ["__none__"]))
    if source_device:
        packet_query = packet_query.where(PacketSimulation.source_device_id == source_device)
    if destination_device:
        packet_query = packet_query.where(PacketSimulation.destination_device_id == destination_device)
    if protocol:
        packet_query = packet_query.where(PacketSimulation.protocol == protocol)
    packets = db.session.scalars(packet_query.distinct()).all()

    event_query = select(PacketSimulationEvent).join(PacketSimulation)
    event_query = event_query.where(PacketSimulationEvent.occurred_at >= cutoff)
    if simulation_id:
        event_query = event_query.where(PacketSimulation.simulation_id == simulation_id)
    if source_device:
        event_query = event_query.where(PacketSimulation.source_device_id == source_device)
    if destination_device:
        event_query = event_query.where(PacketSimulation.destination_device_id == destination_device)
    if protocol:
        event_query = event_query.where(PacketSimulation.protocol == protocol)
    if device_id:
        event_query = event_query.where(PacketSimulationEvent.device_id == device_id)
    if link_id:
        try:
            event_query = event_query.where(PacketSimulationEvent.link_id == int(link_id))
        except (TypeError, ValueError):
            return jsonify({"error": "link must be an integer"}), 400
    if event_type:
        event_query = event_query.where(PacketSimulationEvent.event_type == event_type)
    events = db.session.scalars(event_query.order_by(PacketSimulationEvent.occurred_at.asc())).all()

    total_packets = len(packets)
    delivered = sum(packet.status in {"DELIVERED", "SUCCESS"} for packet in packets)
    dropped = sum(packet.status in {"DROPPED", "FAILED"} for packet in packets)
    total_bytes = sum(packet.packet_size for packet in packets if packet.status in {"DELIVERED", "SUCCESS"})
    elapsed_seconds = max(
        0.001,
        sum(
            max(0.001, (packet.completed_at - packet.started_at).total_seconds())
            for packet in packets
        ),
    )
    latencies = [packet.latency_ms for packet in packets if packet.latency_ms is not None]
    protocol_distribution = {}
    throughput_trends = {}
    loss_trends = {}
    latency_trends = {}
    congestion_history = []
    for packet in packets:
        protocol_distribution[packet.protocol] = protocol_distribution.get(packet.protocol, 0) + 1
        date_key = packet.started_at.date().isoformat()
        bucket = throughput_trends.setdefault(date_key, {"delivered_bytes": 0, "packets": 0})
        if packet.status in {"DELIVERED", "SUCCESS"}:
            bucket["delivered_bytes"] += packet.packet_size
        bucket["packets"] += 1
        loss_trends.setdefault(date_key, {"delivered": 0, "dropped": 0})
        if packet.status in {"DELIVERED", "SUCCESS"}:
            loss_trends[date_key]["delivered"] += 1
        if packet.status in {"DROPPED", "FAILED"}:
            loss_trends[date_key]["dropped"] += 1
        latency_trends.setdefault(date_key, []).append(packet.latency_ms)
    latency_trends = {
        date_key: round(sum(values) / len(values), 3) if values else None
        for date_key, values in latency_trends.items()
    }
    for event in events:
        if event.event_type in {"CONGESTION_DETECTED", "PACKET_DROPPED", "PACKET_QUEUED"}:
            congestion_history.append(event.to_dict())

    devices_all = db.session.scalars(select(NetworkDevice)).all()
    links_all = db.session.scalars(select(NetworkLink)).all()
    runs_all = db.session.scalars(
        select(PacketSimulationRun).where(PacketSimulationRun.created_at >= cutoff).order_by(PacketSimulationRun.created_at.desc())
    ).all()
    if network_id:
        runs_all = [r for r in runs_all if (r.request_data or {}).get("network_id") == network_id]

    device_health_dist = {}
    for d in devices_all:
        device_health_dist[d.status] = device_health_dist.get(d.status, 0) + 1
    link_health_dist = {}
    for l in links_all:
        link_health_dist[l.status] = link_health_dist.get(l.status, 0) + 1

    in_transit = sum(
        p.status in {"CREATED", "QUEUED", "IN_PROGRESS", "HOP_ARRIVED", "PROCESSING", "FORWARDED"}
        for p in packets
    )
    failed_pkts = sum(p.status == "FAILED" for p in packets)
    dropped_pkts = sum(p.status == "DROPPED" for p in packets)
    router_failures = sum(i.affected_component_type == "DEVICE" and "ROUTER" in i.category.upper() for i in incidents)
    device_failures = sum(i.affected_component_type == "DEVICE" for i in incidents)
    link_failures = sum(i.affected_component_type == "LINK" for i in incidents)
    manual_recoveries = sum(1 for i in incidents if i.resolution and i.resolution.method == "MANUAL")
    auto_recoveries = sum(1 for i in incidents if i.resolution and i.resolution.method == "AUTOMATIC")
    verified_recoveries = sum(1 for i in incidents if i.status in ("RECOVERY_VERIFIED", "INCIDENT_CLOSED"))
    failed_recoveries = sum(1 for i in incidents if i.status == "RECOVERY_FAILED")
    recovery_durations = [i.total_recovery_ms for i in incidents if i.total_recovery_ms is not None]

    return jsonify(
        {
            "days": days,
            "filters": {
                "simulation_id": simulation_id,
                "network_id": network_id,
                "source": source_device,
                "destination": destination_device,
                "protocol": protocol,
                "device": device_id,
                "link": int(link_id) if link_id and link_id.isdigit() else None,
                "event_type": event_type,
            },
            "global": {
                "total_packets": total_packets,
                "delivered_packets": delivered,
                "dropped_packets": dropped,
                "failed_packets": failed_pkts,
                "only_dropped_packets": dropped_pkts,
                "in_transit_packets": in_transit,
                "packet_delivery_ratio_pct": round(delivered / total_packets * 100, 3) if total_packets else None,
                "packet_loss_pct": round(dropped / total_packets * 100, 3) if total_packets else None,
                "total_bytes": total_bytes,
                "throughput_bps": round(total_bytes * 8 / elapsed_seconds, 3),
                "average_latency_ms": round(sum(latencies) / len(latencies), 3) if latencies else None,
                "minimum_latency_ms": round(min(latencies), 3) if latencies else None,
                "maximum_latency_ms": round(max(latencies), 3) if latencies else None,
                "congestion_events": sum(event.event_type == "CONGESTION_DETECTED" for event in events),
                "active_incidents": sum(
                    incident.status in ACTIVE_INCIDENT_STATES
                    for incident in incidents
                ),
            },
            "network_summary": {
                "total_devices": len(devices_all),
                "healthy_devices": sum(d.status not in FAILED_COMPONENT_STATES and d.status != "DEGRADED" for d in devices_all),
                "degraded_devices": sum(d.status == "DEGRADED" for d in devices_all),
                "failed_devices": sum(d.status in FAILED_COMPONENT_STATES for d in devices_all),
                "total_links": len(links_all),
                "healthy_links": sum(l.status not in FAILED_COMPONENT_STATES and l.administrative_state == "UP" for l in links_all),
                "failed_links": sum(l.status in FAILED_COMPONENT_STATES or l.administrative_state != "UP" for l in links_all),
            },
            "simulation_summary": {
                "total_runs": len(runs_all),
                "completed_runs": sum(r.status == "COMPLETED" for r in runs_all),
                "failed_runs": sum(r.status == "FAILED" for r in runs_all),
                "stopped_runs": sum(r.status in ("CANCELLED", "STOPPING") for r in runs_all),
                "active_runs": sum(r.status in ("QUEUED", "RUNNING", "PAUSED", "STEPPING") for r in runs_all),
            },
            "failure_summary": {
                "router_failures": router_failures,
                "device_failures": device_failures,
                "link_failures": link_failures,
                "total_incidents": len(incidents),
            },
            "recovery_summary": {
                "manual_attempts": manual_recoveries,
                "automatic_attempts": auto_recoveries,
                "successful_recoveries": verified_recoveries,
                "failed_recoveries": failed_recoveries,
                "avg_recovery_ms": round(sum(recovery_durations) / len(recovery_durations), 3) if recovery_durations else None,
            },
            "device_health_distribution": device_health_dist,
            "link_health_distribution": link_health_dist,
            "simulation_history": [r.to_dict() for r in runs_all[:25]],
            "protocol_distribution": protocol_distribution,
            "throughput_trends": throughput_trends,
            "packet_loss_trends": loss_trends,
            "latency_trends": latency_trends,
            "congestion_history": congestion_history,
            "severity_distribution": severity_distribution,
            "recovery_trends": recovery_trends,
            "health_history": health_history,
        }
    )


@api_bp.get("/analytics/metrics")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def analytics_metrics():
    devices = db.session.scalars(select(NetworkDevice)).all()
    links = db.session.scalars(select(NetworkLink)).all()
    packets = db.session.scalars(select(PacketSimulation)).all()
    events = db.session.scalars(select(PacketSimulationEvent)).all()

    device_metrics = []
    for device in devices:
        sent = sum(packet.source_device_id == device.device_id for packet in packets)
        received = sum(packet.destination_device_id == device.device_id and packet.status in {"DELIVERED", "SUCCESS"} for packet in packets)
        forwarded = sum(event.event_type == "PACKET_FORWARDED" and event.device_id == device.device_id for event in events)
        dropped = sum(event.event_type == "PACKET_DROPPED" and event.device_id == device.device_id for event in events)
        traffic_volume = sum(packet.packet_size for packet in packets if packet.source_device_id == device.device_id)
        device_metrics.append({
            "device_id": device.device_id,
            "name": device.name,
            "packets_sent": sent,
            "packets_received": received,
            "packets_forwarded": forwarded,
            "packets_dropped": dropped,
            "traffic_volume_bytes": traffic_volume,
            "status": device.status,
        })

    link_metrics = []
    for link in links:
        link_events = [event for event in events if event.link_id == link.id]
        transmitted = sum(
            event.details.get("packet_size", 0)
            for event in link_events
            if event.event_type == "LINK_TRAVERSED"
        )
        packet_transmissions = sum(event.event_type == "LINK_TRAVERSED" for event in link_events)
        drops = sum(event.event_type == "PACKET_DROPPED" for event in link_events)
        queue_events = [event for event in link_events if event.event_type == "PACKET_QUEUED"]
        congestion_events = sum(event.event_type == "CONGESTION_DETECTED" for event in link_events)
        queue_waits = [event.details.get("queue_wait_ms", 0) for event in queue_events]
        link_metrics.append({
            "link_id": link.id,
            "source": link.source_id,
            "target": link.target_id,
            "bandwidth": link.bandwidth,
            "queue_capacity": link.queue_capacity,
            "bytes_transmitted": transmitted,
            "packets_transmitted": packet_transmissions,
            "packet_drops": drops,
            "average_queue_wait_ms": round(sum(queue_waits) / len(queue_waits), 3) if queue_waits else None,
            "congestion_status": "CONGESTED" if congestion_events else "NORMAL",
            "congestion_events": congestion_events,
            "link_status": link.status,
            "administrative_state": link.administrative_state,
        })

    return jsonify({"devices": device_metrics, "links": link_metrics}), 200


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


@api_bp.post("/alerts/mark-all-read")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def mark_all_alerts_read():
    now = utcnow()
    open_alerts = db.session.scalars(
        select(Alert).where(Alert.status == "OPEN")
    ).all()
    for alert in open_alerts:
        alert.status = "ACKNOWLEDGED"
        alert.acknowledged_at = now
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="MARK_ALL_ALERTS_READ",
            target_type="ALERT",
            target_id="ALL",
            details=f"Acknowledged {len(open_alerts)} open alerts",
        )
    )
    db.session.commit()
    emit_network_event("security.alert.updated", "ALERT", "ALL", {"acknowledged": len(open_alerts)})
    return jsonify({"acknowledged": len(open_alerts)}), 200


@api_bp.post("/alerts/clear-resolved")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def clear_resolved_alerts():
    resolved = db.session.scalars(
        select(Alert).where(Alert.status == "RESOLVED")
    ).all()
    count = len(resolved)
    if count:
        db.session.execute(delete(Alert).where(Alert.status == "RESOLVED"))
        db.session.add(
            AuditLog(
                actor_id=current_user.id,
                action="CLEAR_RESOLVED_ALERTS",
                target_type="ALERT",
                target_id="RESOLVED",
                details=f"Cleared {count} resolved alerts",
            )
        )
        db.session.commit()
        emit_network_event("security.alert.updated", "ALERT", "CLEARED", {"cleared": count})
    return jsonify({"cleared": count}), 200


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
    engine = _network_engine()
    engine.refresh()

    source, destination = _topology_endpoints(engine)
    primary = _route_between(engine, source, destination) if source else {"path": [], "available": False}
    routes = engine.all_paths(source, destination) if source else {"paths": [], "available": False}

    return jsonify(
        {
            "mode": current_app.extensions["friday_network_mode"],
            "devices": [device.to_dict() for device in devices],
            "links": [link.to_dict() for link in links],
            "primary_route": primary["path"] if primary["available"] else None,
            "active_route": current_app.extensions["friday_active_route"],
            "available_routes": routes["paths"],
            "routing_tables": [
                {
                    "device_id": device_id,
                    "routes": engine.routing_table(device_id),
                }
                for device_id in sorted(engine.graph().nodes)
            ],
            "version": _topology_version(),
            "active_network": _get_active_network(),
            "history": _topology_history_state(),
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
    position = payload.get("position")
    properties = payload.get("properties")

    if not 1 <= len(device_id) <= 80:
        return jsonify({"error": "Device ID must contain 1 to 80 characters"}), 400
    if not 1 <= len(name) <= 120:
        return jsonify({"error": "Device name must contain 1 to 120 characters"}), 400
    if device_type not in (
        "HOST","LAPTOP","WORKSTATION","SERVER","FILE_SERVER","WEB_SERVER","DNS_SERVER","DHCP_SERVER","DATABASE_SERVER","APPLICATION_SERVER","PRINTER","IP_PHONE","CAMERA","IOT_DEVICE",
        "SWITCH","L3_SWITCH","CORE_SWITCH","DISTRIBUTION_SWITCH","ACCESS_SWITCH","HUB","BRIDGE","ROUTER","CORE_ROUTER","EDGE_ROUTER","WIRELESS_ROUTER","GATEWAY",
        "FIREWALL","NGFW","IDS","IPS","VPN_GATEWAY","SECURITY_APPLIANCE","LOAD_BALANCER","ACCESS_POINT","WIRELESS_CONTROLLER","SMARTPHONE","TABLET","WIRELESS_LAPTOP",
        "CLOUD","INTERNET","ISP","MODEM","NAS","DATACENTRE","VIRTUAL_MACHINE","CONTAINER_HOST","CUSTOM"
    ):
        return jsonify({"error": "Unsupported device type"}), 400
    if db.session.scalar(select(NetworkDevice).where(NetworkDevice.device_id == device_id)):
        return jsonify({"error": "Device ID already exists"}), 409
    position_x = position.get("x", 0) if isinstance(position, dict) else 0
    position_y = position.get("y", 0) if isinstance(position, dict) else 0
    if not isinstance(position_x, (int, float)) or not isinstance(position_y, (int, float)):
        return jsonify({"error": "Position must contain numeric x and y values"}), 400
    if properties is not None and not isinstance(properties, dict):
        return jsonify({"error": "Device properties must be a JSON object"}), 400
    from .network.configuration import (
        DuplicateIPAddressError,
        validate_device_configuration,
    )
    try:
        validate_device_configuration(ip_address, properties or {})
    except DuplicateIPAddressError as error:
        return jsonify({"error": str(error)}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    device = NetworkDevice(
        device_id=device_id,
        name=name,
        device_type=device_type,
        ip_address=str(ip_address).strip() if ip_address else None,
        location=str(location).strip() if location else None,
        position_x=float(position_x),
        position_y=float(position_y),
        properties=properties or {},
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
    _network_engine().refresh()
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

    next_ip_address = payload.get("ip_address", device.ip_address)
    next_ip_address = str(next_ip_address).strip() if next_ip_address else None
    next_properties = payload.get("properties", device.properties or {})
    from .network.configuration import (
        DuplicateIPAddressError,
        validate_device_configuration,
    )
    try:
        validate_device_configuration(
            next_ip_address,
            next_properties,
            device.device_id,
        )
    except DuplicateIPAddressError as error:
        return jsonify({"error": str(error)}), 409
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    if "name" in payload:
        name = str(payload["name"]).strip()
        if not 1 <= len(name) <= 120:
            return jsonify({"error": "Device name must contain 1 to 120 characters"}), 400
        device.name = name
    if "device_type" in payload:
        device_type = str(payload["device_type"]).strip().upper()
        if device_type not in (
            "HOST","LAPTOP","WORKSTATION","SERVER","FILE_SERVER","WEB_SERVER","DNS_SERVER","DHCP_SERVER","DATABASE_SERVER","APPLICATION_SERVER","PRINTER","IP_PHONE","CAMERA","IOT_DEVICE",
            "SWITCH","L3_SWITCH","CORE_SWITCH","DISTRIBUTION_SWITCH","ACCESS_SWITCH","HUB","BRIDGE","ROUTER","CORE_ROUTER","EDGE_ROUTER","WIRELESS_ROUTER","GATEWAY",
            "FIREWALL","NGFW","IDS","IPS","VPN_GATEWAY","SECURITY_APPLIANCE","LOAD_BALANCER","ACCESS_POINT","WIRELESS_CONTROLLER","SMARTPHONE","TABLET","WIRELESS_LAPTOP",
            "CLOUD","INTERNET","ISP","MODEM","NAS","DATACENTRE","VIRTUAL_MACHINE","CONTAINER_HOST","CUSTOM"
        ):
            return jsonify({"error": "Unsupported device type"}), 400
        device.device_type = device_type
    if "ip_address" in payload:
        device.ip_address = next_ip_address
    if "location" in payload:
        device.location = str(payload["location"]).strip() if payload["location"] else None
    if "position" in payload:
        position = payload["position"]
        if not isinstance(position, dict) or not isinstance(position.get("x"), (int, float)) or not isinstance(position.get("y"), (int, float)):
            return jsonify({"error": "Position must contain numeric x and y values"}), 400
        device.position_x = float(position["x"])
        device.position_y = float(position["y"])
    if "properties" in payload:
        device.properties = next_properties
    if "status" in payload:
        status = str(payload["status"]).strip().upper()
        if status not in ("HEALTHY", "DEGRADED", "FAILURE_SUSPECTED", "FAILURE_CONFIRMED", "RECOVERING", "RECOVERED", "RECOVERY_FAILED", "UNRESOLVED"):
            return jsonify({"error": "Unsupported device status"}), 400
        device.status = status

    db.session.commit()
    _network_engine().refresh()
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
    _network_engine().refresh()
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
    connection_type = str(payload.get("connection_type", "ETHERNET")).strip().upper()
    source_interface = payload.get("source_interface")
    target_interface = payload.get("target_interface")
    bandwidth = payload.get("bandwidth")
    queue_capacity = payload.get("queue_capacity", 50)
    latency_ms = payload.get("latency_ms")
    packet_loss = payload.get("packet_loss")
    administrative_state = str(payload.get("administrative_state", "UP")).strip().upper()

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
    if connection_type not in ("ETHERNET", "GIGABIT_ETHERNET", "FIBER", "SERIAL", "WIRELESS", "CONSOLE"):
        return jsonify({"error": "Unsupported connection type"}), 400
    if administrative_state not in ("UP", "DOWN", "SHUTDOWN"):
        return jsonify({"error": "Unsupported administrative state"}), 400
    if latency_ms is not None and (not isinstance(latency_ms, (int, float)) or latency_ms < 0):
        return jsonify({"error": "Latency must be a non-negative number"}), 400
    if packet_loss is not None and (not isinstance(packet_loss, (int, float)) or not 0 <= packet_loss <= 100):
        return jsonify({"error": "Packet loss must be from 0 to 100"}), 400
    if (
        isinstance(queue_capacity, bool)
        or not isinstance(queue_capacity, int)
        or not 1 <= queue_capacity <= 10000
    ):
        return jsonify({"error": "Queue capacity must be an integer from 1 to 10000"}), 400

    link = NetworkLink(
        source_id=source,
        target_id=target,
        weight=weight,
        status="HEALTHY",
        connection_type=connection_type,
        source_interface=str(source_interface).strip() if source_interface else None,
        target_interface=str(target_interface).strip() if target_interface else None,
        bandwidth=str(bandwidth).strip() if bandwidth else None,
        queue_capacity=queue_capacity,
        latency_ms=float(latency_ms) if latency_ms is not None else None,
        packet_loss=float(packet_loss) if packet_loss is not None else None,
        administrative_state=administrative_state,
    )
    db.session.add(link)
    db.session.commit()
    _network_engine().refresh()
    return jsonify({"link": link.to_dict()}), 201


@api_bp.delete("/topology/links/<int:link_id>")
@roles_required("ADMINISTRATOR")
def delete_topology_link(link_id):
    link = db.session.get(NetworkLink, link_id)
    if link is None:
        return jsonify({"error": "Link not found"}), 404
    db.session.delete(link)
    db.session.commit()
    _network_engine().refresh()
    return jsonify({"deleted": link_id})


@api_bp.patch("/topology/links/<int:link_id>")
@roles_required("ADMINISTRATOR")
def update_topology_link(link_id):
    from flask import request

    link = db.session.get(NetworkLink, link_id)
    if link is None:
        return jsonify({"error": "Link not found"}), 404
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400
    if "weight" in payload:
        weight = payload["weight"]
        if not isinstance(weight, int) or isinstance(weight, bool) or not 1 <= weight <= 10000:
            return jsonify({"error": "Weight must be an integer from 1 to 10000"}), 400
        link.weight = weight
    if "connection_type" in payload:
        connection_type = str(payload["connection_type"]).strip().upper()
        if connection_type not in ("ETHERNET", "GIGABIT_ETHERNET", "FIBER", "SERIAL", "WIRELESS", "CONSOLE"):
            return jsonify({"error": "Unsupported connection type"}), 400
        link.connection_type = connection_type
    for field, attr in (
        ("source_interface", "source_interface"),
        ("target_interface", "target_interface"),
        ("bandwidth", "bandwidth"),
    ):
        if field in payload:
            setattr(link, attr, str(payload[field]).strip() if payload[field] else None)
    if "latency_ms" in payload:
        latency = payload["latency_ms"]
        if latency is not None and (not isinstance(latency, (int, float)) or latency < 0):
            return jsonify({"error": "Latency must be a non-negative number"}), 400
        link.latency_ms = float(latency) if latency is not None else None
    if "packet_loss" in payload:
        loss = payload["packet_loss"]
        if loss is not None and (not isinstance(loss, (int, float)) or not 0 <= loss <= 100):
            return jsonify({"error": "Packet loss must be from 0 to 100"}), 400
        link.packet_loss = float(loss) if loss is not None else None
    if "queue_capacity" in payload:
        queue_capacity = payload["queue_capacity"]
        if (
            isinstance(queue_capacity, bool)
            or not isinstance(queue_capacity, int)
            or not 1 <= queue_capacity <= 10000
        ):
            return jsonify({"error": "Queue capacity must be an integer from 1 to 10000"}), 400
        link.queue_capacity = queue_capacity
    if "administrative_state" in payload:
        state = str(payload["administrative_state"]).strip().upper()
        if state not in ("UP", "DOWN", "SHUTDOWN"):
            return jsonify({"error": "Unsupported administrative state"}), 400
        link.administrative_state = state
    db.session.commit()
    _network_engine().refresh()
    return jsonify({"link": link.to_dict()})


@api_bp.post("/simulation/reset")
@roles_required("ADMINISTRATOR")
def reset_simulation_scenario():
    manager = current_app.extensions.get("friday_simulation_manager")
    if manager is not None:
        manager.shutdown(wait=True, timeout_seconds=5)

    active_runs = db.session.scalars(
        select(PacketSimulationRun).where(
            PacketSimulationRun.status.in_(("QUEUED", "RUNNING", "PAUSED", "STOPPING"))
        )
    ).all()
    for run in active_runs:
        run.status = "CANCELLED"
        run.error = "Cancelled by scenario reset."
        run.completed_at = utcnow()

    restored_devices = db.session.scalars(
        select(NetworkDevice).where(
            or_(
                NetworkDevice.status.in_(FAILED_COMPONENT_STATES),
                NetworkDevice.status == "RECOVERING",
            )
        )
    ).all()
    for device in restored_devices:
        device.status = "HEALTHY"

    restored_links = db.session.scalars(
        select(NetworkLink).where(
            or_(
                NetworkLink.status.in_(FAILED_COMPONENT_STATES),
                NetworkLink.administrative_state.in_(("DOWN", "SHUTDOWN")),
            )
        )
    ).all()
    for link in restored_links:
        link.status = "HEALTHY"
        link.administrative_state = "UP"

    active_incidents = db.session.scalars(
        select(Incident).where(
            Incident.status.in_((
                "FAILURE_SUSPECTED",
                "FAILURE_CONFIRMED",
                "ALERT_GENERATED",
                "RECOVERING",
                "RECOVERY_FAILED",
                "ADMINISTRATOR_INVESTIGATION",
            ))
        )
    ).all()
    for incident in active_incidents:
        incident.status = "INCIDENT_CLOSED"
        incident.incident_closed_at = utcnow()
        for alert in db.session.scalars(
            select(Alert).where(
                Alert.incident_id == incident.id,
                Alert.status != "RESOLVED",
            )
        ).all():
            alert.status = "RESOLVED"
            alert.resolved_at = utcnow()

    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="RESET_SIMULATION_SCENARIO",
            target_type="NETWORK",
            target_id="SIMULATION",
            details=f"Restored {len(restored_devices)} devices and {len(restored_links)} links; preserved incident history.",
        )
    )
    db.session.commit()
    _network_engine().refresh()
    current_app.extensions["friday_active_route"] = None
    current_app.extensions["friday_simulation_reset"] = utcnow().isoformat()
    return jsonify({
        "reset": True,
        "cancelled_runs": len(active_runs),
        "restored_devices": len(restored_devices),
        "restored_links": len(restored_links),
        "closed_active_incidents": len(active_incidents),
    }), 200


@api_bp.post("/topology/reset")
@roles_required("ADMINISTRATOR")
def reset_topology():
    _cancel_active_runs_for_topology_change("Cancelled when topology was cleared.")
    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
    _set_active_network(None)
    db.session.commit()
    _network_engine().refresh()
    current_app.extensions["friday_active_route"] = None
    current_app.extensions["friday_network_mode"] = "SIMULATION"
    return jsonify({"reset": True, "devices": 0, "links": 0}), 200


@api_bp.post("/topology/links/<int:link_id>/restore")
@roles_required("ADMINISTRATOR")
def restore_topology_link(link_id):
    link = db.session.get(NetworkLink, link_id)
    if link is None:
        return jsonify({"error": "Link not found"}), 404
    if link.status not in FAILED_COMPONENT_STATES:
        return jsonify({"error": "Only a failed link can be restored"}), 409

    link.status = "HEALTHY"
    link.administrative_state = "UP"
    link.packet_loss = 0
    link.latency_ms = min(float(link.latency_ms or 10), 10)
    link.queue_capacity = max(int(link.queue_capacity or 50), 50)
    link.bandwidth = "1000Mbps"
    db.session.flush()
    engine = _network_engine()
    engine.refresh()
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="RESTORE_LINK",
            target_type="NETWORK_LINK",
            target_id=str(link.id),
            details=f"Restored simulated link {link.source_id}-{link.target_id}",
        )
    )

    component_ids = {
        f"{link.source_id}-{link.target_id}",
        f"{link.target_id}-{link.source_id}",
    }
    restored_incidents = db.session.scalars(
        select(Incident).where(
            Incident.affected_component_type == "LINK",
            Incident.affected_component_id.in_(component_ids),
            Incident.status.in_((
                "FAILURE_SUSPECTED",
                "FAILURE_CONFIRMED",
                "ALERT_GENERATED",
                "RECOVERING",
                "RECOVERY_FAILED",
                "ADMINISTRATOR_INVESTIGATION",
            )),
        )
    ).all()
    for incident in restored_incidents:
        route = incident.active_route or incident.backup_route or incident.original_route
        graph = engine.graph()
        successful = bool(
            route
            and len(route) >= 2
            and all(graph.has_node(node) for node in route)
            and all(
                graph.has_edge(route[index], route[index + 1])
                for index in range(len(route) - 1)
            )
        )
        incident.recovery_verification_started_ns = (
            incident.recovery_verification_started_ns or time.perf_counter_ns()
        )
        check_number = (
            db.session.scalar(
                select(RecoveryVerification.check_number)
                .where(RecoveryVerification.incident_id == incident.id)
                .order_by(RecoveryVerification.check_number.desc())
                .limit(1)
            )
            or 0
        ) + 1
        db.session.add(
            RecoveryVerification(
                incident_id=incident.id,
                check_number=check_number,
                successful=successful,
                details=(
                    "The restored component and active route are operational."
                    if successful
                    else "The restored component is up, but the active route is not operational."
                ),
            )
        )
        if not successful:
            incident.status = "RECOVERY_FAILED"
            db.session.add(
                Alert(
                    incident_id=incident.id,
                    category="RECOVERY_FAILED",
                    severity="CRITICAL",
                    title="Network recovery verification failed",
                    description="The link was restored, but the active end-to-end route failed verification.",
                    affected_component=incident.affected_component_id,
                    recommended_action="Investigate the route and run recovery verification again.",
                    status="OPEN",
                )
            )
            continue

        verified_ns = time.perf_counter_ns()
        incident.status = "RECOVERY_VERIFIED"
        incident.recovery_verified_ns = verified_ns
        incident.recovery_verification_ms = (
            verified_ns - incident.recovery_verification_started_ns
        ) / 1_000_000
        incident.total_recovery_ms = (
            verified_ns - incident.failure_first_observed_ns
        ) / 1_000_000
        incident.active_route = route
        for alert in db.session.scalars(
            select(Alert).where(
                Alert.incident_id == incident.id,
                Alert.status != "RESOLVED",
            )
        ).all():
            alert.status = "RESOLVED"
            alert.resolved_at = utcnow()
        db.session.add(
            Alert(
                incident_id=incident.id,
                category="NETWORK_RECOVERED",
                severity="RECOVERY",
                title="Network link restored",
                description="The simulated link was restored and the related incident was verified.",
                affected_component=incident.affected_component_id,
                recommended_action="Review the recovery timeline and close the incident if complete.",
                status="OPEN",
            )
        )
        record_auto_resolution(incident)

    db.session.commit()
    engine.refresh()
    return jsonify({
        "link": link.to_dict(),
        "restored_incidents": [incident.to_dict() for incident in restored_incidents],
    })


def _move_topology_history(direction):
    cursor = _topology_history_cursor()
    if direction == "undo":
        entry = db.session.scalar(
            select(TopologyHistoryEntry)
            .where(TopologyHistoryEntry.id <= cursor)
            .order_by(TopologyHistoryEntry.id.desc())
            .limit(1)
        )
        if entry is None:
            return jsonify({"error": "There are no topology changes to undo."}), 409
        expected = entry.after_configuration
        target = entry.before_configuration
        target_statuses = entry.before_statuses
    else:
        entry = db.session.scalar(
            select(TopologyHistoryEntry)
            .where(TopologyHistoryEntry.id > cursor)
            .order_by(TopologyHistoryEntry.id)
            .limit(1)
        )
        if entry is None:
            return jsonify({"error": "There are no topology changes to redo."}), 409
        expected = entry.before_configuration
        target = entry.after_configuration
        target_statuses = entry.after_statuses

    if _topology_configuration() != expected:
        return jsonify({
            "error": "Topology history no longer matches the current configuration. Refresh before continuing.",
            "version": _topology_version(),
        }), 409

    try:
        _replace_topology_configuration(target, target_statuses)
    except (TypeError, ValueError) as error:
        db.session.rollback()
        current_app.logger.exception("Stored topology history could not be restored.")
        return jsonify({"error": "Topology history could not be restored safely."}), 409

    if direction == "undo":
        previous_id = db.session.scalar(
            select(TopologyHistoryEntry.id)
            .where(TopologyHistoryEntry.id < entry.id)
            .order_by(TopologyHistoryEntry.id.desc())
            .limit(1)
        )
        _set_topology_history_cursor(previous_id or 0)
    else:
        _set_topology_history_cursor(entry.id)
    db.session.commit()
    current_app.extensions["friday_active_route"] = None
    _network_engine().refresh()
    return jsonify({
        direction: True,
        "version": _topology_version(),
        "history": _topology_history_state(),
    })


@api_bp.post("/topology/undo")
@roles_required("ADMINISTRATOR")
def undo_topology():
    return _move_topology_history("undo")


@api_bp.post("/topology/redo")
@roles_required("ADMINISTRATOR")
def redo_topology():
    return _move_topology_history("redo")


@api_bp.get("/topology/snapshots")
@roles_required("ADMINISTRATOR")
def list_topology_snapshots():
    snapshots = db.session.scalars(
        select(TopologySnapshot).order_by(TopologySnapshot.created_at.desc())
    ).all()
    return jsonify(
        {
            "snapshots": [
                {
                    "id": snapshot.id,
                    "name": snapshot.name,
                    "created_at": snapshot.created_at.isoformat(),
                }
                for snapshot in snapshots
            ]
        }
    )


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


@api_bp.post("/topology/snapshots/<int:snapshot_id>/load")
@roles_required("ADMINISTRATOR")
def load_topology_snapshot(snapshot_id):
    snapshot = db.session.get(TopologySnapshot, snapshot_id)
    if snapshot is None:
        return jsonify({"error": "Topology snapshot not found"}), 404

    configuration = snapshot.configuration
    devices = configuration.get("devices") if isinstance(configuration, dict) else None
    links = configuration.get("links") if isinstance(configuration, dict) else None
    if not isinstance(devices, list) or not isinstance(links, list):
        return jsonify({"error": "Snapshot topology configuration is invalid"}), 400

    device_ids = set()
    restored_devices = []
    supported_device_types = {
        "HOST","LAPTOP","WORKSTATION","SERVER","FILE_SERVER","WEB_SERVER","DATABASE_SERVER","APPLICATION_SERVER","PRINTER","IP_PHONE","CAMERA","IOT_DEVICE",
        "SWITCH","L3_SWITCH","CORE_SWITCH","DISTRIBUTION_SWITCH","ACCESS_SWITCH","HUB","BRIDGE","ROUTER","CORE_ROUTER","EDGE_ROUTER","WIRELESS_ROUTER","GATEWAY",
        "FIREWALL","NGFW","IDS","IPS","VPN_GATEWAY","SECURITY_APPLIANCE","LOAD_BALANCER","ACCESS_POINT","WIRELESS_CONTROLLER","SMARTPHONE","TABLET","WIRELESS_LAPTOP",
        "CLOUD","INTERNET","ISP","MODEM","NAS","DATACENTRE","VIRTUAL_MACHINE","CONTAINER_HOST","CUSTOM",
    }
    supported_statuses = {
        "HEALTHY",
        "DEGRADED",
        "FAILURE_SUSPECTED",
        "FAILURE_CONFIRMED",
        "RECOVERING",
        "RECOVERED",
        "RECOVERY_FAILED",
        "UNRESOLVED",
    }
    from .network.configuration import validate_ip_configuration
    snapshot_addresses = {}
    for item in devices:
        if not isinstance(item, dict):
            return jsonify({"error": "Snapshot contains an invalid device"}), 400
        device_id = item.get("device_id")
        name = item.get("name")
        device_type = item.get("device_type")
        status = item.get("status", "HEALTHY")
        if (
            not isinstance(device_id, str)
            or not device_id.strip()
            or not isinstance(name, str)
            or not name.strip()
            or not isinstance(device_type, str)
            or device_type not in supported_device_types
            or not isinstance(status, str)
            or status not in supported_statuses
            or device_id in device_ids
        ):
            return jsonify({"error": "Snapshot contains invalid or duplicate device data"}), 400
        ip_address = item.get("ip_address")
        properties = item.get("properties") if isinstance(item.get("properties"), dict) else {}
        try:
            parsed_ip = validate_ip_configuration(ip_address, properties)
        except ValueError as error:
            return jsonify({"error": f"Snapshot device {device_id}: {error}"}), 400
        if parsed_ip is not None:
            address_key = str(parsed_ip)
            if address_key in snapshot_addresses:
                return jsonify({
                    "error": (
                        f"Snapshot has duplicate IP address {address_key} on devices "
                        f"{snapshot_addresses[address_key]} and {device_id}."
                    )
                }), 400
            snapshot_addresses[address_key] = device_id
        device_ids.add(device_id)
        restored_devices.append(
            NetworkDevice(
                device_id=device_id,
                name=name,
                device_type=device_type,
                ip_address=ip_address,
                location=item.get("location"),
                status=status,
                position_x=float(item.get("position", {}).get("x", 0)) if isinstance(item.get("position"), dict) else 0,
                position_y=float(item.get("position", {}).get("y", 0)) if isinstance(item.get("position"), dict) else 0,
                properties=properties,
            )
        )

    restored_links = []
    seen_links = set()
    for item in links:
        if not isinstance(item, dict):
            return jsonify({"error": "Snapshot contains an invalid link"}), 400
        source = item.get("source")
        target = item.get("target")
        weight = item.get("weight", 1)
        status = item.get("status", "HEALTHY")
        pair = tuple(sorted((source, target))) if isinstance(source, str) and isinstance(target, str) else ()
        if (
            not pair
            or source not in device_ids
            or target not in device_ids
            or source == target
            or pair in seen_links
            or not isinstance(weight, int)
            or isinstance(weight, bool)
            or not 1 <= weight <= 10000
            or not isinstance(status, str)
            or status not in supported_statuses
        ):
            return jsonify({"error": "Snapshot contains invalid link data"}), 400
        seen_links.add(pair)
        restored_links.append(
            NetworkLink(
                source_id=source,
                target_id=target,
                weight=weight,
                status=status,
                connection_type=item.get("connection_type", "ETHERNET"),
                source_interface=item.get("source_interface"),
                target_interface=item.get("target_interface"),
                bandwidth=item.get("bandwidth"),
                queue_capacity=item.get("queue_capacity", 50),
                latency_ms=item.get("latency_ms"),
                packet_loss=item.get("packet_loss"),
                administrative_state=item.get("administrative_state", "UP"),
            )
        )

    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
    db.session.add_all(restored_devices + restored_links)
    db.session.add(
        AuditLog(
            actor_id=current_user.id,
            action="LOAD_TOPOLOGY_SNAPSHOT",
            target_type="TOPOLOGY_SNAPSHOT",
            target_id=str(snapshot.id),
            details=f"Loaded topology snapshot {snapshot.name}",
        )
    )
    db.session.commit()
    engine = _network_engine()
    engine.refresh()
    active_route = _topology_route(engine)
    current_app.extensions["friday_network_mode"] = "SIMULATION"
    current_app.extensions["friday_active_route"] = (
        active_route["path"] if active_route["available"] else None
    )
    return jsonify(
        {
            "snapshot": {"id": snapshot.id, "name": snapshot.name},
            "device_count": len(restored_devices),
            "link_count": len(restored_links),
        }
    )


@api_bp.get("/admin/dashboard")
@roles_required("ADMINISTRATOR")
def admin_dashboard():
    engine = _network_engine()
    engine.refresh()
    monitoring = current_app.extensions["friday_monitoring"].status()
    metrics = _dashboard_metrics()
    health = calculate_network_health()
    metrics["network_health"] = health["status"]
    source, destination = _topology_endpoints(engine)
    primary = _route_between(engine, source, destination) if source else {"path": [], "available": False}
    routes = engine.all_paths(source, destination) if source else {"paths": [], "available": False}
    alerts = db.session.scalars(
        select(Alert).order_by(Alert.created_at.desc()).limit(6)
    ).all()
    return jsonify(
        {
            "system": {
                "mode": current_app.extensions["friday_network_mode"],
                "network_engine": "INITIALIZED",
                "network_health": health["status"],
                "network_health_details": health,
                "monitoring": (
                    "RUNNING"
                    if monitoring["running"]
                    else "ERROR"
                    if monitoring["last_error"]
                    else "READY"
                ),
                "recovery": "AVAILABLE",
                "auto_resolve_incidents": auto_resolve_enabled(),
            },
            "metrics": metrics,
            "topology": {
                "devices": [
                    device.to_dict()
                    for device in db.session.scalars(
                        select(NetworkDevice).order_by(NetworkDevice.device_id)
                    ).all()
                ],
                "links": [
                    link.to_dict()
                    for link in db.session.scalars(select(NetworkLink)).all()
                ],
                "primary_route": primary["path"] if primary["available"] else None,
                "active_route": current_app.extensions["friday_active_route"],
                "available_routes": routes["paths"],
                "version": _topology_version(),
                "active_network": _get_active_network(),
            },
            "activity": [alert.to_dict() for alert in alerts],
            "notifications": [alert.to_dict() for alert in alerts],
        }
    )


@api_bp.get("/routing/tables")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_routing_tables():
    engine = _network_engine()
    engine.refresh()
    return jsonify({
        "tables": [
            {
                "device_id": device_id,
                "routes": engine.routing_table(device_id),
            }
            for device_id in sorted(engine.graph().nodes)
        ]
    })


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
    access_changed = False

    if "role" in payload:
        role_name = payload["role"]
        if role_name not in ("ADMINISTRATOR", "SECURITY_ANALYST"):
            return jsonify({"error": "Role must be ADMINISTRATOR or SECURITY_ANALYST"}), 400
        role = db.session.scalar(select(Role).where(Role.name == role_name))
        if role is None:
            return jsonify({"error": "Role is not initialized"}), 503
        if user.role_id != role.id:
            user.role = role
            access_changed = True
            changes.append(f"role={role_name}")

    if "active" in payload:
        if not isinstance(payload["active"], bool):
            return jsonify({"error": "Active must be a boolean"}), 400
        if user.active != payload["active"]:
            user.active = payload["active"]
            access_changed = True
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
        if access_changed:
            from .realtime import revoke_simulation_room_access

            revoke_simulation_room_access(user.id)

    return jsonify({"user": user.to_dict()})


@api_bp.get("/analyst/status")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def analyst_status():
    engine = _network_engine()
    return jsonify(
        {
            "mode": current_app.extensions["friday_network_mode"],
            "network_engine": "INITIALIZED" if engine.graph() is not None else "UNAVAILABLE",
        }
    )


@api_bp.get("/analyst/dashboard")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def analyst_dashboard():
    monitoring = current_app.extensions["friday_monitoring"].status()
    metrics = _dashboard_metrics()
    health = calculate_network_health()
    metrics["network_health"] = health["status"]
    alerts = db.session.scalars(
        select(Alert).order_by(Alert.created_at.desc()).limit(100)
    ).all()
    incidents = db.session.scalars(
        select(Incident).order_by(Incident.created_at.desc()).limit(100)
    ).all()
    return jsonify(
        {
            "system": {
                "mode": current_app.extensions["friday_network_mode"],
                "network_health": health["status"],
                "network_health_details": health,
                "monitoring": (
                    "RUNNING"
                    if monitoring["running"]
                    else "ERROR"
                    if monitoring["last_error"]
                    else "READY"
                ),
            },
            "summary": {
                "critical_alerts": sum(
                    alert.severity == "CRITICAL" and alert.status != "RESOLVED"
                    for alert in alerts
                ),
                "active_incidents": metrics["active_incidents"],
                "open_alerts": metrics["open_alerts"],
                "recovered_incidents": metrics["successful_recoveries"],
            },
            "alerts": [alert.to_dict() for alert in alerts],
            "incidents": [incident.to_dict() for incident in incidents],
            "recovery_history": [],
        }
    )


@api_bp.get("/simulation/runs")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def list_simulation_runs():
    limit = min(100, max(1, int(request.args.get("limit", "30"))))
    runs = db.session.scalars(
        select(PacketSimulationRun).order_by(PacketSimulationRun.created_at.desc()).limit(limit)
    ).all()
    return jsonify({"runs": [run.to_dict() for run in runs]}), 200


@api_bp.post("/topology/devices/<int:device_database_id>/restore")
@roles_required("ADMINISTRATOR")
def restore_topology_device(device_database_id):
    from .network.recovery import restore_device_and_verify

    device = db.session.get(NetworkDevice, device_database_id)
    if device is None:
        return jsonify({"error": "Device not found"}), 404

    result = restore_device_and_verify(
        device,
        method="MANUAL",
        actor_id=current_user.id,
    )
    status_code = 200 if result["restored"] else 409
    return jsonify(result), status_code


@api_bp.post("/recovery/auto-restore")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def trigger_automatic_device_restoration():
    from .network.recovery import restore_device_and_verify

    failed_devices = db.session.scalars(
        select(NetworkDevice).where(NetworkDevice.status.in_(FAILED_COMPONENT_STATES))
    ).all()
    results = []
    for device in failed_devices:
        results.append(
            restore_device_and_verify(
                device,
                method="AUTOMATIC",
                actor_id=current_user.id,
            )
        )
    return jsonify({
        "attempted": len(results),
        "restored": sum(1 for r in results if r["restored"]),
        "failed": sum(1 for r in results if not r["restored"]),
        "results": results,
    }), 200


@api_bp.get("/reports/types")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def list_report_types():
    from .reports import REPORT_TYPES
    return jsonify({
        "types": [{"id": key, "name": label} for key, label in REPORT_TYPES.items()]
    }), 200


@api_bp.get("/reports/preview")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def preview_report():
    from .reports import generate_report_data
    report_type = str(request.args.get("type", "incident_history")).strip()
    try:
        days = min(365, max(1, int(request.args.get("days", "30"))))
    except ValueError:
        return jsonify({"error": "days must be an integer"}), 400
    simulation_id = str(request.args.get("simulation_id", "")).strip() or None
    network_id = str(request.args.get("network_id", "")).strip() or None
    status_filter = str(request.args.get("status", "")).strip() or None
    try:
        report = generate_report_data(
            report_type,
            days=days,
            simulation_id=simulation_id,
            network_id=network_id,
            status_filter=status_filter,
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    return jsonify(report), 200


@api_bp.get("/reports/export")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def export_report():
    from .reports import generate_report_data, render_report_csv, render_report_pdf
    report_type = str(request.args.get("type", "incident_history")).strip()
    fmt = str(request.args.get("format", "csv")).strip().lower()
    if fmt not in {"csv", "pdf"}:
        return jsonify({"error": "format must be csv or pdf"}), 400
    try:
        days = min(365, max(1, int(request.args.get("days", "30"))))
    except ValueError:
        return jsonify({"error": "days must be an integer"}), 400
    simulation_id = str(request.args.get("simulation_id", "")).strip() or None
    network_id = str(request.args.get("network_id", "")).strip() or None
    status_filter = str(request.args.get("status", "")).strip() or None
    try:
        report = generate_report_data(
            report_type,
            days=days,
            simulation_id=simulation_id,
            network_id=network_id,
            status_filter=status_filter,
        )
    except ValueError as error:
        return jsonify({"error": str(error)}), 400

    filename = f"friday-{report_type.replace('_', '-')}.{fmt}"
    if fmt == "pdf":
        pdf_bytes = render_report_pdf(report)
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )
    csv_text = render_report_csv(report)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


DEFAULT_PREFERENCES = {
    "general": {
        "default_view": "overview",
        "default_topology": "redundant",
        "time_format_24h": True,
        "date_locale": "en-IN",
    },
    "visualization": {
        "show_device_labels": True,
        "show_link_labels": True,
        "show_grid": True,
        "animate_packets": True,
        "auto_orbit": False,
        "default_fullscreen": False,
        "node_scale": 1.2,
    },
    "simulation": {
        "default_speed": 1,
        "ultra_slow_enabled": True,
        "default_protocol": "ICMP",
        "default_packet_count": 1,
        "default_ttl": 64,
    },
    "recovery": {
        "mode": "AUTOMATIC",
        "verify_connectivity": True,
        "auto_resolve_incidents": False,
    },
    "notifications": {
        "simulation_events": True,
        "device_failures": True,
        "link_failures": True,
        "recovery_events": True,
        "verification_failures": True,
        "application_errors": True,
    },
}
USER_PREFERENCES_KEY = "friday_system_preferences"


@api_bp.get("/settings/preferences")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def get_system_preferences():
    setting = db.session.get(SystemSetting, USER_PREFERENCES_KEY)
    stored = {}
    if setting and setting.value:
        try:
            parsed = json.loads(setting.value)
            if isinstance(parsed, dict):
                stored = parsed
        except json.JSONDecodeError:
            stored = {}
    merged = {
        section: {**defaults, **(stored.get(section) or {})}
        for section, defaults in DEFAULT_PREFERENCES.items()
    }
    merged["recovery"]["auto_resolve_incidents"] = auto_resolve_enabled()
    return jsonify({"preferences": merged}), 200


@api_bp.put("/settings/preferences")
@roles_required("ADMINISTRATOR")
def update_system_preferences():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Preferences payload must be a JSON object"}), 400
    current_setting = db.session.get(SystemSetting, USER_PREFERENCES_KEY)
    current = {}
    if current_setting and current_setting.value:
        try:
            current = json.loads(current_setting.value)
        except json.JSONDecodeError:
            current = {}
    merged = {
        section: {
            **defaults,
            **(current.get(section) or {}),
            **(payload.get(section) if isinstance(payload.get(section), dict) else {}),
        }
        for section, defaults in DEFAULT_PREFERENCES.items()
    }
    serialized = json.dumps(merged)
    if current_setting is None:
        db.session.add(SystemSetting(key=USER_PREFERENCES_KEY, value=serialized))
    else:
        current_setting.value = serialized
        current_setting.updated_at = utcnow()
    if "auto_resolve_incidents" in (payload.get("recovery") or {}):
        auto_val = bool(merged["recovery"]["auto_resolve_incidents"])
        auto_setting = db.session.get(SystemSetting, AUTO_RESOLVE_SETTING)
        if auto_setting is None:
            db.session.add(SystemSetting(key=AUTO_RESOLVE_SETTING, value=str(auto_val).lower()))
        else:
            auto_setting.value = str(auto_val).lower()
            auto_setting.updated_at = utcnow()
    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="UPDATE_SYSTEM_PREFERENCES",
        target_type="SYSTEM_SETTING",
        target_id=USER_PREFERENCES_KEY,
        details="Updated persistent FRIDAY AI preferences",
    ))
    db.session.commit()
    return jsonify({"preferences": merged}), 200


@api_bp.get("/diagnostics")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def system_diagnostics():
    from sqlalchemy import text
    db_connected = False
    db_error = None
    try:
        db.session.execute(text("SELECT 1"))
        db_connected = True
    except Exception as exc:
        db_error = str(exc)

    monitoring = current_app.extensions["friday_monitoring"].status()
    engine = current_app.extensions.get("friday_network_engine")
    sim_manager = current_app.extensions.get("friday_simulation_manager")
    active_runs = len(getattr(sim_manager, "_controls", {})) if sim_manager else 0
    return jsonify({
        "backend_status": "CONNECTED",
        "database_connected": db_connected,
        "database_error": db_error,
        "monitoring_running": bool(monitoring.get("running")),
        "monitoring_error": monitoring.get("last_error"),
        "network_engine_ready": engine is not None and engine.graph() is not None,
        "simulation_engine_ready": sim_manager is not None,
        "active_simulation_workers": active_runs,
        "network_mode": current_app.extensions.get("friday_network_mode", "SIMULATION"),
        "active_network": _get_active_network(),
        "app_version": "2.0.0",
        "checked_at": utcnow().isoformat(),
    }), 200
