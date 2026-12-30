#!/bin/bash
# round.sh OUTPUT ID...: every app once, two at a time, without a network
o=$1; shift; STEPS="1200 shot;3000 shot" NOBUILD=1 bash scripts/go.sh "$@" | grep window | sort > $o; cp out/sheet.png ${o%.txt}.png
