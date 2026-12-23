import base64
import hashlib
import hmac
import os
import time
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
TOKEN_TTL_S = 8 * 3600


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


# Checked when the email is unknown, so both failures take the same time.
_DUMMY = hash_password("not-a-real-password")


def verify_password(password: str, stored: str | None) -> bool:
    salt, digest = ((stored or _DUMMY).split("$"))
    actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), **_SCRYPT)
    return hmac.compare_digest(actual, base64.b64decode(digest)) and stored is not None


@dataclass(frozen=True)
class User:
    id: str
    tenant_id: str
    tenant_name: str
    name: str
    role: str


def _secret() -> str:
    if len(settings.jwt_secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters")
    return settings.jwt_secret


def issue_token(row: dict) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(row["id"]), "tid": str(row["tenant_id"]), "tname": row["tenant_name"],
                       "name": row["full_name"], "role": row["role"], "iat": now, "exp": now + TOKEN_TTL_S},
                      _secret(), algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))) -> User:
    if creds is None:
        raise HTTPException(401, "Sign in first")
    try:
        c = jwt.decode(creds.credentials, _secret(), algorithms=["HS256"],
                       options={"require": ["exp", "sub", "tid", "role"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Your session is invalid or has expired") from None
    return User(c["sub"], c["tid"], c["tname"], c["name"], c["role"])


def require(*roles: str):
    def check(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, f"This needs one of these roles: {', '.join(roles)}")
        return user
    return check
