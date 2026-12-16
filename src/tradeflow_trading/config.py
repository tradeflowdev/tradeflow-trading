"""Trading의 모의·실전 실행 설정과 DB 접속 정보를 읽습니다."""

from functools import lru_cache
from os import getenv
from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    """실행 모드에 맞는 전용 DB와 계정만 사용하도록 검사합니다."""

    model_config = SettingsConfigDict(
        env_prefix="TRADEFLOW_TRADING_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    # 기본 실행은 모의투자입니다. 실전은 별도 환경 파일이나 컨테이너 설정으로 지정합니다.
    mode: Literal["paper", "live"] = "paper"
    database_url: SecretStr = Field(min_length=1)

    # kind의 Identity Service 주소입니다. 운영에서는 내부 HTTPS 주소로 교체합니다.
    identity_base_url: AnyHttpUrl = "http://identity:8000"
    # 실전 Trading에만 Secret으로 공급합니다. 모의 프로세스에는 전달하지 않습니다.
    identity_service_token: SecretStr | None = Field(default=None, min_length=1)
    # Asset → Trading 전용입니다. Trading → Identity 인증값과 공유하지 않습니다.
    asset_service_token: SecretStr | None = Field(default=None, min_length=1)

    # 주문 전 자금 예약은 조회용 인증값과 다른 권한으로 Asset에 요청합니다.
    funding_base_url: AnyHttpUrl = "http://asset-live:8000"
    funding_service_token: SecretStr | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_database_mode(self) -> "Settings":
        """모의 프로세스가 실전 DB에 잘못 연결되는 설정을 거절합니다."""
        try:
            url = make_url(self.database_url.get_secret_value())
        except ArgumentError:
            raise ValueError("DB 접속 주소 형식이 올바르지 않습니다.") from None
        expected = f"tradeflow_trading_{self.mode}"
        if url.username != expected or url.database != expected:
            raise ValueError(f"{self.mode} 모드는 DB명과 계정명이 모두 {expected}여야 합니다.")
        return self


# 호스트에서는 .env가 기본이며, 실전 확인 시 TRADEFLOW_TRADING_ENV_FILE=.env.live를 지정합니다.
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(_env_file=getenv("TRADEFLOW_TRADING_ENV_FILE", ".env"))
