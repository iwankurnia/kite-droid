package org.kitedroid.tools;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ActivityInfo;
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
import android.content.res.TypedArray;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Path;
import android.graphics.drawable.AdaptiveIconDrawable;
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
import java.util.List;
import java.util.Locale;
import java.util.Map;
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
    private static final int[] ICON_SIZES = {48, 64, 96, 128, 256, 512};
    private static final int SYMBOLIC = 256;
    private static final int LANGUAGES = 200;
    /** What one install may unpack, counted as it is read: the zip's own numbers are not believed. */
    private static final long UNPACKED = 1L << 30;

    private static final Pattern LIBRARY = Pattern.compile("lib/([^/]+)/(lib[A-Za-z0-9_.+-]{1,200}\\.so)");

    /** The links that can be claimed besides the web's. */
    private static final Set<String> LINKS = Set.of("mailto", "tel", "geo");
    private static final Pattern TYPE =
            Pattern.compile("[a-z0-9*][a-z0-9.+_-]{0,99}/[a-z0-9*][a-z0-9.+_-]{0,99}");
    private static final int TYPES = 200;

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
        AssetManager assets = assets(apk);
        String locale = System.getenv("KD_LOCALE");
        Resources resources = resources(assets, locale == null ? null : Locale.forLanguageTag(locale));
        String label = label(resources, info);
        icons(resources, info.applicationInfo.icon, output);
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
        JSONObject said = new JSONObject()
                .put("label", label)
                .put("labels", labels(assets, info))
                .put("category", info.applicationInfo.category)
                .put("splash", splash(resources, info))
                .put("version_name", info.versionName == null ? "" : info.versionName)
                .put("min_sdk", info.applicationInfo.minSdkVersion)
                .put("target_sdk", info.applicationInfo.targetSdkVersion)
                .put("permissions", permissions)
                .put("features", features);
        offers(said, info, PackageReader.filters(system.getPackageManager(), apk));
        return said;
    }

    /**
     * What the app's screens offer to others: the types to open, to edit and to take when shared, and the
     * schemes of the links they claim. Only screens that other apps may start count.
     */
    private static void offers(JSONObject said, PackageInfo info, Map<String, List<IntentFilter>> filters)
            throws JSONException {
        Set<String> opens = new TreeSet<>();
        Set<String> edits = new TreeSet<>();
        Set<String> sends = new TreeSet<>();
        Set<String> many = new TreeSet<>();
        Set<String> links = new TreeSet<>();
        for (ActivityInfo activity : info.activities == null ? new ActivityInfo[0] : info.activities) {
            if (!activity.exported || !activity.enabled) {
                continue;
            }
            for (IntentFilter filter : filters.getOrDefault(activity.name, List.of())) {
                Set<String> types = types(filter);
                Set<String> schemes = new TreeSet<>();
                for (int i = 0; i < filter.countDataSchemes(); i++) {
                    schemes.add(filter.getDataScheme(i));
                }
                boolean files = schemes.isEmpty() || schemes.contains("content") || schemes.contains("file");
                if (filter.hasAction(Intent.ACTION_VIEW)) {
                    if (files) {
                        opens.addAll(types);
                    }
                    for (String scheme : schemes) {
                        // An app for the pages of one site claims no links: only one that takes any.
                        boolean web = scheme.equals("http") || scheme.equals("https");
                        boolean claimed = web
                                ? filter.countDataAuthorities() == 0 && types.isEmpty()
                                : LINKS.contains(scheme);
                        if (claimed) {
                            links.add(scheme);
                        }
                    }
                }
                if (filter.hasAction(Intent.ACTION_SENDTO)) {
                    schemes.stream().filter("mailto"::equals).forEach(links::add);
                }
                if (files && filter.hasAction(Intent.ACTION_EDIT)) {
                    edits.addAll(types);
                }
                if (filter.hasAction(Intent.ACTION_SEND)) {
                    sends.addAll(types);
                }
                if (filter.hasAction(Intent.ACTION_SEND_MULTIPLE)) {
                    many.addAll(types);
                }
            }
        }
        said.put("opens", new JSONArray(opens))
                .put("edits", new JSONArray(edits))
                .put("sends", new JSONArray(sends))
                .put("sends_many", new JSONArray(many))
                .put("links", new JSONArray(links));
    }

    /** As a manifest writes them, in lower case; one that cannot be a type is left out. */
    private static Set<String> types(IntentFilter filter) {
        Set<String> found = new TreeSet<>();
        for (int i = 0; i < filter.countDataTypes() && found.size() < TYPES; i++) {
            // Android keeps "image/*" as "image".
            String type = filter.getDataType(i).toLowerCase(Locale.ROOT);
            type = type.contains("/") ? type : type + "/*";
            if (TYPE.matcher(type).matches()) {
                found.add(type);
            }
        }
        return found;
    }

    // As Android's own package manager does it for a file that is not installed.
    @SuppressWarnings("deprecation")
    private static AssetManager assets(File apk) throws BadPackage {
        AssetManager assets = new AssetManager();
        if (assets.addAssetPath(apk.getPath()) == 0) {
            throw new BadPackage("its resources cannot be read");
        }
        return assets;
    }

    /** The package's resources for a language, or for none, which is the package's default. */
    @SuppressWarnings("deprecation")
    private static Resources resources(AssetManager assets, Locale locale) {
        Configuration configuration = new Configuration();
        configuration.setToDefaults();
        if (locale != null) {
            configuration.setLocale(locale);
        }
        DisplayMetrics metrics = new DisplayMetrics();
        metrics.setToDefaults();
        configuration.densityDpi = DisplayMetrics.DENSITY_XXXHIGH;
        metrics.densityDpi = DisplayMetrics.DENSITY_XXXHIGH;
        metrics.density = 4;
        return new Resources(assets, metrics, configuration);
    }

    private static String label(Resources resources, PackageInfo info) {
        return info.applicationInfo.nonLocalizedLabel == null
                ? text(resources, info.applicationInfo.labelRes, info.packageName)
                : info.applicationInfo.nonLocalizedLabel.toString();
    }

    /** The name in each language that the package has its own words for. */
    private static JSONObject labels(AssetManager assets, PackageInfo info) throws JSONException {
        String usual = label(resources(assets, null), info);
        JSONObject found = new JSONObject();
        String[] locales = assets.getNonSystemLocales();
        for (int i = 0; i < Math.min(locales.length, LANGUAGES); i++) {
            if (locales[i].isEmpty()) {
                continue;
            }
            String name = label(resources(assets, Locale.forLanguageTag(locales[i])), info);
            if (!name.equals(usual)) {
                found.put(locales[i], name);
            }
        }
        return found;
    }

    /** The colour behind the icon while the app starts, or 0 where the package says none. */
    private static int splash(Resources resources, PackageInfo info) {
        int theme = info.applicationInfo.theme;
        if (theme == 0) {
            return 0;
        }
        try {
            Resources.Theme made = resources.newTheme();
            made.applyStyle(theme, true);
            TypedArray values = made.obtainStyledAttributes(
                    new int[] {android.R.attr.windowSplashScreenBackground});
            int colour = values.getColor(0, 0);
            values.recycle();
            if (colour == 0) {
                values = made.obtainStyledAttributes(new int[] {android.R.attr.colorBackground});
                colour = values.getColor(0, 0);
                values.recycle();
            }
            return colour;
        } catch (RuntimeException unreadable) {
            Log.w("kite-droid", "the theme cannot be read", unreadable);
            return 0;
        }
    }

    private static String text(Resources resources, int id, String otherwise) {
        try {
            return id == 0 ? otherwise : resources.getText(id).toString();
        } catch (Resources.NotFoundException missing) {
            return otherwise;
        }
    }

    /** The icon at each size, and its one-colour form where it has one. No icon is no fault. */
    private static void icons(Resources resources, int id, File output) throws IOException {
        if (id == 0) {
            return;
        }
        try {
            Drawable icon = resources.getDrawable(id, null);
            for (int size : ICON_SIZES) {
                write(drawn(icon, size), new File(output, "icon-" + size + ".png"));
            }
            if (icon instanceof AdaptiveIconDrawable adaptive && adaptive.getMonochrome() != null) {
                Drawable one = adaptive.getMonochrome();
                one.setTint(0xff2e3436);
                write(layer(one, SYMBOLIC), new File(output, "icon-symbolic.png"));
            }
        } catch (RuntimeException unreadable) {
            Log.w("kite-droid", "the icon cannot be drawn", unreadable);
        }
    }

    /** An adaptive icon in the desktop's rounded shape; any other as it is. */
    private static Bitmap drawn(Drawable icon, int size) {
        Bitmap made = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(made);
        if (icon instanceof AdaptiveIconDrawable adaptive) {
            Path shape = new Path();
            float round = size * 0.22f;
            shape.addRoundRect(0, 0, size, size, round, round, Path.Direction.CW);
            canvas.clipPath(shape);
            draw(adaptive.getBackground(), canvas, size);
            draw(adaptive.getForeground(), canvas, size);
        } else {
            icon.setBounds(0, 0, size, size);
            icon.draw(canvas);
        }
        return made;
    }

    private static Bitmap layer(Drawable layer, int size) {
        Bitmap made = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
        draw(layer, new Canvas(made), size);
        return made;
    }

    /** A layer of an adaptive icon is half again as large as what is seen of it. */
    private static void draw(Drawable layer, Canvas canvas, int size) {
        if (layer != null) {
            int more = size / 4;
            layer.setBounds(-more, -more, size + more, size + more);
            layer.draw(canvas);
        }
    }

    private static void write(Bitmap made, File into) throws IOException {
        try (OutputStream out = new FileOutputStream(into)) {
            made.compress(Bitmap.CompressFormat.PNG, 100, out);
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
