import ipaddress
import random
import re

from sqlalchemy import select

from ..extensions import db
from ..models import NetworkDevice, NetworkLink, utcnow


FAILED_STATES = {
    "OFFLINE",
    "FAILED",
    "FAILURE_CONFIRMED",
    "RECOVERY_FAILED",
    "UNRESOLVED",
}
UNKNOWN_STATES = {"UNKNOWN", "UNOBSERVED"}
ROUTER_TYPES = {
    "ROUTER",
    "CORE_ROUTER",
    "EDGE_ROUTER",
    "WIRELESS_ROUTER",
    "GATEWAY",
    "L3_SWITCH",
    "CORE_SWITCH",
}


class PacketConfigurationError(ValueError):
    pass


def parse_bandwidth_bps(value):
    if value is None:
        return 10_000_000
    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(K|M|G)?(?:bps)?\s*$", str(value), re.IGNORECASE)
    if not match:
        return 10_000_000
    amount = float(match.group(1))
    unit = (match.group(2) or "").upper()
    multipliers = {"": 1_000_000, "K": 1_000, "M": 1_000_000, "G": 1_000_000_000}
    return max(1_000, amount * multipliers[unit])


class LinkScheduler:
    def __init__(self, default_queue_capacity=50):
        self.default_queue_capacity = default_queue_capacity
        self.links = {}
        self.packet_metrics = {}

    def schedule(self, link, packet_id, packet_size):
        state = self.links.setdefault(link.id, {
            "busy_until_ms": 0.0,
            "queue_capacity": max(1, getattr(link, "queue_capacity", None) or self.default_queue_capacity),
            "queued_packets": 0,
            "bytes_transmitted": 0,
            "packets_transmitted": 0,
            "packets_dropped": 0,
            "transmission_ms": 0.0,
        })
        wait_ms = max(0.0, state["busy_until_ms"])
        if state["queued_packets"] >= state["queue_capacity"] and wait_ms > 0:
            state["packets_dropped"] += 1
            self.packet_metrics[packet_id] = {
                "queue_wait_ms": 0.0,
                "queue_overflow": True,
                "transmission_ms": 0.0,
            }
            return {"dropped": True, "queue_wait_ms": 0.0,
                    "queue_occupancy": state["queued_packets"],
                    "queue_capacity": state["queue_capacity"], "transmission_ms": 0.0,
                    "bandwidth_bps": parse_bandwidth_bps(link.bandwidth)}
        if wait_ms > 0:
            state["queued_packets"] = min(
                state["queue_capacity"],
                state["queued_packets"] + 1,
            )
        bandwidth_bps = parse_bandwidth_bps(link.bandwidth)
        transmission_ms = packet_size * 8 * 1000 / bandwidth_bps
        state["busy_until_ms"] = max(wait_ms, state["busy_until_ms"]) + transmission_ms
        state["bytes_transmitted"] += packet_size
        state["packets_transmitted"] += 1
        state["transmission_ms"] += transmission_ms
        metrics = {
            "queue_wait_ms": round(wait_ms, 3),
            "queue_overflow": False,
            "transmission_ms": round(transmission_ms, 3),
        }
        self.packet_metrics[packet_id] = metrics
        return {
            "dropped": False,
            "queue_wait_ms": round(wait_ms, 3),
            "queue_occupancy": state["queued_packets"],
            "queue_capacity": state["queue_capacity"],
            "transmission_ms": round(transmission_ms, 3),
            "bandwidth_bps": bandwidth_bps,
        }


def _device_ip(device):
    if not device.ip_address:
        raise PacketConfigurationError(f"Device {device.device_id} has no configured IP address.")
    try:
        parsed = (
            ipaddress.ip_interface(device.ip_address)
            if "/" in device.ip_address
            else ipaddress.ip_address(device.ip_address)
        )
    except ValueError as error:
        raise PacketConfigurationError(
            f"Device {device.device_id} has an invalid IP address."
        ) from error
    return str(getattr(parsed, "ip", parsed))


