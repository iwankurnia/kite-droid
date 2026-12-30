package org.kitedroid;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/**
 * Whether Android's framework runs from the boot image made for it. Without one, or with one that does not
 * fit, the runtime carries on: every app is then slower to start and takes several times the memory, and
 * nothing else shows it (T3). So it is looked at, once, at start.
 */
final class BootImage {
    /** The system property in which the start script says where the image is. */
    static final String PROPERTY = "kitedroid.boot.image";
    /** The compiled code of the first jar of the boot class path, and of Android's framework. */
    private static final List<String> PARTS = List.of("boot.oat", "boot-framework.oat");
    private static final Path MAPS = Path.of("/proc/self/maps");

    private BootImage() {}

    /** Nothing where the image is in use; else what is wrong. */
    static String problem(String image) {
        if (image == null) {
            return "the runtime was not told where its boot image is (-D" + PROPERTY + ")";
        }
        try {
            return problem(image, Files.readAllLines(MAPS));
        } catch (IOException error) {
            return "cannot see whether the boot image is in use: " + error;
        }
    }

    /**
     * {@code image} is what the runtime got as {@code -Ximage}: {@code /data/boot/boot.art}. Its files lie in
     * a folder of the instruction set's name beside it; in use, their code is mapped to be run.
     */
    static String problem(String image, List<String> maps) {
        String folder = image.substring(0, image.lastIndexOf('/') + 1);
        for (String part : PARTS) {
            boolean mapped = maps.stream().anyMatch(line -> {
                // address, rights, offset, device, inode, path
                String[] fields = line.split("\\s+", 6);
                return fields.length == 6 && fields[1].contains("x")
                        && fields[5].startsWith(folder) && fields[5].endsWith("/" + part);
            });
            if (!mapped) {
                return "the boot image in " + folder + " is not in use (" + part + " is not loaded): it is "
                        + "missing, or was made for another Android; the log says which. Without it every "
                        + "app is slower and takes much more memory";
            }
        }
        return null;
    }
}
