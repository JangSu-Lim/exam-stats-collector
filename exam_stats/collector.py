"""수집기: API 로 기간 데이터를 받아 MSSQL 에 신규 저장."""
import logging
import time
from datetime import date, datetime, timedelta

log = logging.getLogger("exam_stats.collector")


def day_bounds(target: date):
    """해당 날짜 하루치 date_from/date_to 문자열('YYYY-MM-DD hh:mm:ss')."""
    d = target.strftime("%Y-%m-%d")
    return f"{d} 00:00:00", f"{d} 23:59:59"


def resolve_target(default_target: str) -> date:
    today = date.today()
    if str(default_target).lower() == "yesterday":
        return today - timedelta(days=1)
    return today


def collect_range(api, repo, date_from: str, date_to: str) -> tuple[int, int]:
    """기간 수집. (받은 건수, 신규 저장 건수) 반환."""
    log.info("수집 시작: %s ~ %s", date_from, date_to)
    records = api.fetch_period(date_from, date_to)
    inserted = repo.upsert_records(records)
    log.info("수집 완료: 수신 %d건 / 신규 저장 %d건", len(records), inserted)
    return len(records), inserted


def collect_day(api, repo, target: date) -> tuple[int, int]:
    df, dt = day_bounds(target)
    return collect_range(api, repo, df, dt)


def collect_range_by_day(api, repo, start: date, end: date, sleep_sec: float = 1.0,
                         logger=None) -> tuple[int, int]:
    """기간을 '하루씩 끊어' 순차 수집(대량 백필용).

    - 검사기록 시스템 API에 긴 단일 요청 대신 하루 단위 요청을 반복 → 서버 부하·타임아웃 완화.
    - '신규만 저장'이라 중간에 멈춰도 재실행하면 이어진다(이미 받은 날은 건너뜀).
    - sleep_sec: 하루 사이 간격(초). 서버를 더 배려하려면 늘린다.
    """
    logger = logger or log
    total_recv = total_ins = 0
    d = start
    while d <= end:
        recv, ins = collect_day(api, repo, d)
        total_recv += recv
        total_ins += ins
        logger.info("  %s: 수신 %d / 신규 %d", d.isoformat(), recv, ins)
        d = d + timedelta(days=1)
        if d <= end and sleep_sec:
            time.sleep(sleep_sec)
    return total_recv, total_ins
