#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -x "./engine/skleyka" ]; then
    exec ./engine/skleyka serve --library "$PWD/projects"
fi
exec /usr/bin/python3 editor.py serve --library "$PWD/projects"
