import os
import shutil
import subprocess
from pathlib import Path

if os.name == "nt":
    import winreg


SUPPORTED_DEVICE_TYPES = {
    "ROUTER", "CORE_ROUTER", "EDGE_ROUTER", "WIRELESS_ROUTER", "SWITCH",
    "L3_SWITCH", "CORE_SWITCH", "DISTRIBUTION_SWITCH", "ACCESS_SWITCH",
    "HUB", "BRIDGE", "FIREWALL", "NGFW", "IDS", "IPS", "VPN_GATEWAY",
    "SECURITY_APPLIANCE", "LOAD_BALANCER", "ACCESS_POINT",
    "WIRELESS_CONTROLLER", "HOST", "LAPTOP", "WORKSTATION", "SERVER",
    "FILE_SERVER", "WEB_SERVER", "DATABASE_SERVER", "APPLICATION_SERVER",
    "PRINTER", "IP_PHONE", "CAMERA", "IOT_DEVICE", "SMARTPHONE", "TABLET",
    "WIRELESS_LAPTOP", "CLOUD", "INTERNET", "ISP", "MODEM", "NAS",
    "DATACENTRE", "VIRTUAL_MACHINE", "CONTAINER_HOST", "CUSTOM",
}

SUPPORTED_CONNECTION_TYPES = {
    "ETHERNET", "GIGABIT_ETHERNET", "FIBER", "SERIAL", "WIRELESS", "CONSOLE",
}


