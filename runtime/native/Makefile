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
CFLAGS := -std=c11 -O2 -Wall -Wextra -Werror -I. -Iinclude \
	-ffreestanding -nostdinc -isystem $(shell $(CC) -print-file-name=include) \
	-fno-builtin -fno-stack-protector -U_FORTIFY_SOURCE -mfsgsbase -fPIC -fvisibility=hidden
# -z defs: a function that no library has stops the build, not the app.
LDFLAGS := -nostdlib -Wl,--hash-style=both,-z,max-page-size=16384,-z,defs

.PHONY: all
all: $(BUILD)/libkd_hello.so $(BUILD)/libkd_binder.so $(BUILD)/libkd_memory.so $(BUILD)/libkd_window.so \
	$(BUILD)/libkd_sensors.so $(BUILD)/libkd_trim.so $(BUILD)/libkd_crash.so \
	$(BUILD)/libkd_bridge.so $(BUILD)/libkd_graphics.so \
	$(BUILD)/libkd_redirect.so $(BUILD)/libGLES_kitedroid.so $(BUILD)/libkd_audio.so \
	$(BUILD)/libkd_aaudio.so $(BUILD)/libkd_opensl.so $(BUILD)/libkd_codec.so \
	$(BUILD)/libkd_media_jni.so $(BUILD)/libkd_extractor.so $(BUILD)/libkd_ndk_media.so \
	$(BUILD)/libkd_encode.so $(BUILD)/libkd_camera.so $(BUILD)/libkd_image_reader.so

$(BUILD)/libkd_binder.so: binder_protocol.h

# It says in Android's log, once, that an app asked for sensors.
$(BUILD)/libkd_sensors.so: sensors.c include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< $(ANDROID)/system/lib64/liblog.so $(LIBC) -o $@

$(BUILD)/libkd_%.so: %.c include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< $(LIBC) -Wl,--as-needed $(BIONIC)/libdl.so -o $@

# The redirect library: the jump and RegisterNatives mechanism (redirect.c) and the table of Android's native
# methods made at build time from the real classes (tools/native_calls.py). runtime/java/build.py writes the
# table beside the Java classes; a build that has none (a test of the jump alone) gets an empty one.
GENERATED ?= $(BUILD)/native_calls.c
ifeq ($(wildcard $(GENERATED)),)
$(GENERATED): $(REPO)/tools/native_calls.py $(REPO)/runtime/java/nativecalls/targets.txt
	@mkdir -p $(@D)
	python3 $(REPO)/tools/native_calls.py --into $@
endif
$(BUILD)/libkd_redirect.so: redirect.c redirect.h $(GENERATED) include/bionic.h include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) redirect.c $(GENERATED) $(LIBC) \
		-Wl,--as-needed $(BIONIC)/libdl.so -o $@

# The bridge to the desktop's C library (docs/bridge.md) is more than one file.
BRIDGE := bridge.c bridge_loader.c bridge_signals.c bridge_call.S
$(BUILD)/libkd_bridge.so: $(BRIDGE) bridge.h bridge_parts.h $(REPO)/bridge/shared.h include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $(BRIDGE) $(LIBC) $(BIONIC)/libdl.so -o $@

# The redirect test: a library with functions 8 bytes apart to replace
# (tests/runtime/native/redirect_fixture.c).
$(BUILD)/libkd_redirect_fixture.so: redirect_fixture.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< $(LIBC) -o $@

$(BUILD)/test/redirect_test: redirect.h $(BUILD)/libkd_redirect.so $(BUILD)/libkd_redirect_fixture.so
$(BUILD)/test/redirect_test: LIBRARIES = $(BUILD)/libkd_redirect.so $(BUILD)/libkd_redirect_fixture.so

