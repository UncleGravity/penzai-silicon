-- SPDX-License-Identifier: Apache-2.0
import Std

/-- Indices count ordered accumulator updates. -/
structure Chunk where
  start : Nat
  count : Nat
  first : Bool

def Chunk.follows (c : Chunk) (pos : Nat) : Bool :=
  c.start == pos && c.count > 0 && c.first == (pos == 0)

def ordered (stop : Nat) : Nat → List Chunk → Bool
  | pos, [] => pos == stop
  | pos, c :: cs => c.follows pos && ordered stop (pos + c.count) cs

/-- Each chunk starts from zero or resumes the preceding partial sum. -/
def execute (update : α → Nat → α) (zero : α) : α → List Chunk → α
  | acc, [] => acc
  | acc, c :: cs =>
    let next := (List.range' c.start c.count).foldl update (if c.first then zero else acc)
    execute update zero next cs

private theorem suffix (update : α → Nat → α) (zero : α) (stop : Nat) (positive : stop > 0)
    (chunks : List Chunk) (pos : Nat) (acc : α) (ok : ordered stop pos chunks) :
    pos ≤ stop ∧ execute update zero acc chunks =
      (List.range' pos (stop - pos)).foldl update (if pos == 0 then zero else acc) := by
  induction chunks generalizing pos acc with
  | nil =>
    simp [ordered] at ok
    subst pos
    simp [execute, Nat.ne_of_gt positive]
  | cons c cs ih =>
    simp only [ordered, Chunk.follows, Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at ok
    obtain ⟨⟨⟨start, size⟩, first⟩, tail⟩ := ok
    have next := ih (pos + c.count)
      ((List.range' pos c.count).foldl update (if pos == 0 then zero else acc)) tail
    have nz : pos + c.count ≠ 0 := by omega
    have bound := next.1
    refine ⟨by omega, ?_⟩
    rw [execute, start, first, next.2, ite_eq_right (by simpa only [beq_iff_eq] using nz)]
    rw [show stop - pos = c.count + (stop - (pos + c.count)) by omega,
        ← List.range'_append_1, List.foldl_append]

/-- For any update, including one that rounds after every addition, the
    accepted schedule visits each group in order, independent of the previous accumulator value. -/
theorem accumulation (update : α → Nat → α) (zero old : α) (groups : Nat)
    (positive : groups > 0) (chunks : List Chunk) (ok : ordered groups 0 chunks) :
    execute update zero old chunks = (List.range groups).foldl update zero := by
  simpa [List.range_eq_range'] using (suffix update zero groups positive chunks 0 old ok).2
