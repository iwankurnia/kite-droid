// The parts of the bridge that C cannot say (docs/bridge.md). Offsets into struct kd_partner are checked in
// bridge/shared.h.
#define GLIBC_FS 0
#define ANDROID_FS 8
#define RETURN_TO 16
#define MXCSR 24
#define X87_CONTROL 28
// Bionic's TLS_SLOT_OPENGL (bionic_asm_tls.h), which it leaves to a graphics driver: slot 3.
#define SLOT %fs:0x18

    .text

// Jumped to by a stub, with the glibc function in r10 and everything else as for a call of that function.
// Free here are r11 and rax; rax only says how many vector registers a variadic function was given.
    .globl kd_bridge_call
    .hidden kd_bridge_call
    .type kd_bridge_call, @function
    .balign 64
kd_bridge_call:
    mov SLOT, %r11
    test %r11, %r11
    jz 2f
1:  cmpq $0, RETURN_TO(%r11)
    jne 3f
    popq RETURN_TO(%r11)
    stmxcsr MXCSR(%r11)
    fnstcw X87_CONTROL(%r11)
    mov GLIBC_FS(%r11), %rax
    wrfsbase %rax
    mov $8, %eax  // at most eight vector registers: right for every variadic function
    call *%r10

    // rax, rdx, xmm0, xmm1 and st0 are results now.
    mov kd_partner_offset(%rip), %rcx
    add %fs:0, %rcx
    ldmxcsr MXCSR(%rcx)
    fldcw X87_CONTROL(%rcx)
    pushq RETURN_TO(%rcx)
    movq $0, RETURN_TO(%rcx)
    mov ANDROID_FS(%rcx), %rcx
    wrfsbase %rcx
    ret

    // This thread's first call: get it a partner, with every register that can hold an argument kept.
2:  push %rdi
    push %rsi
    push %rdx
    push %rcx
    push %r8
    push %r9
    push %r10
    sub $128, %rsp
    movups %xmm0, (%rsp)
    movups %xmm1, 16(%rsp)
    movups %xmm2, 32(%rsp)
    movups %xmm3, 48(%rsp)
    movups %xmm4, 64(%rsp)
    movups %xmm5, 80(%rsp)
    movups %xmm6, 96(%rsp)
    movups %xmm7, 112(%rsp)
    call kd_bridge_borrow
    movups (%rsp), %xmm0
    movups 16(%rsp), %xmm1
    movups 32(%rsp), %xmm2
    movups 48(%rsp), %xmm3
    movups 64(%rsp), %xmm4
    movups 80(%rsp), %xmm5
    movups 96(%rsp), %xmm6
    movups 112(%rsp), %xmm7
    add $128, %rsp
    pop %r10
    pop %r9
    pop %r8
    pop %rcx
    pop %rdx
    pop %rsi
    pop %rdi
    mov SLOT, %r11
    jmp 1b

    // A call within a call would lose the way back of the first: stop here instead.
3:  ud2
    .size kd_bridge_call, . - kd_bridge_call

// What the kernel returns to after a signal handler; debuggers know it by exactly these bytes.
    .globl kd_signal_restorer
    .hidden kd_signal_restorer
    .type kd_signal_restorer, @function
kd_signal_restorer:
    mov $15, %rax  // rt_sigreturn
    syscall
    .size kd_signal_restorer, . - kd_signal_restorer

// long kd_start_thread(long flags, void *stack, uint64_t entry)
    .globl kd_start_thread
    .hidden kd_start_thread
    .type kd_start_thread, @function
kd_start_thread:
    mov %rdx, %r9
    xor %edx, %edx
    xor %r10d, %r10d
    xor %r8d, %r8d
    mov $56, %eax  // clone
    syscall
    test %rax, %rax
    jnz 1f
    // The new thread, as the kernel leaves a new program: rsp at argc, and rdx zero (no function for exit).
    xor %ebp, %ebp
    xor %edx, %edx
    jmp *%r9
1:  ret
    .size kd_start_thread, . - kd_start_thread

    .section .note.GNU-stack, "", @progbits
