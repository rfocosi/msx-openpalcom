;============================================
; LD-CTRL para MSX - Versão BIN Universal
; Suporte a Serial/Paralela com comandos CALL
; Compatível nativamente com PX-7 e qualquer MSX padrão (via H.CMD hook)
;============================================

; MSX BIOS
BOTTOM  =       0xFC48         ; Início área Basic
H_CMD   =       0xFE0D         ; Hook do comando CALL no BASIC

; Portas de E/S
PPI_A   =       0x90           ; Porta A do 8255
PPI_B   =       0x91           ; Porta B do 8255
PPI_C   =       0x92           ; Porta C do 8255
PPI_CTL =       0x93           ; Controle do 8255
UART_DT =       0x98           ; Dados UART
UART_ST =       0x99           ; Status UART

        .area   _CODE          ; Define a área de código para o sdasz80

HEADER:
        .db      0xFE           ; ID Binário
        .dw      OLD_CMD_HOOK   ; Endereço de início de carga (primeira variável)
        .dw      _END - 1       ; Endereço final inclusivo (Yoda fix)
        .dw      INIT           ; Ponto de entrada (INIT)

; Variáveis
OLD_CMD_HOOK:
        .ds     5              ; Armazena o hook H.CMD original (5 bytes)
COM_MODE:
        .db      0              ; 0=mostrar, 1=paralela, 2=serial
ERR_MSG:
        .ascii  "Invalid mode (0-2)"
        .db     0x0D, 0x0A
        .ascii  "$"

; Ponto de entrada (Executado pelo BLOAD ...,R)
INIT:
        di                     ; Desabilita interrupções

        ; 1. Instala os ganchos do PX-7 (para compatibilidade se PX-7 ativo)
        ld      a, #0xC3       ; JP instruction
        ld      (0xF37D), a    ; LDPLAY hook
        ld      hl, #CMD_LDPLAY
        ld      (0xF37E), hl
        ld      a, #0xC3
        ld      (0xF380), a    ; LDCFG hook
        ld      hl, #CMD_LDCFG
        ld      (0xF381), hl

        ; 2. Instala o gancho H.CMD para qualquer MSX
        ; Copia os 5 bytes originais de H.CMD para OLD_CMD_HOOK
        ld      hl, #H_CMD
        ld      de, #OLD_CMD_HOOK
        ld      bc, #5
        ldir

        ; Grava "JP MY_CMD_HANDLER" em H.CMD
        ld      a, #0xC3       ; Opcode de JP
        ld      (H_CMD), a
        ld      hl, #MY_CMD_HANDLER
        ld      (H_CMD+1), hl

        ei                     ; Habilita interrupções
        ret

;=========================================================
; Tratador do Gancho H.CMD (Intercepa chamadas CALL)
;=========================================================
MY_CMD_HANDLER:
        push    hl             ; Preserva os registradores principais
        push    de
        push    bc

        ; HL contém o ponteiro de caractere do BASIC (nome do comando)
        ; Vamos pular espaços iniciais antes do nome do comando
10$:
        ld      a, (hl)
        cp      #0x20          ; Espaço?
        jr      nz, 20$
        inc     hl
        jr      10$
20$:
        ; Compara se o comando é "LDCFG"
        ld      de, #STR_LDCFG
        call    COMPARE_STR
        jr      z, MATCH_LDCFG

        ; Se não for LDCFG, restaura HL original e tenta "LDPLAY"
        pop     bc
        pop     de
        pop     hl
        push    hl
        push    de
        push    bc

        ; Pula espaços iniciais novamente
30$:
        ld      a, (hl)
        cp      #0x20
        jr      nz, 40$
        inc     hl
        jr      30$
40$:
        ; Compara se o comando é "LDPLAY"
        ld      de, #STR_LDPLAY
        call    COMPARE_STR
        jr      z, MATCH_LDPLAY

        ; Se não coincidir com nenhum dos nossos comandos,
        ; restaura todos os registradores e pula para o gancho original
        pop     bc
        pop     de
        pop     hl
        jp      OLD_CMD_HOOK

