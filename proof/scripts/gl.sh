#!/bin/sh
cd /w/work && gcc -O2 -o ../gl/gl_host ../src/gl_host.c -lpthread -ldl || exit 1
B="-O2 -fPIC -nostdlib -fno-builtin -fno-stack-protector -U_FORTIFY_SOURCE -mfsgsbase -w -Wl,--unresolved-symbols=ignore-all -Wl,--hash-style=both,-z,max-page-size=16384"
gcc $B -pie -Wl,-e,kstart -Wl,--dynamic-linker=/system/bin/linker64 -o ../gl/gl_test ../src/gl_test.c apex/com.android.runtime/lib64/bionic/libc.so
gcc $B -shared -Wl,-soname,libkite_gl.so -o data/libkite_gl.so ../src/gl_driver.c apex/com.android.runtime/lib64/bionic/libc.so || exit 1
mkdir -p ../gl/vendor/lib64/egl; gcc $B -shared -Wl,-soname,libGLES_kite.so -o ../gl/vendor/lib64/egl/libGLES_kite.so ../src/gl_stub.c apex/com.android.runtime/lib64/bionic/libc.so
gcc $B -shared -Wl,-soname,libaatest.so -Wl,--no-as-needed -Wl,--allow-shlib-undefined -o data/libaatest.so ../src/aatest.c -Limg/system/lib64 -l:libaaudio.so -Lapex/com.android.runtime/lib64/bionic -l:libc.so -l:libm.so
