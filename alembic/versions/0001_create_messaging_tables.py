"""Outbox 이벤트·대상별 발행 상태·Inbox 기록을 생성합니다."""

from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 이벤트와 대상별 전달 의도를 업무 변경과 같은 트랜잭션에 저장합니다.
    op.create_table(
        "outbox_events",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(5), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("body_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("mode IN ('paper', 'live')", name=op.f("ck_outbox_events_outbox_valid_mode")),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_outbox_events")),
    )
    op.create_table(
        "outbox_deliveries",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("destination", sa.String(128), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("sqs_message_id", sa.String(128)),
        sa.CheckConstraint(
            "(published_at IS NULL AND sqs_message_id IS NULL) OR "
            "(published_at IS NOT NULL AND sqs_message_id IS NOT NULL AND length(sqs_message_id) > 0)",
            name=op.f("ck_outbox_deliveries_delivery_publication_pair"),
        ),
        sa.CheckConstraint("length(destination) > 0", name=op.f("ck_outbox_deliveries_delivery_destination_present")),
        sa.ForeignKeyConstraint(["event_id"], ["outbox_events.event_id"], name=op.f("fk_outbox_deliveries_event_id_outbox_events")),
        sa.PrimaryKeyConstraint("event_id", "destination", name=op.f("pk_outbox_deliveries")),
    )
    # Inbox는 본문 대신 해시를 저장하며 소비자별 중복 반영을 막습니다.
    op.create_table(
        "inbox_events",
        sa.Column("consumer", sa.String(128), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(5), nullable=False),
        sa.Column("body_hash", sa.String(64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("mode IN ('paper', 'live')", name=op.f("ck_inbox_events_inbox_valid_mode")),
        sa.CheckConstraint("length(consumer) > 0", name=op.f("ck_inbox_events_inbox_consumer_present")),
        sa.PrimaryKeyConstraint("consumer", "event_id", name=op.f("pk_inbox_events")),
    )


def downgrade() -> None:
    # 명시적으로 되돌릴 때만 메시징 기록을 삭제합니다. 업무 테이블은 유지합니다.
    op.drop_table("inbox_events")
    op.drop_table("outbox_deliveries")
    op.drop_table("outbox_events")
