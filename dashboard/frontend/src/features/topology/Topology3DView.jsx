import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import "../../styles/topology-3d.css";

const FAILED_STATES = new Set([
  "OFFLINE",
  "FAILED",
  "FAILURE_CONFIRMED",
  "RECOVERY_FAILED",
  "UNRESOLVED",
]);

function statusColorHex(status) {
  const normalized = String(status || "UNKNOWN").toUpperCase();
  if (FAILED_STATES.has(normalized)) return 0xef4444;
  if (normalized === "DEGRADED") return 0xf59e0b;
  if (normalized === "RECOVERING") return 0x8b5cf6;
  if (normalized === "HEALTHY" || normalized === "RECOVERED") return 0x10b981;
  return 0x64748b;
}

function isWebGLAvailable() {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(
      window.WebGLRenderingContext
        && (canvas.getContext("webgl2") || canvas.getContext("webgl")),
    );
  } catch {
    return false;
  }
}

function createDeviceGroup(device, position, isSelected) {
  const group = new THREE.Group();
  group.position.set(position.x, position.y, position.z);
  group.userData = { deviceId: device.device_id };

  const type = String(device.device_type || "HOST").toUpperCase();
  const statusHex = statusColorHex(device.status);
  const failed = FAILED_STATES.has(String(device.status || "").toUpperCase());

  const bodyMat = new THREE.MeshStandardMaterial({
    color: failed ? 0x450a0a : 0x0f1f3d,
    emissive: failed ? 0x7f1d1d : 0x071327,
    emissiveIntensity: failed ? 0.55 : 0.35,
    roughness: 0.35,
    metalness: 0.65,
  });
  const accentMat = new THREE.MeshStandardMaterial({
    color: statusHex,
    emissive: statusHex,
    emissiveIntensity: failed ? 0.85 : 0.6,
    roughness: 0.25,
    metalness: 0.3,
  });

  if (type.includes("ROUTER") || type === "GATEWAY") {
    const chassis = new THREE.Mesh(new THREE.CylinderGeometry(1.15, 1.25, 0.72, 24), bodyMat);
    chassis.position.y = 0.36;
    const ring = new THREE.Mesh(new THREE.TorusGeometry(1.05, 0.08, 12, 32), accentMat);
    ring.rotation.x = Math.PI / 2;
    ring.position.y = 0.74;
    group.add(chassis, ring);
  } else if (type.includes("SWITCH") || type === "HUB" || type === "BRIDGE") {
    const chassis = new THREE.Mesh(new THREE.BoxGeometry(2.3, 0.5, 1.5), bodyMat);
    chassis.position.y = 0.25;
    const bar = new THREE.Mesh(new THREE.BoxGeometry(1.9, 0.1, 0.12), accentMat);
    bar.position.set(0, 0.34, 0.74);
    group.add(chassis, bar);
  } else if (type.includes("SERVER")) {
    const tower = new THREE.Mesh(new THREE.BoxGeometry(1.25, 2.2, 1.25), bodyMat);
    tower.position.y = 1.1;
    const strip = new THREE.Mesh(new THREE.BoxGeometry(0.14, 1.8, 0.1), accentMat);
    strip.position.set(0, 1.1, 0.63);
    group.add(tower, strip);
  } else if (type.includes("FIREWALL") || type === "IDS" || type === "IPS") {
    const wall = new THREE.Mesh(new THREE.BoxGeometry(1.8, 1.6, 0.7), bodyMat);
    wall.position.y = 0.8;
    const core = new THREE.Mesh(new THREE.OctahedronGeometry(0.45, 0), accentMat);
    core.position.set(0, 1.85, 0);
    group.add(wall, core);
  } else if (type.includes("ACCESS_POINT")) {
    const dome = new THREE.Mesh(new THREE.SphereGeometry(0.85, 20, 12, 0, Math.PI * 2, 0, Math.PI / 2), bodyMat);
    dome.position.y = 0.1;
    const beacon = new THREE.Mesh(new THREE.CylinderGeometry(0.06, 0.06, 1.0, 10), accentMat);
    beacon.position.y = 0.9;
    group.add(dome, beacon);
  } else {
    // Desktop / Laptop / Host
    const base = new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.32, 1.1), bodyMat);
    base.position.y = 0.16;
    const screen = new THREE.Mesh(new THREE.BoxGeometry(1.35, 0.95, 0.12), bodyMat);
    screen.position.set(0, 0.75, -0.36);
    const bezel = new THREE.Mesh(new THREE.BoxGeometry(1.18, 0.76, 0.04), accentMat);
    bezel.position.set(0, 0.75, -0.28);
    group.add(base, screen, bezel);
  }

  if (isSelected) {
    const selectMat = new THREE.MeshBasicMaterial({
      color: 0x22d3ee,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.85,
    });
    const selector = new THREE.Mesh(new THREE.RingGeometry(1.55, 1.78, 36), selectMat);
    selector.rotation.x = -Math.PI / 2;
    selector.position.y = 0.04;
    group.add(selector);
  }

  return group;
}

