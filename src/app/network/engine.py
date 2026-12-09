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
                )
        for link in links:
            if (
                link.status not in failed_states
                and link.administrative_state == "UP"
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
