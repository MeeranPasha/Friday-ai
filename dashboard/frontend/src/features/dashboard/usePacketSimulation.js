import { useCallback, useEffect, useMemo, useRef, useState } from "react";

async function requestJson(url, options = {}) {
  const response = await fetch(url, { credentials: "include", ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status}).`);
  }
  return data;
}

const TERMINAL_RUN_STATES = new Set(["COMPLETED", "FAILED", "CANCELLED"]);
const ACTIVE_RUN_STATES = new Set(["QUEUED", "RUNNING", "PAUSED", "STEPPING", "STOPPING"]);
const TERMINAL_PACKET_STATES = new Set(["DELIVERED", "FAILED", "DROPPED", "CANCELLED", "SUCCESS"]);

export const SPEED_PRESETS = [
  { value: 0.01, label: "0.01× · Ultra Slow" },
  { value: 0.025, label: "0.025× · Extremely Slow" },
  { value: 0.05, label: "0.05× · Very Slow" },
  { value: 0.1, label: "0.1× · Slow" },
  { value: 0.25, label: "0.25× · Reduced" },
  { value: 0.5, label: "0.5× · Half Speed" },
  { value: 1, label: "1× · Normal" },
  { value: 2, label: "2× · Fast" },
  { value: 4, label: "4× · Very Fast" },
];

export function pickDefaultEndpoints(devices = []) {
  const configured = devices.filter((d) => d.ip_address);
  const pool = configured.length >= 2 ? configured : devices;
  if (pool.length < 2) return { source: pool[0]?.device_id || "", destination: "" };

  const hostLike = pool.filter((d) =>
    ["HOST", "LAPTOP", "WORKSTATION", "WIRELESS_LAPTOP"].includes(String(d.device_type || "").toUpperCase()),
  );
  const serverLike = pool.filter((d) =>
    ["SERVER", "APPLICATION_SERVER", "WEB_SERVER", "DATABASE_SERVER", "FILE_SERVER"].includes(String(d.device_type || "").toUpperCase()),
  );

  const source = (hostLike[0] || pool[0]).device_id;
  const destCandidate = serverLike.find((d) => d.device_id !== source)
    || [...hostLike].reverse().find((d) => d.device_id !== source)
    || [...pool].reverse().find((d) => d.device_id !== source);
  return { source, destination: destCandidate?.device_id || "" };
}

export function usePacketSimulation({
  topology,
  csrfToken,
  realtimeSocket,
  user,
  onRefresh,
  onError,
  onNotice,
}) {
  const [sourceId, setSourceId] = useState("");
  const [destinationId, setDestinationId] = useState("");
  const [protocol, setProtocol] = useState("ICMP");
  const [packetCount, setPacketCount] = useState("1");
  const [packetSize, setPacketSize] = useState("64");
  const [ttl, setTtl] = useState("64");
  const [speed, setSpeed] = useState(1);
  const [sourcePort, setSourcePort] = useState("49152");
  const [destinationPort, setDestinationPort] = useState("53");
  const [domain, setDomain] = useState("example.local");
  const [dnsRecords, setDnsRecords] = useState("example.local=192.0.2.100");
  const [dhcpPool, setDhcpPool] = useState("192.0.2.0/24");

  const [running, setRunning] = useState(false);
  const [run, setRun] = useState(null);
  const [packets, setPackets] = useState([]);
  const [selectedPacketId, setSelectedPacketId] = useState("");
  const [simulationEvents, setSimulationEvents] = useState([]);
  const [packetPositions, setPacketPositions] = useState({});
  const [packetAnimations, setPacketAnimations] = useState({});
  const [activeDevicesByPacket, setActiveDevicesByPacket] = useState({});
  const [lastRequest, setLastRequest] = useState(null);
  const [flowPrediction, setFlowPrediction] = useState(null);

  const sequenceRef = useRef(0);
  const pendingEventsRef = useRef(new Map());
  const playbackQueueRef = useRef([]);
  const playbackTimerRef = useRef(null);
  const speedRef = useRef(speed);
  speedRef.current = speed;
  const runStatusRef = useRef(null);
  runStatusRef.current = run?.status || null;
  const [visualBuffering, setVisualBuffering] = useState(false);
  const activeSimulationIdRef = useRef(null);
  const refreshedSimulationRef = useRef(null);
  const networkEpoch = topology?.active_network?.version || topology?.version || "";
  const topologyVersionRef = useRef(networkEpoch);
  const linksRef = useRef(topology?.links || []);
  linksRef.current = topology?.links || [];

  const devices = topology?.devices || [];
  const deviceIds = useMemo(() => new Set(devices.map((d) => d.device_id)), [devices]);

  const storageKey = useMemo(() => {
    const version = networkEpoch || "none";
    return user?.username ? `friday.activeSimulation:${user.username}:${version}` : null;
  }, [user?.username, networkEpoch]);

  // Isolate simulation state completely when the active network changes
  useEffect(() => {
    if (topologyVersionRef.current !== networkEpoch) {
      topologyVersionRef.current = networkEpoch;
      activeSimulationIdRef.current = null;
      sequenceRef.current = 0;
      pendingEventsRef.current.clear();
      playbackQueueRef.current = [];
      if (playbackTimerRef.current) {
        window.clearTimeout(playbackTimerRef.current);
        playbackTimerRef.current = null;
      }
      setVisualBuffering(false);
      refreshedSimulationRef.current = null;
      setRun(null);
      setPackets([]);
      setSelectedPacketId("");
      setSimulationEvents([]);
      setPacketPositions({});
      setPacketAnimations({});
      setActiveDevicesByPacket({});
      setLastRequest(null);
      setFlowPrediction(null);
    }
  }, [networkEpoch]);

  // Keep valid source & destination selected for the active topology
  useEffect(() => {
    if (!devices.length) {
      setSourceId("");
      setDestinationId("");
      return;
    }
    const defaults = pickDefaultEndpoints(devices);
    setSourceId((current) => (deviceIds.has(current) ? current : defaults.source));
    setDestinationId((current) => (
      deviceIds.has(current) && current !== sourceId ? current : defaults.destination
    ));
  }, [devices, deviceIds, sourceId]);

  // Restore active run for THIS exact user + topology version if one exists
  useEffect(() => {
    if (typeof window === "undefined" || !storageKey) return;
    const storedId = window.sessionStorage.getItem(storageKey);
    if (storedId) {
      activeSimulationIdRef.current = storedId;
      setRun({ simulation_id: storedId, status: "QUEUED", network_version: networkEpoch });
    }
  }, [storageKey, networkEpoch]);

  const acceptRunStatus = useCallback((nextRun) => {
    if (!nextRun?.simulation_id) return;
    const runNetVer = nextRun.network_version || nextRun.topology_version;
    if (runNetVer && topologyVersionRef.current && runNetVer !== topologyVersionRef.current) {
      return;
    }
    if (activeSimulationIdRef.current && nextRun.simulation_id !== activeSimulationIdRef.current) {
      return;
    }
    setRun(nextRun);
    if (TERMINAL_RUN_STATES.has(nextRun.status) && refreshedSimulationRef.current !== nextRun.simulation_id) {
      refreshedSimulationRef.current = nextRun.simulation_id;
      if (typeof window !== "undefined" && storageKey) {
        window.sessionStorage.removeItem(storageKey);
      }
      onNotice?.(`Simulation ${nextRun.status.toLowerCase()}.`);
      onRefresh?.();
    }
  }, [onNotice, onRefresh, storageKey]);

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
        completed_at: TERMINAL_PACKET_STATES.has(nextStatus)
          ? event.timestamp || event.occurred_at
          : packet.completed_at,
        events: [...(packet.events || []), event],
      };
    }));

    if (event.event_type === "PACKET_CREATED" && event.device_id) {
      setPacketPositions((current) => ({ ...current, [event.packet_id]: event.device_id }));
    } else if (event.event_type === "HOP_ARRIVED" && event.device_id) {
      setPacketPositions((current) => ({ ...current, [event.packet_id]: event.device_id }));
      setActiveDevicesByPacket((current) => ({ ...current, [event.packet_id]: event.device_id }));
      setPacketAnimations((current) => {
        if (!current[event.packet_id]) return current;
        const next = { ...current };
        delete next[event.packet_id];
        return next;
      });
    } else if (event.event_type === "LINK_TRANSMISSION_STARTED") {
      const details = event.details || {};
      const linkExists = linksRef.current.some((l) => (
        (event.link_id && String(l.id) === String(event.link_id))
        || (l.source === details.from_device_id && l.target === details.to_device_id)
        || (l.target === details.from_device_id && l.source === details.to_device_id)
      ));
      if (!linkExists) {
        onError?.(`Packet ${event.packet_id.slice(0, 8)} paused: rendered geometry for link ${event.link_id || `${details.from_device_id}-${details.to_device_id}`} could not be resolved in active topology.`);
        return;
      }
      setPacketPositions((current) => ({ ...current, [event.packet_id]: details.from_device_id }));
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
      setPacketPositions((current) => ({ ...current, [event.packet_id]: event.details?.next_hop || event.device_id }));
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
        setPacketPositions((current) => ({ ...current, [event.packet_id]: finalDevice }));
      }
      setPacketAnimations((current) => {
        if (!current[event.packet_id]) return current;
        const next = { ...current };
        delete next[event.packet_id];
        return next;
      });
    }
  }, [onError]);

  const flushPlaybackQueue = useCallback(() => {
    if (playbackTimerRef.current) return;
    const stepNext = () => {
      playbackTimerRef.current = null;
      if (runStatusRef.current === "PAUSED") {
        setVisualBuffering(playbackQueueRef.current.length > 0);
        return;
      }
      const nextEvent = playbackQueueRef.current.shift();
      if (!nextEvent) {
        setVisualBuffering(false);
        return;
      }
      applyEvent(nextEvent);
      if (playbackQueueRef.current.length === 0) {
        setVisualBuffering(false);
        return;
      }
      setVisualBuffering(true);
      const currentSpeed = Math.max(0.01, Number(speedRef.current) || 1);
      const baseDelay = nextEvent.event_type === "LINK_TRANSMISSION_STARTED"
        ? Math.min(2400, (Number(nextEvent.details?.playback_delay_ms) || 350) / currentSpeed)
        : Math.min(450, 90 / currentSpeed);
      playbackTimerRef.current = window.setTimeout(stepNext, Math.max(16, baseDelay));
    };
    if (playbackQueueRef.current.length > 0) {
      stepNext();
    }
  }, [applyEvent]);

  const ingestEvent = useCallback((event) => {
    if (!event || event.simulation_id !== activeSimulationIdRef.current) return;
    const evNetVer = event.network_version || event.topology_version;
    if (evNetVer && topologyVersionRef.current && evNetVer !== topologyVersionRef.current) {
      return;
    }
    const sequence = Number(event.sequence);
    if (!Number.isInteger(sequence) || sequence <= sequenceRef.current) return;
    pendingEventsRef.current.set(sequence, event);
    let nextSequence = sequenceRef.current + 1;
    let added = false;
    while (pendingEventsRef.current.has(nextSequence)) {
      const nextEvent = pendingEventsRef.current.get(nextSequence);
      pendingEventsRef.current.delete(nextSequence);
      sequenceRef.current = nextSequence;
      if (Number(speedRef.current) < 0.5 && playbackQueueRef.current.length > 0) {
        playbackQueueRef.current.push(nextEvent);
        added = true;
      } else if (Number(speedRef.current) < 0.5 && nextEvent.event_type === "LINK_TRANSMISSION_STARTED") {
        applyEvent(nextEvent);
        setVisualBuffering(true);
        const currentSpeed = Math.max(0.01, Number(speedRef.current) || 1);
        const holdMs = Math.min(2400, (Number(nextEvent.details?.playback_delay_ms) || 350) / currentSpeed);
        if (!playbackTimerRef.current) {
          playbackTimerRef.current = window.setTimeout(() => {
            playbackTimerRef.current = null;
            flushPlaybackQueue();
          }, Math.max(16, holdMs));
        }
      } else {
        applyEvent(nextEvent);
      }
      nextSequence += 1;
    }
    if (added) {
      flushPlaybackQueue();
    }
  }, [applyEvent, flushPlaybackQueue]);

  useEffect(() => {
    if (run?.status !== "PAUSED" && playbackQueueRef.current.length > 0) {
      flushPlaybackQueue();
    }
  }, [run?.status, flushPlaybackQueue]);

  // Synchronize & subscribe to Socket.IO for the active simulation run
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
        const snapNetVer = snapshot.run?.network_version || snapshot.run?.topology_version;
        if (snapNetVer && topologyVersionRef.current && snapNetVer !== topologyVersionRef.current) {
          if (typeof window !== "undefined" && storageKey) window.sessionStorage.removeItem(storageKey);
          setRun(null);
          return;
        }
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
          onError?.(error.message);
        } else if (active) {
          if (typeof window !== "undefined" && storageKey) window.sessionStorage.removeItem(storageKey);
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
          onError?.(ack?.error || "Could not subscribe to this simulation.");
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
  }, [run?.simulation_id, realtimeSocket, acceptRunStatus, ingestEvent, onError, storageKey]);

  // Smooth animation loop only while RUNNING or STEPPING (freezes cleanly on PAUSED)
  useEffect(() => {
    if (!["RUNNING", "STEPPING"].includes(run?.status)) return undefined;
    let animationFrame;
    let previousFrame = 0;
    const animate = (now) => {
      if (now - previousFrame >= 30) {
        const elapsed = previousFrame ? now - previousFrame : 0;
        previousFrame = now;
        setPacketAnimations((current) => {
          let changed = false;
          const next = {};
          for (const [packetId, anim] of Object.entries(current)) {
            const progress = Math.min(1, anim.progress + (elapsed * speed) / anim.durationMs);
            next[packetId] = { ...anim, progress };
            changed ||= progress !== anim.progress;
          }
          return changed ? next : current;
        });
      }
      animationFrame = window.requestAnimationFrame(animate);
    };
    animationFrame = window.requestAnimationFrame(animate);
    return () => window.cancelAnimationFrame(animationFrame);
  }, [run?.status, speed]);

  const startSimulation = useCallback(async (overrideRequest = null) => {
    const req = overrideRequest || {
      source_device_id: sourceId,
      destination_device_id: destinationId,
      packet_size: Number(packetSize),
      ttl: Number(ttl),
      count: Number(packetCount),
      protocol: "ICMP",
      speed: Number(speed),
    };
    if (ACTIVE_RUN_STATES.has(run?.status)) return;
    setRunning(true);
    onError?.("");
    try {
      if (protocol !== "ICMP" && !overrideRequest) {
        const records = Object.fromEntries(
          dnsRecords.split(/\n|,/).map((entry) => entry.trim()).filter(Boolean).map((entry) => {
            const [name, address] = entry.split("=").map((value) => value?.trim());
            return [name?.toLowerCase(), address];
          }).filter(([name, address]) => name && address),
        );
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
        activeSimulationIdRef.current = data.run?.simulation_id || null;
        setRun(data.run);
        setPackets((current) => [data.packet, ...current].slice(0, 100));
        setSelectedPacketId(data.packet.packet_id);
        setSimulationEvents(data.packet.events || []);
        setPacketPositions({ [data.packet.packet_id]: data.packet.destination_device_id });
        onNotice?.(`${protocol} protocol workflow completed.`);
        onRefresh?.();
        return;
      }

      const data = await requestJson("/api/simulation/packets", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken,
        },
        body: JSON.stringify({ ...req, execution_mode: "live" }),
      });
      activeSimulationIdRef.current = data.simulation_id;
      sequenceRef.current = 0;
      pendingEventsRef.current.clear();
      playbackQueueRef.current = [];
      if (playbackTimerRef.current) {
        window.clearTimeout(playbackTimerRef.current);
        playbackTimerRef.current = null;
      }
      setVisualBuffering(false);
      refreshedSimulationRef.current = null;
      setRun(data.run);
      setSimulationEvents([]);
      setPacketPositions({});
      setPacketAnimations({});
      setActiveDevicesByPacket({});
      setPackets(data.packets);
      setSelectedPacketId(data.packets[0]?.packet_id || "");
      setLastRequest(req);
      if (typeof window !== "undefined" && storageKey) {
        window.sessionStorage.setItem(storageKey, data.simulation_id);
      }
      onNotice?.(`Simulation ${data.simulation_id.slice(0, 8)} started with ${data.packets.length} packet(s).`);
    } catch (error) {
      onError?.(error.message);
    } finally {
      setRunning(false);
    }
  }, [
    sourceId, destinationId, packetSize, ttl, packetCount, protocol, speed,
    dnsRecords, sourcePort, destinationPort, domain, dhcpPool,
    run?.status, csrfToken, storageKey, onError, onNotice, onRefresh,
  ]);

  const controlSimulation = useCallback(async (action, value) => {
    if (!run?.simulation_id) return;
    onError?.("");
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
      const data = await requestJson(`/api/simulation/runs/${run.simulation_id}/${action}`, options);
      setRun(data.run);
      if (action === "stop") {
        setPacketAnimations({});
        playbackQueueRef.current = [];
        if (playbackTimerRef.current) {
          window.clearTimeout(playbackTimerRef.current);
          playbackTimerRef.current = null;
        }
        setVisualBuffering(false);
      }
    } catch (error) {
      onError?.(error.message);
    }
  }, [run?.simulation_id, csrfToken, onError]);

  const injectFailure = useCallback(async ({ scenario, componentId = "", linkId = "" }) => {
    setRunning(true);
    onError?.("");
    try {
      let payload;
      const endpointCtx = sourceId && destinationId && sourceId !== destinationId
        ? { source_device_id: sourceId, destination_device_id: destinationId }
        : {};
      if (scenario === "ROUTER_FAILURE" || scenario === "DEVICE_UNAVAILABLE") {
        payload = {
          scenario,
          component_type: "DEVICE",
          component_id: componentId,
          ...endpointCtx,
        };
      } else {
        const targetLink = (topology?.links || []).find((l) => String(l.id) === String(linkId));
        payload = {
          scenario,
          ...(linkId ? {
            component_type: "LINK",
            link_id: Number(linkId),
            ...(targetLink ? { component_id: `${targetLink.source}-${targetLink.target}` } : {}),
          } : {}),
          ...endpointCtx,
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
      const inc = data.incident;
      onNotice?.(data.duplicate_suppressed
        ? "An active failure incident for this component already exists."
        : inc.backup_route
          ? `Failure detected (${inc.affected_component_id}). Alternate route: ${inc.backup_route.join(" → ")} · Status: ${inc.status}.`
          : `Failure detected (${inc.affected_component_id}). No alternate route available (${inc.status}).`);
      await onRefresh?.();
    } catch (error) {
      onError?.(error.message);
    } finally {
      setRunning(false);
    }
  }, [sourceId, destinationId, topology?.links, csrfToken, onError, onNotice, onRefresh]);

  const resetScenario = useCallback(async () => {
    setRunning(true);
    onError?.("");
    try {
      const data = await requestJson("/api/simulation/reset", {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      activeSimulationIdRef.current = null;
      sequenceRef.current = 0;
      pendingEventsRef.current.clear();
      if (typeof window !== "undefined" && storageKey) {
        window.sessionStorage.removeItem(storageKey);
      }
      setRun(null);
      setPackets([]);
      setSelectedPacketId("");
      setSimulationEvents([]);
      setPacketPositions({});
      setPacketAnimations({});
      setActiveDevicesByPacket({});
      setFlowPrediction(null);
      onNotice?.(`Simulation reset: ${data.restored_devices} devices and ${data.restored_links} links restored.`);
      await onRefresh?.();
    } catch (error) {
      onError?.(error.message);
    } finally {
      setRunning(false);
    }
  }, [csrfToken, storageKey, onError, onNotice, onRefresh]);

  const reloadHistory = useCallback(async () => {
    onError?.("");
    try {
      const data = await requestJson("/api/simulation/packets?limit=25");
      const filtered = (data.packets || []).filter(
        (p) => deviceIds.has(p.source_device_id) && deviceIds.has(p.destination_device_id),
      );
      setPackets(filtered);
      setSelectedPacketId(filtered[0]?.packet_id || "");
      onNotice?.("Packet simulation history loaded for the active topology.");
    } catch (error) {
      onError?.(error.message);
    }
  }, [deviceIds, onError, onNotice]);

  const predictSelectedFlow = useCallback(async (packetId) => {
    const targetId = packetId || selectedPacketId;
    if (!targetId) return;
    onError?.("");
    setFlowPrediction(null);
    try {
      const data = await requestJson(`/api/simulation/packets/${targetId}/flow/predict`, {
        method: "POST",
        headers: { "X-CSRF-Token": csrfToken },
      });
      setFlowPrediction(data);
      onNotice?.(data.supported
        ? `Flow prediction: ${data.prediction.classification}`
        : "Flow recorded; model does not support this protocol.");
      onRefresh?.();
    } catch (error) {
      onError?.(error.message);
    }
  }, [selectedPacketId, csrfToken, onError, onNotice, onRefresh]);

  const selectedPacket = packets.find((p) => p.packet_id === selectedPacketId) || packets[0] || null;
  const activeRun = ACTIVE_RUN_STATES.has(run?.status);
  const terminalRun = TERMINAL_RUN_STATES.has(run?.status);
  const selectedSource = devices.find((d) => d.device_id === sourceId);
  const selectedDestination = devices.find((d) => d.device_id === destinationId);
  const canStart = !running && devices.length > 1
    && Boolean(sourceId && destinationId && sourceId !== destinationId)
    && Boolean(selectedSource?.ip_address && selectedDestination?.ip_address)
    && !activeRun;

  const replaySimulation = useCallback(async () => {
    if (!lastRequest || ACTIVE_RUN_STATES.has(run?.status)) return;
    await startSimulation({ ...lastRequest, speed: Number(speed) });
  }, [lastRequest, run?.status, speed, startSimulation]);

  // Packets belonging strictly to the currently active/displayed run for 3D map rendering
  const activeRunPackets = useMemo(
    () => (run?.simulation_id ? packets.filter((p) => p.simulation_id === run.simulation_id) : []),
    [packets, run?.simulation_id],
  );

  const runStats = useMemo(() => {
    const stats = { sent: 0, delivered: 0, failed: 0, dropped: 0, inTransit: 0, pending: 0 };
    const seen = new Set();
    for (const pkt of activeRunPackets) {
      if (!pkt?.packet_id || seen.has(pkt.packet_id)) continue;
      seen.add(pkt.packet_id);
      stats.sent += 1;
      const st = String(pkt.status || "").toUpperCase();
      if (st === "DELIVERED" || st === "SUCCESS") stats.delivered += 1;
      else if (st === "DROPPED") stats.dropped += 1;
      else if (st === "FAILED" || st === "CANCELLED") stats.failed += 1;
      else if (st === "CREATED" || st === "QUEUED") stats.pending += 1;
      else stats.inTransit += 1;
    }
    return stats;
  }, [activeRunPackets]);

  return {
    sourceId, setSourceId,
    destinationId, setDestinationId,
    protocol, setProtocol,
    packetCount, setPacketCount,
    packetSize, setPacketSize,
    ttl, setTtl,
    speed, setSpeed,
    sourcePort, setSourcePort,
    destinationPort, setDestinationPort,
    domain, setDomain,
    dnsRecords, setDnsRecords,
    dhcpPool, setDhcpPool,
    running,
    visualBuffering,
    run,
    packets,
    activeRunPackets,
    runStats,
    selectedPacket,
    selectedPacketId, setSelectedPacketId,
    simulationEvents,
    packetPositions,
    packetAnimations,
    activeDevicesByPacket,
    lastRequest,
    flowPrediction,
    activeRun,
    terminalRun,
    canStart,
    startSimulation,
    replaySimulation,
    controlSimulation,
    injectFailure,
    resetScenario,
    reloadHistory,
    predictSelectedFlow,
  };
}
