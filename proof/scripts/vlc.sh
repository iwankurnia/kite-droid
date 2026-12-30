#!/bin/bash
# vlc.sh FILM "STEPS" [TYPE]: play a test film in VLC
BOX="-v $PWD/dl/film/$1:/data/media/0/Movies/$1:ro $MORE" OPEN="${3:-video/mp4} file:///data/media/0/Movies/$1" MAIN=org.videolan.vlc.gui.video.VideoPlayerActivity NOBUILD=1 STEPS="$2" LAST=${LAST:-2} bash scripts/go.sh org.videolan.vlc 2>&1 | cut -c1-300
