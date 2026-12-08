#!/usr/bin/env bash
set -euo pipefail
umask 077

here=$(cd "$(dirname "$0")" && pwd -P)
repo=$(realpath -e "${1:?Exact ComfyArt checkout}")
source=$(realpath -e "${2:?Frozen M21 MP4}")
out=$(realpath -m "${3:?New evidence directory}")
host=$(realpath -e "${COMFYUI_HOST_TREE:-/workspace/.comfyart-runtime/ComfyUI}")
host_python=${COMFYUI_HOST_PYTHON:-/workspace/.comfyart-runtime/venv/bin/python}
qa_python=${M21_QA_PYTHON:-/workspace/.comfyart-test/bin/python}
extra=${M21_QA_PYTHONPATH:-/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages}
[[ $# == 3 && ! -e "$out" && "$out" != "$repo/"* ]]
export GIT_NO_LAZY_FETCH=1
[[ $(git -C "$repo" rev-parse HEAD) == 04bfb86f4f0fe1c1bc99165ebdd3dabf50a78043 ]]
[[ $(git -C "$repo" rev-parse 'HEAD^{tree}') == 37593f4aeedb3994ef87199058eb25279e888e49 ]]
[[ $(git -C "$host" rev-parse HEAD) == 63be2f9b82ad0dac88a7ceaa28a9cf3154125a18 ]]
git -C "$host" diff --quiet HEAD -- server.py
git -C "$repo" diff --quiet && git -C "$repo" diff --cached --quiet
printf '%s  %s\n' cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb "$source" | sha256sum -c --status

tmp=$(mktemp -d /tmp/ca-m21-upload-id.XXXXXX)
pid=
cleanup() {
  if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi
  rm -r -- "$tmp"
}
trap cleanup EXIT
mkdir -p "$out" "$tmp/host/"{input,output,temp,user} "$tmp/web"
cc -shared -fPIC "$here/loopback.c" -o "$tmp/loopback.so" -ldl
ffmpeg -nostdin -loglevel error -f lavfi -i 'color=c=blue:s=160x160:r=30:d=5.06' \
  -an -c:v mpeg4 "$tmp/alternate.mp4"
port=$("$host_python" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
url="http://127.0.0.1:$port"
receipt="$out/upload-identity.json"

cd "$host"
env -i PATH="$PATH" PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD="$tmp/loopback.so" \
  "$host_python" main.py --cpu --offline --disable-assets --disable-all-custom-nodes --disable-auto-launch \
  --listen 127.0.0.1 --port "$port" --base-directory "$tmp/host" --input-directory "$tmp/host/input" \
  --output-directory "$tmp/host/output" --temp-directory "$tmp/host/temp" --user-directory "$tmp/host/user" \
  --front-end-root "$tmp/web" > "$out/host.log" 2>&1 &
pid=$!
ready=0
for attempt in $(seq 1 40); do
  if curl -fsS --noproxy '*' --max-time 2 "$url/api/system_stats" >/dev/null 2>&1; then ready=1; break; fi
  kill -0 "$pid" || { tail -45 "$out/host.log"; exit 1; }
  sleep 0.5
done
[[ "$ready" == 1 ]] || { tail -45 "$out/host.log"; exit 1; }

env -i PATH="$PATH" LD_PRELOAD="$tmp/loopback.so" QA_HOST="$url" QA_WORK="$tmp" \
  M21_SOURCE="$source" UPLOAD_RECEIPT="$receipt" "$host_python" "$here/audit_uploads.py"
cd "$repo"
env -i PATH="$PATH" GATE=1 COMFYART_SKIP_KEY_CHECK=1 \
  LD_PRELOAD="$tmp/loopback.so" PYTHONDONTWRITEBYTECODE=1 UPLOAD_RECEIPT="$receipt" HOST_UPLOAD_DIR="$tmp/host/input" \
  PYTHONPATH="$repo/tests:$repo:$repo/..:$here:$extra" "$qa_python" -m pytest \
  -c "$repo/pyproject.toml" -p conftest -q -p no:cacheprovider --tb=short --basetemp="$tmp/pytest" \
  --junitxml="$out/transport.xml" "$here/test_upload_identity.py" 2>&1 | tee "$out/transport.log"
env -i PATH="$PATH" GATE=1 COMFYART_SKIP_KEY_CHECK=1 LD_PRELOAD="$tmp/loopback.so" PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="$repo:$repo/..:$extra" "$qa_python" -m pytest \
  -c "$repo/pyproject.toml" -q -p no:cacheprovider --tb=short --basetemp="$tmp/compat-pytest" \
  --junitxml="$out/compatibility.xml" "$repo/tests/test_reference_video_1098.py" 2>&1 | tee "$out/compatibility.log"
