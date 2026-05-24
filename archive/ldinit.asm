;============================================
; LD-ROM para MSX - Versão BIN (carregável via BLOAD"LDROM.BIN",R)
; Suporte a Serial/Paralela com comandos CALL e hook OUT $90
;============================================

                ORG     $D000

                ; Cabeçalho MSX-BIN
                DB      0FEh
                DW      $D007           ; Endereço de carga
                DW      LDROM_END - 1   ; Endereço final
                DW      $D007           ; Endereço de execução

                ORG     $D007

;========================
; Inicialização manual (evita hook direto no boot)
;========================
START:
                XOR A
                LD      (IN_HOOK),A
                CALL    INSTALL_CALLS
                RET

;========================
; Área de variáveis
;========================
IN_HOOK:        DB      0
INTERFACE_TYPE: DB      1   ; 1 = paralela, 2 = serial
SE_FRAME:       DS      6
LD_BUFFER:      DS      16
LD_INDEX:       DB      0

;========================
; Comando: CALL LDHOOK
;========================
CMD_LDHOOK:
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET
LDHOOK_END:

;========================
; Instala comandos CALL no BASIC
;========================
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

                LD      HL,CMD_LDHOOK
                LD      DE,$F389
                LD      BC,LDHOOK_END - CMD_LDHOOK
                LDIR

                LD      HL,CMD_LDCOM
                LD      DE,$F38C
                LD      BC,LDCOM_END - CMD_LDCOM
                LDIR
                RET

;========================
; Hook OUT $90
;========================
HOOK_OUT_HANDLER:
                PUSH AF
                PUSH BC
                PUSH HL
                LD      A,(IN_HOOK)
                CP      1
                JP      Z,HOOK_OUT_EXIT
                LD      A,1
                LD      (IN_HOOK),A
                LD      A,C
                CP      $90
                JP      NZ,HOOK_OUT_EXIT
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
HOOK_OUT_EXIT:
                LD      A,0
                LD      (IN_HOOK),A
                POP HL
                POP BC
                POP AF
                RET
SAVE_INDEX:
                LD      A,B
                LD      (LD_INDEX),A
                JP      HOOK_OUT_EXIT

;========================
; Comando: CALL LDPLAY
;========================
CMD_LDPLAY:
                LD      HL,$0030
                LD      ($F13F),HL
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PAR_PLAY
                CP      2
                JP      Z,SEND_SER_PLAY
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET
SEND_PAR_PLAY:
                LD      HL,PAR_CMD_PLAY
                CALL    SEND_PAR_BLOCK
                JP      RESTORE_HOOK
SEND_SER_PLAY:
                LD      HL,SER_CMD_PLAY
                CALL    SEND_SER_BLOCK
RESTORE_HOOK:
                LD      HL,HOOK_OUT_HANDLER
                LD      ($F13F),HL
                RET
LDPLAY_END:

;========================
; Comando: CALL LDPAUSE
;========================
CMD_LDPAUSE:
                LD      HL,$0030
                LD      ($F13F),HL
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PAR_PAUSE
                CP      2
                JP      Z,SEND_SER_PAUSE
                JP      RESTORE_HOOK
SEND_PAR_PAUSE:
                LD      HL,PAR_CMD_PAUSE
                CALL    SEND_PAR_BLOCK
                JP      RESTORE_HOOK
SEND_SER_PAUSE:
                LD      HL,SER_CMD_PAUSE
                CALL    SEND_SER_BLOCK
                JP      RESTORE_HOOK
LDPAUSE_END:

;========================
; Comando: CALL LDSE(n)
;========================
CMD_LDSE:
                CALL    $001C          ; Recupera argumento
                LD      A,"S"
                LD      (SE_FRAME),A
                LD      HL,SE_FRAME+1
                LD      A,"E"
                LD      (HL),A
                INC     HL
                CALL    NUM_TO_STRING  ; Converte número para texto
                LD      (HL),0
                LD      HL,$0030
                LD      ($F13F),HL
                LD      A,(INTERFACE_TYPE)
                CP      1
                JP      Z,SEND_PAR_SE
                CP      2
                JP      Z,SEND_SER_SE
                JP      RESTORE_HOOK
SEND_PAR_SE:
                LD      HL,SE_FRAME
                CALL    SEND_PAR_BLOCK
                JP      RESTORE_HOOK
SEND_SER_SE:
                LD      HL,SE_FRAME
                CALL    SEND_SER_BLOCK
                JP      RESTORE_HOOK
LDSE_END:

;========================
; Comando: CALL LDCFG
;========================
CMD_LDCFG:
                CALL    $001C
                CP      1
                JP      Z,SET_PAR
                CP      2
                JP      Z,SET_SER
                RET
SET_PAR:
                LD      A,1
                LD      (INTERFACE_TYPE),A
                RET
SET_SER:
                LD      A,2
                LD      (INTERFACE_TYPE),A
                RET
LDCFG_END:

;========================
; Envio por paralela
;========================
SEND_PAR_BLOCK:
SEND_PAR_LOOP:
                LD      A,(HL)
                CP      0
                RET     Z
                OUT     ($90),A
                INC     HL
                JP      SEND_PAR_LOOP

;========================
; Envio por serial (placeholder)
;========================
SEND_SER_BLOCK:
SEND_SER_LOOP:
                LD      A,(HL)
                CP      0
                RET     Z
                CALL    SEND_SERIAL_CHAR
                INC     HL
                JP      SEND_SER_LOOP

SEND_SERIAL_CHAR:
                RET     ; Implementar futuramente

;========================
; Conversão de número para texto (4 dígitos)
;========================
NUM_TO_STRING:
                LD      C,1000
                CALL    DIGIT
                LD      C,100
                CALL    DIGIT
                LD      C,10
                CALL    DIGIT
                LD      C,1
                CALL    DIGIT
                RET

DIGIT:
                LD      B,0
NEXT_SUB:
                INC     B
                LD      HL,DE
                OR      A
                SBC     HL,BC
                JR      C,DONE_DIGIT
                LD      DE,HL
                JP      NEXT_SUB
DONE_DIGIT:
                DEC     B
                ADD     A,"0"
                LD      (HL),A
                INC     HL
                RET

PAR_CMD_PLAY:   DB "PLAY",0
PAR_CMD_PAUSE:  DB "STILL",0
SER_CMD_PLAY:   DB "PLAY",0
SER_CMD_PAUSE:  DB "STILL",0

;========================
; Comando: CALL LDCOM (instala todos os comandos CALL)
;========================
CMD_LDCOM:
                CALL    INSTALL_CALLS
                RET
LDCOM_END:


RET
                NOP
                NOP
                NOP

LDROM_END:
