import io

from flask import current_app
from sqlalchemy import delete, select

from src.app import create_app
from src.app.extensions import db
from src.app.models import (
    Alert,
    AnomalyPrediction,
    DecisionRecord,
    Incident,
    IncidentResolution,
    MonitoringObservation,
    NetworkDevice,
    NetworkLink,
    RecoveryVerification,
    SystemSetting,
    TrafficObservation,
    TopologySnapshot,
    PacketTracerConnection,
)
from src.app.integrations.packet_tracer import PacketTracerAdapter


def clear_operational_records():
    for model in (
        DecisionRecord,
        AnomalyPrediction,
        Alert,
        IncidentResolution,
        RecoveryVerification,
        Incident,
        MonitoringObservation,
        TrafficObservation,
        NetworkLink,
        NetworkDevice,
        TopologySnapshot,
    ):
        db.session.execute(delete(model))
    db.session.commit()
    db.session.expire_all()
    current_app.extensions["friday_network_engine"].refresh()
    current_app.extensions["friday_active_route"] = None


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


def test_packet_tracer_adapter_normalizes_verified_structured_topology():
    normalized = PacketTracerAdapter().normalize({
        "devices": [
            {"id": "r1", "name": "Router 1", "type": "ROUTER", "ip_address": "10.0.0.1"},
            {"id": "pc1", "name": "PC 1", "type": "HOST", "ip_address": "10.0.0.10"},
        ],
        "links": [
            {"source": "r1", "target": "pc1", "weight": 2, "connection_type": "ETHERNET"},
        ],
    })
    assert normalized["devices"][0]["device_id"] == "r1"
    assert normalized["devices"][0]["properties"]["source"] == "CISCO_PACKET_TRACER"
    assert normalized["links"][0]["source_id"] == "r1"
    assert normalized["links"][0]["target_id"] == "pc1"


def test_packet_tracer_adapter_rejects_invalid_topology():
    try:
        PacketTracerAdapter().normalize({
            "devices": [{"id": "r1", "name": "Router", "type": "ROUTER"}],
            "links": [{"source": "r1", "target": "missing", "weight": 1}],
        })
    except ValueError as error:
        assert "Link endpoint" in str(error)
    else:
        raise AssertionError("Invalid Packet Tracer topology was accepted")


def test_packet_tracer_status_is_honest_about_direct_api_support(client):
    headers = login_as(client, "admin")
    response = client.get("/api/integrations/packet-tracer/status", headers=headers)
    assert response.status_code == 200
    status = response.json["packet_tracer"]
    assert status["direct_api_supported"] is False
    assert status["direct_pkt_parsing_supported"] is False
    assert status["topology_import_supported"] is True


def test_packet_tracer_status_persists_actual_detection_state(client):
    headers = login_as(client, "admin")
    response = client.get("/api/integrations/packet-tracer/status", headers=headers)
    assert response.status_code == 200
    status = response.json["packet_tracer"]
    assert status["connection_status"] in (
        "PACKET_TRACER_NOT_INSTALLED",
        "PACKET_TRACER_DETECTED",
        "PACKET_TRACER_RUNNING",
    )
    assert "executable_found" in status
    assert "running" in status
    assert "bundled_project_count" in status
    with client.application.app_context():
        record = db.session.scalar(
            select(PacketTracerConnection).order_by(PacketTracerConnection.id.desc()).limit(1)
        )
        assert record is not None
        assert record.last_checked_at is not None


