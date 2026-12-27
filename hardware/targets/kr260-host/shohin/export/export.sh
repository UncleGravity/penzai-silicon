#!/bin/bash
# Only for an already trusted Windows Vivado host using OpenSSH and cmd.exe.
set -euo pipefail
recipe=$(cd "$(dirname "$0")" && pwd)
W=${1:?Provide the prepared scratch directory}
: "${VIVADO_HOST:?Set VIVADO_HOST to your own Windows VM}"
vm_dir="sh4_$(date -u +%y%m%d_%H%M%S)"
opts=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)
if [[ -n "${PENZAI_SSH_IDENTITY:-}" ]]; then
  opts+=(-o IdentityAgent=none -o IdentitiesOnly=yes -i "$PENZAI_SSH_IDENTITY")
fi
cd "$W/vm"
printf '%s\n' "$vm_dir" > "$W/vm-dir.txt"
ssh "${opts[@]}" "$VIVADO_HOST" "mkdir $vm_dir"
scp "${opts[@]}" -r program.tcl program.bat bringup centered "$VIVADO_HOST:$vm_dir/"
ssh "${opts[@]}" "$VIVADO_HOST" "cd $vm_dir && powershell.exe -NoProfile -NonInteractive -Command \"Get-ChildItem -Recurse -File | ForEach-Object { (Get-FileHash -Algorithm SHA256 \$_.FullName).Hash.ToLowerInvariant() + '  ' + \$_.FullName.Substring((Get-Location).Path.Length+1) }\"" | tr -d '\r' | tr '\\' '/' | LC_ALL=C sort > "$W/remote.sha256"
diff "$W/expected.sha256" "$W/remote.sha256"
ssh "${opts[@]}" "$VIVADO_HOST" "cd $vm_dir && program.bat" > "$W/vivado.log" 2>&1
bash "$recipe/fetch.sh" "$W"
