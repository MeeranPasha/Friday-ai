import pytest
from sqlalchemy import select

from src.app import create_app
from src.app.extensions import db
from src.app.models import Role, User, NetworkDevice, NetworkLink


@pytest.fixture
def app(tmp_path):
    database_path = tmp_path / "friday_test.db"
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-only-secret-key-not-for-production",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path.as_posix()}",
            "SESSION_COOKIE_SECURE": False,
        }
    )
    app.instance_path = str(tmp_path)
    with app.app_context():
        admin = User(
            username="admin",
            email="admin@example.com",
            role=db.session.scalar(select(Role).where(Role.name == "ADMINISTRATOR")),
        )
        admin.set_password("AdminPassword123!")

        analyst = User(
            username="analyst",
            email="analyst@example.com",
            role=db.session.scalar(select(Role).where(Role.name == "SECURITY_ANALYST")),
        )
        analyst.set_password("AnalystPassword123!")
        db.session.add_all([admin, analyst])
        for device_id, name, device_type in (
            ("h1", "Host 1", "HOST"), ("s1", "Switch 1", "SWITCH"),
            ("s2", "Switch 2", "SWITCH"), ("s3", "Switch 3", "SWITCH"),
            ("s4", "Switch 4", "SWITCH"), ("h2", "Host 2", "HOST"),
        ):
            db.session.add(NetworkDevice(
                device_id=device_id,
                name=name,
                device_type=device_type,
                status="HEALTHY",
            ))
        db.session.flush()
        for source, target in (
            ("h1","s1"), ("s1","s2"), ("s2","s4"), ("s1","s3"), ("s3","s4"), ("s4","h2"),
        ):
            db.session.add(NetworkLink(source_id=source, target_id=target, weight=1, status="HEALTHY"))
        db.session.commit()
        app.extensions["friday_network_engine"].refresh()
        route = app.extensions["friday_network_engine"].shortest_path("h1", "h2")
        app.extensions["friday_active_route"] = route["path"] if route["available"] else None

    yield app

    with app.app_context():
        app.extensions["friday_simulation_manager"].shutdown()
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()