def validate_packet_endpoints(source_device_id, destination_device_id):
    devices = {
        device.device_id: device
        for device in db.session.scalars(
            select(NetworkDevice).where(
                NetworkDevice.device_id.in_((source_device_id, destination_device_id))
            )
        ).all()
    }
    source = devices.get(source_device_id)
    destination = devices.get(destination_device_id)
    if source is None or destination is None:
        raise LookupError("Source or destination device was not found.")

    source_ip = _device_ip(source)
    destination_ip = _device_ip(destination)
    try:
        source_version = ipaddress.ip_address(source_ip).version
        destination_version = ipaddress.ip_address(destination_ip).version
    except ValueError as error:
        raise PacketConfigurationError("Source and destination IP addresses are invalid.") from error
    if source_version != destination_version:
        raise PacketConfigurationError("Source and destination IP versions must match.")
    return source, destination, source_ip, destination_ip


def iter_packet_events(
    engine,
    simulation_id,
    packet_id,
    source_device_id,
    destination_device_id,
    packet_size,
    ttl,
    random_seed,
    scheduler=None,
):
    source, destination, source_ip, destination_ip = validate_packet_endpoints(
        source_device_id,
        destination_device_id,
    )

    started_at = utcnow()
    path = []
    latency_ms = 0.0
    remaining_ttl = ttl
    drop_reason = None
    engine.refresh()
    graph = engine.graph()
    random_generator = random.Random(random_seed)
    scheduler = scheduler or LinkScheduler()

    def make_event(event_type, status, message, device_id=None, link_id=None, details=None):
        return {
            "event_type": event_type,
            "status": status,
            "device_id": device_id,
            "link_id": link_id,
            "message": message,
            "details": details or {},
            "occurred_at": utcnow().isoformat(),
        }

    def outcome(status, selected_route=None):
        return {
            "simulation_id": simulation_id,
            "packet_id": packet_id,
            "source_device_id": source_device_id,
            "destination_device_id": destination_device_id,
            "source_ip": source_ip,
            "destination_ip": destination_ip,
            "protocol": "ICMP",
            "packet_size": packet_size,
            "initial_ttl": ttl,
            "remaining_ttl": max(0, remaining_ttl),
            "status": "SUCCESS" if status == "DELIVERED" else "FAILED",
            "lifecycle_status": status,
            "forwarding_path": path,
            "selected_route": selected_route or [],
            "latency_ms": round(latency_ms, 3),
            "drop_reason": drop_reason,
            "random_seed": random_seed,
            "started_at": started_at.isoformat(),
            "completed_at": utcnow().isoformat(),
        }

    yield make_event(
        "PACKET_CREATED",
        "CREATED",
        f"ICMP packet created at {source.name}.",
        device_id=source.device_id,
        details={"source_ip": source_ip, "destination_ip": destination_ip},
    )
    yield make_event(
        "PACKET_QUEUED",
        "QUEUED",
        "Packet entered the simulation queue.",
        device_id=source.device_id,
    )
    yield make_event(
        "TRANSMISSION_STARTED",
        "IN_PROGRESS",
        f"Packet transmission started from {source.name}.",
        device_id=source.device_id,
    )

    endpoint_problem = next(
        (
            device
            for device in (source, destination)
            if device.status in FAILED_STATES or device.status in UNKNOWN_STATES
        ),
        None,
    )
    if endpoint_problem is not None:
        drop_reason = (
            "DEVICE_UNAVAILABLE"
            if endpoint_problem.status in FAILED_STATES
            else "DEVICE_STATE_UNKNOWN"
        )
        yield make_event(
            "PACKET_FAILED",
            "FAILED",
            f"Endpoint device {endpoint_problem.name} is not confirmed operational.",
            device_id=endpoint_problem.device_id,
            details={"drop_reason": drop_reason},
        )
        return outcome("FAILED")

    route = engine.route_to_destination(
        source_device_id,
        destination_device_id,
        destination_ip,
    )
    selected_route = route.get("path") or []
    yield make_event(
        "ROUTE_LOOKUP",
        "PROCESSING",
        route["decision"].get("reason", "Network engine evaluated the available route."),
        device_id=source.device_id,
        details={
            "selected_route": selected_route,
            "route_available": route["available"],
            "routing_decision": route["decision"],
            "routing_decisions": route.get("decisions", []),
        },
    )
    if not route["available"] and len(selected_route) <= 1:
        drop_reason = "NO_ROUTE"
        yield make_event(
            "PACKET_FAILED",
            "FAILED",
            route["decision"].get("reason", "No available route exists."),
            device_id=source.device_id,
            details={"drop_reason": drop_reason, "routing_decision": route["decision"]},
        )
        return outcome("FAILED")

    devices_by_id = {
        device.device_id: device
        for device in db.session.scalars(
            select(NetworkDevice).where(NetworkDevice.device_id.in_(selected_route))
        ).all()
    }
    links_by_id = {
        link.id: link
        for link in db.session.scalars(select(NetworkLink)).all()
    }
    for index, device_id in enumerate(selected_route):
        device = devices_by_id.get(device_id)
        next_hop = selected_route[index + 1] if index + 1 < len(selected_route) else None
        hop_number = index + 1
        if device is None:
            drop_reason = "DEVICE_NOT_FOUND"
            yield make_event(
                "PACKET_FAILED",
                "FAILED",
                f"Device {device_id} is missing from the persisted topology.",
                device_id=device_id,
                details={"drop_reason": drop_reason, "hop_number": hop_number},
            )
            return outcome("FAILED", selected_route)

        if device.status in FAILED_STATES:
            drop_reason = "DEVICE_UNAVAILABLE"
            yield make_event(
                "PACKET_FAILED",
                "FAILED",
                f"Device {device.name} is unavailable.",
                device_id=device_id,
                details={"drop_reason": drop_reason, "hop_number": hop_number},
            )
            return outcome("FAILED", selected_route)
        if device.status in UNKNOWN_STATES:
            drop_reason = "DEVICE_STATE_UNKNOWN"
            yield make_event(
                "PACKET_FAILED",
                "FAILED",
                f"Device {device.name} has no observed health state.",
                device_id=device_id,
                details={"drop_reason": drop_reason, "hop_number": hop_number},
            )
            return outcome("FAILED", selected_route)

        path.append(device_id)
        previous_hop = selected_route[index - 1] if index > 0 else None
        yield make_event(
            "HOP_ARRIVED",
            "HOP_ARRIVED",
            f"Packet arrived at {device.name}.",
            device_id=device_id,
            details={
                "hop_number": hop_number,
                "previous_device_id": previous_hop,
                "current_device_id": device_id,
                "next_hop": next_hop,
                "remaining_ttl": remaining_ttl,
            },
        )
        yield make_event(
            "DEVICE_INSPECTED",
            "PROCESSING",
            f"{device.name} inspected the packet.",
            device_id=device_id,
            details={"hop_number": hop_number, "device_type": device.device_type},
        )

        if device_id != destination_device_id and device.device_type in ROUTER_TYPES:
            remaining_ttl -= 1
            yield make_event(
                "TTL_DECREMENTED",
                "PROCESSING",
                f"TTL decremented at {device.name}.",
                device_id=device_id,
                details={"remaining_ttl": max(0, remaining_ttl), "hop_number": hop_number},
            )
            if remaining_ttl <= 0:
                drop_reason = "TTL_EXPIRED"
                yield make_event(
                    "PACKET_DROPPED",
                    "DROPPED",
                    f"TTL expired at {device.name}.",
                    device_id=device_id,
                    details={"drop_reason": drop_reason, "remaining_ttl": 0},
                )
                return outcome("DROPPED", selected_route)

        if next_hop is None:
            if device_id != destination_device_id:
                drop_reason = "NO_ROUTE"
                reason = route["decision"].get("reason", "No route is available.")
                yield make_event(
                    "PACKET_FAILED",
                    "FAILED",
                    reason,
                    device_id=device_id,
                    details={
                        "drop_reason": drop_reason,
                        "routing_decision": route["decision"],
                    },
                )
                return outcome("FAILED", selected_route)
            yield make_event(
                "PACKET_DELIVERED",
                "DELIVERED",
                f"Packet reached destination {device.name}.",
                device_id=device_id,
                details={"destination_ip": destination_ip, "hop_number": hop_number},
            )
            return outcome("DELIVERED", selected_route)

        edge = graph.get_edge_data(device_id, next_hop) or {}
        link = links_by_id.get(edge.get("link_id"))
        if link is None:
            drop_reason = "LINK_NOT_FOUND"
            yield make_event(
                "PACKET_FAILED",
                "FAILED",
                f"Connection from {device_id} to {next_hop} is unavailable.",
                device_id=device_id,
                details={"drop_reason": drop_reason, "next_hop": next_hop},
            )
            return outcome("FAILED", selected_route)
        if link.status in FAILED_STATES:
            drop_reason = "LINK_UNAVAILABLE"
            yield make_event(
                "PACKET_FAILED",
                "FAILED",
                f"Connection {device_id} to {next_hop} is unavailable.",
                device_id=device_id,
                link_id=link.id,
                details={"drop_reason": drop_reason, "next_hop": next_hop},
            )
            return outcome("FAILED", selected_route)
        if link.status in UNKNOWN_STATES or link.administrative_state != "UP":
            drop_reason = "LINK_STATE_UNKNOWN" if link.status in UNKNOWN_STATES else "LINK_NOT_UP"
            yield make_event(
                "PACKET_FAILED",
                "FAILED",
                f"Connection {device_id} to {next_hop} is not confirmed operational.",
                device_id=device_id,
                link_id=link.id,
                details={
                    "drop_reason": drop_reason,
                    "administrative_state": link.administrative_state,
                    "next_hop": next_hop,
                },
            )
            return outcome("FAILED", selected_route)

        interface_id = (
            link.source_interface if link.source_id == device_id else link.target_interface
        )
        router_decision = next(
            (
                decision
                for decision in route.get("decisions", [])
                if decision.get("device_id") == device_id
            ),
            None,
        )
        yield make_event(
            "FORWARDING_DECISION",
            "PROCESSING",
            (
                router_decision["reason"]
                if router_decision
                else f"{device.name} forwarded toward {next_hop}."
            ),
            device_id=device_id,
            link_id=link.id,
            details={
                "hop_number": hop_number,
                "previous_device_id": previous_hop,
                "current_device_id": device_id,
                "next_hop": next_hop,
                "interface_id": interface_id,
                "link_id": link.id,
                "decision": "FORWARD",
                "reason": (
                    router_decision["reason"]
                    if router_decision
                    else "Forwarded over the selected layer-2 topology segment."
                ),
                "routing_decision": router_decision,
            },
        )
        yield make_event(
            "PACKET_FORWARDED",
            "FORWARDED",
            f"Packet forwarded from {device.name} to {next_hop}.",
            device_id=device_id,
            link_id=link.id,
            details={
                "hop_number": hop_number,
                "previous_device_id": previous_hop,
                "current_device_id": device_id,
                "next_hop": next_hop,
                "interface_id": interface_id,
                "remaining_ttl": remaining_ttl,
                "link_id": link.id,
            },
        )
        link_schedule = scheduler.schedule(link, packet_id, packet_size)
        if link_schedule["dropped"]:
            drop_reason = "QUEUE_OVERFLOW"
            yield make_event(
                "PACKET_DROPPED",
                "DROPPED",
                f"Packet queue overflowed on connection {device_id} to {next_hop}.",
                device_id=device_id,
                link_id=link.id,
                details={
                    "drop_reason": drop_reason,
                    "queue_occupancy": link_schedule["queue_occupancy"],
                    "queue_capacity": link_schedule["queue_capacity"],
                    "bandwidth_bps": link_schedule["bandwidth_bps"],
                },
            )
            return outcome("DROPPED", selected_route)

        queue_wait_ms = link_schedule["queue_wait_ms"]
        if queue_wait_ms > 0:
            yield make_event(
                "PACKET_QUEUED",
                "IN_PROGRESS",
                f"Packet shared bandwidth and waited {queue_wait_ms:.3f} ms on the link.",
                device_id=device_id,
                link_id=link.id,
                details={
                    "queue_wait_ms": queue_wait_ms,
                    "queue_occupancy": link_schedule["queue_occupancy"],
                    "queue_capacity": link_schedule["queue_capacity"],
                    "bandwidth_bps": link_schedule["bandwidth_bps"],
                },
            )
        occupancy_ratio = link_schedule["queue_occupancy"] / link_schedule["queue_capacity"]
        if occupancy_ratio >= 0.8 or queue_wait_ms > 0:
            yield make_event(
                "CONGESTION_DETECTED",
                "IN_PROGRESS",
                f"Congestion detected on connection {device_id} to {next_hop}.",
                device_id=device_id,
                link_id=link.id,
                details={
                    "queue_wait_ms": queue_wait_ms,
                    "queue_occupancy": link_schedule["queue_occupancy"],
                    "queue_capacity": link_schedule["queue_capacity"],
                    "utilization": round(min(1.0, occupancy_ratio), 3),
                },
            )

        transmission_ms = link_schedule["transmission_ms"]
        delay_ms = max(100, min(2000, round((link.latency_ms or 0) + transmission_ms)))
        yield make_event(
            "LINK_TRANSMISSION_STARTED",
            "IN_PROGRESS",
            f"Packet transmission started on connection {device_id} to {next_hop}.",
            device_id=device_id,
            link_id=link.id,
            details={
                "hop_number": hop_number,
                "previous_device_id": device_id,
                "current_device_id": next_hop,
                "from_device_id": device_id,
                "to_device_id": next_hop,
                "interface_id": interface_id,
                "configured_latency_ms": link.latency_ms or 0,
                "bandwidth_bps": link_schedule["bandwidth_bps"],
                "transmission_ms": transmission_ms,
                "queue_wait_ms": queue_wait_ms,
                "playback_delay_ms": delay_ms,
                "link_id": link.id,
            },
        )
        latency_ms += link.latency_ms or 0
        packet_loss = link.packet_loss or 0
        if packet_loss and random_generator.random() * 100 < packet_loss:
            drop_reason = "PACKET_LOSS"
            yield make_event(
                "PACKET_DROPPED",
                "DROPPED",
                f"Packet was lost on connection {device_id} to {next_hop}.",
                device_id=device_id,
                link_id=link.id,
                details={
                    "drop_reason": drop_reason,
                    "configured_packet_loss_pct": packet_loss,
                    "next_hop": next_hop,
                },
            )
            return outcome("DROPPED", selected_route)
        yield make_event(
            "LINK_TRAVERSED",
            "IN_PROGRESS",
            f"Packet traversed connection {device_id} to {next_hop}.",
            device_id=device_id,
            link_id=link.id,
            details={
                "hop_number": hop_number,
                "next_hop": next_hop,
                "previous_device_id": device_id,
                "current_device_id": next_hop,
                "interface_id": interface_id,
                "latency_ms": link.latency_ms or 0,
                "packet_size": packet_size,
                "configured_packet_loss_pct": packet_loss,
                "link_id": link.id,
            },
        )

    drop_reason = "NO_ROUTE"
    yield make_event(
        "PACKET_FAILED",
        "FAILED",
        "The selected route ended before reaching the destination.",
        device_id=path[-1] if path else None,
        details={"drop_reason": drop_reason},
    )
    return outcome("FAILED", selected_route)


def simulate_packet(
    engine,
    simulation_id,
    packet_id,
    source_device_id,
    destination_device_id,
    packet_size,
    ttl,
    random_seed,
    scheduler=None,
):
    events = []
    generator = iter_packet_events(
        engine,
        simulation_id,
        packet_id,
        source_device_id,
        destination_device_id,
        packet_size,
        ttl,
        random_seed,
        scheduler=scheduler,
    )
    while True:
        try:
            event = next(generator)
            event["sequence"] = len(events) + 1
            events.append(event)
        except StopIteration as finished:
            outcome = finished.value
            break
    outcome["events"] = events
    return outcome
