#!/bin/bash
# jb.sh: build the Java half; prints only errors
rm -f work/hello.zip; docker run --rm --pull never --network none -v "$PWD":/w anproof-tools bash /w/scripts/build.sh 2>&1 | grep -A3 error | cut -c1-240 | head -20; [ -f work/hello.zip ]
