from flask_login import current_user

from .extensions import socketio


@socketio.on("connect")
def handle_connect():
    if not current_user.is_authenticated or not current_user.is_active:
        return False
    return True
