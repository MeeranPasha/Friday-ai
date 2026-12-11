import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useAuth } from "../../auth/AuthContext";
import "../../styles/topology.css";

async function requestJson(url, options) {
  const response = await fetch(url, {
    credentials: "include",
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

const EMPTY_DEVICE = {
  device_id: "",
  name: "",
  device_type: "HOST",
  ip_address: "",
  location: "",
};

const DEVICE_LIBRARY = [
  { category: "Routers", items: [
    ["ROUTER", "Router"], ["CORE_ROUTER", "Core Router"], ["EDGE_ROUTER", "Edge Router"], ["WIRELESS_ROUTER", "Wireless Router"],
  ] },
  { category: "Switches", items: [
    ["SWITCH", "Layer 2 Switch"], ["L3_SWITCH", "Layer 3 Switch"], ["CORE_SWITCH", "Core Switch"], ["DISTRIBUTION_SWITCH", "Distribution Switch"], ["ACCESS_SWITCH", "Access Switch"], ["HUB", "Network Hub"], ["BRIDGE", "Bridge"], ["GATEWAY", "Gateway"],
  ] },
  { category: "Security", items: [
    ["FIREWALL", "Firewall"], ["NGFW", "Next-Gen Firewall"], ["IDS", "IDS"], ["IPS", "IPS"], ["VPN_GATEWAY", "VPN Gateway"], ["SECURITY_APPLIANCE", "Security Appliance"], ["LOAD_BALANCER", "Load Balancer"],
  ] },
  { category: "End Devices", items: [
    ["HOST", "Desktop PC"], ["LAPTOP", "Laptop"], ["WORKSTATION", "Workstation"], ["SERVER", "Server"], ["FILE_SERVER", "File Server"], ["WEB_SERVER", "Web Server"], ["DATABASE_SERVER", "Database Server"], ["APPLICATION_SERVER", "Application Server"], ["PRINTER", "Printer"], ["IP_PHONE", "IP Phone"], ["CAMERA", "Network Camera"], ["IOT_DEVICE", "IoT Device"],
  ] },
  { category: "Wireless", items: [
    ["ACCESS_POINT", "Wireless Access Point"], ["WIRELESS_CONTROLLER", "Wireless Controller"], ["SMARTPHONE", "Smartphone"], ["TABLET", "Tablet"], ["WIRELESS_LAPTOP", "Wireless Laptop"],
  ] },
  { category: "Infrastructure", items: [
    ["CLOUD", "Cloud"], ["INTERNET", "Internet"], ["ISP", "ISP"], ["MODEM", "Modem"], ["NAS", "NAS Storage"], ["DATACENTRE", "Data Centre"], ["VIRTUAL_MACHINE", "Virtual Machine"], ["CONTAINER_HOST", "Container Host"],
  ] },
  { category: "Custom", items: [["CUSTOM", "Custom Device"]] },
];

function DeviceGlyph({ type, size = 42 }) {
  const k = String(type).toUpperCase();
  if (["SERVER", "FILE_SERVER", "WEB_SERVER", "DATABASE_SERVER", "APPLICATION_SERVER", "VIRTUAL_MACHINE", "CONTAINER_HOST"].includes(k)) {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><rect x="9" y="4" width="30" height="40" rx="3" fill="#071421" stroke="#22e6ff"/><path d="M13 12h22M13 21h22M13 30h22" stroke="#22e6ff"/><circle cx="32" cy="16" r="1.5" fill="#22f09a"/><circle cx="32" cy="25" r="1.5" fill="#22f09a"/><circle cx="32" cy="34" r="1.5" fill="#22f09a"/></svg>;
  }
  if (["SWITCH","L3_SWITCH","CORE_SWITCH","DISTRIBUTION_SWITCH","ACCESS_SWITCH","HUB","BRIDGE"].includes(k)) {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><rect x="4" y="12" width="40" height="24" rx="3" fill="#071421" stroke="#22e6ff"/>{[10,16,22,28,34,40].map(x => <rect key={x} x={x} y="25" width="3" height="6" fill="#22f09a"/>)}</svg>;
  }
  if (k.includes("ROUTER") || k === "GATEWAY") {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="10" fill="#071421" stroke="#22e6ff"/><path d="M24 14V7M24 34v7M14 24H7M34 24h7M18 18l-5-5M30 18l5-5M18 30l-5 5M30 30l5 5" stroke="#22e6ff"/></svg>;
  }
  if (["FIREWALL","NGFW","IDS","IPS","SECURITY_APPLIANCE","VPN_GATEWAY"].includes(k)) {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><path d="M24 4l16 7v10c0 10-6.5 17.5-16 23-9.5-5.5-16-13-16-23V11z" fill="#071421" stroke="#22e6ff"/><path d="M12 19h24M12 27h24M24 9v34" stroke="#22f09a"/></svg>;
  }
  if (["ACCESS_POINT","WIRELESS_CONTROLLER","WIRELESS_ROUTER","WIRELESS_LAPTOP","SMARTPHONE","TABLET"].includes(k)) {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="38" r="3" fill="#22e6ff"/><path d="M17 32a10 10 0 0 1 14 0M12 27a17 17 0 0 1 24 0M7 22a24 24 0 0 1 34 0" fill="none" stroke="#22e6ff"/></svg>;
  }
  if (["CLOUD","INTERNET","ISP"].includes(k)) {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><path d="M12 36h26a8 8 0 0 0 0-16 13 13 0 0 0-25-4A10 10 0 0 0 12 36z" fill="#071421" stroke="#22e6ff"/></svg>;
  }
  if (k === "PRINTER") {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><rect x="10" y="17" width="28" height="18" rx="3" fill="#071421" stroke="#22e6ff"/><rect x="15" y="6" width="18" height="15" fill="#071421" stroke="#22e6ff"/><rect x="15" y="29" width="18" height="13" fill="#071421" stroke="#22e6ff"/><circle cx="32" cy="23" r="2" fill="#22f09a"/></svg>;
  }
  if (["LAPTOP","WIRELESS_LAPTOP"].includes(k)) {
    return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><rect x="10" y="9" width="28" height="23" rx="2" fill="#071421" stroke="#22e6ff"/><path d="M5 36h38l-4 5H9z" fill="#071421" stroke="#22e6ff"/></svg>;
  }
  return <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true"><rect x="8" y="7" width="32" height="25" rx="3" fill="#071421" stroke="#22e6ff"/><path d="M19 38h10M24 32v6" stroke="#22e6ff"/></svg>;
}

export default function TopologyWorkspace({ isAdmin }) {
  const { csrfToken, realtimeEventCount } = useAuth();
  const [topology, setTopology] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [deviceForm, setDeviceForm] = useState(EMPTY_DEVICE);
  const [editForm, setEditForm] = useState({ name: "", device_type: "HOST", ip_address: "", location: "", properties: {} });
  const [linkForm, setLinkForm] = useState({
    source: "", target: "", weight: "1", connection_type: "ETHERNET",
    source_interface: "Ethernet0/1", target_interface: "Ethernet0/1", bandwidth: "1 Gbps",
  });
  const [linkEditForm, setLinkEditForm] = useState({
    weight: "1", connection_type: "ETHERNET", source_interface: "", target_interface: "",
    bandwidth: "", latency_ms: "", packet_loss: "", administrative_state: "UP",
  });
  const [failureLinkId, setFailureLinkId] = useState("");
  const [incidents, setIncidents] = useState([]);
  const [activeIncidentId, setActiveIncidentId] = useState("");
  const [snapshots, setSnapshots] = useState([]);
  const [snapshotId, setSnapshotId] = useState("");
  const [graphNodes, setGraphNodes] = useState([]);
  const [graphEdges, setGraphEdges] = useState([]);
  const canvasRef = useRef(null);
  const [librarySearch, setLibrarySearch] = useState("");

  async function loadTopology() {
    const data = await requestJson("/api/topology");
    setTopology(data);
    return data;
  }

  async function loadIncidents() {
    const data = await requestJson("/api/incidents");
    setIncidents(data.incidents || []);
    const awaitingVerification = (data.incidents || []).find((incident) =>
      ["RECOVERING", "RECOVERY_FAILED"].includes(incident.status),
    );
    setActiveIncidentId(awaitingVerification ? String(awaitingVerification.id) : "");
  }

  async function loadSnapshots() {
    const data = await requestJson("/api/topology/snapshots");
    setSnapshots(data.snapshots || []);
  }

  useEffect(() => {
    let active = true;
    Promise.all([
      loadTopology(),
      loadIncidents(),
    ]).catch((loadError) => {
      if (active) setError(loadError.message);
    });
    return () => {
      active = false;
    };
  }, [realtimeEventCount]);

  useEffect(() => {
    if (!isAdmin) return;
    loadSnapshots().catch((loadError) => setError(loadError.message));
  }, [isAdmin]);

  const selectedDevice = selected?.type === "DEVICE"
    ? topology?.devices.find((device) => device.device_id === selected.id)
    : null;
  const selectedLink = selected?.type === "LINK"
    ? topology?.links.find((link) => link.id === selected.id)
    : null;
  const inventory = topology?.devices.reduce((counts, device) => {
    const type = device.device_type;
    if (type.includes("ROUTER")) counts.routers += 1;
    if (["SWITCH", "L3_SWITCH", "CORE_SWITCH", "DISTRIBUTION_SWITCH", "ACCESS_SWITCH"].includes(type)) counts.switches += 1;
    if (["HOST", "LAPTOP", "WORKSTATION", "WIRELESS_LAPTOP"].includes(type)) counts.hosts += 1;
    if (["SERVER", "FILE_SERVER", "WEB_SERVER", "DATABASE_SERVER", "APPLICATION_SERVER"].includes(type)) counts.servers += 1;
    return counts;
  }, { routers: 0, switches: 0, hosts: 0, servers: 0 });

  useEffect(() => {
    if (!selectedDevice) return;
    setEditForm({
      name: selectedDevice.name,
      device_type: selectedDevice.device_type,
      ip_address: selectedDevice.ip_address || "",
      location: selectedDevice.location || "",
      properties: selectedDevice.properties || {},
    });
  }, [selectedDevice?.id, selectedDevice?.name, selectedDevice?.device_type, selectedDevice?.ip_address, selectedDevice?.location, selectedDevice?.properties]);

  useEffect(() => {
    if (!selectedLink) return;
    setLinkEditForm({
      weight: String(selectedLink.weight),
      connection_type: selectedLink.connection_type || "ETHERNET",
      source_interface: selectedLink.source_interface || "",
      target_interface: selectedLink.target_interface || "",
      bandwidth: selectedLink.bandwidth || "",
      latency_ms: selectedLink.latency_ms === null || selectedLink.latency_ms === undefined ? "" : String(selectedLink.latency_ms),
      packet_loss: selectedLink.packet_loss === null || selectedLink.packet_loss === undefined ? "" : String(selectedLink.packet_loss),
      administrative_state: selectedLink.administrative_state || "UP",
    });
  }, [selectedLink?.id]);

  const nodes = useMemo(() => (topology?.devices || []).map((device, index) => ({
    id: device.device_id,
    position: {
      x: device.position?.x ?? (50 + ((index % 4) * 190)),
      y: device.position?.y ?? (70 + (Math.floor(index / 4) * 160)),
    },
    data: {
      label: (
        <div className="topology-node-label">
          <DeviceGlyph type={device.device_type} size={34} />
          <strong>{device.name}</strong>
          <span>{device.device_type.replace("_", " ")}</span>
          <small>{device.status}</small>
        </div>
      ),
    },
    className: `topology-node topology-node-${device.status.toLowerCase()}`,
    draggable: isAdmin,
  })), [topology, isAdmin]);

  const edges = useMemo(() => (topology?.links || []).map((link) => ({
    id: String(link.id),
    source: link.source,
    target: link.target,
    label: `w ${link.weight}`,
    type: "straight",
    interactionWidth: 24,
    style: { strokeWidth: 2, cursor: "pointer" },
    animated: link.status === "RECOVERING",
    markerEnd: { type: MarkerType.ArrowClosed },
    className: `topology-edge topology-edge-${link.status.toLowerCase()}`,
  })), [topology]);

  useEffect(() => {
    setGraphNodes(nodes);
  }, [nodes]);

  useEffect(() => {
    setGraphEdges(edges);
  }, [edges]);

  function clearMessages() {
    setError("");
    setNotice("");
  }

  async function createDevice(event) {
    event.preventDefault();
    clearMessages();
    setBusy(true);
    try {
      await requestJson("/api/topology/devices", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify(deviceForm),
      });
      setDeviceForm(EMPTY_DEVICE);
      setNotice(`Device ${deviceForm.device_id} created.`);
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function updateDevice(event) {
    event.preventDefault();
    if (!selectedDevice) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson(`/api/topology/devices/${selectedDevice.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify(editForm),
      });
      setNotice(`Device ${selectedDevice.device_id} updated.`);
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteSelectedDevice() {
    if (!selectedDevice || !window.confirm(`Delete ${selectedDevice.name} and its attached links?`)) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson(`/api/topology/devices/${selectedDevice.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Device ${selectedDevice.device_id} deleted.`);
      setSelected(null);
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function createLink(event) {
    event.preventDefault();
    clearMessages();
    setBusy(true);
    try {
      await requestJson("/api/topology/links", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ ...linkForm, weight: Number(linkForm.weight) }),
      });
      setNotice(`Link ${linkForm.source} — ${linkForm.target} created.`);
      setLinkForm((current) => ({ ...current, target: "" }));
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function deleteSelectedLink() {
    if (!selectedLink || !window.confirm(`Remove link ${selectedLink.source} — ${selectedLink.target}?`)) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson(`/api/topology/links/${selectedLink.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Link ${selectedLink.source} — ${selectedLink.target} removed.`);
      setSelected(null);
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function restoreSelectedLink() {
    if (!selectedLink) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson(`/api/topology/links/${selectedLink.id}/restore`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Link ${selectedLink.source} — ${selectedLink.target} restored in simulation.`);
      await loadTopology();
      await loadIncidents();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function updateSelectedLink(event) {
    event.preventDefault();
    if (!selectedLink) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson(`/api/topology/links/${selectedLink.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({
          weight: Number(linkEditForm.weight),
          connection_type: linkEditForm.connection_type,
          source_interface: linkEditForm.source_interface,
          target_interface: linkEditForm.target_interface,
          bandwidth: linkEditForm.bandwidth,
          latency_ms: linkEditForm.latency_ms === "" ? null : Number(linkEditForm.latency_ms),
          packet_loss: linkEditForm.packet_loss === "" ? null : Number(linkEditForm.packet_loss),
          administrative_state: linkEditForm.administrative_state,
        }),
      });
      setNotice("Link properties updated.");
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function saveSnapshot() {
    clearMessages();
    setBusy(true);
    try {
      const data = await requestJson("/api/topology/snapshots", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ name: `FRIDAY Snapshot ${new Date().toLocaleString()}` }),
      });
      setNotice(`Snapshot saved: ${data.snapshot.name}`);
      await loadSnapshots();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function loadSnapshot() {
    if (!snapshotId || !window.confirm("Replace the current topology with this saved snapshot?")) return;
    clearMessages();
    setBusy(true);
    try {
      const result = await requestJson(`/api/topology/snapshots/${snapshotId}/load`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Loaded ${result.snapshot.name}: ${result.device_count} devices, ${result.link_count} links.`);
      setSelected(null);
      await loadTopology();
      await loadIncidents();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function simulateLinkFailure() {
    const link = topology?.links.find((item) => String(item.id) === failureLinkId);
    if (!link) {
      setError("Select an existing link to simulate a failure.");
      return;
    }
    clearMessages();
    setBusy(true);
    try {
      const data = await requestJson("/api/simulation/failure", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ component_type: "LINK", link_id: link.id }),
      });
      setActiveIncidentId(String(data.incident.id));
      setNotice(data.duplicate_suppressed
        ? `Incident ${data.incident.id} is already active for this link.`
        : `Simulated failure detected; incident ${data.incident.id} recorded.`);
      await loadTopology();
      await loadIncidents();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function verifyRecovery() {
    if (!activeIncidentId) {
      setError("Select an incident awaiting recovery verification.");
      return;
    }
    clearMessages();
    setBusy(true);
    try {
      const data = await requestJson(`/api/incidents/${activeIncidentId}/verify`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Recovery verification: ${data.incident.status}.`);
      await loadTopology();
      await loadIncidents();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function resetTopology() {
    if (!window.confirm("Reset the entire topology? This removes all devices and links while preserving saved snapshots.")) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson("/api/topology/reset", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setSelected(null);
      setNotice("Topology reset. The canvas is empty.");
      await loadTopology();
      await loadSnapshots();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  function onLibraryDragStart(event, deviceType, label) {
    event.dataTransfer.setData("application/friday-device", JSON.stringify({ deviceType, label }));
    event.dataTransfer.effectAllowed = "move";
  }

  async function onCanvasDrop(event) {
    event.preventDefault();
    if (!isAdmin) return;
    const raw = event.dataTransfer.getData("application/friday-device");
    if (!raw) return;
    const item = JSON.parse(raw);
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return;
    const existingIds = new Set((topology?.devices || []).map((device) => device.device_id));
    let sequence = existingIds.size + 1;
    let deviceId = `${item.deviceType.toLowerCase()}-${sequence}`;
    while (existingIds.has(deviceId)) deviceId = `${item.deviceType.toLowerCase()}-${++sequence}`;
    clearMessages();
    setBusy(true);
    try {
      await requestJson("/api/topology/devices", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({
          device_id: deviceId,
          name: `${item.label} ${sequence}`,
          device_type: item.deviceType,
          position: { x: event.clientX - rect.left, y: event.clientY - rect.top },
          properties: {},
        }),
      });
      await loadTopology();
      setNotice(`${item.label} added to the topology.`);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  async function onNodeDragStop(_, node) {
    const device = topology?.devices.find((item) => item.device_id === node.id);
    if (!device || !isAdmin) return;
    try {
      await requestJson(`/api/topology/devices/${device.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ position: node.position }),
      });
      setTopology((current) => current ? {
        ...current,
        devices: current.devices.map((item) => item.device_id === node.id
          ? { ...item, position: node.position }
          : item),
      } : current);
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  async function onConnect(connection) {
    if (!isAdmin || !connection.source || !connection.target) return;
    clearMessages();
    setBusy(true);
    try {
      await requestJson("/api/topology/links", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({
          source: connection.source,
          target: connection.target,
          weight: 1,
          connection_type: "ETHERNET",
          source_interface: "Ethernet0/1",
          target_interface: "Ethernet0/1",
          bandwidth: "1 Gbps",
          administrative_state: "UP",
        }),
      });
      setNotice(`Ethernet link created: ${connection.source} — ${connection.target}`);
      await loadTopology();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="topology-workspace">
      <header className="topology-toolbar">
        <div>
          <p className="dashboard-kicker">FRIDAY AI / NETWORK DESIGNER</p>
          <h2>Topology Builder</h2>
          <p className="topology-simulation-help">
            Monitoring detects repeated failures and verifies available alternate routes automatically.
            Edit devices and links in the properties panel; all failure and recovery actions are simulations.
          </p>
        </div>
        <div className="topology-toolbar-actions">
          {isAdmin && (
            <>
              <label className="visually-hidden" htmlFor="failure-link">Link to fail</label>
              <select id="failure-link" value={failureLinkId} onChange={(event) => setFailureLinkId(event.target.value)}>
                <option value="">Select link</option>
                {topology?.links.map((link) => (
                  <option key={link.id} value={link.id}>{link.source} — {link.target}</option>
                ))}
              </select>
              <button type="button" onClick={simulateLinkFailure} disabled={busy}>Inject simulated failure</button>
              <button type="button" onClick={verifyRecovery} disabled={busy || !activeIncidentId}>Verify recovery</button>
              <button type="button" onClick={saveSnapshot} disabled={busy}>Save snapshot</button>
              <button type="button" className="danger-button" onClick={resetTopology} disabled={busy}>Clear topology</button>
            </>
          )}
          <span className="simulation-indicator">SIMULATION ONLY</span>
        </div>
      </header>

      {error && <div className="topology-message topology-error" role="alert">{error}</div>}
      {notice && <div className="topology-message" role="status">{notice}</div>}

      <div className="topology-layout">
        {isAdmin && (
          <aside className="topology-library" aria-label="Device library">
            <h3>Device Library</h3>
            <label className="visually-hidden" htmlFor="device-library-search">Search devices</label>
            <input id="device-library-search" type="search" placeholder="Search devices" value={librarySearch} onChange={(event) => setLibrarySearch(event.target.value)} />
            {DEVICE_LIBRARY.map((group) => {
              const visibleItems = group.items.filter(([, label]) => label.toLowerCase().includes(librarySearch.toLowerCase()));
              if (!visibleItems.length) return null;
              return (
              <details key={group.category} open={group.category === "Routers" || group.category === "Switches"}>
                <summary>{group.category}</summary>
                <div className="topology-library-grid">
                  {visibleItems.map(([type, label]) => (
                    <button
                      type="button"
                      key={type}
                      draggable
                      onDragStart={(event) => onLibraryDragStart(event, type, label)}
                      onClick={async () => {
                        clearMessages();
                        setBusy(true);
                        try {
                          const existingIds = new Set((topology?.devices || []).map((device) => device.device_id));
                          let count = (topology?.devices || []).length + 1;
                          let deviceId = `${type.toLowerCase()}-${count}`;
                          while (existingIds.has(deviceId)) deviceId = `${type.toLowerCase()}-${++count}`;
                          await requestJson("/api/topology/devices", {
                            method: "POST",
                            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
                            body: JSON.stringify({
                              device_id: deviceId,
                              name: `${label} ${count}`,
                              device_type: type,
                              position: { x: 100 + ((count % 5) * 150), y: 90 + ((count % 3) * 130) },
                              properties: {},
                            }),
                          });
                          await loadTopology();
                          setNotice(`${label} added.`);
                        } catch (requestError) {
                          setError(requestError.message);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <DeviceGlyph type={type} size={38} />
                      <span>{label}</span>
                    </button>
                  ))}
                </div>
              </details>
              );
            })}
          </aside>
        )}
        <article
          ref={canvasRef}
          className="topology-canvas-panel"
          aria-label="Interactive network graph"
          onDragOver={(event) => event.preventDefault()}
          onDrop={onCanvasDrop}
        >
          {topology === null ? (
            <div className="topology-loading" role="status">Loading topology state…</div>
          ) : topology.devices.length === 0 ? (
            <div className="topology-empty-state">
              <div className="topology-empty-icon"><DeviceGlyph type="ROUTER" size={72} /></div>
              <strong>No network topology created yet. Add devices and connections to begin.</strong>
              <span>Start building your network by dragging devices from the device library.</span>
            </div>
          ) : (
            <ReactFlow
              nodes={graphNodes}
              edges={graphEdges}
              fitView
              nodesConnectable={isAdmin}
              elementsSelectable
              onNodesChange={(changes) => setGraphNodes((current) => (Array.isArray(changes) ? changes : []).reduce((nodes, change) => {
                if (change.type === "remove") return nodes.filter((node) => node.id !== change.id);
                if (change.type === "position" && change.position) return nodes.map((node) => node.id === change.id ? { ...node, position: change.position } : node);
                if (change.type === "select") return nodes.map((node) => node.id === change.id ? { ...node, selected: change.selected } : node);
                return nodes;
              }, current))}
              onEdgesChange={(changes) => setGraphEdges((current) => (Array.isArray(changes) ? changes : []).reduce((edges, change) => {
                if (change.type === "remove") return edges.filter((edge) => edge.id !== change.id);
                if (change.type === "select") return edges.map((edge) => edge.id === change.id ? { ...edge, selected: change.selected } : edge);
                return edges;
              }, current))}
              onNodeDragStop={onNodeDragStop}
              onConnect={onConnect}
              onNodeClick={(_, node) => setSelected({ type: "DEVICE", id: node.id })}
              onEdgeClick={(_, edge) => setSelected({ type: "LINK", id: Number(edge.id) })}
            >
              <Background gap={24} size={1} />
              <Controls showInteractive={false} />
              <MiniMap pannable zoomable />
            </ReactFlow>
          )}
        </article>

        <aside className="topology-control-panel" aria-label="Topology controls">
          {selectedDevice ? (
            <section className="topology-control-section">
              <h3>Device details</h3>
              <p className="topology-detail-meta">{selectedDevice.device_id} · {selectedDevice.status}</p>
              {isAdmin ? (
                <form className="topology-form" onSubmit={updateDevice}>
                  <label htmlFor="edit-device-name">Name</label>
                  <input id="edit-device-name" value={editForm.name} onChange={(event) => setEditForm({ ...editForm, name: event.target.value })} required />
                  <label htmlFor="edit-device-type">Type</label>
                  <select id="edit-device-type" value={editForm.device_type} onChange={(event) => setEditForm({ ...editForm, device_type: event.target.value })}>
                    {DEVICE_LIBRARY.flatMap((group) => group.items).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
                  </select>
                  <label htmlFor="edit-device-ip">IP address</label>
                  <input id="edit-device-ip" value={editForm.ip_address} onChange={(event) => setEditForm({ ...editForm, ip_address: event.target.value })} />
                  <label htmlFor="edit-device-location">Location</label>
                  <input id="edit-device-location" value={editForm.location} onChange={(event) => setEditForm({ ...editForm, location: event.target.value })} />
                  <label htmlFor="edit-device-vendor">Vendor</label>
                  <input id="edit-device-vendor" value={editForm.properties.vendor || ""} onChange={(event) => setEditForm({ ...editForm, properties: { ...editForm.properties, vendor: event.target.value } })} />
                  <label htmlFor="edit-device-model">Model</label>
                  <input id="edit-device-model" value={editForm.properties.model || ""} onChange={(event) => setEditForm({ ...editForm, properties: { ...editForm.properties, model: event.target.value } })} />
                  <label htmlFor="edit-device-subnet">Subnet mask</label>
                  <input id="edit-device-subnet" value={editForm.properties.subnet_mask || ""} onChange={(event) => setEditForm({ ...editForm, properties: { ...editForm.properties, subnet_mask: event.target.value } })} />
                  <label htmlFor="edit-device-gateway">Default gateway</label>
                  <input id="edit-device-gateway" value={editForm.properties.gateway || ""} onChange={(event) => setEditForm({ ...editForm, properties: { ...editForm.properties, gateway: event.target.value } })} />
                  <label htmlFor="edit-device-mac">MAC address</label>
                  <input id="edit-device-mac" value={editForm.properties.mac_address || ""} onChange={(event) => setEditForm({ ...editForm, properties: { ...editForm.properties, mac_address: event.target.value } })} />
                  <label htmlFor="edit-device-vlan">VLAN ID</label>
                  <input id="edit-device-vlan" value={editForm.properties.vlan_id || ""} onChange={(event) => setEditForm({ ...editForm, properties: { ...editForm.properties, vlan_id: event.target.value } })} />
                  <button type="submit" disabled={busy}>Save device</button>
                  <button type="button" className="danger-button" onClick={deleteSelectedDevice} disabled={busy}>Delete device</button>
                </form>
              ) : (
                <DeviceDetails device={selectedDevice} />
              )}
              <button type="button" className="secondary-button" onClick={() => setSelected(null)}>Clear selection</button>
            </section>
          ) : selectedLink ? (
            <section className="topology-control-section">
              <h3>Link details</h3>
              <DeviceDetails device={{
                name: `${selectedLink.source} — ${selectedLink.target}`,
                device_type: "LINK",
                status: selectedLink.status,
                ip_address: `Weight ${selectedLink.weight}`,
              }} />
              {isAdmin && (
                <form className="topology-form" onSubmit={updateSelectedLink}>
                  <label htmlFor="edit-link-weight">Route weight</label>
                  <input id="edit-link-weight" type="number" min="1" max="10000" value={linkEditForm.weight} onChange={(event) => setLinkEditForm({ ...linkEditForm, weight: event.target.value })} required />
                  <label htmlFor="edit-link-type">Connection type</label>
                  <select id="edit-link-type" value={linkEditForm.connection_type} onChange={(event) => setLinkEditForm({ ...linkEditForm, connection_type: event.target.value })}>
                    <option value="ETHERNET">Ethernet</option><option value="GIGABIT_ETHERNET">Gigabit Ethernet</option><option value="FIBER">Fiber optic</option><option value="SERIAL">Serial</option><option value="WIRELESS">Wireless</option><option value="CONSOLE">Console</option>
                  </select>
                  <label htmlFor="edit-link-source-interface">Source interface</label>
                  <input id="edit-link-source-interface" value={linkEditForm.source_interface} onChange={(event) => setLinkEditForm({ ...linkEditForm, source_interface: event.target.value })} />
                  <label htmlFor="edit-link-target-interface">Target interface</label>
                  <input id="edit-link-target-interface" value={linkEditForm.target_interface} onChange={(event) => setLinkEditForm({ ...linkEditForm, target_interface: event.target.value })} />
                  <label htmlFor="edit-link-bandwidth">Bandwidth</label>
                  <input id="edit-link-bandwidth" value={linkEditForm.bandwidth} onChange={(event) => setLinkEditForm({ ...linkEditForm, bandwidth: event.target.value })} />
                  <label htmlFor="edit-link-latency">Latency (ms)</label>
                  <input id="edit-link-latency" type="number" min="0" step="0.1" value={linkEditForm.latency_ms} onChange={(event) => setLinkEditForm({ ...linkEditForm, latency_ms: event.target.value })} />
                  <label htmlFor="edit-link-loss">Packet loss (%)</label>
                  <input id="edit-link-loss" type="number" min="0" max="100" step="0.1" value={linkEditForm.packet_loss} onChange={(event) => setLinkEditForm({ ...linkEditForm, packet_loss: event.target.value })} />
                  <label htmlFor="edit-link-state">Administrative state</label>
                  <select id="edit-link-state" value={linkEditForm.administrative_state} onChange={(event) => setLinkEditForm({ ...linkEditForm, administrative_state: event.target.value })}>
                    <option value="UP">Up</option><option value="DOWN">Down</option><option value="SHUTDOWN">Shutdown</option>
                  </select>
                  <button type="submit" disabled={busy}>Save link</button>
                  {selectedLink.status === "FAILURE_CONFIRMED" && (
                    <button type="button" onClick={restoreSelectedLink} disabled={busy}>Restore simulated link</button>
                  )}
                  <button type="button" className="danger-button" onClick={deleteSelectedLink} disabled={busy}>Remove link</button>
                </form>
              )}
              <button type="button" className="secondary-button" onClick={() => setSelected(null)}>Clear selection</button>
            </section>
          ) : (
            <section className="topology-control-section">
              <h3>Topology controls</h3>
              <p className="topology-help">Select a device or link in the graph to view its details.</p>
            </section>
          )}

          {isAdmin && (
            <>
              <section className="topology-control-section">
                <h3>Add device</h3>
                <form className="topology-form" onSubmit={createDevice}>
                  <label htmlFor="device-id">Device ID</label>
                  <input id="device-id" value={deviceForm.device_id} onChange={(event) => setDeviceForm({ ...deviceForm, device_id: event.target.value })} required maxLength={80} />
                  <label htmlFor="device-name">Name</label>
                  <input id="device-name" value={deviceForm.name} onChange={(event) => setDeviceForm({ ...deviceForm, name: event.target.value })} required maxLength={120} />
                  <label htmlFor="device-type">Type</label>
                  <select id="device-type" value={deviceForm.device_type} onChange={(event) => setDeviceForm({ ...deviceForm, device_type: event.target.value })}>
                    {DEVICE_LIBRARY.flatMap((group) => group.items).map(([type, label]) => <option key={type} value={type}>{label}</option>)}
                  </select>
                  <label htmlFor="device-ip">IP address</label>
                  <input id="device-ip" value={deviceForm.ip_address} onChange={(event) => setDeviceForm({ ...deviceForm, ip_address: event.target.value })} maxLength={64} />
                  <label htmlFor="device-location">Location</label>
                  <input id="device-location" value={deviceForm.location} onChange={(event) => setDeviceForm({ ...deviceForm, location: event.target.value })} maxLength={120} />
                  <button type="submit" disabled={busy}>Create device</button>
                </form>
              </section>

              <section className="topology-control-section">
                <h3>Create link</h3>
                <form className="topology-form" onSubmit={createLink}>
                  <label htmlFor="link-source">Source device</label>
                  <select id="link-source" value={linkForm.source} onChange={(event) => setLinkForm({ ...linkForm, source: event.target.value })} required>
                    <option value="">Choose source</option>
                    {topology?.devices.map((device) => <option key={device.device_id} value={device.device_id}>{device.name}</option>)}
                  </select>
                  <label htmlFor="link-target">Target device</label>
                  <select id="link-target" value={linkForm.target} onChange={(event) => setLinkForm({ ...linkForm, target: event.target.value })} required>
                    <option value="">Choose target</option>
                    {topology?.devices.filter((device) => device.device_id !== linkForm.source).map((device) => <option key={device.device_id} value={device.device_id}>{device.name}</option>)}
                  </select>
                  <label htmlFor="link-weight">Route weight</label>
                  <input id="link-weight" type="number" min="1" max="10000" value={linkForm.weight} onChange={(event) => setLinkForm({ ...linkForm, weight: event.target.value })} required />
                  <label htmlFor="link-type">Connection type</label>
                  <select id="link-type" value={linkForm.connection_type} onChange={(event) => setLinkForm({ ...linkForm, connection_type: event.target.value })}>
                    <option value="ETHERNET">Ethernet</option><option value="GIGABIT_ETHERNET">Gigabit Ethernet</option><option value="FIBER">Fiber optic</option><option value="SERIAL">Serial</option><option value="WIRELESS">Wireless</option><option value="CONSOLE">Console</option>
                  </select>
                  <label htmlFor="link-source-interface">Source interface</label>
                  <input id="link-source-interface" value={linkForm.source_interface} onChange={(event) => setLinkForm({ ...linkForm, source_interface: event.target.value })} />
                  <label htmlFor="link-target-interface">Target interface</label>
                  <input id="link-target-interface" value={linkForm.target_interface} onChange={(event) => setLinkForm({ ...linkForm, target_interface: event.target.value })} />
                  <label htmlFor="link-bandwidth">Bandwidth</label>
                  <input id="link-bandwidth" value={linkForm.bandwidth} onChange={(event) => setLinkForm({ ...linkForm, bandwidth: event.target.value })} />
                  <button type="submit" disabled={busy || !topology?.devices?.length}>Create link</button>
                </form>
              </section>

              <section className="topology-control-section">
                <h3>Saved topology</h3>
                <label htmlFor="topology-snapshot">Load snapshot</label>
                <select id="topology-snapshot" value={snapshotId} onChange={(event) => setSnapshotId(event.target.value)}>
                  <option value="">Choose snapshot</option>
                  {snapshots.map((snapshot) => <option key={snapshot.id} value={snapshot.id}>{snapshot.name} · {new Date(snapshot.created_at).toLocaleString()}</option>)}
                </select>
                <button type="button" onClick={loadSnapshot} disabled={busy || !snapshotId}>Load snapshot…</button>
              </section>
            </>
          )}
        </aside>
      </div>

      {topology && (
        <div className="topology-routes">
          <span>Primary route: {topology.primary_route?.join(" → ") || "Unavailable"}</span>
          <span>Active route: {topology.active_route?.join(" → ") || "Unavailable"}</span>
          <span>Available routes: {topology.available_routes?.length ?? "—"}</span>
        </div>
      )}
      <div className="topology-statusbar" role="status">
        <span>{topology?.devices?.length ?? "—"} Devices</span>
        <span>{topology?.links?.length ?? "—"} Connections</span>
        <span>Routers: {inventory?.routers ?? "—"}</span>
        <span>Switches: {inventory?.switches ?? "—"}</span>
        <span>Hosts: {inventory?.hosts ?? "—"}</span>
        <span>Servers: {inventory?.servers ?? "—"}</span>
        <span>Selected: {selectedDevice?.name || (selectedLink ? `${selectedLink.source} — ${selectedLink.target}` : "None")}</span>
        <span>Network: {topology === null ? "UNAVAILABLE" : topology.devices.length ? "CONFIGURED" : "EMPTY"}</span>
        <span>Mode: NetworkX simulation</span>
        <span>{busy ? "Working…" : "No unsaved changes"}</span>
      </div>
    </section>
  );
}

function DeviceDetails({ device }) {
  return (
    <dl className="topology-details">
      <div><dt>Name</dt><dd>{device.name}</dd></div>
      <div><dt>Type</dt><dd>{device.device_type.replace("_", " ")}</dd></div>
      <div><dt>Status</dt><dd>{device.status}</dd></div>
      {device.ip_address && <div><dt>IP / Weight</dt><dd>{device.ip_address}</dd></div>}
      {device.location && <div><dt>Location</dt><dd>{device.location}</dd></div>}
    </dl>
  );
}
