package org.kitedroid.services;

import android.app.ActivityManager;
import android.app.ActivityThread;
import android.app.AlarmManager;
import android.app.LocaleManager;
import android.app.NotificationManager;
import android.app.job.JobScheduler;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.content.pm.ParceledListSlice;
import android.hardware.camera2.CameraManager;
import android.hardware.display.DisplayManager;
import android.hardware.input.InputManager;
import android.media.AudioManager;
import android.media.metrics.MediaMetricsManager;
import android.net.ConnectivityManager;
import android.os.Bundle;
import android.os.IBinder;
import android.os.IInterface;
import android.os.LocaleList;
import android.os.Looper;
import android.os.PowerManager;
import android.os.RemoteException;
import android.os.ServiceManager;
import android.os.UserManager;
import android.os.storage.StorageManager;
import android.os.storage.StorageVolume;
import android.permission.PermissionManager;
import android.view.Display;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.autofill.AutofillManager;
import android.view.inputmethod.InputMethodManager;
import com.android.internal.infra.AndroidFuture;
import com.android.internal.os.ApplicationSharedMemory;
import java.io.File;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.kitedroid.start.Features;

/**
 * The stand-in services inside Android, asked as an app asks: by their managers. Run by {@code kd test}
 * through org.kitedroid.Runner; one process for all of it, so no test may count on being first.
 */
public final class ServicesTest {
    static Registry registry;
    private static Context context;

    /** The stand-ins, then Android's own context for the system, whose managers go through them. */
    // prepareMainLooper is deprecated, and ActivityThread wants a main looper to be there.
    @SuppressWarnings("deprecation")
    static synchronized Context context() {
        if (context == null) {
            Looper.prepareMainLooper();
            // With Wi-Fi: Android hands out its manager only where it is claimed.
            registry = Registry.install(Features.here(true));
            // As every app's process does before its first manager (start/AppStart).
            ActivityThread.initializeMainlineModules();
            // What starting an app will set up (T12); the window session is not handed out without it.
            ApplicationSharedMemory.setInstance(ApplicationSharedMemory.create());
            context = ActivityThread.systemMain().getSystemContext();
        }
        return context;
    }

    private static <T> T manager(Class<T> type) {
        return context().getSystemService(type);
    }

    public void testTheWebViewIsToldToKeepToItself() {
        PackageInfo info = new PackageInfo();
        info.packageName = "org.example";
        info.applicationInfo = new ApplicationInfo();
        info.applicationInfo.metaData = new Bundle();
        info.applicationInfo.metaData.putBoolean("android.webkit.WebView.EnableSafeBrowsing", true);
        Bundle wishes = InstalledApp.of(info, Map.of()).application().metaData;
        // Whatever the app's manifest says.
        assert !wishes.getBoolean("android.webkit.WebView.EnableSafeBrowsing", true);
        assert wishes.getBoolean("android.webkit.WebView.MetricsOptOut", false);
    }

    public void testEveryServiceInTheListHasItsManager() {
        List<Class<?>> managers = List.of(DisplayManager.class, InputManager.class, InputMethodManager.class,
                LocaleManager.class, UserManager.class, StorageManager.class, ClipboardManager.class,
                PermissionManager.class, ActivityManager.class, AlarmManager.class, JobScheduler.class,
                NotificationManager.class, ConnectivityManager.class, AudioManager.class,
                MediaMetricsManager.class, CameraManager.class, PowerManager.class, AutofillManager.class);
        for (Class<?> type : managers) {
            assert manager(type) != null : "no " + type.getSimpleName();
        }
        assert context().getPackageManager() != null;
        // Those that have no manager of their own are asked for as Android's own classes ask.
        assert android.app.UriGrantsManager.getService() != null;
        assert android.app.ActivityTaskManager.getService() != null;
        // Android asks for the web page provider only on a device that claims web views.
        assert ServiceManager.getService("webviewupdate")
                .queryLocalInterface("android.webkit.IWebViewUpdateService") != null;
        // One service's call that returns another's interface.
        assert android.view.WindowManagerGlobal.getWindowSession() != null;
    }

