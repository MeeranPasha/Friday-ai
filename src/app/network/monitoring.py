import threading
import time

from ..extensions import db
from ..models import MonitoringObservation, NetworkDevice, NetworkLink
from sqlalchemy import select


FAILED_STATES = {
    "OFFLINE",
    "FAILED",
    "FAILURE_CONFIRMED",
    "RECOVERY_FAILED",
    "UNRESOLVED",
}


class MonitoringService:
    def __init__(self, app, interval_seconds=1, failure_threshold=3):
        self.app = app
        self.interval_seconds = max(1, int(interval_seconds))
        self.failure_threshold = max(1, int(failure_threshold))
        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self._consecutive_failures = {}
        self.last_check_at = None
        self.last_error = None

    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        with self._lock:
            if self.is_running():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="friday-monitoring",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self):
        with self._lock:
            self._stop_event.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout=3)
        self._thread = None
        return True

    def status(self):
        return {
            "running": self.is_running(),
            "interval_seconds": self.interval_seconds,
            "failure_threshold": self.failure_threshold,
            "last_check_at": self.last_check_at,
            "last_error": self.last_error,
        }

    def check_once(self):
        with self.app.app_context():
            observations = []

            devices = db.session.scalars(select(NetworkDevice)).all()
            for device in devices:
                status = "FAILED" if device.status in FAILED_STATES else "HEALTHY"
                key = ("DEVICE", device.device_id)
                status = self._confirm_status(key, status)
                observation = MonitoringObservation(
                    component_type="DEVICE",
                    component_id=device.device_id,
                    status=status,
                )
                db.session.add(observation)
                observations.append(observation)

            links = db.session.scalars(select(NetworkLink)).all()
            for link in links:
                status = "FAILED" if link.status in FAILED_STATES else "HEALTHY"
                key = ("LINK", f"{link.source_id}-{link.target_id}")
                status = self._confirm_status(key, status)
                observation = MonitoringObservation(
                    component_type="LINK",
                    component_id=f"{link.source_id}-{link.target_id}",
                    status=status,
                )
                db.session.add(observation)
                observations.append(observation)

            db.session.commit()
            self.last_check_at = observations[-1].observed_at.isoformat() if observations else None
            return [observation.to_dict() for observation in observations]

    def _confirm_status(self, key, observed_status):
        if observed_status == "FAILED":
            self._consecutive_failures[key] = self._consecutive_failures.get(key, 0) + 1
        else:
            self._consecutive_failures[key] = 0

        if observed_status == "FAILED" and self._consecutive_failures[key] < self.failure_threshold:
            return "FAILURE_SUSPECTED"
        return observed_status

    def _run(self):
        while not self._stop_event.is_set():
            try:
                self.check_once()
                self.last_error = None
            except Exception as error:
                self.last_error = str(error)
            self._stop_event.wait(self.interval_seconds)
