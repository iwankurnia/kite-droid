package org.kitedroid.services;

import android.content.ComponentName;
import android.graphics.Rect;
import android.os.IBinder;
import android.os.RemoteException;
import android.view.autofill.AutofillId;
import android.view.autofill.AutofillValue;
import android.view.autofill.IAutoFillManager;
import android.view.autofill.IAutoFillManagerClient;
import com.android.internal.os.IResultReceiver;

/**
 * There is no autofill service, and every question is answered with 0. These methods answer through a
 * receiver that the caller waits on: left alone, the first text field waits five seconds.
 */
final class AutofillHandler extends Handler {
    AutofillHandler() {
        super(IAutoFillManager.class);
    }

    void addClient(IAutoFillManagerClient client, ComponentName activity, int user, IResultReceiver answer)
            throws RemoteException {
        no(answer);
    }

    void startSession(IBinder activity, IBinder client, AutofillId field, Rect bounds, AutofillValue value,
            int user, boolean hasCallback, int flags, ComponentName component, boolean compatibility,
            IResultReceiver answer) throws RemoteException {
        no(answer);
    }

    void getAutofillServiceComponentName(IResultReceiver answer) throws RemoteException {
        no(answer);
    }

    void getDefaultFieldClassificationAlgorithm(IResultReceiver answer) throws RemoteException {
        no(answer);
    }

    void isServiceEnabled(int user, String packageName, IResultReceiver answer) throws RemoteException {
        no(answer);
    }

    void isServiceSupported(int user, IResultReceiver answer) throws RemoteException {
        no(answer);
    }

    private static void no(IResultReceiver answer) throws RemoteException {
        answer.send(0, null);
    }
}
