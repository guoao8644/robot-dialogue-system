@echo off
rem Windows 起動スクリプト（.venv があれば自動で使用）
cd /d %~dp0
if exist .venv\Scripts\python.exe (
    .venv\Scripts\python.exe main.py %*
) else (
    python main.py %*
)
