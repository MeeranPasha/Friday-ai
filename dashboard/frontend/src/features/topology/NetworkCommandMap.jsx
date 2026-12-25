import React, { memo, useEffect, useMemo, useRef, useState } from "react";

export const STATUS_COLOR = {
  healthy: "#22f09a",
  warning: "#ffb020",
  failed: "#ff3b4e",
  unobserved: "#64748b",
};
export const STATUS_RGB = {
  healthy: "34,240,154",
  warning: "255,176,32",
  failed: "255,59,78",
  unobserved: "100,116,139",
};
export const STATUS_LABEL = {
  healthy: "HEALTHY",
  warning: "DEGRADED",
  failed: "OFFLINE",
  unobserved: "UNOBSERVED",
};
export const LINK_COLOR = {
  up: "#22e6ff",
  degraded: "#ffb020",
  down: "#ff3b4e",
  backup: "#19f5d2",
  unobserved: "#64748b",
};
export const LINK_LABEL = {
  up: "ACTIVE",
  degraded: "DEGRADED",
  down: "FAILED",
  backup: "BACKUP ROUTE",
  unobserved: "UNOBSERVED",
};
export const TYPE_LABEL = {
  router: "Router",
  switch: "Switch",
  server: "Server",
  firewall: "Firewall",
  host: "Host",
  ap: "Wireless AP",
};

const FAILED_STATES = new Set([
  "OFFLINE",
  "FAILED",
  "FAILURE_CONFIRMED",
  "RECOVERY_FAILED",
  "UNRESOLVED",
]);
const UNKNOWN_STATES = new Set(["UNKNOWN", "UNOBSERVED"]);
const ROUTER_TYPES = new Set([
  "ROUTER",
  "CORE_ROUTER",
  "EDGE_ROUTER",
  "WIRELESS_ROUTER",
  "GATEWAY",
]);
const SWITCH_TYPES = new Set([
  "SWITCH",
  "L3_SWITCH",
  "CORE_SWITCH",
  "DISTRIBUTION_SWITCH",
  "ACCESS_SWITCH",
  "HUB",
  "BRIDGE",
]);
const SERVER_TYPES = new Set([
  "SERVER",
  "FILE_SERVER",
  "WEB_SERVER",
  "DNS_SERVER",
  "DHCP_SERVER",
  "DATABASE_SERVER",
  "APPLICATION_SERVER",
  "NAS",
  "DATACENTRE",
  "VIRTUAL_MACHINE",
  "CONTAINER_HOST",
]);
const FIREWALL_TYPES = new Set([
  "FIREWALL",
  "NGFW",
  "IDS",
  "IPS",
  "VPN_GATEWAY",
  "SECURITY_APPLIANCE",
  "LOAD_BALANCER",
]);
const AP_TYPES = new Set(["ACCESS_POINT", "WIRELESS_CONTROLLER"]);

export function mapVisualDeviceType(deviceType) {
  const upper = String(deviceType || "HOST").toUpperCase();
  if (ROUTER_TYPES.has(upper)) return "router";
  if (SWITCH_TYPES.has(upper)) return "switch";
  if (SERVER_TYPES.has(upper)) return "server";
  if (FIREWALL_TYPES.has(upper)) return "firewall";
  if (AP_TYPES.has(upper)) return "ap";
  return "host";
}

function mapDeviceStatus(status) {
  const upper = String(status || "UNKNOWN").toUpperCase();
  if (FAILED_STATES.has(upper)) return "failed";
  if (UNKNOWN_STATES.has(upper)) return "unobserved";
  if (["DEGRADED", "RECOVERING", "FAILURE_SUSPECTED"].includes(upper)) return "warning";
  return "healthy";
}

function elevationForType(visualType) {
  switch (visualType) {
    case "router":
    case "firewall":
      return 0;
    case "switch":
      return 14;
    case "server":
      return 10;
    case "ap":
      return 52;
    default:
      return 24;
  }
}

function computeDynamicPositions(devices, rawLinks) {
  const count = devices.length;
  if (count === 0) return {};
  if (count === 1) return { [devices[0].device_id]: { x: 0, y: 0, z: 0 } };

  const sortedDevices = [...devices].sort((a, b) => a.device_id.localeCompare(b.device_id));
  const ids = sortedDevices.map((d) => d.device_id);
  const adj = Object.fromEntries(ids.map((id) => [id, new Set()]));
  rawLinks.forEach((link) => {
    if (adj[link.source] && adj[link.target] && link.source !== link.target) {
      adj[link.source].add(link.target);
      adj[link.target].add(link.source);
    }
  });

  const bfsDistances = (start) => {
    const dist = { [start]: 0 };
    const queue = [start];
    while (queue.length) {
      const curr = queue.shift();
      for (const next of [...adj[curr]].sort()) {
        if (dist[next] === undefined) {
          dist[next] = dist[curr] + 1;
          queue.push(next);
        }
      }
    }
    return dist;
  };

  // Find deterministic graph diameter endpoints, preferring HOST -> SERVER/HOST
  let bestA = ids[0];
  let bestB = ids[ids.length - 1];
  let bestDist = -1;
  const endpointRank = (id) => {
    const t = mapVisualDeviceType(sortedDevices.find((d) => d.device_id === id)?.device_type);
    if (t === "host") return 0;
    if (t === "server") return 1;
    return 2;
  };
  for (const u of ids) {
    const dist = bfsDistances(u);
    for (const v of ids) {
      if (u >= v || dist[v] === undefined) continue;
      const d = dist[v];
      if (
        d > bestDist
        || (d === bestDist && endpointRank(u) + endpointRank(v) < endpointRank(bestA) + endpointRank(bestB))
      ) {
        bestDist = d;
        bestA = u;
        bestB = v;
      }
    }
  }

  // Orient left-to-right: client/host on left, server on right
  if (mapVisualDeviceType(sortedDevices.find((d) => d.device_id === bestA)?.device_type) === "server"
    && mapVisualDeviceType(sortedDevices.find((d) => d.device_id === bestB)?.device_type) === "host") {
    [bestA, bestB] = [bestB, bestA];
  }

  const distA = bfsDistances(bestA);
  const distB = bfsDistances(bestB);
  const maxD = Math.max(1, bestDist);

  // Layer index via projection onto shortest path axis (0..maxD)
  const layers = new Map();
  sortedDevices.forEach((device, idx) => {
    const da = distA[device.device_id];
    const db = distB[device.device_id];
    let layer;
    if (da !== undefined && db !== undefined) {
      layer = Math.round(((da - db + maxD) / 2));
      layer = Math.max(0, Math.min(maxD, layer));
    } else if (da !== undefined) {
      layer = da;
    } else {
      layer = idx % (maxD + 1);
    }
    if (!layers.has(layer)) layers.set(layer, []);
    layers.get(layer).push(device);
  });

  const layerKeys = [...layers.keys()].sort((a, b) => a - b);
  const numLayers = Math.max(1, layerKeys.length - 1);
  const spanX = Math.min(700, Math.max(360, layerKeys.length * 120));
  const coords = {};

  layerKeys.forEach((layerKey, lIdx) => {
    const group = layers.get(layerKey);
    const x = numLayers === 0 ? 0 : -spanX / 2 + (lIdx / numLayers) * spanX;
    const gLen = group.length;
    const spanZ = Math.min(420, Math.max(180, gLen * 135));
    group.forEach((device, gIdx) => {
      const z = gLen === 1 ? 0 : -spanZ / 2 + (gIdx / (gLen - 1)) * spanZ;
      const vt = mapVisualDeviceType(device.device_type);
      coords[device.device_id] = { x, y: elevationForType(vt), z };
    });
  });

  // Deterministic 2D spring-repulsion relaxation on (x, z) to avoid overlap
  for (let iter = 0; iter < 40; iter++) {
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const a = coords[ids[i]];
        const b = coords[ids[j]];
        const dx = b.x - a.x;
        const dz = b.z - a.z;
        const dist = Math.hypot(dx, dz) || 0.01;
        const minDist = 115;
        if (dist < minDist) {
          const push = (minDist - dist) * 0.25;
          const nx = dx / dist;
          const nz = dz / dist;
          a.x -= nx * push * 0.3;
          b.x += nx * push * 0.3;
          a.z -= nz * push;
          b.z += nz * push;
        }
      }
    }
  }

  // Re-center around (0, 0) on X and Z
  let sumX = 0;
  let sumZ = 0;
  ids.forEach((id) => {
    sumX += coords[id].x;
    sumZ += coords[id].z;
  });
  const avgX = sumX / ids.length;
  const avgZ = sumZ / ids.length;
  ids.forEach((id) => {
    coords[id].x = Math.round(coords[id].x - avgX);
    coords[id].z = Math.round(coords[id].z - avgZ);
  });

  return coords;
}

