"""Sign-in with a password, then a signed token that expires after 8 hours.
A real company would use single sign-on (OIDC) here instead."""
import hashlib
import hmac
import os
import secrets
import threading
import time

from fastapi import Depends, Header, HTTPException

from .store import Employee, Session

SECRET = os.getenv("SECRET_KEY", secrets.token_hex(32)).encode()
MAX_TRIES = 5
LOCK_SECONDS = 5 * 60

attempts: dict = {}  # username -> (tries, time of the last one)
_lock = threading.Lock()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


_DUMMY = hash_password(secrets.token_hex(8))  # so unknown names take as long as real ones


def sign_in(username: str, password: str) -> Employee:
    name = username.strip().lower()
    with _lock:
        tries, last = attempts.get(name, (0, 0))
        if time.time() - last > LOCK_SECONDS:
            tries = 0
        if tries >= MAX_TRIES:
            raise HTTPException(429, "Too many wrong tries. Wait 5 minutes.")
        attempts[name] = (tries + 1, time.time())  # counted before checking
    with Session() as s:
        user = s.query(Employee).filter_by(username=name).first()
    stored = user.password_hash if user else _DUMMY
    salt = bytes.fromhex(stored.split("$")[0])
    if not hmac.compare_digest(hash_password(password, salt), stored) or not user:
        raise HTTPException(401, "Wrong username or password")
    attempts.pop(name, None)
    return user


def _sign(body: str) -> str:
    return hmac.new(SECRET, body.encode(), hashlib.sha256).hexdigest()


def make_token(user_id: int) -> str:
    body = f"{user_id}.{int(time.time()) + 8 * 3600}"
    return f"{body}.{_sign(body)}"


def current_user(authorization: str = Header("")) -> Employee:
    try:
        uid, exp, sig = authorization.removeprefix("Bearer ").split(".")
        ok = hmac.compare_digest(sig, _sign(f"{uid}.{exp}")) and int(exp) > time.time()
    except (ValueError, TypeError):
        ok = False
    if ok:
        with Session() as s:
            user = s.get(Employee, int(uid))
        if user:
            return user
    raise HTTPException(401, "Please sign in again")


def require(*roles):
    def check(user: Employee = Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(403, "Your role cannot do this")
        return user
    return check
