"""Autenticació amb múltiples claus API i permisos (read < print < admin)."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass

from fastapi import Header, HTTPException, Query, Request

from .config import Settings
from .db import DB

PERMS = ("read", "print", "admin")


@dataclass(frozen=True)
class Principal:
    name: str
    perms: frozenset[str]
    key_id: str | None = None

    def can(self, perm: str) -> bool:
        return "admin" in self.perms or perm in self.perms


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Auth:
    def __init__(self, s: Settings, db: DB) -> None:
        self.s = s
        self.db = db

    def identify(self, supplied: str | None) -> Principal | None:
        if not self.s.api_key:  # mode obert (només amb PRINTER_MODE=dummy)
            return Principal("anonymous", frozenset(PERMS))
        if not supplied:
            return None
        if hmac.compare_digest(supplied.encode(), self.s.api_key.encode()):
            return Principal("env", frozenset(PERMS))
        row = self.db.key_by_hash(hash_key(supplied))
        if row:
            self.db.key_touch(row["id"])
            return Principal(row["name"], frozenset(row["perms"].split(",")), row["id"])
        return None

    def create_key(self, name: str, perms: list[str]) -> tuple[str, str]:
        raw = "tp_" + secrets.token_urlsafe(30)
        kid = uuid.uuid4().hex[:8]
        self.db.key_add(kid, name, hash_key(raw), perms)
        return kid, raw

    def need(self, perm: str | None):
        """Dependència FastAPI que exigeix un permís i retorna el Principal."""

        def dep(request: Request, x_api_key: str | None = Header(None),
                authorization: str | None = Header(None), key: str | None = Query(None)) -> Principal:
            supplied = x_api_key or key
            if not supplied and authorization and authorization.lower().startswith("bearer "):
                supplied = authorization[7:]
            who = self.identify(supplied)
            if who is None:
                raise HTTPException(401, "API key invàlida o absent")
            if perm and not who.can(perm):
                raise HTTPException(403, f"Aquesta clau no té el permís «{perm}»")
            request.state.principal = who
            return who

        return dep
