# The desktop's side: an ordinary build. `tools/kd build` runs it in the container with the oldest glibc we
# support (tools/container/bridge.Dockerfile), and then checks the result (tools/glibc_check.py).

BUILD ?= ../build/bridge

CC := gcc
CFLAGS := -std=c11 -O2 -Wall -Wextra -Werror -fPIC -fvisibility=hidden
LDFLAGS := -Wl,-z,defs

.PHONY: all
all: $(BUILD)/libkd_hello.so $(BUILD)/libkd_sound.so $(BUILD)/kd_host

$(BUILD)/libkd_hello.so: hello.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< -o $@

# PipeWire's client library is the desktop's own, found under /host at run time: the one here is only to
# compile against. The app's process loads it through the bridge (runtime/native/bridge_loader.c).
PIPEWIRE := $(shell pkg-config --cflags --libs libpipewire-0.3)

$(BUILD)/libkd_sound.so: sound.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< $(PIPEWIRE) -o $@

# -rdynamic: the desktop's libraries must find our pthread_create; -fvisibility=hidden keeps the rest inside.
$(BUILD)/kd_host: host.c shared.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -rdynamic $< -o $@

# The decoders: FFmpeg and dav1d built by tools/container/build-media.sh in the media image (MEDIA), and the
# VA-API headers from it. The desktop's own libva.so.2 and libdrm.so.2 are found under /host at run time.
MEDIA ?= /opt/media
MEDIA_CFLAGS := -I$(MEDIA)/include $(shell pkg-config --cflags libva libdrm)
MEDIA_LIBS := $(MEDIA)/lib/libavformat.a $(MEDIA)/lib/libavcodec.a $(MEDIA)/lib/libavutil.a \
	$(MEDIA)/lib/libswscale.a $(MEDIA)/lib/libswresample.a $(MEDIA)/lib/libdav1d.a \
	$(MEDIA)/lib/libopus.a \
	$(shell pkg-config --libs libva libva-drm libdrm) -lm -lpthread

.PHONY: media
media: $(BUILD)/libkd_media.so

$(BUILD)/libkd_media.so: media/media.h media/internal.h media/decode.c media/chip.c media/frames.c \
		media/demux.c media/encode.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(MEDIA_CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) -Wl,-Bsymbolic \
		media/decode.c media/chip.c media/frames.c media/demux.c media/encode.c $(MEDIA_LIBS) -o $@
