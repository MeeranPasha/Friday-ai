// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import TemplatesWorkspace from "./TemplatesWorkspace";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("TemplatesWorkspace", () => {
  it("renders built-in templates and loads a template without auto-starting", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, options) => {
      if (url === "/api/templates") {
        return new Response(
          JSON.stringify({
            templates: [
              {
                template_id: "tpl-router-failover",
                name: "Router Failure and Automatic Recovery",
                description: "Simulate router failover.",
                category: "Resilience",
                topology_ref: "redundant",
                simulation_type: "ROUTER_FAILURE_RECOVERY",
                is_builtin: true,
                owner: "FRIDAY System",
                device_count: 7,
                configuration: {
                  source_device_id: "ha",
                  destination_device_id: "hb",
                  protocol: "ICMP",
                },
                last_run: null,
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url === "/api/topology/demos") {
        return new Response(JSON.stringify({ demos: [{ id: "redundant", name: "Redundant Network" }] }), { status: 200 });
      }
      if (url === "/api/templates/tpl-router-failover/load" && options?.method === "POST") {
        return new Response(
          JSON.stringify({
            loaded: true,
            template: { template_id: "tpl-router-failover", name: "Router Failure and Automatic Recovery" },
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({}), { status: 404 });
    });

    const onLoadTemplate = vi.fn();
    render(
      <TemplatesWorkspace
        csrfToken="csrf-test"
        onLoadTemplate={onLoadTemplate}
        onRefresh={vi.fn()}
        onError={vi.fn()}
        onNotice={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Router Failure and Automatic Recovery")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Load" }));

    await waitFor(() => {
      expect(onLoadTemplate).toHaveBeenCalledTimes(1);
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/templates/tpl-router-failover/load",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
