import threading
import time

from ..extensions import db
from ..models import (
    Alert,
    AuditLog,
    Incident,
    MonitoringObservation,
    NetworkDevice,
    NetworkLink,
    RecoveryVerification,
    utcnow,
)
from sqlalchemy import or_, select
from .alerts import create_alert_if_unique
from .engine import NetworkEngine
from .recovery import auto_device_restore_enabled, restore_device_and_verify
from .state import (
    auto_resolve_enabled,
    emit_network_event,
    emit_network_health_if_changed,
    record_auto_resolution,
    resolve_incident,
)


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
        self._auto_restore_attempted = set()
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
            recovered_components = []

            devices = db.session.scalars(select(NetworkDevice)).all()
            for device in devices:
                if device.status in FAILED_STATES:
                    status = "FAILED"
                elif device.status in {"UNOBSERVED", "UNKNOWN"}:
                    status = "UNKNOWN"
                else:
                    status = "HEALTHY"
                key = ("DEVICE", device.device_id)
                status = self._confirm_status(key, status)
                if status == "FAILED":
                    confirmed_failures.append((key[0], key[1], None))
                elif status == "HEALTHY":
                    recovered_components.append(key)
                observation = MonitoringObservation(
                    component_type="DEVICE",
                    component_id=device.device_id,
                    status=status,
                )
                db.session.add(observation)
                observations.append(observation)

            links = db.session.scalars(select(NetworkLink)).all()
            for link in links:
                status = (
                    "FAILED"
                    if link.status in FAILED_STATES or link.administrative_state in {"DOWN", "SHUTDOWN"}
                    else "UNKNOWN"
                    if link.status in {"UNOBSERVED", "UNKNOWN"} or link.administrative_state == "UNKNOWN"
                    else "HEALTHY"
                )
                key = ("LINK", f"{link.source_id}-{link.target_id}")
                status = self._confirm_status(key, status)
                if status == "FAILED":
                    confirmed_failures.append(
                        (key[0], key[1], (link.source_id, link.target_id))
                    )
                elif status == "HEALTHY":
                    recovered_components.append(key)
                observation = MonitoringObservation(
                    component_type="LINK",
                    component_id=f"{link.source_id}-{link.target_id}",
                    status=status,
                )
                db.session.add(observation)
                observations.append(observation)

            for component_type, component_id in recovered_components:
                self._mark_verified_incidents_closed(component_type, component_id)
            db.session.commit()
            for component_type, component_id, route_endpoints in confirmed_failures:
                self._record_confirmed_failure(
                    component_type,
                    component_id,
                    route_endpoints,
                )
            self._advance_recoveries()
            if auto_device_restore_enabled():
                self._attempt_automatic_device_restorations()
            self.last_check_at = observations[-1].observed_at.isoformat() if observations else None
            self.last_error = None
            emit_network_health_if_changed()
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

    def _record_confirmed_failure(self, component_type, component_id, route_endpoints=None):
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
                Incident.incident_closed_at.is_(None),
            )
        )
        if existing:
            return
        closed_incident = db.session.scalar(
            select(Incident)
            .where(
                Incident.affected_component_type == component_type,
                Incident.affected_component_id == component_id,
                Incident.status == "INCIDENT_CLOSED",
            )
            .order_by(Incident.created_at.desc())
            .limit(1)
        )
        if closed_incident:
            recovered_after_incident = db.session.scalar(
                select(MonitoringObservation.id)
                .where(
                    MonitoringObservation.component_type == component_type,
                    MonitoringObservation.component_id == component_id,
                    MonitoringObservation.status == "HEALTHY",
                    MonitoringObservation.observed_at > closed_incident.created_at,
                )
                .limit(1)
            )
            if recovered_after_incident is None:
                return

        engine = self.app.extensions["friday_network_engine"]
        engine.refresh()
        previous_route = self.app.extensions.get("friday_active_route")
        if (
            component_type == "LINK"
            and route_endpoints
            and previous_route
            and len(previous_route) >= 2
            and any(
                {previous_route[index], previous_route[index + 1]}
                == set(route_endpoints)
                for index in range(len(previous_route) - 1)
            )
        ):
            route_endpoints = (previous_route[0], previous_route[-1])
        if route_endpoints is None and previous_route and len(previous_route) >= 2:
            if all(engine.graph().has_node(node) for node in (previous_route[0], previous_route[-1])):
                route_endpoints = (previous_route[0], previous_route[-1])
        if route_endpoints is None:
            nodes = list(engine.graph().nodes)
            if len(nodes) >= 2:
                route_endpoints = (nodes[0], nodes[-1])

        original_route = None
        if (
            previous_route
            and len(previous_route) >= 2
            and route_endpoints == (previous_route[0], previous_route[-1])
        ):
            original_route = previous_route

        observed_at, observed_ns = self._first_failure_observed.get(
            (component_type, component_id),
            (utcnow(), time.perf_counter_ns()),
        )
        confirmed_ns = time.perf_counter_ns()
        route_started_ns = time.perf_counter_ns()
        backup_route = None
        if route_endpoints:
            destination_node = engine.graph().nodes.get(route_endpoints[-1], {})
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
                    route_endpoints[-1],
                    str(parsed),
                )
                backup_route = actual_route["path"] if actual_route["available"] else None
        if backup_route is None and route_endpoints:
            ranked_routes = engine.ranked_paths(*route_endpoints)
            backup_route = ranked_routes[0]["path"] if ranked_routes else None
        route_calculated_ns = time.perf_counter_ns()
        active_route = backup_route
        activation_started_ns = time.perf_counter_ns() if backup_route else None
        self.app.extensions["friday_active_route"] = active_route
        failover_activated_ns = time.perf_counter_ns() if backup_route else None
        incident_status = "RECOVERING" if backup_route else "RECOVERY_FAILED"

        category = "DEVICE_OFFLINE" if component_type == "DEVICE" else "LINK_FAILURE"
        incident = Incident(
            affected_component_type=component_type,
            affected_component_id=component_id,
            category=category,
            severity="CRITICAL",
            status=incident_status,
            original_route=original_route,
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
        from .decision_engine import decide_connectivity_fault
        db.session.add(
            decide_connectivity_fault(
                component_type,
                component_id,
                incident_id=incident.id,
                evidence={
                    "component_type": component_type,
                    "component_id": component_id,
                    "backup_route": backup_route,
                    "source": "PERSISTED_MONITORING_OBSERVATION",
                },
            )
        )
        alert_created_ns = time.perf_counter_ns()
        incident.alert_created_ns = alert_created_ns
        incident.alert_created_at = utcnow()
        incident.alert_generation_ms = (alert_created_ns - confirmed_ns) / 1_000_000
        create_alert_if_unique(
            category=category,
            severity="CRITICAL",
            title=f"{category.replace('_', ' ').title()} detected",
            description=f"{component_type.title()} {component_id} was confirmed failed by monitoring.",
            affected_component=component_id,
            recommended_action="Investigate the affected component and verify the simulated active route.",
            incident_id=incident.id,
            emit_event=False,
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
        emit_network_event(
            "incident.created",
            component_type,
            component_id,
            {"incident_id": incident.id, "status": incident.status},
        )

    def _mark_verified_incidents_closed(self, component_type, component_id):
        incidents = db.session.scalars(
            select(Incident).where(
                Incident.affected_component_type == component_type,
                Incident.affected_component_id == component_id,
                Incident.status == "RECOVERY_VERIFIED",
                Incident.incident_closed_at.is_(None),
            )
        ).all()
        for incident in incidents:
            if auto_resolve_enabled():
                resolve_incident(
                    incident,
                    "AUTO",
                    "Automatically resolved after recovery verification and component restoration.",
                )
                db.session.add(
                    AuditLog(
                        action="INCIDENT_AUTO_RESOLVED",
                        target_type="INCIDENT",
                        target_id=str(incident.id),
                        details="Automatically resolved after recovery verification and component restoration.",
                    )
                )

    def _advance_recoveries(self):
        threshold = max(
            1,
            int(self.app.config.get("RECOVERY_SUCCESS_THRESHOLD", 3)),
        )
        engine = self.app.extensions["friday_network_engine"]
        engine.refresh()
        graph = engine.graph()
        recovering = db.session.scalars(
            select(Incident).where(Incident.status == "RECOVERING")
        ).all()
        verified_ids = []

        for incident in recovering:
            route = incident.active_route or incident.backup_route
            successful = False
            verification_details = "Active route is unavailable; no verification packet was sent."
            if route and len(route) >= 2:
                from .packet_simulation import PacketConfigurationError, simulate_packet

                try:
                    packet_id = f"recovery-{incident.id}-{time.time_ns()}"
                    result = simulate_packet(
                        engine=engine,
                        simulation_id=f"recovery-verification-{incident.id}",
                        packet_id=packet_id,
                        source_device_id=route[0],
                        destination_device_id=route[-1],
                        packet_size=64,
                        ttl=64,
                        random_seed=incident.id,
                    )
                except (LookupError, PacketConfigurationError) as error:
                    verification_details = f"Verification packet could not be sent: {error}"
                else:
                    actual_path = result["forwarding_path"] or []
                    successful = (
                        result["status"] == "SUCCESS"
                        and actual_path == route
                    )
                    verification_details = (
                        f"ICMP verification packet delivered along {' -> '.join(actual_path)}."
                        if successful
                        else (
                            f"ICMP verification packet did not use the active route: {' -> '.join(actual_path)}."
                            if result["status"] == "SUCCESS"
                            else f"ICMP verification packet failed: {result['drop_reason'] or 'DESTINATION_UNREACHABLE'}."
                        )
                    )
            incident.recovery_verification_started_ns = (
                incident.recovery_verification_started_ns or time.perf_counter_ns()
            )
            db.session.add(
                RecoveryVerification(
                    incident_id=incident.id,
                    check_number=(
                        db.session.scalar(
                            select(RecoveryVerification.check_number)
                            .where(RecoveryVerification.incident_id == incident.id)
                            .order_by(RecoveryVerification.check_number.desc())
                            .limit(1)
                        )
                        or 0
                    ) + 1,
                    successful=successful,
                            details=verification_details,
                )
            )
            if not successful:
                continue

            db.session.flush()
            recent_checks = db.session.scalars(
                select(RecoveryVerification.successful)
                .where(RecoveryVerification.incident_id == incident.id)
                .order_by(RecoveryVerification.id.desc())
                .limit(threshold)
            ).all()
            if len(recent_checks) < threshold or not all(recent_checks):
                continue

            verified_ns = time.perf_counter_ns()
            incident.status = "RECOVERY_VERIFIED"
            incident.recovery_verified_ns = verified_ns
            incident.recovery_verification_ms = (
                verified_ns - incident.recovery_verification_started_ns
            ) / 1_000_000
            if incident.failure_first_observed_ns:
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
                    description="Monitoring verified the active failover route across consecutive checks.",
                    affected_component=incident.affected_component_id,
                    recommended_action="Review the recovery timeline and close the incident if complete.",
                    status="OPEN",
                )
            )
            record_auto_resolution(incident)
            db.session.add(
                AuditLog(
                    action="MONITORING_RECOVERY_VERIFIED",
                    target_type="INCIDENT",
                    target_id=str(incident.id),
                    details=f"Monitoring verified recovery for incident {incident.id}",
                )
            )
            verified_ids.append(incident.id)

        if verified_ids:
            db.session.commit()
            for incident_id in verified_ids:
                incident = db.session.get(Incident, incident_id)
                emit_network_event(
                    "recovery.completed",
                    "INCIDENT",
                    incident_id,
                    {"status": incident.status if incident else "UNKNOWN"},
                )
        else:
            db.session.commit()

    def _attempt_automatic_device_restorations(self):
        failed_device_incidents = db.session.scalars(
            select(Incident).where(
                Incident.affected_component_type == "DEVICE",
                Incident.status.in_(("FAILURE_CONFIRMED", "ALERT_GENERATED", "RECOVERING")),
                Incident.incident_closed_at.is_(None),
            )
        ).all()
        for incident in failed_device_incidents:
            if incident.id in self._auto_restore_attempted:
                continue
            self._auto_restore_attempted.add(incident.id)
            device = db.session.scalar(
                select(NetworkDevice).where(NetworkDevice.device_id == incident.affected_component_id)
            )
            if device is None:
                continue
            restore_device_and_verify(
                device,
                method="AUTOMATIC",
                incident=incident,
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
