package org.kitedroid.services;

import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.ApplicationInfo;
import android.content.pm.FeatureInfo;
import android.content.pm.IPackageManager;
import android.content.pm.InstallSourceInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.ParceledListSlice;
import android.content.pm.ProviderInfo;
import android.content.pm.ResolveInfo;
import android.content.pm.ServiceInfo;
import android.provider.DocumentsContract;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
import org.kitedroid.Parcels;
import org.kitedroid.files.PickedFiles;
import org.kitedroid.files.SharedFiles;
import org.kitedroid.screens.Outside;

/**
 * The package service of a phone that has this one app and no other. Every answer is a copy, as it would be
 * after a real call: apps change what they are given.
 */
final class PackageHandler extends Handler {
    /** What Android answers for a package or a number that it does not know. */
    private static final int NO_UID = -1;

    private final AppHolder app;
    private final WebViewHandler web;
    private final Map<String, FeatureInfo> features;

    private final SharedFiles files;

    PackageHandler(AppHolder app, Map<String, FeatureInfo> features, WebViewHandler web,
            SharedFiles files) {
        super(IPackageManager.class);
        this.app = app;
        // Not Map.copyOf: Android's ArrayMap cannot be turned into an array of its entries.
        this.features = new HashMap<>(features);
        this.web = web;
        this.files = files;
    }

    /** The web view is seen beside the app, as a package of the system's is, once it was asked for. */
    private PackageInfo webView(String packageName) {
        PackageInfo found = web == null ? null : web.held.get();
        return found != null && found.packageName.equals(packageName) ? found : null;
    }

    PackageInfo getPackageInfo(String packageName, long flags, int userId) {
        InstalledApp held = app.called(packageName);
        if (held != null) {
            return Parcels.copy(held.info(), PackageInfo.CREATOR);
        }
        PackageInfo view = webView(packageName);
        return view == null ? null : Parcels.copy(view, PackageInfo.CREATOR);
    }

    ApplicationInfo getApplicationInfo(String packageName, long flags, int userId) {
        InstalledApp held = app.called(packageName);
        if (held != null) {
            return new ApplicationInfo(held.application());
        }
        PackageInfo view = webView(packageName);
        return view == null ? null : new ApplicationInfo(view.applicationInfo);
    }

    boolean isPackageAvailable(String packageName, int userId) {
        return app.called(packageName) != null;
    }

    int getPackageUid(String packageName, long flags, int userId) {
        return app.called(packageName) == null ? NO_UID : InstalledApp.UID;
    }

    String[] getPackagesForUid(int uid) {
        InstalledApp held = app.runningAs(uid);
        return held == null ? null : new String[] {held.name()};
    }

    String getNameForUid(int uid) {
        InstalledApp held = app.runningAs(uid);
        return held == null ? null : held.name();
    }

    int getTargetSdkVersion(String packageName) {
        InstalledApp held = app.called(packageName);
        return held == null ? NO_UID : held.application().targetSdkVersion;
    }

    /** Nobody installed it: no store, no installer. */
    InstallSourceInfo getInstallSourceInfo(String packageName, int userId) {
        return app.called(packageName) == null ? null : new InstallSourceInfo(null, null, null, null);
    }

    ActivityInfo getActivityInfo(ComponentName component, long flags, int userId) {
        InstalledApp held = app.called(component.getPackageName());
        ActivityInfo found = held == null
                ? null
                : InstalledApp.named(held.info().activities, component.getClassName());
        return visible(found, flags) ? Parcels.copy(found, ActivityInfo.CREATOR) : null;
    }

    /* Who would do what an intent asks: this app's activities, as far as they offer to (M4.5 adds more). */

    ResolveInfo resolveIntent(Intent intent, String type, long flags, int userId) {
        List<ResolveInfo> found = activities(intent, type, flags);
        return found.isEmpty() ? null : found.get(0);
    }

    ParceledListSlice<ResolveInfo> queryIntentActivities(Intent intent, String type, long flags, int userId) {
        return new ParceledListSlice<>(activities(intent, type, flags));
    }

    ParceledListSlice<ResolveInfo> queryIntentServices(Intent intent, String type, long flags, int userId) {
        InstalledApp held = app.get();
        return new ParceledListSlice<>(held == null ? List.of() : held.servicesFor(intent, type));
    }

    private List<ResolveInfo> activities(Intent intent, String type, long flags) {
        InstalledApp held = app.get();
        if (held == null) {
            return new ArrayList<>();
        }
        // Apps ask before they start a picker. It is the desktop's window, so no activity of anybody's.
        if (files != null && SharedFiles.answers(intent, held.name())) {
            return List.of(picker());
        }
        boolean defaultOnly = (flags & PackageManager.MATCH_DEFAULT_ONLY) != 0;
        List<ResolveInfo> found = held.activitiesFor(intent, type, defaultOnly).stream()
                .map(one -> Parcels.copy(one, ResolveInfo.CREATOR))
                .collect(Collectors.toList());
        // Many apps hide their button where nothing would answer.
        String named = intent.getPackage();
        if (found.isEmpty() && (named == null || named.equals(Outside.PACKAGE))
                && Outside.would(intent, held.name())) {
            found.add(standIn(Outside.PACKAGE, "Open", "Desktop"));
        }
        return found;
    }

