from sqlalchemy import select

from src.app import create_app
from src.app.extensions import db
from src.app.models import Alert, Incident, NetworkDevice, NetworkLink, SystemSetting


def test_admin_can_reset_topology(client):
    headers = login_as(client, "admin")
    response = client.post("/api/topology/reset", headers=headers)
    assert response.status_code == 200
    assert response.json["devices"] == 0
    topology = client.get("/api/topology")
    assert topology.status_code == 200
    assert topology.json["devices"] == []
    assert topology.json["links"] == []


def login_as(client, username):
    password = "AdminPassword123!" if username == "admin" else "AnalystPassword123!"
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json["csrf_token"]}


def test_network_engine_is_initialized_from_seeded_topology(app):
    engine = app.extensions["friday_network_engine"]
    assert engine.graph().number_of_nodes() == 6
    assert engine.graph().number_of_edges() == 6
    assert app.extensions["friday_active_route"] == ["h1", "s1", "s2", "s4", "h2"]


def test_network_health_reflects_recovery_and_requires_live_monitoring(app, client, monkeypatch):
    headers = login_as(client, "admin")
    initial = client.get("/api/network/health")
    assert initial.status_code == 200
    assert initial.json["network_health"]["status"] == "UNKNOWN"
    assert initial.json["network_health"]["connectivity_verified"] is True

    with app.app_context():
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link_id = link.id

    failed = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": link_id},
    )
    incident_id = failed.json["incident"]["id"]
    recovering = client.get("/api/network/health").json["network_health"]
    assert recovering["status"] == "RECOVERING"
    assert recovering["connectivity_verified"] is True
    assert recovering["failed_links"] == 1

    verified = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers=headers,
    )
    assert verified.json["incident"]["status"] == "RECOVERY_VERIFIED"
    degraded = client.get("/api/network/health").json["network_health"]
    assert degraded["status"] == "DEGRADED"
    assert degraded["connectivity_verified"] is True
    assert degraded["failed_links"] == 1

    restored = client.post(
        f"/api/topology/links/{link_id}/restore",
        headers=headers,
    )
    assert restored.status_code == 200
    service = app.extensions["friday_monitoring"]
    service.check_once()
    monkeypatch.setattr(service, "is_running", lambda: True)
    healthy = client.get("/api/network/health").json["network_health"]
    assert healthy["status"] == "HEALTHY"
    assert healthy["failed_links"] == 0
    assert healthy["last_monitoring_timestamp"]


def test_network_health_reports_offline_when_topology_is_partitioned(client):
    headers = login_as(client, "admin")
    with client.application.app_context():
        links = db.session.scalars(
            select(NetworkLink).where(
                NetworkLink.source_id.in_(("h1", "s1")),
                NetworkLink.target_id.in_(("s1", "s2", "s3")),
            )
        ).all()
        for link in links:
            if {link.source_id, link.target_id} in ({"h1", "s1"}, {"s1", "s2"}, {"s1", "s3"}):
                link.status = "FAILURE_CONFIRMED"
        db.session.commit()

    health = client.get("/api/network/health").json["network_health"]
    assert health["status"] == "OFFLINE"
    assert health["connectivity_verified"] is False


def test_network_health_reselects_operational_path_when_active_route_is_stale(app, client):
    login_as(client, "admin")
    with app.app_context():
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link.status = "FAILURE_CONFIRMED"
        db.session.commit()

    health = client.get("/api/network/health").json["network_health"]
    assert health["connectivity_verified"] is True
    assert health["active_route"] == ["h1", "s1", "s3", "s4", "h2"]
    assert health["status"] == "DEGRADED"


def test_network_engine_excludes_administratively_down_links(app):
    with app.app_context():
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link.administrative_state = "DOWN"
        db.session.commit()
        engine = app.extensions["friday_network_engine"]
        engine.refresh()
        assert not engine.graph().has_edge("s1", "s2")


def test_application_restart_preserves_topology_records(tmp_path):
    database_path = str(tmp_path / "restart.db").replace("\\", "/")
    database_url = f"sqlite:///{database_path}"
    config = {
        "TESTING": True,
        "SECRET_KEY": "test-only-secret-key-not-for-production",
        "SQLALCHEMY_DATABASE_URI": database_url,
        "SESSION_COOKIE_SECURE": False,
    }
    first_app = create_app(config)
    with first_app.app_context():
        db.session.add(
            NetworkDevice(
                device_id="h1",
                name="User host",
                device_type="HOST",
                status="HEALTHY",
            )
        )
        db.session.commit()
        db.session.remove()
    first_app.extensions["friday_monitoring"].stop()

    second_app = create_app(config)
    with second_app.app_context():
        retained = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        )
        assert retained is not None
        assert retained.name == "User host"
    second_app.extensions["friday_monitoring"].stop()


