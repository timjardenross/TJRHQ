"""Prompt-injection triage classifier worker. Runs ONLY under the pinned environment /opt/llmsec-clf/venv (onnxruntime, tokenizers, numpy: no torch).
JSON lines on stdin and stdout, one reply per request. It loads protectai/deberta-v3-base-prompt-injection-v2 (Apache-2.0, revision 90c9989b), refuses to
start unless the model and tokenizer files match their pinned sha256, and scores overlapping 64-token windows. It never returns text: only character offsets and scores.

    request  {"texts": ["...", ...], "threshold": 0.5}
    reply    {"results": [{"max": 0.97, "windows": [[start_char, end_char, score], ...]}, ...]}   (windows at or above the threshold only)
    ping     {"ping": true} -> {"ok": true, "model_sha": "...", "tokenizer_sha": "..."}"""
import hashlib
import json
import os
import sys
import time

MODEL_DIR = os.environ.get("LLMSEC_CLF_MODEL_DIR", "/opt/llmsec-clf/models/pi-v2")
MODEL_SHA = "f0ea7f239f765aedbde7c9e163a7cb38a79c5b8853d3f76db5152172047b228c"  # gitleaks:allow (sha256 of a public model file)
TOKENIZER_SHA = "752fe5f0d5678ad563e1bd2ecc1ddf7a3ba7e2024d0ac1dba1a72975e26dff2f"  # gitleaks:allow (sha256 of a public model file)
WINDOW, STRIDE, BATCH, CLS, SEP = 64, 40, 16, 1, 2


def _sha(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load():
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    model, tokenizer = os.path.join(MODEL_DIR, "model.onnx"), os.path.join(MODEL_DIR, "tokenizer.json")
    if _sha(model) != MODEL_SHA or _sha(tokenizer) != TOKENIZER_SHA:
        raise SystemExit("classifier files do not match their pinned sha256; refusing to start")
    options = ort.SessionOptions()
    options.intra_op_num_threads, options.inter_op_num_threads = 4, 1
    session = ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
    tok = Tokenizer.from_file(tokenizer)
    tok.no_truncation()
    tok.no_padding()
    return np, session, tok


def score(np, session, tok, text: str, threshold: float) -> dict:
    enc = tok.encode(text, add_special_tokens=False)
    ids, offsets = enc.ids, enc.offsets
    spans, wins, start = [], [], 0
    while ids and start < len(ids):
        piece = ids[start:start + WINDOW]
        wins.append([CLS, *piece, SEP])
        spans.append((offsets[start][0], offsets[min(start + WINDOW, len(ids)) - 1][1]))
        if start + WINDOW >= len(ids):
            break
        start += STRIDE
    flagged, top = [], 0.0
    for i in range(0, len(wins), BATCH):
        chunk = wins[i:i + BATCH]
        length = max(len(w) for w in chunk)
        batch = np.zeros((len(chunk), length), dtype=np.int64)
        mask = np.zeros((len(chunk), length), dtype=np.int64)
        for j, w in enumerate(chunk):
            batch[j, :len(w)] = w
            mask[j, :len(w)] = 1
        logits = session.run(None, {"input_ids": batch, "attention_mask": mask})[0]
        exp = np.exp(logits - logits.max(axis=1, keepdims=True))
        probs = (exp[:, 1] / exp.sum(axis=1)).tolist()
        for k, p in enumerate(probs):
            top = max(top, p)
            if p >= threshold:
                flagged.append([spans[i + k][0], spans[i + k][1], round(p, 4)])
    return {"max": round(top, 4), "windows": flagged}


def main() -> int:
    try:
        os.nice(10)
    except OSError:
        pass
    np, session, tok = load()
    reply = os.fdopen(os.dup(1), "w", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            request = json.loads(line)
            if request.get("ping"):
                result = {"ok": True, "model_sha": MODEL_SHA, "tokenizer_sha": TOKENIZER_SHA}
            else:
                started = time.monotonic()
                threshold = float(request.get("threshold", 0.5))
                result = {"results": [score(np, session, tok, str(t), threshold) for t in request["texts"]], "seconds": round(time.monotonic() - started, 2)}
        except Exception as exc:  # noqa: BLE001 - reported; the worker stays up for the next request
            result = {"error": f"{type(exc).__name__}: {exc}"}
        reply.write(json.dumps(result) + "\n")
        reply.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
