# The desktop's side: an ordinary build. `tools/kd build` runs it in the container with the oldest glibc we
# support (tools/container/bridge.Dockerfile), and then checks the result (tools/glibc_check.py).

BUILD ?= ../build/bridge

CC := gcc
CFLAGS := -std=c11 -O2 -Wall -Wextra -Werror -fPIC -fvisibility=hidden
LDFLAGS := -Wl,-z,defs

.PHONY: all
all: $(BUILD)/libkd_hello.so $(BUILD)/kd_host

$(BUILD)/libkd_hello.so: hello.c Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -shared -Wl,-soname,$(@F) $< -o $@

# -rdynamic: the desktop's libraries must find our pthread_create; -fvisibility=hidden keeps the rest inside.
$(BUILD)/kd_host: host.c shared.h Makefile
	@mkdir -p $(@D)
	$(CC) $(CFLAGS) $(LDFLAGS) -pie -rdynamic $< -o $@
