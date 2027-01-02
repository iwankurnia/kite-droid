# The protocol between an app's box and the desktop side

One unix stream socket per app, at `/kite/socket` in the box. The desktop side creates it before the app starts, so **the socket itself says
which app is asking**; an app cannot claim another name. This is the design for M2 to M7. The proof used the file requests as they are here, but sent
pictures through a shared file and input through a named pipe.

## Lines

- one JSON object per line, UTF-8, ending in `\n`; at most 64 KiB
- open files travel beside the line (`SCM_RIGHTS`), at most 16, in the order the message names them
- **request**: has `id` (a number, never used twice) and `do`. Exactly one **answer** with the same `id` follows: `{"id":7,"ok":true,...}` or
  `{"id":7,"ok":false,"why":"cancelled","errno":0}`. Answers may come in any order; a question to the person can take minutes
- **event**: has `ev` and no `id`; nobody answers it
- unknown fields are ignored; an unknown `do` gets `ok:false`; an unknown `ev` is ignored
- a line that is too long, is not JSON, or has more files than allowed closes the connection, and with it the app
- of the requests that came with files, at most 4 are open at once per app, and of those about files 1024 wait; further ones are
  refused at once (`busy`)
- every file received beside a line that turns out wrong is closed at once

First message from the app: `{"id":1,"do":"hello","version":1}`. Answer: `{"id":1,"ok":true,"version":1,"features":["files","camera"],
"density":200,"size":[600,1000],"dark":false,"font":1.0,"locale":"en-GB"}`. Both sides use the lower version.

## Windows (M2)

App to desktop:

