"""Waiting for open files."""

import fcntl
import os
import resource

from kitedroid.ready import readable


def test_what_can_be_read_is_told_and_nothing_after_the_time():
    read, write = os.pipe()
    assert readable([read], 0.001) == []
    os.write(write, b"x")
    assert readable([read]) == [read]
    os.close(write)
    os.read(read, 1)
    assert readable([read]) == [read], "its end has come"
    os.close(read)


def test_a_file_with_a_high_number_can_be_waited_for():
    """`select` ends with an error there."""
    limits = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(4096, limits[1]), limits[1]))
    read, write = os.pipe()
    try:
        high = fcntl.fcntl(read, fcntl.F_DUPFD_CLOEXEC, 2000)
        os.write(write, b"x")
        assert readable([high], 1) == [high]
        os.close(high)
    finally:
        os.close(read)
        os.close(write)
        resource.setrlimit(resource.RLIMIT_NOFILE, limits)
