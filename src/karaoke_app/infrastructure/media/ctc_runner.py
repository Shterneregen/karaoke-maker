"""Word alignment worker. Run with the selected ML runtime."""
import json
import sys
from pathlib import Path

import torch
import torchaudio


def russian_files():
    repo = "jonatasgrosman/wav2vec2-large-xlsr-53-russian"
    # The safetensors conversion and its original vocabulary live in separate snapshots.
    base = "2329100508896c6d9b157019803ab5601e6f3406"
    weights = "ab9492f472b7de03e79117b4187ed7bf385af3e1"
    return [(repo, "config.json", base), (repo, "vocab.json", base), (repo, "model.safetensors", weights)]


def russian_model():
    from huggingface_hub import hf_hub_download
    from safetensors.torch import load_file
    from transformers import Wav2Vec2Config, Wav2Vec2ForCTC

    config, vocab, weights = [hf_hub_download(repo, name, revision=revision)
                              for repo, name, revision in russian_files()]
    state = load_file(weights)
    model = Wav2Vec2ForCTC(Wav2Vec2Config.from_json_file(config))
    # PyTorch 2.1 uses parametrizations for the convolution's weight normalization.
    if any("conv.parametrizations.weight" in key for key in model.state_dict()):
        state = {key.replace("conv.weight_g", "conv.parametrizations.weight.original0")
                    .replace("conv.weight_v", "conv.parametrizations.weight.original1"): value
                 for key, value in state.items()}
    model.load_state_dict(state)
    return model, json.loads(Path(vocab).read_bytes())


def emissions(model, audio, device):
    model.to(device).eval()
    chunks = []
    # 20-second windows, two seconds of context on each side, 320 samples per frame.
    with torch.inference_mode():
        for offset in range(0, len(audio), 320000):
            left = max(0, offset - 32000)
            chunk = audio[left:offset + 352000]
            if len(chunk) < 400:
                continue
            batch = ((chunk - chunk.mean()) / (chunk.std() + 1e-6))[None].to(device)
            logits = model(batch)[0][0]
            first = (offset - left) // 320
            chunks.append(logits[first:first + 1000].cpu())
    return torch.cat(chunks).log_softmax(-1)


def language_bundle(language):
    name = "WAV2VEC2_ASR_BASE_960H" if language == "en" else f"VOXPOPULI_ASR_BASE_10K_{language.upper()}"
    return getattr(torchaudio.pipelines, name)


def align(path, words, language, device, *, characters=False):
    if language == "ru":
        model, vocab = russian_model()
    elif language in ("en", "de", "es", "fr", "it"):
        bundle = language_bundle(language)
        model = bundle.get_model()
        vocab = {s.lower(): i for i, s in enumerate(bundle.get_labels())}
    else:
        raise ValueError("Unsupported CTC language")
    audio, rate = torchaudio.load(path)
    signal = torchaudio.functional.resample(audio.mean(0), rate, 16000)
    tokens, spans = [], []
    for word in words:
        letters = [vocab[c] for c in word.lower() if c.isalpha() and c in vocab]
        if not letters:
            spans.append(None)
            continue
        if tokens:
            tokens.append(vocab["|"])
        start = len(tokens)
        tokens.extend(letters)
        spans.append((start, len(tokens)))
    if not tokens or spans.count(None) > len(words) * .2:
        raise ValueError("Too many words outside the model vocabulary")
    if len(tokens) * (len(signal) // 320) > 100_000_000:
        raise ValueError("Recording too long for a single CTC alignment")
    scores = emissions(model, signal, device)
    path, probs = torchaudio.functional.forced_align(scores[None], torch.tensor([tokens], dtype=torch.int32))
    matches = torchaudio.functional.merge_tokens(path[0], probs[0].exp())
    if len(matches) != len(tokens):
        raise ValueError("Incomplete CTC alignment")

    def letter_score(match):
        # Normalizing nearly silent clips can make noise look like a confident letter.
        start, end = match.start * 320, match.end * 320
        window = signal[max(0, start-640):end+640]
        return float(match.score) if window.abs().max().item() >= .001 else 0.

    if characters:
        # Preserve the CTC word separators. Syllables must not introduce extra silence tokens.
        result = []
        for word, span in zip(words, spans):
            if not span or span[1]-span[0] != sum(c.isalpha() for c in word.lower()):
                result.append([])
                continue
            row = []
            for match in matches[span[0]:span[1]]:
                row.append([match.start * .02, match.end * .02, letter_score(match)])
            result.append(row)
        return result

    # Split the preceding interval for punctuation, numbers and out-of-vocabulary words.
    duration = len(signal) / 16000
    starts = [matches[s[0]].start * .02 if s else None for s in spans]
    starts.append(duration)
    previous = -1
    for i, time in enumerate(starts):
        if time is None:
            continue
        if previous < 0:
            left = max(0, time - i * .15)
            step = (time - left) / max(i, 1)
        else:
            left = starts[previous]
            step = (time - left) / (i - previous)
        for j in range(previous + 1, i):
            starts[j] = left + step * (j - max(0, previous))
        previous = i
    result = []
    for i, span in enumerate(spans):
        start = max(starts[i], result[-1][1] if result else 0)
        end = matches[span[1] - 1].end * .02 if span else start + .15
        following = starts[i + 1]
        stop = following if following - end < .55 else end + .18
        result.append([round(start, 3), round(min(duration, max(start + .065, stop)), 3)])
        if span and span[1] - span[0] == sum(c.isalpha() for c in words[i].lower()):
            letters = matches[span[0]:span[1]]
            result[-1].append(sum(map(letter_score, letters)) / len(letters))
    return result


if __name__ == "__main__":
    audio_path, request, output, lang, device, *options = sys.argv[1:]
    times = align(audio_path, json.loads(Path(request).read_bytes()), lang, device,
                  characters="--characters" in options)
    Path(output).write_text(json.dumps(times), encoding="utf-8")
