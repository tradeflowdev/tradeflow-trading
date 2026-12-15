"""실전 Trading이 Identity에서 Upbit 키를 받는 내부 HTTP 클라이언트입니다."""

from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from tradeflow_trading.config import Settings


class UpbitCredentials(BaseModel):
    """키는 메모리에서 사용하며 객체 출력에는 원문을 표시하지 않습니다."""

    model_config = ConfigDict(hide_input_in_errors=True, frozen=True)
    credential_id: int = Field(gt=0, strict=True)
    user_id: int = Field(gt=0, strict=True)
    access_key: SecretStr = Field(min_length=1)
    secret_key: SecretStr = Field(min_length=1)

    @field_validator("access_key", "secret_key")
    @classmethod
    def reject_whitespace(cls, value: SecretStr) -> SecretStr:
        """잘못된 키를 바꾸거나 잘라서 사용하지 않고 응답 자체를 거절합니다."""
        if any(character.isspace() for character in value.get_secret_value()):
            raise ValueError("키에 공백을 포함할 수 없습니다.")
        return value


class IdentityCredentialsError(Exception):
    """서비스 인증·연결 오류이며 Upbit 키 무효화 오류와 구분합니다."""

    def __init__(
        self,
        kind: Literal["configuration", "service_auth", "not_connected", "network", "unavailable", "invalid_response"],
        message: str,
    ) -> None:
        self.kind = kind
        super().__init__(message)


class IdentityClient:
    """async with로 연결 풀을 관리합니다. 키를 캐시하거나 다른 DB에 저장하지 않습니다."""

    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        # 모의 모드에서 실전 키 조회를 시도하면 HTTP 요청 전에 중단합니다.
        if settings.mode != "live" or settings.identity_service_token is None:
            raise IdentityCredentialsError("configuration", "실전 Trading의 내부 키 조회 설정이 필요합니다.")
        self._token = settings.identity_service_token
        if any(character.isspace() for character in self._token.get_secret_value()):
            raise IdentityCredentialsError("configuration", "서비스 인증값 형식을 확인해 주세요.")
        # 인증값이 URL·쿼리로 전달되거나 설정 주소가 로그에 비밀값을 포함하지 않게 합니다.
        parts = urlsplit(str(settings.identity_base_url))
        if parts.username is not None or parts.password is not None or parts.query or parts.fragment or parts.path not in {"", "/"}:
            raise IdentityCredentialsError("configuration", "Identity 주소는 경로·인증정보 없는 HTTP(S) 주소여야 합니다.")
        self._http = httpx.AsyncClient(
            base_url=str(settings.identity_base_url), transport=transport,
            follow_redirects=False, trust_env=False,
        )

    async def __aenter__(self) -> "IdentityClient":
        await self._http.__aenter__()
        return self

    async def __aexit__(self, *args) -> None:
        await self._http.__aexit__(*args)

    async def get_upbit_credentials(self, user_id: int) -> UpbitCredentials:
        """Trading이 인증한 회원 또는 영속화된 작업의 회원에 대해서만 호출해야 합니다."""
        if type(user_id) is not int or user_id <= 0:
            raise ValueError("회원 ID는 양의 정수여야 합니다.")
        try:
            response = await self._http.get(
                f"/internal/credentials/upbit/{user_id}",
                headers={"X-Service-Token": self._token.get_secret_value(), "Cache-Control": "no-store"},
            )
        except httpx.RequestError:
            raise IdentityCredentialsError("network", "Identity에 연결하지 못했습니다.") from None
        if response.status_code in {401, 403}:
            raise IdentityCredentialsError("service_auth", "Identity 서비스 인증에 실패했습니다.")
        if response.status_code == 404:
            raise IdentityCredentialsError("not_connected", "등록된 Upbit 연결이 없습니다.")
        if response.status_code != 200:
            raise IdentityCredentialsError("unavailable", "Identity에서 키를 준비할 수 없습니다.")
        try:
            credentials = UpbitCredentials.model_validate(response.json())
        except ValueError:
            # JSON 파싱·형식 검증 예외에 포함될 수 있는 키 원문을 전달하지 않습니다.
            raise IdentityCredentialsError("invalid_response", "Identity 키 응답 형식을 확인할 수 없습니다.") from None
        if credentials.user_id != user_id:
            raise IdentityCredentialsError("invalid_response", "요청한 회원의 키 응답이 아닙니다.")
        return credentials
