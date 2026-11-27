import pytest
from sqlalchemy import select

from src.app import create_app
from src.app.extensions import db
from src.app.models import Role, User


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-only-secret-key-not-for-production",
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "SESSION_COOKIE_SECURE": False,
        }
    )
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
        db.session.commit()

    yield app

    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()
