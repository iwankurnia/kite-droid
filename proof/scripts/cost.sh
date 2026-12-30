#!/bin/bash
# cost.sh APP "STEPS" AT SECONDS: run an app and weigh it AT seconds after the start
(sleep $3; c=$(docker ps --format '{{.ID}} {{.Image}} {{.Names}}' | grep -v anproof-desk | head -1 | cut -d' ' -f1); docker exec -i $c python3 - $4 $5 < scripts/cost.py) & timeout 30 python3 scripts/try.py $1 "$2" | sed 's/, memory.*//'; wait
