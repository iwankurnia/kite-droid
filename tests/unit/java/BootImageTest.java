package org.kitedroid;

import java.util.List;

/** {@link BootImage} on lists of mapped files as the kernel writes them. */
public final class BootImageTest {
    private static final String IMAGE = "/data/boot/boot.art";

    private static String line(String rights, String path) {
        return "70000000-70100000 " + rights + " 00000000 fd:01 12345                      " + path;
    }

    private static final List<String> IN_USE = List.of(
            line("rw-p", "/data/boot/x86_64/boot.art"),
            line("r-xp", "/data/boot/x86_64/boot.oat"),
            line("r-xp", "/data/boot/x86_64/boot-framework.oat"),
            line("rw-p", "[anon:dalvik-main space]"),
            "7f0000000000-7f0000001000 rw-p 00000000 00:00 0 ");

    public void testAnImageInUse() {
        assert BootImage.problem(IMAGE, IN_USE) == null : BootImage.problem(IMAGE, IN_USE);
    }

    public void testNoImageAtAll() {
        says(BootImage.problem(IMAGE, List.of()), "is not in use (boot.oat is not loaded)");
    }

    public void testAndroidsOwnImageDoesNotCount() {
        List<String> theirs = IN_USE.stream().map(line -> line.replace("/data/boot/", "/system/framework/"))
                .toList();
        says(BootImage.problem(IMAGE, theirs), "the boot image in /data/boot/ is not in use");
    }

    public void testAPartThatIsMissing() {
        List<String> half = IN_USE.stream().filter(line -> !line.endsWith("boot-framework.oat")).toList();
        says(BootImage.problem(IMAGE, half), "boot-framework.oat is not loaded");
    }

    public void testCodeThatIsOnlyReadIsNotInUse() {
        List<String> read = IN_USE.stream().map(line -> line.replace("r-xp", "r--p")).toList();
        says(BootImage.problem(IMAGE, read), "boot.oat is not loaded");
    }

    public void testNotToldWhereItIs() {
        says(BootImage.problem(null), "-Dkitedroid.boot.image");
    }

    private static void says(String problem, String part) {
        assert problem != null && problem.contains(part) : "'" + part + "' is not in: " + problem;
    }
}