# Android's drawing: its buffers, its driver and its windows (docs/graphics.md).
GRAPHICS := buffers.c egl_config.c egl_driver.c frames.c layers.c native_window.c
ANDROID_LIBRARIES := $(ANDROID)/system/lib64
$(BUILD)/include/hwui_symbols.h: $(ANDROID_LIBRARIES)/libhwui.so $(REPO)/tools/symbols.py
	python3 $(REPO)/tools/symbols.py $< $@

HWUI := $(BUILD)/include/hwui_symbols.h
$(BUILD)/libkd_graphics.so: $(GRAPHICS) graphics.h bridge.h $(HWUI) $(BUILD)/libkd_bridge.so \
		include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) -I$(BUILD)/include $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES) $(GRAPHICS) $(BUILD)/libkd_bridge.so \
		$(ANDROID_LIBRARIES)/liblog.so $(LIBC) $(BIONIC)/libdl.so -o $@

# Sound: the desktop's libkd_sound.so through the bridge, for AudioTrack (docs/sound.md).
$(BUILD)/libkd_audio.so: sound.c sound.h bridge.h $(BUILD)/libkd_bridge.so include/bionic.h \
		include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES) sound.c $(BUILD)/libkd_bridge.so \
		$(LIBC) $(BIONIC)/libdl.so -o $@

# Decoders: the desktop's libkd_media.so through the bridge, for MediaCodec (docs/media.md).
$(BUILD)/libkd_codec.so: codec.c bridge.h graphics.h $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so include/bionic.h include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) codec.c $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so \
		$(LIBC) $(BIONIC)/libdl.so -o $@

# The reader: the desktop's libkd_media.so through the bridge, for MediaExtractor (docs/media.md).
$(BUILD)/libkd_extractor.so: extractor.c bridge.h $(BUILD)/libkd_bridge.so include/bionic.h \
		include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES) extractor.c $(BUILD)/libkd_bridge.so \
		$(LIBC) $(BIONIC)/libdl.so -o $@

# Encoders and the muxer: the desktop's libkd_media.so through the bridge, for MediaCodec's encoders,
# MediaMuxer and MediaRecorder (docs/media.md, M5.6).
$(BUILD)/libkd_encode.so: encode.c bridge.h graphics.h $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so include/bionic.h include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) encode.c $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so $(LIBC) $(BIONIC)/libdl.so -o $@

# Cameras: the desktop's libkd_media.so through the bridge, and the surfaces that pictures go to
# (docs/camera.md).
$(BUILD)/libkd_camera.so: camera.c bridge.h graphics.h $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so include/bionic.h include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) camera.c $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so $(ANDROID_LIBRARIES)/liblog.so $(LIBC) $(BIONIC)/libdl.so -o $@

# android.media.ImageReader, on the NDK's own (docs/camera.md).
$(BUILD)/libkd_image_reader.so: image_reader.c graphics.h include/bionic.h include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) -Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES) $< \
		$(ANDROID_LIBRARIES)/liblog.so $(LIBC) $(BIONIC)/libdl.so -o $@

# The NDK's media interfaces for apps in C and C++ (docs/media.md, M5.5). AMediaFormat, AMediaExtractor and
# AMediaCodec are ours (ndk_media.c); AImageReader and the rest of libmediandk are Android's own, handed on
# through jumpers (ndk_image.c). The soname is Android's, so an app's link to libmediandk finds ours first.
NDK_GENERATED := $(BUILD)/ndk_calls.c $(BUILD)/ndk_forward.S $(BUILD)/ndk_forward_names.c
$(BUILD)/ndk_generated.stamp: $(REPO)/tools/ndk_calls.py ndk_calls.txt $(ANDROID_LIBRARIES)/libmediandk.so
	@mkdir -p $(@D)
	python3 $(REPO)/tools/ndk_calls.py --into $(BUILD)/ndk_calls.c \
		--forward-lib $(ANDROID_LIBRARIES)/libmediandk.so --forward-asm $(BUILD)/ndk_forward.S \
		--forward-names $(BUILD)/ndk_forward_names.c
	touch $@
