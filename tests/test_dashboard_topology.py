import pytest

from flask import current_app
from sqlalchemy import delete, or_, select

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
)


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
    assert response.status_code == 200, response.json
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


def test_topology_import_normalizes_without_inventing_health():
    from src.app.network.topology_import import normalize_topology

    normalized = normalize_topology({
        "devices": [
            {
                "id": "r1",
                "name": "Router 1",
                "type": "ROUTER",
                "ip_address": "10.0.0.1/24",
                "attributes": {"site": "lab"},
            },
            {"id": "pc1", "name": "PC 1", "type": "HOST", "ip_address": "10.0.0.10"},
        ],
        "links": [{"source": "r1", "target": "pc1", "weight": 2}],
    })

    assert normalized["devices"][0]["device_id"] == "r1"
    assert normalized["devices"][0]["status"] == "UNOBSERVED"
    assert normalized["devices"][0]["properties"]["attributes"]["site"] == "lab"
    assert normalized["links"][0]["source_id"] == "r1"
    assert normalized["links"][0]["status"] == "UNOBSERVED"
    assert normalized["warnings"] == []


def test_topology_import_rejects_invalid_addresses_and_link_endpoints():
    from src.app.network.topology_import import normalize_topology

    with pytest.raises(ValueError, match="invalid IP address"):
        normalize_topology({
            "devices": [{"id": "r1", "type": "ROUTER", "ip_address": "999.1.1.1"}],
            "links": [],
        })
    with pytest.raises(ValueError, match="endpoint IDs"):
        normalize_topology({
            "devices": [{"id": "r1", "type": "ROUTER"}],
            "links": [{"source": "r1", "target": "missing"}],
        })


def test_device_configuration_validates_subnet_gateway_vlan_interfaces_and_duplicate_ip(client):
    headers = login_as(client, "admin")
    response = client.post(
        "/api/topology/devices",
        headers=headers,
        json={
            "device_id": "configured-host",
            "name": "Configured Host",
            "device_type": "HOST",
            "ip_address": "192.0.2.10/24",
            "properties": {
                "ip_configuration": {
                    "subnet_mask": "255.255.255.0",
                    "default_gateway": "192.0.2.1",
                },
                "vlan_id": 120,
                "interfaces": [{"name": "eth0", "ip_address": "192.0.2.10/24"}],
            },
        },
    )
    assert response.status_code == 201, response.json

    invalid_gateway = client.post(
        "/api/topology/devices",
        headers=headers,
        json={
            "device_id": "invalid-gateway",
            "name": "Invalid Gateway",
            "device_type": "HOST",
            "ip_address": "192.0.2.20/24",
            "properties": {
                "ip_configuration": {"default_gateway": "192.0.3.1"},
            },
        },
    )
    assert invalid_gateway.status_code == 400
    assert "same subnet" in invalid_gateway.json["error"]

    duplicate_ip = client.post(
        "/api/topology/devices",
        headers=headers,
        json={
            "device_id": "duplicate-host",
            "name": "Duplicate Host",
            "device_type": "HOST",
            "ip_address": "192.0.2.10",
        },
    )
    assert duplicate_ip.status_code == 409
    assert "already assigned" in duplicate_ip.json["error"]

    duplicate_interface_ip = client.post(
        "/api/topology/devices",
        headers=headers,
        json={
            "device_id": "duplicate-interface",
            "name": "Duplicate Interface",
            "device_type": "HOST",
            "ip_address": "192.0.2.11/24",
            "properties": {
                "interfaces": [{"name": "eth0", "ip_address": "192.0.2.10/24"}],
            },
        },
    )
    assert duplicate_interface_ip.status_code == 409
    assert "already assigned" in duplicate_interface_ip.json["error"]


def test_static_route_uses_longest_prefix_and_packet_simulation_follows_next_hop(app, client):
    headers = login_as(client, "admin")
    with app.app_context():
        host = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        )
        destination = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        )
        host.ip_address = "192.0.2.1/24"
        destination.ip_address = "192.0.2.2/24"
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "s1")
        ).ip_address = "192.0.2.3/24"
        host_id = host.id
        properties = dict(host.properties or {})
        properties["ip_configuration"] = {"default_gateway": "192.0.2.3"}
        properties["static_routes"] = [{
            "destination_cidr": "192.0.2.2/32",
            "next_hop_device_id": "s3",
            "metric": 5,
            "interface_id": "eth0",
        }, {
            "destination_cidr": "192.0.2.2/32",
            "next_hop_device_id": "s2",
            "metric": 20,
        }]
        db.session.commit()

    updated = client.patch(
        f"/api/topology/devices/{host_id}",
        headers=headers,
        json={"properties": properties},
    )
    assert updated.status_code == 200
    table_response = client.get("/api/routing/tables", headers=headers)
    assert table_response.status_code == 200
    host_table = next(
        table["routes"]
        for table in table_response.json["tables"]
        if table["device_id"] == "h1"
    )
    assert {route["type"] for route in host_table} == {"CONNECTED", "DEFAULT", "STATIC"}
    default_route = next(route for route in host_table if route["type"] == "DEFAULT")
    assert default_route["next_hop_device_id"] == "s1"

    simulation = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "h1", "destination_device_id": "h2"},
    )
    assert simulation.status_code == 201
    packet = simulation.json["packets"][0]
    assert packet["status"] == "SUCCESS"
    assert packet["selected_route"] == ["h1", "s1", "s3", "s4", "h2"]
    route_lookup = next(
        event for event in packet["events"] if event["event_type"] == "ROUTE_LOOKUP"
    )
    decision = route_lookup["details"]["routing_decision"]
    assert decision["destination_cidr"] == "192.0.2.2/32"
    assert decision["next_hop_device_id"] == "s3"
    assert decision["metric"] == 5


def test_routers_forward_packets_using_each_router_routing_table(app, client):
    headers = login_as(client, "admin")
    with app.app_context():
        devices = {
            device.device_id: device
            for device in db.session.scalars(select(NetworkDevice)).all()
        }
        devices["h1"].ip_address = "192.0.2.1/24"
        devices["h1"].properties = {
            "ip_configuration": {"default_gateway": "192.0.2.2"},
        }
        devices["h2"].ip_address = "203.0.113.2/24"
        devices["s2"].device_type = "ROUTER"
        devices["s2"].ip_address = "192.0.2.2/24"
        devices["s2"].properties = {
            "static_routes": [
                {
                    "destination_cidr": "203.0.113.0/24",
                    "next_hop_device_id": "s3",
                    "metric": 1,
                },
                {
                    "destination_cidr": "203.0.113.2/32",
                    "next_hop_device_id": "s3",
                    "metric": 100,
                },
                {
                    "destination_cidr": "203.0.113.2/32",
                    "next_hop_device_id": "s4",
                    "metric": 50,
                },
            ],
        }
        devices["s4"].device_type = "ROUTER"
        devices["s4"].ip_address = "203.0.113.1/24"
        db.session.commit()

    simulation = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "h1", "destination_device_id": "h2"},
    )
    assert simulation.status_code == 201, simulation.json
    packet = simulation.json["packets"][0]
    assert packet["status"] == "SUCCESS"
    assert packet["forwarding_path"] == ["h1", "s1", "s2", "s4", "h2"]
    route_lookup = next(
        event for event in packet["events"] if event["event_type"] == "ROUTE_LOOKUP"
    )
    decisions = route_lookup["details"]["routing_decisions"]
    assert [(item["device_id"], item["next_hop_device_id"]) for item in decisions] == [
        ("h1", "s2"),
        ("s2", "s4"),
        ("s4", "h2"),
    ]
    assert decisions[1]["destination_cidr"] == "203.0.113.2/32"
    assert decisions[1]["metric"] == 50
    forwarding = [
        event["details"]["routing_decision"]
        for event in packet["events"]
        if event["event_type"] == "FORWARDING_DECISION"
        and event["device_id"] in {"s2", "s4"}
    ]
    assert [item["type"] for item in forwarding] == ["STATIC", "CONNECTED"]


def test_router_without_matching_route_does_not_use_global_topology_path(app, client):
    headers = login_as(client, "admin")
    with app.app_context():
        devices = {
            device.device_id: device
            for device in db.session.scalars(select(NetworkDevice)).all()
        }
        devices["h1"].ip_address = "192.0.2.1/24"
        devices["h1"].properties = {
            "ip_configuration": {"default_gateway": "192.0.2.2"},
        }
        devices["h2"].ip_address = "203.0.113.2/24"
        devices["s2"].device_type = "ROUTER"
        devices["s2"].ip_address = "192.0.2.2/24"
        db.session.commit()

    simulation = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "h1", "destination_device_id": "h2"},
    )
    assert simulation.status_code == 201, simulation.json
    packet = simulation.json["packets"][0]
    assert packet["status"] == "FAILED"
    assert packet["drop_reason"] == "NO_ROUTE"
    route_lookup = next(
        event for event in packet["events"] if event["event_type"] == "ROUTE_LOOKUP"
    )
    assert "No route" in route_lookup["details"]["routing_decision"]["reason"]


def test_stale_topology_version_is_rejected_without_overwriting_latest_state(client):
    headers = login_as(client, "admin")
    current_version = client.get("/api/topology").json["version"]
    headers["If-Match"] = current_version
    first = client.post(
        "/api/topology/devices",
        headers=headers,
        json={"device_id": "versioned-1", "name": "Versioned 1", "device_type": "HOST"},
    )
    assert first.status_code == 201

    stale = client.post(
        "/api/topology/devices",
        headers=headers,
        json={"device_id": "versioned-2", "name": "Versioned 2", "device_type": "HOST"},
    )
    assert stale.status_code == 409
    assert "Topology changed" in stale.json["error"]
    assert client.get("/api/topology").json["version"] == stale.json["version"]


def test_admin_can_import_neutral_json_topology(client):
    headers = login_as(client, "admin")
    response = client.post(
        "/api/topology/import",
        headers=headers,
        json={
            "devices": [
                {"device_id": "r1", "name": "Router 1", "device_type": "ROUTER"},
                {"device_id": "r2", "name": "Router 2", "device_type": "ROUTER"},
            ],
            "links": [{"source": "r1", "target": "r2", "weight": 1}],
        },
    )
    assert response.status_code == 201, response.json
    assert response.json["topology"]["mode"] == "SIMULATION"
    topology = client.get("/api/topology")
    assert topology.status_code == 200
    assert topology.json["mode"] == "SIMULATION"
    assert len(topology.json["devices"]) == 2
    assert len(topology.json["links"]) == 1
    assert all(device["status"] == "UNOBSERVED" for device in topology.json["devices"])
    assert topology.json["links"][0]["status"] == "UNOBSERVED"
    observations = client.application.extensions["friday_monitoring"].check_once()
    assert all(item["status"] == "UNKNOWN" for item in observations)
    health = client.get("/api/network/health").json["network_health"]
    assert health["status"] == "UNKNOWN"
    assert health["connectivity_verified"] is False


def test_analyst_cannot_import_topology_and_external_simulator_routes_are_absent(client):
    headers = login_as(client, "analyst")
    response = client.post(
        "/api/topology/import",
        headers=headers,
        json={"devices": [], "links": []},
    )
    assert response.status_code == 403
    assert all("/integrations/" not in rule.rule for rule in client.application.url_map.iter_rules())


def test_imported_topology_uses_native_failure_pipeline(client):
    headers = login_as(client, "admin")
    imported = client.post(
        "/api/topology/import",
        headers=headers,
        json={
            "devices": [
                {"device_id": name, "name": name, "device_type": "ROUTER"}
                for name in ("r1", "r2", "r3")
            ],
            "links": [
                {"source": "r1", "target": "r2"},
                {"source": "r2", "target": "r3"},
                {"source": "r1", "target": "r3"},
            ],
        },
    )
    assert imported.status_code == 201
    with client.application.app_context():
        link = db.session.scalar(select(NetworkLink).where(
            NetworkLink.source_id == "r1",
            NetworkLink.target_id == "r3",
        ))
        link_id = link.id

    failure = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": link_id},
    )
    assert failure.status_code == 201, failure.json
    assert failure.json["incident"]["affected_component_id"] == "r1-r3"
    assert failure.json["incident"]["backup_route"]


