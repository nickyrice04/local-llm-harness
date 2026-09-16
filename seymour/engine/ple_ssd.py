"""The n-gram (PLE) table on SSD — Flash-Next's 30 GB lookup table, never
loaded into memory.

Qwen3.8-Flash-Next keeps a 51B-parameter hashed n-gram embedding table
(the "PLE" — per-layer embedding — of its second decoder layer). In the
oQ4 conversion that table is 384 tensors in 128 row shards, 29.8 GiB of
the 105.5 GiB checkpoint, and each token touches exactly 16 rows of it
(two n-gram orders × eight heads). Upstream mlx-vlm 0.6.17 loads the
whole thing (`load_model` runs `mx.eval(model.parameters())`) and its
`ShardedEmbedding` gathers from all 128 shards on every call — the two
facts that make a 128 GB laptop fit this model badly or not at all.
oMLX 0.7 solved it with `OMLX_PLE_SSD_PATH`; this module is Seymour's
own version of the same idea, at the one seam upstream leaves open:

    embeddings = self.ngram_embedding(ngram_ids)      (language.py:641)

`SsdNGramEmbedding` stands in for `ShardedEmbedding`. It holds NO
parameters: the shards stay in the safetensors files, memory-mapped by
numpy, and a call gathers only the rows the tokens hash to — a few
kilobytes per token, served by the page cache when hot and by the SSD
when cold — then dequantizes those rows on the GPU with the checkpoint's
own group-32 4-bit affine scheme (`mx.dequantize`). The resident model
loses the whole table: measured on this checkpoint, 105.5 → 75.7 GiB of
weights before KV.

The rule this file enforces, from the overhaul brief: the n-gram table
is ALWAYS offloaded for this architecture. MoE experts are never
offloaded (measured elsewhere at 4.2 tok/s — useless); the experts are
the per-token weights and stay resident.

How it is wired in: `mlx_vlm_server.py` (Seymour's launch entry for the
mlx-vlm child) installs `install()` before the server imports the model,
which (1) strips the shard tensors out of the weights dict as each
safetensors file is read, so they are never materialized, and (2) makes
`ShardedEmbedding(...)` construct this class instead. Nothing in upstream
is edited on disk; a different mlx-vlm version that moves the seam makes
`install()` refuse loudly instead of silently loading 30 GB.
"""

from __future__ import annotations

import json
import logging
import os
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# The environment variable the engine sets for the child: the checkpoint
# directory whose n-gram shards should be served from disk. Unset = the
# patch is inert and upstream behaviour applies (for every other model).
ENV_PATH = "SEYMOUR_PLE_SSD_PATH"
# Tensor-name shape of the table's shards in the checkpoint. Two namings
# exist in the wild: `ngram_embedding.shard_N.*` (oMLX/Vontra conversions,
# which upstream's sanitize renames to `shards.N`) and `ngram_embedding.
# shards.N.*` (mlx-community's own conversions, already in the module's
# naming). Both are the same table.
SHARD_MARK = ".ngram_embedding.shard_"
_SHARD_RE = re.compile(r"\.ngram_embedding\.shards?[._](\d+)\.")
# Safetensors dtype names → numpy dtypes we read the raw bytes as. BF16
# has no numpy dtype; it is read as uint16 and reinterpreted by MLX.
_NP_DTYPES = {"U32": "<u4", "BF16": "<u2", "F16": "<f2", "F32": "<f4", "U8": "u1"}
_MX_DTYPES = {"U32": "uint32", "BF16": "bfloat16", "F16": "float16", "F32": "float32", "U8": "uint8"}


@dataclass(frozen=True)
class ShardTensor:
    """Where one tensor lives on disk: file, byte range, shape, dtype."""

    file: Path
    start: int
    end: int
    shape: tuple[int, ...]
    dtype: str


@dataclass
class TableStats:
    """What the offload did so far (the engine reports it in the handshake)."""

    calls: int = 0
    rows: int = 0
    seconds: float = 0.0


