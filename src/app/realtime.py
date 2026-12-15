import threading

from flask import request
from flask_login import current_user
from flask_socketio import join_room, leave_room
from sqlalchemy import select

from .extensions import db, socketio
from .models import PacketSimulationRun


_CONNECTED_USER_IDS = {}
_CONNECTED_USERS_LOCK = threading.RLock()


@socketio.on("connect")
def handle_connect():
    if not current_user.is_authenticated or not current_user.is_active:
        return False
    with _CONNECTED_USERS_LOCK:
        _CONNECTED_USER_IDS[request.sid] = current_user.id
    join_room("authenticated")
    if current_user.role:
        join_room(f"role:{current_user.role.name}")
    return True


@socketio.on("disconnect")
def handle_disconnect(reason=None):
    with _CONNECTED_USERS_LOCK:
        _CONNECTED_USER_IDS.pop(request.sid, None)


def revoke_simulation_room_access(user_id):
    with _CONNECTED_USERS_LOCK:
        user_sids = [
            sid for sid, connected_user_id in _CONNECTED_USER_IDS.items()
            if connected_user_id == user_id
        ]
        for sid in user_sids:
            rooms = socketio.server.rooms(sid, namespace="/")
            for room in rooms:
                if room.startswith("simulation:"):
                    socketio.server.leave_room(sid, room, namespace="/")
            try:
                socketio.server.disconnect(sid, namespace="/")
            except Exception:
                pass


@socketio.on("simulation:subscribe")
def subscribe_simulation(payload):
    if not current_user.is_authenticated or not current_user.is_active:
        return {"ok": False, "error": "Authentication required."}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "A simulation ID is required."}
    simulation_id = str(payload.get("simulation_id", "")).strip()
    if not simulation_id or len(simulation_id) > 36:
        return {"ok": False, "error": "A valid simulation ID is required."}

    run = db.session.scalar(
        select(PacketSimulationRun).where(
            PacketSimulationRun.simulation_id == simulation_id
        )
    )
    is_admin = current_user.role and current_user.role.name == "ADMINISTRATOR"
    if run is None or (run.owner_id != current_user.id and not is_admin):
        return {"ok": False, "error": "Simulation not found or not authorized."}
    join_room(f"simulation:{simulation_id}", sid=request.sid)
    return {"ok": True, "event_sequence": run.event_sequence}


@socketio.on("simulation:unsubscribe")
def unsubscribe_simulation(payload):
    if not current_user.is_authenticated:
        return {"ok": False, "error": "Authentication required."}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "A simulation ID is required."}
    simulation_id = str(payload.get("simulation_id", "")).strip()
    if not simulation_id or len(simulation_id) > 36:
        return {"ok": False, "error": "A valid simulation ID is required."}
    leave_room(f"simulation:{simulation_id}", sid=request.sid)
    return {"ok": True}
