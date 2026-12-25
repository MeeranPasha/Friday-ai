"""Unified automatic & manual device restoration with real ICMP verification."""

import json
import secrets
import time
from datetime import datetime

from flask import current_app
from sqlalchemy import or_, select

from ..extensions import db
from ..models import (
    Alert,
    AuditLog,
    Incident,
    NetworkDevice,
    NetworkLink,
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    RecoveryVerification,
    SystemSetting,
    utcnow,
)
from .alerts import create_alert_if_unique
from .packet_simulation import PacketConfigurationError, simulate_packet
from .state import auto_resolve_enabled, emit_network_event, resolve_incident


FAILED_STATES = {
    "OFFLINE",
    "FAILED",
    "FAILURE_CONFIRMED",
    "RECOVERY_FAILED",
    "UNRESOLVED",
}


def auto_device_restore_enabled():
    """Return True when automatic device restoration is enabled in system preferences."""
    pref_setting = db.session.get(SystemSetting, "friday_system_preferences")
    if pref_setting and pref_setting.value:
        try:
            prefs = json.loads(pref_setting.value)
            mode = (prefs.get("recovery") or {}).get("mode")
            if mode:
                return str(mode).upper() == "AUTOMATIC"
        except json.JSONDecodeError:
            pass
    return True


def _pick_icmp_verification_pair(engine, restored_device):
    """Select an operational (source_id, destination_id) pair for real ICMP verification."""
    devices = db.session.scalars(select(NetworkDevice)).all()
    healthy_ip_devices = [
        d for d in devices
        if d.ip_address and d.status not in FAILED_STATES
    ]
    if len(healthy_ip_devices) < 2:
        return None, None

    if restored_device.ip_address:
        # Prefer a peer that is not the restored device itself
        peers = [d for d in healthy_ip_devices if d.device_id != restored_device.device_id]
        if peers:
            # Prefer a host/workstation/server peer if available
            return peers[0].device_id, restored_device.device_id

    # L2 switch/AP/unaddressed device: verify end-to-end between two healthy IP endpoints
    graph = engine.graph()
    for idx, src in enumerate(healthy_ip_devices):
        for dst in healthy_ip_devices[idx + 1:]:
            if graph.has_node(src.device_id) and graph.has_node(dst.device_id):
                return src.device_id, dst.device_id
    return None, None


