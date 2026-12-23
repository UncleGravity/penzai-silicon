-- SPDX-License-Identifier: Apache-2.0
import Policy
import Projection

abbrev Bank := BitVec 1

/-- Every byte of a permitted in-flight transfer belongs to the other bank. -/
theorem isolated (a n offset : BitVec 32) (live : Bank)
    (ok : access a n 1 0 live = 0) (inside : offset < n) :
    (a + offset).extractLsb' 12 20 = (~~~live).zeroExtend 20 := by
  unfold access at ok
  bv_decide

/-- The tiler alternates on weight uploads, not on every RUN. -/
def destination (tile : Nat) : Bank := BitVec.ofNat 1 (tile % 2)
def base (b : Bank) : BitVec 32 := if b = 0 then 0 else 4096
def put (slots : Bank → α) (b : Bank) (v : α) : Bank → α :=
  fun i => if i = b then v else slots i

/-- At the weight-bank boundary, moving the next upload before WAIT
    is legal and preserves every observation of the active payload.
    Assumes healthy compute, and that compute reads only its selected slot. -/
theorem prefetch (tile : Nat) (n : BitVec 32) (s : Bank → α) (v : α) (use : α → β)
    (lo : n ≥ 4) (hi : n ≤ 4096) (aligned : n &&& 3 = 0) :
    let live := destination tile
    let next := destination (tile+1)
    access (base next) n 1 0 live = 0 ∧ use (put s next v live) = use (s live) := by
  have cases' : tile % 2 = 0 ∧ (tile+1) % 2 = 1 ∨ tile % 2 = 1 ∧ (tile+1) % 2 = 0 := by omega
  rcases cases' with ⟨l, r⟩ | ⟨l, r⟩
  all_goals
    simp [destination, l, r, base, put]
    unfold access
    bv_decide

-- W and X are identified by comparing the complete payload with known inputs.
-- The axis is columns for weights and rows for activations.
structure Operand where
  axis : Nat
  width : Nat
  k : Nat
  depth : Nat

structure State where
  m : Nat := 0
  n : Nat := 0
  k : Nat := 0
  formatId : Nat := 1
  groupSize : Nat := 64
  live : Option Bank := none
  weights : Bank → Option Operand := fun _ => none
  x : Option Operand := none
  sxBytes : Nat := 0
  swBytes : Nat := 0
  partialY : Option Output := none
  chunks : List Chunk := []  -- newest first, until the corresponding READ
  done : List Completed := []
  runs : Nat := 0
  overlaps : Nat := 0

def State.finish (s : State) : Except String Unit := do
  if s.live.isSome || s.partialY.isSome then throw "unfinished accumulation or missing read"
  unless projectionOK s.m s.n (s.k/32) s.done do
    throw "incomplete output coverage"

def transfer (s : State) (addr len : Nat) : Except String Unit := do
  let code := access (BitVec.ofNat 32 addr) (BitVec.ofNat 32 len)
    (if s.live.isSome then 1 else 0) 0 (s.live.getD 0)
  if code = 0x85 then throw s!"BUSY at byte {addr}, active bank {(s.live.getD 0).toNat}"
  if code ≠ 0 then throw s!"access refused (status {code.toNat})"

def padded (bytes : Nat) := (bytes + 3) / 4 * 4

def launch (s : State) (words : BitVec 256) : Except String State := do
  if s.live.isSome then throw "RUN before WAIT"
  if runBad words ≠ 0 then throw "invalid RUN descriptor"
  let b := words.extractLsb' 14 1
  let first := words.getLsbD 8
  let some w := s.weights b | throw s!"missing weights in bank {b.toNat}"
  let some x := s.x | throw "missing activations"
  if w.k != x.k || w.depth != x.depth then throw s!"weights start at K={w.k}, inputs at K={x.k}"
  let flags := 4 + s.formatId * 512 + (if s.groupSize == 32 then 8192 else 0) +
               (if first then 256 else 0) + b.toNat * 16384
  let dims := w.depth * 65536 + w.width * 256 + x.width
  unless (words.extractLsb' 0 32).toNat == flags && (words.extractLsb' 32 32).toNat == dims do
    throw "RUN differs from the loaded operands or their encoding"
  unless s.sxBytes ≥ padded (2*x.width*(x.depth/32)) &&
         s.swBytes ≥ padded (2*w.width*(w.depth/s.groupSize)) do throw "missing or insufficient scales"
  let y : Output := ⟨x.axis, w.axis, x.width, w.width⟩
  if s.partialY.getD y != y then throw "output tile changed before readback"
  let pos := (s.chunks.head?.map fun c => c.start + c.count).getD 0
  let c : Chunk := ⟨w.k/32, w.depth/32, first⟩
  unless c.follows pos do
    if c.start != pos then throw s!"expected K={32*pos}, got K={w.k}"
    throw s!"FIRST must be {pos == 0} at K={w.k}"
  return {s with live := some b, partialY := some y, chunks := c :: s.chunks, runs := s.runs + 1}

