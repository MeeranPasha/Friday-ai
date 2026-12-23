

import "../../styles/jarvis-dashboard.css";
import React, { useState, useEffect, useRef, useMemo, useCallback, memo } from "react";

/* =====================================================================
   FRIDAY AI — FAULT RECOVERY AND INTELLIGENT DEFENSE ASSISTANT
   JARVIS-style cyber defence command centre integrated into the authenticated
   FRIDAY AI dashboard. Operational data is supplied by Flask.
   ===================================================================== */

/* ============================ CONSTANTS ============================ */
const STATUS_COLOR = { healthy: "#16A34A", warning: "#D97706", failed: "#DC2626" };
const STATUS_RGB = { healthy: "34,240,154", warning: "255,176,32", failed: "255,59,78" };
const STATUS_LABEL = { healthy: "HEALTHY", warning: "DEGRADED", failed: "OFFLINE" };
const LINK_COLOR = { up: "#2563EB", degraded: "#D97706", down: "#DC2626", backup: "#0EA5E9" };
const LINK_LABEL = { up: "ACTIVE", degraded: "DEGRADED", down: "FAILED", backup: "BACKUP ROUTE" };
const TYPE_LABEL = { router: "Router", switch: "Switch", server: "Server", firewall: "Firewall", host: "Host", ap: "Wireless AP" };
const SEV = {
  CRITICAL: { c: "#ff3b4e", rank: 5 },
  HIGH: { c: "#ff7a1a", rank: 4 },
  MEDIUM: { c: "#ffb020", rank: 3 },
  LOW: { c: "#38c6ff", rank: 2 },
  INFO: { c: "#4d8dff", rank: 1 },
  RECOVERY: { c: "#22f09a", rank: 0 },
};
const SEV_LIST = ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO", "RECOVERY"];
const ALERT_CATEGORIES = ["ALL", "CRITICAL", "WARNING", "INFORMATIONAL", "RECOVERY", "RESOLVED"];
const ALERT_CATEGORY_COLOURS = {
  CRITICAL: "#dc2626",
  WARNING: "#d97706",
  INFORMATIONAL: "#2563eb",
  RECOVERY: "#16a34a",
  RESOLVED: "#64748b",
};

function alertCategory(alert) {
  if (alert.status === "RESOLVED") return "RESOLVED";
  if (alert.sev === "RECOVERY") return "RECOVERY";
  if (alert.sev === "CRITICAL") return "CRITICAL";
  if (["HIGH", "MEDIUM", "LOW"].includes(alert.sev)) return "WARNING";
  return "INFORMATIONAL";
}

function normalizeTopology(topology) {
  const devices = topology?.devices || [];
  const nodes = devices.map((device, index) => {
    const type = device.device_type?.toLowerCase().replaceAll("_", " ") || "host";
    return {
      id: device.device_id,
      name: device.name,
      type: type === "wireless access point" || type === "access point" ? "ap" : type,
      x: ((index % 5) - 2) * 140,
      y: 0,
      z: (Math.floor(index / 5) - 1) * 160,
      status: ["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"].includes(device.status)
        ? "failed"
        : device.status === "DEGRADED" ? "warning" : "healthy",
      ip: device.ip_address || "—",
      role: device.location || device.device_type,
    };
  });
  const nodeIds = new Set(nodes.map((node) => node.id));
  const primary = topology?.primary_route || [];
  const active = topology?.active_route || [];
  const routeDiffers = primary.length > 0 && active.length > 0
    && (primary.length !== active.length || primary.some((id, index) => id !== active[index]));
  const activeEdges = new Set(active.slice(1).map((id, index) => [active[index], id].sort().join("|")));
  const primaryEdges = new Set(primary.slice(1).map((id, index) => [primary[index], id].sort().join("|")));
  const links = (topology?.links || [])
    .filter((link) => nodeIds.has(link.source) && nodeIds.has(link.target))
    .map((link) => {
      const state = link.status?.toUpperCase();
      const routeKey = [link.source, link.target].sort().join("|");
      const status = ["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"].includes(state)
        ? "down"
        : state === "DEGRADED" ? "degraded"
          : routeDiffers && activeEdges.has(routeKey) && !primaryEdges.has(routeKey) ? "backup" : "up";
      return {
        id: String(link.id),
        a: link.source,
        b: link.target,
        status,
        bw: `Weight ${link.weight}`,
      };
    });
  return { nodes, links, nodeById: Object.fromEntries(nodes.map((node) => [node.id, node])) };
}

function formatMetric(value) {
  return value === null || value === undefined ? "—" : `${Math.round(value)} ms`;
}

function Panel({ id, className = "", title, tag, delay = 0, right, children }) {
  return (
    <section
      id={id}
      className={`panel ${className}`.trim()}
      style={{ animationDelay: `${delay}ms` }}
    >
      <header className="pt">
        <h2>{title}</h2>
        {(tag || right) && (
          <div className="pt-r">
            {right}
            {tag && <span className="sim-tag">{tag}</span>}
          </div>
        )}
      </header>
      {children}
    </section>
  );
}

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <time className="sim-tag" dateTime={now.toISOString()}>
      {now.toLocaleTimeString()}
    </time>
  );
}

const SIDE_ITEMS = [
  { k: "command", label: "Command Centre", icon: "command", section: "overview" },
  { k: "topology", label: "Network Topology", icon: "topology", section: "topology" },
  { k: "topology3d", label: "3D Topology", icon: "topology", section: "topology3d" },
  { k: "templates", label: "Running Templates", icon: "sim", section: "templates" },
  { k: "packet", label: "Packet Simulation", icon: "packet", section: "simulation" },
  { k: "monitor", label: "Monitoring", icon: "monitor", section: "monitoring" },
  { k: "sim", label: "Failure Simulation", icon: "sim", section: "topology" },
  { k: "recovery", label: "Recovery Management", icon: "recovery", section: "recovery" },
  { k: "alerts", label: "Alerts and Incidents", icon: "alerts", section: "alerts" },
  { k: "analytics", label: "Analytics", icon: "analytics", section: "analytics" },
  { k: "reports", label: "Reports", icon: "reports", section: "reports" },
  { k: "settings", label: "System Settings", icon: "settings", section: "settings" },
];
const HEAD_ITEMS = [
  { k: "command", label: "COMMAND CENTRE", section: "overview" },
  { k: "topology", label: "TOPOLOGY", section: "topology" },
  { k: "topology3d", label: "3D VIEW", section: "topology3d" },
  { k: "templates", label: "TEMPLATES", section: "templates" },
  { k: "packet", label: "SIMULATION", section: "simulation" },
  { k: "monitor", label: "MONITORING", section: "monitoring" },
  { k: "alerts", label: "ALERTS", section: "alerts" },
  { k: "recovery", label: "RECOVERY", section: "recovery" },
  { k: "reports", label: "REPORTS", section: "reports" },
];

/* ============================ HELPERS ============================ */
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const pad2 = (n) => String(n).padStart(2, "0");
const fmtTime = (d) => `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;

function smoothPath(pts) {
  if (pts.length < 2) return "";
  let d = `M${pts[0].x.toFixed(2)},${pts[0].y.toFixed(2)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
    const c1x = p1.x + (p2.x - p0.x) / 6, c1y = p1.y + (p2.y - p0.y) / 6;
    const c2x = p2.x - (p3.x - p1.x) / 6, c2y = p2.y - (p3.y - p1.y) / 6;
    d += ` C${c1x.toFixed(2)},${c1y.toFixed(2)} ${c2x.toFixed(2)},${c2y.toFixed(2)} ${p2.x.toFixed(2)},${p2.y.toFixed(2)}`;
  }
  return d;
}

