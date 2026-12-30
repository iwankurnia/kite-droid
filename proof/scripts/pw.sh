#!/bin/bash
# pw.sh start|stop: the private, silent PipeWire; its socket is in out/pw
cd "$(dirname "$0")/.."; case $1 in
start) docker rm -f anproof-pw >/dev/null 2>&1; rm -rf out/pw; mkdir -p out/pw; chmod 700 out/pw; docker run -d --name anproof-pw --pull never --network none --cap-drop ALL -v "$PWD/out/pw":/pw -v "$PWD/over/pw":/conf:ro -v "$PWD/out":/out -e XDG_RUNTIME_DIR=/pw -e PIPEWIRE_RUNTIME_DIR=/pw anproof-media sh -c 'PIPEWIRE_CONFIG_DIR=/conf pipewire -c pipewire.conf & sleep .4; exec dbus-run-session wireplumber -p main' >/dev/null; for i in $(seq 40); do docker exec anproof-pw pw-cli ls Node 2>/dev/null | grep -q silent && break; sleep .1; done; docker exec anproof-pw wpctl status | grep -A3 Sinks;;
stop) docker rm -f anproof-pw >/dev/null 2>&1;;
rec) docker exec -d anproof-pw timeout ${3:-20} pw-record -P '{ stream.capture.sink = true }' --target silent-speaker --format s16 --rate 48000 --channels 2 /out/$2;;
esac
