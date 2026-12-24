@echo off
cd /d "%~dp0"
call claude --model fable --permission-mode auto --continue
pause
