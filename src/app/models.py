from datetime import datetime, timedelta, timezone

from flask_login import UserMixin
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from .extensions import db
from .security import hash_password, verify_password


def utcnow():
    return datetime.now(timezone.utc)


class Role(db.Model):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)

    def to_dict(self):
        return {"id": self.id, "name": self.name}


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(db.ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(80), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    details: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    actor = db.relationship("User", foreign_keys=[actor_id])

    def to_dict(self):
        return {
            "id": self.id,
            "actor": self.actor.username if self.actor else None,
            "action": self.action,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "details": self.details,
            "created_at": self.created_at.isoformat(),
        }


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role_id: Mapped[int] = mapped_column(db.ForeignKey("roles.id"), nullable=False)
    role = db.relationship("Role")
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    failed_login_count: Mapped[int] = mapped_column(default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def set_password(self, password):
        self.password_hash = hash_password(password)

    def check_password(self, password):
        return verify_password(self.password_hash, password)

    @property
    def is_active(self):
        return self.active

    def is_locked(self):
        if self.locked_until is None:
            return False
        locked_until = self.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        return locked_until > utcnow()

    def register_failed_login(self):
        self.failed_login_count += 1
        if self.failed_login_count >= 5:
            self.locked_until = utcnow() + timedelta(minutes=15)

    def reset_login_attempts(self):
        self.failed_login_count = 0
        self.locked_until = None

    def has_role(self, *names):
        return self.role is not None and self.role.name in names

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "role": self.role.name if self.role else None,
            "active": self.active,
        }


class NetworkDevice(db.Model):
    __tablename__ = "network_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    device_type: Mapped[str] = mapped_column(String(32), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="HEALTHY", nullable=False)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    position_x: Mapped[float] = mapped_column(default=0, nullable=False)
    position_y: Mapped[float] = mapped_column(default=0, nullable=False)
    properties: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "device_id": self.device_id,
            "name": self.name,
            "device_type": self.device_type,
            "ip_address": self.ip_address,
            "status": self.status,
            "location": self.location,
            "position": {"x": self.position_x, "y": self.position_y},
            "properties": self.properties or {},
        }


class NetworkLink(db.Model):
    __tablename__ = "network_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[str] = mapped_column(String(80), nullable=False)
    target_id: Mapped[str] = mapped_column(String(80), nullable=False)
    weight: Mapped[int] = mapped_column(default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="HEALTHY", nullable=False)
    connection_type: Mapped[str] = mapped_column(String(32), default="ETHERNET", nullable=False)
    source_interface: Mapped[str | None] = mapped_column(String(80), nullable=True)
    target_interface: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bandwidth: Mapped[str | None] = mapped_column(String(32), nullable=True)
    queue_capacity: Mapped[int] = mapped_column(default=50, nullable=False)
    latency_ms: Mapped[float | None] = mapped_column(nullable=True)
    packet_loss: Mapped[float | None] = mapped_column(nullable=True)
    administrative_state: Mapped[str] = mapped_column(String(32), default="UP", nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "source": self.source_id,
            "target": self.target_id,
            "weight": self.weight,
            "status": self.status,
            "connection_type": self.connection_type,
            "source_interface": self.source_interface,
            "target_interface": self.target_interface,
            "bandwidth": self.bandwidth,
            "queue_capacity": self.queue_capacity,
            "latency_ms": self.latency_ms,
            "packet_loss": self.packet_loss,
            "administrative_state": self.administrative_state,
        }


class TopologySnapshot(db.Model):
    __tablename__ = "topology_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    configuration: Mapped[dict] = mapped_column(db.JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)


class TopologyHistoryEntry(db.Model):
    __tablename__ = "topology_history_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    before_configuration: Mapped[dict] = mapped_column(db.JSON, nullable=False)
    after_configuration: Mapped[dict] = mapped_column(db.JSON, nullable=False)
    before_statuses: Mapped[dict] = mapped_column(db.JSON, nullable=False)
    after_statuses: Mapped[dict] = mapped_column(db.JSON, nullable=False)
    actor_id: Mapped[int | None] = mapped_column(db.ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)


class MonitoringObservation(db.Model):
    __tablename__ = "monitoring_observations"

    id: Mapped[int] = mapped_column(primary_key=True)
    component_type: Mapped[str] = mapped_column(String(32), nullable=False)
    component_id: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "component_type": self.component_type,
            "component_id": self.component_id,
            "status": self.status,
            "observed_at": self.observed_at.isoformat(),
        }


