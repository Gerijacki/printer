"""Autenticació amb múltiples claus API i permisos (read < print < admin)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import Header, HTTPException, Request

from .config import Settings
from .db import DB

PERMS = ("read", "print", "admin")
TICKET_TTL = 60
MAX_TICKETS = 1000
log = logging.getLogger("printer.auth")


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
        self._tickets: dict[str, tuple[Principal, float]] = {}
        self._fails: dict[str, deque] = defaultdict(deque)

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

    def _check_fail_limit(self, ip: str, *, record: bool) -> None:
        """Limita els intents d'autenticació fallits per IP (anti força bruta)."""
        now = time.monotonic()
        q = self._fails[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if not q:
            self._fails.pop(ip, None)
            q = self._fails[ip]
        if len(q) >= self.s.auth_fail_limit:
            raise HTTPException(429, "Massa intents fallits, espera un moment")
        if record:
            q.append(now)

    def _purge_tickets(self) -> None:
        now = time.monotonic()
        for t in [t for t, (_, exp) in self._tickets.items() if exp <= now]:
            del self._tickets[t]

    def issue_ticket(self, who: Principal) -> str:
        """Tiquet d'un sol ús (60 s) per autenticar l'SSE sense posar la clau a l'URL."""
        self._purge_tickets()
        if len(self._tickets) >= MAX_TICKETS:
            raise HTTPException(429, "Massa tiquets pendents")
        t = secrets.token_urlsafe(32)
        self._tickets[t] = (who, time.monotonic() + TICKET_TTL)
        return t

    def consume_ticket(self, ticket: str | None) -> Principal | None:
        self._purge_tickets()
        if not ticket:
            return None
        entry = self._tickets.pop(ticket, None)
        return entry[0] if entry else None

    def create_key(self, name: str, perms: list[str]) -> tuple[str, str]:
        raw = "tp_" + secrets.token_urlsafe(30)
        kid = uuid.uuid4().hex[:8]
        self.db.key_add(kid, name, hash_key(raw), perms)
        return kid, raw

    def need(self, perm: str | None):
        """Dependència FastAPI que exigeix un permís i retorna el Principal."""

        def dep(request: Request, x_api_key: str | None = Header(None),
                authorization: str | None = Header(None)) -> Principal:
            supplied = x_api_key
            if not supplied and self.s.allow_query_key and request.query_params.get("key"):
                supplied = request.query_params["key"]
                log.warning("DEPRECAT: clau API per URL (?key=) a %s", request.url.path)
            if not supplied and authorization and authorization.lower().startswith("bearer "):
                supplied = authorization[7:]
            ip = request.client.host if request.client else "?"
            self._check_fail_limit(ip, record=False)
            who = self.identify(supplied)
            if who is None:
                self._check_fail_limit(ip, record=True)
                raise HTTPException(401, "API key invàlida o absent")
            if perm and not who.can(perm):
                raise HTTPException(403, f"Aquesta clau no té el permís «{perm}»")
            request.state.principal = who
            return who

        return dep
