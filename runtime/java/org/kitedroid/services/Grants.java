package org.kitedroid.services;

import android.app.AppOpsManager;
import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PermissionInfo;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Function;

/**
 * Which permissions the app holds. Nothing is held unless a rule here says so: what nobody has heard of is
 * not held, and neither is anything a phone would ask its owner about.
 *
 * <p>A permission is held when the app asks for it in its manifest and either it is of the normal level, or
 * the app declares it itself and it is a signature one (the app is signed with its own key, as on a phone).
 * Where Android and the app both declare a name, Android's level counts.
 */
final class Grants {
    /**
     * The part of a level that is its kind, the rest being flags:
     * {@code PermissionInfo.PROTECTION_MASK_BASE}, which is deprecated, though Android's manifest still gives
     * one number for both.
     */
    private static final int BASE = 0xf;

    private final Set<String> asked;
    /** What the app declares: name to level. */
    private final Map<String, Integer> own;
    /** Android's own: the level of a name, or null where Android has no such permission. */
    private final Function<String, Integer> android;

    Grants(Set<String> asked, Map<String, Integer> own, Function<String, Integer> android) {
        this.asked = Set.copyOf(asked);
        this.own = Map.copyOf(own);
        this.android = android;
    }

    static Grants of(PackageInfo info, Function<String, Integer> android) {
        String[] asked = info.requestedPermissions;
        Map<String, Integer> own = new HashMap<>();
        if (info.permissions != null) {
            for (PermissionInfo permission : info.permissions) {
                own.put(permission.name, permission.getProtection() | permission.getProtectionFlags());
            }
        }
        return new Grants(asked == null ? Set.of() : Set.copyOf(List.of(asked)), own, android);
    }

    boolean holds(String permission) {
        if (permission == null || !asked.contains(permission)) {
            return false;
        }
        Integer level = android.apply(permission);
        if (level != null) {
            return isNormal(level);
        }
        level = own.get(permission);
        return level != null && (isNormal(level) || base(level) == PermissionInfo.PROTECTION_SIGNATURE);
    }

    /** What an app is told before it asks the user (T25): a {@code Context.PERMISSION_REQUEST_STATE_*}. */
    int requestState(String permission) {
        if (holds(permission)) {
            return Context.PERMISSION_REQUEST_STATE_GRANTED;
        }
        Integer level = android.apply(permission);
        if (level == null) {
            level = own.get(permission);
        }
        boolean userDecides = asked.contains(permission)
                && level != null
                && base(level) == PermissionInfo.PROTECTION_DANGEROUS;
        return userDecides
                ? Context.PERMISSION_REQUEST_STATE_REQUESTABLE
                : Context.PERMISSION_REQUEST_STATE_UNREQUESTABLE;
    }

    /**
     * What {@code AppOpsManager} says of an operation that belongs to this permission: a {@code MODE_*}. One
     * that the owner switches on in the settings says "default", as on a new phone, and Android's code then
     * asks for the permission, which is not held.
     */
    int opMode(String permission) {
        Integer level = android.apply(permission);
        if (level == null) {
            level = own.get(permission);
        }
        if (level != null && isSwitched(level)) {
            return AppOpsManager.MODE_DEFAULT;
        }
        return holds(permission) ? AppOpsManager.MODE_ALLOWED : AppOpsManager.MODE_IGNORED;
    }

    /** Normal, and not one of those the user switches on in the settings. */
    private static boolean isNormal(int level) {
        return base(level) == PermissionInfo.PROTECTION_NORMAL && !isSwitched(level);
    }

    private static boolean isSwitched(int level) {
        return (level & PermissionInfo.PROTECTION_FLAG_APPOP) != 0;
    }

    private static int base(int level) {
        return level & BASE;
    }
}