function useSize(ref) {
  const [s, setS] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const ro = new ResizeObserver((entries) => {
      const r = entries[0].contentRect;
      setS({ w: Math.round(r.width), h: Math.round(r.height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return s;
}

/* ============================ ICONS ============================ */
const ICON = {
  command: <><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></>,
  topology: <><circle cx="12" cy="5" r="2.2" /><circle cx="5" cy="19" r="2.2" /><circle cx="19" cy="19" r="2.2" /><path d="M12 7.2V12M12 12L5.8 17M12 12l6.2 5" /></>,
  monitor: <><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4M6 11h3l2-3 3 5 1.5-2H18" /></>,
  traffic: <path d="M4 20V10M10 20V4M16 20v-8M22 20H2" />,
  threat: <><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6z" /><path d="M12 8v5M12 16h.01" /></>,
  packet: <><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z" /><path d="M4 7.5L12 12l8-4.5M12 12v9" /></>,
  sim: <path d="M13 2L4 14h7l-1 8 9-12h-7z" />,
  recovery: <><path d="M20 12a8 8 0 1 1-2.3-5.6" /><path d="M20 4v4h-4" /></>,
  alerts: <><path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4z" /><path d="M10 21h4" /></>,
  analytics: <><path d="M3 3v18h18" /><path d="M7 15l4-5 3 3 5-7" /></>,
  reports: <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v4h4M9 12h6M9 16h6" /></>,
  settings: <><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9L7 7M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" /></>,
  zin: <><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3M11 8v6M8 11h6" /></>,
  zout: <><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3M8 11h6" /></>,
  reset: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /></>,
  fit: <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />,
  pulse: <path d="M3 12h4l3-8 4 16 3-8h4" />,
  orbit: <><circle cx="12" cy="12" r="2" /><ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(-25 12 12)" /></>,
  route: <><circle cx="6" cy="18" r="2" /><circle cx="18" cy="6" r="2" /><path d="M8 18h6a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h6" /></>,
  search: <><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" /></>,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  user: <><circle cx="12" cy="8" r="4" /><path d="M4 21c0-4.4 3.6-7 8-7s8 2.6 8 7" /></>,
  chev: <path d="M15 6l-6 6 6 6" />,
  close: <path d="M6 6l12 12M18 6L6 18" />,
  logout: <><path d="M10 17l5-5-5-5M15 12H3" /><path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6" /></>,
  eye: <><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>,
};
function Ico({ n, size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {ICON[n]}
    </svg>
  );
}
function DeviceGlyph({ type, size = 18, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="-12 -12 24 24" fill="none" stroke={color} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {type === "router" && (<><circle r="3.5" /><path d="M0-5V-10M-2.5-8L0-10.5 2.5-8M0 5V10M-2.5 8L0 10.5 2.5 8M-5 0H-10M-8-2.5L-10.5 0-8 2.5M5 0H10M8-2.5L10.5 0 8 2.5" /></>)}
      {type === "switch" && (<><rect x="-10" y="-7" width="20" height="14" rx="2" /><path d="M-6-2.5H6M3.5-5L6-2.5 3.5 0M6 3H-6M-3.5.5L-6 3-3.5 5.5" /></>)}
      {type === "server" && (<><rect x="-9" y="-10" width="18" height="6" rx="1.5" /><rect x="-9" y="-3" width="18" height="6" rx="1.5" /><rect x="-9" y="4" width="18" height="6" rx="1.5" /><path d="M5-7h.01M5 0h.01M5 7h.01" /></>)}
      {type === "firewall" && (<><rect x="-10" y="-9" width="20" height="18" rx="1.5" /><path d="M-10-3H10M-10 3H10M0-9V-3M-5-3V3M5-3V3M0 3V9" /></>)}
      {type === "host" && (<><rect x="-10" y="-9" width="20" height="13" rx="1.5" /><path d="M0 4V8M-5 9H5" /></>)}
      {type === "ap" && (<><path d="M-9-2a13 13 0 0 1 18 0M-5.5 1.5a8 8 0 0 1 11 0M-2.5 5a3.5 3.5 0 0 1 5 0" /><circle cx="0" cy="8.5" r="1" fill={color} /></>)}
    </svg>
  );
}

function Logo() {
  return (
    <svg viewBox="0 0 64 64" role="img" aria-label="FRIDAY AI logo">
      <defs>
        <linearGradient id="frg1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#60a5fa" /><stop offset="1" stopColor="#2563eb" /></linearGradient>
        <radialGradient id="frg2"><stop offset="0" stopColor="#2563eb" stopOpacity=".18" /><stop offset="1" stopColor="#2563eb" stopOpacity="0" /></radialGradient>
      </defs>
      <circle cx="32" cy="32" r="30" fill="url(#frg2)" />
      <polygon points="32,3 57,17.5 57,46.5 32,61 7,46.5 7,17.5" fill="rgba(37,99,235,.05)" stroke="url(#frg1)" strokeWidth="2" />
      <circle className="lg-spin" cx="32" cy="32" r="19" fill="none" stroke="#2563eb" strokeWidth="1.4" strokeDasharray="6 5" />
      <path d="M24 44V21h19M24 31.5h14" fill="none" stroke="url(#frg1)" strokeWidth="4" strokeLinecap="square" />
      <circle cx="44" cy="41" r="3" fill="#2563eb" />
    </svg>
  );
}

/* ============================ STYLES ============================ */


/* ============================ BACKGROUND FX ============================ */
function Header({ active, onNav, onMenu, alerts, unread, onRead, onOpenAlert, user, role, onLogout }) {
  const [open, setOpen] = useState(false);
  const boxRef = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const f = (e) => { if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", f);
    return () => document.removeEventListener("pointerdown", f);
  }, [open]);
  return (
    <header className="hdr">
      <button className="icon-btn burger" onClick={onMenu} aria-label="Open navigation menu"><Ico n="menu" /></button>
      <div className="brand">
        <Logo />
        <div>
          <h1>FRIDAY AI</h1>
          <p>FAULT RECOVERY AND INTELLIGENT DEFENSE ASSISTANT</p>
        </div>
      </div>
      <nav className="hnav" aria-label="Sections">
        {HEAD_ITEMS.map((it) => (
          <button key={it.k} className={active === it.k ? "on" : ""} onClick={() => onNav(it)} aria-current={active === it.k ? "page" : undefined}>{it.label}</button>
        ))}
      </nav>
      <div className="hr">
        <Clock />
        <div className="bell-box" ref={boxRef}>
          <button className="icon-btn bell" onClick={() => setOpen((o) => !o)} aria-label={`Notifications, ${unread} unread`} aria-expanded={open}>
            <Ico n="alerts" />
            {unread > 0 && <span className="badge">{unread > 99 ? "99+" : unread}</span>}
          </button>
          {open && (
            <div className="panel notif">
              <header className="pt"><h2>NOTIFICATIONS</h2><span className="sim-tag">PERSISTED</span></header>
              <ul>
                {alerts.slice(0, 6).map((a) => (
                  <li key={a.id} onClick={() => { setOpen(false); onOpenAlert(a); }}>
                    <i className="dot" style={{ background: SEV[a.sev].c, color: SEV[a.sev].c }} />
                    <div><b>{a.event}</b><span>{a.src} → {a.dst}</span></div>
                    <span>{fmtTime(a.time)}</span>
                  </li>
                ))}
              </ul>
              <div className="nf"><span>PERSISTED APP ALERTS</span><button className="link-btn" onClick={onRead}>MARK ALL READ</button></div>
            </div>
          )}
        </div>
        <div className="user">
          <div className="avatar"><Ico n="user" size={20} /></div>
          <div className="user-t"><b>{user?.username || "OPERATOR"}</b><span>{role === "ADMINISTRATOR" ? "Administrator" : "Security Analyst"}</span></div>
          <button className="icon-btn" onClick={onLogout} aria-label="Log out" title="Log out"><Ico n="logout" size={17} /></button>
        </div>
      </div>
    </header>
  );
}

/* ============================ SIDEBAR ============================ */
function Sidebar({ collapsed, onCollapse, open, active, onSelect, system, monitoring, role }) {
  const sys = [
    { name: "Network Health", state: system?.network_health || "UNKNOWN", tone: system?.network_health === "HEALTHY" ? "ok" : system?.network_health === "CRITICAL" || system?.network_health === "OFFLINE" ? "crit" : "warn" },
    { name: "Network Engine", state: system?.network_engine || "UNAVAILABLE", tone: system?.network_engine === "INITIALIZED" ? "ok" : "crit" },
    { name: "Monitoring", state: system?.monitoring || "UNAVAILABLE", tone: system?.monitoring === "RUNNING" ? "ok" : "warn" },
    { name: "Recovery", state: system?.recovery || "SIMULATION", tone: "warn" },
    { name: "Worker thread", state: monitoring?.running ? "RUNNING" : "STOPPED", tone: monitoring?.running ? "ok" : "warn" },
  ];
  return (
    <aside className={`side${collapsed ? " col" : ""}${open ? " open" : ""}`} aria-label="Primary navigation">
      <div className="panel">
        <div className="side-head">
          <span className="lbl">MENU</span>
          <button className="icon-btn sm col-btn" onClick={onCollapse} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand" : "Collapse"}><Ico n="chev" size={16} /></button>
        </div>
        <nav>
          {SIDE_ITEMS.filter((item) => item.k !== "settings" || role === "ADMINISTRATOR").map((it) => (
            <button key={it.k} className={`sb-item${active === it.k ? " on" : ""}`} onClick={() => onSelect(it)} title={it.label} aria-current={active === it.k ? "page" : undefined}>
              <Ico n={it.icon} size={19} /><span className="sb-txt">{it.label}</span>
            </button>
          ))}
        </nav>
      </div>
      <div className="panel side-sys">
        <div className="side-head"><span className="lbl">SYSTEM STATUS</span></div>
        <div className="sys-ver">FRIDAY AI · {system?.mode || "LOADING"}</div>
        <ul>
          {sys.map((s) => (
            <li key={s.name} title={`${s.name}: ${s.state}`}>
              <i className={`dot ${s.tone}`} />
              <span className="sys-n">{s.name}</span>
              <b className={`sys-s ${s.tone}`}>{s.state}</b>
            </li>
          ))}
        </ul>
      </div>
    </aside>
  );
}

/* ============================ METRIC CARDS ============================ */
function Sparkline({ data, color, sid }) {
  const W = 100, H = 36;
  const min = Math.min(...data), max = Math.max(...data), span = max - min || 1;
  const pts = data.map((v, i) => ({ x: (i / (data.length - 1)) * W, y: H - 4 - ((v - min) / span) * (H - 10) }));
  const line = smoothPath(pts);
  return (
    <svg className="spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={`sg-${sid}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={color} stopOpacity=".4" /><stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${line} L${W},${H} L0,${H} Z`} fill={`url(#sg-${sid})`} />
      <path d={line} fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" pathLength="1" className="spark-line" />
    </svg>
  );
}

function MetricCard({ label, value, unit, lines, tone, spark, color, sid, delay, children, tag = "DATABASE" }) {
  return (
    <div className={`panel mc tone-${tone}`} style={{ animationDelay: `${delay}ms` }}>
      <div className="mc-top"><span className="mc-label">{label}</span><span className="sim-tag">{tag}</span></div>
      <div className="mc-val">{value}{unit && <small>{unit}</small>}</div>
      <div className="mc-lines">{lines}</div>
      {children}
      {spark && <Sparkline data={spark} color={color} sid={sid} />}
    </div>
  );
}

const MetricsRow = memo(function MetricsRow({ metrics, loading }) {
  const systemHealth = metrics?.network_health || "UNKNOWN";
  const healthTone = {
    HEALTHY: "green",
    DEGRADED: "amber",
    RECOVERING: "amber",
    CRITICAL: "red",
    OFFLINE: "red",
    UNKNOWN: "amber",
  }[systemHealth] || "amber";
  return (
    <section id="sec-top" className="metrics" aria-label="Key metrics">
      <MetricCard delay={0} tone="cyan" label="TOTAL NETWORK DEVICES"
        value={loading ? "…" : metrics?.total_devices ?? "—"}
        lines={<><span><b className="up">{metrics?.online_devices ?? "—"}</b> online · <b className="dn">{metrics?.offline_devices ?? "—"}</b> offline</span><span>Persisted device state</span></>} />
      <MetricCard delay={80} tone="cyan" label="ACTIVE CONNECTIONS"
        value={loading ? "…" : metrics?.active_links ?? "—"} unit={metrics?.total_links == null ? "" : `/ ${metrics.total_links} links`}
        lines={<><span>Failed links <b className="dn">{metrics?.failed_links ?? "—"}</b></span><span>Persisted topology</span></>} />
      <MetricCard delay={120} tone="cyan" label="FAILED CONNECTIONS"
        value={loading ? "…" : metrics?.failed_links ?? "—"}
        lines={<span>Unavailable persisted links</span>} />
      <MetricCard delay={160} tone="red" label="ACTIVE INCIDENTS"
        value={loading ? "…" : metrics?.active_incidents ?? "—"}
        lines={<><span>Open alerts <b className="am">{metrics?.open_alerts ?? "—"}</b></span><span>Detected anomalies <b className="dn">{metrics?.detected_anomalies ?? "—"}</b></span></>} />
      <MetricCard delay={200} tone="cyan" label="PACKET-COUNT OBSERVATIONS"
        value={loading ? "…" : metrics?.packet_count_observations ?? "—"}
        lines={<span>Traffic records that include packet counts</span>} />
      <MetricCard delay={240} tone="cyan" label="SIMULATED PACKETS SENT"
        value={loading ? "…" : metrics?.packets_sent ?? "—"}
        lines={<span>Persisted ICMP simulation results</span>} />
      <MetricCard delay={280} tone="green" label="PACKETS DELIVERED"
        value={loading ? "…" : metrics?.packets_delivered ?? "—"}
        lines={<span>Confirmed by the topology engine</span>} />
      <MetricCard delay={320} tone="red" label="PACKETS DROPPED"
        value={loading ? "…" : metrics?.packets_dropped ?? "—"}
        lines={<span>Explicit engine drop outcomes</span>} />
      <MetricCard delay={340} tone="red" label="PACKETS FAILED"
        value={loading ? "…" : metrics?.packets_failed ?? "—"}
        lines={<span>Unreachable, invalid or cancelled packets</span>} />
      <MetricCard delay={360} tone="cyan" label="PACKET DELIVERY RATIO"
        value={metrics?.packet_delivery_ratio_pct == null ? "—" : `${metrics.packet_delivery_ratio_pct}%`}
        lines={<span>Delivered ÷ simulated packets</span>} />
      <MetricCard delay={380} tone="amber" label="PACKET LOSS RATIO"
        value={metrics?.packet_loss_ratio_pct == null ? "—" : `${metrics.packet_loss_ratio_pct}%`}
        lines={<span>Explicit drops ÷ simulated packets</span>} />
      <MetricCard delay={400} tone="cyan" label="AVERAGE PACKET LATENCY"
        value={formatMetric(metrics?.average_packet_latency_ms)}
        lines={<span>Successful simulated packets</span>} />
      <MetricCard delay={220} tone="cyan" label="NETWORK TRAFFIC RECORDS"
        value={loading ? "…" : metrics?.traffic_observation_count ?? "—"}
        lines={<span>Persisted traffic observations</span>} />
      <MetricCard delay={240} tone="cyan" label="MEAN TIME TO DETECT"
        value={loading ? "…" : formatMetric(metrics?.mttd_ms)}
        lines={<span>From recorded incident timestamps</span>} />
      <MetricCard delay={320} tone="green" label="MEAN TIME TO RECOVER"
        value={loading ? "…" : formatMetric(metrics?.mttr_ms)}
        lines={<span>Verified recovery records only</span>} />
      <MetricCard delay={440} tone="green" label="SUCCESSFUL RECOVERIES"
        value={loading ? "…" : metrics?.successful_recoveries ?? "—"}
        lines={<span>Verified incident recovery events</span>} />
      <MetricCard delay={520} tone={healthTone} label="NETWORK HEALTH"
        value={loading ? "…" : systemHealth}
        lines={<span>Authoritative backend connectivity and monitoring state</span>} />
    </section>
  );
});

/* ============================ 3D NETWORK COMMAND MAP ============================ */
function drawGlyph(ctx, type, x, y, r, col) {
  const u = r * 0.5;
  ctx.save();
  ctx.translate(x, y);
  ctx.strokeStyle = col; ctx.fillStyle = col;
  ctx.lineWidth = Math.max(1.1, r * 0.1);
  ctx.lineCap = "round"; ctx.lineJoin = "round";
  ctx.beginPath();
  if (type === "router") {
    ctx.arc(u * 0.38, 0, u * 0.38, 0, 6.2832);
    ctx.moveTo(u * 0.38 + 0, 0);
    for (let k = 0; k < 4; k++) {
      const a = (k * Math.PI) / 2, ca = Math.cos(a), sa = Math.sin(a);
      const rp = (vx, vy) => [vx * ca - vy * sa, vx * sa + vy * ca];
      let p = rp(0, -u * 0.55); ctx.moveTo(p[0], p[1]);
      p = rp(0, -u * 1.45); ctx.lineTo(p[0], p[1]);
      p = rp(-u * 0.32, -u * 1.1); ctx.moveTo(p[0], p[1]);
      p = rp(0, -u * 1.45); ctx.lineTo(p[0], p[1]);
      p = rp(u * 0.32, -u * 1.1); ctx.lineTo(p[0], p[1]);
    }
    ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0, u * 0.38, 0, 6.2832); ctx.stroke();
  } else if (type === "switch") {
    ctx.rect(-1.25 * u, -0.9 * u, 2.5 * u, 1.8 * u);
    ctx.moveTo(-0.8 * u, -0.4 * u); ctx.lineTo(0.8 * u, -0.4 * u);
    ctx.moveTo(0.5 * u, -0.65 * u); ctx.lineTo(0.8 * u, -0.4 * u); ctx.lineTo(0.5 * u, -0.15 * u);
    ctx.moveTo(0.8 * u, 0.4 * u); ctx.lineTo(-0.8 * u, 0.4 * u);
    ctx.moveTo(-0.5 * u, 0.15 * u); ctx.lineTo(-0.8 * u, 0.4 * u); ctx.lineTo(-0.5 * u, 0.65 * u);
    ctx.stroke();
  } else if (type === "server") {
    for (let i = 0; i < 3; i++) ctx.rect(-1.1 * u, (-1.25 + i * 0.85) * u, 2.2 * u, 0.7 * u);
    ctx.stroke();
    for (let i = 0; i < 3; i++) { ctx.beginPath(); ctx.arc(0.7 * u, (-0.9 + i * 0.85) * u, u * 0.09, 0, 6.2832); ctx.fill(); }
  } else if (type === "firewall") {
    ctx.rect(-1.2 * u, -1.0 * u, 2.4 * u, 2.0 * u);
    ctx.moveTo(-1.2 * u, -0.33 * u); ctx.lineTo(1.2 * u, -0.33 * u);
    ctx.moveTo(-1.2 * u, 0.33 * u); ctx.lineTo(1.2 * u, 0.33 * u);
    ctx.moveTo(0, -1.0 * u); ctx.lineTo(0, -0.33 * u);
    ctx.moveTo(-0.6 * u, -0.33 * u); ctx.lineTo(-0.6 * u, 0.33 * u);
    ctx.moveTo(0.6 * u, -0.33 * u); ctx.lineTo(0.6 * u, 0.33 * u);
    ctx.moveTo(0, 0.33 * u); ctx.lineTo(0, 1.0 * u);
    ctx.stroke();
  } else if (type === "host") {
    ctx.rect(-1.2 * u, -0.95 * u, 2.4 * u, 1.55 * u);
    ctx.moveTo(0, 0.6 * u); ctx.lineTo(0, 1.0 * u);
    ctx.moveTo(-0.7 * u, 1.0 * u); ctx.lineTo(0.7 * u, 1.0 * u);
    ctx.stroke();
  } else {
    [0.7, 1.2, 1.7].forEach((k) => {
      const rr = k * u;
      ctx.moveTo(rr * Math.cos(-2.2), 0.85 * u + rr * Math.sin(-2.2));
      ctx.arc(0, 0.85 * u, rr, -2.2, -0.94);
    });
    ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0.85 * u, u * 0.16, 0, 6.2832); ctx.fill();
  }
  ctx.restore();
}

const NetworkMap = memo(function NetworkMap({ topology, selectedId, onSelect, mode, reduced }) {
  const { nodes: NODES, links: LINKS, nodeById: NODE_BY_ID } = useMemo(() => normalizeTopology(topology), [topology]);
  const wrapRef = useRef(null);
  const canvasRef = useRef(null);
  const tipRef = useRef(null);
  const [orbit, setOrbit] = useState(true);
  const [backup, setBackup] = useState(true);
  const [hoverId, setHoverId] = useState(null);

  const cam = useRef({ yawBase: -0.4, pitch: 0.62, zoom: 1, tZoom: 1, panX: 0, panY: 0, tPanX: 0, tPanY: 0, phase: 0, baseZoom: 1, inited: false });
  const live = useRef({});
  live.current = { selectedId, orbit, backup, mode, reduced };
  const proj = useRef({});
  const hoverRef = useRef(null);
  const dirty = useRef(true);
  const pointers = useRef(new Map());
  const gesture = useRef(null);

  useEffect(() => { dirty.current = true; }, [hoverId, selectedId, orbit, backup, mode, reduced]);
  useEffect(() => { if (mode === "backup") setBackup(true); }, [mode]);

  /* ---------- render loop ---------- */
  useEffect(() => {
    const canvas = canvasRef.current, wrap = wrapRef.current;
    const ctx = canvas.getContext("2d");
    const LK = LINKS.map((l) => {
      const A = NODE_BY_ID[l.a], B = NODE_BY_ID[l.b];
      const d = Math.hypot(B.x - A.x, B.y - A.y, B.z - A.z);
      return { ...l, A, B, arc: 16 + d * 0.09 };
    });
    const DUST = Array.from({ length: 46 }, (_, i) => ({ x: ((i * 137) % 900) - 450, y: (i * 71) % 260, z: ((i * 233) % 700) - 350, s: 6 + (i % 7) * 3 }));
    const FLOOR = -70;
    let w = 10, h = 10, dpr = 1, raf = 0, last = performance.now(), time = 0;

    const resize = () => {
      const r = wrap.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(10, r.width); h = Math.max(10, r.height);
      canvas.width = Math.floor(w * dpr); canvas.height = Math.floor(h * dpr);
      canvas.style.width = `${w}px`; canvas.style.height = `${h}px`;
      const c = cam.current;
      c.baseZoom = w < 560 ? 1.35 : 1;
      if (!c.inited) { c.zoom = c.tZoom = c.baseZoom; c.inited = true; }
      dirty.current = true;
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(wrap);

    const rot = (x, y, z, ax, az, ay) => {
      let y1 = y * Math.cos(ax) - z * Math.sin(ax), z1 = y * Math.sin(ax) + z * Math.cos(ax);
      y = y1; z = z1;
      const x1 = x * Math.cos(az) - y * Math.sin(az); y1 = x * Math.sin(az) + y * Math.cos(az);
      x = x1; y = y1;
      const x2 = x * Math.cos(ay) + z * Math.sin(ay); const z2 = -x * Math.sin(ay) + z * Math.cos(ay);
      return [x2, y, z2];
    };

    const frame = (now) => {
      raf = requestAnimationFrame(frame);
      const L = live.current, c = cam.current;
      const dt = Math.min(0.05, (now - last) / 1000); last = now;
      const rm = L.reduced;
      if (rm && !dirty.current) return;
      if (!rm) { time += dt; if (L.orbit) c.phase += dt * 0.14; }
      const k = Math.min(1, dt * 9);
      c.zoom += (c.tZoom - c.zoom) * k;
      c.panX += (c.tPanX - c.panX) * k;
      c.panY += (c.tPanY - c.panY) * k;
      const moving = Math.abs(c.tZoom - c.zoom) > 0.002 || Math.abs(c.tPanX - c.panX) > 0.3 || Math.abs(c.tPanY - c.panY) > 0.3;
      dirty.current = moving;

      const yaw = c.yawBase + Math.sin(c.phase) * 0.3;
      const fit = Math.min(w / 980, h / 430);
      const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(c.pitch), sp = Math.sin(c.pitch);
      const proj3 = (x, y, z) => {
        const x1 = x * cy - z * sy, z1 = x * sy + z * cy;
        const y2 = y * cp + z1 * sp, z2 = z1 * cp - y * sp;
        const s = (900 / (900 + z2)) * fit * c.zoom;
        return { x: w / 2 + c.panX + x1 * s, y: h * 0.52 + c.panY - y2 * s, s, z: z2 };
      };
      const active = L.selectedId || hoverRef.current;
      const showAll = w >= 640 || c.zoom > 1.5;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.globalCompositeOperation = "source-over";

      /* floor grid */
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(34,230,255,0.17)";
      ctx.beginPath();
      for (let gx = -520; gx <= 520; gx += 40) { const a = proj3(gx, FLOOR, -440), b = proj3(gx, FLOOR, 440); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); }
      for (let gz = -440; gz <= 440; gz += 40) { const a = proj3(-520, FLOOR, gz), b = proj3(520, FLOOR, gz); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); }
      ctx.stroke();
      [130, 260, 390].forEach((R, ri) => {
        ctx.beginPath();
        for (let i = 0; i <= 72; i++) { const a = (i / 72) * 6.2832; const p = proj3(Math.cos(a) * R, FLOOR, Math.sin(a) * R); if (i) ctx.lineTo(p.x, p.y); else ctx.moveTo(p.x, p.y); }
        ctx.strokeStyle = `rgba(34,230,255,${0.34 - ri * 0.07})`; ctx.stroke();
      });
      /* radar sweep */
      const sw = time * 0.8;
      for (let q = 0; q < 6; q++) {
        ctx.beginPath();
        const c0 = proj3(0, FLOOR, 0); ctx.moveTo(c0.x, c0.y);
        for (let s = 0; s <= 4; s++) { const a = sw - (q + s / 4) * 0.1; const p = proj3(Math.cos(a) * 400, FLOOR, Math.sin(a) * 400); ctx.lineTo(p.x, p.y); }
        ctx.closePath(); ctx.fillStyle = `rgba(34,230,255,${0.1 - q * 0.015})`; ctx.fill();
      }
      /* vignette erases grid edges */
      const core = proj3(0, 0, 0);
      const vg = ctx.createRadialGradient(core.x, core.y, Math.min(w, h) * 0.22, core.x, core.y, Math.max(w, h) * 0.6);
      vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, "rgba(0,0,0,1)");
      ctx.globalCompositeOperation = "destination-out"; ctx.fillStyle = vg; ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = "source-over";

      /* dust */
      ctx.fillStyle = "rgba(120,235,255,.5)";
      for (const d of DUST) {
        const yy = ((d.y + time * d.s) % 260) - 70;
        const p = proj3(d.x, yy, d.z);
        ctx.globalAlpha = 0.25 + 0.3 * Math.sin(time + d.x);
        ctx.fillRect(p.x, p.y, 1.6, 1.6);
      }
      ctx.globalAlpha = 1;

      /* project nodes */
      const P = {};
      NODES.forEach((n) => { P[n.id] = proj3(n.x, n.y, n.z); });

      /* core glow and beam */
      const gl = ctx.createRadialGradient(core.x, core.y, 0, core.x, core.y, 130 * core.s);
      gl.addColorStop(0, "rgba(34,230,255,.45)"); gl.addColorStop(0.4, "rgba(34,230,255,.12)"); gl.addColorStop(1, "rgba(34,230,255,0)");
      ctx.fillStyle = gl; ctx.fillRect(core.x - 135 * core.s, core.y - 135 * core.s, 270 * core.s, 270 * core.s);
      const top = proj3(0, 210, 0);
      const bg = ctx.createLinearGradient(core.x, core.y, top.x, top.y);
      bg.addColorStop(0, "rgba(120,240,255,.7)"); bg.addColorStop(1, "rgba(34,230,255,0)");
      ctx.strokeStyle = bg; ctx.lineWidth = Math.max(1, 2.2 * core.s);
      ctx.beginPath(); ctx.moveTo(core.x, core.y); ctx.lineTo(top.x, top.y); ctx.stroke();

      /* node drop lines */
      NODES.forEach((n) => {
        const p = P[n.id], f = proj3(n.x, FLOOR, n.z);
        ctx.strokeStyle = "rgba(34,230,255,.12)"; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(f.x, f.y); ctx.stroke();
        ctx.beginPath(); ctx.ellipse(f.x, f.y, 9 * f.s, Math.max(1.5, 9 * f.s * Math.sin(c.pitch)), 0, 0, 6.2832);
        ctx.strokeStyle = "rgba(34,230,255,.3)"; ctx.stroke();
      });

      /* links */
      const arcPt = (l, u) => {
        const mx = (l.A.x + l.B.x) / 2, my = (l.A.y + l.B.y) / 2 + l.arc, mz = (l.A.z + l.B.z) / 2;
        const a = (1 - u) * (1 - u), b = 2 * (1 - u) * u, d = u * u;
        return [a * l.A.x + b * mx + d * l.B.x, a * l.A.y + b * my + d * l.B.y, a * l.A.z + b * mz + d * l.B.z];
      };
      LK.forEach((l) => {
        const pts = [];
        for (let i = 0; i <= 16; i++) { const q = arcPt(l, i / 16); pts.push(proj3(q[0], q[1], q[2])); }
        const isConn = !!active && (l.a === active || l.b === active);
        let rgb = "34,230,255", alpha = 0.5, dash = [], lw = 1.4;
        if (l.status === "degraded") { rgb = "255,176,32"; alpha = 0.8; }
        else if (l.status === "down") { rgb = "255,59,78"; alpha = 0.9; dash = [5, 6]; }
        else if (l.status === "backup") { rgb = "25,245,210"; alpha = L.backup ? 0.95 : 0.3; dash = [9, 6]; }
        if (active && !isConn) alpha *= 0.35;
        if (isConn) { alpha = 1; lw = 2.5; }
        if (L.mode === "failures" && l.status === "down") { alpha = 0.6 + 0.4 * Math.sin(time * 7); lw = 3.2; }
        if (L.mode === "backup" && l.status === "backup") { alpha = 1; lw = 3.4; }
        const avgS = (pts[0].s + pts[16].s) / 2;
        ctx.beginPath(); pts.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
        ctx.strokeStyle = `rgba(${rgb},${alpha})`; ctx.lineWidth = Math.max(0.8, lw * avgS);
        ctx.setLineDash(dash.map((v) => v * Math.max(0.6, avgS)));
        ctx.lineDashOffset = l.status === "backup" ? -time * 28 : 0;
        if (isConn || (L.mode && (l.status === "down" || l.status === "backup"))) { ctx.shadowColor = `rgba(${rgb},.9)`; ctx.shadowBlur = 12; }
        ctx.stroke();
        ctx.shadowBlur = 0; ctx.setLineDash([]);
        if ((l.status === "down" || l.status === "backup") && (showAll || isConn)) {
          const m = pts[8];
          ctx.font = `600 ${Math.max(8, 9 * avgS)}px "JetBrains Mono",ui-monospace,monospace`;
          ctx.textAlign = "center"; ctx.fillStyle = l.status === "down" ? "#ff7a88" : "#4dffe0";
          ctx.shadowColor = "rgba(0,0,0,.9)"; ctx.shadowBlur = 4;
          ctx.fillText(l.status === "down" ? "LINK DOWN" : "BACKUP ROUTE", m.x, m.y - 7);
          ctx.shadowBlur = 0;
        }
      });

      /* holographic rings around core */
      const ringDefs = [
        { R: 62, ax: 0, az: 0, spin: time * 0.6, dash: [2, 8], a: 0.9, lw: 1.8, col: "34,230,255" },
        { R: 88, ax: 1.05 + Math.sin(time * 0.4) * 0.15, az: 0.3, spin: -time * 0.45, dash: [], a: 0.55, lw: 1.4, col: "34,230,255" },
        { R: 112, ax: -0.8, az: 0.6, spin: time * 0.3, dash: [14, 6], a: 0.45, lw: 1.3, col: "25,245,210" },
      ];
      ringDefs.forEach((rg, ri) => {
        ctx.beginPath();
        for (let i = 0; i <= 80; i++) {
          const a = (i / 80) * 6.2832;
          const q = rot(Math.cos(a) * rg.R, 0, Math.sin(a) * rg.R, rg.ax, rg.az, rg.spin);
          const p = proj3(q[0], q[1], q[2]);
          if (i) ctx.lineTo(p.x, p.y); else ctx.moveTo(p.x, p.y);
        }
        ctx.setLineDash(rg.dash.map((v) => v * core.s)); ctx.lineDashOffset = -time * 20;
        ctx.strokeStyle = `rgba(${rg.col},${rg.a})`; ctx.lineWidth = Math.max(0.8, rg.lw * core.s);
        ctx.shadowColor = "rgba(34,230,255,.8)"; ctx.shadowBlur = 8; ctx.stroke(); ctx.shadowBlur = 0; ctx.setLineDash([]);
        if (ri === 1) {
          const a = time * 1.2;
          const q = rot(Math.cos(a) * rg.R, 0, Math.sin(a) * rg.R, rg.ax, rg.az, rg.spin);
          const p = proj3(q[0], q[1], q[2]);
          ctx.beginPath(); ctx.arc(p.x, p.y, 3.2 * core.s + 1, 0, 6.2832); ctx.fillStyle = "#c8fbff"; ctx.shadowColor = "#22e6ff"; ctx.shadowBlur = 10; ctx.fill(); ctx.shadowBlur = 0;
        }
      });
      ctx.font = `600 ${Math.max(8, 9.5 * core.s)}px "JetBrains Mono",ui-monospace,monospace`;
      ctx.textAlign = "center"; ctx.fillStyle = "rgba(160,245,255,.9)";
      ctx.fillText("F.R.I.D.A.Y. CORE", top.x, top.y - 6);

      /* nodes, far to near */
      const order = [...NODES].sort((a, b) => P[b.id].z - P[a.id].z);
      order.forEach((n) => {
        const idx = NODES.indexOf(n);
        const p = P[n.id];
        const isCore = n.id === "rtr-core";
        const r = Math.max(isCore ? 11 : 8, (isCore ? 21 : 14.5) * p.s);
        const col = STATUS_COLOR[n.status], rgb = STATUS_RGB[n.status];
        const isSel = L.selectedId === n.id, isHov = hoverRef.current === n.id;
        const dim = active && active !== n.id && !LINKS.some((l) => (l.a === active && l.b === n.id) || (l.b === active && l.a === n.id));
        ctx.globalAlpha = dim ? 0.55 : 1;
        if (!rm) {
          const ph = (time * (n.status === "failed" ? 1.4 : 0.7) + idx * 0.31) % 1;
          ctx.beginPath(); ctx.arc(p.x, p.y, r * (1.15 + ph * 0.75), 0, 6.2832);
          ctx.strokeStyle = `rgba(${rgb},${(1 - ph) * 0.55})`; ctx.lineWidth = 1.4; ctx.stroke();
        }
        const hg = ctx.createRadialGradient(p.x, p.y, r * 0.4, p.x, p.y, r * 2.2);
        hg.addColorStop(0, `rgba(${rgb},.38)`); hg.addColorStop(1, `rgba(${rgb},0)`);
        ctx.fillStyle = hg; ctx.beginPath(); ctx.arc(p.x, p.y, r * 2.2, 0, 6.2832); ctx.fill();
        ctx.beginPath(); ctx.arc(p.x, p.y, r, 0, 6.2832);
        ctx.fillStyle = "rgba(3,12,24,.94)"; ctx.fill();
        ctx.lineWidth = Math.max(1.5, r * 0.12);
        ctx.strokeStyle = n.status === "failed" && !rm ? `rgba(${rgb},${0.55 + 0.45 * Math.sin(time * 6)})` : col;
        ctx.stroke();
        drawGlyph(ctx, n.type, p.x, p.y, r, n.status === "failed" ? "#ff9aa5" : "#c4f7ff");
        if (isHov && !isSel) { ctx.beginPath(); ctx.arc(p.x, p.y, r * 1.5, 0, 6.2832); ctx.strokeStyle = "rgba(34,230,255,.95)"; ctx.lineWidth = 1.5; ctx.stroke(); }
        if (isSel) {
          ctx.beginPath(); ctx.arc(p.x, p.y, r * 1.65, 0, 6.2832);
          ctx.setLineDash([6, 5]); ctx.lineDashOffset = -time * 20; ctx.strokeStyle = "rgba(255,255,255,.95)"; ctx.lineWidth = 1.6; ctx.stroke(); ctx.setLineDash([]);
        }
        ctx.globalAlpha = 1;
        if (showAll || isSel || isHov || n.status !== "healthy" || isCore) {
          const fs = Math.max(9, Math.min(12, 10.5 * p.s));
          ctx.font = `600 ${fs}px "JetBrains Mono",ui-monospace,monospace`; ctx.textAlign = "center";
          const ty = p.y + r + fs + 3;
          ctx.shadowColor = "rgba(0,0,0,.95)"; ctx.shadowBlur = 5;
          ctx.fillStyle = isSel || isHov ? "#ffffff" : "rgba(200,240,255,.88)";
          ctx.fillText(n.name, p.x, ty);
          if (n.status !== "healthy") { ctx.fillStyle = col; ctx.fillText(n.status === "failed" ? "OFFLINE" : "DEGRADED", p.x, ty + fs + 1); }
          ctx.shadowBlur = 0;
        }
        proj.current[n.id] = { x: p.x, y: p.y, r };
      });

      /* tooltip follow */
      const tip = tipRef.current, hid = hoverRef.current;
      if (tip && hid && P[hid]) {
        const p = P[hid];
        tip.style.transform = `translate(${Math.min(Math.max(4, p.x + 18), w - 218)}px,${Math.min(Math.max(4, p.y - 12), h - 100)}px)`;
      }
    };
    raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, [NODES, LINKS, NODE_BY_ID]);

  /* ---------- wheel zoom (Ctrl/Cmd + scroll, also trackpad pinch) ---------- */
  useEffect(() => {
    const cv = canvasRef.current;
    const onWheel = (e) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      const c = cam.current;
      c.tZoom = clamp(c.tZoom * (e.deltaY < 0 ? 1.12 : 0.89), 0.5, 3.5);
      dirty.current = true;
    };
    cv.addEventListener("wheel", onWheel, { passive: false });
    return () => cv.removeEventListener("wheel", onWheel);
  }, []);

  /* ---------- pointer interaction ---------- */
  const localXY = (e) => { const r = canvasRef.current.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  const hit = (cx, cy) => {
    let best = null, bd = 1e9;
    for (const n of NODES) {
      const p = proj.current[n.id];
      if (!p) continue;
      const d = Math.hypot(p.x - cx, p.y - cy);
      if (d < p.r + 7 && d < bd) { bd = d; best = n.id; }
    }
    return best;
  };
  const onDown = (e) => {
    const cv = canvasRef.current, c = cam.current;
    try { cv.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 1) {
      gesture.current = { sx: e.clientX, sy: e.clientY, panX: c.tPanX, panY: c.tPanY, yaw: c.yawBase, pitch: c.pitch, moved: false, rotate: e.shiftKey || e.button === 2, pinch: null };
      cv.style.cursor = "grabbing";
    } else if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      gesture.current = { ...(gesture.current || {}), moved: true, pinch: { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, z: c.tZoom } };
    }
  };
  const onMove = (e) => {
    const c = cam.current, g = gesture.current;
    if (pointers.current.has(e.pointerId)) pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size >= 2 && g && g.pinch) {
      const [a, b] = [...pointers.current.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      c.tZoom = clamp((g.pinch.z * d) / g.pinch.d, 0.5, 3.5);
      dirty.current = true;
      return;
    }
    if (pointers.current.size === 1 && g) {
      const dx = e.clientX - g.sx, dy = e.clientY - g.sy;
      if (Math.abs(dx) + Math.abs(dy) > 4) g.moved = true;
      if (g.moved) {
        if (g.rotate) { c.yawBase = g.yaw + dx * 0.006; c.pitch = clamp(g.pitch + dy * 0.004, 0.25, 1.1); }
        else { c.panX = c.tPanX = g.panX + dx; c.panY = c.tPanY = g.panY + dy; }
        dirty.current = true;
      }
      return;
    }
    const { x, y } = localXY(e);
    const id = hit(x, y);
    if (id !== hoverRef.current) {
      hoverRef.current = id; setHoverId(id); dirty.current = true;
      canvasRef.current.style.cursor = id ? "pointer" : "grab";
    }
  };
  const onUp = (e) => {
    const g = gesture.current, wasSingle = pointers.current.size === 1;
    pointers.current.delete(e.pointerId);
    try { canvasRef.current.releasePointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    if (pointers.current.size === 0) {
      if (g && !g.moved && wasSingle) { const { x, y } = localXY(e); onSelect(hit(x, y)); }
      gesture.current = null;
      canvasRef.current.style.cursor = hoverRef.current ? "pointer" : "grab";
    } else if (pointers.current.size === 1 && g) {
      const rem = [...pointers.current.values()][0], c = cam.current;
      gesture.current = { sx: rem.x, sy: rem.y, panX: c.tPanX, panY: c.tPanY, yaw: c.yawBase, pitch: c.pitch, moved: true, rotate: false, pinch: null };
    }
  };
  const onCancel = (e) => { pointers.current.delete(e.pointerId); if (!pointers.current.size) gesture.current = null; };
  const onLeave = () => { if (!pointers.current.size && hoverRef.current) { hoverRef.current = null; setHoverId(null); dirty.current = true; } };

  const zoomBy = (f) => { cam.current.tZoom = clamp(cam.current.tZoom * f, 0.5, 3.5); dirty.current = true; };
  const fitView = () => { const c = cam.current; c.tZoom = c.baseZoom; c.tPanX = 0; c.tPanY = 0; dirty.current = true; };
  const resetView = () => { const c = cam.current; c.tZoom = c.baseZoom; c.tPanX = 0; c.tPanY = 0; c.yawBase = -0.4; c.pitch = 0.62; c.phase = 0; dirty.current = true; };

  const sel = selectedId ? NODE_BY_ID[selectedId] : null;
  const hov = hoverId ? NODE_BY_ID[hoverId] : null;
  const selLinks = sel ? LINKS.filter((l) => l.a === sel.id || l.b === sel.id) : [];
  const selBackup = selLinks.find((l) => l.status === "backup");
  const selDown = selLinks.some((l) => l.status === "down");

  return (
    <section id="sec-map" className="panel map-panel a-map">
      <header className="pt">
        <h2>3D FRIDAY NETWORK COMMAND MAP</h2>
        <div className="pt-r"><span className="sim-tag">PERSISTED TOPOLOGY</span></div>
      </header>
      {NODES.length === 0 && <div className="note">No network topology configured. Add devices in Network Topology.</div>}
      <div className="map-wrap" ref={wrapRef}>
        <canvas
          ref={canvasRef}
          tabIndex={0}
          role="img"
          aria-label={`Interactive topology map with ${NODES.length} persisted devices. Drag to pan, Control plus scroll to zoom.`}
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onCancel} onPointerLeave={onLeave}
          onContextMenu={(e) => e.preventDefault()}
        />
        <div className="map-sim">SIMULATION MODE · PERSISTED TOPOLOGY</div>
        <div className="map-ctrl">
          <button className="cbtn" onClick={() => zoomBy(1.25)} aria-label="Zoom in" title="Zoom in"><Ico n="zin" size={17} /></button>
          <button className="cbtn" onClick={() => zoomBy(0.8)} aria-label="Zoom out" title="Zoom out"><Ico n="zout" size={17} /></button>
          <button className="cbtn" onClick={resetView} aria-label="Reset view" title="Reset view"><Ico n="reset" size={17} /></button>
          <button className="cbtn" onClick={fitView} aria-label="Fit topology" title="Fit topology"><Ico n="fit" size={17} /></button>
          <div className="cdiv" />
          <button className={`cbtn${orbit ? " on" : ""}`} onClick={() => setOrbit((v) => !v)} aria-pressed={orbit} aria-label="Toggle auto-orbit" title="Auto-orbit"><Ico n="orbit" size={17} /></button>
          <button className={`cbtn${backup ? " on" : ""}`} onClick={() => setBackup((v) => !v)} aria-pressed={backup} aria-label="Toggle backup route highlight" title="Backup route highlight"><Ico n="route" size={17} /></button>
        </div>
        <div className="map-leg">
          <div>
            <span><i style={{ background: STATUS_COLOR.healthy }} />Healthy</span>
            <span><i style={{ background: STATUS_COLOR.warning }} />Degraded</span>
            <span><i style={{ background: STATUS_COLOR.failed }} />Failed</span>
            <span><i style={{ background: LINK_COLOR.backup }} />Backup route</span>
          </div>
          <div>
            {Object.keys(TYPE_LABEL).map((t) => (
              <span key={t}><DeviceGlyph type={t} size={14} color="#9fefff" />{TYPE_LABEL[t]}</span>
            ))}
          </div>
        </div>
        <div className="map-hint">DRAG: PAN · CTRL+SCROLL: ZOOM · SHIFT+DRAG: ROTATE</div>
        {hov && (
          <div className="tip" ref={tipRef}>
            <b>{hov.name}</b>
            <div><span>TYPE</span><span>{TYPE_LABEL[hov.type]}</span></div>
            <div><span>IP</span><span>{hov.ip}</span></div>
            <div><span>STATUS</span><span style={{ color: STATUS_COLOR[hov.status] }}>{STATUS_LABEL[hov.status]}</span></div>
            <div><span>LINKS</span><span>{LINKS.filter((l) => l.a === hov.id || l.b === hov.id).length}</span></div>
          </div>
        )}
        {sel && (
          <div className="dev-panel" role="dialog" aria-label={`Device details for ${sel.name}`}>
            <div className="dev-h">
              <DeviceGlyph type={sel.type} size={26} color={STATUS_COLOR[sel.status]} />
              <div><b>{sel.name}</b><span>{TYPE_LABEL[sel.type]} · {sel.ip}</span></div>
              <button className="icon-btn sm" onClick={() => onSelect(null)} aria-label="Close device panel"><Ico n="close" size={14} /></button>
            </div>
            <div className="dev-row"><span>STATUS</span><b style={{ color: STATUS_COLOR[sel.status] }}>{STATUS_LABEL[sel.status]}</b></div>
            <div className="dev-row"><span>ROLE</span><b>{sel.role}</b></div>
            <div className="dev-sub">CONNECTED LINKS ({selLinks.length})</div>
            <ul>
              {selLinks.map((l) => {
                const peer = NODE_BY_ID[l.a === sel.id ? l.b : l.a];
                return (
                  <li key={l.id} onClick={() => onSelect(peer.id)} title={`Select ${peer.name}`}>
                    <i className="dot" style={{ background: LINK_COLOR[l.status], color: LINK_COLOR[l.status], animation: "none" }} />
                    <span>{peer.name}</span>
                    <em style={{ color: LINK_COLOR[l.status] }}>{LINK_LABEL[l.status]}</em>
                    <small>{l.bw}</small>
                  </li>
                );
              })}
            </ul>
            {selDown && selBackup && <div className="dev-note ok">Backup route available via {NODE_BY_ID[selBackup.a === sel.id ? selBackup.b : selBackup.a].name}.</div>}
            {selDown && !selBackup && <div className="dev-note crit">Failed link detected. No backup route configured.</div>}
            <div className="dev-foot">DEVICE AND LINK STATES FROM BACKEND</div>
          </div>
        )}
      </div>
    </section>
  );
});

