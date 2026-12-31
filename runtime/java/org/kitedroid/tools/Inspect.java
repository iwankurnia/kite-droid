package org.kitedroid.tools;

import android.content.Context;
import android.content.pm.FeatureInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.content.pm.SigningDetails;
import android.content.pm.parsing.ApkLite;
import android.content.pm.parsing.ApkLiteParseUtils;
import android.content.pm.parsing.result.ParseResult;
import android.content.pm.parsing.result.ParseTypeImpl;
import android.content.res.AssetManager;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.os.Build;
import android.util.ArrayMap;
import android.util.DisplayMetrics;
import android.util.Log;
import com.android.internal.pm.pkg.parsing.ParsingPackageUtils;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.Enumeration;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.start.AppStart;
import org.kitedroid.start.BadPackage;
import org.kitedroid.start.Features;
import org.kitedroid.start.PackageReader;

/**
 * Reads a package for `kite-droid install`, in a box without data or network. The package is hostile
 * input, so all of it is read here; the desktop's side checks what this says, field by field.
 *
 * <pre>
 * Inspect OUTPUT APK...             say what each file is, and draw the first one's icon into OUTPUT/icon.png
 * Inspect --unpack OUTPUT APK...    unpack their libraries into OUTPUT
 * </pre>
 *
 * <p>The last line printed is {@code KDINSPECT } and one JSON object; with a package that is refused it has
 * an {@code error}. With {@code KD_LOCALE} set, the name is in that language.
 */
public final class Inspect {
    private static final String MARK = "KDINSPECT ";
    private static final int REFUSED = 4;
    private static final int ICON = 192;
    /** What one install may unpack, counted as it is read: the zip's own numbers are not believed. */
    private static final long UNPACKED = 1L << 30;

    private static final Pattern LIBRARY = Pattern.compile("lib/([^/]+)/(lib[A-Za-z0-9_.+-]{1,200}\\.so)");

    private Inspect() {}

    public static void main(String[] args) {
        int code = 0;
        JSONObject said = new JSONObject();
        try {
            if (args[0].equals("--unpack")) {
                unpack(new File(args[1]), args, 2);
            } else {
                said = describe(new File(args[0]), args);
            }
        } catch (BadPackage bad) {
            code = REFUSED;
            said = error(bad.getMessage());
        } catch (IOException | JSONException | RuntimeException | LinkageError failed) {
            code = REFUSED;
            Log.e("kite-droid", "inspecting failed", failed);
            said = error("it could not be checked: " + failed.getClass().getSimpleName());
        }
        System.out.println(MARK + said);
        System.out.flush();
        System.exit(code);
    }

