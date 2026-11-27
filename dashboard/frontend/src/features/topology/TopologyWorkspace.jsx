import { useEffect, useMemo, useState } from "react";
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

const POSITIONS = [
  [40, 260],
  [220, 140],
  [390, 80],
  [390, 220],
  [560, 140],
  [740, 260],
];

export default function TopologyWorkspace({ isAdmin }) {
  const { csrfToken } = useAuth();
  const [topology, setTopology] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [failureLink, setFailureLink] = useState("");
  const [activeIncidentId, setActiveIncidentId] = useState(null);
  const [form, setForm] = useState({
    device_id: "",
    name: "",
    device_type: "HOST",
    ip_address: "",
    location: "",
  });

  async function loadTopology() {
    setError("");
    try {
      const response = await fetch("/api/topology", { credentials: "include" });
      const data = await response.json();
      if (!response.ok) {
        setError(data.error || "Unable to load topology.");
        return;
      }
      setTopology(data);
    } catch {
      setError("Topology service unavailable.");
    }
  }

  useEffect(() => {
    loadTopology();
  }, []);

  const nodes = useMemo(() => {
    if (!topology) {
      return [];
    }
    return topology.devices.map((device, index) => {
      const [x, y] = POSITIONS[index] || [
        140 + ((index % 5) * 150),
        100 + (Math.floor(index / 5) * 150),
      ];
      return {
        id: device.device_id,
        position: { x, y },
        data: {
          label: (
            <div className="topology-node-label">
              <strong>{device.name}</strong>
              <span>{device.device_type}</span>
              <small>{device.status}</small>
            </div>
          ),
        },
        className: `topology-node topology-node-${device.status.toLowerCase()}`,
        draggable: isAdmin,
      };
    });
  }, [topology, isAdmin]);

  const edges = useMemo(() => {
    if (!topology) {
      return [];
    }
    return topology.links.map((link) => ({
      id: String(link.id),
      source: link.source,
      target: link.target,
      label: String(link.weight),
      type: "straight",
      animated: link.status === "RECOVERING",
      markerEnd: { type: MarkerType.ArrowClosed },
      className: `topology-edge topology-edge-${link.status.toLowerCase()}`,
    }));
  }, [topology]);

  async function createDevice(event) {
    event.preventDefault();
    setError("");
    setSaving(true);
    try {
      const response = await fetch("/api/topology/devices", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        credentials: "include",
        body: JSON.stringify(form),
      });
      const data = await response.json();
      if (!response.ok) {
        setError(data.error || "Unable to create device.");
        return;
      }
      setForm({
        device_id: "",
        name: "",
        device_type: "HOST",
        ip_address: "",
        location: "",
      });
      await loadTopology();
    } catch {
      setError("Device service unavailable.");
    } finally {
      setSaving(false);
    }
  }

  async function saveSnapshot() {
    setError("");
    setSaving(true);
    try {
      const response = await fetch("/api/topology/snapshots", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        credentials: "include",
        body: JSON.stringify({ name: "FRIDAY Topology Snapshot" }),
      });
      const data = await response.json();
      if (!response.ok) {
        setError(data.error || "Unable to save topology.");
      } else {
        setError(`Snapshot saved: ${data.snapshot.name}`);
      }

      async function simulateLinkFailure() {
        if (!failureLink) {
          setError("Select a link to fail.");
          return;
        }
        setError("");
        setSaving(true);
        try {
          const response = await fetch("/api/simulation/failure", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRF-Token": csrfToken,
            },
            credentials: "include",
            body: JSON.stringify({
              component_type: "LINK",
              component_id: failureLink,
            }),
          });
          const data = await response.json();
          if (!response.ok) {
            setError(data.error || "Unable to simulate failure.");
            return;
          }
          setError(
            data.duplicate_suppressed
              ? "An incident is already active for this link."
              : `Failure detected: incident ${data.incident.id} confirmed.`,
          );
          setActiveIncidentId(data.incident.id);
          await loadTopology();
        } catch {
          setError("Failure simulation unavailable.");
        } finally {
          setSaving(false);
        }

        async function verifyRecovery() {
          if (!activeIncidentId) {
            setError("No active incident is available to verify.");
            return;
          }
          setError("");
          setSaving(true);
          try {
            const response = await fetch(`/api/incidents/${activeIncidentId}/verify`, {
              method: "POST",
              headers: { "X-CSRF-Token": csrfToken },
              credentials: "include",
            });
            const data = await response.json();
            if (!response.ok) {
              setError(data.error || "Unable to verify recovery.");
              return;
            }
            setError(`Recovery status: ${data.incident.status}`);
            await loadTopology();
          } catch {
            setError("Recovery verification unavailable.");
          } finally {
            setSaving(false);
          }
        }
      }
    } catch {
      setError("Snapshot service unavailable.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="topology-workspace">
      <header className="topology-toolbar">
        <div>
          <p className="dashboard-kicker">DYNAMIC TOPOLOGY / SIMULATION</p>
          <h2>Network Map</h2>
        </div>
        {isAdmin && (
          <div className="topology-toolbar-actions">
            <select
              aria-label="Link to fail"
              value={failureLink}
              onChange={(event) => setFailureLink(event.target.value)}
            >
              <option value="">Select link</option>
              {topology?.links.map((link) => (
                <option key={link.id} value={`${link.source}-${link.target}`}>
                  {link.source} - {link.target}
                </option>
              ))}
            </select>
            <button type="button" onClick={simulateLinkFailure} disabled={saving}>
              Inject failure
            </button>
            <button type="button" onClick={verifyRecovery} disabled={saving || !activeIncidentId}>
              Verify recovery
            </button>
            <button type="button" onClick={saveSnapshot} disabled={saving}>
              Save topology
            </button>
          </div>
        )}
      </header>

      {error && <div className="topology-message" role="status">{error}</div>}

      <div className="topology-layout">
        <article className="topology-canvas-panel">
          {topology ? (
            <ReactFlow
              nodes={nodes}
              edges={edges}
              fitView
              nodesConnectable={false}
              elementsSelectable
              proOptions={{ hideAttribution: true }}
            >
              <Background gap={24} size={1} />
              <Controls showInteractive={false} />
              <MiniMap pannable zoomable />
            </ReactFlow>
          ) : (
            <div className="topology-loading">Loading topology state...</div>
          )}
        </article>

        {isAdmin && (
          <aside className="topology-device-form" aria-label="Add network device">
            <h3>Add device</h3>
            <form onSubmit={createDevice}>
              <label htmlFor="device_id">Device ID</label>
              <input
                id="device_id"
                value={form.device_id}
                onChange={(event) => setForm({ ...form, device_id: event.target.value })}
                required
              />
              <label htmlFor="device_name">Device name</label>
              <input
                id="device_name"
                value={form.name}
                onChange={(event) => setForm({ ...form, name: event.target.value })}
                required
              />
              <label htmlFor="device_type">Device type</label>
              <select
                id="device_type"
                value={form.device_type}
                onChange={(event) => setForm({ ...form, device_type: event.target.value })}
              >
                <option>HOST</option>
                <option>SERVER</option>
                <option>SWITCH</option>
                <option>ROUTER</option>
                <option>FIREWALL</option>
                <option>ACCESS_POINT</option>
              </select>
              <label htmlFor="device_ip">IP address</label>
              <input
                id="device_ip"
                value={form.ip_address}
                onChange={(event) => setForm({ ...form, ip_address: event.target.value })}
              />
              <label htmlFor="device_location">Location</label>
              <input
                id="device_location"
                value={form.location}
                onChange={(event) => setForm({ ...form, location: event.target.value })}
              />
              <button type="submit" disabled={saving}>Create device</button>
            </form>
          </aside>
        )}
      </div>

      {topology && (
        <div className="topology-routes">
          <span>Primary route: {topology.primary_route?.join(" → ") || "Unavailable"}</span>
          <span>Active route: {topology.active_route?.join(" → ") || "Unavailable"}</span>
          <span>Available routes: {topology.available_routes?.length ?? 0}</span>
        </div>
      )}
    </section>
  );
}
