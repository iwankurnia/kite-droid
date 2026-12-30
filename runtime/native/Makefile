# Android's side: Debian's gcc, linked against the unpacked Bionic.
# No NDK: its licence is a question of its own.

REPO := ../..
BUILD ?= $(REPO)/build/native
ANDROID ?= $(REPO)/cache/android
BIONIC := $(ANDROID)/apex/com.android.runtime/lib64/bionic
LIBC := $(BIONIC)/libc.so

ifeq ($(wildcard $(LIBC)),)
$(error $(LIBC) is missing: run tools/kd fetch)
endif

CC := gcc
# -nostdinc: no glibc header can be found, only GCC's own.
# -ffreestanding: GCC's own headers, stdint.h for one, do not look for glibc's either.
CFLAGS := -std=c11 -O2 -Wall -Wextra -Werror -Iinclude \
	-ffreestanding -nostdinc -isystem $(shell $(CC) -print-file-name=include) \
	-fno-builtin -fno-stack-protector -U_FORTIFY_SOURCE -mfsgsbase -fPIC -fvisibility=hidden
# -z defs: a function that no library has stops the build, not the app.
LDFLAGS := -nostdlib -Wl,--hash-style=both,-z,max-page-size=16384,-z,defs

.PHONY: all
all: $(BUILD)/libkd_hello.so

$(BUILD)/libkd_hello.so: hello.c include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< $(LIBC) -o $@

# A program for the checks, not part of a build: Android's linker starts it directly (linker64 PROGRAM).
# -rpath-link: where ld finds what Bionic's libraries themselves need.
$(BUILD)/test/load: $(REPO)/tests/runtime/load.c include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID)/system/lib64 $< $(LIBC) $(BIONIC)/libdl.so -o $@
