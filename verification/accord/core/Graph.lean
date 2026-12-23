-- SPDX-License-Identifier: Apache-2.0
namespace Graph

-- Op numbers include semantic attributes. Each source is its own nullary op.
structure Node where
  id : Nat
  op : Nat
  args : List Nat

inductive Step where
  | compute (dst op : Nat) (args : List Nat)
  | copy (dst src : Nat)

abbrev Slots (α : Type) := Nat → Option α

def put (s : Slots α) (dst : Nat) (x : α) : Slots α :=
  fun i => if i == dst then some x else s i

-- The same execution semantics run on logical IDs or on actual values.
-- All operands are read before the destination is overwritten.
def run (apply : Nat → List α → Option α) (out : Nat) : List Step → Slots α → Option α
  | [], s => s out
  | .copy dst src :: rest, s =>
    (s src).bind fun x => run apply out rest (put s dst x)
  | .compute dst op args :: rest, s =>
    (args.mapM s).bind fun xs =>
      (apply op xs).bind fun y => run apply out rest (put s dst y)

def resolve (nodes : List Node) (op : Nat) (args : List Nat) : Option Nat :=
  (nodes.find? fun n => n.op == op && n.args == args).map Node.id

def interpret (value : Nat → α) (s : Slots Nat) : Slots α :=
  fun i => (s i).map value

private theorem reads (value : Nat → α) (s : Slots Nat) (args : List Nat) :
    args.mapM (interpret value s) = (args.mapM s).map (List.map value) := by
  induction args with
  | nil => rfl
  | cons i is ih =>
    rw [List.mapM_cons, List.mapM_cons, ih]
    unfold interpret
    cases s i <;> cases is.mapM s <;> rfl

private theorem writes (value : Nat → α) (s : Slots Nat) (dst x : Nat) :
    put (interpret value s) dst (value x) = interpret value (put s dst x) := by
  funext i
  simp only [put, interpret]
  split <;> rfl

/-- For any pure operator semantics satisfying the logical DAG equations,
    successful symbolic execution implies the same result on actual values.
    This covers slot reuse, reordering of independent steps and copies. -/
theorem sound (nodes : List Node) (eval : Nat → List α → α) (value : Nat → α)
    (spec : ∀ n ∈ nodes, eval n.op (n.args.map value) = value n.id)
    (out target : Nat) (steps : List Step) (s : Slots Nat)
    (ok : run (resolve nodes) out steps s = some target) :
    run (fun op xs => some (eval op xs)) out steps (interpret value s) = some (value target) := by
  induction steps generalizing s with
  | nil => simp [run, interpret, show s out = some target from ok]
  | cons step tail ih =>
    cases step with
    | copy dst src =>
      obtain ⟨x, hx, next⟩ := Option.bind_eq_some_iff.mp ok
      rw [run, show interpret value s src = some (value x) by simp [interpret, hx]]
      simpa only [Option.bind_some, writes] using ih _ next
    | compute dst op args =>
      obtain ⟨xs, hxs, h⟩ := Option.bind_eq_some_iff.mp ok
      obtain ⟨y, hy, next⟩ := Option.bind_eq_some_iff.mp h
      obtain ⟨n, found, rfl⟩ := Option.map_eq_some_iff.mp hy
      have sigOK := List.find?_some found
      simp at sigOK
      obtain ⟨rfl, rfl⟩ := sigOK
      rw [run, reads, hxs]
      simp only [Option.map_some, Option.bind_some, spec n (List.mem_of_find?_eq_some found), writes]
      exact ih _ next

def check (text : String) : Except String Unit := do
  let mut nodes : List Node := []
  let mut steps : List Step := []
  let mut output : Option (Nat × Nat) := none
  for (line, i) in text.trimAscii.toString.splitOn "\n" |>.zipIdx do
    let err := s!"line {i+1}"
    if output.isSome then throw s!"{err}: trailing events after OUT"
    let record := (line.takeWhile (· != '#')).trimAscii.toString
    if record.isEmpty then continue
    let tag :: args := record.splitOn " " | throw s!"{err}: empty line"
    let some fields := args.mapM String.toNat? | throw s!"{err}: expected natural numbers"
    match tag, fields with
    | "NODE", id :: op :: inputs =>
      if !steps.isEmpty then throw s!"{err}: NODE after execution began"
      if nodes.any (·.id == id) then throw s!"{err}: duplicate NODE {id}"
      unless inputs.all (fun x => nodes.any (·.id == x)) do throw s!"{err}: undefined NODE input"
      if (resolve nodes op inputs).isSome then throw s!"{err}: ambiguous NODE signature"
      nodes := ⟨id, op, inputs⟩ :: nodes
    | "STEP", dst :: op :: inputs => steps := .compute dst op inputs :: steps
    | "COPY", [dst, src] => steps := .copy dst src :: steps
    | "OUT", [slot, id] => output := some (slot, id)
    | _, _ => throw s!"{err}: malformed graph record"
  let some (slot, id) := output | throw "missing OUT"
  let some actual := run (resolve nodes) slot steps.reverse (fun _ => none)
    | throw "uninitialized slot or operation/operand mismatch"
  unless actual == id do throw s!"slot {slot} contains NODE {actual}, expected NODE {id}"

end Graph

def main (paths : List String) : IO UInt32 := do
  if paths.isEmpty then
    IO.eprintln "expected at least one graph trace"
    return 1
  for path in paths do
    if let .error msg := Graph.check (← IO.FS.readFile path) then
      IO.eprintln s!"graph {path}: {msg}"
      return 1
  IO.println s!"{paths.length} graph traces checked"
  return 0