    public void testServicesWithoutAHandlerAnswerWithNothing() {
        assert !manager(ClipboardManager.class).hasPrimaryClip();
        assert manager(ActivityManager.class).getRunningAppProcesses() == null
                || manager(ActivityManager.class).getRunningAppProcesses().isEmpty();
        // A call that returns a list in Android's own wrapping.
        assert manager(NotificationManager.class).getNotificationChannelGroups().isEmpty();
        assert manager(ConnectivityManager.class).getActiveNetwork() == null;
        assert !context().getPackageManager().hasSystemFeature("android.hardware.nfc");
        String report = registry.calls.report();
        assert report.contains("IActivityManager.getRunningAppProcesses") : report;
        assert report.contains("INotificationManager.getNotificationChannelGroups") : report;
    }

    @SuppressWarnings("deprecation")  // getRealMetrics: it is what apps still call
    public void testDisplay() {
        Display[] displays = manager(DisplayManager.class).getDisplays();
        assert displays.length == 1 : displays.length;
        Display display = displays[0];
        assert display.getDisplayId() == Display.DEFAULT_DISPLAY;
        assert display.getState() == Display.STATE_ON;
        assert display.getMode().getPhysicalWidth() == 600 && display.getMode().getPhysicalHeight() == 1000;
        assert display.getSupportedModes().length == 1;
        assert display.getRefreshRate() == 60 : display.getRefreshRate();
        assert display.getName().equals("kite-droid screen");
        android.util.DisplayMetrics metrics = new android.util.DisplayMetrics();
        display.getRealMetrics(metrics);
        assert metrics.widthPixels == 600 && metrics.heightPixels == 1000 : metrics;
        assert metrics.densityDpi == 200 : metrics;
    }

