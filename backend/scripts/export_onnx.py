"""Export the two embedding models to ONNX and quantise them to int8 (run once on the PC, needs torch).

Usage:  python -m scripts.export_onnx
Output: models/onnx/clip_visual.int8.onnx, models/onnx/text.int8.onnx, models/onnx/sentencepiece.bpe.model, models/onnx/config.json

Why: the full PyTorch models need ~1.2 GB RAM; the int8 ONNX versions run with onnxruntime only
(no torch), which fits the 1 GB Alibaba server. Set EMBED_BACKEND=onnx to use them.
"""
import json
import shutil
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import BACKEND_DIR, get_settings  # noqa: E402

OUT = BACKEND_DIR / "models" / "onnx"


class TextEncoder(torch.nn.Module):
    """Transformer + mean pooling + L2 norm, same as the SentenceTransformer pipeline."""

    def __init__(self, auto_model):
        super().__init__()
        self.m = auto_model

    def forward(self, input_ids, attention_mask):
        h = self.m(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        mask = attention_mask.unsqueeze(-1).to(h.dtype)
        v = (h * mask).sum(1) / mask.sum(1).clamp(min=1e-9)
        return torch.nn.functional.normalize(v, dim=-1)


class VisualEncoder(torch.nn.Module):
    def __init__(self, visual):
        super().__init__()
        self.v = visual

    def forward(self, pixels):
        return torch.nn.functional.normalize(self.v(pixels), dim=-1)


def export(module, args, path: Path, names_in, names_out, dynamic) -> None:
    torch.onnx.export(module, args, str(path), input_names=names_in, output_names=names_out,
                      dynamic_axes=dynamic, opset_version=17, dynamo=False)


def main() -> None:
    import open_clip
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from sentence_transformers import SentenceTransformer

    s = get_settings()
    OUT.mkdir(parents=True, exist_ok=True)

    # --- CLIP image tower ---
    model, _, _ = open_clip.create_model_and_transforms(s.clip_model, pretrained=s.clip_pretrained)
    model.eval()
    cfg = model.visual.preprocess_cfg
    fp32 = OUT / "clip_visual.onnx"
    with torch.no_grad():
        export(VisualEncoder(model.visual), (torch.randn(1, 3, 224, 224),), fp32, ["pixels"], ["embedding"],
               {"pixels": {0: "batch"}, "embedding": {0: "batch"}})
    quantize_dynamic(str(fp32), str(OUT / "clip_visual.int8.onnx"), weight_type=QuantType.QInt8)
    fp32.unlink()

    # --- multilingual sentence model ---
    st = SentenceTransformer(s.text_model, device="cpu")
    auto = st[0].auto_model.eval()
    tok = st.tokenizer
    enc = tok(["dam koto?"], return_tensors="pt", padding=True)
    fp32 = OUT / "text.onnx"
    with torch.no_grad():
        export(TextEncoder(auto), (enc["input_ids"], enc["attention_mask"]), fp32,
               ["input_ids", "attention_mask"], ["embedding"],
               {"input_ids": {0: "b", 1: "t"}, "attention_mask": {0: "b", 1: "t"}, "embedding": {0: "b"}})
    quantize_dynamic(str(fp32), str(OUT / "text.int8.onnx"), weight_type=QuantType.QInt8)
    fp32.unlink()
    # The runtime uses plain SentencePiece (much less RAM than the HF fast tokenizer).
    from huggingface_hub import hf_hub_download
    shutil.copy(hf_hub_download(s.text_model, "sentencepiece.bpe.model"), OUT / "sentencepiece.bpe.model")

    (OUT / "config.json").write_text(json.dumps({
        "clip": {"model": s.clip_model, "pretrained": s.clip_pretrained, "size": cfg["size"][0],
                 "mean": list(cfg["mean"]), "std": list(cfg["std"]), "dim": model.visual.output_dim},
        "text": {"model": s.text_model, "max_len": min(st.max_seq_length, 128),
                 "dim": st.get_sentence_embedding_dimension(), "pad_id": tok.pad_token_id},
    }, indent=2))
    for f in sorted(OUT.iterdir()):
        print(f"{f.name}: {f.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
