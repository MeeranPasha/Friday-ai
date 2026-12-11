from functools import wraps
import time
from pathlib import Path
import os
from datetime import datetime, timedelta, timezone
from io import StringIO
import csv

from flask import Blueprint, current_app, jsonify, request, Response
from flask_login import current_user, login_required
from sqlalchemy import delete, func, or_, select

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
    PacketTracerConnection,
    RecoveryVerification,
    Role,
    SystemSetting,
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
            route = engine.shortest_path(source, destination)
            if route["available"]:
                current_app.extensions["friday_active_route"] = route["path"]
    return engine


def _topology_endpoints(engine):
    graph = engine.graph()
    nodes = sorted(graph.nodes)
    if len(nodes) < 2:
        return None, None
    endpoints = sorted(node for node in nodes if graph.degree(node) == 1)
    candidates = endpoints if len(endpoints) >= 2 else nodes
    return candidates[0], candidates[-1]


def _topology_route(engine, ranked=False):
    source, destination = _topology_endpoints(engine)
    if source is None:
        return [] if ranked else {"path": [], "available": False}
    return engine.ranked_paths(source, destination) if ranked else engine.shortest_path(source, destination)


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
    packet_event_count = db.session.scalar(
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
        "packet_event_count": packet_event_count,
        "traffic_observation_count": traffic_observation_count,
        "detected_anomalies": anomaly_count,
    }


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


@api_bp.get("/integrations/packet-tracer/status")
@roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
def packet_tracer_status():
    from .integrations.packet_tracer import PacketTracerAdapter
    status = PacketTracerAdapter().status()
    record = db.session.scalar(select(PacketTracerConnection).order_by(PacketTracerConnection.id.desc()).limit(1))
    if record is None:
        record = PacketTracerConnection()
        db.session.add(record)
    record.executable_path = status["executable"]
    record.installed_version = status["installed_version"]
    record.running = status["running"]
    record.last_checked_at = utcnow()
    record.details = status
    if status["executable"] is None:
        record.integration_status = "NOT_INSTALLED"
    elif status["running"]:
        record.integration_status = "PACKET_TRACER_RUNNING"
    elif record.integration_status == "INTEGRATION_READY" and record.topology_format == "JSON":
        record.integration_status = "INTEGRATION_READY"
    elif record.topology_format and record.selected_topology_path:
        record.integration_status = "TOPOLOGY_LOADED"
    else:
        record.integration_status = "PACKET_TRACER_DETECTED"
    db.session.commit()
    status["connection"] = record.to_dict()
    status["topology_loaded"] = bool(record.topology_format and record.selected_topology_path)
    status["integration_status"] = record.integration_status
    status["network_mode"] = current_app.extensions["friday_network_mode"]
    status["topology_source"] = (
        "CISCO_PACKET_TRACER"
        if current_app.extensions["friday_network_mode"] == "PACKET_TRACER"
        else "NETWORKX_SIMULATION"
    )
    return jsonify({"packet_tracer": status}), 200


@api_bp.post("/integrations/packet_tracer/launch")
@roles_required("ADMINISTRATOR")
def packet_tracer_launch():
    from .integrations.packet_tracer import PacketTracerAdapter
    payload = request.get_json(silent=True) or {}
    pkt_path = payload.get("pkt_path") if isinstance(payload, dict) else None
    result = PacketTracerAdapter().launch(pkt_path)
    if not result["launched"]:
        return jsonify({"error": result["error"], "packet_tracer": PacketTracerAdapter().status()}), 404
    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="LAUNCH_PACKET_TRACER",
        target_type="EXTERNAL_INTEGRATION",
        target_id="CISCO_PACKET_TRACER",
        details=f"Launched Packet Tracer{(' with ' + pkt_path) if pkt_path else ''}",
    ))
    record = db.session.scalar(select(PacketTracerConnection).order_by(PacketTracerConnection.id.desc()).limit(1))
    if record is None:
        record = PacketTracerConnection()
        db.session.add(record)
    record.running = True
    record.executable_path = PacketTracerAdapter().find_executable()
    record.installed_version = PacketTracerAdapter().detect_installed_version()
    record.integration_status = "PACKET_TRACER_RUNNING"
    record.last_checked_at = utcnow()
    if pkt_path:
        record.selected_topology_path = str(Path(pkt_path).expanduser().resolve())
        record.topology_format = "PKT"
        record.topology_source = "CISCO_PACKET_TRACER"
        record.integration_status = "TOPOLOGY_LOADED"
    db.session.commit()
    return jsonify({"packet_tracer": result}), 200


