-- SPDX-License-Identifier: Apache-2.0
import Accumulation

structure Output where
  row : Nat
  col : Nat
  rows : Nat
  cols : Nat
  deriving BEq

def Output.overlaps (a b : Output) : Bool :=
  a.row < b.row + b.rows && b.row < a.row + a.rows &&
  a.col < b.col + b.cols && b.col < a.col + a.cols

def Output.contains (t : Output) (r c : Nat) : Prop :=
  (t.row ≤ r ∧ r < t.row + t.rows) ∧ (t.col ≤ c ∧ c < t.col + t.cols)

structure Completed where
  tile : Output
  hostRow : Nat
  hostCol : Nat
  chunks : List Chunk  -- launch order

/-- Check coverage with disjoint rectangles and their areas, without enumerating outputs. -/
def projectionOK (m n groups : Nat) (done : List Completed) : Bool :=
  decide (0 < m ∧ 0 < n ∧ 0 < groups ∧
    (∀ d ∈ done, 0 < d.tile.rows ∧ 0 < d.tile.cols ∧
      d.tile.row + d.tile.rows ≤ m ∧ d.tile.col + d.tile.cols ≤ n ∧
      d.hostRow = d.tile.row ∧ d.hostCol = d.tile.col ∧ ordered groups 0 d.chunks = true) ∧
    done.Pairwise (fun a b => a.tile.overlaps b.tile = false) ∧
    (done.map (fun d => d.tile.rows * d.tile.cols)).sum = m * n)

private theorem disjoint {a b : Output} {r c : Nat}
    (h : a.overlaps b = false) (ha : a.contains r c) (hb : b.contains r c) : False := by
  unfold Output.contains at ha hb
  have overlap : a.overlaps b = true := by
    simp only [Output.overlaps, Bool.and_eq_true, decide_eq_true_eq]
    omega
  simp [overlap] at h

-- Only the proof needs the list of cells.
private def cells (t : Output) : List (Nat × Nat) :=
  (List.range' t.row t.rows).flatMap fun r => (List.range' t.col t.cols).map fun c => (r, c)

private theorem memCells (t : Output) (r c : Nat) : (r, c) ∈ cells t ↔ t.contains r c := by
  simp [cells, Output.contains, List.mem_flatMap, List.mem_map]

private theorem lengthCells (t : Output) : (cells t).length = t.rows * t.cols := by
  simp [cells, List.length_flatMap, List.map_const', List.sum_replicate_nat]

private theorem nodupCells (t : Output) : (cells t).Nodup := by
  apply List.pairwise_flatMap.mpr
  constructor
  · intro a _
    apply List.pairwise_map.mpr
    apply List.Pairwise.imp _ (List.nodup_range' (s := t.col) (n := t.cols) 1)
    intro i j h
    simpa using h
  · apply List.Pairwise.imp _ (List.nodup_range' (s := t.row) (n := t.rows) 1)
    intro a b hab x hx z hz eq
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp hx
    obtain ⟨_, _, rfl⟩ := List.mem_map.mp hz
    exact hab (congrArg Prod.fst eq)

/-- Every requested output has exactly one completed tile. Its local offset lands at
    the requested host coordinate, and its reduction is the unsplit ordered fold. -/
theorem projection (update : Nat → Nat → α → Nat → α) (zero old : α)
    {m n groups : Nat} {done : List Completed} (ok : projectionOK m n groups done)
    (r c : Nat) (hr : r < m) (hc : c < n) :
    ∃ i : Fin done.length,
      (done.get i).tile.contains r c ∧
      (∀ j : Fin done.length, (done.get j).tile.contains r c → j = i) ∧
      (done.get i).hostRow + (r - (done.get i).tile.row) = r ∧
      (done.get i).hostCol + (c - (done.get i).tile.col) = c ∧
      execute (update r c) zero old (done.get i).chunks =
        (List.range groups).foldl (update r c) zero := by
  unfold projectionOK at ok
  obtain ⟨_, _, positive, valid, pair, area⟩ := of_decide_eq_true ok
  let covered := done.flatMap (fun d => cells d.tile)
  let whole : Output := ⟨0, 0, m, n⟩
  have unique : covered.Nodup := by
    apply List.pairwise_flatMap.mpr
    refine ⟨fun _ _ => nodupCells _, pair.imp ?_⟩
    intro a b hab x hx y hy hxy
    subst y
    rcases x with ⟨i, j⟩
    exact disjoint hab ((memCells _ _ _).mp hx) ((memCells _ _ _).mp hy)
  have sub : covered ⊆ cells whole := by
    intro ⟨i, j⟩ hx
    obtain ⟨d, hd, hcell⟩ := List.mem_flatMap.mp hx
    have hv := valid d hd
    rw [memCells] at hcell ⊢
    simp only [whole, Output.contains] at hcell ⊢
    omega
  -- A missing cell would give a larger duplicate-free subset than the whole matrix.
  have found : (r, c) ∈ covered := by
    apply Decidable.byContradiction
    intro miss
    have extra : ((r, c) :: covered).Nodup := List.nodup_cons.mpr ⟨miss, unique⟩
    have tooMany := extra.length_le_of_subset (l₂ := cells whole) (by
      intro x hx
      rcases List.mem_cons.mp hx with rfl | h
      · simp [memCells, whole, Output.contains, hr, hc]
      · exact sub h)
    simp only [covered, List.length_cons, List.length_flatMap, lengthCells, whole, area] at tooMany
    omega
  obtain ⟨d, hd, hcell⟩ := List.mem_flatMap.mp found
  obtain ⟨i, rfl⟩ := List.mem_iff_get.mp hd
  have inside := (memCells _ _ _).mp hcell
  obtain ⟨_, _, _, _, hostR, hostC, ord⟩ := valid _ (List.get_mem done i)
  refine ⟨i, inside, ?_, ?_, ?_, accumulation _ _ _ _ positive _ ord⟩
  · intro j h
    have dis := List.pairwise_iff_getElem.mp pair
    rcases Nat.lt_trichotomy j.val i.val with lt | eq | gt
    · exact (disjoint (dis j i j.isLt i.isLt lt) h inside).elim
    · exact Fin.ext eq
    · exact (disjoint (dis i j i.isLt j.isLt gt) inside h).elim
  · rw [hostR]; exact Nat.add_sub_of_le inside.1.1
  · rw [hostC]; exact Nat.add_sub_of_le inside.2.1
