"""Embedding models.

- Images: OpenCLIP (ViT-B-32). Customer screenshots and product photos land in the same vector space.
- Text: multilingual Sentence Transformer, so Bangla, English and Banglish questions all work.

Both are loaded lazily and once per process. Vectors are L2-normalised, so FAISS inner product = cosine.
"""
import threading
from functools import lru_cache

import numpy as np
from PIL import Image

from ..config import get_settings

_lock = threading.Lock()


class TextEmbedder:
    """Full PyTorch model (local PC / Kaggle)."""

    def __init__(self) -> None:
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(get_settings().text_model, device="cpu")
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed(self, texts: list[str]) -> np.ndarray:
        with _lock:
            v = self.model.encode(texts, normalize_embeddings=True, convert_to_numpy=True, batch_size=16)
        return v.astype("float32")


class ImageEmbedder:
    def __init__(self) -> None:
        import open_clip
        import torch

        s = get_settings()
        self.torch = torch
        self.model, _, self.preprocess = open_clip.create_model_and_transforms(s.clip_model, pretrained=s.clip_pretrained)
        self.model.eval()
        self.tokenizer = open_clip.get_tokenizer(s.clip_model)
        self.dim = self.model.visual.output_dim

    def embed(self, images: list[Image.Image]) -> np.ndarray:
        batch = self.torch.stack([self.preprocess(im.convert("RGB")) for im in images])
        with _lock, self.torch.no_grad():
            v = self.model.encode_image(batch)
            v = v / v.norm(dim=-1, keepdim=True)
        return v.numpy().astype("float32")

    def embed_text(self, texts: list[str]) -> np.ndarray:
        """CLIP text side: lets an English description search the image index (zero-shot)."""
        with _lock, self.torch.no_grad():
            v = self.model.encode_text(self.tokenizer(texts))
            v = v / v.norm(dim=-1, keepdim=True)
        return v.numpy().astype("float32")


def _onnx_dir():
    from ..config import BACKEND_DIR
    return BACKEND_DIR / "models" / "onnx"


def _session(path):
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.enable_cpu_mem_arena = False  # lower peak memory on the small server
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


class OnnxTextEmbedder:
    """int8 ONNX export of the same sentence model (scripts/export_onnx.py). No torch needed."""

    # XLM-R token ids = SentencePiece ids shifted by 1, with <s>=0 <pad>=1 </s>=2 <unk>=3.
    # Plain SentencePiece needs ~40 MB RAM; the HF fast tokenizer for this vocabulary needs ~260 MB.
    # Verified identical ids on the eval set and knowledge base (see docs/REPORT.md).
    BOS, PAD, EOS, UNK = 0, 1, 2, 3

    def __init__(self) -> None:
        import json

        import sentencepiece as spm

        d = _onnx_dir()
        cfg = json.loads((d / "config.json").read_text())["text"]
        self.sp = spm.SentencePieceProcessor(model_file=str(d / "sentencepiece.bpe.model"))
        self.max_len = cfg["max_len"]
        self.sess = _session(d / "text.int8.onnx")
        self.dim = cfg["dim"]

    def _ids(self, text: str) -> list[int]:
        ids = [i + 1 if i else self.UNK for i in self.sp.encode(text)][: self.max_len - 2]
        return [self.BOS, *ids, self.EOS]

    def embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 16):
            seqs = [self._ids(t) for t in texts[i:i + 16]]
            n = max(map(len, seqs))
            ids = np.full((len(seqs), n), self.PAD, dtype=np.int64)
            mask = np.zeros((len(seqs), n), dtype=np.int64)
            for r, s in enumerate(seqs):
                ids[r, :len(s)], mask[r, :len(s)] = s, 1
            out.append(self.sess.run(None, {"input_ids": ids, "attention_mask": mask})[0])
        return np.concatenate(out).astype("float32")


class OnnxImageEmbedder:
    def __init__(self) -> None:
        import json

        d = _onnx_dir()
        cfg = json.loads((d / "config.json").read_text())["clip"]
        self.size = cfg["size"]
        self.mean = np.array(cfg["mean"], dtype=np.float32).reshape(3, 1, 1)
        self.std = np.array(cfg["std"], dtype=np.float32).reshape(3, 1, 1)
        self.sess = _session(d / "clip_visual.int8.onnx")
        self.dim = cfg["dim"]

    def _prep(self, im: Image.Image) -> np.ndarray:
        # Same as open_clip: resize shortest side (bicubic), center crop, normalise.
        im = im.convert("RGB")
        w, h = im.size
        s = self.size / min(w, h)
        im = im.resize((max(self.size, round(w * s)), max(self.size, round(h * s))), Image.BICUBIC)
        w, h = im.size
        left, top = (w - self.size) // 2, (h - self.size) // 2
        im = im.crop((left, top, left + self.size, top + self.size))
        x = np.asarray(im, dtype=np.float32).transpose(2, 0, 1) / 255.0
        return (x - self.mean) / self.std

    def embed(self, images: list[Image.Image]) -> np.ndarray:
        batch = np.stack([self._prep(im) for im in images]).astype(np.float32)
        return self.sess.run(None, {"pixels": batch})[0].astype("float32")


@lru_cache
def text_embedder():
    return OnnxTextEmbedder() if get_settings().embed_backend == "onnx" else TextEmbedder()


@lru_cache
def image_embedder():
    return OnnxImageEmbedder() if get_settings().embed_backend == "onnx" else ImageEmbedder()