@api_bp.post("/integrations/packet-tracer/upload")
@roles_required("ADMINISTRATOR")
def packet_tracer_upload():
    from werkzeug.utils import secure_filename
    from .integrations.packet_tracer import PacketTracerAdapter

    uploaded = request.files.get("file")
    if uploaded is None:
        return jsonify({"error": "A Cisco topology file is required"}), 400
    filename = secure_filename(uploaded.filename or "")
    if not filename:
        return jsonify({"error": "Invalid Cisco topology filename"}), 400
    if not filename.lower().endswith(".pkt"):
        return jsonify({"error": "Upload a Cisco Packet Tracer .pkt file"}), 400

    directory = Path(current_app.instance_path) / "packet_tracer_imports"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / filename
    uploaded.save(destination)

    result = PacketTracerAdapter().launch(str(destination))
    if not result["launched"]:
        return jsonify({"error": result["error"], "packet_tracer": PacketTracerAdapter().status()}), 404

    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="IMPORT_PACKET_TRACER_FILE",
        target_type="EXTERNAL_INTEGRATION",
        target_id=filename,
        details="Operator uploaded a .pkt file and opened it in Cisco Packet Tracer; proprietary topology parsing was not performed.",
    ))
    record = db.session.scalar(select(PacketTracerConnection).order_by(PacketTracerConnection.id.desc()).limit(1))
    if record is None:
        record = PacketTracerConnection()
        db.session.add(record)
    record.running = True
    record.executable_path = PacketTracerAdapter().find_executable()
    record.installed_version = PacketTracerAdapter().detect_installed_version()
    record.selected_topology_path = str(destination)
    record.topology_format = "PKT"
    record.topology_source = "CISCO_PACKET_TRACER"
    record.integration_status = "TOPOLOGY_LOADED"
    record.last_synced_at = utcnow()
    record.details = {"pkt_launch": True, "direct_parsing": False}
    db.session.commit()
    return jsonify({
        "packet_tracer": result,
        "topology_imported": False,
        "format": "PKT",
        "message": "The .pkt file was opened in Cisco Packet Tracer. Import a structured JSON topology to synchronize FRIDAY AI.",
    }), 200


@api_bp.post("/integrations/packet-tracer/import")
@roles_required("ADMINISTRATOR")
def packet_tracer_import():
    from werkzeug.exceptions import BadRequest
    from .integrations.packet_tracer import PacketTracerAdapter

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        uploaded = request.files.get("topology")
        if uploaded is None:
            return jsonify({"error": "A topology JSON object or topology file is required"}), 400
        filename = (uploaded.filename or "").lower()
        if not filename.endswith(".json"):
            return jsonify({"error": "Packet Tracer topology exchange files must use .json"}), 400
        try:
            import json
            payload = json.loads(uploaded.read().decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return jsonify({"error": "The topology file contains invalid UTF-8 JSON"}), 400
        except BadRequest:
            return jsonify({"error": "The topology file could not be read"}), 400

    adapter = PacketTracerAdapter()
    try:
        topology = adapter.normalize(payload)
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400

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
            latency_ms=item["latency_ms"],
            packet_loss=item["packet_loss"],
            administrative_state=item["administrative_state"],
        )
        for item in topology["links"]
    ])
    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="IMPORT_PACKET_TRACER_TOPOLOGY",
        target_type="NETWORK_TOPOLOGY",
        target_id="CISCO_PACKET_TRACER",
        details=(
            f"Imported {len(devices)} Packet Tracer devices and "
            f"{len(topology['links'])} connections"
        ),
    ))
    record = db.session.scalar(select(PacketTracerConnection).order_by(PacketTracerConnection.id.desc()).limit(1))
    if record is None:
        record = PacketTracerConnection()
        db.session.add(record)
    record.selected_topology_path = None
    record.topology_format = "JSON"
    record.topology_source = "CISCO_PACKET_TRACER_MANIFEST"
    record.device_count = len(devices)
    record.link_count = len(topology["links"])
    record.integration_status = "INTEGRATION_READY"
    record.last_synced_at = utcnow()
    record.details = {
        "structured_manifest": True,
        "device_count": len(devices),
        "link_count": len(topology["links"]),
    }
    db.session.commit()
    current_app.extensions["friday_network_mode"] = "PACKET_TRACER"
    current_app.extensions["friday_active_route"] = None
    _network_engine().refresh()
    emit_network_event(
        "packet_tracer.topology.imported",
        "NETWORK_TOPOLOGY",
        "CISCO_PACKET_TRACER",
        details={
            "source": "CISCO_PACKET_TRACER",
            "device_count": len(devices),
            "link_count": len(topology["links"]),
        },
    )
    return jsonify({
        "topology": {
            "mode": "PACKET_TRACER",
            "device_count": len(devices),
            "link_count": len(topology["links"]),
            "source": "CISCO_PACKET_TRACER",
        }
    }), 201


