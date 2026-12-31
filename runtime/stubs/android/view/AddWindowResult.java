package android.view;

/**
 * Only to compile against, and in no jar of ours: the class is Android's own, in the image. The classes we
 * compile against are of a slightly older Android 17, which did not have it yet. {@code tools/api_check.py}
 * lists what we use of it, and the tests look that up in the running image.
 */
public final class AddWindowResult {
    public int returnCode;
    public boolean appVisible;
    public boolean inTouchMode;
    public WindowRelayoutResult relayoutResult;
    public InputChannel inputChannel;
}
