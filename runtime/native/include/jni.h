// The few parts of the Java Native Interface our native code uses, declared by hand: Android's jni.h must
// never reach this side (it would bring Bionic's headers, which we do not include). The numbers are the
// places of the functions in Android's JNINativeInterface: four reserved entries come before FindClass, so
// each is four past its place in the desktop JDK's jni.h (RegisterNatives is 215, not 211).
#pragma once

#include <stdint.h>

typedef unsigned char jboolean;
typedef signed char jbyte;
typedef unsigned short jchar;
typedef short jshort;
typedef int jint;
typedef int64_t jlong;
typedef float jfloat;
typedef double jdouble;
typedef void *jobject;
typedef void *jclass;
typedef void *jstring;
typedef void *jarray;
typedef void *jthrowable;
typedef void *jmethodID;
typedef void *jfieldID;

// JNIEnv *: a pointer to the table of functions.
typedef void *const *const *kd_jni;
#define KD_JNI(env, index, result, ...) (((result (*)(kd_jni, __VA_ARGS__))(*(env))[index]))
#define KD_JNI0(env, index, result) (((result (*)(kd_jni))(*(env))[index]))

enum {
    JNI_FIND_CLASS = 6,
    JNI_EXCEPTION_CLEAR = 17,
    JNI_NEW_GLOBAL_REF = 21,
    JNI_IS_SAME_OBJECT = 24,
    JNI_GET_STATIC_METHOD_ID = 113,
    JNI_CALL_STATIC_OBJECT = 114,
    JNI_CALL_STATIC_BOOLEAN = 117,
    JNI_CALL_STATIC_BYTE = 120,
    JNI_CALL_STATIC_CHAR = 123,
    JNI_CALL_STATIC_SHORT = 126,
    JNI_CALL_STATIC_INT = 129,
    JNI_CALL_STATIC_LONG = 132,
    JNI_CALL_STATIC_FLOAT = 135,
    JNI_CALL_STATIC_DOUBLE = 138,
    JNI_CALL_STATIC_VOID = 141,
    JNI_REGISTER_NATIVES = 215,
    JNI_EXCEPTION_CHECK = 228,
};