    public void testKeyboard() {
        context();
        int[] ids = InputDevice.getDeviceIds();
        assert ids.length == 1 && ids[0] == KeyCharacterMap.VIRTUAL_KEYBOARD;
        InputDevice keyboard = InputDevice.getDevice(ids[0]);
        assert keyboard.getKeyboardType() == InputDevice.KEYBOARD_TYPE_ALPHABETIC;
        KeyCharacterMap layout = keyboard.getKeyCharacterMap();
        assert layout.getKeyboardType() == KeyCharacterMap.FULL : layout.getKeyboardType();
        assert layout.get(KeyEvent.KEYCODE_A, 0) == 'a';
        assert layout.get(KeyEvent.KEYCODE_A, KeyEvent.META_SHIFT_ON) == 'A';
        assert KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD).get(KeyEvent.KEYCODE_1, 0) == '1';
    }

    public void testLanguages() {
        LocaleList languages = manager(LocaleManager.class).getSystemLocales();
        assert !languages.isEmpty() && languages.equals(LocaleList.getDefault()) : languages;
        assert manager(LocaleManager.class).getApplicationLocales().isEmpty();
    }

    public void testTheUserHasUnlocked() {
        UserManager users = manager(UserManager.class);
        assert users.isUserUnlocked();
        assert users.isUserRunning(android.os.Process.myUserHandle());
        assert users.isUserUnlockingOrUnlocked(android.os.Process.myUserHandle());
        assert users.isUserForeground();
    }

    public void testStorage() {
        List<StorageVolume> volumes = manager(StorageManager.class).getStorageVolumes();
        assert volumes.size() == 1 : volumes;
        StorageVolume volume = volumes.get(0);
        assert volume.isPrimary() && volume.isEmulated() && !volume.isRemovable() : volume;
        assert volume.getState().equals(android.os.Environment.MEDIA_MOUNTED);
        assert volume.getDirectory().equals(new File("/data/media/0")) && volume.getDirectory().isDirectory();
        assert volume.getDescription(context()).equals("Internal storage");
    }

    public void testThermalListenersAreTaken() {
        PowerManager power = manager(PowerManager.class);
        PowerManager.OnThermalStatusChangedListener listener = status -> { };
        // Both throw if the service says no.
        power.addThermalStatusListener(Runnable::run, listener);
        power.removeThermalStatusListener(listener);
        assert power.getCurrentThermalStatus() == PowerManager.THERMAL_STATUS_NONE;
    }

    public void testAutofillAnswersAtOnce() {
        AutofillManager autofill = manager(AutofillManager.class);
        long before = System.nanoTime();
        assert !autofill.isAutofillSupported();
        assert !autofill.hasEnabledAutofillServices();
        assert autofill.getAutofillServiceComponentName() == null;
        long millis = (System.nanoTime() - before) / 1_000_000;
        // Unanswered, each of these waits five seconds.
        assert millis < 2000 : millis + " ms";
    }

    public void testAServiceNobodyListed() {
        context();
        IBinder made = ServiceManager.getService("kite.nothing");
        assert made != null && made == ServiceManager.checkService("kite.nothing");
        assert made.queryLocalInterface("no.such.Interface") == null;
        String report = registry.calls.report();
        assert report.matches("(?s).*services without a handler:.* 2  kite\\.nothing\\R.*") : report;
    }

    public void testARealServiceWithoutAHandler() {
        context();
        IBinder usb = ServiceManager.getService(Context.USB_SERVICE);
        IInterface face = usb.queryLocalInterface("android.hardware.usb.IUsbManager");
        assert face != null && face.asBinder() == usb;
        assert usb.queryLocalInterface("android.hardware.usb.IUsbManager") == face;
        assert registry.calls.report().contains("  usb\n") : registry.calls.report();
        ServiceManager.getService(Context.DISPLAY_SERVICE)
                .queryLocalInterface("android.hardware.display.IDisplayManager");
        assert !registry.calls.report().contains("  display\n") : registry.calls.report();
    }

    // Interfaces and handlers of the test's own, for what no real service does on demand.

    interface Shop extends IInterface {
        String sell(int count, String what) throws RemoteException;

        void shut() throws RemoteException;

        void count(int one) throws RemoteException;

        void count(int one, int two) throws RemoteException;

        Shop branch() throws RemoteException;

        List<String> goods() throws RemoteException;
    }

    static final class Misspelt extends Handler {
        Misspelt() {
            super(android.hardware.display.IDisplayManager.class);
        }

        Object getDisplayInfoo(int id) {
            return null;
        }
    }

    static final class OtherParameters extends Handler {
        OtherParameters() {
            super(Shop.class);
        }

        String sell(String what) {
            return what;
        }
    }

    static final class OtherResult extends Handler {
        OtherResult() {
            super(Shop.class);
        }

        int sell() {
            return 0;
        }
    }

    static final class SomeOfSeveral extends Handler {
        SomeOfSeveral() {
            super(Shop.class);
        }

        void count() {}
    }

    static final class Keeper extends Handler {
        Exception trouble;

        Keeper() {
            super(Shop.class);
        }

        String sell(int count) {
            return count + " sold";
        }

        void count(int one) {}

        void shut() throws Exception {
            throw trouble;
        }

        private String helper() {
            return "a private method answers nothing";
        }
    }

    private static String refused(Handler handler) {
        try {
            new Registry(List.of(handler));
        } catch (IllegalStateException error) {
            return error.getMessage();
        }
        throw new AssertionError(handler.getClass().getSimpleName() + " was accepted");
    }

    public void testAWrongNameStopsTheStart() {
        context();
        IBinder before = ServiceManager.getService("kite.kept");
        String message = null;
        try {
            Registry.install(List.of(new Misspelt()));
        } catch (IllegalStateException error) {
            message = error.getMessage();
        }
        assert message != null : "accepted";
        assert message.startsWith("Misspelt.getDisplayInfoo(int): IDisplayManager has no method of that name")
                : message;
        assert message.contains("getDisplayInfo(int)") : message;
        // Nothing was replaced.
        assert ServiceManager.getService("kite.kept") == before;
    }

    public void testWrongParametersStopTheStart() {
        String message = refused(new OtherParameters());
        assert message.equals("OtherParameters.sell(String): Shop takes other parameters: sell(int, String)")
                : message;
        message = refused(new OtherResult());
        assert message.equals("OtherResult.sell(): Shop returns something else: String sell(int, String)")
                : message;
    }

    public void testOfSeveralOfANameAllParametersMustBeGiven() {
        String message = refused(new SomeOfSeveral());
        assert message.startsWith("SomeOfSeveral.count(): Shop has several of that name") : message;
        assert message.contains("count(int)") && message.contains("count(int, int)") : message;
    }

    public void testTrailingParametersMayBeLeftOut() throws RemoteException {
        Shop shop = (Shop) new Registry(List.of(new Keeper())).standIn(Shop.class);
        assert shop.sell(3, "nails").equals("3 sold");
    }

    public void testACallerGetsWhatAPhoneWouldGive() {
        Keeper keeper = new Keeper();
        Shop shop = (Shop) new Registry(List.of(keeper)).standIn(Shop.class);
        List<Exception> troubles = List.of(new SecurityException("not yours"), new RemoteException("gone"),
                new IllegalArgumentException("no"), new java.io.IOException("disk"));
        for (Exception trouble : troubles) {
            keeper.trouble = trouble;
            try {
                shop.shut();
                throw new AssertionError("nothing came of " + trouble);
            } catch (Exception arrived) {
                if (trouble instanceof java.io.IOException) {
                    // Not declared by the method: it cannot cross as it is.
                    assert arrived instanceof RemoteException && arrived.getCause() == trouble : arrived;
                } else {
                    assert arrived == trouble : arrived;
                }
            }
        }
    }

    public void testAnotherServicesInterfaceIsAStandInToo() throws RemoteException {
        Registry own = new Registry(List.of());
        Shop shop = (Shop) own.standIn(Shop.class);
        Shop branch = shop.branch();
        assert branch != null && branch == shop.branch() && branch.branch() != null;
        assert branch.asBinder() == branch.asBinder();
        assert branch.asBinder().queryLocalInterface(Shop.class.getName()) == branch;
        assert branch.equals(branch) && !branch.equals(null);
        Map<Shop, Integer> kept = new HashMap<>();
        kept.put(branch, 1);
        assert kept.get(shop.branch()) == 1;
        assert branch.toString().contains("Shop");
    }

    public void testEmptyValues() throws Exception {
        assert Empty.of(boolean.class).equals(false);
        assert Empty.of(int.class).equals(0);
        assert Empty.of(long.class).equals(0L);
        assert Empty.of(float.class).equals(0f);
        assert Empty.of(void.class) == null;
        assert Empty.of(String.class) == null;
        assert ((int[]) Empty.of(int[].class)).length == 0;
        assert ((String[]) Empty.of(String[].class)).length == 0;
        assert ((List<?>) Empty.of(List.class)).isEmpty();
        assert ((Map<?, ?>) Empty.of(Map.class)).isEmpty();
        assert ((ParceledListSlice<?>) Empty.of(ParceledListSlice.class)).getList().isEmpty();
        AndroidFuture<?> future = (AndroidFuture<?>) Empty.of(AndroidFuture.class);
        assert future.isDone() && future.get() == null;
        Shop shop = (Shop) new Registry(List.of()).standIn(Shop.class);
        List<String> goods = shop.goods();
        goods.add("a caller may add to it");
        assert shop.goods().isEmpty();
    }

    public void testCallsAreCountedMostUsedFirst() throws RemoteException {
        Registry own = new Registry(List.of());
        Shop shop = (Shop) own.standIn(Shop.class);
        shop.shut();
        shop.goods();
        shop.goods();
        shop.goods();
        String report = own.calls.report();
        assert report.equals(String.format("unanswered calls:%n      3  Shop.goods%n      1  Shop.shut%n"
                + "services without a handler:%n")) : report;
    }
}