def test_topology_mutations_refresh_the_shared_engine(app, client):
    headers = login_as(client, "admin")
    response = client.post(
        "/api/topology/devices",
        headers=headers,
        json={"device_id": "test-node", "name": "Test Node", "device_type": "SERVER"},
    )
    assert response.status_code == 201
    device_id = response.json["device"]["id"]

    response = client.post(
        "/api/topology/links",
        headers=headers,
        json={"source": "h1", "target": "test-node", "weight": 4},
    )
    assert response.status_code == 201
    link_id = response.json["link"]["id"]
    engine = app.extensions["friday_network_engine"]
    assert engine.graph().has_edge("h1", "test-node")

    response = client.delete(f"/api/topology/links/{link_id}", headers=headers)
    assert response.status_code == 200
    assert not engine.graph().has_edge("h1", "test-node")

    response = client.delete(f"/api/topology/devices/{device_id}", headers=headers)
    assert response.status_code == 200
    assert not engine.graph().has_node("test-node")


def test_snapshot_load_restores_database_and_engine(app, client):
    headers = login_as(client, "admin")
    saved = client.post(
        "/api/topology/snapshots",
        headers=headers,
        json={"name": "Test baseline"},
    )
    assert saved.status_code == 201
    snapshot_id = saved.json["snapshot"]["id"]

    added = client.post(
        "/api/topology/devices",
        headers=headers,
        json={"device_id": "temporary", "name": "Temporary", "device_type": "HOST"},
    )
    assert added.status_code == 201

    loaded = client.post(
        f"/api/topology/snapshots/{snapshot_id}/load",
        headers=headers,
    )
    assert loaded.status_code == 200
    assert loaded.json["device_count"] == 6
    assert not app.extensions["friday_network_engine"].graph().has_node("temporary")

    topology = client.get("/api/topology")
    assert len(topology.json["devices"]) == 6
    assert topology.json["active_route"] == ["h1", "s1", "s2", "s4", "h2"]


