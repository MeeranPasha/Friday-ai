import React, { useCallback, useEffect, useMemo, useState } from "react";
import "../../styles/jarvis-dashboard.css";

const NAVIGATION = [
  { key: "command", label: "Command Centre", section: "overview", icon: "grid" },
  { key: "topology", label: "Network Topology", section: "topology", icon: "topology" },
  { key: "topology3d", label: "3D Topology", section: "topology3d", icon: "cube" },
  { key: "templates", label: "Running Templates", section: "templates", icon: "template" },
  { key: "simulation", label: "Packet Simulation", section: "simulation", icon: "packet" },
  { key: "monitor", label: "Network Monitoring", section: "monitoring", icon: "monitor" },
  { key: "reliability", label: "Failure & Recovery", section: "recovery", icon: "recovery" },
  { key: "alerts", label: "Alerts & Incidents", section: "alerts", icon: "alert" },
  { key: "analytics", label: "AI Analytics", section: "ml", icon: "analytics" },
  { key: "settings", label: "Settings", section: "settings", icon: "settings" },
];

const iconPaths = {
  grid: "M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z",
  topology: "M12 3 5 7v10l7 4 7-4V7zm0 18v-9m7-5-7 5-7-5",
  cube: "m12 3 8 4v10l-8 4-8-4V7zm0 9 8-5m-8 5L4 7m8 5v9",
  template: "M4 3h16v18H4zm4 4h8M8 11h8M8 15h5",
  packet: "m3 12 6-6 6 6-6 6zm6-6V3m6 15v3",
  monitor: "M3 4h18v13H3zm5 17h8m-4-4v4M7 13l3-3 3 2 4-5",
  recovery: "M20 12a8 8 0 1 1-2.34-5.66M20 4v6h-6",
  alert: "M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4",
  analytics: "M4 20V10h4v10zm6 0V4h4v16zm6 0v-7h4v7",
  settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm0-5v3m0 12v3m9-9h-3M6 12H3m15.36-6.36-2.12 2.12M7.76 16.24l-2.12 2.12m12.72 0-2.12-2.12M7.76 7.76 5.64 5.64",
};

function Icon({ name, size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={iconPaths[name] || iconPaths.grid} />
    </svg>
  );
}

function formatNumber(value) {
  if (value === null || value === undefined || value === "") return "—";
  return typeof value === "number" ? value.toLocaleString("en-IN") : value;
}

function normalizeStatus(status) {
  const value = String(status || "").toUpperCase();
  if (["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"].includes(value)) return "failed";
  if (["DEGRADED", "WARNING", "RECOVERING"].includes(value)) return "warning";
  if (["HEALTHY", "UP", "ONLINE", "ACTIVE", "RUNNING"].includes(value)) return "healthy";
  return "unknown";
}

function Header({ user, role, monitoring, unread, onMenu, onRefresh, onLogout }) {
  const [clock, setClock] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <header className="friday-header">
      <button className="friday-menu-button" type="button" onClick={onMenu} aria-label="Open navigation">☰</button>
      <div className="friday-brand">
        <div className="friday-brand-mark" aria-hidden="true">F</div>
        <div>
          <strong>FRIDAY <em>AI</em></strong>
          <span>FAULT RECOVERY COMMAND CENTRE</span>
        </div>
      </div>
      <div className="friday-header-status">
        <span className={`status-orb ${monitoring?.running ? "healthy" : "unknown"}`} />
        <span>{monitoring?.running ? "Monitoring live" : "Monitoring stopped"}</span>
      </div>
      <time className="friday-clock" dateTime={clock.toISOString()}>
        {clock.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
      </time>
      <button className="friday-icon-button" type="button" onClick={onRefresh} title="Refresh dashboard" aria-label="Refresh dashboard">↻</button>
      <div className="friday-user">
        <div className="friday-avatar" aria-hidden="true">{String(user?.username || "U").slice(0, 1).toUpperCase()}</div>
        <div><strong>{user?.username || "Operator"}</strong><span>{role === "ADMINISTRATOR" ? "Administrator" : "Security Analyst"} · alerts {unread}</span></div>
      </div>
      <button className="friday-header-logout" type="button" onClick={onLogout}>Logout</button>
    </header>
  );
}

function Sidebar({ activeSection, collapsed, drawerOpen, onCollapse, onNavigate, onClose, role }) {
  const items = NAVIGATION.filter((item) => item.section !== "settings" || role === "ADMINISTRATOR");
  return (
    <>
      {drawerOpen && <button className="friday-scrim" type="button" onClick={onClose} aria-label="Close navigation" />}
      <aside className={`friday-sidebar ${collapsed ? "collapsed" : ""} ${drawerOpen ? "open" : ""}`}>
        <div className="friday-sidebar-title">
          <span>Workspace</span>
          <button type="button" onClick={onCollapse} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>{collapsed ? "»" : "«"}</button>
        </div>
        <nav aria-label="Primary navigation">
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              className={activeSection === item.section ? "active" : ""}
              onClick={() => onNavigate(item.section)}
              aria-current={activeSection === item.section ? "page" : undefined}
              title={collapsed ? item.label : undefined}
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
      </aside>
    </>
  );
}

