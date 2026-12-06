@echo off
chcp 65001 >nul
cd /d %~dp0
echo === ExamStats 빌드 ===
echo [1/4] 의존성 설치...
python -m pip install -r requirements.txt
python -m pip install pyinstaller
echo [2/4] 이전 빌드 정리...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist ExamStats.spec del /q ExamStats.spec
echo [3/4] exe 빌드...
pyinstaller --noconfirm --clean --onefile --windowed --name ExamStats ^
  --paths . --collect-submodules exam_stats ^
  --hidden-import webview.platforms.edgechromium main.py
if errorlevel 1 ( echo 빌드 실패 & pause & exit /b 1 )
echo [4/4] 완료.
echo.
echo dist\ExamStats.exe 생성됨.
echo [중요] config.ini 는 exe 와 함께 배포하지 마세요(공유폴더+EXAM_STATS_CONFIG 사용).
echo   업데이트: 공유폴더의 ExamStats.exe 만 교체하면 각 PC가 다음 실행 때 최신본 사용.
pause