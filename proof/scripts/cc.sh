#!/bin/sh
# Build the native stand-in (runs in the kite-tests image, which has gcc)
cd /w/work && gcc -O2 -fPIC -shared -nostdlib -fno-builtin -fno-stack-protector -U_FORTIFY_SOURCE -Wl,--hash-style=both,-z,max-page-size=16384,-soname,libbinder_shim.so -o data/libbinder_shim.so ../src/binder_shim.c apex/com.android.runtime/lib64/bionic/libc.so
