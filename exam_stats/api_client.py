"""검사기록 시스템 검사기록 조회 API 클라이언트.

GET http://[서버 주소]:[포트]/REPLACE_WITH_EXAM_LIST_PATH
응답: {<목록 키>:[...], <전체 건수 키>:N, ...}  — 키 이름은 fields.py / field_map.json
페이징이 있으므로 전체 건수를 다 받을 때까지 순회한다.
"""
import requests

from . import fields as fieldmod


class ExamApiClient:
    def __init__(self, host, port, path, page_size=500, timeout=30):
        self.base_url = f"http://{host}:{port}{path}"
        self.page_size = page_size
        self.timeout = timeout

    def fetch_period(self, date_from, date_to, **filters):
        """기간 내 전체 검사기록을 리스트로 반환.

        date_from, date_to : 'YYYY-MM-DD hh:mm:ss'  (기간검색 필수)
        filters : API 가 지원하는 추가 검색 조건(있으면 그대로 전달)
        """
        all_rows = []
        page = 1
        while True:
            F = fieldmod.get()
            params = {
                F["param_date_from"]: date_from,
                F["param_date_to"]: date_to,
                F["param_page"]: page,
                F["param_page_size"]: self.page_size,
            }
            params.update({k: v for k, v in filters.items() if v})

            resp = requests.get(self.base_url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            payload = resp.json()

            items = payload.get(F["list_key"]) or []
            all_rows.extend(items)

            total = payload.get(F["total_key"], len(all_rows))
            # 이번 페이지가 비었거나 총건수를 다 받았으면 종료
            if not items or len(all_rows) >= total:
                break
            page += 1
        return all_rows
