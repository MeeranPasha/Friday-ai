import "../../styles/jarvis-dashboard.css";
import React, { useState, useEffect, useRef, useMemo, useCallback, memo } from "react";
import {
  NetworkCommandMap,
  normalizeTopologyFor3D,
  STATUS_COLOR,
  STATUS_LABEL,
  LINK_COLOR,
} from "../topology/NetworkCommandMap";
import { SPEED_PRESETS } from "./usePacketSimulation";

/* =====================================================================
   FRIDAY AI — FAULT RECOVERY AND INTELLIGENT DEFENSE ASSISTANT
   Command Centre Dashboard integrated with the authoritative Flask backend.
   ===================================================================== */

const SEV = {
  CRITICAL: { c: "#ff3b4e", rank: 5 },
  HIGH: { c: "#ff7a1a", rank: 4 },
  MEDIUM: { c: "#ffb020", rank: 3 },
  LOW: { c: "#38c6ff", rank: 2 },
  INFO: { c: "#4d8dff", rank: 1 },
  RECOVERY: { c: "#22f09a", rank: 0 },
};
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

function formatMetric(value) {
  return value === null || value === undefined ? "—" : `${Math.round(value)} ms`;
}

function packetStatusLabel(status) {
  const s = String(status || "").toUpperCase();
  if (s === "SUCCESS" || s === "DELIVERED") return "DELIVERED";
  if (["FAILED", "DROPPED", "CANCELLED"].includes(s)) return s;
  if (s === "CREATED" || s === "QUEUED") return "WAITING";
  return "IN TRANSIT";
}

function useReducedMotion() {
  const get = () => typeof window !== "undefined" && !!window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [r, setR] = useState(get);
  useEffect(() => {
    if (!window.matchMedia) return undefined;
    const m = window.matchMedia("(prefers-reduced-motion: reduce)");
    const f = () => setR(m.matches);
    if (m.addEventListener) m.addEventListener("change", f);
    else m.addListener(f);
    return () => {
      if (m.removeEventListener) m.removeEventListener("change", f);
      else m.removeListener(f);
    };
  }, []);
  return r;
}

