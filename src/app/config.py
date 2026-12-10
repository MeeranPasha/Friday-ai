import os
from datetime import timedelta


class AppConfig:
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "FRIDAY_DATABASE_URL",
        "sqlite:///../instance/friday.db",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SECRET_KEY = os.getenv("FRIDAY_SECRET_KEY")
    PERMANENT_SESSION_LIFETIME = timedelta(
        minutes=int(os.getenv("FRIDAY_SESSION_MINUTES", "480"))
    )
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.getenv("FRIDAY_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = os.getenv("FRIDAY_COOKIE_SECURE", "false").lower() == "true"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = os.getenv("FRIDAY_COOKIE_SAMESITE", "Lax")
    REMEMBER_COOKIE_SECURE = os.getenv("FRIDAY_COOKIE_SECURE", "false").lower() == "true"
    REMEMBER_COOKIE_DURATION = timedelta(days=14)
    MONITOR_INTERVAL_SECONDS = int(os.getenv("FRIDAY_MONITOR_INTERVAL_SECONDS", "1"))
    FAILURE_THRESHOLD = int(os.getenv("FRIDAY_FAILURE_THRESHOLD", "3"))
    RECOVERY_SUCCESS_THRESHOLD = int(os.getenv("FRIDAY_RECOVERY_SUCCESS_THRESHOLD", "3"))
    MONITORING_AUTOSTART = os.getenv("FRIDAY_MONITORING_AUTOSTART", "true").lower() == "true"
    MAX_CONTENT_LENGTH = 100 * 1024 * 1024