@api_bp.post("/integrations/packet_tracer/events")
@roles_required("ADMINISTRATOR")
def packet_tracer_event():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "A JSON object is required"}), 400
    component_type = str(payload.get("component_type", "")).strip().upper()
    component_id = str(payload.get("component_id", "")).strip()
    action = str(payload.get("action", "")).strip().upper()
    if component_type not in ("DEVICE", "LINK"):
        return jsonify({"error": "component_type must be DEVICE or LINK"}), 400
    if not component_id:
        return jsonify({"error": "component_id is required"}), 400
    if action not in ("DISCONNECT", "RESTORE", "STATUS_UPDATE"):
        return jsonify({"error": "action must be DISCONNECT, RESTORE, or STATUS_UPDATE"}), 400

    if component_type == "DEVICE":
        device = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == component_id)
        )
        if device is None:
            return jsonify({"error": "Packet Tracer device not found"}), 404
        if action == "DISCONNECT":
            device.status = "FAILURE_CONFIRMED"
        elif action == "RESTORE":
            device.status = "HEALTHY"
        else:
            status = str(payload.get("status", "")).strip().upper()
            if status not in ("HEALTHY", "DEGRADED", "FAILURE_CONFIRMED", "UNRESOLVED"):
                return jsonify({"error": "Unsupported component status"}), 400
            device.status = status
        event_component_id = component_id
        event_link_id = None
    else:
        link = None
        if payload.get("link_id") is not None:
            link = db.session.get(NetworkLink, payload["link_id"])
        if link is None:
            source, separator, target = component_id.partition("-")
            if separator:
                link = db.session.scalar(
                    select(NetworkLink).where(
                        or_(
                            (NetworkLink.source_id == source) & (NetworkLink.target_id == target),
                            (NetworkLink.source_id == target) & (NetworkLink.target_id == source),
                        )
                    )
                )
        if link is None:
            return jsonify({"error": "Packet Tracer link not found"}), 404
        if action == "DISCONNECT":
            link.status = "FAILURE_CONFIRMED"
        elif action == "RESTORE":
            link.status = "HEALTHY"
        else:
            status = str(payload.get("status", "")).strip().upper()
            if status not in ("HEALTHY", "DEGRADED", "FAILURE_CONFIRMED", "UNRESOLVED"):
                return jsonify({"error": "Unsupported component status"}), 400
            link.status = status
        event_component_id = f"{link.source_id}-{link.target_id}"
        event_link_id = link.id

    db.session.commit()
    _network_engine().refresh()
    current_app.extensions["friday_network_mode"] = "PACKET_TRACER"

    service = current_app.extensions["friday_monitoring"]
    if action == "DISCONNECT":
        endpoints = None
        if component_type == "LINK":
            endpoints = (link.source_id, link.target_id)
        service._first_failure_observed[(component_type, event_component_id)] = (
            utcnow(),
            time.perf_counter_ns(),
        )
        service._record_confirmed_failure(component_type, event_component_id, endpoints)
    elif action == "RESTORE":
        if component_type == "LINK":
            db.session.commit()
            restore_topology_link.__wrapped__(event_link_id)

    db.session.add(AuditLog(
        actor_id=current_user.id,
        action="PACKET_TRACER_EVENT",
        target_type=component_type,
        target_id=event_component_id,
        details=f"Received {action} observation from Cisco Packet Tracer",
    ))
    db.session.commit()
    emit_network_event(
        "packet_tracer.event.received",
        component_type,
        event_component_id,
        details={"source": "CISCO_PACKET_TRACER", "action": action},
    )
    return jsonify({
        "event": {
            "source": "CISCO_PACKET_TRACER",
            "component_type": component_type,
            "component_id": event_component_id,
            "action": action,
        }
    }), 200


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
    ranked_routes = (
        engine.ranked_paths(*route_endpoints)
        if route_endpoints
        and all(engine.graph().has_node(node) for node in route_endpoints)
        else []
    )
    ranked_routes = ranked_routes if isinstance(ranked_routes, list) else []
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
                description="The active route passed all configured consecutive connectivity checks.",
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
                description="The active route did not pass the configured recovery verification checks.",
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
    engine = _network_engine()
    engine.refresh()

    source, destination = _topology_endpoints(engine)
    primary = engine.shortest_path(source, destination) if source else {"path": [], "available": False}
    routes = engine.all_paths(source, destination) if source else {"paths": [], "available": False}

    return jsonify(
        {
            "mode": current_app.extensions["friday_network_mode"],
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
    position = payload.get("position")
    properties = payload.get("properties")

    if not 1 <= len(device_id) <= 80:
        return jsonify({"error": "Device ID must contain 1 to 80 characters"}), 400
    if not 1 <= len(name) <= 120:
        return jsonify({"error": "Device name must contain 1 to 120 characters"}), 400
    if device_type not in (
        "HOST","LAPTOP","WORKSTATION","SERVER","FILE_SERVER","WEB_SERVER","DATABASE_SERVER","APPLICATION_SERVER","PRINTER","IP_PHONE","CAMERA","IOT_DEVICE",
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

    if "name" in payload:
        name = str(payload["name"]).strip()
        if not 1 <= len(name) <= 120:
            return jsonify({"error": "Device name must contain 1 to 120 characters"}), 400
        device.name = name
    if "device_type" in payload:
        device_type = str(payload["device_type"]).strip().upper()
        if device_type not in (
            "HOST","LAPTOP","WORKSTATION","SERVER","FILE_SERVER","WEB_SERVER","DATABASE_SERVER","APPLICATION_SERVER","PRINTER","IP_PHONE","CAMERA","IOT_DEVICE",
            "SWITCH","L3_SWITCH","CORE_SWITCH","DISTRIBUTION_SWITCH","ACCESS_SWITCH","HUB","BRIDGE","ROUTER","CORE_ROUTER","EDGE_ROUTER","WIRELESS_ROUTER","GATEWAY",
            "FIREWALL","NGFW","IDS","IPS","VPN_GATEWAY","SECURITY_APPLIANCE","LOAD_BALANCER","ACCESS_POINT","WIRELESS_CONTROLLER","SMARTPHONE","TABLET","WIRELESS_LAPTOP",
            "CLOUD","INTERNET","ISP","MODEM","NAS","DATACENTRE","VIRTUAL_MACHINE","CONTAINER_HOST","CUSTOM"
        ):
            return jsonify({"error": "Unsupported device type"}), 400
        device.device_type = device_type
    if "ip_address" in payload:
        device.ip_address = str(payload["ip_address"]).strip() if payload["ip_address"] else None
    if "location" in payload:
        device.location = str(payload["location"]).strip() if payload["location"] else None
    if "position" in payload:
        position = payload["position"]
        if not isinstance(position, dict) or not isinstance(position.get("x"), (int, float)) or not isinstance(position.get("y"), (int, float)):
            return jsonify({"error": "Position must contain numeric x and y values"}), 400
        device.position_x = float(position["x"])
        device.position_y = float(position["y"])
    if "properties" in payload:
        if not isinstance(payload["properties"], dict):
            return jsonify({"error": "Device properties must be a JSON object"}), 400
        device.properties = payload["properties"]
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

    link = NetworkLink(
        source_id=source,
        target_id=target,
        weight=weight,
        status="HEALTHY",
        connection_type=connection_type,
        source_interface=str(source_interface).strip() if source_interface else None,
        target_interface=str(target_interface).strip() if target_interface else None,
        bandwidth=str(bandwidth).strip() if bandwidth else None,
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
    if "administrative_state" in payload:
        state = str(payload["administrative_state"]).strip().upper()
        if state not in ("UP", "DOWN", "SHUTDOWN"):
            return jsonify({"error": "Unsupported administrative state"}), 400
        link.administrative_state = state
    db.session.commit()
    _network_engine().refresh()
    return jsonify({"link": link.to_dict()})


@api_bp.post("/topology/reset")
@roles_required("ADMINISTRATOR")
def reset_topology():
    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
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
        device_ids.add(device_id)
        restored_devices.append(
            NetworkDevice(
                device_id=device_id,
                name=name,
                device_type=device_type,
                ip_address=item.get("ip_address"),
                location=item.get("location"),
                status=status,
                position_x=float(item.get("position", {}).get("x", 0)) if isinstance(item.get("position"), dict) else 0,
                position_y=float(item.get("position", {}).get("y", 0)) if isinstance(item.get("position"), dict) else 0,
                properties=item.get("properties") if isinstance(item.get("properties"), dict) else {},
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
    primary = engine.shortest_path(source, destination) if source else {"path": [], "available": False}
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
            },
            "activity": [alert.to_dict() for alert in alerts],
            "notifications": [alert.to_dict() for alert in alerts],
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
