# Calls between two Android processes without the binder driver (M11.1)

An experiment, in `experiments/binder/`. Nothing of it is in the product: there every call to another process is answered
with "dead". **Whether to go on is the owner's decision.**

## Answer

**It works, through a small broker on the desktop's side.** Android's own classes need no change: calls, replies, calls back,
files, pipes, rows of a provider, `Messenger`, and news of a death all pass between two processes. It makes about 55,000 small
calls a second (the goal was 10,000) and costs nothing while nobody calls.

**Recommendation: go on with the broker, for M11.2 alone, and only under the conditions below.** Not with AOSP's RPC binder:
it is faster, but takes away who is calling, which Android's own code asks for on every call to a provider.

Stopping here is reasonable too. Content sharing (M4.5) already covers opening and sharing files. What is lost without
binder: apps that bind to another app's service, providers of other apps, microG (M11.3), and an app's own part in a process
of its own, which today runs in the app's one.

## The two ways

| | Our driver and a broker | AOSP's RPC binder |
|---|---|---|
| Where a parcel goes | app, broker, app | straight from app to app |
| Ordinary `Parcel.obtain()` | works | refused (`IllegalArgumentException`) |
| The same parcel sent twice | works | **ends the process** |
| `Binder.getCallingUid()` | the broker's word | **ends the process that is called** |
| Object of a third process handed on | works | refused (`UnsupportedOperationException`) |
| 1,000,000 bytes | works | `TransactionTooLargeException` (300,000 pass) |
| Files, pipes, rows of a provider | work | work, if both sides switch files on |
| Call back on the waiting thread, `linkToDeath` | work | work |
| Who may call whom | the broker's rules, for each part | nobody asks: each pair needs a connection, and code of ours to make it |
| Files checked on the way | yes | no |
| Who reads a hostile app's bytes | the broker, then Android's `Parcel` | libbinder inside the app that is called |
| Java interface | the usual one | none; reached by the C++ names of one Android build |
| Code of the experiment | 840 lines broker, 564 driver | 81 lines C, 147 Java, with the gaps above |

The RPC binder is **less code but more work**: its gaps lie in Android's classes and would need replacing one at a time, in the
app's own process, where nothing we do is protection. The broker is more code of ours, once, in one place. It is also the
**safer** way: what it decides, an app cannot reach.

By source, not run: `ContentProvider`'s transport asks for the calling uid on every call, so any provider would end at its
first call over RPC binder.

## Numbers

Measured on 2027-01-02, i5-1145G7, on mains, in the container, one caller and one owner. One run of each way in its final form;
two earlier broker runs gave 52,500 to 54,200 for the smallest call. One other container was up, idle as far as the load told.

| There and back | Broker: calls a second | half within | 99 % within | RPC binder: calls a second | half within | 99 % within |
|---|---|---|---|---|---|---|
| 16 bytes | 56,800 | 16 µs | 24 µs | 77,600 | 11 µs | 17 µs |
| 4,096 bytes | 44,000 | 21 µs | 35 µs | 61,300 | 15 µs | 25 µs |
| 65,536 bytes | 4,350 | 219 µs | 388 µs | 7,530 | 125 µs | 245 µs |
| 300,000 bytes | 960 | 1.0 ms | 2.0 ms | 1,960 | 0.5 ms | 0.8 ms |
| 1,000,000 bytes (an earlier run) | 270 | 3.5 ms | 6.5 ms | not possible | | |

20,000 one-way calls were all taken: 62,500 a second with the broker, 363,000 with RPC binder. For RPC that is how fast they
were sent, not how fast they were dealt with.

| Nobody calls, 10 s | Broker | Owner | Caller |
|---|---|---|---|
| Processor time | 0.00 s | 0.00 s | 0.00 s |
| Woken | 0 times | 0 times | 0 times |
| Memory of its own | 0.7 MB after the calls, 0.14 MB at its start | 27 MB | 41 MB |

The two apps are bare Android processes; the owner had 19.6 MB before the first call. Most of the growth is the measuring
itself (the RPC way: 28 and 35 MB). The broker sleeps in `epoll_wait`, without a timer.

