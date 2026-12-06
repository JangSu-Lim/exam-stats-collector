@echo off
cd /d %~dp0
REM config.ini [collect] default_target = yesterday 이면 전날 데이터를 수집
ExamStats.exe --collect
