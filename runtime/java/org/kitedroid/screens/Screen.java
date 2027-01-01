package org.kitedroid.screens;

import android.app.ResultInfo;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.os.Bundle;
import android.os.IBinder;
import android.os.IInterface;
import android.os.PersistableBundle;
import android.os.ResultReceiver;
import android.os.ShellCallback;
import android.window.SizeConfigurationBuckets;
import com.android.internal.content.ReferrerIntent;
import java.io.FileDescriptor;
import java.util.ArrayList;
import java.util.List;

/**
 * One activity on the stack: what a phone's system server keeps of it. The activity itself lives with
 * Android's {@code ActivityThread}, which knows it by the token.
 *
 * <p>Changed only while the {@link ScreenStack} is locked.
 */
final class Screen implements LaunchRules.Placed {
    /** What the app was last told to be. */
    enum State {
        NOT_LAUNCHED, RESUMED, PAUSED, STOPPED
    }

    final IBinder token = new Token();
    final int ident;
    final ActivityInfo info;
    /** As it was started with: {@code setIntent} in the app does not change it. */
    final Intent intent;
    /** Who waits for a result, and under which number; null and -1 for nobody. */
    Screen resultTo;
    String resultWho;
    int requestCode;

    int resultCode;
    Intent resultData;
    /** For its next resume. */
    final List<ResultInfo> results = new ArrayList<>();
    final List<ReferrerIntent> intents = new ArrayList<>();

    State state = State.NOT_LAUNCHED;
    /**
     * Stands for a question to the desktop's side ({@link Elsewhere}): it has no activity and no window, and
     * what is under it is paused, not stopped, as the desktop's window lies over the app's.
     */
    boolean outside;
    boolean closing;
    /** What the activity last saved when it stopped, for when it is made anew; null for nothing. */
    Bundle saved;
    PersistableBundle kept;
    /** It was told to stop, and what it saved has not come yet. */
    boolean saving;
    /** The configuration it has; another one is current until this screen is next shown. */
    Configuration given;
    /** Which sizes its resources tell apart, so a resize that changes none of them restarts nothing. */
    SizeConfigurationBuckets sizes;
    int orientation;
    /** What the activity calls itself and its accent; null and 0 where it says nothing. */
    String title;
    int colour;

    Screen(int ident, ActivityInfo info, Intent intent) {
        this.ident = ident;
        this.info = info;
        this.intent = intent;
        this.orientation = info.screenOrientation;
    }

    /** The activity's own class: an alias stands for another. */
    @Override
    public String name() {
        return className(info);
    }

    static String className(ActivityInfo info) {
        return info.targetActivity != null ? info.targetActivity : info.name;
    }

    @Override
    public LaunchRules.Mode mode() {
        return LaunchRules.Mode.values()[info.launchMode];
    }

    @Override
    public Object asked() {
        return new Intent.FilterComparison(intent);
    }

    @Override
    public String toString() {
        return info.name + " #" + ident;
    }

    /**
     * A name for the screen that is no {@code android.os.Binder}: what Android's code takes for one of those
     * it made itself, and then {@code Activity.recreate} does nothing. A phone's token comes from another
     * process and is none either.
     */
    private static final class Token implements IBinder {
        @Override
        public String getInterfaceDescriptor() {
            return null;
        }

        @Override
        public boolean pingBinder() {
            return true;
        }

        @Override
        public boolean isBinderAlive() {
            return true;
        }

        @Override
        public IInterface queryLocalInterface(String descriptor) {
            return null;
        }

        @Override
        public void dump(FileDescriptor to, String[] args) {
            // Nothing to say.
        }

        @Override
        public void dumpAsync(FileDescriptor to, String[] args) {
            // Nothing to say.
        }

        @Override
        public boolean transact(int code, android.os.Parcel data, android.os.Parcel reply, int flags) {
            return false;
        }

        @Override
        public void linkToDeath(DeathRecipient recipient, int flags) {
            // It lives as long as the process.
        }

        @Override
        public boolean unlinkToDeath(DeathRecipient recipient, int flags) {
            return true;
        }

        @Override
        public void shellCommand(FileDescriptor in, FileDescriptor out, FileDescriptor err, String[] args,
                ShellCallback callback, ResultReceiver receiver) {
            // Takes no commands.
        }
    }
}