def test_simulated_failure_verification_and_link_restore(app, client):
    headers = login_as(client, "admin")
    with app.app_context():
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link_id = link.id

    failed = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": link_id},
    )
    assert failed.status_code == 201
    incident_id = failed.json["incident"]["id"]
    backup_route = failed.json["incident"]["backup_route"]
    assert backup_route == ["h1", "s1", "s3", "s4", "h2"]
    assert all(
        set(pair) != {"s1", "s2"}
        for pair in zip(backup_route, backup_route[1:])
    )

    verified = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers=headers,
    )
    assert verified.status_code == 200
    assert verified.json["incident"]["status"] == "RECOVERY_VERIFIED"
    assert all(item["successful"] for item in verified.json["verification"])

    duplicate = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": link_id},
    )
    assert duplicate.status_code == 200
    assert duplicate.json["duplicate_suppressed"] is True

    restored = client.post(f"/api/topology/links/{link_id}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json["link"]["status"] == "HEALTHY"
    assert app.extensions["friday_network_engine"].graph().has_edge("s1", "s2")


def test_restoring_link_resolves_link_incident_and_alert(app, client):
    headers = login_as(client, "admin")
    with app.app_context():
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link_id = link.id

    failed = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": link_id},
    )
    assert failed.status_code == 201
    incident_id = failed.json["incident"]["id"]

    restored = client.post(f"/api/topology/links/{link_id}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json["link"]["status"] == "HEALTHY"
    assert len(restored.json["restored_incidents"]) == 1

    with app.app_context():
        incident = db.session.get(Incident, incident_id)
        assert incident.status == "RECOVERY_VERIFIED"
        alerts = db.session.scalars(
            select(Alert).where(Alert.incident_id == incident_id)
        ).all()
        assert any(alert.category == "LINK_FAILURE" and alert.status == "RESOLVED" for alert in alerts)
        assert any(alert.category == "NETWORK_RECOVERED" and alert.status == "OPEN" for alert in alerts)


def test_monitoring_worker_start_is_idempotent_and_stops(app, client, monkeypatch):
    headers = login_as(client, "admin")
    service = app.extensions["friday_monitoring"]
    monkeypatch.setattr(service, "check_once", lambda: [])

    started = client.post("/api/monitoring/start", headers=headers)
    repeated = client.post("/api/monitoring/start", headers=headers)
    assert started.json["started"] is True
    assert repeated.json["started"] is False
    assert repeated.json["monitoring"]["running"] is True

    stopped = client.post("/api/monitoring/stop", headers=headers)
    assert stopped.status_code == 200
    assert stopped.json["monitoring"]["running"] is False


def test_monitoring_creates_one_measured_incident_after_failure_threshold(app):
    with app.app_context():
        service = app.extensions["friday_monitoring"]
        service.failure_threshold = 2
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link.status = "FAILURE_CONFIRMED"
        db.session.commit()

        first = service.check_once()
        assert any(
            item["component_id"] == "s1-s2" and item["status"] == "FAILURE_SUSPECTED"
            for item in first
        )
        second = service.check_once()
        assert any(
            item["component_id"] == "s1-s2" and item["status"] == "FAILED"
            for item in second
        )
        service.check_once()

        from src.app.models import Alert, Incident

        incidents = db.session.scalars(
            select(Incident).where(Incident.affected_component_id == "s1-s2")
        ).all()
        alerts = db.session.scalars(
            select(Alert).where(Alert.affected_component == "s1-s2")
        ).all()
        assert len(incidents) == 1
        assert incidents[0].status == "RECOVERING"
        assert incidents[0].detection_ms is not None
        assert incidents[0].backup_route
        assert len(alerts) == 1


def test_monitoring_automatically_verifies_failover_and_resolves_failure_alert(app):
    with app.app_context():
        service = app.extensions["friday_monitoring"]
        service.failure_threshold = 1
        app.config["RECOVERY_SUCCESS_THRESHOLD"] = 2
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link.status = "FAILURE_CONFIRMED"
        db.session.commit()

        service.check_once()
        incident = db.session.scalar(
            select(Incident).where(Incident.affected_component_id == "s1-s2")
        )
        assert incident.status == "RECOVERING"
        assert incident.backup_route == ["h1", "s1", "s3", "s4", "h2"]

        service.check_once()

        db.session.refresh(incident)
        assert incident.status == "RECOVERY_VERIFIED"
        assert incident.total_recovery_ms is not None
        service.check_once()
        assert len(
            db.session.scalars(
                select(Incident).where(Incident.affected_component_id == "s1-s2")
            ).all()
        ) == 1
        graph = app.extensions["friday_network_engine"].graph()
        assert all(
            graph.has_edge(first, second)
            for first, second in zip(incident.active_route, incident.active_route[1:])
        )
        assert all(
            set(pair) != {"s1", "s2"}
            for pair in zip(incident.active_route, incident.active_route[1:])
        )
        alerts = db.session.scalars(
            select(Alert).where(Alert.incident_id == incident.id)
        ).all()
        assert any(alert.category == "LINK_FAILURE" and alert.status == "RESOLVED" for alert in alerts)
        assert any(alert.category == "NETWORK_RECOVERED" and alert.status == "OPEN" for alert in alerts)


def test_auto_resolved_failure_does_not_create_duplicate_incidents(app):
    with app.app_context():
        service = app.extensions["friday_monitoring"]
        service.failure_threshold = 1
        app.config["RECOVERY_SUCCESS_THRESHOLD"] = 2
        db.session.add(SystemSetting(key="auto_resolve_incidents", value="true"))
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link.status = "FAILURE_CONFIRMED"
        db.session.commit()

        service.check_once()
        service.check_once()
        incident = db.session.scalar(
            select(Incident).where(Incident.affected_component_id == "s1-s2")
        )
        assert incident.status == "INCIDENT_CLOSED"
        assert incident.resolution.method == "AUTO"

        service.check_once()
        service.check_once()
        incidents = db.session.scalars(
            select(Incident).where(Incident.affected_component_id == "s1-s2")
        ).all()
        assert len(incidents) == 1


def test_analyst_cannot_restore_topology_link(client):
    headers = login_as(client, "analyst")
    response = client.post("/api/topology/links/1/restore", headers=headers)
    assert response.status_code == 403
