# M4: Files and desktop

Open, save, share, links, copy and paste, through the desktop's own windows. An app never sees a path outside its own folder.

## M4.1 The door
Status: done
Needs: M3.2
Model: Sonnet, then review
Proof: scripts/door.py (`App`, `beneath`, `do_*`), Door.java

**Goal** The desktop side answers the protocol's file requests, for a made-up app first.

**Read** PROTOCOL.md "Files"

**Files** `host/kitedroid/door/files.py`, `beneath.py`, `store.py`, `host/kitedroid/messages.py`, `tests/unit/test_beneath.py`, `tests/unit/test_files.py`

**Do**
1. `beneath.py`: `openat2` through `ctypes` with `RESOLVE_BENEATH | RESOLVE_NO_MAGICLINKS`. If the kernel lacks it, refuse to work; no weaker way.
2. `files.py`: every file request of the protocol. Keys are 128 random bits. Folder work (`make`, `rename`, `delete`) goes through an open folder, never a joined path.
3. `store.py`: remembered keys per app, written to a new file and renamed; at most 512 (Android's limit), the oldest go first.
4. `delete` moves to the wastebasket when the file is in the person's own folders, and deletes otherwise.

**Watch out** Links inside a picked folder that point outside must fail to open and be left out of lists. A name with `/`, NUL, `.` or `..` is refused. Between a check and the use of a file, the app may swap it: always work on the open file.

**Done when** `test_beneath.py` holds 15 ways out (`..`, links, links to links, `/proc/self/fd`, swapped while open), all refused; every request has a test for yes, no and wrong key.

## M4.2 Choosing files
Status: done
Needs: M4.1
Model: Sonnet
Proof: scripts/door.py (`do_pick`)

**Goal** An app's "open", "save as" and "choose folder" show the desktop's own file window.

**Read** T28 to T30; the documentation of `org.freedesktop.portal.FileChooser` and `org.freedesktop.host.portal.Registry`

**Files** `host/kitedroid/backends/base.py`, `backends/generic.py`, `host/kitedroid/portal.py`, `tests/desk/test_pick.py`

**Do**
1. `base.py`: the back end interface from DESIGN.md's table, with a docstring for each method. `generic.py`: file choosing only, for now.
2. `portal.py`: requests that are answered later, one bus connection per app, registered under the app's desktop id where the Registry exists (T30).
3. The window belongs to the app's window (`parent_window`: `wayland:` or `x11:` handle).
4. File types become filters, with "All files" as the second choice. The start folder is the last one used by this app, else Documents.
5. Saving into a place that cannot be written: ask again with the reason (T29). Read-only: test it (T28).

**Watch out** The app may close while the question is open: close the window too. The answer may come after minutes.

**Done when** desk tests: open one, open several, save new, save over an old one, save in an unwritable folder, choose a folder, cancel, app closes during the question.

## M4.3 Files on Android's side
Status: done
Needs: M4.2
Model: Sonnet, then review
Proof: Docs.java, Outside.java (pickers)

**Goal** `ACTION_OPEN_DOCUMENT`, `ACTION_CREATE_DOCUMENT`, `ACTION_OPEN_DOCUMENT_TREE`, `ACTION_GET_CONTENT` and the photo picker work, with files that stay available after a restart.

**Read** Android's `DocumentsContract.java` and `DocumentsProvider.java`; SERVICES.md "uri grants"

**Files** `runtime/java/org/kitedroid/files/PickedFiles.java` (a `DocumentsProvider`), `files/Pickers.java`, `services/UriGrantsHandler.java`, `tests/desk/test_documents.py`

**Do**
1. A provider with one address per key; tree addresses for folders. Flags say honestly what may be done (write, delete, rename, make).
2. `openDocument` gives the open file from the door directly. Modes: r, w, wt, wa, rw, rwt.
3. The pickers are screens in the stack (M1.6) that draw nothing and wait for the answer.
4. `takePersistableUriPermission` becomes `keep`.
5. Thumbnails: `openDocumentThumbnail` from the desktop's thumbnail cache if there is one, otherwise not offered.

**Watch out** An app may invent an address: unknown keys give `FileNotFoundException`, as on Android, never "permission denied" with details.

**Done when** the test app reads, writes, appends and lists, also after a restart. (KeePassDX's vault is checked in M7.3, Markor's folder in M4.4.)

**Where it stands (2027-01-01):** built, and the test app does all of it (`tests/desk/test_documents.py`, our own app `tests/apps/docs`). The two real apps cannot do their part yet: KeePassDX writes its vault in a foreground service (M7), so the file chosen in the desktop's window stays empty; Markor asks for all of `/sdcard` and uses no picker (M4.4, the old way). Try both again then.

## M4.4 The person's pictures, videos, music and downloads
Status: doing
Needs: M4.3
Model: Sonnet, then review
Proof: Shelf.java

**Goal** Apps save their own pictures and downloads where the person finds them; an app that needs the person's pictures or music gets the folders the person chooses.

**Read** Android's `MediaStore.java`; PROTOCOL.md `own.*`

**Files** `runtime/java/org/kitedroid/files/MediaShelf.java`, `host/kitedroid/door/media.py`, `tests/desk/test_media_store.py`

**Do**
1. An app's own new files go to `Pictures/<app name>` and so on, without a question. `DownloadManager` saves to `Downloads/<app name>`.
2. `READ_MEDIA_IMAGES`, `READ_MEDIA_VIDEO` and `READ_MEDIA_AUDIO`: ask once, "Let Gallery see your Pictures folder?", with "Choose another folder" and "Don't allow". The answer is remembered, and can be changed later.
3. Queries (`MediaStore`) are answered from an index the desktop side keeps for the allowed folders: name, size, date, kind, size in pixels, length, title and artist. It is built once, then follows changes (inotify), and is read without waiting for the whole folder.
4. The old way: apps that read `/sdcard/...` directly see the allowed folders there, shown into the box **at its start**. If allowed while running, tell the person that the app must start again.

**Watch out** Many apps write SQL into `selection`. Use Android's own `SQLiteQueryBuilder` on a table inside the app's process, filled with only what is allowed; never pass their SQL to the desktop side.

**Done when** Fossify Gallery shows 1,000 made-up pictures within 1 s of opening; Fossify Music lists songs with titles; a new file appears without a restart; without permission both lists are empty; Markor opens a folder and edits a file in it.

Built (2027-01-01). Pictures, videos and music are asked for when the app requests the permission ("Let X see your Pictures folder?", with "Choose another folder", "Don't allow" and "Allow"; one question at a time, its buttons dead for the first second). Documents and downloads are only switched with `kite-droid settings documents|downloads on APP`, which switches the other three too. All are off until the person says yes, and count from the app's next start. An app with all files access may also write into what it is shown.

## M4.5 Links, sharing and opening with other programs
Status: open
Needs: M4.3
Model: Sonnet, then review
Proof: Outside.java, Manager.java (`startActivity`)

**Goal** An app opens links and files with the desktop's programs, and the desktop opens files and links with an app.

**Read** PROTOCOL.md `open-uri`

**Files** `runtime/java/org/kitedroid/screens/Outside.java`, `host/kitedroid/door/opening.py`, `host/kitedroid/desktop_entry.py`, `tests/desk/test_open.py`

**Do**
1. Out: `ACTION_VIEW` for http, https, mailto, tel and geo through the portal's OpenURI. Files (`content:` addresses of the app's own provider) are copied by the desktop side into a private folder, read-only, then opened through the portal with its question.
2. `ACTION_SEND` and `ACTION_SEND_MULTIPLE`: a small share window with the installed Android apps that accept it, "Copy", "Save to a folder" and "E-mail".
3. In: MIME types from the manifest go into the desktop entry. `kite-droid run ID FILE...` hands the file over as a key, readable and writable as the app needs. Links an app has claimed go to it only if the person made it the default.
4. An app may start something outside only after a press by the person in the last 5 seconds.

