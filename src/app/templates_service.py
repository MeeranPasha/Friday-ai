import secrets
from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user
from sqlalchemy import select

from .extensions import db
from .models import (
    AuditLog,
    Incident,
    NetworkDevice,
    NetworkLink,
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    SimulationTemplate,
    TemplateRun,
    utcnow,
)

templates_bp = Blueprint("templates", __name__)

SUPPORTED_SIMULATION_TYPES = {
    "NORMAL_PACKET",
    "ROUTER_FAILURE_RECOVERY",
    "LINK_FAILURE_RECOVERY",
    "MULTI_PACKET",
    "TRAFFIC_MONITORING",
}

SUPPORTED_PROTOCOLS = {"ICMP", "TCP", "UDP", "DNS", "DHCP"}

BUILTIN_TEMPLATES = [
    {
        "template_id": "tpl-normal-icmp",
        "name": "Normal Packet Transmission",
        "description": "Verify baseline ICMP Echo connectivity between two endpoints on the Basic Office Network.",
        "category": "Connectivity",
        "topology_ref": "basic-office",
        "simulation_type": "NORMAL_PACKET",
        "configuration": {
            "source_device_id": "office-host-a",
            "destination_device_id": "office-host-b",
            "protocol": "ICMP",
            "packet_count": 1,
            "packet_interval_ms": 100,
            "packet_size": 64,
            "ttl": 64,
            "playback_speed": 1.0,
        },
    },
    {
        "template_id": "tpl-router-failover",
        "name": "Router Failure and Automatic Recovery",
        "description": "Simulate a router failure on the Redundant Network, trigger automatic alternate-route calculation, and verify ICMP delivery.",
        "category": "Resilience",
        "topology_ref": "redundant",
        "simulation_type": "ROUTER_FAILURE_RECOVERY",
        "configuration": {
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "protocol": "ICMP",
            "packet_count": 1,
            "packet_interval_ms": 100,
            "packet_size": 64,
            "ttl": 64,
            "failure_target": "rb",
            "failure_mode": "AUTOMATIC",
            "recovery_mode": "AUTOMATIC",
            "playback_speed": 1.0,
        },
    },
    {
        "template_id": "tpl-link-failover",
        "name": "Link Failure and Recovery",
        "description": "Simulate a primary link outage between Router A and Router B, keep endpoint devices operational, and verify alternate-path ICMP delivery.",
        "category": "Resilience",
        "topology_ref": "redundant",
        "simulation_type": "LINK_FAILURE_RECOVERY",
        "configuration": {
            "source_device_id": "ha",
            "destination_device_id": "hb",
            "protocol": "ICMP",
            "packet_count": 1,
            "packet_interval_ms": 100,
            "packet_size": 64,
            "ttl": 64,
            "failure_target": "ra-rb",
            "failure_mode": "AUTOMATIC",
            "recovery_mode": "AUTOMATIC",
            "playback_speed": 1.0,
        },
    },
    {
        "template_id": "tpl-multi-packet",
        "name": "Multiple Packet Transmission",
        "description": "Transmit a burst of 5 ICMP packets across the Enterprise Office Network and record delivery and latency metrics.",
        "category": "Throughput",
        "topology_ref": "enterprise-office",
        "simulation_type": "MULTI_PACKET",
        "configuration": {
            "source_device_id": "ent-host-a",
            "destination_device_id": "ent-server",
            "protocol": "ICMP",
            "packet_count": 5,
            "packet_interval_ms": 200,
            "packet_size": 128,
            "ttl": 64,
            "playback_speed": 1.5,
        },
    },
    {
        "template_id": "tpl-traffic-monitor",
        "name": "Network Traffic Monitoring",
        "description": "Generate multi-packet traffic across the Advanced Data Center Network to observe queue, latency, and delivery telemetry.",
        "category": "Monitoring",
        "topology_ref": "data-center",
        "simulation_type": "TRAFFIC_MONITORING",
        "configuration": {
            "source_device_id": "dc-client",
            "destination_device_id": "dc-app",
            "protocol": "ICMP",
            "packet_count": 4,
            "packet_interval_ms": 150,
            "packet_size": 256,
            "ttl": 64,
            "playback_speed": 1.0,
        },
    },
]


