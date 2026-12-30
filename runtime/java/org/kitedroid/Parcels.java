package org.kitedroid;

import android.os.Parcel;
import android.os.Parcelable;

/**
 * Copies as a call between two processes makes them. What Android hands to a system service or gets from one
 * is never the object itself; here service and app are one process, so the copy is made on purpose.
 */
public final class Parcels {
    private Parcels() {}

    /**
     * Sends it through a parcel for nobody to read: whoever puts in it what a parcel cannot carry is told
     * here, as on a phone.
     */
    public static void send(Parcelable sent) {
        Parcel parcel = Parcel.obtain();
        try {
            parcel.writeParcelable(sent, 0);
        } finally {
            parcel.recycle();
        }
    }

    public static <T extends Parcelable> T copy(T original, Parcelable.Creator<T> creator) {
        Parcel parcel = Parcel.obtain();
        try {
            original.writeToParcel(parcel, 0);
            parcel.setDataPosition(0);
            return creator.createFromParcel(parcel);
        } finally {
            parcel.recycle();
        }
    }
}
