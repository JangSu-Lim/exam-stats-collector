@echo off
chcp 65001 >nul
cd /d %~dp0
set TASKNAME=ExamStats_DailyCollect
echo === 매일 01:00 전날 데이터 자동수집 작업 등록 ===
echo 대상: "%~dp0ExamStats.exe" --collect
schtasks /Create /SC DAILY /ST 01:00 /TN "%TASKNAME%" /TR "\"%~dp0ExamStats.exe\" --collect" /F
if errorlevel 1 (
  echo.
  echo 등록 실패. 이 창을 '관리자 권한으로' 다시 실행하세요.
) else (
  echo.
  echo 등록 완료. (작업 스케줄러 > %TASKNAME% 에서 확인/수정 가능)
  echo 주의: config.ini 의 default_target 이 yesterday 여야 전날치를 받습니다.
)
pause