def seed_builtin_templates():
    existing_ids = set(
        db.session.scalars(
            select(SimulationTemplate.template_id).where(SimulationTemplate.is_builtin.is_(True))
        ).all()
    )
    created = 0
    for item in BUILTIN_TEMPLATES:
        if item["template_id"] not in existing_ids:
            db.session.add(
                SimulationTemplate(
                    template_id=item["template_id"],
                    name=item["name"],
                    description=item["description"],
                    category=item["category"],
                    topology_ref=item["topology_ref"],
                    simulation_type=item["simulation_type"],
                    configuration=item["configuration"],
                    is_builtin=True,
                    owner_id=None,
                    version=1,
                )
            )
            created += 1
    if created:
        db.session.commit()


def _is_admin():
    return bool(current_user.is_authenticated and current_user.role and current_user.role.name == "ADMINISTRATOR")


def _can_access_template(template):
    if template.is_builtin:
        return True
    if _is_admin():
        return True
    return template.owner_id == current_user.id


def _topology_device_count(topology_ref):
    from .api import DEMO_TOPOLOGIES

    demo = DEMO_TOPOLOGIES.get(topology_ref)
    if demo is not None:
        return len(demo.get("devices", []))
    if topology_ref == "current":
        return db.session.query(NetworkDevice).count()
    return None


def _validate_template_payload(payload, partial=False):
    if not isinstance(payload, dict):
        raise ValueError("A JSON object is required.")

    cleaned = {}
    if not partial or "name" in payload:
        name = str(payload.get("name") or "").strip()
        if not name or len(name) > 120:
            raise ValueError("Template name must be 1 to 120 characters.")
        cleaned["name"] = name

    if not partial or "description" in payload:
        description = str(payload.get("description") or "").strip()
        if len(description) > 500:
            raise ValueError("Description must be at most 500 characters.")
        cleaned["description"] = description

    if not partial or "category" in payload:
        category = str(payload.get("category") or "Custom").strip()
        if not category or len(category) > 64:
            raise ValueError("Category must be 1 to 64 characters.")
        cleaned["category"] = category

    if not partial or "topology_ref" in payload:
        from .api import DEMO_TOPOLOGIES

        topology_ref = str(payload.get("topology_ref") or "current").strip()
        if topology_ref != "current" and topology_ref not in DEMO_TOPOLOGIES:
            raise ValueError(f"Unknown topology reference: {topology_ref}")
        cleaned["topology_ref"] = topology_ref

    if not partial or "simulation_type" in payload:
        sim_type = str(payload.get("simulation_type") or "NORMAL_PACKET").strip().upper()
        if sim_type not in SUPPORTED_SIMULATION_TYPES:
            raise ValueError(f"Unsupported simulation type: {sim_type}")
        cleaned["simulation_type"] = sim_type

    if not partial or "configuration" in payload:
        raw_cfg = payload.get("configuration")
        if not isinstance(raw_cfg, dict):
            raise ValueError("configuration must be a JSON object.")
        source_id = str(raw_cfg.get("source_device_id") or "").strip()
        dest_id = str(raw_cfg.get("destination_device_id") or "").strip()
        if not source_id or not dest_id or source_id == dest_id:
            raise ValueError("Distinct source_device_id and destination_device_id are required.")
        protocol = str(raw_cfg.get("protocol") or "ICMP").strip().upper()
        if protocol not in SUPPORTED_PROTOCOLS:
            raise ValueError(f"Unsupported protocol: {protocol}")
        try:
            packet_count = int(raw_cfg.get("packet_count", 1))
            packet_interval_ms = int(raw_cfg.get("packet_interval_ms", 100))
            packet_size = int(raw_cfg.get("packet_size", 64))
            ttl = int(raw_cfg.get("ttl", 64))
            playback_speed = float(raw_cfg.get("playback_speed", 1.0))
        except (TypeError, ValueError) as exc:
            raise ValueError("Numeric packet configuration fields are invalid.") from exc
        if not 1 <= packet_count <= 50:
            raise ValueError("packet_count must be between 1 and 50.")
        if not 0 <= packet_interval_ms <= 5000:
            raise ValueError("packet_interval_ms must be between 0 and 5000.")
        if not 32 <= packet_size <= 1500:
            raise ValueError("packet_size must be between 32 and 1500.")
        if not 1 <= ttl <= 255:
            raise ValueError("ttl must be between 1 and 255.")
        if not 0.25 <= playback_speed <= 4.0:
            raise ValueError("playback_speed must be between 0.25 and 4.0.")

        cleaned["configuration"] = {
            "source_device_id": source_id,
            "destination_device_id": dest_id,
            "protocol": protocol,
            "packet_count": packet_count,
            "packet_interval_ms": packet_interval_ms,
            "packet_size": packet_size,
            "ttl": ttl,
            "playback_speed": playback_speed,
            "failure_target": str(raw_cfg.get("failure_target") or "").strip() or None,
            "failure_mode": str(raw_cfg.get("failure_mode") or "AUTOMATIC").strip().upper(),
            "recovery_mode": str(raw_cfg.get("recovery_mode") or "AUTOMATIC").strip().upper(),
        }
    return cleaned


