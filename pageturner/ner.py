"""Finding names of people, places and organisations in page text, on this computer.

A small multilingual language model (run by onnxruntime, as the fast reader is) labels the words of each line. It is
installed by tools/get_language_models.py. Lines are read one at a time, because the lines of an awkward page are not
always in reading order. Text in capitals (signals, headings) is shown to the model in ordinary capitals, which is
what it was taught on; positions still refer to the text as it was read.
"""
import json
import re
from pathlib import Path

import numpy as np

KINDS = {"PER": "person", "LOC": "place", "ORG": "org"}
MIN_SCORE = 0.6              # the model's certainty, below which a name is ignored
MAX_TOKENS = 192
_CAPS = re.compile(r"[^\W\d_]{4,}")


def soften(text):
    """Words of four or more capitals as Capitalised ("GERMAN" -> "German"), if the line is mostly capitals. The length
    never changes."""
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 5 or sum(c.isupper() for c in letters) < 0.7 * len(letters):
        return text
    out = _CAPS.sub(lambda m: m.group()[0] + m.group()[1:].lower(), text)
    return out if len(out) == len(text) else text


class NameFinder:
    def __init__(self, folder, threads=2):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        folder = Path(folder)
        labels = json.loads((folder / "config.json").read_text(encoding="utf-8"))["id2label"]
        self.labels = [labels[str(i)] for i in range(len(labels))]
        self.tok = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tok.enable_truncation(MAX_TOKENS)
        self.tok.enable_padding()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        self.net = ort.InferenceSession(str(folder / "model_quantized.onnx"), opts, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.net.get_inputs()}

    def find(self, texts, batch=16):
        """For each text: [(kind, start, end, score)] in order."""
        out = [[] for _ in texts]
        todo = sorted((i for i, t in enumerate(texts) if sum(c.isalpha() for c in t) >= 3), key=lambda i: len(texts[i]))
        for k in range(0, len(todo), batch):
            part = todo[k:k + batch]
            enc = self.tok.encode_batch([soften(texts[i]) for i in part])
            feed = {"input_ids": np.array([e.ids for e in enc], np.int64),
                    "attention_mask": np.array([e.attention_mask for e in enc], np.int64)}
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
            logits = self.net.run(None, feed)[0]
            p = np.exp(logits - logits.max(-1, keepdims=True))
            p /= p.sum(-1, keepdims=True)
            for i, e, probs in zip(part, enc, p):
                out[i] = self._spans(texts[i], e, probs)
        return out

    def _spans(self, text, enc, probs):
        """Whole words, each with the label of its first piece; neighbouring words of one kind are one name."""
        words = []                                      # [kind, begins, start, end, score]
        for t, (word, (a, b)) in enumerate(zip(enc.word_ids, enc.offsets)):
            if word is None or a == b:
                continue
            if words and words[-1][5] == word:
                words[-1][3] = b
                continue
            j = int(probs[t].argmax())
            tag = self.labels[j]
            words.append([KINDS.get(tag[2:]), tag[:1] == "B", a, b, float(probs[t][j]), word])
        out = []
        for kind, begins, a, b, score, _w in words:
            if kind is None:
                continue
            gap = text[out[-1][2]:a] if out else ""
            if out and out[-1][0] == kind and not begins and re.fullmatch(r"[\s.\-'’/&]*", gap):
                out[-1][2] = b
                out[-1][3].append(score)
            else:
                out.append([kind, a, b, [score]])
        return [(k, a, b, round(sum(s) / len(s), 3)) for k, a, b, s in out if sum(s) / len(s) >= MIN_SCORE]
