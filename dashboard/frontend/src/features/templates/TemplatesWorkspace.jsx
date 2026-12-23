import { useCallback, useEffect, useMemo, useState } from "react";
import "../../styles/templates.css";

async function requestJson(url, options = {}) {
  const response = await fetch(url, { credentials: "include", ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

const EMPTY_FORM = {
  name: "",
  description: "",
  category: "Custom",
  topology_ref: "basic-office",
  simulation_type: "NORMAL_PACKET",
  source_device_id: "office-host-a",
  destination_device_id: "office-host-b",
  protocol: "ICMP",
  packet_count: 1,
  packet_interval_ms: 100,
  packet_size: 64,
  ttl: 64,
  failure_target: "",
  playback_speed: 1.0,
};

export default function TemplatesWorkspace({
  csrfToken,
  onLoadTemplate,
  onRefresh,
  onError,
  onNotice,
}) {
  const [templates, setTemplates] = useState([]);
  const [demos, setDemos] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("ALL");
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState("");
  const [form, setForm] = useState(EMPTY_FORM);
  const [selectedRunsTemplate, setSelectedRunsTemplate] = useState(null);
  const [runs, setRuns] = useState([]);

  const loadTemplates = useCallback(async () => {
    setLoading(true);
    try {
      const [tplData, demoData] = await Promise.all([
        requestJson("/api/templates"),
        requestJson("/api/topology/demos"),
      ]);
      setTemplates(tplData.templates || []);
      setDemos(demoData.demos || []);
    } catch (err) {
      onError?.(err.message);
    } finally {
      setLoading(false);
    }
  }, [onError]);

  useEffect(() => {
    loadTemplates();
  }, [loadTemplates]);

  const categories = useMemo(() => {
    const set = new Set(templates.map((t) => t.category).filter(Boolean));
    return ["ALL", ...Array.from(set)];
  }, [templates]);

  const filtered = useMemo(() => {
    if (categoryFilter === "ALL") return templates;
    return templates.filter((t) => t.category === categoryFilter);
  }, [templates, categoryFilter]);

  const openCreateModal = () => {
    setEditingId("");
    setForm(EMPTY_FORM);
    setModalOpen(true);
  };

  const openEditModal = (tpl) => {
    const cfg = tpl.configuration || {};
    setEditingId(tpl.template_id);
    setForm({
      name: tpl.name,
      description: tpl.description || "",
      category: tpl.category || "Custom",
      topology_ref: tpl.topology_ref || "basic-office",
      simulation_type: tpl.simulation_type || "NORMAL_PACKET",
      source_device_id: cfg.source_device_id || "",
      destination_device_id: cfg.destination_device_id || "",
      protocol: cfg.protocol || "ICMP",
      packet_count: cfg.packet_count ?? 1,
      packet_interval_ms: cfg.packet_interval_ms ?? 100,
      packet_size: cfg.packet_size ?? 64,
      ttl: cfg.ttl ?? 64,
      failure_target: cfg.failure_target || "",
      playback_speed: cfg.playback_speed ?? 1.0,
    });
    setModalOpen(true);
  };

  const handleSaveTemplate = async (event) => {
    event.preventDefault();
    setBusyId("save");
    onError?.("");
    try {
      const payload = {
        name: form.name,
        description: form.description,
        category: form.category,
        topology_ref: form.topology_ref,
        simulation_type: form.simulation_type,
        configuration: {
          source_device_id: form.source_device_id,
          destination_device_id: form.destination_device_id,
          protocol: form.protocol,
          packet_count: Number(form.packet_count),
          packet_interval_ms: Number(form.packet_interval_ms),
          packet_size: Number(form.packet_size),
          ttl: Number(form.ttl),
          failure_target: form.failure_target || null,
          playback_speed: Number(form.playback_speed),
        },
      };
      if (editingId) {
        await requestJson(`/api/templates/${editingId}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
          body: JSON.stringify(payload),
        });
        onNotice?.(`Template "${form.name}" updated.`);
      } else {
        await requestJson("/api/templates", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
          body: JSON.stringify(payload),
        });
        onNotice?.(`Template "${form.name}" created.`);
      }
      setModalOpen(false);
      await loadTemplates();
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusyId("");
    }
  };

  const handleLoad = async (tpl) => {
    setBusyId(tpl.template_id);
    onError?.("");
    try {
      const data = await requestJson(`/api/templates/${tpl.template_id}/load`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      onNotice?.(`Loaded template "${tpl.name}". Review configuration and click Start Simulation.`);
      setBusyId("");
      onLoadTemplate?.(data.template);
      onRefresh?.();
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusyId("");
    }
  };

  const handleRun = async (tpl) => {
    setBusyId(tpl.template_id);
    onError?.("");
    try {
      const data = await requestJson(`/api/templates/${tpl.template_id}/run`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      const tr = data.template_run;
      onNotice?.(
        `Template "${tpl.name}" ${tr.status}: ${tr.packets_delivered}/${tr.packets_generated} delivered`
          + (tr.verification_result ? ` · ${tr.verification_result}` : ""),
      );
      await loadTemplates();
      setBusyId("");
      onRefresh?.();
      if (selectedRunsTemplate?.template_id === tpl.template_id) {
        await viewHistory(tpl);
      }
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusyId("");
    }
  };

  const handleDelete = async (tpl) => {
    if (!window.confirm(`Delete custom template "${tpl.name}"? Historical run records will be preserved.`)) {
      return;
    }
    setBusyId(tpl.template_id);
    onError?.("");
    try {
      await requestJson(`/api/templates/${tpl.template_id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrfToken },
      });
      onNotice?.(`Template "${tpl.name}" deleted.`);
      await loadTemplates();
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusyId("");
    }
  };

  const viewHistory = async (tpl) => {
    setSelectedRunsTemplate(tpl);
    try {
      const data = await requestJson(`/api/templates/${tpl.template_id}/runs`);
      setRuns(data.runs || []);
    } catch (err) {
      onError?.(err.message);
    }
  };

  return (
    <div className="templates-workspace">
      <div className="templates-header">
        <div>
          <h2>Running Templates</h2>
          <p>Reusable backend-validated network simulation scenarios, failure recovery playbooks, and execution history.</p>
        </div>
        <div className="templates-toolbar">
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              className={`templates-filter-btn${categoryFilter === cat ? " active" : ""}`}
              onClick={() => setCategoryFilter(cat)}
            >
              {cat}
            </button>
          ))}
          <button type="button" className="templates-primary-btn" onClick={openCreateModal}>
            + Create Template
          </button>
        </div>
      </div>

      {loading ? (
        <div className="template-card">Loading simulation templates...</div>
      ) : (
        <div className="templates-grid">
          {filtered.map((tpl) => {
            const cfg = tpl.configuration || {};
            const isBusy = busyId === tpl.template_id;
            return (
              <article key={tpl.template_id} className="template-card">
                <div className="template-card-top">
                  <h3>{tpl.name}</h3>
                  <span className={`template-badge${tpl.is_builtin ? " builtin" : ""}`}>
                    {tpl.is_builtin ? "BUILT-IN" : "CUSTOM"}
                  </span>
                </div>
                <p className="template-card-desc">{tpl.description || "No description provided."}</p>
                <div className="template-badges">
                  <span className="template-badge">{tpl.category}</span>
                  <span className="template-badge">{tpl.simulation_type}</span>
                  <span className="template-badge">{cfg.protocol || "ICMP"}</span>
                </div>
                <dl className="template-meta-grid">
                  <div>
                    <dt>Topology</dt>
                    <dd>{tpl.topology_ref} ({tpl.device_count ?? "—"} devices)</dd>
                  </div>
                  <div>
                    <dt>Endpoints</dt>
                    <dd>{cfg.source_device_id} → {cfg.destination_device_id}</dd>
                  </div>
                  <div>
                    <dt>Last Run</dt>
                    <dd>{tpl.last_run ? `${tpl.last_run.status} (${new Date(tpl.last_run.started_at).toLocaleDateString()})` : "Never run"}</dd>
                  </div>
                  <div>
                    <dt>Owner</dt>
                    <dd>{tpl.owner}</dd>
                  </div>
                </dl>
                <div className="template-card-actions">
                  <button type="button" className="template-btn" disabled={isBusy} onClick={() => handleLoad(tpl)}>
                    Load
                  </button>
                  <button type="button" className="template-btn run" disabled={isBusy} onClick={() => handleRun(tpl)}>
                    {isBusy ? "Running..." : "Run"}
                  </button>
                  <button type="button" className="template-btn" onClick={() => viewHistory(tpl)}>
                    History
                  </button>
                  {!tpl.is_builtin && (
                    <>
                      <button type="button" className="template-btn" onClick={() => openEditModal(tpl)}>
                        Edit
                      </button>
                      <button type="button" className="template-btn danger" disabled={isBusy} onClick={() => handleDelete(tpl)}>
                        Delete
                      </button>
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {selectedRunsTemplate && (
        <section className="template-runs-panel" aria-label="Template Execution History">
          <div className="templates-header" style={{ padding: 0, border: 0, background: "transparent", boxShadow: "none", marginBottom: 12 }}>
            <div>
              <h3>Execution History — {selectedRunsTemplate.name}</h3>
              <p>Recorded backend simulation runs for this template.</p>
            </div>
            <button type="button" className="template-btn" onClick={() => setSelectedRunsTemplate(null)}>
              Close History
            </button>
          </div>
          {runs.length ? (
            <div style={{ overflowX: "auto" }}>
              <table className="template-runs-table">
                <thead>
                  <tr>
                    <th>Run ID</th>
                    <th>Started</th>
                    <th>Status</th>
                    <th>Delivered / Total</th>
                    <th>Dropped</th>
                    <th>Recovery / Verification</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((r) => (
                    <tr key={r.id}>
                      <td className="tabular-nums">#{r.id} ({r.simulation_id?.slice(0, 8) || "—"})</td>
                      <td>{new Date(r.started_at).toLocaleString()}</td>
                      <td>{r.status}</td>
                      <td className="tabular-nums">{r.packets_delivered} / {r.packets_generated}</td>
                      <td className="tabular-nums">{r.packets_dropped}</td>
                      <td>{r.recovery_result || r.verification_result || "Standard"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="template-card-desc">No execution runs recorded yet for this template.</p>
          )}
        </section>
      )}

      {modalOpen && (
        <div className="template-modal-backdrop" role="dialog" aria-modal="true" aria-label={editingId ? "Edit Template" : "Create Template"}>
          <form className="template-modal" onSubmit={handleSaveTemplate}>
            <div className="template-card-top">
              <h3>{editingId ? "Edit Simulation Template" : "Create Custom Simulation Template"}</h3>
              <button type="button" className="template-btn" onClick={() => setModalOpen(false)}>Close</button>
            </div>
            <div className="template-form-grid">
              <label style={{ gridColumn: "1 / -1" }}>
                Template Name
                <input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </label>
              <label style={{ gridColumn: "1 / -1" }}>
                Description
                <textarea rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
              </label>
              <label>
                Category
                <input required value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} />
              </label>
              <label>
                Topology Reference
                <select value={form.topology_ref} onChange={(e) => setForm({ ...form, topology_ref: e.target.value })}>
                  <option value="current">Current Active Topology</option>
                  {demos.map((d) => (
                    <option key={d.id} value={d.id}>{d.name}</option>
                  ))}
                </select>
              </label>
              <label>
                Simulation Type
                <select value={form.simulation_type} onChange={(e) => setForm({ ...form, simulation_type: e.target.value })}>
                  <option value="NORMAL_PACKET">Normal Packet Transmission</option>
                  <option value="ROUTER_FAILURE_RECOVERY">Router Failure & Recovery</option>
                  <option value="LINK_FAILURE_RECOVERY">Link Failure & Recovery</option>
                  <option value="MULTI_PACKET">Multiple Packet Transmission</option>
                  <option value="TRAFFIC_MONITORING">Network Traffic Monitoring</option>
                </select>
              </label>
              <label>
                Protocol
                <select value={form.protocol} onChange={(e) => setForm({ ...form, protocol: e.target.value })}>
                  <option value="ICMP">ICMP</option>
                  <option value="TCP">TCP</option>
                  <option value="UDP">UDP</option>
                  <option value="DNS">DNS</option>
                  <option value="DHCP">DHCP</option>
                </select>
              </label>
              <label>
                Source Device ID
                <input required value={form.source_device_id} onChange={(e) => setForm({ ...form, source_device_id: e.target.value })} />
              </label>
              <label>
                Destination Device ID
                <input required value={form.destination_device_id} onChange={(e) => setForm({ ...form, destination_device_id: e.target.value })} />
              </label>
              <label>
                Packet Count (1-50)
                <input type="number" min={1} max={50} value={form.packet_count} onChange={(e) => setForm({ ...form, packet_count: e.target.value })} />
              </label>
              <label>
                Failure Target (Optional)
                <input placeholder="e.g. rb or ra-rb" value={form.failure_target} onChange={(e) => setForm({ ...form, failure_target: e.target.value })} />
              </label>
            </div>
            <div className="template-card-actions" style={{ justifyContent: "flex-end" }}>
              <button type="button" className="template-btn" onClick={() => setModalOpen(false)}>Cancel</button>
              <button type="submit" className="templates-primary-btn" disabled={busyId === "save"}>
                {busyId === "save" ? "Saving..." : "Save Template"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