def test_five_demo_topologies_load_as_persisted_native_topologies(client):
    headers = login_as(client, "admin")
    demos = client.get("/api/topology/demos", headers=headers)
    assert demos.status_code == 200
    assert [demo["id"] for demo in demos.json["demos"]] == [
        "basic-office",
        "redundant",
        "enterprise-office",
        "college-campus",
        "data-center",
        "hospital-network",
        "banking-network",
        "smart-city",
        "industrial-network",
        "airport-network",
    ]

    for demo_id in ("basic-office", "redundant", "enterprise-office", "college-campus", "data-center"):
        loaded = client.post(f"/api/topology/demos/{demo_id}/load", headers=headers)
        assert loaded.status_code == 200, loaded.json
        topology = client.get("/api/topology", headers=headers)
        assert topology.status_code == 200
        assert topology.json["devices"]
        assert topology.json["links"]
        assert loaded.json["demo"]["id"] == demo_id


def test_repeated_redundant_demo_load_succeeds(client):
    headers = login_as(client, "admin")
    for _ in range(2):
        loaded = client.post("/api/topology/demos/redundant/load", headers=headers)
        assert loaded.status_code == 200, loaded.json
        assert loaded.json["readiness"]["ready"] is True


def test_all_demo_topologies_deliver_packets_end_to_end(client):
    headers = login_as(client, "admin")
    scenarios = [
        ("basic-office", "office-host-a", "office-host-b"),
        ("redundant", "ha", "hb"),
        ("enterprise-office", "ent-host-a", "ent-server"),
        ("college-campus", "campus-host", "campus-server"),
        ("data-center", "dc-client", "dc-app"),
    ]

    for demo_id, source_id, destination_id in scenarios:
        loaded = client.post(f"/api/topology/demos/{demo_id}/load", headers=headers)
        assert loaded.status_code == 200, loaded.json
        assert loaded.json["readiness"]["ready"], (
            demo_id,
            loaded.json["readiness"]["issues"],
        )
        packet = client.post(
            "/api/simulation/packets",
            headers=headers,
            json={
                "source_device_id": source_id,
                "destination_device_id": destination_id,
                "packet_count": 1,
                "packet_size": 64,
                "ttl": 64,
            },
        )
        assert packet.status_code == 201, packet.json
        result = packet.json["packets"][0]
        assert result["status"] == "SUCCESS", (
            demo_id,
            result["forwarding_path"],
            result["drop_reason"],
        )
        assert result["forwarding_path"][0] == source_id
        assert result["forwarding_path"][-1] == destination_id


def test_redundant_network_primary_route_and_backup_failover(app, client):
    headers = login_as(client, "admin")
    loaded = client.post("/api/topology/demos/redundant/load", headers=headers)
    assert loaded.status_code == 200, loaded.json

    normal = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "packet_count": 1,
        },
    )
    assert normal.status_code == 201, normal.json
    normal_packet = normal.json["packets"][0]
    assert normal_packet["status"] == "SUCCESS"
    assert normal_packet["forwarding_path"] == [
        "ha", "sa", "ra", "rb", "sb", "hb",
    ]

    with app.app_context():
        primary_link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "ra",
                NetworkLink.target_id == "rb",
            )
        )
        assert primary_link is not None
        primary_link_id = primary_link.id

    failed = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": primary_link_id},
    )
    assert failed.status_code == 201, failed.json
    assert failed.json["incident"]["backup_route"] == [
        "ha", "sa", "ra", "rc", "sb", "hb",
    ]

    with app.app_context():
        service = app.extensions["friday_monitoring"]
        service.failure_threshold = 1
        app.config["RECOVERY_SUCCESS_THRESHOLD"] = 3
        for _ in range(3):
            service.check_once()
        incident = db.session.scalar(
            select(Incident).where(
                Incident.affected_component_id == "ra-rb"
            )
        )
        assert incident.status == "RECOVERY_VERIFIED"
        verification_checks = db.session.scalars(
            select(RecoveryVerification).where(
                RecoveryVerification.incident_id == incident.id
            )
        ).all()
        assert len(verification_checks) >= 3
        assert all(check.successful for check in verification_checks)

    backup = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "packet_count": 1,
        },
    )
    assert backup.status_code == 201, backup.json
    backup_packet = backup.json["packets"][0]
    assert backup_packet["status"] == "SUCCESS"
    assert backup_packet["forwarding_path"] == [
        "ha", "sa", "ra", "rc", "sb", "hb",
    ]