function MetricCard({ label, value, detail, tone = "cyan" }) {
  return (
    <article className={`friday-metric ${tone}`}>
      <span>{label}</span>
      <strong>{formatNumber(value)}</strong>
      {detail && <small>{detail}</small>}
    </article>
  );
}

function TopologyPreview({ topology, onNavigate }) {
  const devices = topology?.devices || [];
  const links = topology?.links || [];
  if (!devices.length) {
    return (
      <section className="friday-panel friday-topology-preview">
        <header><div><span>Network overview</span><h2>Topology</h2></div></header>
        <div className="friday-empty">No topology devices are currently available.</div>
      </section>
    );
  }
  const width = 760;
  const height = 360;
  const points = devices.map((device, index) => {
    const column = devices.length > 1 ? index % 4 : 0;
    const row = devices.length > 1 ? Math.floor(index / 4) : 0;
    return {
      id: device.device_id,
      name: device.name || device.device_id,
      status: normalizeStatus(device.status),
      x: 90 + column * ((width - 180) / 3),
      y: 75 + (row * 95),
    };
  }).slice(0, 16);
  const pointById = Object.fromEntries(points.map((point) => [point.id, point]));
  return (
    <section className="friday-panel friday-topology-preview">
      <header>
        <div><span>Backend topology</span><h2>Network overview</h2></div>
        <button type="button" onClick={() => onNavigate("topology")}>Open topology</button>
      </header>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="FRIDAY persisted topology preview">
        {links.map((link) => {
          const source = pointById[link.source_id];
          const target = pointById[link.target_id];
          if (!source || !target) return null;
          return <line key={link.link_id || `${link.source_id}-${link.target_id}`} x1={source.x} y1={source.y} x2={target.x} y2={target.y} className={normalizeStatus(link.status)} />;
        })}
        {points.map((point) => (
          <g key={point.id} transform={`translate(${point.x} ${point.y})`}>
            <circle r="24" className={`friday-node ${point.status}`} />
            <text y="43" textAnchor="middle">{point.name}</text>
          </g>
        ))}
      </svg>
      <div className="friday-topology-count">{points.length} devices · {links.length} links</div>
    </section>
  );
}

