package org.kitedroid.camera;

import java.util.HashMap;
import java.util.Map;

/** Who has which camera open. As on a phone, whoever opens it next takes it from the one before. */
final class Held {
    private static final Map<String, Runnable> HOLDERS = new HashMap<>();

    private Held() {}

    /** @param evict called when another takes it, on that one's thread */
    static void take(String id, Runnable evict) {
        Runnable before;
        synchronized (HOLDERS) {
            before = HOLDERS.put(id, evict);
        }
        if (before != null) {
            before.run();
        }
    }

    static void give(String id, Runnable evict) {
        synchronized (HOLDERS) {
            HOLDERS.remove(id, evict);
        }
    }
}
