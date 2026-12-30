#!/bin/bash
# Build, start Telegram, show what happened
docker run --rm --pull never --network none -v "$PWD":/w anproof-tools bash /w/scripts/build.sh; rm -f out/app*.png
timeout 40 bash scripts/app.sh run telegram org.telegram.ui.LaunchActivity >out/run 2>&1; grep -vE '^asked|^\s+at (java|android.os|com.android)' out/o | sed 's/r8-map-id-[0-9a-f]*//' | cut -c1-190 | head -${1:-45}; head -3 out/after; grep -E '^F ' out/log | grep -v DEBUG | head -3 | cut -c1-240; ls -l out/app*.png
