import ipaddress
from collections import Counter

from .configuration import validate_ip_configuration

SUPPORTED_DEVICE_TYPES = {
    "ROUTER", "CORE_ROUTER", "EDGE_ROUTER", "WIRELESS_ROUTER", "SWITCH",
    "L3_SWITCH", "CORE_SWITCH", "DISTRIBUTION_SWITCH", "ACCESS_SWITCH",
    "HUB", "BRIDGE", "FIREWALL", "NGFW", "IDS", "IPS", "VPN_GATEWAY",
    "SECURITY_APPLIANCE", "LOAD_BALANCER", "ACCESS_POINT",
    "WIRELESS_CONTROLLER", "HOST", "LAPTOP", "WORKSTATION", "SERVER",
    "FILE_SERVER", "WEB_SERVER", "DNS_SERVER", "DHCP_SERVER", "DATABASE_SERVER", "APPLICATION_SERVER",
    "PRINTER", "IP_PHONE", "CAMERA", "IOT_DEVICE", "SMARTPHONE", "TABLET",
    "WIRELESS_LAPTOP", "CLOUD", "INTERNET", "ISP", "MODEM", "NAS",
    "DATACENTRE", "VIRTUAL_MACHINE", "CONTAINER_HOST", "CUSTOM",
}

SUPPORTED_CONNECTION_TYPES = {
    "ETHERNET", "GIGABIT_ETHERNET", "FIBER", "SERIAL", "WIRELESS", "CONSOLE",
}

SUPPORTED_STATES = {
    "HEALTHY", "DEGRADED", "FAILURE_SUSPECTED", "FAILURE_CONFIRMED",
    "RECOVERING", "RECOVERED", "RECOVERY_FAILED", "UNRESOLVED",
    "UNKNOWN", "UNOBSERVED",
}