export function normalizeTopologyFor3D(topology) {
  const devices = topology?.devices || [];
  const rawLinks = topology?.links || [];
  const coords = computeDynamicPositions(devices, rawLinks);

  const nodes = devices.map((device) => {
    const visualType = mapVisualDeviceType(device.device_type);
    const pos = coords[device.device_id] || { x: 0, y: 0, z: 0 };
    return {
      id: device.device_id,
      name: device.name,
      rawType: device.device_type,
      type: visualType,
      x: pos.x,
      y: pos.y,
      z: pos.z,
      status: mapDeviceStatus(device.status),
      backendStatus: device.status,
      ip: device.ip_address || "Unconfigured",
      role: device.location || String(device.device_type || "Device").replaceAll("_", " "),
      raw: device,
    };
  });

  const nodeById = Object.fromEntries(nodes.map((node) => [node.id, node]));
  const primary = topology?.primary_route || [];
  const active = topology?.active_route || [];
  const routeDiffers = primary.length > 0 && active.length > 0
    && (primary.length !== active.length || primary.some((id, index) => id !== active[index]));
  const activeEdges = new Set(active.slice(1).map((id, index) => [active[index], id].sort().join("|")));
  const primaryEdges = new Set(primary.slice(1).map((id, index) => [primary[index], id].sort().join("|")));

  const links = rawLinks
    .filter((link) => nodeById[link.source] && nodeById[link.target])
    .map((link) => {
      const state = String(link.status || "UNKNOWN").toUpperCase();
      const adminState = String(link.administrative_state || "UP").toUpperCase();
      const srcNode = nodeById[link.source];
      const dstNode = nodeById[link.target];
      const routeKey = [link.source, link.target].sort().join("|");
      let status = "up";
      if (
        FAILED_STATES.has(state)
        || adminState === "DOWN"
        || adminState === "SHUTDOWN"
        || srcNode.status === "failed"
        || dstNode.status === "failed"
      ) {
        status = "down";
      } else if (UNKNOWN_STATES.has(state) || adminState === "UNKNOWN") {
        status = "unobserved";
      } else if (
        state === "DEGRADED"
        || (link.packet_loss ?? 0) > 0
        || (link.latency_ms ?? 0) >= 200
      ) {
        status = "degraded";
      } else if (routeDiffers && activeEdges.has(routeKey) && !primaryEdges.has(routeKey)) {
        status = "backup";
      } else if (routeDiffers && activeEdges.has(routeKey)) {
        status = "backup";
      }
      return {
        id: String(link.id),
        a: link.source,
        b: link.target,
        status,
        backendStatus: link.status,
        adminState,
        bw: link.bandwidth || `Weight ${link.weight}`,
        latencyMs: link.latency_ms,
        packetLoss: link.packet_loss,
        weight: link.weight,
        raw: link,
      };
    });

  // Identify primary core node for holographic core ring placement
  let coreId = null;
  let bestScore = -1;
  const degreeMap = {};
  links.forEach((l) => {
    degreeMap[l.a] = (degreeMap[l.a] || 0) + 1;
    degreeMap[l.b] = (degreeMap[l.b] || 0) + 1;
  });
  nodes.forEach((n) => {
    const typeBonus = n.type === "router" ? 10 : n.type === "switch" ? 5 : 0;
    const score = (degreeMap[n.id] || 0) + typeBonus;
    if (score > bestScore) {
      bestScore = score;
      coreId = n.id;
    }
  });

  return { nodes, links, nodeById, coreId };
}

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

const GLYPH_ICON = {
  router: <><circle r="3.5" /><path d="M0-5V-10M-2.5-8L0-10.5 2.5-8M0 5V10M-2.5 8L0 10.5 2.5 8M-5 0H-10M-8-2.5L-10.5 0-8 2.5M5 0H10M8-2.5L10.5 0 8 2.5" /></>,
  switch: <><rect x="-10" y="-7" width="20" height="14" rx="2" /><path d="M-6-2.5H6M3.5-5L6-2.5 3.5 0M6 3H-6M-3.5.5L-6 3-3.5 5.5" /></>,
  server: <><rect x="-9" y="-10" width="18" height="6" rx="1.5" /><rect x="-9" y="-3" width="18" height="6" rx="1.5" /><rect x="-9" y="4" width="18" height="6" rx="1.5" /><path d="M5-7h.01M5 0h.01M5 7h.01" /></>,
  firewall: <><rect x="-10" y="-9" width="20" height="18" rx="1.5" /><path d="M-10-3H10M-10 3H10M0-9V-3M-5-3V3M5-3V3M0 3V9" /></>,
  host: <><rect x="-10" y="-9" width="20" height="13" rx="1.5" /><path d="M0 4V8M-5 9H5" /></>,
  ap: <><path d="M-9-2a13 13 0 0 1 18 0M-5.5 1.5a8 8 0 0 1 11 0M-2.5 5a3.5 3.5 0 0 1 5 0" /><circle cx="0" cy="8.5" r="1" fill="currentColor" /></>,
};

export function DeviceGlyph({ type, size = 18, color = "currentColor" }) {
  return (
    <svg width={size} height={size} viewBox="-12 -12 24 24" fill="none" stroke={color} strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {GLYPH_ICON[type] || GLYPH_ICON.host}
    </svg>
  );
}

function drawGlyph(ctx, type, x, y, r, col) {
  const u = r * 0.5;
  ctx.save();
  ctx.translate(x, y);
  ctx.strokeStyle = col;
  ctx.fillStyle = col;
  ctx.lineWidth = Math.max(1.1, r * 0.1);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  if (type === "router") {
    for (let k = 0; k < 4; k++) {
      const a = (k * Math.PI) / 2;
      const ca = Math.cos(a);
      const sa = Math.sin(a);
      const rp = (vx, vy) => [vx * ca - vy * sa, vx * sa + vy * ca];
      let p = rp(0, -u * 0.55); ctx.moveTo(p[0], p[1]);
      p = rp(0, -u * 1.45); ctx.lineTo(p[0], p[1]);
      p = rp(-u * 0.32, -u * 1.1); ctx.moveTo(p[0], p[1]);
      p = rp(0, -u * 1.45); ctx.lineTo(p[0], p[1]);
      p = rp(u * 0.32, -u * 1.1); ctx.lineTo(p[0], p[1]);
    }
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(0, 0, u * 0.38, 0, 6.2832);
    ctx.stroke();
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
    for (let i = 0; i < 3; i++) {
      ctx.beginPath();
      ctx.arc(0.7 * u, (-0.9 + i * 0.85) * u, u * 0.09, 0, 6.2832);
      ctx.fill();
    }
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
    ctx.beginPath();
    ctx.arc(0, 0.85 * u, u * 0.16, 0, 6.2832);
    ctx.fill();
  }
  ctx.restore();
}

function pointToSegmentDist(px, py, x1, y1, x2, y2) {
  const vx = x2 - x1;
  const vy = y2 - y1;
  const lenSq = vx * vx + vy * vy;
  if (lenSq === 0) return Math.hypot(px - x1, py - y1);
  const t = clamp(((px - x1) * vx + (py - y1) * vy) / lenSq, 0, 1);
  return Math.hypot(px - (x1 + t * vx), py - (y1 + t * vy));
}

const IcoSmall = ({ d, size = 17 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {d}
  </svg>
);

const CTRL_ICONS = {
  zin: <><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3M11 8v6M8 11h6" /></>,
  zout: <><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3M8 11h6" /></>,
  reset: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /></>,
  fit: <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />,
  orbit: <><circle cx="12" cy="12" r="2" /><ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(-25 12 12)" /></>,
  route: <><circle cx="6" cy="18" r="2" /><circle cx="18" cy="6" r="2" /><path d="M8 18h6a3 3 0 0 0 0-6h-4a3 3 0 0 1 0-6h6" /></>,
  close: <path d="M6 6l12 12M18 6L6 18" />,
};

export const NetworkCommandMap = memo(function NetworkCommandMap({
  topology,
  activePackets = [],
  packetAnimations = {},
  packetPositions = {},
  selectedPacketRoute = [],
  selectedId,
  selectedLinkId,
  onSelect,
  onSelectLink,
  mode = null,
  reduced = false,
  loading = false,
  isAdmin = false,
  busy = false,
  onFailDevice,
  onFailLink,
  onRestoreLink,
  onRestoreDevice,
  onSetSource,
  onSetDestination,
  onOpenDemoSelector,
  fullscreen: controlledFullscreen,
  onToggleFullscreen,
  showLabels = true,
  showLinkLabels = true,
  showGrid = true,
  defaultNodeScale = 1.2,
  runStats = null,
  simulationStatus = "IDLE",
  incidents = [],
}) {
  const { nodes: NODES, links: LINKS, nodeById: NODE_BY_ID, coreId } = useMemo(
    () => normalizeTopologyFor3D(topology),
    [topology],
  );
  const wrapRef = useRef(null);
  const canvasRef = useRef(null);
  const tipRef = useRef(null);
  const [orbit, setOrbit] = useState(true);
  const [backup, setBackup] = useState(true);
  const [localFullscreen, setLocalFullscreen] = useState(false);
  const isFullscreen = controlledFullscreen !== undefined ? controlledFullscreen : localFullscreen;
  const toggleFullscreen = () => {
    if (onToggleFullscreen) onToggleFullscreen(!isFullscreen);
    else setLocalFullscreen((v) => !v);
  };
  const [nodeScale, setNodeScale] = useState(defaultNodeScale);
  useEffect(() => {
    setNodeScale(defaultNodeScale);
  }, [defaultNodeScale]);
  useEffect(() => {
    if (!isFullscreen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") {
        if (onToggleFullscreen) onToggleFullscreen(false);
        else setLocalFullscreen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isFullscreen, onToggleFullscreen]);
  const [hoverId, setHoverId] = useState(null);
  const [hoverLinkId, setHoverLinkId] = useState(null);

  const cam = useRef({
    yawBase: -0.34,
    pitch: 0.62,
    zoom: 1,
    tZoom: 1,
    panX: 0,
    tPanX: 0,
    panY: 0,
    tPanY: 0,
    phase: 0,
    baseZoom: 1,
    inited: false,
  });
  const live = useRef({});
  live.current = {
    selectedId,
    selectedLinkId,
    orbit,
    backup,
    mode,
    reduced,
    activePackets,
    packetAnimations,
    packetPositions,
    selectedPacketRoute,
    coreId,
    nodeScale,
    showLabels,
    showLinkLabels,
    showGrid,
  };
  const proj = useRef({});
  const linkProj = useRef({});
  const hoverRef = useRef(null);
  const hoverLinkRef = useRef(null);
  const dirty = useRef(true);
  const pointers = useRef(new Map());
  const gesture = useRef(null);

  useEffect(() => {
    dirty.current = true;
  }, [
    hoverId,
    hoverLinkId,
    selectedId,
    selectedLinkId,
    orbit,
    backup,
    mode,
    reduced,
    activePackets,
    packetAnimations,
    packetPositions,
    selectedPacketRoute,
    nodeScale,
    showLabels,
    showLinkLabels,
    showGrid,
    isFullscreen,
  ]);
  useEffect(() => {
    if (mode === "backup") setBackup(true);
  }, [mode]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return undefined;
    const ctx = canvas.getContext("2d");
    if (!ctx) return undefined;

    const LK = LINKS.map((l) => {
      const A = NODE_BY_ID[l.a];
      const B = NODE_BY_ID[l.b];
      const d = Math.hypot(B.x - A.x, B.y - A.y, B.z - A.z);
      return { ...l, A, B, arc: 18 + d * 0.085 };
    });
    const DUST = Array.from({ length: 40 }, (_, i) => ({
      x: ((i * 137) % 900) - 450,
      y: (i * 71) % 260,
      z: ((i * 233) % 700) - 350,
      s: 6 + (i % 7) * 3,
    }));
    const FLOOR = -74;
    let w = 10;
    let h = 10;
    let dpr = 1;
    let raf = 0;
    let last = performance.now();
    let time = 0;

    const resize = () => {
      const r = wrap.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(10, r.width);
      h = Math.max(10, r.height);
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
      canvas.style.width = `${w}px`;
      canvas.style.height = `${h}px`;
      const c = cam.current;
      c.baseZoom = w < 560 ? 1.25 : 1;
      if (!c.inited) {
        c.zoom = c.tZoom = c.baseZoom;
        c.inited = true;
      }
      dirty.current = true;
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(wrap);

    const rot = (x, y, z, ax, az, ay) => {
      let y1 = y * Math.cos(ax) - z * Math.sin(ax);
      let z1 = y * Math.sin(ax) + z * Math.cos(ax);
      y = y1; z = z1;
      const x1 = x * Math.cos(az) - y * Math.sin(az);
      y1 = x * Math.sin(az) + y * Math.cos(az);
      x = x1; y = y1;
      const x2 = x * Math.cos(ay) + z * Math.sin(ay);
      const z2 = -x * Math.sin(ay) + z * Math.cos(ay);
      return [x2, y, z2];
    };

    const frame = (now) => {
      raf = requestAnimationFrame(frame);
      const L = live.current;
      const c = cam.current;
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const rm = L.reduced;
      if (rm && !dirty.current) return;
      if (!rm) {
        time += dt;
        if (L.orbit) c.phase += dt * 0.14;
      }
      const k = Math.min(1, dt * 9);
      c.zoom += (c.tZoom - c.zoom) * k;
      c.panX += (c.tPanX - c.panX) * k;
      c.panY += (c.tPanY - c.panY) * k;
      const moving = Math.abs(c.tZoom - c.zoom) > 0.002 || Math.abs(c.tPanX - c.panX) > 0.3 || Math.abs(c.tPanY - c.panY) > 0.3;
      dirty.current = moving;

      const yaw = c.yawBase + Math.sin(c.phase) * 0.28;
      const fit = Math.min(w / 960, h / 430);
      const cy = Math.cos(yaw);
      const sy = Math.sin(yaw);
      const cp = Math.cos(c.pitch);
      const sp = Math.sin(c.pitch);
      const proj3 = (x, y, z) => {
        const x1 = x * cy - z * sy;
        const z1 = x * sy + z * cy;
        const y2 = y * cp + z1 * sp;
        const z2 = z1 * cp - y * sp;
        const s = (920 / (920 + z2)) * fit * c.zoom;
        return { x: w / 2 + c.panX + x1 * s, y: h * 0.52 + c.panY - y2 * s, s, z: z2 };
      };

      const activeNode = L.selectedId || hoverRef.current;
      const showAll = w >= 600 || c.zoom > 1.4;
      const routeEdgeSet = new Set(
        (L.selectedPacketRoute || []).slice(1).map((id, idx) => [L.selectedPacketRoute[idx], id].sort().join("|")),
      );

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      ctx.globalCompositeOperation = "source-over";

      // 3D perspective floor grid
      if (L.showGrid !== false) {
        ctx.lineWidth = 1;
        ctx.strokeStyle = "rgba(34,230,255,0.16)";
        ctx.beginPath();
        for (let gx = -520; gx <= 520; gx += 40) {
          const a = proj3(gx, FLOOR, -440);
          const b = proj3(gx, FLOOR, 440);
          ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
        }
        for (let gz = -440; gz <= 440; gz += 40) {
          const a = proj3(-520, FLOOR, gz);
          const b = proj3(520, FLOOR, gz);
          ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
        }
        ctx.stroke();

        [130, 260, 390].forEach((R, ri) => {
          ctx.beginPath();
          for (let i = 0; i <= 72; i++) {
            const a = (i / 72) * 6.2832;
            const p = proj3(Math.cos(a) * R, FLOOR, Math.sin(a) * R);
            if (i) ctx.lineTo(p.x, p.y); else ctx.moveTo(p.x, p.y);
          }
          ctx.strokeStyle = `rgba(34,230,255,${0.3 - ri * 0.06})`;
          ctx.stroke();
        });
      }

      const sw = time * 0.7;
      for (let q = 0; q < 6; q++) {
        ctx.beginPath();
        const c0 = proj3(0, FLOOR, 0);
        ctx.moveTo(c0.x, c0.y);
        for (let s = 0; s <= 4; s++) {
          const a = sw - (q + s / 4) * 0.1;
          const p = proj3(Math.cos(a) * 400, FLOOR, Math.sin(a) * 400);
          ctx.lineTo(p.x, p.y);
        }
        ctx.closePath();
        ctx.fillStyle = `rgba(34,230,255,${0.08 - q * 0.012})`;
        ctx.fill();
      }

      const origin = proj3(0, 0, 0);
      const vg = ctx.createRadialGradient(origin.x, origin.y, Math.min(w, h) * 0.22, origin.x, origin.y, Math.max(w, h) * 0.62);
      vg.addColorStop(0, "rgba(0,0,0,0)");
      vg.addColorStop(1, "rgba(0,0,0,1)");
      ctx.globalCompositeOperation = "destination-out";
      ctx.fillStyle = vg;
      ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = "source-over";

      // Ambient particles
      ctx.fillStyle = "rgba(120,235,255,.45)";
      for (const d of DUST) {
        const yy = ((d.y + time * d.s) % 260) - 70;
        const p = proj3(d.x, yy, d.z);
        ctx.globalAlpha = 0.2 + 0.25 * Math.sin(time + d.x);
        ctx.fillRect(p.x, p.y, 1.5, 1.5);
      }
      ctx.globalAlpha = 1;

      if (NODES.length === 0) {
        proj.current = {};
        linkProj.current = {};
        return;
      }

      const P = {};
      NODES.forEach((n) => {
        P[n.id] = proj3(n.x, n.y, n.z);
      });

      const coreNode = L.coreId && NODE_BY_ID[L.coreId] ? NODE_BY_ID[L.coreId] : { x: 0, y: 0, z: 0 };
      const coreP = proj3(coreNode.x, coreNode.y, coreNode.z);
      const gl = ctx.createRadialGradient(coreP.x, coreP.y, 0, coreP.x, coreP.y, 105 * coreP.s);
      gl.addColorStop(0, "rgba(34,230,255,.36)");
      gl.addColorStop(0.45, "rgba(34,230,255,.1)");
      gl.addColorStop(1, "rgba(34,230,255,0)");
      ctx.fillStyle = gl;
      ctx.fillRect(coreP.x - 110 * coreP.s, coreP.y - 110 * coreP.s, 220 * coreP.s, 220 * coreP.s);

      // Node vertical drop-lines to floor ellipses
      NODES.forEach((n) => {
        const p = P[n.id];
        const f = proj3(n.x, FLOOR, n.z);
        ctx.strokeStyle = "rgba(34,230,255,.14)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(p.x, p.y);
        ctx.lineTo(f.x, f.y);
        ctx.stroke();
        ctx.beginPath();
        ctx.ellipse(f.x, f.y, 8.5 * f.s, Math.max(1.5, 8.5 * f.s * Math.sin(c.pitch)), 0, 0, 6.2832);
        ctx.strokeStyle = "rgba(34,230,255,.28)";
        ctx.stroke();
      });

      // Curved 3D links
      const arcPt = (l, u) => {
        const mx = (l.A.x + l.B.x) / 2;
        const my = (l.A.y + l.B.y) / 2 + l.arc;
        const mz = (l.A.z + l.B.z) / 2;
        const a = (1 - u) * (1 - u);
        const b = 2 * (1 - u) * u;
        const d = u * u;
        return [a * l.A.x + b * mx + d * l.B.x, a * l.A.y + b * my + d * l.B.y, a * l.A.z + b * mz + d * l.B.z];
      };

      const nextLinkProj = {};
      LK.forEach((l) => {
        const pts = [];
        for (let i = 0; i <= 16; i++) {
          const q = arcPt(l, i / 16);
          pts.push(proj3(q[0], q[1], q[2]));
        }
        nextLinkProj[l.id] = pts;
        const isConn = !!activeNode && (l.a === activeNode || l.b === activeNode);
        const isSelLink = L.selectedLinkId === l.id || hoverLinkRef.current === l.id;
        const inPacketRoute = routeEdgeSet.has([l.a, l.b].sort().join("|"));

        let rgb = "34,230,255";
        let alpha = 0.56;
        let dash = [];
        let lw = 1.6;
        if (l.status === "degraded") {
          rgb = "255,176,32"; alpha = 0.85;
        } else if (l.status === "down") {
          rgb = "255,59,78"; alpha = 0.92; dash = [6, 6]; lw = 2.0;
        } else if (l.status === "unobserved") {
          rgb = "100,116,139"; alpha = 0.65; dash = [5, 5]; lw = 1.4;
        } else if (l.status === "backup") {
          rgb = "25,245,210"; alpha = L.backup ? 0.95 : 0.4; dash = [9, 5]; lw = 2.4;
        }
        if (inPacketRoute && l.status !== "down") {
          rgb = l.status === "backup" ? "25,245,210" : "56,198,255";
          alpha = 1;
          lw = Math.max(lw, 2.8);
        }
        if (activeNode && !isConn && !inPacketRoute) alpha *= 0.35;
        if (isConn || isSelLink) { alpha = 1; lw = Math.max(lw, 2.8); }
        if (L.mode === "failures" && l.status === "down") {
          alpha = 0.65 + 0.35 * Math.sin(time * 7);
          lw = 3.2;
        }
        if (L.mode === "backup" && l.status === "backup") {
          alpha = 1;
          lw = 3.4;
        }

        const avgS = (pts[0].s + pts[16].s) / 2;
        ctx.beginPath();
        pts.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
        ctx.strokeStyle = `rgba(${rgb},${alpha})`;
        ctx.lineWidth = Math.max(1.0, lw * avgS);
        ctx.setLineDash(dash.map((v) => v * Math.max(0.6, avgS)));
        ctx.lineDashOffset = l.status === "backup" ? -time * 28 : 0;
        if (isConn || isSelLink || inPacketRoute || l.status === "backup") {
          ctx.shadowColor = `rgba(${rgb},.9)`;
          ctx.shadowBlur = 12;
        }
        ctx.stroke();
        ctx.shadowBlur = 0;
        ctx.setLineDash([]);

        if (L.showLinkLabels !== false && (l.status === "down" || l.status === "backup" || isSelLink) && (showAll || isConn || isSelLink)) {
          const m = pts[8];
          ctx.font = `600 ${Math.max(8, 9 * avgS)}px "JetBrains Mono",ui-monospace,monospace`;
          ctx.textAlign = "center";
          ctx.fillStyle = l.status === "down" ? "#ff7a88" : l.status === "backup" ? "#4dffe0" : "#bae6fd";
          ctx.shadowColor = "rgba(0,0,0,.95)";
          ctx.shadowBlur = 4;
          const label = l.status === "down" ? "LINK DOWN" : l.status === "backup" ? "BACKUP ROUTE" : `${l.a} ↔ ${l.b}`;
          ctx.fillText(label, m.x, m.y - 7);
          ctx.shadowBlur = 0;
        }
      });
      linkProj.current = nextLinkProj;

      // Holographic rings around primary core node
      const ringDefs = [
        { R: 46, ax: 0, az: 0, spin: time * 0.6, dash: [2, 8], a: 0.75, lw: 1.5, col: "34,230,255" },
        { R: 64, ax: 1.05 + Math.sin(time * 0.4) * 0.15, az: 0.3, spin: -time * 0.45, dash: [], a: 0.42, lw: 1.2, col: "34,230,255" },
      ];
      ringDefs.forEach((rg) => {
        ctx.beginPath();
        for (let i = 0; i <= 64; i++) {
          const a = (i / 64) * 6.2832;
          const q = rot(Math.cos(a) * rg.R, 0, Math.sin(a) * rg.R, rg.ax, rg.az, rg.spin);
          const p = proj3(coreNode.x + q[0], coreNode.y + q[1], coreNode.z + q[2]);
          if (i) ctx.lineTo(p.x, p.y); else ctx.moveTo(p.x, p.y);
        }
        ctx.setLineDash(rg.dash.map((v) => v * coreP.s));
        ctx.lineDashOffset = -time * 18;
        ctx.strokeStyle = `rgba(${rg.col},${rg.a})`;
        ctx.lineWidth = Math.max(0.8, rg.lw * coreP.s);
        ctx.stroke();
        ctx.setLineDash([]);
      });

      // Nodes sorted far-to-near
      const order = [...NODES].sort((a, b) => P[b.id].z - P[a.id].z);
      order.forEach((n, idx) => {
        const p = P[n.id];
        const isCore = n.id === L.coreId;
        const scale = Number(L.nodeScale) || 1.2;
        const r = Math.max(isCore ? 14 : 11, (isCore ? 22 : 16.5) * p.s * scale);
        const col = STATUS_COLOR[n.status] || STATUS_COLOR.unobserved;
        const rgb = STATUS_RGB[n.status] || STATUS_RGB.unobserved;
        const isSel = L.selectedId === n.id;
        const isHov = hoverRef.current === n.id;
        const dim = activeNode && activeNode !== n.id
          && !LINKS.some((l) => (l.a === activeNode && l.b === n.id) || (l.b === activeNode && l.a === n.id));
        ctx.globalAlpha = dim ? 0.55 : 1;
        if (!rm) {
          const ph = (time * (n.status === "failed" ? 1.4 : 0.7) + idx * 0.31) % 1;
          ctx.beginPath();
          ctx.arc(p.x, p.y, r * (1.15 + ph * 0.72), 0, 6.2832);
          ctx.strokeStyle = `rgba(${rgb},${(1 - ph) * 0.55})`;
          ctx.lineWidth = 1.4;
          ctx.stroke();
        }
        const hg = ctx.createRadialGradient(p.x, p.y, r * 0.4, p.x, p.y, r * 2.2);
        hg.addColorStop(0, `rgba(${rgb},.38)`);
        hg.addColorStop(1, `rgba(${rgb},0)`);
        ctx.fillStyle = hg;
        ctx.beginPath();
        ctx.arc(p.x, p.y, r * 2.2, 0, 6.2832);
        ctx.fill();

        ctx.beginPath();
        ctx.arc(p.x, p.y, r, 0, 6.2832);
        ctx.fillStyle = "rgba(3,12,24,.94)";
        ctx.fill();
        ctx.lineWidth = Math.max(1.6, r * 0.13);
        ctx.strokeStyle = n.status === "failed" && !rm ? `rgba(${rgb},${0.55 + 0.45 * Math.sin(time * 6)})` : col;
        ctx.stroke();

        drawGlyph(ctx, n.type, p.x, p.y, r, n.status === "failed" ? "#ff9aa5" : n.status === "unobserved" ? "#94a3b8" : "#c4f7ff");

        if (isHov && !isSel) {
          ctx.beginPath();
          ctx.arc(p.x, p.y, r * 1.48, 0, 6.2832);
          ctx.strokeStyle = "rgba(34,230,255,.95)";
          ctx.lineWidth = 1.5;
          ctx.stroke();
        }
        if (isSel) {
          ctx.beginPath();
          ctx.arc(p.x, p.y, r * 1.65, 0, 6.2832);
          ctx.setLineDash([6, 5]);
          ctx.lineDashOffset = -time * 20;
          ctx.strokeStyle = "rgba(255,255,255,.95)";
          ctx.lineWidth = 1.7;
          ctx.stroke();
          ctx.setLineDash([]);
        }
        ctx.globalAlpha = 1;

        if (L.showLabels !== false && (showAll || isSel || isHov || n.status !== "healthy" || isCore)) {
          const fs = Math.max(9.5, Math.min(12, 10.5 * p.s));
          ctx.font = `600 ${fs}px "JetBrains Mono",ui-monospace,monospace`;
          ctx.textAlign = "center";
          const ty = p.y + r + fs + 4;
          ctx.shadowColor = "rgba(0,0,0,.95)";
          ctx.shadowBlur = 5;
          ctx.fillStyle = isSel || isHov ? "#ffffff" : "rgba(216,242,255,.92)";
          ctx.fillText(n.name, p.x, ty);
          if (n.ip && n.ip !== "Unconfigured" && (showAll || isSel || isHov)) {
            ctx.fillStyle = "rgba(126,162,187,.88)";
            ctx.font = `500 ${Math.max(8, fs - 1.5)}px "JetBrains Mono",ui-monospace,monospace`;
            ctx.fillText(n.ip, p.x, ty + fs);
          }
          if (n.status !== "healthy") {
            ctx.fillStyle = col;
            ctx.font = `700 ${Math.max(8, fs - 1)}px "JetBrains Mono",ui-monospace,monospace`;
            ctx.fillText(STATUS_LABEL[n.status], p.x, ty + fs * (n.ip && n.ip !== "Unconfigured" ? 2 : 1));
          }
          ctx.shadowBlur = 0;
        }
        proj.current[n.id] = { x: p.x, y: p.y, r };
      });

      // Authoritative backend-driven packets rendered strictly on actual links/nodes
      const anims = L.packetAnimations || {};
      const resting = L.packetPositions || {};
      const packets = L.activePackets || [];
      packets.forEach((pkt) => {
        const anim = anims[pkt.packet_id];
        if (anim && anim.fromDeviceId && anim.toDeviceId) {
          const linkObj = LK.find((l) => (
            (anim.linkId && String(l.id) === String(anim.linkId))
            || (l.a === anim.fromDeviceId && l.b === anim.toDeviceId)
            || (l.b === anim.fromDeviceId && l.a === anim.toDeviceId)
          ));
          if (!linkObj) return;
          const forward = linkObj.a === anim.fromDeviceId;
          const u = forward ? clamp(anim.progress, 0, 1) : 1 - clamp(anim.progress, 0, 1);
          const dirSign = forward ? 1 : -1;
          ctx.globalCompositeOperation = "lighter";
          for (let t = 0; t < 4; t++) {
            const uu = clamp(u - dirSign * 0.028 * t, 0, 1);
            const q = arcPt(linkObj, uu);
            const pt = proj3(q[0], q[1], q[2]);
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, Math.max(1.5, (t === 0 ? 5.2 : 3.6 - t * 0.7) * pt.s), 0, 6.2832);
            ctx.fillStyle = t === 0 ? "rgba(180,252,255,0.98)" : `rgba(34,230,255,${0.75 - t * 0.18})`;
            ctx.fill();
          }
          ctx.globalCompositeOperation = "source-over";
          const headQ = arcPt(linkObj, u);
          const headP = proj3(headQ[0], headQ[1], headQ[2]);
          ctx.font = `700 ${Math.max(9, 10 * headP.s)}px "JetBrains Mono",ui-monospace,monospace`;
          ctx.textAlign = "center";
          ctx.fillStyle = "#eaffff";
          ctx.shadowColor = "rgba(0,0,0,.95)";
          ctx.shadowBlur = 4;
          ctx.fillText(`PKT ${pkt.packet_id.slice(0, 5)}`, headP.x, headP.y - 10);
          ctx.shadowBlur = 0;
        } else if (resting[pkt.packet_id] && P[resting[pkt.packet_id]]) {
          const p = P[resting[pkt.packet_id]];
          const st = String(pkt.status || "").toUpperCase();
          const pCol = st === "DELIVERED" || st === "SUCCESS"
            ? "#22f09a"
            : ["FAILED", "DROPPED", "CANCELLED"].includes(st)
              ? "#ff3b4e"
              : "#22e6ff";
          ctx.beginPath();
          ctx.arc(p.x, p.y - 18 * p.s, Math.max(4, 5.5 * p.s), 0, 6.2832);
          ctx.fillStyle = pCol;
          ctx.shadowColor = pCol;
          ctx.shadowBlur = 10;
          ctx.fill();
          ctx.shadowBlur = 0;
          ctx.font = `700 9px "JetBrains Mono",ui-monospace,monospace`;
          ctx.textAlign = "center";
          ctx.fillStyle = pCol;
          ctx.fillText(
            st === "DELIVERED" || st === "SUCCESS"
              ? `DELIVERED ${pkt.packet_id.slice(0, 4)}`
              : ["FAILED", "DROPPED", "CANCELLED"].includes(st)
                ? `${st} ${pkt.packet_id.slice(0, 4)}`
                : `PKT ${pkt.packet_id.slice(0, 4)}`,
            p.x,
            p.y - 28 * p.s,
          );
        }
      });

      // Tooltip positioning
      const tip = tipRef.current;
      const hid = hoverRef.current;
      const hlid = hoverLinkRef.current;
      if (tip && hid && P[hid]) {
        const p = P[hid];
        tip.style.transform = `translate(${Math.min(Math.max(4, p.x + 18), w - 220)}px,${Math.min(Math.max(4, p.y - 12), h - 110)}px)`;
      } else if (tip && hlid && nextLinkProj[hlid]) {
        const m = nextLinkProj[hlid][8];
        tip.style.transform = `translate(${Math.min(Math.max(4, m.x + 14), w - 220)}px,${Math.min(Math.max(4, m.y - 12), h - 110)}px)`;
      }
    };

    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, [NODES, LINKS, NODE_BY_ID]);

  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv) return undefined;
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

  const localXY = (e) => {
    const r = canvasRef.current.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  const hitTest = (cx, cy) => {
    let bestNode = null;
    let bd = 1e9;
    for (const n of NODES) {
      const p = proj.current[n.id];
      if (!p) continue;
      const d = Math.hypot(p.x - cx, p.y - cy);
      if (d < p.r + 8 && d < bd) {
        bd = d;
        bestNode = n.id;
      }
    }
    if (bestNode) return { nodeId: bestNode, linkId: null };

    let bestLink = null;
    let bld = 11;
    for (const l of LINKS) {
      const pts = linkProj.current[l.id];
      if (!pts || pts.length < 2) continue;
      for (let i = 0; i < pts.length - 1; i++) {
        const d = pointToSegmentDist(cx, cy, pts[i].x, pts[i].y, pts[i + 1].x, pts[i + 1].y);
        if (d < bld) {
          bld = d;
          bestLink = l.id;
        }
      }
    }
    return { nodeId: null, linkId: bestLink };
  };

  const onDown = (e) => {
    const cv = canvasRef.current;
    const c = cam.current;
    try { cv.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size === 1) {
      gesture.current = {
        sx: e.clientX,
        sy: e.clientY,
        panX: c.tPanX,
        panY: c.tPanY,
        yaw: c.yawBase,
        pitch: c.pitch,
        moved: false,
        rotate: e.shiftKey || e.button === 2,
        pinch: null,
      };
      cv.style.cursor = "grabbing";
    } else if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()];
      gesture.current = {
        ...(gesture.current || {}),
        moved: true,
        pinch: { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, z: c.tZoom },
      };
    }
  };

  const onMove = (e) => {
    const c = cam.current;
    const g = gesture.current;
    if (pointers.current.has(e.pointerId)) pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.current.size >= 2 && g && g.pinch) {
      const [a, b] = [...pointers.current.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      c.tZoom = clamp((g.pinch.z * d) / g.pinch.d, 0.5, 3.5);
      dirty.current = true;
      return;
    }
    if (pointers.current.size === 1 && g) {
      const dx = e.clientX - g.sx;
      const dy = e.clientY - g.sy;
      if (Math.abs(dx) + Math.abs(dy) > 4) g.moved = true;
      if (g.moved) {
        if (g.rotate) {
          c.yawBase = g.yaw + dx * 0.006;
          c.pitch = clamp(g.pitch + dy * 0.004, 0.25, 1.1);
        } else {
          c.panX = c.tPanX = g.panX + dx;
          c.panY = c.tPanY = g.panY + dy;
        }
        dirty.current = true;
      }
      return;
    }
    const { x, y } = localXY(e);
    const { nodeId, linkId } = hitTest(x, y);
    if (nodeId !== hoverRef.current || linkId !== hoverLinkRef.current) {
      hoverRef.current = nodeId;
      hoverLinkRef.current = linkId;
      setHoverId(nodeId);
      setHoverLinkId(linkId);
      dirty.current = true;
      canvasRef.current.style.cursor = nodeId || linkId ? "pointer" : "grab";
    }
  };

  const onUp = (e) => {
    const g = gesture.current;
    const wasSingle = pointers.current.size === 1;
    pointers.current.delete(e.pointerId);
    try { canvasRef.current.releasePointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    if (pointers.current.size === 0) {
      if (g && !g.moved && wasSingle) {
        const { x, y } = localXY(e);
        const { nodeId, linkId } = hitTest(x, y);
        if (nodeId) {
          onSelect?.(nodeId);
          onSelectLink?.(null);
        } else if (linkId) {
          onSelectLink?.(linkId);
          onSelect?.(null);
        } else {
          onSelect?.(null);
          onSelectLink?.(null);
        }
      }
      gesture.current = null;
      canvasRef.current.style.cursor = hoverRef.current || hoverLinkRef.current ? "pointer" : "grab";
    } else if (pointers.current.size === 1 && g) {
      const rem = [...pointers.current.values()][0];
      const c = cam.current;
      gesture.current = {
        sx: rem.x,
        sy: rem.y,
        panX: c.tPanX,
        panY: c.tPanY,
        yaw: c.yawBase,
        pitch: c.pitch,
        moved: true,
        rotate: false,
        pinch: null,
      };
    }
  };

  const onCancel = (e) => {
    pointers.current.delete(e.pointerId);
    if (!pointers.current.size) gesture.current = null;
  };
  const onLeave = () => {
    if (!pointers.current.size && (hoverRef.current || hoverLinkRef.current)) {
      hoverRef.current = null;
      hoverLinkRef.current = null;
      setHoverId(null);
      setHoverLinkId(null);
      dirty.current = true;
    }
  };

  const zoomBy = (f) => { cam.current.tZoom = clamp(cam.current.tZoom * f, 0.5, 3.5); dirty.current = true; };
  const fitView = () => { const c = cam.current; c.tZoom = c.baseZoom; c.tPanX = 0; c.tPanY = 0; dirty.current = true; };
  const resetView = () => { const c = cam.current; c.tZoom = c.baseZoom; c.tPanX = 0; c.tPanY = 0; c.yawBase = -0.34; c.pitch = 0.62; c.phase = 0; dirty.current = true; };

  const sel = selectedId ? NODE_BY_ID[selectedId] : null;
  const selLink = selectedLinkId ? LINKS.find((l) => l.id === selectedLinkId) : null;
  const hov = hoverId ? NODE_BY_ID[hoverId] : null;
  const hovLink = !hov && hoverLinkId ? LINKS.find((l) => l.id === hoverLinkId) : null;
  const selLinks = sel ? LINKS.filter((l) => l.a === sel.id || l.b === sel.id) : [];
  const selBackup = selLinks.find((l) => l.status === "backup");
  const selDown = selLinks.some((l) => l.status === "down");
  const activeNetName = topology?.active_network?.name || (NODES.length ? "Persisted Topology" : "No Network Selected");

  return (
    <section id="sec-map" className={`panel map-panel a-map${isFullscreen ? " map-panel--fullscreen" : ""}`}>
      <header className="pt">
        <h2>3D FRIDAY NETWORK COMMAND MAP · {activeNetName.toUpperCase()}</h2>
        <div className="pt-r">
          {topology?.active_network?.network_id && (
            <span className="sim-tag">{topology.active_network.network_id}</span>
          )}
          <span className="sim-tag">{NODES.length} DEVICES · {LINKS.length} LINKS</span>
          <button
            type="button"
            className={`cbtn-pill${isFullscreen ? " on" : ""}`}
            onClick={toggleFullscreen}
            aria-label={isFullscreen ? "Exit fullscreen Command Map" : "Enter fullscreen Command Map"}
          >
            {isFullscreen ? "Exit Fullscreen" : "Immersive Fullscreen"}
          </button>
        </div>
      </header>
      <div className="map-wrap" ref={wrapRef}>
        <canvas
          ref={canvasRef}
          tabIndex={0}
          role="img"
          aria-label={`Interactive 3D network topology map with ${NODES.length} devices and ${LINKS.length} connections. Drag to pan, Shift plus drag to rotate, Control plus scroll to zoom.`}
          onPointerDown={onDown}
          onPointerMove={onMove}
          onPointerUp={onUp}
          onPointerCancel={onCancel}
          onPointerLeave={onLeave}
          onContextMenu={(e) => e.preventDefault()}
        />
        <div className="map-sim">
          {topology?.active_network?.network_type || "SIMULATED VIRTUAL NETWORK"} · {topology?.version ? `v${topology.version.slice(0, 8)}` : "NO TOPOLOGY"}
          {isFullscreen && runStats && (
            <span className="map-fs-stats">
              {" "}· SIM: {simulationStatus} · SENT {runStats.sent} · OK {runStats.delivered} · FAIL {runStats.failed + runStats.dropped}
            </span>
          )}
        </div>

        {!loading && NODES.length === 0 && (
          <div className="map-empty-overlay" role="status">
            <strong>No active network topology selected</strong>
            <p>Select a topology from Demo Networks to generate its dynamic 3D visualization and run simulations.</p>
            {onOpenDemoSelector && (
              <button type="button" className="cbtn" onClick={onOpenDemoSelector}>
                Open Demo Networks
              </button>
            )}
          </div>
        )}

        <div className="map-ctrl">
          <button type="button" className="cbtn" onClick={() => zoomBy(1.25)} aria-label="Zoom in" title="Zoom in"><IcoSmall d={CTRL_ICONS.zin} /></button>
          <button type="button" className="cbtn" onClick={() => zoomBy(0.8)} aria-label="Zoom out" title="Zoom out"><IcoSmall d={CTRL_ICONS.zout} /></button>
          <button type="button" className="cbtn" onClick={resetView} aria-label="Reset camera" title="Reset camera"><IcoSmall d={CTRL_ICONS.reset} /></button>
          <button type="button" className="cbtn" onClick={fitView} aria-label="Fit to network" title="Fit to network"><IcoSmall d={CTRL_ICONS.fit} /></button>
          <div className="cdiv" />
          <button type="button" className={`cbtn${orbit ? " on" : ""}`} onClick={() => setOrbit((v) => !v)} aria-pressed={orbit} aria-label="Toggle auto-orbit" title="Auto-orbit"><IcoSmall d={CTRL_ICONS.orbit} /></button>
          <button type="button" className={`cbtn${backup ? " on" : ""}`} onClick={() => setBackup((v) => !v)} aria-pressed={backup} aria-label="Toggle backup route highlight" title="Backup route highlight"><IcoSmall d={CTRL_ICONS.route} /></button>
          <label className="map-scale-ctrl" title="Adjust 3D device size">
            <span>SIZE</span>
            <input
              type="range"
              min="0.8"
              max="1.8"
              step="0.1"
              value={nodeScale}
              onChange={(e) => setNodeScale(Number(e.target.value))}
              aria-label="Adjust 3D device size"
            />
          </label>
          {isFullscreen && (
            <button type="button" className="cbtn-pill danger" onClick={toggleFullscreen} aria-label="Exit fullscreen">
              Exit
            </button>
          )}
        </div>

        <div className="map-leg" aria-label="Network health legend">
          <div>
            <span><i style={{ background: STATUS_COLOR.healthy }} />Healthy</span>
            <span><i style={{ background: STATUS_COLOR.warning }} />Degraded</span>
            <span><i style={{ background: STATUS_COLOR.failed }} />Failed</span>
            <span><i style={{ background: LINK_COLOR.backup }} />Backup route</span>
            <span><i style={{ background: STATUS_COLOR.unobserved }} />Unobserved</span>
          </div>
          <div>
            {Object.keys(TYPE_LABEL).map((t) => (
              <span key={t}><DeviceGlyph type={t} size={14} color="#9fefff" />{TYPE_LABEL[t]}</span>
            ))}
          </div>
        </div>
        <div className="map-hint">DRAG: PAN · SHIFT+DRAG: ROTATE · CTRL+SCROLL: ZOOM · CLICK NODE OR LINK</div>

        {hov && (
          <div className="tip" ref={tipRef}>
            <b>{hov.name}</b>
            <div><span>ID</span><span>{hov.id}</span></div>
            <div><span>TYPE</span><span>{TYPE_LABEL[hov.type]}</span></div>
            <div><span>IP</span><span>{hov.ip}</span></div>
            <div><span>STATUS</span><span style={{ color: STATUS_COLOR[hov.status] }}>{STATUS_LABEL[hov.status]}</span></div>
            <div><span>LINKS</span><span>{LINKS.filter((l) => l.a === hov.id || l.b === hov.id).length}</span></div>
          </div>
        )}
        {hovLink && (
          <div className="tip" ref={tipRef}>
            <b>{NODE_BY_ID[hovLink.a]?.name || hovLink.a} ↔ {NODE_BY_ID[hovLink.b]?.name || hovLink.b}</b>
            <div><span>LINK ID</span><span>#{hovLink.id}</span></div>
            <div><span>STATUS</span><span style={{ color: LINK_COLOR[hovLink.status] }}>{LINK_LABEL[hovLink.status]}</span></div>
            <div><span>CAPACITY</span><span>{hovLink.bw}</span></div>
            {hovLink.latencyMs != null && <div><span>LATENCY</span><span>{hovLink.latencyMs} ms</span></div>}
          </div>
        )}

        {sel && (
          <div className="dev-panel" role="dialog" aria-label={`Device details for ${sel.name}`}>
            <div className="dev-h">
              <DeviceGlyph type={sel.type} size={26} color={STATUS_COLOR[sel.status]} />
              <div><b>{sel.name}</b><span>{TYPE_LABEL[sel.type]} · {sel.ip}</span></div>
              <button type="button" className="icon-btn sm" onClick={() => onSelect?.(null)} aria-label="Close device panel"><IcoSmall d={CTRL_ICONS.close} size={14} /></button>
            </div>
            <div className="dev-row"><span>DEVICE ID</span><b>{sel.id}</b></div>
            <div className="dev-row"><span>STATUS</span><b style={{ color: STATUS_COLOR[sel.status] }}>{STATUS_LABEL[sel.status]}</b></div>
            <div className="dev-row"><span>ROLE</span><b>{sel.role}</b></div>
            <div className="dev-actions-row">
              {onSetSource && (
                <button type="button" className="vbtn" onClick={() => onSetSource(sel.id)}>Set Source</button>
              )}
              {onSetDestination && (
                <button type="button" className="vbtn" onClick={() => onSetDestination(sel.id)}>Set Dest</button>
              )}
              {onFailDevice && sel.type === "router" && sel.status !== "failed" && (
                <button type="button" className="vbtn danger" disabled={busy} onClick={() => onFailDevice(sel.id)}>Fail Router</button>
              )}
              {isAdmin && onRestoreDevice && sel.status === "failed" && sel.raw?.id && (
                <button type="button" className="vbtn" disabled={busy} onClick={() => onRestoreDevice(sel.raw.id)}>Restore Device</button>
              )}
            </div>
            {incidents.filter((i) => i.affected_component_id === sel.id && i.status !== "INCIDENT_CLOSED").length > 0 && (
              <div className="dev-note crit">
                Active incident #{incidents.find((i) => i.affected_component_id === sel.id && i.status !== "INCIDENT_CLOSED").id} ({incidents.find((i) => i.affected_component_id === sel.id && i.status !== "INCIDENT_CLOSED").status})
              </div>
            )}
            <div className="dev-sub">CONNECTED LINKS ({selLinks.length})</div>
            <ul>
              {selLinks.map((l) => {
                const peer = NODE_BY_ID[l.a === sel.id ? l.b : l.a];
                return (
                  <li key={l.id} onClick={() => { onSelectLink?.(l.id); onSelect?.(null); }} title={`Inspect link to ${peer.name}`}>
                    <i className="dot" style={{ background: LINK_COLOR[l.status], color: LINK_COLOR[l.status], animation: "none" }} />
                    <span>{peer.name}</span>
                    <em style={{ color: LINK_COLOR[l.status] }}>{LINK_LABEL[l.status]}</em>
                    <small>{l.bw}</small>
                  </li>
                );
              })}
            </ul>
            {selDown && selBackup && (
              <div className="dev-note ok">Backup route active via {NODE_BY_ID[selBackup.a === sel.id ? selBackup.b : selBackup.a]?.name}.</div>
            )}
            {selDown && !selBackup && (
              <div className="dev-note crit">Failure detected. Check Recovery status for alternate path availability.</div>
            )}
          </div>
        )}

        {!sel && selLink && (
          <div className="dev-panel" role="dialog" aria-label={`Link details for ${selLink.a} to ${selLink.b}`}>
            <div className="dev-h">
              <div>
                <b>{NODE_BY_ID[selLink.a]?.name || selLink.a} ↔ {NODE_BY_ID[selLink.b]?.name || selLink.b}</b>
                <span>Link #{selLink.id} · {selLink.a} — {selLink.b}</span>
              </div>
              <button type="button" className="icon-btn sm" onClick={() => onSelectLink?.(null)} aria-label="Close link panel"><IcoSmall d={CTRL_ICONS.close} size={14} /></button>
            </div>
            <div className="dev-row"><span>STATUS</span><b style={{ color: LINK_COLOR[selLink.status] }}>{LINK_LABEL[selLink.status]}</b></div>
            <div className="dev-row"><span>ADMIN STATE</span><b>{selLink.adminState}</b></div>
            <div className="dev-row"><span>WEIGHT</span><b>{selLink.weight}</b></div>
            <div className="dev-row"><span>BANDWIDTH</span><b>{selLink.bw}</b></div>
            {selLink.latencyMs != null && <div className="dev-row"><span>LATENCY</span><b>{selLink.latencyMs} ms</b></div>}
            {selLink.packetLoss != null && <div className="dev-row"><span>PACKET LOSS</span><b>{selLink.packetLoss}%</b></div>}
            <div className="dev-actions-row">
              {onFailLink && selLink.status !== "down" && (
                <button type="button" className="vbtn danger" disabled={busy} onClick={() => onFailLink(selLink.id)}>
                  Fail Link
                </button>
              )}
              {isAdmin && onRestoreLink && selLink.status === "down" && (
                <button type="button" className="vbtn" disabled={busy} onClick={() => onRestoreLink(selLink.id)}>
                  Restore Link
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
});
