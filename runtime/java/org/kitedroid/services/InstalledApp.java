package org.kitedroid.services;

import android.content.ComponentName;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ActivityInfo;
import android.content.pm.ApplicationInfo;
import android.content.pm.ComponentInfo;
import android.content.pm.PackageInfo;
import android.content.pm.ProviderInfo;
import android.content.pm.ResolveInfo;
import android.content.pm.ServiceInfo;
import android.os.Bundle;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;

/**
 * The one app of this process, as read from its package, and what it may do. The package, permission and
 * activity task services answer from this and know nothing else.
 *
 * @param filters what each activity offers to do: its class to the manifest's intent filters
 */
public record InstalledApp(PackageInfo info, Map<String, List<IntentFilter>> filters, Grants grants) {
    /**
     * The first number Android gives an app. The box runs it as this one (host/kitedroid/box.py), because
     * Android lets number 0 do everything (T24).
     */
    public static final int UID = 10100;

    private static final String TAG = "kite-droid";

    public static InstalledApp of(PackageInfo info, Map<String, List<IntentFilter>> filters) {
        optOut(info.applicationInfo);
        return new InstalledApp(info, Map.copyOf(filters), Grants.of(info, new PlatformPermissions()));
    }

    /**
     * The web view reads an app's wishes from its manifest: here no app has it report how it is used, nor
     * ask a service whether an address is safe.
     */
    private static void optOut(ApplicationInfo application) {
        if (application != null) {
            Bundle wishes = application.metaData == null ? new Bundle() : new Bundle(application.metaData);
            wishes.putBoolean("android.webkit.WebView.MetricsOptOut", true);
            wishes.putBoolean("android.webkit.WebView.EnableSafeBrowsing", false);
            application.metaData = wishes;
        }
    }

    /**
     * What the desktop's side answered while the app runs, by its words ({@link Grants#toldBy}): what is
     * allowed, and what was refused once. A refusal of {@code asked} that is in neither is the last.
     */
    public void answered(List<String> asked, List<String> allowed, List<String> again) {
        grants.forget(Set.copyOf(asked));
        grants.allow(Grants.toldBy(String.join(",", allowed)));
        grants.refusedOnce(Grants.toldBy(String.join(",", again)));
    }

    /** Whether the app has this permission now, as {@link Grants} decides. */
    public boolean holds(String permission) {
        return grants.holds(permission);
    }

    /** The activity of this class that may be started, or null. */
    public ActivityInfo activity(String className) {
        ActivityInfo found = named(info.activities, className);
        return found != null && found.enabled && found.applicationInfo.enabled ? found : null;
    }

    /**
     * The activities that offer to do what an intent without a class asks, matched as Android matches: by its
     * {@link IntentFilter}, the best first. Only this app's are known; whether one is exported is of no
     * account within it.
     *
     * @param type the intent's MIME type as resolved, or null
     * @param defaultOnly as for {@code startActivity}: the filter must name the default category
     */
    public List<ResolveInfo> activitiesFor(Intent intent, String type, boolean defaultOnly) {
        ComponentName asked = intent.getComponent();
        if (asked != null) {
            ActivityInfo one = asked.getPackageName().equals(name()) ? activity(asked.getClassName()) : null;
            return one == null ? List.of() : List.of(resolved(one, 0, false));
        }
        if (intent.getPackage() != null && !intent.getPackage().equals(name())) {
            return List.of();
        }
        List<ResolveInfo> found = new ArrayList<>();
        for (ActivityInfo activity : info.activities == null ? new ActivityInfo[0] : info.activities) {
            if (activity(activity.name) == null) {
                continue;
            }
            for (IntentFilter filter : filters.getOrDefault(activity.name, List.of())) {
                int match = filter.match(intent.getAction(), type, intent.getScheme(), intent.getData(),
                        intent.getCategories(), TAG);
                if (match >= 0 && (!defaultOnly || filter.hasCategory(Intent.CATEGORY_DEFAULT))) {
                    found.add(resolved(activity, match, filter.hasCategory(Intent.CATEGORY_DEFAULT)));
                    break;
                }
            }
        }
        // A phone would ask its owner which; here the better match wins, then the manifest's order.
        found.sort(Comparator.<ResolveInfo>comparingInt(one -> one.match).reversed());
        return found;
    }

    /**
     * The app's own services that offer to do what the intent asks. Finding them is all there is: no service
     * runs yet (M7), but an app that looks for its own must not be told it has none.
     */
    public List<ResolveInfo> servicesFor(Intent intent, String type) {
        ComponentName asked = intent.getComponent();
        String wanted = asked != null ? asked.getPackageName() : intent.getPackage();
        List<ResolveInfo> found = new ArrayList<>();
        if (wanted != null && !wanted.equals(name())) {
            return found;
        }
        for (ServiceInfo service : info.services == null ? new ServiceInfo[0] : info.services) {
            boolean matches = asked != null
                    ? service.name.equals(asked.getClassName())
                    : filters.getOrDefault(service.name, List.of()).stream().anyMatch(filter -> filter.match(
                            intent.getAction(), type, intent.getScheme(), intent.getData(),
                            intent.getCategories(), TAG) >= 0);
            if (matches && service.enabled) {
                ResolveInfo one = new ResolveInfo();
                one.serviceInfo = new ServiceInfo(service);
                found.add(one);
            }
        }
        return found;
    }

    private static ResolveInfo resolved(ActivityInfo activity, int match, boolean isDefault) {
        ResolveInfo one = new ResolveInfo();
        one.activityInfo = new ActivityInfo(activity);
        one.match = match;
        one.isDefault = isDefault;
        return one;
    }

    public String name() {
        return info.packageName;
    }

    /** Another after an update. */
    public long version() {
        return info.getLongVersionCode();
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
