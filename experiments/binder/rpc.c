// AOSP's RPC binder between two of our processes (M11.1, an experiment): a server and a session of
// libbinder's own over a socket pair, and the way from them to Java's objects. Android has no Java
// API for it.
//
// libbinder is C++ without headers here. Its functions are called by their mangled names: `sp<T>` is one
// pointer, and what is not plain data is passed, and given back, by address.
#include <stdint.h>

#include "../../runtime/native/include/bionic.h"

typedef struct { void *pointer; } sp;
struct vector { const uint8_t *begin, *end, *capacity; };

#define RPC(name) __asm__("_ZN7android" name)
#define UNIQUE_FD "ENS_4base14unique_fd_implINS1_13DefaultCloserEEE"

void server_make(sp *made, void **transport) RPC(
    "9RpcServer4makeENSt3__110unique_ptrINS_22RpcTransportCtxFactoryENS1_14default_deleteIS3_EEEE");
void transport_make(void **made) RPC("25RpcTransportCtxFactoryRaw4makeEv");
void server_root(void *server, const sp *root) RPC("9RpcServer13setRootObjectERKNS_2spINS_7IBinderEEE");
void server_threads(void *server, size_t count) RPC("9RpcServer13setMaxThreadsEm");
void server_files(void *server, const struct vector *modes) RPC(
    "9RpcServer40setSupportedFileDescriptorTransportModesERKNSt3__16vectorINS_10RpcSession27"
    "FileDescriptorTransportModeENS1_9allocatorIS4_EEEE");
int server_socket(void *server, int *fd) RPC("9RpcServer36setupUnixDomainSocketBootstrapServer" UNIQUE_FD);
void server_start(void *server) RPC("9RpcServer5startEv");

void session_make(sp *made) RPC("10RpcSession4makeEv");
void session_files(void *session, uint8_t mode) RPC(
    "10RpcSession30setFileDescriptorTransportModeENS0_27FileDescriptorTransportModeE");
void session_incoming(void *session, size_t count) RPC("10RpcSession21setMaxIncomingThreadsEm");
int session_socket(void *session, int *fd) RPC(
    "10RpcSession36setupUnixDomainSocketBootstrapClient" UNIQUE_FD);
void session_root(sp *root, void *session) RPC("10RpcSession13getRootObjectEv");

void *to_java(void *env, const sp *binder) RPC("20javaObjectForIBinderEP7_JNIEnvRKNS_2spINS_7IBinderEEE");
void from_java(sp *binder, void *env, void *object) RPC("20ibinderForJavaObjectEP7_JNIEnvP8_jobject");

enum { UNIX = 1, UNIQUE_FD_OWNS = 3 };

uint64_t android_fdsan_create_owner_tag(int kind, uint64_t owner);
void android_fdsan_exchange_owner_tag(int fd, uint64_t before, uint64_t after);

// Bionic ends a process in which a `unique_fd` closes what it was not written down as the owner of.
static int *owned(int *fd) {
    android_fdsan_exchange_owner_tag(*fd, 0, android_fdsan_create_owner_tag(UNIQUE_FD_OWNS, (uint64_t)fd));
    return fd;
}

KD_EXPORT int Java_org_kitedroid_experiment_Rpc_serve(void *env, void *type, int fd, void *root,
                                                      int threads) {
    (void)type;
    static const uint8_t modes[] = {UNIX};
    struct vector files = {modes, modes + 1, modes + 1};
    void *transport;
    sp server, binder;  // never let go of: they live as long as the process
    transport_make(&transport);
    server_make(&server, &transport);
    from_java(&binder, env, root);
    server_root(server.pointer, &binder);
    server_threads(server.pointer, (size_t)threads);
    server_files(server.pointer, &files);
    int status = server_socket(server.pointer, owned(&fd));
    if (!status) {
        server_start(server.pointer);
    }
    return status;
}

KD_EXPORT void *Java_org_kitedroid_experiment_Rpc_connect(void *env, void *type, int fd, int incoming) {
    (void)type;
    sp session, root;
    session_make(&session);
    session_files(session.pointer, UNIX);
    session_incoming(session.pointer, (size_t)incoming);
    if (session_socket(session.pointer, owned(&fd))) {
        return NULL;
    }
    session_root(&root, session.pointer);
    return root.pointer ? to_java(env, &root) : NULL;
}
