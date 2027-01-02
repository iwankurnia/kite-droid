# M11: Between apps

Apps that call each other, microG, push messages, a store. **Not proven.** The first step decides how much of the rest is possible.

## M11.1 Experiment: calls between two processes without the binder driver
Status: done (`docs/binder.md`; the owner said on 2027-01-02: go on if it is safe, fast and light, and it is)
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

**Goal** Apps that need Google's libraries for maps, location or push find microG, which comes with kite-droid (D17).

**Read** microG's documentation and its current release page; DECISIONS D12 and D17

**Files** `host/kitedroid/microg.py`, `runtime/java/org/kitedroid/services/PackageHandler.java`, `platform/pins.toml`, `packaging/NOTICE`, `tools/licences.py`, `docs/microg.md`

**Do**
1. Licences first: may each part be passed on? What may not is left out and named. The rest goes into `NOTICE` and `tools/licences.py`.
2. The whole stack of microG's own release (Services, Companion, and the Services Framework proxy if still needed): unmodified, signature checked, pinned by version and SHA-256, fetched when a package is built, never in the repository.
3. Ready after installing, free until needed: started only when an app asks for Google's services, ended by the life rules, no connection to Google before the first such app.
4. Google's signature is shown for microG's pinned packages alone, decided on the desktop's side by their signing key. Explain this "signature spoofing" in `docs/microg.md` in plain words.
5. **Integrity checks are not answered as passed.** An app that insists on them does not work, and the person is told why. Certification is never faked.
6. `kite-droid settings` switches it off or removes it; apps then see a phone without Google's services.
7. No account is needed for maps and push registration; signing in is the person's own decision, and no test does it.

**Done when** an open-source test app gets a push token and a message, and a clean "not available" with microG off; another app that claims Google's signature is refused; memory, wake-ups and traffic with no such app running are the same as without microG. (The owner tests with accounts, if at all.)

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
