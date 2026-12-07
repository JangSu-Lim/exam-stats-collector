# exam-stats-collector — 검사자별 검사통계

검사기록 시스템 API에서 검사 기록을 받아 **MSSQL에 신규만 누적 저장**하고,
기간을 지정해 **검사자×장비 / 검사자×일자** 통계를 **건수·점수 두 버전**으로 보여주는 Windows 프로그램입니다(웹뷰 UI).

![예시 화면 (가짜 데이터)](docs/example_stats.png)

## 구조

```
exam-stats-collector/
├─ main.py                 진입점 (화면 / --collect 수집 / 비밀번호 설정)
├─ config.ini.sample       설정 견본 → config.ini 로 복사해 사용
├─ field_map.example.json  API 필드 이름 매핑 견본 → field_map.json 으로 복사해 사용
├─ requirements.txt
├─ build.bat               PyInstaller 로 exe 빌드
├─ ExamStats.spec / ExamStats_debug.spec   PyInstaller 설정(일반 / 콘솔 표시 디버그)
├─ install_task.bat        매일 01:00 자동 수집 작업 등록
├─ run_collect.bat         수집만 실행
└─ exam_stats/
   ├─ api_client.py        API 호출(페이징 자동 순회)
   ├─ fields.py            API 요청·응답 필드 이름 매핑(기본값 = 일반 이름)
   ├─ database.py          MSSQL 저장·집계 + 장비 점수·설정 테이블 (중복 방지)
   ├─ collector.py         수집 로직(하루 단위 분할)
   ├─ statistics.py        건수/점수 집계·피벗 (DB 비의존)
   ├─ exporter.py          엑셀(.xlsx) 내보내기
   ├─ security.py          비밀번호 해시·DB 비밀번호 난독화
   ├─ webui.py             웹뷰 화면 (pywebview + 자체 포함 HTML/JS)
   ├─ assets.py            내장 로고(일반 아이콘)
   └─ config.py            설정 로더
```

## 화면 기능

- **실행 로그인**: 시작 시 실행 비밀번호 입력. 미설정이면 경고 배너와 함께 열림.
- **검사자 / 합계 / 장비 목록** 순서. 장비 목록은 기본 접힘, `+ 장비별`로 펼침.
- **건수 / 점수 토글**: 점수 = 건수 × 장비별 가중치. 검사자×일자 보기도 점수 모드에서 가중치 반영.
- **장비 점수 설정(총괄 잠금)**: 총괄 비밀번호를 입력해야 수정 가능. 값은 MSSQL `exam_device_score`에 저장(팀 공용). 미설정 장비는 1점.
- **엑셀 내보내기**: 현재 보기 기준으로 검사자×장비 / 검사자×일자 두 시트 저장.
- **검사자 제외**: `exam_stats/webui.py`의 `_DIRECTOR_MARKERS`에 이름 표기(예: `("(dr",)`)를 넣으면 그 표기가 이름에 포함된 사람을 검사자 통계에서 뺍니다. 기본값은 비어 있음(제외 없음).

## 동작 개요

- **수집**: 검사 고유번호(`record_id`)를 기본키로 두고 신규만 INSERT → 매일 돌려도 중복이 쌓이지 않음.
- **집계**: 검사자×장비×일자 단위로 조회한 뒤 화면에서 건수/점수·두 보기로 즉시 다시 계산(점수를 바꿔도 재조회 불필요).
- **조회는 읽기 전용**: [통계 조회]는 SELECT만 하고 DB를 바꾸지 않음. 한 번 수집된 기록은 재수집해도 덮어쓰지 않음.

## 1. 사전 준비

1. Python 3.10+ (exe로 배포하면 대상 PC엔 불필요)
2. MS SQL Server ODBC Driver (예: ODBC Driver 17 for SQL Server)
3. WebView2 런타임 (Windows 10/11 기본 내장)
4. MSSQL에 DB 생성. 테이블(`exam_records`, `exam_device_score`, `app_setting`)은 프로그램이 자동 생성

## 2. 설치·설정

```bat
pip install -r requirements.txt
copy config.ini.sample config.ini
```

| 섹션 | 키 | 설명 |
|---|---|---|
| `[api]` | `host`, `port`(기본 80), `path`, `page_size`, `timeout` | 검사기록 시스템 API 주소·포트·경로·페이지 크기 |
| `[mssql]` | `driver`, `server`, `database`, `trusted_connection`, `username`, `password` 또는 `password_enc`, `table` | 저장용 MSSQL |
| `[collect]` | `default_target` | `today` / `yesterday` (자동수집이면 `yesterday`) |

환경변수 `EXAM_STATS_CONFIG`에 경로를 지정하면 그 `config.ini`를 우선 사용합니다(예: 잠긴 공유폴더의 중앙 설정).

## 2-1. API 필드 이름 매핑 (사용하는 검사기록 시스템에 맞추기)

API의 요청 파라미터·응답 필드 이름은 코드에 고정돼 있지 않고 `exam_stats/fields.py`의 매핑으로 읽습니다.
공개본 기본값은 아래 일반 이름이므로, 실제 시스템에 연결하려면 이름을 맞춰야 합니다.

1. `field_map.example.json`을 `config.ini`와 같은 폴더에 `field_map.json`으로 복사합니다(`EXAM_STATS_CONFIG`를 쓰면 그 config.ini가 있는 폴더).
2. 바꿀 키의 값만 실제 이름으로 고치고, 나머지 키는 지워도 됩니다(기본값 사용).
   ```json
   {
     "record_id": "EXAM_SEQ",
     "device_name": "EQUIP_NAME",
     "list_key": "rows",
     "param_page_size": "limit"
   }
   ```
