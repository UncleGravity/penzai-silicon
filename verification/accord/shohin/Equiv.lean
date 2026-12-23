-- SPDX-License-Identifier: Apache-2.0
import Aiger
import Policy

set_option maxHeartbeats 5000000
set_option maxRecDepth 8000

theorem accessAgrees (addr len : BitVec 32) (busy fault bank : BitVec 1) :
    (aag% "access_policy.aag" [addr, len, busy, fault, bank] returns status : 8) =
      access addr len busy fault bank := by
  unfold access
  bv_decide

theorem runAgrees (words : BitVec 256) :
    (aag% "run_policy.aag" [words] returns bad : 1) = runBad words := by
  unfold runBad
  bv_decide

#print axioms accessAgrees
#print axioms runAgrees
