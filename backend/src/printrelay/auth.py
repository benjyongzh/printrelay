"""Small server-side session store for the single-operator dashboard."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path


COOKIE_NAME = 'printrelay_session'
SESSION_SECONDS = 12 * 60 * 60


class TooManyAttempts(Exception):
    pass


class SessionAuth:
    def __init__(self, db: sqlite3.Connection, username: str, hash_file: str, clock=time.time):
        self.db = db
        self.username = username
        self.hash_file = Path(hash_file)
        self.clock = clock
        self.failures: dict[str, list[float]] = {}
        self.db.execute('create table if not exists auth_sessions (token_hash text primary key, expires_at integer not null)')
        self.db.commit()

    def _password_ok(self, username: str, password: str) -> bool:
        try:
            iterations, salt, expected = self.hash_file.read_text().strip().split('$')
            actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations))
            return secrets.compare_digest(username, self.username) and hmac.compare_digest(actual, bytes.fromhex(expected))
        except (ValueError, OSError):
            return False

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def csrf(self, token: str) -> str:
        key = self.hash_file.read_bytes()
        return hmac.new(key, token.encode(), hashlib.sha256).hexdigest()

    def login(self, username: str, password: str, client: str) -> tuple[str, int] | None:
        now = self.clock()
        attempts = [t for t in self.failures.get(client, []) if now - t < 300]
        self.failures[client] = attempts
        if len(attempts) >= 10:
            raise TooManyAttempts()
        if not self._password_ok(username, password):
            attempts.append(now)
            return None
        self.failures.pop(client, None)
        token = secrets.token_urlsafe(32)
        expires = int(now + SESSION_SECONDS)
        self.db.execute('delete from auth_sessions where expires_at <= ?', (int(now),))
        self.db.execute('insert into auth_sessions values (?,?)', (self._digest(token), expires))
        self.db.execute('delete from auth_sessions where token_hash not in (select token_hash from auth_sessions order by expires_at desc limit 50)')
        self.db.commit()
        return token, expires

    def valid(self, token: str | None) -> bool:
        if not token or len(token) > 256:
            return False
        row = self.db.execute('select expires_at from auth_sessions where token_hash=?', (self._digest(token),)).fetchone()
        return bool(row and row[0] > self.clock())

    def logout(self, token: str | None) -> None:
        if token:
            self.db.execute('delete from auth_sessions where token_hash=?', (self._digest(token),))
            self.db.commit()
