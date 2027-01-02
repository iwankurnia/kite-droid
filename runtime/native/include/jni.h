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
typedef jint jsize;
typedef int64_t jlong;
typedef float jfloat;
typedef double jdouble;
typedef void *jobject;
typedef void *jclass;
typedef void *jstring;
typedef void *jarray;
typedef void *jbyteArray;
typedef void *jintArray;
typedef void *jlongArray;
typedef void *jthrowable;
typedef void *jmethodID;
typedef void *jfieldID;

// JNIEnv *: a pointer to the table of functions.
typedef void *const *const *kd_jni;
#define KD_JNI(env, index, result, ...) (((result (*)(kd_jni, __VA_ARGS__))(*(env))[index]))
#define KD_JNI0(env, index, result) (((result (*)(kd_jni))(*(env))[index]))

enum {
    JNI_FIND_CLASS = 6,
    JNI_THROW_NEW = 14,
    JNI_EXCEPTION_CLEAR = 17,
    JNI_NEW_GLOBAL_REF = 21,
    JNI_DELETE_GLOBAL_REF = 22,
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
    JNI_NEW_STRING_UTF = 167,
    JNI_GET_STRING_UTF_CHARS = 169,
    JNI_RELEASE_STRING_UTF_CHARS = 170,
    JNI_GET_ARRAY_LENGTH = 171,
    JNI_GET_BYTE_ARRAY_REGION = 200,
    JNI_GET_SHORT_ARRAY_REGION = 202,
    JNI_GET_INT_ARRAY_REGION = 203,
    JNI_GET_LONG_ARRAY_REGION = 204,
    JNI_GET_FLOAT_ARRAY_REGION = 205,
    JNI_SET_SHORT_ARRAY_REGION = 210,
    JNI_REGISTER_NATIVES = 215,
    JNI_GET_JAVA_VM = 219,
    JNI_NEW_DIRECT_BUFFER = 229,
    JNI_GET_DIRECT_BUFFER_ADDRESS = 230,
    JNI_GET_DIRECT_BUFFER_CAPACITY = 231,
    JNI_EXCEPTION_CHECK = 228,
};