function BackgroundFX({ enabled, reduced }) {
  const ref = useRef(null);
  useEffect(() => {
    const cv = ref.current;
    if (!cv) return undefined;
    const ctx = cv.getContext("2d");
    if (!ctx) return undefined;
    let w = 0;
    let h = 0;
    let raf = 0;
    let last = performance.now();
    let t = 0;
    const resize = () => {
      w = window.innerWidth;
      h = window.innerHeight;
      cv.width = w;
      cv.height = h;
      ctx.clearRect(0, 0, w, h);
    };
    resize();
    window.addEventListener("resize", resize);
    if (!enabled || reduced) {
      ctx.clearRect(0, 0, w, h);
      return () => window.removeEventListener("resize", resize);
    }
    const P = Array.from({ length: 50 }, (_, i) => ({
      x: ((i * 97) % 100) / 100,
      y: ((i * 53) % 100) / 100,
      r: 0.6 + (((i * 31) % 10) / 10) * 1.4,
      s: 0.01 + (((i * 17) % 10) / 10) * 0.03,
      ph: i,
    }));
    const frame = (now) => {
      raf = requestAnimationFrame(frame);
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      t += dt;
      ctx.clearRect(0, 0, w, h);
      for (const p of P) {
        p.y -= p.s * dt;
        if (p.y < -0.02) p.y = 1.02;
        const a = 0.14 + 0.18 * (0.5 + 0.5 * Math.sin(t * 1.2 + p.ph));
        ctx.beginPath();
        ctx.arc(p.x * w + Math.sin(t * 0.3 + p.ph) * 14, p.y * h, p.r, 0, 6.2832);
        ctx.fillStyle = `rgba(80,230,255,${a})`;
        ctx.fill();
      }
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, [enabled, reduced]);
  return <canvas ref={ref} className="fr-fx" aria-hidden="true" />;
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
    <div className="clk">
      <span>{now.toLocaleDateString("en-IN", { weekday: "short", day: "2-digit", month: "short", year: "numeric" })}</span>
      <b>{now.toLocaleTimeString("en-IN", { hour12: false })}</b>
    </div>
  );
}

const SIDE_ITEMS = [
  { k: "command", label: "Command Centre", icon: "command", section: "overview" },
  { k: "topology", label: "Network Topology", icon: "topology", section: "topology" },
  { k: "monitor", label: "Live Monitoring", icon: "monitor", section: "monitoring" },
  { k: "packet", label: "Packet Inspector", icon: "packet", section: "simulation" },
  { k: "sim", label: "Failure Simulation", icon: "sim", section: "overview", mode: "failures", target: "sim-deck" },
  { k: "recovery", label: "Automatic Recovery", icon: "recovery", section: "recovery" },
  { k: "alerts", label: "Alerts and Incidents", icon: "alerts", section: "alerts" },
  { k: "analytics", label: "Analytics", icon: "analytics", section: "analytics" },
  { k: "reports", label: "Reports", icon: "reports", section: "reports" },
  { k: "settings", label: "System Settings", icon: "settings", section: "settings" },
];

const HEAD_ITEMS = [
  { k: "command", label: "COMMAND CENTRE", section: "overview" },
  { k: "topology", label: "DEMO NETWORKS", section: "topology" },
  { k: "packet", label: "SIMULATION", section: "simulation" },
  { k: "monitor", label: "MONITORING", section: "monitoring" },
  { k: "recovery", label: "RECOVERY", section: "recovery" },
  { k: "alerts", label: "ALERTS", section: "alerts" },
  { k: "reports", label: "REPORTS", section: "reports" },
];

const pad2 = (n) => String(n).padStart(2, "0");
const fmtTime = (d) => `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;

const ICON = {
  command: <><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></>,
  topology: <><circle cx="12" cy="5" r="2.2" /><circle cx="5" cy="19" r="2.2" /><circle cx="19" cy="19" r="2.2" /><path d="M12 7.2V12M12 12L5.8 17M12 12l6.2 5" /></>,
  monitor: <><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4M6 11h3l2-3 3 5 1.5-2H18" /></>,
  packet: <><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z" /><path d="M4 7.5L12 12l8-4.5M12 12v9" /></>,
  sim: <path d="M13 2L4 14h7l-1 8 9-12h-7z" />,
  recovery: <><path d="M20 12a8 8 0 1 1-2.3-5.6" /><path d="M20 4v4h-4" /></>,
  alerts: <><path d="M6 16V11a6 6 0 1 1 12 0v5l2 2H4z" /><path d="M10 21h4" /></>,
  analytics: <><path d="M3 3v18h18" /><path d="M7 15l4-5 3 3 5-7" /></>,
  reports: <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v4h4M9 12h6M9 16h6" /></>,
  settings: <><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9L7 7M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" /></>,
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

function Logo() {
  return (
    <svg viewBox="0 0 64 64" role="img" aria-label="FRIDAY AI logo">
      <defs>
        <linearGradient id="frg1" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#7df3ff" /><stop offset="1" stopColor="#12b8ff" /></linearGradient>
        <radialGradient id="frg2"><stop offset="0" stopColor="#22e6ff" stopOpacity=".55" /><stop offset="1" stopColor="#22e6ff" stopOpacity="0" /></radialGradient>
      </defs>
      <circle cx="32" cy="32" r="30" fill="url(#frg2)" />
      <polygon points="32,3 57,17.5 57,46.5 32,61 7,46.5 7,17.5" fill="rgba(34,230,255,.07)" stroke="url(#frg1)" strokeWidth="2" />
      <circle className="lg-spin" cx="32" cy="32" r="19" fill="none" stroke="#22e6ff" strokeWidth="1.4" strokeDasharray="6 5" />
      <path d="M24 44V21h19M24 31.5h14" fill="none" stroke="url(#frg1)" strokeWidth="4" strokeLinecap="square" />
      <circle cx="44" cy="41" r="3" fill="#22e6ff" />
    </svg>
  );
}

function Header({ active, onNav, onMenu, alerts, unread, onRead, onClearResolved, networkName, onOpenAlert, user, role, onLogout, onOpenVisualSettings }) {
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
      <button type="button" className="icon-btn burger" onClick={onMenu} aria-label="Open navigation menu"><Ico n="menu" /></button>
      <div className="brand">
        <Logo />
        <div>
          <h1>FRIDAY AI</h1>
          <p>FAULT RECOVERY AND INTELLIGENT DEFENSE ASSISTANT</p>
        </div>
      </div>
      <nav className="hnav" aria-label="Sections">
        {HEAD_ITEMS.map((it) => (
          <button
            type="button"
            key={it.k}
            className={active === it.k ? "on" : ""}
            onClick={() => onNav(it)}
            aria-current={active === it.k ? "page" : undefined}
          >
            {it.label}
          </button>
        ))}
      </nav>
      <div className="hr">
        <Clock />
        <button type="button" className="icon-btn" onClick={onOpenVisualSettings} aria-label="Display settings" title="Display settings">
          <Ico n="settings" size={17} />
        </button>
        <div className="bell-box" ref={boxRef}>
          <button type="button" className="icon-btn bell" onClick={() => setOpen((o) => !o)} aria-label={`Notifications, ${unread} unread`} aria-expanded={open}>
            <Ico n="alerts" />
            {unread > 0 && <span className="badge">{unread > 99 ? "99+" : unread}</span>}
          </button>
          {open && (
            <div className="panel notif">
              <header className="pt"><h2>NOTIFICATIONS</h2><span className="sim-tag">{unread} UNREAD</span></header>
              <ul>
                {alerts.length === 0 ? (
                  <li className="empty">No persisted alerts recorded.</li>
                ) : alerts.slice(0, 8).map((a) => (
                  <li key={a.id} className={a.status === "OPEN" ? "unread" : ""} onClick={() => { setOpen(false); onOpenAlert(a); }}>
                    <i className="dot" style={{ background: SEV[a.sev].c, color: SEV[a.sev].c }} />
                    <div>
                      <b>{a.sev} · {a.event}</b>
                      <span>{a.src} · {a.dst}{networkName ? ` · ${networkName}` : ""}</span>
                      <small style={{ color: "var(--mut)", display: "block" }}>{a.desc}</small>
                    </div>
                    <span>{fmtTime(a.time)}</span>
                  </li>
                ))}
              </ul>
              <div className="nf">
                <button type="button" className="link-btn" onClick={onRead}>MARK ALL READ</button>
                {onClearResolved && (
                  <button type="button" className="link-btn" onClick={onClearResolved}>CLEAR RESOLVED</button>
                )}
              </div>
            </div>
          )}
        </div>
        <div className="user">
          <div className="avatar"><Ico n="user" size={20} /></div>
          <div className="user-t"><b>{user?.username || "OPERATOR"}</b><span>{role === "ADMINISTRATOR" ? "Administrator" : "Security Analyst"}</span></div>
          <button type="button" className="icon-btn" onClick={onLogout} aria-label="Log out" title="Log out"><Ico n="logout" size={17} /></button>
        </div>
      </div>
    </header>
  );
}

function Sidebar({ collapsed, onCollapse, open, active, onSelect, system, monitoring, topology, role }) {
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
          <button type="button" className="icon-btn sm col-btn" onClick={onCollapse} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} title={collapsed ? "Expand" : "Collapse"}><Ico n="chev" size={16} /></button>
        </div>
        <nav>
          {SIDE_ITEMS.filter((item) => item.k !== "settings" || role === "ADMINISTRATOR").map((it) => (
            <button type="button" key={it.k} className={`sb-item${active === it.k ? " on" : ""}`} onClick={() => onSelect(it)} title={it.label} aria-current={active === it.k ? "page" : undefined}>
              <Ico n={it.icon} size={19} /><span className="sb-txt">{it.label}</span>
            </button>
          ))}
        </nav>
      </div>
      <div className="panel side-sys">
        <div className="side-head"><span className="lbl">SYSTEM STATUS</span></div>
        <div className="sys-ver">{topology?.active_network?.name || `FRIDAY AI · ${system?.mode || "LOADING"}`}</div>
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

function MetricCard({ label, value, unit, lines, tone, delay, tag = "BACKEND" }) {
  return (
    <div className={`panel mc tone-${tone}`} style={{ animationDelay: `${delay}ms` }}>
      <div className="mc-top"><span className="mc-label">{label}</span><span className="sim-tag">{tag}</span></div>
      <div className="mc-val">{value}{unit && <small>{unit}</small>}</div>
      <div className="mc-lines">{lines}</div>
    </div>
  );
}

const MetricsRow = memo(function MetricsRow({ metrics, loading, simulationStatus, recoveryStatus }) {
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
      <MetricCard
        delay={0}
        tone="cyan"
        label="TOTAL NETWORK DEVICES"
        value={loading ? "…" : metrics?.total_devices ?? "—"}
        lines={<><span><b className="up">{metrics?.online_devices ?? "—"}</b> active · <b className="dn">{metrics?.offline_devices ?? "—"}</b> failed</span><span>Persisted device state</span></>}
      />
      <MetricCard
        delay={60}
        tone="cyan"
        label="ACTIVE CONNECTIONS"
        value={loading ? "…" : metrics?.active_links ?? "—"}
        unit={metrics?.total_links == null ? "" : `/ ${metrics.total_links} links`}
        lines={<><span>Failed links <b className="dn">{metrics?.failed_links ?? "—"}</b></span><span>Simulation: <b className="cy">{simulationStatus}</b></span></>}
      />
      <MetricCard
        delay={120}
        tone={metrics?.active_incidents > 0 ? "red" : "cyan"}
        label="ACTIVE INCIDENTS"
        value={loading ? "…" : metrics?.active_incidents ?? "—"}
        lines={<><span>Open alerts <b className="am">{metrics?.open_alerts ?? "—"}</b></span><span>Recovery: <b>{recoveryStatus}</b></span></>}
      />
      <MetricCard
        delay={180}
        tone="cyan"
        label="PACKETS CREATED / DELIVERED"
        value={loading ? "…" : metrics?.packets_sent ?? "—"}
        unit={metrics?.packets_delivered != null ? `/ ${metrics.packets_delivered} ok` : ""}
        lines={<><span>Dropped <b className="dn">{metrics?.packets_dropped ?? "—"}</b> · Failed <b className="dn">{metrics?.packets_failed ?? "—"}</b></span><span>Delivery ratio: {metrics?.packet_delivery_ratio_pct != null ? `${metrics.packet_delivery_ratio_pct}%` : "—"}</span></>}
      />
      <MetricCard
        delay={240}
        tone={healthTone}
        label="NETWORK HEALTH"
        value={loading ? "…" : systemHealth}
        lines={<><span>MTTD {formatMetric(metrics?.mttd_ms)} · MTTR {formatMetric(metrics?.mttr_ms)}</span><span>Verified recoveries: <b className="up">{metrics?.successful_recoveries ?? "—"}</b></span></>}
      />
    </section>
  );
});

const TopSources = memo(function TopSources({ alerts }) {
  return (
    <Panel id="sec-intel" className="" title="RECORDED ALERTS" tag="BACKEND RECORDS" delay={200}>
      <div className="ts">
        <table className="tbl">
          <thead><tr><th>EVENT</th><th>COMPONENT</th><th>SEVERITY</th><th>STATUS</th></tr></thead>
          <tbody>
            {alerts.slice(0, 5).map((alert) => (
              <tr key={alert.id}>
                <td><span className="ip">{alert.title}</span><span className="sub">{alert.created_at ? new Date(alert.created_at).toLocaleString() : "Recorded"}</span></td>
                <td className="mono">{alert.affected_component}</td>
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

const HealthPanel = memo(function HealthPanel({ topology, selectedId, onSelect }) {
  const { nodes: NODES, links: LINKS, nodeById: NODE_BY_ID } = useMemo(
    () => normalizeTopologyFor3D(topology),
    [topology],
  );
  const healthy = NODES.filter((node) => node.status === "healthy").length;
  const degraded = NODES.filter((node) => node.status === "warning").length;
  const failed = NODES.filter((node) => node.status === "failed").length;
  const failedLinks = LINKS.filter((link) => link.status === "down").length;

  const bounds = useMemo(() => {
    if (!NODES.length) return { minX: -1, maxX: 1, minZ: -1, maxZ: 1 };
    const xs = NODES.map((n) => n.x);
    const zs = NODES.map((n) => n.z);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const minZ = Math.min(...zs);
    const maxZ = Math.max(...zs);
    return {
      minX,
      maxX: maxX === minX ? minX + 1 : maxX,
      minZ,
      maxZ: maxZ === minZ ? minZ + 1 : maxZ,
    };
  }, [NODES]);

  const sx = (x) => 28 + ((x - bounds.minX) / (bounds.maxX - bounds.minX)) * 344;
  const sz = (z) => 18 + ((z - bounds.minZ) / (bounds.maxZ - bounds.minZ)) * 96;

  return (
    <Panel id="sec-health" className="a-health" title="CONNECTION HEALTH" tag="LIVE TOPOLOGY" delay={360}>
      {NODES.length === 0 && <div className="note">No topology loaded. Select one in Demo Networks.</div>}
      <div className="hl-map">
        <svg viewBox="0 0 400 132" preserveAspectRatio="xMidYMid meet" role="img" aria-label="Compact topology overview">
          {LINKS.map((l) => {
            const A = NODE_BY_ID[l.a];
            const B = NODE_BY_ID[l.b];
            if (!A || !B) return null;
            return (
              <line
                key={l.id}
                x1={sx(A.x)}
                y1={sz(A.z)}
                x2={sx(B.x)}
                y2={sz(B.z)}
                stroke={LINK_COLOR[l.status]}
                strokeWidth={l.status === "up" ? 1.4 : 2}
                strokeOpacity={l.status === "up" ? 0.65 : 0.95}
                strokeDasharray={l.status === "down" || l.status === "unobserved" ? "4 4" : l.status === "backup" ? "6 4" : undefined}
                className={l.status === "up" ? "flow" : undefined}
              />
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
          <span><i style={{ background: "#19f5d2" }} />Backup route</span>
        </div>
      </div>
    </Panel>
  );
});

const AlertsPanel = memo(function AlertsPanel({ alerts, onView }) {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("ALL");
  const [sort, setSort] = useState({ key: "time", dir: "desc" });
  const rows = useMemo(() => {
    const ql = q.trim().toLowerCase();
    const r = alerts.filter((a) =>
      (category === "ALL" || alertCategory(a) === category)
      && (!ql || [a.event, a.src, a.dst, a.proto, a.desc, a.status, a.sev].join(" ").toLowerCase().includes(ql)),
    );
    const m = sort.dir === "asc" ? 1 : -1;
    return [...r].sort((a, b) => {
      let x; let y;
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
    <Panel id="sec-alerts" className="a-alerts" title="RECORDED ALERTS" delay={420} right={<span className="sim-tag">PERSISTED BACKEND EVENTS</span>}>
      <div className="note">Persisted application alerts from network monitoring and failure recovery.</div>
      <div className="tb">
        <label className="srch">
          <Ico n="search" size={16} />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search events, devices, components…" aria-label="Search alerts" />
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
              <th><button type="button" onClick={() => toggle("time")}>TIME{arrow("time")}</button></th>
              <th><button type="button" onClick={() => toggle("sev")}>SEVERITY{arrow("sev")}</button></th>
              <th><button type="button" onClick={() => toggle("event")}>EVENT{arrow("event")}</button></th>
              <th className="c-src">COMPONENT</th>
              <th className="c-dst">INCIDENT</th>
              <th className="c-desc">DESCRIPTION</th>
              <th><button type="button" onClick={() => toggle("status")}>STATUS{arrow("status")}</button></th>
              <th>ACTION</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((a) => (
              <tr key={a.id} data-severity={a.sev}>
                <td className="mono">{fmtTime(a.time)}</td>
                <td><span className="sev" style={{ "--c": SEV[a.sev].c }}>{a.sev}</span></td>
                <td className="ev">{a.event}</td>
                <td className="mono c-src">{a.src}</td>
                <td className="mono c-dst">{a.dst}</td>
                <td className="c-desc" style={{ color: "var(--mut)", minWidth: 200 }}>{a.desc}</td>
                <td><span className={`st ${a.status}`}>{a.status}</span></td>
                <td><button type="button" className="vbtn" onClick={() => onView(a)} aria-label={`View details for ${a.event}`}><Ico n="eye" size={13} />VIEW</button></td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <div className="empty">{alerts.length === 0 ? "No alerts recorded." : "No alerts match your filters."}</div>}
      </div>
    </Panel>
  );
});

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
          <button type="button" className="icon-btn sm" onClick={onClose} aria-label="Close dialog"><Ico n="close" size={16} /></button>
        </header>
        <div className="modal-b">{children}</div>
      </div>
    </div>
  );
}

export default function App({
  user,
  role,
  dashboard,
  topology,
  demoTopologies = [],
  monitoring,
  alerts: backendAlerts = [],
  incidents = [],
  trafficObservations = [],
  mlStatus = null,
  mlPredictions = [],
  networkMetrics = null,
  simulation = null,
  busy = false,
  loading = false,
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
  onMarkAllAlertsRead,
  onClearResolvedAlerts,
  onIncidentAction,
  onLoadDemoTopology,
  onRestoreLink,
  onRestoreDevice,
  preferences = null,
}) {
  const reduced = useReducedMotion();
  const [collapsed, setCollapsed] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [sideActive, setSideActive] = useState("command");
  const [headActive, setHeadActive] = useState("command");
  const [mode, setMode] = useState(null);
  const [mapFullscreen, setMapFullscreen] = useState(Boolean(preferences?.visualization?.default_fullscreen));
  const [selectedId, setSelectedId] = useState(null);
  const [selectedLinkId, setSelectedLinkId] = useState(null);
  const [modal, setModal] = useState(null);
  const [settings, setSettings] = useState({ fx: true, scan: true });
  const [lastRead, setLastRead] = useState(0);

  const [quickDemoId, setQuickDemoId] = useState("");
  const [failureScenario, setFailureScenario] = useState("LINK_FAILURE");
  const [failureDeviceId, setFailureDeviceId] = useState("");
  const [failureLinkId, setFailureLinkId] = useState("");

  useEffect(() => {
    const sideMatch = SIDE_ITEMS.find((item) => item.section === activeSection && !item.mode);
    if (sideMatch) setSideActive(sideMatch.k);
    const headMatch = HEAD_ITEMS.find((item) => item.section === activeSection);
    if (headMatch) setHeadActive(headMatch.k);
  }, [activeSection]);

  const networkEpoch = topology?.active_network?.version || topology?.version || "";
  useEffect(() => {
    setSelectedId(null);
    setSelectedLinkId(null);
    setFailureDeviceId("");
    setFailureLinkId("");
    if (topology?.active_network?.template_id) {
      setQuickDemoId(topology.active_network.template_id);
    } else if (demoTopologies.length && !quickDemoId) {
      setQuickDemoId(demoTopologies[0].id);
    }
  }, [networkEpoch, topology?.active_network?.template_id, demoTopologies, quickDemoId]);

  useEffect(() => {
    if (!mode) return undefined;
    const t = setTimeout(() => setMode(null), 6500);
    return () => clearTimeout(t);
  }, [mode]);

  const alerts = useMemo(() => backendAlerts.map((alert) => ({
    id: alert.id,
    sev: SEV[alert.severity] ? alert.severity : "INFO",
    event: alert.title,
    src: alert.affected_component,
    dst: alert.incident_id ? `INCIDENT #${alert.incident_id}` : "FRIDAY AI",
    proto: "—",
    desc: alert.description,
    status: alert.status,
    time: new Date(alert.created_at),
    backend: alert,
  })), [backendAlerts]);

  const unread = useMemo(
    () => alerts.filter((a) => a.status === "OPEN").length,
    [alerts],
  );

  const onSide = useCallback((item) => {
    setSideActive(item.k);
    setDrawer(false);
    if (item.mode) setMode(item.mode);
    onNavigate(item.section);
    if (item.target) {
      window.setTimeout(() => {
        document.getElementById(item.target)?.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
      }, 60);
    }
  }, [onNavigate, reduced]);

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
  const isAdmin = role === "ADMINISTRATOR";
  const devices = topology?.devices || [];
  const links = topology?.links || [];
  const deviceById = useMemo(() => Object.fromEntries(devices.map((d) => [d.device_id, d])), [devices]);
  const routerDevices = useMemo(() => devices.filter((d) =>
    ["ROUTER", "CORE_ROUTER", "EDGE_ROUTER", "WIRELESS_ROUTER", "L3_SWITCH", "CORE_SWITCH", "GATEWAY"]
      .includes(String(d.device_type || "").toUpperCase()),
  ), [devices]);

  const activeIncidents = useMemo(
    () => incidents.filter((inc) => inc.status !== "INCIDENT_CLOSED" && !inc.incident_closed_at),
    [incidents],
  );
  const recoveryStatus = useMemo(() => {
    if (!activeIncidents.length) return incidents.some((i) => i.status === "RECOVERY_VERIFIED") ? "VERIFIED" : "NONE";
    if (activeIncidents.some((i) => i.status === "RECOVERY_VERIFIED")) return "VERIFIED";
    if (activeIncidents.some((i) => i.status === "RECOVERING")) return "RECOVERING";
    if (activeIncidents.some((i) => i.status === "RECOVERY_FAILED")) return "FAILED";
    return activeIncidents[0].status;
  }, [activeIncidents, incidents]);

  const simStatus = simulation?.run?.status || "IDLE";
  const activeNet = topology?.active_network;

  return (
    <div className="fr-app">
      <a className="skip-link" href="#main-content">Skip to main content</a>
      <BackgroundFX enabled={settings.fx} reduced={reduced} />
      {settings.scan && <div className="fr-scan" aria-hidden="true" />}

      <Header
        active={headActive}
        onNav={onHead}
        onMenu={() => setDrawer(true)}
        alerts={alerts}
        unread={unread}
        onRead={onMarkAllAlertsRead || markRead}
        onClearResolved={onClearResolvedAlerts}
        networkName={activeNet?.name}
        onOpenAlert={openAlert}
        user={user}
        role={role}
        onLogout={onLogout}
        onOpenVisualSettings={() => setModal({ type: "visual" })}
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
          topology={topology}
          role={role}
        />

        <main className="main" id="main-content" tabIndex="-1">
          {activeSection === "overview" ? (
            <>
              {pageError && <div className="mode-note mode-error" role="alert">{pageError}</div>}
              {notice && <div className="mode-note" role="status">{notice}</div>}

              <MetricsRow
                metrics={dashboard?.metrics}
                loading={loading || !dashboard}
                simulationStatus={simStatus}
                recoveryStatus={recoveryStatus}
              />

              <div className="map-actions" aria-label="Active network and monitoring bar">
                <div className="active-net-pill">
                  <strong>{activeNet?.name || (devices.length ? "Persisted Network" : "No network selected")}</strong>
                  <span>
                    {activeNet?.network_id ? `${activeNet.network_id} · ` : ""}
                    {activeNet?.network_type || system?.mode || "SIMULATION"}
                    {topology?.version ? ` · v${topology.version.slice(0, 8)}` : ""}
                  </span>
                </div>

                {isAdmin && demoTopologies.length > 0 && (
                  <div className="quick-demo-picker">
                    <label htmlFor="quick-demo-select" className="visually-hidden">Demo Networks</label>
                    <select
                      id="quick-demo-select"
                      value={quickDemoId}
                      onChange={(e) => setQuickDemoId(e.target.value)}
                      disabled={busy || simulation?.activeRun}
                    >
                      {demoTopologies.map((demo) => (
                        <option key={demo.id} value={demo.id}>{demo.name}</option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="cbtn primary"
                      disabled={busy || !quickDemoId}
                      onClick={() => onLoadDemoTopology?.(quickDemoId)}
                    >
                      Load Network
                    </button>
                  </div>
                )}

                <button type="button" className="cbtn" onClick={() => setMapFullscreen((v) => !v)}>
                  {mapFullscreen ? "Standard Dashboard" : "Immersive Command Map"}
                </button>
                <button type="button" className="cbtn" onClick={() => onNavigate("topology")}>
                  Demo Networks
                </button>

                {isAdmin && (
                  <>
                    <button type="button" className="cbtn" disabled={busy || monitoring?.running} onClick={() => onMonitoringAction("start")}>Start monitoring</button>
                    <button type="button" className="cbtn" disabled={busy || !monitoring?.running} onClick={() => onMonitoringAction("stop")}>Stop monitoring</button>
                  </>
                )}
                <button type="button" className="cbtn" disabled={busy} onClick={() => onMonitoringAction("check")}>Run health check</button>
                <button type="button" className="cbtn" disabled={busy || loading} onClick={onRefresh}>Refresh</button>
              </div>

              <div className="grid">
                <NetworkCommandMap
                  topology={topology}
                  activePackets={simulation?.activeRunPackets || []}
                  packetAnimations={simulation?.packetAnimations || {}}
                  packetPositions={simulation?.packetPositions || {}}
                  selectedPacketRoute={simulation?.selectedPacket?.selected_route || simulation?.selectedPacket?.forwarding_path || []}
                  selectedId={selectedId}
                  selectedLinkId={selectedLinkId}
                  onSelect={setSelectedId}
                  onSelectLink={setSelectedLinkId}
                  mode={mode}
                  reduced={reduced}
                  loading={loading}
                  isAdmin={isAdmin}
                  busy={busy}
                  onSetSource={simulation?.setSourceId}
                  onSetDestination={simulation?.setDestinationId}
                  onFailDevice={(deviceId) => simulation?.injectFailure({ scenario: "ROUTER_FAILURE", componentId: deviceId })}
                  onFailLink={(linkId) => simulation?.injectFailure({ scenario: "LINK_FAILURE", linkId })}
                  onRestoreLink={onRestoreLink}
                  onRestoreDevice={onRestoreDevice}
                  onOpenDemoSelector={() => onNavigate("topology")}
                  fullscreen={mapFullscreen}
                  onToggleFullscreen={setMapFullscreen}
                  showLabels={preferences?.visualization?.show_device_labels ?? true}
                  showLinkLabels={preferences?.visualization?.show_link_labels ?? true}
                  showGrid={preferences?.visualization?.show_grid ?? true}
                  defaultNodeScale={preferences?.visualization?.node_scale ?? 1.2}
                  runStats={simulation?.runStats || null}
                  simulationStatus={simStatus}
                  incidents={incidents}
                />

                <div className="stack">
                  <Panel id="sec-packets" title="LIVE PACKET MONITOR" tag={simulation?.visualBuffering ? `PLAYBACK · ${simulation.speed}×` : `RUN: ${simStatus}`} delay={160}>
                    <div className="packet-monitor-body">
                      {simulation?.runStats && (
                        <div className="live-run-stats-bar" aria-label="Current run packet statistics">
                          <div className="live-run-stat"><span>SENT</span><b>{simulation.runStats.sent}</b></div>
                          <div className="live-run-stat"><span>DELIVERED</span><b style={{ color: "#22f09a" }}>{simulation.runStats.delivered}</b></div>
                          <div className="live-run-stat"><span>FAILED</span><b style={{ color: "#ff3b4e" }}>{simulation.runStats.failed}</b></div>
                          <div className="live-run-stat"><span>DROPPED</span><b style={{ color: "#ffb020" }}>{simulation.runStats.dropped}</b></div>
                          <div className="live-run-stat"><span>TRANSIT</span><b style={{ color: "#22e6ff" }}>{simulation.runStats.inTransit}</b></div>
                          <div className="live-run-stat"><span>PENDING</span><b>{simulation.runStats.pending}</b></div>
                        </div>
                      )}
                      {simulation?.packets?.length ? (
                        <>
                          <div className="tw" style={{ maxHeight: 190, margin: 0 }}>
                            <table className="tbl">
                              <thead>
                                <tr>
                                  <th>PACKET</th>
                                  <th>PATH</th>
                                  <th>HOP</th>
                                  <th>STATUS</th>
                                </tr>
                              </thead>
                              <tbody>
                                {simulation.packets.slice(0, 12).map((pkt) => {
                                  const route = pkt.selected_route || pkt.forwarding_path || [];
                                  const st = packetStatusLabel(pkt.status);
                                  const isSel = pkt.packet_id === simulation.selectedPacket?.packet_id;
                                  return (
                                    <tr
                                      key={pkt.packet_id}
                                      onClick={() => simulation.setSelectedPacketId(pkt.packet_id)}
                                      style={{ cursor: "pointer", background: isSel ? "rgba(34,230,255,.09)" : undefined }}
                                    >
                                      <td className="mono">{pkt.packet_id.slice(0, 7)}<span className="sub">{pkt.protocol}</span></td>
                                      <td className="mono">
                                        {deviceById[pkt.source_device_id]?.name || pkt.source_device_id} → {deviceById[pkt.destination_device_id]?.name || pkt.destination_device_id}
                                        {route.length > 0 && <span className="sub">{route.join(" → ")}</span>}
                                      </td>
                                      <td className="mono">{pkt.current_hop ?? "—"}{route.length ? `/${route.length}` : ""}</td>
                                      <td><span className={`st ${st === "DELIVERED" ? "RECOVERED" : st === "FAILED" || st === "DROPPED" ? "OPEN" : "MITIGATING"}`}>{st}</span></td>
                                    </tr>
                                  );
                                })}
                              </tbody>
                            </table>
                          </div>
                          {simulation.selectedPacket && (
                            <div className="packet-mini-detail">
                              <div><span>PACKET ID</span><b>{simulation.selectedPacket.packet_id}</b></div>
                              <div><span>STATUS</span><b>{packetStatusLabel(simulation.selectedPacket.status)}</b></div>
                              <div><span>CURRENT DEVICE</span><b>{simulation.packetPositions?.[simulation.selectedPacket.packet_id] || simulation.selectedPacket.completed_hops?.slice(-1)[0] || simulation.selectedPacket.source_device_id}</b></div>
                              <div><span>ROUTE</span><b>{(simulation.selectedPacket.selected_route || simulation.selectedPacket.forwarding_path || []).join(" → ") || "Unavailable"}</b></div>
                              <div><span>HOP</span><b>{simulation.selectedPacket.current_hop ?? 0} / {(simulation.selectedPacket.selected_route || simulation.selectedPacket.forwarding_path || []).length || "—"}</b></div>
                              <div><span>LATENCY</span><b>{simulation.selectedPacket.latency_ms ?? 0} ms</b></div>
                              <div><span>CREATED</span><b>{simulation.selectedPacket.started_at ? new Date(simulation.selectedPacket.started_at).toLocaleTimeString() : "—"}</b></div>
                              {simulation.selectedPacket.events?.length > 0 && (
                                <div><span>LAST EVENT</span><b>{simulation.selectedPacket.events[simulation.selectedPacket.events.length - 1].message}</b></div>
                              )}
                              {simulation.selectedPacket.drop_reason && (
                                <div><span>REASON</span><b style={{ color: "var(--crit)" }}>{simulation.selectedPacket.drop_reason}</b></div>
                              )}
                            </div>
                          )}
                        </>
                      ) : (
                        <div className="empty">No packet activity. Select endpoints below and click START.</div>
                      )}
                    </div>
                  </Panel>

                  <Panel id="sec-incidents" title="ACTIVE INCIDENTS & RECOVERY" tag={recoveryStatus} delay={220}>
                    <div className="packet-monitor-body">
                      {incidents.length ? (
                        <div className="incident-mini-list">
                          {incidents.slice(0, 4).map((inc) => (
                            <div key={inc.id} className="incident-mini-row">
                              <div>
                                <b>#{inc.id} · {inc.category.replaceAll("_", " ")} ({inc.affected_component_id})</b>
                                <span className="sub">
                                  Status: {inc.status}
                                  {inc.backup_route ? ` · Alternate: ${inc.backup_route.join(" → ")}` : " · No alternate route"}
                                </span>
                              </div>
                              <div className="incident-mini-actions">
                                {["RECOVERING", "RECOVERY_FAILED"].includes(inc.status) && (
                                  <button type="button" className="vbtn" disabled={busy} onClick={() => onIncidentAction?.(inc.id, "verify")}>Verify</button>
                                )}
                                {isAdmin && inc.affected_component_type === "LINK" && inc.status !== "INCIDENT_CLOSED" && (
                                  (() => {
                                    const failedLink = links.find((l) => (
                                      inc.affected_component_id === `${l.source}-${l.target}`
                                      || inc.affected_component_id === `${l.target}-${l.source}`
                                    ) && ["OFFLINE", "FAILED", "FAILURE_CONFIRMED", "RECOVERY_FAILED", "UNRESOLVED"].includes(String(l.status).toUpperCase()));
                                    return failedLink ? (
                                      <button type="button" className="vbtn" disabled={busy} onClick={() => onRestoreLink?.(failedLink.id)}>Restore</button>
                                    ) : null;
                                  })()
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="empty">No network incidents recorded.</div>
                      )}
                    </div>
                  </Panel>
                </div>

                {simulation && (
                  <section id="sim-deck" className="panel a-simdeck" aria-label="Command Center simulation and failure controls">
                    <header className="pt">
                      <h2>SIMULATION &amp; FAILURE CONTROL DECK</h2>
                      <div className="pt-r">
                        <span className="sim-tag">RUN STATE: {simStatus}</span>
                        {simulation.run && <span className="sim-tag">{simulation.run.event_sequence} EVENTS</span>}
                      </div>
                    </header>
                    <div className="sim-deck-grid">
                      <form
                        className="sim-deck-form"
                        onSubmit={(e) => {
                          e.preventDefault();
                          simulation.startSimulation();
                        }}
                      >
                        <label>
                          Source
                          <select value={simulation.sourceId} onChange={(e) => simulation.setSourceId(e.target.value)} disabled={simulation.activeRun}>
                            <option value="">Select source</option>
                            {devices.map((d) => (
                              <option key={d.device_id} value={d.device_id}>{d.name} ({d.ip_address || "no IP"})</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Destination
                          <select value={simulation.destinationId} onChange={(e) => simulation.setDestinationId(e.target.value)} disabled={simulation.activeRun}>
                            <option value="">Select destination</option>
                            {devices.map((d) => (
                              <option key={d.device_id} value={d.device_id}>{d.name} ({d.ip_address || "no IP"})</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          Protocol
                          <select value={simulation.protocol} onChange={(e) => simulation.setProtocol(e.target.value)} disabled={simulation.activeRun}>
                            <option value="ICMP">ICMP</option>
                            <option value="TCP">TCP</option>
                            <option value="UDP">UDP</option>
                            <option value="ARP">ARP</option>
                            <option value="DNS">DNS</option>
                            <option value="DHCP">DHCP</option>
                          </select>
                        </label>
                        <label>
                          Packets
                          <input type="number" min="1" max="20" value={simulation.packetCount} onChange={(e) => simulation.setPacketCount(e.target.value)} disabled={simulation.activeRun} />
                        </label>
                        <label className="speed-control-group">
                          Speed ({simulation.speed}×)
                          <div className="speed-slider-row">
                            <select
                              value={simulation.speed}
                              onChange={(e) => {
                                const nextSpeed = Number(e.target.value);
                                if (simulation.activeRun) simulation.controlSimulation("speed", nextSpeed);
                                else simulation.setSpeed(nextSpeed);
                              }}
                            >
                              {SPEED_PRESETS.map((preset) => (
                                <option key={preset.value} value={preset.value}>{preset.label}</option>
                              ))}
                            </select>
                            <input
                              type="range"
                              min="0"
                              max={SPEED_PRESETS.length - 1}
                              step="1"
                              value={Math.max(0, SPEED_PRESETS.findIndex((p) => p.value === Number(simulation.speed)))}
                              onChange={(e) => {
                                const preset = SPEED_PRESETS[Number(e.target.value)];
                                if (!preset) return;
                                if (simulation.activeRun) simulation.controlSimulation("speed", preset.value);
                                else simulation.setSpeed(preset.value);
                              }}
                              aria-label="Simulation speed slider"
                            />
                          </div>
                        </label>

                        <div className="sim-deck-buttons">
                          <button type="submit" className="cbtn primary" disabled={!simulation.canStart || busy}>START</button>
                          <button type="button" className="cbtn" disabled={simulation.run?.status !== "RUNNING"} onClick={() => simulation.controlSimulation("pause")}>PAUSE</button>
                          <button type="button" className="cbtn" disabled={simulation.run?.status !== "PAUSED"} onClick={() => simulation.controlSimulation("resume")}>RESUME</button>
                          <button type="button" className="cbtn" disabled={simulation.run?.status !== "PAUSED"} onClick={() => simulation.controlSimulation("step")}>STEP</button>
                          <button type="button" className="cbtn danger" disabled={!simulation.activeRun || simulation.run?.status === "STOPPING"} onClick={() => simulation.controlSimulation("stop")}>STOP</button>
                          <button type="button" className="cbtn" disabled={!simulation.lastRequest || simulation.activeRun || busy} onClick={simulation.replaySimulation}>REPLAY</button>
                          {isAdmin && (
                            <button type="button" className="cbtn danger" disabled={simulation.running || busy} onClick={simulation.resetScenario}>RESET</button>
                          )}
                        </div>
                      </form>

                      <div className="sim-failure-box">
                        <label>
                          Failure Scenario
                          <select
                            value={failureScenario}
                            onChange={(e) => {
                              setFailureScenario(e.target.value);
                              setFailureDeviceId("");
                              setFailureLinkId("");
                            }}
                          >
                            <option value="LINK_FAILURE">Link Failure</option>
                            <option value="ROUTER_FAILURE">Router Failure</option>
                            <option value="INTERFACE_SHUTDOWN">Interface Shutdown</option>
                            <option value="DEVICE_UNAVAILABLE">Device Unavailable</option>
                            <option value="HIGH_LATENCY">High Latency</option>
                            <option value="PACKET_LOSS">Packet Loss</option>
                            <option value="CONGESTION">Congestion</option>
                          </select>
                        </label>
                        {failureScenario === "ROUTER_FAILURE" || failureScenario === "DEVICE_UNAVAILABLE" ? (
                          <label>
                            Target Device
                            <select value={failureDeviceId} onChange={(e) => setFailureDeviceId(e.target.value)}>
                              <option value="">Select target device</option>
                              {(failureScenario === "ROUTER_FAILURE" ? routerDevices : devices).map((d) => (
                                <option key={d.device_id} value={d.device_id}>{d.name} ({d.device_type})</option>
                              ))}
                            </select>
                          </label>
                        ) : (
                          <label>
                            Target Link
                            <select value={failureLinkId} onChange={(e) => setFailureLinkId(e.target.value)}>
                              <option value="">Auto-select active link</option>
                              {links.map((l) => (
                                <option key={l.id} value={l.id}>{deviceById[l.source]?.name || l.source} ↔ {deviceById[l.target]?.name || l.target}</option>
                              ))}
                            </select>
                          </label>
                        )}
                        <button
                          type="button"
                          className="cbtn danger"
                          disabled={simulation.running || busy || ((failureScenario === "ROUTER_FAILURE" || failureScenario === "DEVICE_UNAVAILABLE") && !failureDeviceId)}
                          onClick={() => simulation.injectFailure({
                            scenario: failureScenario,
                            componentId: failureDeviceId,
                            linkId: failureLinkId,
                          })}
                        >
                          Trigger Failure
                        </button>
                      </div>
                    </div>
                  </section>
                )}

                <HealthPanel topology={topology} selectedId={selectedId} onSelect={setSelectedId} />
                <div className="a-right-bot">
                  <TopSources alerts={backendAlerts} />
                  <Panel id="sec-data" title="AI ANOMALY STATUS" tag={mlStatus?.status || "MODEL NOT TRAINED"} delay={260}>
                    <div className="hl-tiles">
                      <div className="tile"><b>{dashboard ? trafficObservations.length : "—"}</b><span>OBSERVATIONS</span></div>
                      <div className="tile"><b>{dashboard?.metrics?.detected_anomalies ?? "—"}</b><span>ANOMALIES</span></div>
                      <div className="tile"><b>{dashboard ? mlPredictions.filter((item) => item.classification === "ANOMALOUS").length : "—"}</b><span>RECENT</span></div>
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
            FRIDAY AI · PERSISTED TOPOLOGY / SIMULATION / RECOVERY / ALERTS ARE BACKEND APPLICATION STATE
          </footer>
        </main>
      </div>

      {detail && (
        <Modal title="ALERT DETAILS" onClose={closeModal}>
          <p className="note" style={{ padding: 0, marginBottom: 12 }}>
            Persisted application alert generated by FRIDAY AI monitoring or recovery verification.
          </p>
          <dl className="kv">
            <dt>SEVERITY</dt>
            <dd><span className="sev" style={{ "--c": SEV[detail.sev].c }}>{detail.sev}</span></dd>
            <dt>EVENT</dt>
            <dd>{detail.event}</dd>
            <dt>TIME</dt>
            <dd>{detail.time.toLocaleString("en-IN", { hour12: false })}</dd>
            <dt>COMPONENT</dt>
            <dd style={{ fontFamily: "var(--mono)" }}>{detail.src}</dd>
            <dt>INCIDENT</dt>
            <dd style={{ fontFamily: "var(--mono)" }}>{detail.dst}</dd>
            <dt>DESCRIPTION</dt>
            <dd>{detail.desc}</dd>
            <dt>STATUS</dt>
            <dd><span className={`st ${detail.status}`}>{detail.status}</span></dd>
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

      {modal?.type === "visual" && (
        <Modal title="DISPLAY SETTINGS" onClose={closeModal}>
          <div className="toggle">
            <div>
              <b>Floating particles</b>
              <small>Ambient holographic particles in the Command Centre background</small>
            </div>
            <button
              type="button"
              className={`sw${settings.fx ? " on" : ""}`}
              role="switch"
              aria-checked={settings.fx}
              aria-label="Toggle floating particles"
              onClick={() => setSettings((s) => ({ ...s, fx: !s.fx }))}
            />
          </div>
          <div className="toggle">
            <div>
              <b>Scan-line overlay</b>
              <small>Subtle command-centre scan lines</small>
            </div>
            <button
              type="button"
              className={`sw${settings.scan ? " on" : ""}`}
              role="switch"
              aria-checked={settings.scan}
              aria-label="Toggle scan-line overlay"
              onClick={() => setSettings((s) => ({ ...s, scan: !s.scan }))}
            />
          </div>
          <dl className="kv" style={{ marginTop: 16 }}>
            <dt>NETWORK MODE</dt>
            <dd>{system?.mode || "SIMULATION"}</dd>
            <dt>MOTION</dt>
            <dd>{reduced ? "Reduced motion is ON (system setting)" : "Full animation"}</dd>
          </dl>
        </Modal>
      )}
    </div>
  );
}
