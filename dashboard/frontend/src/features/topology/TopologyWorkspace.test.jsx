// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthContext } from "../../auth/AuthContext";
import TopologyWorkspace from "./TopologyWorkspace";

vi.mock("@xyflow/react", () => ({
  Background: () => null,
  Controls: () => null,
  MarkerType: { ArrowClosed: "arrow" },
  MiniMap: () => null,
  ReactFlow: () => null,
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
});
