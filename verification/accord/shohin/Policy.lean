-- SPDX-License-Identifier: Apache-2.0
import Std.Tactic.BVDecide

/-- Status for a V3 READ or WRITE with a correct header and CRC.
    Widen before computing the last byte so a transfer cannot wrap. -/
def access (addr len : BitVec 32) (busy fault bank : BitVec 1) : BitVec 8 :=
  let base : BitVec 64 := if bank = 0 then 4096 else 0
  let start := addr.zeroExtend 64
  let lastByte := start + len.zeroExtend 64 - 1
  if (addr &&& 3) ≠ 0 ∨ (len &&& 3) ≠ 0 ∨ len < 4 ∨ len > 4096 then 0x81
  else if lastByte ≥ 16384 then 0x82
  else if fault = 1 then 0x84
  else if busy = 1 ∧ (start < base ∨ lastByte > base + 4095) then 0x85
  else 0

/-- All eight RUN words as received, control in the least significant word.
    A set bit requests BAD_ARGUMENT, before any launch. -/
def runBad (words : BitVec 256) : BitVec 1 :=
  let fmt := words.extractLsb' 9 3
  let group := words.extractLsb' 12 2
  let rows := (words.extractLsb' 32 8).zeroExtend 16
  let cols := (words.extractLsb' 40 8).zeroExtend 16
  let k := words.extractLsb' 48 16
  let blocks := k >>> 5
  let panels := (cols + 15) >>> 4
  let units := panels * blocks
  if words.extractLsb' 0 8 ≠ 4 ∨ words.extractLsb' 18 14 ≠ 0 ∨ words.extractLsb' 64 192 ≠ 0 ∨
     fmt > 4 ∨ group = 3 ∨ words.extractLsb' 15 2 = 3 ∨
     rows < 1 ∨ rows > 16 ∨ cols < 1 ∨ cols > 64 ∨
     k < 32 ∨ k > 256 ∨ (k &&& 31) ≠ 0 ∨
     rows * blocks > 64 ∨ (group = 2 ∧ cols * blocks > 256) ∨
     (fmt = 3 ∧ units > 16) ∨ (fmt = 4 ∧ units > 8) ∨
     (words.extractLsb' 17 1 = 1 ∧ cols ≠ 32 ∧ cols ≠ 64)
  then 1 else 0
