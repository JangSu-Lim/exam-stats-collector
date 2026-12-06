"""진입점.

용도 1) 그냥 실행           -> GUI 창 (조회/수집)
용도 2) --collect          -> 화면 없이 수집만 (윈도우 작업 스케줄러 등록용)
        --collect --date 2026-07-25
        --collect --from 2026-07-01 --to 2026-07-25
"""
import argparse
import logging
import os
import sys
from datetime import date

from exam_stats import config as cfgmod
from exam_stats.api_client import ExamApiClient
from exam_stats.collector import (collect_day, collect_range_by_day,
                                   resolve_target)
from exam_stats.database import ExamRepository


def _setup_logging():
    logfile = os.path.join(cfgmod.base_dir(), "collect.log")
    handlers = [logging.FileHandler(logfile, encoding="utf-8")]
    # 배포 exe(--windowed)에서는 콘솔이 없어 sys.stdout 이 None 일 수 있음
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=handlers,
    )


def run_collect(args):
    _setup_logging()
    log = logging.getLogger("exam_stats.main")
    try:
        cfg = cfgmod.load()
        api = ExamApiClient(**cfgmod.api_settings(cfg))
        with ExamRepository(cfgmod.mssql_settings(cfg)) as repo:
            repo.ensure_table()
            if args.date:
                received, inserted = collect_day(api, repo, date.fromisoformat(args.date))
            elif args.date_from and args.date_to:
                log.info("== 백필 시작(하루 단위): %s ~ %s ==", args.date_from, args.date_to)
                received, inserted = collect_range_by_day(
                    api, repo,
                    date.fromisoformat(args.date_from),
                    date.fromisoformat(args.date_to),
                    sleep_sec=args.sleep, logger=log,
                )
            else:
                target = resolve_target(cfgmod.collect_settings(cfg)["default_target"])
                received, inserted = collect_day(api, repo, target)
        log.info("== 수집 종료 · 수신 %d / 신규 %d ==", received, inserted)
        return 0
    except Exception:
        log.exception("수집 중 오류")
        return 1


def run_set_password(key, label):
    """비밀번호를 화면 입력받아 해시로 MSSQL(app_setting)에 저장."""
    import getpass
    from exam_stats import security
    from exam_stats.database import ExamRepository
    pw1 = getpass.getpass(f"{label} 새 비밀번호: ")
    if not pw1:
        print("빈 비밀번호는 설정할 수 없습니다.")
        return 1
    pw2 = getpass.getpass(f"{label} 확인: ")
    if pw1 != pw2:
        print("두 입력이 일치하지 않습니다.")
        return 1
    try:
        cfg = cfgmod.load()
        with ExamRepository(cfgmod.mssql_settings(cfg)) as repo:
            repo.set_setting(key, security.make_hash(pw1))
        print(f"{label} 비밀번호를 설정했습니다.")
        return 0
    except Exception as e:
        print("설정 실패:", e)
        return 1


def run_encrypt_pw():
    """DB 비밀번호를 난독화 토큰으로 변환해 출력(config 의 password_enc 에 붙여넣기용)."""
    import getpass
    from exam_stats import security
    pw = getpass.getpass("암호화할 DB 비밀번호: ")
    if not pw:
        print("빈 값은 처리하지 않습니다.")
        return 1
    print()
    print("아래 줄을 config.ini 의 [mssql] 에 넣고, 기존 'password = ...' 줄은 지우세요:")
    print("password_enc = " + security.obf_encrypt(pw))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="검사기록 시스템 검사통계")
    parser.add_argument("--collect", action="store_true", help="화면 없이 수집만 실행")
    parser.add_argument("--date", help="수집 대상 하루 (YYYY-MM-DD)")
    parser.add_argument("--from", dest="date_from", help="수집 시작일 (YYYY-MM-DD)")
    parser.add_argument("--to", dest="date_to", help="수집 종료일 (YYYY-MM-DD)")
    parser.add_argument("--sleep", type=float, default=1.0,
                        help="기간 백필 시 하루 사이 간격(초, 기본 1.0)")
    parser.add_argument("--set-launch-pw", action="store_true", help="실행(부서장) 비밀번호 설정")
    parser.add_argument("--set-admin-pw", action="store_true", help="총괄(장비점수 수정) 비밀번호 설정")
    parser.add_argument("--encrypt-pw", action="store_true", help="DB 비밀번호를 암호화 토큰으로 변환")
    args = parser.parse_args(argv)

    if args.encrypt_pw:
        return run_encrypt_pw()

    from exam_stats.database import KEY_ADMIN_PW, KEY_LAUNCH_PW
    if args.set_launch_pw:
        return run_set_password(KEY_LAUNCH_PW, "실행(부서장)")
    if args.set_admin_pw:
        return run_set_password(KEY_ADMIN_PW, "총괄")

    if args.collect:
        return run_collect(args)

    # 화면(webview)은 이때만 임포트 (headless 수집 시 불필요)
    from exam_stats.webui import run
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
