import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import TopologyWorkspace from "../topology/TopologyWorkspace";
import JarvisDashboard from "./JarvisDashboard";
import { usePacketSimulation } from "./usePacketSimulation";
import "../../styles/dashboard.css";

const PacketSimulationView = lazy(() => import("./PacketSimulationView"));

async function requestJson(url, options) {
  const response = await fetch(url, {
    credentials: "include",
    ...options,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status}).`);
  }
  return data;
}

export default function DashboardShell({ role }) {
  const navigate = useNavigate();
  const location = useLocation();
  const {
    user,
    csrfToken,
    setUser,
    setCsrfToken,
    realtimeEventCount,
    realtimeSocket,
  } = useAuth();
  const [dashboard, setDashboard] = useState(null);
  const [monitoring, setMonitoring] = useState(null);
  const [monitoringObservations, setMonitoringObservations] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [incidents, setIncidents] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [recoveryMetrics, setRecoveryMetrics] = useState(null);
  const [topology, setTopology] = useState(null);
  const [demoTopologies, setDemoTopologies] = useState([]);
  const [trafficObservations, setTrafficObservations] = useState([]);
  const [mlStatus, setMlStatus] = useState(null);
  const [mlEvaluations, setMlEvaluations] = useState([]);
  const [mlPredictions, setMlPredictions] = useState([]);
  const [networkMetrics, setNetworkMetrics] = useState(null);
  const [analyticsDays, setAnalyticsDays] = useState("30");
  const [analyticsFilters, setAnalyticsFilters] = useState({
    simulation_id: "",
    source: "",
    destination: "",
    protocol: "",
    device: "",
    link: "",
    event_type: "",
  });
  const [busy, setBusy] = useState(false);
  const [pageError, setPageError] = useState("");
  const [notice, setNotice] = useState("");
  const refreshInFlightRef = useRef(null);

  const isAdmin = role === "ADMINISTRATOR";
  const basePath = isAdmin ? "/admin" : "/analyst";
  const activeSection = location.pathname.slice(basePath.length).replace(/^\/+/, "") || "overview";
  const pageTitle = {
    overview: isAdmin ? "Command Centre" : "SOC Overview",
    topology: "Network Topology",
    simulation: "Packet Simulation",
    monitoring: "Monitoring",
    alerts: "Alerts",
    incidents: "Incidents",
    recovery: "Recovery Management",
    analytics: "Recovery Analytics",
    ml: "ML Analytics",
    reports: "Reports",
    settings: "Settings",
  }[activeSection] || "Command Centre";

  const refreshData = useCallback(async () => {
    if (refreshInFlightRef.current) {
      return refreshInFlightRef.current;
    }
    const task = (async () => {
      const dashboardUrl = isAdmin ? "/api/admin/dashboard" : "/api/analyst/dashboard";
      const [dashboardData, monitoringData, monitoringObservationData, alertData, incidentData, topologyData, engineData, trafficData, mlStatusData, evaluationData, predictionData, networkMetricsData, demosData] = await Promise.all([
        requestJson(dashboardUrl),
        requestJson("/api/monitoring/status"),
        requestJson("/api/monitoring/observations?limit=100"),
        requestJson("/api/alerts"),
        requestJson("/api/incidents"),
        requestJson("/api/topology"),
        requestJson("/api/analyst/status"),
        requestJson("/api/traffic/observations?limit=100"),
        requestJson("/api/ml/status"),
        requestJson("/api/ml/evaluations?limit=20"),
        requestJson("/api/ml/predictions?limit=100"),
        requestJson("/api/network/metrics"),
        requestJson("/api/topology/demos"),
      ]);
      const currentDashboard = {
        ...dashboardData,
        system: { ...dashboardData.system, ...engineData },
        topology: topologyData,
      };
      setDashboard(currentDashboard);
      setMonitoring(monitoringData.monitoring);
      setMonitoringObservations(monitoringObservationData.observations || []);
      setAlerts(alertData.alerts || []);
      setIncidents(incidentData.incidents || []);
      setTopology(topologyData);
      setDemoTopologies(demosData.demos || []);
      setTrafficObservations(trafficData.observations || []);
      setMlStatus(mlStatusData.ml);
      setMlEvaluations(evaluationData.evaluations || []);
      setMlPredictions(predictionData.predictions || []);
      setNetworkMetrics(networkMetricsData.network);
      return currentDashboard;
    })();
    refreshInFlightRef.current = task;
    try {
      return await task;
    } finally {
      refreshInFlightRef.current = null;
    }
  }, [isAdmin]);

  useEffect(() => {
    let active = true;
    refreshData()
      .then(() => {
        if (active) setPageError("");
      })
      .catch((error) => {
        if (active) setPageError(error.message);
      });
    return () => {
      active = false;
    };
  }, [refreshData, realtimeEventCount]);

  useEffect(() => {
    if (activeSection !== "analytics") return undefined;
    let active = true;
    const params = new URLSearchParams({ days: analyticsDays });
    Object.entries(analyticsFilters).forEach(([key, value]) => {
      if (value) params.set(key, value);
    });
    requestJson(`/api/analytics/trends?${params.toString()}`)
      .then((data) => {
        if (active) setAnalytics(data);
      })
      .catch((error) => {
        if (active) setPageError(error.message);
      });
    return () => {
      active = false;
    };
  }, [activeSection, analyticsDays, analyticsFilters]);

  useEffect(() => {
    if (activeSection !== "recovery") return undefined;
    let active = true;
    requestJson("/api/recovery/metrics")
      .then((data) => {
        if (active) setRecoveryMetrics(data);
      })
      .catch((error) => {
        if (active) setPageError(error.message);
      });
    return () => {
      active = false;
    };
  }, [activeSection]);

  async function logout() {
    try {
      await requestJson("/api/auth/logout", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
    } finally {
      setUser(null);
      setCsrfToken("");
      navigate("/login", { replace: true });
    }
  }

  async function monitoringAction(action) {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson(`/api/monitoring/${action}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      if (result.monitoring) setMonitoring(result.monitoring);
      if (action === "check") {
        setMonitoringObservations(result.observations || []);
        setNotice(`Health check recorded ${result.observations?.length || 0} component observations.`);
      } else {
        setNotice(action === "start" ? "Monitoring started." : "Monitoring stopped.");
      }
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function alertAction(alertId, action) {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      await requestJson(`/api/alerts/${alertId}/${action}`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Alert ${action === "acknowledge" ? "acknowledged" : "resolved"}.`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function incidentAction(incidentId, action) {
    let options = {
      headers: { "X-CSRF-Token": csrfToken },
    };
    if (action === "close") {
      const incident = incidents.find((item) => item.id === incidentId);
      const confirmed = window.confirm(
        `Resolve incident ${incidentId}?\nSeverity: ${incident?.severity || "Unknown"}\nAffected component: ${incident?.affected_component_id || "Unknown"}\nCurrent status: ${incident?.status || "Unknown"}\n\nThis records a resolution only; it does not restore the failed component.`,
      );
      if (!confirmed) return;
      const note = window.prompt("Enter a resolution note (required):");
      if (!note?.trim()) return;
      options = {
        ...options,
        headers: { ...options.headers, "Content-Type": "application/json" },
        body: JSON.stringify({ note: note.trim() }),
      };
    }
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson(`/api/incidents/${incidentId}/${action}`, {
        method: "POST",
        ...options,
      });
      setNotice(`Incident ${incidentId}: ${result.incident.status}.`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function updateAutoResolve(enabled) {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      await requestJson("/api/settings/auto-resolve", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify({ enabled }),
      });
      setNotice(`Automatic incident resolution ${enabled ? "enabled" : "disabled"}.`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function restoreIncidentLink(incidentId) {
    const incident = incidents.find((item) => item.id === incidentId);
    const link = topology?.links?.find((item) => (
      incident?.affected_component_id === `${item.source}-${item.target}`
      || incident?.affected_component_id === `${item.target}-${item.source}`
    ));
    if (!link) {
      setPageError("The failed link for this incident could not be found in the current topology.");
      return;
    }

    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson(`/api/topology/links/${link.id}/restore`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      const recovered = result.restored_incidents?.find((item) => item.id === incidentId);
      setNotice(recovered
        ? `Link restored and incident ${incidentId} verified.`
        : `Link ${link.source} → ${link.target} restored.`);
      await refreshData();
      if (activeSection === "recovery") {
        const metrics = await requestJson("/api/recovery/metrics");
        setRecoveryMetrics(metrics);
      }
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function trainCICModel() {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson("/api/ml/train/cic-ids2017", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify({ contamination: 0.05, random_seed: 42, max_training_rows: 300000 }),
      });
      setNotice(`CIC-IDS2017 model trained: ${result.model.model_version}.`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  const refreshAfterSimulation = useCallback(async () => {
    try {
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    }
  }, [refreshData]);

  const simulation = usePacketSimulation({
    topology,
    csrfToken,
    realtimeSocket,
    user,
    onRefresh: refreshAfterSimulation,
    onError: setPageError,
    onNotice: setNotice,
  });

  async function loadDemoTopology(demoId) {
    if (!demoId) return;
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const data = await requestJson(`/api/topology/demos/${demoId}/load`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      await refreshData();
      setNotice(
        data.readiness?.ready
          ? `Loaded ${data.demo.name} (${data.topology.devices.length} devices, ${data.topology.links.length} links).`
          : `Loaded ${data.demo.name}. Readiness notes: ${(data.readiness?.issues || []).join(" ")}`,
      );
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function restoreLinkById(linkId) {
    if (!linkId) return;
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson(`/api/topology/links/${linkId}/restore`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Link #${linkId} restored${result.restored_incidents?.length ? " and incident verified." : "."}`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  const navLink = (path) => `${basePath}${path ? `/${path}` : ""}`;
  const featureContent = activeSection === "topology" ? (
    <TopologyWorkspace
      isAdmin={isAdmin}
      csrfToken={csrfToken}
      topology={topology}
      onTopologyLoaded={async () => {
        await refreshData();
      }}
      onOpenCommandCenter={() => navigate(navLink(""))}
    />
  ) : activeSection === "simulation" ? (
    <Suspense fallback={<WorkspaceLoading label="packet simulation" />}>
      <PacketSimulationView
        topology={topology}
        csrfToken={csrfToken}
        busy={busy}
        isAdmin={isAdmin}
        simulation={simulation}
        onRefresh={refreshAfterSimulation}
        onError={setPageError}
        onNotice={setNotice}
        onOpenDemoSelector={() => navigate(navLink("topology"))}
      />
    </Suspense>
  ) : activeSection === "analytics" ? (
    <AnalyticsView
      analytics={analytics}
      days={analyticsDays}
      onDaysChange={setAnalyticsDays}
      filters={analyticsFilters}
      onFiltersChange={setAnalyticsFilters}
    />
  ) : activeSection === "ml" ? (
    <MLAnalyticsView
      mlStatus={mlStatus}
      dataLoaded={Boolean(dashboard)}
      mlEvaluations={mlEvaluations}
      mlPredictions={mlPredictions}
      trafficObservations={trafficObservations}
      networkMetrics={networkMetrics}
      dataUnavailable={Boolean(pageError)}
      isAdmin={isAdmin}
      busy={busy}
      onTrainCIC={trainCICModel}
    />
  ) : activeSection === "monitoring" ? (
    <MonitoringView
      isAdmin={isAdmin}
      system={dashboard?.system}
      monitoring={monitoring}
      observations={monitoringObservations}
      busy={busy}
      onAction={monitoringAction}
      dataLoaded={Boolean(dashboard)}
      dataUnavailable={Boolean(pageError)}
    />
  ) : activeSection === "alerts" ? (
    <AlertsView alerts={alerts} busy={busy} onAction={alertAction} dataLoaded={Boolean(dashboard)} dataUnavailable={Boolean(pageError)} />
  ) : activeSection === "incidents" ? (
    <IncidentsView incidents={incidents} busy={busy} onAction={incidentAction} dataLoaded={Boolean(dashboard)} dataUnavailable={Boolean(pageError)} />
  ) : activeSection === "recovery" ? (
    <RecoveryView
      incidents={incidents}
      metrics={recoveryMetrics}
      topology={topology}
      monitoring={monitoring}
      isAdmin={isAdmin}
      autoResolveEnabled={dashboard?.system?.auto_resolve_incidents}
      busy={busy}
      onMonitoringAction={monitoringAction}
      onAutoResolveChange={updateAutoResolve}
      onIncidentAction={incidentAction}
      onRestoreLink={restoreIncidentLink}
      dataLoaded={Boolean(dashboard)}
      dataUnavailable={Boolean(pageError)}
    />
  ) : activeSection === "reports" ? (
    <ReportsView />
  ) : activeSection === "settings" && isAdmin ? (
    <SettingsView
      system={dashboard?.system}
      monitoring={monitoring}
      busy={busy}
      onAutoResolveChange={updateAutoResolve}
    />
  ) : null;

  return (
    <JarvisDashboard
      user={user}
      role={role}
      dashboard={dashboard}
      topology={topology}
      demoTopologies={demoTopologies}
      monitoring={monitoring}
      alerts={alerts}
      incidents={incidents}
      trafficObservations={trafficObservations}
      mlStatus={mlStatus}
      mlEvaluations={mlEvaluations}
      mlPredictions={mlPredictions}
      networkMetrics={networkMetrics}
      simulation={simulation}
      busy={busy}
      loading={!dashboard && !pageError}
      activeSection={activeSection}
      pageTitle={pageTitle}
      pageError={pageError}
      notice={notice}
      featureContent={featureContent}
      onNavigate={(section) => navigate(navLink(section))}
      onLogout={logout}
      onRefresh={() => refreshData().catch((error) => setPageError(error.message))}
      onMonitoringAction={monitoringAction}
      onAlertAction={alertAction}
      onIncidentAction={incidentAction}
      onLoadDemoTopology={loadDemoTopology}
      onRestoreLink={restoreLinkById}
      onAutoResolveChange={updateAutoResolve}
    />
  );
}

function WorkspaceLoading({ label }) {
  return (
    <section className="workspace-loading" role="status" aria-live="polite">
      <span className="workspace-loading__indicator" aria-hidden="true" />
      <p>Loading {label}...</p>
    </section>
  );
}

function Overview({ isAdmin, dashboard, monitoring, busy, alerts, incidents, onMonitoringAction }) {
  const metrics = dashboard?.metrics;
  const cards = isAdmin
    ? [
      ["Total devices", metrics?.total_devices],
      ["Online devices", metrics?.online_devices],
      ["Offline devices", metrics?.offline_devices],
      ["Active links", metrics?.active_links],
      ["Failed connections", metrics?.failed_links],
      ["Active incidents", metrics?.active_incidents],
      ["Open alerts", metrics?.open_alerts],
      ["Detected anomalies", metrics?.detected_anomalies],
      ["Successful recoveries", metrics?.successful_recoveries],
      ["Observations with packet counts", metrics?.packet_count_observations],
      ["Network traffic records", metrics?.traffic_observation_count],
      ["MTTD", formatMilliseconds(metrics?.mttd_ms)],
      ["MTTR", formatMilliseconds(metrics?.mttr_ms)],
    ]
    : [
      ["Critical alerts", dashboard?.summary?.critical_alerts],
      ["Active incidents", dashboard?.summary?.active_incidents],
      ["Open alerts", dashboard?.summary?.open_alerts],
      ["Recovered incidents", dashboard?.summary?.recovered_incidents],
    ];
  const topology = dashboard?.topology;
  const activity = isAdmin ? dashboard?.activity || [] : alerts;

  return (
    <>
      <SystemStatus system={dashboard?.system} monitoring={monitoring} isAdmin={isAdmin} />
      {isAdmin && (
        <MonitoringControls
          monitoring={monitoring}
          busy={busy}
          onAction={onMonitoringAction}
        />
      )}
      <section className={`metric-grid ${isAdmin ? "" : "soc-grid"}`} aria-label="Network metrics">
        {cards.map(([label, value]) => (
          <article className="metric-card" key={label}>
            <span>{label}</span>
            <strong>{value ?? "—"}</strong>
          </article>
        ))}
      </section>
      <section className="command-grid">
        <article className="command-panel topology-panel">
          <header>
            <div><p>Persisted network state</p><h2>Topology</h2></div>
            <span className="panel-mode">SIMULATION</span>
          </header>
          {topology?.devices?.length ? (
            <div className="dashboard-topology-summary">
              <p>{topology.devices.length} devices · {topology.links.length} links</p>
              <p>Primary route: {topology.primary_route?.join(" → ") || "Unavailable"}</p>
              <p>Active route: {topology.active_route?.join(" → ") || "Unavailable"}</p>
              <NavLink to={`${isAdmin ? "/admin" : "/analyst"}/topology`}>Open topology workspace</NavLink>
            </div>
          ) : (
            <EmptyState title="No network topology imported." />
          )}
        </article>
        <article className="command-panel activity-panel">
          <header><div><p>Recorded application events</p><h2>Alerts</h2></div></header>
          <div className="activity-empty">
            {activity.length === 0 ? (
                <EmptyState title="No alerts recorded." detail="Alerts appear only after a real application event." />
            ) : activity.slice(0, 6).map((alert) => (
              <div className="record-row" key={alert.id}>
                <strong>{alert.title}</strong>
                <small>{alert.severity} / {alert.status}</small>
              </div>
            ))}
          </div>
        </article>
      </section>
      {!isAdmin && (
        <section className="soc-bottom-grid">
          <RecordPanel title="Active incidents" kicker="Investigation queue" records={incidents.slice(0, 6).map((incident) => ({
            id: incident.id,
            title: incident.category,
            detail: `${incident.status} / ${incident.affected_component_id}`,
          }))} empty="No network incidents recorded." />
          <RecordPanel title="Verified recoveries" kicker="Recovery history" records={incidents
            .filter((incident) => incident.status === "RECOVERY_VERIFIED")
            .slice(0, 6)
            .map((incident) => ({
              id: incident.id,
              title: incident.affected_component_id,
              detail: formatMilliseconds(incident.total_recovery_ms),
            }))} empty="No verified recoveries." />
        </section>
      )}
    </>
  );
}

function SystemStatus({ system, monitoring, isAdmin }) {
  return (
    <div className="system-status-strip" aria-label="System status">
      <span><i className="status-dot" /> Mode: {system?.mode || "UNAVAILABLE"}</span>
      <span>Network health: {system?.network_health || "UNKNOWN"}</span>
      <span>Network engine: {system?.network_engine || system?.network_health || "UNAVAILABLE"}</span>
      <span>Monitoring: {system?.monitoring || "UNAVAILABLE"}</span>
      {isAdmin && <span>Recovery: {system?.recovery || "UNAVAILABLE"}</span>}
      <span>Thread: {monitoring?.running ? "RUNNING" : monitoring ? "STOPPED" : "UNAVAILABLE"}</span>
    </div>
  );
}

function MonitoringControls({ monitoring, busy, onAction, isAdmin = true }) {
  return (
    <div className="monitoring-controls">
      {isAdmin && (
        <>
          <button type="button" onClick={() => onAction("start")} disabled={busy || monitoring?.running}>Start monitoring</button>
          <button type="button" onClick={() => onAction("stop")} disabled={busy || !monitoring?.running}>Stop monitoring</button>
        </>
      )}
      <button type="button" onClick={() => onAction("check")} disabled={busy}>Run health check</button>
      <span>
        Interval {monitoring?.interval_seconds ?? "—"}s / Failure threshold {monitoring?.failure_threshold ?? "—"}
      </span>
      {monitoring?.last_error && <span className="monitoring-error">Worker error: {monitoring.last_error}</span>}
    </div>
  );
}

function MonitoringView({ isAdmin, system, monitoring, observations, busy, onAction, dataLoaded, dataUnavailable }) {
  return (
    <section className="dashboard-page">
      <SystemStatus system={system} monitoring={monitoring} isAdmin={isAdmin} />
      <MonitoringControls monitoring={monitoring} busy={busy} onAction={onAction} isAdmin={isAdmin} />
      {monitoring?.last_error && <div className="dashboard-message dashboard-error" role="alert">{monitoring.last_error}</div>}
      <RecordPanel
        title="Latest health-check observations"
        kicker="Persisted monitoring results"
        records={observations.map((observation) => ({
          id: observation.id,
          title: `${observation.component_type} · ${observation.component_id}`,
          detail: `${observation.status} · ${observation.observed_at}`,
        }))}
        empty="No monitoring observations recorded."
        loading={!dataLoaded}
        unavailable={dataUnavailable}
      />
    </section>
  );
}

function AlertsView({ alerts, busy, onAction, dataLoaded, dataUnavailable }) {
  return (
    <RecordPanel
      title="Alert queue"
      kicker="Persisted detections"
      records={alerts.map((alert) => ({
        id: alert.id,
        title: alert.title,
        detail: `${alert.severity} · ${alert.status} · ${alert.affected_component}`,
        description: alert.description,
        actions: alert.status === "OPEN"
          ? [{ label: "Acknowledge", action: "acknowledge" }, { label: "Resolve", action: "resolve" }]
          : alert.status !== "RESOLVED"
            ? [{ label: "Resolve", action: "resolve" }]
            : [],
      }))}
      empty="No alerts recorded."
      busy={busy}
      onAction={onAction}
      loading={!dataLoaded}
      unavailable={dataUnavailable}
    />
  );
}

function IncidentsView({ incidents, busy, onAction, dataLoaded, dataUnavailable }) {
  return (
    <RecordPanel
      title="Incident investigation"
      kicker="Confirmed application events"
      records={incidents.map((incident) => ({
        id: incident.id,
        title: `${incident.category} · ${incident.affected_component_id}`,
        detail: `${incident.severity} · ${incident.status} · ${incident.created_at}`,
        description: incident.active_route
          ? `Active route: ${incident.active_route.join(" → ")}${incident.resolution ? ` · Resolution (${incident.resolution.method}): ${incident.resolution.note}` : ""}`
          : `No active alternate route was recorded.${incident.resolution ? ` · Resolution (${incident.resolution.method}): ${incident.resolution.note}` : ""}`,
        actions: [
          ...(["RECOVERING", "RECOVERY_FAILED"].includes(incident.status)
            ? [{ label: "Verify recovery", action: "verify" }]
            : []),
          ...(["ALERT_GENERATED", "RECOVERY_FAILED", "FAILURE_CONFIRMED", "UNRESOLVED", "RECOVERY_VERIFIED", "ADMINISTRATOR_INVESTIGATION"].includes(incident.status)
            ? [{ label: "Resolve incident", action: "close" }]
            : []),
        ],
      }))}
      empty="No network incidents recorded."
      busy={busy}
      onAction={onAction}
      loading={!dataLoaded}
      unavailable={dataUnavailable}
    />
  );
}

function RecoveryView({
  incidents,
  metrics,
  topology,
  monitoring,
  isAdmin,
  autoResolveEnabled,
  busy,
  onMonitoringAction,
  onAutoResolveChange,
  onIncidentAction,
  onRestoreLink,
  dataLoaded,
  dataUnavailable,
}) {
  const records = incidents.map((incident) => {
    const link = topology?.links?.find((item) => (
      incident.affected_component_id === `${item.source}-${item.target}`
      || incident.affected_component_id === `${item.target}-${item.source}`
    ));
    const actions = [];
    if (["RECOVERING", "RECOVERY_FAILED"].includes(incident.status)) {
      actions.push({ label: "Verify recovery", action: "verify" });
    }
    if (["ALERT_GENERATED", "RECOVERY_FAILED", "FAILURE_CONFIRMED", "UNRESOLVED", "RECOVERY_VERIFIED", "ADMINISTRATOR_INVESTIGATION"].includes(incident.status)) {
      actions.push({ label: "Resolve incident", action: "close" });
    }
    if (
      isAdmin
      && incident.affected_component_type === "LINK"
      && link
      && ["FAILURE_CONFIRMED", "RECOVERY_FAILED", "RECOVERING", "UNRESOLVED", "OFFLINE", "FAILED"].includes(link.status?.toUpperCase())
    ) {
      actions.unshift({ label: "Restore failed link", action: "restore-link" });
    }
    return {
      id: incident.id,
      title: `${incident.affected_component_id} · ${incident.status}`,
      detail: `Detected ${formatMilliseconds(incident.detection_ms)} · Verified ${formatMilliseconds(incident.recovery_verification_ms)} · Total ${formatMilliseconds(incident.total_recovery_ms)}`,
      description: incident.backup_route
        ? `Alternate route: ${incident.backup_route.join(" → ")}`
        : "No alternate route was recorded.",
      actions,
    };
  });

  return (
    <section className="dashboard-page">
      <article className="command-panel recovery-mode-panel">
        <header><div><p>MONITORING AND FAILOVER</p><h2>Automatic recovery</h2></div></header>
        <p>When monitoring is running, FRIDAY detects failures, activates an available alternate route, and verifies connectivity. Automatic incident closure is controlled separately below.</p>
        <p role="status"><strong>Monitoring {monitoring?.running ? "is running" : "is stopped"}.</strong> {monitoring?.running ? "Automatic failure detection is active." : "Start monitoring to enable automatic failure detection."}</p>
        <MonitoringControls
          monitoring={monitoring}
          busy={busy}
          onAction={onMonitoringAction}
          isAdmin={isAdmin}
        />
        {isAdmin && (
          <div className="settings-toggle recovery-auto-resolve">
            <div>
              <strong>Automatically resolve verified incidents</strong>
              <p>Incidents close automatically only after recovery verification succeeds.</p>
            </div>
            <button
              type="button"
              aria-pressed={Boolean(autoResolveEnabled)}
              disabled={busy}
              onClick={() => onAutoResolveChange(!autoResolveEnabled)}
            >
              {autoResolveEnabled ? "ON" : "OFF"}
            </button>
          </div>
        )}
      </article>
      <article className="command-panel recovery-mode-panel">
        <header><div><p>OPERATOR CONTROL</p><h2>Manual recovery</h2></div></header>
        <p>Restore a failed link, verify recovery with ICMP, then resolve the incident with a note when appropriate. Link restoration is available to administrators.</p>
      </article>
      <div className="metric-grid soc-grid">
        {[
          ["MTTD", formatMilliseconds(metrics?.mttd_ms)],
          ["MTTR", formatMilliseconds(metrics?.mttr_ms)],
          ["Successful recoveries", metrics?.successful_recoveries],
          ["Failed recoveries", metrics?.failed_recoveries],
        ].map(([label, value]) => (
          <article className="metric-card" key={label}><span>{label}</span><strong>{value ?? "—"}</strong></article>
        ))}
      </div>
      <RecordPanel
        title="Recovery actions and timeline"
        kicker="Verified recovery and incident controls"
        records={records}
        empty="No incidents are available for recovery. Inject a simulated failure to begin."
        busy={busy}
        onAction={(incidentId, action) => (
          action === "restore-link"
            ? onRestoreLink(incidentId)
            : onIncidentAction(incidentId, action)
        )}
        loading={!dataLoaded}
        unavailable={dataUnavailable}
      />
    </section>
  );
}

function AnalyticsView({ analytics, days, onDaysChange, filters, onFiltersChange }) {
  const severity = Object.entries(analytics?.severity_distribution || {});
  const trends = Object.entries(analytics?.recovery_trends || {});
  return (
    <section className="analytics-workspace">
      <header className="analytics-toolbar">
        <div><p className="dashboard-kicker">HISTORICAL PERFORMANCE</p><h2>Recovery Analytics</h2></div>
        <div>
          <label className="visually-hidden" htmlFor="analytics-days">Analytics date range</label>
          <select id="analytics-days" value={days} onChange={(event) => onDaysChange(event.target.value)}>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
            <option value="365">Last year</option>
          </select>
          {[
            ["simulation_id", "Simulation ID"],
            ["source", "Source device"],
            ["destination", "Destination device"],
            ["protocol", "Protocol"],
            ["device", "Device"],
            ["link", "Link ID"],
            ["event_type", "Event type"],
          ].map(([key, label]) => (
            <input
              key={key}
              aria-label={label}
              placeholder={label}
              value={filters[key]}
              onChange={(event) => onFiltersChange((current) => ({
                ...current,
                [key]: event.target.value,
              }))}
            />
          ))}
          <a href="/api/reports/incidents.csv" download>Export CSV</a>
        </div>
      </header>
      <div className="analytics-grid">
        <article className="command-panel">
          <header><div><p>Persisted packet performance</p><h2>Global metrics</h2></div></header>
          <dl className="analytics-metrics">
            <div><dt>Total packets</dt><dd>{analytics?.global?.total_packets ?? "—"}</dd></div>
            <div><dt>Delivered</dt><dd>{analytics?.global?.delivered_packets ?? "—"}</dd></div>
            <div><dt>Dropped</dt><dd>{analytics?.global?.dropped_packets ?? "—"}</dd></div>
            <div><dt>Delivery ratio</dt><dd>{analytics?.global?.packet_delivery_ratio_pct ?? "—"}%</dd></div>
            <div><dt>Packet loss</dt><dd>{analytics?.global?.packet_loss_pct ?? "—"}%</dd></div>
            <div><dt>Throughput</dt><dd>{analytics?.global?.throughput_bps ?? "—"} bps</dd></div>
            <div><dt>Average latency</dt><dd>{analytics?.global?.average_latency_ms ?? "—"} ms</dd></div>
            <div><dt>Congestion events</dt><dd>{analytics?.global?.congestion_events ?? "—"}</dd></div>
          </dl>
        </article>
        <article className="command-panel">
          <header><div><p>Persisted packet events</p><h2>Protocol Distribution</h2></div></header>
          <AnalyticsBars
            entries={Object.entries(analytics?.protocol_distribution || {})}
            value={(count) => count}
            empty="No protocol records."
          />
        </article>
        <article className="command-panel">
          <header><div><p>Incident severity</p><h2>Distribution</h2></div></header>
          <AnalyticsBars entries={severity} value={(count) => count} empty="No severity records." />
        </article>
        <article className="command-panel">
          <header><div><p>Persisted incidents</p><h2>Recovery Trends</h2></div></header>
          <AnalyticsBars
            entries={trends}
            value={(trend) => trend.incidents}
            renderValue={(trend) => `${trend.verified}/${trend.failed}/${trend.incidents}`}
            empty="No incident trend records."
          />
        </article>
      </div>
    </section>
  );
}

function AnalyticsBars({ entries, value, renderValue, empty }) {
  const maximum = Math.max(1, ...entries.map(([, item]) => value(item)));
  return (
    <div className="analytics-bars">
      {!entries.length ? <span>{empty}</span> : entries.map(([label, item]) => (
        <div className="analytics-bar" key={label}>
          <span>{label}</span>
          <div><i style={{ width: `${Math.max(4, value(item) / maximum * 100)}%` }} /></div>
          <strong>{renderValue ? renderValue(item) : value(item)}</strong>
        </div>
      ))}
    </div>
  );
}

function MLAnalyticsView({ mlStatus, mlEvaluations, mlPredictions, trafficObservations, networkMetrics, isAdmin, busy, onTrainCIC, dataLoaded, dataUnavailable }) {
  const latest = mlStatus?.last_evaluation || mlEvaluations[0] || null;
  const observationRecords = trafficObservations.map((observation) => ({
    id: observation.id,
    title: `${observation.source_type} observation`,
    detail: `${observation.collection_status} · ${observation.observed_at}`,
    description: observation.packets_sent != null || observation.packets_received != null
      ? `${observation.packets_sent ?? "N/A"} packets sent · ${observation.packets_received ?? "N/A"} received`
      : "Packet counts were not recorded for this observation.",
  }));
  return (
    <section className="analytics-workspace">
      <header className="analytics-toolbar">
        <div><p className="dashboard-kicker">ISOLATION FOREST</p><h2>ML Analytics</h2></div>
        <div>
          {isAdmin && <button type="button" disabled={busy} onClick={onTrainCIC}>Train CIC-IDS2017 model</button>}
          <span className="simulation-indicator">{mlStatus?.status || "MODEL NOT TRAINED"}</span>
        </div>
      </header>
      <div className="analytics-grid">
        <article className="command-panel">
          <header><div><p>Model status</p><h2>{mlStatus?.model_version || "MODEL NOT TRAINED"}</h2></div></header>
          <dl>
            <div><dt>Observations</dt><dd>{dataLoaded ? trafficObservations.length : "—"}</dd></div>
            <div><dt>Predictions</dt><dd>{dataLoaded ? mlPredictions.length : "—"}</dd></div>
            <div><dt>Anomalies</dt><dd>{dataLoaded ? mlPredictions.filter((item) => item.classification === "ANOMALOUS").length : "—"}</dd></div>
            <div><dt>Dataset</dt><dd>{mlStatus?.dataset_name || "Not trained"}</dd></div>
          <div><dt>Records processed</dt><dd>{mlStatus?.rows_processed ?? "INSUFFICIENT DATA"}</dd></div>
          <div><dt>Normal / attack</dt><dd>{mlStatus?.normal_records != null && mlStatus?.attack_records != null ? `${mlStatus.normal_records} / ${mlStatus.attack_records}` : "INSUFFICIENT DATA"}</dd></div>
          <div><dt>Rejected / duplicates</dt><dd>{mlStatus?.rows_rejected != null ? `${mlStatus.rows_rejected} / ${mlStatus.dataset_metadata?.duplicates_removed ?? "—"}` : "INSUFFICIENT DATA"}</dd></div>
          <div><dt>Last trained</dt><dd>{mlStatus?.trained_at ? new Date(mlStatus.trained_at).toLocaleString() : "Not trained"}</dd></div>
          </dl>
        </article>
        <article className="command-panel">
          <header><div><p>Latest evaluation</p><h2>{latest ? "AVAILABLE" : "EVALUATION NOT AVAILABLE"}</h2></div></header>
          {latest ? (
            <dl>
              <div><dt>Accuracy</dt><dd>{latest.accuracy ?? "—"}</dd></div>
              <div><dt>Precision</dt><dd>{latest.precision ?? "—"}</dd></div>
              <div><dt>Recall</dt><dd>{latest.recall ?? "—"}</dd></div>
              <div><dt>F1</dt><dd>{latest.f1_score ?? "—"}</dd></div>
              <div><dt>False-positive rate</dt><dd>{latest.false_positive_rate ?? "—"}</dd></div>
              <div><dt>Detection rate</dt><dd>{latest.detection_rate ?? "—"}</dd></div>
              <div><dt>Confusion matrix</dt><dd>{Array.isArray(latest.confusion_matrix) ? JSON.stringify(latest.confusion_matrix) : "—"}</dd></div>
            </dl>
          ) : (
            <p>No labelled evaluation has been persisted.</p>
          )}
        </article>
        <article className="command-panel">
          <header><div><p>Network performance</p><h2>Measured values</h2></div></header>
          <dl>
            <div><dt>Packet loss</dt><dd>{networkMetrics?.packet_loss_pct ?? "INSUFFICIENT DATA"}</dd></div>
            <div><dt>Downtime</dt><dd>{networkMetrics?.downtime_ms != null ? `${networkMetrics.downtime_ms} ms` : "INSUFFICIENT DATA"}</dd></div>
            <div><dt>Availability</dt><dd>{networkMetrics?.availability_pct != null ? `${networkMetrics.availability_pct}%` : "INSUFFICIENT DATA"}</dd></div>
            <div><dt>Recovery time</dt><dd>{networkMetrics?.recovery_time_ms != null ? `${networkMetrics.recovery_time_ms} ms` : "INSUFFICIENT DATA"}</dd></div>
          </dl>
        </article>
      </div>
      <RecordPanel
        title="Traffic observations"
        kicker="Persisted source records"
        records={observationRecords}
        empty="No traffic observations with packet counts available."
        loading={!dataLoaded}
        unavailable={dataUnavailable}
      />
    </section>
  );
}

function ReportsView() {
  return (
    <section className="command-panel report-panel">
      <header><div><p>Export persisted records</p><h2>Incident reports</h2></div></header>
      <p>Download a CSV containing incident status and recorded detection, failover, and recovery timings.</p>
      <a href="/api/reports/incidents.csv" download>Download incident CSV</a>
    </section>
  );
}

function SettingsView({ system, monitoring, busy, onAutoResolveChange }) {
  return (
    <section className="command-panel settings-panel">
      <header><div><p>Application configuration</p><h2>Runtime status</h2></div></header>
      <dl>
        <div><dt>Network mode</dt><dd>{system?.mode || "Unavailable"}</dd></div>
        <div><dt>Engine</dt><dd>{system?.network_engine || "Unavailable"}</dd></div>
        <div><dt>Monitoring interval</dt><dd>{monitoring?.interval_seconds ?? "Unavailable"} seconds</dd></div>
        <div><dt>Failure threshold</dt><dd>{monitoring?.failure_threshold ?? "Unavailable"} checks</dd></div>
      </dl>
      <div className="settings-toggle">
        <div>
          <strong>Auto Resolve Incidents</strong>
          <p>Resolve incidents only after monitoring verifies the active route across consecutive checks.</p>
        </div>
        <button
          type="button"
          aria-pressed={Boolean(system?.auto_resolve_incidents)}
          disabled={busy}
          onClick={() => onAutoResolveChange(!system?.auto_resolve_incidents)}
        >
          {system?.auto_resolve_incidents ? "ON" : "OFF"}
        </button>
      </div>
      <p>Physical network control is not configured. Changes in this workspace affect simulation state only.</p>
    </section>
  );
}

function RecordPanel({ title, kicker, records, empty, busy, onAction, loading = false, unavailable = false }) {
  return (
    <article className="command-panel record-panel">
      <header><div><p>{kicker}</p><h2>{title}</h2></div></header>
      <div className="record-list">
        {unavailable ? <EmptyState title="Data unavailable." /> : loading ? <EmptyState title="Loading persisted records…" /> : records.length === 0 ? <EmptyState title={empty} /> : records.map((record) => (
          <div className="record-item" key={record.id}>
            <div>
              <strong>{record.title}</strong>
              {record.detail && <small>{record.detail}</small>}
              {record.description && <p>{record.description}</p>}
            </div>
            {record.actions?.length > 0 && (
              <div className="record-actions">
                {record.actions.map(({ label, action }) => (
                  <button
                    type="button"
                    key={action}
                    disabled={busy}
                    onClick={() => onAction(record.id, action)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </article>
  );
}

function EmptyState({ title, detail }) {
  return <div className="empty-state"><strong>{title}</strong>{detail && <small>{detail}</small>}</div>;
}

function formatMilliseconds(value) {
  return value === null || value === undefined ? "—" : `${value} ms`;
}
