package org.kitedroid.start;

import android.app.ActivityThread;
import android.app.AlarmManager;
import android.app.AppOpsManager;
import android.compat.Compatibility;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.PermissionChecker;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.hardware.Sensor;
import android.hardware.SensorManager;
import android.net.Uri;
import android.os.Binder;
import android.os.Environment;
import android.os.Process;
import android.provider.Settings;
import android.system.Os;
import android.view.OrientationEventListener;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.stream.Stream;
import org.kitedroid.Hidden;

/**
 * The test app (tests/apps/hello) in this process: first what there is of it after {@code prepare()}, then
 * what Android tells it once it is bound. tests/runtime/test_app.py runs this in a process of its own,
 * because a process is prepared once and bound once.
 */
public final class AppTest {
    private static final String NAME = "org.kitedroid.hello";
    private static final String OWN = NAME + ".permission.";
    private static final String APK = System.getenv("KD_TEST_APK");

    private static final Hidden.Field<ActivityThread, Map<String, ?>> LOADED =
            Hidden.field(ActivityThread.class, "mPackages");

    /** What could be found of the app when the process was only prepared. */
    private static final List<String> BEFORE;
    private static final Context APP;

    static {
        try {
            AppStart start = AppStart.prepare(Features.here(false));
            BEFORE = traces();
            APP = start.bind(new File(APK));
        } catch (BadPackage | StartFailed error) {
            throw new AssertionError(error);
        }
    }

    /** M8.3 prepares once for every app: nothing of one may be there by then. */
    public void testPreparingKnowsNothingOfTheApp() {
        assert BEFORE.isEmpty() : BEFORE;
    }

    /** Or the test above would pass because its checks see nothing. */
    public void testAndBindingLeavesEveryOneOfThoseTraces() {
        List<String> after = traces();
        for (String trace : new String[] {"bound application", "loaded package", "file mapped or open",
                "data folder", "known to the package service", "class loader", "process name"}) {
            assert after.contains(trace) : trace + " is not seen even now: " + after;
        }
    }

