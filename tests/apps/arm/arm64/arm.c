// The test app's native code, for ARM64 only: platform/translator/build.py compiles it with Android's
// compiler.
#include <jni.h>
#include <pthread.h>
#include <sys/utsname.h>

#ifndef __aarch64__
#error "this must be ARM64 code, or the test shows nothing"
#endif

#define FROM_JAVA(type, name) JNIEXPORT type JNICALL Java_org_kitedroid_arm_ArmApp_##name

static JavaVM *java;
static jclass app;

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    (void)reserved;
    JNIEnv *env;
    if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK) {
        return JNI_ERR;
    }
    java = vm;
    // A thread of ours has no class loader of the app's: the class is found here, once.
    jclass found = (*env)->FindClass(env, "org/kitedroid/arm/ArmApp");
    if (!found) {
        return JNI_ERR;
    }
    app = (*env)->NewGlobalRef(env, found);
    return JNI_VERSION_1_6;
}

FROM_JAVA(jstring, machine)(JNIEnv *env, jclass class) {
    (void)class;
    struct utsname name;
    return (*env)->NewStringUTF(env, uname(&name) ? "unknown" : name.machine);
}

FROM_JAVA(jint, sum)(JNIEnv *env, jclass class, jintArray numbers) {
    (void)class;
    jint values[16];
    jsize count = (*env)->GetArrayLength(env, numbers);
    count = count > 16 ? 16 : count;
    (*env)->GetIntArrayRegion(env, numbers, 0, count, values);
    jint total = 0;
    for (jsize i = 0; i < count; i++) {
        total += values[i];
    }
    return total;
}

FROM_JAVA(jdouble, mixed)(JNIEnv *env, jclass class, jint a, jfloat b, jlong c, jdouble d, jshort e, jfloat f,
                          jbyte g, jdouble h, jlong i, jdouble j, jint k, jfloat l) {
    (void)env;
    (void)class;
    // Each has its own weight: two that change places change the result.
    return a + 2 * b + 3 * c + 4 * d + 5 * e + 6 * f + 7 * g + 8 * h + 9 * i + 10 * j + 11 * k + 12 * l;
}

FROM_JAVA(jint, throughJava)(JNIEnv *env, jclass class, jint number) {
    jmethodID twice = (*env)->GetStaticMethodID(env, class, "twice", "(I)I");
    return twice ? (*env)->CallStaticIntMethod(env, class, twice, number) + 2 : -1;
}

FROM_JAVA(void, refuse)(JNIEnv *env, jclass class) {
    (void)class;
    (*env)->ThrowNew(env, (*env)->FindClass(env, "java/lang/IllegalStateException"), "from ARM64");
}

static void *speak(void *nothing) {
    JNIEnv *env;
    JavaVMAttachArgs as = {JNI_VERSION_1_6, "arm64-thread", 0};
    if ((*java)->AttachCurrentThread(java, &env, &as) == JNI_OK) {
        jmethodID heard = (*env)->GetStaticMethodID(env, app, "heard", "(Ljava/lang/String;)V");
        (*env)->CallStaticVoidMethod(env, app, heard, (*env)->NewStringUTF(env, "ARM64"));
        (*java)->DetachCurrentThread(java);
    }
    return nothing;
}

FROM_JAVA(void, callFromAThread)(JNIEnv *env, jclass class) {
    (void)class;
    pthread_t thread;
    if (pthread_create(&thread, 0, speak, 0)) {
        (*env)->ThrowNew(env, (*env)->FindClass(env, "java/lang/IllegalStateException"), "no thread");
        return;
    }
    pthread_detach(thread);
}