    ActivityInfo getReceiverInfo(ComponentName component, long flags, int userId) {
        InstalledApp held = app.called(component.getPackageName());
        ActivityInfo found = held == null
                ? null
                : InstalledApp.named(held.info().receivers, component.getClassName());
        return visible(found, flags) ? Parcels.copy(found, ActivityInfo.CREATOR) : null;
    }

    ServiceInfo getServiceInfo(ComponentName component, long flags, int userId) {
        PackageInfo view = webView(component.getPackageName());
        if (view != null) {
            ServiceInfo drawing = InstalledApp.named(view.services, component.getClassName());
            return drawing == null ? null : new ServiceInfo(drawing);
        }
        InstalledApp held = app.called(component.getPackageName());
        ServiceInfo found = held == null
                ? null
                : InstalledApp.named(held.info().services, component.getClassName());
        return found != null && (found.enabled || matchesDisabled(flags))
                ? Parcels.copy(found, ServiceInfo.CREATOR)
                : null;
    }

    ProviderInfo getProviderInfo(ComponentName component, long flags, int userId) {
        InstalledApp held = app.called(component.getPackageName());
        ProviderInfo found = held == null
                ? null
                : InstalledApp.named(held.info().providers, component.getClassName());
        return found != null && (found.enabled || matchesDisabled(flags))
                ? Parcels.copy(found, ProviderInfo.CREATOR)
                : null;
    }

    /** {@code DocumentsContract.isDocumentUri} looks for a documents provider this way. */
    ParceledListSlice<ResolveInfo> queryIntentContentProviders(Intent intent, String type, long flags,
            int userId) {
        List<ResolveInfo> found = new ArrayList<>();
        ProviderInfo ours = files == null ? null : files.providerInfo(PickedFiles.AUTHORITY);
        if (ours != null && DocumentsContract.PROVIDER_INTERFACE.equals(intent.getAction())) {
            ResolveInfo one = new ResolveInfo();
            one.providerInfo = ours;
            found.add(one);
        }
        return new ParceledListSlice<>(found);
    }

    private static ResolveInfo picker() {
        return standIn("org.kitedroid.files", "Question", null);
    }

    /** An activity of nobody's: the desktop does what it stands for. */
    private static ResolveInfo standIn(String packageName, String name, String label) {
        ResolveInfo one = new ResolveInfo();
        one.activityInfo = new ActivityInfo();
        one.activityInfo.packageName = packageName;
        one.activityInfo.name = packageName + "." + name;
        one.activityInfo.nonLocalizedLabel = label;
        one.activityInfo.exported = true;
        one.activityInfo.applicationInfo = new ApplicationInfo();
        one.activityInfo.applicationInfo.packageName = one.activityInfo.packageName;
        return one;
    }

    ProviderInfo resolveContentProvider(String authority, long flags, int userId) {
        ProviderInfo shelf = files == null ? null : files.providerInfo(authority);
        if (shelf != null) {
            return shelf;
        }
        InstalledApp held = app.get();
        ProviderInfo found = held == null ? null : held.provider(authority);
        return found == null ? null : Parcels.copy(found, ProviderInfo.CREATOR);
    }

    boolean hasSystemFeature(String name, int version) {
        FeatureInfo feature = features.get(name);
        return feature != null && feature.version >= version;
    }

    ParceledListSlice<FeatureInfo> getSystemAvailableFeatures() {
        return new ParceledListSlice<>(new ArrayList<>(features.values()));
    }

    int checkPermission(String permission, String packageName, int userId) {
        return AppHolder.answer(app.called(packageName), permission);
    }

    int checkUidPermission(String permission, int uid) {
        return AppHolder.answer(app.runningAs(uid), permission);
    }

    /** Left unanswered this would say 0, "the signatures match", for any two names. */
    int checkSignatures(String one, String other, int userId) {
        return app.called(one) != null && app.called(other) != null
                ? PackageManager.SIGNATURE_MATCH
                : PackageManager.SIGNATURE_UNKNOWN_PACKAGE;
    }

    int checkUidSignatures(int one, int other) {
        return app.runningAs(one) != null && app.runningAs(other) != null
                ? PackageManager.SIGNATURE_MATCH
                : PackageManager.SIGNATURE_UNKNOWN_PACKAGE;
    }

    private static boolean visible(ActivityInfo found, long flags) {
        return found != null && (found.enabled || matchesDisabled(flags));
    }

    private static boolean matchesDisabled(long flags) {
        return (flags & PackageManager.MATCH_DISABLED_COMPONENTS) != 0;
    }
}
