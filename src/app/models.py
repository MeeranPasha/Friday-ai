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