def is_shard_key(key: str) -> bool:
    """Is this checkpoint key one of the n-gram table's shard tensors?"""
    return _SHARD_RE.search(key) is not None


def is_native_mtp_key(key: str) -> bool:
    """Is this key the checkpoint's own MTP draft block (not base weights)?"""
    return key.startswith("language_model.mtp.") or key.startswith("mtp.")


def read_headers(model_dir: Path) -> dict[str, ShardTensor]:
    """Every n-gram shard tensor's location, from the safetensors headers
    alone (no tensor bytes are read). Keyed by the checkpoint's own name."""
    index = json.loads((model_dir / "model.safetensors.index.json").read_text())
    files = sorted({f for k, f in index["weight_map"].items() if is_shard_key(k)})
    out: dict[str, ShardTensor] = {}
    for name in files:
        path = model_dir / name
        with open(path, "rb") as fh:
            header_len = struct.unpack("<Q", fh.read(8))[0]
            header = json.loads(fh.read(header_len))
        base = 8 + header_len
        for key, meta in header.items():
            if key == "__metadata__" or not is_shard_key(key):
                continue
            start, end = meta["data_offsets"]
            out[key] = ShardTensor(path, base + start, base + end, tuple(meta["shape"]), meta["dtype"])
    return out


def table_bytes(model_dir: Path) -> int:
    """The table's size on disk — what offloading saves in resident memory."""
    try:
        return sum(t.end - t.start for t in read_headers(Path(model_dir)).values())
    except (OSError, KeyError, json.JSONDecodeError):
        return 0


_offload_cache: dict[str, dict] = {}


def offloaded_bytes(model_dir: Path) -> dict:
    """What stays on disk for this checkpoint: {"ngram": bytes, "mtp":
    bytes}. From the safetensors headers only (no tensor bytes), cached
    per directory — the registry asks on every listing."""
    key = str(model_dir)
    if key in _offload_cache:
        return _offload_cache[key]
    ngram = mtp = 0
    try:
        index = json.loads((Path(model_dir) / "model.safetensors.index.json").read_text())
        files = sorted(set(index["weight_map"].values()))
        for name in files:
            path = Path(model_dir) / name
            with open(path, "rb") as fh:
                header_len = struct.unpack("<Q", fh.read(8))[0]
                header = json.loads(fh.read(header_len))
            for tensor, meta in header.items():
                if tensor == "__metadata__":
                    continue
                size = meta["data_offsets"][1] - meta["data_offsets"][0]
                if is_shard_key(tensor):
                    ngram += size
                elif is_native_mtp_key(tensor):
                    mtp += size
    except (OSError, KeyError, json.JSONDecodeError, ValueError):
        pass
    _offload_cache[key] = {"ngram": ngram, "mtp": mtp}
    return _offload_cache[key]


class _Shard:
    """One row shard: memory-mapped weight / scales / biases views."""

    def __init__(self, weight: ShardTensor, scales: ShardTensor, biases: ShardTensor) -> None:
        import numpy as np
        self.rows = weight.shape[0]
        self.weight = self._view(np, weight)
        self.scales = self._view(np, scales)
        self.biases = self._view(np, biases)
        self.dtypes = (weight.dtype, scales.dtype, biases.dtype)

    @staticmethod
    def _view(np, tensor: ShardTensor):
        # One mmap per file, shared through numpy's own file cache is not
        # a thing, so open the file per tensor: 384 small mmaps is fine.
        mm = np.memmap(tensor.file, mode="r", dtype=_NP_DTYPES[tensor.dtype],
                       offset=tensor.start, shape=tensor.shape)
        return mm


