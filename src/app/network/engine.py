import ipaddress

import networkx as nx

from ..models import NetworkDevice, NetworkLink
from ..extensions import db


class NetworkEngine:
    def __init__(self):
        self._graph = nx.Graph()
        self.refresh()

    def refresh(self):
        graph = nx.Graph()
        devices = db.session.scalars(db.select(NetworkDevice)).all()
        links = db.session.scalars(db.select(NetworkLink)).all()
        failed_states = {
            "OFFLINE",
            "FAILED",
            "FAILURE_CONFIRMED",
            "RECOVERY_FAILED",
            "UNRESOLVED",
        }

        for device in devices:
            if device.status not in failed_states:
                graph.add_node(
                    device.device_id,
                    name=device.name,
                    type=device.device_type,
                    status=device.status,
                    ip_address=device.ip_address,
                    location=device.location,
                    properties=device.properties or {},
                )
        for link in links:
            if (
                link.status not in failed_states
                and link.administrative_state in {"UP", "UNKNOWN"}
                and graph.has_node(link.source_id)
                and graph.has_node(link.target_id)
            ):
                graph.add_edge(
                    link.source_id,
                    link.target_id,
                    weight=link.weight,
                    status=link.status,
                    link_id=link.id,
                )
        self._graph = graph
        return graph

    def graph(self):
        return self._graph

    def shortest_path(self, source, destination):
        try:
            path = nx.shortest_path(self._graph, source, destination, weight="weight")
            return {"path": path, "available": True}
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return {"path": [], "available": False}

    def routing_table(self, device_id):
        if not self._graph.has_node(device_id):
            return []
        node = self._graph.nodes[device_id]
        properties = node.get("properties") or {}
        routes = []
        for network, interface_id in self._connected_networks(node):
            routes.append({
                "type": "CONNECTED",
                "destination_cidr": str(network),
                "next_hop_device_id": None,
                "next_hop_ip": None,
                "interface_id": interface_id,
                "metric": 0,
            })
        configuration = properties.get("ip_configuration") or {}
        gateway_ip = configuration.get("default_gateway")
        if gateway_ip and not any(
            route.get("destination_cidr") in ("0.0.0.0/0", "::/0")
            for route in properties.get("static_routes", [])
        ):
            try:
                gateway_address = ipaddress.ip_address(gateway_ip)
            except ValueError:
                gateway_address = None
            if gateway_address:
                routes.append({
                    "type": "DEFAULT",
                    "destination_cidr": (
                        "0.0.0.0/0" if gateway_address.version == 4 else "::/0"
                    ),
                    "next_hop_device_id": self._device_for_ip(gateway_address),
                    "next_hop_ip": str(gateway_address),
                    "interface_id": None,
                    "metric": 1,
                })
        for route in properties.get("static_routes", []):
            routes.append({
                "type": "DEFAULT" if route.get("destination_cidr") in ("0.0.0.0/0", "::/0") else "STATIC",
                "destination_cidr": route.get("destination_cidr"),
                "next_hop_device_id": route.get("next_hop_device_id"),
                "next_hop_ip": None,
                "interface_id": route.get("interface_id"),
                "metric": route.get("metric", 1),
            })
        return sorted(
            routes,
            key=lambda route: (
                -ipaddress.ip_network(route["destination_cidr"], strict=False).prefixlen,
                route["metric"],
                route["type"],
            ),
        )

    def route_to_destination(self, source, destination, destination_ip):
        try:
            target_address = ipaddress.ip_address(destination_ip)
        except ValueError:
            return {
                "path": [],
                "available": False,
                "decision": {"reason": "Destination IP is invalid."},
            }
        if source not in self._graph or destination not in self._graph:
            return {
                "path": [],
                "available": False,
                "decision": {"reason": "Source or destination is not in the active topology."},
            }

        candidates = []
        for route in self.routing_table(source):
            network = ipaddress.ip_network(route["destination_cidr"], strict=False)
            if target_address.version == network.version and target_address in network:
                candidates.append((network.prefixlen, route["metric"], route))
        if candidates:
            ordered_candidates = sorted(
                candidates,
                key=lambda item: (-item[0], item[1], item[2]["type"] != "CONNECTED"),
            )
            unavailable_decision = None
            for _, _, selected in ordered_candidates:
                if selected["type"] in ("STATIC", "DEFAULT"):
                    next_hop = selected["next_hop_device_id"]
                    to_gateway = self.shortest_path(source, next_hop)
                    from_gateway = self.shortest_path(next_hop, destination)
                    if not to_gateway["available"] or not from_gateway["available"]:
                        unavailable_decision = {
                            **selected,
                            "reason": "Configured next hop is unreachable.",
                        }
                        continue
                    path = to_gateway["path"] + from_gateway["path"][1:]
                    if len(path) != len(set(path)):
                        unavailable_decision = {
                            **selected,
                            "reason": "Configured next hop would create a routing loop.",
                        }
                        continue
                    return {
                        "path": path,
                        "available": True,
                        "decision": {
                            **selected,
                            "reason": (
                                f"Longest-prefix match {selected['destination_cidr']} "
                                f"uses next hop {next_hop} with metric {selected['metric']}."
                            ),
                        },
                    }

                path = self.shortest_path(source, destination)
                if path["available"]:
                    return {
                        **path,
                        "decision": {
                            **selected,
                            "reason": (
                                f"Destination matches connected network "
                                f"{selected['destination_cidr']}."
                            ),
                        },
                    }

            if unavailable_decision:
                return {
                    "path": [],
                    "available": False,
                    "decision": unavailable_decision,
                }
            return {
                "path": [],
                "available": False,
                "decision": {"reason": "No matching route has a usable path."},
            }

        path = self.shortest_path(source, destination)
        return {
            **path,
            "decision": {
                "type": "TOPOLOGY",
                "destination_cidr": None,
                "next_hop_device_id": path["path"][1] if path["available"] and len(path["path"]) > 1 else None,
                "interface_id": None,
                "metric": None,
                "reason": (
                    "No connected or static route matched; using the shortest available topology path."
                    if path["available"]
                    else "No connected or static route matched and no topology path is available."
                ),
            },
        }

    @staticmethod
    def _connected_networks(node):
        properties = node.get("properties") or {}
        configuration = properties.get("ip_configuration") or {}
        interfaces = properties.get("interfaces") or []
        configured_interfaces = [
            (interface.get("ip_address"), interface.get("name"))
            for interface in interfaces
            if isinstance(interface, dict)
        ]
        configured_interfaces.append((node.get("ip_address"), None))
        networks = {}
        for address, interface_id in configured_interfaces:
            if not address:
                continue
            try:
                interface = ipaddress.ip_interface(address)
                network = interface.network
                subnet_mask = configuration.get("subnet_mask")
                if subnet_mask and interface_id is None:
                    prefix = str(subnet_mask).strip().lstrip("/")
                    network = ipaddress.ip_network(
                        f"{interface.ip}/{prefix}",
                        strict=False,
                    )
            except ValueError:
                continue
            networks[str(network)] = (network, interface_id)
        return list(networks.values())

    def _device_for_ip(self, target_address):
        for device_id, node in self._graph.nodes(data=True):
            properties = node.get("properties") or {}
            addresses = [node.get("ip_address")]
            addresses.extend(
                interface.get("ip_address")
                for interface in (properties.get("interfaces") or [])
                if isinstance(interface, dict)
            )
            for address in addresses:
                if not address:
                    continue
                try:
                    configured = (
                        ipaddress.ip_interface(address).ip
                        if "/" in address
                        else ipaddress.ip_address(address)
                    )
                except ValueError:
                    continue
                if configured == target_address:
                    return device_id
        return None

    def all_paths(self, source, destination):
        try:
            paths = list(nx.all_simple_paths(self._graph, source, destination))
            return {"paths": paths, "available": bool(paths)}
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return {"paths": [], "available": False}

    def ranked_paths(self, source, destination):
        result = self.all_paths(source, destination)
        if not result["available"]:
            return []

        ranked = []
        for path in result["paths"]:
            if len(path) < 2:
                continue
            weight = sum(
                self._graph.get_edge_data(path[index], path[index + 1]).get("weight", 1)
                for index in range(len(path) - 1)
            )
            ranked.append({"path": path, "weight": weight, "hop_count": len(path) - 1})

        return sorted(ranked, key=lambda route: (route["hop_count"], route["weight"]))
