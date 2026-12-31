// Android's side of the bridge: starts it, gives each calling thread a partner, and makes the functions that
// Android calls (docs/bridge.md).
#include "bridge.h"

#include "bridge_parts.h"

enum { SYS_futex = 202, FUTEX_WAIT_PRIVATE = 128, FUTEX_WAKE_PRIVATE = 129 };
enum { AT_HWCAP2 = 26, HWCAP2_FSGSBASE = 1 << 1 };
enum { PROT_READ = 1, PROT_WRITE = 2, PROT_EXEC = 4 };
enum { MAP_PRIVATE = 2, MAP_ANONYMOUS = 0x20 };
#define PAGE 4096
#define STUBS 256  // in one page

struct kd_partner *kd_partners;
// Read by bridge_call.S. Written once, before the first stub is made.
__attribute__((visibility("hidden"))) int64_t kd_partner_offset;

static struct kd_shared shared;

// Guards everything below, and the requests in `shared`.
static pthread_mutex_t lock;
static enum { NOT_STARTED, RUNNING, BROKEN } bridge;
static struct kd_partner *free_partners;
static struct stubs *pages;
static pthread_key_t partner_key;

static void wait_while(int *futex, int value) {
    while (__atomic_load_n(futex, __ATOMIC_SEQ_CST) == value)
        syscall(SYS_futex, futex, FUTEX_WAIT_PRIVATE, value, NULL, NULL, 0);
}

// Partners.

static struct kd_partner *new_partner(void) {
    __atomic_store_n(&shared.request, KD_PARTNER_WANTED, __ATOMIC_SEQ_CST);
    syscall(SYS_futex, &shared.request, FUTEX_WAKE_PRIVATE, 1, NULL, NULL, 0);
    for (int now; (now = __atomic_load_n(&shared.request, __ATOMIC_SEQ_CST)) != KD_NOTHING_WANTED;)
        wait_while(&shared.request, now);
    struct kd_partner *partner = shared.partner;
    if (partner != NULL) {
        partner->next = kd_partners;
        __atomic_store_n(&kd_partners, partner, __ATOMIC_RELEASE);
    }
    return partner;
}

static void set_slot(struct kd_partner *partner) {
    __asm__ volatile("mov %0, %%fs:0x18" : : "r"(partner));  // SLOT in bridge_call.S
}

// Called by bridge_call.S at a thread's first call: gives it a partner.
__attribute__((visibility("hidden"), used)) void kd_bridge_borrow(void) {
    pthread_mutex_lock(&lock);
    struct kd_partner *partner = free_partners;
    if (partner != NULL)
        free_partners = partner->next_free;
    else
        partner = new_partner();
    pthread_mutex_unlock(&lock);
    if (partner == NULL) {
        // The caller waits for a driver's answer, and there is none that means this.
        dprintf(2, "kite-droid: no thread for a call to the desktop's libraries: %s\n", shared.why);
        abort();
    }
    partner->android_fs = __builtin_ia32_rdfsbase64();
    set_slot(partner);
    // Again after a give_back: another library's clean-up may draw once more. Bionic then comes round again.
    pthread_setspecific(partner_key, partner);
}

static void (*let_go)(void);  // the desktop's, as a stub

static void give_back(void *borrowed) {
    struct kd_partner *partner = borrowed;
    let_go();
    set_slot(NULL);
    partner->android_fs = 0;
    pthread_mutex_lock(&lock);
    partner->next_free = free_partners;
    free_partners = partner;
    pthread_mutex_unlock(&lock);
}

// Stubs. A page of code and the page of addresses it reads, one behind the other: the code is never written
// again once it can run.

struct stubs {
    struct {
        unsigned char load[7];  // mov distance(%rip), %r10: this stub's function
        unsigned char jump[6];  // jmp *distance(%rip): kd_bridge_call
        unsigned char rest[3];
    } code[STUBS];
    void *functions[STUBS];
    void *call;
    struct stubs *older;
    int count;
};
_Static_assert(offsetof(struct stubs, functions) == PAGE, "the addresses are on a page of their own");

