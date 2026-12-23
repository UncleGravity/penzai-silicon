-- SPDX-License-Identifier: Apache-2.0
import Lean.Elab.Term

/- Read the combinational ASCII AIGER subset written by Yosys -ascii -symbols.
   Build shared Lean expressions directly so the proof has no free gate values
   or extra assumptions about gate equations. The reader and wiring are trusted. -/

open Lean Elab Term

private def number (s : String) : TermElabM Nat := do
  let some n := s.toNat? | throwError "invalid AIGER number {s}"
  return n

-- Variable zero is false. An odd literal inverts the referenced variable.
private def literal (wires : Array Expr) (s : String) : TermElabM Expr := do
  let k ← number s
  let some x := wires[k / 2]? | throwError "undefined AIGER literal {k}"
  return if k % 2 == 1 then mkApp (Lean.mkConst ``Bool.not) x else x

private def bitName (name : Name) (width i : Nat) : String :=
  if width == 1 then name.toString else s!"{name}[{i}]"

elab "aag% " path:str " [" args:ident,* "]" " returns " port:ident ":" bits:num : term => do
  let text ← IO.FS.readFile path.getString
  let lines := (text.trimAsciiEnd.toString.splitOn "\n").toArray
  let ["aag", maxId, inputs, "0", outputs, gates] := lines[0]!.splitOn " "
    | throwError "expected a combinational AAG header"
  let ni ← number inputs
  let no ← number outputs
  let ng ← number gates
  let stop := 1 + ni + no + ng
  unless ni + ng == (← number maxId) && no == bits.getNat && no > 0 && stop ≤ lines.size do
    throwError "invalid AAG dimensions"

  -- Yosys sorts symbol lines lexically, so i10 may appear before i2.
  let mut symbols : Std.HashMap String String := {}
  for line in lines[stop:] do
    if line == "c" then break
    let [key, name] := line.splitOn " " | throwError "malformed AAG symbol"
    if symbols.contains key then throwError "duplicate AAG symbol {key}"
    symbols := symbols.insert key name
  unless symbols.size == ni + no do throwError "wrong number of AAG symbols"

  -- Require a bijection between the declared input bits and the Lean binders.
  let mut ports : Std.HashMap String Expr := {}
  for arg in args.getElems do
    let x ← elabTerm arg none
    let type ← Meta.inferType x
    unless x.isFVar && type.isAppOfArity ``BitVec 1 do throwError "expected a BitVec variable"
    let some width ← Meta.getNatValue? type.appArg! | throwError "expected a static width"
    if width == 0 then throwError "zero-width input"
    for j in [:width] do
      let name := bitName arg.getId width j
      if ports.contains name then throwError "duplicate Lean input {name}"
      ports := ports.insert name (mkApp3 (Lean.mkConst ``BitVec.getLsbD) (mkNatLit width) x (mkNatLit j))

  let mut wires := #[Lean.mkConst ``Bool.false]
  for i in [:ni] do
    unless (← number lines[1 + i]!) == 2 * wires.size do throwError "noncanonical AAG input"
    let some name := symbols[s!"i{i}"]? | throwError "missing AAG input i{i}"
    let some x := ports[name]? | throwError "unexpected or repeated AAG input {name}"
    wires := wires.push x
    ports := ports.erase name
  unless ports.isEmpty do throwError "incomplete AAG inputs"

  -- Dense, topological numbering makes cycles and duplicate drivers impossible.
  for line in lines[1 + ni + no:stop] do
    let [lhs, a, b] := line.splitOn " " | throwError "malformed AAG gate"
    unless (← number lhs) == 2 * wires.size do throwError "noncanonical AAG gate"
    wires := wires.push (mkApp2 (Lean.mkConst ``Bool.and) (← literal wires a) (← literal wires b))

  -- A single named output vector is stored least-significant bit first.
  let mut result := Lean.mkConst ``Bool.false
  for width in [:no] do
    let i := no - 1 - width
    unless symbols[s!"o{i}"]? == some (bitName port.getId no i) do throwError "bad AAG output o{i}"
    let next := mkApp (Lean.mkConst ``BitVec.ofBool) (← literal wires lines[1 + ni + i]!)
    result := if width == 0 then next else
      mkApp4 (Lean.mkConst ``BitVec.append) (mkNatLit width) (mkNatLit 1) result next
  return result
