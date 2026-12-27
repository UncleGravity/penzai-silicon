#!/bin/bash
set -euo pipefail
W=${1:?Provide the prepared scratch directory}
: "${VIVADO_HOST:?Set VIVADO_HOST to your own Windows VM}"
vm_dir=$(cat "$W/vm-dir.txt")
[[ $vm_dir =~ ^sh4_[0-9_]+$ ]]
opts=(-o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10)
if [[ -n "${SHOHIN_SSH_IDENTITY:-}" ]]; then
  opts+=(-o IdentityAgent=none -o IdentitiesOnly=yes -i "$SHOHIN_SSH_IDENTITY")
fi
for profile in bringup centered; do
  mkdir -p "$W/reports/$profile"
  scp "${opts[@]}" "$VIVADO_HOST:$vm_dir/$profile/*" "$W/reports/$profile/"
done