def _serialize_template(template):
    last_run = db.session.scalar(
        select(TemplateRun)
        .where(TemplateRun.template_id == template.id)
        .order_by(TemplateRun.started_at.desc())
        .limit(1)
    )
    return template.to_dict(
        last_run=last_run,
        device_count=_topology_device_count(template.topology_ref),
    )


def _load_topology_ref(topology_ref):
    from .api import DEMO_TOPOLOGIES, _network_engine, _topology_readiness
    from .network.topology_import import normalize_topology
    from sqlalchemy import delete

    if topology_ref == "current":
        engine = _network_engine()
        engine.refresh()
        return _topology_readiness(engine)

    demo = DEMO_TOPOLOGIES.get(topology_ref)
    if demo is None:
        raise ValueError(f"Topology reference '{topology_ref}' was not found.")

    topology = normalize_topology({"devices": demo["devices"], "links": demo["links"]})
    db.session.execute(delete(NetworkLink))
    db.session.execute(delete(NetworkDevice))
    db.session.flush()
    devices = [
        NetworkDevice(
            device_id=item["device_id"],
            name=item["name"],
            device_type=item["device_type"],
            ip_address=item["ip_address"],
            location=item["location"],
            status="HEALTHY",
            position_x=item["position_x"],
            position_y=item["position_y"],
            properties=item["properties"],
        )
        for item in topology["devices"]
    ]
    db.session.add_all(devices)
    db.session.flush()
    db.session.add_all([
        NetworkLink(
            source_id=item["source_id"],
            target_id=item["target_id"],
            weight=item["weight"],
            status="HEALTHY",
            connection_type=item["connection_type"],
            source_interface=item["source_interface"],
            target_interface=item["target_interface"],
            bandwidth=item["bandwidth"],
            queue_capacity=item["queue_capacity"],
            latency_ms=item["latency_ms"],
            packet_loss=item["packet_loss"],
            administrative_state="UP",
        )
        for item in topology["links"]
    ])
    db.session.commit()
    current_app.extensions["friday_active_route"] = None
    engine = _network_engine()
    engine.refresh()
    return _topology_readiness(engine)


