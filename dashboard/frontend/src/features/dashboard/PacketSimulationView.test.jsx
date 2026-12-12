// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthContext } from "../../auth/AuthContext";
import PacketSimulationView from "./PacketSimulationView";

vi.mock("@xyflow/react", () => ({
  Background: () => null,
  Controls: () => null,
  MarkerType: { ArrowClosed: "arrow" },
  ReactFlow: ({ nodes, edges }) => (
    <div data-testid="flow">
      {nodes.map((node) => (
        <div
          key={node.id}
          data-testid={`flow-node-${node.id}`}
          className={node.className}
          data-position={JSON.stringify(node.position)}
        >
          {node.data.label}
        </div>
      ))}
      {edges.map((edge) => (
        <div key={edge.id} data-testid={`flow-edge-${edge.id}`} data-stroke={edge.style.stroke} />
      ))}
    </div>
  ),
}));

function createSocket() {
  const handlers = new Map();
  return {
    connected: true,
    handlers,
    on: vi.fn((name, handler) => {
      handlers.set(name, [...(handlers.get(name) || []), handler]);
    }),
    off: vi.fn((name, handler) => {
      handlers.set(name, (handlers.get(name) || []).filter((item) => item !== handler));
    }),
    emit: vi.fn((name, payload, acknowledge) => {
      if (name === "simulation:subscribe") acknowledge({ ok: true, event_sequence: 0 });
    }),
    dispatch(name, payload) {
      (handlers.get(name) || []).forEach((handler) => handler(payload));
    },
  };
}

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  };
}

const topology = {
  devices: [
    { device_id: "host-a", name: "Host A", device_type: "HOST", status: "HEALTHY", ip_address: "192.0.2.1" },
    { device_id: "host-b", name: "Host B", device_type: "HOST", status: "HEALTHY", ip_address: "192.0.2.2" },
  ],
  links: [{ id: "link-1", source: "host-a", target: "host-b", latency_ms: 20 }],
};

function setup() {
  const socket = createSocket();
  let runStatus = "PAUSED";
  const packet = {
    packet_id: "packet-123456",
    simulation_id: "simulation-1",
    source_device_id: "host-a",
    destination_device_id: "host-b",
    source_ip: "192.0.2.1",
    destination_ip: "192.0.2.2",
    protocol: "ICMP",
    packet_size: 64,
    initial_ttl: 64,
    remaining_ttl: 64,
    status: "QUEUED",
    forwarding_path: [],
    selected_route: [],
    latency_ms: 0,
    events: [],
  };
  const fetchMock = vi.fn(async (url, options = {}) => {
    const path = String(url);
    if (path === "/api/simulation/packets?limit=25") return jsonResponse({ packets: [] });
    if (path === "/api/simulation/packets" && options.method === "POST") {
      const request = JSON.parse(options.body);
      expect(request.execution_mode).toBe("live");
      return jsonResponse({
        simulation_id: "simulation-1",
        run: { simulation_id: "simulation-1", status: runStatus, event_sequence: 0 },
        packets: [packet],
      }, 202);
    }
    if (path === "/api/simulation/runs/simulation-1") {
      return jsonResponse({
        run: { simulation_id: "simulation-1", status: runStatus, event_sequence: 0 },
        packets: [{ ...packet }],
      });
    }
    if (path.startsWith("/api/simulation/runs/simulation-1/events?")) {
      return jsonResponse({ events: [], has_more: false });
    }
    const control = path.match(/\/api\/simulation\/runs\/simulation-1\/(pause|resume|step|stop)$/);
    if (control) {
      runStatus = {
        pause: "PAUSED",
        resume: "RUNNING",
        step: "STEPPING",
        stop: "STOPPING",
      }[control[1]];
      return jsonResponse({
        run: { simulation_id: "simulation-1", status: runStatus, event_sequence: 0 },
      });
    }
    throw new Error(`Unexpected request: ${options.method || "GET"} ${path}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  const props = {
    topology,
    csrfToken: "test-csrf-token",
    busy: false,
    onRefresh: vi.fn(),
    onError: vi.fn(),
    onNotice: vi.fn(),
  };
  render(
    <AuthContext.Provider value={{ realtimeSocket: socket, user: { username: "tester" } }}>
      <PacketSimulationView {...props} />
    </AuthContext.Provider>,
  );
  return { socket, fetchMock };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("PacketSimulationView", () => {
  it("uses backend events to select the route and move packet state", async () => {
    const { socket, fetchMock } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Start simulation" }));

    await screen.findByText("Simulation: PAUSED");
    await waitFor(() => expect(socket.handlers.get("simulation:event")).toBeDefined());
    const event = (sequence, eventType, status, deviceId, details = {}) => ({
      event_id: `event-${sequence}`,
      simulation_id: "simulation-1",
      packet_id: "packet-123456",
      sequence,
      event_type: eventType,
      status,
      device_id: deviceId,
      message: eventType,
      details,
      timestamp: "2025-01-01T00:00:00Z",
    });

    socket.dispatch("simulation:event", event(1, "PACKET_CREATED", "CREATED", "host-a"));
    socket.dispatch("simulation:event", event(2, "ROUTE_LOOKUP", "PROCESSING", "host-a", {
      selected_route: ["host-a", "host-b"],
    }));
    socket.dispatch("simulation:event", event(3, "LINK_TRANSMISSION_STARTED", "IN_PROGRESS", "host-a", {
      from_device_id: "host-a",
      to_device_id: "host-b",
      interface_id: "eth0",
      playback_delay_ms: 500,
    }));

    await waitFor(() => {
      expect(screen.getByTestId("flow-edge-link-1").getAttribute("data-stroke")).toBe("#2563eb");
      expect(screen.getByTestId("flow-node-packet:packet-123456")).toBeTruthy();
      expect(screen.getByText("LINK TRANSMISSION STARTED · IN_PROGRESS · Host A")).toBeTruthy();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/simulation/packets",
      expect.objectContaining({ method: "POST" }),
    );

    socket.dispatch("simulation:event", event(4, "PACKET_DELIVERED", "DELIVERED", "host-b"));
    await waitFor(() => expect(screen.getAllByText("SUCCESS").length).toBeGreaterThan(0));
    expect(screen.getByText("PACKET DELIVERED")).toBeTruthy();
  });

  it("sends pause, step, and resume to the backend control API", async () => {
    const { fetchMock } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Start simulation" }));
    await screen.findByRole("button", { name: "Step event" });

    fireEvent.click(screen.getByRole("button", { name: "Resume" }));
    await screen.findByRole("button", { name: "Pause" });
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await screen.findByRole("button", { name: "Step event" });
    fireEvent.click(screen.getByRole("button", { name: "Step event" }));
    await screen.findByText("Simulation: STEPPING");

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(expect.arrayContaining([
      "/api/simulation/runs/simulation-1/resume",
      "/api/simulation/runs/simulation-1/pause",
      "/api/simulation/runs/simulation-1/step",
    ]));
  });
});