$(NDK_GENERATED): $(BUILD)/ndk_generated.stamp
$(BUILD)/libkd_ndk_media.so: ndk_media.c ndk_image.c ndk.h $(NDK_GENERATED) $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_graphics.so graphics.h include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,libmediandk.so \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) ndk_media.c ndk_image.c $(BUILD)/ndk_calls.c \
		$(BUILD)/ndk_forward.S $(BUILD)/ndk_forward_names.c $(BUILD)/libkd_bridge.so $(BUILD)/libkd_graphics.so \
		$(ANDROID_LIBRARIES)/liblog.so $(LIBC) $(BIONIC)/libdl.so -o $@

# Stands in for Android's libmedia_jni.so, which MediaCodec's static initializer loads (docs/media.md).
$(BUILD)/libkd_media_jni.so: media_jni.c include/bionic.h include/jni.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,libmedia_jni.so media_jni.c $(LIBC) -o $@

# AAudio and OpenSL ES: the same streams for apps in C and C++ (docs/sound.md). Their sonames are Android's
# own names, so the app's native code finds ours before Android's own.
$(BUILD)/libkd_aaudio.so: aaudio.c sound.h $(BUILD)/libkd_audio.so include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,libaaudio.so \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) aaudio.c $(BUILD)/libkd_audio.so \
		$(LIBC) $(BIONIC)/libdl.so -o $@

$(BUILD)/libkd_opensl.so: opensl.c sound.h $(BUILD)/libkd_audio.so include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,libOpenSLES.so \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) opensl.c $(BUILD)/libkd_audio.so \
		$(BIONIC)/libm.so $(LIBC) $(BIONIC)/libdl.so -o $@

# The name libEGL makes of the property ro.hardware.egl.
$(BUILD)/libGLES_kitedroid.so: egl_entry.c $(BUILD)/libkd_graphics.so include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES):$(BUILD) $< $(BUILD)/libkd_graphics.so $(LIBC) -o $@

# Programs for the checks, not part of a build: Android's linker starts them directly (linker64 PROGRAM).
# -rpath-link: where ld finds what Bionic's libraries themselves need.
vpath %.c $(REPO)/tests/runtime $(REPO)/tests/runtime/native
$(BUILD)/test/binder_test: binder_protocol.h
$(BUILD)/test/%: %.c include/bionic.h $(REPO)/tests/runtime/native/program.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID)/system/lib64 -I. $< $(LIBRARIES) $(LIBC) $(BIONIC)/libdl.so -o $@

# Found next to the program by name, so the place of the build does not matter.
$(BUILD)/test/bridge_test: bridge_test.c bridge.h $(BUILD)/libkd_bridge.so include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID)/system/lib64 -I. $< $(BUILD)/libkd_bridge.so $(LIBC) -o $@

# With Android's own libEGL and libGLESv2, as an app has them.
$(BUILD)/test/egl_test: egl_test.c graphics.h $(BUILD)/libkd_graphics.so $(BUILD)/libGLES_kitedroid.so \
		include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES) -I. $< $(BUILD)/libkd_graphics.so $(BUILD)/libkd_bridge.so \
		$(addprefix $(ANDROID_LIBRARIES)/,libEGL.so libGLESv2.so libnativewindow.so liblog.so) $(LIBC) -o $@

# Linked against ours (soname libmediandk.so), which is preloaded in place of Android's own.
$(BUILD)/test/ndk_media_test: ndk_media_test.c ndk.h graphics.h $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_ndk_media.so include/bionic.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -Wl,--dynamic-linker=/system/bin/linker64 \
		-Wl,-rpath-link,$(BIONIC):$(ANDROID_LIBRARIES) -I. $< $(BUILD)/libkd_bridge.so \
		$(BUILD)/libkd_ndk_media.so $(BUILD)/libkd_graphics.so \
		$(addprefix $(ANDROID_LIBRARIES)/,libnativewindow.so liblog.so) $(LIBC) \
		$(BIONIC)/libdl.so -o $@
