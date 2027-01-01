import argparse
import json
import os
from pathlib import Path

from faster_whisper import WhisperModel


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("--output")
    parser.add_argument("--model", default="small")
    parser.add_argument("--language", default="en")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute_type", default="int8")

    args = parser.parse_args()

    # A cached model should work even when the network or proxy is unavailable.
    options = dict(device=args.device, compute_type=args.compute_type)
    try:
        model = WhisperModel(args.model, local_files_only=True, **options)
    except OSError:
        if os.environ.get("HF_HUB_OFFLINE") == "1":
            raise
        model = WhisperModel(args.model, **options)

    segments_iter, info = model.transcribe(
        args.input,
        language=None if args.language == "auto" else args.language,
        word_timestamps=True,
    )

    segments = []
    for seg in segments_iter:
        words = []
        if seg.words:
            for w in seg.words:
                words.append({
                    "word": w.word,
                    "start": float(w.start),
                    "end": float(w.end),
                })
                probability = getattr(w, "probability", None)
                if probability is not None and 0 <= probability <= 1:
                    words[-1]["whisper_probability"] = float(probability)

        segments.append({
            "start": float(seg.start),
            "end": float(seg.end),
            "text": seg.text,
            "words": words,
        })

    result = {
        "segments": segments,
        "language": info.language if info else args.language,
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
