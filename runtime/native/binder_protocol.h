// What Android's libraries and the kernel's binder driver say to each other, as far as binder.c needs it.
// Names, numbers and layouts are those of the kernel's interface (bionic, libc/kernel/uapi/linux/android/
// binder.h, tag android-17.0.0_r2), protocol 8, 64-bit.
#pragma once

#include <stdint.h>

// How an ioctl number is made up (asm-generic/ioctl.h): two bits for the direction, seen from the program,
// then 14 bits of argument size, the driver's letter and the number itself.
enum { IOC_NONE = 0, IOC_WRITE = 1, IOC_READ = 2 };
#define IOC(direction, letter, number, size) \
    ((uint32_t)(direction) << 30 | (uint32_t)(size) << 16 | (uint32_t)(letter) << 8 | (uint32_t)(number))
#define IOC_LETTER(request) ((request) >> 8 & 0xff)
#define IOC_SIZE(request) ((request) >> 16 & 0x3fff)

enum { BINDER_PROTOCOL_VERSION = 8 };

struct binder_write_read {
    uint64_t write_size;
    uint64_t write_consumed;
    uint64_t write_buffer;
    uint64_t read_size;
    uint64_t read_consumed;
    uint64_t read_buffer;
};
_Static_assert(sizeof(struct binder_write_read) == 48, "binder_write_read");

// Requests to the driver: the second argument of ioctl.
#define BINDER_LETTER 'b'
#define BINDER_WRITE_READ IOC(IOC_READ | IOC_WRITE, 'b', 1, sizeof(struct binder_write_read))
#define BINDER_SET_MAX_THREADS IOC(IOC_WRITE, 'b', 5, sizeof(uint32_t))
#define BINDER_THREAD_EXIT IOC(IOC_WRITE, 'b', 8, sizeof(int32_t))
#define BINDER_VERSION IOC(IOC_READ | IOC_WRITE, 'b', 9, sizeof(int32_t))
#define BINDER_ENABLE_ONEWAY_SPAM_DETECTION IOC(IOC_WRITE, 'b', 16, sizeof(uint32_t))
_Static_assert(BINDER_WRITE_READ == 0xc0306201u, "BINDER_WRITE_READ");
_Static_assert(BINDER_VERSION == 0xc0046209u, "BINDER_VERSION");

struct binder_transaction_data {
    uint64_t target;  // a handle in the low 32 bits
    uint64_t cookie;
    uint32_t code;
    uint32_t flags;
    int32_t sender_pid;
    uint32_t sender_euid;
    uint64_t data_size;
    uint64_t offsets_size;
    uint64_t buffer;
    uint64_t offsets;
};
_Static_assert(sizeof(struct binder_transaction_data) == 64, "binder_transaction_data");

enum { TF_ONE_WAY = 1 };
// The one handle every process knows: the list of services.
enum { SERVICE_MANAGER = 0 };

// Commands to the driver. In the write buffer each stands before its argument, whose size is in the number.
#define COMMAND_LETTER 'c'
enum { COMMAND_LAST = 21 };
#define BC_TRANSACTION IOC(IOC_WRITE, 'c', 0, sizeof(struct binder_transaction_data))
#define BC_REPLY IOC(IOC_WRITE, 'c', 1, sizeof(struct binder_transaction_data))
#define BC_ACQUIRE_RESULT IOC(IOC_WRITE, 'c', 2, sizeof(int32_t))
#define BC_ATTEMPT_ACQUIRE IOC(IOC_WRITE, 'c', 10, 8)
#define BC_ENTER_LOOPER IOC(IOC_NONE, 'c', 12, 0)
// Those two with the size of further buffers behind the transaction.
#define BC_TRANSACTION_SG IOC(IOC_WRITE, 'c', 17, sizeof(struct binder_transaction_data) + 8)
#define BC_REPLY_SG IOC(IOC_WRITE, 'c', 18, sizeof(struct binder_transaction_data) + 8)
_Static_assert(BC_TRANSACTION == 0x40406300u, "BC_TRANSACTION");
_Static_assert(BC_TRANSACTION_SG == 0x40486311u, "BC_TRANSACTION_SG");

// What the driver answers, in the read buffer.
#define BR_REPLY IOC(IOC_READ, 'r', 3, sizeof(struct binder_transaction_data))
#define BR_DEAD_REPLY IOC(IOC_NONE, 'r', 5, 0)
#define BR_TRANSACTION_COMPLETE IOC(IOC_NONE, 'r', 6, 0)
_Static_assert(BR_REPLY == 0x80407203u, "BR_REPLY");
