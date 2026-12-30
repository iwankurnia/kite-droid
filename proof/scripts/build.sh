#!/bin/bash
# Compile the stubs (to compile against only) and src into /w/work/hello.zip
cd /w/work; rm -rf cls stubs; mkdir cls stubs; javac -nowarn --release 11 -cp ../tools/android.jar -d stubs $(find ../stubsrc -name '*.java') 2>&1 | grep -v '^warning\|^Note'
rm -f hello.zip; javac -nowarn --release 11 -cp ../tools/android.jar:stubs -d cls ../src/*.java 2>&1 | grep -v '^warning\|^Note\|^[0-9]* warning'
[ -e cls/Win.class ] || exit 1; java -cp ../tools/r8.jar com.android.tools.r8.D8 --min-api 30 --lib ../tools/android.jar --classpath stubs --output hello.zip $(find cls -name '*.class') 2>&1 | grep -v '^Warning\|^  \|^$' | head -5; ls -l hello.zip | cut -c20-
