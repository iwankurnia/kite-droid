# Calls between two Android processes without the binder driver (M11.1)

An experiment, in `experiments/binder/`. Nothing of it is in the product: there every call to another process is answered
with "dead".

## The three results

The owner's condition for going on was that all three hold. Measured on 2027-01-02, with nothing else heavy running.

| | Asked for | Found |
|---|---|---|
| **Safe** | only what an app exports on purpose, by Android's permissions and the box's identity, never by what the parcel says; unclear means refused | **Holds in the experiment**: 83 tests pass, and each refusal is also shown to open when its check is taken out. **Three things it does not show yet**, which M11.2 must: rules from real manifests (these were made up), two real boxes (both apps ran in one container), and fuzzing of the broker, which has had none |
| **Fast** | about 10,000 calls a second | **Holds**: 54,200 small calls a second, 35,900 of 4 KB. Large parcels are slower: 4,200 of 64 KB, 990 of 300 KB |
| **Light** | nothing noticeable for an app that does not use it | **Holds**: no processor time in 10 s and 2 to 3 wake-ups, the same as without. Memory 40.5 MB against 40.1 MB, so 0.45 MB (1 %) more, and 0.13 MB for the broker |

The 0.45 MB comes with our driver, connected or not. An app without a reason to call others keeps today's driver (condition
3), and then pays nothing.

## Answer

**It works, through a small broker on the desktop's side.** Android's own classes need no change: calls, replies, calls back,
files, pipes, rows of a provider, `Messenger`, and news of a death all pass between two processes. It makes about 54,000 small
calls a second (the goal was 10,000) and takes no processor time while nobody calls.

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
| Code of the experiment | 857 lines broker, 564 driver | 81 lines C, 147 Java, with the gaps above |

The RPC binder is **less code but more work**: its gaps lie in Android's classes and would need replacing one at a time, in the
app's own process, where nothing we do is protection. The broker is more code of ours, once, in one place. It is also the
**safer** way: what it decides, an app cannot reach.

By source, not run: `ContentProvider`'s transport asks for the calling uid on every call, so any provider would end at its
first call over RPC binder.

## Numbers

Measured on 2027-01-02, i5-1145G7, on mains, in the container, one caller and one owner, with no other heavy work of ours at
the same time. One run of each way.

| There and back | Broker: calls a second | half within | 99 % within | RPC binder: calls a second | half within | 99 % within |
|---|---|---|---|---|---|---|
| 16 bytes | 54,200 | 17 µs | 30 µs | 77,100 | 12 µs | 26 µs |
| 4,096 bytes | 35,900 | 22 µs | 75 µs | 58,700 | 15 µs | 32 µs |
| 65,536 bytes | 4,200 | 224 µs | 411 µs | 7,440 | 126 µs | 231 µs |
| 300,000 bytes | 990 | 1.0 ms | 1.6 ms | 1,930 | 0.5 ms | 0.8 ms |
| 1,000,000 bytes (an earlier run) | 270 | 3.5 ms | 6.5 ms | not possible | | |

Earlier runs of the broker gave 52,500 to 56,800 for the smallest call and up to 44,000 for 4,096 bytes.

20,000 one-way calls were all taken: 25,200 a second with the broker (62,500 in an earlier run; why they differ was not looked
into), 427,000 with RPC binder. For RPC that is how fast they were sent, not how fast they were dealt with.

| Nobody calls, 10 s | Broker | Owner | Caller |
|---|---|---|---|
| Processor time | 0.00 s | 0.00 s | 0.00 s |
| Woken | 0 times | 0 times | 0 times |
| Memory of its own | 0.8 MB after the calls, 0.15 MB at its start | 28 MB | 39 MB |

The two apps are bare Android processes; the owner had 19.6 MB before the first call. Most of the growth is the measuring
itself (the RPC way: 31 and 40 MB). The broker sleeps in `epoll_wait`, without a timer.

**One real app at rest** (`hello.apk`, 3 s after its first screen, for 10 s, three rounds; memory of its own with swap):

| | Processor time | Woken | Memory | Start took |
|---|---|---|---|---|
| The product's driver | 0.00 to 0.01 s | 2 to 3 times | 40,040 to 40,092 KB | 0.24 to 0.37 s |
| Ours, no broker | 0.00 s | 3 times | 40,452 to 40,564 KB | 0.26 to 0.32 s |
| Ours, connected and not used | 0.00 s | 2 to 3 times | 40,484 to 40,536 KB, broker 128 to 136 KB | 0.25 to 0.27 s |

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

**Where the rules come from.** `policy.py` works them out from what the packages declare: `exported` said plainly, the part's
permissions and their protection level, the signer, the person's yes, and visibility (`<queries>`), which counts for every
caller. What is missing, unknown or claimed by two packages is refused. Each check has a test that opens without it, and one
test has the broker obey the worked-out rules. A provider's separate read and write permissions, and addresses granted one at a
time, are left to M11.2.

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

The same goes for calls that nobody takes (2 MB waiting for an app), threads and offered parts per app, and a long parcel changed
after sending (it is read once). Further tested, without such a counterpart: no address of another app is told; an app that
dies is reported to who waits and who watches; the broker itself ends cleanly under AddressSanitizer.

**What stays risky**
- The broker is C that reads what hostile apps send. **A memory fault in it would reach every app connected.** The tests
  above show that one missing check is enough to end it. 83 tests are not a proof; it was never fuzzed.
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

- **Real manifests.** The permission rules were tried on made-up facts. Reading them from installed packages is M11.2.
- Two real apps, or two boxes: both processes ran in one container without `bwrap`.
- A real `ContentProvider` or `bindService` between apps. Their pieces were tried: rows in shared memory, `Messenger`, files.
- Two processes of one app. The same path, but the same-app rule was not tried with Android.
- Graphics buffers in a parcel, shared memory of Android's own kind under a real app, ARM code, freezing, hours of use.
- More than two Android processes at once (the tests without Android use three apps).

## Running it

```bash
experiments/binder/try.py broker        # hostile apps against the broker, and the permission rules, 13 s
experiments/binder/try.py android       # two Android processes, 26 checks
experiments/binder/try.py rpc           # the same over AOSP's RPC binder; five lines say NO, as told above
experiments/binder/try.py numbers       # and rpc-numbers: what the tables say
experiments/binder/try.py light         # a real app at rest, with and without, 3 min
```
