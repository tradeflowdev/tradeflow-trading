"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}


# 현재 변경 이력과 직전 이력을 연결해 마이그레이션 적용 순서를 정합니다.
revision: str = ${repr(up_revision)}
down_revision: str | Sequence[str] | None = ${repr(down_revision)}

# 분기 이름과 추가 의존 이력은 필요한 경우 Alembic이 채웁니다.
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """이 버전의 DB 구조 변경을 적용합니다."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """이 버전의 DB 구조 변경을 되돌립니다."""
    ${downgrades if downgrades else "pass"}
