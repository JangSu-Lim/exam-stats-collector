"""MSSQL 저장·집계 계층.

- 검사기록 테이블 생성(없으면)
- 검사 고유번호(record_id) 기준 '신규만' 저장(중복 방지)
- 검사자 × 장비 × 일자 세밀 집계 (건수/점수 두 버전을 화면단에서 계산)
- 장비별 점수(가중치) 테이블 (팀 공용, MSSQL 저장)
"""
from datetime import datetime, timedelta
from . import fields as fieldmod

try:
    import pyodbc  # 윈도우 + ODBC Driver 필요
except ImportError:  # 개발/테스트 환경에서 없을 수 있음
    pyodbc = None


_DT_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y/%m/%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y%m%d%H%M%S",
    "%Y-%m-%d",
)

SCORE_TABLE = "exam_device_score"
SETTING_TABLE = "app_setting"

# 설정 키
KEY_LAUNCH_PW = "launch_pw_hash"   # 실행 비밀번호(부서장)
KEY_ADMIN_PW = "admin_pw_hash"     # 총괄 비밀번호(장비점수 수정)


def parse_dt(value):
    """API 가 주는 검사일 문자열을 datetime 으로. 실패하면 None.

    검사일 필드는 날짜만('2026-03-21') 오는 경우가 많다(시각은 별도 필드).
    현재 집계는 날짜 단위라 날짜만으로 충분하다.
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    s = str(value).strip()
    if not s:
        return None
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def build_conn_str(m: dict) -> str:
    trusted = str(m.get("trusted_connection", "no")).lower() in ("yes", "true", "1")
    head = f"DRIVER={{{m['driver']}}};SERVER={m['server']};DATABASE={m['database']};"
    if trusted:
        return head + "Trusted_Connection=yes;"
    return head + f"UID={m['username']};PWD={m['password']};"


class ExamRepository:
    def __init__(self, mssql_settings: dict):
        if pyodbc is None:
            raise RuntimeError(
                "pyodbc 가 설치되어 있지 않습니다. `pip install pyodbc` 후 "
                "MS SQL Server ODBC Driver 를 설치하세요."
            )
        self.table = mssql_settings["table"]
        self.conn = pyodbc.connect(build_conn_str(mssql_settings), autocommit=False)

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # --- 스키마 ---------------------------------------------------------
    def ensure_table(self):
        cur = self.conn.cursor()
        cur.execute(f"""
        IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='{self.table}' AND xtype='U')
        CREATE TABLE {self.table} (
            record_id          NVARCHAR(64)  NOT NULL PRIMARY KEY,
            operator_id        NVARCHAR(64),
            operator_name      NVARCHAR(100),
            device_id          NVARCHAR(64),
            device_name        NVARCHAR(200),
            exam_date          DATETIME,
            patient_no         NVARCHAR(64),
            collected_at       DATETIME DEFAULT GETDATE()
        );
        """)
        self.conn.commit()

    def ensure_score_table(self):
        cur = self.conn.cursor()
        cur.execute(f"""
        IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='{SCORE_TABLE}' AND xtype='U')
        CREATE TABLE {SCORE_TABLE} (
            device_name      NVARCHAR(200) NOT NULL PRIMARY KEY,
            score            INT NOT NULL DEFAULT 1,
            updated_at       DATETIME DEFAULT GETDATE()
        );
        """)
        self.conn.commit()

    # --- 신규 저장(중복 방지) ------------------------------------------
    def _existing_ids(self, ids):
        found = set()
        cur = self.conn.cursor()
        for i in range(0, len(ids), 900):
            chunk = ids[i:i + 900]
            placeholders = ",".join("?" * len(chunk))
            cur.execute(
                f"SELECT record_id FROM {self.table} "
                f"WHERE record_id IN ({placeholders})",
                chunk,
            )
            found.update(r[0] for r in cur.fetchall())
        return found

    def upsert_records(self, records: list) -> int:
        F = fieldmod.get()
        clean = [r for r in records if r.get(F["record_id"])]
        if not clean:
            return 0
        ids = [str(r[F["record_id"]]) for r in clean]
        existing = self._existing_ids(ids)
        rows = []
        for r in clean:
            rid = str(r[F["record_id"]])
            if rid in existing:
                continue
            rows.append((
                rid, r.get(F["operator_id"]), r.get(F["operator_name"]),
                r.get(F["device_id"]), r.get(F["device_name"]),
                parse_dt(r.get(F["exam_date"])), r.get(F["patient_no"]),
            ))
        if not rows:
            return 0
        cur = self.conn.cursor()
        cur.fast_executemany = True
        cur.executemany(
            f"INSERT INTO {self.table} "
            f"(record_id, operator_id, operator_name, device_id, "
            f" device_name, exam_date, patient_no) VALUES (?,?,?,?,?,?,?)",
            rows,
        )
        self.conn.commit()
        return len(rows)

    # --- 세밀 집계 (검사자 × 장비 × 일자) ------------------------------
    def _bounds(self, date_from: str, date_to: str):
        start = datetime.strptime(date_from, "%Y-%m-%d")
        end = datetime.strptime(date_to, "%Y-%m-%d") + timedelta(days=1)
        return start, end

    def cross_operator_device_date(self, date_from: str, date_to: str):
        """[(operator_name, device_name, 'YYYY-MM-DD', cnt), ...]

        가장 세밀한 단위. 화면단에서 검사자×장비 / 검사자×일자,
        건수/점수 어느 조합으로도 즉시 재집계할 수 있다.
        """
        start, end = self._bounds(date_from, date_to)
        cur = self.conn.cursor()
        cur.execute(
            f"""
            SELECT ISNULL(operator_name, N'(미상)') AS op,
                   ISNULL(device_name, N'(미상)') AS dev,
                   CONVERT(varchar(10), exam_date, 23) AS d,
                   COUNT(*) AS cnt
            FROM {self.table}
            WHERE exam_date >= ? AND exam_date < ?
            GROUP BY operator_name, device_name, CONVERT(varchar(10), exam_date, 23)
            """,
            start, end,
        )
        return [(r[0], r[1], r[2], int(r[3])) for r in cur.fetchall()]

    def list_devices(self):
        cur = self.conn.cursor()
        cur.execute(
            f"SELECT DISTINCT ISNULL(device_name, N'(미상)') FROM {self.table} "
            f"ORDER BY 1"
        )
        return [r[0] for r in cur.fetchall()]

    # --- 장비별 점수 ----------------------------------------------------
    def get_scores(self) -> dict:
        self.ensure_score_table()
        cur = self.conn.cursor()
        cur.execute(f"SELECT device_name, score FROM {SCORE_TABLE}")
        return {r[0]: int(r[1]) for r in cur.fetchall()}

    def set_score(self, device_name: str, score: int):
        self.ensure_score_table()
        cur = self.conn.cursor()
        cur.execute(
            f"""
            MERGE {SCORE_TABLE} AS t
            USING (SELECT ? AS nm, ? AS sc) AS s
            ON t.device_name = s.nm
            WHEN MATCHED THEN UPDATE SET score = s.sc, updated_at = GETDATE()
            WHEN NOT MATCHED THEN INSERT (device_name, score) VALUES (s.nm, s.sc);
            """,
            device_name, int(score),
        )
        self.conn.commit()

    # --- 앱 설정 / 비밀번호(해시) --------------------------------------
    def ensure_setting_table(self):
        cur = self.conn.cursor()
        cur.execute(f"""
        IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='{SETTING_TABLE}' AND xtype='U')
        CREATE TABLE {SETTING_TABLE} (
            setting_key   NVARCHAR(64) NOT NULL PRIMARY KEY,
            setting_value NVARCHAR(400),
            updated_at    DATETIME DEFAULT GETDATE()
        );
        """)
        self.conn.commit()

    def get_setting(self, key: str):
        self.ensure_setting_table()
        cur = self.conn.cursor()
        cur.execute(
            f"SELECT setting_value FROM {SETTING_TABLE} WHERE setting_key = ?", key)
        row = cur.fetchone()
        return row[0] if row else None

    def set_setting(self, key: str, value: str):
        self.ensure_setting_table()
        cur = self.conn.cursor()
        cur.execute(
            f"""
            MERGE {SETTING_TABLE} AS t
            USING (SELECT ? AS k, ? AS v) AS s
            ON t.setting_key = s.k
            WHEN MATCHED THEN UPDATE SET setting_value = s.v, updated_at = GETDATE()
            WHEN NOT MATCHED THEN INSERT (setting_key, setting_value) VALUES (s.k, s.v);
            """,
            key, value,
        )
        self.conn.commit()
