#!/usr/bin/env bash
# Run inside the Debian guest as its normal user, from a reviewed Genesis checkout.
set -euo pipefail

if (( EUID == 0 )); then
  echo 'Run as the normal Genesis user, not root.' >&2
  exit 1
fi
if [[ $# != 0 && ( $# != 1 || $1 != --check ) ]]; then
  echo 'Usage: bash scripts/qemu/install-genesis-debian.sh [--check]' >&2
  exit 2
fi

checkout=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
venv="$HOME/.local/share/genesis/venv"
bin="$HOME/.local/bin"

check_workspace() {
  if "$venv/bin/python" - <<'PY'
import asyncio
import tempfile
from pathlib import Path
from genesis.tools.workspace import Workspace

async def check():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "fixture.txt").write_text("First Boot sandbox probe", encoding="utf-8")
        data = await asyncio.wait_for(Workspace(root, ()).execute("read_file", "fixture.txt"), 5)
        if data.get("text") != "First Boot sandbox probe":
            raise RuntimeError("Unexpected reader output")

try:
    asyncio.run(check())
except (OSError, ValueError, TimeoutError, RuntimeError):
    raise SystemExit(1) from None
PY
  then
    echo 'PASS: Bubblewrap workspace reader works as this unprivileged user.'
  else
    echo 'Workspace reader unavailable; chat still works. Leave GENESIS_WORKSPACE unset.'
  fi
}

if [[ ${1:-} == --check ]]; then
  [[ -x "$venv/bin/python" ]] || { echo 'Install Genesis first.' >&2; exit 1; }
  check_workspace
  exit 0
fi

for dependency in python3 git tmux; do
  command -v "$dependency" >/dev/null || {
    echo "Missing $dependency: install the Debian guest dependencies listed in FIRST_BOOT.md." >&2
    exit 1
  }
done

umask 077
mkdir -p -- "$(dirname -- "$venv")" "$bin"
for name in genesis genesis-contact; do
  target="$bin/$name"
  if [[ -e "$target" || -L "$target" ]]; then
    [[ -L "$target" && $(readlink -- "$target") == "$venv/bin/$name" ]] || {
      echo "Refusing to overwrite $target" >&2
      exit 1
    }
  fi
done
python3 -m venv "$venv"
"$venv/bin/python" -m pip install "$checkout[oauth]"
for name in genesis genesis-contact; do
  [[ -L "$bin/$name" ]] || ln -s -- "$venv/bin/$name" "$bin/$name"
done
check_workspace
echo "Run: $bin/genesis"