class Incident(db.Model):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    affected_component_type: Mapped[str] = mapped_column(String(32), nullable=False)
    affected_component_id: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    original_route: Mapped[list | None] = mapped_column(db.JSON, nullable=True)
    backup_route: Mapped[list | None] = mapped_column(db.JSON, nullable=True)
    failure_first_observed_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    failure_confirmed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    incident_closed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    failure_first_observed_ns: Mapped[int] = mapped_column(default=0, nullable=False)
    failure_confirmed_ns: Mapped[int | None] = mapped_column(nullable=True)
    detection_ms: Mapped[float | None] = mapped_column(nullable=True)
    recovery_started_ns: Mapped[int | None] = mapped_column(nullable=True)
    backup_route_calculated_ns: Mapped[int | None] = mapped_column(nullable=True)
    failover_activated_ns: Mapped[int | None] = mapped_column(nullable=True)
    active_route: Mapped[list | None] = mapped_column(db.JSON, nullable=True)
    route_calculation_ms: Mapped[float | None] = mapped_column(nullable=True)
    failover_activation_ms: Mapped[float | None] = mapped_column(nullable=True)
    recovery_verification_started_ns: Mapped[int | None] = mapped_column(nullable=True)
    recovery_verified_ns: Mapped[int | None] = mapped_column(nullable=True)
    recovery_verification_ms: Mapped[float | None] = mapped_column(nullable=True)
    total_recovery_ms: Mapped[float | None] = mapped_column(nullable=True)
    alert_created_at: Mapped[datetime | None] = mapped_column(nullable=True)
    alert_created_ns: Mapped[int | None] = mapped_column(nullable=True)
    alert_generation_ms: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    resolution = db.relationship(
        "IncidentResolution",
        back_populates="incident",
        uselist=False,
        cascade="all, delete-orphan",
    )

    def to_dict(self):
        return {
            "id": self.id,
            "affected_component_type": self.affected_component_type,
            "affected_component_id": self.affected_component_id,
            "category": self.category,
            "severity": self.severity,
            "status": self.status,
            "original_route": self.original_route,
            "backup_route": self.backup_route,
            "failure_first_observed_at": self.failure_first_observed_at.isoformat(),
            "failure_confirmed_at": self.failure_confirmed_at.isoformat() if self.failure_confirmed_at else None,
            "incident_closed_at": self.incident_closed_at.isoformat() if self.incident_closed_at else None,
            "detection_ms": self.detection_ms,
            "recovery_started_ns": self.recovery_started_ns,
            "backup_route_calculated_ns": self.backup_route_calculated_ns,
            "failover_activated_ns": self.failover_activated_ns,
            "active_route": self.active_route,
            "route_calculation_ms": self.route_calculation_ms,
            "failover_activation_ms": self.failover_activation_ms,
            "recovery_verification_started_ns": self.recovery_verification_started_ns,
            "recovery_verified_ns": self.recovery_verified_ns,
            "recovery_verification_ms": self.recovery_verification_ms,
            "total_recovery_ms": self.total_recovery_ms,
            "alert_created_at": self.alert_created_at.isoformat() if self.alert_created_at else None,
            "alert_generation_ms": self.alert_generation_ms,
            "resolution": self.resolution.to_dict() if self.resolution else None,
        }


class IncidentResolution(db.Model):
    __tablename__ = "incident_resolutions"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(
        db.ForeignKey("incidents.id"),
        unique=True,
        nullable=False,
    )
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str] = mapped_column(String(1000), nullable=False)
    resolved_by_id: Mapped[int | None] = mapped_column(
        db.ForeignKey("users.id"),
        nullable=True,
    )
    resolved_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    incident = db.relationship("Incident", back_populates="resolution")
    resolved_by = db.relationship("User")

    def to_dict(self):
        return {
            "method": self.method,
            "note": self.note,
            "resolved_by": self.resolved_by.username if self.resolved_by else None,
            "resolved_at": self.resolved_at.isoformat(),
        }


class SystemSetting(db.Model):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(500), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)


class RecoveryVerification(db.Model):
    __tablename__ = "recovery_verifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int] = mapped_column(db.ForeignKey("incidents.id"), nullable=False)
    check_number: Mapped[int] = mapped_column(nullable=False)
    successful: Mapped[bool] = mapped_column(nullable=False)
    details: Mapped[str] = mapped_column(String(500), nullable=False)
    verified_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "incident_id": self.incident_id,
            "check_number": self.check_number,
            "successful": self.successful,
            "details": self.details,
            "verified_at": self.verified_at.isoformat(),
        }


