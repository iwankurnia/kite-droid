#!/bin/bash
# beep.sh: the test screen's own sound test into the silent speaker, recorded there and checked
bash scripts/pw.sh rec beep.raw ${2:-7}; SENSES=1 python3 scripts/stage.py Lab "${1:-4000 shot}"; sleep 1; python3 scripts/heard.py out/beep.raw
