import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";


describe("FRIDAY dashboard implementation", () => {
  it("uses a flat operational topology instead of a 3D core", () => {
    const source = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    expect(source).toContain("FlatNetworkMap");
    expect(source).not.toContain("<NetworkMap topology=");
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
    expect(shell).toContain("No packet events available.");
    expect(dashboard).toContain("metrics?.packet_event_count");
    expect(dashboard).toContain("metrics?.traffic_observation_count");
    expect(dashboard).toContain("metrics?.detected_anomalies ?? \"—\"");
    expect(topology).toContain("No network topology imported");
  });

  it("includes Cisco controls in topology and the premium palette", () => {
    const shell = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/DashboardShell.jsx"),
      "utf8",
    );
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const tokens = fs.readFileSync(
      path.resolve(process.cwd(), "src/styles/tokens.css"),
      "utf8",
    );
    expect(shell).not.toContain('packet-tracer" ?');
    expect(dashboard).not.toContain('section="packet-tracer"');
    const topology = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/topology/TopologyWorkspace.jsx"),
      "utf8",
    );
    expect(topology).toContain("Open Cisco Packet Tracer");
    expect(topology).toContain("Import Cisco file");
    expect(topology).not.toContain("Device Library");
    expect(tokens).toContain("--color-bg: #080D19");
  });
});