class PacketSimulation(db.Model):
    __tablename__ = "packet_simulations"

    id: Mapped[int] = mapped_column(primary_key=True)
    simulation_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    packet_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    source_device_id: Mapped[str] = mapped_column(String(80), nullable=False)
    destination_device_id: Mapped[str] = mapped_column(String(80), nullable=False)
    source_ip: Mapped[str] = mapped_column(String(64), nullable=False)
    destination_ip: Mapped[str] = mapped_column(String(64), nullable=False)
    protocol: Mapped[str] = mapped_column(String(16), nullable=False)
    packet_size: Mapped[int] = mapped_column(nullable=False)
    initial_ttl: Mapped[int] = mapped_column(nullable=False)
    remaining_ttl: Mapped[int] = mapped_column(nullable=False)
    random_seed: Mapped[int] = mapped_column(nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    forwarding_path: Mapped[list] = mapped_column(db.JSON, default=list, nullable=False)
    latency_ms: Mapped[float] = mapped_column(default=0, nullable=False)
    drop_reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    started_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    events = db.relationship(
        "PacketSimulationEvent",
        back_populates="packet",
        cascade="all, delete-orphan",
        order_by="PacketSimulationEvent.sequence",
    )

    def to_dict(self, include_events=True):
        events = self.events if include_events else []
        route_event = next(
            (event for event in events if event.event_type == "ROUTE_LOOKUP"),
            None,
        )
        current_event = events[-1] if events else None
        return {
            "simulation_id": self.simulation_id,
            "packet_id": self.packet_id,
            "source_device_id": self.source_device_id,
            "destination_device_id": self.destination_device_id,
            "source_ip": self.source_ip,
            "destination_ip": self.destination_ip,
            "protocol": self.protocol,
            "packet_size": self.packet_size,
            "initial_ttl": self.initial_ttl,
            "remaining_ttl": self.remaining_ttl,
            "random_seed": self.random_seed,
            "status": self.status,
            "forwarding_path": self.forwarding_path or [],
            "selected_route": (
                route_event.details.get("selected_route", [])
                if route_event
                else self.forwarding_path or []
            ),
            "completed_hops": [
                event.device_id
                for event in events
                if event.event_type == "HOP_ARRIVED" and event.device_id
            ],
            "current_hop": (
                current_event.details.get("hop_number")
                if current_event and current_event.details
                else None
            ),
            "next_hop": (
                current_event.details.get("next_hop")
                if current_event and current_event.details
                else None
            ),
            "current_interface": (
                current_event.details.get("interface_id")
                if current_event and current_event.details
                else None
            ),
            "latency_ms": self.latency_ms,
            "drop_reason": self.drop_reason,
            "started_at": self.started_at.isoformat(),
            "completed_at": (
                self.completed_at.isoformat()
                if self.status in {"DELIVERED", "FAILED", "DROPPED", "CANCELLED", "SUCCESS"}
                else None
            ),
            "events": [event.to_dict() for event in events],
        }


class PacketSimulationEvent(db.Model):
    __tablename__ = "packet_simulation_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    packet_id: Mapped[int] = mapped_column(
        db.ForeignKey("packet_simulations.id"),
        nullable=False,
        index=True,
    )
    sequence: Mapped[int] = mapped_column(nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    device_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    link_id: Mapped[int | None] = mapped_column(nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    message: Mapped[str] = mapped_column(String(255), nullable=False)
    details: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    packet = db.relationship("PacketSimulation", back_populates="events")

    def to_dict(self):
        return {
            "event_id": self.id,
            "simulation_id": self.packet.simulation_id,
            "packet_id": self.packet.packet_id,
            "sequence": self.sequence,
            "event_type": self.event_type,
            "device_id": self.device_id,
            "link_id": self.link_id,
            "status": self.status,
            "message": self.message,
            "details": self.details or {},
            "occurred_at": self.occurred_at.isoformat(),
        }


class PacketSimulationRun(db.Model):
    __tablename__ = "packet_simulation_runs"

    simulation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[int] = mapped_column(db.ForeignKey("users.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="QUEUED")
    event_sequence: Mapped[int] = mapped_column(default=0, nullable=False)
    request_data: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    def to_dict(self):
        return {
            "simulation_id": self.simulation_id,
            "status": self.status,
            "event_sequence": self.event_sequence,
            "request_data": self.request_data or {},
            "error": self.error,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }


class Alert(db.Model):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    incident_id: Mapped[int | None] = mapped_column(db.ForeignKey("incidents.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    affected_component: Mapped[str] = mapped_column(String(80), nullable=False)
    recommended_action: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN", nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "incident_id": self.incident_id,
            "category": self.category,
            "severity": self.severity,
            "title": self.title,
            "description": self.description,
            "affected_component": self.affected_component,
            "recommended_action": self.recommended_action,
            "status": self.status,
            "created_at": self.created_at.isoformat(),
            "acknowledged_at": self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
        }


class TrafficObservation(db.Model):
    __tablename__ = "traffic_observations"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    collection_status: Mapped[str] = mapped_column(String(32), nullable=False, default="VALID")
    source_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    destination_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_port: Mapped[int | None] = mapped_column(nullable=True)
    destination_port: Mapped[int | None] = mapped_column(nullable=True)
    protocol: Mapped[str | None] = mapped_column(String(32), nullable=True)
    flow_duration_ms: Mapped[float | None] = mapped_column(nullable=True)
    total_forward_packets: Mapped[int | None] = mapped_column(nullable=True)
    total_backward_packets: Mapped[int | None] = mapped_column(nullable=True)
    packets_sent: Mapped[int | None] = mapped_column(nullable=True)
    packets_received: Mapped[int | None] = mapped_column(nullable=True)
    total_bytes: Mapped[int | None] = mapped_column(nullable=True)
    packet_size_mean: Mapped[float | None] = mapped_column(nullable=True)
    packet_size_std: Mapped[float | None] = mapped_column(nullable=True)
    flow_packet_rate: Mapped[float | None] = mapped_column(nullable=True)
    flow_byte_rate: Mapped[float | None] = mapped_column(nullable=True)
    inter_arrival_mean_ms: Mapped[float | None] = mapped_column(nullable=True)
    tcp_flag_count: Mapped[int | None] = mapped_column(nullable=True)
    features: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "source_type": self.source_type,
            "collection_status": self.collection_status,
            "source_address": self.source_address,
            "destination_address": self.destination_address,
            "source_port": self.source_port,
            "destination_port": self.destination_port,
            "protocol": self.protocol,
            "flow_duration_ms": self.flow_duration_ms,
            "total_forward_packets": self.total_forward_packets,
            "total_backward_packets": self.total_backward_packets,
            "packets_sent": self.packets_sent,
            "packets_received": self.packets_received,
            "total_bytes": self.total_bytes,
            "packet_size_mean": self.packet_size_mean,
            "packet_size_std": self.packet_size_std,
            "flow_packet_rate": self.flow_packet_rate,
            "flow_byte_rate": self.flow_byte_rate,
            "inter_arrival_mean_ms": self.inter_arrival_mean_ms,
            "tcp_flag_count": self.tcp_flag_count,
            "features": self.features or {},
            "observed_at": self.observed_at.isoformat(),
        }


class AnomalyPrediction(db.Model):
    __tablename__ = "anomaly_predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    model_version: Mapped[str] = mapped_column(String(80), nullable=False)
    observation_id: Mapped[int | None] = mapped_column(db.ForeignKey("traffic_observations.id"), nullable=True)
    prediction_source: Mapped[str] = mapped_column(String(32), nullable=False)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    anomaly_score: Mapped[float] = mapped_column(nullable=False)
    decision_value: Mapped[float] = mapped_column(nullable=False)
    processing_status: Mapped[str] = mapped_column(String(32), nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    evidence: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "observation_id": self.observation_id,
            "prediction_source": self.prediction_source,
            "classification": self.classification,
            "anomaly_score": self.anomaly_score,
            "decision_value": self.decision_value,
            "processing_status": self.processing_status,
            "predicted_at": self.predicted_at.isoformat(),
            "evidence": self.evidence or {},
        }


class MLEvaluation(db.Model):
    __tablename__ = "ml_evaluations"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_name: Mapped[str] = mapped_column(String(255), nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(80), nullable=False)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    model_version: Mapped[str] = mapped_column(String(80), nullable=False)
    feature_config: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    training_parameters: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    evaluation_parameters: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    confusion_matrix: Mapped[list] = mapped_column(db.JSON, default=list, nullable=False)
    accuracy: Mapped[float | None] = mapped_column(nullable=True)
    precision: Mapped[float | None] = mapped_column(nullable=True)
    recall: Mapped[float | None] = mapped_column(nullable=True)
    f1_score: Mapped[float | None] = mapped_column(nullable=True)
    false_positive_rate: Mapped[float | None] = mapped_column(nullable=True)
    detection_rate: Mapped[float | None] = mapped_column(nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "dataset_name": self.dataset_name,
            "dataset_version": self.dataset_version,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "feature_config": self.feature_config or {},
            "training_parameters": self.training_parameters or {},
            "evaluation_parameters": self.evaluation_parameters or {},
            "confusion_matrix": self.confusion_matrix or [],
            "accuracy": self.accuracy,
            "precision": self.precision,
            "recall": self.recall,
            "f1_score": self.f1_score,
            "false_positive_rate": self.false_positive_rate,
            "detection_rate": self.detection_rate,
            "evaluated_at": self.evaluated_at.isoformat(),
        }


class DecisionRecord(db.Model):
    __tablename__ = "decision_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    incident_id: Mapped[int | None] = mapped_column(db.ForeignKey("incidents.id"), nullable=True)
    prediction_id: Mapped[int | None] = mapped_column(db.ForeignKey("anomaly_predictions.id"), nullable=True)
    classification: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    likely_cause: Mapped[str] = mapped_column(String(500), nullable=False)
    confirmed_cause: Mapped[str | None] = mapped_column(String(500), nullable=True)
    action_permissions: Mapped[str] = mapped_column(String(32), nullable=False)
    recommended_action: Mapped[str] = mapped_column(String(500), nullable=False)
    decision_outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "event_id": self.event_id,
            "incident_id": self.incident_id,
            "prediction_id": self.prediction_id,
            "classification": self.classification,
            "severity": self.severity,
            "evidence": self.evidence or {},
            "likely_cause": self.likely_cause,
            "confirmed_cause": self.confirmed_cause,
            "action_permissions": self.action_permissions,
            "recommended_action": self.recommended_action,
            "decision_outcome": self.decision_outcome,
            "decided_at": self.decided_at.isoformat(),
        }


class SimulationTemplate(db.Model):
    __tablename__ = "simulation_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="General", nullable=False)
    topology_ref: Mapped[str] = mapped_column(String(80), nullable=False)
    simulation_type: Mapped[str] = mapped_column(String(48), nullable=False)
    configuration: Mapped[dict] = mapped_column(db.JSON, default=dict, nullable=False)
    is_builtin: Mapped[bool] = mapped_column(default=False, nullable=False)
    owner_id: Mapped[int | None] = mapped_column(db.ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow, nullable=False)
    owner = db.relationship("User", foreign_keys=[owner_id])
    runs = db.relationship(
        "TemplateRun",
        back_populates="template",
        cascade="all, delete-orphan",
        order_by="TemplateRun.started_at.desc()",
    )

    def to_dict(self, last_run=None, device_count=None):
        config = self.configuration or {}
        return {
            "id": self.id,
            "template_id": self.template_id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "topology_ref": self.topology_ref,
            "simulation_type": self.simulation_type,
            "configuration": config,
            "protocol": config.get("protocol", "ICMP"),
            "is_builtin": self.is_builtin,
            "owner": self.owner.username if self.owner else "FRIDAY System",
            "owner_id": self.owner_id,
            "version": self.version,
            "device_count": device_count,
            "last_run": last_run.to_dict() if last_run else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class TemplateRun(db.Model):
    __tablename__ = "template_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(
        db.ForeignKey("simulation_templates.id"),
        nullable=False,
        index=True,
    )
    simulation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    owner_id: Mapped[int] = mapped_column(db.ForeignKey("users.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="QUEUED", nullable=False)
    packets_generated: Mapped[int] = mapped_column(default=0, nullable=False)
    packets_delivered: Mapped[int] = mapped_column(default=0, nullable=False)
    packets_dropped: Mapped[int] = mapped_column(default=0, nullable=False)
    failure_events: Mapped[list] = mapped_column(db.JSON, default=list, nullable=False)
    recovery_result: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verification_result: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    template = db.relationship("SimulationTemplate", back_populates="runs")
    owner = db.relationship("User", foreign_keys=[owner_id])

    def to_dict(self):
        return {
            "id": self.id,
            "template_id": self.template.template_id if self.template else None,
            "template_name": self.template.name if self.template else None,
            "simulation_id": self.simulation_id,
            "owner": self.owner.username if self.owner else None,
            "status": self.status,
            "packets_generated": self.packets_generated,
            "packets_delivered": self.packets_delivered,
            "packets_dropped": self.packets_dropped,
            "failure_events": self.failure_events or [],
            "recovery_result": self.recovery_result,
            "verification_result": self.verification_result,
            "error": self.error,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }
