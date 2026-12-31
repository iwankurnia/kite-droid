package org.kitedroid.link;

import android.os.IBinder;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import java.io.DataInput;
import java.io.DataOutput;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.List;

/**
 * A parcel as it can cross to another process: its words as they are, and in the places of its files and
 * objects what stands for them. Nothing needs to be known of what is written in it.
 *
 * <p>A parcel does not say where its objects are, and refuses to read one as a number: it gives nought. So
 * each nought is asked whether an object or a file starts there.
 */
final class ParcelWords {
    private static final int WORD = 0;
    private static final int FILE = 1;
    private static final int OBJECT = 2;
    private static final int OBJECT_BYTES = 24;
    /** More than any call between an app and its drawing process takes. */
    static final int LONGEST = 1 << 20;

    /** How objects are named to the other side and found again. */
    interface Objects {
        int name(IBinder object);

        IBinder named(int name);
    }

    private ParcelWords() {}

    /** Writes the parcel to {@code out}; copies of its files are added to {@code files}, to be closed. */
    static void write(Parcel parcel, DataOutput out, List<ParcelFileDescriptor> files, Objects objects)
            throws IOException {
        int size = parcel.dataSize();
        if (size > LONGEST || size % 4 != 0) {
            throw new IOException("a parcel of " + size + " bytes is not carried");
        }
        out.writeInt(size);
        int before = parcel.dataPosition();
        for (int at = 0; at < size; ) {
            parcel.setDataPosition(at);
            int word = parcel.readInt();
            IBinder object = null;
            ParcelFileDescriptor file = null;
            // An object is six words, and each reads as nought; to ask where none is fills the log.
            if (word == 0 && noughts(parcel, at, size)) {
                parcel.setDataPosition(at);
                object = parcel.readStrongBinder();
                if (object == null) {
                    parcel.setDataPosition(at);
                    file = parcel.readFileDescriptor();
                }
            }
            if (object != null) {
                out.writeByte(OBJECT);
                out.writeInt(objects.name(object));
                at = parcel.dataPosition();
            } else if (file != null) {
                out.writeByte(FILE);
                files.add(file);
                at = parcel.dataPosition();
            } else {
                out.writeByte(WORD);
                out.writeInt(word);
                at += 4;
            }
        }
        parcel.setDataPosition(before);
    }

    /** Whether the words of a whole object from {@code at} on could all be one's. */
    private static boolean noughts(Parcel parcel, int at, int size) {
        if (at + OBJECT_BYTES > size) {
            return false;
        }
        for (int next = at + 4; next < at + OBJECT_BYTES; next += 4) {
            parcel.setDataPosition(next);
            if (parcel.readInt() != 0) {
                return false;
            }
        }
        return true;
    }

    /**
     * Fills {@code parcel} as the other side's was. The parcel takes copies of the files it uses, from the
     * front of {@code files}; those stay the caller's to close.
     */
    static void read(DataInput in, Parcel parcel, List<FileDescriptor> files, Objects objects)
            throws IOException {
        int size = in.readInt();
        if (size < 0 || size > LONGEST) {
            throw new IOException("a parcel of " + size + " bytes is not carried");
        }
        int used = 0;
        while (parcel.dataPosition() < size) {
            int kind = in.readByte();
            if (kind == WORD) {
                parcel.writeInt(in.readInt());
            } else if (kind == OBJECT) {
                parcel.writeStrongBinder(objects.named(in.readInt()));
            } else if (kind == FILE && used < files.size()) {
                parcel.writeFileDescriptor(files.get(used++));
            } else {
                throw new IOException("a parcel that cannot be made again");
            }
        }
        parcel.setDataPosition(0);
    }
}
