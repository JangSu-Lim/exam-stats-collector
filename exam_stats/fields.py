"""검사기록 시스템 API 필드 이름 매핑.

API 요청 파라미터·응답 필드 이름을 코드에서 분리한다. 기본값은 일반 이름이며,
사용하는 검사기록 시스템에 맞추려면 config.ini 와 같은 폴더의 field_map.json 에
바꿀 키만 적는다. 예) {"device_name": "실제_장비명_필드", "list_key": "rows"}
'_' 로 시작하는 키는 설명용으로 무시한다.
"""
import json
import os

FIELD_DEFAULT = {
    # 응답 한 건(검사 기록)의 필드
    "record_id": "record_id",          # 검사 고유번호(중복 방지 키)
    "operator_id": "operator_id",      # 검사자 ID
    "operator_name": "operator_name",  # 검사자 이름
    "device_id": "device_id",          # 장비 ID
    "device_name": "device_name",      # 장비 이름(점수 기준)
    "exam_date": "exam_date",          # 검사일('YYYY-MM-DD' 또는 날짜+시각)
    "patient_no": "patient_no",        # 환자번호
    # 응답 묶음
    "list_key": "items",               # 기록 목록이 들어 있는 키
    "total_key": "total",              # 전체 건수 키
    # 요청 파라미터
    "param_date_from": "date_from",
    "param_date_to": "date_to",
    "param_page": "page",
    "param_page_size": "page_size",
}

_cache = None


def field_map_path() -> str:
    from .config import config_path
    return os.path.join(os.path.dirname(os.path.abspath(config_path())), "field_map.json")


def load(path: str | None = None) -> dict:
    fields = dict(FIELD_DEFAULT)
    path = path or field_map_path()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            custom = json.load(f)
        unknown = sorted(k for k in custom if k not in FIELD_DEFAULT and not k.startswith("_"))
        if unknown:
            raise KeyError(f"field_map.json 에 알 수 없는 키: {unknown}")
        fields.update({k: v for k, v in custom.items() if not k.startswith("_")})
    return fields


def get() -> dict:
    global _cache
    if _cache is None:
        _cache = load()
    return _cache
