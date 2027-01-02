package org.kitedroid.media;

import android.media.AudioAttributes;
import android.media.AudioDeviceAttributes;
import android.media.AudioFormat;
import java.util.ArrayList;

/**
 * AudioSystem's native methods: what Android's audio classes ask of the system's sound (docs/sound.md).
 * There is one output, the desktop's, at 48 kHz and stereo; the volume is 10 of 15.
 */
public final class SystemAudio {
    private static final int ERROR = -1;
    private static final int MAX_VOLUME = 15;
    private static final int VOLUME = 10;
    private static int lastSession;
    private static int lastPlayer;
    private static int lastRecorder;

    private SystemAudio() {}

    private static synchronized int nextSession() {
        lastSession = lastSession >= 0x7ffffffe ? 1 : lastSession + 1;
        return lastSession;
    }

    private static synchronized int nextPlayer() {
        lastPlayer = lastPlayer >= 0x7ffffffe ? 1 : lastPlayer + 1;
        return lastPlayer;
    }

    private static synchronized int nextRecorder() {
        lastRecorder = lastRecorder >= 0x7ffffffe ? 1 : lastRecorder + 1;
        return lastRecorder;
    }

    public static int native_getMaxChannelCount(Object self) {
        return 8;
    }

    public static int native_getMaxSampleRate(Object self) {
        return 192000;
    }

    public static int native_getMinSampleRate(Object self) {
        return 4000;
    }

    public static int newAudioSessionId(Object self) {
        return nextSession();
    }

    public static int newAudioPlayerId(Object self) {
        return nextPlayer();
    }

    public static int newAudioRecorderId(Object self) {
        return nextRecorder();
    }

    public static boolean isStreamActive(Object self, int stream, int inPastMs) {
        return false;
    }

    public static boolean isStreamActiveRemotely(Object self, int stream, int inPastMs) {
        return false;
    }

    public static boolean isSourceActive(Object self, int source) {
        return false;
    }

    public static boolean isMicrophoneMuted(Object self) {
        return false;
    }

    public static int getStreamVolumeIndex(Object self, int stream, int device) {
        return VOLUME;
    }

    public static int getVolumeIndexForAttributes(Object self, AudioAttributes attributes, int device) {
        return VOLUME;
    }

    public static int getMinVolumeIndexForAttributes(Object self, AudioAttributes attributes) {
        return 0;
    }

    public static int getMaxVolumeIndexForAttributes(Object self, AudioAttributes attributes) {
        return MAX_VOLUME;
    }

    public static int getVolumeIndexForGroup(Object self, int group, int device) {
        return VOLUME;
    }

    public static int getMinVolumeIndexForGroup(Object self, int group) {
        return 0;
    }

    public static int getMaxVolumeIndexForGroup(Object self, int group) {
        return MAX_VOLUME;
    }

    public static float getMasterVolume(Object self) {
        return 1.0f;
    }

    public static boolean getMasterMute(Object self) {
        return false;
    }

    public static boolean getMasterMono(Object self) {
        return false;
    }

    public static float getMasterBalance(Object self) {
        return 0.0f;
    }

    public static int getPrimaryOutputSamplingRate(Object self) {
        return 48000;
    }

    public static int getPrimaryOutputFrameCount(Object self) {
        return 1024;
    }

    public static int getOutputLatency(Object self, int stream) {
        return 0;
    }

    public static float getStreamVolumeDB(Object self, int stream, int index, int device) {
        return -6.0f;
    }

    public static String getParameters(Object self, String keys) {
        return "";
    }

    public static int getDeviceConnectionState(Object self, int device, String address) {
        return 1;
    }

    public static int getForceUse(Object self, int use) {
        return 0;
    }

    public static int getDirectPlaybackSupport(Object self, AudioFormat format, AudioAttributes attributes) {
        return 0;
    }

    public static int native_get_offload_support(Object self, int format, int channels, Object masks,
            int rate) {
        return 0;
    }

    public static boolean isHapticPlaybackSupported(Object self) {
        return false;
    }

    public static boolean isUltrasoundSupported(Object self) {
        return false;
    }

    public static boolean isCallScreeningModeSupported(Object self) {
        return false;
    }

    public static boolean supportsBluetoothVariableLatency(Object self) {
        return false;
    }

    public static boolean isBluetoothVariableLatencyEnabled(Object self) {
        return false;
    }

    public static boolean canBeSpatialized(Object self, AudioAttributes attributes, AudioFormat format,
            AudioDeviceAttributes[] devices) {
        return false;
    }

    public static int setSurroundFormatEnabled(Object self, int format, boolean enabled) {
        return ERROR;
    }

    public static int checkAudioFlinger(Object self) {
        return 0;
    }

    public static int systemReady(Object self) {
        return 0;
    }

    public static int getAudioHwSyncForSession(Object self, int session) {
        return 0;
    }

    /**
     * The image's shape (T73): the jar's has no type. No ports: the desktop's sound is one output. The
     * generation must not be 0: Android takes that for "not asked yet" and asks for ever (T191).
     */
    public static int listAudioPorts(Object self, ArrayList<Object> ports, int[] generation, int type) {
        generation[0] = 1;
        return 0;
    }

    public static int listAudioPatches(Object self, ArrayList<Object> patches, int[] generation) {
        generation[0] = 1;
        return 0;
    }
}
