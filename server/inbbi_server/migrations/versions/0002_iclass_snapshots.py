"""사용자별 I-Class 수집 스냅샷 저장소."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "iclass_course_snapshots",
        sa.Column("user_key", sa.String(64), primary_key=True),
        sa.Column("generation", sa.String(32), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_iclass_course_snapshots_expires_at", "iclass_course_snapshots", ["expires_at"])


def downgrade():
    raise RuntimeError("수집 결과 삭제를 방지하기 위해 downgrade를 지원하지 않습니다.")