**Watch out** Never hand on `file:`, `javascript:` or unknown schemes.

**Done when** a link in the test app opens in the (made-up) browser; a text file opened with Markor from the desktop is edited in place; two installed test apps share a picture.

## M4.6 Copy, paste, drag and drop
Status: open
Needs: M2.8, M4.3
Model: Sonnet
Proof: Answers.java (`IClipboard`)

**Goal** Text, pictures and files can be copied between Android apps and everything else.

**Files** `runtime/java/org/kitedroid/services/ClipboardHandler.java`, `host/kitedroid/clipboard.py`, `host/kitedroid/window.py`, `tests/desk/test_clipboard.py`

**Do**
1. Copy in the app: offered to the desktop as text, HTML, a picture or files. Paste: read only when the app asks and its window has the focus.
2. Drag from the desktop into the app: a `DragEvent` with picked files. Out of the app: text, pictures and files.
3. A clip marked sensitive (passwords) is not put into clipboard histories (`x-kde-passwordManagerHint`), and is cleared as the app asks.

**Watch out** An app without the focus must not read the clipboard. The desktop side decides that, not the app.

**Done when** desk tests go both ways for text, a PNG and a file; a background app gets nothing.

## M4.7 Settings per app
Status: open
Needs: M4.2
Model: Sonnet
Proof: -

**Goal** One window shows what an app may do and how much room it takes, and lets the person change it.

**Files** `host/kitedroid/ui/app_settings.py`, `host/kitedroid/cli.py`, `tests/desk/test_settings.py`

**Do**
1. `kite-droid settings [ID]`, and an action "Settings" in each desktop entry: folders and files it may use (remove one, remove all), network on or off, later camera, microphone, notifications and background (M6, M7), size, "Clear cache", "Clear data", "Uninstall".
2. Uninstall asks whether to keep the app's data; clearing and uninstalling say what will be lost.
3. Android's own "app settings" intent opens this window.

**Done when** each control has a desk test that checks its effect in the app; the window works with the keyboard alone and has names for a screen reader.
