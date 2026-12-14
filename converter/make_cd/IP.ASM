PadData:        equ $A10003
PadControl:     equ $A10009
PauseCommand:   equ $A1201A

StartMainCPU:
	;; Keep the original Cinepak VDP setup and install its VBlank callback.
	JSR      MainPlay+$FC(pc)
	MOVEA.L  #$C00000,A0
	MOVE.W   #$8238,4(A0)
	MOVE.W   #$8B00,4(A0)
	MOVE.W   #$857C,4(A0)
	MOVE.W   #$8D3F,4(A0)
	MOVE.W   #0,(PauseCommand).L
	MOVE.B   #$40,(PadControl).L
	PEA      ReadPauseButtons(pc)
	JSR      MainPlay(pc)
	ADDQ.L   #4,A7
MainCPULoop:
	BRA.S    MainCPULoop

MainPlay:
	incbin   MAINPLAY.BIN

ReadPauseButtons:
	;; TH low reads A/Start, TH high reads B/C. Allow the lines to settle.
	MOVE.B   #0,(PadData).L
	NOP
	NOP
	MOVE.B   (PadData).L,D0
	MOVE.B   #$40,(PadData).L
	NOP
	NOP
	MOVE.B   (PadData).L,D1
	LSL.B    #2,D1
	ANDI.B   #$C0,D1
	ANDI.B   #$30,D0
	OR.B     D1,D0
	EORI.B   #$F0,D0

	;; Toggle once if any action button became pressed this VBlank.
	LEA      PreviousButtons(pc),A0
	MOVE.B   (A0),D1
	MOVE.B   D0,(A0)
	NOT.B    D1
	AND.B    D1,D0
	BEQ.S    ReadPauseButtonsDone
	EORI.W   #1,(PauseCommand).L
ReadPauseButtonsDone:
	RTS

PreviousButtons:
	;; Ignore buttons held when entering the player from the BIOS.
	dc.b     $F0
	even
