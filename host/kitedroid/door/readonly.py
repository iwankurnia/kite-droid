"""A file that may only be read, as a descriptor that cannot be turned into one that writes.

Opening read-only is not enough: the app can open `/proc/self/fd/N` again for writing, or change the file's
mode, as the file is the person's and so the app's user's. The same file opened on a read-only mount refuses
both. bubblewrap makes that mount, as it makes the boxes.
"""

import errno
import os
import re
import select
import subprocess

from .. import box

WAIT_SECONDS = 5


def _heard(handle: int) -> bytes:
    if not select.select([handle], [], [], WAIT_SECONDS)[0]:
        raise OSError(errno.ETIMEDOUT, "bubblewrap did not answer")
    return os.read(handle, 4096)


def _child(info: int) -> int:
    """From bubblewrap's report, which it writes in pieces."""
    said = b""
    while not (found := re.search(rb'"child-pid":\s*(\d+)\D', said)):
        if not (piece := _heard(info)):
            raise OSError(errno.EIO, "bubblewrap did not say which process it made")
        said += piece
    return int(found[1])


def reopen(held: int, flags: int = os.O_RDONLY) -> int:
    """`held`, a regular file, opened again with `flags` on a mount of its own, read-only unless `flags`
    write. `held` stays open.

    The mount does two things. A read-only one cannot be turned into a way to write. And the app that gets the
    descriptor reads no path from it: `/proc/self/fd/N` names the file within this mount, which is gone."""
    writes = flags & os.O_ACCMODE != os.O_RDONLY
    path = os.readlink(f"/proc/self/fd/{held}")
    info, told = os.pipe()
    words = [box.bubblewrap(), "--unshare-user", "--die-with-parent", "--info-fd", str(told)]
    # What a shell needs, whichever way the system is laid out.
    words += ["--ro-bind", "/usr", "/usr", "--ro-bind-try", "/nix", "/nix"]
    for name in ("/bin", "/lib", "/lib64"):
        if os.path.islink(name):
            words += ["--symlink", os.readlink(name), name]
        else:
            words += ["--ro-bind-try", name, name]
    words += ["--bind" if writes else "--ro-bind", path, "/file", "/bin/sh", "-c", "echo; read _"]
    try:
        child = subprocess.Popen(
            words, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(told,)
        )
    except BaseException:
        os.close(info)
        raise
    finally:
        os.close(told)
    try:
        # The line says that the mounts are made.
        if not _heard(child.stdout.fileno()):
            raise OSError(errno.EIO, "bubblewrap could not make a view of the file")
        handle = os.open(f"/proc/{_child(info)}/root/file", flags | os.O_CLOEXEC | os.O_NONBLOCK)
    finally:
        os.close(info)
        child.kill()
        child.communicate()
    # Whatever happened above: only the same file, and only on a read-only mount, is handed on.
    was, now = os.fstat(held), os.fstat(handle)
    read_only = os.fstatvfs(handle).f_flag & os.ST_RDONLY
    if (was.st_dev, was.st_ino) != (now.st_dev, now.st_ino) or not (writes or read_only):
        os.close(handle)
        raise OSError(errno.EIO, "the view of the file is not what it should be")
    os.set_blocking(handle, True)
    return handle
