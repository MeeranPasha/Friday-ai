import ipaddress
import secrets

from sqlalchemy import select

from ..extensions import db
from ..models import NetworkDevice, NetworkLink, SystemSetting, utcnow
from .packet_simulation import validate_packet_endpoints


def _setting(key):
    record = db.session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if record is None:
        return {}
    try:
        import json
        value = json.loads(record.value)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _save_setting(key, value):
    record = db.session.scalar(select(SystemSetting).where(SystemSetting.key == key))
    if record is None:
        record = SystemSetting(key=key, value="{}")
        db.session.add(record)
    import json
    record.value = json.dumps(value)
    record.updated_at = utcnow()


def run_protocol(engine, payload):
    protocol = str(payload.get("protocol", "")).strip().upper()
    if protocol not in {"ARP", "UDP", "TCP", "DNS", "DHCP"}:
        raise ValueError("Protocol must be one of ARP, UDP, TCP, DNS, or DHCP.")

    source_id = str(payload.get("source_device_id", "")).strip()
    destination_id = str(payload.get("destination_device_id", "")).strip()
    if not source_id or not destination_id:
        raise ValueError("Source and destination device IDs are required.")
    source, destination, source_ip, destination_ip = validate_packet_endpoints(source_id, destination_id)
    route = engine.route_to_destination(source_id, destination_id, destination_ip)
    path = route.get("path") or []
    events = []

    def event(event_type, status, message, details=None, device_id=None):
        events.append({
            "event_type": event_type,
            "status": status,
            "device_id": device_id,
            "link_id": None,
            "message": message,
            "details": details or {},
            "occurred_at": utcnow().isoformat(),
        })

    endpoint_problem = next(
        (
            device
            for device in (source, destination)
            if device.status in {"OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"}
        ),
        None,
    )
    if endpoint_problem is not None:
        event(
            "PACKET_FAILED",
            "FAILED",
            f"Endpoint device {endpoint_problem.name} is unavailable.",
            {"drop_reason": "DEVICE_UNAVAILABLE"},
            endpoint_problem.device_id,
        )
        return {
            "protocol": protocol,
            "status": "FAILED",
            "source_ip": source_ip,
            "destination_ip": destination_ip,
            "forwarding_path": path,
            "drop_reason": "DEVICE_UNAVAILABLE",
            "events": events,
        }

    if not route["available"]:
        event(
            "PACKET_FAILED",
            "FAILED",
            route["decision"].get("reason", "No available route exists."),
            {"drop_reason": "NO_ROUTE", "routing_decision": route["decision"]},
            source_id,
        )
        return {
            "protocol": protocol,
            "status": "FAILED",
            "source_ip": source_ip,
            "destination_ip": destination_ip,
            "forwarding_path": path,
            "drop_reason": "NO_ROUTE",
            "events": events,
        }

    for source_device_id, target_device_id in zip(path, path[1:]):
        links = db.session.scalars(
            select(NetworkLink).where(
                ((NetworkLink.source_id == source_device_id) & (NetworkLink.target_id == target_device_id))
                | ((NetworkLink.source_id == target_device_id) & (NetworkLink.target_id == source_device_id))
            )
        ).all()
        link = links[0] if links else None
        if link is None:
            event(
                "PACKET_FAILED",
                "FAILED",
                f"Connection {source_device_id} to {target_device_id} is unavailable.",
                {"drop_reason": "LINK_NOT_FOUND"},
                source_device_id,
            )
            return {
                "protocol": protocol,
                "status": "FAILED",
                "source_ip": source_ip,
                "destination_ip": destination_ip,
                "forwarding_path": path,
                "drop_reason": "LINK_NOT_FOUND",
                "events": events,
            }
        if link.status in {"OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"}:
            event(
                "PACKET_FAILED",
                "FAILED",
                f"Connection {source_device_id} to {target_device_id} is unavailable.",
                {"drop_reason": "LINK_UNAVAILABLE", "link_id": link.id},
                source_device_id,
            )
            return {
                "protocol": protocol,
                "status": "FAILED",
                "source_ip": source_ip,
                "destination_ip": destination_ip,
                "forwarding_path": path,
                "drop_reason": "LINK_UNAVAILABLE",
                "events": events,
            }
        if link.administrative_state != "UP" or float(link.packet_loss or 0) >= 100:
            event(
                "PACKET_FAILED",
                "FAILED",
                f"Connection {source_device_id} to {target_device_id} is down or dropping every packet.",
                {"drop_reason": "LINK_NOT_UP", "link_id": link.id},
                source_device_id,
            )
            return {
                "protocol": protocol,
                "status": "FAILED",
                "source_ip": source_ip,
                "destination_ip": destination_ip,
                "forwarding_path": path,
                "drop_reason": "LINK_NOT_UP",
                "events": events,
            }

    event("PACKET_CREATED", "CREATED", f"{protocol} simulation packet created.", {
        "protocol": protocol,
        "source_ip": source_ip,
        "destination_ip": destination_ip,
    }, source_id)

    if protocol == "ARP":
        cache = _setting("protocol_arp_cache")
        ip_key = destination_ip
        if ip_key in cache:
            event("ARP_CACHE_HIT", "PROCESSING", f"ARP cache resolved {ip_key}.",
                  {"ip_address": ip_key, "mac_address": cache[ip_key]}, destination_id)
            mac_address = cache[ip_key]
        else:
            event("ARP_REQUEST", "PROCESSING", f"ARP request broadcast for {ip_key}.",
                  {"ip_address": ip_key, "operation": "REQUEST"}, destination_id)
            mac_value = abs(hash(ip_key)) & 0xffffff
            mac_address = "02:00:00:%02x:%02x:%02x" % (
                (mac_value >> 16) & 0xff,
                (mac_value >> 8) & 0xff,
                mac_value & 0xff,
            )
            cache[ip_key] = mac_address
            _save_setting("protocol_arp_cache", cache)
            event("ARP_RESPONSE", "PROCESSING", f"ARP response resolved {ip_key}.",
                  {"ip_address": ip_key, "mac_address": mac_address}, destination_id)
            event("ARP_CACHE_UPDATE", "PROCESSING", f"ARP cache updated for {ip_key}.",
                  {"ip_address": ip_key, "mac_address": mac_address}, destination_id)
        event("PACKET_DELIVERED", "DELIVERED", f"ARP workflow completed for {destination.name}.",
              {"mac_address": mac_address, "forwarding_path": path}, destination_id)

    elif protocol == "UDP":
        source_port = payload.get("source_port", 49152)
        destination_port = payload.get("destination_port", 53)
        payload_text = str(payload.get("payload", "")).strip()
        if (
            isinstance(source_port, bool) or isinstance(destination_port, bool)
            or not isinstance(source_port, int) or not isinstance(destination_port, int)
            or not 1 <= source_port <= 65535 or not 1 <= destination_port <= 65535
        ):
            raise ValueError("UDP ports must be integers from 1 to 65535.")
        event("UDP_DATAGRAM_SENT", "IN_PROGRESS", "UDP datagram sent.",
              {"source_port": source_port, "destination_port": destination_port, "payload": payload_text}, source_id)
        event("UDP_DATAGRAM_DELIVERED", "DELIVERED", f"UDP datagram delivered to port {destination_port}.",
              {"source_port": source_port, "destination_port": destination_port, "forwarding_path": path}, destination_id)

    elif protocol == "TCP":
        source_port = payload.get("source_port", 49152)
        destination_port = payload.get("destination_port", 443)
        if (
            isinstance(source_port, bool) or isinstance(destination_port, bool)
            or not isinstance(source_port, int) or not isinstance(destination_port, int)
            or not 1 <= source_port <= 65535 or not 1 <= destination_port <= 65535
        ):
            raise ValueError("TCP ports must be integers from 1 to 65535.")
        sequence = int(payload.get("sequence", 1000))
        event("TCP_SYN", "IN_PROGRESS", "TCP SYN sent.", {"sequence": sequence}, source_id)
        event("TCP_SYN_ACK", "IN_PROGRESS", "TCP SYN-ACK received.", {"sequence": sequence + 1, "acknowledgement": sequence + 1}, destination_id)
        event("TCP_ACK", "IN_PROGRESS", "TCP ACK completed the handshake.", {"sequence": sequence + 1, "acknowledgement": sequence + 2}, source_id)
        event("TCP_DATA", "IN_PROGRESS", "TCP data segment transferred.", {"sequence": sequence + 2, "bytes": int(payload.get("packet_size", 64))}, source_id)
        event("TCP_FIN", "PROCESSING", "TCP FIN sent for connection termination.", {"sequence": sequence + 3}, source_id)
        event("TCP_FIN_ACK", "DELIVERED", "TCP connection closed.", {"sequence": sequence + 4, "acknowledgement": sequence + 4}, destination_id)

    elif protocol == "DNS":
        domain = str(payload.get("domain", "")).strip().lower().rstrip(".")
        if not domain:
            raise ValueError("A DNS domain is required.")
        records = payload.get("records")
        if not isinstance(records, dict):
            records = _setting("protocol_dns_records")
        cache = _setting("protocol_dns_cache")
        if domain in cache:
            resolved_ip = cache[domain]
            event("DNS_CACHE_HIT", "PROCESSING", f"DNS cache resolved {domain}.", {"domain": domain, "ip_address": resolved_ip}, source_id)
        else:
            event("DNS_QUERY", "IN_PROGRESS", f"DNS query sent for {domain}.", {"domain": domain}, source_id)
            resolved_ip = records.get(domain)
            if resolved_ip:
                try:
                    ipaddress.ip_address(resolved_ip)
                except ValueError as error:
                    raise ValueError(f"DNS record for {domain} is invalid.") from error
                cache[domain] = resolved_ip
                _save_setting("protocol_dns_cache", cache)
                _save_setting("protocol_dns_records", records)
                event("DNS_RESPONSE", "PROCESSING", f"DNS response resolved {domain}.", {"domain": domain, "ip_address": resolved_ip}, destination_id)
            else:
                event("DNS_NXDOMAIN", "FAILED", f"DNS domain {domain} is unknown.", {"domain": domain}, destination_id)
                return {"protocol": protocol, "status": "FAILED", "source_ip": source_ip,
                        "destination_ip": destination_ip, "forwarding_path": path,
                        "drop_reason": "UNKNOWN_DOMAIN", "events": events}
        event("PACKET_DELIVERED", "DELIVERED", f"DNS workflow completed for {domain}.",
              {"domain": domain, "resolved_ip": resolved_ip, "forwarding_path": path}, destination_id)

    elif protocol == "DHCP":
        pool = str(payload.get("pool", "")).strip()
        if not pool:
            raise ValueError("A DHCP address pool CIDR is required.")
        try:
            network = ipaddress.ip_network(pool, strict=False)
        except ValueError as error:
            raise ValueError("DHCP pool must be a valid CIDR network.") from error
        leases = _setting("protocol_dhcp_leases")
        occupied = set(leases.values())
        allocated_ip = None
        for candidate in network.hosts():
            candidate_text = str(candidate)
            if candidate_text not in occupied and candidate_text not in {source_ip, destination_ip}:
                allocated_ip = candidate_text
                break
        if allocated_ip is None:
            event("DHCP_NAK", "FAILED", "No available address exists in the DHCP pool.", {"pool": pool}, destination_id)
            return {"protocol": protocol, "status": "FAILED", "source_ip": source_ip,
                    "destination_ip": destination_ip, "forwarding_path": path,
                    "drop_reason": "POOL_EXHAUSTED", "events": events}
        client_key = payload.get("client_id") or source_id
        event("DHCP_DISCOVER", "IN_PROGRESS", "DHCP DISCOVER broadcast.", {"pool": pool}, source_id)
        event("DHCP_OFFER", "IN_PROGRESS", f"DHCP offered {allocated_ip}.", {"allocated_ip": allocated_ip}, destination_id)
        event("DHCP_REQUEST", "IN_PROGRESS", f"DHCP REQUEST acknowledged for {allocated_ip}.", {"allocated_ip": allocated_ip}, source_id)
        leases[str(client_key)] = allocated_ip
        _save_setting("protocol_dhcp_leases", leases)
        event("DHCP_ACK", "DELIVERED", f"DHCP ACK leased {allocated_ip}.", {"allocated_ip": allocated_ip, "lease": True}, destination_id)

    return {
        "protocol": protocol,
        "status": "SUCCESS",
        "source_ip": source_ip,
        "destination_ip": destination_ip,
        "forwarding_path": path,
        "events": events,
    }
