from sqlalchemy import select

from src.app.extensions import db
from src.app.models import NetworkDevice, User


def configure_recovery_endpoints(client):
    with client.application.app_context():
        source = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        )
        destination = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        )
        source.ip_address = "192.0.2.1/24"
        destination.ip_address = "192.0.2.2/24"
        db.session.commit()


def login(client, username, password, remember=False):
    return client.post(
        "/api/auth/login",
        json={
            "username": username,
            "password": password,
            "remember": remember,
        },
    )


def test_valid_login_creates_session(app, client):
    response = login(client, "admin", "AdminPassword123!")
    assert response.status_code == 200
    assert response.json["user"]["role"] == "ADMINISTRATOR"
    assert response.json["csrf_token"]

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json["user"]["username"] == "admin"


def test_valid_login_accepts_email_address(client):
    response = login(client, "ADMIN@example.com", "AdminPassword123!")
    assert response.status_code == 200
    assert response.json["user"]["username"] == "admin"
    assert client.get("/api/auth/me").status_code == 200


def test_invalid_login_does_not_create_session(client):
    response = login(client, "admin", "WrongPassword123!")
    assert response.status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_password_is_hashed(app):
    with app.app_context():
        user = db.session.scalar(select(User).where(User.username == "admin"))
        assert user.password_hash != "AdminPassword123!"
        assert user.check_password("AdminPassword123!")


def test_admin_can_create_user(app, client):
    response = login(client, "admin", "AdminPassword123!")
    token = response.json["csrf_token"]

    response = client.post(
        "/api/admin/users",
        headers={"X-CSRF-Token": token},
        json={
            "username": "newanalyst",
            "email": "newanalyst@example.com",
            "password": "StrongPassword123!",
            "role": "SECURITY_ANALYST",
        },
    )
    assert response.status_code == 201
    assert response.json["user"]["role"] == "SECURITY_ANALYST"


def test_analyst_cannot_create_user(client):
    response = login(client, "analyst", "AnalystPassword123!")
    token = response.json["csrf_token"]

    response = client.post(
        "/api/admin/users",
        headers={"X-CSRF-Token": token},
        json={
            "username": "forbidden",
            "email": "forbidden@example.com",
            "password": "StrongPassword123!",
            "role": "SECURITY_ANALYST",
        },
    )
    assert response.status_code == 403


def test_analyst_cannot_access_admin_audit(client):
    login(client, "analyst", "AnalystPassword123!")
    assert client.get("/api/admin/audit").status_code == 403


def test_analyst_can_access_analyst_status(client):
    login(client, "analyst", "AnalystPassword123!")
    response = client.get("/api/analyst/status")
    assert response.status_code == 200
    assert response.json["mode"] == "SIMULATION"


def test_mutation_requires_csrf(client):
    response = login(client, "admin", "AdminPassword123!")
    assert response.status_code == 200

    response = client.post(
        "/api/admin/users",
        json={
            "username": "missingcsrf",
            "email": "missingcsrf@example.com",
            "password": "StrongPassword123!",
            "role": "SECURITY_ANALYST",
        },
    )
    assert response.status_code == 403


def test_logout_clears_session(client):
    response = login(client, "admin", "AdminPassword123!")
    token = response.json["csrf_token"]

    response = client.post("/api/auth/logout", headers={"X-CSRF-Token": token})
    assert response.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_admin_can_change_analyst_role_and_status(app, client):
    response = login(client, "admin", "AdminPassword123!")
    token = response.json["csrf_token"]

    with app.app_context():
        analyst = db.session.scalar(select(User).where(User.username == "analyst"))
        analyst_id = analyst.id

    response = client.patch(
        f"/api/admin/users/{analyst_id}",
        headers={"X-CSRF-Token": token},
        json={"role": "ADMINISTRATOR", "active": False},
    )
    assert response.status_code == 200
    assert response.json["user"]["role"] == "ADMINISTRATOR"
    assert response.json["user"]["active"] is False

    assert login(client, "analyst", "AnalystPassword123!").status_code in (401, 403)


def test_admin_audit_contains_actual_login_events(client):
    login(client, "admin", "AdminPassword123!")
    response = client.get("/api/admin/audit")
    assert response.status_code == 200
    assert any(event["action"] == "LOGIN" for event in response.json["events"])


def test_analyst_cannot_change_roles(client):
    response = login(client, "analyst", "AnalystPassword123!")
    token = response.json["csrf_token"]

    response = client.patch(
        "/api/admin/users/1",
        headers={"X-CSRF-Token": token},
        json={"active": False},
    )
    assert response.status_code == 403


def test_admin_dashboard_reports_initialized_engine_and_live_metrics(client):
    response = login(client, "admin", "AdminPassword123!")
    assert response.status_code == 200

    response = client.get("/api/admin/dashboard")
    assert response.status_code == 200
    assert response.json["system"]["network_engine"] == "INITIALIZED"
    assert len(response.json["topology"]["devices"]) == 6
    assert response.json["activity"] == []
    assert response.json["metrics"]["total_devices"] == 6
    assert response.json["metrics"]["online_devices"] == 6


def test_analyst_cannot_access_admin_dashboard(client):
    login(client, "analyst", "AnalystPassword123!")
    response = client.get("/api/admin/dashboard")
    assert response.status_code == 403


def test_analyst_dashboard_reports_live_state(client):
    login(client, "analyst", "AnalystPassword123!")
    response = client.get("/api/analyst/dashboard")
    assert response.status_code == 200
    assert response.json["system"]["network_health"] == "UNKNOWN"
    assert response.json["alerts"] == []
    assert response.json["incidents"] == []


def test_admin_cannot_trigger_admin_only_mutation_as_analyst(client):
    login(client, "analyst", "AnalystPassword123!")
    response = client.patch(
        "/api/admin/users/1",
        headers={"X-CSRF-Token": "invalid"},
        json={"active": False},
    )
    assert response.status_code == 403


def test_default_topology_contains_demo_route(client):
    login(client, "admin", "AdminPassword123!")
    response = client.get("/api/topology")
    assert response.status_code == 200
    assert len(response.json["devices"]) == 6
    assert len(response.json["links"]) == 6
    assert response.json["primary_route"] == ["h1", "s1", "s2", "s4", "h2"]


def test_admin_can_create_device_link_and_snapshot(client):
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    response = client.post(
        "/api/topology/devices",
        headers={"X-CSRF-Token": token},
        json={
            "device_id": "fw1",
            "name": "Edge Firewall",
            "device_type": "FIREWALL",
            "ip_address": "192.168.1.1",
            "location": "Core",
        },
    )
    assert response.status_code == 201

    response = client.post(
        "/api/topology/links",
        headers={"X-CSRF-Token": token},
        json={"source": "fw1", "target": "s1", "weight": 2},
    )
    assert response.status_code == 201

    response = client.post(
        "/api/topology/snapshots",
        headers={"X-CSRF-Token": token},
        json={"name": "Firewall test topology"},
    )
    assert response.status_code == 201
    assert response.json["snapshot"]["name"] == "Firewall test topology"


def test_topology_history_supports_consecutive_undo_and_redo(client):
    login_response = login(client, "admin", "AdminPassword123!")
    csrf_token = login_response.json["csrf_token"]
    topology = client.get("/api/topology").json

    created_device = client.post(
        "/api/topology/devices",
        headers={
            "X-CSRF-Token": csrf_token,
            "If-Match": topology["version"],
        },
        json={
            "device_id": "history-router",
            "name": "History Router",
            "device_type": "ROUTER",
            "ip_address": "192.0.2.10/24",
            "properties": {"vlan_id": 20},
        },
    )
    assert created_device.status_code == 201, created_device.json
    topology = client.get("/api/topology").json

    created_link = client.post(
        "/api/topology/links",
        headers={
            "X-CSRF-Token": csrf_token,
            "If-Match": topology["version"],
        },
        json={
            "source": "h1",
            "target": "history-router",
            "bandwidth": "100 Mbps",
            "latency_ms": 8,
        },
    )
    assert created_link.status_code == 201, created_link.json
    with client.application.app_context():
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        ).status = "DEGRADED"
        db.session.commit()

    topology = client.get("/api/topology").json
    undo_link = client.post(
        "/api/topology/undo",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
    )
    assert undo_link.status_code == 200, undo_link.json
    assert undo_link.json["history"] == {"can_undo": True, "can_redo": True}
    topology = client.get("/api/topology").json
    assert "history-router" in {item["device_id"] for item in topology["devices"]}
    assert len(topology["links"]) == 6
    assert next(item for item in topology["devices"] if item["device_id"] == "h1")["status"] == "DEGRADED"

    undo_device = client.post(
        "/api/topology/undo",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
    )
    assert undo_device.status_code == 200, undo_device.json
    topology = client.get("/api/topology").json
    assert "history-router" not in {item["device_id"] for item in topology["devices"]}

    redo_device = client.post(
        "/api/topology/redo",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
    )
    assert redo_device.status_code == 200, redo_device.json
    topology = client.get("/api/topology").json
    router = next(item for item in topology["devices"] if item["device_id"] == "history-router")
    assert router["ip_address"] == "192.0.2.10/24"
    assert router["properties"]["vlan_id"] == 20

    redo_link = client.post(
        "/api/topology/redo",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
    )
    assert redo_link.status_code == 200, redo_link.json
    topology = client.get("/api/topology").json
    link = next(item for item in topology["links"] if item["target"] == "history-router")
    assert link["bandwidth"] == "100 Mbps"
    assert link["latency_ms"] == 8
    assert link["status"] == "HEALTHY"
    assert topology["history"] == {"can_undo": True, "can_redo": False}


def test_topology_undo_rejects_stale_editor_versions(client):
    login_response = login(client, "admin", "AdminPassword123!")
    response = client.post(
        "/api/topology/undo",
        headers={
            "X-CSRF-Token": login_response.json["csrf_token"],
            "If-Match": "stale",
        },
    )
    assert response.status_code == 409
    assert "Topology changed" in response.json["error"]


def test_new_topology_edit_discards_redo_branch(client):
    login_response = login(client, "admin", "AdminPassword123!")
    csrf_token = login_response.json["csrf_token"]
    topology = client.get("/api/topology").json
    created = client.post(
        "/api/topology/devices",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
        json={"device_id": "branch-original", "name": "Original", "device_type": "HOST"},
    )
    assert created.status_code == 201

    topology = client.get("/api/topology").json
    undone = client.post(
        "/api/topology/undo",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
    )
    assert undone.status_code == 200
    topology = client.get("/api/topology").json
    assert topology["history"] == {"can_undo": False, "can_redo": True}

    branched = client.post(
        "/api/topology/devices",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
        json={"device_id": "branch-new", "name": "New branch", "device_type": "HOST"},
    )
    assert branched.status_code == 201
    topology = client.get("/api/topology").json
    assert topology["history"] == {"can_undo": True, "can_redo": False}
    redo = client.post(
        "/api/topology/redo",
        headers={"X-CSRF-Token": csrf_token, "If-Match": topology["version"]},
    )
    assert redo.status_code == 409


def test_analyst_cannot_mutate_topology(client):
    response = login(client, "analyst", "AnalystPassword123!")
    token = response.json["csrf_token"]

    response = client.post(
        "/api/topology/devices",
        headers={"X-CSRF-Token": token},
        json={"device_id": "x1", "name": "Forbidden", "device_type": "HOST"},
    )
    assert response.status_code == 403


def test_monitoring_status_and_single_check(client):
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    status = client.get("/api/monitoring/status")
    assert status.status_code == 200
    assert status.json["monitoring"]["running"] is False

    check = client.post(
        "/api/monitoring/check",
        headers={"X-CSRF-Token": token},
    )
    assert check.status_code == 200
    assert len(check.json["observations"]) == 12
    assert all(observation["status"] == "HEALTHY" for observation in check.json["observations"])


