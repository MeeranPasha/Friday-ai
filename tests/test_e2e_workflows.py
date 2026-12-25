import time

from src.app.extensions import socketio


def _login_admin(client):
    resp = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert resp.status_code == 200, resp.json
    return {"X-CSRF-Token": resp.json["csrf_token"]}


def _wait_for_run(client, simulation_id, expected_statuses=("COMPLETED", "FAILED", "CANCELLED"), timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = client.get(f"/api/simulation/runs/{simulation_id}")
        assert snap.status_code == 200, snap.json
        if snap.json["run"]["status"] in expected_statuses:
            return snap.json
        time.sleep(0.05)
    raise AssertionError(f"Simulation {simulation_id} did not reach {expected_statuses}")


def test_mandatory_workflows_a_through_g(app, client):
    headers = _login_admin(client)

    # Workflow A: Redundant Network load, live packet simulation, and stop/completion
    demos = client.get("/api/topology/demos", headers=headers)
    assert demos.status_code == 200
    assert len(demos.json["demos"]) == 10

    loaded_red = client.post("/api/topology/demos/redundant/load", headers=headers)
    assert loaded_red.status_code == 200, loaded_red.json
    assert loaded_red.json["active_network"]["name"] == "Redundant Network"
    assert len(loaded_red.json["topology"]["devices"]) == 7
    assert len(loaded_red.json["topology"]["links"]) == 8

    socket_client = socketio.test_client(app, flask_test_client=client)
    assert socket_client.is_connected()

    live_a = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "protocol": "ICMP",
            "count": 1,
            "speed": 4,
            "execution_mode": "live",
        },
    )
    assert live_a.status_code == 202, live_a.json
    sim_a = live_a.json["simulation_id"]
    ack = socket_client.emit("simulation:subscribe", {"simulation_id": sim_a}, callback=True)
    assert ack["ok"] is True

    done_a = _wait_for_run(client, sim_a)
    assert done_a["run"]["status"] == "COMPLETED"
    assert done_a["packets"][0]["status"] == "DELIVERED"
    assert done_a["packets"][0]["forwarding_path"] == ["ha", "sa", "ra", "rb", "sb", "hb"]

    # Workflow B: Basic Office Network
    loaded_office = client.post("/api/topology/demos/basic-office/load", headers=headers)
    assert loaded_office.status_code == 200, loaded_office.json
    assert loaded_office.json["active_network"]["name"] == "Basic Office Network"
    assert len(loaded_office.json["topology"]["devices"]) == 4
    assert len(loaded_office.json["topology"]["links"]) == 4
    pkt_office = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "office-host-a", "destination_device_id": "office-host-b", "count": 1},
    )
    assert pkt_office.status_code == 201
    assert pkt_office.json["packets"][0]["status"] == "SUCCESS"

    # Workflow C & D: Switch to College Campus Network, replace old network, run simulation
    loaded_campus = client.post("/api/topology/demos/college-campus/load", headers=headers)
    assert loaded_campus.status_code == 200, loaded_campus.json
    assert loaded_campus.json["active_network"]["network_id"] == "demo:college-campus"
    assert len(loaded_campus.json["topology"]["devices"]) == 6
    assert len(loaded_campus.json["topology"]["links"]) == 5
    campus_ids = {d["device_id"] for d in loaded_campus.json["topology"]["devices"]}
    assert "office-host-a" not in campus_ids
    pkt_campus = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "campus-host", "destination_device_id": "campus-server", "count": 1},
    )
    assert pkt_campus.status_code == 201
    assert pkt_campus.json["packets"][0]["status"] == "SUCCESS"
    assert pkt_campus.json["packets"][0]["forwarding_path"] == ["campus-host", "campus-sw-a", "campus-dist", "campus-server"]

    # Workflow E: Router Failure on Redundant Network
    client.post("/api/topology/demos/redundant/load", headers=headers)
    r_fail = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={
            "scenario": "ROUTER_FAILURE",
            "component_type": "DEVICE",
            "component_id": "rb",
            "source_device_id": "ha",
            "destination_device_id": "hb",
        },
    )
    assert r_fail.status_code == 201, r_fail.json
    assert r_fail.json["incident"]["status"] == "RECOVERY_VERIFIED"
    assert r_fail.json["incident"]["backup_route"] == ["ha", "sa", "ra", "rc", "sb", "hb"]

    rerouted_pkt = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "ha", "destination_device_id": "hb", "count": 1},
    )
    assert rerouted_pkt.status_code == 201
    assert rerouted_pkt.json["packets"][0]["forwarding_path"] == ["ha", "sa", "ra", "rc", "sb", "hb"]

    # Reset and Workflow F: Link Failure on Redundant Network
    reset_resp = client.post("/api/simulation/reset", headers=headers)
    assert reset_resp.status_code == 200
    topo_links = client.get("/api/topology", headers=headers).json["links"]
    ra_rb = next(l for l in topo_links if {l["source"], l["target"]} == {"ra", "rb"})
    l_fail = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={
            "scenario": "LINK_FAILURE",
            "component_type": "LINK",
            "link_id": ra_rb["id"],
            "source_device_id": "ha",
            "destination_device_id": "hb",
        },
    )
    assert l_fail.status_code == 201, l_fail.json
    assert l_fail.json["incident"]["status"] == "RECOVERY_VERIFIED"
    assert l_fail.json["incident"]["backup_route"] == ["ha", "sa", "ra", "rc", "sb", "hb"]
    assert client.post("/api/simulation/reset", headers=headers).status_code == 200

    # Workflow G: Pause, Step, Stop, and Start a fresh isolated run
    live_g1 = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "count": 3,
            "speed": 0.25,
            "execution_mode": "live",
        },
    )
    assert live_g1.status_code == 202
    sim_g1 = live_g1.json["simulation_id"]
    time.sleep(0.1)
    pause_resp = client.post(f"/api/simulation/runs/{sim_g1}/pause", headers=headers)
    assert pause_resp.status_code in (200, 409)
    stop_resp = client.post(f"/api/simulation/runs/{sim_g1}/stop", headers=headers)
    if stop_resp.status_code == 200:
        _wait_for_run(client, sim_g1, expected_statuses=("CANCELLED", "COMPLETED"))

    live_g2 = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "count": 1,
            "speed": 4,
            "execution_mode": "live",
        },
    )
    assert live_g2.status_code == 202
    sim_g2 = live_g2.json["simulation_id"]
    assert sim_g2 != sim_g1
    done_g2 = _wait_for_run(client, sim_g2)
    assert done_g2["run"]["status"] == "COMPLETED"
    assert done_g2["packets"][0]["status"] == "DELIVERED"
    socket_client.disconnect()
