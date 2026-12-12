import ipaddress
import re

from sqlalchemy import select

from ..extensions import db
from ..models import NetworkDevice


class DuplicateIPAddressError(ValueError):
    pass


def validate_ip_configuration(ip_address, properties):
    if not isinstance(properties, dict):
        raise ValueError("Device properties must be a JSON object.")

    configuration = properties.get("ip_configuration", {})
    if configuration is None:
        configuration = {}
    if not isinstance(configuration, dict):
        raise ValueError("ip_configuration must be a JSON object.")

    address = None
    network = None
    if ip_address:
        try:
            address = (
                ipaddress.ip_interface(str(ip_address).strip())
                if "/" in str(ip_address)
                else ipaddress.ip_address(str(ip_address).strip())
            )
        except ValueError as error:
            raise ValueError("Device IP address is invalid.") from error
        if isinstance(address, ipaddress.IPv4Interface | ipaddress.IPv6Interface):
            network = address.network
            address = address.ip

    subnet_mask = str(configuration.get("subnet_mask") or "").strip()
    if subnet_mask:
        if address is None:
            raise ValueError("An IP address is required when configuring a subnet mask.")
        prefix = subnet_mask[1:] if subnet_mask.startswith("/") else subnet_mask
        try:
            configured_network = ipaddress.ip_network(
                f"{address}/{prefix}",
                strict=False,
            )
        except ValueError as error:
            raise ValueError("Subnet mask or prefix is invalid.") from error
        if network and configured_network.prefixlen != network.prefixlen:
            raise ValueError("Subnet mask conflicts with the IP address prefix.")
        network = configured_network

    gateway_value = str(configuration.get("default_gateway") or "").strip()
    if gateway_value:
        try:
            gateway = ipaddress.ip_address(gateway_value)
        except ValueError as error:
            raise ValueError("Default gateway is invalid.") from error
        if address is None:
            raise ValueError("An IP address is required when configuring a gateway.")
        if network is None:
            raise ValueError("A subnet mask or IP prefix is required when configuring a gateway.")
        if gateway.version != address.version or gateway not in network:
            raise ValueError("Default gateway must be in the same subnet as the device.")
        if gateway == address:
            raise ValueError("Default gateway cannot be the device's own IP address.")

    vlan_id = properties.get("vlan_id")
    if vlan_id is not None and (
        not isinstance(vlan_id, int)
        or isinstance(vlan_id, bool)
        or not 1 <= vlan_id <= 4094
    ):
        raise ValueError("VLAN ID must be an integer from 1 to 4094.")

    static_routes = properties.get("static_routes", [])
    if not isinstance(static_routes, list) or len(static_routes) > 128:
        raise ValueError("Static routes must be a list containing at most 128 entries.")
    route_prefixes = set()
    for route in static_routes:
        if not isinstance(route, dict):
            raise ValueError("Each static route must be a JSON object.")
        destination = route.get("destination_cidr")
        next_hop = route.get("next_hop_device_id")
        metric = route.get("metric", 1)
        if not isinstance(destination, str):
            raise ValueError("Each static route requires a destination CIDR.")
        try:
            network_route = ipaddress.ip_network(destination, strict=False)
        except ValueError as error:
            raise ValueError(f"Static route destination {destination} is invalid.") from error
        if not isinstance(next_hop, str) or not next_hop.strip() or len(next_hop) > 80:
            raise ValueError("Each static route requires a next-hop device ID.")
        if (
            not isinstance(metric, int)
            or isinstance(metric, bool)
            or not 1 <= metric <= 65535
        ):
            raise ValueError("Static route metric must be an integer from 1 to 65535.")
        route_key = (str(network_route), next_hop.strip())
        if route_key in route_prefixes:
            raise ValueError(f"Duplicate static route for {network_route} via {next_hop}.")
        route_prefixes.add(route_key)
        interface_id = route.get("interface_id")
        if interface_id is not None and (
            not isinstance(interface_id, str)
            or not interface_id.strip()
            or len(interface_id) > 80
        ):
            raise ValueError("Static route interface ID must contain 1 to 80 characters.")

    interfaces = properties.get("interfaces", [])
    if not isinstance(interfaces, list) or len(interfaces) > 64:
        raise ValueError("Interfaces must be a list containing at most 64 entries.")
    interface_names = set()
    for interface in interfaces:
        if not isinstance(interface, dict):
            raise ValueError("Each interface must be a JSON object.")
        name = interface.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", name.strip()):
            raise ValueError("Each interface requires a valid name.")
        normalized_name = name.strip().lower()
        if normalized_name in interface_names:
            raise ValueError(f"Duplicate interface name: {name.strip()}.")
        interface_names.add(normalized_name)
        if interface.get("ip_address"):
            try:
                ipaddress.ip_interface(interface["ip_address"])
            except ValueError as error:
                raise ValueError(f"Interface {name.strip()} has an invalid IP address.") from error

    return address


def validate_unique_device_ip(ip_address, device_id=None, properties=None):
    configured_addresses = []
    if ip_address:
        configured_addresses.append(ip_address)
    if isinstance(properties, dict):
        configured_addresses.extend(
            interface.get("ip_address")
            for interface in properties.get("interfaces", [])
            if isinstance(interface, dict) and interface.get("ip_address")
        )
    if not configured_addresses:
        return
    addresses = {
        validate_ip_configuration(value, {})
        for value in configured_addresses
    }
    for existing in db.session.scalars(
        select(NetworkDevice).where(NetworkDevice.device_id != (device_id or ""))
    ).all():
        existing_properties = existing.properties or {}
        existing_values = [existing.ip_address] + [
            interface.get("ip_address")
            for interface in existing_properties.get("interfaces", [])
            if isinstance(interface, dict)
        ]
        for existing_value in existing_values:
            if not existing_value:
                continue
            try:
                existing_address = (
                    ipaddress.ip_interface(existing_value).ip
                    if "/" in existing_value
                    else ipaddress.ip_address(existing_value)
                )
            except ValueError:
                continue
            if existing_address in addresses:
                raise DuplicateIPAddressError(
                    f"IP address {existing_address} is already assigned to device {existing.device_id}."
                )


def validate_device_configuration(ip_address, properties, device_id=None):
    address = validate_ip_configuration(ip_address, properties)
    validate_unique_device_ip(ip_address, device_id, properties)
    if properties.get("static_routes"):
        existing_ids = set(db.session.scalars(select(NetworkDevice.device_id)).all())
        for route in properties["static_routes"]:
            next_hop = route["next_hop_device_id"].strip()
            if next_hop == device_id or next_hop not in existing_ids:
                raise ValueError(
                    f"Static route next hop {next_hop} must reference another existing device."
                )
