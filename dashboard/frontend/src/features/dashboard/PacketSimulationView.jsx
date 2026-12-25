import { useState } from "react";
import { useAuth } from "../../auth/AuthContext";
import { NetworkCommandMap } from "../topology/NetworkCommandMap";
import { usePacketSimulation, SPEED_PRESETS } from "./usePacketSimulation";
import "../../styles/packet-simulation.css";

function formatTime(value) {
  return value ? new Date(value).toLocaleTimeString() : "—";
}

function statusLabel(status) {
  if (status === "SUCCESS" || status === "DELIVERED") return "DELIVERED";
  if (["FAILED", "DROPPED", "CANCELLED"].includes(status)) return status;
  if (status === "CREATED" || status === "QUEUED") return "WAITING";
  return "IN TRANSIT";
}

export default function PacketSimulationView({
  topology,
  csrfToken,
  busy,
  isAdmin = false,
  simulation: sharedSimulation = null,
  onRefresh,
  onError,
  onNotice,
  onOpenDemoSelector,
}) {
  const { realtimeSocket, user } = useAuth();
  const localSimulation = usePacketSimulation({
    topology: sharedSimulation ? null : topology,
    csrfToken,
    realtimeSocket,
    user,
    onRefresh,
    onError,
    onNotice,
  });
  const sim = sharedSimulation || localSimulation;

  const [failureScenario, setFailureScenario] = useState("LINK_FAILURE");
  const [failureLinkId, setFailureLinkId] = useState("");
  const [failureDeviceId, setFailureDeviceId] = useState("");
  const [selectedDeviceId, setSelectedDeviceId] = useState(null);
  const [selectedLinkId, setSelectedLinkId] = useState(null);

  const devices = topology?.devices || [];
  const links = topology?.links || [];
  const routerDevices = devices.filter((device) => (
    ["ROUTER", "CORE_ROUTER", "EDGE_ROUTER", "WIRELESS_ROUTER", "L3_SWITCH", "CORE_SWITCH", "GATEWAY"]
      .includes(String(device.device_type || "").toUpperCase())
  ));
  const deviceById = Object.fromEntries(devices.map((d) => [d.device_id, d]));
  const selectedPacket = sim.selectedPacket;
  const selectedSource = devices.find((d) => d.device_id === sim.sourceId);
  const selectedDestination = devices.find((d) => d.device_id === sim.destinationId);

  return (
    <section className="packet-simulation-workspace">
      <header className="packet-simulation-header">
        <div>
          <p className="dashboard-kicker">CUSTOM NETWORK ENGINE · 3D PACKET SIMULATOR</p>
          <h2>Packet Simulation &amp; Failure Inspector</h2>
          <p>
            Active network: <strong>{topology?.active_network?.name || (devices.length ? "Persisted Topology" : "None selected")}</strong>
            {topology?.version ? ` · v${topology.version.slice(0, 8)}` : ""}
          </p>
        </div>
        <span className="packet-protocol-badge">{sim.protocol} · SIMULATION: {sim.run?.status || "IDLE"}</span>
      </header>

      <form
        className="packet-simulation-form"
        onSubmit={(event) => {
          event.preventDefault();
          sim.startSimulation();
        }}
      >
        <label>
          Protocol
          <select value={sim.protocol} onChange={(e) => sim.setProtocol(e.target.value)}>
            <option value="ICMP">ICMP</option>
            <option value="ARP">ARP</option>
            <option value="UDP">UDP</option>
            <option value="TCP">TCP</option>
            <option value="DNS">DNS</option>
            <option value="DHCP">DHCP</option>
          </select>
        </label>
        {(sim.protocol === "UDP" || sim.protocol === "TCP") && (
          <>
            <label>Source port<input type="number" min="1" max="65535" value={sim.sourcePort} onChange={(e) => sim.setSourcePort(e.target.value)} /></label>
            <label>Destination port<input type="number" min="1" max="65535" value={sim.destinationPort} onChange={(e) => sim.setDestinationPort(e.target.value)} /></label>
          </>
        )}
        {sim.protocol === "DNS" && (
          <>
            <label>Domain<input value={sim.domain} onChange={(e) => sim.setDomain(e.target.value)} /></label>
            <label>DNS records (name=IP)<input value={sim.dnsRecords} onChange={(e) => sim.setDnsRecords(e.target.value)} /></label>
          </>
        )}
        {sim.protocol === "DHCP" && (
          <label>DHCP pool (CIDR)<input value={sim.dhcpPool} onChange={(e) => sim.setDhcpPool(e.target.value)} /></label>
        )}
        <label>
          Failure scenario
          <select
            value={failureScenario}
            onChange={(e) => {
              setFailureScenario(e.target.value);
              setFailureLinkId("");
              setFailureDeviceId("");
            }}
          >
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
            <select value={failureDeviceId} onChange={(e) => setFailureDeviceId(e.target.value)}>
              <option value="">Select router</option>
              {routerDevices.map((d) => (
                <option key={d.device_id} value={d.device_id}>{d.name} · {d.device_type}</option>
              ))}
            </select>
          </label>
        ) : (
          <label>
            Target link
            <select value={failureLinkId} onChange={(e) => setFailureLinkId(e.target.value)}>
              <option value="">Automatic link selection</option>
              {links.map((l) => (
                <option key={l.id} value={l.id}>{l.source} → {l.target}</option>
              ))}
            </select>
          </label>
        )}
        <label>
          Source device
          <select value={sim.sourceId} onChange={(e) => sim.setSourceId(e.target.value)} required>
            <option value="">Select a source</option>
            {devices.map((d) => (
              <option key={d.device_id} value={d.device_id}>{d.name} · {d.ip_address || "IP not configured"}</option>
            ))}
          </select>
        </label>
        <label>
          Destination device
          <select value={sim.destinationId} onChange={(e) => sim.setDestinationId(e.target.value)} required>
            <option value="">Select a destination</option>
            {devices.map((d) => (
              <option key={d.device_id} value={d.device_id}>{d.name} · {d.ip_address || "IP not configured"}</option>
            ))}
          </select>
        </label>
        <label>
          Packets
          <input type="number" min="1" max="20" value={sim.packetCount} onChange={(e) => sim.setPacketCount(e.target.value)} />
        </label>
        <label>
          Packet size (bytes)
          <input type="number" min="1" max="65535" value={sim.packetSize} onChange={(e) => sim.setPacketSize(e.target.value)} />
        </label>
        <label>
          TTL
          <input type="number" min="1" max="255" value={sim.ttl} onChange={(e) => sim.setTtl(e.target.value)} />
        </label>
        <label>
          Speed
          <select
            value={sim.speed}
            onChange={(e) => {
              const nextSpeed = Number(e.target.value);
              if (sim.activeRun) sim.controlSimulation("speed", nextSpeed);
              else sim.setSpeed(nextSpeed);
            }}
          >
            {SPEED_PRESETS.map((preset) => (
              <option key={preset.value} value={preset.value}>{preset.label}</option>
            ))}
          </select>
        </label>
        <div className="packet-simulation-actions">
          <button type="submit" disabled={!sim.canStart || busy}>{sim.running ? "Starting…" : "Start simulation"}</button>
          <button type="button" className="secondary" disabled={sim.run?.status !== "RUNNING"} onClick={() => sim.controlSimulation("pause")}>Pause</button>
          <button type="button" className="secondary" disabled={sim.run?.status !== "PAUSED"} onClick={() => sim.controlSimulation("resume")}>Resume</button>
          <button type="button" className="secondary" disabled={sim.run?.status !== "PAUSED"} onClick={() => sim.controlSimulation("step")}>Step event</button>
          <button type="button" className="secondary danger" disabled={!sim.activeRun || sim.run?.status === "STOPPING"} onClick={() => sim.controlSimulation("stop")}>Stop</button>
          <button type="button" className="secondary" disabled={!sim.lastRequest || sim.activeRun || busy} onClick={sim.replaySimulation}>Replay</button>
          {isAdmin && (
            <button type="button" className="danger" disabled={sim.running || busy} onClick={sim.resetScenario}>Reset scenario</button>
          )}
        </div>
      </form>

      <div className="packet-simulation-toolbar">
        <span className={`packet-run-status packet-run-status-${(sim.run?.status || "IDLE").toLowerCase()}`}>
          Simulation: {sim.run?.status || "IDLE"}
        </span>
        <span>{sim.run ? `${sim.run.event_sequence} ordered events` : "No active run"}</span>
        <button type="button" onClick={sim.reloadHistory} disabled={sim.running || sim.activeRun}>Reload history</button>
        <button
          type="button"
          className="secondary danger"
          onClick={() => sim.injectFailure({
            scenario: failureScenario,
            componentId: failureDeviceId,
            linkId: failureLinkId,
          })}
          disabled={sim.running || busy || (failureScenario === "ROUTER_FAILURE" && !failureDeviceId)}
        >
          Trigger {failureScenario.replaceAll("_", " ").toLowerCase()}
        </button>
        {selectedPacket && (
          <button type="button" onClick={() => sim.predictSelectedFlow(selectedPacket.packet_id)} disabled={sim.running || sim.activeRun}>
            Predict selected flow
          </button>
        )}
      </div>

      {devices.length < 2 && (
        <div className="packet-empty-state">Select a network topology from Demo Networks before running a packet simulation.</div>
      )}
      {devices.length > 1 && (!selectedSource?.ip_address || !selectedDestination?.ip_address) && (
        <div className="packet-empty-state">Both source and destination endpoints require valid IP addresses.</div>
      )}
      {sim.flowPrediction && (
        <div className="packet-empty-state">
          {sim.flowPrediction.supported
            ? `ML prediction: ${sim.flowPrediction.prediction.classification} · score ${sim.flowPrediction.prediction.anomaly_score}`
            : `Flow recorded; unsupported for model prediction: ${sim.flowPrediction.error}`}
        </div>
      )}

      <div className="packet-simulation-layout">
        <div className="packet-flow-panel">
          <NetworkCommandMap
            topology={topology}
            activePackets={sim.activeRunPackets}
            packetAnimations={sim.packetAnimations}
            packetPositions={sim.packetPositions}
            selectedPacketRoute={selectedPacket?.selected_route || selectedPacket?.forwarding_path || []}
            selectedId={selectedDeviceId}
            selectedLinkId={selectedLinkId}
            onSelect={setSelectedDeviceId}
            onSelectLink={setSelectedLinkId}
            isAdmin={isAdmin}
            busy={busy}
            onSetSource={sim.setSourceId}
            onSetDestination={sim.setDestinationId}
            onFailDevice={(deviceId) => sim.injectFailure({ scenario: "ROUTER_FAILURE", componentId: deviceId })}
            onFailLink={(linkId) => sim.injectFailure({ scenario: "LINK_FAILURE", linkId })}
            onOpenDemoSelector={onOpenDemoSelector}
          />
          {selectedPacket && (
            <p className="packet-route-summary">
              {(selectedPacket.selected_route || selectedPacket.forwarding_path).length
                ? (selectedPacket.selected_route || selectedPacket.forwarding_path).map((id) => deviceById[id]?.name || id).join(" → ")
                : "No forwarding path available."}
            </p>
          )}
        </div>

        <article className="command-panel packet-results-panel">
          <header>
            <div><p>Persisted engine results</p><h3>Packet status</h3></div>
            <button type="button" className="packet-history-button" onClick={sim.reloadHistory}>Refresh</button>
          </header>
          {sim.packets.length ? (
            <>
              <div className="packet-result-list" role="list" aria-label="Packet simulation results">
                {sim.packets.map((packet) => (
                  <button
                    type="button"
                    role="listitem"
                    key={packet.packet_id}
                    className={`packet-result-item ${packet.packet_id === selectedPacket?.packet_id ? "selected" : ""}`}
                    onClick={() => sim.setSelectedPacketId(packet.packet_id)}
                  >
                    <span><strong>{packet.packet_id.slice(0, 10)}</strong><small>{packet.protocol} · {packet.packet_size} B</small></span>
                    <span className={`packet-status packet-status-${String(packet.status || "").toLowerCase()}`}>{statusLabel(packet.status)}</span>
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
                    <div><dt>Current hop</dt><dd>{selectedPacket.current_hop ?? "—"}</dd></div>
                    <div><dt>Next hop</dt><dd>{deviceById[selectedPacket.next_hop]?.name || selectedPacket.next_hop || "—"}</dd></div>
                    <div><dt>Current status</dt><dd>{statusLabel(selectedPacket.status)}</dd></div>
                    <div><dt>Created</dt><dd>{formatTime(selectedPacket.started_at)}</dd></div>
                    <div><dt>Completed</dt><dd>{formatTime(selectedPacket.completed_at)}</dd></div>
                    <div><dt>Drop reason</dt><dd>{selectedPacket.drop_reason || "—"}</dd></div>
                  </dl>
                  <h4>Simulation event timeline</h4>
                  <ol className="packet-event-timeline">
                    {(sim.run?.simulation_id === selectedPacket.simulation_id
                      ? sim.simulationEvents.filter((event) => event.packet_id === selectedPacket.packet_id)
                      : selectedPacket.events || []).map((event) => (
                      <li key={`${selectedPacket.packet_id}-${event.sequence}`}>
                        <time>{formatTime(event.timestamp || event.occurred_at)}</time>
                        <span>
                          <strong>{event.message}</strong>
                          <small>{event.event_type.replaceAll("_", " ")} · {event.status}{event.device_id ? ` · ${deviceById[event.device_id]?.name || event.device_id}` : ""}</small>
                        </span>
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </>
          ) : (
            <div className="packet-empty-state">No packet simulation results recorded for this topology yet.</div>
          )}
        </article>
      </div>
    </section>
  );
}
