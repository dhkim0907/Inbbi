"""배포 파일을 독점 생성한다. 비밀 값은 출력하지 않는다."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]


def domain_name(value):
    value = value.lower().rstrip(".")
    if not re.fullmatch(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value):
        raise ValueError("공개 DNS 도메인이 필요합니다.")
    if (value in {"example.com", "example.org", "example.net"}
            or any(value.endswith("." + x) for x in ("example.com", "example.org", "example.net"))
            or value.endswith((".test", ".invalid", ".localhost", ".example", ".local"))
            or "your-domain" in value or "yourdomain" in value):
        raise ValueError("예시 도메인은 사용할 수 없습니다.")
    return value


def origin_value(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("명시적 HTTPS 출처가 필요합니다.")
    domain_name(parsed.hostname)
    if parsed.port not in (None, 443):
        raise ValueError("운영 웹 출처는 HTTPS 443을 사용하세요.")
    return value


def write_exclusive(root, contents, *, api_config=None):
    root = Path(root).resolve()
    paths = {root / relative: value for relative, value in contents.items()}
    for path in paths:
        current = path
        while current != root:
            if current.is_symlink():
                raise ValueError("심볼릭 링크 대상은 사용할 수 없습니다.")
            current = current.parent
        if path.exists():
            raise ValueError("기존 설정은 덮어쓰지 않습니다.")
    created = []
    try:
        for path, content in paths.items():
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            created.append(path)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
            if os.name == "posix":
                os.chmod(path, 0o600)
                # Compose file secrets are bind mounts: mode/uid overrides do not
                # make a root-owned 0600 source readable by container UID 1000.
                if api_config and path == root / api_config and os.geteuid() == 0:
                    os.chown(path, 1000, 1000)
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return [str(path.relative_to(root)) for path in paths]


def generate_production(root, domain, origins):
    domain = domain_name(domain)
    origins = [origin_value(value) for value in origins]
    if not origins:
        raise ValueError("웹 출처를 하나 이상 지정하세요.")
    if os.name == "posix" and os.geteuid() not in (0, 1000):
        raise ValueError("운영 설정은 Ubuntu UID 1000 또는 root로 생성하세요.")
    password, admin = secrets.token_urlsafe(48), secrets.token_urlsafe(48)
    config = {
        "allowLocalDevelopment": False,
        "databaseUrl": f"postgresql+psycopg://inbbi_app:{password}@db:5432/inbbi",
        "identityKey": secrets.token_urlsafe(48),
        "allowedOrigins": list(dict.fromkeys(origins)),
        "secureCookies": True,
        "cookieSameSite": "lax",
        "bindHost": "0.0.0.0",
        "trustedProxyIps": ["172.30.0.2"],
    }
    return write_exclusive(root, {
        ".secrets/production/postgres-admin-password": admin + "\n",
        ".secrets/production/postgres-app-password": password + "\n",
        ".secrets/production/compose.env": f"INBBI_DOMAIN={domain}\n",
        "config/production.local.json": json.dumps(config, indent=2) + "\n",
    }, api_config="config/production.local.json")


def generate_test(root):
    password = secrets.token_urlsafe(48)
    config = {
        "databaseUrl": f"postgresql+psycopg://inbbi_test:{password}@127.0.0.1:55432/inbbi_test",
        "identityKey": secrets.token_urlsafe(48),
        "allowedOrigins": [],
        "secureCookies": True,
        "allowLocalDevelopment": False,
    }
    return write_exclusive(root, {
        ".secrets/postgres-test/password": password + "\n",
        "config/postgres-test.local.json": json.dumps(config, indent=2) + "\n",
    })


def main():
    parser = argparse.ArgumentParser(description="기존 파일을 보존하는 배포 설정 생성기")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--domain")
    parser.add_argument("--allowed-origin", action="append", default=[])
    args = parser.parse_args()
    try:
        if args.test:
            if args.domain or args.allowed_origin:
                raise ValueError("테스트 모드에는 운영 도메인을 지정하지 않습니다.")
            paths = generate_test(args.root)
        else:
            if not args.domain:
                raise ValueError("실제 도메인을 지정하세요.")
            paths = generate_production(args.root, args.domain, args.allowed_origin)
    except Exception:
        print("설정 생성 실패: 입력·파일 권한·기존 파일을 확인하세요. 기존 비밀은 덮어쓰지 않습니다.")
        return 1
    for path in paths:
        print("생성 완료: " + path)
    if os.name != "posix":
        print("Windows 파일 ACL은 별도 확인이 필요합니다. 운영 설정은 Ubuntu에서 새로 생성하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
