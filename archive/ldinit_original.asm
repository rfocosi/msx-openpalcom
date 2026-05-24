;============================================
; LDINIT.BIN - Versão original completa
; Comandos CALL, hook funcional, OUT protegido
;============================================

                ORG     $E000

                DB      0FEh
                DW      $E007
                DW      LDINIT_END - 1
                DW      $E007

                ORG     $E007

LDINIT_START:
                LD      A,0
                LD      (IN_HOOK),A
                CALL    INSTALL_CALLS
                RET

IN_HOOK:        DB 0
INTERFACE_TYPE: DB 1       ; Definido como paralelo fixo para teste
SE_FRAME:       DS 5
LD_BUFFER:      DS 16
LD_INDEX:       DB 0

INSTALL_CALLS:
                LD      HL,CMD_LDPLAY
                LD      DE,$F37D
                LD      BC,LDPLAY_END - CMD_LDPLAY
                LDIR

                LD      HL,CMD_LDHOOK
                LD      DE,$F380
                LD      BC,LDHOOK_END - CMD_LDHOOK
                LDIR
                RET

CMD_LDHOOK:
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET
LDHOOK_END:

HOOK_OUT_HANDLER:
                PUSH AF
                PUSH BC
                PUSH HL
                LD      A,(IN_HOOK)
                CP      1
                JP      Z,HOOK_EXIT
                LD      A,1
                LD      (IN_HOOK),A
                LD      A,C
                CP      $90
                JP      NZ,HOOK_EXIT
                LD      HL,LD_INDEX
                LD      B,(HL)
                LD      HL,LD_BUFFER
                ADD     HL,BC
                LD      (HL),E
                INC     B
                LD      A,B
                CP      8
                JP      C,SAVE_INDEX
                LD      B,0
                LD      A,B
                LD      (LD_INDEX),A
HOOK_EXIT:
                LD      A,0
                LD      (IN_HOOK),A
                POP HL
                POP BC
                POP AF
                RET

SAVE_INDEX:
                LD      A,B
                LD      (LD_INDEX),A
                JP      HOOK_EXIT

CMD_LDPLAY:
                ; Desativa temporariamente hook
                LD      HL,$0030
                LD      ($F13F),HL

                LD      HL,PAR_CMD_PLAY
                CALL    SEND_PAR_BLOCK

                ; Restaura hook
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET
LDPLAY_END:

SEND_PAR_BLOCK:
SEND_PAR_LOOP:
                LD      A,(HL)
                CP      0
                RET     Z
                OUT     ($90),A
                INC     HL
                JP      SEND_PAR_LOOP

PAR_CMD_PLAY:   DB "PLAY",0

LDINIT_END: