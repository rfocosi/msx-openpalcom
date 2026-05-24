;============================================
; LDINIT.BIN com cabeçalho MSX-BIN (seguro)
; ORG em $E007 e hook desativado para teste
;============================================

                ORG     $E000

                DB      0FEh            ; MSX-BIN header
                DW      $E007           ; Load address
                DW      LDINIT_END - 1  ; End address (calculado)
                DW      $E007           ; Exec address

                ORG     $E007

LDINIT_START:

                CALL    DETECT_INTERFACE
                CALL    INSTALL_CALLS
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET

INTERFACE_TYPE: DB      0
SE_FRAME:       DS      5
LD_BUFFER:      DS      16
LD_INDEX:       DB      0

INSTALL_CALLS:
                LD      HL,CMD_LDPLAY
                LD      DE,$F37D
                LD      BC,LDPLAY_END - CMD_LDPLAY
                LDIR

                LD      HL,CMD_LDPAUSE
                LD      DE,$F380
                LD      BC,LDPAUSE_END - CMD_LDPAUSE
                LDIR

                LD      HL,CMD_LDSE
                LD      DE,$F383
                LD      BC,LDSE_END - CMD_LDSE
                LDIR

                LD      HL,CMD_LDCFG
                LD      DE,$F386
                LD      BC,LDCFG_END - CMD_LDCFG
                LDIR
                RET

DETECT_INTERFACE:
                LD      A,1
                OUT     ($90),A
                IN      A,($91)
                CP      1
                JR      Z,USE_PARALLEL
USE_SERIAL:     LD      A,2
                LD      (INTERFACE_TYPE),A
                RET
USE_PARALLEL:   LD      A,1
                LD      (INTERFACE_TYPE),A
                RET

CMD_LDPLAY:
                RET
LDPLAY_END:
CMD_LDPAUSE:
                RET
LDPAUSE_END:
CMD_LDSE:
                RET
LDSE_END:
CMD_LDCFG:
                RET
LDCFG_END:

LDINIT_END:
