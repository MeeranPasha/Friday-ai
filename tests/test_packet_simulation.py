import time

from sqlalchemy import select

from src.app.extensions import db, socketio
from src.app.models import (
    NetworkDevice,
    NetworkLink,
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    User,
)
from src.app.network.packet_simulation import LinkScheduler, parse_bandwidth_bps


def test_link_scheduler_uses_bandwidth_and_queue_capacity():
    class Link:
        id = 7
        bandwidth = "1Mbps"
        queue_capacity = 1

    link = Link()
    scheduler = LinkScheduler()

    first = scheduler.schedule(link, "packet-1", 1000)
    second = scheduler.schedule(link, "packet-2", 1000)
    third = scheduler.schedule(link, "packet-3", 1000)

    assert parse_bandwidth_bps("1Mbps") == 1_000_000
    assert first["dropped"] is False
    assert second["dropped"] is False
    assert second["queue_wait_ms"] > 0
    assert third["dropped"] is True


def test_udp_protocol_workflow_is_persisted(app, client):
    configure_endpoints(app)
    response = client.post(
        "/api/simulation/protocol",
        headers=login_headers(client),
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "protocol": "UDP",
            "source_port": 49152,
            "destination_port": 53,
        },
    )
    assert response.status_code == 201, response.json
    assert response.json["packet"]["protocol"] == "UDP"
    assert response.json["packet"]["status"] == "SUCCESS"
    event_types = [event["event_type"] for event in response.json["packet"]["events"]]
    assert "UDP_DATAGRAM_SENT" in event_types
    assert "UDP_DATAGRAM_DELIVERED" in event_types


def login_headers(client):
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert response.status_code == 200
    return {"X-CSRF-Token": response.json["csrf_token"]}


def configure_endpoints(app):
    with app.app_context():
        source = db.session.scalar(select(NetworkDevice).where(NetworkDevice.device_id == "h1"))
        destination = db.session.scalar(select(NetworkDevice).where(NetworkDevice.device_id == "h2"))
        source.ip_address = "192.0.2.1/24"
        destination.ip_address = "192.0.2.2/24"
        db.session.commit()


def wait_for_run(client, simulation_id, statuses, timeout=4):
    deadline = time.monotonic() + timeout
    latest = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/simulation/runs/{simulation_id}")
        assert response.status_code == 200, response.json
        latest = response.json
        if latest["run"]["status"] in statuses:
            return latest
        time.sleep(0.03)
    raise AssertionError(f"Simulation did not reach {statuses}; last state was {latest}.")


def create_analyst_run(app, analyst_client):
    configure_endpoints(app)
    login = analyst_client.post(
        "/api/auth/login",
        json={"username": "analyst", "password": "AnalystPassword123!"},
    )
    assert login.status_code == 200
    headers = {"X-CSRF-Token": login.json["csrf_token"]}
    response = analyst_client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "execution_mode": "live",
            "speed": 4,
        },
    )
    assert response.status_code == 202, response.json
    simulation_id = response.json["simulation_id"]
    assert wait_for_run(analyst_client, simulation_id, {"COMPLETED"})["run"]["status"] == "COMPLETED"
    return simulation_id


def emit_private_status_probe(app, simulation_id):
    with app.app_context():
        socketio.emit(
            "simulation:status",
            {"simulation_id": simulation_id, "status": "ACCESS_PROBE"},
            to=f"simulation:{simulation_id}",
        )


def test_icmp_simulation_records_actual_path_events_and_dashboard_metrics(app, client):
    configure_endpoints(app)
    headers = login_headers(client)
    response = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "packet_size": 96,
            "random_seed": 12,
        },
    )

    assert response.status_code == 201, response.json
    result = response.json["packets"][0]
    assert result["status"] == "SUCCESS"
    assert result["protocol"] == "ICMP"
    assert result["source_ip"] == "192.0.2.1"
    assert result["destination_ip"] == "192.0.2.2"
    assert result["forwarding_path"] == ["h1", "s1", "s2", "s4", "h2"]
    assert result["drop_reason"] is None
    assert result["events"][-1]["event_type"] == "PACKET_DELIVERED"

    history = client.get("/api/simulation/packets")
    assert history.status_code == 200
    assert history.json["packets"][0]["packet_id"] == result["packet_id"]
    assert len(history.json["packets"][0]["events"]) == len(result["events"])

    dashboard = client.get("/api/admin/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json["metrics"]["packets_sent"] == 1
    assert dashboard.json["metrics"]["packets_delivered"] == 1
    assert dashboard.json["metrics"]["packets_dropped"] == 0
    assert dashboard.json["metrics"]["packet_delivery_ratio_pct"] == 100


def test_icmp_simulation_reports_configured_packet_loss(app, client):
    configure_endpoints(app)
    with app.app_context():
        for link in db.session.scalars(select(NetworkLink)).all():
            link.packet_loss = 100
        db.session.commit()

    response = client.post(
        "/api/simulation/packets",
        headers=login_headers(client),
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "random_seed": 1,
        },
    )

    assert response.status_code == 201, response.json
    packet = response.json["packets"][0]
    assert packet["status"] == "FAILED"
    assert packet["drop_reason"] == "PACKET_LOSS"
    assert packet["events"][-1]["event_type"] == "PACKET_DROPPED"


