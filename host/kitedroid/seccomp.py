"""The box's filter for system calls: which exist for an app (docs/security.md).

A filter is a small program that the kernel runs for every call. It is given as bytes, which `bwrap` takes on
a file descriptor. x86-64 only.
"""

import errno
import struct
from dataclasses import dataclass, field

# Numbers from asm/unistd_64.h; tests/unit/test_box.py compares them.
#
# What Android 17 allows its apps (bionic/libc/SYSCALLS.TXT and SECCOMP_ALLOWLIST_COMMON.TXT, ..._APP.TXT
# without the block lists), but for REFUSED below.
ANDROID = {
    "read": 0, "write": 1, "open": 2, "close": 3, "stat": 4, "fstat": 5, "lseek": 8, "mmap": 9,
    "mprotect": 10, "munmap": 11, "brk": 12, "rt_sigaction": 13, "rt_sigprocmask": 14, "rt_sigreturn": 15,
    "ioctl": 16, "pread64": 17, "pwrite64": 18, "readv": 19, "writev": 20, "sched_yield": 24, "mremap": 25,
    "msync": 26, "mincore": 27, "madvise": 28, "dup": 32, "nanosleep": 35, "getitimer": 36, "setitimer": 38,
    "getpid": 39, "sendfile": 40, "socket": 41, "connect": 42, "sendto": 44, "recvfrom": 45, "sendmsg": 46,
    "recvmsg": 47, "shutdown": 48, "bind": 49, "listen": 50, "getsockname": 51, "getpeername": 52,
    "socketpair": 53, "setsockopt": 54, "getsockopt": 55, "clone": 56, "vfork": 58, "execve": 59,
    "exit": 60, "wait4": 61, "kill": 62, "uname": 63, "fcntl": 72, "flock": 73, "fsync": 74,
    "fdatasync": 75, "truncate": 76, "ftruncate": 77, "getcwd": 79, "chdir": 80, "fchdir": 81,
    "readlink": 89, "fchmod": 91, "fchown": 93, "umask": 95, "gettimeofday": 96, "getrlimit": 97,
    "getrusage": 98, "sysinfo": 99, "times": 100, "getuid": 102, "getgid": 104, "geteuid": 107,
    "getegid": 108, "setpgid": 109, "getppid": 110, "setsid": 112, "getgroups": 115, "getresuid": 118,
    "getresgid": 120, "getpgid": 121, "getsid": 124, "capget": 125, "rt_sigpending": 127,
    "rt_sigtimedwait": 128, "rt_sigqueueinfo": 129, "rt_sigsuspend": 130, "sigaltstack": 131,
    "personality": 135, "statfs": 137, "fstatfs": 138, "getpriority": 140, "setpriority": 141,
    "sched_setparam": 142, "sched_getparam": 143, "sched_setscheduler": 144, "sched_getscheduler": 145,
    "sched_get_priority_max": 146, "sched_get_priority_min": 147, "sched_rr_get_interval": 148,
    "mlock": 149, "munlock": 150, "mlockall": 151, "munlockall": 152, "prctl": 157, "arch_prctl": 158,
    "setrlimit": 160, "sync": 162, "gettid": 186, "readahead": 187, "setxattr": 188, "lsetxattr": 189,
    "fsetxattr": 190, "getxattr": 191, "lgetxattr": 192, "fgetxattr": 193, "listxattr": 194,
    "llistxattr": 195, "flistxattr": 196, "removexattr": 197, "lremovexattr": 198, "fremovexattr": 199,
    "tkill": 200, "futex": 202, "sched_setaffinity": 203, "sched_getaffinity": 204, "io_setup": 206,
    "io_destroy": 207, "io_getevents": 208, "io_submit": 209, "io_cancel": 210, "getdents64": 217,
    "set_tid_address": 218, "restart_syscall": 219, "fadvise64": 221, "timer_create": 222,
    "timer_settime": 223, "timer_gettime": 224, "timer_getoverrun": 225, "timer_delete": 226,
    "clock_gettime": 228, "clock_getres": 229, "clock_nanosleep": 230, "exit_group": 231, "epoll_ctl": 233,
    "tgkill": 234, "waitid": 247, "ioprio_set": 251, "ioprio_get": 252, "inotify_add_watch": 254,
    "inotify_rm_watch": 255, "openat": 257, "mkdirat": 258, "mknodat": 259, "fchownat": 260,
    "newfstatat": 262, "unlinkat": 263, "renameat": 264, "linkat": 265, "symlinkat": 266, "readlinkat": 267,
    "fchmodat": 268, "faccessat": 269, "pselect6": 270, "ppoll": 271, "splice": 275, "tee": 276,
    "sync_file_range": 277, "vmsplice": 278, "utimensat": 280, "epoll_pwait": 281, "timerfd_create": 283,
    "fallocate": 285, "timerfd_settime": 286, "timerfd_gettime": 287, "accept4": 288, "signalfd4": 289,
    "eventfd2": 290, "epoll_create1": 291, "dup3": 292, "pipe2": 293, "inotify_init1": 294, "preadv": 295,
    "pwritev": 296, "rt_tgsigqueueinfo": 297, "recvmmsg": 299, "prlimit64": 302, "syncfs": 306,
    "sendmmsg": 307, "getcpu": 309, "process_vm_readv": 310, "process_vm_writev": 311, "sched_setattr": 314,
    "sched_getattr": 315, "renameat2": 316, "seccomp": 317, "getrandom": 318, "memfd_create": 319,
    "execveat": 322, "membarrier": 324, "mlock2": 325, "copy_file_range": 326, "preadv2": 327,
    "pwritev2": 328, "statx": 332, "pidfd_send_signal": 424, "pidfd_open": 434, "close_range": 436,
    "openat2": 437, "faccessat2": 439, "process_madvise": 440, "epoll_pwait2": 441,
    "landlock_create_ruleset": 444, "landlock_add_rule": 445, "landlock_restrict_self": 446,
    "fchmodat2": 452, "mseal": 462, "setxattrat": 463, "getxattrat": 464, "listxattrat": 465,
    "removexattrat": 466,
}  # fmt: skip
# The older spelling of calls above, as glibc and Mesa use them. None can do more than its newer form.
OLDER = {
    "lstat": 6, "poll": 7, "access": 21, "pipe": 22, "select": 23, "dup2": 33, "pause": 34, "alarm": 37,
    "accept": 43, "fork": 57, "getdents": 78, "rename": 82, "mkdir": 83, "rmdir": 84, "creat": 85,
    "link": 86, "unlink": 87, "symlink": 88, "chmod": 90, "chown": 92, "lchown": 94, "getpgrp": 111,
    "utime": 132, "mknod": 133, "time": 201, "epoll_create": 213, "epoll_wait": 232, "utimes": 235,
    "inotify_init": 253, "futimesat": 261, "set_robust_list": 273, "get_robust_list": 274, "signalfd": 282,
    "eventfd": 284, "rseq": 334,
}  # fmt: skip
# Calls that exist and that no app gets. Every number on no list does not exist for it.
REFUSED = {
    "ptrace": 101, "syslog": 103, "setuid": 105, "setgid": 106, "setreuid": 113, "setregid": 114,
    "setgroups": 116, "setresuid": 117, "setresgid": 119, "setfsuid": 122, "setfsgid": 123, "capset": 126,
    "vhangup": 153, "modify_ldt": 154, "pivot_root": 155, "adjtimex": 159, "chroot": 161, "acct": 163,
    "settimeofday": 164, "mount": 165, "umount2": 166, "swapon": 167, "swapoff": 168, "reboot": 169,
    "sethostname": 170, "setdomainname": 171, "iopl": 172, "ioperm": 173, "init_module": 175,
    "delete_module": 176, "quotactl": 179, "clock_settime": 227, "kexec_load": 246, "add_key": 248,
    "request_key": 249, "keyctl": 250, "unshare": 272, "perf_event_open": 298, "fanotify_init": 300,
    "fanotify_mark": 301, "name_to_handle_at": 303, "open_by_handle_at": 304, "clock_adjtime": 305,
    "setns": 308, "finit_module": 313, "kexec_file_load": 320, "bpf": 321, "userfaultfd": 323,
    "open_tree": 428, "move_mount": 429, "fsopen": 430, "fsconfig": 431, "fsmount": 432, "fspick": 433,
    "pidfd_getfd": 438, "mount_setattr": 442, "quotactl_fd": 443,
}  # fmt: skip
ALLOWED = ANDROID | OLDER

