import threading
import time
from datetime import datetime

from sqlalchemy import select

from ..extensions import db, socketio
from ..models import (
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    utcnow,
)
from .alerts import create_alert_if_unique
from .packet_simulation import iter_packet_events, LinkScheduler


TERMINAL_PACKET_STATES = {"DELIVERED", "FAILED", "DROPPED", "CANCELLED"}
ALLOWED_PACKET_TRANSITIONS = {
    "CREATED": {"CREATED", "QUEUED", "FAILED", "CANCELLED"},
    "QUEUED": {"QUEUED", "IN_PROGRESS", "FAILED", "CANCELLED"},
    "IN_PROGRESS": {
        "IN_PROGRESS",
        "HOP_ARRIVED",
        "PROCESSING",
        "FAILED",
        "DROPPED",
        "CANCELLED",
    },
    "HOP_ARRIVED": {"PROCESSING", "FORWARDED", "DELIVERED", "FAILED", "DROPPED", "CANCELLED"},
    "PROCESSING": {
        "PROCESSING",
        "HOP_ARRIVED",
        "FORWARDED",
        "DELIVERED",
        "FAILED",
        "DROPPED",
        "CANCELLED",
    },
    "FORWARDED": {"IN_PROGRESS", "FAILED", "DROPPED", "CANCELLED"},
}


class SimulationControl:
    def __init__(self, speed):
        self.condition = threading.Condition()
        self.paused = False
        self.stopped = False
        self.step_tokens = 0
        self.speed = speed

    def allow_event(self):
        with self.condition:
            while self.paused and self.step_tokens == 0 and not self.stopped:
                self.condition.wait()
            if self.stopped:
                return False, False
            stepped = self.paused and self.step_tokens > 0
            if stepped:
                self.step_tokens -= 1
            return True, stepped

    def wait_for_delay(self, delay_ms, stepped):
        remaining_ms = float(delay_ms)
        last_tick = time.monotonic()
        with self.condition:
            while remaining_ms > 0 and not self.stopped:
                if self.paused and not stepped:
                    self.condition.wait()
                    last_tick = time.monotonic()
                    continue
                speed = self.speed
                self.condition.wait(timeout=remaining_ms / 1000 / speed)
                now = time.monotonic()
                remaining_ms -= (now - last_tick) * 1000 * speed
                last_tick = now
            return not self.stopped

    def pause(self):
        with self.condition:
            if self.stopped or self.paused:
                return False
            self.paused = True
            self.condition.notify_all()
            return True

    def resume(self):
        with self.condition:
            if self.stopped or not self.paused:
                return False
            self.paused = False
            self.step_tokens = 0
            self.condition.notify_all()
            return True

    def step(self):
        with self.condition:
            if self.stopped or not self.paused:
                return False
            self.step_tokens += 1
            self.condition.notify_all()
            return True

    def stop(self):
        with self.condition:
            if self.stopped:
                return False
            self.stopped = True
            self.condition.notify_all()
            return True

    def set_speed(self, speed):
        with self.condition:
            self.speed = speed
            self.condition.notify_all()

    def is_paused(self):
        with self.condition:
            return self.paused


