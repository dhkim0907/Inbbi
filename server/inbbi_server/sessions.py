"""해시만 영속 저장하는 앱 세션과 일회용 refresh 회전."""

from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import secrets
import threading
import time
from typing import Callable

from sqlalchemy import (
    create_engine, delete, insert, select, update,
)
from sqlalchemy.pool import StaticPool
from .database import check_schema, session_metadata, upgrade_schema


@dataclass(frozen=True)
class TokenPair:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int


class InvalidSession(Exception):
    """토큰이 없거나 만료·소비·폐기된 세션."""


class SessionStore:
    def __init__(
        self, database_url: str, identity_key: bytes,
        access_ttl: int = 900, refresh_ttl: int = 604800,
        clock: Callable[[], float] = time.time,
        manage_schema: bool = True,
    ):
        if not isinstance(identity_key, bytes) or len(identity_key) < 32:
            raise ValueError("identity_key must contain at least 32 bytes")
        if any(type(value) is not int or value <= 0
               for value in (access_ttl, refresh_ttl)):
            raise ValueError("session lifetimes must be positive integers")
        self._identity_key = identity_key
        self._access_ttl = access_ttl
        self._refresh_ttl = refresh_ttl
        self._clock = clock
        self._lock = threading.RLock()
        options = {"hide_parameters": True}
        if database_url.startswith("sqlite:"):
            options["connect_args"] = {"check_same_thread": False, "timeout": 30}
            if database_url in ("sqlite://", "sqlite:///:memory:"):
                options["poolclass"] = StaticPool
        self._engine = create_engine(database_url, **options)
        if self._engine.dialect.name not in ("sqlite", "postgresql"):
            self._engine.dispose()
            raise ValueError("unsupported session database")
        metadata = session_metadata()
        self._families = metadata.tables["auth_session_families"]
        self._tokens = metadata.tables["auth_session_tokens"]
        try:
            with self._engine.begin() as connection:
                if manage_schema:
                    upgrade_schema(connection)
                else:
                    check_schema(connection)
        except BaseException:
            self._engine.dispose()
            raise

    @contextmanager
    def _transaction(self):
        # SQLite에는 행 잠금이 없으므로 파일 DB에서도 writer를 먼저 직렬화한다.
        # PostgreSQL은 아래 family SELECT FOR UPDATE로 다른 프로세스와 조율한다.
        with self._lock, self._engine.connect() as connection:
            if self._engine.dialect.name == "sqlite":
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                connection.begin()
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def course_snapshot_store(self):
        from .persistent_course_snapshots import PersistentCourseSnapshotStore

        return PersistentCourseSnapshotStore(self._engine, lock=self._lock)

    @staticmethod
    def _digest(token: str) -> str:
        if not isinstance(token, str) or not token or len(token) > 512:
            raise InvalidSession()
        try:
            encoded = token.encode("utf-8")
        except UnicodeEncodeError:
            raise InvalidSession() from None
        return hashlib.sha256(encoded).hexdigest()

    def _new_pair(self, connection, family_id, family_expiry, now):
        expires_in = min(self._access_ttl, int(family_expiry - now))
        if expires_in <= 0:
            raise InvalidSession()
        pair = TokenPair(secrets.token_urlsafe(32), secrets.token_urlsafe(32),
                         expires_in)
        connection.execute(insert(self._tokens), [
            {"token_hash": self._digest(pair.access_token),
             "family_id": family_id, "kind": "access",
             "expires_at": now + expires_in, "consumed": False},
            {"token_hash": self._digest(pair.refresh_token),
             "family_id": family_id, "kind": "refresh",
             "expires_at": family_expiry, "consumed": False},
        ])
        return pair

    def issue(self, login_id: str) -> TokenPair:
        if not isinstance(login_id, str) or not login_id or not login_id.isascii():
            raise ValueError("login_id must be nonempty exact ASCII")
        user_key = hmac.new(self._identity_key, login_id.encode("ascii"),
                           hashlib.sha256).hexdigest()
        family_id = secrets.token_hex(32)
        with self._transaction() as connection:
            now = self._clock()
            family_expiry = now + self._refresh_ttl
            connection.execute(insert(self._families).values(
                id=family_id, user_key=user_key,
                expires_at=family_expiry, revoked=False,
            ))
            return self._new_pair(connection, family_id, family_expiry, now)

    def _refresh_family(self, connection, digest):
        token = connection.execute(select(self._tokens).where(
            self._tokens.c.token_hash == digest,
            self._tokens.c.kind == "refresh",
        )).mappings().first()
        if token is None:
            return None, None
        family = connection.execute(select(self._families).where(
            self._families.c.id == token["family_id"],
        ).with_for_update()).mappings().first()
        # PostgreSQL READ COMMITTED: 잠금 대기 뒤 소비 여부를 새 스냅샷으로 읽는다.
        token = connection.execute(select(self._tokens).where(
            self._tokens.c.token_hash == digest,
        )).mappings().first()
        return token, family

    def rotate(self, refresh_token: str) -> TokenPair:
        digest = self._digest(refresh_token)
        pair = None
        with self._transaction() as connection:
            token, family = self._refresh_family(connection, digest)
            now = self._clock()
            if token is not None and family is not None:
                if token["consumed"]:
                    # 이 변경은 예외 전에 커밋해야 재사용 탐지가 영속된다.
                    connection.execute(update(self._families).where(
                        self._families.c.id == family["id"],
                    ).values(revoked=True))
                elif (not family["revoked"] and family["expires_at"] > now
                      and token["expires_at"] > now):
                    connection.execute(update(self._tokens).where(
                        self._tokens.c.token_hash == digest,
                    ).values(consumed=True))
                    pair = self._new_pair(connection, family["id"],
                                          family["expires_at"], now)
        if pair is None:
            raise InvalidSession()
        return pair

    def revoke(self, refresh_token: str) -> None:
        try:
            digest = self._digest(refresh_token)
        except InvalidSession:
            return
        with self._transaction() as connection:
            _, family = self._refresh_family(connection, digest)
            if family is not None:
                connection.execute(update(self._families).where(
                    self._families.c.id == family["id"],
                ).values(revoked=True))

    def authenticate(self, access_token: str) -> str:
        digest = self._digest(access_token)
        with self._transaction() as connection:
            now = self._clock()
            user_key = connection.execute(select(self._families.c.user_key).select_from(
                self._tokens.join(self._families,
                                  self._tokens.c.family_id == self._families.c.id),
            ).where(
                self._tokens.c.token_hash == digest,
                self._tokens.c.kind == "access",
                self._tokens.c.expires_at > now,
                self._families.c.expires_at > now,
                self._families.c.revoked.is_(False),
            )).scalar_one_or_none()
        if user_key is None:
            raise InvalidSession()
        return user_key

    def close(self) -> None:
        self._engine.dispose()

    def cleanup_expired(self) -> int:
        """절대 만료 family만 제거해 아직 유효한 refresh 재사용 이력을 보존한다."""
        with self._transaction() as connection:
            expired = list(connection.execute(select(self._families.c.id).where(
                self._families.c.expires_at <= self._clock(),
            ).with_for_update()).scalars())
            if not expired:
                return 0
            connection.execute(delete(self._tokens).where(
                self._tokens.c.family_id.in_(expired)))
            connection.execute(delete(self._families).where(
                self._families.c.id.in_(expired)))
            return len(expired)
