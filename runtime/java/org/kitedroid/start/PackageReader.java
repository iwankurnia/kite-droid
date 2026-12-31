package org.kitedroid.start;

import android.content.IntentFilter;
import android.content.pm.ApplicationInfo;
import android.content.pm.ComponentInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.ApkAssets;
import android.content.res.XmlResourceParser;
import android.os.Build;
import android.os.UserHandle;
import com.android.internal.compat.CompatibilityRules;
import com.android.internal.pm.parsing.PackageInfoCommonUtils;
import com.android.internal.pm.parsing.PackageParser2;
import com.android.internal.pm.parsing.PackageParserException;
import com.android.internal.pm.parsing.pkg.ParsedPackage;
import com.android.internal.pm.pkg.component.ParsedActivity;
import com.android.internal.pm.pkg.component.ParsedIntentInfo;
import com.android.internal.pm.pkg.parsing.ParsingPackageUtils;
import java.io.File;
import java.io.IOException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.zip.ZipFile;
import org.kitedroid.services.InstalledApp;
import org.xmlpull.v1.XmlPullParserException;

/**
 * Reads a package file as Android would, and says where its app lives here. Everything in the file is from
 * outside: nothing of it is used before it is checked.
 */
final class PackageReader {
    private static final long FLAGS = PackageManager.GET_ACTIVITIES
            | PackageManager.GET_RECEIVERS
            | PackageManager.GET_SERVICES
            | PackageManager.GET_PROVIDERS
            | PackageManager.GET_META_DATA
            | PackageManager.GET_PERMISSIONS
            | PackageManager.GET_CONFIGURATIONS
            | PackageManager.GET_INSTRUMENTATION
            | PackageManager.GET_URI_PERMISSION_PATTERNS
            | PackageManager.GET_SIGNING_CERTIFICATES
            | PackageManager.MATCH_DISABLED_COMPONENTS
            // Without these two the parts are left out; the package manager adds them for its caller.
            | PackageManager.MATCH_DIRECT_BOOT_AWARE
            | PackageManager.MATCH_DIRECT_BOOT_UNAWARE;

    /** Parts of letters, digits and underscores, with dots between: narrower than what Android lets pass. */
    private static final Pattern NAME = Pattern.compile("[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)+");
    /** A name becomes a folder's name. */
    private static final int LONGEST = 223;

    private static final String MANIFEST = "AndroidManifest.xml";

    private PackageReader() {}

    static InstalledApp read(PackageManager packages, File apk) throws BadPackage {
        lookInto(apk);
        Parsed parsed = parse(packages, apk);
        PackageInfo info = parsed.info();
        String name = info.packageName;
        if (name == null || name.length() > LONGEST || !NAME.matcher(name).matches()) {
            // Not quoted: whatever is in it would go to the terminal.
            throw new BadPackage("its package name is not one that an app may have");
        }
        place(info.applicationInfo, name, apk);
        ComponentInfo[][] kinds = {info.activities, info.receivers, info.services, info.providers};
        for (ComponentInfo[] parts : kinds) {
            for (ComponentInfo part : parts == null ? new ComponentInfo[0] : parts) {
                part.applicationInfo = info.applicationInfo;
            }
        }
        return InstalledApp.of(info, parsed.filters());
    }

    /**
     * The mistakes anybody can make, a wrong or a half file, are told apart here: Android's parser says of
     * each only that it failed, and fills its log with where.
     */
    private static void lookInto(File apk) throws BadPackage {
        try (ZipFile zip = new ZipFile(apk)) {
            if (zip.getEntry(MANIFEST) == null) {
                throw new BadPackage("there is no " + MANIFEST + " in it: it is not an app's package");
            }
        } catch (IOException error) {
            throw new BadPackage("it is not a whole zip file: broken, cut off or not a package", error);
        }
        try {
            ApkAssets assets = ApkAssets.loadFromPath(apk.getPath());
            try (XmlResourceParser manifest = assets.openXml(MANIFEST)) {
                manifest.next();
            } finally {
                assets.close();
            }
        } catch (IOException | XmlPullParserException error) {
            throw new BadPackage("its " + MANIFEST + " is damaged", error);
        }
    }

    /** What a package file says of its app: the parts, and what each activity offers to do. */
    private record Parsed(PackageInfo info, Map<String, List<IntentFilter>> filters) {}

    /**
     * As {@code PackageManager.getPackageArchiveInfo} does it, which drops the intent filters on the way: so
     * the same is done here, and they are kept.
     */
    private static Parsed parse(PackageManager packages, File apk) throws BadPackage {
        String unreadable = "Android cannot read its package: it is damaged, or not signed as it must be";
        try (PackageParser2 parser = new PackageParser2(null, null, null, new Phone(packages))) {
            ParsedPackage parsed =
                    parser.parsePackage(apk, ParsingPackageUtils.PARSE_COLLECT_CERTIFICATES, false);
            parsed.hideAsFinal();
            PackageInfo info = PackageInfoCommonUtils.generate(parsed, FLAGS, UserHandle.myUserId());
            if (info == null || info.applicationInfo == null) {
                throw new BadPackage(unreadable);
            }
            Map<String, List<IntentFilter>> filters = new HashMap<>();
            for (ParsedActivity activity : parsed.getActivities()) {
                filters.put(activity.getName(),
                        activity.getIntents().stream().map(ParsedIntentInfo::getIntentFilter).toList());
            }
            return new Parsed(info, filters);
        } catch (PackageParserException | RuntimeException error) {
            // Android's parser catches what it expects; a file made to upset it can do other things.
            throw new BadPackage(unreadable, error);
        }
    }

    /** What Android's parser asks of the phone it is on. */
    private static final class Phone extends PackageParser2.Callback {
        private final PackageManager packages;

        Phone(PackageManager packages) {
            this.packages = packages;
        }

        @Override
        public boolean hasFeature(String feature) {
            return packages.hasSystemFeature(feature);
        }

        @Override
        public Set<String> getHiddenApiWhitelistedApps() {
            return Set.of();
        }

        @Override
        public Set<String> getInstallConstraintsAllowlist() {
            return Set.of();
        }

        @Override
        public boolean isChangeEnabled(long change, ApplicationInfo app) {
            return CompatibilityRules.isChangeEnabled(change, app.targetSdkVersion);
        }
    }

    /** Fills in what the system of a phone would: who the app is and where its things are. */
    private static void place(ApplicationInfo app, String name, File apk) {
        app.sourceDir = app.publicSourceDir = apk.getPath();
        app.uid = InstalledApp.UID;
        app.dataDir = app.credentialProtectedDataDir = "/data/user/0/" + name;
        app.deviceProtectedDataDir = "/data/user_de/0/" + name;
        // Nothing is put there yet: libraries are loaded from inside the package.
        app.nativeLibraryDir = app.nativeLibraryRootDir = "/data/app-lib/" + name;
        app.primaryCpuAbi = Build.SUPPORTED_ABIS[0];
        if (app.processName == null) {
            app.processName = name;
        }
    }
}