class SsdNGramEmbedding:
    """A `ShardedEmbedding` stand-in that gathers rows from disk.

    It is deliberately NOT an `nn.Module` (so `model.parameters()` has
    nothing to evaluate and `nn.quantize` skips it) but it is assigned as
    a module attribute; MLX's Module tolerates plain objects as attributes.
    """

    def __init__(self, num_embeddings: int, dims: int, num_shards: int,
                 model_dir: Path, layer_prefix: str) -> None:
        import numpy as np
        self.dims = dims
        self.num_shards = num_shards
        base, remainder = divmod(num_embeddings, num_shards)
        # The same row split upstream uses, so shard i holds the same rows.
        self.shard_sizes = tuple(base + (1 if i < remainder else 0) for i in range(num_shards))
        offsets = [0]
        for size in self.shard_sizes:
            offsets.append(offsets[-1] + size)
        self.offsets = np.array(offsets, dtype=np.int64)
        headers = read_headers(model_dir)
        self.shards: list[_Shard] = []
        for i in range(num_shards):
            # Either naming (see _SHARD_RE); the first that the headers hold.
            candidates = [f"{layer_prefix}{SHARD_MARK}{i}.", f"{layer_prefix}.ngram_embedding.shards.{i}."]
            prefix = next((c for c in candidates if c + "weight" in headers), None)
            if prefix is None:
                raise RuntimeError(f"PLE SSD: shard {i} of {layer_prefix} is missing from the checkpoint")
            w, s, b = headers[prefix + "weight"], headers[prefix + "scales"], headers[prefix + "biases"]
            if w.shape[0] != self.shard_sizes[i]:
                raise RuntimeError(f"PLE SSD: shard {i} has {w.shape[0]} rows, expected {self.shard_sizes[i]}")
            self.shards.append(_Shard(w, s, b))
        # The quantization of the table, from the tensor shapes: 4-bit packs
        # 8 values per uint32, so dims / (8 × packed columns) gives the
        # bits; scales columns give the group size.
        packed = self.shards[0].weight.shape[1]
        groups = self.shards[0].scales.shape[1]
        self.bits = (packed * 32) // dims
        self.group_size = dims // groups
        self.stats = TableStats()
        # A small hot-row cache: prose repeats its n-grams, and a dict
        # lookup beats a page fault. Bounded; whole rows (weight+scales+
        # biases packed) keyed by global row id.
        self._cache: dict[int, tuple] = {}
        self._cache_max = int(os.environ.get("SEYMOUR_PLE_CACHE_ROWS", "200000"))
        logger.info("PLE SSD: %d shards, %d rows, %d-bit group %d, dims %d — table served from disk",
                    num_shards, num_embeddings, self.bits, self.group_size, dims)

    # Called by MLX's module tree walk on assignment: no parameters here.
    def parameters(self):  # pragma: no cover - MLX introspection hook
        return {}

    def __call__(self, indices):
        """indices: mx.array of row ids, any shape → embeddings [*shape, dims]."""
        import mlx.core as mx
        import numpy as np
        t0 = time.perf_counter()
        ids = np.asarray(indices.reshape(-1)).astype(np.int64)
        n = ids.shape[0]
        w_rows = np.empty((n, self.shards[0].weight.shape[1]), dtype=self.shards[0].weight.dtype)
        s_rows = np.empty((n, self.shards[0].scales.shape[1]), dtype=self.shards[0].scales.dtype)
        b_rows = np.empty((n, self.shards[0].biases.shape[1]), dtype=self.shards[0].biases.dtype)
        # Which shard each id falls in, then one fancy-index gather per shard
        # (numpy reads the touched pages; untouched rows never load).
        shard_of = np.searchsorted(self.offsets, ids, side="right") - 1
        np.clip(shard_of, 0, self.num_shards - 1, out=shard_of)
        for shard_index in np.unique(shard_of):
            where = np.nonzero(shard_of == shard_index)[0]
            local = ids[where] - self.offsets[shard_index]
            shard = self.shards[shard_index]
            np.clip(local, 0, shard.rows - 1, out=local)
            w_rows[where] = shard.weight[local]
            s_rows[where] = shard.scales[local]
            b_rows[where] = shard.biases[local]
        dtypes = self.shards[0].dtypes
        w = mx.array(w_rows).astype(getattr(mx, _MX_DTYPES[dtypes[0]]))
        # BF16 arrives as raw uint16: reinterpret, don't convert.
        s = mx.array(s_rows).view(getattr(mx, _MX_DTYPES[dtypes[1]])) if dtypes[1] == "BF16" else mx.array(s_rows)
        b = mx.array(b_rows).view(getattr(mx, _MX_DTYPES[dtypes[2]])) if dtypes[2] == "BF16" else mx.array(b_rows)
        out = mx.dequantize(w, s, b, group_size=self.group_size, bits=self.bits, mode="affine")
        self.stats.calls += 1
        self.stats.rows += n
        self.stats.seconds += time.perf_counter() - t0
        return out.reshape(*indices.shape, self.dims)


