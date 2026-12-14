	include SCDMAKE.INC

PauseCommand:   equ $FF801A
PCMBase:        equ $FF0000
PCMEnvelope:    equ $01
PCMRateHigh:    equ $07
PCMControl:     equ $0F
FilmSectorSize: equ $800
FilmTableStart: equ 52
FilmReadSectors: equ 32
FilmTableBatch: equ (FilmReadSectors-1)*FilmSectorSize/16
FilmLegacyHeaderLimit: equ 66*FilmSectorSize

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

	;; Redirect Cinepak V1.2 AudioTime after it reads the PCM sample counter.
	;; At $1690 the original instructions are MOVE.L D0,D1 followed by
	;; MOVE.L 12(A6),D0. Replace their first four bytes with BRA.W.
	LEA      Cinepak(pc),A0
	MOVE.W   #$6000,$1690(A0)
	MOVE.W   #AudioTimeWide-(Cinepak+$1692),$1692(A0)

	;; Check pause in AudioIdle (including the audio refill loops) and
	;; before AudioTime reads the playback position for the next frame.
	;; Both entry hooks replace a four-byte LINK A6,#0.
	MOVE.W   #$6000,$14DA(A0)
	MOVE.W   #AudioIdlePause-(Cinepak+$14DC),$14DC(A0)
	MOVE.W   #$6000,$1684(A0)
	MOVE.W   #AudioTimePause-(Cinepak+$1686),$1686(A0)

	;; Keep the original loader for small headers. For larger ones, load
	;; the existing STAB in batches and reconstruct entries during playback.
	MOVE.W   #$6000,$0A1E(A0)
	MOVE.W   #OpenFilmTable-(Cinepak+$0A20),$0A20(A0)
	MOVE.W   #$6000,$0AEA(A0)
	MOVE.W   #CountFilmSamples-(Cinepak+$0AEC),$0AEC(A0)
	MOVE.W   #$6000,$0C22(A0)
	MOVE.W   #GetFilmSample-(Cinepak+$0C24),$0C24(A0)
	MOVE.W   #$6000,$07AC(A0)
	MOVE.W   #AdvanceFilmSector-(Cinepak+$07AE),$07AE(A0)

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
	TST.L    D0
	BMI.S    SubCPULoop
FilmTaskLoop:
	;; do film task
	MOVE.W   #0x1,-(A7)
	JSR      Cinepak(pc)
	ADDQ.L   #2,A7
	BGE.S    FilmTaskLoop
	;; do film close
	MOVE.W   #0x2,-(A7)
	JSR      Cinepak(pc)
SubCPULoop:
	nop
	nop
	bra.s   SubCPULoop

Cinepak:
	incbin	SUBPLAY.BIN

AudioTimeWide:
	;; FilmTask calls AudioTime at 600 ticks/s. The old signed calculation
	;; (samples * 600 + 8000) / 16000 overflows after about 220 seconds.
	;; To round samples * 3 / 80 without overflow, divide the unsigned
	;; sample counter first. Cinepak's unsigned division helper returns
	;; the quotient in D1 and the remainder in D0.
	MOVEQ    #80,D1
	BSR.S    Cinepak+$178E
	MOVE.L   D1,A0
	ADD.L    D1,D1
	ADD.L    A0,D1
	MULU.W   #3,D0
	ADDI.W   #40,D0
	DIVU.W   #80,D0
	ANDI.L   #$FFFF,D0
	ADD.L    D1,D0
	UNLK     A6
	RTS

AudioIdlePause:
	BSR.S    WaitWhilePaused
	LINK     A6,#0
	BRA.W    Cinepak+$14DE

AudioTimePause:
	BSR.S    WaitWhilePaused
	LINK     A6,#0
	BRA.W    Cinepak+$1688

WaitWhilePaused:
	TST.W    (PauseCommand).L
	BEQ.S    WaitWhilePausedDone

	;; Keep PCM channel 1 enabled so its sample address is preserved.
	;; Mute its envelope and set its rate to zero (the rate low byte is
	;; already zero). Use the same register settling delay as Cinepak.
	MOVEA.L  #PCMBase,A0
	MOVE.B   #$C0,PCMControl(A0)
	BSR.S    PCMRegisterDelay
	MOVE.B   #0,PCMEnvelope(A0)
	BSR.S    PCMRegisterDelay
	MOVE.B   #0,PCMRateHigh(A0)
WaitForResume:
	;; The main CPU still polls the pad and CDC interrupts stay enabled.
	TST.W    (PauseCommand).L
	BNE.S    WaitForResume
	MOVE.B   #$B4,PCMEnvelope(A0)
	BSR.S    PCMRegisterDelay
	MOVE.B   #$04,PCMRateHigh(A0)
	BSR.S    PCMRegisterDelay
WaitWhilePausedDone:
	RTS

PCMRegisterDelay:
	MOVEQ    #$14,D0
PCMRegisterDelayLoop:
	DBF      D0,PCMRegisterDelayLoop
	RTS

