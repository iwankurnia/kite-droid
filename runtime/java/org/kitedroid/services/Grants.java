package org.kitedroid.services;

import android.app.AppOpsManager;
import android.content.Context;
import android.content.pm.PackageInfo;
import android.content.pm.PermissionInfo;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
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

    /** What the person's switches give, by the folders the box shows (door/media.py). */
    private final Set<String> allowed = ConcurrentHashMap.newKeySet();
    /** Refused once by the person: the app may say why it wants it, and ask again. */
    private final Set<String> again = ConcurrentHashMap.newKeySet();
    /**
     * Android's normal permissions that the desktop's side grants (host/kitedroid/permissions.py), or null
     * where no desktop's side says (a run without the helper): then every normal one.
     */
    private final Set<String> installed;
    private final Set<String> asked;
    /** What the app declares: name to level. */
    private final Map<String, Integer> own;
    /** Android's own: the level of a name, or null where Android has no such permission. */
    private final Function<String, Integer> android;

    Grants(Set<String> asked, Map<String, Integer> own, Function<String, Integer> android) {
        this(asked, own, android, Set.of());
    }

    Grants(Set<String> asked, Map<String, Integer> own, Function<String, Integer> android,
            Set<String> allowed) {
        this(asked, own, android, allowed, null);
    }

    Grants(Set<String> asked, Map<String, Integer> own, Function<String, Integer> android,
            Set<String> allowed, Set<String> installed) {
        this.installed = installed == null ? null : Set.copyOf(installed);
        this.allowed.addAll(allowed);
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
        String install = System.getenv("KD_INSTALL");
        Set<String> allowed = new HashSet<>(sharedBy(System.getenv("KD_SHARED")));
        allowed.addAll(toldBy(System.getenv("KD_ALLOWED")));
        Grants grants = new Grants(asked == null ? Set.of() : Set.copyOf(List.of(asked)), own, android,
                allowed, install == null ? null : Set.of(install.split(",")));
        grants.refusedOnce(toldBy(System.getenv("KD_AGAIN")));
        return grants;
    }

    /**
     * The permissions behind the desktop's words, with commas between: {@code camera}, {@code microphone},
     * {@code notifications}, and a folder's name ({@code Pictures}).
     */
    static Set<String> toldBy(String words) {
        Set<String> found = new HashSet<>();
        for (String word : words == null ? new String[0] : words.split(",")) {
            switch (word) {
                case "camera" -> found.add("android.permission.CAMERA");
                case "microphone" -> found.add("android.permission.RECORD_AUDIO");
                case "notifications" -> found.add("android.permission.POST_NOTIFICATIONS");
                case "" -> { }
                default -> found.addAll(sharedBy(word));
            }
        }
        return found;
    }

    /**
     * The permissions that go with the folders shown: {@code shared} is their names with commas between,
     * with {@code :w} where the folder may be written.
     */
    static Set<String> sharedBy(String shared) {
        Set<String> given = new HashSet<>();
        for (String folder : shared == null ? new String[0] : shared.split(",")) {
            boolean write = folder.endsWith(":w");
            given.add("android.permission.READ_EXTERNAL_STORAGE");
            String name = write ? folder.substring(0, folder.length() - 2) : folder;
            switch (name) {
                case "Pictures" -> given.add("android.permission.READ_MEDIA_IMAGES");
                case "Movies" -> given.add("android.permission.READ_MEDIA_VIDEO");
                case "Music" -> given.add("android.permission.READ_MEDIA_AUDIO");
                default -> { }
            }
            // Where a picture was taken is in the file, which is handed over whole: saying no would be
            // untrue, and an app that is refused this asks again without end.
            if (name.equals("Pictures") || name.equals("Movies")) {
                given.add("android.permission.ACCESS_MEDIA_LOCATION");
            }
            if (write) {
                given.add("android.permission.WRITE_EXTERNAL_STORAGE");
                given.add("android.permission.MANAGE_EXTERNAL_STORAGE");
            }
        }
        return given;
    }

    void allow(Set<String> more) {
        allowed.addAll(more);
    }

    /** What is refused once now; it replaces what was before for these permissions. */
    void refusedOnce(Set<String> permissions) {
        again.addAll(permissions);
    }

    /** No longer to be explained: granted, or refused for good. */
    void forget(Set<String> permissions) {
        again.removeAll(permissions);
    }

    /** {@code shouldShowRequestPermissionRationale}. */
    boolean explains(String permission) {
        return again.contains(permission) && !holds(permission);
    }

    boolean holds(String permission) {
        if (permission == null || !asked.contains(permission)) {
            return false;
        }
        if (allowed.contains(permission)) {
            return true;
        }
        Integer level = android.apply(permission);
        if (level != null) {
            return isNormal(level) && (installed == null || installed.contains(permission));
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
        if (level != null && isSwitched(level) && !holds(permission)) {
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
