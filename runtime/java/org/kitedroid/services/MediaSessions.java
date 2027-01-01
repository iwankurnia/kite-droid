package org.kitedroid.services;

import android.app.ActivityThread;
import android.graphics.Bitmap;
import android.media.MediaMetadata;
import android.media.session.ISession;
import android.media.session.ISessionCallback;
import android.media.session.ISessionController;
import android.media.session.ISessionControllerCallback;
import android.media.session.PlaybackState;
import android.os.Binder;
import android.os.IBinder;
import android.os.IInterface;
import android.os.Parcel;
import android.os.Process;
import android.os.RemoteException;
import android.os.SystemClock;
import android.util.Log;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Function;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/**
 * The app's media sessions, of which the desktop's side hears of one: the one that plays, or else the one
 * that changed last, among those that are active and offer something to press (docs/PROTOCOL.md).
 */
public final class MediaSessions {
    private static final String TAG = "kite-droid";
    private static final int WORDS = 1024;
    private static final long OFFERED = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE
            | PlaybackState.ACTION_PLAY_PAUSE | PlaybackState.ACTION_STOP | PlaybackState.ACTION_SKIP_TO_NEXT
            | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_SEEK_TO;

    /** An object of ours as an interface of Android's. */
    private final Function<Handler, IInterface> face;
    /** The one that changed last is last. */
    private final List<Session> sessions = new ArrayList<>();
    private Link desktop;
    private String told = "";
    private Bitmap art;

    MediaSessions(Function<Handler, IInterface> face) {
        this.face = face;
    }

    public synchronized void join(Link link) {
        desktop = link;
        link.on("media_key", this::pressed);
    }

    synchronized ISession create(ISessionCallback callback, String tag) {
        Session session = new Session(callback, tag);
        session.own = (ISession) face.apply(new SessionHandler(session));
        session.controller = (ISessionController) face.apply(new ControllerHandler(session));
        sessions.add(session);
        return session.own;
    }

    private synchronized Session current() {
        Session found = null;
        for (Session one : sessions) {
            if (one.controllable() && (found == null || one.playing() || !found.playing())) {
                found = one;
            }
        }
        return found;
    }

    private synchronized void changed(Session session) {
        if (sessions.remove(session)) {
            sessions.add(session);
        }
        tell();
    }

    private synchronized void tell() {
        if (desktop == null) {
            return;
        }
        Session session = current();
        if (session == null) {
            art = null;
            if (!told.isEmpty()) {
                told = "";
                desktop.send(Message.event("media").with("on", false));
            }
            return;
        }
        PlaybackState state = session.state;
        MediaMetadata about = session.metadata;
        String status = session.playing() ? "playing"
                : state.getState() == PlaybackState.STATE_PAUSED ? "paused" : "stopped";
        String title = words(about, MediaMetadata.METADATA_KEY_TITLE,
                MediaMetadata.METADATA_KEY_DISPLAY_TITLE);
        String artist = words(about, MediaMetadata.METADATA_KEY_ARTIST,
                MediaMetadata.METADATA_KEY_DISPLAY_SUBTITLE);
        String album = words(about, MediaMetadata.METADATA_KEY_ALBUM, null);
        long duration = about == null ? 0 : about.getLong(MediaMetadata.METADATA_KEY_DURATION);
        Bitmap picture = picture(about);
        // What the app last said, not where it has got to: saying the same again is not news.
        String saying = status + '\n' + title + '\n' + artist + '\n' + album + '\n' + duration + '\n'
                + state.getPosition() + '\n' + state.getLastPositionUpdateTime() + '\n'
                + state.getPlaybackSpeed() + '\n' + state.getActions();
        if (saying.equals(told) && picture == art) {
            return;
        }
        told = saying;
        long position = Math.max(0, state.getPosition());
        if (session.playing() && state.getLastPositionUpdateTime() > 0) {
            long since = SystemClock.elapsedRealtime() - state.getLastPositionUpdateTime();
            position += (long) (since * state.getPlaybackSpeed());
        }
        Message message = Message.event("media")
                .with("on", true)
                .with("state", status)
                .with("title", title)
                .with("artist", artist)
                .with("album", album)
                .with("duration", within(duration))
                .with("position", within(position))
                .with("speed", (int) Math.max(0, Math.min(1600, state.getPlaybackSpeed() * 100)))
                .with("can", can(state.getActions()));
        if (picture != null && picture == art) {
            message.with("art", "same");
        } else if (picture != null) {
            message = Notifications.withPixels(message, picture);
        }
        art = picture;
        desktop.send(message);
    }

    private static long within(long milliseconds) {
        return Math.max(0, Math.min(1_000_000_000_000L, milliseconds));
    }

    private static JSONArray can(long actions) {
        JSONArray found = new JSONArray();
        add(found, actions, PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PLAY_PAUSE, "play");
        add(found, actions, PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE, "pause");
        add(found, actions, PlaybackState.ACTION_STOP, "stop");
        add(found, actions, PlaybackState.ACTION_SKIP_TO_NEXT, "next");
        add(found, actions, PlaybackState.ACTION_SKIP_TO_PREVIOUS, "previous");
        add(found, actions, PlaybackState.ACTION_SEEK_TO, "seek");
        return found;
    }

    private static void add(JSONArray found, long actions, long any, String name) {
        if ((actions & any) != 0) {
            found.put(name);
        }
    }

