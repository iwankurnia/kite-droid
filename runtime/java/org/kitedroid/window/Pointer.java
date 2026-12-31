package org.kitedroid.window;

import android.view.PointerIcon;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/** The mouse's shape over the window: Android's number for it, as the name CSS has for it. */
final class Pointer {
    private final Link link;
    private String told = "default";

    private Pointer(Link link) {
        this.link = link;
    }

    static void join(Link link, WindowSession windows) {
        windows.whenPointing(new Pointer(link)::show);
    }

    /** One thread at a time: the session calls this while it is locked. */
    private void show(int type) {
        String name = name(type);
        if (!name.equals(told)) {
            told = name;
            link.send(Message.event("cursor").with("name", name));
        }
    }

    /** What has no name, such as a picture of the app's own, is the usual arrow. */
    static String name(int type) {
        return switch (type) {
            case PointerIcon.TYPE_NULL -> "none";
            case PointerIcon.TYPE_CONTEXT_MENU -> "context-menu";
            case PointerIcon.TYPE_HAND -> "pointer";
            case PointerIcon.TYPE_HELP -> "help";
            case PointerIcon.TYPE_WAIT -> "wait";
            case PointerIcon.TYPE_CELL -> "cell";
            case PointerIcon.TYPE_CROSSHAIR -> "crosshair";
            case PointerIcon.TYPE_TEXT -> "text";
            case PointerIcon.TYPE_VERTICAL_TEXT -> "vertical-text";
            case PointerIcon.TYPE_ALIAS -> "alias";
            case PointerIcon.TYPE_COPY -> "copy";
            case PointerIcon.TYPE_NO_DROP -> "not-allowed";
            case PointerIcon.TYPE_ALL_SCROLL -> "all-scroll";
            case PointerIcon.TYPE_HORIZONTAL_DOUBLE_ARROW -> "ew-resize";
            case PointerIcon.TYPE_VERTICAL_DOUBLE_ARROW -> "ns-resize";
            case PointerIcon.TYPE_TOP_RIGHT_DIAGONAL_DOUBLE_ARROW -> "nesw-resize";
            case PointerIcon.TYPE_TOP_LEFT_DIAGONAL_DOUBLE_ARROW -> "nwse-resize";
            case PointerIcon.TYPE_ZOOM_IN -> "zoom-in";
            case PointerIcon.TYPE_ZOOM_OUT -> "zoom-out";
            case PointerIcon.TYPE_GRAB -> "grab";
            case PointerIcon.TYPE_GRABBING -> "grabbing";
            default -> "default";
        };
    }
}