def test_icmp_simulation_uses_available_alternate_path(app, client):
    configure_endpoints(app)
    with app.app_context():
        failed_link = db.session.scalar(
            select(NetworkLink).where(
                NetworkLink.source_id == "s2",
                NetworkLink.target_id == "s4",
            )
        )
        failed_link.status = "FAILED"
        db.session.commit()

    response = client.post(
        "/api/simulation/packets",
        headers=login_headers(client),
        json={"source_device_id": "h1", "destination_device_id": "h2"},
    )

    assert response.status_code == 201, response.json
    packet = response.json["packets"][0]
    assert packet["status"] == "SUCCESS"
    assert packet["forwarding_path"] == ["h1", "s1", "s3", "s4", "h2"]


def test_icmp_simulation_reports_ttl_expiration_at_router(app, client):
    configure_endpoints(app)
    with app.app_context():
        router = db.session.scalar(select(NetworkDevice).where(NetworkDevice.device_id == "s2"))
        router.device_type = "ROUTER"
        db.session.commit()

    response = client.post(
        "/api/simulation/packets",
        headers=login_headers(client),
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "ttl": 1,
        },
    )

    assert response.status_code == 201, response.json
    packet = response.json["packets"][0]
    assert packet["status"] == "FAILED"
    assert packet["drop_reason"] == "TTL_EXPIRED"
    assert packet["forwarding_path"] == ["h1", "s1", "s2"]


def test_icmp_simulation_does_not_deliver_from_unobserved_endpoint(app, client):
    configure_endpoints(app)
    with app.app_context():
        source = db.session.scalar(select(NetworkDevice).where(NetworkDevice.device_id == "h1"))
        source.status = "UNOBSERVED"
        db.session.commit()

    response = client.post(
        "/api/simulation/packets",
        headers=login_headers(client),
        json={"source_device_id": "h1", "destination_device_id": "h2"},
    )

    assert response.status_code == 201, response.json
    packet = response.json["packets"][0]
    assert packet["status"] == "FAILED"
    assert packet["drop_reason"] == "DEVICE_STATE_UNKNOWN"
    assert packet["events"][-1]["event_type"] == "PACKET_FAILED"


def test_icmp_simulation_rejects_missing_ip_configuration_and_bad_limits(client):
    headers = login_headers(client)
    missing_address = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={"source_device_id": "h1", "destination_device_id": "h2"},
    )
    assert missing_address.status_code == 409
    assert "no configured IP" in missing_address.json["error"]

    invalid_count = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "count": 101,
        },
    )
    assert invalid_count.status_code == 400

    with client.application.app_context():
        assert db.session.scalar(select(PacketSimulation.id)) is None
        assert db.session.scalar(select(PacketSimulationEvent.id)) is None


def test_live_icmp_streams_persisted_route_events_and_supports_replay(app, client):
    configure_endpoints(app)
    headers = login_headers(client)
    socket_client = socketio.test_client(app, flask_test_client=client)
    response = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "execution_mode": "live",
            "speed": 4,
        },
    )
    assert response.status_code == 202, response.json
    simulation_id = response.json["simulation_id"]
    subscription = socket_client.emit(
        "simulation:subscribe",
        {"simulation_id": simulation_id},
        callback=True,
    )
    assert subscription is not None, (
        f"connected={socket_client.is_connected()}, "
        f"handlers={socketio.server.handlers}, received={socket_client.get_received()}"
    )
    assert subscription["ok"] is True

    finished = wait_for_run(client, simulation_id, {"COMPLETED", "FAILED"})
    assert finished["run"]["status"] == "COMPLETED"
    packet = finished["packets"][0]
    assert packet["status"] == "DELIVERED"
    assert packet["forwarding_path"] == ["h1", "s1", "s2", "s4", "h2"]
    replay = client.get(f"/api/simulation/runs/{simulation_id}/events?after_sequence=0")
    assert replay.status_code == 200
    persisted_events = replay.json["events"]
    assert [event["sequence"] for event in persisted_events] == list(
        range(1, len(persisted_events) + 1)
    )
    assert persisted_events[0]["event_type"] == "PACKET_CREATED"
    assert any(event["event_type"] == "LINK_TRANSMISSION_STARTED" for event in persisted_events)
    assert persisted_events[-1]["event_type"] == "PACKET_DELIVERED"

    received = socket_client.get_received()
    stream_events = [item["args"][0] for item in received if item["name"] == "simulation:event"]
    assert stream_events
    assert [event["sequence"] for event in stream_events] == sorted(
        event["sequence"] for event in stream_events
    )

    assert [event["sequence"] for event in replay.json["events"]] == list(
        range(1, len(persisted_events) + 1)
    )
    socket_client.disconnect()


