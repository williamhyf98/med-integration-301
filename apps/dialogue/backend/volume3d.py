"""volume3d.py — 3D 医学影像「体(volume)」上传与预处理（第一层，模型无关）。

职责：
- 接收上传的 3D volume（`.nii` / `.nii.gz` / `.npy`），解析为统一的 numpy 体数组 (D,H,W)。
- 落盘：原始文件 + 元信息 JSON + 预览切片 PNG 序列（供前端幻灯片/切片浏览器展示）。
- 生成模型输入缓存：
  - M3D: (1, 32, 256, 256) float32, 0-1 归一化, 存为 .npy
  - （Photon 预处理后置，接口已留）

设计：纯文件 + numpy/scipy/PIL/nibabel 逻辑，不依赖任何大模型/GPU，可独立 py_compile。
每个上传 volume 用一个 vid（uuid）目录隔离：
  VOLUME_ROOT/<vid>/
    raw.<ext>          原始文件
    meta.json          元信息（原始 shape/spacing/模态猜测/切片数等）
    slices/000.png ... 预览切片（按深度，自然序）
    m3d_input.npy      M3D 输入张量缓存（按需生成）
"""

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

BASE_DIR = Path(__file__).resolve().parent
VOLUME_ROOT = Path(os.environ.get("VOLUME3D_ROOT", str(BASE_DIR / "volume3d_store")))

VID_RE = re.compile(r"^[A-Za-z0-9_\-]+$")
ALLOWED_EXTS = (".nii", ".nii.gz", ".npy")

# M3D 输入规格（见模型 config: image_size=[32,256,256], image_channel=1）
M3D_SHAPE = (32, 256, 256)


def _ensure_dir(p: Path) -> Path:
    p.mkdir(parents=True, exist_ok=True)
    return p


def detect_ext(filename: str) -> Optional[str]:
    name = (filename or "").lower()
    if name.endswith(".nii.gz"):
        return ".nii.gz"
    if name.endswith(".nii"):
        return ".nii"
    if name.endswith(".npy"):
        return ".npy"
    return None


def _vol_dir(vid: str) -> Path:
    if not VID_RE.match(vid or ""):
        raise ValueError(f"invalid vid: {vid}")
    return VOLUME_ROOT / vid


# ---------- 体数据解析 ----------

def _load_npy(path: Path) -> Tuple[np.ndarray, Optional[Tuple[float, float, float]]]:
    arr = np.load(str(path))
    arr = np.asarray(arr)
    # 压缩可能的通道维：(1,D,H,W)/(D,H,W,1) -> (D,H,W)
    arr = np.squeeze(arr)
    if arr.ndim == 4:
        # 取最小的那一维当通道压掉（常见 1*D*H*W 已被 squeeze 处理；这里兜底）
        ch = int(np.argmin(arr.shape))
        arr = np.take(arr, 0, axis=ch)
    if arr.ndim != 3:
        raise ValueError(f"npy ndim != 3 after squeeze: shape={arr.shape}")
    return arr.astype(np.float32), None


def _load_nifti(path: Path) -> Tuple[np.ndarray, Optional[Tuple[float, float, float]]]:
    import nibabel as nib
    img = nib.load(str(path))
    data = np.asarray(img.dataobj).astype(np.float32)
    data = np.squeeze(data)
    if data.ndim == 4:
        data = data[..., 0]
    if data.ndim != 3:
        raise ValueError(f"nifti ndim != 3 after squeeze: shape={data.shape}")
    # NIfTI 通常是 (X,Y,Z)；转成 (Z,Y,X) 即 (depth, H, W) 便于按轴向切片
    data = np.transpose(data, (2, 1, 0))
    try:
        zooms = img.header.get_zooms()
        spacing = (float(zooms[2]), float(zooms[1]), float(zooms[0])) if len(zooms) >= 3 else None
    except Exception:
        spacing = None
    return data, spacing


def load_volume(path: Path, ext: str) -> Tuple[np.ndarray, Optional[Tuple[float, float, float]]]:
    """返回 (volume[D,H,W] float32, spacing 或 None)。"""
    if ext == ".npy":
        return _load_npy(path)
    return _load_nifti(path)


# ---------- 归一化与重采样 ----------

def _window_normalize(vol: np.ndarray) -> np.ndarray:
    """鲁棒 min-max 归一化到 0-1：用 0.5%/99.5% 分位裁剪去极值，适配 CT HU 与普通体数据。"""
    lo = float(np.percentile(vol, 0.5))
    hi = float(np.percentile(vol, 99.5))
    if hi <= lo:
        lo, hi = float(vol.min()), float(vol.max())
    if hi <= lo:
        return np.zeros_like(vol, dtype=np.float32)
    out = (vol - lo) / (hi - lo)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