function ActivityPanel({ alerts, incidents, onNavigate }) {
  const rows = (alerts || []).slice(0, 6);
  return (
    <section className="friday-panel friday-activity">
      <header><div><span>Operational feed</span><h2>Recent alerts</h2></div><button type="button" onClick={() => onNavigate("alerts")}>View all</button></header>
      {rows.length ? (
        <div className="friday-table-wrap">
          <table>
            <thead><tr><th>Alert</th><th>Severity</th><th>Status</th></tr></thead>
            <tbody>
              {rows.map((alert) => (
                <tr key={alert.id}>
                  <td><strong>{alert.title}</strong><span>{alert.affected_component || "—"}</span></td>
                  <td><b className={`severity ${String(alert.severity || "").toLowerCase()}`}>{alert.severity || "—"}</b></td>
                  <td>{alert.status || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="friday-empty">No persisted alerts are available.</div>
      )}
      <footer>{incidents?.length || 0} persisted incidents</footer>
    </section>
  );
}

function IntelligencePanel({ mlStatus, mlPredictions, dashboard }) {
  const anomalies = (mlPredictions || []).filter((item) => item.classification === "ANOMALOUS").length;
  return (
    <section className="friday-panel friday-intelligence">
      <header><div><span>Model status</span><h2>AI analytics</h2></div></header>
      <div className="friday-intelligence-grid">
        <div><span>Model</span><strong>{mlStatus?.status || "Unavailable"}</strong></div>
        <div><span>Recent anomalies</span><strong>{anomalies}</strong></div>
        <div><span>Detected anomalies</span><strong>{formatNumber(dashboard?.metrics?.detected_anomalies)}</strong></div>
      </div>
      {mlStatus?.last_evaluation ? (
        <p>F1 {formatNumber(mlStatus.last_evaluation.f1_score)} · Recall {formatNumber(mlStatus.last_evaluation.recall)} · FPR {formatNumber(mlStatus.last_evaluation.false_positive_rate)}</p>
      ) : (
        <div className="friday-empty">No model evaluation is available.</div>
      )}
    </section>
  );
}

function AlertModal({ alert, onClose }) {
  if (!alert) return null;
  return (
    <div className="friday-modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section className="friday-modal" role="dialog" aria-modal="true" aria-label="Alert details" onMouseDown={(event) => event.stopPropagation()}>
        <header><h2>{alert.title}</h2><button type="button" onClick={onClose} aria-label="Close">×</button></header>
        <dl>
          <dt>Severity</dt><dd>{alert.severity}</dd>
          <dt>Status</dt><dd>{alert.status}</dd>
          <dt>Component</dt><dd>{alert.affected_component || "—"}</dd>
          <dt>Description</dt><dd>{alert.description || "—"}</dd>
        </dl>
      </section>
    </div>
  );
}

export default function JarvisDashboard({
  user,
  role,
  dashboard,
  topology,
  monitoring,
  alerts = [],
  incidents = [],
  trafficObservations = [],
  mlStatus = null,
  mlPredictions = [],
  networkMetrics = null,
  busy,
  loading,
  activeSection = "overview",
  pageTitle = "Command Centre",
  pageError = "",
  notice = "",
  featureContent = null,
  onNavigate,
  onLogout,
  onRefresh,
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [selectedAlert, setSelectedAlert] = useState(null);

  useEffect(() => setDrawerOpen(false), [activeSection]);

  const navigate = useCallback((section) => {
    setDrawerOpen(false);
    onNavigate(section);
  }, [onNavigate]);

  const unread = useMemo(
    () => alerts.filter((alert) => ["CRITICAL", "HIGH"].includes(String(alert.severity || "").toUpperCase()) && alert.status !== "RESOLVED").length,
    [alerts],
  );

  const metrics = dashboard?.metrics || {};
  const system = dashboard?.system;

  return (
    <div className="friday-app">
      <Header
        user={user}
        role={role}
        monitoring={monitoring}
        unread={unread}
        onMenu={() => setDrawerOpen(true)}
        onRefresh={onRefresh}
        onLogout={onLogout}
      />
      <div className="friday-layout">
        <Sidebar
          activeSection={activeSection}
          collapsed={collapsed}
          drawerOpen={drawerOpen}
          onCollapse={() => setCollapsed((value) => !value)}
          onNavigate={navigate}
          onClose={() => setDrawerOpen(false)}
          role={role}
        />
        <main id="main-content" tabIndex="-1">
          {pageError && <div className="friday-page-message error" role="alert">{pageError}</div>}
          {notice && <div className="friday-page-message" role="status">{notice}</div>}
          {activeSection === "overview" ? (
            <>
              <section className="friday-page-heading">
                <div>
                  <span>FRIDAY AI / {system?.mode || "SIMULATION"}</span>
                  <h1>Command Centre</h1>
                  <p>{new Date().getHours() < 12 ? "Good morning" : "Good day"}, {user?.username || "operator"}. Persisted network and security state is shown below.</p>
                </div>
                <button type="button" onClick={() => navigate("simulation")} disabled={busy}>Open simulation</button>
              </section>
              {loading && <div className="friday-page-message">Loading persisted dashboard data…</div>}
              <section className="friday-metrics" aria-label="Network metrics">
                <MetricCard label="Devices" value={metrics.total_devices} detail={`${formatNumber(metrics.online_devices)} online`} />
                <MetricCard label="Active links" value={metrics.active_links} detail={`${formatNumber(metrics.failed_links)} failed`} />
                <MetricCard label="Open incidents" value={metrics.active_incidents} detail={`${formatNumber(metrics.open_alerts)} open alerts`} tone="amber" />
                <MetricCard label="Detected anomalies" value={metrics.detected_anomalies} detail={`${trafficObservations.length} recent observations`} tone="violet" />
                <MetricCard label="Packet loss" value={networkMetrics?.packet_loss_pct == null ? "—" : `${networkMetrics.packet_loss_pct}%`} detail="Calculated network metric" tone="red" />
              </section>
              <section className="friday-dashboard-grid">
                <TopologyPreview topology={topology} onNavigate={navigate} />
                <IntelligencePanel mlStatus={mlStatus} mlPredictions={mlPredictions} dashboard={dashboard} />
                <ActivityPanel alerts={alerts} incidents={incidents} onNavigate={navigate} />
              </section>
              {alerts.length > 0 && (
                <button className="friday-hidden-alert-action" type="button" onClick={() => setSelectedAlert(alerts[0])}>Open latest alert</button>
              )}
            </>
          ) : (
            <section className="friday-feature-page" aria-label={pageTitle}>
              <header className="friday-feature-heading"><span>FRIDAY AI / Workspace</span><h1>{pageTitle}</h1></header>
              {featureContent}
            </section>
          )}
        </main>
      </div>
      <AlertModal alert={selectedAlert} onClose={() => setSelectedAlert(null)} />
    </div>
  );
}
