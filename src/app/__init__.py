import os
import secrets
import atexit

from sqlalchemy import select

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
        app.config["SECRET_KEY"] = os.getenv("FRIDAY_SECRET_KEY") or secrets.token_hex(32)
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
        for role_name in ("ADMINISTRATOR", "SECURITY_ANALYST"):
            if db.session.scalar(select(Role).where(Role.name == role_name)) is None:
                db.session.add(Role(name=role_name))
        db.session.commit()

        if db.session.scalar(select(NetworkDevice).limit(1)) is None:
            for device_id, device_name, device_type in (
                ("h1", "Host 1", "HOST"),
                ("s1", "Switch 1", "SWITCH"),
                ("s2", "Switch 2", "SWITCH"),
                ("s3", "Switch 3", "SWITCH"),
                ("s4", "Switch 4", "SWITCH"),
                ("h2", "Host 2", "HOST"),
            ):
                db.session.add(
                    NetworkDevice(
                        device_id=device_id,
                        name=device_name,
                        device_type=device_type,
                        status="HEALTHY",
                    )
                )
            db.session.flush()
            for source, target in (
                ("h1", "s1"),
                ("s1", "s2"),
                ("s2", "s4"),
                ("s1", "s3"),
                ("s3", "s4"),
                ("s4", "h2"),
            ):
                db.session.add(
                    NetworkLink(source_id=source, target_id=target, weight=1, status="HEALTHY")
                )
            db.session.commit()

    app.extensions["friday_monitoring"] = MonitoringService(
        app,
        interval_seconds=int(app.config.get("MONITOR_INTERVAL_SECONDS", 1)),
        failure_threshold=int(app.config.get("FAILURE_THRESHOLD", 3)),
    )
    app.extensions["friday_active_route"] = ["h1", "s1", "s2", "s4", "h2"]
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

    atexit.register(app.extensions["friday_monitoring"].stop)

    return app
