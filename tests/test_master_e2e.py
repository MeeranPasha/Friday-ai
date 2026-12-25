"""End-to-end acceptance tests for all 10 topologies, ultra-slow speed, recovery, analytics, reports, and settings."""

from src.app.network.demo_topologies import DEMO_TOPOLOGIES


def _login(client, username, password):
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def test_ten_topologies_load_simulate_recover_and_report(client):
    csrf = _login(client, "admin", "AdminPassword123!")

    demos_resp = client.get("/api/topology/demos")
    assert demos_resp.status_code == 200
    demos = demos_resp.get_json()["demos"]
    assert len(demos) == 10
    assert set(d["id"] for d in demos) == set(DEMO_TOPOLOGIES.keys())

    for demo in demos:
        demo_id = demo["id"]
        load_resp = client.post(
            f"/api/topology/demos/{demo_id}/load",
            headers={"X-CSRF-Token": csrf},
        )
        assert load_resp.status_code == 200, f"Failed to load {demo_id}: {load_resp.get_json()}"
        load_data = load_resp.get_json()
        assert load_data["readiness"]["ready"] is True, f"{demo_id} not ready: {load_data['readiness']['issues']}"
        devices = load_data["topology"]["devices"]
        links = load_data["topology"]["links"]
        assert len(devices) >= 4
        assert len(links) >= 4

        endpoints = [d for d in devices if d.get("ip_address") and d["device_type"] not in {"SWITCH", "DISTRIBUTION_SWITCH", "ACCESS_POINT", "FIREWALL"}]
        assert len(endpoints) >= 2
        src = endpoints[0]["device_id"]
        dst = endpoints[-1]["device_id"]

        sim_resp = client.post(
            "/api/simulation/packets",
            headers={"X-CSRF-Token": csrf},
            json={
                "source_device_id": src,
                "destination_device_id": dst,
                "protocol": "ICMP",
                "packet_size": 64,
                "ttl": 64,
                "count": 1,
                "speed": 0.01,
                "execution_mode": "sync",
            },
        )
        assert sim_resp.status_code == 201, f"Sim failed for {demo_id}: {sim_resp.get_json()}"
        sim_data = sim_resp.get_json()
        assert sim_data["packets"][0]["status"] in ("SUCCESS", "DELIVERED")
        assert len(sim_data["packets"][0]["forwarding_path"]) >= 2

        # Trigger link failure and verify incident + restoration
        fail_resp = client.post(
            "/api/simulation/failure",
            headers={"X-CSRF-Token": csrf},
            json={
                "scenario": "LINK_FAILURE",
                "component_type": "LINK",
                "link_id": links[0]["id"],
                "source_device_id": src,
                "destination_device_id": dst,
            },
        )
        assert fail_resp.status_code in (200, 201)
        inc = fail_resp.get_json()["incident"]
        assert inc["affected_component_type"] == "LINK"

        restore_resp = client.post(
            f"/api/topology/links/{links[0]['id']}/restore",
            headers={"X-CSRF-Token": csrf},
        )
        assert restore_resp.status_code == 200
        assert restore_resp.get_json()["link"]["status"] == "HEALTHY"


def test_speed_bounds_and_router_device_restore(client):
    csrf = _login(client, "admin", "AdminPassword123!")
    client.post("/api/topology/demos/hospital-network/load", headers={"X-CSRF-Token": csrf})

    bad_speed = client.post(
        "/api/simulation/packets",
        headers={"X-CSRF-Token": csrf},
        json={
            "source_device_id": "hosp-ws-doctor",
            "destination_device_id": "hosp-srv-emr",
            "speed": 0.005,
        },
    )
    assert bad_speed.status_code == 400

    fail_router = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": csrf},
        json={
            "scenario": "ROUTER_FAILURE",
            "component_type": "DEVICE",
            "component_id": "hosp-core-a",
            "source_device_id": "hosp-ws-doctor",
            "destination_device_id": "hosp-srv-emr",
        },
    )
    assert fail_router.status_code in (200, 201)

    topo = client.get("/api/topology").get_json()
    core_a = next(d for d in topo["devices"] if d["device_id"] == "hosp-core-a")
    restore_dev = client.post(
        f"/api/topology/devices/{core_a['id']}/restore",
        headers={"X-CSRF-Token": csrf},
    )
    assert restore_dev.status_code == 200
    assert restore_dev.get_json()["device"]["status"] == "HEALTHY"


def test_analytics_reports_settings_and_diagnostics(client):
    csrf = _login(client, "admin", "AdminPassword123!")
    client.post("/api/topology/demos/banking-network/load", headers={"X-CSRF-Token": csrf})

    analytics = client.get("/api/analytics/trends?days=30&network_id=demo:banking-network")
    assert analytics.status_code == 200
    adata = analytics.get_json()
    assert "network_summary" in adata
    assert "simulation_summary" in adata
    assert "failure_summary" in adata
    assert "recovery_summary" in adata
    assert adata["network_summary"]["total_devices"] == 10

    types_resp = client.get("/api/reports/types")
    assert types_resp.status_code == 200
    report_types = [t["id"] for t in types_resp.get_json()["types"]]
    assert len(report_types) == 9

    for rtype in report_types:
        prev = client.get(f"/api/reports/preview?type={rtype}&days=30")
        assert prev.status_code == 200
        pdf = client.get(f"/api/reports/export?type={rtype}&format=pdf")
        assert pdf.status_code == 200
        assert pdf.data.startswith(b"%PDF-1.4")
        csv_resp = client.get(f"/api/reports/export?type={rtype}&format=csv")
        assert csv_resp.status_code == 200

    # Persistent preferences
    put_prefs = client.put(
        "/api/settings/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"visualization": {"default_fullscreen": True, "node_scale": 1.5}},
    )
    assert put_prefs.status_code == 200
    get_prefs = client.get("/api/settings/preferences")
    assert get_prefs.status_code == 200
    assert get_prefs.get_json()["preferences"]["visualization"]["default_fullscreen"] is True
    assert get_prefs.get_json()["preferences"]["visualization"]["node_scale"] == 1.5

    diag = client.get("/api/diagnostics")
    assert diag.status_code == 200
    assert diag.get_json()["database_connected"] is True

    # Analyst cannot mutate preferences
    client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
    analyst_csrf = _login(client, "analyst", "AnalystPassword123!")
    denied = client.put(
        "/api/settings/preferences",
        headers={"X-CSRF-Token": analyst_csrf},
        json={"visualization": {"default_fullscreen": False}},
    )
    assert denied.status_code == 403