static struct stubs *new_page(void) {
    struct stubs *page = mmap(NULL, sizeof *page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == (void *)-1) return NULL;
    for (int i = 0; i < STUBS; i++) {
        unsigned char *load = page->code[i].load, *jump = page->code[i].jump;
        // Counted from the end of the instruction.
        int function = (int)((char *)&page->functions[i] - (char *)(load + sizeof page->code[i].load));
        int call = (int)((char *)&page->call - (char *)(jump + sizeof page->code[i].jump));
        memcpy(load, "\x4c\x8b\x15", 3);
        memcpy(load + 3, &function, 4);
        memcpy(jump, "\xff\x25", 2);
        memcpy(jump + 2, &call, 4);
        memset(page->code[i].rest, 0xcc, sizeof page->code[i].rest);  // int3
    }
    page->call = kd_bridge_call;
    if (mprotect(page, PAGE, PROT_READ | PROT_EXEC) != 0) return NULL;
    return page;
}

// With the lock held.
static void *stub_for(void *function) {
    for (struct stubs *page = pages; page != NULL; page = page->older)
        for (int i = 0; i < page->count; i++)
            if (page->functions[i] == function) return page->code[i].load;
    if (pages == NULL || pages->count == STUBS) {
        struct stubs *page = new_page();
        if (page == NULL) return NULL;
        page->older = pages;
        pages = page;
    }
    int i = pages->count++;
    pages->functions[i] = function;
    return pages->code[i].load;
}

// Start.

// With the lock held.
static const char *start(void) {
    if (!(getauxval(AT_HWCAP2) & HWCAP2_FSGSBASE))
        return "this computer cannot run the desktop's graphics inside an app: that needs the processor "
               "feature FSGSBASE and Linux 5.9 or later";
    if (pthread_key_create(&partner_key, give_back) != 0) return "no thread key is left";
    const char *problem = kd_signals_start();
    if (problem == NULL) problem = kd_loader_start(&shared);
    if (problem != NULL) return problem;
    // If ld.so finds that the desktop's libraries do not fit each other, it says so and ends the process.
    wait_while(&shared.state, KD_STARTING);
    if (shared.state != KD_READY) return shared.why;
    kd_partner_offset = shared.partner_offset;
    let_go = stub_for(shared.let_go);
    return let_go ? NULL : "no memory for the bridge";
}

static char last_problem[256];  // for a message; written under the lock

static void say(const char *problem) {
    pthread_mutex_lock(&lock);
    snprintf(last_problem, sizeof last_problem, "%s", problem);
    pthread_mutex_unlock(&lock);
}

static int started(void) {
    static const char *problem;
    pthread_mutex_lock(&lock);
    if (bridge == NOT_STARTED) {
        problem = start();
        bridge = problem ? BROKEN : RUNNING;
    }
    int runs = bridge == RUNNING;
    pthread_mutex_unlock(&lock);
    if (!runs) say(problem);
    return runs;
}

KD_EXPORT void *kd_bridge_wrap(void *glibc_function) {
    if (glibc_function == NULL || !started()) return NULL;
    pthread_mutex_lock(&lock);
    void *stub = stub_for(glibc_function);
    pthread_mutex_unlock(&lock);
    if (stub == NULL) say("no memory for one more function of the desktop's");
    return stub;
}

KD_EXPORT void *kd_bridge_find(const char *library, const char *function) {
    if (!started()) return NULL;
    void *(*find)(const char *, const char *, char *, size_t) = kd_bridge_wrap(shared.find);
    if (find == NULL) return NULL;
    char why[sizeof last_problem] = "";
    void *found = find(library, function, why, sizeof why);
    if (found == NULL) say(why);
    return kd_bridge_wrap(found);
}

KD_EXPORT const char *kd_bridge_problem(void) {
    return last_problem;
}
