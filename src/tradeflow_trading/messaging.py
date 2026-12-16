"""서비스 소유 metadata에 공통 메시징 테이블을 등록합니다."""

from tradeflow_common.messaging.storage import MessagingStore, MessagingTables
from tradeflow_trading.database import Base
from tradeflow_trading.config import get_settings

# 등록은 DDL이나 DB 접속을 실행하지 않습니다. 실제 생성은 Alembic이 담당합니다.
tables = MessagingTables.register(Base.metadata)


def get_messaging_store() -> MessagingStore:
    # 메시지 본문 대신 프로세스 설정의 모드를 사용해 모드별 DB 경계를 유지합니다.
    return MessagingStore(tables, mode=get_settings().mode)
