"""I-Class 수집 스냅샷의 사용자별 SQL 저장소."""

from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import asdict
import json
from time import time
from uuid import uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from .course_snapshots import CourseSnapshotStore, _EXPIRE_AFTER, _Snapshot
from .database import snapshot_metadata
from .iclass_assignments import Assignment
from .iclass_course_notices import CourseNotice
from .iclass_courses import Course
from .iclass_learning import LearningItem
from .learning_profile import LearningProfile


_COLLECTIONS = (
    ("_entries", Course),
    ("_assignments", Assignment),
    ("_learning", LearningItem),
    ("_course_notices", CourseNotice),
    ("_profiles", LearningProfile),
)


class PersistentCourseSnapshotStore:
    """한 사용자 분량을 트랜잭션에서 복원하여 기존 스냅샷 규칙을 적용한다."""

    def __init__(self, engine: Engine, *, clock: Callable[[], float] = time, lock=None):
        self._engine = engine
        self._clock = clock
        self._lock = lock if lock is not None else nullcontext()
        self._table = snapshot_metadata().tables["iclass_course_snapshots"]
        self._sqlite = engine.dialect.name == "sqlite"
        self._insert = sqlite_insert if self._sqlite else pg_insert

    @contextmanager
    def _transaction(self, *, write=False):
        with self._lock, self._engine.connect() as connection:
            if write and self._sqlite:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                connection.begin()
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def _select(self, connection, user_id, *, write=False):
        query = select(self._table).where(self._table.c.user_key == user_id)
        if write and not self._sqlite:
            query = query.with_for_update()
        return connection.execute(query).mappings().one_or_none()

    @staticmethod
    def _restore(user_id, row, now):
        store = CourseSnapshotStore(clock=lambda: now)
        if row is None or row["expires_at"] <= now:
            return store
        payload = json.loads(row["payload"])
        for field, item_type in _COLLECTIONS:
            snapshot = payload.get(field)
            if snapshot is None or snapshot["stored_at"] + _EXPIRE_AFTER <= now:
                continue
            items = snapshot["items"]
            if items is not None:
                snapshot["items"] = tuple(
                    LearningProfile(display_name=item)
                    if item_type is LearningProfile and isinstance(item, str)
                    else item_type(**item)
                    for item in items
                )
            getattr(store, field)[user_id] = _Snapshot(**snapshot)
        return store

    def _write(self, connection, user_id, generation, store):
        snapshots = {}
        expires_at = 0.0
        for field, _ in _COLLECTIONS:
            snapshot = getattr(store, field).get(user_id)
            if snapshot is not None:
                snapshots[field] = asdict(snapshot)
                expires_at = max(expires_at, snapshot.stored_at + _EXPIRE_AFTER)
        connection.execute(update(self._table).where(self._table.c.user_key == user_id).values(
            generation=generation, payload=json.dumps(snapshots, ensure_ascii=False, separators=(",", ":")),
            expires_at=expires_at,
        ))

    def record(self, user_id, courses, **values):
        generation = uuid4().hex
        with self._transaction(write=True) as connection:
            insert = self._insert(self._table).values(
                user_key=user_id, generation=generation, payload="{}", expires_at=0,
            )
            # 충돌 행도 잠가 만료 정리가 읽기와 갱신 사이에 삭제하지 못하게 한다.
            connection.execute(insert.on_conflict_do_update(
                index_elements=[self._table.c.user_key], set_={"user_key": insert.excluded.user_key},
            ))
            current = self._select(connection, user_id, write=True)
            store = self._restore(user_id, current, self._clock())
            store.record(user_id, courses, **values)
            self._write(connection, user_id, generation, store)
        return generation

    def complete_coursework(self, user_id, recorded, **values):
        with self._transaction(write=True) as connection:
            current = self._select(connection, user_id, write=True)
            if current is None or current["generation"] != recorded:
                return
            store = self._restore(user_id, current, self._clock())
            course_snapshot = store._entries.get(user_id)
            if course_snapshot is None or course_snapshot.items is None:
                return
            store.complete_coursework(user_id, course_snapshot, **values)
            self._write(connection, user_id, uuid4().hex, store)

    def _read(self, user_id, getter):
        with self._transaction() as connection:
            current = self._select(connection, user_id)
        return getter(self._restore(user_id, current, self._clock()), user_id)

    def get(self, user_id):
        return self._read(user_id, CourseSnapshotStore.get)

    def get_assignments(self, user_id):
        return self._read(user_id, CourseSnapshotStore.get_assignments)

    def get_learning_items(self, user_id):
        return self._read(user_id, CourseSnapshotStore.get_learning_items)

    def get_course_notices(self, user_id):
        return self._read(user_id, CourseSnapshotStore.get_course_notices)

    def get_profile(self, user_id):
        return self._read(user_id, CourseSnapshotStore.get_profile)

    def get_course_deadlines(self, user_id):
        return self._read(user_id, CourseSnapshotStore.get_course_deadlines)

    def get_course_progress(self, user_id, *, week_start=None):
        return self._read(user_id, lambda store, uid: store.get_course_progress(uid, week_start=week_start))

    def get_sync_resources(self, user_id, *, week_start=None):
        return self._read(user_id, lambda store, uid: store.get_sync_resources(uid, week_start=week_start))

    def cleanup_expired(self):
        with self._transaction(write=True) as connection:
            return connection.execute(delete(self._table).where(
                self._table.c.expires_at <= self._clock()
            )).rowcount
