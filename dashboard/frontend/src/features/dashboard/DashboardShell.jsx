import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import TopologyWorkspace from "../topology/TopologyWorkspace";
import "../../styles/dashboard.css";

export default function DashboardShell({ role }) {
  const navigate = useNavigate();
  const location = useLocation();
  const {
    user,
    csrfToken,
    setUser,
    setCsrfToken,
    realtimeEventCount,
  } = useAuth();
  const [dashboard, setDashboard] = useState(null);
  const [monitoring, setMonitoring] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [analyticsDays, setAnalyticsDays] = useState("30");
  const [clock, setClock] = useState(() => new Date());

  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    let active = true;
    const endpoint =
      role === "ADMINISTRATOR"
        ? "/api/admin/dashboard"
        : "/api/analyst/dashboard";
    fetch(endpoint, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (active) {
          setDashboard(data);
        }
      })
      .catch(() => {
        if (active) {
          setDashboard(null);
        }
      });

    return () => {
      active = false;
    };
  }, [role]);

  useEffect(() => {
    if (!location.pathname.endsWith("/analytics")) {
      return undefined;
    }

    let active = true;
    fetch(`/api/analytics/trends?days=${analyticsDays}`, { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (active) {
          setAnalytics(data);
        }
      })
      .catch(() => {
        if (active) {
          setAnalytics(null);
        }
      });

    return () => {
      active = false;
    };
  }, [location.pathname, analyticsDays]);

  useEffect(() => {
    let active = true;
    Promise.all([
      fetch("/api/alerts", { credentials: "include" }).then((response) =>
        response.ok ? response.json() : { alerts: [] },
      ),
      fetch("/api/incidents", { credentials: "include" }).then((response) =>
        response.ok ? response.json() : { incidents: [] },
      ),
    ])
      .then(([alertData, incidentData]) => {
        if (active) {
          setAlerts(alertData.alerts || []);
          setIncidents(incidentData.incidents || []);
        }
      })
      .catch(() => {
        if (active) {
          setAlerts([]);
          setIncidents([]);
        }
      });

    return () => {
      active = false;
    };
  }, [role]);

  useEffect(() => {
    let active = true;
    fetch("/api/monitoring/status", { credentials: "include" })
      .then((response) => (response.ok ? response.json() : null))
      .then((data) => {
        if (active) {
          setMonitoring(data?.monitoring || null);
        }
      })
      .catch(() => {
        if (active) {
          setMonitoring(null);
        }
      });

    return () => {
      active = false;
    };
  }, [role]);

  async function logout() {
    try {
      await fetch("/api/auth/logout", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
        credentials: "include",
      });
    } finally {
      setUser(null);
      setCsrfToken("");
      navigate("/login", { replace: true });
    }
  }

  async function monitoringAction(action) {
    try {
      const response = await fetch(`/api/monitoring/${action}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
        credentials: "include",
      });
      if (response.ok) {
        const status = await fetch("/api/monitoring/status", { credentials: "include" });
        if (status.ok) {
          const data = await status.json();
          setMonitoring(data.monitoring);
        }
      }
    } catch {
      setMonitoring((current) => current);
    }
  }

  const isAdmin = role === "ADMINISTRATOR";
  const metrics = dashboard?.metrics;
  const system = dashboard?.system;
  const metricCards = [
    ["Network devices", metrics?.total_devices],
    ["Online devices", metrics?.online_devices],
    ["Offline devices", metrics?.offline_devices],
    ["Active links", metrics?.active_links],
    ["Active incidents", metrics?.active_incidents],
    ["Recoveries", metrics?.successful_recoveries],
    ["MTTD", metrics?.mttd_ms === null || metrics?.mttd_ms === undefined ? null : `${metrics.mttd_ms} ms`],
    ["MTTR", metrics?.mttr_ms === null || metrics?.mttr_ms === undefined ? null : `${metrics.mttr_ms} ms`],
  ];
  const socSummary = dashboard?.summary;
  const socCards = [
    ["Critical alerts", socSummary?.critical_alerts],
    ["Active incidents", socSummary?.active_incidents],
    ["Open alerts", socSummary?.open_alerts],
    ["Recovered incidents", socSummary?.recovered_incidents],
  ];
  const topologyView = location.pathname.endsWith("/topology");
  const analyticsView = location.pathname.endsWith("/analytics");

  return (
    <main className="dashboard-shell">
      <aside className="dashboard-sidebar" aria-label="Primary navigation">
        <div className="dashboard-brand">
          <span className="mini-core" aria-hidden="true" />
          <strong>FRIDAY</strong>
        </div>
        <nav>
          <span className="nav-active">{isAdmin ? "Command Centre" : "SOC Overview"}</span>
          {analyticsView ? (
            <section className="analytics-workspace">
              <header className="analytics-toolbar">
                <div>
                  <p className="dashboard-kicker">HISTORICAL PERFORMANCE</p>
                  <h2>Recovery Analytics</h2>
                </div>
                <div>
                  <select
                    aria-label="Analytics date range"
                    value={analyticsDays}
                    onChange={(event) => setAnalyticsDays(event.target.value)}
                  >
                    <option value="7">Last 7 days</option>
                    <option value="30">Last 30 days</option>
                    <option value="90">Last 90 days</option>
                    <option value="365">Last year</option>
                  </select>
                  <a href="/api/reports/incidents.csv" download>Export CSV</a>
                </div>
              </header>

              <div className="analytics-grid">
                <article className="command-panel">
                  <header>
                    <div>
                      <p>Incident severity</p>
                      <h2>Distribution</h2>
                    </div>
                  </header>
                  <div className="analytics-bars">
                    {Object.entries(analytics?.severity_distribution || {}).length === 0 ? (
                      <span>No severity records</span>
                    ) : (
                      Object.entries(analytics.severity_distribution).map(([severity, count]) => (
                        <div className="analytics-bar" key={severity}>
                          <span>{severity}</span>
                          <div><i style={{ width: `${Math.max(8, count * 18)}%` }} /></div>
                          <strong>{count}</strong>
                        </div>
                      ))
                    )}
                  </div>
                </article>

                <article className="command-panel">
                  <header>
                    <div>
                      <p>Persisted incidents</p>
                      <h2>Recovery Trends</h2>
                    </div>
                  </header>
                  <div className="analytics-bars">
                    {Object.entries(analytics?.recovery_trends || {}).length === 0 ? (
                      <span>No incident trend records</span>
                    ) : (
                      Object.entries(analytics.recovery_trends).map(([date, trend]) => (
                        <div className="analytics-bar" key={date}>
                          <span>{date}</span>
                          <div><i style={{ width: `${Math.max(8, trend.incidents * 18)}%` }} /></div>
                          <strong>{trend.verified}/{trend.failed}/{trend.incidents}</strong>
                        </div>
                      ))
                    )}
                  </div>
                </article>
              </div>
            </section>
          ) : topologyView ? (
            <TopologyWorkspace isAdmin={isAdmin} />
          ) : isAdmin ? (
            <>
              <button type="button" onClick={() => navigate("/admin/topology")}>Network Topology</button>
              <span>Device Management</span>
              <span>Live Monitoring</span>
              <span>Recovery Engine</span>
              <span>Incident Management</span>
              <span>Alert Centre</span>
              <button type="button" onClick={() => navigate("/admin/analytics")}>Analytics</button>
              <span>User Management</span>
              <span>Reports</span>
              <span>System Settings</span>
              <span>Audit Logs</span>
            </>
          ) : (
            <>
              <span>Live Monitoring</span>
              <button type="button" onClick={() => navigate("/analyst/topology")}>Network Topology</button>
              <span>Threat Alerts</span>
              <span>Incident Investigation</span>
              <span>Recovery Operations</span>
              <span>Recovery History</span>
              <button type="button" onClick={() => navigate("/analyst/analytics")}>Performance Reports</button>
            </>
          )}
        </nav>
      </aside>

      <section className="dashboard-content">
        <header className="dashboard-header">
          <div>
            <p className="dashboard-kicker">FRIDAY AI / SIMULATION MODE</p>
            <h1>{isAdmin ? "Administrator Command Centre" : "Security Analyst SOC"}</h1>
          </div>
          <div className="dashboard-header-actions">
            <time className="dashboard-clock" dateTime={clock.toISOString()}>
              {clock.toLocaleString()}
            </time>
            <button className="notification-button" type="button" aria-label="Notifications">
              <span aria-hidden="true">{realtimeEventCount}</span>
            </button>
            <div className="dashboard-user">
              <div>
                <strong>{user?.username}</strong>
                <span>{isAdmin ? "Administrator" : "Security Analyst"}</span>
              </div>
              <button type="button" onClick={logout}>Logout</button>
            </div>
          </div>
        </header>

        {isAdmin ? (
          <>
            <div className="system-status-strip" aria-label="System status">
              <span><i className="status-dot" /> Mode: {system?.mode || "UNKNOWN"}</span>
              <span>Network engine: {system?.network_engine || "UNAVAILABLE"}</span>
              <span>Monitoring: {system?.monitoring || "UNAVAILABLE"}</span>
              <span>Recovery: {system?.recovery || "UNAVAILABLE"}</span>
              <span>Thread: {monitoring?.running ? "RUNNING" : "STOPPED"}</span>
            </div>

            <div className="monitoring-controls">
              <button type="button" onClick={() => monitoringAction("start")} disabled={monitoring?.running}>
                Start monitor
              </button>
              <button type="button" onClick={() => monitoringAction("check")}>
                Run check
              </button>
              <button type="button" onClick={() => monitoringAction("stop")} disabled={!monitoring?.running}>
                Stop monitor
              </button>
              <span>
                Interval {monitoring?.interval_seconds ?? "—"}s / Failure threshold {monitoring?.failure_threshold ?? "—"}
              </span>
            </div>

            <section className="metric-grid" aria-label="Network metrics">
              {metricCards.map(([label, value]) => (
                <article className="metric-card" key={label}>
                  <span>{label}</span>
                  <strong>{value === null || value === undefined ? "—" : value}</strong>
                </article>
              ))}
            </section>

            <section className="command-grid">
              <article className="command-panel topology-panel">
                <header>
                  <div>
                    <p>Live network command</p>
                    <h2>Topology</h2>
                  </div>
                  <span className="panel-mode">SIMULATION</span>
                </header>
                <div className="topology-empty">
                  <div className="dashboard-radar" aria-hidden="true"><span /></div>
                  <p>Network engine not initialized</p>
                  <small>No topology state is available.</small>
                </div>
              </article>

              <article className="command-panel activity-panel">
                <header>
                  <div>
                    <p>FRIDAY AI system activity</p>
                    <h2>Event Stream</h2>
                  </div>
                </header>
                <div className="activity-empty">
                  {alerts.length === 0 ? (
                    <>
                      <span>No recorded alerts</span>
                      <small>Alerts appear only after a detected application event.</small>
                    </>
                  ) : (
                    alerts.slice(0, 6).map((alert) => (
                      <div className="record-row" key={alert.id}>
                        <strong>{alert.title}</strong>
                        <small>{alert.severity} / {alert.status}</small>
                      </div>
                    ))
                  )}
                </div>
              </article>
            </section>
          </>
        ) : (
          <>
            <div className="system-status-strip" aria-label="SOC system status">
              <span><i className="status-dot" /> Network: {dashboard?.system?.network_health || "UNKNOWN"}</span>
              <span>Monitoring: {dashboard?.system?.monitoring || "UNAVAILABLE"}</span>
              <span>Mode: {dashboard?.system?.mode || "UNKNOWN"}</span>
              <span>Thread: {monitoring?.running ? "RUNNING" : "STOPPED"}</span>
            </div>

            <section className="metric-grid soc-grid" aria-label="SOC summary">
              {socCards.map(([label, value]) => (
                <article className="metric-card" key={label}>
                  <span>{label}</span>
                  <strong>{value === null || value === undefined ? "—" : value}</strong>
                </article>
              ))}
            </section>

            <section className="command-grid soc-command-grid">
              <article className="command-panel topology-panel">
                <header>
                  <div>
                    <p>Operational view</p>
                    <h2>Network Health</h2>
                  </div>
                  <span className="panel-mode">MONITORING OFF</span>
                </header>
                <div className="topology-empty">
                  <div className="dashboard-radar" aria-hidden="true"><span /></div>
                  <p>Network status unavailable</p>
                  <small>No monitoring observations have been recorded.</small>
                </div>
              </article>

              <article className="command-panel activity-panel">
                <header>
                  <div>
                    <p>Security operations</p>
                    <h2>Alert Queue</h2>
                  </div>
                </header>
                <div className="activity-empty">
                  {alerts.filter((alert) => alert.status !== "RESOLVED").length === 0 ? (
                    <>
                      <span>No active alerts</span>
                      <small>Alerts require actual detection data.</small>
                    </>
                  ) : (
                    alerts
                      .filter((alert) => alert.status !== "RESOLVED")
                      .slice(0, 6)
                      .map((alert) => (
                        <div className="record-row" key={alert.id}>
                          <strong>{alert.title}</strong>
                          <small>{alert.severity} / {alert.status}</small>
                        </div>
                      ))
                  )}
                </div>
              </article>
            </section>

            <section className="soc-bottom-grid">
              <article className="command-panel">
                <header>
                  <div>
                    <p>Investigation queue</p>
                    <h2>Active Incidents</h2>
                  </div>
                </header>
                <div className="activity-empty">
                  {incidents.length === 0 ? (
                    <>
                      <span>No incidents</span>
                      <small>Incident records are created only after a confirmed failure.</small>
                    </>
                  ) : (
                    incidents.slice(0, 6).map((incident) => (
                      <div className="record-row" key={incident.id}>
                        <strong>{incident.category}</strong>
                        <small>{incident.status} / {incident.affected_component_id}</small>
                      </div>
                    ))
                  )}
                </div>
              </article>
              <article className="command-panel">
                <header>
                  <div>
                    <p>Recovery operations</p>
                    <h2>Recent Recoveries</h2>
                  </div>
                </header>
                <div className="activity-empty">
                  {incidents.filter((incident) => incident.status === "RECOVERY_VERIFIED").length === 0 ? (
                    <>
                      <span>No recovery history</span>
                      <small>Verified recoveries will appear here.</small>
                    </>
                  ) : (
                    incidents
                      .filter((incident) => incident.status === "RECOVERY_VERIFIED")
                      .slice(0, 6)
                      .map((incident) => (
                        <div className="record-row" key={incident.id}>
                          <strong>{incident.affected_component_id}</strong>
                          <small>{incident.total_recovery_ms?.toFixed(3)} ms</small>
                        </div>
                      ))
                  )}
                </div>
              </article>
            </section>
          </>
        )}
      </section>
    </main>
  );
}
