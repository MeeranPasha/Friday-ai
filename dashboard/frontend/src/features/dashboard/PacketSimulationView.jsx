import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Background, Controls, MarkerType, ReactFlow } from "@xyflow/react";
import { useAuth } from "../../auth/AuthContext";
import { positionAlongRenderedEdge } from "../topology/renderedLinkGeometry";
import "../../styles/packet-simulation.css";

async function requestJson(url, options = {}) {
  const response = await fetch(url, { credentials: "include", ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

function nodePosition(device, index) {
  const position = device.position || {};
  if (Number.isFinite(position.x) && Number.isFinite(position.y)
    && (position.x !== 0 || position.y !== 0)) return position;
  return { x: 90 + (index % 4) * 190, y: 80 + Math.floor(index / 4) * 140 };
}

function formatTime(value) {
  return value ? new Date(value).toLocaleTimeString() : "—";
}

function PacketMarkerNode({ data }) {
  return (
    <div className={`packet-marker packet-marker-${data.status}`}>
      <span aria-hidden="true" />
      <small>{data.packetLabel}</small>
    </div>
  );
}

const PACKET_NODE_TYPES = { packetMarker: PacketMarkerNode };

function statusLabel(status) {
  if (status === "SUCCESS" || status === "DELIVERED") return "SUCCESS";
  if (["FAILED", "DROPPED", "CANCELLED"].includes(status)) return "FAILED";
  return "IN_PROGRESS";
}

export default function PacketSimulationView({
  topology,
  csrfToken,
  busy,
  loadedTemplate,
  onRefresh,
  onError,
  onNotice,
}) {
  const { realtimeSocket, user } = useAuth();
  const [sourceId, setSourceId] = useState("");
  const [destinationId, setDestinationId] = useState("");
  const [packetCount, setPacketCount] = useState("1");
  const [packetSize, setPacketSize] = useState("64");
  const [ttl, setTtl] = useState("64");
  const [speed, setSpeed] = useState(1);
  const [protocol, setProtocol] = useState("ICMP");
  const [sourcePort, setSourcePort] = useState("49152");
  const [destinationPort, setDestinationPort] = useState("53");
  const [domain, setDomain] = useState("example.local");
  const [dnsRecords, setDnsRecords] = useState("example.local=192.0.2.100");
  const [dhcpPool, setDhcpPool] = useState("192.0.2.0/24");
  const [failureScenario, setFailureScenario] = useState("LINK_FAILURE");
  const [failureLinkId, setFailureLinkId] = useState("");
  const [failureDeviceId, setFailureDeviceId] = useState("");
  const [running, setRunning] = useState(false);
  const [packets, setPackets] = useState([]);
  const [selectedPacketId, setSelectedPacketId] = useState("");
  const [run, setRun] = useState(null);
  const [simulationEvents, setSimulationEvents] = useState([]);
  const [packetPositions, setPacketPositions] = useState({});
  const [packetAnimations, setPacketAnimations] = useState({});
  const [activeDevicesByPacket, setActiveDevicesByPacket] = useState({});
  const [lastRequest, setLastRequest] = useState(null);
  const [flowPrediction, setFlowPrediction] = useState(null);
  const sequenceRef = useRef(0);
  const pendingEventsRef = useRef(new Map());
  const activeSimulationIdRef = useRef(null);
  const refreshedSimulationRef = useRef(null);
  const packetCanvasRef = useRef(null);
  const packetFlowRef = useRef(null);

  const devices = topology?.devices || [];
  const routerDevices = devices.filter((device) => (
    ["ROUTER", "CORE_ROUTER", "EDGE_ROUTER", "WIRELESS_ROUTER", "L3_SWITCH", "CORE_SWITCH"]
      .includes(String(device.device_type || "").toUpperCase())
  ));
  const selectedPacket = packets.find((packet) => packet.packet_id === selectedPacketId) || packets[0];
  const deviceById = useMemo(
    () => Object.fromEntries(devices.map((device) => [device.device_id, device])),
    [devices],
  );
  const devicePositionById = useMemo(() => Object.fromEntries(
    devices.map((device, index) => [device.device_id, nodePosition(device, index)]),
  ), [devices]);
  const markerPosition = useCallback((deviceId) => {
    const position = devicePositionById[deviceId];
    return position ? { x: position.x + 58, y: position.y + 28 } : { x: 0, y: 0 };
  }, [devicePositionById]);
  const routeEdges = useMemo(() => {
    const path = selectedPacket?.selected_route
      || selectedPacket?.forwarding_path
      || [];
    return new Set(path.slice(1).map((deviceId, index) => (
      [path[index], deviceId].sort().join("|")
    )));
  }, [selectedPacket]);

  const nodes = useMemo(() => {
    const topologyNodes = devices.map((device, index) => {
      const activePacket = Object.values(activeDevicesByPacket).includes(device.device_id);
      return {
        id: device.device_id,
        position: nodePosition(device, index),
        data: {
          label: (
            <div className="packet-flow-node">
              <strong>{device.name}</strong>
              <span>{device.device_type.replaceAll("_", " ")}</span>
              <small>{device.status}</small>
            </div>
          ),
        },
        className: `topology-node topology-node-${device.status.toLowerCase()}${activePacket ? " topology-node-packet-active" : ""}${device.device_id === selectedPacket?.source_device_id ? " topology-node-packet-source" : ""}${device.device_id === selectedPacket?.destination_device_id ? " topology-node-packet-destination" : ""}`,
        type: "default",
      };
    });
    const markers = packets.flatMap((packet) => {
      const animation = packetAnimations[packet.packet_id];
      let position = packetPositions[packet.packet_id];
      if (!position) return [];
      return [{
        id: `packet:${packet.packet_id}`,
        type: "packetMarker",
        position,
        data: {
          packetLabel: packet.packet_id.slice(0, 6),
          status: statusLabel(packet.status).toLowerCase(),
        },
        draggable: false,
        selectable: false,
        zIndex: 1000,
      }];
    });
    return [...topologyNodes, ...markers];
  }, [devices, packets, packetAnimations, packetPositions, activeDevicesByPacket, markerPosition, selectedPacket]);
  const edges = useMemo(() => (topology?.links || []).map((link) => {
    const inRoute = routeEdges.has([link.source, link.target].sort().join("|"));
    return {
      id: String(link.id),
      source: link.source,
      target: link.target,
      markerEnd: { type: MarkerType.ArrowClosed },
      label: `${link.latency_ms ?? 0} ms`,
      style: {
        stroke: inRoute ? "#2563eb" : "#cbd5e1",
        strokeWidth: inRoute ? 3 : 1.5,
      },
      animated: false,
    };
  }), [topology?.links, routeEdges]);

  const loadHistory = useCallback(async () => {
    const data = await requestJson("/api/simulation/packets?limit=25");
    setPackets(data.packets || []);
    setSelectedPacketId(data.packets?.[0]?.packet_id || "");
  }, []);

  const acceptRunStatus = useCallback((nextRun) => {
    setRun(nextRun);
    if (["COMPLETED", "FAILED", "CANCELLED"].includes(nextRun.status)
      && refreshedSimulationRef.current !== nextRun.simulation_id) {
      refreshedSimulationRef.current = nextRun.simulation_id;
      if (typeof window !== "undefined" && user?.username) {
        window.sessionStorage.removeItem(`friday.activeSimulation:${user.username}`);
      }
      onNotice(`Simulation ${nextRun.status.toLowerCase()}.`);
      onRefresh();
    }
  }, [onNotice, onRefresh, user?.username]);

  const applyEvent = useCallback((event) => {
    setSimulationEvents((current) => [...current, event]);
    setPackets((current) => current.map((packet) => {
      if (packet.packet_id !== event.packet_id) return packet;
      const details = event.details || {};
      const nextStatus = event.status;
      const route = event.event_type === "ROUTE_LOOKUP"
        ? details.selected_route || []
        : packet.selected_route || packet.forwarding_path || [];
      const hopList = event.event_type === "HOP_ARRIVED" && event.device_id
        ? [...new Set([...(packet.completed_hops || []), event.device_id])]
        : packet.completed_hops || [];
      return {
        ...packet,
        status: nextStatus,
        selected_route: route,
        forwarding_path: route.length ? route : packet.forwarding_path,
        completed_hops: hopList,
        current_hop: details.hop_number ?? packet.current_hop,
        next_hop: details.next_hop ?? details.to_device_id ?? packet.next_hop ?? null,
        current_interface: details.interface_id ?? packet.current_interface,
        latency_ms: event.event_type === "LINK_TRAVERSED"
          ? Number(packet.latency_ms || 0) + Number(details.latency_ms || 0)
          : packet.latency_ms,
        drop_reason: details.drop_reason || packet.drop_reason,
        completed_at: ["DELIVERED", "FAILED", "DROPPED", "CANCELLED"].includes(nextStatus)
          ? event.timestamp || event.occurred_at
          : packet.completed_at,
        events: [...(packet.events || []), event],
      };
    }));

    if (event.event_type === "PACKET_CREATED" && event.device_id) {
      setPacketPositions((current) => ({
        ...current,
        [event.packet_id]: markerPosition(event.device_id),
      }));
    } else if (event.event_type === "HOP_ARRIVED" && event.device_id) {
      setPacketPositions((current) => ({
        ...current,
        [event.packet_id]: markerPosition(event.device_id),
      }));
      setActiveDevicesByPacket((current) => ({
        ...current,
        [event.packet_id]: event.device_id,
      }));
      setPacketAnimations((current) => {
        if (!current[event.packet_id]) return current;
        const next = { ...current };
        delete next[event.packet_id];
        return next;
      });
    } else if (event.event_type === "LINK_TRANSMISSION_STARTED") {
      const details = event.details || {};
      setPacketPositions((current) => ({
        ...current,
        [event.packet_id]: markerPosition(details.from_device_id),
      }));
      setPacketAnimations((current) => ({
        ...current,
        [event.packet_id]: {
          fromDeviceId: details.from_device_id,
          toDeviceId: details.to_device_id,
          linkId: event.link_id,
          progress: 0,
          durationMs: Number(details.playback_delay_ms) || 500,
        },
      }));
    } else if (event.event_type === "LINK_TRAVERSED") {
      setPacketPositions((current) => ({
        ...current,
        [event.packet_id]: markerPosition(event.details?.next_hop),
      }));
      setPacketAnimations((current) => {
        if (!current[event.packet_id]) return current;
        const next = { ...current };
        delete next[event.packet_id];
        return next;
      });
    } else if (["PACKET_DELIVERED", "PACKET_FAILED", "PACKET_DROPPED", "PACKET_CANCELLED"].includes(event.event_type)) {
      const finalDevice = event.event_type === "PACKET_DELIVERED"
        ? event.device_id
        : event.details?.next_hop || event.device_id;
      if (finalDevice) {
        setPacketPositions((current) => ({
          ...current,
          [event.packet_id]: markerPosition(finalDevice),
        }));
      }
      setPacketAnimations((current) => {
        if (!current[event.packet_id]) return current;
        const next = { ...current };
        delete next[event.packet_id];
        return next;
      });
    }
  }, [markerPosition]);

  const ingestEvent = useCallback((event) => {
    if (!event || event.simulation_id !== activeSimulationIdRef.current) return;
    const sequence = Number(event.sequence);
    if (!Number.isInteger(sequence) || sequence <= sequenceRef.current) return;
    pendingEventsRef.current.set(sequence, event);
    let nextSequence = sequenceRef.current + 1;
    while (pendingEventsRef.current.has(nextSequence)) {
      const nextEvent = pendingEventsRef.current.get(nextSequence);
      pendingEventsRef.current.delete(nextSequence);
      sequenceRef.current = nextSequence;
      applyEvent(nextEvent);
      nextSequence += 1;
    }
  }, [applyEvent]);

  useEffect(() => {
    let active = true;
    requestJson("/api/simulation/packets?limit=25")
      .then((data) => {
        if (!active) return;
        const history = data.packets || [];
        setPackets((current) => {
          const merged = new Map(history.map((packet) => [packet.packet_id, packet]));
          current.forEach((packet) => merged.set(packet.packet_id, packet));
          return [...merged.values()].slice(0, 100);
        });
        setSelectedPacketId((current) => current || history[0]?.packet_id || "");
      })
      .catch((error) => onError(error.message));
    return () => {
      active = false;
    };
  }, [onError]);

  useEffect(() => {
    if (typeof window === "undefined" || !user?.username) return;
    const storedId = window.sessionStorage.getItem(`friday.activeSimulation:${user.username}`);
    if (storedId) {
      activeSimulationIdRef.current = storedId;
      setRun({ simulation_id: storedId, status: "QUEUED" });
    }
  }, [user?.username]);

  useEffect(() => {
    const simulationId = run?.simulation_id;
    if (!simulationId) return undefined;
    let active = true;
    let loading = false;

    async function synchronize() {
      if (!active || loading) return;
      loading = true;
      try {
        const snapshot = await requestJson(`/api/simulation/runs/${simulationId}`);
        if (!active) return;
        acceptRunStatus(snapshot.run);
        setPackets((current) => snapshot.packets.map((packet) => {
          const local = current.find((item) => item.packet_id === packet.packet_id);
          return local?.events?.length
            ? { ...packet, ...local, events: local.events }
            : { ...packet, events: [] };
        }));
        let more = true;
        while (active && more) {
          const replay = await requestJson(
            `/api/simulation/runs/${simulationId}/events?after_sequence=${sequenceRef.current}&limit=250`,
          );
          replay.events.forEach(ingestEvent);
          more = replay.has_more;
          if (!replay.events.length) break;
        }
      } catch (error) {
        if (active && error.message !== "Simulation not found or not authorized.") {
          onError(error.message);
        } else if (active) {
          window.sessionStorage.removeItem(`friday.activeSimulation:${user?.username}`);
          setRun(null);
        }
      } finally {
        loading = false;
      }
    }

    const socket = realtimeSocket;
    const onSimulationEvent = (event) => ingestEvent(event);
    const onSimulationStatus = (nextRun) => {
      if (nextRun?.simulation_id === simulationId) acceptRunStatus(nextRun);
    };
    const subscribe = () => {
      socket.emit("simulation:subscribe", { simulation_id: simulationId }, (ack) => {
        if (!ack?.ok) {
          onError(ack?.error || "Could not subscribe to this simulation.");
          return;
        }
        synchronize();
      });
    };
    if (socket) {
      socket.on("simulation:event", onSimulationEvent);
      socket.on("simulation:status", onSimulationStatus);
      if (socket.connected) subscribe();
      else socket.on("connect", subscribe);
    }
    synchronize();
    const poll = window.setInterval(synchronize, 1500);
    return () => {
      active = false;
      window.clearInterval(poll);
      if (socket) {
        socket.off("simulation:event", onSimulationEvent);
        socket.off("simulation:status", onSimulationStatus);
        socket.off("connect", subscribe);
        if (socket.connected) {
          socket.emit("simulation:unsubscribe", { simulation_id: simulationId });
        }
      }
    };
  }, [run?.simulation_id, realtimeSocket, acceptRunStatus, ingestEvent, onError, user?.username]);

  useEffect(() => {
    if (!["RUNNING", "STEPPING"].includes(run?.status)) return undefined;
    let animationFrame;
    let previousFrame = 0;
    const animate = (now) => {
      if (now - previousFrame >= 33) {
        const elapsed = previousFrame ? now - previousFrame : 0;
        previousFrame = now;
        setPacketAnimations((current) => {
          let changed = false;
          const next = {};
          for (const [packetId, animation] of Object.entries(current)) {
            const progress = Math.min(1, animation.progress + elapsed * speed / animation.durationMs);
            next[packetId] = { ...animation, progress };
            changed ||= progress !== animation.progress;
          }
          return changed ? next : current;
        });
      }
      animationFrame = window.requestAnimationFrame(animate);
    };
    animationFrame = window.requestAnimationFrame(animate);
    return () => window.cancelAnimationFrame(animationFrame);
  }, [run?.status, speed]);

  useEffect(() => {
    if (!packetCanvasRef.current || !packetFlowRef.current) return;
    for (const [packetId, animation] of Object.entries(packetAnimations)) {
      if (!animation.linkId) continue;
      const from = markerPosition(animation.fromDeviceId);
      const to = markerPosition(animation.toDeviceId);
      const canvasRect = packetCanvasRef.current.getBoundingClientRect();
      const fromScreen = packetFlowRef.current.flowToScreenPosition({
        x: from.x,
        y: from.y,
      });
      const toScreen = packetFlowRef.current.flowToScreenPosition({
        x: to.x,
        y: to.y,
      });
      const exact = positionAlongRenderedEdge(
        packetCanvasRef.current,
        animation.linkId,
        animation.progress,
        {
          x: fromScreen.x - canvasRect.left,
          y: fromScreen.y - canvasRect.top,
        },
        {
          x: toScreen.x - canvasRect.left,
          y: toScreen.y - canvasRect.top,
        },
      );
      if (!exact) {
        onError(`Packet ${packetId} paused: exact rendered geometry for link ${animation.linkId} could not be resolved.`);
        setPacketAnimations((current) => {
          const next = { ...current };
          delete next[packetId];
          return next;
        });
        continue;
      }
      const flowPosition = packetFlowRef.current.screenToFlowPosition({
        x: canvasRect.left + exact.x,
        y: canvasRect.top + exact.y,
      });
      setPacketPositions((current) => (
        current[packetId]?.x === flowPosition.x && current[packetId]?.y === flowPosition.y
          ? current
          : { ...current, [packetId]: flowPosition }
      ));
    }
  }, [packetAnimations, markerPosition, onError]);

  useEffect(() => {
    if (!devices.length) {
      setSourceId("");
      setDestinationId("");
      return;
    }
    const configured = devices.filter((device) => device.ip_address);
    const first = configured[0] || devices[0];
    const second = configured.find((device) => device.device_id !== first.device_id)
      || devices.find((device) => device.device_id !== first.device_id);
    setSourceId((current) => devices.some((device) => device.device_id === current) ? current : first.device_id);
    setDestinationId((current) => devices.some((device) => device.device_id === current) ? current : second?.device_id || "");
  }, [devices]);

  useEffect(() => {
    if (!loadedTemplate?.configuration) return;
    const cfg = loadedTemplate.configuration;
    if (cfg.source_device_id) setSourceId(cfg.source_device_id);
    if (cfg.destination_device_id) setDestinationId(cfg.destination_device_id);
    if (cfg.protocol) setProtocol(cfg.protocol);
    if (cfg.packet_count) setPacketCount(String(cfg.packet_count));
    if (cfg.packet_size) setPacketSize(String(cfg.packet_size));
    if (cfg.ttl) setTtl(String(cfg.ttl));
    if (cfg.playback_speed) setSpeed(Number(cfg.playback_speed));
    if (loadedTemplate.simulation_type === "ROUTER_FAILURE_RECOVERY") {
      setFailureScenario("ROUTER_FAILURE");
      if (cfg.failure_target) setFailureDeviceId(cfg.failure_target);
    } else if (loadedTemplate.simulation_type === "LINK_FAILURE_RECOVERY") {
      setFailureScenario("LINK_FAILURE");
    }
  }, [loadedTemplate]);

  async function startSimulation(requestData) {
    setRunning(true);
    onError("");
    try {
      const data = await requestJson("/api/simulation/packets", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify({ ...requestData, execution_mode: "live" }),
      });
      activeSimulationIdRef.current = data.simulation_id;
      sequenceRef.current = 0;
      pendingEventsRef.current.clear();
      refreshedSimulationRef.current = null;
      setRun(data.run);
      setSimulationEvents([]);
      setPacketPositions({});
      setPacketAnimations({});
      setActiveDevicesByPacket({});
      setPackets((current) => [...data.packets, ...current].slice(0, 100));
      setSelectedPacketId(data.packets[0]?.packet_id || "");
      setLastRequest(requestData);
      if (typeof window !== "undefined" && user?.username) {
        window.sessionStorage.setItem(`friday.activeSimulation:${user.username}`, data.simulation_id);
      }
      onNotice(`Simulation ${data.simulation_id} queued with ${data.packets.length} packet(s).`);
    } catch (error) {
      onError(error.message);
    } finally {
      setRunning(false);
    }
  }

  async function runSimulation(event) {
    event.preventDefault();
    if (protocol !== "ICMP") {
      setRunning(true);
      onError("");
      const records = Object.fromEntries(
        dnsRecords.split(/\n|,/).map((entry) => entry.trim()).filter(Boolean).map((entry) => {
          const [name, address] = entry.split("=").map((value) => value?.trim());
          return [name?.toLowerCase(), address];
        }).filter(([name, address]) => name && address),
      );
      try {
        const data = await requestJson("/api/simulation/protocol", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": csrfToken,
          },
          body: JSON.stringify({
            source_device_id: sourceId,
            destination_device_id: destinationId,
            protocol,
            packet_size: Number(packetSize),
            ttl: Number(ttl),
            source_port: Number(sourcePort),
            destination_port: Number(destinationPort),
            domain,
            records,
            pool: dhcpPool,
          }),
        });
        setRun(data.run);
        setPackets((current) => [data.packet, ...current].slice(0, 100));
        setSelectedPacketId(data.packet.packet_id);
        setSimulationEvents(data.packet.events || []);
        onNotice(`${protocol} protocol workflow completed.`);
        onRefresh();
      } catch (error) {
        onError(error.message);
      } finally {
        setRunning(false);
      }
      return;
    }
    await startSimulation({
      source_device_id: sourceId,
      destination_device_id: destinationId,
      packet_size: Number(packetSize),
      ttl: Number(ttl),
      count: Number(packetCount),
      protocol: "ICMP",
      speed: Number(speed),
    });
  }

  async function controlSimulation(action, value) {
    if (!run?.simulation_id) return;
    onError("");
    try {
      const options = {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      };
      if (action === "speed") {
        options.headers["Content-Type"] = "application/json";
        options.body = JSON.stringify({ speed: value });
        setSpeed(value);
      }
      const data = await requestJson(
        `/api/simulation/runs/${run.simulation_id}/${action}`,
        options,
      );
      setRun(data.run);
    } catch (error) {
      onError(error.message);
    }
  }

  async function injectFailure(manual = false) {
    setRunning(true);
    onError("");
    try {
      let payload;
      if (failureScenario === "ROUTER_FAILURE") {
        payload = {
          scenario: failureScenario,
          component_type: "DEVICE",
          component_id: failureDeviceId,
        };
      } else if (manual) {
        payload = {
          scenario: failureScenario,
          component_type: "LINK",
          link_id: Number(failureLinkId),
          component_id: `${topology.links.find((link) => String(link.id) === failureLinkId)?.source}-${topology.links.find((link) => String(link.id) === failureLinkId)?.target}`,
        };
      } else {
        payload = {
          scenario: failureScenario,
          ...(failureLinkId ? { link_id: Number(failureLinkId) } : {}),
        };
      }
      const data = await requestJson("/api/simulation/failure", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify(payload),
      });
      onNotice(data.duplicate_suppressed
        ? "The selected failure incident already exists."
        : `Failure detected. ${data.incident.backup_route ? `Backup route: ${data.incident.backup_route.join(" -> ")}` : "No alternate route was found."}`);
      onRefresh();
    } catch (error) {
      onError(error.message);
    } finally {
      setRunning(false);
    }
  }

  async function resetScenario() {
    setRunning(true);
    onError("");
    try {
      const data = await requestJson("/api/simulation/reset", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      activeSimulationIdRef.current = null;
      setRun(null);
      setSimulationEvents([]);
      setPacketPositions({});
      setPacketAnimations({});
      setActiveDevicesByPacket({});
      setFlowPrediction(null);
      onNotice(`Scenario reset: ${data.restored_devices} devices and ${data.restored_links} links restored.`);
      onRefresh();
    } catch (error) {
      onError(error.message);
    } finally {
      setRunning(false);
    }
  }

  async function predictSelectedFlow() {
    if (!selectedPacket?.packet_id) return;
    onError("");
    setFlowPrediction(null);
    try {
      const data = await requestJson(
        `/api/simulation/packets/${selectedPacket.packet_id}/flow/predict`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": csrfToken },
        },
      );
      setFlowPrediction(data);
      onNotice(data.supported
        ? `Flow prediction: ${data.prediction.classification}`
        : "The completed flow was recorded but the model does not support it.");
      onRefresh();
    } catch (error) {
      onError(error.message);
    }
  }

  async function reloadHistory() {
    onError("");
    try {
      await loadHistory();
      onNotice("Recent packet history reloaded from the server.");
    } catch (error) {
      onError(error.message);
    }
  }

  function clearCurrentView() {
    if (typeof window !== "undefined" && user?.username) {
      window.sessionStorage.removeItem(`friday.activeSimulation:${user.username}`);
    }
    activeSimulationIdRef.current = null;
    sequenceRef.current = 0;
    pendingEventsRef.current.clear();
    setRun(null);
    setSimulationEvents([]);
    setPackets([]);
    setSelectedPacketId("");
    setPacketPositions({});
    setPacketAnimations({});
    setActiveDevicesByPacket({});
    onNotice("Cleared the current view. Persisted simulation history remains available.");
  }

  const selectedSource = devices.find((device) => device.device_id === sourceId);
  const selectedDestination = devices.find((device) => device.device_id === destinationId);
  const activeRun = ["QUEUED", "RUNNING", "PAUSED", "STEPPING", "STOPPING"].includes(run?.status);
  const terminalRun = ["COMPLETED", "FAILED", "CANCELLED"].includes(run?.status);
  const canRun = !running && !busy && devices.length > 1
    && sourceId && destinationId && sourceId !== destinationId
    && selectedSource?.ip_address && selectedDestination?.ip_address
    && !activeRun;

  return (
    <section className="packet-simulation-workspace">
      <header className="packet-simulation-header">
        <div>
          <p className="dashboard-kicker">CUSTOM NETWORK ENGINE</p>
          <h2>Packet Simulation &amp; Traffic Analysis</h2>
          <p>Run event-driven protocol workflows through the persisted network graph.</p>
        </div>
        <span className="packet-protocol-badge">{protocol} · EDUCATIONAL SIMULATION</span>
      </header>

      <form className="packet-simulation-form" onSubmit={runSimulation}>
        <label>
          Protocol
          <select value={protocol} onChange={(event) => setProtocol(event.target.value)}>
            <option value="ICMP">ICMP</option>
            <option value="ARP">ARP</option>
            <option value="UDP">UDP</option>
            <option value="TCP">TCP</option>
            <option value="DNS">DNS</option>
            <option value="DHCP">DHCP</option>
          </select>
        </label>
        {(protocol === "UDP" || protocol === "TCP") && (
          <>
            <label>Source port<input type="number" min="1" max="65535" value={sourcePort} onChange={(event) => setSourcePort(event.target.value)} /></label>
            <label>Destination port<input type="number" min="1" max="65535" value={destinationPort} onChange={(event) => setDestinationPort(event.target.value)} /></label>
          </>
        )}
        {protocol === "DNS" && (
          <>
            <label>Domain<input value={domain} onChange={(event) => setDomain(event.target.value)} /></label>
            <label>DNS records (name=IP)<input value={dnsRecords} onChange={(event) => setDnsRecords(event.target.value)} /></label>
          </>
        )}
        {protocol === "DHCP" && (
          <label>DHCP pool (CIDR)<input value={dhcpPool} onChange={(event) => setDhcpPool(event.target.value)} /></label>
        )}
        <label>
          Failure scenario
          <select value={failureScenario} onChange={(event) => {
            setFailureScenario(event.target.value);
            setFailureLinkId("");
            setFailureDeviceId("");
          }}>
            <option value="LINK_FAILURE">Link failure</option>
            <option value="ROUTER_FAILURE">Router failure</option>
            <option value="INTERFACE_SHUTDOWN">Interface shutdown</option>
            <option value="DEVICE_UNAVAILABLE">Device unavailable</option>
            <option value="HIGH_LATENCY">High latency</option>
            <option value="PACKET_LOSS">Packet loss</option>
            <option value="CONGESTION">Congestion</option>
          </select>
        </label>
        {failureScenario === "ROUTER_FAILURE" ? (
          <label>
            Target router
            <select value={failureDeviceId} onChange={(event) => setFailureDeviceId(event.target.value)}>
              <option value="">Select router</option>
              {routerDevices.map((device) => (
                <option key={device.device_id} value={device.device_id}>
                  {device.name} · {device.device_type}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <label>
            Target link
            <select value={failureLinkId} onChange={(event) => setFailureLinkId(event.target.value)}>
              <option value="">Automatic link selection</option>
              {(topology?.links || []).map((link) => (
                <option key={link.id} value={link.id}>{link.source} → {link.target}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          Source device
          <select value={sourceId} onChange={(event) => setSourceId(event.target.value)} required>
            <option value="">Select a source</option>
            {devices.map((device) => (
              <option key={device.device_id} value={device.device_id}>
                {device.name} · {device.ip_address || "IP not configured"}
              </option>
            ))}
          </select>
        </label>
        <label>
          Destination device
          <select value={destinationId} onChange={(event) => setDestinationId(event.target.value)} required>
            <option value="">Select a destination</option>
            {devices.map((device) => (
              <option key={device.device_id} value={device.device_id}>
                {device.name} · {device.ip_address || "IP not configured"}
              </option>
            ))}
          </select>
        </label>
        <label>
          Packets
          <input type="number" min="1" max="20" value={packetCount} onChange={(event) => setPacketCount(event.target.value)} />
        </label>
        <label>
          Packet size (bytes)
          <input type="number" min="1" max="65535" value={packetSize} onChange={(event) => setPacketSize(event.target.value)} />
        </label>
        <label>
          TTL
          <input type="number" min="1" max="255" value={ttl} onChange={(event) => setTtl(event.target.value)} />
        </label>
        <label>
          Speed
          <select
            value={speed}
            onChange={(event) => {
              const nextSpeed = Number(event.target.value);
              if (activeRun) controlSimulation("speed", nextSpeed);
              else setSpeed(nextSpeed);
            }}
          >
            <option value="0.25">0.25×</option>
            <option value="0.5">0.5×</option>
            <option value="1">1×</option>
            <option value="2">2×</option>
            <option value="4">4×</option>
          </select>
        </label>
        <div className="packet-simulation-actions">
          <button type="submit" disabled={!canRun}>{running ? "Starting…" : "Start simulation"}</button>
          {run?.status === "RUNNING" && (
            <button type="button" className="secondary" onClick={() => controlSimulation("pause")}>Pause</button>
          )}
          {run?.status === "PAUSED" && (
            <>
              <button type="button" className="secondary" onClick={() => controlSimulation("resume")}>Resume</button>
              <button type="button" className="secondary" onClick={() => controlSimulation("step")}>Step event</button>
            </>
          )}
          {activeRun && run?.status !== "STOPPING" && (
            <button type="button" className="secondary danger" onClick={() => controlSimulation("stop")}>Stop</button>
          )}
          {terminalRun && lastRequest && (
            <button type="button" className="secondary" onClick={() => startSimulation(lastRequest)}>Restart</button>
          )}
        </div>
      </form>

      <div className="packet-simulation-toolbar">
        <span className={`packet-run-status packet-run-status-${(run?.status || "IDLE").toLowerCase()}`}>
          Simulation: {run?.status || "IDLE"}
        </span>
        <span>{run ? `${run.event_sequence} ordered events` : "No active run"}</span>
        <button type="button" onClick={reloadHistory} disabled={running || activeRun}>Reload history</button>
        <button type="button" onClick={clearCurrentView} disabled={running || activeRun}>Clear current view</button>
        <button type="button" className="danger" onClick={resetScenario} disabled={running || busy}>Reset scenario</button>
        <button
          type="button"
          className="secondary danger"
          onClick={() => injectFailure(false)}
          disabled={
            running
            || busy
            || (failureScenario === "ROUTER_FAILURE" ? !failureDeviceId : false)
          }
        >
          Inject failure automatically
        </button>
        <button
          type="button"
          className="secondary"
          onClick={() => injectFailure(true)}
          disabled={
            running
            || busy
            || (failureScenario === "ROUTER_FAILURE" ? !failureDeviceId : !failureLinkId)
          }
        >
          Inject failure manually
        </button>
        {selectedPacket && (
          <button type="button" onClick={predictSelectedFlow} disabled={running || activeRun}>
            Predict selected flow
          </button>
        )}
      </div>

      {devices.length < 2 && (
        <div className="packet-empty-state">Add at least two devices to the topology before running a packet simulation.</div>
      )}
      {devices.length > 1 && (!selectedSource?.ip_address || !selectedDestination?.ip_address) && (
        <div className="packet-empty-state">
          Configure valid IP addresses on both endpoint devices in Network Topology. The backend validates the values before simulation.
        </div>
      )}
      <p className="packet-simulation-boundary">
        Implemented lifecycle: created, queued, in progress, hop arrival, processing, forwarding, delivery, failure, drop and cancellation. The backend persists ordered events; reconnect replays gaps. Route visualization and playback controls use those events.
        Educational protocol workflows support ARP, UDP, TCP, DNS and DHCP. Bandwidth, queue, and congestion modelling are integrated in the packet engine.
      </p>
      {flowPrediction && (
        <div className="packet-empty-state">
          {flowPrediction.supported
            ? `ML prediction: ${flowPrediction.prediction.classification} · score ${flowPrediction.prediction.anomaly_score}`
            : `Flow recorded for model analysis; unsupported: ${flowPrediction.error}`}
        </div>
      )}

      <div className="packet-simulation-layout">
        <article className="command-panel packet-flow-panel">
          <header><div><p>Engine-selected forwarding path</p><h3>Network route</h3></div></header>
          {nodes.length ? (
            <div ref={packetCanvasRef} className="packet-flow-canvas" aria-label="Network path visualization">
              <ReactFlow
                onInit={(instance) => { packetFlowRef.current = instance; }}
                nodes={nodes}
                edges={edges}
                fitView
                nodesDraggable={false}
                nodesConnectable={false}
                elementsSelectable={false}
                nodeTypes={PACKET_NODE_TYPES}
                proOptions={{ hideAttribution: true }}
              >
                <Background color="#cbd5e1" gap={20} />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
          ) : (
            <div className="packet-empty-state">Topology is unavailable.</div>
          )}
          {selectedPacket && (
            <p className="packet-route-summary">
              {(selectedPacket.selected_route || selectedPacket.forwarding_path).length
                ? (selectedPacket.selected_route || selectedPacket.forwarding_path).map((deviceId) => deviceById[deviceId]?.name || deviceId).join(" → ")
                : "No forwarding path was available."}
            </p>
          )}
        </article>

        <article className="command-panel packet-results-panel">
          <header>
            <div><p>Persisted engine results</p><h3>Packet status</h3></div>
            <button type="button" className="packet-history-button" onClick={reloadHistory}>Refresh</button>
          </header>
          {packets.length ? (
            <>
              <div className="packet-result-list" role="list" aria-label="Packet simulation results">
                {packets.map((packet) => (
                  <button
                    type="button"
                    role="listitem"
                    key={packet.packet_id}
                    className={`packet-result-item ${packet.packet_id === selectedPacket?.packet_id ? "selected" : ""}`}
                    onClick={() => setSelectedPacketId(packet.packet_id)}
                  >
                    <span><strong>{packet.packet_id.slice(0, 10)}</strong><small>{packet.protocol} · {packet.packet_size} B</small></span>
                    <span className={`packet-status packet-status-${statusLabel(packet.status).toLowerCase()}`}>{statusLabel(packet.status).replace("_", " ")}</span>
                  </button>
                ))}
              </div>
              {selectedPacket && (
                <div className="packet-inspection">
                  <dl>
                    <div><dt>Source</dt><dd>{deviceById[selectedPacket.source_device_id]?.name || selectedPacket.source_device_id} · {selectedPacket.source_ip}</dd></div>
                    <div><dt>Destination</dt><dd>{deviceById[selectedPacket.destination_device_id]?.name || selectedPacket.destination_device_id} · {selectedPacket.destination_ip}</dd></div>
                    <div><dt>Packet ID</dt><dd>{selectedPacket.packet_id}</dd></div>
                    <div><dt>Latency</dt><dd>{selectedPacket.latency_ms} ms</dd></div>
                    <div><dt>TTL</dt><dd>{selectedPacket.remaining_ttl} / {selectedPacket.initial_ttl}</dd></div>
                    <div><dt>Previous device</dt><dd>{deviceById[(selectedPacket.events || []).at(-1)?.details?.previous_device_id]?.name || (selectedPacket.events || []).at(-1)?.details?.previous_device_id || "—"}</dd></div>
                    <div><dt>Current device</dt><dd>{deviceById[(selectedPacket.events || []).at(-1)?.details?.current_device_id || (selectedPacket.events || []).at(-1)?.device_id]?.name || (selectedPacket.events || []).at(-1)?.details?.current_device_id || (selectedPacket.events || []).at(-1)?.device_id || "—"}</dd></div>
                    <div><dt>Current hop</dt><dd>{selectedPacket.current_hop ?? "—"}</dd></div>
                    <div><dt>Next hop</dt><dd>{deviceById[selectedPacket.next_hop]?.name || selectedPacket.next_hop || "—"}</dd></div>
                    <div><dt>Interface</dt><dd>{selectedPacket.current_interface || "—"}</dd></div>
                    <div><dt>Current link</dt><dd>{(selectedPacket.events || []).at(-1)?.link_id || (selectedPacket.events || []).at(-1)?.details?.link_id || "—"}</dd></div>
                    <div><dt>Current status</dt><dd>{statusLabel(selectedPacket.status).replace("_", " ")}</dd></div>
                    <div><dt>Created</dt><dd>{formatTime(selectedPacket.started_at)}</dd></div>
                    <div><dt>Completed</dt><dd>{formatTime(selectedPacket.completed_at)}</dd></div>
                    <div><dt>Last event</dt><dd>{(selectedPacket.events || []).at(-1)?.event_type?.replaceAll("_", " ") || "—"}</dd></div>
                    <div><dt>Drop reason</dt><dd>{selectedPacket.drop_reason || "—"}</dd></div>
                  </dl>
                  <h4>Simulation event timeline</h4>
                  <ol className="packet-event-timeline">
                    {(run?.simulation_id === selectedPacket.simulation_id
                      ? simulationEvents.filter((event) => event.packet_id === selectedPacket.packet_id)
                      : selectedPacket.events || []).map((event) => (
                      <li key={`${selectedPacket.packet_id}-${event.sequence}`}>
                        <time>{formatTime(event.timestamp || event.occurred_at)}</time>
                        <span><strong>{event.message}</strong><small>{event.event_type.replaceAll("_", " ")} · {event.status}{event.device_id ? ` · ${deviceById[event.device_id]?.name || event.device_id}` : ""}</small></span>
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </>
          ) : (
            <div className="packet-empty-state">No packet simulation results are recorded yet.</div>
          )}
        </article>
      </div>
    </section>
  );
}
