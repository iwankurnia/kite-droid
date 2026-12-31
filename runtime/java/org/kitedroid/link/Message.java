package org.kitedroid.link;

import java.io.FileDescriptor;
import org.json.JSONException;
import org.json.JSONObject;

/** One line to the desktop's side with the files that go beside it (docs/PROTOCOL.md). */
public record Message(JSONObject about, FileDescriptor[] files) {
    private static final FileDescriptor[] NONE = {};

    public static Message event(String kind) {
        return new Message(new JSONObject(), NONE).with("ev", kind);
    }

    public static Message request(String what) {
        return new Message(new JSONObject(), NONE).with("do", what);
    }

    public Message with(String name, Object value) {
        try {
            about.put(name, value);
        } catch (JSONException error) {
            throw new IllegalArgumentException("not a value for a message: " + name, error);
        }
        return this;
    }

    /** The same line with these files beside it; whoever sends it still owns them. */
    public Message carrying(FileDescriptor... carried) {
        return new Message(about, carried);
    }
}
