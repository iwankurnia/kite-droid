package org.kitedroid.services;

import android.content.pm.ApplicationInfo;
import android.content.pm.ComponentInfo;
import android.content.pm.PackageInfo;
import android.content.pm.ProviderInfo;
import java.util.Arrays;
import java.util.List;
import java.util.stream.Stream;

/**
 * The one app of this process, as read from its package, and what it may do. The package and permission
 * services answer from this and know nothing else.
 */
public record InstalledApp(PackageInfo info, Grants grants) {
    /**
     * The first number Android gives an app. It is only what the app is told, here and by {@code getuid}
     * (runtime/native/binder.c): the process stays the container's user, 0, until M3.2 makes a box in which
     * it really runs as this one (T24).
     */
    public static final int UID = 10100;

    public static InstalledApp of(PackageInfo info) {
        return new InstalledApp(info, Grants.of(info, new PlatformPermissions()));
    }

    public String name() {
        return info.packageName;
    }

    public ApplicationInfo application() {
        return info.applicationInfo;
    }

    /** The providers of that process, in the order Android makes them. */
    public List<ProviderInfo> providersOf(String process) {
        return Stream.ofNullable(info.providers)
                .flatMap(Arrays::stream)
                .filter(provider -> provider.enabled && process.equals(provider.processName))
                .sorted((one, other) -> Integer.compare(other.initOrder, one.initOrder))
                .toList();
    }

    /** The one whose `authority` this is, or null. A provider may carry several, separated by semicolons. */
    ProviderInfo provider(String authority) {
        return Stream.ofNullable(info.providers)
                .flatMap(Arrays::stream)
                .filter(provider -> provider.authority != null
                        && List.of(provider.authority.split(";")).contains(authority))
                .findFirst()
                .orElse(null);
    }

    static <T extends ComponentInfo> T named(T[] parts, String className) {
        return Stream.ofNullable(parts)
                .flatMap(Arrays::stream)
                .filter(part -> part.name.equals(className))
                .findFirst()
                .orElse(null);
    }
}
