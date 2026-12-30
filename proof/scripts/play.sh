#!/bin/bash
# play.sh APP "TRY STEPS" ANSWER...: run an app and the made-up person together
i=$1; s=$2; shift 2; bash scripts/desk.sh do env CHIP="$CHIP" LIST="${LIST:-1700 330}" LOOK="${LOOK:-1.0}" SHOT="${SHOT:-q}" python3 /s/answer.py "$@" > out/answers.txt 2>&1 & timeout ${LIMIT:-60} python3 scripts/try.py $i "$s"; [ $# -gt 0 ] && kill %1 2>/dev/null; cat out/answers.txt
