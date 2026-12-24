#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1
[ -d .git ] || git init
exec claude --model fable --permission-mode auto "$(cat GOAL.txt)"