def _resize_volume(vol: np.ndarray, out_shape: Tuple[int, int, int]) -> np.ndarray:
    """三线性重采样到目标 (D,H,W)。优先 scipy.ndimage.zoom，回退最近邻索引。"""
    src = vol.shape
    if tuple(src) == tuple(out_shape):
        return vol.astype(np.float32)
    try:
        from scipy.ndimage import zoom
        factors = (out_shape[0] / src[0], out_shape[1] / src[1], out_shape[2] / src[2])
        return zoom(vol, factors, order=1).astype(np.float32)
    except Exception:
        zi = np.linspace(0, src[0] - 1, out_shape[0]).round().astype(int)
        yi = np.linspace(0, src[1] - 1, out_shape[1]).round().astype(int)
        xi = np.linspace(0, src[2] - 1, out_shape[2]).round().astype(int)
        return vol[np.ix_(zi, yi, xi)].astype(np.float32)


# ---------- 预览切片 ----------

def _write_preview_slices(vol01: np.ndarray, slices_dir: Path, max_slices: int = 64) -> int:
    """把 0-1 体数据按深度写为 PNG 预览切片，过多时等间隔采样。返回写出的切片数。"""
    from PIL import Image
    _ensure_dir(slices_dir)
    d = vol01.shape[0]
    if d <= max_slices:
        idxs = list(range(d))
    else:
        idxs = [int(round(k * (d - 1) / (max_slices - 1))) for k in range(max_slices)]
    n = 0
    for out_i, z in enumerate(idxs):
        arr = (np.clip(vol01[z], 0, 1) * 255).astype(np.uint8)
        Image.fromarray(arr, mode="L").save(str(slices_dir / f"{out_i:03d}.png"))
        n += 1
    return n


# ---------- 对外主流程 ----------

def ingest_volume(file_bytes: bytes, filename: str, preview_max: int = 64) -> Dict[str, Any]:
    """落盘原始体数据 + 生成预览切片 + 元信息。返回 volume 详情（含 vid / n_slices 等）。"""
    ext = detect_ext(filename)
    if ext is None:
        raise ValueError(f"unsupported file type: {filename} (allowed: .nii/.nii.gz/.npy)")

    vid = uuid.uuid4().hex[:16]
    vdir = _ensure_dir(_vol_dir(vid))
    raw_path = vdir / f"raw{ext}"
    raw_path.write_bytes(file_bytes)

    vol, spacing = load_volume(raw_path, ext)
    orig_shape = [int(x) for x in vol.shape]
    vol01 = _window_normalize(vol)
    n_slices = _write_preview_slices(vol01, vdir / "slices", max_slices=preview_max)

    meta = {
        "vid": vid,
        "filename": filename,
        "ext": ext,
        "orig_shape": orig_shape,          # [D,H,W]
        "spacing": list(spacing) if spacing else None,
        "modality": "CT" if ext in (".nii", ".nii.gz") else "unknown",
        "n_slices": n_slices,              # 预览切片数
        "thumb_index": n_slices // 2,
        "value_range": [float(vol.min()), float(vol.max())],
    }
    (vdir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def get_meta(vid: str) -> Optional[Dict[str, Any]]:
    mp = _vol_dir(vid) / "meta.json"
    if not mp.is_file():
        return None
    try:
        return json.loads(mp.read_text(encoding="utf-8"))
    except Exception:
        return None


def slice_path(vid: str, index: int) -> Optional[Path]:
    meta = get_meta(vid)
    if not meta:
        return None
    n = meta.get("n_slices", 0)
    if index < 0 or index >= n:
        return None
    p = _vol_dir(vid) / "slices" / f"{index:03d}.png"
    return p if p.is_file() else None


def build_m3d_input(vid: str) -> Optional[Path]:
    """生成并缓存 M3D 输入张量 (1, 32, 256, 256) float32 0-1，存为 .npy。返回路径。"""
    meta = get_meta(vid)
    if not meta:
        return None
    vdir = _vol_dir(vid)
    out = vdir / "m3d_input.npy"
    if out.is_file():
        return out
    raw_candidates = list(vdir.glob("raw.*"))
    if not raw_candidates:
        return None
    raw = raw_candidates[0]
    ext = detect_ext(raw.name) or meta.get("ext")
    vol, _ = load_volume(raw, ext)
    vol01 = _window_normalize(vol)
    resized = _resize_volume(vol01, M3D_SHAPE)          # (32,256,256)
    tensor = resized[np.newaxis, ...].astype(np.float32)  # (1,32,256,256)
    np.save(str(out), tensor)
    return out


def list_volumes() -> List[Dict[str, Any]]:
    """列出已上传的 volume（按 meta.json 存在）。"""
    out: List[Dict[str, Any]] = []
    if not VOLUME_ROOT.is_dir():
        return out
    for entry in sorted(os.scandir(VOLUME_ROOT), key=lambda e: e.name):
        if entry.is_dir():
            m = get_meta(entry.name)
            if m:
                out.append(m)
    return out
