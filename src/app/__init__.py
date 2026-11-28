import os
import secrets
import atexit

from sqlalchemy import select, or_
from sqlalchemy import text

from flask import Flask
from flask import jsonify

from .auth import auth_bp
from .api import api_bp
from .cli import register_cli
from .config import AppConfig
from .extensions import db, login_manager, socketio
from .errors import register_error_handlers
from .models import Role, User, NetworkDevice, NetworkLink
from .network import NetworkEngine
from .network.monitoring import MonitoringService
from .network.adapters import RealNetworkAdapter, SimulationAdapter


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(AppConfig)

    if test_config:
        app.config.update(test_config)
    else:
        database_url = os.getenv("FRIDAY_DATABASE_URL")
        if database_url:
            app.config["SQLALCHEMY_DATABASE_URI"] = database_url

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
    from . import realtime
    register_error_handlers(app)
    register_cli(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    with app.app_context():
        db.create_all()
        if db.engine.dialect.name == "sqlite":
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
                "latency_ms": "ALTER TABLE network_links ADD COLUMN latency_ms FLOAT",
                "packet_loss": "ALTER TABLE network_links ADD COLUMN packet_loss FLOAT",
                "administrative_state": "ALTER TABLE network_links ADD COLUMN administrative_state VARCHAR(32) NOT NULL DEFAULT 'UP'",
            }
            for column, statement in link_alters.items():
                if column not in link_columns:
                    db.session.execute(text(statement))
            db.session.commit()
        from sqlalchemy import delete, or_
        default_ids = ("h1", "h2", "s1", "s2", "s3", "s4")
        db.session.execute(
            delete(NetworkLink).where(
                or_(
                    NetworkLink.source_id.in_(default_ids),
                    NetworkLink.target_id.in_(default_ids),
                )
            )
        )
        db.session.execute(
            delete(NetworkDevice).where(NetworkDevice.device_id.in_(default_ids))
        )
        db.session.commit()
        for role_name in ("ADMINISTRATOR", "SECURITY_ANALYST"):
            if db.session.scalar(select(Role).where(Role.name == role_name)) is None:
                db.session.add(Role(name=role_name))
        db.session.commit()

        app.extensions["friday_network_engine"] = NetworkEngine()
        app.extensions["friday_active_route"] = None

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
    if app.config.get("MONITORING_AUTOSTART", True) and not app.testing:
        monitoring.start()

    return app
