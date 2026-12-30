#!/bin/bash
# go.sh ID...: two at a time, then one sheet of the last pictures
[ -n "$NOBUILD" ] || { rm -f work/hello.zip; docker run --rm --pull never --network none -v "$PWD":/w anproof-tools bash /w/scripts/build.sh 2>&1 | grep -A2 error | cut -c1-240; [ -e work/hello.zip ] || exit 1; }; rm -f out/sheet.png
printf '%s\n' "$@" | timeout 100 xargs -P${P:-2} -I{} python3 scripts/try.py {} "${STEPS:-1200 shot;3500 shot}"; l=; for i in "$@"; do l="$l $(ls out/t/$i/*.png 2>/dev/null | tail -${LAST:-1})"; done; python3 scripts/sheet.py out/sheet.png $l 2>/dev/null
