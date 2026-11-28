import threading
import time

from ..extensions import db, socketio
from ..models import (
    Alert,
    AuditLog,
    Incident,
    MonitoringObservation,
    NetworkDevice,
    NetworkLink,
    utcnow,
)
from sqlalchemy import select
from .engine import NetworkEngine


FAILED_STATES = {
    "OFFLINE",
    "FAILED",
    "FAILURE_CONFIRMED",
    "RECOVERY_FAILED",
    "UNRESOLVED",
}


class MonitoringService:
    def __init__(self, app, interval_seconds=1, failure_threshold=3):
        self.app = app
        self.interval_seconds = max(1, int(interval_seconds))
        self.failure_threshold = max(1, int(failure_threshold))
        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._consecutive_failures = {}
        self._first_failure_observed = {}
        self.last_check_at = None
        self.last_error = None

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        with self._lock:
            if self.is_running():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="friday-monitoring",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self):
        with self._lock:
            self._stop_event.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=3)
            if thread.is_alive():
                raise TimeoutError("Monitoring worker did not stop within 3 seconds")
        return True

    def status(self):
        return {
            "running": self.is_running(),
            "interval_seconds": self.interval_seconds,
            "failure_threshold": self.failure_threshold,
            "last_check_at": self.last_check_at,
            "last_error": self.last_error,
        }

    def check_once(self):
        with self.app.app_context():
            observations = []
            confirmed_failures = []

            devices = db.session.scalars(select(NetworkDevice)).all()
            for device in devices:
                status = "FAILED" if device.status in FAILED_STATES else "HEALTHY"
                key = ("DEVICE", device.device_id)
                status = self._confirm_status(key, status)
                if status == "FAILED":
                    confirmed_failures.append(key)
                observation = MonitoringObservation(
                    component_type="DEVICE",
                    component_id=device.device_id,
                    status=status,
                )
                db.session.add(observation)
                observations.append(observation)

            links = db.session.scalars(select(NetworkLink)).all()
            for link in links:
                status = "FAILED" if link.status in FAILED_STATES else "HEALTHY"
                key = ("LINK", f"{link.source_id}-{link.target_id}")
                status = self._confirm_status(key, status)
                if status == "FAILED":
                    confirmed_failures.append(key)
                observation = MonitoringObservation(
                    component_type="LINK",
                    component_id=f"{link.source_id}-{link.target_id}",
                    status=status,
                )
                db.session.add(observation)
                observations.append(observation)

            db.session.commit()
            for component_type, component_id in confirmed_failures:
                self._record_confirmed_failure(component_type, component_id)
            self.last_check_at = observations[-1].observed_at.isoformat() if observations else None
            return [observation.to_dict() for observation in observations]

    def _confirm_status(self, key, observed_status):
        if observed_status == "FAILED":
            count = self._consecutive_failures.get(key, 0) + 1
            self._consecutive_failures[key] = count
            if count == 1:
                self._first_failure_observed[key] = (utcnow(), time.perf_counter_ns())
        else:
            self._consecutive_failures[key] = 0
            self._first_failure_observed.pop(key, None)

        if observed_status == "FAILED" and self._consecutive_failures[key] < self.failure_threshold:
            return "FAILURE_SUSPECTED"
        return observed_status

    def _record_confirmed_failure(self, component_type, component_id):
        active_statuses = (
            "FAILURE_SUSPECTED",
            "FAILURE_CONFIRMED",
            "ALERT_GENERATED",
            "RECOVERING",
            "RECOVERY_FAILED",
            "RECOVERY_VERIFIED",
            "ADMINISTRATOR_INVESTIGATION",
        )
        existing = db.session.scalar(
            select(Incident).where(
                Incident.affected_component_type == component_type,
                Incident.affected_component_id == component_id,
                Incident.status.in_(active_statuses),
            )
        )
        if existing:
            return

        engine = self.app.extensions["friday_network_engine"]
        engine.refresh()
        nodes = list(engine.graph().nodes)
        original_route = (
            engine.shortest_path(nodes[0], nodes[-1])
            if len(nodes) >= 2
            else {"path": [], "available": False}
        )
        observed_at, observed_ns = self._first_failure_observed.get(
            (component_type, component_id),
            (utcnow(), time.perf_counter_ns()),
        )
        confirmed_ns = time.perf_counter_ns()
        route_started_ns = time.perf_counter_ns()
        ranked_routes = (
            engine.ranked_paths(nodes[0], nodes[-1])
            if len(nodes) >= 2
            else []
        )
        route_calculated_ns = time.perf_counter_ns()
        backup_route = ranked_routes[0]["path"] if ranked_routes else None
        active_route = backup_route
        activation_started_ns = time.perf_counter_ns() if backup_route else None
        self.app.extensions["friday_active_route"] = backup_route
        failover_activated_ns = time.perf_counter_ns() if backup_route else None
        incident_status = "RECOVERING" if backup_route else "RECOVERY_FAILED"

        category = "DEVICE_OFFLINE" if component_type == "DEVICE" else "LINK_FAILURE"
        incident = Incident(
            affected_component_type=component_type,
            affected_component_id=component_id,
            category=category,
            severity="CRITICAL",
            status=incident_status,
            original_route=original_route["path"] if original_route["available"] else None,
            backup_route=backup_route,
            active_route=active_route,
            failure_first_observed_at=observed_at,
            failure_confirmed_at=utcnow(),
            failure_first_observed_ns=observed_ns,
            failure_confirmed_ns=confirmed_ns,
            detection_ms=(confirmed_ns - observed_ns) / 1_000_000,
            recovery_started_ns=confirmed_ns,
            backup_route_calculated_ns=route_calculated_ns,
            failover_activated_ns=failover_activated_ns,
            route_calculation_ms=(route_calculated_ns - route_started_ns) / 1_000_000,
            failover_activation_ms=(
                (failover_activated_ns - activation_started_ns) / 1_000_000
                if backup_route
                else None
            ),
        )
        db.session.add(incident)
        db.session.flush()
        alert_created_ns = time.perf_counter_ns()
        incident.alert_created_ns = alert_created_ns
        incident.alert_created_at = utcnow()
        incident.alert_generation_ms = (alert_created_ns - confirmed_ns) / 1_000_000
        db.session.add(
            Alert(
                incident_id=incident.id,
                category=category,
                severity="CRITICAL",
                title=f"{category.replace('_', ' ').title()} detected",
                description=f"{component_type.title()} {component_id} was confirmed failed by monitoring.",
                affected_component=component_id,
                recommended_action="Investigate the affected component and verify the simulated active route.",
                status="OPEN",
            )
        )
        db.session.add(
            AuditLog(
                action="MONITORING_FAILURE_DETECTED",
                target_type=component_type,
                target_id=component_id,
                details=f"Monitoring confirmed {category.lower()} incident {incident.id}",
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

    def _run(self):
        while not self._stop_event.is_set():
            try:
                self.check_once()
                self.last_error = None
            except Exception as error:
                self.last_error = str(error)
                self.app.logger.exception("FRIDAY monitoring check failed")
            self._stop_event.wait(self.interval_seconds)