def test_admin_can_import_packet_tracer_json_topology(client):
    headers = login_as(client, "admin")
    response = client.post(
        "/api/integrations/packet-tracer/import",
        headers=headers,
        json={
            "devices": [
                {"device_id": "r1", "name": "Router 1", "device_type": "ROUTER", "ip_address": "10.0.0.1"},
                {"device_id": "r2", "name": "Router 2", "device_type": "ROUTER", "ip_address": "10.0.0.2"},
            ],
            "links": [
                {"source": "r1", "target": "r2", "weight": 1, "connection_type": "ETHERNET"},
            ],
        },
    )
    assert response.status_code == 201
    assert response.json["topology"]["mode"] == "PACKET_TRACER"
    topology = client.get("/api/topology")
    assert topology.status_code == 200
    assert topology.json["mode"] == "PACKET_TRACER"
    assert len(topology.json["devices"]) == 2
    assert len(topology.json["links"]) == 1
    status = client.get("/api/integrations/packet-tracer/status", headers=headers)
    assert status.status_code == 200
    assert status.json["packet_tracer"]["integration_status"] == "INTEGRATION_READY"


def test_analyst_cannot_import_packet_tracer_topology(client):
    headers = login_as(client, "analyst")
    response = client.post(
        "/api/integrations/packet-tracer/import",
        headers=headers,
        json={"devices": [], "links": []},
    )
    assert response.status_code == 403


def test_packet_tracer_file_upload_rejects_non_pkt_files(client):
    headers = login_as(client, "admin")
    response = client.post(
        "/api/integrations/packet-tracer/upload",
        headers=headers,
        data={"file": (io.BytesIO(b"{}"), "topology.json")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400


def test_packet_tracer_manual_disconnect_and_restore_use_shared_engine(client):
    headers = login_as(client, "admin")
    imported = client.post(
        "/api/integrations/packet-tracer/import",
        headers=headers,
        json={
            "devices": [
                {"device_id": "r1", "name": "Router 1", "device_type": "ROUTER"},
                {"device_id": "r2", "name": "Router 2", "device_type": "ROUTER"},
            ],
            "links": [
                {"source": "r1", "target": "r2", "weight": 1},
            ],
        },
    )
    assert imported.status_code == 201
    link_id = client.get("/api/topology").json["links"][0]["id"]

    disconnected = client.post(
        "/api/integrations/packet_tracer/events",
        headers=headers,
        json={
            "component_type": "LINK",
            "component_id": "r1-r2",
            "link_id": link_id,
            "action": "DISCONNECT",
        },
    )
    assert disconnected.status_code == 200
    with client.application.app_context():
        link = db.session.get(NetworkLink, link_id)
        assert link.status == "FAILURE_CONFIRMED"

    restored = client.post(
        "/api/integrations/packet_tracer/events",
        headers=headers,
        json={
            "component_type": "LINK",
            "component_id": "r1-r2",
            "link_id": link_id,
            "action": "RESTORE",
        },
    )
    assert restored.status_code == 200
    with client.application.app_context():
        link = db.session.get(NetworkLink, link_id)
        assert link.status == "HEALTHY"


def test_network_engine_is_initialized_from_seeded_topology(app):
    engine = app.extensions["friday_network_engine"]
    assert engine.graph().number_of_nodes() == 6
    assert engine.graph().number_of_edges() == 6
    assert app.extensions["friday_active_route"] == ["h1", "s1", "s2", "s4", "h2"]


def test_fresh_application_does_not_seed_operational_records(tmp_path):
    fresh_app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-only-secret-key-not-for-production",
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "SESSION_COOKIE_SECURE": False,
    })
    fresh_app.instance_path = str(tmp_path)
    with fresh_app.app_context():
        for model in (
            NetworkDevice,
            NetworkLink,
            TopologySnapshot,
            MonitoringObservation,
            Incident,
            RecoveryVerification,
            Alert,
            TrafficObservation,
            AnomalyPrediction,
            DecisionRecord,
        ):
            assert db.session.scalar(select(model.id).limit(1)) is None
    fresh_app.extensions["friday_monitoring"].stop()