export default function Topology3DView({
  topology,
  incidents = [],
  onSelectDevice,
}) {
  const containerRef = useRef(null);
  const sceneStateRef = useRef(null);
  const [selectedId, setSelectedId] = useState("");
  const [webglReady] = useState(() => isWebGLAvailable());

  const devices = topology?.devices || [];
  const links = topology?.links || [];

  const positionsById = useMemo(() => {
    const map = {};
    const count = Math.max(1, devices.length);
    devices.forEach((device, index) => {
      const pos = device.position || {};
      if (Number.isFinite(pos.x) && Number.isFinite(pos.y) && (pos.x !== 0 || pos.y !== 0)) {
        map[device.device_id] = new THREE.Vector3(
          (pos.x - 360) / 36,
          0,
          (pos.y - 220) / 36,
        );
      } else {
        const cols = Math.ceil(Math.sqrt(count));
        const col = index % cols;
        const row = Math.floor(index / cols);
        map[device.device_id] = new THREE.Vector3(
          (col - (cols - 1) / 2) * 5.2,
          0,
          (row - (Math.ceil(count / cols) - 1) / 2) * 5.2,
        );
      }
    });
    return map;
  }, [devices]);

  const selectedDevice = useMemo(
    () => devices.find((d) => d.device_id === selectedId) || devices[0] || null,
    [devices, selectedId],
  );

  const deviceLinks = useMemo(() => {
    if (!selectedDevice) return [];
    return links.filter(
      (l) => l.source === selectedDevice.device_id || l.target === selectedDevice.device_id,
    );
  }, [links, selectedDevice]);

  const connectedDevices = useMemo(() => {
    if (!selectedDevice) return [];
    const byId = Object.fromEntries(devices.map((d) => [d.device_id, d]));
    return deviceLinks.map((l) => {
      const peerId = l.source === selectedDevice.device_id ? l.target : l.source;
      return byId[peerId] || { device_id: peerId, name: peerId, status: "UNKNOWN" };
    });
  }, [deviceLinks, devices, selectedDevice]);

  const deviceIncidents = useMemo(() => {
    if (!selectedDevice) return [];
    return incidents.filter((inc) => inc.affected_component_id === selectedDevice.device_id);
  }, [incidents, selectedDevice]);

  const fitCamera = useCallback(() => {
    const state = sceneStateRef.current;
    if (!state) return;
    const pts = Object.values(positionsById);
    if (!pts.length) {
      state.targetGoal.set(0, 0, 0);
      state.cameraGoal.set(0, 12, 16);
      return;
    }
    const box = new THREE.Box3();
    pts.forEach((p) => box.expandByPoint(p));
    const center = new THREE.Vector3();
    box.getCenter(center);
    const size = new THREE.Vector3();
    box.getSize(size);
    const radius = Math.max(8, Math.max(size.x, size.z) * 0.95);
    state.targetGoal.copy(center);
    state.cameraGoal.set(center.x, radius * 0.95, center.z + radius * 1.15);
  }, [positionsById]);

  const focusSelected = useCallback(() => {
    const state = sceneStateRef.current;
    if (!state || !selectedDevice) return;
    const pos = positionsById[selectedDevice.device_id];
    if (!pos) return;
    state.targetGoal.copy(pos);
    state.cameraGoal.set(pos.x + 3.5, 5.5, pos.z + 6.5);
  }, [positionsById, selectedDevice]);

  const resetCamera = useCallback(() => {
    const state = sceneStateRef.current;
    if (!state) return;
    state.targetGoal.set(0, 0, 0);
    state.cameraGoal.set(0, 13, 18);
  }, []);

  useEffect(() => {
    if (!webglReady || !containerRef.current) return undefined;
    const container = containerRef.current;
    const width = container.clientWidth || 720;
    const height = container.clientHeight || 520;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    container.innerHTML = "";
    container.appendChild(renderer.domElement);
    renderer.domElement.className = "topology-3d-canvas";

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 250);
    camera.position.set(0, 13, 18);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.maxPolarAngle = Math.PI / 2 - 0.05;
    controls.minDistance = 4;
    controls.maxDistance = 65;

    const ambient = new THREE.AmbientLight(0xdbeafe, 0.75);
    const keyLight = new THREE.DirectionalLight(0x38bdf8, 1.35);
    keyLight.position.set(12, 22, 14);
    const fillLight = new THREE.DirectionalLight(0x8b5cf6, 0.55);
    fillLight.position.set(-14, 10, -12);
    scene.add(ambient, keyLight, fillLight);

    const grid = new THREE.GridHelper(48, 24, 0x1e3a8a, 0x0f172a);
    grid.position.y = -0.02;
    scene.add(grid);

    const topologyGroup = new THREE.Group();
    scene.add(topologyGroup);

    const raycaster = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const targetGoal = new THREE.Vector3(0, 0, 0);
    const cameraGoal = new THREE.Vector3(0, 13, 18);
    let animatingCamera = false;

    const onPointerDown = (event) => {
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hits = raycaster.intersectObjects(topologyGroup.children, true);
      for (const hit of hits) {
        let obj = hit.object;
        while (obj && !obj.userData?.deviceId) {
          obj = obj.parent;
        }
        if (obj?.userData?.deviceId) {
          setSelectedId(obj.userData.deviceId);
          onSelectDevice?.(obj.userData.deviceId);
          break;
        }
      }
    };
    renderer.domElement.addEventListener("pointerdown", onPointerDown);

    const resizeObserver = new ResizeObserver(() => {
      if (!container) return;
      const w = container.clientWidth || 720;
      const h = container.clientHeight || 520;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    });
    resizeObserver.observe(container);

    let frameId = 0;
    const renderLoop = () => {
      frameId = window.requestAnimationFrame(renderLoop);
      if (animatingCamera) {
        camera.position.lerp(cameraGoal, 0.12);
        controls.target.lerp(targetGoal, 0.12);
        if (camera.position.distanceTo(cameraGoal) < 0.08 && controls.target.distanceTo(targetGoal) < 0.08) {
          animatingCamera = false;
        }
      }
      controls.update();
      renderer.render(scene, camera);
    };
    renderLoop();

    sceneStateRef.current = {
      scene,
      camera,
      controls,
      renderer,
      topologyGroup,
      targetGoal,
      cameraGoal,
      triggerCameraLerp: () => {
        animatingCamera = true;
      },
    };

    return () => {
      window.cancelAnimationFrame(frameId);
      resizeObserver.disconnect();
      renderer.domElement.removeEventListener("pointerdown", onPointerDown);
      controls.dispose();
      topologyGroup.traverse((child) => {
        if (child.geometry) child.geometry.dispose();
        if (child.material) {
          if (Array.isArray(child.material)) child.material.forEach((m) => m.dispose());
          else child.material.dispose();
        }
      });
      renderer.dispose();
      sceneStateRef.current = null;
    };
  }, [webglReady, onSelectDevice]);

  useEffect(() => {
    const state = sceneStateRef.current;
    if (!state) return;
    const { topologyGroup } = state;

    while (topologyGroup.children.length > 0) {
      const child = topologyGroup.children[0];
      topologyGroup.remove(child);
      child.traverse((obj) => {
        if (obj.geometry) obj.geometry.dispose();
        if (obj.material) {
          if (Array.isArray(obj.material)) obj.material.forEach((m) => m.dispose());
          else obj.material.dispose();
        }
      });
    }

    const activeRoute = topology?.active_route || [];
    const activeEdgeKeys = new Set(
      activeRoute.slice(1).map((id, idx) => [activeRoute[idx], id].sort().join("|")),
    );

    links.forEach((link) => {
      const p1 = positionsById[link.source];
      const p2 = positionsById[link.target];
      if (!p1 || !p2) return;
      const start = new THREE.Vector3(p1.x, 0.35, p1.z);
      const end = new THREE.Vector3(p2.x, 0.35, p2.z);
      const dist = start.distanceTo(end);
      if (dist < 0.01) return;

      const failed = FAILED_STATES.has(String(link.status || "").toUpperCase())
        || ["DOWN", "SHUTDOWN"].includes(String(link.administrative_state || "").toUpperCase());
      const degraded = String(link.status || "").toUpperCase() === "DEGRADED";
      const inRoute = activeEdgeKeys.has([link.source, link.target].sort().join("|"));
      const color = failed ? 0xef4444 : degraded ? 0xf59e0b : inRoute ? 0x22d3ee : 0x3b82f6;

      const geom = new THREE.CylinderGeometry(inRoute ? 0.09 : 0.055, inRoute ? 0.09 : 0.055, dist, 10);
      const mat = new THREE.MeshStandardMaterial({
        color,
        emissive: color,
        emissiveIntensity: failed ? 0.55 : inRoute ? 0.7 : 0.25,
        transparent: failed,
        opacity: failed ? 0.5 : 0.95,
      });
      const cyl = new THREE.Mesh(geom, mat);
      cyl.position.copy(start).add(end).multiplyScalar(0.5);
      cyl.quaternion.setFromUnitVectors(
        new THREE.Vector3(0, 1, 0),
        end.clone().sub(start).normalize(),
      );
      topologyGroup.add(cyl);
    });

    devices.forEach((device) => {
      const pos = positionsById[device.device_id];
      if (!pos) return;
      const group = createDeviceGroup(
        device,
        pos,
        selectedDevice?.device_id === device.device_id,
      );
      topologyGroup.add(group);
    });
  }, [devices, links, positionsById, selectedDevice?.device_id, topology?.active_route]);

  const handleFit = () => {
    fitCamera();
    sceneStateRef.current?.triggerCameraLerp();
  };

  const handleFocus = () => {
    focusSelected();
    sceneStateRef.current?.triggerCameraLerp();
  };

  const handleReset = () => {
    resetCamera();
    sceneStateRef.current?.triggerCameraLerp();
  };

  return (
    <div className="topology-3d-shell">
      <div className="topology-3d-stage">
        <div className="topology-3d-hud-top">
          <div className="topology-3d-badge-group">
            <span className="topology-3d-pill">3D TOPOLOGY ENGINE</span>
            <span className="topology-3d-pill">{devices.length} DEVICES / {links.length} LINKS</span>
          </div>
          <div className="topology-3d-controls">
            <button type="button" className="topology-3d-btn" onClick={handleFocus} disabled={!selectedDevice || !webglReady}>
              Focus Device
            </button>
            <button type="button" className="topology-3d-btn" onClick={handleFit} disabled={!webglReady}>
              Fit Topology
            </button>
            <button type="button" className="topology-3d-btn" onClick={handleReset} disabled={!webglReady}>
              Reset Camera
            </button>
          </div>
        </div>

        {webglReady ? (
          <div ref={containerRef} style={{ width: "100%", height: "100%" }} aria-label="Interactive 3D network topology" />
        ) : (
          <div className="topology-3d-fallback">
            <h3>3D WebGL Renderer Unavailable</h3>
            <p>WebGL context is not available in this environment. Select a device below or switch to the 2D Topology Editor.</p>
          </div>
        )}

        <div className="topology-3d-legend">
          <span><i style={{ background: "#10b981" }} />Operational</span>
          <span><i style={{ background: "#f59e0b" }} />Degraded</span>
          <span><i style={{ background: "#ef4444" }} />Failed</span>
          <span><i style={{ background: "#22d3ee" }} />Active Route / Selected</span>
        </div>
      </div>

      <aside className="topology-3d-inspector" aria-label="3D Device Inspector">
        {selectedDevice ? (
          <>
            <div>
              <h3>{selectedDevice.name}</h3>
              <p className="topology-3d-inspector-sub">
                {selectedDevice.device_type.replaceAll("_", " ")} · {selectedDevice.device_id}
              </p>
            </div>

            <dl className="topology-3d-dl">
              <div>
                <dt>Status</dt>
                <dd>{selectedDevice.status}</dd>
              </div>
              <div>
                <dt>IP Address</dt>
                <dd className="tabular-nums">{selectedDevice.ip_address || "Unassigned"}</dd>
              </div>
              <div>
                <dt>Location</dt>
                <dd>{selectedDevice.location || "—"}</dd>
              </div>
              <div>
                <dt>Connected Links</dt>
                <dd className="tabular-nums">{deviceLinks.length}</dd>
              </div>
            </dl>

            {Array.isArray(selectedDevice.properties?.interfaces) && selectedDevice.properties.interfaces.length > 0 && (
              <div>
                <p className="topology-3d-section-title">Interfaces</p>
                <ul className="topology-3d-list">
                  {selectedDevice.properties.interfaces.map((iface, i) => (
                    <li key={`${iface.name}-${i}`}>
                      <strong>{iface.name}</strong>
                      <span className="tabular-nums">{iface.ip_address || "L2"}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div>
              <p className="topology-3d-section-title">Connected Devices ({connectedDevices.length})</p>
              {connectedDevices.length ? (
                <ul className="topology-3d-list">
                  {connectedDevices.map((peer) => (
                    <li key={peer.device_id}>
                      <span>{peer.name}</span>
                      <strong>{peer.status}</strong>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="topology-3d-inspector-sub">No connected devices.</p>
              )}
            </div>

            {Array.isArray(selectedDevice.properties?.static_routes) && selectedDevice.properties.static_routes.length > 0 && (
              <div>
                <p className="topology-3d-section-title">Static Routes</p>
                <ul className="topology-3d-list">
                  {selectedDevice.properties.static_routes.map((rt, idx) => (
                    <li key={`${rt.destination_cidr}-${idx}`}>
                      <span className="tabular-nums">{rt.destination_cidr}</span>
                      <span>via {rt.next_hop_device_id} (m{rt.metric ?? 1})</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div>
              <p className="topology-3d-section-title">Relevant Incidents ({deviceIncidents.length})</p>
              {deviceIncidents.length ? (
                <ul className="topology-3d-list">
                  {deviceIncidents.slice(0, 5).map((inc) => (
                    <li key={inc.id}>
                      <span>{inc.category}</span>
                      <strong>{inc.status}</strong>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="topology-3d-inspector-sub">No recorded incidents for this device.</p>
              )}
            </div>
          </>
        ) : (
          <p className="topology-3d-inspector-sub">Load or create a topology to inspect 3D devices.</p>
        )}
      </aside>
    </div>
  );
}
