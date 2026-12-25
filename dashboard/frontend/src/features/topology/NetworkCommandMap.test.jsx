// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { NetworkCommandMap, normalizeTopologyFor3D } from "./NetworkCommandMap";

afterEach(() => {
  cleanup();
});

describe("NetworkCommandMap", () => {
  it("generates dynamic 3D layout and device types for backend topologies", () => {
    const redundant = {
      active_network: { network_id: "demo:redundant", name: "Redundant Network", network_type: "Redundant Dual-Router" },
      version: "v12345678",
      devices: [
        { device_id: "ha", name: "Host A", device_type: "HOST", status: "HEALTHY", ip_address: "192.168.1.10/24" },
        { device_id: "sa", name: "Switch A", device_type: "SWITCH", status: "HEALTHY", ip_address: "192.168.1.2/24" },
        { device_id: "ra", name: "Router A", device_type: "ROUTER", status: "HEALTHY", ip_address: "192.168.1.1/24" },
        { device_id: "rb", name: "Router B", device_type: "ROUTER", status: "FAILURE_CONFIRMED", ip_address: "192.168.2.1/24" },
        { device_id: "rc", name: "Router C", device_type: "ROUTER", status: "HEALTHY", ip_address: "10.0.13.2/30" },
        { device_id: "sb", name: "Switch B", device_type: "SWITCH", status: "HEALTHY", ip_address: "192.168.2.2/24" },
        { device_id: "hb", name: "Host B", device_type: "HOST", status: "HEALTHY", ip_address: "192.168.2.10/24" },
      ],
      links: [
        { id: 1, source: "ha", target: "sa", status: "HEALTHY", administrative_state: "UP", weight: 1 },
        { id: 2, source: "sa", target: "ra", status: "HEALTHY", administrative_state: "UP", weight: 1 },
        { id: 3, source: "ra", target: "rb", status: "FAILURE_CONFIRMED", administrative_state: "SHUTDOWN", weight: 1 },
        { id: 4, source: "ra", target: "rc", status: "HEALTHY", administrative_state: "UP", weight: 1 },
        { id: 5, source: "rc", target: "sb", status: "HEALTHY", administrative_state: "UP", weight: 1 },
        { id: 6, source: "rb", target: "sb", status: "FAILURE_CONFIRMED", administrative_state: "SHUTDOWN", weight: 1 },
        { id: 7, source: "sb", target: "hb", status: "HEALTHY", administrative_state: "UP", weight: 1 },
      ],
      primary_route: ["ha", "sa", "ra", "rb", "sb", "hb"],
      active_route: ["ha", "sa", "ra", "rc", "sb", "hb"],
    };

    const normalized = normalizeTopologyFor3D(redundant);
    expect(normalized.nodes).toHaveLength(7);
    expect(normalized.links).toHaveLength(7);
    expect(normalized.nodeById.rb.status).toBe("failed");
    expect(normalized.nodeById.ra.type).toBe("router");
    expect(normalized.nodeById.sa.type).toBe("switch");
    expect(normalized.links.find((l) => l.a === "ra" && l.b === "rb").status).toBe("down");
    expect(normalized.links.find((l) => l.a === "ra" && l.b === "rc").status).toBe("backup");

    // Ensure no two nodes overlap at identical coordinates
    const coords = new Set(normalized.nodes.map((n) => `${n.x},${n.z}`));
    expect(coords.size).toBe(7);

    render(<NetworkCommandMap topology={redundant} />);
    expect(screen.getByText(/REDUNDANT NETWORK/)).toBeTruthy();
    expect(screen.getByText("7 DEVICES · 7 LINKS")).toBeTruthy();
  });

  it("renders an honest empty state when no topology is selected", () => {
    render(<NetworkCommandMap topology={{ devices: [], links: [] }} />);
    expect(screen.getByText("No active network topology selected")).toBeTruthy();
  });

  it("toggles immersive fullscreen mode cleanly", () => {
    const { container } = render(<NetworkCommandMap topology={{ devices: [], links: [] }} />);
    const enterBtn = screen.getByRole("button", { name: /Enter fullscreen Command Map/i });
    expect(enterBtn.className).toContain("cbtn-pill");
    fireEvent.click(enterBtn);
    expect(container.querySelector("#sec-map").className).toContain("map-panel--fullscreen");
    const exitBtn = screen.getByRole("button", { name: /Exit fullscreen Command Map/i });
    fireEvent.click(exitBtn);
    expect(container.querySelector("#sec-map").className).not.toContain("map-panel--fullscreen");
  });
});
