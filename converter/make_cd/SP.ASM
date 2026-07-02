	include SCDMAKE.INC

	;; SUB-CPU program
StartSubCPU:	
	;; 11 character string, start with MAIN or ends with SYS, SUB, or DAT
	;; null terminated string
	dc.b    'MAIN       ',$00
	;; version
	dc.w    $0000
	;; type
	dc.w	$0000
	;; next header, zero if no more headers
	dc.l    $00000000
	;; length of packet including header
	dc.l    (EndSubCPU-StartSubCPU)
	;; offset from beginning of header to entry point data
	dc.l    (StartUserCallData-StartSubCPU)
	;; work RAM size
	dc.l    $00000000
StartUserCallData:	
	;; entry point as offset
	dc.w    (StartUserCall0-StartUserCallData)
	;; no more entry points indicated by zeros
	dc.w    $0000

StartUserCall0:	
	;; without has 0x2200 for SR which does not get vint signal...
	;; so set to SR from Ecco2
	MOVE	 #0x2000,SR

	ORI.W    #0x4,(0xFF8002).L

	;; make larger stack?
	MOVE.L   #0x0000F000,A7

	;; MOVE.L   #0x7370,-(A7)
	MOVE.L   #0,-(A7)

	MOVE.L   #0x1,-(A7)
	MOVE.L   #0x0020,-(A7)
	MOVE.L   #0xE000,-(A7)
	MOVE.L   #0x4,-(A7)
	MOVE.L   #0x2,-(A7)
	;; heap length
	MOVE.L   #0x4B000,-(A7)
	;; heap start
	MOVE.L   #0xF000,-(A7)

	;; MOVE.L   #0x1,-(A7)
	;; MOVE.L   #0x20,-(A7)
	;; MOVE.L   #0xC000,-(A7)
	;; MOVE.L   #0x2,-(A7)
	;; MOVE.L   #0x1,-(A7)
	;; ;; heap length
	;; MOVE.L   #0x4B000,-(A7)
	;; ;; heap start
	;; MOVE.L   #0xF000,-(A7)

	;; sector start of cinepak file
	;; MOVE.L   D0,-(A7)
	MOVE.L	 #FILE_VIDEO_CIN_START_SECTOR,-(A7)

	;; do film open
	MOVE.W   #0x0,-(A7)
	JSR      Cinepak(pc)
	ADDA.L   #0x26,A7
Label02A6:
	MOVE.W   (0xFF801A).L,D0
	ANDI.W   #0xF0F0,D0
	BNE.S    Label02C0
	;; do film task
	MOVE.W   #0x1,-(A7)
	JSR      Cinepak(pc)
	ADDQ.L   #2,A7
	BGE.S    Label02A6
Label02C0:
	;; do film close
	MOVE.W   #0x2,-(A7)
	JSR      Cinepak(pc)
SubCPULoop:
	nop
	nop
	bra.s   SubCPULoop

Cinepak:
	incbin	SUBPLAY.BIN
	
EndSubCPU:	
