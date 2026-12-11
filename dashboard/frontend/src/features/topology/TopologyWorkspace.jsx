import { useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "../../styles/topology.css";
import { useAuth } from "../../auth/AuthContext";

async function requestJson(url, options) {
  const response = await fetch(url, { credentials: "include", ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

function CiscoIcon() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden="true">
      <circle cx="24" cy="24" r="20" fill="none" stroke="currentColor" strokeWidth="2" />
      <path d="M10 24h28M24 10v28" stroke="currentColor" strokeWidth="2" />
      <circle cx="24" cy="24" r="5" fill="currentColor" />
    </svg>
  );
}

export default function TopologyWorkspace({ isAdmin }) {
  const { csrfToken } = useAuth();
  const [topology, setTopology] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [fileName, setFileName] = useState("");
  const [packetTracer, setPacketTracer] = useState(null);
  const fileRef = useRef(null);

  async function loadTopology() {
    const data = await requestJson("/api/topology");
    setTopology(data);
    return data;
  }

  useEffect(() => {
    loadTopology().catch((loadError) => setError(loadError.message));
    refreshPacketTracer();
  }, []);

  async function refreshPacketTracer() {
    try {
      const data = await requestJson("/api/integrations/packet-tracer/status");
      setPacketTracer(data.packet_tracer);
    } catch (statusError) {
      setError(statusError.message);
    }
  }

  async function connectPacketTracer() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await refreshPacketTracer();
      setNotice("Cisco Packet Tracer connection status refreshed.");
    } finally {
      setBusy(false);
    }
  }

  const nodes = useMemo(() => (topology?.devices || []).map((device, index) => ({
    id: device.device_id,
    position: {
      x: device.position?.x ?? (120 + ((index % 4) * 210)),
      y: device.position?.y ?? (100 + (Math.floor(index / 4) * 180)),
    },
    data: {
      label: (
        <div className="cisco-topology-node">
          <strong>{device.name}</strong>
          <span>{device.device_type.replaceAll("_", " ")}</span>
          <small>{device.status}</small>
        </div>
      ),
    },
    className: `topology-node topology-node-${device.status.toLowerCase()}`,
  })), [topology]);

  const edges = useMemo(() => (topology?.links || []).map((link) => ({
    id: String(link.id),
    source: link.source,
    target: link.target,
    label: link.source_interface && link.target_interface
      ? `${link.source_interface} — ${link.target_interface}`
      : `Weight ${link.weight}`,
    type: "straight",
    markerEnd: { type: MarkerType.ArrowClosed },
    style: {
      strokeWidth: link.status === "HEALTHY" ? 2 : 3,
      stroke: link.status === "HEALTHY" ? "#00D4FF" : "#FF5268",
    },
    animated: link.status === "RECOVERING",
  })), [topology]);

  async function openPacketTracer() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await requestJson("/api/integrations/packet_tracer/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify({ pkt_path: null }),
      });
      setNotice("Cisco Packet Tracer launch requested.");
      await refreshPacketTracer();
    } catch (launchError) {
      setError(launchError.message);
    } finally {
      setBusy(false);
    }
  }

  async function importFile(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    setFileName(file.name);
    try {
      const lowerName = file.name.toLowerCase();

      if (lowerName.endsWith(".pkt")) {
        const form = new FormData();
        form.append("file", file);
        const result = await requestJson("/api/integrations/packet-tracer/upload", {
          method: "POST",
          headers: { "X-CSRF-Token": csrfToken },
          body: form,
        });
        setNotice(result.message);
        await refreshPacketTracer();
      } else if (lowerName.endsWith(".json")) {
        const payload = JSON.parse(await file.text());
        const result = await requestJson("/api/integrations/packet-tracer/import", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
          body: JSON.stringify(payload),
        });
        setNotice(`Imported ${result.topology.device_count} devices and ${result.topology.link_count} connections.`);
        await loadTopology();
        await refreshPacketTracer();
      } else {
        throw new Error("Choose a Cisco .pkt file or a structured .json topology export.");
      }
    } catch (importError) {
      setError(importError.message);
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function clearTopology() {
    if (!window.confirm("Clear the imported FRIDAY topology? This removes devices and links only.")) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await requestJson("/api/topology/reset", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice("Topology cleared.");
      await loadTopology();
    } catch (clearError) {
      setError(clearError.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="topology-workspace cisco-topology-workspace">
      <header className="topology-toolbar cisco-topology-toolbar">
        <div>
          <p className="dashboard-kicker">CISCO PACKET TRACER / NETWORK TOPOLOGY</p>
          <h2>Network Topology</h2>
          <p>Build networks in Cisco Packet Tracer, then open or import the topology here.</p>
        </div>
        {isAdmin && (
          <div className="topology-toolbar-actions cisco-topology-actions">
            <button type="button" onClick={connectPacketTracer} disabled={busy}>
              Connect to Packet Tracer
            </button>
            <button type="button" onClick={openPacketTracer} disabled={busy}>
              Open Cisco Packet Tracer
            </button>
            <label className="cisco-import-button" htmlFor="cisco-file-import">
              Import Cisco file
            </label>
            <input
              ref={fileRef}
              id="cisco-file-import"
              className="visually-hidden"
              type="file"
              accept=".pkt,.json,application/json"
              onChange={importFile}
              disabled={busy}
            />
            {topology?.devices?.length > 0 && (
              <button type="button" className="danger-button" onClick={clearTopology} disabled={busy}>
                Clear topology
              </button>
            )}
          </div>
        )}
      </header>

      {packetTracer && (
        <div className="cisco-connection-panel" role="status">
          <span><b>Status</b>{packetTracer.integration_status}</span>
          <span><b>Version</b>{packetTracer.installed_version || "Unknown"}</span>
          <span><b>Executable</b>{packetTracer.executable || "Not detected"}</span>
          <span><b>Running</b>{packetTracer.running ? "YES" : "NO"}</span>
          <span><b>Topology</b>{packetTracer.topology_loaded ? "LOADED" : packetTracer.connection?.topology_format || "NOT LOADED"}</span>
          <span><b>Devices / Links</b>{packetTracer.connection?.device_count ?? 0} / {packetTracer.connection?.link_count ?? 0}</span>
        </div>
      )}

      {error && <div className="topology-message topology-error" role="alert">{error}</div>}
      {notice && <div className="topology-message" role="status">{notice}</div>}
      {fileName && <div className="topology-file-name">Selected file: {fileName}</div>}

      <article className="topology-canvas-panel cisco-topology-canvas" aria-label="Cisco network topology">
        {topology === null ? (
          <div className="topology-loading" role="status">Loading topology state…</div>
        ) : topology.devices.length === 0 ? (
          <div className="topology-empty-state cisco-empty-state">
            <div className="topology-empty-icon"><CiscoIcon /></div>
            <strong>No network topology imported</strong>
            <span>Open Cisco Packet Tracer to build the network or import a saved Cisco file.</span>
            {isAdmin && (
              <div className="cisco-empty-actions">
                <button type="button" onClick={openPacketTracer} disabled={busy}>
                  Open Cisco Packet Tracer
                </button>
                <label htmlFor="cisco-file-import">Import Cisco file</label>
              </div>
            )}
          </div>
        ) : (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            fitView
            nodesDraggable={false}
            nodesConnectable={false}
            elementsSelectable
          >
            <Background gap={24} size={1} />
            <Controls showInteractive={false} />
            <MiniMap pannable zoomable />
          </ReactFlow>
        )}
      </article>

      <div className="topology-statusbar" role="status">
        <span>{topology?.devices?.length ?? "—"} Devices</span>
        <span>{topology?.links?.length ?? "—"} Connections</span>
        <span>Topology source: {topology?.mode === "PACKET_TRACER" ? "Cisco Packet Tracer" : "NetworkX"}</span>
        <span>Network: {topology === null ? "UNAVAILABLE" : topology.devices.length ? "CONFIGURED" : "EMPTY"}</span>
      </div>
    </section>
  );
}
