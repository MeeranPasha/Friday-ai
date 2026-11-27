from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError


password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
)


def validate_password(password):
    if not isinstance(password, str):
        return "Password must be a string."
    if len(password) < 12:
        return "Password must be at least 12 characters."
    if len(password) > 128:
        return "Password must be at most 128 characters."
    return None


def validate_username(username):
    if not isinstance(username, str):
        return "Username must be a string."
    username = username.strip()
    if not 3 <= len(username) <= 80:
        return "Username must contain 3 to 80 characters."
    if not all(character.isalnum() or character in "._-" for character in username):
        return "Username may contain letters, numbers, periods, underscores, and hyphens."
    return None


def validate_email(email):
    if not isinstance(email, str):
        return "Email must be a string."
    email = email.strip()
    if len(email) > 255 or "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        return "A valid email address is required."
    return None


def hash_password(password):
    return password_hasher.hash(password)


def verify_password(password_hash, password):
    try:
        return password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False
