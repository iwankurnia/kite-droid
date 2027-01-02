# Sharing the screen

An app gets Android's `MediaProjection`. The pictures come through the desktop's screen cast portal, taken by the
helper, and reach the app as a camera's do ([camera.md](camera.md)): a socket and sealed memory, no connection to
PipeWire or to the portal. There is no sound in them.

## Asked each time

1. Android's consent screen is answered by us, with the app's name: "Let “X” see your screen?" (T27: some desktops
   ask nothing). The name is short and in quotation marks, and has none of its own, so it cannot change the sentence.
2. Then the desktop's own question, which alone says which screen or window. The app names nothing, and no
   token is kept, so there is no share without both.

After three questions in a row that ended without a share, the app is refused until it is started anew. With its
window closed it is not asked at all, and a question that is open goes with the window.

The app gets a `MediaProjection`, and pictures only once it has a foreground service of the `mediaProjection`
kind, as on Android: until then the helper refuses every stream.

## While it shares

A window of ours says "X is sharing your screen", with "Stop". There is one share for each app at a time, with
one virtual display. Pictures are drawn into the display's surface whole, with black where the shapes differ.
The portal is asked for pictures only when something changes, at most 30 a second; a desktop that sends them faster is held to that by the
helper, and the last change is never dropped. Nothing runs when nobody
shares.

## The ends

Each of these shuts the app's socket, and the app hears `MediaProjection.Callback.onStop`:

- the app calls `stop()` or ends;
- "Stop", or the sign's window is closed;
- the desktop ends the portal's session;
- the screen or window goes away (T38), or is larger than about 20 million pixels (6016 x 3384 fits, 8K does not);
- the app is frozen, loses its foreground service, or its window is closed and it may not go on in the background.

## Where it stops

- The sign cannot be closed or moved by the app, but any window may lie over it, also the app's own in full screen:
  Wayland gives a program no way to stay on top. Closing the app's window ends the share, unless it may go on in
  the background.
- A share's virtual display has no windows of the app's own: `Presentation` on it shows nothing.
- A change of the screen's size gives pictures of the new shape inside the same surface; the app is not told
  (`onCapturedContentResize` is never called).
