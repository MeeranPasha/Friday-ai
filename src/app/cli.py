import getpass

from sqlalchemy import or_, select

from .extensions import db
from .models import Role, User
from .security import validate_email, validate_password, validate_username


def register_cli(app):
    @app.cli.command("init-roles")
    def init_roles():
        """Create the fixed application roles."""
        for name in ("ADMINISTRATOR", "SECURITY_ANALYST"):
            if db.session.scalar(select(Role).where(Role.name == name)) is None:
                db.session.add(Role(name=name))
        db.session.commit()
        print("Roles initialized.")

    @app.cli.command("create-admin")
    def create_admin():
        """Interactively create the initial administrator."""
        username = input("Username: ").strip()
        email = input("Email: ").strip()
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm password: ")

        for error in (
            validate_username(username),
            validate_email(email),
            validate_password(password),
        ):
            if error:
                raise SystemExit(error)

        if password != confirm:
            raise SystemExit("Passwords do not match.")
        if db.session.scalar(
            select(User).where(or_(User.username == username, User.email == email))
        ):
            raise SystemExit("Username or email already exists.")

        role = db.session.scalar(select(Role).where(Role.name == "ADMINISTRATOR"))
        if role is None:
            db.session.add(Role(name="ADMINISTRATOR"))
            db.session.flush()
            role = db.session.scalar(select(Role).where(Role.name == "ADMINISTRATOR"))

        user = User(username=username, email=email, role=role)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        print("Administrator created.")
