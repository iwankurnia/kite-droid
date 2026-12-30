#!/bin/bash
# click.sh X Y ...: press on the private desktop (runs inside it); "key NAME" and "type TEXT" work too
export DISPLAY=:7
while [ $# -ge 2 ]; do case $1 in key) xdotool key $2;; type) xdotool type --delay 8 "$2";; wait) sleep $2;; *) xdotool mousemove $1 $2; sleep .06; xdotool mousedown 1; sleep .04; xdotool mouseup 1;; esac; sleep .2; shift 2; done
