#!/usr/bin/env bash
# Install the classifier used by core/security/injection_triage.py: pinned model revision, hash-locked venv, root-owned read-only files, sha256 manifest.
# Run as root. Nothing is fetched except the pinned revision of the model files and the hash-locked wheels; the worker re-verifies both hashes at every start.
set -euo pipefail
REV=90c9989b1a342275dd0d1a95aad283c04e075671
MODEL_SHA=f0ea7f239f765aedbde7c9e163a7cb38a79c5b8853d3f76db5152172047b228c
TOK_SHA=752fe5f0d5678ad563e1bd2ecc1ddf7a3ba7e2024d0ac1dba1a72975e26dff2f
ROOT=/opt/llmsec-clf
HERE="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$ROOT/models/pi-v2" "$ROOT/build/wheels"
python3 -m venv "$ROOT/venv"
"$ROOT/venv/bin/pip" download --require-hashes --no-deps -r "$HERE/core/security/llmsec_clf/requirements.lock" -d "$ROOT/build/wheels"
"$ROOT/venv/bin/pip" install --require-hashes --no-deps --no-index --find-links "$ROOT/build/wheels" -r "$HERE/core/security/llmsec_clf/requirements.lock"
base="https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2/resolve/$REV"
[ -f "$ROOT/models/pi-v2/model.onnx" ] || curl -fsSL "$base/onnx/model.onnx" -o "$ROOT/models/pi-v2/model.onnx"
[ -f "$ROOT/models/pi-v2/tokenizer.json" ] || curl -fsSL "$base/tokenizer.json" -o "$ROOT/models/pi-v2/tokenizer.json"
echo "$MODEL_SHA  $ROOT/models/pi-v2/model.onnx" | sha256sum -c -
echo "$TOK_SHA  $ROOT/models/pi-v2/tokenizer.json" | sha256sum -c -
(cd "$ROOT" && find models venv/bin/python* -type f -exec sha256sum {} + > MANIFEST.sha256)
chown -R root:root "$ROOT"; chmod -R a-w,a+rX "$ROOT"
echo "installed; manifest $ROOT/MANIFEST.sha256"
