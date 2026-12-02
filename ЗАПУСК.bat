@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Не найдено окружение .venv. Сначала выполните установку по README.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" manage.py runserver
pause