# linux/audit.h: x86-64's own table of calls. The other way in, `int 0x80`, says another one.
ARCHITECTURE = 0xC000003E
# The third way in, x32: the same table with this bit set in the number.
X32 = 0x40000000

# linux/sched.h: a new space for names, control groups, host name, IPC, users, processes, network.
NEW_SPACES = 0x7E020000
UNIX, IPV4, IPV6, NETLINK, NETLINK_ROUTE = 1, 2, 10, 16, 0
# asm-generic/ioctls.h: TIOCSTI types into a terminal, TIOCLINUX pastes into a console, TIOCSETD changes
# what lies between a terminal and its programs.
TERMINAL_REQUESTS = (0x5412, 0x541C, 0x5423)
# What a program asks with to learn its personality without changing it.
ONLY_ASKING = 0xFFFFFFFF
# sys/stat.h: S_ISUID and S_ISGID.
SET_ID = 0o6000

# linux/bpf_common.h
LOAD, EQUAL, AT_LEAST, ABOVE, ANY_BIT, RETURN = 0x20, 0x15, 0x35, 0x25, 0x45, 0x06
# struct seccomp_data: where the number, the table and the six arguments lie.
NUMBER, TABLE, ARGUMENTS = 0, 4, 16
ALLOW = 0x7FFF0000