class PacketTracerAdapter:
    name = "CISCO_PACKET_TRACER"

    def find_executable(self):
        configured = os.getenv("FRIDAY_PACKET_TRACER_EXECUTABLE", "").strip()
        candidates = [configured] if configured else []
        candidates.append(r"C:\Program Files\Cisco Packet Tracer 9.0.1\bin\PacketTracer.exe")
        candidates.append(r"C:\Program Files\Cisco Packet Tracer\bin\PacketTracer.exe")
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.getenv(variable)
            if base:
                candidates.extend([
                    str(Path(base) / "Cisco Packet Tracer" / "bin" / "PacketTracer.exe"),
                    str(Path(base) / "Cisco Packet Tracer" / "PacketTracer.exe"),
                    str(Path(base) / "Cisco Packet Tracer 8.2" / "bin" / "PacketTracer.exe"),
                ])
        candidates.append("PacketTracer.exe")
        for candidate in candidates:
            if not candidate:
                continue
            resolved = shutil.which(candidate)
            if resolved:
                return str(Path(resolved).resolve())
            resolved_path = Path(candidate).expanduser()
            if resolved_path.is_file():
                return str(resolved_path.resolve())
        return None

    def detect_installed_version(self):
        if os.name != "nt":
            return None
        roots = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        )
        for root, uninstall in roots:
            try:
                with winreg.OpenKey(root, uninstall) as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            subkey_name = winreg.EnumKey(key, index)
                            with winreg.OpenKey(key, subkey_name) as subkey:
                                values = {}
                                for name in ("DisplayName", "DisplayVersion", "InstallLocation"):
                                    try:
                                        values[name] = winreg.QueryValueEx(subkey, name)[0]
                                    except OSError:
                                        pass
                                display_name = str(values.get("DisplayName", "")).lower()
                                if "cisco packet tracer" in display_name:
                                    return values.get("DisplayVersion")
                        except OSError:
                            continue
            except OSError:
                continue
        return None

    def detect_running(self, executable=None):
        if os.name != "nt":
            return False
        try:
            output = subprocess.check_output(
                ["tasklist", "/FI", "IMAGENAME eq PacketTracer.exe", "/FO", "CSV", "/NH"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            return "PacketTracer.exe" in output
        except (subprocess.SubprocessError, OSError):
            return False

    def project_inventory(self, limit=100):
        roots = []
        install_location = r"C:\Program Files\Cisco Packet Tracer 9.0.1\saves"
        if Path(install_location).is_dir():
            roots.append(Path(install_location))
        home = Path(os.path.expanduser("~"))
        for candidate in (home / "Documents", home / "Desktop", home / "Downloads"):
            if candidate.is_dir():
                roots.append(candidate)
        projects = []
        seen = set()
        for root in roots:
            try:
                for path in root.rglob("*.pkt"):
                    resolved = str(path.resolve())
                    if resolved not in seen:
                        seen.add(resolved)
                        projects.append({
                            "path": resolved,
                            "name": path.name,
                            "size": path.stat().st_size,
                            "modified": path.stat().st_mtime,
                        })
                    if len(projects) >= limit:
                        break
            except (OSError, PermissionError):
                continue
            if len(projects) >= limit:
                break
        projects.sort(key=lambda item: item["modified"], reverse=True)
        return projects

    def status(self):
        executable = self.find_executable()
        version = self.detect_installed_version()
        running = self.detect_running(executable)
        projects = self.project_inventory(limit=25)
        if executable is None:
            state = "PACKET_TRACER_NOT_INSTALLED"
        elif running:
            state = "PACKET_TRACER_RUNNING"
        else:
            state = "PACKET_TRACER_DETECTED"
        return {
            "integration": self.name,
            "connection_status": state,
            "available": executable is not None,
            "executable_found": executable is not None,
            "executable": executable,
            "installed_version": version,
            "running": running,
            "bundled_project_count": len(self.project_inventory(limit=500)),
            "project_files": projects,
            "pkt_launch_supported": executable is not None,
            "direct_pkt_parsing_supported": False,
            "direct_api_supported": False,
            "topology_import_supported": True,
            "structured_import_format": "FRIDAY topology JSON",
            "manual_observation_supported": True,
            "source": "Cisco Packet Tracer",
            "internal_graph": "NetworkX",
        }

    def launch(self, pkt_path=None):
        executable = self.find_executable()
        if executable is None:
            return {"launched": False, "error": "Cisco Packet Tracer executable was not found."}
        command = [executable]
        if pkt_path:
            path = Path(pkt_path).expanduser().resolve()
            if not path.is_file():
                return {"launched": False, "error": "The requested .pkt file was not found."}
            if path.suffix.lower() != ".pkt":
                return {"launched": False, "error": "Only .pkt files may be opened with this action."}
            command.append(str(path))
        try:
            process = subprocess.Popen(command)
        except OSError as error:
            return {"launched": False, "error": f"Packet Tracer could not be launched: {error}"}
        return {
            "launched": True,
            "pid": process.pid,
            "pkt_path": str(Path(pkt_path).expanduser().resolve()) if pkt_path else None,
        }

    def normalize(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Packet Tracer topology must be a JSON object.")
        devices = payload.get("devices")
        links = payload.get("links")
        if devices is None:
            devices = payload.get("nodes")
        if links is None:
            links = payload.get("connections") or payload.get("edges")
        if not isinstance(devices, list) or not isinstance(links, list):
            raise ValueError("Topology JSON requires devices/nodes and links/connections arrays.")
        if len(devices) > 5000:
            raise ValueError("Topology is too large; maximum 5000 devices is supported.")
        if len(links) > 10000:
            raise ValueError("Topology is too large; maximum 10000 links is supported.")

        normalized_devices = []
        ids = set()
        for item in devices:
            if not isinstance(item, dict):
                raise ValueError("Every device must be a JSON object.")
            device_id = str(item.get("device_id") or item.get("id") or "").strip()
            name = str(item.get("name") or device_id).strip()
            raw_type = str(
                item.get("device_type") or item.get("type") or "CUSTOM"
            ).strip().upper().replace(" ", "_").replace("-", "_")
            if raw_type not in SUPPORTED_DEVICE_TYPES:
                raise ValueError(f"Unsupported Packet Tracer device type: {raw_type}")
            if not device_id or len(device_id) > 80:
                raise ValueError("Each device requires a valid 1-80 character device_id.")
            if len(name) > 120 or device_id in ids:
                raise ValueError("Device names must be 1-120 characters and device IDs must be unique.")
            position = item.get("position") if isinstance(item.get("position"), dict) else {}
            properties = item.get("properties") if isinstance(item.get("properties"), dict) else {}
            properties = dict(properties)
            properties.update({
                "source": "CISCO_PACKET_TRACER",
                "packet_tracer_name": name,
                "packet_tracer_type": raw_type,
            })
            status = str(item.get("status", "HEALTHY")).strip().upper()
            if not status:
                status = "HEALTHY"
            if status not in {
                "HEALTHY", "DEGRADED", "FAILURE_SUSPECTED", "FAILURE_CONFIRMED",
                "RECOVERING", "RECOVERED", "RECOVERY_FAILED", "UNRESOLVED",
            }:
                raise ValueError(f"Unsupported device status: {status}")
            try:
                position_x = float(position.get("x", 0))
                position_y = float(position.get("y", 0))
            except (TypeError, ValueError):
                raise ValueError("Device position x and y values must be numeric.")
            normalized_devices.append({
                "device_id": device_id,
                "name": name,
                "device_type": raw_type,
                "ip_address": str(item["ip_address"]).strip() if item.get("ip_address") else None,
                "location": str(item["location"]).strip() if item.get("location") else None,
                "position_x": position_x,
                "position_y": position_y,
                "properties": properties,
                "status": status,
            })
            ids.add(device_id)

        normalized_links = []
        seen = set()
        for item in links:
            if not isinstance(item, dict):
                raise ValueError("Every link must be a JSON object.")
            source = str(item.get("source") or item.get("source_id") or "").strip()
            target = str(item.get("target") or item.get("target_id") or "").strip()
            if not source or not target or source == target:
                raise ValueError("Each link requires different source and target IDs.")
            if source not in ids or target not in ids:
                raise ValueError("Link endpoint IDs must match imported devices.")
            pair = tuple(sorted((source, target)))
            if pair in seen:
                raise ValueError("Duplicate links are not allowed.")
            seen.add(pair)
            weight = item.get("weight", 1)
            if isinstance(weight, bool) or not isinstance(weight, int) or not 1 <= weight <= 10000:
                raise ValueError("Link weight must be an integer from 1 to 10000.")
            connection_type = str(item.get("connection_type", "ETHERNET")).strip().upper()
            if connection_type not in SUPPORTED_CONNECTION_TYPES:
                raise ValueError(f"Unsupported connection type: {connection_type}")
            administrative_state = str(item.get("administrative_state", "UP")).strip().upper()
            if not administrative_state:
                administrative_state = "UP"
            if administrative_state not in {"UP", "DOWN", "SHUTDOWN"}:
                raise ValueError(f"Unsupported administrative state: {administrative_state}")
            status = str(item.get("status", "HEALTHY")).strip().upper()
            if not status:
                status = "HEALTHY"
            if status not in {
                "HEALTHY", "DEGRADED", "FAILURE_SUSPECTED", "FAILURE_CONFIRMED",
                "RECOVERING", "RECOVERED", "RECOVERY_FAILED", "UNRESOLVED",
            }:
                raise ValueError(f"Unsupported link status: {status}")
            latency = item.get("latency_ms")
            packet_loss = item.get("packet_loss")
            if latency is not None and (isinstance(latency, bool) or not isinstance(latency, (int, float)) or latency < 0):
                raise ValueError("Link latency_ms must be a non-negative number.")
            if packet_loss is not None and (isinstance(packet_loss, bool) or not isinstance(packet_loss, (int, float)) or not 0 <= packet_loss <= 100):
                raise ValueError("Link packet_loss must be between 0 and 100.")
            normalized_links.append({
                "source_id": source,
                "target_id": target,
                "weight": weight,
                "status": status,
                "connection_type": connection_type,
                "source_interface": str(item["source_interface"]).strip() if item.get("source_interface") else None,
                "target_interface": str(item["target_interface"]).strip() if item.get("target_interface") else None,
                "bandwidth": str(item["bandwidth"]).strip() if item.get("bandwidth") else None,
                "latency_ms": float(latency) if latency is not None else None,
                "packet_loss": float(packet_loss) if packet_loss is not None else None,
                "administrative_state": administrative_state,
            })
        return {"devices": normalized_devices, "links": normalized_links}