OpenFilmTable:
	;; FilmOpen has read the first sector. A4 is the film state and A6
	;; owns the original stack frame. Leave the legacy path intact.
	MOVEA.L  -8(A6),A0
	CMPI.L   #FilmLegacyHeaderLimit,4(A0)
	BLS.W    Cinepak+$0A22

	;; The long path consumes the converter's FILM/FDSC/STAB layout with
	;; sequential payloads. Validate the first-sector fields before using
	;; the entry count to allocate memory or calculate CD read lengths.
	CMPI.L   #$46445343,16(A0)       ; FDSC
	BNE.W    LongFilmError
	CMPI.L   #20,20(A0)
	BNE.W    LongFilmError
	CMPI.L   #$53454741,24(A0)       ; SEGA
	BNE.W    LongFilmError
	CMPI.L   #$53544142,36(A0)       ; STAB
	BNE.W    LongFilmError
	MOVE.L   48(A0),D7
	;; The packed table and the minimum 80 KiB stream buffer share the
	;; 300 KiB heap. Leave room for allocator overhead and PCM silence.
	CMPI.L   #$35C00/4,D7
	BHI.W    LongFilmError
	MOVE.L   D7,D0
	LSL.L    #4,D0
	ADDI.L   #FilmTableStart,D0
	CMP.L    4(A0),D0
	BHI.W    LongFilmError
	MOVE.L   4(A0),8(A4)            ; original payload start in VIDEO.CIN

	MOVE.L   A0,-(A7)
	BSR.W    Cinepak+$0E14           ; release the first sector
	ADDQ.L   #4,A7
	CLR.L    -8(A6)
	MOVE.L   D7,D0
	LSL.L    #2,D0
	ADDI.L   #16,D0
	MOVE.L   D0,-(A7)
	BSR.W    Cinepak+$0F3C           ; allocate packed STAB
	ADDQ.L   #4,A7
	TST.L    D0
	BEQ.W    LongFilmError
	MOVE.L   D0,-8(A6)
	MOVEA.L  D0,A3
	MOVE.L   D7,12(A3)              ; FilmTask reads the count at STAB+12
	LEA      16(A3),A3

	PEA      (FilmReadSectors*FilmSectorSize).L
	BSR.W    Cinepak+$0F3C           ; temporary CD read buffer
	ADDQ.L   #4,A7
	TST.L    D0
	BEQ.W    LongFilmError
	MOVEA.L  D0,A2
	MOVE.L   A2,-(A7)
	MOVE.L   8(A6),-(A7)            ; current CD sector
	MOVEQ    #0,D5                  ; payload offset and previous video time
	MOVEQ    #0,D6
	LEA      LongFilmState(PC),A1
	MOVE.W   #1,(A1)                ; check CDC headers during the batch reads too
	CLR.W    2(A1)                  ; sample types present

ReadFilmTableBatch:
	MOVE.L   D7,D4
	CMPI.L   #FilmTableBatch,D4
	BLS.S    ReadFilmTableBatchSize
	MOVE.L   #FilmTableBatch,D4
ReadFilmTableBatchSize:
	MOVE.L   D4,D0
	LSL.L    #4,D0
	ADDI.L   #FilmTableStart+FilmSectorSize-1,D0
	MOVEQ    #11,D1
	LSR.L    D1,D0
	MOVE.L   (A7),D1
	MOVE.L   A2,-(A7)
	MOVE.L   D0,-(A7)
	MOVE.L   D1,-(A7)
	BSR.W    Cinepak+$083E           ; start read
	BSR.W    Cinepak+$10C4           ; wait with timeout
	LEA      12(A7),A7
	LEA      Cinepak(PC),A0
	TST.L    $38(A0)
	BMI.W    LongFilmReadError
	LEA      FilmTableStart(A2),A0
	LEA      LongFilmState(PC),A1
	SUB.L    D4,D7
	SUBQ.W   #1,D4

PackFilmSample:
	CMP.L    (A0)+,D5
	BNE.W    LongFilmReadError       ; offsets must be consecutive
	MOVE.L   (A0)+,D0
	BEQ.W    LongFilmReadError
	CMPI.L   #$7FFF,D0
	BHI.W    LongFilmReadError
	ADD.L    D0,D5
	MOVE.L   (A0)+,D1
	ADDQ.L   #4,A0                  ; original FilmTask never reads duration
	CMPI.L   #-1,D1
	BNE.S    PackFilmVideo
	ORI.W    #$8000,D0
	ORI.W    #1,2(A1)
	MOVE.W   D0,(A3)+
	CLR.W    (A3)+
	BRA.S    PackFilmNext
PackFilmVideo:
	ANDI.L   #$7FFFFFFF,D1          ; same time mask as FilmTask
	MOVE.L   D1,D2
	SUB.L    D6,D2
	CMPI.L   #$FFFF,D2
	BHI.S    LongFilmReadError
	MOVE.L   D1,D6
	ORI.W    #2,2(A1)
	MOVE.W   D0,(A3)+
	MOVE.W   D2,(A3)+