def test_empty_operational_state_is_query_backed_and_survives_relogin(client):
    headers = login_as(client, "admin")
    with client.application.app_context():
        clear_operational_records()

    dashboard = client.get("/api/admin/dashboard")
    assert dashboard.status_code == 200
    metrics = dashboard.json["metrics"]
    assert metrics["total_devices"] == 0
    assert metrics["active_links"] == 0
    assert metrics["failed_links"] == 0
    assert metrics["active_incidents"] == 0
    assert metrics["open_alerts"] == 0
    assert metrics["detected_anomalies"] == 0
    assert metrics["successful_recoveries"] == 0
    assert metrics["packet_event_count"] == 0
    assert metrics["traffic_observation_count"] == 0
    assert dashboard.json["system"]["network_health"] == "UNKNOWN"

    assert client.get("/api/topology").json["devices"] == []
    assert client.get("/api/topology").json["links"] == []
    assert client.get("/api/topology/snapshots").json["snapshots"] == []
    assert client.get("/api/alerts").json["alerts"] == []
    assert client.get("/api/incidents").json["incidents"] == []
    assert client.get("/api/monitoring/observations").json["observations"] == []
    assert client.get("/api/traffic/observations").json["observations"] == []

    client.post("/api/auth/logout", headers=headers)
    login_as(client, "admin")
    refreshed = client.get("/api/admin/dashboard")
    assert refreshed.json["metrics"]["total_devices"] == 0
    assert refreshed.json["system"]["network_health"] == "UNKNOWN"


def test_dashboard_counters_follow_device_and_link_mutations(client):
    headers = login_as(client, "admin")
    with client.application.app_context():
        clear_operational_records()

    first = client.post(
        "/api/topology/devices",
        headers=headers,
        json={"device_id": "host-a", "name": "Host A", "device_type": "HOST"},
    )
    second = client.post(
        "/api/topology/devices",
        headers=headers,
        json={"device_id": "server-b", "name": "Server B", "device_type": "SERVER"},
    )
    assert first.status_code == 201
    assert second.status_code == 201
    link = client.post(
        "/api/topology/links",
        headers=headers,
        json={"source": "host-a", "target": "server-b", "weight": 1},
    )
    assert link.status_code == 201
    metrics = client.get("/api/admin/dashboard").json["metrics"]
    assert metrics["total_devices"] == 2
    assert metrics["active_links"] == 1

    assert client.delete(
        f"/api/topology/links/{link.json['link']['id']}",
        headers=headers,
    ).status_code == 200
    assert client.delete(
        f"/api/topology/devices/{first.json['device']['id']}",
        headers=headers,
    ).status_code == 200
    assert client.delete(
        f"/api/topology/devices/{second.json['device']['id']}",
        headers=headers,
    ).status_code == 200
    metrics = client.get("/api/admin/dashboard").json["metrics"]
    assert metrics["total_devices"] == 0
    assert metrics["active_links"] == 0


def test_successful_recovery_requires_a_persisted_successful_verification(client):
    login_as(client, "admin")
    with client.application.app_context():
        clear_operational_records()
        incident = Incident(
            affected_component_type="LINK",
            affected_component_id="host-a-server-b",
            category="LINK_FAILURE",
            severity="HIGH",
            status="INCIDENT_CLOSED",
        )
        db.session.add(incident)
        db.session.commit()
        incident_id = incident.id

    metrics = client.get("/api/admin/dashboard").json["metrics"]
    assert metrics["successful_recoveries"] == 0

    with client.application.app_context():
        db.session.add(RecoveryVerification(
            incident_id=incident_id,
            check_number=1,
            successful=True,
            details="Connectivity verified",
        ))
        db.session.commit()
    metrics = client.get("/api/admin/dashboard").json["metrics"]
    assert metrics["successful_recoveries"] == 1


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


def test_monitoring_checks_do_not_fabricate_traffic_observations(app):
    with app.app_context():
        observations = app.extensions["friday_monitoring"].check_once()
        assert observations
        assert db.session.scalar(select(TrafficObservation.id).limit(1)) is None
        assert db.session.scalar(select(MonitoringObservation.id).limit(1)) is not None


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
