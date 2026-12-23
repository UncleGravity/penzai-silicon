-- SPDX-License-Identifier: Apache-2.0
import Aiger
import Std.Tactic.BVDecide
namespace Requant

def scale (peak : BitVec 31) (y : BitVec 32) (cfg : BitVec 20) : BitVec 36 :=
  aag% "rq_scale.aag" [peak, y, cfg] returns scale : 36

/-- The bin upper endpoint is (17+b)/16 of a base power of two.
    Divide by 127, round the FP16 significand up, then round its reciprocal down.
    The last bin crosses a power of two and therefore uses one fewer fractional bit. -/
def scaleSpec (peak : BitVec 31) : BitVec 36 :=
  let b := (peak.extractLsb' 19 4).zeroExtend 23
  let e := peak.extractLsb' 23 8
  let adjusted := e.zeroExtend 9 + (if b = 15 then 1 else 0)
  let norm := if b = 15 then 4096#23 else 8192#23
  let mant := ((17 + b) * norm + 126) / 127
  let recip := (256 * norm) / mant
  if adjusted < 120 then 0#16 ++ 1#1 ++ 0#19
  else if adjusted ≥ 150 then 0x7bff#16 ++ 0#1 ++ 149#8 ++ 1015#11
  else 0#1 ++ (adjusted - 119).truncate 5 ++ mant.truncate 10 ++ 0#1 ++ e ++ recip.truncate 11

theorem scaleAgrees (peak : BitVec 31) (y : BitVec 32) (cfg : BitVec 20) :
    scale peak y cfg = scaleSpec peak := by
  unfold scale scaleSpec
  bv_decide

#print axioms scaleAgrees

end Requant
