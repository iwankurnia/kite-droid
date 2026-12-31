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
all: $(BUILD)/libkd_hello.so $(BUILD)/libkd_binder.so $(BUILD)/libkd_memory.so $(BUILD)/libkd_window.so \
	$(BUILD)/libkd_sensors.so $(BUILD)/libkd_bridge.so

$(BUILD)/libkd_binder.so: binder_protocol.h

$(BUILD)/libkd_%.so: %.c include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< $(LIBC) -o $@

# The bridge to the desktop's C library (docs/bridge.md) is more than one file.
BRIDGE := bridge.c bridge_loader.c bridge_signals.c bridge_call.S
$(BUILD)/libkd_bridge.so: $(BRIDGE) bridge.h bridge_parts.h $(REPO)/bridge/shared.h include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $(BRIDGE) $(LIBC) $(BIONIC)/libdl.so -o $@

# Programs for the checks, not part of a build: Android's linker starts them directly (linker64 PROGRAM).
# -rpath-link: where ld finds what Bionic's libraries themselves need.
vpath %.c $(REPO)/tests/runtime $(REPO)/tests/runtime/native
$(BUILD)/test/binder_test: binder_protocol.h
$(BUILD)/test/%: %.c include/bionic.h $(REPO)/tests/runtime/native/program.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID)/system/lib64 -I. $< $(LIBC) $(BIONIC)/libdl.so -o $@

# Found next to the program by name, so the place of the build does not matter.
$(BUILD)/test/bridge_test: bridge_test.c bridge.h $(BUILD)/libkd_bridge.so include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID)/system/lib64 -I. $< $(BUILD)/libkd_bridge.so $(LIBC) -o $@
