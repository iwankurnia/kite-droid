package org.kitedroid.media;

import android.media.audiofx.AudioEffect;
import android.os.Parcel;
import java.util.Arrays;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Map;

/**
 * AudioEffect's native methods: effects are accepted and remember whether they are on, though the sound is
 * not changed and every setting reads as nought (T31). VLC asks for DynamicsProcessing and stops without it.
 */
public final class Effects {
    private static final int SUCCESS = 0;
    private static final Map<Object, Boolean> ENABLED = Collections.synchronizedMap(new IdentityHashMap<>());
    private static int lastId;

    private Effects() {}

    private static synchronized int nextId() {
        lastId = lastId >= 0x7ffffffe ? 1 : lastId + 1;
        return lastId;
    }

    public static void native_init(Object self) {}

    public static int native_setup(Object effect, Object weak, String type, String uuid, int priority,
            int audioSession, int deviceType, String deviceAddress, int[] id, Object[] desc,
            Parcel parcel, boolean probe) {
        if (id != null && id.length > 0) {
            id[0] = nextId();
        }
        if (desc != null && desc.length > 0) {
            desc[0] = new AudioEffect.Descriptor(type, uuid, AudioEffect.EFFECT_INSERT, "kite-droid",
                    "kite-droid");
        }
        synchronized (ENABLED) {
            ENABLED.put(effect, false);
        }
        return SUCCESS;
    }

    public static void native_finalize(Object effect) {
        native_release(effect);
    }

    public static void native_release(Object effect) {
        synchronized (ENABLED) {
            ENABLED.remove(effect);
        }
    }

    public static int native_setEnabled(Object effect, boolean enabled) {
        synchronized (ENABLED) {
            ENABLED.put(effect, enabled);
        }
        return SUCCESS;
    }

    public static boolean native_getEnabled(Object effect) {
        synchronized (ENABLED) {
            return Boolean.TRUE.equals(ENABLED.get(effect));
        }
    }

    public static boolean native_hasControl(Object effect) {
        return true;
    }

    public static int native_setParameter(Object effect, int psize, byte[] param, int vsize,
            byte[] value) {
        return SUCCESS;
    }

    public static int native_getParameter(Object effect, int psize, byte[] param, int vsize,
            byte[] value) {
        // The answer is how many bytes were read, and AudioEffect takes any other for a failure. Every
        // setting reads as nought.
        Arrays.fill(value, 0, vsize, (byte) 0);
        return vsize;
    }

    public static int native_command(Object effect, int cmdCode, int cmdSize, byte[] command,
            int replySize, byte[] reply) {
        return SUCCESS;
    }

    public static Object[] native_query_effects(Object self) {
        return new AudioEffect.Descriptor[0];
    }

    public static Object[] native_query_pre_processing(Object self, int audioSession) {
        return new AudioEffect.Descriptor[0];
    }
}