STR_LDCFG:  .ascii "LDCFG"
            .db 0
STR_LDPLAY: .ascii "LDPLAY"
            .db 0

;=========================================================
; Execução dos Comandos Interceptados
;=========================================================
MATCH_LDCFG:
        ; Limpa os registradores empilhados (já que vamos tratar o comando)
        pop     bc
        pop     de
        pop     af             ; Descarta HL original de MY_CMD_HANDLER

        ; HL foi avançado por COMPARE_STR para logo após "LDCFG"
        call    GET_ARG_VAL
        jr      c, CMD_ERR_RET

        ; Argumento está em A
        cp      #3
        jr      nc, CMD_ERR_RET
        cp      #0
        jr      z, SHOW_MODE_VAL

        ; Salva o novo modo
        ld      (COM_MODE), a
        jr      CMD_OK_RET

SHOW_MODE_VAL:
        push    hl             ; Protege HL (ponteiro de texto) contra destruição pelo BDOS!
        ld      a, (COM_MODE)
        add     a, #'0'        ; Converte para caractere
        ld      e, a
        ld      c, #2          ; Imprime caractere
        call    5
        ld      e, #0x0D       ; CR
        ld      c, #2
        call    5
        ld      e, #0x0A       ; LF
        ld      c, #2
        call    5
        pop     hl             ; Restaura o ponteiro de texto HL intacto!
        jr      CMD_OK_RET

MATCH_LDPLAY:
        pop     bc
        pop     de
        pop     af             ; Descarta HL original de MY_CMD_HANDLER

        ; HL aponta para depois de "LDPLAY"
        call    GET_ARG_VAL
        jr      c, CMD_ERR_RET

        push    af             ; Preserva argumento/comando
        ld      a, (COM_MODE)
        cp      #1             ; Modo 1 = Paralela
        jr      z, SEND_PAR_VAL
        cp      #2             ; Modo 2 = Serial
        jr      z, SEND_SER_VAL

        pop     af             ; Limpa pilha se modo inválido
        jr      CMD_ERR_RET

SEND_PAR_VAL:
        pop     af
        call    SEND_PARALLEL
        jr      CMD_OK_RET

SEND_SER_VAL:
        pop     af
        call    SEND_SERIAL
        jr      CMD_OK_RET

; Retornos do Gancho
CMD_OK_RET:
        ; Sucesso! Retorna ao BASIC. HL já aponta para depois dos argumentos parsed.
        ; O interpretador BASIC continuará a execução a partir do ponteiro em HL.
        ret

CMD_ERR_RET:
        ; Exibe mensagem de erro antes de retornar
        push    hl             ; Protege o ponteiro HL contra destruição pelo BDOS!
        ld      de, #ERR_MSG
        ld      c, #9
        call    5
        pop     hl             ; Restaura o ponteiro HL!
        ret

;=========================================================
; Rotinas Auxiliares de Parsing
;=========================================================

; Rotina para ler o argumento numérico formatado como: (n)
; Retorna o valor numérico em A e Carry=0 se sucesso.
; Retorna Carry=1 se houver erro de sintaxe.
; Atualiza HL para apontar logo após a expressão parsed.
GET_ARG_VAL:
        ; Pula espaços antes de '('
10$:
        ld      a, (hl)
        cp      #0x20
        jr      nz, 20$
        inc     hl
        jr      10$
20$:
        cp      #'('
        jr      nz, ERR_PARSING
        inc     hl             ; Avança após '('

        ; Pula espaços antes do dígito
30$:
        ld      a, (hl)
        cp      #0x20
        jr      nz, 40$
        inc     hl
        jr      30$
