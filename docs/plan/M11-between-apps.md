# M11: Between apps

Apps that call each other, microG, push messages, a store. **Not proven.** The first step decides how much of the rest is possible.

## M11.1 Experiment: calls between two processes without the binder driver
Status: done (`docs/binder.md`; whether M11.2 begins is the owner's decision)
Needs: M7.3
Model: Opus
Proof: binder_shim.c, Services.java (`Local`)

**Goal** Two boxes, or two processes of one box, call each other's binder objects, with files and callbacks. Know the cost and the limits.

**Read** Android's `Parcel.cpp` and `IPCThreadState.cpp`; the RPC binder over unix sockets that AOSP has (`RpcServer`, `RpcSession` in `frameworks/native/libs/binder`)

**Files** `experiments/binder/`, `docs/binder.md`

**Do**
1. First look at AOSP's own RPC binder: it does calls over sockets already. What is missing for Java's `Binder` and for files inside a parcel?
2. The other way: our stand-in driver passes on parcels to a small broker on the desktop side, which translates object numbers. Write down which is less work and safer.
3. Test: a call, a reply, a callback, a file, a dead process (`linkToDeath`), 10,000 calls a second.
4. The broker decides who may call whom: only exported parts, with Android's permission rules, by the box's identity and never by what the parcel claims.

**Done when** `docs/binder.md` has the numbers and a recommendation: go on, or stop here with content sharing (M4.5) as the only bridge. The owner decides.

## M11.2 Bound services and providers between apps
Status: open
Needs: M11.1
Model: Opus
Proof: -

**Goal** An app uses another's exported service or content provider; the other is started if needed.

**Files** `host/kitedroid/broker.py` or `bridge/broker.c`, `runtime/java/org/kitedroid/services/Remote.java`, `tests/desk/test_between_apps.py`

**Do** Package visibility as since Android 11 (`<queries>`); starting without a window; ending again when nobody is bound; signature permissions between apps of the same signer.

**Done when** two test apps of different signers: exported service works, a private one is refused, a provider is read with a granted address only.

## M11.3 microG
Status: open
Needs: M11.2
Model: Opus
Proof: -

**Goal** Apps that need Google's libraries for maps, location or push can use microG, if the person installs it.

**Read** microG's documentation; DECISIONS D10 and D12

**Files** `host/kitedroid/microg.py`, `runtime/java/org/kitedroid/services/PackageHandler.java`, `docs/microg.md`

**Do**
1. Off at first. A switch per app: "Use microG instead of Google Play services".
2. Only for those apps, the package manager shows microG under Google's package name with the signature it needs. This is the known "signature spoofing" of microG; explain it in `docs/microg.md` in plain words.
3. **Integrity checks are not answered as passed.** An app that insists on them does not work, and the person is told why.
4. No account is needed for maps and push registration; signing in is the person's own decision.

**Done when** an open-source test app gets a push token and a message with microG on, and a clean "not available" with it off. (The owner tests with accounts, if at all.)

## M11.4 Push without Google
Status: open
Needs: M7.5
Model: Sonnet, then review
Proof: -

**Goal** Apps with UnifiedPush get messages while they are closed, with one connection for all.

**Files** `host/kitedroid/push.py`, `runtime/java/org/kitedroid/services/PushDistributor.java`, `tests/desk/test_push.py`

**Do** The desktop side is the UnifiedPush distributor (a ntfy server the person chooses; none is set at first). One connection for all apps, with the longest quiet time the server allows; none at all when no app has registered. If the desktop has its own distributor (KUnifiedPush), use that.

**Done when** a message from a local ntfy server starts an ended test app and shows a notification; the cost of the open connection over an hour is measured.

## M11.5 A store
Status: open
Needs: M3.3, M4.5
Model: Sonnet
Proof: -

**Goal** Apps are found, installed and updated without looking for files.

**Files** `runtime/java/org/kitedroid/services/InstallerHandler.java`, `host/kitedroid/install.py`, `host/kitedroid/updates.py`, `tests/desk/test_store.py`

**Do**
1. F-Droid (the app) runs as an ordinary app. Its `PackageInstaller` calls lead to our install window (M3.3), so the person confirms each one.
2. It is told what is installed: only apps that came through it, by its own right as an installer.
3. Updates of its own apps with the same signer may go through without a question, if the person switched that on.

**Done when** F-Droid from a local test repository installs, updates and removes an app; a changed signer is refused.
