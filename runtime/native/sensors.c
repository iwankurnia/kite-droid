/* There are no sensors, as on a device without any: every list is empty. The desktop's sensor service gives
 * the way up as a word and no acceleration, so there is no accelerometer to offer either.
 *
 * Android's libsensor asks "sensorservice", a native service of the system server, and waits five minutes
 * for it before it ends the process: an app that only asks for the sensor manager stands still. These are all
 * the methods that libandroid_runtime (for Java) and libandroid (for native code) call, under the names the
 * C++ compiler gave them. Preloaded, so they are found before libsensor's own, and no call reaches a method
 * that would look for the service. tests/runtime/test_native.py holds the list against the image.
 *
 * What is passed and not looked at is left alone, which C's calling convention allows.
 */

/* The method of that name is this function. */
#define ANSWER(name, function, symbol) \
    extern __typeof__(function) name __asm__(symbol) __attribute__((visibility("default"), alias(#function)))

/* liblog's, and Android's priority "info". */
int __android_log_write(int priority, const char *tag, const char *text);
#define INFO 4

/* A reference to the manager. Nothing reads what it points to: every method is answered here. */
static char manager[1];
/* Set by whichever thread asks first; only read and set atomically. */
static char said;

static void *instance(void) {
    if (!__atomic_test_and_set(&said, __ATOMIC_RELAXED)) {
        __android_log_write(INFO, "kite-droid", "the app asks for sensors: none is offered");
    }
    return manager;
}

/* False, zero, no sensor and nothing done. */
static long nothing(void) {
    return 0;
}

/* A list that comes as a pointer to an array, and its length. */
static long no_array(void *self, const void ***list) {
    (void)self;
    *list = 0;
    return 0;
}

/* Returns an sp<SensorEventQueue>, a class, so the caller passes where to put it: empty, so no queue. */
static void *no_queue(void **queue) {
    *queue = 0;
    return queue;
}

/* Android's status_t for INVALID_OPERATION, which is -ENOSYS. */
static int not_possible(void) {
    return -38;
}

ANSWER(get_instance, instance, "_ZN7android13SensorManager21getInstanceForPackageERKNS_8String16E");

ANSWER(sensors, no_array, "_ZN7android13SensorManager13getSensorListEPPKPKNS_6SensorE");
ANSWER(dynamic, no_array, "_ZN7android13SensorManager20getDynamicSensorListEPPKPKNS_6SensorE");
/* These add to a vector the caller made. */
ANSWER(dynamic_added, nothing, "_ZN7android13SensorManager20getDynamicSensorListERNS_6VectorINS_6SensorEEE");
ANSWER(runtime_added, nothing,
       "_ZN7android13SensorManager20getRuntimeSensorListEiRNS_6VectorINS_6SensorEEE");
ANSWER(default_added, nothing,
       "_ZN7android13SensorManager26getDefaultDeviceSensorListERNS_6VectorINS_6SensorEEE");
ANSWER(default_sensor, nothing, "_ZN7android13SensorManager16getDefaultSensorEi");

ANSWER(event_queue, no_queue, "_ZN7android13SensorManager16createEventQueueENS_7String8EiNS_8String16E");
ANSWER(channel, not_possible, "_ZN7android13SensorManager19createDirectChannelEmiPK13native_handle");
ANSWER(device_channel, not_possible, "_ZN7android13SensorManager19createDirectChannelEimiPK13native_handle");
ANSWER(configure_channel, not_possible, "_ZN7android13SensorManager22configureDirectChannelEiii");
ANSWER(destroy_channel, nothing, "_ZN7android13SensorManager20destroyDirectChannelEi");
ANSWER(parameter, not_possible,
       "_ZN7android13SensorManager21setOperationParameterEiiRKNS_6VectorIfEERKNS1_IiEE");

/* Who is to be told of a change: there will be none. */
ANSWER(listener, nothing,
       "_ZN7android13SensorManager22registerClientListenerERKNS_2spINS_8hardware6sensor21ISensorClient"
       "ListenerEEE");
/* Test sensors fed from outside: off. */
ANSWER(injection, nothing, "_ZN7android13SensorManager22isDataInjectionEnabledEv");
ANSWER(replay_injection, nothing, "_ZN7android13SensorManager28isReplayDataInjectionEnabledEv");
ANSWER(bypass_injection, nothing, "_ZN7android13SensorManager37isHalBypassReplayDataInjectionEnabledEv");
