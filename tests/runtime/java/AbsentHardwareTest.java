package org.kitedroid.services;

import android.app.PendingIntent;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.hardware.biometrics.BiometricManager;
import android.hardware.usb.UsbManager;
import android.location.Geocoder;
import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.net.wifi.WifiManager;
import android.nfc.NfcAdapter;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.telephony.TelephonyManager;
import java.io.IOException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/**
 * The hardware that is not there, asked for through each manager, as an app does: every answer comes at once
 * and says so, and each callback Android always makes is made once.
 */
public final class AbsentHardwareTest {
    /** Far more than any answer takes, far less than a wait that is not meant. */
    private static final long LONG_SECONDS = 5;
    /** How long a second call of a callback is waited for. */
    private static final long SILENCE_MILLIS = 300;

    private static <T> T manager(Class<T> type) {
        return ServicesTest.context().getSystemService(type);
    }

    /** What an app asks for; it may fail as its calls do. */
    private interface Asked {
        void ask() throws Exception;
    }

    /** Asks on a thread of its own: an answer that never comes fails the test and does not hang it. */
    private static void atOnce(Asked asked) throws InterruptedException {
        ServicesTest.context();
        Throwable[] failed = new Throwable[1];
        Thread thread = new Thread(() -> {
            try {
                asked.ask();
            } catch (Exception | AssertionError error) {
                failed[0] = error;
            }
        });
        thread.setDaemon(true);
        thread.start();
        thread.join(TimeUnit.SECONDS.toMillis(LONG_SECONDS));
        assert !thread.isAlive() : "still waiting at " + List.of(thread.getStackTrace());
        if (failed[0] != null) {
            throw new AssertionError(failed[0]);
        }
    }

    /** The one thing told, and nothing after it. */
    private static String once(LinkedBlockingQueue<String> told) throws InterruptedException {
        String first = told.poll(LONG_SECONDS, TimeUnit.SECONDS);
        String second = told.poll(SILENCE_MILLIS, TimeUnit.MILLISECONDS);
        assert second == null : first + ", then " + second;
        return first;
    }

    public void testNothingIsClaimed() throws InterruptedException {
        atOnce(() -> {
            PackageManager packages = ServicesTest.context().getPackageManager();
            for (String feature : List.of(
                    PackageManager.FEATURE_LOCATION,
                    PackageManager.FEATURE_LOCATION_GPS,
                    PackageManager.FEATURE_LOCATION_NETWORK,
                    PackageManager.FEATURE_BLUETOOTH,
                    PackageManager.FEATURE_BLUETOOTH_LE,
                    PackageManager.FEATURE_SENSOR_ACCELEROMETER,
                    PackageManager.FEATURE_TELEPHONY,
                    PackageManager.FEATURE_NFC,
                    PackageManager.FEATURE_USB_HOST,
                    PackageManager.FEATURE_FINGERPRINT,
                    PackageManager.FEATURE_WIFI_DIRECT)) {
                assert !packages.hasSystemFeature(feature) : feature;
            }
        });
    }

    public void testLocationIsOff() throws InterruptedException {
        atOnce(() -> {
            LocationManager where = manager(LocationManager.class);
            assert !where.isLocationEnabled();
            assert where.getAllProviders().contains(LocationManager.GPS_PROVIDER) : where.getAllProviders();
            assert where.getProviders(true).isEmpty() : where.getProviders(true);
            for (String provider : where.getAllProviders()) {
                assert !where.isProviderEnabled(provider) : provider;
                assert where.getLastKnownLocation(provider) == null : provider;
                assert where.getProviderProperties(provider) != null : provider;
            }
            assert where.getBestProvider(new android.location.Criteria(), true) == null;
            assert where.getGnssCapabilities() != null;
        });
    }

    public void testAListenerIsToldOnceThatTheProviderIsOff() throws InterruptedException {
        atOnce(() -> {
            LocationManager where = manager(LocationManager.class);
            LinkedBlockingQueue<String> told = new LinkedBlockingQueue<>();
            LocationListener listener = new LocationListener() {
                @Override
                public void onLocationChanged(Location location) {
                    told.add("a place: " + location);
                }
                @Override
                public void onProviderDisabled(String provider) {
                    told.add("off " + provider);
                }
            };
            where.requestLocationUpdates(LocationManager.GPS_PROVIDER, 0, 0, Runnable::run, listener);
            assert "off gps".equals(once(told));
            where.removeUpdates(listener);
            try {
                where.requestLocationUpdates("no such provider", 0, 0, Runnable::run, listener);
                assert false : "a provider that does not exist was taken";
            } catch (IllegalArgumentException expected) {
                // As on a phone.
            }
        });
    }

    public void testOnePlaceAskedForIsNoPlace() throws InterruptedException {
        atOnce(() -> {
            LinkedBlockingQueue<String> told = new LinkedBlockingQueue<>();
            manager(LocationManager.class).getCurrentLocation(LocationManager.NETWORK_PROVIDER, null,
                    Runnable::run, location -> told.add(String.valueOf(location)));
            assert "null".equals(once(told));
        });
    }

