"""Translating page text into English: French and German on this computer, other languages with DeepL if you set it up.

On this computer: the OPUS-MT models of the University of Helsinki (installed by language_models.py), about half a second a
sentence. DeepL: only when you press its button, only the text of that page, with your own key.
"""
import hashlib
import http.client
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

from pageturner import backup
from pageturner.deep_read import in_place
from pageturner.pages import replace_file
from pageturner.search import page_text

LANGUAGES = {"en": "English", "fr": "French", "de": "German", "it": "Italian"}
LOCAL = ("fr", "de")
MAX_TOKENS = 220
_COMMON = {
    "en": "the of and to in is was were that for with on at by be are from this not have has will it as which been",
    "fr": "le la les des du et est dans que qui une un pour par sur avec au aux ce cette sont été nous vous ne pas il elle",
    "de": "der die das und ist nicht mit den dem des ein eine von zu auf für im sich wurde werden sind auch bei nach als wird am",
    "it": "il lo gli della di che e è un una per con del dei sono nel alla da non si al le ha questo stato delle",
}
_COMMON = {k: set(v.split()) for k, v in _COMMON.items()}


def detect(text):
    """"en", "fr", "de", "it", or "" when there is too little to go on."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    counts = {k: sum(w in v for w in words) for k, v in _COMMON.items()}
    best = max(counts, key=counts.get)
    rest = max(v for k, v in counts.items() if k != best)
    return best if counts[best] >= 4 and counts[best] >= 0.08 * len(words) and counts[best] > 1.2 * rest else ""


def shown_text(pg):
    """The page's text as it is shown: with the deep read in place of what the fast reader made of the same lines."""
    out = ""
    for kind, idx in in_place(pg["ocr"], pg.get("deep")):
        if kind != "under":
            text = page_text([pg[kind]["lines"][i] for i in idx])[0]
            out += (" " if out and out.rstrip()[-1:] not in tuple(".!?:;") else "\n" if out else "") + text          # a sentence can go on in the next part
    return out


def same_text(a, b):
    return _key(a) == _key(b)


def segments(pg):
    """The page's text as paragraphs of sentences: [[sentence, ...], ...]."""
    out = []
    for para in shown_text(pg).split("\n"):
        # not after an abbreviation or a number ("Lt. Smith", "am 13. Dezember")
        parts = re.split(r"(?<=[^\W\d_]{3}[.!?])\s+(?=[A-ZÀ-Ž0-9])|(?<=[;])\s+", para.strip())
        parts = [p.strip() for p in parts if p.strip()]
        if parts:
            out.append(parts)
    return out