def register_template_routes(api_bp, roles_required):
    @api_bp.get("/templates")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def list_templates():
        seed_builtin_templates()
        query = select(SimulationTemplate).order_by(
            SimulationTemplate.is_builtin.desc(),
            SimulationTemplate.updated_at.desc(),
        )
        if not _is_admin():
            query = query.where(
                (SimulationTemplate.is_builtin.is_(True))
                | (SimulationTemplate.owner_id == current_user.id)
            )
        templates = db.session.scalars(query).all()
        return jsonify({"templates": [_serialize_template(t) for t in templates]}), 200

    @api_bp.get("/templates/<template_id>")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def get_template(template_id):
        seed_builtin_templates()
        template = db.session.scalar(
            select(SimulationTemplate).where(SimulationTemplate.template_id == template_id)
        )
        if template is None or not _can_access_template(template):
            return jsonify({"error": "Template not found or not authorized."}), 404
        runs = db.session.scalars(
            select(TemplateRun)
            .where(TemplateRun.template_id == template.id)
            .order_by(TemplateRun.started_at.desc())
            .limit(25)
        ).all()
        return jsonify({
            "template": _serialize_template(template),
            "runs": [r.to_dict() for r in runs],
        }), 200

    @api_bp.post("/templates")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def create_template():
        payload = request.get_json(silent=True)
        try:
            cleaned = _validate_template_payload(payload, partial=False)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        template = SimulationTemplate(
            template_id=f"tpl-{secrets.token_hex(6)}",
            name=cleaned["name"],
            description=cleaned["description"],
            category=cleaned["category"],
            topology_ref=cleaned["topology_ref"],
            simulation_type=cleaned["simulation_type"],
            configuration=cleaned["configuration"],
            is_builtin=False,
            owner_id=current_user.id,
            version=1,
        )
        db.session.add(template)
        db.session.add(AuditLog(
            actor_id=current_user.id,
            action="CREATE_TEMPLATE",
            target_type="SIMULATION_TEMPLATE",
            target_id=template.template_id,
            details=f"Created custom template {template.name}",
        ))
        db.session.commit()
        return jsonify({"template": _serialize_template(template)}), 201

    @api_bp.put("/templates/<template_id>")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def update_template(template_id):
        template = db.session.scalar(
            select(SimulationTemplate).where(SimulationTemplate.template_id == template_id)
        )
        if template is None or not _can_access_template(template):
            return jsonify({"error": "Template not found or not authorized."}), 404
        if template.is_builtin:
            return jsonify({"error": "Built-in templates cannot be modified directly. Clone or create a custom template."}), 403

        payload = request.get_json(silent=True)
        try:
            cleaned = _validate_template_payload(payload, partial=True)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        for field, value in cleaned.items():
            setattr(template, field, value)
        template.version += 1
        template.updated_at = utcnow()
        db.session.add(AuditLog(
            actor_id=current_user.id,
            action="UPDATE_TEMPLATE",
            target_type="SIMULATION_TEMPLATE",
            target_id=template.template_id,
            details=f"Updated template {template.name} (v{template.version})",
        ))
        db.session.commit()
        return jsonify({"template": _serialize_template(template)}), 200

    @api_bp.delete("/templates/<template_id>")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def delete_template(template_id):
        template = db.session.scalar(
            select(SimulationTemplate).where(SimulationTemplate.template_id == template_id)
        )
        if template is None or not _can_access_template(template):
            return jsonify({"error": "Template not found or not authorized."}), 404
        if template.is_builtin:
            return jsonify({"error": "Built-in templates are protected and cannot be deleted."}), 403

        db.session.add(AuditLog(
            actor_id=current_user.id,
            action="DELETE_TEMPLATE",
            target_type="SIMULATION_TEMPLATE",
            target_id=template.template_id,
            details=f"Deleted custom template {template.name}",
        ))
        db.session.delete(template)
        db.session.commit()
        return jsonify({"deleted": True, "template_id": template_id}), 200

    @api_bp.post("/templates/<template_id>/load")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def load_template(template_id):
        seed_builtin_templates()
        template = db.session.scalar(
            select(SimulationTemplate).where(SimulationTemplate.template_id == template_id)
        )
        if template is None or not _can_access_template(template):
            return jsonify({"error": "Template not found or not authorized."}), 404
        try:
            readiness = _load_topology_ref(template.topology_ref)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400
        return jsonify({
            "loaded": True,
            "template": _serialize_template(template),
            "readiness": readiness,
        }), 200

    @api_bp.post("/templates/<template_id>/run")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def run_template(template_id):
        from .api import _network_engine, simulate_failure
        from .network.packet_simulation import LinkScheduler, iter_packet_events, validate_packet_endpoints

        seed_builtin_templates()
        template = db.session.scalar(
            select(SimulationTemplate).where(SimulationTemplate.template_id == template_id)
        )
        if template is None or not _can_access_template(template):
            return jsonify({"error": "Template not found or not authorized."}), 404

        try:
            _load_topology_ref(template.topology_ref)
        except ValueError as err:
            return jsonify({"error": str(err)}), 400

        cfg = template.configuration or {}
        source_id = cfg.get("source_device_id")
        dest_id = cfg.get("destination_device_id")
        packet_count = int(cfg.get("packet_count", 1))
        packet_size = int(cfg.get("packet_size", 64))
        ttl = int(cfg.get("ttl", 64))

        try:
            _, _, source_ip, dest_ip = validate_packet_endpoints(source_id, dest_id)
        except (LookupError, ValueError) as err:
            return jsonify({"error": str(err)}), 400

        failure_events = []
        recovery_result = None
        verification_result = None

        if template.simulation_type in {"ROUTER_FAILURE_RECOVERY", "LINK_FAILURE_RECOVERY"}:
            target = cfg.get("failure_target")
            if template.simulation_type == "ROUTER_FAILURE_RECOVERY":
                device = db.session.scalar(
                    select(NetworkDevice).where(NetworkDevice.device_id == target)
                )
                if device is None:
                    return jsonify({"error": f"Failure target router '{target}' not found in topology."}), 400
                device.status = "FAILURE_CONFIRMED"
                for link in db.session.scalars(
                    select(NetworkLink).where(
                        (NetworkLink.source_id == device.device_id)
                        | (NetworkLink.target_id == device.device_id)
                    )
                ).all():
                    link.status = "FAILURE_CONFIRMED"
                    link.administrative_state = "SHUTDOWN"
                incident = Incident(
                    affected_component_type="DEVICE",
                    affected_component_id=device.device_id,
                    category="ROUTER_FAILURE",
                    severity="CRITICAL",
                    status="RECOVERING",
                )
                db.session.add(incident)
                db.session.commit()
                failure_events.append({"type": "ROUTER_FAILURE", "target": device.device_id})
            else:
                src_t, _, dst_t = str(target or "").partition("-")
                link = db.session.scalar(
                    select(NetworkLink).where(
                        ((NetworkLink.source_id == src_t) & (NetworkLink.target_id == dst_t))
                        | ((NetworkLink.source_id == dst_t) & (NetworkLink.target_id == src_t))
                    )
                )
                if link is None:
                    return jsonify({"error": f"Failure target link '{target}' not found in topology."}), 400
                link.status = "FAILURE_CONFIRMED"
                link.administrative_state = "SHUTDOWN"
                incident = Incident(
                    affected_component_type="LINK",
                    affected_component_id=f"{link.source_id}-{link.target_id}",
                    category="LINK_FAILURE",
                    severity="HIGH",
                    status="RECOVERING",
                )
                db.session.add(incident)
                db.session.commit()
                failure_events.append({"type": "LINK_FAILURE", "target": f"{link.source_id}-{link.target_id}"})

        engine = _network_engine()
        engine.refresh()
        simulation_id = secrets.token_hex(18)
        run = PacketSimulationRun(
            simulation_id=simulation_id,
            owner_id=current_user.id,
            status="RUNNING",
            request_data={**cfg, "template_id": template.template_id},
            started_at=utcnow(),
        )
        db.session.add(run)
        db.session.flush()

        scheduler = LinkScheduler()
        packets_out = []
        delivered = 0
        dropped = 0
        seq = 0
        for index in range(packet_count):
            packet_id = secrets.token_hex(18)
            pkt = PacketSimulation(
                simulation_id=simulation_id,
                packet_id=packet_id,
                source_device_id=source_id,
                destination_device_id=dest_id,
                source_ip=source_ip,
                destination_ip=dest_ip,
                protocol=cfg.get("protocol", "ICMP"),
                packet_size=packet_size,
                initial_ttl=ttl,
                remaining_ttl=ttl,
                random_seed=42 + index,
                status="QUEUED",
                forwarding_path=[],
                latency_ms=0.0,
                started_at=utcnow(),
            )
            db.session.add(pkt)
            db.session.flush()

            gen = iter_packet_events(
                engine=engine,
                simulation_id=simulation_id,
                packet_id=packet_id,
                source_device_id=source_id,
                destination_device_id=dest_id,
                packet_size=packet_size,
                ttl=ttl,
                random_seed=42 + index,
                scheduler=scheduler,
            )
            outcome = None
            while True:
                try:
                    ev = next(gen)
                    seq += 1
                    db.session.add(PacketSimulationEvent(
                        packet_id=pkt.id,
                        sequence=seq,
                        event_type=ev["event_type"],
                        device_id=ev.get("device_id"),
                        link_id=ev.get("link_id"),
                        status=ev["status"],
                        message=ev["message"],
                        details=ev.get("details") or {},
                        occurred_at=utcnow(),
                    ))
                except StopIteration as stop:
                    outcome = stop.value
                    break

            pkt.status = outcome["lifecycle_status"]
            pkt.forwarding_path = outcome["forwarding_path"]
            pkt.remaining_ttl = outcome["remaining_ttl"]
            pkt.latency_ms = outcome["latency_ms"]
            pkt.drop_reason = outcome.get("drop_reason")
            pkt.completed_at = utcnow()
            if pkt.status == "DELIVERED":
                delivered += 1
            else:
                dropped += 1
            packets_out.append(pkt)

        run.event_sequence = seq
        run.status = "COMPLETED" if delivered > 0 else "FAILED"
        run.completed_at = utcnow()

        if template.simulation_type in {"ROUTER_FAILURE_RECOVERY", "LINK_FAILURE_RECOVERY"}:
            recovery_result = "RECOVERED" if delivered > 0 else "RECOVERY_FAILED"
            verification_result = "ICMP_VERIFIED" if delivered > 0 else "VERIFICATION_FAILED"

        template_run = TemplateRun(
            template_id=template.id,
            simulation_id=simulation_id,
            owner_id=current_user.id,
            status=run.status,
            packets_generated=packet_count,
            packets_delivered=delivered,
            packets_dropped=dropped,
            failure_events=failure_events,
            recovery_result=recovery_result,
            verification_result=verification_result,
            started_at=run.started_at,
            completed_at=run.completed_at,
        )
        db.session.add(template_run)
        db.session.commit()

        return jsonify({
            "run": run.to_dict(),
            "template_run": template_run.to_dict(),
            "packets": [p.to_dict() for p in packets_out],
        }), 201

    @api_bp.get("/templates/<template_id>/runs")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def list_template_runs(template_id):
        template = db.session.scalar(
            select(SimulationTemplate).where(SimulationTemplate.template_id == template_id)
        )
        if template is None or not _can_access_template(template):
            return jsonify({"error": "Template not found or not authorized."}), 404
        runs = db.session.scalars(
            select(TemplateRun)
            .where(TemplateRun.template_id == template.id)
            .order_by(TemplateRun.started_at.desc())
            .limit(50)
        ).all()
        return jsonify({"runs": [r.to_dict() for r in runs]}), 200

    @api_bp.get("/template-runs/<int:run_id>")
    @roles_required("ADMINISTRATOR", "SECURITY_ANALYST")
    def get_template_run(run_id):
        run = db.session.get(TemplateRun, run_id)
        if run is None or (not _is_admin() and run.owner_id != current_user.id):
            return jsonify({"error": "Template run not found or not authorized."}), 404
        return jsonify({"run": run.to_dict()}), 200