    /**
     * Only an app has pending intents, so this makes the process one, for the tests after it too. The
     * broadcast comes on a thread of its own, as nothing turns the main one here.
     */
    public void testAPendingIntentIsToldThatTheProviderIsOff() throws InterruptedException {
        atOnce(() -> {
            Context context = ServicesTest.context();
            PackageInfo info = new PackageInfo();
            info.packageName = context.getPackageName();
            info.applicationInfo = new ApplicationInfo();
            info.applicationInfo.packageName = info.packageName;
            info.applicationInfo.uid = android.os.Process.myUid();
            info.applicationInfo.dataDir = "/tmp";
            ServicesTest.registry.installed(InstalledApp.of(info, Map.of()));
            LinkedBlockingQueue<String> told = new LinkedBlockingQueue<>();
            String action = "org.kitedroid.test.PLACE";
            BroadcastReceiver receiver = new BroadcastReceiver() {
                @Override
                public void onReceive(Context from, Intent intent) {
                    boolean on = intent.getBooleanExtra(LocationManager.KEY_PROVIDER_ENABLED, true);
                    told.add("enabled " + on);
                }
            };
            HandlerThread thread = new HandlerThread("told");
            thread.start();
            context.registerReceiver(receiver, new IntentFilter(action), null,
                    new Handler(thread.getLooper()), Context.RECEIVER_NOT_EXPORTED);
            PendingIntent to = PendingIntent.getBroadcast(context, 0,
                    new Intent(action).setPackage(info.packageName), PendingIntent.FLAG_MUTABLE);
            manager(LocationManager.class).requestLocationUpdates(LocationManager.GPS_PROVIDER, 0, 0, to);
            assert "enabled false".equals(once(told));
            context.unregisterReceiver(receiver);
            thread.quit();
        });
    }

    public void testTheGeocoderSaysThereIsNone() throws InterruptedException {
        atOnce(() -> {
            assert !Geocoder.isPresent();
            try {
                List<?> found = new Geocoder(ServicesTest.context()).getFromLocation(1, 1, 1);
                assert found.isEmpty() : found;
            } catch (IOException expected) {
                // What apps are told to expect where there is no geocoder.
            }
        });
    }

    public void testNoBluetooth() throws InterruptedException {
        atOnce(() -> {
            assert manager(BluetoothManager.class).getAdapter() == null;
            assert BluetoothAdapter.getDefaultAdapter() == null;
        });
    }

    public void testNoVibrator() throws InterruptedException {
        atOnce(() -> {
            Vibrator vibrator = manager(Vibrator.class);
            assert !vibrator.hasVibrator();
            vibrator.vibrate(VibrationEffect.createOneShot(20, 1));
            vibrator.cancel();
        });
    }

    public void testNoSensors() throws InterruptedException {
        atOnce(() -> {
            SensorManager sensors = manager(SensorManager.class);
            assert sensors.getSensorList(Sensor.TYPE_ALL).isEmpty();
            assert sensors.getDefaultSensor(Sensor.TYPE_ACCELEROMETER) == null;
            SensorEventListener listener = new SensorEventListener() {
                @Override
                public void onSensorChanged(SensorEvent event) {}
                @Override
                public void onAccuracyChanged(Sensor sensor, int accuracy) {}
            };
            assert !sensors.registerListener(listener, (Sensor) null, SensorManager.SENSOR_DELAY_NORMAL);
            sensors.unregisterListener(listener);
        });
    }

    public void testNoTelephoneNfcOrUsbDevice() throws InterruptedException {
        atOnce(() -> {
            TelephonyManager telephone = manager(TelephonyManager.class);
            assert telephone.getPhoneType() == TelephonyManager.PHONE_TYPE_NONE;
            assert telephone.getNetworkOperatorName().isEmpty();
            assert telephone.getAllCellInfo().isEmpty();
            assert NfcAdapter.getDefaultAdapter(ServicesTest.context()) == null;
            assert manager(UsbManager.class).getDeviceList().isEmpty();
        });
    }

    @SuppressWarnings("deprecation")  // canAuthenticate(): it is what apps still call
    public void testNoFingerprintReader() throws InterruptedException {
        atOnce(() -> {
            assert manager(BiometricManager.class).canAuthenticate()
                    == BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE;
        });
    }

    public void testWifiTellsNothingOfTheNetwork() throws InterruptedException {
        atOnce(() -> {
            WifiManager wifi = manager(WifiManager.class);
            assert wifi.isWifiEnabled() && wifi.getWifiState() == WifiManager.WIFI_STATE_ENABLED;
            assert "<unknown ssid>".equals(wifi.getConnectionInfo().getSSID());
            assert "02:00:00:00:00:00".equals(wifi.getConnectionInfo().getMacAddress());
            assert wifi.getDhcpInfo().ipAddress == 0;
            assert !wifi.startScan() && wifi.getScanResults().isEmpty();
        });
    }
}
