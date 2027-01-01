package org.kitedroid.services;

import android.media.session.ISession;
import android.media.session.ISessionCallback;
import android.media.session.ISessionManager;
import android.os.Bundle;

/** Android's media session service, as far as an app asks it for sessions of its own. */
final class SessionManagerHandler extends Handler {
    private final MediaSessions sessions;

    SessionManagerHandler(MediaSessions sessions) {
        super(ISessionManager.class);
        this.sessions = sessions;
    }

    ISession createSession(String pkg, String opPkg, ISessionCallback callback, String tag, Bundle extras,
            int userId) {
        return sessions.create(callback, tag);
    }
}
