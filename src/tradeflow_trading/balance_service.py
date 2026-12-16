"""Identity 키 조회와 Upbit 잔고 조회를 연결하는 실전 전용 업무 흐름입니다."""

from datetime import datetime, timezone

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from tradeflow_trading.identity_client import IdentityClient
from tradeflow_trading.upbit_client import UpbitBalance, UpbitClient


class LiveBalanceSnapshot(BaseModel):
    """키 원문 없이 조회 대상·연결 번호·조회 완료 시점과 거래소 잔고만 전달합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    user_id: int = Field(gt=0, strict=True)
    credential_id: int = Field(gt=0, strict=True)
    fetched_at: AwareDatetime
    balances: tuple[UpbitBalance, ...]


class LiveBalanceService:
    """연결 풀의 수명은 호출자가 관리하고, 이 서비스에는 회원별 키를 보관하지 않습니다."""

    def __init__(self, identity: IdentityClient, upbit: UpbitClient) -> None:
        self._identity = identity
        self._upbit = upbit

    async def get_balances(self, user_id: int) -> LiveBalanceSnapshot:
        """인증된 회원 ID만 받습니다. HTTP 인증·권한 확인은 진입점에서 먼저 수행해야 합니다."""
        # IdentityClient가 live 모드와 응답 회원 일치를 확인한 뒤에만 키를 사용합니다.
        credentials = await self._identity.get_upbit_credentials(user_id)
        balances = await self._upbit.get_balances(credentials)

        # 두 단계 중 하나라도 실패하면 원래 오류를 전달하며 이전 값·빈 잔고로 대체하지 않습니다.
        # 연결 번호는 후속 계좌 정합성 검사에서 키 교체 전후의 조회 결과를 구분하는 정보입니다.
        return LiveBalanceSnapshot(
            user_id=user_id, credential_id=credentials.credential_id,
            fetched_at=datetime.now(timezone.utc), balances=tuple(balances),
        )

    async def get_order_terms(self, user_id: int, market: str) -> dict:
        # 키는 Trading에서만 사용하고 수수료·거래 조건·연결 식별자만 Asset에 전달합니다.
        credentials = await self._identity.get_upbit_credentials(user_id)
        terms = await self._upbit.get_order_terms(credentials, market)
        return dict(terms, user_id=user_id, credential_id=credentials.credential_id,
                    fetched_at=datetime.now(timezone.utc).isoformat())
