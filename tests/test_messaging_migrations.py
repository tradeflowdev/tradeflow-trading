"""일회용 PostgreSQL 스키마에서 실제 서비스 마이그레이션과 저장 트랜잭션을 검증합니다."""

from datetime import UTC, datetime
import importlib
import os
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from tradeflow_common.messaging import EventEnvelope


@pytest.mark.parametrize("mode", ["paper", "live"])
def test_messaging_migration_and_transaction(monkeypatch, mode):
    # 로컬/CI가 명시한 테스트 DB만 허용하고 서비스 DB·public은 변경하지 않습니다.
    raw = os.getenv("TRADEFLOW_TEST_MIGRATION_DATABASE_URL")
    if not raw:
        pytest.skip("마이그레이션 테스트 DB를 명시적으로 지정해 주세요.")
    url = make_url(raw)
    if (url.drivername != "postgresql+psycopg" or url.host not in {"localhost", "127.0.0.1"}
            or url.database not in {"postgres", "tradeflow_migration_test"}):
        pytest.fail("로컬 일회용 테스트 DB만 허용합니다.")
    prefix = "TRADEFLOW_TRADING"
    monkeypatch.setenv(prefix + "_ENV_FILE", "/dev/null")
    monkeypatch.setenv(prefix + "_MODE", mode)
    monkeypatch.setenv(prefix + "_DATABASE_URL",
                       f"postgresql+psycopg://tradeflow_trading_{mode}:unused@localhost/tradeflow_trading_{mode}")
    from tradeflow_trading.config import get_settings
    get_settings.cache_clear()
    messaging = importlib.import_module("tradeflow_trading.messaging")
    engine = create_engine(url, hide_parameters=True)
    schema = "tf16_test_" + uuid4().hex
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        with engine.connect() as connection:
            connection.execute(text(f'SET search_path TO "{schema}"'))
            connection.commit()
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "base")

            command.upgrade(cfg, "head")
            command.check(cfg)
            command.upgrade(cfg, "head")
            assert {"outbox_events", "outbox_deliveries", "inbox_events"} <= set(inspect(connection).get_table_names())
            connection.commit()
            store = messaging.get_messaging_store()
            assert store.mode == mode
            event = EventEnvelope(event_id=uuid4(), event_type="MigrationProbe", schema_version=1,
                                  mode=mode, occurred_at=datetime.now(UTC), payload={"user_id": 1})
            # 같은 연결의 외부 rollback이 Outbox와 Inbox를 함께 되돌려야 합니다.
            transaction = connection.begin()
            store.append_outbox(connection, event, destinations={"asset"})
            with store.inbox_once(connection, event, consumer="migration-test") as fresh:
                assert fresh
            transaction.rollback()
            assert connection.scalar(text("SELECT count(*) FROM outbox_events")) == 0
            assert connection.scalar(text("SELECT count(*) FROM inbox_events")) == 0
            connection.commit()
            with connection.begin():
                store.append_outbox(connection, event, destinations={"asset"})
                with store.inbox_once(connection, event, consumer="migration-test") as fresh:
                    assert fresh
            command.downgrade(cfg, "base")
            assert not {"outbox_events", "outbox_deliveries", "inbox_events"} & set(inspect(connection).get_table_names())

            connection.commit()
            command.upgrade(cfg, "head")
            command.check(cfg)
    finally:
        # 테스트가 만든 스키마만 정리하며 연결 설정 캐시도 남기지 않습니다.
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()
        get_settings.cache_clear()