PackFilmNext:
	DBF      D4,PackFilmSample
	TST.L    D7
	BEQ.S    FinishFilmTable
	;; The entry at the boundary can straddle two sectors. Read the
	;; last sector again so every batch has the same 52-byte prefix.
	ADDI.L   #FilmReadSectors-1,(A7)
	BRA.W    ReadFilmTableBatch

FinishFilmTable:
	ADDQ.L   #4,A7
	BSR.W    Cinepak+$0E14           ; release the CD read buffer
	ADDQ.L   #4,A7
	LEA      LongFilmState(PC),A1
	CLR.L    12(A1)
	BTST     #0,3(A1)
	BNE.S    StartLongFilmStream
	;; AudioSilence needs a temporary 4 KiB block. Reserve its space
	;; before the stock allocator gives nearly all free RAM to the CD ring.
	PEA      ($1020).L
	BSR.W    Cinepak+$0F3C
	ADDQ.L   #4,A7
	TST.L    D0
	BEQ.S    LongFilmError
	LEA      LongFilmState(PC),A1
	MOVE.L   D0,12(A1)
StartLongFilmStream:
	;; The video payload can start beyond the ring's capacity. Start
	;; streaming in its first sector and keep the intra-sector offset.
	MOVE.L   8(A4),D0
	MOVEQ    #11,D1
	LSR.L    D1,D0
	ADD.L    D0,8(A6)
	ANDI.L   #FilmSectorSize-1,8(A4)
	MOVEA.L  -8(A6),A0
	MOVE.L   A0,16(A4)
	MOVE.L   A0,20(A4)              ; FilmClose frees this allocation
	CLR.L    4(A1)                  ; next payload offset
	CLR.L    8(A1)                  ; last video time
	BRA.W    Cinepak+$0ACA           ; allocate the streaming buffer

LongFilmReadError:
	ADDQ.L   #4,A7
	BSR.W    Cinepak+$0E14
	ADDQ.L   #4,A7
LongFilmError:
	MOVE.L   -8(A6),-(A7)
	BSR.W    Cinepak+$0E14
	ADDQ.L   #4,A7
	BSR.W    Cinepak+$082E           ; cancel any pending CD read
	MOVEQ    #-1,D0
	BRA.W    Cinepak+$0BB2

CountFilmSamples:
	LEA      LongFilmState(PC),A0
	TST.W    (A0)
	BEQ.S    CountLegacyFilmSamples
	MOVE.L   12(A0),-(A7)
	BSR.W    Cinepak+$0E14           ; release the space for AudioSilence
	ADDQ.L   #4,A7
	LEA      LongFilmState(PC),A0
	MOVEQ    #1,D5
	AND.W    2(A0),D5
	MOVEQ    #2,D6
	AND.W    2(A0),D6
	ADDQ.L   #4,A7                  ; drop the streaming buffer argument
	BRA.W    Cinepak+$0B24
CountLegacyFilmSamples:
	MOVEQ    #0,D5
	MOVE.L   D5,D6
	BRA.W    Cinepak+$0AEE

GetFilmSample:
	MOVEA.L  16(A4),A0
	LEA      LongFilmState(PC),A1
	TST.W    (A1)
	BEQ.W    Cinepak+$0C26
	MOVE.L   64(A4),D0
	ADDQ.L   #1,64(A4)
	LSL.L    #2,D0
	LEA      16(A0,D0.L),A0
	LEA      16(A1),A3              ; scratch STAB entry for FilmTask
	MOVE.L   4(A1),(A3)
	MOVEQ    #0,D0
	MOVE.W   (A0)+,D0
	ANDI.W   #$7FFF,D0
	MOVE.L   D0,4(A3)
	ADD.L    D0,4(A1)
	TST.W    -2(A0)
	BPL.S    GetFilmVideoTime
	MOVEQ    #-1,D0
	BRA.S    GetFilmSampleTime
GetFilmVideoTime:
	MOVEQ    #0,D0
	MOVE.W   (A0),D0
	ADD.L    D0,8(A1)
	MOVE.L   8(A1),D0
GetFilmSampleTime:
	MOVE.L   D0,8(A3)
	BRA.W    Cinepak+$0C34

AdvanceFilmSector:
	LEA      LongFilmState(PC),A1
	TST.W    (A1)
	BEQ.S    AdvanceLegacyFilmSector
	;; Keep using the stock transfer path that checks the sector header.
	;; The DMA path assumes that all subsequent sectors arrive in order.
	;; A repeated sector must not advance the producer or reach PCM RAM.
	ADDQ.L   #1,D3
	LEA      Cinepak+$18(PC),A1
	ADDQ.L   #1,(A1)
	BRA.W    Cinepak+$07B0
AdvanceLegacyFilmSector:
	NEG.L    D3
	SUBQ.L   #1,D3
	BRA.W    Cinepak+$07B0

LongFilmState:
	dc.l     0,0,0,0,0,0,0,0       ; mode, types, cursors, reserve, scratch entry

EndSubCPU:	
