"""초기 세션 스키마. 기존 데이터는 관리 CLI의 명시적 채택으로 보존한다."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("auth_session_families",
                    sa.Column("id", sa.String(64), primary_key=True),
                    sa.Column("user_key", sa.String(64), nullable=False),
                    sa.Column("expires_at", sa.Float(), nullable=False),
                    sa.Column("revoked", sa.Boolean(), nullable=False))
    op.create_table("auth_session_tokens",
                    sa.Column("token_hash", sa.String(64), primary_key=True),
                    sa.Column("family_id", sa.String(64),
                              sa.ForeignKey("auth_session_families.id"), nullable=False),
                    sa.Column("kind", sa.String(7), nullable=False),
                    sa.Column("expires_at", sa.Float(), nullable=False),
                    sa.Column("consumed", sa.Boolean(), nullable=False))
    op.create_index("ix_auth_session_tokens_family_id", "auth_session_tokens", ["family_id"])


def downgrade():
    raise RuntimeError("세션 데이터 삭제를 방지하기 위해 downgrade를 지원하지 않습니다.")