def test_router_b_failure_uses_router_c_alternate(app, client):
    headers = login_as(client, "admin")
    loaded = client.post("/api/topology/demos/redundant/load", headers=headers)
    assert loaded.status_code == 200, loaded.json

    failed = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={
            "scenario": "ROUTER_FAILURE",
            "component_type": "DEVICE",
            "component_id": "rb",
        },
    )
    assert failed.status_code == 201, failed.json
    assert failed.json["incident"]["affected_component_type"] == "DEVICE"
    assert failed.json["incident"]["affected_component_id"] == "rb"
    incident_id = failed.json["incident"]["id"]
    assert failed.json["incident"]["backup_route"] == [
        "ha", "sa", "ra", "rc", "sb", "hb",
    ]

    with app.app_context():
        router_b = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "rb")
        )
        assert router_b.status == "FAILURE_CONFIRMED"
        router_links = db.session.scalars(
            select(NetworkLink).where(
                or_(
                    NetworkLink.source_id == "rb",
                    NetworkLink.target_id == "rb",
                )
            )
        ).all()
        assert all(
            link.status == "FAILURE_CONFIRMED"
            and link.administrative_state == "SHUTDOWN"
            for link in router_links
        )

    packet = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "packet_count": 1,
        },
    )
    assert packet.status_code == 201, packet.json
    result = packet.json["packets"][0]
    assert result["status"] == "SUCCESS"
    assert result["forwarding_path"] == [
        "ha", "sa", "ra", "rc", "sb", "hb",
    ]

    with app.app_context():
        incident = db.session.get(Incident, incident_id)
        assert incident.status == "RECOVERY_VERIFIED"
        checks = db.session.scalars(
            select(RecoveryVerification).where(
                RecoveryVerification.incident_id == incident_id
            )
        ).all()
        assert checks
        assert all(check.successful for check in checks)


def test_basic_office_primary_link_failure_uses_backup_switch(app, client):
    headers = login_as(client, "admin")
    loaded = client.post("/api/topology/demos/basic-office/load", headers=headers)
    assert loaded.status_code == 200, loaded.json

    with app.app_context():
        primary_link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "office-host-a",
                NetworkLink.target_id == "office-switch",
            )
        )
        assert primary_link is not None
        primary_link_id = primary_link.id

    failed = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": primary_link_id},
    )
    assert failed.status_code == 201, failed.json
    backup_route = failed.json["incident"]["backup_route"]
    assert backup_route == [
        "office-host-a",
        "office-switch-backup",
        "office-host-b",
    ]
    assert all(
        set(pair) != {"office-host-a", "office-switch"}
        for pair in zip(backup_route, backup_route[1:])
    )

    incident_id = failed.json["incident"]["id"]
    verified = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers=headers,
    )
    assert verified.status_code == 200, verified.json
    assert verified.json["incident"]["status"] == "RECOVERY_VERIFIED", verified.json
    assert all(item["successful"] for item in verified.json["verification"])
    assert all(
        packet["status"] == "SUCCESS"
        for packet in client.get(
            f"/api/simulation/runs/{verified.json['simulation_id']}",
            headers=headers,
        ).json["packets"]
    )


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
    assert metrics["packet_count_observations"] == 0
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
    with app.app_context():
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        ).ip_address = "192.0.2.1/24"
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        ).ip_address = "192.0.2.2/24"
        db.session.commit()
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
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        ).ip_address = "192.0.2.1/24"
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        ).ip_address = "192.0.2.2/24"
        db.session.commit()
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
    verification_run = client.get(
        f"/api/simulation/runs/{verified.json['simulation_id']}",
        headers=headers,
    )
    assert verification_run.json["run"]["status"] == "COMPLETED"
    assert all(packet["status"] == "SUCCESS" for packet in verification_run.json["packets"])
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


