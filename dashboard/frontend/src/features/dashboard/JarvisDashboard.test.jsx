import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";


describe("FRIDAY dashboard implementation", () => {
  it("uses the persisted FRIDAY topology in the replacement dashboard", () => {
    const source = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    expect(source).toContain("TopologyPreview");
    expect(source).toContain("topology?.devices");
    expect(source).not.toContain("const NODES = [");
  });

  it("displays backend ML and insufficient-data states", () => {
    const shell = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/DashboardShell.jsx"),
      "utf8",
    );
    expect(shell).toContain("MLAnalyticsView");
    expect(shell).toContain("INSUFFICIENT DATA");
    expect(shell).toContain("async function trainCICModel()");
  });

  it("uses explicit empty states and database-backed operational counters", () => {
    const shell = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/DashboardShell.jsx"),
      "utf8",
    );
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const topology = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/topology/TopologyWorkspace.jsx"),
      "utf8",
    );
    expect(shell).toContain("No alerts recorded.");
    expect(shell).toContain("No network incidents recorded.");
    expect(shell).toContain("No traffic observations with packet counts available.");
    expect(dashboard).toContain("metrics.detected_anomalies");
    expect(dashboard).toContain("trafficObservations.length");
    expect(dashboard).toContain("Network overview");
    expect(topology).toContain("Device library");
  });

  it("provides a native topology builder without external simulator controls", () => {
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const tokens = fs.readFileSync(
      path.resolve(process.cwd(), "src/styles/tokens.css"),
      "utf8",
    );
    const topology = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/topology/TopologyWorkspace.jsx"),
      "utf8",
    );
    expect(topology).not.toContain("/api/integrations/");
    expect(dashboard).not.toContain("EXTERNAL NETWORK SIMULATOR");
    expect(topology).toContain("application/friday-device");
    expect(topology).toContain("/api/topology/import");
    expect(topology).toContain("Connect devices by dragging between their handles.");
    expect(tokens).toContain("--color-bg-primary: #040814");
    expect(tokens).toContain("--color-bg: var(--color-bg-primary)");
  });

  it("exposes automatic and manual recovery controls in Recovery Management", () => {
    const shell = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/DashboardShell.jsx"),
      "utf8",
    );
    expect(shell).toContain("<h2>Automatic recovery</h2>");
    expect(shell).toContain("<h2>Manual recovery</h2>");
    expect(shell).toContain("Automatically resolve verified incidents");
    expect(shell).toContain("Verify recovery");
    expect(shell).toContain("Restore failed link");
    expect(shell).toContain("/api/topology/links/${link.id}/restore");
  });

  it("uses backend events for live ICMP playback and simulation controls", () => {
    const simulation = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/PacketSimulationView.jsx"),
      "utf8",
    );
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    expect(simulation).toContain('"/api/simulation/packets"');
    expect(simulation).toContain("Simulation event timeline");
    expect(simulation).toContain('"simulation:event"');
    expect(simulation).toContain("LINK_TRANSMISSION_STARTED");
    expect(simulation).toContain("Step event");
    expect(simulation).toContain("controlSimulation(\"pause\")");
    expect(dashboard).toContain('label: "Packet Simulation"');
  });

  it("uses persisted alerts in the replacement dashboard", () => {
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const css = fs.readFileSync(
      path.resolve(process.cwd(), "src/styles/jarvis-dashboard.css"),
      "utf8",
    );
    expect(dashboard).toContain("function ActivityPanel");
    expect(dashboard).toContain("No persisted alerts are available.");
    expect(dashboard).toContain("Recent alerts");
    expect(css).toContain(".friday-activity");
  });

  it("provides a topology packet tool with source, destination and backend event animation", () => {
    const topology = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/topology/TopologyWorkspace.jsx"),
      "utf8",
    );
    const css = fs.readFileSync(
      path.resolve(process.cwd(), "src/styles/topology.css"),
      "utf8",
    );
    expect(topology).toContain("Create Packet");
    expect(topology).toContain("PacketEnvelopeIcon");
    expect(topology).not.toContain('aria-hidden="true">✉');
    expect(topology).toContain("waiting-source");
    expect(topology).toContain("packetSourceId");
    expect(topology).toContain("packetDestinationId");
    expect(topology).toContain("/api/simulation/packets");
    expect(topology).toContain("simulation:event");
    expect(topology).toContain("LINK_TRANSMISSION_STARTED");
    expect(topology).toContain("Test 100% packet loss");
    expect(topology).toContain("Restore packet loss");
    expect(topology).toContain('"PACKET_DROPPED", "PACKET_FAILED", "PACKET_CANCELLED", "PACKET_DELIVERED"');
    expect(css).toContain(".topology-packet-marker");
  });
});
