// What the stand-in driver in an app and the broker on the desktop's side say to each other (M11.1, an
// experiment). One SOCK_SEQPACKET socket for each thread of an app; the app's first socket, given to it at
// its start, only brings new ones (NEW_THREAD) and tells the broker that the app is gone.
//
// A message is this head, the parcel's bytes (filled up to 8), the places of its objects (8 bytes each) and,
// towards the broker, a serial number for each object. Descriptors travel beside it, in the order in which
// the parcel names them. What is longer than INLINE lies in a memfd, which is then the first descriptor.
#pragma once

#include <stdint.h>

enum { INLINE = 8192, LONGEST = 1 << 20, MOST_OBJECTS = 256, MOST_FILES = 32 };

enum kind {
    // from the app
    NEW_THREAD = 1,  // one descriptor: the thread's socket
    READY,           // this thread waits for work
    CALL,            // handle, code
    ANSWER,          // to what this thread was given last
    LET_GO,          // handle, serial: the app has no use for it any more
    DONE,            // object: what was held for a delivery is free again; code 1 after a one-way call
    WATCH,           // handle, cookie: say when it dies
    // to the app
    WORK,       // object, cookie, code, uid, pid
    RESULT,     // the answer to this thread's call
    FAILED,     // no answer: code is DEAD or REFUSED
    FORGOTTEN,  // object, serial: nobody else holds it any more
    DIED,       // cookie
};
enum { DEAD = 1, REFUSED = 2 };
enum {
    IDLE = 1,  // from the app: this thread waits for work after this
    LAST = 1,  // to the app: no other thread of it waits
    LONG = 2,  // the parcel lies in the first descriptor
};
enum { NO_ANSWER = 1 };  // binder's own TF_ONE_WAY

// What handle 0 answers: the broker itself. The parcel begins with the part's number.
enum { OFFER = 0x4b444f, FIND = 0x4b4446 };

struct message {
    uint32_t kind, flags;
    uint32_t handle, code;
    uint64_t object, cookie;
    uint32_t call_flags, uid;
    int32_t pid;
    uint32_t serial;
    uint32_t size, objects;  // bytes of the parcel, and how many objects it names
};
_Static_assert(sizeof(struct message) == 56, "no holes");

// binder's flat_binder_object
struct object {
    uint32_t type, flags;
    uint64_t value;  // the object's address, or a handle or descriptor in the low 32 bits
    uint64_t cookie;
};
_Static_assert(sizeof(struct object) == 24, "as in a parcel");
enum {
    OWN = 0x73622a85, OWN_WEAK = 0x77622a85, HANDLE = 0x73682a85, HANDLE_WEAK = 0x77682a85,
    DESCRIPTOR = 0x66642a85,
};

static inline uint32_t filled_up(uint32_t size) { return (size + 7) & ~7u; }
