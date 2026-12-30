#!/bin/bash
# desk.sh start|stop|do CMD…|shot NAME: the private desktop with KiteOS's permission cards (no network, nothing of the laptop's own)
cd "$(dirname "$0")/.."; case $1 in
start) docker rm -f anproof-desk >/dev/null 2>&1; rm -rf out/desk out/pw out/doors; mkdir -p out/desk out/pw out/doors made; chmod 700 out/pw; docker run -d --name anproof-desk -e SCREENS=${SCREENS:-1} ${CHIP:+-e CHIP=1 --device /dev/dri/renderD128} --pull never --network none --cap-drop ALL --memory 1500m $DESKOPT -v "$HOME/Project/kite-os/packages/kite-shell":/kite:ro -v "$PWD/over/desk":/desk:ro -v "$PWD/scripts":/s:ro -v "$PWD/made":/made:ro -v "$PWD/dl/film":/film:ro -v "$PWD/out":/out -v "$PWD/out/pw":/run/desk -v "$PWD/out/doors":/doors -v "$PWD/out/remote":/remote:ro anproof-desk bash /s/desk-inside.sh >/dev/null; for i in $(seq 100); do [ -e out/desk/ready ] && break; sleep .1; done; ls out/desk;;
stop) docker rm -f anproof-desk >/dev/null 2>&1;;
do) shift; docker exec anproof-desk bash -c 'set -a; . /out/desk/env; set +a; "$@"' _ "$@";;
shot) docker exec anproof-desk bash -c 'set -a; . /out/desk/env; set +a; grim /out/desk/'$2'.png';;
esac
