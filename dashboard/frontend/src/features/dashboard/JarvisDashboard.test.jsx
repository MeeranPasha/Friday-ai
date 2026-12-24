import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

describe("FRIDAY AI integrated dashboard", () => {
  it("uses the dynamic 3D NetworkCommandMap instead of FlatNetworkMap", () => {
    const source = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    expect(source).toContain("NetworkCommandMap");
    expect(source).not.toContain("FlatNetworkMap");
  });

  it("removes the old 2D topology builder and Threat Analysis completely", () => {
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const topology = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/topology/TopologyWorkspace.jsx"),
      "utf8",
    );
    const css = fs.readFileSync(
      path.resolve(process.cwd(), "src/styles/jarvis-dashboard.css"),
      "utf8",
    );
    const pkg = fs.readFileSync(
      path.resolve(process.cwd(), "package.json"),
      "utf8",
    );

    expect(pkg).not.toContain("@xyflow/react");
    expect(topology).not.toContain("Device library");
    expect(topology).not.toContain("application/friday-device");
    expect(topology).not.toContain("/api/topology/import");
    expect(topology).not.toContain("/api/topology/undo");
    expect(topology).not.toContain("/api/topology/snapshots");
    expect(topology).toContain("/api/topology/demos");
    expect(topology).toContain("DEMO NETWORKS");

    expect(dashboard.toLowerCase()).not.toContain("threat analysis");
    expect(dashboard).not.toContain("ICON.threat");
    expect(css).not.toContain(".a-threat");
  });

  it("displays backend-derived metrics and honest empty states without fake data", () => {
    const shell = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/DashboardShell.jsx"),
      "utf8",
    );
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    expect(shell).toContain("No alerts recorded.");
    expect(shell).toContain("No network incidents recorded.");
    expect(dashboard).toContain("No persisted alerts have been recorded.");
    expect(dashboard).toContain("No packet activity.");
    expect(dashboard).toContain("metrics?.total_devices");
    expect(dashboard).toContain("metrics?.packets_sent");
    expect(dashboard).toContain("metrics?.packets_delivered");
    expect(dashboard).toContain("metrics?.packets_dropped");
    expect(dashboard).not.toContain("SIMULATED FEED");
  });

  it("provides Command Center simulation controls and failure triggers", () => {
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const hook = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/usePacketSimulation.js"),
      "utf8",
    );
    expect(dashboard).toContain("SIMULATION &amp; FAILURE CONTROL DECK");
    expect(dashboard).toContain("START");
    expect(dashboard).toContain("PAUSE");
    expect(dashboard).toContain("RESUME");
    expect(dashboard).toContain("STEP");
    expect(dashboard).toContain("STOP");
    expect(dashboard).toContain("RESET");
    expect(dashboard).toContain("Trigger Failure");
    expect(hook).toContain('"/api/simulation/packets"');
    expect(hook).toContain('"/api/simulation/failure"');
    expect(hook).toContain('"/api/simulation/reset"');
    expect(hook).toContain('"simulation:event"');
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

  it("provides semantic Recorded Alerts category tabs backed by real alert filtering", () => {
    const dashboard = fs.readFileSync(
      path.resolve(process.cwd(), "src/features/dashboard/JarvisDashboard.jsx"),
      "utf8",
    );
    const css = fs.readFileSync(
      path.resolve(process.cwd(), "src/styles/jarvis-dashboard.css"),
      "utf8",
    );
    expect(dashboard).toContain("ALERT_CATEGORIES");
    expect(dashboard).toContain('"CRITICAL", "WARNING", "INFORMATIONAL", "RECOVERY", "RESOLVED"');
    expect(dashboard).toContain("function alertCategory(alert)");
    expect(dashboard).toContain("aria-selected=");
    expect(css).toContain(".alert-category-critical");
    expect(css).toContain(".alert-category-warning");
    expect(css).toContain(".alert-category-informational");
    expect(css).toContain(".alert-category-recovery");
    expect(css).toContain(".alert-category-resolved");
  });
});