    private static JSONObject error(String why) {
        try {
            return new JSONObject().put("error", why);
        } catch (JSONException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private static JSONObject describe(File output, String[] args)
            throws BadPackage, IOException, JSONException {
        // Android's parsers ask services of the system even for a name's language.
        AppStart start = AppStart.prepare(new ArrayMap<String, FeatureInfo>(Features.here(false)));
        JSONArray parts = new JSONArray();
        for (int i = 1; i < args.length; i++) {
            parts.put(part(new File(args[i])));
        }
        JSONObject said = new JSONObject().put("runtime_sdk", Build.VERSION.SDK_INT).put("parts", parts);
        for (int i = 1; i < args.length; i++) {
            if (parts.getJSONObject(i - 1).isNull("split")) {
                said.put("app", app(start, new File(args[i]), output));
                break;
            }
        }
        return said;
    }

    /** One file: a package's base or one of its splits. Its signature is verified here. */
    private static JSONObject part(File apk) throws BadPackage, IOException, JSONException {
        ParseResult<ApkLite> result = ApkLiteParseUtils.parseApkLite(
                ParseTypeImpl.forDefaultParsing().reset(), apk,
                ParsingPackageUtils.PARSE_COLLECT_CERTIFICATES);
        if (result.isError()) {
            throw new BadPackage(result.getErrorCode() == PackageManager.INSTALL_PARSE_FAILED_NO_CERTIFICATES
                    ? "it is not signed, or was changed after it was signed"
                    : "it is broken, or is not a package");
        }
        ApkLite lite = result.getResult();
        SigningDetails signed = lite.getSigningDetails();
        return new JSONObject()
                .put("package", lite.getPackageName())
                .put("version_code", lite.getLongVersionCode())
                .put("split", lite.getSplitName() == null ? JSONObject.NULL : lite.getSplitName())
                .put("signers", digests(signed.getSignatures()))
                .put("past_signers", digests(handedOn(signed)))
                .put("debug_key", debugKey(signed))
                .put("abis", abis(apk));
    }

    /** The earlier keys that the key in use may take over from: whose apps' data this package may have. */
    private static Signature[] handedOn(SigningDetails signed) {
        Signature[] past = signed.getPastSigningCertificates();
        return past == null ? new Signature[0] : Arrays.stream(past)
                .filter(old -> signed.hasCertificate(old, SigningDetails.CertCapabilities.INSTALLED_DATA))
                .toArray(Signature[]::new);
    }

    private static JSONArray digests(Signature[] certificates) {
        JSONArray found = new JSONArray();
        for (Signature certificate : certificates == null ? new Signature[0] : certificates) {
            try {
                StringBuilder hex = new StringBuilder();
                for (byte b : MessageDigest.getInstance("SHA-256").digest(certificate.toByteArray())) {
                    hex.append(String.format(Locale.ROOT, "%02x", b & 0xff));
                }
                found.put(hex.toString());
            } catch (NoSuchAlgorithmException impossible) {
                throw new IllegalStateException(impossible);
            }
        }
        return found;
    }

    /** The key that Android's build tools make for trying an app: anybody who builds one has such a key. */
    private static boolean debugKey(SigningDetails signed) {
        for (Signature certificate : signed.getSignatures()) {
            try {
                String who = ((java.security.cert.X509Certificate) java.security.cert.CertificateFactory
                        .getInstance("X.509")
                        .generateCertificate(new java.io.ByteArrayInputStream(certificate.toByteArray())))
                        .getSubjectX500Principal().getName();
                if (who.contains("CN=Android Debug")) {
                    return true;
                }
            } catch (java.security.cert.CertificateException unreadable) {
                throw new IllegalStateException(unreadable);
            }
        }
        return false;
    }

    private static JSONArray abis(File apk) throws IOException {
        Set<String> found = new TreeSet<>();
        try (ZipFile zip = new ZipFile(apk)) {
            Enumeration<? extends ZipEntry> entries = zip.entries();
            while (entries.hasMoreElements()) {
                Matcher name = LIBRARY.matcher(entries.nextElement().getName());
                if (name.matches()) {
                    found.add(name.group(1));
                }
            }
        }
        return new JSONArray(found);
    }

    /** What is shown before installing: the whole package, as Android reads it. */
    private static JSONObject app(AppStart start, File apk, File output)
            throws BadPackage, IOException, JSONException {
        Context system = start.systemContext();
        PackageInfo info = PackageReader.inspect(system.getPackageManager(), apk);
        Resources resources = resources(apk);
        String label = info.applicationInfo.nonLocalizedLabel == null
                ? text(resources, info.applicationInfo.labelRes, info.packageName)
                : info.applicationInfo.nonLocalizedLabel.toString();
        icon(resources, info.applicationInfo.icon, new File(output, "icon.png"));
        JSONArray permissions = new JSONArray();
        for (String name : info.requestedPermissions == null ? new String[0] : info.requestedPermissions) {
            permissions.put(name);
        }
        JSONArray features = new JSONArray();
        for (FeatureInfo feature : info.reqFeatures == null ? new FeatureInfo[0] : info.reqFeatures) {
            if (feature.name != null) {
                features.put(feature.name);
            }
        }
        return new JSONObject()
                .put("label", label)
                .put("version_name", info.versionName == null ? "" : info.versionName)
                .put("min_sdk", info.applicationInfo.minSdkVersion)
                .put("target_sdk", info.applicationInfo.targetSdkVersion)
                .put("permissions", permissions)
                .put("features", features);
    }

    // As Android's own package manager does it for a file that is not installed.
    @SuppressWarnings("deprecation")
    private static Resources resources(File apk) throws BadPackage {
        AssetManager assets = new AssetManager();
        if (assets.addAssetPath(apk.getPath()) == 0) {
            throw new BadPackage("its resources cannot be read");
        }
        Configuration configuration = new Configuration();
        configuration.setToDefaults();
        String locale = System.getenv("KD_LOCALE");
        if (locale != null) {
            configuration.setLocale(Locale.forLanguageTag(locale));
        }
        DisplayMetrics metrics = new DisplayMetrics();
        metrics.setToDefaults();
        configuration.densityDpi = DisplayMetrics.DENSITY_XXHIGH;
        metrics.densityDpi = DisplayMetrics.DENSITY_XXHIGH;
        metrics.density = 3;
        return new Resources(assets, metrics, configuration);
    }

    private static String text(Resources resources, int id, String otherwise) {
        try {
            return id == 0 ? otherwise : resources.getText(id).toString();
        } catch (Resources.NotFoundException missing) {
            return otherwise;
        }
    }

    /** No icon is no fault: the desktop has its own for that. */
    private static void icon(Resources resources, int id, File into) throws IOException {
        if (id == 0) {
            return;
        }
        Bitmap drawn = Bitmap.createBitmap(ICON, ICON, Bitmap.Config.ARGB_8888);
        try {
            Drawable icon = resources.getDrawable(id, null);
            icon.setBounds(0, 0, ICON, ICON);
            icon.draw(new Canvas(drawn));
        } catch (RuntimeException unreadable) {
            Log.w("kite-droid", "the icon cannot be drawn", unreadable);
            return;
        }
        try (OutputStream out = new FileOutputStream(into)) {
            drawn.compress(Bitmap.CompressFormat.PNG, 100, out);
        }
    }

    /** The libraries for this processor, each under its own name and nothing else of the path. */
    private static void unpack(File output, String[] args, int first) throws BadPackage, IOException {
        long left = UNPACKED;
        String ours = Build.SUPPORTED_ABIS[0];
        byte[] piece = new byte[65536];
        for (int i = first; i < args.length; i++) {
            try (ZipFile zip = new ZipFile(args[i])) {
                Enumeration<? extends ZipEntry> entries = zip.entries();
                while (entries.hasMoreElements()) {
                    ZipEntry entry = entries.nextElement();
                    Matcher name = LIBRARY.matcher(entry.getName());
                    if (!name.matches() || !name.group(1).equals(ours)) {
                        continue;
                    }
                    File into = new File(output, name.group(2));
                    if (into.exists()) {
                        throw new BadPackage("it holds the same library twice");
                    }
                    try (InputStream in = zip.getInputStream(entry);
                            OutputStream out = Files.newOutputStream(into.toPath())) {
                        for (int read = in.read(piece); read >= 0; read = in.read(piece)) {
                            left -= read;
                            if (left < 0) {
                                throw new BadPackage("its libraries are larger than an app may be");
                            }
                            out.write(piece, 0, read);
                        }
                    }
                }
            }
        }
    }
}