def test_live_simulation_pause_step_resume_and_stop(app, client):
    configure_endpoints(app)
    headers = login_headers(client)
    response = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "execution_mode": "live",
            "speed": 0.25,
        },
    )
    assert response.status_code == 202, response.json
    simulation_id = response.json["simulation_id"]

    pause = client.post(f"/api/simulation/runs/{simulation_id}/pause", headers=headers)
    assert pause.status_code == 200, pause.json
    paused = wait_for_run(client, simulation_id, {"PAUSED"})
    sequence = paused["run"]["event_sequence"]
    time.sleep(0.12)
    unchanged = client.get(f"/api/simulation/runs/{simulation_id}")
    assert unchanged.json["run"]["event_sequence"] == sequence

    step = client.post(f"/api/simulation/runs/{simulation_id}/step", headers=headers)
    assert step.status_code == 200, step.json
    stepped = wait_for_run(client, simulation_id, {"PAUSED"})
    assert stepped["run"]["event_sequence"] == sequence + 1

    resume = client.post(f"/api/simulation/runs/{simulation_id}/resume", headers=headers)
    assert resume.status_code == 200, resume.json
    completed = wait_for_run(client, simulation_id, {"COMPLETED", "FAILED"})
    assert completed["run"]["status"] == "COMPLETED"

    second = client.post(
        "/api/simulation/packets",
        headers=headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "execution_mode": "live",
            "speed": 0.25,
        },
    )
    assert second.status_code == 202, second.json
    stopped_id = second.json["simulation_id"]
    stop = client.post(f"/api/simulation/runs/{stopped_id}/stop", headers=headers)
    assert stop.status_code == 200, stop.json
    cancelled = wait_for_run(client, stopped_id, {"CANCELLED"})
    assert cancelled["run"]["status"] == "CANCELLED"
    assert all(packet["status"] == "CANCELLED" for packet in cancelled["packets"])


def test_live_simulation_events_are_scoped_to_the_owner(app, client):
    configure_endpoints(app)
    admin_headers = login_headers(client)
    response = client.post(
        "/api/simulation/packets",
        headers=admin_headers,
        json={
            "source_device_id": "h1",
            "destination_device_id": "h2",
            "execution_mode": "live",
            "speed": 4,
        },
    )
    assert response.status_code == 202, response.json
    simulation_id = response.json["simulation_id"]
    wait_for_run(client, simulation_id, {"COMPLETED", "FAILED"})

    client.post("/api/auth/logout", headers=admin_headers)
    analyst_login = client.post(
        "/api/auth/login",
        json={"username": "analyst", "password": "AnalystPassword123!"},
    )
    assert analyst_login.status_code == 200
    analyst_headers = {"X-CSRF-Token": analyst_login.json["csrf_token"]}
    hidden = client.get(f"/api/simulation/runs/{simulation_id}")
    assert hidden.status_code == 404

    socket_client = socketio.test_client(app, flask_test_client=client)
    subscription = socket_client.emit(
        "simulation:subscribe",
        {"simulation_id": simulation_id},
        callback=True,
    )
    assert subscription is not None, (
        f"connected={socket_client.is_connected()}, "
        f"handlers={socketio.server.handlers}, received={socket_client.get_received()}"
    )
    assert subscription["ok"] is False
    socket_client.disconnect()

    with app.app_context():
        run = db.session.get(PacketSimulationRun, simulation_id)
        assert run.owner_id is not None


def test_deactivating_a_user_revokes_existing_simulation_room_access(app, client):
    analyst_client = app.test_client()
    simulation_id = create_analyst_run(app, analyst_client)
    socket_client = socketio.test_client(app, flask_test_client=analyst_client)
    subscription = socket_client.emit(
        "simulation:subscribe",
        {"simulation_id": simulation_id},
        callback=True,
    )
    assert subscription["ok"] is True
    socket_client.get_received()

    admin_headers = login_headers(client)
    with app.app_context():
        analyst_id = db.session.scalar(select(User.id).where(User.username == "analyst"))
    response = client.patch(
        f"/api/admin/users/{analyst_id}",
        headers=admin_headers,
        json={"active": False},
    )
    assert response.status_code == 200

    emit_private_status_probe(app, simulation_id)
    assert not any(
        event["name"] == "simulation:status"
        for event in socket_client.get_received()
    )
    socket_client.disconnect()


def test_removing_admin_role_revokes_existing_simulation_room_access(app, client):
    simulation_id = create_analyst_run(app, app.test_client())
    admin_headers = login_headers(client)
    socket_client = socketio.test_client(app, flask_test_client=client)
    subscription = socket_client.emit(
        "simulation:subscribe",
        {"simulation_id": simulation_id},
        callback=True,
    )
    assert subscription["ok"] is True
    socket_client.get_received()

    with app.app_context():
        admin_id = db.session.scalar(select(User.id).where(User.username == "admin"))
    response = client.patch(
        f"/api/admin/users/{admin_id}",
        headers=admin_headers,
        json={"role": "SECURITY_ANALYST"},
    )
    assert response.status_code == 200

    emit_private_status_probe(app, simulation_id)
    assert not any(
        event["name"] == "simulation:status"
        for event in socket_client.get_received()
    )
    socket_client.disconnect()
