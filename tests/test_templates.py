def login(client, username, password):
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    return response.get_json()["csrf_token"]


def test_builtin_templates_seeded_and_listed(client):
    login(client, "admin", "AdminPassword123!")
    response = client.get("/api/templates")
    assert response.status_code == 200
    templates = response.get_json()["templates"]
    ids = {t["template_id"] for t in templates}
    assert {
        "tpl-normal-icmp",
        "tpl-router-failover",
        "tpl-link-failover",
        "tpl-multi-packet",
        "tpl-traffic-monitor",
    }.issubset(ids)


def test_custom_template_crud_and_ownership(client):
    analyst_csrf = login(client, "analyst", "AnalystPassword123!")
    create_resp = client.post(
        "/api/templates",
        headers={"X-CSRF-Token": analyst_csrf},
        json={
            "name": "Custom ICMP Check",
            "description": "Custom office ICMP test",
            "category": "Custom",
            "topology_ref": "basic-office",
            "simulation_type": "NORMAL_PACKET",
            "configuration": {
                "source_device_id": "office-host-a",
                "destination_device_id": "office-host-b",
                "protocol": "ICMP",
                "packet_count": 2,
                "packet_interval_ms": 100,
                "packet_size": 64,
                "ttl": 64,
                "playback_speed": 1.0,
            },
        },
    )
    assert create_resp.status_code == 201
    tpl = create_resp.get_json()["template"]
    tpl_id = tpl["template_id"]
    assert tpl["is_builtin"] is False

    # Update custom template
    update_resp = client.put(
        f"/api/templates/{tpl_id}",
        headers={"X-CSRF-Token": analyst_csrf},
        json={"name": "Custom ICMP Check v2"},
    )
    assert update_resp.status_code == 200
    assert update_resp.get_json()["template"]["name"] == "Custom ICMP Check v2"
    assert update_resp.get_json()["template"]["version"] == 2

    # Built-in template cannot be deleted
    del_builtin = client.delete(
        "/api/templates/tpl-normal-icmp",
        headers={"X-CSRF-Token": analyst_csrf},
    )
    assert del_builtin.status_code == 403

    # Custom template can be deleted by owner
    del_custom = client.delete(
        f"/api/templates/{tpl_id}",
        headers={"X-CSRF-Token": analyst_csrf},
    )
    assert del_custom.status_code == 200
    assert del_custom.get_json()["deleted"] is True


def test_template_load_and_run_router_failover(client):
    csrf = login(client, "admin", "AdminPassword123!")
    load_resp = client.post(
        "/api/templates/tpl-router-failover/load",
        headers={"X-CSRF-Token": csrf},
    )
    assert load_resp.status_code == 200
    assert load_resp.get_json()["loaded"] is True

    run_resp = client.post(
        "/api/templates/tpl-router-failover/run",
        headers={"X-CSRF-Token": csrf},
    )
    assert run_resp.status_code == 201
    body = run_resp.get_json()
    assert body["template_run"]["status"] == "COMPLETED"
    assert body["template_run"]["packets_delivered"] == 1
    assert body["template_run"]["recovery_result"] == "RECOVERED"
    assert body["template_run"]["verification_result"] == "ICMP_VERIFIED"
    assert "rb" not in body["packets"][0]["forwarding_path"]

    runs_resp = client.get("/api/templates/tpl-router-failover/runs")
    assert runs_resp.status_code == 200
    assert len(runs_resp.get_json()["runs"]) >= 1
