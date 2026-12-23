-- SPDX-License-Identifier: Apache-2.0
import Policy

/- The two supported handoffs for a single 64-wide hidden tile. The host
   reads Y, requantizes and writes X and Sx. In the resident variant the
   first WAIT publishes those same two buffers for the second projection. -/
namespace Chain

inductive Frame where
  | write (addr bytes : Nat)
  | read (addr bytes : Nat)
  | launch (flags dims : Nat)
  | wait

def Frame.line : Frame → String
  | .write a n => s!"WRITE {a} {n}"
  | .read a n => s!"READ {a} {n}"
  | .launch flags dims => s!"RUN {flags} {dims} 0 0 0 0 0 0"
  | .wait => "WAIT"

def Frame.valid : Frame → Bool
  | .write a n | .read a n => access (BitVec.ofNat 32 a) (BitVec.ofNat 32 n) 0 0 0 == 0
  | .launch f d => runBad (BitVec.ofNat 256 (d * 2^32 + f)) == 0
  | .wait => true

-- V3 uses a 16-byte header, 5-byte status frames and a 4-byte payload CRC.
def Frame.bytes : Frame → Nat
  | .write _ n => 16 + 5 + n + 4 + 5
  | .read _ n => 16 + 5 + n + 4
  | .launch _ _ => 16 + 5 + 32 + 4 + 5
  | .wait => 16 + 5 + 5

def plan (m n k : Nat) (resident : Bool) : List Frame :=
  let first := 4 + 256
  let sherrySilu := first + 2 * 512 + 65536
  let q2Bank1 := first + 512 + 16384
  let requant := if resident then 131072 else 0
  [.write 0 (10*k), .write 10240 (2*k), .write 8192 (m*k), .write 10752 (m*k/16),
   .launch (sherrySilu + requant) (k*65536 + 64*256 + m), .wait] ++
  (if resident then [] else [.read 12288 (256*m), .write 8192 (64*m), .write 10752 (4*m)]) ++
  [.write 4096 (16*n), .write 10240 (2*n),
   .launch q2Bank1 (64*65536 + n*256 + m), .wait, .read 12288 (4*m*n)]

theorem wireSavings (m n k : Nat) :
    ((plan m n k false).map Frame.bytes).sum =
    ((plan m n k true).map Frame.bytes).sum + 324*m + 85 := by
  simp [plan, Frame.bytes]
  omega

def check (text : String) : Except String Nat := do
  let mut pending : List Frame := []
  let mut count := 0
  for line in text.trimAsciiEnd.toString.splitOn "\n" do
    match pending with
    | f :: fs =>
      unless line == f.line do throw s!"expected {f.line}, got {line}"
      unless f.valid do throw s!"invalid access or descriptor in {line}"
      pending := fs
    | [] =>
      let "CHAIN" :: fields := line.splitOn " " | throw s!"expected CHAIN, got {line}"
      let some [m,n,k,path,bytes] := fields.mapM String.toNat? | throw "invalid CHAIN"
      unless 1 ≤ m && m ≤ 16 && (n == 32 || n == 64) && 64 ≤ k && k ≤ 256 &&
             k % 64 == 0 && m*k ≤ 2048 && path ≤ 1 do throw "invalid chain shape or path"
      pending := plan m n k (path == 1)
      unless (pending.map Frame.bytes).sum == bytes do throw "wrong wire byte count"
      count := count + 1
  unless count > 0 && pending.isEmpty do throw "incomplete chain"
  return count

end Chain

def main (args : List String) : IO UInt32 := do
  let [path] := args | return 1
  match Chain.check (← IO.FS.readFile path) with
  | .ok n => IO.println s!"{n} chain traces checked"; return 0
  | .error e => IO.eprintln e; return 1
