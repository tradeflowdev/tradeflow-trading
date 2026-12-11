"""동기 SQLAlchemy 엔진, 요청별 세션, Trading 모델의 공통 기반입니다."""

from collections.abc import Generator

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from tradeflow_trading.config import get_settings


class Base(DeclarativeBase):
    """Trading 서비스의 DB 모델이 상속할 기반 클래스입니다."""

    # 스키마를 별도 지정하지 않아 서비스 전용 DB의 기본 public 스키마를 사용합니다.
    # 기본 스키마는 명시하지 않아야 Alembic의 외래키 비교에서도 같은 대상으로 인식됩니다.
    # 실제 테이블 생성·변경은 Alembic 마이그레이션에서 수행합니다.
    # 제약조건 이름을 일정하게 만들어 변경·삭제 대상을 식별하기 쉽게 합니다.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        },
    )


# 엔진은 접속 방법과 연결 풀을 관리하며, 실제 DB 연결은 쿼리 등이 필요할 때 시작됩니다.
engine = create_engine(
    get_settings().database_url.get_secret_value(),
    # 풀에서 재사용할 연결이 살아있는지 확인합니다.
    pool_pre_ping=True,
    # SQL 로그와 오류 메시지에서 쿼리 인자 값을 가립니다.
    hide_parameters=True,
)


# 요청마다 세션을 만들 때 사용할 설정입니다.
# 자동 flush를 끄고, commit 후에도 응답 생성에 필요한 객체 값을 유지합니다.
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI의 의존성 주입에서 사용할 요청별 DB 세션을 제공합니다."""

    # 세션을 전달하고 요청이 끝나면 닫아, 미완료 트랜잭션과 연결을 정리합니다.
    # 저장 확정을 위한 commit은 각 업무 처리 코드에서 명시적으로 수행합니다.
    with SessionLocal() as session:
        yield session