def normalize_topology(payload):
    if not isinstance(payload, dict):
        raise ValueError("Topology must be a JSON object.")

    devices = payload.get("devices", payload.get("nodes"))
    links = payload.get("links", payload.get("connections", payload.get("edges")))
    if not isinstance(devices, list) or not isinstance(links, list):
        raise ValueError("Topology JSON requires devices/nodes and links/connections arrays.")
    if len(devices) > 5000 or len(links) > 10000:
        raise ValueError("Topology exceeds the supported limit of 5000 devices or 10000 links.")

    normalized_devices = []
    ids = set()
    warnings = []
    seen_addresses = {}

    for item in devices:
        if not isinstance(item, dict):
            raise ValueError("Every device must be a JSON object.")
        device_id = str(item.get("device_id") or item.get("id") or "").strip()
        name = str(item.get("name") or device_id).strip()
        device_type = str(item.get("device_type") or item.get("type") or "CUSTOM")
        device_type = device_type.strip().upper().replace(" ", "_").replace("-", "_")
        if not device_id or len(device_id) > 80:
            raise ValueError("Each device requires a valid 1-80 character device_id.")
        if not name or len(name) > 120 or device_id in ids:
            raise ValueError("Device names must contain 1-120 characters and device IDs must be unique.")
        if device_type not in SUPPORTED_DEVICE_TYPES:
            raise ValueError(f"Unsupported device type: {device_type}")

        position = item.get("position") if isinstance(item.get("position"), dict) else {}
        try:
            position_x = float(position.get("x", 0))
            position_y = float(position.get("y", 0))
        except (TypeError, ValueError) as error:
            raise ValueError("Device position x and y values must be numeric.") from error

        properties = item.get("properties", {})
        if not isinstance(properties, dict):
            raise ValueError("Device properties must be a JSON object.")
        properties = dict(properties)
        attributes = item.get("attributes")
        if attributes is not None and not isinstance(attributes, dict):
            raise ValueError("Device attributes must be a JSON object.")
        if attributes:
            properties["attributes"] = dict(attributes)

        ip_address = str(item["ip_address"]).strip() if item.get("ip_address") else None
        if ip_address:
            try:
                parsed_address = (
                    ipaddress.ip_interface(ip_address)
                    if "/" in ip_address
                    else ipaddress.ip_address(ip_address)
                )
            except ValueError as error:
                raise ValueError(f"Device {device_id} has an invalid IP address.") from error
            address_key = str(getattr(parsed_address, "ip", parsed_address))
            if address_key in seen_addresses:
                warnings.append(
                    f"Duplicate IP address {address_key} appears on devices "
                    f"{seen_addresses[address_key]} and {device_id}."
                )
            else:
                seen_addresses[address_key] = device_id
        else:
            warnings.append(f"Device {device_id} has no IP address.")
        try:
            validate_ip_configuration(ip_address, properties)
        except ValueError as error:
            raise ValueError(
                f"Device {device_id} has invalid network configuration: {error}"
            ) from error

        declared_status = str(item.get("status", "")).strip().upper()
        if declared_status and declared_status not in SUPPORTED_STATES:
            raise ValueError(f"Unsupported device status: {declared_status}")
        if declared_status not in ("", "UNKNOWN", "UNOBSERVED"):
            warnings.append(f"Device {device_id} status was not imported; runtime health is unobserved.")

        normalized_devices.append({
            "device_id": device_id,
            "name": name,
            "device_type": device_type,
            "ip_address": ip_address,
            "location": str(item["location"]).strip() if item.get("location") else None,
            "position_x": position_x,
            "position_y": position_y,
            "properties": properties,
            "status": "UNOBSERVED",
        })
        ids.add(device_id)

    for device in normalized_devices:
        for route in device["properties"].get("static_routes", []):
            next_hop = route["next_hop_device_id"].strip()
            if next_hop == device["device_id"] or next_hop not in ids:
                raise ValueError(
                    f"Device {device['device_id']} static route next hop "
                    f"{next_hop} must reference another imported device."
                )

    normalized_links = []
    seen_links = set()
    degrees = Counter()
    for item in links:
        if not isinstance(item, dict):
            raise ValueError("Every link must be a JSON object.")
        source = str(item.get("source") or item.get("source_id") or "").strip()
        target = str(item.get("target") or item.get("target_id") or "").strip()
        if not source or not target or source == target:
            raise ValueError("Each link requires different source and target IDs.")
        if source not in ids or target not in ids:
            raise ValueError("Link endpoint IDs must match topology devices.")
        pair = tuple(sorted((source, target)))
        if pair in seen_links:
            raise ValueError("Duplicate links are not allowed.")
        seen_links.add(pair)
        degrees[source] += 1
        degrees[target] += 1

        weight = item.get("weight", 1)
        if isinstance(weight, bool) or not isinstance(weight, int) or not 1 <= weight <= 10000:
            raise ValueError("Link weight must be an integer from 1 to 10000.")
        connection_type = str(item.get("connection_type", "ETHERNET")).strip().upper()
        if connection_type not in SUPPORTED_CONNECTION_TYPES:
            raise ValueError(f"Unsupported connection type: {connection_type}")
        administrative_state = str(item.get("administrative_state", "UNKNOWN")).strip().upper()
        if administrative_state not in {"UP", "DOWN", "SHUTDOWN", "UNKNOWN"}:
            raise ValueError(f"Unsupported administrative state: {administrative_state}")
        latency = item.get("latency_ms")
        packet_loss = item.get("packet_loss")
        queue_capacity = item.get("queue_capacity", 50)
        if (
            isinstance(queue_capacity, bool)
            or not isinstance(queue_capacity, int)
            or not 1 <= queue_capacity <= 10000
        ):
            raise ValueError("Link queue_capacity must be an integer from 1 to 10000.")
        if latency is not None and (
            isinstance(latency, bool) or not isinstance(latency, (int, float)) or latency < 0
        ):
            raise ValueError("Link latency_ms must be a non-negative number.")
        if packet_loss is not None and (
            isinstance(packet_loss, bool)
            or not isinstance(packet_loss, (int, float))
            or not 0 <= packet_loss <= 100
        ):
            raise ValueError("Link packet_loss must be between 0 and 100.")
        declared_status = str(item.get("status", "")).strip().upper()
        if declared_status and declared_status not in SUPPORTED_STATES:
            raise ValueError(f"Unsupported link status: {declared_status}")
        if declared_status not in ("", "UNKNOWN", "UNOBSERVED"):
            warnings.append("Declared link health was not imported; runtime health is unobserved.")

        normalized_links.append({
            "source_id": source,
            "target_id": target,
            "weight": weight,
            "status": "UNOBSERVED",
            "connection_type": connection_type,
            "source_interface": str(item["source_interface"]).strip() if item.get("source_interface") else None,
            "target_interface": str(item["target_interface"]).strip() if item.get("target_interface") else None,
            "bandwidth": str(item["bandwidth"]).strip() if item.get("bandwidth") else None,
            "queue_capacity": item.get("queue_capacity", 50),
            "latency_ms": float(latency) if latency is not None else None,
            "packet_loss": float(packet_loss) if packet_loss is not None else None,
            "administrative_state": administrative_state,
        })

    for device_id in sorted(ids):
        if degrees[device_id] == 0:
            warnings.append(f"Device {device_id} has no connections.")

    if normalized_devices and normalized_links:
        adjacency = {device_id: set() for device_id in ids}
        for link in normalized_links:
            adjacency[link["source_id"]].add(link["target_id"])
            adjacency[link["target_id"]].add(link["source_id"])
        components = 0
        visited = set()
        for device_id in adjacency:
            if device_id in visited:
                continue
            components += 1
            pending = [device_id]
            visited.add(device_id)
            while pending:
                for neighbor in adjacency[pending.pop()]:
                    if neighbor not in visited:
                        visited.add(neighbor)
                        pending.append(neighbor)
        if components > 1:
            warnings.append(f"Topology contains {components} disconnected components.")

    return {"devices": normalized_devices, "links": normalized_links, "warnings": warnings}