    private static String words(MediaMetadata about, String key, String other) {
        CharSequence found = about == null ? null : about.getText(key);
        if (found == null && about != null && other != null) {
            found = about.getText(other);
        }
        return Notifications.cut(found, WORDS);
    }

    private static Bitmap picture(MediaMetadata about) {
        if (about == null) {
            return null;
        }
        Bitmap found = about.getBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART);
        if (found == null) {
            found = about.getBitmap(MediaMetadata.METADATA_KEY_ART);
        }
        return found != null ? found : about.getBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON);
    }

    private void pressed(JSONObject about) {
        Session session = current();
        if (session != null) {
            session.press(about.optString("key"), about.optLong("position"));
        }
    }

    /** One of the app's sessions, as the app last set it. */
    private final class Session {
        private final ISessionCallback callback;
        private final String tag;
        private final List<ISessionControllerCallback> watching = new ArrayList<>();
        private ISession own;
        private ISessionController controller;
        private boolean active;
        private long flags;
        private PlaybackState state;
        private MediaMetadata metadata;

        Session(ISessionCallback callback, String tag) {
            this.callback = callback;
            this.tag = tag;
        }

        boolean controllable() {
            return active && state != null && (state.getActions() & OFFERED) != 0;
        }

        boolean playing() {
            return state != null && switch (state.getState()) {
                case PlaybackState.STATE_PAUSED, PlaybackState.STATE_STOPPED, PlaybackState.STATE_NONE,
                        PlaybackState.STATE_ERROR -> false;
                default -> true;
            };
        }

        void press(String key, long position) {
            String from = ActivityThread.currentPackageName();
            int pid = Process.myPid();
            int uid = Process.myUid();
            try {
                switch (key) {
                    case "play" -> callback.onPlay(from, pid, uid);
                    case "pause" -> callback.onPause(from, pid, uid);
                    case "stop" -> callback.onStop(from, pid, uid);
                    case "next" -> callback.onNext(from, pid, uid);
                    case "previous" -> callback.onPrevious(from, pid, uid);
                    case "seek" -> callback.onSeekTo(from, pid, uid, position);
                    default -> Log.w(TAG, "a media key that is none: " + key);
                }
            } catch (RemoteException error) {
                Log.w(TAG, "the session did not take " + key, error);
            }
        }

        /** Tells the app's own controllers, as the system does. */
        private void watchers(Watcher told) {
            List<ISessionControllerCallback> now;
            synchronized (MediaSessions.this) {
                now = List.copyOf(watching);
            }
            for (ISessionControllerCallback one : now) {
                try {
                    told.tell(one);
                } catch (RemoteException error) {
                    Log.w(TAG, "a controller of the session is gone", error);
                }
            }
        }
    }

    private interface Watcher {
        void tell(ISessionControllerCallback one) throws RemoteException;
    }

    /** What the app's {@code MediaSession} tells the system. */
    private final class SessionHandler extends Handler {
        private final Session session;

        SessionHandler(Session session) {
            super(ISession.class);
            this.session = session;
        }

        ISessionController getController() {
            return session.controller;
        }

        void setActive(boolean active) {
            session.active = active;
            changed(session);
        }

        void setFlags(int flags) {
            session.flags = flags;
        }

        void setPlaybackState(PlaybackState state) {
            session.state = state;
            changed(session);
            session.watchers(one -> one.onPlaybackStateChanged(state));
        }

        void setMetadata(MediaMetadata metadata, long duration, String description) {
            session.metadata = metadata;
            changed(session);
            session.watchers(one -> one.onMetadataChanged(metadata));
        }

        /** The queue is not shown, but Android writes it in parts into what this returns. */
        IBinder getBinderForSetQueue() {
            return new Binder() {
                @Override
                protected boolean onTransact(int code, Parcel data, Parcel reply, int how) {
                    if (reply != null) {
                        reply.writeNoException();
                    }
                    return true;
                }
            };
        }

        void destroySession() {
            synchronized (MediaSessions.this) {
                sessions.remove(session);
                tell();
            }
            session.watchers(ISessionControllerCallback::onSessionDestroyed);
        }
    }

    /** What the app's own {@code MediaController} asks of a session of the app's. */
    private final class ControllerHandler extends Handler {
        private final Session session;

        ControllerHandler(Session session) {
            super(ISessionController.class);
            this.session = session;
        }

        void registerCallback(String pkg, ISessionControllerCallback callback) {
            synchronized (MediaSessions.this) {
                session.watching.add(callback);
            }
        }

        void unregisterCallback(ISessionControllerCallback callback) {
            synchronized (MediaSessions.this) {
                session.watching.removeIf(one -> one.asBinder() == callback.asBinder());
            }
        }

        PlaybackState getPlaybackState() {
            return session.state;
        }

        MediaMetadata getMetadata() {
            return session.metadata;
        }

        long getFlags() {
            return session.flags;
        }

        String getPackageName() {
            return ActivityThread.currentPackageName();
        }

        String getTag() {
            return session.tag;
        }

        void play(String pkg) {
            session.press("play", 0);
        }

        void pause(String pkg) {
            session.press("pause", 0);
        }

        void stop(String pkg) {
            session.press("stop", 0);
        }

        void next(String pkg) {
            session.press("next", 0);
        }

        void previous(String pkg) {
            session.press("previous", 0);
        }

        void seekTo(String pkg, long position) {
            session.press("seek", position);
        }
    }
}
