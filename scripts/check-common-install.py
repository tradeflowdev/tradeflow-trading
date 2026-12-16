"""설치된 Common이 서비스의 고정 소스·해시와 일치하는지 빌드/CI에서 확인합니다."""

from importlib.metadata import distribution
import json
import re
from pathlib import Path
import tomllib
from urllib.parse import parse_qs, urldefrag, urlsplit


def main():
    # 실행 위치에 관계없이 서비스가 선언한 Common URL을 기준으로 검사합니다.
    project = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text())
    pins = [item.split(" @ ", 1)[1] for item in project["project"]["dependencies"]
            if item.startswith("tradeflow-common[storage] @ ")]
    if len(pins) != 1:
        raise SystemExit("Common 소스 고정 설정을 확인해 주세요.")
    url, fragment = urldefrag(pins[0])
    expected_hash = parse_qs(fragment).get("sha256", [])
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.query
        or not re.fullmatch(r"/tradeflowdev/tradeflow-common/archive/[0-9a-f]{40}\.zip", parsed.path)
        or len(expected_hash) != 1 or not re.fullmatch(r"[0-9a-f]{64}", expected_hash[0])):
        raise SystemExit("Common 전체 커밋 SHA와 SHA-256을 명시해 주세요.")
    installed = distribution("tradeflow-common")
    origin = json.loads(installed.read_text("direct_url.json") or "{}")
    actual_hash = origin.get("archive_info", {}).get("hashes", {}).get("sha256")
    if (installed.version != "0.4.0" or len(expected_hash) != 1 or origin.get("url") != url
        or actual_hash != expected_hash[0] or origin.get("dir_info", {}).get("editable")):
        raise SystemExit("설치된 Common 버전/소스/해시가 서비스 설정과 다릅니다.")
    # 실제 import까지 확인하며 업무 설정·DB 연결·네트워크 요청은 실행하지 않습니다.
    import tradeflow_common
    if Path(tradeflow_common.__file__).resolve().parent != Path(installed.locate_file("tradeflow_common")).resolve():
        raise SystemExit("Common import 경로가 고정 설치 경로와 다릅니다.")
    from tradeflow_common.messaging.publisher import OutboxPublisher
    from tradeflow_common.messaging.consumer import InboxConsumer
    assert OutboxPublisher and InboxConsumer
    print("Common 0.4.0 소스·해시·import 확인 완료")


if __name__ == "__main__":
    main()