def test_analyst_cannot_start_monitoring(client):
    response = login(client, "analyst", "AnalystPassword123!")
    token = response.json["csrf_token"]

    response = client.post(
        "/api/monitoring/start",
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 403


def test_link_failure_creates_one_confirmed_incident(client):
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    response = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "LINK", "component_id": "s1-s2"},
    )
    assert response.status_code == 201
    assert response.json["incident"]["status"] == "RECOVERING"
    assert response.json["incident"]["original_route"] == ["h1", "s1", "s2", "s4", "h2"]
    assert response.json["incident"]["backup_route"] == ["h1", "s1", "s3", "s4", "h2"]
    assert response.json["incident"]["active_route"] == ["h1", "s1", "s3", "s4", "h2"]
    assert response.json["incident"]["detection_ms"] is not None

    duplicate = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "LINK", "component_id": "s1-s2"},
    )
    assert duplicate.status_code == 200
    assert duplicate.json["duplicate_suppressed"] is True

    incidents = client.get("/api/incidents")
    assert incidents.status_code == 200
    assert len([item for item in incidents.json["incidents"] if item["affected_component_id"] == "s1-s2"]) == 1


def test_admin_can_close_confirmed_incident(client):
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    created = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "DEVICE", "component_id": "h2"},
    )
    assert created.status_code == 201
    incident_id = created.json["incident"]["id"]

    closed = client.post(
        f"/api/incidents/{incident_id}/close",
        headers={"X-CSRF-Token": token},
        json={"note": "The endpoint failure was reviewed and contained."},
    )
    assert closed.status_code == 200
    assert closed.json["incident"]["status"] == "INCIDENT_CLOSED"
    assert closed.json["incident"]["resolution"]["method"] == "MANUAL"
    assert closed.json["incident"]["resolution"]["resolved_by"] == "admin"


def test_manual_incident_resolution_requires_a_note(client):
    login_response = login(client, "analyst", "AnalystPassword123!")
    token = login_response.json["csrf_token"]
    created = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "DEVICE", "component_id": "h2"},
    )
    incident_id = created.json["incident"]["id"]

    missing_note = client.post(
        f"/api/incidents/{incident_id}/close",
        headers={"X-CSRF-Token": token},
        json={"note": " "},
    )
    assert missing_note.status_code == 400

    resolved = client.post(
        f"/api/incidents/{incident_id}/close",
        headers={"X-CSRF-Token": token},
        json={"note": "Investigated and documented; endpoint remains unavailable."},
    )
    assert resolved.status_code == 200
    assert resolved.json["incident"]["resolution"]["resolved_by"] == "analyst"


def test_auto_resolve_requires_verified_recovery_and_is_admin_only(client):
    configure_recovery_endpoints(client)
    analyst = login(client, "analyst", "AnalystPassword123!")
    denied = client.put(
        "/api/settings/auto-resolve",
        headers={"X-CSRF-Token": analyst.json["csrf_token"]},
        json={"enabled": True},
    )
    assert denied.status_code == 403

    admin = login(client, "admin", "AdminPassword123!")
    token = admin.json["csrf_token"]
    enabled = client.put(
        "/api/settings/auto-resolve",
        headers={"X-CSRF-Token": token},
        json={"enabled": True},
    )
    assert enabled.status_code == 200

    failed = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "LINK", "component_id": "s1-s2"},
    )
    incident_id = failed.json["incident"]["id"]
    verified = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers={"X-CSRF-Token": token},
    )
    assert verified.status_code == 200
    assert verified.json["incident"]["status"] == "INCIDENT_CLOSED"
    assert verified.json["incident"]["resolution"]["method"] == "AUTO"


def test_link_failover_can_be_verified(client):
    configure_recovery_endpoints(client)
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    created = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "LINK", "component_id": "s1-s2"},
    )
    incident_id = created.json["incident"]["id"]
    assert created.status_code == 201
    assert created.json["incident"]["status"] == "RECOVERING"

    verified = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers={"X-CSRF-Token": token},
    )
    assert verified.status_code == 200
    assert verified.json["incident"]["status"] == "RECOVERY_VERIFIED"
    assert verified.json["incident"]["total_recovery_ms"] is not None
    assert len(verified.json["verification"]) == 3
    assert all(check["successful"] for check in verified.json["verification"])


