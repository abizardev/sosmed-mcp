#!/bin/sh
cd /home/uchita/socwarm || exit 1
exec .venv/bin/python -m socwarm.server