3. 키 이름을 잘못 쓰면 `알 수 없는 키` 오류로 멈춥니다(조용히 무시하지 않음).

| 키 | 기본값 | 의미 |
|---|---|---|
| `record_id` | `record_id` | 검사 고유번호(중복 방지 기준) |
| `operator_id` / `operator_name` | `operator_id` / `operator_name` | 검사자 ID / 이름 |
| `device_id` / `device_name` | `device_id` / `device_name` | 장비 ID / 이름(장비 점수 기준) |
| `exam_date` | `exam_date` | 검사일(`YYYY-MM-DD` 또는 날짜+시각) |
| `patient_no` | `patient_no` | 환자번호 |
| `list_key` / `total_key` | `items` / `total` | 응답에서 기록 목록 / 전체 건수가 들어 있는 키 |
| `param_date_from` / `param_date_to` | `date_from` / `date_to` | 기간 검색 파라미터(`YYYY-MM-DD hh:mm:ss`) |
| `param_page` / `param_page_size` | `page` / `page_size` | 페이지 번호 / 페이지 크기 파라미터 |

포트는 `config.ini`의 `[api] port`로 지정합니다(미지정 시 80). `field_map.json`에는 실제 시스템 구조가 들어가므로 `.gitignore`에 포함돼 있습니다.

## 3. 실행

```bat
python main.py                                   :: 웹뷰 화면(조회/수집/점수/엑셀)
python main.py --collect                         :: 화면 없이 수집만 (스케줄러용)
python main.py --collect --date 2026-03-12
python main.py --collect --from 2026-03-01 --to 2026-03-31 --sleep 3   :: 하루 단위 분할 수집, 하루 사이 3초 대기
```

수집 로그는 실행 폴더의 `collect.log`에 남습니다.

## 4. 비밀번호(권한)

권한은 3단계입니다. **관리자(마스터)**가 실행·총괄 비밀번호를 설정하고, **실행** 비밀번호로 프로그램을 열고, **총괄** 비밀번호로 장비 점수를 수정합니다.

1. **관리자 비밀번호 정하기** — 소스에는 해시만 넣습니다. 공개본은 자리표시자라 이 단계 전에는 관리자 로그인이 되지 않습니다.
   ```bat
   python -c "from exam_stats.security import make_hash; print(make_hash('새 관리자 비밀번호'))"
   ```
   출력된 `salt$hash` 값을 `exam_stats/security.py`의 `MASTER_PW_HASH`에 넣습니다.
2. **실행·총괄 비밀번호** — 프로그램의 `🔧 관리자` 탭에서 관리자 비밀번호로 로그인해 설정하거나, 명령줄로 설정합니다.
   ```bat
   python main.py --set-launch-pw
   python main.py --set-admin-pw
   ```
   해시로만 MSSQL `app_setting`에 저장되며 팀 공용입니다.
3. **DB 비밀번호 난독화(선택)** — `exam_stats/security.py`의 `_OBF_KEY`를 정한 뒤
   ```bat
   python main.py --encrypt-pw
   ```
   출력된 `password_enc = ...`를 `config.ini`의 `[mssql]`에 넣고 `password` 줄을 지웁니다.
   난독화는 메모장으로 바로 읽히지 않게 하는 수준이며 강력한 암호화가 아닙니다.

## 5. 매일 자동 수집

1. `config.ini`의 `[collect] default_target = yesterday`
2. 빌드된 `dist\` 폴더에서 `install_task.bat`를 관리자 권한으로 실행 → 매일 01:00 `ExamStats.exe --collect` 작업 등록(`ExamStats_DailyCollect`)
3. 그 PC에서 API와 MSSQL에 접속 가능해야 합니다. 자동수집은 항상 켜진 PC 한 곳에서만 돌리고, 나머지 PC는 조회 전용으로 쓰는 구성을 권장합니다.

## 6. exe 빌드·배포

```bat
build.bat        :: 의존성 설치 → dist\ExamStats.exe
```

- 각 PC에는 ODBC Driver와 WebView2 런타임이 필요합니다. 로고·화면은 exe에 내장됩니다.
- 아이콘을 넣으려면 `app.ico`를 두고 `build.bat`의 PyInstaller 명령에 `--icon app.ico --add-data "app.ico;."`를 추가합니다.
- `config.ini`는 exe와 함께 배포하지 말고, 중앙 공유폴더 + `EXAM_STATS_CONFIG`를 쓰는 것을 권장합니다.

> 한계: 조회 전용 SQL 계정이 없는 환경에서는 조회 PC도 같은 계정 정보를 씁니다. 위 조치는 접속정보가 PC마다 평문으로 흩어지는 것을 막는 수준이며, DB 차원의 읽기 전용 제한이 필요하면 조회 전용 계정이나 서버측 조회 API가 필요합니다.

## 참고

- 장비 점수는 장비 이름(`device_name`) 기준입니다. 이름이 유일하다는 전제입니다.
- 새 지표는 `database.cross_operator_device_date` 결과를 `statistics`의 집계 함수에 넣어 보기만 추가하면 됩니다.

## 설계 노트

설계 판단(결정 / 대안 / 선택과 이유 / 트레이드오프 / 검증 / 처음엔 몰랐던 것)은 [docs/DESIGN_NOTES.md](docs/DESIGN_NOTES.md) 에 정리했다. 변경 이력은 [CHANGELOG.md](CHANGELOG.md).
