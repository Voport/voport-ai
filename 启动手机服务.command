#!/bin/zsh
cd "$(dirname "$0")"
exec ./.venv/bin/python -u host/mobile_server.py
