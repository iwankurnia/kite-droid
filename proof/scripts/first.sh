#!/bin/bash
# Show the first fatal or error lines of a run
N=0 bash /s/ap.sh "$@" >/tmp/a 2>&1; grep -v "^---" /tmp/a | head -${H:-40}; echo "--- first errors"; grep -E "^[EF] |Exception|Caused" /tmp/log | grep -vE "DEBUG|crash_dump|tombstoned|cutils-trace|\| " | head -${N:-14} | cut -c1-420; tail -3 /tmp/e | cut -c1-300
cp /tmp/log /out/log; cp /tmp/o /out/o; cp /tmp/e /out/e
