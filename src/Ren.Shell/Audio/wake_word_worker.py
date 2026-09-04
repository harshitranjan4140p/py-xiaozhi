"""Minimal stdin/stdout sherpa-onnx worker used by Ren Shell.

Protocol: stdin is a sequence of uint32 little-endian lengths followed by
16-bit little-endian mono PCM. Stdout contains one JSON object per line.
Raw audio is processed in memory and is never written to disk.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys

import numpy as np
import sherpa_onnx


def _read_exact(size: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = size
    while remaining:
        chunk = sys.stdin.buffer.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _emit(payload: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--keywords", required=True)
    parser.add_argument("--threshold", type=float, default=0.20)
    parser.add_argument("--score", type=float, default=1.8)
    args = parser.parse_args()

    model = args.model_dir
    spotter = sherpa_onnx.KeywordSpotter(
        tokens=f"{model}/tokens.txt",
        encoder=f"{model}/encoder.onnx",
        decoder=f"{model}/decoder.onnx",
        joiner=f"{model}/joiner.onnx",
        keywords_file=args.keywords,
        num_threads=2,
        sample_rate=16000,
        feature_dim=80,
        max_active_paths=4,
        keywords_score=args.score,
        keywords_threshold=args.threshold,
        num_trailing_blanks=1,
        provider="cpu",
    )
    stream = spotter.create_stream()
    _emit({"type": "ready", "provider": "sherpa-onnx", "sample_rate": 16000})

    while True:
        header = _read_exact(4)
        if header is None:
            return 0
        (length,) = struct.unpack("<I", header)
        if length == 0:
            return 0
        if length > 16000 * 2 * 5:
            _emit({"type": "error", "message": "audio frame exceeds five seconds"})
            return 2
        payload = _read_exact(length)
        if payload is None:
            return 0
        samples = np.frombuffer(payload, dtype="<i2").astype(np.float32) / 32768.0
        stream.accept_waveform(16000, samples)
        while spotter.is_ready(stream):
            spotter.decode_stream(stream)
        result = spotter.get_result(stream)
        keyword = (
            str(result).strip()
            if isinstance(result, str)
            else str(getattr(result, "keyword", "") or "").strip()
        )
        if keyword:
            _emit({"type": "detected", "keyword": keyword})
            spotter.reset_stream(stream)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        _emit({"type": "error", "message": str(exc)[:500]})
        raise
