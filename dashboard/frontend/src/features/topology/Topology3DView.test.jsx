// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import Topology3DView from "./Topology3DView";

afterEach(() => {
  cleanup();
});

describe("Topology3DView", () => {
  it("renders device inspector and graceful fallback when WebGL is unavailable", () => {
    const topology = {
      devices: [
        {
          device_id: "ra",
          name: "Router A",
          device_type: "ROUTER",
          ip_address: "192.168.1.1/24",
          status: "HEALTHY",
          properties: {
            interfaces: [{ name: "Gi0-1", ip_address: "10.0.12.1/30" }],
          },
        },
        {
          device_id: "rb",
          name: "Router B",
          device_type: "ROUTER",
          ip_address: "192.168.2.1/24",
          status: "FAILURE_CONFIRMED",
          properties: {},
        },
      ],
      links: [{ id: 1, source: "ra", target: "rb", status: "HEALTHY" }],
      active_route: ["ra", "rb"],
    };

    render(<Topology3DView topology={topology} incidents={[]} />);
    expect(screen.getByText("3D TOPOLOGY ENGINE")).toBeTruthy();
    expect(screen.getByText("2 DEVICES / 1 LINKS")).toBeTruthy();
    expect(screen.getByText("Router A")).toBeTruthy();
    expect(screen.getByText("Gi0-1")).toBeTruthy();
  });
});
