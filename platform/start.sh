#!/bin/sh
# Starts a class in Android's runtime: start.sh CLASS [arguments]. It runs inside the container or box that
# has Android's folders at /system and /apex and what platform/prepare.py made at /linkerconfig, /data/boot
# and /dev/__properties__.
#
# CLASSPATH   our dex (and more to test)
# KD_PREPARED the folder prepare.py made, for the class paths
# KD_NATIVE   our libraries for Android's side (build/native)
# KD_TRANSLATOR the translator's package, for an app that has code for ARM64 only (docs/translator.md)
# KD_BOOT     where the boot image is, if not /data/boot
set -eu
# An app is number 10100: Android lets number 0 do everything (T24). The box starts it as that. In a
# container of `tools/kd`, whose user is 0, it takes the number here, and with it loses every capability.
if [ "$(id -u)" = 0 ]; then
    exec unshare --map-user=10100 --map-group=10100 "$0" "$@"
fi
: "${CLASSPATH:?the jar to run}" "${KD_PREPARED:?the folder that platform/prepare.py made}"
: "${KD_NATIVE:?the folder with our libraries for Android}"
boot=${KD_BOOT:-/data/boot}
# Ours, loaded before Android's own. libkd_crash says where native code crashed. Without a binder driver
# the runtime ends before our first class (ProcessState): libkd_binder stands in for one. libkd_memory keeps
# the kernel from handing out huge pages (T58).
# libkd_window keeps Android's window code going where there is no SurfaceFlinger to give it surfaces, and
# libkd_sensors answers for the sensor service, without which an app that asks for a sensor stands still.
# The last two are the way to the desktop's libraries, and the memory, driver and windows for drawing.
# libkd_audio is the app's sound, and libkd_aaudio and libkd_opensl are named libaaudio.so and libOpenSLES.so
# inside, so the app's own native code finds ours before Android's own (docs/sound.md). libkd_ndk_media is
# named libmediandk.so inside, for the same reason (docs/media.md).
preload=
for library in libkd_crash.so libkd_binder.so libkd_memory.so libkd_window.so libkd_sensors.so \
    libkd_bridge.so libkd_graphics.so libkd_audio.so libkd_aaudio.so libkd_opensl.so libkd_codec.so \
    libkd_media_jni.so libkd_extractor.so libkd_ndk_media.so libkd_encode.so; do
    if [ ! -f "$KD_NATIVE/$library" ]; then
        echo "start.sh: $KD_NATIVE/$library is not there: run tools/kd build" >&2
        exit 2
    fi
    preload=$preload${preload:+:}$KD_NATIVE/$library
done

# shellcheck source=/dev/null
. "$KD_PREPARED/environment" # BOOTCLASSPATH, DEX2OATBOOTCLASSPATH, KD_HWUI
export BOOTCLASSPATH DEX2OATBOOTCLASSPATH KD_HWUI
export ANDROID_ROOT=/system
export ANDROID_DATA=/data
export ANDROID_ART_ROOT=/apex/com.android.art
export ANDROID_I18N_ROOT=/apex/com.android.i18n
export ANDROID_TZDATA_ROOT=/apex/com.android.tzdata

# The runtime looks for the translator by name alone. Only an app that needs it gets it: it takes memory.
if [ -n "${KD_TRANSLATOR:-}" ]; then
    export LD_LIBRARY_PATH="$KD_TRANSLATOR/lib64"
    # Android keeps the translator for apps that its launcher starts. One started like ours unloads it
    # again, unless the second option is there.
    set -- -XX:NativeBridge=libberberis_arm64.so -Xforce-nb-testing -Dkitedroid.translated=arm64-v8a \
        /system/bin "$@"
else
    set -- /system/bin "$@"
fi

# Where the runtime keeps what it compiles; without it every start warns.
mkdir -p "$ANDROID_DATA/dalvik-cache/x86_64"

# -Xgc:CC is what the boot image was compiled for (T3). Without -Xnorelocate the runtime makes its own,
# moved copy of the image: 14 MB more for every app (T4).
# Set for this program alone: the desktop's own programs, such as a shell's tools, cannot load it.
LD_PRELOAD=$preload exec /system/bin/app_process64 -Xgc:CC "-Ximage:$boot/boot.art" -Xnorelocate \
    "-Dkitedroid.boot.image=$boot/boot.art" "$@"
