#!/usr/bin/env bash
set -u
T0=$(date +%s); STEP=0; FAIL=0
step(){ STEP=$((STEP+1)); echo "== step $STEP: $*"; }
run(){ "$@" > /tmp/acc-out.txt 2>&1; rc=$?; tail -4 /tmp/acc-out.txt; if [ $rc -ne 0 ]; then echo "FAIL rc=$rc: $*"; FAIL=$((FAIL+1)); fi; return $rc; }
ROOT=$(mktemp -d /tmp/neugi-newuser-XXXXXX); echo "clean dir: $ROOT"
export NEUGI_BIN_DIR="$ROOT/bin" HOME="$ROOT/home"; mkdir -p "$HOME"
SRC="${NEUGI_SRC:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
step "install (docs §1)"; run bash -c "cd $SRC && bash install.sh"
export PATH="$NEUGI_BIN_DIR:$PATH"
step "doctor"; run neugi-mothership doctor
step "init+doctor config"; run bash -c "cd $ROOT && neugi-mothership init && neugi-mothership doctor --config neugi-mothership.json"
step "first-run copy+git (docs §3)"; run bash -c "cp -r $SRC/examples/first-run $ROOT/first-run && cd $ROOT/first-run && git init -q -b main && git add -A && git -c user.name=you -c user.email=you@example.com commit -qm init"
step "fix offline mock-plan, approve via stdin"; printf 'y\n' | neugi-mothership fix --repo "$ROOT/first-run" --task "Fix the add bug" --allow-prefix src/ --test-cmd "unit=python3 -m unittest discover -s tests" --mock-plan "$ROOT/first-run/plan.json" --export "$ROOT/first-run-export" > /tmp/acc-fix.txt 2>&1; rc=$?; tail -8 /tmp/acc-fix.txt; [ $rc -ne 0 ] && FAIL=$((FAIL+1)); echo "fix rc=$rc"
step "verify fix applied + export"; grep -q "return a + b" "$ROOT/first-run/src/calc.py" && echo "calc fixed: yes" || { echo "calc fixed: NO"; FAIL=$((FAIL+1)); }; ls "$ROOT/first-run-export"
step "ingest own folder text+image+audio (docs §4)"; mkdir -p "$ROOT/mine"; printf '# Notes\nDECISION ship = friday (approved, current)\n' > "$ROOT/mine/notes.md"; printf 'PNGDATA' > "$ROOT/mine/board.png"; printf '[IMG-01:R1] whiteboard ship friday' > "$ROOT/mine/board.png.transcript.txt"; printf 'WAVDATA' > "$ROOT/mine/voice.wav"
run neugi-mothership ingest "$ROOT/mine"
step "scan"; run neugi-mothership scan --repo "$ROOT/mine"
step "memory/evolve observability"; run neugi-mothership evolve heartbeat; run neugi-mothership memory list
step "error path human"; neugi-mothership ingest "$ROOT/nope" > /tmp/acc-err.txt 2>&1; echo "rc=$?"; cat /tmp/acc-err.txt
echo "RESULT steps=$STEP failures=$FAIL elapsed=$(( $(date +%s)-T0 ))s dir=$ROOT"