40$:
        ; Deve ser um caractere dígito entre '0' e '9'
        cp      #'0'
        jr      c, ERR_PARSING
        cp      #('9'+1)
        jr      nc, ERR_PARSING
        sub     #'0'           ; Converte para binário
        ld      b, a           ; B = valor do argumento

        inc     hl             ; Avança após o dígito

        ; Pula espaços antes de ')'
50$:
        ld      a, (hl)
        cp      #0x20
        jr      nz, 60$
        inc     hl
        jr      50$
60$:
        cp      #')'
        jr      nz, ERR_PARSING
        inc     hl             ; Avança após ')'

        ld      a, b           ; A = valor de retorno
        or      a              ; Limpa o Carry (sucesso)
        ret

ERR_PARSING:
        scf                    ; Seta o Carry (erro de sintaxe)
        ret

; Rotina de comparação de strings (Case-Insensitive)
; Compara HL com a string terminada em 0 apontada por DE.
; Retorna Z=1 se iguais, Z=0 se diferentes.
; HL e DE são avançados em caso de sucesso parcial.
COMPARE_STR:
10$:
        ld      a, (de)
        or      a
        ret     z              ; Sucesso! Chegamos ao fim da string de teste
        ld      b, a
        ld      a, (hl)
        call    TO_UPPER_CHAR  ; Converte caractere do BASIC para maiúscula
        cp      b
        jr      nz, 20$        ; Diferente!
        inc     hl
        inc     de
        jr      10$
20$:
        or      #1             ; Z=0 (diferente)
        ret

TO_UPPER_CHAR:
        cp      #'a'
        ret     c
        cp      #'z'+1
        ret     nc
        sub     #0x20          ; Converte minúscula para maiúscula
        ret

;=========================================================
; Rotinas Legadas de Leitura de Parâmetros (Nativo PX-7)
;=========================================================
GET_PARAM:
        ld      hl, (BOTTOM)   ; Ponteiro para texto BASIC do PX-7
        inc     hl             ; Pula '('
10$:  
        ld      a, (hl)
        cp      #0x20          ; Espaço?
        jr      nz, 20$
        inc     hl
        jr      10$
20$:
        cp      #'0'
        jr      c, 30$
        cp      #('9' + 1)
        jr      nc, 30$
        sub     #'0'
        or      a
        ret
30$:
        scf
        ret

; Comandos originais para suporte nativo PX-7
CMD_LDCFG:
        call    GET_PARAM
        jr      c, 10$
        cp      #3
        jr      nc, 10$
        cp      #0
        jr      z, 20$
        ld      (COM_MODE), a
        ret
20$:
        ld      a, (COM_MODE)
        add     a, #'0'
        ld      e, a
        ld      c, #2
        call    5
        ld      e, #0x0D
        ld      c, #2
        call    5
        ret
10$:
        ld      de, #ERR_MSG
        ld      c, #9
        call    5
        ret

CMD_LDPLAY:
        call    GET_PARAM
        jr      c, 10$
        push    af
        ld      a, (COM_MODE)
        cp      #1
        jr      z, 20$
        cp      #2
        jr      z, 30$
        pop     af
        jr      10$
20$:
        pop     af
        call    SEND_PARALLEL
        ret
30$:
        pop     af
        call    SEND_SERIAL
        ret
10$:
        ld      de, #ERR_MSG
        ld      c, #9
        call    5
        ret

;=========================================================
; Rotinas de E/S de Hardware (Igual ao Original)
;=========================================================
SEND_PARALLEL:
        push    af             ; Salva comando
        ld      a, #0x82       ; Modo 0: A=saída
        out     (#PPI_CTL), a  ; Configura 8255
        pop     af             ; Restaura comando
        out     (#PPI_A), a    ; Envia comando
        ret

SEND_SERIAL:
        push    af             ; Salva comando
10$:    in      a, (#UART_ST)  ; Lê status
        and     #0x20          ; Buffer vazio?
        jr      z, 10$         ; Espera se não
        pop     af             ; Restaura comando
        out     (#UART_DT), a  ; Envia
        ret

_END:
