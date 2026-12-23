import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import "../../styles/topology.css";
import { useAuth } from "../../auth/AuthContext";

const DEVICE_LIBRARY = [
  ["ROUTER", "Router"],
  ["SWITCH", "Layer 2 Switch"],
  ["L3_SWITCH", "Layer 3 Switch"],
  ["HUB", "Hub"],
  ["BRIDGE", "Bridge"],
  ["FIREWALL", "Firewall"],
  ["IDS", "IDS"],
  ["IPS", "IPS"],
  ["HOST", "Desktop PC"],
  ["LAPTOP", "Laptop"],
  ["SERVER", "Server"],
  ["WEB_SERVER", "Web Server"],
  ["DNS_SERVER", "DNS Server"],
  ["DHCP_SERVER", "DHCP Server"],
  ["DATABASE_SERVER", "Database Server"],
  ["ACCESS_POINT", "Wireless Access Point"],
];

const EMPTY_DEVICE = {
  name: "",
  ip_address: "",
  subnet_mask: "",
  default_gateway: "",
  vlan_id: "",
  interfaces: "",
  static_routes: "",
};

async function requestJson(url, options = {}) {
  const response = await fetch(url, { credentials: "include", ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

function headers(csrfToken, json = false, expectedVersion = null) {
  return {
    "X-CSRF-Token": csrfToken,
    ...(json ? { "Content-Type": "application/json" } : {}),
    ...(expectedVersion ? { "If-Match": expectedVersion } : {}),
  };
}

function nodePosition(device, index) {
  const position = device.position || {};
  if (position.x !== 0 || position.y !== 0) return position;
  return { x: 90 + (index % 4) * 190, y: 80 + Math.floor(index / 4) * 140 };
}

function mapNodes(devices) {
  return devices.map((device, index) => ({
    id: device.device_id,
    position: nodePosition(device, index),
    data: {
      databaseId: device.id,
      name: device.name,
      type: device.device_type,
      status: device.status,
      label: (
        <div className="topology-node-label">
          <strong>{device.name}</strong>
          <span>{device.device_type.replaceAll("_", " ")}</span>
          <small>{device.status}</small>
        </div>
      ),
    },
    className: `topology-node topology-node-${device.status.toLowerCase()}`,
    type: "default",
  }));
}

function mapEdges(links) {
  return links.map((link) => {
    const status = link.status.toUpperCase();
    const unobserved = ["UNOBSERVED", "UNKNOWN"].includes(status);
    const stroke = unobserved ? "#64748b"
      : ["HEALTHY", "RECOVERED"].includes(status) ? "#1d4ed8"
        : status === "DEGRADED" ? "#b45309" : "#dc2626";
    return {
      id: String(link.id),
      source: link.source,
      target: link.target,
      label: link.source_interface && link.target_interface
        ? `${link.source_interface} — ${link.target_interface}`
        : link.connection_type,
      labelStyle: { fill: "#172b4d", fontSize: 11, fontWeight: 600 },
      labelBgStyle: { fill: "#fff", fillOpacity: 0.96 },
      labelBgPadding: [6, 3],
      labelBgBorderRadius: 4,
      className: `topology-edge topology-edge-${status.toLowerCase()}`,
      style: {
        stroke,
        strokeWidth: 3,
        strokeDasharray: unobserved ? "7 5" : undefined,
      },
    };
  });
}

function PacketEnvelopeIcon({ size = 20 }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <path d="M2.5 5.5h19v13h-19z" rx="2" fill="#FFFFFF" stroke="#1D4ED8" strokeWidth="1.4" />
      <path d="M3.2 6.2 12 13l8.8-6.8" fill="#DBEAFE" stroke="#1D4ED8" strokeWidth="1.4" strokeLinejoin="round" />
      <path d="m3.2 17.8 6-5.8m11.6 5.8-6-5.8" stroke="#1D4ED8" strokeWidth="1.4" strokeLinejoin="round" />
      <path d="M-1 10.5h2.5m-2.5 3h2" stroke="#22C55E" strokeWidth="1.2" strokeLinecap="round" />
      <path d="M22.5 10.5H25m-2.5 3H25" stroke="#22C55E" strokeWidth="1.2" strokeLinecap="round" />
    </svg>
  );
}

export default function TopologyWorkspace({ isAdmin }) {
  const { csrfToken, realtimeSocket } = useAuth();
  const flowRef = useRef(null);
  const fileRef = useRef(null);
  const [topology, setTopology] = useState(null);
  const [history, setHistory] = useState({ can_undo: false, can_redo: false });
  const [snapshots, setSnapshots] = useState([]);
  const [selectedSnapshotId, setSelectedSnapshotId] = useState("");
  const [nodes, setNodes] = useState([]);
  const [edges, setEdges] = useState([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState("");
  const [selectedLinkId, setSelectedLinkId] = useState("");
  const [deviceForm, setDeviceForm] = useState(EMPTY_DEVICE);
  const [linkForm, setLinkForm] = useState({ bandwidth: "", latency_ms: "", packet_loss: "" });
  const [newDeviceType, setNewDeviceType] = useState(DEVICE_LIBRARY[0][0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [warnings, setWarnings] = useState([]);
  const [packetToolState, setPacketToolState] = useState("idle");
  const [packetSourceId, setPacketSourceId] = useState("");
  const [packetDestinationId, setPacketDestinationId] = useState("");
  const [packetProtocol, setPacketProtocol] = useState("ICMP");
  const [packetSize, setPacketSize] = useState("64");
  const [packetCount, setPacketCount] = useState("1");
  const [packetRunId, setPacketRunId] = useState("");
  const [packetResult, setPacketResult] = useState(null);
  const [packetMarkers, setPacketMarkers] = useState({});
  const [packetFailureLinkId, setPacketFailureLinkId] = useState("");
  const [demoTopologies, setDemoTopologies] = useState([]);
  const [selectedDemoId, setSelectedDemoId] = useState("");
  const canvasPanelRef = useRef(null);
  const packetAnimationFramesRef = useRef(new Map());
  const packetAnimationPausedRef = useRef(false);
  const packetAnimationResumeRef = useRef(new Map());
  const seenPacketEventsRef = useRef(new Set());
  const packetSequenceRef = useRef(0);

  const loadTopology = useCallback(async () => {
    const data = await requestJson("/api/topology");
    setTopology(data);
    setHistory(data.history || { can_undo: false, can_redo: false });
    setNodes(mapNodes(data.devices || []));
    setEdges(mapEdges(data.links || []));
    if (isAdmin) {
      const saved = await requestJson("/api/topology/snapshots");
      setSnapshots(saved.snapshots || []);
    }
    return data;
  }, [isAdmin]);

  const loadDemoTopology = async () => {
    if (!selectedDemoId) return;
    setBusy(true);
    setError("");
    try {
      const data = await requestJson(`/api/topology/demos/${selectedDemoId}/load`, {
        method: "POST",
        headers: headers(csrfToken),
      });
      await loadTopology();
      setNotice(
        data.readiness?.ready
          ? `Loaded ${data.demo.name}. All endpoint routes are ready.`
          : `Loaded ${data.demo.name}. Readiness issues: ${(data.readiness?.issues || []).join(" ")}`,
      );
    } catch (loadError) {
      setError(loadError.message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    loadTopology().catch((loadError) => setError(loadError.message));
  }, [loadTopology]);

  useEffect(() => {
    if (!isAdmin) return;
    requestJson("/api/topology/demos")
      .then((data) => setDemoTopologies(data.demos || []))
      .catch((loadError) => setError(loadError.message));
  }, [isAdmin]);

  const selectedDevice = useMemo(
    () => topology?.devices?.find((device) => device.device_id === selectedDeviceId) || null,
    [topology, selectedDeviceId],
  );
  const selectedLink = useMemo(
    () => topology?.links?.find((link) => String(link.id) === selectedLinkId) || null,
    [topology, selectedLinkId],
  );
  const selectedRoutes = useMemo(
    () => topology?.routing_tables?.find((table) => table.device_id === selectedDeviceId)?.routes || [],
    [topology, selectedDeviceId],
  );

  useEffect(() => {
    const configuration = selectedDevice?.properties?.ip_configuration || {};
    setDeviceForm(selectedDevice ? {
      name: selectedDevice.name,
      ip_address: selectedDevice.ip_address || "",
      subnet_mask: configuration.subnet_mask || "",
      default_gateway: configuration.default_gateway || "",
      vlan_id: selectedDevice.properties?.vlan_id ?? "",
      interfaces: (selectedDevice.properties?.interfaces || [])
        .map((item) => [item.name, item.ip_address || ""].filter(Boolean).join(", "))
        .filter(Boolean)
        .join("\n"),
      static_routes: (selectedDevice.properties?.static_routes || [])
        .map((route) => [
          route.destination_cidr,
          route.next_hop_device_id,
          route.metric ?? 1,
          route.interface_id || "",
        ].join(", "))
        .join("\n"),
    } : EMPTY_DEVICE);
  }, [selectedDevice]);

  useEffect(() => {
    setLinkForm(selectedLink ? {
      bandwidth: selectedLink.bandwidth || "",
      latency_ms: selectedLink.latency_ms ?? "",
      packet_loss: selectedLink.packet_loss ?? "",
    } : { bandwidth: "", latency_ms: "", packet_loss: "" });
  }, [selectedLink]);

  const perform = useCallback(async (action, successMessage) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      await loadTopology();
      setNotice(successMessage);
    } catch (actionError) {
      setError(actionError.message);
    } finally {
      setBusy(false);
    }
  }, [loadTopology]);

  const createDevice = (deviceType, position) => {
    const title = DEVICE_LIBRARY.find(([type]) => type === deviceType)?.[1] || deviceType;
    const deviceId = `${deviceType.toLowerCase().replaceAll("_", "-")}-${Date.now()}`;
    return perform(async () => {
      const result = await requestJson("/api/topology/devices", {
        method: "POST",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify({
          device_id: deviceId,
          name: `${title} ${((topology?.devices?.length || 0) + 1)}`,
          device_type: deviceType,
          position,
          properties: {},
        }),
      });
      setSelectedDeviceId(result.device.device_id);
      setSelectedLinkId("");
    }, `${title} added to the topology.`);
  };

  const activatePacketTool = () => {
    if (!isAdmin) return;
    setPacketToolState("waiting-source");
    setPacketSourceId("");
    setPacketDestinationId("");
    setPacketResult(null);
    setPacketMarkers({});
    setSelectedLinkId("");
    setNotice("Packet tool selected. Choose the source device.");
  };

  const cancelPacketSelection = () => {
    setPacketToolState("idle");
    setPacketSourceId("");
    setPacketDestinationId("");
    setPacketMarkers({});
    setPacketResult(null);
  };

  const controlPacketFromTopology = async (action) => {
    if (!packetRunId) return;
    setError("");
    try {
      await requestJson(`/api/simulation/runs/${packetRunId}/${action}`, {
        method: "POST",
        headers: headers(csrfToken),
      });
    } catch (controlError) {
      setError(controlError.message);
    }
  };

  const setPacketTestLinkLoss = async (loss) => {
    if (!packetFailureLinkId) {
      setError("Select a link for the packet-loss test.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await requestJson(`/api/topology/links/${packetFailureLinkId}`, {
        method: "PATCH",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify({
          packet_loss: loss,
          administrative_state: "UP",
          status: loss === 100 ? "DEGRADED" : "HEALTHY",
        }),
      });
      await loadTopology();
      setNotice(loss === 100
        ? "Packet-loss failure enabled on the selected link. Run one packet to see FAILED."
        : "Packet-loss failure restored. The selected link is operational.");
    } catch (lossError) {
      setError(lossError.message);
    } finally {
      setBusy(false);
    }
  };

  const resetPacketSelection = () => {
    setPacketToolState("waiting-source");
    setPacketSourceId("");
    setPacketDestinationId("");
    setPacketMarkers({});
    setPacketResult(null);
  };

  const startPacketFromTopology = async () => {
    if (!packetSourceId || !packetDestinationId || packetSourceId === packetDestinationId) {
      setError("Choose a different source and destination device.");
      return;
    }
    setBusy(true);
    setError("");
    setPacketResult(null);
    setPacketToolState("pending");
    try {
      const data = await requestJson("/api/simulation/packets", {
        method: "POST",
        headers: headers(csrfToken, true),
        body: JSON.stringify({
          source_device_id: packetSourceId,
          destination_device_id: packetDestinationId,
          protocol: packetProtocol,
          packet_size: Number(packetSize),
          count: Number(packetCount),
          ttl: 64,
          execution_mode: "live",
          speed: 1,
        }),
      });
      setPacketRunId(data.simulation_id);
      setPacketToolState("running");
      const sourceDevice = topology?.devices?.find((device) => device.device_id === packetSourceId);
      if (sourceDevice) {
        const index = (topology?.devices || []).findIndex((device) => device.device_id === packetSourceId);
        const position = nodePosition(sourceDevice, index);
        const screenPosition = flowRef.current?.flowToScreenPosition
          ? flowRef.current.flowToScreenPosition({ x: position.x + 58, y: position.y + 28 })
          : { x: position.x + 58, y: position.y + 28 };
        const canvasRect = canvasPanelRef.current?.getBoundingClientRect();
        const markers = Object.fromEntries(
          (data.packets || []).map((packet) => [
            packet.packet_id,
            {
              x: canvasRect ? screenPosition.x - canvasRect.left : screenPosition.x,
              y: canvasRect ? screenPosition.y - canvasRect.top : screenPosition.y,
              toDeviceId: packetSourceId,
            },
          ]),
        );
        setPacketMarkers(markers);
      }
      setNotice(`Packet simulation ${data.simulation_id} started.`);
    } catch (startError) {
      setPacketToolState("failed");
      setError(startError.message);
    } finally {
      setBusy(false);
    }
  };

  const onNodesChange = useCallback((changes) => {
    setNodes((current) => changes.applyTo(current));
  }, []);

  useEffect(() => {
    if (!packetRunId || !realtimeSocket) return undefined;

    const positionForDevice = (deviceId) => {
      const device = topology?.devices?.find((item) => item.device_id === deviceId);
      if (!device) return null;
      const flowNode = flowRef.current?.getNodes?.().find((node) => node.id === deviceId);
      const position = flowNode?.positionAbsolute || flowNode?.position || nodePosition(device, 0);
      if (flowRef.current?.flowToScreenPosition) {
        const screenPosition = flowRef.current.flowToScreenPosition({
          x: position.x + 58,
          y: position.y + 28,
        });
        const canvasRect = canvasPanelRef.current?.getBoundingClientRect();
        if (canvasRect) {
          return {
            x: screenPosition.x - canvasRect.left,
            y: screenPosition.y - canvasRect.top,
          };
        }
        return screenPosition;
      }
      return { x: position.x + 58, y: position.y + 28 };
    };

    const setPacketPosition = (packetId, position, toDeviceId) => {
      setPacketMarkers((current) => ({
        ...current,
        [packetId]: { ...position, toDeviceId },
      }));
    };

    const positionAlongLink = (edgeId, progress) => {
      if (!edgeId || !canvasPanelRef.current) return null;
      const escapedId = window.CSS?.escape ? window.CSS.escape(String(edgeId)) : String(edgeId).replace(/["\\]/g, "\\$&");
      const edge = canvasPanelRef.current.querySelector(`[data-id="${escapedId}"]`);
      const path = edge?.querySelector("path.react-flow__edge-path")
        || edge?.querySelector("path")
        || canvasPanelRef.current.querySelector(`[data-id="${escapedId}"] path`);
      if (!path || typeof path.getTotalLength !== "function") return null;
      const length = path.getTotalLength();
      if (!length) return null;
      const point = path.getPointAtLength(length * progress);
      const matrix = path.getScreenCTM?.();
      if (matrix && typeof DOMPoint !== "undefined") {
        const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
        const canvasRect = canvasPanelRef.current.getBoundingClientRect();
        return { x: screen.x - canvasRect.left, y: screen.y - canvasRect.top };
      }
      return null;
    };

    const animatePacket = (packetId, from, to, durationMs, toDeviceId, edgeId) => {
      const existingFrame = packetAnimationFramesRef.current.get(packetId);
      if (existingFrame) window.cancelAnimationFrame(existingFrame);
      const record = {
        from,
        to,
        elapsed: 0,
        duration: Math.max(180, durationMs || 650),
        lastTimestamp: null,
      };
      packetAnimationResumeRef.current.set(packetId, record);

      const step = (timestamp) => {
        if (!packetAnimationResumeRef.current.has(packetId)) return;
        const active = packetAnimationResumeRef.current.get(packetId);
        if (active.lastTimestamp === null) active.lastTimestamp = timestamp;
        if (!packetAnimationPausedRef.current) {
          active.elapsed += timestamp - active.lastTimestamp;
          active.lastTimestamp = timestamp;
          const progress = Math.min(1, active.elapsed / active.duration);
          const eased = 1 - Math.pow(1 - progress, 3);
          const linkPosition = positionAlongLink(edgeId, eased);
          setPacketPosition(
            packetId,
            linkPosition || {
              x: active.from.x + (active.to.x - active.from.x) * eased,
              y: active.from.y + (active.to.y - active.from.y) * eased,
            },
            toDeviceId,
          );
          if (progress < 1) {
            const frame = window.requestAnimationFrame(step);
            packetAnimationFramesRef.current.set(packetId, frame);
            return;
          }
          setPacketPosition(packetId, active.to, toDeviceId);
          packetAnimationResumeRef.current.delete(packetId);
          packetAnimationFramesRef.current.delete(packetId);
          return;
        }
        active.lastTimestamp = timestamp;
        const frame = window.requestAnimationFrame(step);
        packetAnimationFramesRef.current.set(packetId, frame);
      };
      const frame = window.requestAnimationFrame(step);
      packetAnimationFramesRef.current.set(packetId, frame);
    };

    const ingestEvent = (event) => {
      if (event.simulation_id !== packetRunId) return;
      const eventKey = `${event.packet_id || "run"}:${event.sequence || event.event_id || event.timestamp}`;
      if (seenPacketEventsRef.current.has(eventKey)) return;
      seenPacketEventsRef.current.add(eventKey);
      if (typeof event.sequence === "number") {
        packetSequenceRef.current = Math.max(packetSequenceRef.current, event.sequence);
      }

      const packetId = event.packet_id || "default";
      const position = positionForDevice(event.device_id);
      if (position && event.event_type === "PACKET_CREATED") {
        setPacketPosition(packetId, position, event.device_id);
      } else if (position && event.event_type === "HOP_ARRIVED") {
        setPacketPosition(packetId, position, event.device_id);
      } else if (position && ["PACKET_DROPPED", "PACKET_FAILED", "PACKET_CANCELLED", "PACKET_DELIVERED"].includes(event.event_type)) {
        setPacketPosition(packetId, position, event.device_id);
      }

      if (event.link_id) {
        setEdges((current) => current.map((edge) => (
          String(edge.id) === String(event.link_id)
            ? {
                ...edge,
                className: `${edge.className || ""} topology-edge-packet-active`,
                style: { ...edge.style, stroke: "#2563eb", strokeWidth: 5 },
              }
            : edge
        )));
      }

      if (event.event_type === "LINK_TRANSMISSION_STARTED") {
        const from = positionForDevice(event.details?.from_device_id);
        const to = positionForDevice(event.details?.to_device_id);
        if (from) setPacketPosition(packetId, from, event.details?.from_device_id);
        if (from && to) {
          animatePacket(
            packetId,
            from,
            to,
            event.details?.playback_delay_ms || 650,
            event.details?.to_device_id,
            event.link_id,
          );
        }
      }

      setNodes((current) => current.map((node) => {
        const base = node.className
          ?.replace(/\s?topology-node-packet-active/g, "")
          ?.replace(/\s?topology-node-packet-source/g, "")
          ?.replace(/\s?topology-node-packet-destination/g, "");
        const active = node.id === event.device_id ? " topology-node-packet-active" : "";
        const source = node.id === packetSourceId ? " topology-node-packet-source" : "";
        const destination = node.id === packetDestinationId ? " topology-node-packet-destination" : "";
        return { ...node, className: `${base || ""}${active}${source}${destination}` };
      }));

      if (["PACKET_DELIVERED", "PACKET_DROPPED", "PACKET_FAILED", "PACKET_CANCELLED"].includes(event.event_type)) {
        const delivered = event.event_type === "PACKET_DELIVERED";
        setPacketResult({
          status: delivered ? "DELIVERED" : "FAILED",
          eventType: event.event_type,
          message: event.message,
          dropReason: event.details?.drop_reason || null,
        });
        setPacketToolState(delivered ? "delivered" : "failed");
      }
    };

    realtimeSocket.emit("simulation:subscribe", { simulation_id: packetRunId }, () => {});
    realtimeSocket.on("simulation:event", ingestEvent);
    realtimeSocket.on("simulation:status", (status) => {
      if (status.simulation_id !== packetRunId) return;
      if (status.status === "PAUSED") {
        packetAnimationPausedRef.current = true;
        setPacketToolState("paused");
      }
      if (status.status === "RUNNING") {
        packetAnimationPausedRef.current = false;
        setPacketToolState("running");
      }
      if (["COMPLETED", "FAILED", "CANCELLED"].includes(status.status)) {
        packetAnimationPausedRef.current = false;
        packetAnimationFramesRef.current.forEach((frame) => window.cancelAnimationFrame(frame));
        packetAnimationFramesRef.current.clear();
        packetAnimationResumeRef.current.clear();
        setPacketToolState((current) => current === "delivered" ? "delivered" : status.status === "CANCELLED" ? "cancelled" : "failed");
      }
    });

    const synchronizeEvents = () => {
      fetch(
        `/api/simulation/runs/${packetRunId}/events?after_sequence=${packetSequenceRef.current}&limit=250`,
        { credentials: "include" },
      )
        .then((response) => {
          if (!response.ok) throw new Error(`Event replay failed (${response.status}).`);
          return response.json();
        })
        .then((data) => (data.events || []).forEach(ingestEvent))
        .catch((replayError) => setError(replayError.message));
    };
    synchronizeEvents();
    const poll = window.setInterval(synchronizeEvents, 1500);

    return () => {
      window.clearInterval(poll);
      packetAnimationFramesRef.current.forEach((frame) => window.cancelAnimationFrame(frame));
      packetAnimationFramesRef.current.clear();
      packetAnimationResumeRef.current.clear();
      realtimeSocket.emit("simulation:unsubscribe", { simulation_id: packetRunId });
      realtimeSocket.off("simulation:event", ingestEvent);
      realtimeSocket.off("simulation:status");
    };
  }, [packetRunId, realtimeSocket, topology, packetSourceId, packetDestinationId]);

  const onEdgesChange = useCallback((changes) => {
    setEdges((current) => changes.applyTo(current));
  }, []);

  const onConnect = useCallback((connection) => {
    if (!isAdmin || !connection.source || !connection.target) return;
    perform(async () => {
      await requestJson("/api/topology/links", {
        method: "POST",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify({ source: connection.source, target: connection.target }),
      });
    }, "Connection added.");
  }, [csrfToken, isAdmin, perform, topology?.version]);

  const onNodeDragStop = useCallback((_, node) => {
    if (!isAdmin) return;
    const device = topology?.devices?.find((item) => item.device_id === node.id);
    if (!device) return;
    perform(async () => {
      await requestJson(`/api/topology/devices/${device.id}`, {
        method: "PATCH",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify({ position: node.position }),
      });
    }, "Device position saved.");
  }, [csrfToken, isAdmin, perform, topology]);

  const saveDevice = (event) => {
    event.preventDefault();
    if (!selectedDevice) return;
    const staticRoutes = deviceForm.static_routes
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [destination_cidr, next_hop_device_id, metric = "1", interface_id = ""] =
          line.split(",").map((part) => part.trim());
        return {
          destination_cidr,
          next_hop_device_id,
          metric: Number(metric),
          ...(interface_id ? { interface_id } : {}),
        };
      });
    const properties = {
      ...(selectedDevice.properties || {}),
      ip_configuration: {
        subnet_mask: deviceForm.subnet_mask.trim(),
        default_gateway: deviceForm.default_gateway.trim(),
      },
    };
    if (staticRoutes.length) properties.static_routes = staticRoutes;
    else delete properties.static_routes;
    const existingInterfaces = new Map(
      (selectedDevice.properties?.interfaces || [])
        .map((item) => [item.name?.toLowerCase(), item]),
    );
    const interfaces = deviceForm.interfaces
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => {
        const [name, ip_address = ""] = line.split(",").map((part) => part.trim());
        const item = { ...(existingInterfaces.get(name.toLowerCase()) || {}), name };
        if (ip_address) item.ip_address = ip_address;
        else delete item.ip_address;
        return item;
      });
    properties.interfaces = interfaces;
    if (deviceForm.vlan_id === "") delete properties.vlan_id;
    else properties.vlan_id = Number(deviceForm.vlan_id);
    perform(async () => {
      await requestJson(`/api/topology/devices/${selectedDevice.id}`, {
        method: "PATCH",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify({
          name: deviceForm.name.trim(),
          ip_address: deviceForm.ip_address.trim() || null,
          properties,
        }),
      });
    }, "Device configuration saved.");
  };

  const saveLink = (event) => {
    event.preventDefault();
    if (!selectedLink) return;
    perform(async () => {
      await requestJson(`/api/topology/links/${selectedLink.id}`, {
        method: "PATCH",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify({
          bandwidth: linkForm.bandwidth.trim() || null,
          latency_ms: linkForm.latency_ms === "" ? null : Number(linkForm.latency_ms),
          packet_loss: linkForm.packet_loss === "" ? null : Number(linkForm.packet_loss),
        }),
      });
    }, "Connection properties saved.");
  };

  const importTopology = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setError("");
    setNotice("");
    setWarnings([]);
    try {
      const payload = JSON.parse(await file.text());
      const result = await requestJson("/api/topology/import", {
        method: "POST",
        headers: headers(csrfToken, true, topology?.version),
        body: JSON.stringify(payload),
      });
      setWarnings(result.warnings || []);
      setSelectedDeviceId("");
      setSelectedLinkId("");
      await loadTopology();
      setNotice(`Loaded ${result.topology.device_count} devices and ${result.topology.link_count} links. Imported health remains unobserved.`);
    } catch (importError) {
      setError(importError instanceof SyntaxError ? "Topology file is not valid JSON." : importError.message);
    } finally {
      setBusy(false);
      event.target.value = "";
    }
  };

  const saveSnapshot = () => {
    const name = window.prompt("Name this topology snapshot:");
    if (!name?.trim()) return;
    perform(async () => {
      const result = await requestJson("/api/topology/snapshots", {
        method: "POST",
        headers: headers(csrfToken, true),
        body: JSON.stringify({ name: name.trim() }),
      });
      setSelectedSnapshotId(String(result.snapshot.id));
    }, "Topology snapshot saved.");
  };

  const restoreSnapshot = () => {
    if (!selectedSnapshotId) return;
    const snapshot = snapshots.find((item) => String(item.id) === selectedSnapshotId);
    if (!snapshot || !window.confirm(`Load snapshot "${snapshot.name}" and replace the current topology?`)) return;
    perform(async () => {
      await requestJson(`/api/topology/snapshots/${snapshot.id}/load`, {
        method: "POST",
        headers: headers(csrfToken, false, topology?.version),
      });
      setSelectedDeviceId("");
      setSelectedLinkId("");
    }, "Topology snapshot loaded.");
  };

  const resetTopology = () => {
    if (!window.confirm("Remove all devices and links from this network?")) return;
    perform(async () => {
      await requestJson("/api/topology/reset", {
        method: "POST",
        headers: headers(csrfToken, false, topology?.version),
      });
      setSelectedDeviceId("");
      setSelectedLinkId("");
    }, "Topology cleared.");
  };

  const moveHistory = (direction) => {
    perform(async () => {
      await requestJson(`/api/topology/${direction}`, {
        method: "POST",
        headers: headers(csrfToken, false, topology?.version),
      });
      setSelectedDeviceId("");
      setSelectedLinkId("");
    }, direction === "undo" ? "Topology change undone." : "Topology change redone.");
  };

  const onDrop = (event) => {
    event.preventDefault();
    if (!isAdmin) return;
    if (event.dataTransfer.getData("application/friday-packet") === "ICMP") {
      activatePacketTool();
      return;
    }
    const deviceType = event.dataTransfer.getData("application/friday-device");
    if (!DEVICE_LIBRARY.some(([type]) => type === deviceType)) return;
    const position = flowRef.current?.screenToFlowPosition({ x: event.clientX, y: event.clientY });
    if (position) createDevice(deviceType, position);
  };

  return (
    <section className="topology-workspace">
      <header className="topology-toolbar">
        <div>
          <p className="dashboard-kicker">NETWORK DESIGN</p>
          <h2>Network Topology</h2>
          <p className="topology-simulation-help">
            Build and edit the persisted FRIDAY network graph. Imported component health is unknown until observed.
          </p>
        </div>
        {isAdmin && (
          <div className="topology-toolbar-actions">
            <button
              type="button"
              draggable
              className={`topology-packet-tool${packetToolState !== "idle" ? " selected" : ""}`}
              title="Create Packet"
              aria-label="Create Packet"
              aria-pressed={packetToolState !== "idle"}
              onDragStart={(event) => {
                event.dataTransfer.setData("application/friday-packet", "ICMP");
                event.dataTransfer.effectAllowed="copy";
                activatePacketTool();
              }}
              onClick={activatePacketTool}
            >
              <span className="topology-packet-tool-icon"><PacketEnvelopeIcon size={22} /></span>
              Create Packet
            </button>
            <button
              type="button"
              onClick={() => moveHistory("undo")}
              disabled={busy || !history.can_undo}
              aria-label="Undo topology change"
            >
              Undo
            </button>
            <button
              type="button"
              onClick={() => moveHistory("redo")}
              disabled={busy || !history.can_redo}
              aria-label="Redo topology change"
            >
              Redo
            </button>
            <label className="topology-button" htmlFor="topology-json-import">Import topology JSON</label>
            <input
              ref={fileRef}
              id="topology-json-import"
              className="visually-hidden"
              type="file"
              accept=".json,application/json"
              onChange={importTopology}
              disabled={busy}
            />
            <button type="button" onClick={saveSnapshot} disabled={busy}>Save snapshot</button>
            <label className="topology-snapshot-picker">
              <span className="visually-hidden">Saved topology snapshot</span>
              <select
                value={selectedSnapshotId}
                onChange={(event) => setSelectedSnapshotId(event.target.value)}
                disabled={busy || snapshots.length === 0}
                aria-label="Saved topology snapshot"
              >
                <option value="">Choose snapshot</option>
                {snapshots.map((snapshot) => (
                  <option key={snapshot.id} value={snapshot.id}>
                    {snapshot.name}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" onClick={restoreSnapshot} disabled={busy || !selectedSnapshotId}>
              Load snapshot
            </button>
            {topology?.devices?.length > 0 && (
              <button type="button" className="danger-button" onClick={resetTopology} disabled={busy}>
                Clear network
              </button>
            )}
          </div>
        )}
      </header>

      {error && <div className="topology-message topology-error" role="alert">{error}</div>}
      {notice && <div className="topology-message" role="status">{notice}</div>}
      {warnings.length > 0 && (
        <div className="topology-message topology-import-warnings" role="status">
          <strong>Import notes</strong>
          <ul>{warnings.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}</ul>
        </div>
      )}

      <div className="topology-layout">
        <aside className="topology-library" aria-label="Device library">
          <h3>Device library</h3>
          <p className="topology-help">Drag a device onto the canvas.</p>
          <div className="topology-library-grid">
            {DEVICE_LIBRARY.map(([type, label]) => (
              <button
                type="button"
                key={type}
                draggable={isAdmin}
                disabled={!isAdmin || busy}
                onDragStart={(event) => {
                  event.dataTransfer.setData("application/friday-device", type);
                  event.dataTransfer.effectAllowed = "copy";
                }}
                onClick={() => createDevice(type, {
                  x: 90 + ((topology?.devices?.length || 0) % 4) * 190,
                  y: 80 + Math.floor((topology?.devices?.length || 0) / 4) * 140,
                })}
              >
                <span aria-hidden="true">{label.slice(0, 2).toUpperCase()}</span>
                <span>{label}</span>
              </button>
            ))}
          </div>
          {!isAdmin && <p className="topology-help">Editing requires administrator access.</p>}
        </aside>

        <article ref={canvasPanelRef} className="topology-canvas-panel" aria-label="Interactive network topology">
          {topology === null ? (
            <div className="topology-loading" role="status">Loading topology…</div>
          ) : (
            <ReactFlow
              nodes={nodes}
              edges={edges}
              forceColorMode="light"
              onInit={(instance) => { flowRef.current = instance; }}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onConnect={onConnect}
              onNodeClick={(_, node) => {
                if (packetToolState === "waiting-source") {
                  setPacketSourceId(node.id);
                  setPacketToolState("source-selected");
                  setPacketDestinationId("");
                  setNotice(`${topology?.devices?.find((item) => item.device_id === node.id)?.name || node.id} selected as source. Choose the destination device.`);
                  setSelectedDeviceId(node.id);
                  setSelectedLinkId("");
                  return;
                }
                if (packetToolState === "source-selected" || packetToolState === "waiting-destination") {
                  if (node.id === packetSourceId) {
                    setError("Source and destination must be different devices.");
                    return;
                  }
                  setPacketDestinationId(node.id);
                  setPacketToolState("destination-selected");
                  setNotice(`${topology?.devices?.find((item) => item.device_id === node.id)?.name || node.id} selected as destination. Start the packet.`);
                  setSelectedDeviceId(node.id);
                  setSelectedLinkId("");
                  return;
                }
                setSelectedDeviceId(node.id);
                setSelectedLinkId("");
              }}
              onEdgeClick={(_, edge) => {
                setSelectedLinkId(edge.id);
                setSelectedDeviceId("");
              }}
              onNodeDragStop={onNodeDragStop}
              onDrop={onDrop}
              onDragOver={(event) => {
                event.preventDefault();
                event.dataTransfer.dropEffect = "copy";
              }}
              nodesDraggable={isAdmin}
              nodesConnectable={isAdmin}
              elementsSelectable
              deleteKeyCode={null}
              minZoom={0.3}
              maxZoom={1.5}
              fitView
              fitViewOptions={{ padding: 0.2, maxZoom: 1.2 }}
            >
              <Background gap={24} size={1} />
              <Controls showInteractive={false} />
              <MiniMap pannable zoomable />
            </ReactFlow>
          )}
          {Object.entries(packetMarkers).map(([packetId, marker]) => (
            <div
              key={packetId}
              className={`topology-packet-marker topology-packet-marker-${packetToolState}`}
              style={{ left: marker.x, top: marker.y }}
              aria-label={`Packet ${packetId.slice(0, 8)} at ${marker.toDeviceId || "network hop"}`}
            >
              <span className="topology-packet-trail" aria-hidden="true" />
              <PacketEnvelopeIcon size={30} />
            </div>
          ))}
        </article>

        <aside className="topology-control-panel" aria-label="Topology properties">
          {isAdmin && (
            <section className="topology-control-section" aria-label="Demo networks">
              <h3>Demo networks</h3>
              <label htmlFor="topology-demo">Load a functional demonstration</label>
              <select
                id="topology-demo"
                value={selectedDemoId}
                onChange={(event) => setSelectedDemoId(event.target.value)}
                disabled={busy}
              >
                <option value="">Select a demo</option>
                {demoTopologies.map((demo) => (
                  <option key={demo.id} value={demo.id}>{demo.name}</option>
                ))}
              </select>
              {selectedDemoId && (
                <p>{demoTopologies.find((demo) => demo.id === selectedDemoId)?.description}</p>
              )}
              <button type="button" onClick={loadDemoTopology} disabled={busy || !selectedDemoId}>
                Load demo topology
              </button>
            </section>
          )}
          {packetToolState !== "idle" ? (
            <section className="topology-control-section packet-tool-panel" aria-live="polite">
              <h3>Packet tool</h3>
              <div className={`packet-tool-state packet-tool-state-${packetToolState}`}>
                {packetToolState === "waiting-source" && "Waiting for source device"}
                {packetToolState === "source-selected" && "Source selected"}
                {packetToolState === "waiting-destination" && "Waiting for destination device"}
                {packetToolState === "destination-selected" && "Destination selected"}
                {packetToolState === "pending" && "Simulation pending"}
                {packetToolState === "running" && "Simulation running"}
                {packetToolState === "paused" && "Simulation paused"}
                {packetToolState === "delivered" && "Packet delivered"}
                {packetToolState === "failed" && "Packet failed"}
                {packetToolState === "cancelled" && "Packet cancelled"}
              </div>
              <dl className="topology-details">
                <div><dt>Source</dt><dd>{topology?.devices?.find((item) => item.device_id === packetSourceId)?.name || packetSourceId || "Not selected"}</dd></div>
                <div><dt>Destination</dt><dd>{topology?.devices?.find((item) => item.device_id === packetDestinationId)?.name || packetDestinationId || "Not selected"}</dd></div>
                <div><dt>Protocol</dt><dd>{packetProtocol}</dd></div>
              </dl>
              <label htmlFor="topology-packet-size">Packet size (bytes)</label>
              <input id="topology-packet-size" type="number" min="1" max="65535" value={packetSize} onChange={(event) => setPacketSize(event.target.value)} disabled={busy || ["running", "pending"].includes(packetToolState)} />
              <label htmlFor="topology-packet-count">Packet count</label>
              <input id="topology-packet-count" type="number" min="1" max="20" value={packetCount} onChange={(event) => setPacketCount(event.target.value)} disabled={busy || ["running", "pending"].includes(packetToolState)} />
              <label htmlFor="topology-failure-link">Failure test link</label>
              <select
                id="topology-failure-link"
                value={packetFailureLinkId}
                onChange={(event) => setPacketFailureLinkId(event.target.value)}
                disabled={busy}
              >
                <option value="">Select a link</option>
                {(topology?.links || []).map((link) => (
                  <option key={link.id} value={link.id}>
                    {link.source} → {link.target} · {link.packet_loss ?? 0}% loss
                  </option>
                ))}
              </select>
              <div className="topology-packet-actions">
                <button type="button" className="danger-button" onClick={() => setPacketTestLinkLoss(100)} disabled={busy || !packetFailureLinkId}>
                  Test 100% packet loss
                </button>
                <button type="button" onClick={() => setPacketTestLinkLoss(0)} disabled={busy || !packetFailureLinkId}>
                  Restore packet loss
                </button>
              </div>
              {packetResult && (
                <div className={`packet-tool-result packet-tool-result-${packetResult.status.toLowerCase()}`}>
                  <strong>{packetResult.status}</strong>
                  <span>{packetResult.message}</span>
                  {packetResult.dropReason && <small>Reason: {packetResult.dropReason}</small>}
                </div>
              )}
              <div className="topology-packet-actions">
                {packetToolState === "destination-selected" && (
                  <button type="button" onClick={startPacketFromTopology} disabled={busy}>Start packet</button>
                )}
                {packetToolState === "running" && (
                  <>
                    <button type="button" onClick={() => controlPacketFromTopology("pause")} disabled={busy}>Pause</button>
                    <button type="button" onClick={() => controlPacketFromTopology("stop")} disabled={busy}>Stop</button>
                  </>
                )}
                {packetToolState === "paused" && (
                  <>
                    <button type="button" onClick={() => controlPacketFromTopology("resume")} disabled={busy}>Resume</button>
                    <button type="button" onClick={() => controlPacketFromTopology("step")} disabled={busy}>Step</button>
                    <button type="button" onClick={() => controlPacketFromTopology("stop")} disabled={busy}>Stop</button>
                  </>
                )}
                {packetToolState === "source-selected" && (
                  <button type="button" className="danger-button" onClick={() => setPacketToolState("waiting-destination")} disabled={busy}>
                    Choose destination
                  </button>
                )}
                {["delivered", "failed", "cancelled"].includes(packetToolState) && (
                  <button type="button" onClick={resetPacketSelection} disabled={busy}>Create another packet</button>
                )}
                <button type="button" className="danger-button" onClick={cancelPacketSelection} disabled={busy && ["running", "pending"].includes(packetToolState)}>Cancel</button>
              </div>
            </section>
          ) : selectedDevice ? (
            <section className="topology-control-section">
              <h3>Device properties</h3>
              <p className="topology-detail-meta">{selectedDevice.device_type.replaceAll("_", " ")} · {selectedDevice.status}</p>
              <form className="topology-form" onSubmit={saveDevice}>
                <label htmlFor="device-name">Name</label>
                <input id="device-name" value={deviceForm.name} onChange={(event) => setDeviceForm({ ...deviceForm, name: event.target.value })} disabled={!isAdmin || busy} maxLength={120} required />
                <label htmlFor="device-ip">IP address</label>
                <input id="device-ip" value={deviceForm.ip_address} onChange={(event) => setDeviceForm({ ...deviceForm, ip_address: event.target.value })} disabled={!isAdmin || busy} placeholder="192.0.2.10/24" />
                <label htmlFor="device-subnet">Subnet mask / prefix</label>
                <input id="device-subnet" value={deviceForm.subnet_mask} onChange={(event) => setDeviceForm({ ...deviceForm, subnet_mask: event.target.value })} disabled={!isAdmin || busy} placeholder="255.255.255.0 or /24" />
                <label htmlFor="device-gateway">Default gateway</label>
                <input id="device-gateway" value={deviceForm.default_gateway} onChange={(event) => setDeviceForm({ ...deviceForm, default_gateway: event.target.value })} disabled={!isAdmin || busy} placeholder="192.0.2.1" />
                <label htmlFor="device-vlan">VLAN ID</label>
                <input id="device-vlan" type="number" min="1" max="4094" value={deviceForm.vlan_id} onChange={(event) => setDeviceForm({ ...deviceForm, vlan_id: event.target.value })} disabled={!isAdmin || busy} placeholder="Optional" />
                <label htmlFor="device-interfaces">Interfaces</label>
                <textarea id="device-interfaces" value={deviceForm.interfaces} onChange={(event) => setDeviceForm({ ...deviceForm, interfaces: event.target.value })} disabled={!isAdmin || busy} placeholder={"eth0, 192.0.2.10/24\neth1"} rows={2} />
                <small className="topology-help">One per line: interface name, optional IP address/prefix.</small>
                <label htmlFor="device-static-routes">Static routes</label>
                <textarea
                  id="device-static-routes"
                  value={deviceForm.static_routes}
                  onChange={(event) => setDeviceForm({ ...deviceForm, static_routes: event.target.value })}
                  disabled={!isAdmin || busy}
                  placeholder={"192.0.2.0/24, router-1, 10, eth0\n0.0.0.0/0, router-1, 100"}
                  rows={3}
                />
                <small className="topology-help">One per line: destination CIDR, next-hop device ID, metric, optional interface ID.</small>
                {isAdmin && <button type="submit" disabled={busy}>Save device</button>}
              </form>
              <div className="topology-routing-table">
                <h4>Routing table</h4>
                {selectedRoutes.length ? (
                  <ul>
                    {selectedRoutes.map((route) => (
                      <li key={`${route.type}-${route.destination_cidr}-${route.next_hop_device_id || "local"}`}>
                        <strong>{route.destination_cidr}</strong>
                        <span>{route.type} · via {route.next_hop_device_id || route.next_hop_ip || "direct"} · metric {route.metric}</span>
                      </li>
                    ))}
                  </ul>
                ) : <p className="topology-help">No configured routes for this device.</p>}
              </div>
              {isAdmin && (
                <button
                  type="button"
                  className="danger-button"
                  disabled={busy}
                  onClick={() => {
                    if (!window.confirm(`Remove ${selectedDevice.name} and its connections?`)) return;
                    perform(async () => {
                      await requestJson(`/api/topology/devices/${selectedDevice.id}`, {
                        method: "DELETE",
                        headers: headers(csrfToken, false, topology?.version),
                      });
                      setSelectedDeviceId("");
                    }, "Device removed.");
                  }}
                >
                  Remove device
                </button>
              )}
            </section>
          ) : selectedLink ? (
            <section className="topology-control-section">
              <h3>Connection properties</h3>
              <p className="topology-detail-meta">{selectedLink.source} ↔ {selectedLink.target} · {selectedLink.status}</p>
              <form className="topology-form" onSubmit={saveLink}>
                <label htmlFor="link-bandwidth">Bandwidth</label>
                <input id="link-bandwidth" value={linkForm.bandwidth} onChange={(event) => setLinkForm({ ...linkForm, bandwidth: event.target.value })} disabled={!isAdmin || busy} placeholder="1 Gbps" />
                <label htmlFor="link-latency">Latency (ms)</label>
                <input id="link-latency" type="number" min="0" step="any" value={linkForm.latency_ms} onChange={(event) => setLinkForm({ ...linkForm, latency_ms: event.target.value })} disabled={!isAdmin || busy} />
                <label htmlFor="link-loss">Packet loss (%)</label>
                <input id="link-loss" type="number" min="0" max="100" step="any" value={linkForm.packet_loss} onChange={(event) => setLinkForm({ ...linkForm, packet_loss: event.target.value })} disabled={!isAdmin || busy} />
                {isAdmin && <button type="submit" disabled={busy}>Save connection</button>}
              </form>
              {isAdmin && (
                <button
                  type="button"
                  className="danger-button"
                  disabled={busy}
                  onClick={() => {
                    perform(async () => {
                      await requestJson(`/api/topology/links/${selectedLink.id}`, {
                        method: "DELETE",
                        headers: headers(csrfToken, false, topology?.version),
                      });
                      setSelectedLinkId("");
                    }, "Connection removed.");
                  }}
                >
                  Remove connection
                </button>
              )}
            </section>
          ) : (
            <section className="topology-control-section">
              <h3>Topology details</h3>
              <p className="topology-help">
                {topology?.devices?.length
                  ? "Select a device or connection to edit its properties. Connect devices by dragging between their handles. Blue handles are the connection points."
                  : "Drag a device from the library onto the canvas to create a network."}
              </p>
              <dl className="topology-details">
                <div><dt>Devices</dt><dd>{topology?.devices?.length ?? "—"}</dd></div>
                <div><dt>Connections</dt><dd>{topology?.links?.length ?? "—"}</dd></div>
                <div><dt>Engine</dt><dd>NetworkX</dd></div>
                <div><dt>Simulation</dt><dd>Not running</dd></div>
              </dl>
            </section>
          )}
        </aside>
      </div>

      <div className="topology-statusbar" role="status">
        <span>{topology?.devices?.length ?? "—"} Devices</span>
        <span>{topology?.links?.length ?? "—"} Connections</span>
        <span>Mode: {topology?.mode || "SIMULATION"}</span>
        <span>Topology: {topology === null ? "UNAVAILABLE" : topology.devices.length ? "CONFIGURED" : "EMPTY"}</span>
        <span className="topology-status-key"><i className="topology-status-dot topology-status-healthy" />Healthy link</span>
        <span className="topology-status-key"><i className="topology-status-dot topology-status-degraded" />Degraded link</span>
        <span className="topology-status-key"><i className="topology-status-dot topology-status-failed" />Failed link</span>
        <span className="topology-status-key"><i className="topology-status-dot topology-status-unobserved" />Unobserved</span>
      </div>
    </section>
  );
}
