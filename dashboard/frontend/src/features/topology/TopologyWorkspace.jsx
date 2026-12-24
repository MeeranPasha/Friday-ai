import { useEffect, useState } from "react";
import "../../styles/topology.css";

async function requestJson(url, options = {}) {
  const response = await fetch(url, { credentials: "include", ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status}).`);
  }
  return data;
}

export default function TopologyWorkspace({
  isAdmin,
  csrfToken,
  topology,
  onTopologyLoaded,
  onOpenCommandCenter,
}) {
  const [demoTopologies, setDemoTopologies] = useState([]);
  const [selectedDemoId, setSelectedDemoId] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingDemos, setLoadingDemos] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [readiness, setReadiness] = useState(null);

  useEffect(() => {
    let active = true;
    setLoadingDemos(true);
    requestJson("/api/topology/demos")
      .then((data) => {
        if (!active) return;
        const demos = data.demos || [];
        setDemoTopologies(demos);
        setSelectedDemoId((current) => current || topology?.active_network?.template_id || demos[0]?.id || "");
      })
      .catch((loadError) => {
        if (active) setError(loadError.message);
      })
      .finally(() => {
        if (active) setLoadingDemos(false);
      });
    return () => {
      active = false;
    };
  }, [topology?.active_network?.template_id]);

  async function loadDemoTopology(demoIdOverride = null) {
    const targetId = demoIdOverride || selectedDemoId;
    if (!targetId) return;
    setSelectedDemoId(targetId);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const data = await requestJson(`/api/topology/demos/${targetId}/load`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setReadiness(data.readiness || null);
      setNotice(
        data.readiness?.ready
          ? `Loaded ${data.demo.name} (${data.topology.devices.length} devices, ${data.topology.links.length} links). All endpoint routes validated.`
          : `Loaded ${data.demo.name}. Readiness notes: ${(data.readiness?.issues || []).join(" ")}`,
      );
      if (onTopologyLoaded) {
        await onTopologyLoaded(data);
      }
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setBusy(false);
    }
  }

  const activeNetwork = topology?.active_network;
  const devices = topology?.devices || [];
  const links = topology?.links || [];
  const selectedDemo = demoTopologies.find((d) => d.id === selectedDemoId) || null;

  return (
    <section className="topology-library-workspace" aria-label="Network Topology Selection">
      {error && <div className="mode-note mode-error" role="alert">{error}</div>}
      {notice && <div className="mode-note" role="status">{notice}</div>}

      <div className="topology-library-grid-layout">
        <section className="panel topology-catalog-panel" aria-label="Ready-made network library">
          <header className="pt">
            <h2>READY-MADE NETWORK TOPOLOGY LIBRARY</h2>
            <span className="sim-tag">{demoTopologies.length} TEMPLATES</span>
          </header>
          <div className="topology-catalog-body">
            <p className="topology-subtitle">
              Select a backend-validated network topology to replace the active network and generate its 3D Command Map.
            </p>
            {loadingDemos ? (
              <div className="empty">Loading network templates…</div>
            ) : (
              <div className="demo-cards-grid">
                {demoTopologies.map((demo) => {
                  const isActive = activeNetwork?.template_id === demo.id;
                  const isSelected = selectedDemoId === demo.id;
                  return (
                    <article
                      key={demo.id}
                      className={`demo-network-card${isSelected ? " selected" : ""}${isActive ? " active" : ""}`}
                    >
                      <div className="demo-card-top">
                        <span className="demo-card-type">{demo.network_type || "Simulation Network"}</span>
                        {isActive && <span className="demo-active-badge">ACTIVE</span>}
                      </div>
                      <h3>{demo.name}</h3>
                      <p>{demo.description}</p>
                      <div className="demo-card-meta">
                        <span>{demo.device_count} Devices</span>
                        <span>{demo.link_count} Connections</span>
                      </div>
                      <div className="demo-card-actions">
                        <button
                          type="button"
                          className="cbtn"
                          onClick={() => setSelectedDemoId(demo.id)}
                          disabled={busy}
                        >
                          {isSelected ? "Selected" : "Select"}
                        </button>
                        {isAdmin && (
                          <button
                            type="button"
                            className="cbtn primary"
                            onClick={() => loadDemoTopology(demo.id)}
                            disabled={busy}
                          >
                            {busy && isSelected ? "Loading…" : isActive ? "Reload Network" : "Load Network"}
                          </button>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        <aside className="panel topology-demo-selector-panel" aria-label="Demo networks">
          <header className="pt">
            <h2>DEMO NETWORKS</h2>
            <span className="sim-tag">TOPOLOGY SELECTOR</span>
          </header>
          <div className="topology-selector-body">
            <label htmlFor="topology-demo">Load a functional demonstration</label>
            <select
              id="topology-demo"
              value={selectedDemoId}
              onChange={(event) => setSelectedDemoId(event.target.value)}
              disabled={busy || loadingDemos}
            >
              <option value="">Select a demo</option>
              {demoTopologies.map((demo) => (
                <option key={demo.id} value={demo.id}>{demo.name}</option>
              ))}
            </select>

            {selectedDemo && (
              <div className="demo-selected-info">
                <strong>{selectedDemo.name}</strong>
                <span>{selectedDemo.network_type}</span>
                <p>{selectedDemo.description}</p>
                <small>{selectedDemo.device_count} devices · {selectedDemo.link_count} links</small>
              </div>
            )}

            <div className="demo-selector-actions">
              {isAdmin ? (
                <button
                  type="button"
                  className="cbtn primary"
                  onClick={() => loadDemoTopology()}
                  disabled={busy || !selectedDemoId}
                >
                  {busy ? "Loading…" : "Load demo topology"}
                </button>
              ) : (
                <p className="topology-subtitle">Loading a new topology requires administrator access.</p>
              )}
              {devices.length > 0 && onOpenCommandCenter && (
                <button type="button" className="cbtn" onClick={onOpenCommandCenter}>
                  Open Command Center
                </button>
              )}
            </div>

            <div className="active-network-summary">
              <h3>ACTIVE NETWORK STATE</h3>
              {devices.length === 0 ? (
                <div className="empty">No active network is currently loaded.</div>
              ) : (
                <dl className="kv">
                  <dt>NETWORK</dt>
                  <dd>{activeNetwork?.name || "Persisted Network"}</dd>
                  <dt>NETWORK ID</dt>
                  <dd style={{ fontFamily: "var(--mono)" }}>{activeNetwork?.network_id || "—"}</dd>
                  <dt>TYPE</dt>
                  <dd>{activeNetwork?.network_type || "Simulation Network"}</dd>
                  <dt>VERSION</dt>
                  <dd style={{ fontFamily: "var(--mono)" }}>{topology?.version ? topology.version.slice(0, 12) : "—"}</dd>
                  <dt>DEVICES</dt>
                  <dd>{devices.length}</dd>
                  <dt>CONNECTIONS</dt>
                  <dd>{links.length}</dd>
                  <dt>PRIMARY ROUTE</dt>
                  <dd style={{ fontFamily: "var(--mono)" }}>
                    {topology?.primary_route?.length ? topology.primary_route.join(" → ") : "Unavailable"}
                  </dd>
                  {readiness && (
                    <>
                      <dt>VALIDATION</dt>
                      <dd>{readiness.ready ? "READY" : `${readiness.issues?.length || 1} issue(s)`}</dd>
                    </>
                  )}
                </dl>
              )}
            </div>
          </div>
        </aside>
      </div>

      {devices.length > 0 && (
        <section className="panel topology-inventory-panel" aria-label="Active topology devices and links">
          <header className="pt">
            <h2>ACTIVE TOPOLOGY INVENTORY · {activeNetwork?.name?.toUpperCase() || "PERSISTED NETWORK"}</h2>
            <span className="sim-tag">{devices.length} DEVICES · {links.length} LINKS</span>
          </header>
          <div className="topology-inventory-tables">
            <div className="tw">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>DEVICE</th>
                    <th>ID</th>
                    <th>TYPE</th>
                    <th>IP ADDRESS</th>
                    <th>STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {devices.map((device) => (
                    <tr key={device.device_id}>
                      <td>{device.name}</td>
                      <td className="mono">{device.device_id}</td>
                      <td className="mono">{device.device_type}</td>
                      <td className="mono">{device.ip_address || "—"}</td>
                      <td><span className={`st ${device.status}`}>{device.status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="tw">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>LINK ID</th>
                    <th>SOURCE</th>
                    <th>TARGET</th>
                    <th>WEIGHT</th>
                    <th>BANDWIDTH</th>
                    <th>STATUS</th>
                  </tr>
                </thead>
                <tbody>
                  {links.map((link) => (
                    <tr key={link.id}>
                      <td className="mono">#{link.id}</td>
                      <td className="mono">{link.source}</td>
                      <td className="mono">{link.target}</td>
                      <td className="mono">{link.weight}</td>
                      <td className="mono">{link.bandwidth || "—"}</td>
                      <td><span className={`st ${link.status}`}>{link.status}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
    </section>
  );
}