def _refuse(why: int) -> int:
    return 0x00050000 | why


MISSING, FORBIDDEN = _refuse(errno.ENOSYS), _refuse(errno.EPERM)


@dataclass
class _Program:
    steps: list[tuple[int, int, int, int]] = field(default_factory=list)

    def load(self, at: int) -> None:
        self.steps.append((LOAD, 0, 0, at))

    def load_argument(self, number: int) -> None:
        # The lower half: the kernel reads these arguments as 32-bit numbers and drops the rest.
        self.load(ARGUMENTS + 8 * number)

    def answer(self, action: int) -> None:
        self.steps.append((RETURN, 0, 0, action))

    def answer_if(self, test: int, value: int, action: int) -> None:
        self.steps.append((test, 0, 1, value))
        self.answer(action)

    def answer_unless(self, test: int, value: int, action: int) -> None:
        self.steps.append((test, 1, 0, value))
        self.answer(action)

    def only_for(self, number: int, block: "_Program") -> None:
        """The block answers in every case; other calls go round it."""
        self.steps.append((EQUAL, 0, len(block.steps), number))
        self.steps += block.steps


def _clone() -> _Program:
    program = _Program()
    program.load_argument(0)
    program.answer_if(ANY_BIT, NEW_SPACES, FORBIDDEN)
    program.answer(ALLOW)
    return program


def _socket() -> _Program:
    program = _Program()
    program.load_argument(0)
    for family in (UNIX, IPV4, IPV6):
        program.answer_if(EQUAL, family, ALLOW)
    unknown = _refuse(errno.EAFNOSUPPORT)
    program.answer_unless(EQUAL, NETLINK, unknown)
    program.load_argument(2)
    program.answer_if(EQUAL, NETLINK_ROUTE, ALLOW)
    program.answer(unknown)
    return program


def _ioctl() -> _Program:
    program = _Program()
    program.load_argument(1)
    for request in TERMINAL_REQUESTS:
        program.answer_if(EQUAL, request, FORBIDDEN)
    program.answer(ALLOW)
    return program


def _personality() -> _Program:
    program = _Program()
    program.load_argument(0)
    for wanted in (0, ONLY_ASKING):
        program.answer_if(EQUAL, wanted, ALLOW)
    program.answer(FORBIDDEN)
    return program


def _mode(number: int) -> _Program:
    """For the calls that change a file's mode, the argument `number`: no set-user-ID or set-group-ID. Of a
    file of the person's that the app may write it would make a program that runs as the person, for every
    user of the computer."""
    program = _Program()
    program.load_argument(number)
    program.answer_if(ANY_BIT, SET_ID, FORBIDDEN)
    program.answer(ALLOW)
    return program


CLOSER = {
    "clone": _clone,
    "socket": _socket,
    "ioctl": _ioctl,
    "personality": _personality,
    "chmod": lambda: _mode(1),
    "fchmod": lambda: _mode(1),
    "fchmodat": lambda: _mode(2),
    "fchmodat2": lambda: _mode(2),
}


def program() -> list[tuple[int, int, int, int]]:
    """The filter's steps: what to do, how far to go if so, how far if not, and a number."""
    whole = _Program()
    whole.load(TABLE)
    # First, or a refused call would only need the 32-bit table's number for it.
    whole.answer_unless(EQUAL, ARCHITECTURE, MISSING)
    whole.load(NUMBER)
    whole.answer_if(AT_LEAST, X32, MISSING)
    for name, block in CLOSER.items():
        whole.only_for(ALLOWED[name], block())
    actions = dict.fromkeys(ALLOWED.values(), ALLOW) | dict.fromkeys(REFUSED.values(), FORBIDDEN)
    last = max(actions)
    # Neighbours with one answer share a step: "if not above the last of them".
    for number in range(last + 1):
        action = actions.get(number, MISSING)
        if number == last or actions.get(number + 1, MISSING) != action:
            whole.answer_unless(ABOVE, number, action)
    whole.answer(MISSING)
    return whole.steps


def compiled() -> bytes:
    """The filter as the kernel and `bwrap --seccomp` read it."""
    return b"".join(struct.pack("=HBBI", *step) for step in program())
