export function findRenderedEdgePath(container, edgeId) {
  if (!container || edgeId == null) return null;
  const id = String(edgeId);
  const escapedId = window.CSS?.escape ? window.CSS.escape(id) : id.replace(/["\\]/g, "\\$&");
  const edge =
    container.querySelector(`[data-id="${escapedId}"]`)
    || container.querySelector(`[data-testid="rf__edge-${escapedId}"]`)
    || container.querySelector(`[id="react-flow__edge-${escapedId}"]`);
  const path =
    edge?.querySelector("path.react-flow__edge-path")
    || edge?.querySelector("path")
    || container.querySelector(`[data-id="${escapedId}"] path`);
  return path && typeof path.getTotalLength === "function" ? path : null;
}

export function positionAlongRenderedEdge(container, edgeId, progress, fromScreen, toScreen) {
  const path = findRenderedEdgePath(container, edgeId);
  if (!path) return null;
  const length = path.getTotalLength();
  if (!length) return null;
  const matrix = path.getScreenCTM?.();
  if (!matrix || typeof DOMPoint === "undefined") return null;

  const startPoint = path.getPointAtLength(0);
  const endPoint = path.getPointAtLength(length);
  const startScreen = new DOMPoint(startPoint.x, startPoint.y).matrixTransform(matrix);
  const endScreen = new DOMPoint(endPoint.x, endPoint.y).matrixTransform(matrix);

  let orientedProgress = progress;
  if (fromScreen) {
    const fromToStart = Math.hypot(fromScreen.x - startScreen.x, fromScreen.y - startScreen.y);
    const fromToEnd = Math.hypot(fromScreen.x - endScreen.x, fromScreen.y - endScreen.y);
    if (fromToEnd < fromToStart) orientedProgress = 1 - progress;
  }

  const point = path.getPointAtLength(length * orientedProgress);
  const screen = new DOMPoint(point.x, point.y).matrixTransform(matrix);
  const canvasRect = container.getBoundingClientRect();
  return { x: screen.x - canvasRect.left, y: screen.y - canvasRect.top };
}
