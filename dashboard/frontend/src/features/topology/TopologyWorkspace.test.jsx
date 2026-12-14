// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthContext } from "../../auth/AuthContext";
import TopologyWorkspace from "./TopologyWorkspace";

vi.mock("@xyflow/react", () => ({
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  ReactFlow: ({ nodes, edges, forceColorMode, onNodesChange, onEdgesChange }) => (
    <div>
      <button
        type="button"
        onClick={() => onNodesChange({
          applyTo: (current) => current.map((node) => ({
            ...node,
            position: { ...node.position, x: 40 },
          })),
        })}
      >
        Apply node change
      </button>
      <button
        type="button"
        onClick={() => onEdgesChange({
          applyTo: (current) => current.map((edge) => ({ ...edge, selected: true })),
        })}
      >
        Apply edge change
      </button>
      <output data-testid="node-position">{nodes[0]?.position.x}</output>
      <output data-testid="edge-label">{edges[0]?.label}</output>
      <output data-testid="edge-color">{edges[0]?.style.stroke}</output>
      <output data-testid="flow-color-mode">{forceColorMode}</output>
      <output data-testid="edge-selection">{String(edges[0]?.selected || false)}</output>
    </div>
  ),
}));

function jsonResponse(data, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("TopologyWorkspace history controls", () => {
  it("sends undo and redo with the loaded topology version", async () => {
    let version = "version-1";
    let history = { can_undo: true, can_redo: false };
    const fetchMock = vi.fn(async (url, options = {}) => {
      if (url === "/api/topology") {
        return jsonResponse({
          devices: [],
          links: [],
          routing_tables: [],
          version,
          history,
        });
      }
      if (url === "/api/topology/snapshots") return jsonResponse({ snapshots: [] });
      if (url === "/api/topology/undo") {
        version = "version-2";
        history = { can_undo: false, can_redo: true };
        return jsonResponse({ undo: true, version, history });
      }
      if (url === "/api/topology/redo") {
        version = "version-3";
        history = { can_undo: true, can_redo: false };
        return jsonResponse({ redo: true, version, history });
      }
      throw new Error(`Unexpected request: ${options.method || "GET"} ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <AuthContext.Provider value={{ csrfToken: "test-csrf" }}>
        <TopologyWorkspace isAdmin />
      </AuthContext.Provider>,
    );

    const undo = await screen.findByRole("button", { name: "Undo topology change" });
    await waitFor(() => expect(undo.disabled).toBe(false));
    fireEvent.click(undo);
    const redo = await screen.findByRole("button", { name: "Redo topology change" });
    await waitFor(() => expect(redo.disabled).toBe(false));
    fireEvent.click(redo);

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/topology/undo",
        expect.objectContaining({
          method: "POST",
          headers: expect.objectContaining({
            "X-CSRF-Token": "test-csrf",
            "If-Match": "version-1",
          }),
        }),
      );
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/topology/redo",
        expect.objectContaining({
          method: "POST",
          headers: expect.objectContaining({
            "X-CSRF-Token": "test-csrf",
            "If-Match": "version-2",
          }),
        }),
      );
    });

  });

  it("applies XYFlow v13 node and edge change sets", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url) => {
      if (url === "/api/topology") {
        return jsonResponse({
          devices: [
            {
              id: 1,
              device_id: "router-a",
              name: "Router A",
              device_type: "ROUTER",
              status: "HEALTHY",
              position: { x: 10, y: 20 },
              properties: {},
            },
            {
              id: 2,
              device_id: "host-b",
              name: "Host B",
              device_type: "HOST",
              status: "HEALTHY",
              position: { x: 200, y: 20 },
              properties: {},
            },
          ],
          links: [{
            id: 1,
            source: "router-a",
            target: "host-b",
            status: "HEALTHY",
            connection_type: "ETHERNET",
          }],
          routing_tables: [],
          version: "version-1",
        });
      }
      if (url === "/api/topology/snapshots") return jsonResponse({ snapshots: [] });
      throw new Error(`Unexpected request: ${url}`);
    }));

    render(
      <AuthContext.Provider value={{ csrfToken: "test-csrf" }}>
        <TopologyWorkspace isAdmin />
      </AuthContext.Provider>,
    );

    await waitFor(() => expect(screen.getByTestId("node-position").textContent).toBe("10"));
    expect(screen.getByTestId("edge-label").textContent).toBe("ETHERNET");
    expect(screen.getByTestId("edge-color").textContent).toBe("#1d4ed8");
    expect(screen.getByTestId("flow-color-mode").textContent).toBe("light");
    fireEvent.click(screen.getByRole("button", { name: "Apply node change" }));
    fireEvent.click(screen.getByRole("button", { name: "Apply edge change" }));

    await waitFor(() => {
      expect(screen.getByTestId("node-position").textContent).toBe("40");
      expect(screen.getByTestId("edge-selection").textContent).toBe("true");
    });
  });
});
