// What the redirect test replaces: functions of known size in known places. Written in assembly because the
// compiler would place, pad and inline them as it likes.
//
//   kd_before  8 bytes, returns 10      kd_first   8 bytes, returns 1    kd_second  8 bytes, returns 2
//   kd_after   8 bytes, returns 20      kd_short   3 bytes, returns 3    kd_host    8 bytes, returns 4,
//                                                                        with kd_inside 3 bytes in
// Each is `mov $n, %eax; ret` (6 bytes) and two no-operations, so that it is 8 bytes from the next one.
#define EIGHT(name, number)                                    \
    ".globl " #name "\n.type " #name ",@function\n" #name ":\n" \
    "mov $" #number ", %eax\nret\nnop\nnop\n.size " #name ", 8\n"

__asm__(".text\n.p2align 4\n"
        EIGHT(kd_before, 10)
        EIGHT(kd_first, 1)
        EIGHT(kd_second, 2)
        EIGHT(kd_after, 20)
        ".p2align 4\n"
        // Three bytes: `mov $3, %al; ret`, then more code that is not this function.
        ".globl kd_short\n.type kd_short,@function\nkd_short:\nmov $3, %al\nret\n.size kd_short, 3\n"
        ".p2align 4\n"
        ".globl kd_host\n.type kd_host,@function\nkd_host:\nmov $4, %al\n"
        ".globl kd_inside\n.type kd_inside,@function\nkd_inside:\nret\nnop\nnop\nnop\nnop\nnop\n"
        ".size kd_host, 8\n.size kd_inside, 6\n");