def restore_device_and_verify(
    device,
    *,
    method="AUTOMATIC",
    actor_id=None,
    incident=None,
):
    """Restore a failed device, its connected links, refresh routing, and verify via ICMP."""
    if method not in ("AUTOMATIC", "MANUAL"):
        raise ValueError("Restoration method must be AUTOMATIC or MANUAL.")

    engine = current_app.extensions["friday_network_engine"]
    now = utcnow()
    started_ns = time.perf_counter_ns()

    if incident is None:
        incident = db.session.scalar(
            select(Incident)
            .where(
                Incident.affected_component_type == "DEVICE",
                Incident.affected_component_id == device.device_id,
                Incident.status != "INCIDENT_CLOSED",
            )
            .order_by(Incident.created_at.desc())
            .limit(1)
        )

    if incident is not None:
        incident.recovery_started_ns = incident.recovery_started_ns or started_ns
        incident.recovery_verification_started_ns = started_ns
        create_alert_if_unique(
            category="RECOVERY_STARTED",
            severity="INFO",
            title=f"{method.title()} device restoration started",
            description=f"Attempting {method.lower()} restoration of {device.device_type} {device.name} ({device.device_id}).",
            affected_component=device.device_id,
            recommended_action="Monitor ICMP connectivity verification.",
            incident_id=incident.id,
        )

    # Check if simulated device is explicitly marked non-recoverable
    props = device.properties or {}
    if props.get("non_recoverable"):
        reason = props.get("failure_reason") or f"Simulated hardware fault on {device.device_id} is non-recoverable."
        device.status = "FAILURE_CONFIRMED"
        if incident is not None:
            incident.status = "RECOVERY_FAILED"
            db.session.add(RecoveryVerification(
                incident_id=incident.id,
                check_number=1,
                successful=False,
                details=reason,
                verified_at=now,
            ))
            create_alert_if_unique(
                category="RECOVERY_FAILED",
                severity="CRITICAL",
                title=f"Device restoration failed: {device.name}",
                description=reason,
                affected_component=device.device_id,
                recommended_action="Administrator intervention required; replace or reconfigure device.",
                incident_id=incident.id,
            )
        db.session.add(AuditLog(
            actor_id=actor_id,
            action=f"{method}_DEVICE_RESTORE_FAILED",
            target_type="NETWORK_DEVICE",
            target_id=device.device_id,
            details=reason,
        ))
        db.session.commit()
        return {
            "restored": False,
            "verified": False,
            "reason": reason,
            "device": device.to_dict(),
            "restored_links": [],
            "incident": incident.to_dict() if incident else None,
        }

    # Step 1: Restore device and its connected links (except explicitly non-recoverable links)
    prev_device_status = device.status
    device.status = "HEALTHY"
    connected_links = db.session.scalars(
        select(NetworkLink).where(
            or_(
                NetworkLink.source_id == device.device_id,
                NetworkLink.target_id == device.device_id,
            )
        )
    ).all()
    prev_link_states = {link.id: (link.status, link.administrative_state) for link in connected_links}
    for link in connected_links:
        link.status = "HEALTHY"
        link.administrative_state = "UP"

    db.session.flush()

    # Step 2: Recalculate routing tables & refresh NetworkX graph
    engine.refresh()
    current_app.extensions["friday_active_route"] = None

    # Step 3: Verify connectivity using real simulated ICMP packet(s)
    src_id, dst_id = _pick_icmp_verification_pair(engine, device)
    verified = False
    verify_details = "No operational IP-configured endpoints available to verify ICMP connectivity."
    verification_packet = None

    if src_id and dst_id:
        sim_id = secrets.token_hex(18)
        pkt_id = secrets.token_hex(18)
        try:
            result = simulate_packet(
                engine=engine,
                simulation_id=sim_id,
                packet_id=pkt_id,
                source_device_id=src_id,
                destination_device_id=dst_id,
                packet_size=64,
                ttl=64,
                random_seed=secrets.randbits(32),
            )
        except (LookupError, PacketConfigurationError) as error:
            verify_details = f"ICMP connectivity verification failed: {error}"
        else:
            verified = result["status"] == "SUCCESS"
            path_str = " -> ".join(result["forwarding_path"] or [])
            verify_details = (
                f"{method.title()} restoration ICMP verification succeeded along {path_str}."
                if verified
                else f"{method.title()} restoration ICMP verification failed: {result['drop_reason'] or 'NO_ROUTE'}."
            )
            run = PacketSimulationRun(
                simulation_id=sim_id,
                owner_id=actor_id or 1,
                status="COMPLETED",
                request_data={
                    "protocol": "ICMP",
                    "packet_size": 64,
                    "count": 1,
                    "device_restoration_verification": device.device_id,
                    "method": method,
                },
                started_at=now,
                completed_at=utcnow(),
                event_sequence=len(result["events"]),
            )
            db.session.add(run)
            verification_packet = PacketSimulation(
                simulation_id=sim_id,
                packet_id=pkt_id,
                source_device_id=src_id,
                destination_device_id=dst_id,
                source_ip=result["source_ip"],
                destination_ip=result["destination_ip"],
                protocol="ICMP",
                packet_size=64,
                initial_ttl=64,
                remaining_ttl=result["remaining_ttl"],
                random_seed=result["random_seed"],
                status="DELIVERED" if verified else "FAILED",
                forwarding_path=result["forwarding_path"],
                latency_ms=result["latency_ms"],
                drop_reason=result["drop_reason"],
                started_at=datetime.fromisoformat(result["started_at"]),
                completed_at=datetime.fromisoformat(result["completed_at"]),
            )
            db.session.add(verification_packet)
            db.session.flush()
            for idx, ev in enumerate(result["events"], start=1):
                db.session.add(PacketSimulationEvent(
                    packet_id=verification_packet.id,
                    sequence=idx,
                    event_type=ev["event_type"],
                    device_id=ev["device_id"],
                    link_id=ev["link_id"],
                    status=ev["status"],
                    message=ev["message"],
                    details=ev["details"],
                    occurred_at=datetime.fromisoformat(ev["occurred_at"]),
                ))

    # If verification failed, retain failure state!
    if not verified:
        device.status = prev_device_status if prev_device_status in FAILED_STATES else "FAILURE_CONFIRMED"
        for link in connected_links:
            old_status, old_admin = prev_link_states[link.id]
            link.status = old_status if old_status in FAILED_STATES else "FAILURE_CONFIRMED"
            link.administrative_state = old_admin
        engine.refresh()

        if incident is not None:
            incident.status = "RECOVERY_FAILED"
            db.session.add(RecoveryVerification(
                incident_id=incident.id,
                check_number=(
                    db.session.scalar(
                        select(RecoveryVerification.check_number)
                        .where(RecoveryVerification.incident_id == incident.id)
                        .order_by(RecoveryVerification.check_number.desc())
                        .limit(1)
                    ) or 0
                ) + 1,
                successful=False,
                details=verify_details,
                verified_at=utcnow(),
            ))
            create_alert_if_unique(
                category="RECOVERY_FAILED",
                severity="CRITICAL",
                title=f"Device restoration verification failed: {device.name}",
                description=verify_details,
                affected_component=device.device_id,
                recommended_action="Investigate routing and physical connectivity for this device.",
                incident_id=incident.id,
            )
        db.session.add(AuditLog(
            actor_id=actor_id,
            action=f"{method}_DEVICE_RESTORE_FAILED",
            target_type="NETWORK_DEVICE",
            target_id=device.device_id,
            details=verify_details,
        ))
        db.session.commit()
        emit_network_event(
            "recovery.failed",
            "NETWORK_DEVICE",
            device.device_id,
            {"method": method, "reason": verify_details},
        )
        return {
            "restored": False,
            "verified": False,
            "reason": verify_details,
            "device": device.to_dict(),
            "restored_links": [],
            "incident": incident.to_dict() if incident else None,
        }

    # Verification succeeded!
    verified_ns = time.perf_counter_ns()
    if incident is not None:
        incident.status = "RECOVERY_VERIFIED"
        incident.recovery_verified_ns = verified_ns
        if incident.recovery_verification_started_ns:
            incident.recovery_verification_ms = round(
                (verified_ns - incident.recovery_verification_started_ns) / 1_000_000,
                3,
            )
        if incident.recovery_started_ns:
            incident.total_recovery_ms = round(
                (verified_ns - incident.recovery_started_ns) / 1_000_000,
                3,
            )
        db.session.add(RecoveryVerification(
            incident_id=incident.id,
            check_number=(
                db.session.scalar(
                    select(RecoveryVerification.check_number)
                    .where(RecoveryVerification.incident_id == incident.id)
                    .order_by(RecoveryVerification.check_number.desc())
                    .limit(1)
                ) or 0
            ) + 1,
            successful=True,
            details=verify_details,
            verified_at=utcnow(),
        ))
        for alert in db.session.scalars(
            select(Alert).where(
                Alert.incident_id == incident.id,
                Alert.status != "RESOLVED",
            )
        ).all():
            alert.status = "RESOLVED"
            alert.resolved_at = utcnow()
        create_alert_if_unique(
            category="NETWORK_RECOVERED",
            severity="RECOVERY",
            title=f"Device restored & verified: {device.name}",
            description=verify_details,
            affected_component=device.device_id,
            recommended_action="Device is healthy and forwarding traffic normally.",
            incident_id=incident.id,
        )
        if method == "MANUAL" or auto_resolve_enabled():
            resolve_incident(
                incident,
                method="MANUAL" if method == "MANUAL" else "AUTO",
                note=verify_details,
                resolved_by_id=actor_id,
            )

    db.session.add(AuditLog(
        actor_id=actor_id,
        action=f"{method}_DEVICE_RESTORED",
        target_type="NETWORK_DEVICE",
        target_id=device.device_id,
        details=f"Restored {device.device_id} and {len(connected_links)} connected links. {verify_details}",
    ))
    db.session.commit()
    emit_network_event(
        "recovery.completed",
        "NETWORK_DEVICE",
        device.device_id,
        {"method": method, "status": "HEALTHY", "verified": True},
    )
    return {
        "restored": True,
        "verified": True,
        "reason": verify_details,
        "device": device.to_dict(),
        "restored_links": [link.to_dict() for link in connected_links],
        "incident": incident.to_dict() if incident else None,
    }
