"""웹뷰(pywebview) 기반 화면.

수집·저장·MSSQL 로직은 그대로 재사용, 표시 계층만 HTML/CSS/JS(자체 포함, 오프라인/exe 대응).
- 실행 시 로그인(부서장 실행 비밀번호)
- 장비 점수 수정은 총괄 비밀번호로 잠금 해제해야 가능
- 비밀번호는 해시로만 MSSQL(app_setting)에 저장. 설정은 main.py --set-launch-pw / --set-admin-pw
"""
import webview
import ctypes
import os
import sys

from . import config as cfgmod
from . import security
from .api_client import ExamApiClient
from .assets import LOGO_DATA_URI
from .collector import collect_day, collect_range
from .database import KEY_ADMIN_PW, KEY_LAUNCH_PW, ExamRepository
from .exporter import export as export_xlsx


# 의사 판별: 이름에 아래 표기(소문자로 비교)가 포함되면 검사자 통계에서 제외. 예: ("(dr",)
_DIRECTOR_MARKERS = ()


def _is_director(name):
    n = (name or "").lower()
    return any(m in n for m in _DIRECTOR_MARKERS)


class Api:
    def __init__(self):
        self._cfg = cfgmod.load()
        self._window = None
        self._admin_unlocked = False
        self._master_unlocked = False

    def _repo(self):
        return ExamRepository(cfgmod.mssql_settings(self._cfg))

    def _api(self):
        return ExamApiClient(**cfgmod.api_settings(self._cfg))

    # --- 인증 -----------------------------------------------------------
    def auth_status(self):
        try:
            with self._repo() as repo:
                launch = repo.get_setting(KEY_LAUNCH_PW)
                admin = repo.get_setting(KEY_ADMIN_PW)
            return {"ok": True, "launch_set": bool(launch), "admin_set": bool(admin)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def verify_launch(self, pw):
        try:
            with self._repo() as repo:
                stored = repo.get_setting(KEY_LAUNCH_PW)
            # 관리자(마스터) 비밀번호는 실행 비번을 잊었을 때의 진입 경로도 겸한다.
            if security.verify(pw, security.MASTER_PW_HASH):
                self._master_unlocked = True
                return {"ok": True, "master": True}
            if not stored:
                return {"ok": True, "unset": True}
            return {"ok": security.verify(pw, stored)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def verify_master(self, pw):
        """관리자 탭 진입. 성공 시에만 비밀번호 설정이 열린다."""
        if security.verify(pw, security.MASTER_PW_HASH):
            self._master_unlocked = True
            return {"ok": True}
        return {"ok": False}

    def set_launch_pw(self, pw):
        return self._set_pw(KEY_LAUNCH_PW, pw)

    def set_admin_pw(self, pw):
        return self._set_pw(KEY_ADMIN_PW, pw)

    def _set_pw(self, key, pw):
        if not self._master_unlocked:
            return {"ok": False, "error": "관리자 인증 후 설정할 수 있습니다."}
        if not pw:
            return {"ok": False, "error": "빈 비밀번호는 설정할 수 없습니다."}
        try:
            with self._repo() as repo:
                repo.set_setting(key, security.make_hash(pw))
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def unlock_admin(self, pw):
        try:
            with self._repo() as repo:
                stored = repo.get_setting(KEY_ADMIN_PW)
            if not stored:
                return {"ok": False, "unset": True}
            if security.verify(pw, stored):
                self._admin_unlocked = True
                return {"ok": True}
            return {"ok": False}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # --- 데이터 ---------------------------------------------------------
    def get_config(self):
        m = cfgmod.mssql_settings(self._cfg)
        a = cfgmod.api_settings(self._cfg)
        return {"server": m["server"], "database": m["database"], "host": a["host"]}

    def query(self, date_from, date_to):
        try:
            with self._repo() as repo:
                repo.ensure_table()
                fine = repo.cross_operator_device_date(date_from, date_to)
                scores = repo.get_scores()
                devices = repo.list_devices()
            # 의사(이름에 _DIRECTOR_MARKERS 표기 포함)는 검사자 통계에서 제외
            fine = [(o, dev, d, c) for (o, dev, d, c) in fine if not _is_director(o)]
            dates = sorted({d for _o, _dev, d, _c in fine})
            return {"ok": True,
                    "rows": [[o, dev, d, c] for (o, dev, d, c) in fine],
                    "devices": devices, "dates": dates, "scores": scores}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def collect_today(self):
        import datetime
        return self._collect(lambda api, repo: collect_day(api, repo, datetime.date.today()))

    def collect_range(self, date_from, date_to):
        return self._collect(
            lambda api, repo: collect_range(api, repo, f"{date_from} 00:00:00", f"{date_to} 23:59:59"))

    def _collect(self, fn):
        try:
            with self._repo() as repo:
                repo.ensure_table()
                received, inserted = fn(self._api(), repo)
            return {"ok": True, "received": received, "inserted": inserted}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def save_score(self, device_name, score):
        if not (self._admin_unlocked or self._master_unlocked):
            return {"ok": False, "error": "점수 수정 권한이 없습니다."}
        try:
            with self._repo() as repo:
                repo.set_score(device_name, int(score))
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def save_scores(self, scores):
        """여러 장비 점수를 한 번에 저장([적용] 버튼용)."""
        if not (self._admin_unlocked or self._master_unlocked):
            return {"ok": False, "error": "점수 수정 권한이 없습니다."}
        try:
            n = 0
            with self._repo() as repo:
                for nm, sc in (scores or {}).items():
                    repo.set_score(nm, int(sc))
                    n += 1
            return {"ok": True, "count": n}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def export_excel(self, mode, date_from, date_to):
        try:
            fname = f"검사통계_{mode}_{date_from}_{date_to}.xlsx"
            res = self._window.create_file_dialog(
                webview.SAVE_DIALOG, save_filename=fname, file_types=("Excel (*.xlsx)",))
            if not res:
                return {"ok": False, "canceled": True}
            path = res[0] if isinstance(res, (list, tuple)) else res
            with self._repo() as repo:
                fine = repo.cross_operator_device_date(date_from, date_to)
                scores = repo.get_scores()
            fine = [(o, dev, d, c) for (o, dev, d, c) in fine
                    if not _is_director(o)]   # 의사 제외
            export_xlsx(path, fine, mode=mode, scores=scores,
                        period_label=f"{date_from} ~ {date_to}")
            return {"ok": True, "path": path}
        except Exception as e:
            return {"ok": False, "error": str(e)}


WINDOW_TITLE = "검사기록 시스템 검사자별 검사통계"


def _resource(name):
    # PyInstaller onefile 로 묶이면 임시 폴더(_MEIPASS)에서, 아니면 파일 옆에서 찾음
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def _set_win_icon(icon_path, title):
    """윈도우 창 핸들에 아이콘을 직접 지정(작업표시줄/제목표시줄).

    pywebview 버전과 무관하게 동작하도록 WM_SETICON 을 직접 보낸다.
    창이 뜰 때까지 잠깐 재시도한 뒤 설정한다.
    """
    if sys.platform != "win32" or not os.path.exists(icon_path):
        return
    import ctypes
    import time
    WM_SETICON = 0x0080
    ICON_SMALL, ICON_BIG = 0, 1
    IMAGE_ICON = 1
    LR_LOADFROMFILE, LR_DEFAULTSIZE = 0x0010, 0x0040
    u = ctypes.windll.user32
    big = u.LoadImageW(None, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
    small = u.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
    hwnd = 0
    for _ in range(60):                       # 최대 ~6초 대기
        hwnd = u.FindWindowW(None, title)
        if hwnd:
            break
        time.sleep(0.1)
    if hwnd:
        if big:
            u.SendMessageW(hwnd, WM_SETICON, ICON_BIG, big)
        if small:
            u.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, small)


def run():
    api = Api()
    html = HTML.replace("__LOGO__", LOGO_DATA_URI)
    icon = _resource("app.ico")

    # WebView2 사용자 데이터 폴더를 '쓰기 가능한 로컬 임시경로'로 지정.
    # 공유폴더(UNC)/권한 없는 위치에 데이터 폴더를 만들려다 실패해 흰 화면 나는 것 방지.
    import tempfile
    udf = os.path.join(tempfile.gettempdir(), "exam_stats_webview2")
    try:
        os.makedirs(udf, exist_ok=True)
    except Exception:
        pass
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = udf   # 런타임이 참고(무해한 보조 장치)

    # 작업표시줄 그룹/아이콘용 AppUserModelID (창 생성 전에)
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("example.exam_stats")
        except Exception:
            pass
        # 창이 뜬 뒤 아이콘을 직접 지정(별도 스레드에서 재시도)
        import threading
        threading.Thread(target=_set_win_icon, args=(icon, WINDOW_TITLE), daemon=True).start()

    window = webview.create_window(
        WINDOW_TITLE, html=html, js_api=api,
        width=1040, height=720, min_size=(820, 560))
    api._window = window

    base = {}
    if os.path.exists(icon):
        base["icon"] = icon
    # 인자 지원이 pywebview 버전마다 달라 단계적으로 폴백:
    #   (icon+storage_path) -> (icon) -> ()
    for kw in (dict(base, storage_path=udf), base, {}):
        try:
            webview.start(**kw)   # 성공하면 창 닫을 때까지 여기서 진행
            break
        except TypeError:
            continue


HTML = r"""
<style>
  :root{ --accent:#7FB2DB; --accent-dark:#0B2E4A; --accent-mid:#1F5F8B; --accent-bg:#E6F0F8; --accent-bg2:#F2F7FB;
         --line:#e3e6e6; --ink:#1c2626; --muted:#6b7676; }
  *{ box-sizing:border-box; }
  body{ margin:0; font-family:"Malgun Gothic","맑은 고딕",system-ui,sans-serif; color:var(--ink);
        background:#f6f8f8; font-size:13px; }

  /* 로그인 */
  #login{ min-height:100vh; display:flex; align-items:center; justify-content:center; background:#eef3f8; }
  .card{ background:#fff; border:1px solid var(--line); border-radius:14px; padding:30px 34px; width:340px;
         text-align:center; box-shadow:0 6px 24px rgba(4,52,44,.08); }
  .card img{ width:66px; height:66px; border-radius:14px; }
  .card h1{ font-size:16px; margin:14px 0 2px; color:var(--accent-dark); }
  .card p{ font-size:12px; color:var(--muted); margin:0 0 18px; }
  .card input{ width:100%; height:38px; border:1px solid var(--line); border-radius:8px; padding:0 12px; font-size:14px; }
  .card button{ width:100%; height:38px; margin-top:12px; border:none; border-radius:8px; background:var(--accent);
                color:var(--accent-dark); font-weight:600; font-size:14px; cursor:pointer; }
  .err{ color:#c0392b; font-size:12px; min-height:16px; margin-top:8px; }

  /* 앱 */
  #app{ display:none; }
  .head{ background:var(--accent); padding:12px 20px; display:flex; align-items:center; gap:12px; }
  .head img{ width:30px; height:30px; border-radius:7px; background:#fff; }
  .head .t{ font-size:16px; font-weight:600; color:var(--accent-dark); }
  .head .s{ font-size:12px; color:var(--accent-mid); }
  .warn{ background:#fff4e5; color:#8a5300; font-size:12px; padding:7px 20px; border-bottom:1px solid #f0d9b5; display:none; }
  .bar{ background:#fff; border-bottom:1px solid var(--line); padding:12px 20px; display:flex; flex-wrap:wrap; align-items:center; gap:12px; }
  label.k{ font-size:12px; color:var(--muted); }
  input[type=date],input[type=number],input[type=password]{ height:32px; border:1px solid var(--line); border-radius:6px; padding:0 8px; font-size:13px; background:#fff; }
  button{ height:32px; border:1px solid var(--line); background:#fff; border-radius:6px; padding:0 12px; font-size:13px; cursor:pointer; color:var(--ink); }
  button:hover{ background:#f2f5f5; }
  button.primary{ background:var(--accent); border-color:var(--accent); color:var(--accent-dark); font-weight:600; }
  .seg{ display:inline-flex; border:1px solid var(--accent); border-radius:6px; overflow:hidden; }
  .seg button{ border:none; border-radius:0; height:30px; }
  .seg button.on{ background:var(--accent); color:var(--accent-dark); font-weight:600; }
  .spacer{ flex:1; }
  .cfg{ display:none; background:#f2f6fa; border-bottom:1px solid var(--line); padding:12px 20px; }
  .cfg .top{ display:flex; align-items:center; gap:10px; margin-bottom:10px; }
  .cfg .msg{ font-size:12px; color:var(--muted); }
  .cfg .row{ display:flex; flex-wrap:wrap; gap:10px 18px; }
  .cfg .it{ display:flex; align-items:center; gap:6px; }
  .cfg .it span{ font-size:12px; color:var(--muted); min-width:70px; }
  .tabs{ display:flex; gap:4px; padding:10px 20px 0; }
  .tabs button{ border:1px solid var(--line); border-bottom:none; border-radius:8px 8px 0 0; height:34px; }
  .tabs button.on{ background:var(--accent-bg); border-color:var(--accent); color:var(--accent-dark); font-weight:600; }
  .wrap{ margin:0 20px; border:1px solid var(--line); border-radius:0 8px 8px 8px; overflow:auto; background:#fff; max-height:calc(100vh - 250px); }
  table{ width:auto; border-collapse:collapse; font-size:13px; }
  th,td{ padding:10px 14px; border-bottom:1px solid var(--line); white-space:nowrap; }
  th{ background:#fafbfb; color:var(--muted); font-weight:600; text-align:right; position:sticky; top:0; z-index:2; }
  th.l,td.l{ text-align:left; position:sticky; left:0; background:#fff; z-index:1; }
  thead th.l{ z-index:3; }
  th.l{ background:#fafbfb; }
  td{ text-align:right; }
  th.sum,td.sum{ background:var(--accent-bg2); color:var(--accent-dark); font-weight:600; }
  th.sum{ background:var(--accent-bg); }
  .exp{ color:var(--accent-mid); cursor:pointer; text-align:center; }
  tr.tot td{ background:#fafbfb; color:var(--muted); font-weight:600; }
  tr.tot td.sum{ background:#d3e4f2; color:var(--accent-dark); }
  tbody tr:not(.tot){ cursor:pointer; }
  tbody tr.sel td, tbody tr.sel td.l, tbody tr.sel td.sum{ background:#FFF2B2; color:#3a2f00; }
  .status{ padding:10px 20px; color:var(--muted); font-size:12px; }
</style>

<div id="login">
  <div class="card">
    <img src="__LOGO__" alt="로고">
    <h1>검사기록 시스템 검사통계</h1>
    <p>부서장 실행 비밀번호를 입력하세요</p>
    <input type="password" id="loginPw" placeholder="실행 비밀번호" autofocus>
    <button id="loginBtn">확인</button>
    <div class="err" id="loginErr"></div>
  </div>
</div>

<div id="app">
  <div class="head">
    <img src="__LOGO__" alt="로고" id="logoImg" title="더블클릭: 관리자 모드 전환" style="cursor:pointer;">
    <div><div class="t">검사기록 시스템 검사자별 검사통계</div></div>
  </div>
  <div class="warn" id="warn"></div>

  <div class="bar">
    <label class="k">기간</label>
    <input type="date" id="from"><span style="color:var(--muted)">~</span><input type="date" id="to">
    <button class="primary" id="btnQuery">통계 조회</button>
    <button id="btnToday" style="display:none;">오늘 수집</button>
    <button id="btnRange" style="display:none;">기간 수집</button>
    <div class="spacer"></div>
    <label class="k">보기</label>
    <div class="seg" id="seg">
      <button data-mode="count" class="on">건수</button>
      <button data-mode="score">점수</button>
    </div>
    <button id="btnCfg">장비 점수 설정</button>
    <button id="btnXlsx">엑셀 내보내기</button>
  </div>

  <div class="cfg" id="cfg">
    <div class="top">
      <button id="btnUnlock">🔒 총괄 잠금 해제</button>
      <input type="password" id="adminPw" placeholder="총괄 비밀번호" style="display:none;width:150px;">
      <button id="btnUnlockOk" style="display:none;">확인</button>
      <button id="btnApply" class="primary" style="display:none;">적용</button>
      <span class="msg" id="cfgMsg">장비별 점수 (점수 보기에서 건수×점수로 환산 · MSSQL 저장, 팀 공용) · 수정은 총괄/관리자만 가능</span>
    </div>
    <div class="row" id="cfgRow"></div>
  </div>

  <div class="tabs" id="tabs">
    <button data-tab="dev" class="on">검사자 × 장비</button>
    <button data-tab="date">검사자 × 일자</button>
    <button data-tab="admin" id="adminTab" style="margin-left:auto;display:none;">🔧 관리자</button>
  </div>
  <div class="wrap" id="wrap"><table id="tbl"></table></div>

  <div id="admin" style="display:none;margin:0 20px;border:1px solid var(--line);border-radius:0 8px 8px 8px;background:#fff;padding:20px;">
    <div id="mLogin">
      <div style="font-size:14px;font-weight:600;color:var(--accent-dark);margin-bottom:4px;">관리자 인증</div>
      <div style="font-size:12px;color:var(--muted);margin-bottom:12px;">비밀번호를 설정하려면 관리자 비밀번호로 로그인하세요.</div>
      <input type="password" id="mPw" placeholder="관리자 비밀번호" style="width:220px;">
      <button id="mBtn" class="primary">로그인</button>
      <div class="err" id="mErr" style="margin-top:8px;"></div>
    </div>
    <div id="mSettings" style="display:none;">
      <div style="font-size:14px;font-weight:600;color:var(--accent-dark);margin-bottom:14px;">🔑 비밀번호 설정</div>
      <div style="display:flex;flex-wrap:wrap;gap:24px;">
        <div style="min-width:280px;">
          <div style="font-size:13px;font-weight:600;margin-bottom:8px;">실행 비밀번호 (부서장)</div>
          <div style="font-size:11px;color:var(--muted);margin-bottom:8px;">프로그램 시작 시 입력하는 비밀번호</div>
          <input type="password" id="setLaunch1" placeholder="새 비밀번호" style="width:100%;margin-bottom:6px;">
          <input type="password" id="setLaunch2" placeholder="새 비밀번호 확인" style="width:100%;margin-bottom:8px;">
          <button id="saveLaunch" class="primary" style="width:100%;">실행 비밀번호 저장</button>
        </div>
        <div style="min-width:280px;">
          <div style="font-size:13px;font-weight:600;margin-bottom:8px;">총괄 비밀번호</div>
          <div style="font-size:11px;color:var(--muted);margin-bottom:8px;">장비 점수 수정 잠금 해제용 비밀번호</div>
          <input type="password" id="setAdmin1" placeholder="새 비밀번호" style="width:100%;margin-bottom:6px;">
          <input type="password" id="setAdmin2" placeholder="새 비밀번호 확인" style="width:100%;margin-bottom:8px;">
          <button id="saveAdmin" class="primary" style="width:100%;">총괄 비밀번호 저장</button>
        </div>
      </div>
      <div class="msg" id="mSetMsg" style="margin-top:14px;font-size:12px;color:var(--muted);"></div>
    </div>
  </div>

  <div class="status" id="status">연결 확인 중...</div>

  <div id="mModal" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:50;align-items:center;justify-content:center;">
    <div class="card" style="width:300px;">
      <div style="font-size:14px;font-weight:600;color:var(--accent-dark);margin-bottom:4px;">관리자 모드 전환</div>
      <div style="font-size:12px;color:var(--muted);margin-bottom:12px;">관리자 비밀번호를 입력하세요.</div>
      <input type="password" id="mModalPw" placeholder="관리자 비밀번호" style="width:100%;">
      <button id="mModalOk" class="primary" style="margin-top:10px;width:100%;height:38px;border:none;border-radius:8px;">확인</button>
      <button id="mModalCancel" style="margin-top:6px;width:100%;height:36px;">취소</button>
      <div class="err" id="mModalErr" style="margin-top:8px;"></div>
    </div>
  </div>
</div>

<script>
var A=null, DATA=null, mode="count", tab="dev", expanded=false, scores={};
var adminUnlocked=false, adminSet=false, masterUnlocked=false;
var selectedOp=null;
function $(id){return document.getElementById(id);}
function iso(d){return d.toISOString().slice(0,10);}
function setStatus(m){ $("status").textContent=m; }
function setCfgMsg(m){ $("cfgMsg").textContent=m; }

function ready(){
  A=window.pywebview.api;
  // 로그인 처리
  $("loginBtn").onclick=doLogin;
  $("loginPw").addEventListener("keydown",function(e){ if(e.key==="Enter") doLogin(); });
  A.auth_status().then(function(s){
    if(!s.ok){ $("loginErr").textContent="DB 연결 오류: "+s.error; return; }
    adminSet=s.admin_set;
    if(!s.launch_set){ enterApp(true); }   // 실행 비번 미설정 → 통과(경고)
    else { $("loginPw").focus(); }
  });
}

function doLogin(){
  var pw=$("loginPw").value;
  $("loginErr").textContent="확인 중...";
  A.verify_launch(pw).then(function(r){
    if(r.ok){ enterApp(!!r.unset, !!r.master); }
    else if(r.error){ $("loginErr").textContent="오류: "+r.error; }
    else { $("loginErr").textContent="실행 비밀번호가 올바르지 않습니다."; $("loginPw").select(); }
  });
}

function enterApp(unset, master){
  $("login").style.display="none";
  $("app").style.display="block";
  if(unset){ var w=$("warn"); w.style.display="block"; w.textContent="⚠ 실행 비밀번호가 설정되지 않았습니다. 관리자가 설정 전까지 누구나 실행할 수 있습니다. (관리자 모드에서 설정)"; }
  wireApp();
  if(master){ applyMaster(); }
  var t=new Date(); $("from").value=iso(t); $("to").value=iso(t);
  A.get_config().then(function(c){ setStatus("연결: "+c.server+" / "+c.database+"  ·  API "+c.host); });
  doQuery();
}

function applyMaster(){
  masterUnlocked=true;
  $("adminTab").style.display="inline-block";   // 관리자 탭
  $("btnToday").style.display="inline-block";    // 수집 버튼은 관리자 모드에서만
  $("btnRange").style.display="inline-block";
  // 관리자 모드는 장비 점수 수정 권한도 함께 가진다.
  if(typeof DATA!=="undefined" && DATA){ buildCfg(DATA.devices); updateCfgControls(); }
}

function wireApp(){
  $("btnQuery").onclick=doQuery;
  $("btnToday").onclick=function(){ collect(A.collect_today()); };
  $("btnRange").onclick=function(){ collect(A.collect_range($("from").value,$("to").value)); };
  $("btnCfg").onclick=function(){ var c=$("cfg"); var open=(c.style.display!=="block"); c.style.display=open?"block":"none"; if(open) updateCfgControls(); };
  $("btnApply").onclick=doApply;
  $("btnXlsx").onclick=doExport;

  $("btnUnlock").onclick=startUnlock;
  $("btnUnlockOk").onclick=doUnlock;
  $("adminPw").addEventListener("keydown",function(e){ if(e.key==="Enter") doUnlock(); });
  document.querySelectorAll("#seg button").forEach(function(b){ b.onclick=function(){
     mode=b.dataset.mode; document.querySelectorAll("#seg button").forEach(function(x){x.classList.toggle("on",x===b);}); render(); }; });
  document.querySelectorAll("#tabs button").forEach(function(b){ b.onclick=function(){
     tab=b.dataset.tab; document.querySelectorAll("#tabs button").forEach(function(x){x.classList.toggle("on",x===b);}); showTab(); }; });

  // 관리자
  $("mBtn").onclick=doMaster;
  $("mPw").addEventListener("keydown",function(e){ if(e.key==="Enter") doMaster(); });
  $("saveLaunch").onclick=function(){ savePw("launch"); };
  $("saveAdmin").onclick=function(){ savePw("admin"); };

  // 로고 더블클릭 → 관리자 모드 전환
  $("logoImg").ondblclick=function(){
    if(masterUnlocked){ setStatus("이미 관리자 모드입니다."); return; }
    $("mModalErr").textContent=""; $("mModalPw").value=""; $("mModal").style.display="flex"; $("mModalPw").focus();
  };
  $("mModalCancel").onclick=function(){ $("mModal").style.display="none"; };
  $("mModalOk").onclick=doModalMaster;
  $("mModalPw").addEventListener("keydown",function(e){ if(e.key==="Enter") doModalMaster(); });
}

function doModalMaster(){
  var pw=$("mModalPw").value; $("mModalErr").textContent="확인 중...";
  A.verify_master(pw).then(function(r){
    if(r.ok){ applyMaster(); $("mModal").style.display="none"; setStatus("관리자 모드로 전환되었습니다."); }
    else { $("mModalErr").textContent="관리자 비밀번호가 올바르지 않습니다."; $("mModalPw").select(); }
  });
}

function showTab(){
  var isAdmin=(tab==="admin");
  $("wrap").style.display=isAdmin?"none":"block";
  $("admin").style.display=isAdmin?"block":"none";
  if(isAdmin){ if(masterUnlocked){ $("mLogin").style.display="none"; $("mSettings").style.display="block"; }
               else { $("mLogin").style.display="block"; $("mSettings").style.display="none"; $("mPw").focus(); } }
  else { render(); }
}

function doMaster(){
  var pw=$("mPw").value; $("mErr").textContent="확인 중...";
  A.verify_master(pw).then(function(r){
    if(r.ok){ masterUnlocked=true; $("mPw").value=""; $("mErr").textContent=""; showTab(); }
    else { $("mErr").textContent="관리자 비밀번호가 올바르지 않습니다."; $("mPw").select(); }
  });
}

function savePw(kind){
  var p1=$(kind==="launch"?"setLaunch1":"setAdmin1").value;
  var p2=$(kind==="launch"?"setLaunch2":"setAdmin2").value;
  var label=(kind==="launch"?"실행(부서장)":"총괄");
  if(!p1){ $("mSetMsg").textContent=label+" 비밀번호를 입력하세요."; return; }
  if(p1!==p2){ $("mSetMsg").textContent=label+" 두 입력이 일치하지 않습니다."; return; }
  var call=(kind==="launch")?A.set_launch_pw(p1):A.set_admin_pw(p1);
  $("mSetMsg").textContent="저장 중...";
  call.then(function(r){
    if(r.ok){
      $("mSetMsg").textContent=label+" 비밀번호를 저장했습니다.";
      $(kind==="launch"?"setLaunch1":"setAdmin1").value="";
      $(kind==="launch"?"setLaunch2":"setAdmin2").value="";
      if(kind==="admin"){ adminSet=true; }
    } else { $("mSetMsg").textContent="저장 실패: "+(r.error||""); }
  });
}

/* 총괄 잠금 해제 */
function startUnlock(){
  if(adminUnlocked){ setCfgMsg("이미 해제됨 — 수정 가능"); return; }
  if(!adminSet){ setCfgMsg("총괄 비밀번호가 설정되지 않았습니다. 관리자가 설정 후 수정 가능합니다. (main.py --set-admin-pw)"); return; }
  $("adminPw").style.display="inline-block"; $("btnUnlockOk").style.display="inline-block"; $("adminPw").focus();
}
function doUnlock(){
  var pw=$("adminPw").value;
  A.unlock_admin(pw).then(function(r){
    if(r.ok){ adminUnlocked=true; $("adminPw").value=""; $("btnUnlock").textContent="🔓 해제됨";
              buildCfg(DATA?DATA.devices:[]); updateCfgControls(); }
    else if(r.unset){ setCfgMsg("총괄 비밀번호가 설정되지 않았습니다. (main.py --set-admin-pw)"); }
    else if(r.error){ setCfgMsg("오류: "+r.error); }
    else { setCfgMsg("총괄 비밀번호가 올바르지 않습니다."); $("adminPw").select(); }
  });
}

function doQuery(){
  setStatus("집계 조회 중...");
  A.query($("from").value,$("to").value).then(function(res){
    if(!res.ok){ setStatus("조회 실패: "+res.error); return; }
    DATA=res; scores=res.scores||{}; buildCfg(res.devices); updateCfgControls(); render();
    var n=res.rows.reduce(function(s,r){return s+r[3];},0);
    setStatus("조회 완료 ("+$("from").value+"~"+$("to").value+") · 총 검사 "+n+"건");
  });
}
function collect(p){
  setStatus("수집 진행 중... (API 호출)");
  p.then(function(res){
    if(!res.ok){ setStatus("수집 실패: "+res.error); return; }
    setStatus("수집 완료 · 수신 "+res.received+"건 / 신규 저장 "+res.inserted+"건");
    doQuery();
  });
}
function doExport(){
  if(!DATA){ setStatus("먼저 [통계 조회]를 해주세요."); return; }
  A.export_excel(mode,$("from").value,$("to").value).then(function(res){
    if(res.canceled){ return; }
    if(!res.ok){ setStatus("내보내기 실패: "+res.error); return; }
    setStatus("엑셀 저장 완료: "+res.path);
  });
}

function w(cnt,dev){ return mode==="score" ? cnt*(scores[dev]==null?1:scores[dev]) : cnt; }
function aggregate(){
  var map={}, cols={};
  DATA.rows.forEach(function(r){
    var op=r[0], dev=r[1], d=r[2], cnt=r[3];
    var col=(tab==="dev")?dev:d; cols[col]=true;
    if(!map[op]) map[op]={};
    map[op][col]=(map[op][col]||0)+w(cnt,dev);
  });
  return {cols:Object.keys(cols).sort(), ops:Object.keys(map).sort(), map:map};
}

function render(){
  if(!DATA){ $("tbl").innerHTML=""; return; }
  var g=aggregate(), showCols=g.cols, devTab=(tab==="dev"), collapse=devTab&&!expanded;
  var head='<thead><tr><th class="l">검사자</th><th class="sum">합계</th>';
  if(devTab){
    if(collapse){ head+='<th class="exp" id="exp">+ 장비별 ('+showCols.length+')</th>'; }
    else{ head+='<th class="exp" id="col">– 접기</th>'; showCols.forEach(function(c){ head+='<th>'+c+'</th>'; }); }
  } else { showCols.forEach(function(c){ head+='<th>'+c+'</th>'; }); }
  head+='</tr></thead>';

  var body='<tbody>', colTot={}, grand=0; showCols.forEach(function(c){colTot[c]=0;});
  g.ops.forEach(function(op){
    var cells=g.map[op], rowTot=0;
    showCols.forEach(function(c){ rowTot+=(cells[c]||0); colTot[c]+=(cells[c]||0); });
    grand+=rowTot;
    body+='<tr data-op="'+op+'"><td class="l">'+op+'</td><td class="sum">'+rowTot+'</td>';
    if(devTab){ if(collapse){ body+='<td></td>'; } else { body+='<td></td>'; showCols.forEach(function(c){ body+='<td>'+(cells[c]||0)+'</td>'; }); } }
    else { showCols.forEach(function(c){ body+='<td>'+(cells[c]||0)+'</td>'; }); }
    body+='</tr>';
  });
  body+='<tr class="tot"><td class="l">합계</td><td class="sum">'+grand+'</td>';
  if(devTab){ if(collapse){ body+='<td></td>'; } else { body+='<td></td>'; showCols.forEach(function(c){ body+='<td>'+colTot[c]+'</td>'; }); } }
  else { showCols.forEach(function(c){ body+='<td>'+colTot[c]+'</td>'; }); }
  body+='</tr></tbody>';
  $("tbl").innerHTML=head+body;
  var e=$("exp"); if(e) e.onclick=function(){ expanded=true; render(); };
  var c=$("col"); if(c) c.onclick=function(){ expanded=false; render(); };
  var rows=$("tbl").querySelectorAll("tbody tr[data-op]");
  rows.forEach(function(tr){ tr.onclick=function(){
    selectedOp=(selectedOp===tr.getAttribute("data-op"))?null:tr.getAttribute("data-op"); applySelection(); }; });
  applySelection();
}

function applySelection(){
  var rows=$("tbl").querySelectorAll("tbody tr[data-op]");
  rows.forEach(function(tr){ tr.classList.toggle("sel", selectedOp!=null && tr.getAttribute("data-op")===selectedOp); });
}

function canEditScores(){ return adminUnlocked || masterUnlocked; }

function buildCfg(devices){
  var row=$("cfgRow"); row.innerHTML="";
  (devices||[]).forEach(function(d){
    var it=document.createElement("div"); it.className="it";
    var sp=document.createElement("span"); sp.textContent=d;
    var inp=document.createElement("input"); inp.type="number"; inp.min="0"; inp.step="1";
    inp.style.width="64px"; inp.value=(scores[d]==null?1:scores[d]);
    inp.disabled=!canEditScores(); inp.dataset.dev=d;
    it.appendChild(sp); it.appendChild(inp); row.appendChild(it);
  });
}

function updateCfgControls(){
  var can=canEditScores();
  $("btnApply").style.display=can?"inline-block":"none";
  $("btnUnlock").style.display=can?"none":"inline-block";
  if(can){
    $("adminPw").style.display="none"; $("btnUnlockOk").style.display="none";
    setCfgMsg((masterUnlocked?"관리자 모드":"총괄 해제됨")+" — 점수를 수정하고 [적용]을 누르세요.");
  } else {
    setCfgMsg("장비 점수 수정은 총괄 잠금 해제 또는 관리자 모드에서 가능합니다.");
  }
  var inputs=document.querySelectorAll("#cfgRow input");
  for(var i=0;i<inputs.length;i++){ inputs[i].disabled=!can; }
}

function doApply(){
  if(!canEditScores()){ setCfgMsg("수정 권한이 없습니다."); return; }
  var inputs=document.querySelectorAll("#cfgRow input"), obj={};
  for(var i=0;i<inputs.length;i++){ obj[inputs[i].dataset.dev]=Math.max(0,parseInt(inputs[i].value||"0",10)); }
  setCfgMsg("적용 중...");
  A.save_scores(obj).then(function(res){
    if(!res.ok){ setCfgMsg("적용 실패: "+res.error); return; }
    scores=obj; if(mode==="score") render();
    setCfgMsg("적용되었습니다 ("+res.count+"개 장비).");
  });
}

window.addEventListener("pywebviewready", ready);
</script>
"""