# 本机加载锁定的 BGE 中文小模型。仅使用已验证的分词器和 safetensors，不执行模型仓库代码。
# 查询和文档共用同一归一化的三路池化，绝不访问模型服务或用随机向量补缺。
import hashlib
from importlib import import_module
from pathlib import Path
from threading import Lock

import numpy as np
from numpy.typing import NDArray
from safetensors.numpy import load
from tokenizers import Tokenizer

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Vector

SNAPSHOT = "7999e1d3359715c523056ef9478215996d62a620"
MODEL_ID = f"BAAI/bge-small-zh-v1.5@{SNAPSHOT}:cls-mean-max-v1"
CACHE = Path.home() / ".cache/huggingface/hub/models--BAAI--bge-small-zh-v1.5/snapshots" / SNAPSHOT
WEIGHTS = "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026"
TOKENIZER = "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"
CONFIG = "3853a7979202c348751b753e36f579c41d8da7d36af617d3d907e1fc9b441f2a"
# 固定快照 config.json 中的 BERT 结构，保留模型默认的 LayerNorm 精度。
HIDDEN, HEADS, LAYERS, WINDOW, OVERLAP = 512, 8, 4, 512, 32
EPSILON = 1e-12
MAX_TEXT = 16384
CLS_WEIGHT = 3
_INFERENCE = Lock()
type Matrix = NDArray[np.float32]


def _verified(path: Path, expected: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise BusinessError(Code.OFFLINE)
    return raw


def _unit(vector: Matrix) -> Matrix:
    size = np.linalg.norm(vector)
    if not np.isfinite(size) or size <= 0:
        raise BusinessError(Code.OFFLINE)
    return np.asarray(vector / size, dtype=np.float32)


class _Encoder:
    def __init__(self, root: Path) -> None:
        _verified(root / "config.json", CONFIG)
        self.tokens = Tokenizer.from_buffer(_verified(root / "tokenizer.json", TOKENIZER))
        self.tokens.no_padding()
        self.tokens.enable_truncation(max_length=WINDOW, stride=OVERLAP)
        self.weights: dict[str, Matrix] = load(_verified(root / "model.safetensors", WEIGHTS))
        self.cdf = import_module("scipy.special").ndtr

    def _norm(self, values: Matrix, name: str) -> Matrix:
        centered = values - values.mean(axis=-1, keepdims=True)
        scale = np.sqrt((centered * centered).mean(axis=-1, keepdims=True) + EPSILON)
        return np.asarray(
            centered / scale * self.weights[name + ".weight"] + self.weights[name + ".bias"],
            dtype=np.float32,
        )

    def _linear(self, values: Matrix, name: str) -> Matrix:
        return np.asarray(
            values @ self.weights[name + ".weight"].T + self.weights[name + ".bias"],
            dtype=np.float32,
        )

    def _layer(self, values: Matrix, name: str) -> Matrix:
        width = HIDDEN // HEADS
        query, key, value = (
            self._linear(values, name + ".attention.self." + op)
            .reshape(-1, HEADS, width)
            .transpose(1, 0, 2)
            for op in ("query", "key", "value")
        )
        score = query @ key.transpose(0, 2, 1) / np.float32(width**0.5)
        probabilities = np.exp(score - score.max(axis=-1, keepdims=True))
        probabilities /= probabilities.sum(axis=-1, keepdims=True)
        context = (probabilities @ value).transpose(1, 0, 2).reshape(-1, HIDDEN)
        attended = self._linear(context, name + ".attention.output.dense")
        hidden = self._norm(values + attended, name + ".attention.output.LayerNorm")
        intermediate = self._linear(hidden, name + ".intermediate.dense")
        # BERT 的精确 GELU 为 x * 标准正态分布函数，避免构造大型深度学习运行时。
        activated = intermediate * self.cdf(intermediate)
        return self._norm(
            hidden + self._linear(activated, name + ".output.dense"), name + ".output.LayerNorm"
        )

    def _encode(self, ids: list[int]) -> Matrix:
        weights = self.weights
        states = self._norm(
            weights["embeddings.word_embeddings.weight"][ids]
            + weights["embeddings.position_embeddings.weight"][: len(ids)]
            + weights["embeddings.token_type_embeddings.weight"][0],
            "embeddings.LayerNorm",
        )
        for layer in range(LAYERS):
            states = self._layer(states, f"encoder.layer.{layer}")
        body = states[1:-1]
        # CLS 为原模型句向量，另两路保存内容均值和局部显著特征。特殊标记不参与池化。
        return _unit(
            np.concatenate(
                (CLS_WEIGHT * _unit(states[0]), _unit(body.mean(axis=0)), _unit(body.max(axis=0)))
            )
        )

    def encode(self, text: str) -> Vector:
        """输入非空文本，按分词窗口编码并合并。模型维数错误或无有效词元抛异常。"""
        encoded = self.tokens.encode(text)
        parts = [
            self._encode(part.ids) for part in (encoded, *encoded.overflowing) if len(part.ids) > 2
        ]
        if not parts:
            raise BusinessError(Code.BAD)
        vector = _unit(np.stack(parts).mean(axis=0))
        if vector.shape != (3 * HIDDEN,):
            raise BusinessError(Code.OFFLINE)
        return tuple(float(value) for value in vector)


class LocalEmbeddings:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root if root is not None else CACHE
        self._encoder: _Encoder | None = None

    def embed(self, text: str) -> Vector:
        """输入已授权文本，返回 1536 维单位向量。无效输入或本地材料异常时拒绝。"""
        if not text.strip() or len(text) > MAX_TEXT:
            raise BusinessError(Code.BAD)
        try:
            with _INFERENCE:
                if self._encoder is None:
                    self._encoder = _Encoder(self.root)
                with import_module("threadpoolctl").threadpool_limits(limits=1, user_api="blas"):
                    return self._encoder.encode(text)
        except BusinessError:
            raise
        except Exception:
            raise BusinessError(Code.OFFLINE) from None
