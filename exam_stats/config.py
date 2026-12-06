"""설정 로더.

config.ini 는 실행파일(.exe) 또는 main.py 와 같은 폴더에 둡니다.
(PyInstaller 로 빌드해도 config.ini 만 옆에 두면 코드 수정 없이 접속정보 변경 가능)
"""
import configparser
import os
import sys


def base_dir() -> str:
    """실행 위치 기준 폴더. PyInstaller 로 얼리면 exe 폴더를 반환."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    # 이 파일(config.py)의 상위 = 프로젝트 루트
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def config_path() -> str:
    # 환경변수 EXAM_STATS_CONFIG 가 있으면 그 경로(예: 공유폴더 \\서버\exam_stats\config.ini)를 우선 사용.
    env = os.environ.get("EXAM_STATS_CONFIG")
    if env:
        return env
    return os.path.join(base_dir(), "config.ini")


def load(path: str | None = None) -> configparser.ConfigParser:
    path = path or config_path()
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"설정 파일을 찾을 수 없습니다: {path}\n"
            "config.ini.sample 을 복사해 config.ini 로 만들고 값을 채워주세요."
        )
    cfg = configparser.ConfigParser()
    cfg.read(path, encoding="utf-8")
    return cfg


def api_settings(cfg: configparser.ConfigParser) -> dict:
    s = cfg["api"]
    return {
        "host": s.get("host"),
        "port": s.getint("port", fallback=80),
        "path": s.get("path", fallback="/REPLACE_WITH_EXAM_LIST_PATH"),
        "page_size": s.getint("page_size", fallback=500),
        "timeout": s.getint("timeout", fallback=30),
    }


def mssql_settings(cfg: configparser.ConfigParser) -> dict:
    s = cfg["mssql"]
    password = s.get("password", fallback="")
    password_enc = s.get("password_enc", fallback="")
    if password_enc:
        from . import security
        try:
            password = security.obf_decrypt(password_enc)
        except Exception:
            password = ""  # 토큰 손상 시 빈 값 → 접속 실패로 드러남
    return {
        "driver": s.get("driver", fallback="ODBC Driver 17 for SQL Server"),
        "server": s.get("server"),
        "database": s.get("database"),
        "trusted_connection": s.get("trusted_connection", fallback="no"),
        "username": s.get("username", fallback=""),
        "password": password,
        "table": s.get("table", fallback="exam_records"),
    }


def collect_settings(cfg: configparser.ConfigParser) -> dict:
    s = cfg["collect"] if cfg.has_section("collect") else {}
    default_target = s.get("default_target", "today") if s else "today"
    return {"default_target": default_target}
