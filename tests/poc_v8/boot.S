# Disposable BIOS fixture. Increment a byte in the boot sector on every boot.
.code16
.global _start
_start:
    xor %ax,%ax
    mov %ax,%ds
    mov %ax,%es
    mov %ax,%ss
    mov $0x7c00,%sp
    mov %sp,%bx
    incb 440(%bx)
    mov $0x0301,%ax
    mov $1,%cx
    xor %dh,%dh
    int $0x13
    mov $0x604,%dx
    mov $0x2000,%ax
    out %ax,%dx
1:  hlt
    jmp 1b
.org 510
.word 0xaa55