There is no comparison with a real binder driver: this laptop has none.

## How the broker works

- An app gets one socket **before it starts**. That socket is its identity. Each thread that calls gets a line of its own
  through it.
- The stand-in driver (`driver.c`) takes Android's `BINDER_WRITE_READ` as the kernel would, and passes the parcel on.
- The broker (`broker.c`) turns object numbers into those the receiver knows. Each app has its own table of handles.
- A call back goes to the thread that waits, as Android expects; otherwise its locks would stay closed for ever.

## Security

**Who may call whom.** An app finds a part only where a rule names caller, owner and part. Without a rule the answer is the
same as for a part that does not exist. After that an object can be handed on, as on Android: who holds it may call it, and
whoever offers a part must still check its caller.

**How the caller is known.** By the socket, never by the parcel: the broker writes uid and pid itself.

**What a hostile app can try**, and what stops it. Each line has a test that succeeds with the protection left out (`KD_OPEN`):

| Attempt | Answer |
|---|---|
| Say that it is someone else | its claim is never read |
| Find a part that is not for it | "not there" |
| Guess a handle, in a call or inside a parcel | refused: only handles given to this app count |
| Pass a folder, socket, device or `O_PATH` descriptor | refused; only files and pipes pass |
| Get write access from a file given for reading (T121) | the receiver gets a sealed copy, 8 MB at most |
| Use up the broker's open files | 256 files waiting for an app, then refused |
| False sizes, places outside the parcel | that thread's line is closed, or the call refused |
| Answer a call that it was not given | dropped |
| Let go of an object more often than it was lent | not counted |

Further tested, without such a counterpart: calls that nobody takes stop at 2 MB waiting for an app; no address of another app is told; changing a long parcel after sending has no
effect; an app that dies is reported to who waits and who watches; the broker itself ends cleanly under AddressSanitizer.

**What stays risky**
- The broker is C that reads what hostile apps send. **A memory fault in it would reach every app connected.** The tests
  above show that one missing check is enough to end it. 45 tests are not a proof; it was never fuzzed.
- The app called still unpacks a stranger's parcel in Android's own code, as on a phone. Here two apps are also two boxes of
  the same Linux user, so an app that is taken over this way gains that app's data and its permissions.
- One thread serves all: copying a file from a slow disk holds up everybody's calls. 8 MB is the most at a time.
- Out of memory is not handled everywhere in `broker.c`; it would end the broker.

## Conditions for going on

1. The broker runs in a box of its own, with no files, no network and nothing but its sockets, and only while two apps are
   connected. Its end must look like the other app's death.
2. It is fuzzed, with AddressSanitizer, before it meets a real app.
3. The rules come from the desktop's side, from the manifests as read at installation (`exported`, permissions, `<queries>`,
   the signer), never from a running app. An app without a reason to reach others gets no socket at all.
4. Files to read go through a mount made for it, as the door does (M4), in place of the 8 MB copy.
5. A frozen app (M7.2) is woken by a call and counted by the rules of [life.md](life.md): otherwise one app keeps another awake.

## Not proved, not seen

- **Android's permission rules.** The broker obeys a list that the test gives it. Working that list out is M11.2.
- Two real apps, or two boxes: both processes ran in one container without `bwrap`.
- A real `ContentProvider` or `bindService` between apps. Their pieces were tried: rows in shared memory, `Messenger`, files.
- Two processes of one app. The same path, but the same-app rule was not tried with Android.
- Graphics buffers in a parcel, shared memory of Android's own kind under a real app, ARM code, freezing, hours of use.
- More than two Android processes at once (the tests without Android use three apps), and the limits of 16,384 objects and
  64 threads under attack. 10,000 objects held at once were tried.

## Running it

```bash
experiments/binder/try.py broker        # hostile apps against the broker, 10 s
experiments/binder/try.py android       # two Android processes, 26 checks
experiments/binder/try.py rpc           # the same over AOSP's RPC binder; five lines say NO, as told above
experiments/binder/try.py numbers       # and rpc-numbers: what the tables say
```
