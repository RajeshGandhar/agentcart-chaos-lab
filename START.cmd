@echo off
cd /d "%~dp0"
if not exist .git git init
call claude --model fable --permission-mode auto "/goal Build the project described in SPEC.md, following CLAUDE.md. The goal is met only when a fresh run of python verify.py is shown in this conversation, exits 0 and prints every acceptance check from SPEC.md with its measured number, all files listed under Finished in CLAUDE.md exist, and git status is clean. If a check truly cannot pass, the goal is also met when REPORT.md explains that check with evidence and every other check passes. Or stop after 150 turns."
pause
