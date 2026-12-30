package org.kitedroid.services;

import android.content.pm.ParceledListSlice;
import com.android.internal.infra.AndroidFuture;
import java.lang.reflect.Array;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * What an unanswered call returns: nothing, in the shape the caller expects. A new object each time, because
 * callers change what they are given.
 */
final class Empty {
    private Empty() {}

    static Object of(Class<?> type) {
        if (type == void.class) {
            return null;
        }
        if (type.isPrimitive()) {
            // A new array of one holds that type's zero, or false.
            return Array.get(Array.newInstance(type, 1), 0);
        }
        if (type.isArray()) {
            return Array.newInstance(type.getComponentType(), 0);
        }
        if (type == List.class) {
            return new ArrayList<>();
        }
        if (type == Map.class) {
            return new HashMap<>();
        }
        if (type == ParceledListSlice.class) {
            return ParceledListSlice.emptyList();
        }
        if (type == AndroidFuture.class) {
            return AndroidFuture.completedFuture(null);
        }
        return null;
    }
}
