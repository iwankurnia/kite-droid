// Stands in for Android's libmedia_jni.so, whose dependencies are not in an app's linker namespace and
// which MediaCodec's static initializer loads. The real work is ours: libkd_codec.so and libkd_redirect.so
// (docs/media.md). Its soname is Android's, so System.loadLibrary("media_jni") finds this one.
#include "bionic.h"
#include "jni.h"

KD_EXPORT jint JNI_OnLoad(void *vm, void *reserved) {
    (void)vm;
    (void)reserved;
    return 0x00010006;  // JNI_VERSION_1_6
}