def test_recovery_is_not_verified_when_actual_probe_cannot_be_sent(app, client):
    headers = login_as(client, "admin")
    with app.app_context():
        source = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        )
        destination = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        )
        source.ip_address = "192.0.2.1/24"
        destination.ip_address = "192.0.2.2/24"
        db.session.commit()
        link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s1",
                NetworkLink.target_id == "s2",
            )
        )
        link_id = link.id
    failure = client.post(
        "/api/simulation/failure",
        headers=headers,
        json={"component_type": "LINK", "link_id": link_id},
    )
    assert failure.status_code == 201
    incident_id = failure.json["incident"]["id"]
    with app.app_context():
        destination = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        )
        destination.ip_address = None
        db.session.commit()

    verification = client.post(
        f"/api/incidents/{incident_id}/verify",
        headers=headers,
    )
    assert verification.status_code == 200
    assert verification.json["incident"]["status"] == "RECOVERY_FAILED"
    assert all(not item["successful"] for item in verification.json["verification"])
    assert all("could not be sent" in item["details"] for item in verification.json["verification"])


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


def test_restoring_shutdown_link_returns_administrative_state_to_up(client):
    headers = login_as(client, "admin")
    with client.application.app_context():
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
        json={"scenario": "INTERFACE_SHUTDOWN", "link_id": link_id},
    )
    assert failed.status_code == 201
    with client.application.app_context():
        link = db.session.get(NetworkLink, link_id)
        assert link.status == "FAILURE_CONFIRMED"
        assert link.administrative_state == "SHUTDOWN"

    restored = client.post(f"/api/topology/links/{link_id}/restore", headers=headers)
    assert restored.status_code == 200
    assert restored.json["link"]["status"] == "HEALTHY"
    assert restored.json["link"]["administrative_state"] == "UP"
    assert client.application.extensions["friday_network_engine"].graph().has_edge("s1", "s2")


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
        h1 = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        )
        h2 = db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        )
        h1.ip_address = "192.0.2.1/24"
        h2.ip_address = "192.0.2.2/24"
        db.session.commit()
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
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h1")
        ).ip_address = "192.0.2.1/24"
        db.session.scalar(
            select(NetworkDevice).where(NetworkDevice.device_id == "h2")
        ).ip_address = "192.0.2.2/24"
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


def test_topology_replacement_tracks_active_network_and_isolates_runs(app, client):
    from src.app.models import PacketSimulationRun

    headers = login_as(client, "admin")
    loaded = client.post("/api/topology/demos/redundant/load", headers=headers)
    assert loaded.status_code == 200, loaded.json
    assert loaded.json["active_network"]["network_id"] == "demo:redundant"
    assert loaded.json["active_network"]["name"] == "Redundant Network"
    redundant_version = loaded.json["topology"]["version"]

    topo = client.get("/api/topology", headers=headers)
    assert topo.status_code == 200
    assert topo.json["active_network"]["network_id"] == "demo:redundant"
    assert topo.json["version"] == redundant_version

    dash = client.get("/api/admin/dashboard", headers=headers)
    assert dash.status_code == 200
    assert dash.json["topology"]["active_network"]["network_id"] == "demo:redundant"
    assert dash.json["topology"]["version"] == redundant_version

    # Trigger router failure on Router B and verify automatic verification timing
    failed = client.post(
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
    assert failed.status_code == 201, failed.json
    assert failed.json["incident"]["status"] == "RECOVERY_VERIFIED"
    assert failed.json["incident"]["recovery_verification_ms"] is not None
    assert failed.json["incident"]["backup_route"] == ["ha", "sa", "ra", "rc", "sb", "hb"]

    # Queue a live simulation run on redundant topology, then switch to college-campus
    live_run = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "execution_mode": "live",
            "count": 2,
        },
    )
    assert live_run.status_code == 202, live_run.json
    old_sim_id = live_run.json["simulation_id"]
    assert live_run.json["run"]["network_version"] == redundant_version
    assert live_run.json["run"]["network_id"] == "demo:redundant"

    switched = client.post("/api/topology/demos/college-campus/load", headers=headers)
    assert switched.status_code == 200, switched.json
    assert switched.json["active_network"]["network_id"] == "demo:college-campus"
    assert switched.json["topology"]["version"] != redundant_version

    with app.app_context():
        old_run = db.session.get(PacketSimulationRun, old_sim_id)
        assert old_run.status == "CANCELLED"
        open_incidents = db.session.scalars(
            select(Incident).where(Incident.incident_closed_at.is_(None))
        ).all()
        assert open_incidents == []

