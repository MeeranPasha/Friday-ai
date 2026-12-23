import os
import secrets
import atexit

from sqlalchemy import select
from sqlalchemy import text

from flask import Flask
from flask import jsonify

from .auth import auth_bp
from .api import api_bp
from .cli import register_cli
from .config import AppConfig
from .extensions import db, login_manager, socketio
from .errors import register_error_handlers
from .models import (
    PacketSimulation,
    PacketSimulationEvent,
    PacketSimulationRun,
    Role,
    User,
    utcnow,
)
from .network import NetworkEngine
from .network.monitoring import MonitoringService
from .network.adapters import RealNetworkAdapter, SimulationAdapter
from .network.simulation_manager import PacketSimulationManager
from . import realtime


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(AppConfig)

    if test_config:
        app.config.update(test_config)
    else:
        database_url = os.getenv("FRIDAY_DATABASE_URL")
        if database_url:
            app.config["SQLALCHEMY_DATABASE_URI"] = database_url

    database_uri = str(app.config.get("SQLALCHEMY_DATABASE_URI") or "")
    if database_uri.startswith("sqlite:") and ":memory:" not in database_uri:
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
            **(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {}),
            "connect_args": {
                "timeout": 30,
                "check_same_thread": False,
            },
        }

    if not app.config.get("SECRET_KEY"):
        secret_path = os.path.join(app.instance_path, "friday.secret")
        os.makedirs(app.instance_path, exist_ok=True)
        try:
            with open(secret_path, "r", encoding="ascii") as secret_file:
                persisted_secret = secret_file.read().strip()
        except FileNotFoundError:
            persisted_secret = ""
        if not persisted_secret:
            persisted_secret = secrets.token_hex(32)
            with open(secret_path, "w", encoding="ascii") as secret_file:
                secret_file.write(persisted_secret)
        app.config["SECRET_KEY"] = os.getenv("FRIDAY_SECRET_KEY") or persisted_secret
        app.config["DEVELOPMENT_SECRET_KEY"] = not bool(os.getenv("FRIDAY_SECRET_KEY"))

    db.init_app(app)
    login_manager.init_app(app)
    socketio.init_app(app, cors_allowed_origins=[], async_mode="threading")
    login_manager.login_view = "auth.login"
    login_manager.session_protection = "strong"

    @login_manager.unauthorized_handler
    def unauthorized():
        return jsonify({"error": "Authentication required"}), 401

    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(api_bp, url_prefix="/api")
    register_error_handlers(app)
    register_cli(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    with app.app_context():
        db.create_all()
        if db.engine.dialect.name == "sqlite":
            db.session.execute(text("PRAGMA busy_timeout = 30000"))
            db.session.execute(text("PRAGMA journal_mode = WAL"))
            columns = {row[1] for row in db.session.execute(text("PRAGMA table_info(network_devices)")).all()}
            device_alters = {
                "position_x": "ALTER TABLE network_devices ADD COLUMN position_x FLOAT NOT NULL DEFAULT 0",
                "position_y": "ALTER TABLE network_devices ADD COLUMN position_y FLOAT NOT NULL DEFAULT 0",
                "properties": "ALTER TABLE network_devices ADD COLUMN properties JSON NOT NULL DEFAULT '{}'",
            }
            for column, statement in device_alters.items():
                if column not in columns:
                    db.session.execute(text(statement))
            link_columns = {row[1] for row in db.session.execute(text("PRAGMA table_info(network_links)")).all()}
            link_alters = {
                "connection_type": "ALTER TABLE network_links ADD COLUMN connection_type VARCHAR(32) NOT NULL DEFAULT 'ETHERNET'",
                "source_interface": "ALTER TABLE network_links ADD COLUMN source_interface VARCHAR(80)",
                "target_interface": "ALTER TABLE network_links ADD COLUMN target_interface VARCHAR(80)",
                "bandwidth": "ALTER TABLE network_links ADD COLUMN bandwidth VARCHAR(32)",
                "queue_capacity": "ALTER TABLE network_links ADD COLUMN queue_capacity INTEGER NOT NULL DEFAULT 50",
                "latency_ms": "ALTER TABLE network_links ADD COLUMN latency_ms FLOAT",
                "packet_loss": "ALTER TABLE network_links ADD COLUMN packet_loss FLOAT",
                "administrative_state": "ALTER TABLE network_links ADD COLUMN administrative_state VARCHAR(32) NOT NULL DEFAULT 'UP'",
            }
            for column, statement in link_alters.items():
                if column not in link_columns:
                    db.session.execute(text(statement))
            db.session.commit()
        for role_name in ("ADMINISTRATOR", "SECURITY_ANALYST"):
            if db.session.scalar(select(Role).where(Role.name == role_name)) is None:
                db.session.add(Role(name=role_name))
        db.session.commit()

        from .templates_service import seed_builtin_templates
        seed_builtin_templates()

        interrupted_runs = db.session.scalars(
            select(PacketSimulationRun).where(
                PacketSimulationRun.status.in_(("QUEUED", "RUNNING", "PAUSED"))
            )
        ).all()
        for run in interrupted_runs:
            run.status = "FAILED"
            run.error = "Worker state was interrupted by server restart; execution was not resumed."
            run.completed_at = utcnow()
            packets = db.session.scalars(
                select(PacketSimulation).where(
                    PacketSimulation.simulation_id == run.simulation_id,
                    PacketSimulation.status.not_in(("DELIVERED", "FAILED", "DROPPED", "CANCELLED")),
                )
            ).all()
            for packet in packets:
                packet.status = "FAILED"
                packet.drop_reason = "SERVER_RESTARTED"
                packet.completed_at = utcnow()
                run.event_sequence += 1
                db.session.add(PacketSimulationEvent(
                    packet_id=packet.id,
                    sequence=run.event_sequence,
                    event_type="PACKET_FAILED",
                    device_id=None,
                    link_id=None,
                    status="FAILED",
                    message="Packet execution stopped because the server restarted.",
                    details={"drop_reason": "SERVER_RESTARTED"},
                    occurred_at=utcnow(),
                ))
        if interrupted_runs:
            db.session.commit()

        app.extensions["friday_network_engine"] = NetworkEngine()
        app.extensions["friday_active_route"] = None
        app.extensions["friday_simulation_manager"] = PacketSimulationManager()

    app.extensions["friday_monitoring"] = MonitoringService(
        app,
        interval_seconds=int(app.config.get("MONITOR_INTERVAL_SECONDS", 1)),
        failure_threshold=int(app.config.get("FAILURE_THRESHOLD", 3)),
    )
    app.extensions["friday_network_mode"] = "SIMULATION"
    app.extensions["friday_adapters"] = {
        "SIMULATION": SimulationAdapter(),
        "REAL_NETWORK": RealNetworkAdapter(configured=False),
    }

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; "
            "img-src 'self' data:"
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    monitoring = app.extensions["friday_monitoring"]
    atexit.register(monitoring.stop)
    atexit.register(app.extensions["friday_simulation_manager"].shutdown)
    if app.config.get("MONITORING_AUTOSTART", True) and not app.testing:
        monitoring.start()

    return app