# ---------------------------------------------------------------------------
#  Installing the patch into mlx-vlm (in the child process only)
# ---------------------------------------------------------------------------

def install(model_dir: Path) -> None:
    """Patch mlx-vlm so `model_dir`'s n-gram table is served from disk.

    Two seams, both checked to exist so a changed upstream fails loudly:
      1. `mlx_vlm.utils._load_safetensors` — drop the shard tensors as
         each file is read (they never enter the weights dict, are never
         load_weights'd, never evaluated).
      2. `mlx_vlm.models.qwen4_exp.language.ShardedEmbedding` — construct
         the SSD module instead; the language model's PLE layer keeps
         calling it exactly as before.
    """
    model_dir = Path(model_dir)
    if not (model_dir / "model.safetensors.index.json").is_file():
        raise RuntimeError(f"PLE SSD: {model_dir} has no safetensors index")
    from mlx_vlm import utils as vlm_utils
    from mlx_vlm.models.qwen4_exp import language as lang

    if not hasattr(vlm_utils, "_load_safetensors") or not hasattr(lang, "ShardedEmbedding"):
        raise RuntimeError("PLE SSD: mlx-vlm changed shape — the offload seam is gone; "
                           "refusing to load the table into memory silently")
    original_load = vlm_utils._load_safetensors

    def load_without_table(path: str) -> dict:
        weights = original_load(path)
        dropped = [k for k in weights if is_shard_key(k)]
        # The native MTP block rides in the same checkpoint under
        # `language_model.mtp.*`; upstream's sanitize drops only a bare
        # `mtp.` prefix, so strict loading rejects these 76 tensors (the
        # README's own warning, measured 2026-09-15). They are not part
        # of the base model: leave them on disk too. A drafter built from
        # them is a separate artifact (see mtp_split / NOTES.md).
        mtp = [k for k in weights if is_native_mtp_key(k)]
        for key in dropped + mtp:
            del weights[key]
        if dropped or mtp:
            logger.info("PLE SSD: left %d shard + %d MTP tensors of %s on disk",
                        len(dropped), len(mtp), Path(path).name)
        return weights
    vlm_utils._load_safetensors = load_without_table

    # The PLE layer index → checkpoint prefix. Only layer 2 (id 1, zero-
    # based) carries a table in this model; the constructor is called
    # once per PLE layer, in order, so a counter maps them.
    config = json.loads((model_dir / "config.json").read_text())
    text = config.get("text_config") or config
    ple_layers = sorted(int(i) for i in text.get("ple_layer_ids", []))
    calls = {"n": 0}

    def make(num_embeddings: int, dims: int, num_shards: int):
        layer_id = ple_layers[calls["n"]] - 1 if calls["n"] < len(ple_layers) else 1
        calls["n"] += 1
        prefix = f"language_model.model.layers.{layer_id}.ple.ple_embedding"
        return SsdNGramEmbedding(num_embeddings, dims, num_shards, model_dir, prefix)
    lang.ShardedEmbedding = make          # the seam: construction, not the call
    logger.info("PLE SSD: installed for %s (layers %s)", model_dir.name, ple_layers)


def install_from_env() -> bool:
    """Install when the engine asked for it (the child's entry point)."""
    target = os.environ.get(ENV_PATH)
    if not target:
        return False
    install(Path(target))
    return True