def step (s : State) (op : String) (args : List Nat) : Except String State := do
  if s.m == 0 && op != "PROJECT" then throw "expected PROJECT first"
  match op, args with
  | "PROJECT", [m, n, k, formatId, groupSize] =>
    if s.m != 0 then s.finish
    unless (formatId == 1 && groupSize == 64) ||
           (formatId == 2 && (groupSize == 32 || groupSize == 64)) do throw "unsupported weight format"
    unless m > 0 && n > 0 && k > 0 && k % groupSize == 0 do throw "invalid projection"
    return {m, n, k, formatId, groupSize, runs := s.runs, overlaps := s.overlaps}
  | "WRITE", [a, len, axis, width, k, depth] =>
    transfer s a len
    unless width > 0 && depth > 0 && depth ≤ 256 && k % s.groupSize == 0 &&
           depth % s.groupSize == 0 && k + depth ≤ s.k do throw "bad K slice"
    let operand : Operand := ⟨axis, width, k, depth⟩
    if a == 8192 then
      unless axis + width ≤ s.m && width ≤ 16 && len == width * depth && len ≤ 2048 do
        throw "bad activation tile"
      return {s with x := some operand}
    let panelBytes := if s.formatId == 2 then (depth/8)*20 else depth*4
    unless (a == 0 || a == 4096) && axis + width ≤ s.n && width ≤ 64 &&
           len == ((width+15)/16) * panelBytes do throw "bad weight tile"
    return {s with weights := put s.weights (if a = 0 then 0 else 1) (some operand),
                   overlaps := s.overlaps + (if s.live.isSome then 1 else 0)}
  | "WRITE", [a, n] =>
    transfer s a n
    if a == 10240 && n ≤ 512 then return {s with swBytes := n}
    if a == 10752 && n ≤ 128 then return {s with sxBytes := n}
    throw "unexpected scale write"
  | "RUN", _ =>
    if args.length != 8 then throw "RUN needs eight words"
    launch s (args.foldr (fun w (acc : BitVec 256) => BitVec.ofNat 256 w ||| (acc <<< 32)) (0#256))
  | "WAIT", [] =>
    if s.live.isNone then throw "unmatched WAIT"
    return {s with live := none}
  | "READ", [a, n, row, col] =>
    transfer s a n
    let some y := s.partialY | throw "no output to read"
    unless a == 12288 && n == 4*y.rows*y.cols do throw "unexpected result read"
    if s.done.any (·.tile.overlaps y) then throw "duplicate or overlapping output"
    let chunks := s.chunks.reverse
    unless ordered (s.k/32) 0 chunks do throw "read before completing K"
    if row != y.row || col != y.col then
      throw s!"host destination ({row},{col}), expected ({y.row},{y.col})"
    let result : Completed := ⟨y, row, col, chunks⟩
    return {s with partialY := none, chunks := [], done := result :: s.done}
  | _, _ => throw "malformed event"

def checkTrace (text : String) (allowOverlap : Bool := false) : Except String State := do
  let mut s : State := {}
  for (line, i) in text.trimAsciiEnd.toString.splitOn "\n" |>.zipIdx do
    let op :: fields := line.splitOn " " | throw "empty event"
    let some args := fields.mapM String.toNat? | throw "invalid decimal word"
    if args.any (· ≥ 2^32) then throw "word wider than 32 bits"
    match step s op args with
    | .ok next => s := next
    | .error msg => throw s!"line {i+1} ({line}): {msg}"
  if s.m == 0 then throw "missing projection"
  s.finish
  if !allowOverlap && s.overlaps != 0 then
    throw s!"wait-first violation: {s.overlaps} uploads before WAIT"
  return s

def main (args : List String) : IO UInt32 := do
  let (allowOverlap, paths) := match args with
    | "--allow-overlap" :: rest => (true, rest)
    | _ => (false, args)
  if paths.isEmpty then
    IO.eprintln "expected at least one trace"
    return 1
  for path in paths do
    match checkTrace (← IO.FS.readFile path) allowOverlap with
    | .ok s => IO.println s!"{path}: {s.runs} jobs, {s.overlaps} overlapping uploads"
    | .error e => IO.eprintln s!"{path}: {e}"; return 1
  return 0
