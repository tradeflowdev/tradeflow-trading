# TradeFlow Trading

전역 기준은 [TradeFlow 문서](https://github.com/tradeflowdev/tradeflow-docs), 배포 절차는 [GitOps](https://github.com/tradeflowdev/tradeflow-gitops/blob/main/README.md)를 따릅니다. 아래는 이 서비스의 실제 구현 계약입니다.

## 거래소 조회 경계

별도 Asset 서비스 인증의 GET /internal/accounts/upbit/{user_id}/balances는 LiveBalanceService → IdentityClient → UpbitClient 순서로 실제 잔고를 조회합니다. Identity 호출용 인증값과 Asset 요청 검증값은 분리합니다. live 모드·응답 회원/연결 범위를 확인하며 리다이렉트를 따르지 않습니다.

요청마다 새 HS512 JWT로 GET /v1/accounts를 호출하고 수량/평균 매수가는 Decimal로 검증합니다. 키는 메모리에서만 사용하고 응답/이벤트/DB에 재저장하지 않습니다. 미연결404·거래소 설정422·일시/내부503을 error.source/kind로 구분하며 실패를 빈 잔고로 바꾸지 않습니다. 사용자 JWT만으로 내부 키/잔고 경계에 접근할 수 없습니다.

실제 키 등록·잔고 조회가 실제 주문 실행을 뜻하지 않습니다. 실주문 상태/identifier·실행 권한·주문 Worker는 아직 없습니다.

## Common 의존성 설치

`pyproject.toml`에 Common 0.4.0을 전체 커밋 SHA와 아카이브 SHA-256으로 고정했습니다. 형제 폴더의 Common을 COPY/import하거나 실행 시 다운로드하지 않습니다. 공개 GitHub 저장소의 고정 소스를 빌드 때 설치하므로 PAT·SSH 키·AWS 권한은 필요하지 않습니다.

```bash
# 서비스 저장소에서 Python 3.12 가상환경에 설치합니다.
python3.12 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python scripts/check-common-install.py
.venv/bin/python -m pip check
```

설치 검사는 Common 버전·고정 URL·SHA-256과 실제 import 경로를 확인합니다. CI와 Docker도 같은 스크립트를 실행합니다. Common을 별도로 editable 설치하거나 PYTHONPATH로 다른 복사본을 우선하면 검사가 실패합니다. 서비스 자체는 위와 같이 editable 설치할 수 있습니다.

```bash
# 기존 서비스와 동일한 방식으로 저장소 하나만 빌드 context로 사용합니다.
docker build -t tradeflow-trading:local .
```

Dockerfile의 pip 설치 단계에서 Common도 이미지 안에 설치합니다. 컨테이너 실행 시 GitHub 연결은 필요하지 않습니다. 새 이미지 빌드만으로 kind에 자동 배포되지는 않습니다. Outbox/Inbox 테이블은 아래 Alembic에 연결됐지만 실제 업무 Worker는 실행하지 않습니다.

Common 업데이트/롤백은 [Common README](https://github.com/tradeflowdev/tradeflow-common/blob/main/README.md)에 따라 검증한 커밋·해시와 검사 스크립트의 기대 버전을 함께 수정하는 서비스 PR로 진행합니다. `main`이나 이동 가능한 태그를 설치 대상으로 바꾸지 않습니다. 이 고정은 Common 소스를 대상으로 하며 모든 간접 의존성·베이스 이미지까지 잠그는 전체 lockfile은 아닙니다.

## 서비스 소유 메시징 스키마 (TF-16)

공통 라이브러리의 테이블을 서비스 Base.metadata에 등록하고 서비스 Alembic에서 관리합니다. outbox_events는 이벤트 원문, outbox_deliveries는 대상별 발행 결과, inbox_events는 소비자별 중복 검증 해시를 저장합니다. 로컬/운영 모두 같은 스키마이며 보존 기간·자동 정리는 아직 추가하지 않았습니다.

모의 DB는 .env, 실전 DB는 .env.live를 선택합니다. 각 DB/계정은 모드와 일치해야 합니다.

    .venv/bin/python -m alembic upgrade head
    TRADEFLOW_TRADING_ENV_FILE=.env.live .venv/bin/python -m alembic upgrade head

현재 kind live DB에는 Chart Migration Job으로 0001까지 적용했습니다(2026-12-17). 모의/운영 전체 DB 적용 완료를 뜻하지 않으며 실제 업무 Worker 시작은 별도 작업입니다. downgrade는 메시징 기록을 삭제하므로 실제 업무 기록이 존재하면 배포 롤백과 별도로 판단합니다. 과거 migration은 Common의 향후 코드 변경에 따라 변하지 않도록 정적 DDL로 보관합니다.

업무 처리에서는 src/tradeflow_trading/messaging.py의 get_messaging_store()를 사용하고 같은 PostgreSQL Connection의 트랜잭션에 업무 변경과 Outbox/Inbox 기록을 함께 넣습니다. 저장소가 임의 commit하지 않습니다. 모드 선택은 메시지 입력이 아니라 프로세스 설정을 따릅니다.

PR CI는 Runner 전용 PostgreSQL의 임시 스키마에서 모의/실전별 upgrade·스키마 일치·중복 upgrade·rollback·downgrade·재적용을 확인합니다. 로컬 검증은 TRADEFLOW_TEST_MIGRATION_DATABASE_URL에 localhost의 postgres 또는 tradeflow_migration_test DB를 명시하고 tests/test_messaging_migrations.py를 실행합니다. 고유 테스트 스키마만 생성/삭제하며 기존 서비스 DB/public은 변경하지 않습니다.

## 주문 전 자금 예약 경계 (TF-18)

Asset 전용 인증을 통과한 GET /internal/accounts/upbit/{user_id}/order-terms/{market}가 Identity→Upbit GET /v1/orders/chance로 KRW 시장가 매수의 실제 수수료율·최소/최대 주문금액·가용 잔고를 조회합니다. query_hash는 전송 쿼리의 SHA512로 서명하고 매 요청 새 nonce를 사용합니다. 키를 Asset이나 이벤트에 전달하지 않습니다. 이 요청은 주문 생성/테스트를 실행하지 않습니다.

FundingClient는 별도 TRADEFLOW_TRADING_FUNDING_SERVICE_TOKEN과 TRADEFLOW_TRADING_FUNDING_BASE_URL로 Asset의 예약·봉인·해제를 호출합니다. 기존 Asset→Trading 조회 토큰과 다릅니다. live 전용이며 응답의 주문/배정/종목/예산을 대조합니다. 리다이렉트·자동 재시도는 하지 않고 네트워크/503 등은 결과 불확실로 전달합니다. 호출자는 같은 주문 ID로 상태를 재확인해야 합니다.

reserved는 주문 실행 권한이 아닙니다. sealed 역시 자금 재사용 방지 경계이며 외부 주문의 실행자 권한·identifier 복구·수수료 변경 재검증은 후속 주문 기능에서 연결합니다. Strategy 실행·실주문 Worker는 이번 변경으로 시작하지 않습니다.
