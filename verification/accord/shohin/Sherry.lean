-- SPDX-License-Identifier: Apache-2.0
import Aiger
import Std.Tactic.BVDecide

namespace Sherry

/-- Q2 digits 0, 1, 2 mean -1, 0, +1. A quartet must contain exactly one zero. -/
def valid (a b c d : BitVec 2) : Prop :=
  let z := fun x : BitVec 2 => if x = 1 then 1#3 else 0#3
  a ≠ 3 ∧ b ≠ 3 ∧ c ≠ 3 ∧ d ≠ 3 ∧ z a + z b + z c + z d = 1

/-- Skip the zero, preserving sign order. Put its index in the low two bits. -/
def encode (a b c d : BitVec 2) : BitVec 5 :=
  let signs := fun x y z : BitVec 2 =>
    BitVec.ofBool (z == 0) ++ BitVec.ofBool (y == 0) ++ BitVec.ofBool (x == 0)
  if a = 1 then signs b c d ++ 0#2
  else if b = 1 then signs a c d ++ 1#2
  else if c = 1 then signs a b d ++ 2#2
  else signs a b c ++ 3#2

def decode (code : BitVec 5) : BitVec 8 :=
  aag% "sherry_decode.aag" [code] returns quartet : 8

theorem roundTrip (a b c d : BitVec 2) (ok : valid a b c d) :
    decode (encode a b c d) = d ++ c ++ b ++ a := by
  unfold valid at ok
  unfold decode encode
  bv_decide

theorem allCodes (code : BitVec 5) :
    let q := decode code
    let a := q.extractLsb' 0 2
    let b := q.extractLsb' 2 2
    let c := q.extractLsb' 4 2
    let d := q.extractLsb' 6 2
    valid a b c d ∧ encode a b c d = code := by
  dsimp only [valid, decode, encode]
  bv_decide

#print axioms roundTrip
#print axioms allCodes

end Sherry
