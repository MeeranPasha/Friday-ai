// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TopologyWorkspace from "./TopologyWorkspace";

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  };
}

const DEMOS = [
  { id: "basic-office", name: "Basic Office Network", network_type: "Redundant Switch LAN", description: "Office LAN", device_count: 4, link_count: 4 },
  { id: "redundant", name: "Redundant Network", network_type: "Redundant Dual-Router", description: "Redundant routers", device_count: 7, link_count: 8 },
  { id: "enterprise-office", name: "Enterprise Office Network", network_type: "Enterprise Multi-Subnet LAN", description: "Enterprise LAN", device_count: 7, link_count: 6 },
  { id: "college-campus", name: "College Campus Network", network_type: "Campus Distribution", description: "Campus network", device_count: 6, link_count: 5 },
  { id: "data-center", name: "Advanced Data Center Network", network_type: "Spine-Leaf Data Center", description: "Spine-leaf", device_count: 7, link_count: 7 },
];

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("TopologyWorkspace Demo Networks", () => {
  it("lists all five demo topologies and loads a selected topology from the backend", async () => {
    const fetchMock = vi.fn(async (url, options = {}) => {
      if (url === "/api/topology/demos") {
        return jsonResponse({ demos: DEMOS });
      }
      if (url === "/api/topology/demos/redundant/load" && options.method === "POST") {
        return jsonResponse({
          demo: DEMOS[1],
          active_network: { network_id: "demo:redundant", template_id: "redundant", name: "Redundant Network" },
          topology: {
            devices: [{ device_id: "ha", name: "Host A", device_type: "HOST", status: "HEALTHY" }],
            links: [],
            version: "abc12345",
          },
          readiness: { ready: true, issues: [] },
        });
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const onTopologyLoaded = vi.fn();
    render(
      <TopologyWorkspace
        isAdmin
        csrfToken="csrf-token-1"
        topology={{ devices: [], links: [] }}
        onTopologyLoaded={onTopologyLoaded}
      />,
    );

    const selector = await screen.findByLabelText("Load a functional demonstration");
    expect(screen.getByText("Basic Office Network", { selector: "h3" })).toBeTruthy();
    expect(screen.getByText("College Campus Network", { selector: "h3" })).toBeTruthy();
    expect(screen.getByText("Advanced Data Center Network", { selector: "h3" })).toBeTruthy();
    expect(screen.queryByText("Device library")).toBeNull();
    expect(screen.queryByText("Import topology JSON")).toBeNull();

    fireEvent.change(selector, { target: { value: "redundant" } });
    fireEvent.click(screen.getByRole("button", { name: "Load demo topology" }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/topology/demos/redundant/load",
        expect.objectContaining({
          method: "POST",
          headers: { "X-CSRF-Token": "csrf-token-1" },
        }),
      );
      expect(onTopologyLoaded).toHaveBeenCalledTimes(1);
    });
    expect(await screen.findByText(/Loaded Redundant Network/)).toBeTruthy();
  });
});
