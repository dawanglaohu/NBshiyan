#!/bin/sh
cd "$(dirname "$0")" || exit 1
exec node "_run/run.js" bridge.py . open --trust-here
