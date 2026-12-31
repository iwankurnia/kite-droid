package org.kitedroid.start;

import android.app.AppCompatCallbacks;
import android.os.Environment;
import android.util.LongSparseArray;
import com.android.internal.compat.CompatibilityChangeInfo;
import com.android.internal.compat.CompatibilityRules;
import java.io.File;
import java.util.Arrays;
import java.util.function.Predicate;
import java.util.stream.IntStream;
import org.kitedroid.Hidden;

/**
 * Which of Android's behaviour changes an app gets (T69). Each change has a rule in the image's lists
 * ({@code etc/compatconfig}): on for all, off for all, or on from a target version. A phone reads the lists
 * once in its zygote and tells each app's process its target version. So does this: the deciding stays
 * Android's own ({@code CompatibilityRules}), and only the lists are handed to it.
 */
final class Changes {
    private static final Hidden.Method<CompatibilityRules, Void> READ = Hidden.method(
            CompatibilityRules.class, "loadConfigFromDir", File.class, LongSparseArray.class,
            Predicate.class);
    /* ART has its own list for what it checks itself, such as which files code may be loaded from. */
    private static final Hidden.Type VM = Hidden.type("dalvik.system.VMRuntime");
    private static final Hidden.Method<Object, Object> THE_VM = Hidden.method(VM, "getRuntime");
    private static final Hidden.Method<Object, Void> VM_WITHOUT =
            Hidden.method(VM, "setDisabledCompatChanges", long[].class);
    private static final Hidden.Method<Object, Void> LIBRARIES_TOLD = Hidden.method(
            Hidden.type("dalvik.system.AppSpecializationHooks"),
            "handleCompatChangesBeforeBindingApplication");

    private Changes() {}

    /** The lists, which are the same for every app. */
    static void read() {
        LongSparseArray<CompatibilityChangeInfo> rules = new LongSparseArray<>();
        File system = Environment.getRootDirectory();
        read(new File(system, "etc/compatconfig"), rules);
        read(new File(system, "system_ext/etc/compatconfig"), rules);
        // A phone's system server reads the APEXes' lists too.
        File[] apexes = new File("/apex").listFiles();
        if (apexes != null) {
            Arrays.sort(apexes);
            for (File apex : apexes) {
                read(new File(apex, "etc/compatconfig"), rules);
            }
        }
        if (rules.size() == 0) {
            throw new IllegalStateException("the image holds no list of compatibility changes");
        }
        CompatibilityRules.init(rules);
    }

    private static void read(File folder, LongSparseArray<CompatibilityChangeInfo> into) {
        if (folder.isDirectory()) {
            Predicate<File> every = file -> true;
            READ.call(null, folder, into, every);
        }
    }

    /** From here on the process answers as for an app that targets this version. */
    static void apply(int targetSdk) {
        LongSparseArray<CompatibilityChangeInfo> rules = CompatibilityRules.getRules();
        // In the order of the numbers, which whoever looks one up counts on.
        long[] off = IntStream.range(0, rules.size())
                .mapToLong(rules::keyAt)
                .filter(change -> !CompatibilityRules.isChangeEnabled(change, targetSdk))
                .toArray();
        VM_WITHOUT.call(THE_VM.call(null), (Object) off);
        AppCompatCallbacks.install(off, new long[0], new long[0], false, targetSdk);
        LIBRARIES_TOLD.call(null);
    }
}
