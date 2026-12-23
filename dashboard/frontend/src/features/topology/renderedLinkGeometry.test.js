// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { findRenderedEdgePath, positionAlongRenderedEdge } from "./renderedLinkGeometry";

describe("rendered link geometry", () => {
  it("resolves an exact React Flow edge path and returns null when it is unavailable", () => {
    document.body.innerHTML = `
      <div id="canvas">
        <div data-id="42"><svg><path class="react-flow__edge-path"></path></svg></div>
      </div>
    `;
    const canvas = document.querySelector("#canvas");
    const path = canvas.querySelector("path");
    path.getTotalLength = () => 100;
    path.getPointAtLength = (length) => ({ x: length, y: 0 });
    expect(findRenderedEdgePath(canvas, "42")).not.toBeNull();
    expect(findRenderedEdgePath(canvas, "404")).toBeNull();
  });

  it("does not synthesize a position when rendered geometry is unavailable", () => {
    document.body.innerHTML = '<div id="canvas"></div>';
    expect(
      positionAlongRenderedEdge(
        document.querySelector("#canvas"),
        "42",
        0.5,
        { x: 10, y: 10 },
        { x: 100, y: 100 },
      ),
    ).toBeNull();
  });
});