    /** And asking costs no wait: Android's own code would look for its sensor service for five minutes. */
    public void testThereAreNoSensors() {
        long before = System.nanoTime();
        SensorManager sensors = APP.getSystemService(SensorManager.class);
        assert sensors.getSensorList(Sensor.TYPE_ALL).isEmpty() : sensors.getSensorList(Sensor.TYPE_ALL);
        assert sensors.getDynamicSensorList(Sensor.TYPE_ALL).isEmpty();
        assert sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) == null;
        OrientationEventListener turning = new OrientationEventListener(APP) {
            @Override
            public void onOrientationChanged(int degrees) {}
        };
        assert !turning.canDetectOrientation();
        turning.enable();
        turning.disable();
        long millis = (System.nanoTime() - before) / 1_000_000;
        assert millis < 1000 : millis + " ms";
    }

    /** T69. The app targets 37; the numbers are from the image's lists. */
    public void testBehaviourChangesFollowTheTargetVersion() {
        change(true, 416031865L); // from 37 on: PARCEL_HARDENING
        change(false, 527717849L); // after 37
        change(false, 360196209L); // from 10000 on
        change(false, 210856463L); // CHANGE_ALWAYS_DISABLED
        change(true, 209888056L); // CHANGE_ALWAYS_ENABLED
        change(true, 1L); // nothing known of it
        try {
            Changes.apply(30);
            change(false, 174664365L); // from 31 on
            change(false, 416031865L);
            // Of an APEX, not of the system: ENFORCE_READ_ONLY_JAVA_DCL, after 33.
            change(false, 218865702L);
            change(false, 210856463L);
            change(true, 209888056L);
            Changes.apply(31);
            change(true, 174664365L);
            Changes.apply(34);
            change(true, 218865702L);
        } finally {
            Changes.apply(37);
        }
    }

    public void testTheAppIsToldItsNumber() throws PackageManager.NameNotFoundException {
        PackageManager packages = APP.getPackageManager();
        // Not 0: Android grants that one everything without asking (T24).
        equal(10100, Process.myUid());
        equal(10100, Os.getuid());
        equal(10100, Binder.getCallingUid());
        equal(10100, APP.getApplicationInfo().uid);
        equal(10100, packages.getApplicationInfo(NAME, 0).uid);
        equal(10100, packages.getPackageUid(NAME, 0));
        equal(List.of(NAME), List.of(packages.getPackagesForUid(10100)));
    }

    public void testOnlyWhatARuleSaysIsGranted() {
        granted("android.permission.INTERNET");
        granted(OWN + "OWN");
        denied("android.permission.CAMERA");
        denied("android.permission.INSTALL_PACKAGES");
        denied(OWN + "ASKED");
        denied(OWN + "UNUSED");
        denied("org.example.NOBODY_HAS_HEARD_OF_IT");
        // Normal, but the app does not ask for it.
        denied("android.permission.VIBRATE");
        // Android asks about "the caller" here, which the app itself is.
        equal(PackageManager.PERMISSION_DENIED,
                APP.checkCallingOrSelfPermission("android.permission.CAMERA"));
    }

    public void testEveryWayOfAskingSaysTheSame() {
        PackageManager packages = APP.getPackageManager();
        String internet = "android.permission.INTERNET";
        equal(PackageManager.PERMISSION_GRANTED, packages.checkPermission(internet, NAME));
        equal(PackageManager.PERMISSION_DENIED, packages.checkPermission("android.permission.CAMERA", NAME));
        equal(PackageManager.PERMISSION_DENIED,
                packages.checkPermission("android.permission.INTERNET", "com.google.android.gms"));
        equal(PackageManager.PERMISSION_DENIED,
                APP.checkPermission("android.permission.INTERNET", Process.myPid(), 10999));
        equal(PermissionChecker.PERMISSION_GRANTED,
                PermissionChecker.checkSelfPermissionForPreflight(APP, "android.permission.INTERNET"));
        assert PermissionChecker.checkSelfPermissionForPreflight(APP, "android.permission.CAMERA")
                != PermissionChecker.PERMISSION_GRANTED;
    }

    public void testWhatTheAppIsToldBeforeItAsks() {
        equal(Context.PERMISSION_REQUEST_STATE_GRANTED,
                APP.getPermissionRequestState("android.permission.INTERNET"));
        equal(Context.PERMISSION_REQUEST_STATE_REQUESTABLE,
                APP.getPermissionRequestState("android.permission.CAMERA"));
        equal(Context.PERMISSION_REQUEST_STATE_UNREQUESTABLE,
                APP.getPermissionRequestState("org.example.NOBODY_HAS_HEARD_OF_IT"));
    }

    /** Left to itself the app-ops service says "allowed" to everything (T62). */
    public void testAnOperationFollowsItsPermission() {
        operation(AppOpsManager.OPSTR_WAKE_LOCK, AppOpsManager.MODE_ALLOWED);
        // Dangerous and not granted; normal and not asked for.
        operation(AppOpsManager.OPSTR_CAMERA, AppOpsManager.MODE_IGNORED);
        operation(AppOpsManager.OPSTR_VIBRATE, AppOpsManager.MODE_IGNORED);
    }

    public void testWhatTheOwnerWouldSwitchOnIsOff() {
        for (String switched : new String[] {AppOpsManager.OPSTR_SYSTEM_ALERT_WINDOW,
                AppOpsManager.OPSTR_WRITE_SETTINGS, AppOpsManager.OPSTR_MANAGE_EXTERNAL_STORAGE,
                AppOpsManager.OPSTR_REQUEST_INSTALL_PACKAGES, AppOpsManager.OPSTR_GET_USAGE_STATS,
                AppOpsManager.OPSTR_SCHEDULE_EXACT_ALARM}) {
            // As on a new phone: "default", and then the permission decides, which is not held.
            operation(switched, AppOpsManager.MODE_DEFAULT);
        }
        assert !Settings.canDrawOverlays(APP);
        assert !Settings.System.canWrite(APP);
        assert !Environment.isExternalStorageManager();
        assert !APP.getPackageManager().canRequestPackageInstalls();
        assert !APP.getSystemService(AlarmManager.class).canScheduleExactAlarms();
    }

    public void testAnOrdinaryOperationIsAllowedToThisAppAlone() {
        operation(AppOpsManager.OPSTR_PICTURE_IN_PICTURE, AppOpsManager.MODE_ALLOWED);
        AppOpsManager operations = APP.getSystemService(AppOpsManager.class);
        equal(AppOpsManager.MODE_IGNORED, operations.unsafeCheckOpNoThrow(
                AppOpsManager.OPSTR_PICTURE_IN_PICTURE, Process.myUid(), "com.google.android.gms"));
        operations.checkPackage(Process.myUid(), NAME);
        try {
            operations.checkPackage(Process.myUid(), "com.google.android.gms");
            throw new AssertionError("another app's name passes for this one");
        } catch (SecurityException expected) {
            // Not this app.
        }
    }

    /** Asking, noting, starting and the permission checker give one answer. */
    private static void operation(String name, int mode) {
        AppOpsManager operations = APP.getSystemService(AppOpsManager.class);
        int uid = Process.myUid();
        equal(mode, operations.unsafeCheckOpNoThrow(name, uid, NAME));
        equal(mode, operations.unsafeCheckOpRawNoThrow(name, uid, NAME));
        equal(mode, operations.noteOpNoThrow(name, uid, NAME, null, null));
        equal(mode, operations.startOpNoThrow(name, uid, NAME, null, null));
        operations.finishOp(name, uid, NAME, (String) null);
        equal(mode, operations.noteProxyOpNoThrow(name, NAME, uid, null, null));
        int checked = PermissionChecker.checkOpForPreflight(APP, name, APP.getAttributionSource(), null);
        equal(mode == AppOpsManager.MODE_ALLOWED, checked == PermissionChecker.PERMISSION_GRANTED);
    }

    public void testOnlyItsOwnAddresses() {
        int read = Intent.FLAG_GRANT_READ_URI_PERMISSION;
        equal(PackageManager.PERMISSION_GRANTED, APP.checkCallingOrSelfUriPermission(
                Uri.parse("content://" + NAME + ".notes/1"), read));
        equal(PackageManager.PERMISSION_DENIED, APP.checkCallingOrSelfUriPermission(
                Uri.parse("content://media/external/1"), read));
    }

    public void testThePackageServiceKnowsThisAppAndNoOther() throws PackageManager.NameNotFoundException {
        PackageManager packages = APP.getPackageManager();
        assert packages.getPackageInfo(NAME, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo != null;
        unknown("com.google.android.gms");
        unknown("android.kite");
        ComponentName screen = new ComponentName(NAME, NAME + ".MainActivity");
        equal(NAME + ".MainActivity", packages.getActivityInfo(screen, 0).name);
        equal(NAME + ".NoteProvider", packages.resolveContentProvider(NAME + ".notes", 0).name);
        // The one for the person's media is ours, and inside the app.
        equal("org.kitedroid.files.MediaShelf", packages.resolveContentProvider("media", 0).name);
        equal(null, packages.resolveContentProvider("contacts", 0));
        equal(null, packages.getInstallSourceInfo(NAME).getInstallingPackageName());
        String store = "com.android.vending";
        equal(PackageManager.SIGNATURE_UNKNOWN_PACKAGE, packages.checkSignatures(NAME, store));
    }

    /** Callers change what they are given, and across a real call that would change nothing. */
    public void testEveryAnswerIsACopy() throws PackageManager.NameNotFoundException {
        PackageManager packages = APP.getPackageManager();
        ApplicationInfo given = packages.getApplicationInfo(NAME, 0);
        given.uid = 0;
        equal(10100, packages.getApplicationInfo(NAME, 0).uid);
    }

    public void testOnlyWhatIsTrueIsClaimed() {
        PackageManager packages = APP.getPackageManager();
        assert packages.hasSystemFeature(PackageManager.FEATURE_FAKETOUCH);
        assert packages.hasSystemFeature(PackageManager.FEATURE_ETHERNET);
        assert !packages.hasSystemFeature(PackageManager.FEATURE_WIFI);
        assert !packages.hasSystemFeature(PackageManager.FEATURE_TOUCHSCREEN);
        assert !packages.hasSystemFeature(PackageManager.FEATURE_TELEPHONY);
        assert !packages.hasSystemFeature(PackageManager.FEATURE_NFC);
        assert !packages.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY);
        // The image's web view, which the box holds.
        assert packages.hasSystemFeature(PackageManager.FEATURE_WEBVIEW);
        // A computer without one records silence.
        assert packages.hasSystemFeature(PackageManager.FEATURE_MICROPHONE);
        equal(7, packages.getSystemAvailableFeatures().length);
    }

    public void testTheScreenAndBothLanguages() {
        equal(480, APP.getResources().getConfiguration().screenWidthDp);
        int greeting = APP.getResources().getIdentifier("greeting", "string", NAME);
        equal("Hello from kite-droid", APP.getString(greeting));
        Configuration french = new Configuration(APP.getResources().getConfiguration());
        french.setLocale(Locale.FRANCE);
        equal("Bonjour de la part de kite-droid", APP.createConfigurationContext(french).getString(greeting));
    }

    /** Every sign of the app that this process can show, by a short name each. */
    private static List<String> traces() {
        List<String> seen = new ArrayList<>();
        ActivityThread thread = ActivityThread.currentActivityThread();
        String bound = ActivityThread.currentPackageName();
        if (bound != null && !bound.equals("android")) {
            seen.add("bound application");
        }
        if (LOADED.get(thread).containsKey(NAME)) {
            seen.add("loaded package");
        }
        if (mapped() || open()) {
            seen.add("file mapped or open");
        }
        if (new File("/data/user/0/" + NAME).exists()) {
            seen.add("data folder");
        }
        try {
            Context system = thread.getSystemContext();
            system.getPackageManager().getApplicationInfo(NAME, 0);
            seen.add("known to the package service");
        } catch (PackageManager.NameNotFoundException expected) {
            // Not known.
        }
        if (String.valueOf(Thread.currentThread().getContextClassLoader()).contains(APK)) {
            seen.add("class loader");
        }
        if (read("/proc/self/cmdline").contains(NAME)) {
            seen.add("process name");
        }
        String properties = System.getProperties().toString();
        if (properties.contains(NAME) || properties.contains(APK)) {
            seen.add("system property");
        }
        return seen;
    }

    private static boolean mapped() {
        return read("/proc/self/maps").contains(APK);
    }

    private static boolean open() {
        try (Stream<Path> files = Files.list(Path.of("/proc/self/fd"))) {
            return files.anyMatch(file -> {
                try {
                    return Files.readSymbolicLink(file).toString().equals(APK);
                } catch (IOException closedMeanwhile) {
                    return false;
                }
            });
        } catch (IOException error) {
            throw new AssertionError(error);
        }
    }

    private static String read(String file) {
        try {
            return Files.readString(Path.of(file));
        } catch (IOException error) {
            throw new AssertionError(error);
        }
    }

    private static void unknown(String packageName) {
        try {
            APP.getPackageManager().getApplicationInfo(packageName, 0);
            throw new AssertionError(packageName + " is known");
        } catch (PackageManager.NameNotFoundException expected) {
            // Not known.
        }
    }

    private static void granted(String permission) {
        assert APP.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED : permission;
    }

    private static void denied(String permission) {
        assert APP.checkSelfPermission(permission) == PackageManager.PERMISSION_DENIED : permission;
    }

    private static void change(boolean on, long number) {
        assert Compatibility.isChangeEnabled(number) == on : number + (on ? " is off" : " is on");
    }

    private static void equal(Object expected, Object actual) {
        assert Objects.equals(expected, actual) : "expected " + expected + ", got " + actual;
    }
}