# ---------------------------------------------------------------- on this computer
class LocalTranslator:
    def __init__(self, folder, threads=0):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        folder = Path(folder)
        c = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        self.start, self.end = c["decoder_start_token_id"], c["eos_token_id"]
        self.shape = (1, c["decoder_attention_heads"], 0, c["d_model"] // c["decoder_attention_heads"])
        t = json.loads((folder / "tokenizer.json").read_text(encoding="utf-8"))
        t["normalizer"] = {"type": "NFKC"}                   # the file's own one is empty and does not load
        self.tok = Tokenizer.from_str(json.dumps(t))
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads or max(1, min(4, (os.cpu_count() or 4) // 2))
        self.enc = ort.InferenceSession(str(folder / "encoder_model_quantized.onnx"), opts, providers=["CPUExecutionProvider"])
        self.dec = ort.InferenceSession(str(folder / "decoder_model_merged_quantized.onnx"), opts, providers=["CPUExecutionProvider"])
        self.kept = [o.name for o in self.dec.get_outputs()][1:]

    def translate(self, text):
        ids = self.tok.encode(text).ids
        if len(ids) > MAX_TOKENS:                            # a very long run without a full stop: in halves
            words = text.split()
            if len(words) > 1:
                k = len(words) // 2
                return self.translate(" ".join(words[:k])) + " " + self.translate(" ".join(words[k:]))
            ids = ids[:MAX_TOKENS - 1] + [self.end]
        ids = np.array([ids], np.int64)
        mask = np.ones_like(ids)
        hidden = self.enc.run(None, {"input_ids": ids, "attention_mask": mask})[0]
        past = {n.replace("present", "past_key_values"): np.zeros(self.shape, np.float32) for n in self.kept}
        token, out = self.start, []
        for step in range(int(ids.shape[1] * 2 + 20)):
            r = self.dec.run(None, {"input_ids": np.array([[token]], np.int64), "encoder_attention_mask": mask,
                                    "encoder_hidden_states": hidden, "use_cache_branch": np.array([step > 0]), **past})
            score = r[0][0, -1]
            score[self.start] = -np.inf
            token = int(score.argmax())
            if token == self.end or (len(out) >= 12 and out[-6:] == out[-12:-6]):        # done, or stuck repeating
                break
            out.append(token)
            for name, value in zip(self.kept, r[1:]):
                if step == 0 or ".decoder." in name:         # the encoder's part does not change after the first step
                    past[name.replace("present", "past_key_values")] = value
        return self.tok.decode(out, skip_special_tokens=True).strip()


# ---------------------------------------------------------------- DeepL
class DeepLError(Exception):
    pass


def deepl(texts, key, url=None):
    """(translations, language found, e.g. "it"). Raises DeepLError with a reason to show."""
    if not re.fullmatch(r"[!-~]+", key):                     # it is sent in a header: printable letters and signs, no spaces
        raise DeepLError("The DeepL key does not look right. Check it in Settings, Entities and translation.")
    url = url or ("https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com") + "/v2/translate"
    out, found = [], ""
    for k in range(0, len(texts), 50):                       # the most DeepL takes at once
        body = json.dumps({"text": texts[k:k + 50], "target_lang": "EN-GB"}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Authorization": f"DeepL-Auth-Key {key}",
                                                              "Content-Type": "application/json", "User-Agent": "PageTurner"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                got = json.load(r)["translations"]
            out += [t["text"] for t in got]
            found = found or got[0].get("detected_source_language", "").lower()
        except urllib.error.HTTPError as e:
            raise DeepLError({403: "DeepL did not accept the key. Check it in Settings, Entities and translation.",
                              456: "This month's free DeepL allowance is used up.",
                              429: "DeepL is busy. Try again in a minute."}.get(e.code, f"DeepL answered with an error ({e.code}).")) from e
        except (OSError, http.client.HTTPException) as e:
            raise DeepLError(f"DeepL could not be reached ({e}).") from e
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:          # not what DeepL sends
            raise DeepLError("DeepL sent back an answer that could not be understood.") from e
    if len(out) != len(texts):
        raise DeepLError("DeepL sent back an incomplete answer.")
    return out, found


# ---------------------------------------------------------------- kept on disk
def _file(cfg, prefix, pg):
    return Path(cfg["base_dir"]) / "_translations" / prefix / f"{Path(pg['file']).stem}.json"


def _key(pg):
    return hashlib.sha1(shown_text(pg).encode("utf-8", "replace")).hexdigest()[:16]


def saved(cfg, prefix, pg):
    """{"by", "language", "paragraphs": [[[original, English], ...], ...], "left"}, or None if the page has not been translated.
    If its text was corrected or read again since, the sentences that are still the same keep their translation, the others have
    "" and are counted in "left"."""
    try:
        d = json.loads(_file(cfg, prefix, pg).read_text(encoding="utf-8"))
        if d["key"] == _key(pg):
            return {**d, "left": 0}
        known = {s: e for p in d["paragraphs"] for s, e in p if e}
        paras = [[[s, known.get(s, "")] for s in p] for p in segments(pg)]
        left = sum(not e for p in paras for _s, e in p)
        return {**d, "paragraphs": paras, "left": left} if any(e for p in paras for _s, e in p) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def known(have, by, language=None):
    """{sentence: English} that need not be translated again: the same translator's, when only part of the page is left to do."""
    if not have or not have["left"] or have["by"] != by or language not in (None, have["language"]):
        return {}
    return {s: e for p in have["paragraphs"] for s, e in p if e}


def save(cfg, prefix, pg, by, language, paragraphs):
    p = _file(cfg, prefix, pg)
    p.parent.mkdir(parents=True, exist_ok=True)
    d = {"key": _key(pg), "by": by, "language": language, "paragraphs": paragraphs}
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    replace_file(tmp, p)
    backup.copy_soon(cfg, p)
    return d


def translate_page(pg, one):
    """[[[original, English], ...], ...] with one(sentence) -> English."""
    return [[[s, one(s)] for s in para] for para in segments(pg)]
