#!/bin/bash
W="$(cd "$(dirname "$0")/.." && pwd)"
# Build both halves: make.sh
docker run --rm --pull never --network none -v "$W":/w docker.io/library/kite-tests:51612d48f0bc sh /w/scripts/cc.sh & docker run --rm --pull never --network none -v "$W":/w anproof-tools bash /w/scripts/build.sh; wait