/* ============================ RIGHT PANELS ============================ */
const TopSources = memo(function TopSources({ alerts }) {
  return (
    <Panel id="sec-intel" className="" title="RECORDED ALERTS" tag="LIVE BACKEND RECORDS" delay={200}>
      <div className="ts">
        <table className="tbl">
          <thead><tr><th>EVENT</th><th>AFFECTED COMPONENT</th><th>SEVERITY</th><th>STATUS</th></tr></thead>
          <tbody>
            {alerts.slice(0, 5).map((alert) => (
              <tr key={alert.id}>
                <td><span className="ip">{alert.title}</span><span className="sub">{alert.created_at ? new Date(alert.created_at).toLocaleString() : "Recorded event"}</span></td>
                <td>{alert.affected_component}</td>
                <td><span className="sev" style={{ "--c": SEV[alert.severity] ? SEV[alert.severity].c : SEV.INFO.c }}>{alert.severity}</span></td>
                <td className="num">{alert.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {alerts.length === 0 && <div className="empty">No persisted alerts have been recorded.</div>}
      </div>
    </Panel>
  );
});

/* ============================ CONNECTION HEALTH ============================ */
const HealthPanel = memo(function HealthPanel({ topology, selectedId, onSelect }) {
  const { nodes: NODES, links: LINKS, nodeById: NODE_BY_ID } = useMemo(() => normalizeTopology(topology), [topology]);
  const healthy = NODES.filter((node) => node.status === "healthy").length;
  const degraded = NODES.filter((node) => node.status === "warning").length;
  const failed = NODES.filter((node) => node.status === "failed").length;
  const failedLinks = LINKS.filter((link) => link.status === "down").length;
  const sx = (x) => 22 + ((x + 360) / 720) * 356;
  const sz = (z) => 14 + ((z + 270) / 570) * 104;
  return (
    <Panel id="sec-health" className="a-health" title="CONNECTION HEALTH" tag="LIVE TOPOLOGY" delay={420}>
      {NODES.length === 0 && <div className="note">No persisted topology is available.</div>}
      <div className="hl-map">
        <svg viewBox="0 0 400 132" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Compact topology overview">
          {LINKS.map((l) => {
            const A = NODE_BY_ID[l.a], B = NODE_BY_ID[l.b];
            return (
              <line key={l.id} x1={sx(A.x)} y1={sz(A.z)} x2={sx(B.x)} y2={sz(B.z)}
                stroke={LINK_COLOR[l.status]} strokeWidth={l.status === "up" ? 1.2 : 1.8}
                strokeOpacity={l.status === "up" ? 0.55 : 0.95}
                strokeDasharray={l.status === "down" ? "4 4" : l.status === "backup" ? "6 4" : undefined}
                className={l.status === "up" ? "flow" : undefined} />
            );
          })}
          {NODES.map((n) => (
            <g key={n.id} onClick={() => onSelect(n.id)} style={{ cursor: "pointer" }}>
              <title>{`${n.name} · ${STATUS_LABEL[n.status]}`}</title>
              {selectedId === n.id && <circle cx={sx(n.x)} cy={sz(n.z)} r="10" fill="none" stroke="#fff" strokeDasharray="3 3" />}
              <circle cx={sx(n.x)} cy={sz(n.z)} r="7" fill="#04101c" stroke={STATUS_COLOR[n.status]} strokeWidth="2" />
              <circle cx={sx(n.x)} cy={sz(n.z)} r="2.4" fill={STATUS_COLOR[n.status]} />
            </g>
          ))}
        </svg>
      </div>
      <div className="tiles">
        <div className="tile"><b style={{ color: "#22f09a" }}>{healthy}</b><span>HEALTHY</span></div>
        <div className="tile"><b style={{ color: "#ffb020" }}>{degraded}</b><span>DEGRADED</span></div>
        <div className="tile"><b style={{ color: "#ff3b4e" }}>{failed}</b><span>OFFLINE</span></div>
        <div className="tile"><b style={{ color: "#ff3b4e" }}>{failedLinks}</b><span>FAILED LINKS</span></div>
      </div>
      <div className="hl-f">
        {NODES.length} DEVICES · {LINKS.length} LINKS
        <div className="hl-leg">
          <span><i style={{ background: "#22f09a" }} />Healthy</span>
          <span><i style={{ background: "#ffb020" }} />Degraded</span>
          <span><i style={{ background: "#ff3b4e" }} />Failed</span>
          <span><i style={{ background: "#22e6ff" }} />Active link</span>
        </div>
      </div>
    </Panel>
  );
});

/* ============================ ALERTS ============================ */
const AlertsPanel = memo(function AlertsPanel({ alerts, onView }) {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("ALL");
  const [sort, setSort] = useState({ key: "time", dir: "desc" });
  const rows = useMemo(() => {
    const ql = q.trim().toLowerCase();
    const r = alerts.filter((a) =>
      (category === "ALL" || alertCategory(a) === category)
      && (!ql || [a.event, a.src, a.dst, a.proto, a.desc, a.status, a.sev].join(" ").toLowerCase().includes(ql))
    );
    const m = sort.dir === "asc" ? 1 : -1;
    return [...r].sort((a, b) => {
      let x, y;
      switch (sort.key) {
        case "sev": x = SEV[a.sev].rank; y = SEV[b.sev].rank; break;
        case "event": x = a.event; y = b.event; break;
        case "status": x = a.status; y = b.status; break;
        default: x = a.time.getTime(); y = b.time.getTime();
      }
      return (x > y ? 1 : x < y ? -1 : 0) * m;
    });
  }, [alerts, q, category, sort]);
  const toggle = (key) => setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: key === "event" || key === "status" ? "asc" : "desc" }));
  const arrow = (key) => (sort.key === key ? (sort.dir === "asc" ? " ▲" : " ▼") : "");
  const counts = useMemo(() => {
    const c = { ALL: alerts.length };
    ALERT_CATEGORIES.slice(1).forEach((item) => {
      c[item] = alerts.filter((alert) => alertCategory(alert) === item).length;
    });
    return c;
  }, [alerts]);
  return (
    <Panel id="sec-alerts" className="a-alerts" title="RECORDED ALERTS" delay={480}
      right={<span className="sim-tag">PERSISTED BACKEND EVENTS</span>}>
      <div className="note">Recorded application alerts. These are not packet-capture or external threat-intelligence detections.</div>
      <div className="tb">
        <label className="srch">
          <Ico n="search" size={16} />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search events, devices, IPs…" aria-label="Search alerts" />
        </label>
        <div className="chips alert-category-tabs" role="tablist" aria-label="Filter recorded alerts">
          {ALERT_CATEGORIES.map((item) => (
            <button
              key={item}
              type="button"
              role="tab"
              className={`chip alert-category alert-category-${item.toLowerCase()}${category === item ? " on" : ""}`}
              style={item !== "ALL" ? { "--alert-category": ALERT_CATEGORY_COLOURS[item] } : undefined}
              onClick={() => setCategory(item)}
              aria-selected={category === item}
            >
              <span>{item}</span>
              <strong>{counts[item]}</strong>
            </button>
          ))}
        </div>
      </div>
      <div className="tw">
        <table className="tbl">
          <thead>
            <tr>
              <th><button onClick={() => toggle("time")}>TIME{arrow("time")}</button></th>
              <th><button onClick={() => toggle("sev")}>SEVERITY{arrow("sev")}</button></th>
              <th><button onClick={() => toggle("event")}>EVENT{arrow("event")}</button></th>
              <th className="c-src">SOURCE DEVICE</th>
              <th className="c-dst">DESTINATION DEVICE</th>
              <th className="c-proto">PROTOCOL</th>
              <th className="c-desc">DESCRIPTION</th>
              <th><button onClick={() => toggle("status")}>STATUS{arrow("status")}</button></th>
              <th>ACTION</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id}>
                <td className="mono">{fmtTime(a.time)}</td>
                <td><span className="sev" style={{ "--c": SEV[a.sev].c }}>{a.sev}</span></td>
                <td className="ev">{a.event}</td>
                <td className="mono c-src">{a.src}</td>
                <td className="mono c-dst">{a.dst}</td>
                <td className="mono c-proto">{a.proto}</td>
                <td className="c-desc" style={{ color: "var(--mut)", minWidth: 200 }}>{a.desc}</td>
                <td><span className={`st ${a.status}`}>{a.status}</span></td>
                <td><button className="vbtn" onClick={() => onView(a)} aria-label={`View details for ${a.event}`}><Ico n="eye" size={13} />VIEW</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <div className="empty">{alerts.length === 0 ? "No alerts recorded." : "No alerts match your filters."}</div>}
      </div>
    </Panel>
  );
});

