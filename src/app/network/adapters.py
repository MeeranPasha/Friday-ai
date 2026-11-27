from abc import ABC, abstractmethod


class NetworkAdapter(ABC):
    @abstractmethod
    def status(self):
        raise NotImplementedError


class SimulationAdapter(NetworkAdapter):
    def status(self):
        return {
            "mode": "SIMULATION",
            "physical_changes": False,
            "available": True,
            "description": "NetworkX graph simulation",
        }


class RealNetworkAdapter(NetworkAdapter):
    def __init__(self, configured=False):
        self.configured = configured

    def status(self):
        return {
            "mode": "REAL_NETWORK",
            "physical_changes": True,
            "available": False,
            "configured": self.configured,
            "description": "Not implemented; no SNMP, NETCONF, RESTCONF, or SSH operation is authorized.",
        }
