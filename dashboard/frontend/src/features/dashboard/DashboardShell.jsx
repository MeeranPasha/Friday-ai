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
  const [simulationRuns, setSimulationRuns] = useState([]);
  const [preferences, setPreferences] = useState(null);
  const [diagnostics, setDiagnostics] = useState(null);
  const [analyticsDays, setAnalyticsDays] = useState("30");
  const [analyticsFilters, setAnalyticsFilters] = useState({
    network_id: "",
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
      const [dashboardData, monitoringData, monitoringObservationData, alertData, incidentData, topologyData, engineData, trafficData, mlStatusData, evaluationData, predictionData, networkMetricsData, demosData, runsData, prefsData] = await Promise.all([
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
        requestJson("/api/simulation/runs?limit=30").catch(() => ({ runs: [] })),
        requestJson("/api/settings/preferences").catch(() => ({ preferences: null })),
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
      setSimulationRuns(runsData.runs || []);
      if (prefsData?.preferences) setPreferences(prefsData.preferences);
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

  async function markAllAlertsRead() {
    setBusy(true);
    setPageError("");
    try {
      const result = await requestJson("/api/alerts/mark-all-read", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Marked ${result.acknowledged || 0} alert(s) as read.`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function clearResolvedAlerts() {
    setBusy(true);
    setPageError("");
    try {
      const result = await requestJson("/api/alerts/clear-resolved", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Cleared ${result.cleared || 0} resolved alert(s).`);
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function triggerAutoRestore() {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson("/api/recovery/auto-restore", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Automatic restoration attempted: ${result.restored} restored, ${result.failed} failed.`);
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

  useEffect(() => {
    if (activeSection !== "settings") return undefined;
    let active = true;
    requestJson("/api/diagnostics")
      .then((data) => {
        if (active) setDiagnostics(data);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [activeSection]);

  async function savePreferences(nextPrefs) {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson("/api/settings/preferences", {
        method: "PUT",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify(nextPrefs),
      });
      setPreferences(result.preferences);
      setNotice("System preferences saved persistently.");
      await refreshData();
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function changeAccountPassword(currentPassword, newPassword) {
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson("/api/auth/change-password", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setNotice(result.message || "Password updated.");
    } catch (error) {
      setPageError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function restoreDeviceById(deviceDbId) {
    if (!deviceDbId) return;
    if (!window.confirm("Restore this failed device and its connected links, then verify connectivity?")) return;
    setBusy(true);
    setPageError("");
    setNotice("");
    try {
      const result = await requestJson(`/api/topology/devices/${deviceDbId}/restore`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setNotice(`Device ${result.device?.name || deviceDbId} restored and connectivity verified.`);
      await refreshData();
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
      demoTopologies={demoTopologies}
      simulation={simulation}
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
      onRestoreDevice={restoreDeviceById}
      onAutoRestore={triggerAutoRestore}
      dataLoaded={Boolean(dashboard)}
      dataUnavailable={Boolean(pageError)}
    />
  ) : activeSection === "reports" ? (
    <ReportsView
      demoTopologies={demoTopologies}
      simulationRuns={simulationRuns}
      onError={setPageError}
    />
  ) : activeSection === "settings" && isAdmin ? (
    <SettingsView
      user={user}
      system={dashboard?.system}
      monitoring={monitoring}
      preferences={preferences}
      diagnostics={diagnostics}
      socketConnected={Boolean(realtimeSocket?.connected)}
      demoTopologies={demoTopologies}
      busy={busy}
      onAutoResolveChange={updateAutoResolve}
      onSavePreferences={savePreferences}
      onChangePassword={changeAccountPassword}
      onRefreshDiagnostics={() => requestJson("/api/diagnostics").then(setDiagnostics).catch(() => {})}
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
      onMarkAllAlertsRead={markAllAlertsRead}
      onClearResolvedAlerts={clearResolvedAlerts}
      onIncidentAction={incidentAction}
      onLoadDemoTopology={loadDemoTopology}
      onRestoreLink={restoreLinkById}
      onRestoreDevice={restoreDeviceById}
      onAutoResolveChange={updateAutoResolve}
      preferences={preferences}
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
  onRestoreDevice,
  onAutoRestore,
  dataLoaded,
  dataUnavailable,
}) {
  const failedDevices = (topology?.devices || []).filter((d) =>
    ["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"].includes(String(d.status).toUpperCase()),
  );
  const failedLinks = (topology?.links || []).filter((l) =>
    ["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"].includes(String(l.status).toUpperCase())
    || ["DOWN", "SHUTDOWN"].includes(String(l.administrative_state).toUpperCase()),
  );
  const inProgressCount = incidents.filter((i) => i.status === "RECOVERING").length;
  const verifiedCount = incidents.filter((i) => ["RECOVERY_VERIFIED", "INCIDENT_CLOSED"].includes(i.status)).length;
  const failedCount = incidents.filter((i) => i.status === "RECOVERY_FAILED").length;
  const pendingVerifyCount = incidents.filter((i) => ["FAILURE_CONFIRMED", "ALERT_GENERATED", "RECOVERING"].includes(i.status)).length;

  const records = incidents.map((incident) => {
    const link = topology?.links?.find((item) => (
      incident.affected_component_id === `${item.source}-${item.target}`
      || incident.affected_component_id === `${item.target}-${item.source}`
    ));
    const device = topology?.devices?.find((item) => item.device_id === incident.affected_component_id);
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
    if (
      isAdmin
      && incident.affected_component_type === "DEVICE"
      && device
      && ["FAILURE_CONFIRMED", "RECOVERY_FAILED", "RECOVERING", "UNRESOLVED", "OFFLINE", "FAILED"].includes(device.status?.toUpperCase())
    ) {
      actions.unshift({ label: "Restore failed device", action: `restore-device:${device.id}` });
    }
    return {
      id: incident.id,
      title: `#${incident.id} · ${incident.affected_component_id} · ${incident.status}`,
      detail: `Mode: ${monitoring?.running ? "AUTO" : "MANUAL"} · Detected ${formatMilliseconds(incident.detection_ms)} · Verified ${formatMilliseconds(incident.recovery_verification_ms)} · Total ${formatMilliseconds(incident.total_recovery_ms)}`,
      description: incident.backup_route
        ? `Alternate route: ${incident.backup_route.join(" → ")}${incident.resolution ? ` · Outcome: ${incident.resolution.method}` : ""}`
        : `No alternate route was recorded.${incident.resolution ? ` · Outcome: ${incident.resolution.method}` : ""}`,
      actions,
    };
  });

  return (
    <section className="dashboard-page">
      <div className="metric-grid soc-grid">
        {[
          ["Recovery Mode", monitoring?.running ? "AUTOMATIC" : "MANUAL"],
          ["Failed Devices", failedDevices.length],
          ["Failed Connections", failedLinks.length],
          ["In Progress", inProgressCount],
          ["Verification Pending", pendingVerifyCount],
          ["Recovery Completed", verifiedCount],
          ["Recovery Failed", failedCount],
          ["MTTR", formatMilliseconds(metrics?.mttr_ms)],
        ].map(([label, value]) => (
          <article className="metric-card" key={label}><span>{label}</span><strong>{value ?? "—"}</strong></article>
        ))}
      </div>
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
        {failedDevices.length > 0 && onAutoRestore && (
          <div className="record-actions" style={{ marginTop: 10 }}>
            <button type="button" disabled={busy} onClick={onAutoRestore}>
              Run Automatic Device Restoration ({failedDevices.length})
            </button>
          </div>
        )}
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
        <p>Restore a failed device or link, verify recovery with ICMP, then resolve the incident with a note when appropriate. Component restoration is available to administrators.</p>
      </article>
      <RecordPanel
        title="Recovery actions and history"
        kicker="Verified recovery and incident controls"
        records={records}
        empty="No incidents are available for recovery. Inject a simulated failure to begin."
        busy={busy}
        onAction={(incidentId, action) => {
          if (action === "restore-link") return onRestoreLink(incidentId);
          if (action.startsWith("restore-device:")) return onRestoreDevice?.(Number(action.split(":")[1]));
          return onIncidentAction(incidentId, action);
        }}
        loading={!dataLoaded}
        unavailable={dataUnavailable}
      />
    </section>
  );
}

function AnalyticsView({ analytics, days, onDaysChange, filters, onFiltersChange, demoTopologies = [], simulation = null }) {
  const severity = Object.entries(analytics?.severity_distribution || {});
  const trends = Object.entries(analytics?.recovery_trends || {});
  const deviceDist = Object.entries(analytics?.device_health_distribution || {});
  const linkDist = Object.entries(analytics?.link_health_distribution || {});
  const netSum = analytics?.network_summary || {};
  const simSum = analytics?.simulation_summary || {};
  const failSum = analytics?.failure_summary || {};
  const recSum = analytics?.recovery_summary || {};
  const runStats = simulation?.runStats;

  return (
    <section className="analytics-workspace">
      <header className="analytics-toolbar">
        <div><p className="dashboard-kicker">HISTORICAL &amp; LIVE TELEMETRY</p><h2>Network Operations Analytics</h2></div>
        <div>
          <label className="visually-hidden" htmlFor="analytics-days">Analytics date range</label>
          <select id="analytics-days" value={days} onChange={(event) => onDaysChange(event.target.value)}>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
            <option value="365">Last year</option>
          </select>
          <select
            aria-label="Filter by network"
            value={filters.network_id || ""}
            onChange={(event) => onFiltersChange((current) => ({ ...current, network_id: event.target.value }))}
          >
            <option value="">All Networks</option>
            {demoTopologies.map((demo) => (
              <option key={demo.id} value={`demo:${demo.id}`}>{demo.name}</option>
            ))}
          </select>
          {[
            ["simulation_id", "Simulation ID"],
            ["source", "Source device"],
            ["destination", "Destination device"],
            ["protocol", "Protocol"],
          ].map(([key, label]) => (
            <input
              key={key}
              aria-label={label}
              placeholder={label}
              value={filters[key] || ""}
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
          <header><div><p>Active topology state</p><h2>Network Analytics</h2></div></header>
          <dl className="analytics-metrics">
            <div><dt>Total devices</dt><dd>{netSum.total_devices ?? "—"}</dd></div>
            <div><dt>Healthy devices</dt><dd>{netSum.healthy_devices ?? "—"}</dd></div>
            <div><dt>Degraded devices</dt><dd>{netSum.degraded_devices ?? "—"}</dd></div>
            <div><dt>Failed devices</dt><dd>{netSum.failed_devices ?? "—"}</dd></div>
            <div><dt>Total connections</dt><dd>{netSum.total_links ?? "—"}</dd></div>
            <div><dt>Healthy connections</dt><dd>{netSum.healthy_links ?? "—"}</dd></div>
            <div><dt>Failed connections</dt><dd>{netSum.failed_links ?? "—"}</dd></div>
          </dl>
        </article>
        <article className="command-panel">
          <header><div><p>Historical vs Current Run</p><h2>Packet Analytics</h2></div></header>
          <dl className="analytics-metrics">
            <div><dt>Historical sent</dt><dd>{analytics?.global?.total_packets ?? "—"}</dd></div>
            <div><dt>Historical delivered</dt><dd>{analytics?.global?.delivered_packets ?? "—"}</dd></div>
            <div><dt>Historical failed / dropped</dt><dd>{analytics?.global?.dropped_packets ?? "—"}</dd></div>
            <div><dt>Delivery success rate</dt><dd>{analytics?.global?.packet_delivery_ratio_pct != null ? `${analytics.global.packet_delivery_ratio_pct}%` : "—"}</dd></div>
            <div><dt>Current run sent / ok</dt><dd>{runStats ? `${runStats.sent} / ${runStats.delivered}` : "No active run"}</dd></div>
            <div><dt>Current run transit / fail</dt><dd>{runStats ? `${runStats.inTransit} / ${runStats.failed + runStats.dropped}` : "—"}</dd></div>
            <div><dt>Throughput / Latency</dt><dd>{analytics?.global?.throughput_bps ?? "—"} bps · {analytics?.global?.average_latency_ms ?? "—"} ms</dd></div>
          </dl>
        </article>
        <article className="command-panel">
          <header><div><p>Execution lifecycle</p><h2>Simulation &amp; Failure Analytics</h2></div></header>
          <dl className="analytics-metrics">
            <div><dt>Total runs</dt><dd>{simSum.total_runs ?? "—"}</dd></div>
            <div><dt>Completed / Failed</dt><dd>{simSum.completed_runs ?? 0} / {simSum.failed_runs ?? 0}</dd></div>
            <div><dt>Stopped / Active</dt><dd>{simSum.stopped_runs ?? 0} / {simSum.active_runs ?? 0}</dd></div>
            <div><dt>Router / Device failures</dt><dd>{failSum.router_failures ?? 0} / {failSum.device_failures ?? 0}</dd></div>
            <div><dt>Link failures</dt><dd>{failSum.link_failures ?? 0}</dd></div>
            <div><dt>Manual / Auto recoveries</dt><dd>{recSum.manual_attempts ?? 0} / {recSum.automatic_attempts ?? 0}</dd></div>
            <div><dt>Verified / Avg MTTR</dt><dd>{recSum.successful_recoveries ?? 0} · {recSum.avg_recovery_ms != null ? `${recSum.avg_recovery_ms} ms` : "—"}</dd></div>
          </dl>
        </article>
        <article className="command-panel">
          <header><div><p>Active topology breakdown</p><h2>Device &amp; Link Health</h2></div></header>
          <AnalyticsBars entries={[...deviceDist.map(([k, v]) => [`DEV:${k}`, v]), ...linkDist.map(([k, v]) => [`LNK:${k}`, v])]} value={(count) => count} empty="No topology loaded." />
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
          <header><div><p>Incident severity</p><h2>Incident Trends</h2></div></header>
          <AnalyticsBars entries={severity} value={(count) => count} empty="No severity records." />
        </article>
        <article className="command-panel">
          <header><div><p>Persisted incidents</p><h2>Recovery Outcomes</h2></div></header>
          <AnalyticsBars
            entries={trends}
            value={(trend) => trend.incidents}
            renderValue={(trend) => `${trend.verified} ok / ${trend.failed} fail (${trend.incidents})`}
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

const REPORT_CATALOG = [
  ["topology", "Network Topology Report"],
  ["device_health", "Device Health Report"],
  ["connection_health", "Connection Health Report"],
  ["packet_simulation", "Packet Simulation Report"],
  ["packet_delivery", "Packet Delivery and Drop Report"],
  ["network_failure", "Network Failure Report"],
  ["recovery_operations", "Recovery Operations Report"],
  ["incident_history", "Incident History Report"],
  ["simulation_run", "Simulation Run Report"],
];

function ReportsView({ demoTopologies = [], simulationRuns = [], onError }) {
  const [reportType, setReportType] = useState("incident_history");
  const [networkId, setNetworkId] = useState("");
  const [simulationId, setSimulationId] = useState("");
  const [days, setDays] = useState("30");
  const [statusFilter, setStatusFilter] = useState("");
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState(false);

  const queryParams = new URLSearchParams({ type: reportType, days });
  if (networkId) queryParams.set("network_id", networkId);
  if (simulationId) queryParams.set("simulation_id", simulationId);
  if (statusFilter) queryParams.set("status", statusFilter);

  async function generatePreview() {
    setLoading(true);
    onError?.("");
    try {
      const data = await requestJson(`/api/reports/preview?${queryParams.toString()}`);
      setPreview(data);
    } catch (error) {
      onError?.(error.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="dashboard-page">
      <article className="command-panel report-panel">
        <header><div><p>AUTHORITATIVE DATABASE EXPORTS</p><h2>Network Operations Reports</h2></div></header>
        <div className="analytics-toolbar" style={{ marginBottom: 14 }}>
          <select aria-label="Report type" value={reportType} onChange={(e) => setReportType(e.target.value)}>
            {REPORT_CATALOG.map(([id, label]) => (
              <option key={id} value={id}>{label}</option>
            ))}
          </select>
          <select aria-label="Report network" value={networkId} onChange={(e) => setNetworkId(e.target.value)}>
            <option value="">All Networks</option>
            {demoTopologies.map((demo) => (
              <option key={demo.id} value={`demo:${demo.id}`}>{demo.name}</option>
            ))}
          </select>
          <select aria-label="Report simulation run" value={simulationId} onChange={(e) => setSimulationId(e.target.value)}>
            <option value="">All Simulation Runs</option>
            {simulationRuns.map((r) => (
              <option key={r.simulation_id} value={r.simulation_id}>{r.simulation_id.slice(0, 10)} · {r.status}</option>
            ))}
          </select>
          <select aria-label="Report date range" value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
            <option value="90">Last 90 days</option>
            <option value="365">Last year</option>
          </select>
          <input
            aria-label="Status filter"
            placeholder="Status filter (optional)"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          />
        </div>
        <div className="record-actions">
          <button type="button" onClick={generatePreview} disabled={loading}>
            {loading ? "Generating…" : "Generate & Preview"}
          </button>
          <a href={`/api/reports/export?${queryParams.toString()}&format=csv`} download>Export CSV</a>
          <a href={`/api/reports/export?${queryParams.toString()}&format=pdf`} download>Export PDF</a>
        </div>
      </article>

      {preview && (
        <article className="command-panel">
          <header>
            <div>
              <p>Generated {new Date(preview.metadata.generated_at).toLocaleString()} · {preview.metadata.source_network} · {preview.metadata.record_count} records</p>
              <h2>{preview.metadata.title}</h2>
            </div>
          </header>
          <div className="tw">
            <table className="tbl">
              <thead>
                <tr>
                  {preview.headers.map((h) => <th key={h}>{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {preview.rows.length === 0 ? (
                  <tr><td colSpan={preview.headers.length} className="empty">No persisted records matched your filters.</td></tr>
                ) : preview.rows.slice(0, 100).map((row, idx) => (
                  <tr key={idx}>
                    {row.map((cell, cIdx) => <td key={cIdx} className="mono">{cell ?? "—"}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>
      )}
    </section>
  );
}

function SettingsView({
  user,
  system,
  monitoring,
  preferences,
  diagnostics,
  socketConnected,
  demoTopologies = [],
  busy,
  onAutoResolveChange,
  onSavePreferences,
  onChangePassword,
  onRefreshDiagnostics,
}) {
  const [draft, setDraft] = useState(preferences || {
    general: { default_view: "overview", default_topology: "redundant", time_format_24h: true, date_locale: "en-IN" },
    visualization: { show_device_labels: true, show_link_labels: true, show_grid: true, animate_packets: true, auto_orbit: false, default_fullscreen: false, node_scale: 1.2 },
    simulation: { default_speed: 1, ultra_slow_enabled: true, default_protocol: "ICMP", default_packet_count: 1, default_ttl: 64 },
    recovery: { mode: "AUTOMATIC", verify_connectivity: true, auto_resolve_incidents: Boolean(system?.auto_resolve_incidents) },
    notifications: { simulation_events: true, device_failures: true, link_failures: true, recovery_events: true, verification_failures: true, application_errors: true },
  });
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");

  useEffect(() => {
    if (preferences) setDraft(preferences);
  }, [preferences]);

  const setField = (section, key, value) => {
    setDraft((prev) => ({
      ...prev,
      [section]: { ...(prev[section] || {}), [key]: value },
    }));
  };

  return (
    <section className="dashboard-page">
      <article className="command-panel settings-panel">
        <header><div><p>PERSISTENT CONFIGURATION</p><h2>System Settings</h2></div></header>
        <div className="analytics-grid">
          <div>
            <h3>General</h3>
            <label>Default View
              <select value={draft.general?.default_view || "overview"} onChange={(e) => setField("general", "default_view", e.target.value)}>
                <option value="overview">Command Centre</option>
                <option value="topology">Demo Networks</option>
                <option value="simulation">Packet Simulation</option>
                <option value="analytics">Analytics</option>
              </select>
            </label>
            <label>Default Topology
              <select value={draft.general?.default_topology || "redundant"} onChange={(e) => setField("general", "default_topology", e.target.value)}>
                {demoTopologies.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </label>
            <label><input type="checkbox" checked={Boolean(draft.general?.time_format_24h)} onChange={(e) => setField("general", "time_format_24h", e.target.checked)} /> 24-hour clock format</label>
          </div>

          <div>
            <h3>3D Visualization</h3>
            <label><input type="checkbox" checked={Boolean(draft.visualization?.show_device_labels)} onChange={(e) => setField("visualization", "show_device_labels", e.target.checked)} /> Show device labels &amp; IPs</label>
            <label><input type="checkbox" checked={Boolean(draft.visualization?.show_link_labels)} onChange={(e) => setField("visualization", "show_link_labels", e.target.checked)} /> Show connection labels</label>
            <label><input type="checkbox" checked={Boolean(draft.visualization?.show_grid)} onChange={(e) => setField("visualization", "show_grid", e.target.checked)} /> Show 3D perspective floor grid</label>
            <label><input type="checkbox" checked={Boolean(draft.visualization?.default_fullscreen)} onChange={(e) => setField("visualization", "default_fullscreen", e.target.checked)} /> Open Command Map in fullscreen</label>
            <label>Default 3D Node Size ({draft.visualization?.node_scale ?? 1.2}×)
              <input type="range" min="0.8" max="1.8" step="0.1" value={draft.visualization?.node_scale ?? 1.2} onChange={(e) => setField("visualization", "node_scale", Number(e.target.value))} />
            </label>
          </div>

          <div>
            <h3>Simulation &amp; Recovery</h3>
            <label>Default Playback Speed
              <select value={draft.simulation?.default_speed ?? 1} onChange={(e) => setField("simulation", "default_speed", Number(e.target.value))}>
                <option value="0.01">0.01× Ultra Slow</option>
                <option value="0.05">0.05× Very Slow</option>
                <option value="0.1">0.1× Slow</option>
                <option value="0.25">0.25× Reduced</option>
                <option value="1">1× Normal</option>
                <option value="2">2× Fast</option>
              </select>
            </label>
            <label>Recovery Mode
              <select value={draft.recovery?.mode || "AUTOMATIC"} onChange={(e) => setField("recovery", "mode", e.target.value)}>
                <option value="AUTOMATIC">Automatic Failover</option>
                <option value="MANUAL">Manual Operator Recovery</option>
              </select>
            </label>
            <label><input type="checkbox" checked={Boolean(draft.recovery?.verify_connectivity)} onChange={(e) => setField("recovery", "verify_connectivity", e.target.checked)} /> Verify connectivity after recovery</label>
            <div className="settings-toggle">
              <div><strong>Auto Resolve Incidents</strong></div>
              <button type="button" aria-pressed={Boolean(system?.auto_resolve_incidents)} disabled={busy} onClick={() => onAutoResolveChange(!system?.auto_resolve_incidents)}>
                {system?.auto_resolve_incidents ? "ON" : "OFF"}
              </button>
            </div>
          </div>

          <div>
            <h3>Notifications</h3>
            {[
              ["simulation_events", "Simulation lifecycle events"],
              ["device_failures", "Device failure alerts"],
              ["link_failures", "Connection failure alerts"],
              ["recovery_events", "Recovery completion notices"],
              ["verification_failures", "Verification failure alerts"],
              ["application_errors", "Application error alerts"],
            ].map(([key, label]) => (
              <label key={key}>
                <input type="checkbox" checked={Boolean(draft.notifications?.[key])} onChange={(e) => setField("notifications", key, e.target.checked)} /> {label}
              </label>
            ))}
          </div>
        </div>
        <div className="record-actions" style={{ marginTop: 14 }}>
          <button type="button" disabled={busy} onClick={() => onSavePreferences(draft)}>Save Persistent Settings</button>
        </div>
      </article>

      <article className="command-panel settings-panel">
        <header><div><p>ROLE &amp; SECURITY</p><h2>Account &amp; Password</h2></div></header>
        <dl>
          <div><dt>Username</dt><dd>{user?.username || "—"}</dd></div>
          <div><dt>Email</dt><dd>{user?.email || "—"}</dd></div>
          <div><dt>Role</dt><dd>{user?.role || "—"}</dd></div>
        </dl>
        <form
          className="record-actions"
          onSubmit={(e) => {
            e.preventDefault();
            if (curPw && newPw) {
              onChangePassword(curPw, newPw);
              setCurPw("");
              setNewPw("");
            }
          }}
        >
          <input type="password" placeholder="Current password" value={curPw} onChange={(e) => setCurPw(e.target.value)} required />
          <input type="password" placeholder="New password (min 8 chars)" value={newPw} onChange={(e) => setNewPw(e.target.value)} required minLength={8} />
          <button type="submit" disabled={busy}>Update Password</button>
        </form>
      </article>

      <article className="command-panel settings-panel">
        <header>
          <div><p>LIVE SERVICE HEALTH</p><h2>System Diagnostics</h2></div>
          <button type="button" className="cbtn" onClick={onRefreshDiagnostics}>Check Now</button>
        </header>
        <dl>
          <div><dt>Backend API</dt><dd>{diagnostics?.backend_status || "UNKNOWN"}</dd></div>
          <div><dt>Database</dt><dd>{diagnostics?.database_connected ? "CONNECTED" : "DISCONNECTED"}</dd></div>
          <div><dt>Socket.IO</dt><dd>{socketConnected ? "CONNECTED" : "DISCONNECTED"}</dd></div>
          <div><dt>Monitoring Thread</dt><dd>{monitoring?.running ? "RUNNING" : "STOPPED"}</dd></div>
          <div><dt>Simulation Engine</dt><dd>{diagnostics?.simulation_engine_ready ? "READY" : "UNAVAILABLE"}</dd></div>
          <div><dt>Active Workers</dt><dd>{diagnostics?.active_simulation_workers ?? 0}</dd></div>
          <div><dt>App Version</dt><dd>{diagnostics?.app_version || "2.0.0"}</dd></div>
          {diagnostics?.database_error && <div><dt>DB Error</dt><dd>{diagnostics.database_error}</dd></div>}
        </dl>
      </article>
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