def test_failed_device_recovery_is_recorded(client):
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    created = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "DEVICE", "component_id": "h2"},
    )
    incident_id = created.json["incident"]["id"]
    assert created.status_code == 201
    assert created.json["incident"]["status"] in ("RECOVERING", "RECOVERY_FAILED")

    verified = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers={"X-CSRF-Token": token},
    )
    assert verified.status_code == 200
    assert verified.json["incident"]["status"] in ("RECOVERY_VERIFIED", "RECOVERY_FAILED")


def test_recovery_metrics_use_persisted_records(client):
    configure_recovery_endpoints(client)
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    created = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "LINK", "component_id": "s1-s2"},
    )
    incident_id = created.json["incident"]["id"]

    client.post(
        f"/api/incidents/{incident_id}/verify",
        headers={"X-CSRF-Token": token},
    )

    metrics = client.get("/api/recovery/metrics")
    assert metrics.status_code == 200
    assert metrics.json["successful_recoveries"] == 1
    assert metrics.json["mttr_ms"] is not None
    assert metrics.json["mttd_ms"] is not None
    assert metrics.json["unfinished_incidents"] == 0


def test_confirmed_failure_and_recovery_create_actual_alerts(client):
    configure_recovery_endpoints(client)
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    created = client.post(
        "/api/simulation/failure",
        headers={"X-CSRF-Token": token},
        json={"component_type": "LINK", "component_id": "s1-s2"},
    )
    incident_id = created.json["incident"]["id"]

    alerts = client.get("/api/alerts")
    assert alerts.status_code == 200
    assert any(alert["category"] == "LINK_FAILURE" for alert in alerts.json["alerts"])

    client.post(
        f"/api/incidents/{incident_id}/verify",
        headers={"X-CSRF-Token": token},
    )
    alerts = client.get("/api/alerts")
    assert any(alert["category"] == "NETWORK_RECOVERED" for alert in alerts.json["alerts"])

    recovered = next(
        alert for alert in alerts.json["alerts"] if alert["category"] == "NETWORK_RECOVERED"
    )
    acknowledged = client.post(
        f"/api/alerts/{recovered['id']}/acknowledge",
        headers={"X-CSRF-Token": token},
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json["alert"]["status"] == "ACKNOWLEDGED"

    resolved = client.post(
        f"/api/alerts/{recovered['id']}/resolve",
        headers={"X-CSRF-Token": token},
    )
    assert resolved.status_code == 200
    assert resolved.json["alert"]["status"] == "RESOLVED"


def test_analytics_and_csv_use_database_records(client):
    login(client, "admin", "AdminPassword123!")

    trends = client.get("/api/analytics/trends?days=30")
    assert trends.status_code == 200
    assert isinstance(trends.json["severity_distribution"], dict)
    assert isinstance(trends.json["recovery_trends"], dict)

    report = client.get("/api/reports/incidents.csv")
    assert report.status_code == 200
    assert report.mimetype == "text/csv"
    assert "incident_id" in report.text


def test_security_headers_are_applied(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "no-store" in response.headers["Cache-Control"]


def test_five_failed_logins_lock_the_account(app, client):
    for _ in range(5):
        response = login(client, "admin", "IncorrectPassword123!")
        assert response.status_code == 401

    with app.app_context():
        user = db.session.scalar(select(User).where(User.username == "admin"))
        assert user.is_locked()


def test_real_network_mode_is_disabled_by_default(client):
    login_response = login(client, "admin", "AdminPassword123!")
    token = login_response.json["csrf_token"]

    status = client.get("/api/network-mode")
    assert status.status_code == 200
    assert status.json["network_mode"]["mode"] == "SIMULATION"
    assert status.json["network_mode"]["physical_changes"] is False

    attempt = client.post(
        "/api/network-mode/real-network",
        headers={"X-CSRF-Token": token},
        json={"authorization_confirmed": True},
    )
    assert attempt.status_code == 501
    assert attempt.json["network_mode"]["available"] is False


def test_analyst_cannot_change_network_mode(client):
    response = login(client, "analyst", "AnalystPassword123!")
    token = response.json["csrf_token"]

    response = client.post(
        "/api/network-mode/simulation",
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 403
