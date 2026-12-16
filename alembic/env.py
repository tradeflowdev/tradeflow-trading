"""Trading DB의 기본 public 스키마에서 마이그레이션을 실행합니다."""

from alembic import context

from tradeflow_trading import messaging  # 공통 테이블을 서비스 metadata에 등록합니다.

from tradeflow_trading.database import Base, engine


# 업무 모델과 메시징 테이블을 동일한 metadata로 비교합니다.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """--sql 옵션으로 DB에 접속하지 않고 적용할 SQL을 출력합니다."""

    # URL 객체를 직접 전달해 비밀번호의 %가 INI 보간 문자로 해석되지 않게 합니다.
    # 별도 스키마를 생성하지 않고 기본 public 스키마에 적용 이력을 관리합니다.
    context.configure(
        url=engine.url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=False,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """서비스 전용 DB에 접속해 기본 스키마의 구조와 변경 이력을 처리합니다."""

    # 검증 도구는 고유 테스트 스키마의 Connection을 명시적으로 전달할 수 있습니다.
    supplied = context.config.attributes.get("connection")
    if supplied is not None:
        configure_connection(supplied)
        return

    # 기본 public 스키마만 비교하며 변경 적용을 한 트랜잭션에서 처리합니다.
    with engine.begin() as connection:
        configure_connection(connection)


def configure_connection(connection) -> None:
    # 전달받은 연결의 트랜잭션에서만 실행하고 서비스 간 DB를 결합하지 않습니다.
    context.configure(
        connection=connection, target_metadata=target_metadata,
        include_schemas=False, compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


# Alembic 명령의 --sql 옵션에 따라 실행 경로를 선택합니다.
if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