class PacketSimulationManager:
    def __init__(self, max_active_runs=3):
        self._lock = threading.RLock()
        self._controls = {}
        self._max_active_runs = max_active_runs

    def start(self, app, simulation_id):
        with self._lock:
            if simulation_id in self._controls:
                raise ValueError("Simulation is already running.")
            if len(self._controls) >= self._max_active_runs:
                raise RuntimeError("The simulation concurrency limit has been reached.")
            run = db.session.get(PacketSimulationRun, simulation_id)
            if run is None or run.status != "QUEUED":
                raise ValueError("Simulation is not queued.")
            control = SimulationControl(run.request_data.get("speed", 1.0))
            self._controls[simulation_id] = control
        socketio.start_background_task(self._run, app, simulation_id, control)

    def control(self, simulation_id, action, speed=None):
        with self._lock:
            control = self._controls.get(simulation_id)
        if control is None:
            return False
        if action == "pause":
            return control.pause()
        if action == "resume":
            return control.resume()
        if action == "step":
            return control.step()
        if action == "stop":
            return control.stop()
        if action == "speed" and speed is not None:
            control.set_speed(speed)
            return True
        return False

    def shutdown(self, wait=True, timeout_seconds=5):
        with self._lock:
            controls = list(self._controls.values())
        for control in controls:
            control.stop()
        if wait:
            deadline = time.monotonic() + timeout_seconds
            while time.monotonic() < deadline:
                with self._lock:
                    if not self._controls:
                        return
                time.sleep(0.01)

    def _emit_persisted_event(self, simulation_id, packet_id, event):
        run = db.session.get(PacketSimulationRun, simulation_id)
        packet = db.session.scalar(
            select(PacketSimulation).where(PacketSimulation.packet_id == packet_id)
        )
        if run is None or packet is None:
            raise RuntimeError("Simulation state disappeared while the worker was active.")
        if packet.status in TERMINAL_PACKET_STATES:
            raise RuntimeError("A terminal packet cannot receive another lifecycle event.")
        allowed = ALLOWED_PACKET_TRANSITIONS.get(packet.status, set())
        if event["status"] not in allowed:
            raise RuntimeError(
                f"Illegal packet state transition {packet.status} -> {event['status']} "
                f"for {event['event_type']}."
            )

        run.event_sequence += 1
        event["sequence"] = run.event_sequence
        persisted = PacketSimulationEvent(
            packet_id=packet.id,
            sequence=run.event_sequence,
            event_type=event["event_type"],
            device_id=event["device_id"],
            link_id=event["link_id"],
            status=event["status"],
            message=event["message"],
            details=event["details"],
            occurred_at=datetime.fromisoformat(event["occurred_at"]),
        )
        db.session.add(persisted)
        db.session.flush()
        persisted_event_id = persisted.id
        packet.status = event["status"]
        details = event["details"]
        if "remaining_ttl" in details:
            packet.remaining_ttl = details["remaining_ttl"]
        if event["event_type"] == "ROUTE_LOOKUP":
            packet.forwarding_path = details.get("selected_route", [])
        elif event["event_type"] == "HOP_ARRIVED" and not packet.forwarding_path:
            packet.forwarding_path = [event["device_id"]]
        elif event["event_type"] == "LINK_TRAVERSED":
            packet.latency_ms += details.get("latency_ms", 0) or 0
        if event["status"] in TERMINAL_PACKET_STATES:
            packet.completed_at = utcnow()
            packet.drop_reason = details.get("drop_reason")
            if event["event_type"] == "PACKET_DROPPED":
                create_alert_if_unique(
                    category="PACKET_DROPPED",
                    severity="HIGH",
                    title=f"Packet dropped ({details.get('drop_reason') or 'QUEUE_OR_LOSS'})",
                    description=event["message"],
                    affected_component=event["device_id"] or packet.source_device_id,
                    recommended_action="Inspect link congestion, packet loss, and device health.",
                )
            elif event["event_type"] == "PACKET_FAILED" and details.get("drop_reason") in {
                "NO_ROUTE",
                "DESTINATION_UNREACHABLE",
                "DEVICE_UNAVAILABLE",
                "LINK_DOWN",
            }:
                create_alert_if_unique(
                    category="CONNECTIVITY_LOSS",
                    severity="CRITICAL",
                    title=f"Connectivity loss ({details.get('drop_reason')})",
                    description=event["message"],
                    affected_component=event["device_id"] or packet.destination_device_id,
                    recommended_action="Verify device/link health and restore connectivity.",
                )
        db.session.commit()

        payload = {
            "event_id": persisted_event_id,
            "simulation_id": simulation_id,
            "packet_id": packet_id,
            "sequence": event["sequence"],
            "event_type": event["event_type"],
            "device_id": event["device_id"],
            "link_id": event["link_id"],
            "interface_id": details.get("interface_id"),
            "hop_number": details.get("hop_number"),
            "status": event["status"],
            "message": event["message"],
            "details": details,
            "topology_version": (run.request_data or {}).get("topology_version"),
            "network_version": (run.request_data or {}).get("network_version") or (run.request_data or {}).get("topology_version"),
            "timestamp": event["occurred_at"],
        }
        socketio.emit("simulation:event", payload, to=f"simulation:{simulation_id}")
        return payload

    def _emit_cancelled(self, simulation_id, packet):
        event = {
            "event_type": "PACKET_CANCELLED",
            "status": "CANCELLED",
            "device_id": None,
            "link_id": None,
            "message": "Packet execution was cancelled by the user.",
            "details": {"drop_reason": "SIMULATION_STOPPED"},
            "occurred_at": utcnow().isoformat(),
        }
        self._emit_persisted_event(simulation_id, packet.packet_id, event)

    def _advance_packet(self, control, simulation_id, packet, generator):
        with control.condition:
            allowed, stepped = control.allow_event()
            if not allowed:
                return False, False, None, None
            try:
                event = next(generator)
            except StopIteration as finished:
                return True, stepped, None, finished.value
            self._emit_persisted_event(simulation_id, packet.packet_id, event)
            return True, stepped, event, None

    def _run(self, app, simulation_id, control):
        try:
            with app.app_context():
                run = db.session.get(PacketSimulationRun, simulation_id)
                if run is None:
                    return
                with control.condition:
                    run.status = "PAUSED" if control.paused else "RUNNING"
                    run.started_at = utcnow()
                    db.session.commit()
                packet_records = db.session.scalars(
                    select(PacketSimulation)
                    .where(PacketSimulation.simulation_id == simulation_id)
                    .order_by(PacketSimulation.id)
                ).all()
                engine = app.extensions["friday_network_engine"]
                scheduler = LinkScheduler()
                generators = [
                    (
                        packet,
                        iter_packet_events(
                            engine=engine,
                            simulation_id=simulation_id,
                            packet_id=packet.packet_id,
                            source_device_id=packet.source_device_id,
                            destination_device_id=packet.destination_device_id,
                            packet_size=packet.packet_size,
                            ttl=packet.initial_ttl,
                            random_seed=packet.random_seed,
                            scheduler=scheduler,
                        ),
                    )
                    for packet in packet_records
                ]
                while generators:
                    expected_net_version = (run.request_data or {}).get("network_version")
                    if expected_net_version:
                        from ..api import _get_active_network
                        current_net = _get_active_network()
                        if current_net and current_net.get("version") != expected_net_version:
                            control.stop()
                    remaining = []
                    for packet, generator in generators:
                        allowed, stepped, event, result = self._advance_packet(
                            control,
                            simulation_id,
                            packet,
                            generator,
                        )
                        if not allowed:
                            for pending_packet, _ in generators:
                                db.session.refresh(pending_packet)
                                if pending_packet.status not in TERMINAL_PACKET_STATES:
                                    self._emit_cancelled(simulation_id, pending_packet)
                            run = db.session.get(PacketSimulationRun, simulation_id)
                            run.status = "CANCELLED"
                            run.completed_at = utcnow()
                            db.session.commit()
                            socketio.emit(
                                "simulation:status",
                                run.to_dict(),
                                to=f"simulation:{simulation_id}",
                            )
                            return
                        if result is not None:
                            db.session.refresh(packet)
                            packet.status = result["lifecycle_status"]
                            packet.forwarding_path = result["selected_route"] or result["forwarding_path"]
                            packet.remaining_ttl = result["remaining_ttl"]
                            packet.latency_ms = result["latency_ms"]
                            packet.drop_reason = result["drop_reason"]
                            packet.completed_at = utcnow()
                            db.session.commit()
                            continue

                        delay_ms = event.get("details", {}).get("playback_delay_ms", 0)
                        if delay_ms and not control.wait_for_delay(delay_ms, stepped):
                            for pending_packet, _ in generators:
                                db.session.refresh(pending_packet)
                                if pending_packet.status not in TERMINAL_PACKET_STATES:
                                    self._emit_cancelled(simulation_id, pending_packet)
                            run = db.session.get(PacketSimulationRun, simulation_id)
                            run.status = "CANCELLED"
                            run.completed_at = utcnow()
                            db.session.commit()
                            socketio.emit(
                                "simulation:status",
                                run.to_dict(),
                                to=f"simulation:{simulation_id}",
                            )
                            return
                        if stepped:
                            run = db.session.get(PacketSimulationRun, simulation_id)
                            run.status = "PAUSED"
                            db.session.commit()
                            socketio.emit(
                                "simulation:status",
                                run.to_dict(),
                                to=f"simulation:{simulation_id}",
                            )
                        remaining.append((packet, generator))
                    generators = remaining

                run = db.session.get(PacketSimulationRun, simulation_id)
                run.status = "COMPLETED"
                run.completed_at = utcnow()
                db.session.commit()
                socketio.emit(
                    "simulation:status",
                    run.to_dict(),
                    to=f"simulation:{simulation_id}",
                )
        except Exception:
            app.logger.exception("Packet simulation worker failed.")
            with app.app_context():
                db.session.rollback()
                run = db.session.get(PacketSimulationRun, simulation_id)
                if run is not None:
                    run.status = "FAILED"
                    run.error = "Simulation worker failed; inspect server logs."
                    run.completed_at = utcnow()
                    for packet in db.session.scalars(
                        select(PacketSimulation).where(
                            PacketSimulation.simulation_id == simulation_id,
                            PacketSimulation.status.not_in(TERMINAL_PACKET_STATES),
                        )
                    ).all():
                        packet.status = "FAILED"
                        packet.drop_reason = "SIMULATION_ERROR"
                        packet.completed_at = utcnow()
                    db.session.commit()
                    socketio.emit(
                        "simulation:status",
                        run.to_dict(),
                        to=f"simulation:{simulation_id}",
                    )
        finally:
            with self._lock:
                self._controls.pop(simulation_id, None)
