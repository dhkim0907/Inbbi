"""관리 CLI가 제공하는 연결만 사용한다. URL과 SQL을 로깅하지 않는다."""
from alembic import context

from server.inbbi_server.database import session_metadata

connection = context.config.attributes.get("connection")
if connection is None:
    raise RuntimeError("DB 관리 CLI로 마이그레이션을 실행하세요.")
context.configure(connection=connection, target_metadata=session_metadata())
with context.begin_transaction():
    context.run_migrations()