/* ============================ MODAL ============================ */
function Modal({ title, onClose, children }) {
  useEffect(() => {
    const f = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [onClose]);
  return (
    <div className="modal-bg" onClick={onClose}>
      <div className="panel modal" role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <header className="pt">
          <h2>{title}</h2>
          <button className="icon-btn sm" onClick={onClose} aria-label="Close dialog"><Ico n="close" size={16} /></button>
        </header>
        <div className="modal-b">{children}</div>
      </div>
    </div>
  );
}

function FlatNetworkMap({ topology, selectedId, onSelect, loading }) {
  const devices = topology?.devices || [];
  const links = topology?.links || [];
  const positions = devices.map((device, index) => {
    const column = index % 4;
    const row = Math.floor(index / 4);
    return {
      id: device.device_id,
      x: 110 + column * 230,
      y: 100 + row * 150,
      device,
    };
  });
  const positionById = Object.fromEntries(positions.map((item) => [item.id, item]));
  return (
    <section id="sec-map" className="panel map-panel a-map">
      <header className="pt">
        <h2>NETWORK TOPOLOGY MAP</h2>
        <div className="pt-r"><span className="sim-tag">PERSISTED BACKEND STATE</span></div>
      </header>
      {loading ? (
        <div className="empty">Loading persisted topology…</div>
      ) : !topology ? (
        <div className="empty">Topology data unavailable.</div>
      ) : devices.length === 0 ? (
        <div className="empty">No network topology configured. Add devices in Network Topology.</div>
      ) : (
        <div className="flat-network-map" role="img" aria-label={`Topology map with ${devices.length} devices and ${links.length} links`}>
          <svg viewBox="0 0 850 520" preserveAspectRatio="xMidYMid meet">
            {links.map((link) => {
              const source = positionById[link.source];
              const target = positionById[link.target];
              if (!source || !target) return null;
              const failed = link.status === "FAILED" || link.status === "FAILURE_CONFIRMED" || link.status === "OFFLINE";
              return (
                <line
                  key={link.id}
                  x1={source.x}
                  y1={source.y}
                  x2={target.x}
                  y2={target.y}
                  stroke={failed ? "#DC2626" : "#2563EB"}
                  strokeWidth={failed ? 3 : 2}
                  strokeDasharray={failed ? "8 6" : undefined}
                  opacity="0.9"
                />
              );
            })}
            {positions.map((item) => {
              const failed = ["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "UNRESOLVED", "RECOVERY_FAILED"].includes(item.device.status);
              const selected = selectedId === item.id;
              return (
                <g
                  key={item.id}
                  role="button"
                  tabIndex="0"
                  aria-label={`${item.device.name}, ${item.device.status}`}
                  onClick={() => onSelect(item.id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") onSelect(item.id);
                  }}
                  transform={`translate(${item.x} ${item.y})`}
                  style={{ cursor: "pointer" }}
                >
                  {selected && <circle r="45" fill="none" stroke="#ffffff" strokeWidth="2" strokeDasharray="6 5" />}
                  <circle r="30" fill="#FFFFFF" stroke={failed ? "#DC2626" : "#16A34A"} strokeWidth="2" />
                  <text y="-40" textAnchor="middle" fill="#172B4D" fontSize="12">{item.device.name}</text>
                  <text y="4" textAnchor="middle" fill={failed ? "#B91C1C" : "#15803D"} fontSize="10">{item.device.status}</text>
                </g>
              );
            })}
          </svg>
        </div>
      )}
    </section>
  );
}

/* ============================ APP ============================ */
export default function App({
  user,
  role,
  dashboard,
  topology,
  monitoring,
  alerts: backendAlerts = [],
  trafficObservations = [],
  mlStatus = null,
  mlEvaluations = [],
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
  onMonitoringAction,
  onAlertAction,
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [sideActive, setSideActive] = useState("command");
  const [headActive, setHeadActive] = useState("command");
  useEffect(() => {
    const sideMatch = SIDE_ITEMS.find((item) => item.section === activeSection);
    if (sideMatch) setSideActive(sideMatch.k);
    const headMatch = HEAD_ITEMS.find((item) => item.section === activeSection);
    if (headMatch) setHeadActive(headMatch.k);
  }, [activeSection]);
  const [selectedId, setSelectedId] = useState(null);
  const [modal, setModal] = useState(null);
  const [lastRead, setLastRead] = useState(0);
  const alerts = useMemo(() => backendAlerts.map((alert) => ({
    id: alert.id,
    sev: SEV[alert.severity] ? alert.severity : "INFO",
    event: alert.title,
    src: alert.affected_component,
    dst: alert.incident_id ? `INCIDENT ${alert.incident_id}` : "FRIDAY AI",
    proto: "—",
    desc: alert.description,
    status: alert.status,
    time: new Date(alert.created_at),
    backend: alert,
  })), [backendAlerts]);
  const unread = useMemo(() => alerts.filter((a) => a.id > lastRead && (a.sev === "CRITICAL" || a.sev === "HIGH")).length, [alerts, lastRead]);
  const onSide = useCallback((item) => {
    setSideActive(item.k);
    setDrawer(false);
    onNavigate(item.section);
  }, [onNavigate]);
  const onHead = useCallback((item) => {
    setHeadActive(item.k);
    setDrawer(false);
    onNavigate(item.section);
  }, [onNavigate]);
  const openAlert = useCallback((a) => setModal({ type: "alert", alert: a }), []);
  const closeModal = useCallback(() => setModal(null), []);
  const markRead = useCallback(() => setLastRead(alerts.length ? Math.max(...alerts.map((alert) => alert.id)) : 0), [alerts]);
  const detail = modal && modal.type === "alert" ? modal.alert : null;
  const system = dashboard?.system;

  return (
    <div className="fr-app">
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <Header
        active={headActive}
        onNav={onHead}
        onMenu={() => setDrawer(true)}
        alerts={alerts}
        unread={unread}
        onRead={markRead}
        onOpenAlert={openAlert}
        user={user}
        role={role}
        onLogout={onLogout}
      />

      <div className="body">
        {drawer && <div className="scrim" onClick={() => setDrawer(false)} aria-hidden="true" />}

        <Sidebar
          collapsed={collapsed}
          onCollapse={() => setCollapsed((c) => !c)}
          open={drawer}
          active={sideActive}
          onSelect={onSide}
          system={system}
          monitoring={monitoring}
          role={role}
        />

        <main className="main" id="main-content" tabIndex="-1">
          {activeSection === "overview" ? (
            <>
              {pageError && <div className="mode-note mode-error" role="alert">{pageError}</div>}
              {notice && <div className="mode-note" role="status">{notice}</div>}
              <MetricsRow metrics={dashboard?.metrics} loading={loading || !dashboard} />
              <div className="mode-note">NETWORK MODE: {system?.mode || "LOADING"} · PERSISTED APPLICATION STATE</div>
              <div className="map-actions">
                {role === "ADMINISTRATOR" && (
                  <>
                    <button type="button" className="cbtn" disabled={busy || monitoring?.running} onClick={() => onMonitoringAction("start")}>Start monitoring</button>
                    <button type="button" className="cbtn" disabled={busy || !monitoring?.running} onClick={() => onMonitoringAction("stop")}>Stop monitoring</button>
                  </>
                )}
                <button type="button" className="cbtn" disabled={busy} onClick={() => onMonitoringAction("check")}>Run health check</button>
                <span>{monitoring?.last_error ? `Monitoring error: ${monitoring.last_error}` : `Monitoring: ${monitoring?.running ? "RUNNING" : system?.monitoring || "UNAVAILABLE"}`}</span>
                <button type="button" className="cbtn" disabled={busy || loading} onClick={onRefresh}>Refresh data</button>
              </div>

              <div className="grid">
                <FlatNetworkMap topology={topology} selectedId={selectedId} onSelect={setSelectedId} loading={loading} />
                <div className="stack">
                  <TopSources alerts={backendAlerts} />
                  <Panel id="sec-data" title="AI ANOMALY STATUS" tag={mlStatus?.status || "MODEL NOT TRAINED"} delay={260}>
                    <div className="hl-tiles">
                      <div className="tile"><b>{dashboard ? trafficObservations.length : "—"}</b><span>RECENT OBSERVATIONS</span></div>
                      <div className="tile"><b>{dashboard?.metrics?.detected_anomalies ?? "—"}</b><span>DETECTED ANOMALIES</span></div>
                      <div className="tile"><b>{dashboard ? mlPredictions.filter((item) => item.classification === "ANOMALOUS").length : "—"}</b><span>RECENT ANOMALIES</span></div>
                    </div>
                    {mlStatus?.last_evaluation ? (
                      <div className="note">
                        F1 {mlStatus.last_evaluation.f1_score ?? "—"} · Recall {mlStatus.last_evaluation.recall ?? "—"} · FPR {mlStatus.last_evaluation.false_positive_rate ?? "—"}
                      </div>
                    ) : (
                      <div className="empty">EVALUATION NOT AVAILABLE</div>
                    )}
                    {networkMetrics?.packet_loss_pct != null && (
                      <div className="note">Packet loss: {networkMetrics.packet_loss_pct}%</div>
                    )}
                  </Panel>
                </div>
                <HealthPanel topology={topology} selectedId={selectedId} onSelect={setSelectedId} />
                <AlertsPanel alerts={alerts} onView={openAlert} />
              </div>
            </>
          ) : (
            <section className="feature-workspace" aria-label={pageTitle}>
              <header className="feature-page-header">
                <div>
                  <p>FRIDAY AI / {system?.mode || "SIMULATION"}</p>
                  <h1>{pageTitle}</h1>
                </div>
              </header>
              {pageError && <div className="mode-note mode-error" role="alert">{pageError}</div>}
              {notice && <div className="mode-note" role="status">{notice}</div>}
              <div className="feature-page-content">{featureContent}</div>
            </section>
          )}

          <footer className="foot">
            FRIDAY AI · PERSISTED TOPOLOGY / METRICS / ALERTS ARE APPLICATION DATA · EXTERNAL TELEMETRY IS NOT CONNECTED
          </footer>
        </main>
      </div>

      {detail && (
        <Modal title="ALERT DETAILS" onClose={closeModal}>
          <p className="note" style={{ padding: 0, marginBottom: 12 }}>
            Persisted application alert. It is not a packet-capture or external threat-intelligence event.
          </p>
          <dl className="kv">
            <dt>SEVERITY</dt>
            <dd><span className="sev" style={{ "--c": SEV[detail.sev].c }}>{detail.sev}</span></dd>
            <dt>EVENT</dt>
            <dd>{detail.event}</dd>
            <dt>TIME</dt>
            <dd>{detail.time.toLocaleString("en-IN", { hour12: false })}</dd>
            <dt>SOURCE</dt>
            <dd style={{ fontFamily: "var(--mono)" }}>{detail.src}</dd>
            <dt>DESTINATION</dt>
            <dd style={{ fontFamily: "var(--mono)" }}>{detail.dst}</dd>
            <dt>PROTOCOL</dt>
            <dd style={{ fontFamily: "var(--mono)" }}>{detail.proto}</dd>
            <dt>DESCRIPTION</dt>
            <dd>{detail.desc}</dd>
            <dt>STATUS</dt>
            <dd><span className={`st ${detail.status}`}>{detail.status}</span></dd>
            <dt>DATA SOURCE</dt>
            <dd style={{ color: "var(--cyan)" }}>FRIDAY AI application database</dd>
          </dl>
          <div className="record-actions">
            {detail.backend?.status === "OPEN" && (
              <button type="button" disabled={busy} onClick={() => { onAlertAction(detail.id, "acknowledge"); closeModal(); }}>Acknowledge</button>
            )}
            {detail.backend?.status !== "RESOLVED" && (
              <button type="button" disabled={busy} onClick={() => { onAlertAction(detail.id, "resolve"); closeModal(); }}>Resolve</button>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