| Event | Fields | Files | Meaning |
|---|---|---|---|
| `buffer` | `layer`, `buf`, `w`, `h`, `fourcc`, `modifier` (unsigned), `planes:[{offset,stride}]` | one per plane | a graphics buffer the app will use again; announced once |
| `shm` | `layer`, `buf`, `w`, `h`, `fourcc`, `stride` | 1 (memfd with `F_SEAL_SHRINK`) | the same for plain memory, when buffers cannot be shared |
| `present` | `layers:[{layer,buf,x,y,w,h,dim,crop}]`, `seq`, `fences` (how many files come) | up to 16 fences, all to be passed first | what the window shows now, bottom to top; a picture of another size is stretched to `w` x `h`; `dim` 0 to 255 darkens what is behind; `crop`, `[x,y,w,h]` in the window and often left out, cuts off what lies outside |
| `unbuffer` | `layer`, `buf` | | the desktop side may forget it |
| `title` | `text`, `colour` | | window title, one line of at most 256 characters (empty: the app's name), and accent as red, green and blue in one number, left out where there is none |
| `cursor` | `name` | | cursor shape, by its CSS name |
| `text-input` | `on`, `x`, `y`, `h`, `kind` | | a text field has the focus, or none has; where its cursor is, and `kind` text, number, phone, uri, email, password or pin. `x` to `kind` only with `on` true |
| `background` | | | back at the first screen: put the window out of the way, close nothing |
| `pong` | `n` | | the main thread has come to the `ping` with this number |
| `saved` | `n` | | the state asked for by `save` is on the disk |

Desktop to app:

| Event | Fields | Meaning |
|---|---|---|
| `released` | `layer`, `buf`, `seq` | the buffer is free to draw into again, as of the present `seq`; one sent once more in a later present is not (also one the app has sent `unbuffer` for) |
| `frame` | `time`, `interval` | draw the next picture now; sent only after a `present` and only while visible |
| `configure` | `w`, `h`, `density`, `dark`, `font` (the desktop's text scale, 0.5 to 2), `visible`, `focused` | the window changed |
| `touch` | `action`, `changed` (index in `points`), `points:[{id,x,y,pressure}]`, `time`, `source` "touch" or "mouse", `button` 1 or 3 for a mouse | Android's action numbers; 7 and 10 are the mouse moving over the window and leaving it, with no button down |
| `scroll` | `x`, `y`, `dx`, `dy`, `smooth` | wheel (notches, down and right positive) or touchpad (`smooth`, real pixels) |
| `text` | `text` | finished text from the input method |
| `compose` | `text`, `cursor` | unfinished text |
| `key` | `down`, `code`, `meta`, `repeat` | keys that are not text, in Android's codes |
| `back` | | the back button or gesture |
| `network` | `connected`, `validated`, `metered`, `vpn`, `wifi` | how the connection is now; only to an app with a network, which has the same at its start in `KD_NETWORK` |
| `ping` | `n` | answer with `pong` once the main thread is through the input before; sent after input only |
| `close` | | the window is closed: pause and stop every screen; the app runs on until `save` |
| `save` | `n` | pause and stop every screen, write what Android's saved state holds to the disk, let memory go, then say `saved` with the same `n`; the app is frozen or ended after it |
| `show` | | its window is seen again after `close` or `save`: start and resume the screens |

The answer to `hello` has `fresh`: true after the person stopped the app, which then throws its saved state away. It has
`boot` where the app was started at login (its manifest receivers then hear `BOOT_COMPLETED`, from our side only), and
`background` where it has no window: no screen is resumed until `show`. It has
`exact` where the app may have alarms at their very time.

**A frozen app reads nothing.** `configure`, `network`, `released` and `frame` wait until it runs again; anything else thaws it first.

**Rules that keep it correct**
- `fourcc` is the DRM number of `AR24`, `XR24`, `AB24` or `XB24`. Every file of a line arrives with it, and each line says by its fields how many are its own; a file left over closes the connection.
- The app never draws into a buffer between `present` and `released`.
- No `frame` means no drawing: a hidden or covered window costs nothing.
- Sizes are real screen pixels, and `density` is the screen's real density. Otherwise text is blurred (T16).
- The desktop side checks every number (sizes 1 to 8192, strides, offsets inside the buffer) before using it.

## A second process (M3.7)

| Request | Fields | Answer |
|---|---|---|
| `child` | | one socket to a new drawing process for the web view (`file: true`), or `ok: false` and `why` |

The request says nothing about the process: its box, command and limits are the helper's (`docs/security.md`). The app
and the new process then speak over that socket, without the helper, with the frames of `link/Relay.java`.

## Files (M4)

A picked file or folder is known to the app only as a random `key`; `rel` is a path inside a picked folder.

| Request | Fields | Answer |
|---|---|---|
| `pick` | `kind` open, save or folder; `many`; `mimes`; `name` | `files:[{key,rel,name,size,time,dir,mime,write}]` |
| `open` | `key`, `rel`, `mode` r, w, wt, wa, rw or rwt | one open file |
| `about` | `key`, `rel` | `file:{...}` |
| `list` | `key`, `rel` | `files:[...]` |
| `make` | `key`, `rel`, `name`, `dir` | `file:{...}`; "name (2)" if taken |
| `rename`, `delete` | `key`, `rel`, `name` | |
| `keep` | `key`, `off` | remember it after a restart |
| `kept` | | `keys:[...]` |
| `thumbnail` | `key`, `rel` | one open file: a picture |
| `permit` | `what`: one or more of `pictures`, `videos`, `music`, `camera`, `microphone`, `notifications` | `allowed`: what the person allows (a folder by Android's name, such as `Movies`); `again`: what was refused once and may be asked anew. Answered when the person has, which may be long |
| `media` | `from` | `files:[{id,root,rel,at,name,size,time,mime,w,h,duration,title,artist,album,track,year}]`, `next` |

- The answer to `open` has `"file":true` and one file, on a mount of its own, so that it names no folder of the person's; read-only where the file was picked or kept for reading only (T121).
- A refused request has `why` in words and the error's number in `errno`; neither names a path.
- `rel` is empty for what was picked itself, which cannot be renamed or deleted; a picked file has no other `rel`.
- `list` takes `from` (a number, 0 if left out) and answers with `next` where not all files fit into one line: ask again with it as `from`.
- `pick` answers with `left`, the number of chosen files that did not fit into its line.
- A file's entry has `thumb` where the desktop's thumbnail cache holds a picture of it. `thumbnail` answers with a copy of that picture in memory; none is ever made.
- `open` does not make a file: `make` does. A `pick` of kind `save` gives a file that is there already, empty if it is new.
- `pick` shows one window at a time (`EBUSY` for a second). After a window that ended without a choice, further ones are answered `cancelled` without a window until the person presses something in the app's window. `ENOSYS`: no window could be shown.

- `media` is a page of the index of what the app may see: the person's folders switched on for it, and its own. `root` is such a folder by Android's name (`Pictures`, `Movies`, `Music`, `Documents`, `Download`) or an `own.` key, `rel` the file inside it, `at` where it is under Android's shared storage. Fields that a file does not tell are left out. The first answer waits up to half a second for the folders to be read. The event `media` (no fields) says that the index has changed.
- A `make` under an `own.` key answers with `at` too.

`own.Pictures`, `own.Videos`, `own.Music` and `own.Downloads` are keys every app has: a folder with the app's name in the person's own folders, as Android
lets an app save its own pictures without asking.

The desktop side opens everything with `openat2` and `RESOLVE_BENEATH | RESOLVE_NO_MAGICLINKS`, so the kernel refuses every way out of a picked folder.

## Links, sharing and opening (M4.5)

| Request | Fields | Files | What it does |
|---|---|---|---|
| `open-settings` | | | show this app's settings window (ui/app_settings.py); after a press alone |
| `open-uri` | `uri` | | open an address with the desktop's program: http, https, mailto, tel and geo only |
| `open-file` | `name`, `mime` | one | open a copy of the file with a program the person chooses |
| `share` | `text`, `subject`, `files:[{name,mime}]` | up to 16 | show the share window |

The answer is `ok`, or `why` not. Each is done only after a press by the person in the app's window in the last five seconds, and one press does one thing. Files go out as read-only copies with cleaned names, of listed kinds only (none that a desktop runs), 256 MiB a file and 512 MiB in all; a copy is removed after a day, when the next copy is made or a helper starts. They lie on the disk, not in memory. Of a `mailto:` address only the receivers, the subject and the text are kept.

Event to the app `open`: `uri`, or `files` (as `pick` answers them), with `send`, `text` and `subject` where it was shared. It comes once the app has shown something. The app may write a file only if the person opened it with the app and its manifest says it edits that type.

## Copy, paste, drag and drop (M4.6)

| `do` | Fields | Files to the desktop | Answer |
|---|---|---|---|
| `clip-set` | `words`, `sensitive`, `files:[{name,mime}]` | up to 16: with `words`, first a file of JSON `{text,html}`, then one per entry | `ok`; refused without the keyboard or a press in the last 5 s |
| `clip-peek` | | | `mimes`, `mine`, `sensitive`; nothing is read |
| `clip-get` | | | `mine`, or `files` (as `pick` answers them), `sensitive` and, with `file: true`, a file of JSON `{text,html}` |
| `clip-clear` | | | empties the clipboard only if what is there is still the app's |
| `drag-start` | as `clip-set`, and `outside` | as `clip-set`, none unless `outside` | `ok`; only while a button or finger is down |

`clip-peek` and `clip-get` are refused without the keyboard. Nothing says that the clipboard changed.

Event to the app `drag`: `step` (`enter`, `move`, `leave`, `drop`, `ended`), `x`, `y`, `mine` (the app's own drag), `mimes`; `drop` of somebody else's drag carries what `clip-get` answers, `ended` says `dropped`.

## Sound out (M5)

| Request | Fields | Answer |
|---|---|---|
| `sound` | | a socket on which the app opens streams and gets memory to write them into ([sound.md](sound.md)); no connection to PipeWire |

Asked for once, when the app first plays something. It needs no question.

## Questions, camera, microphone and screen (M6)

Questions are `permit` (above). Nothing an app sends is an answer: the desktop's side keeps and reads its own. At its start an app's side is told what it
holds (`KD_INSTALL`, `KD_ALLOWED`, `KD_AGAIN`, `KD_SHARED`); that is for `checkSelfPermission` alone, and every door looks for itself
(`permissions.allows`).

| Request | Fields | Answer |
|---|---|---|
| `camera` | | a socket on which the app hears of the cameras, opens them and gets memory to read their pictures from ([camera.md](camera.md)); no connection to PipeWire. At most four times in an app's life |
| `sound` | | also records: `ASK_RECORD` on the sound socket ([sound.md](sound.md)); no request of its own |
| `screen` | `what`: `start` | always asks, ours and then the desktop's ([screen.md](screen.md)). With a yes, a socket as `camera` gives, on which there is one stream; the socket shuts when the share is over, whoever ended it. One share at a time. Refused with no question: with its window closed and no right to go on in the background, and after three questions without a share |
| `screen` | `what`: `show` | `ok` if the app has a foreground service of the screen's kind: pictures may be asked for from then on |

Events to the app: `withdrawn` with `what` (a setting's name, such as `camera` or
`pictures`). After `withdrawn`, the desktop side gives the app two seconds and then ends its box, because the app may still hold an open camera or folder.

## Life of an app (M7)

`save`, `saved`, `show` and `close` are above. `service`, `empty`, `ready`, `battery`, `clicked`, `notify`, `unnotify`, `media`, `media_key`, `alarm`, `unschedule`, `job`, `job_done` and `job_stop` are built; the rest is still to be built.

| Direction | Message | Meaning |
|---|---|---|
| to the app | event `state`: `visible`, `background`, `trim` | Android's stop, start and memory calls |
| to the app | event `alarm`: `token` | a time the app asked for has come |
| to the app | event `clicked`: `key`, `which` (`default` or a button's number), `reply`, `blob` | the person pressed a notification |
| from the app | event `notify`: `key` (≤300), `title`, `text`, `channel`, `channel_name`, `quiet`, `service`, `group`, `summary`, `screen`, `blob`, `buttons` (≤3: `label`, `screen`, `reply`, `blob`), `progress` (0–100), `width` and `height` (≤256) with one memfd of RGBA pixels | show or replace a notification |
| from the app | event `unnotify`: `key` (empty: all) | remove it |
| from the app | event `media`: `on`; and `state` (`playing`, `paused`, `stopped`), `title`, `artist`, `album` (≤1024), `duration`, `position` (ms), `speed` (0–1600, percent), `can` (`play`, `pause`, `stop`, `next`, `previous`, `seek`), `art` (`same`) or `width` and `height` (≤256) with one memfd of RGBA pixels | the app's one media session, as an MPRIS player |
| to the app | event `media_key`: `key` (as in `can`), `position` (ms, for `seek`) | a media key or the desktop's player; only what `can` offers |
| from the app | event `alarm`: `token`, `wall`, `at` (ms on the person's clock, or from now), `window` (ms; 0 exact, -1 ours), `every`, `live` (on a listener: not kept) | one alarm; the same token replaces it. At most 100 an app |
| from the app | event `job`: `token`, `delay`, `deadline`, `every`, `flex`, `backoff` (ms), `network` (`any`, `unmetered`), `charging`, `idle`, `persisted`, `doubling` | one job, by the same rules |
| from the app | event `unschedule`: `token` (empty: all), `jobs` | cancel |
| from the app | event `job_done`: `token`, `again` | `jobFinished`, or `onStopJob`'s answer |
| to the app | events `alarm`, `job`, `job_stop`: `token` | ring it, start it, stop it. The app is started without a window if need be |
| from the app | event `service`: `on`, `microphone`, `screen` (whether one of the services is of that kind) | a foreground service runs, or none any more: a claim, good for a limited time ([life.md](life.md)) |
| from the app | event `ready` | started without a window, the app is there |
| from the app | event `empty` | the last screen has closed and the app stays for a service: its window goes |
| to the app | event `battery`: `level`, `charging` | what UPower says, where there is a battery |
| from the app | request `wake-at`: `token`, `time`, `exact` | wake me then, even if I am not running |
