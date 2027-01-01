package org.kitedroid.services;

import android.media.AudioAttributes;
import android.media.IAudioFocusDispatcher;
import android.media.IAudioService;
import android.media.PlayerBase;
import android.media.audiopolicy.IAudioPolicyCallback;
import android.os.IBinder;

/**
 * The audio service: focus is always granted, the volume is 10 of 15, the ringer is normal (T33). The sound
 * itself goes to the desktop's PipeWire (docs/sound.md).
 */
public final class AudioHandler extends Handler {
    private static final int AUDIOFOCUS_REQUEST_GRANTED = 1;
    private static final int AUDIOFOCUS_GAIN = 1;
    private static final int STREAM_SYSTEM = 1;
    private static final int MAX_VOLUME = 15;
    private static final int VOLUME = 10;
    private static final int RINGER_MODE_NORMAL = 2;
    private static final int AUDIO_MODE_NORMAL = 0;
    private int lastPlayer;

    AudioHandler() {
        super(IAudioService.class);
    }

    public int requestAudioFocus(AudioAttributes attributes, int focusRequest) {
        return AUDIOFOCUS_REQUEST_GRANTED;
    }

    public int abandonAudioFocus(IAudioFocusDispatcher dispatcher, String clientId) {
        return AUDIOFOCUS_REQUEST_GRANTED;
    }

    public int getCurrentAudioFocus(IBinder clientId) {
        return AUDIOFOCUS_GAIN;
    }

    public int getStreamMaxVolume(int streamType) {
        return MAX_VOLUME;
    }

    public int getStreamMinVolume(int streamType) {
        return 0;
    }

    public int getStreamVolume(int streamType) {
        return VOLUME;
    }

    public int getLastAudibleStreamVolume(int streamType) {
        return VOLUME;
    }

    public int getRingerModeExternal() {
        return RINGER_MODE_NORMAL;
    }

    public int getRingerModeInternal() {
        return RINGER_MODE_NORMAL;
    }

    public boolean isValidRingerMode(int ringerMode) {
        return ringerMode >= 0 && ringerMode <= RINGER_MODE_NORMAL;
    }

    public boolean isStreamMute(int streamType) {
        return false;
    }

    public boolean isMasterMute() {
        return false;
    }

    public boolean isVolumeFixed() {
        return false;
    }

    public int getUiSoundsStreamType() {
        return STREAM_SYSTEM;
    }

    public int getMode() {
        return AUDIO_MODE_NORMAL;
    }

    public int getFocusRampTimeMs(int focusGain, AudioAttributes attributes) {
        return 0;
    }

    public int setFocusPropertiesForPolicy(int ducking, IAudioPolicyCallback callback) {
        return 0;
    }

    public synchronized int trackPlayer(PlayerBase.PlayerIdCard card) {
        lastPlayer = lastPlayer >= 0x7ffffffe ? 1 : lastPlayer + 1;
        return lastPlayer;
    }

    public void playerAttributes(int playerId, AudioAttributes attributes) {}

    public void playerEvent(int playerId, int event, int[] deviceIds) {}

    public void playerSessionId(int playerId, int sessionId) {}

    public void releasePlayer(int playerId) {}

    public void setStreamVolume(int streamType, int index, int flags, String callingPackage) {}

    public void adjustStreamVolume(int streamType, int direction, int flags, String callingPackage) {}
}
