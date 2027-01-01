package org.kitedroid.tunes;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.widget.TextView;

/** A player that plays nothing: it pauses itself once through its own controller, and plays again. */
public final class MainActivity extends Activity {
    private static final long OFFERED = PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE
            | PlaybackState.ACTION_SKIP_TO_NEXT | PlaybackState.ACTION_SEEK_TO;

    private MediaSession session;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        TextView text = new TextView(this);
        text.setTextSize(30);
        text.setText("Playing");
        setContentView(text);
        session = new MediaSession(this, "tunes");
        session.setCallback(new MediaSession.Callback() {
            @Override
            public void onPlay() {
                say("play");
                state(PlaybackState.STATE_PLAYING, 1000);
            }

            @Override
            public void onPause() {
                say("pause");
                state(PlaybackState.STATE_PAUSED, 1000);
            }

            @Override
            public void onSkipToNext() {
                say("next");
                about("Second");
            }

            @Override
            public void onSkipToPrevious() {
                say("previous, which was not offered");
            }

            @Override
            public void onSeekTo(long position) {
                say("seek " + position);
                state(PlaybackState.STATE_PAUSED, position);
            }
        });
        about("<b>Song</b>\u202e\none");
        state(PlaybackState.STATE_PLAYING, 1000);
        session.setActive(true);

        MediaController own = new MediaController(this, session.getSessionToken());
        say("own controller sees " + own.getPlaybackState().getState() + " of " + own.getPackageName());
        own.registerCallback(new MediaController.Callback() {
            private boolean again;

            @Override
            public void onPlaybackStateChanged(PlaybackState now) {
                if (!again && now.getState() == PlaybackState.STATE_PAUSED) {
                    again = true;
                    own.getTransportControls().play();
                }
            }
        });
        own.getTransportControls().pause();
    }

    private void about(String title) {
        Bitmap picture = Bitmap.createBitmap(600, 600, Bitmap.Config.ARGB_8888);
        picture.eraseColor(Color.BLUE);
        session.setMetadata(new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, "Nobody")
                .putString(MediaMetadata.METADATA_KEY_ALBUM, "Silence")
                .putLong(MediaMetadata.METADATA_KEY_DURATION, 200_000)
                .putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, picture)
                .build());
    }

    private void state(int state, long position) {
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(OFFERED)
                .setState(state, position, state == PlaybackState.STATE_PLAYING ? 1 : 0,
                        SystemClock.elapsedRealtime())
                .build());
    }

    private static void say(String words) {
        Log.w("tunes", "tunes " + words);
    }
}
