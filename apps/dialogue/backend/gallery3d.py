"""gallery3d.py — 3D 医学影像画廊后端逻辑（数据集扫描 / 采样 / 切片枚举 / 标注读取）。

设计要点：
- 所有「3D 影像」本质都是「一个病例文件夹 = 一叠按深度(Z 轴)排列的 2D 切片图」。
- 本模块只做纯文件系统逻辑，不依赖模型 / GPU，可独立 `python -m py_compile` 与单测。
- 切片图直接由 FastAPI 以文件流返回（见 serve_vllm.py 的 /gallery/* 接口）。

数据集形态（见 /slow_share/yanchangdong/datasets/medical）：
- rad3d_crop : 病例目录下直接是 slice_*.jpg（零填充，字典序即正确）
- amos       : 病例目录下直接是 slice_*.png（零填充）
- m3d_cap    : 病例目录 -> Axial_* 子目录 -> N.png（非零填充，需数字自然排序）；病例目录下 text.txt 为报告
- m3d_test   : 病例目录 -> Axial_* 子目录 -> N.png（非零填充）
"""

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# 数据根目录（可用环境变量覆盖，便于换机器 / 测试）
DATA_ROOT = Path(os.getenv("GALLERY3D_DATA_ROOT", "/slow_share/yanchangdong/datasets/medical"))

# 合法病例 id：字母数字下划线连字符点，且不以 . / _ 开头（挡掉 __MACOSX、.cache 等）
CASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-.]*$")

# 数据集注册表
# layout: "flat" = 病例目录下直接放切片图；"axial" = 病例目录下先有一层 Axial_* 子目录再放切片图
DATASETS: Dict[str, Dict[str, Any]] = {
    "rad3d_crop": {
        "label": "3DRad (valid_crop)",
        "desc": "CT-RATE 裁剪版胸部 CT，每例约 32 张切片",
        "root": "3DRad/valid_crop",
        "layout": "flat",
        "exts": (".jpg", ".jpeg"),
        "modality": "CT",
    },
    "amos": {
        "label": "AMOS-MM (3D)",
        "desc": "腹部多器官 CT 裁剪版，每例约 32 张切片",
        "root": "Amos/3D-AMOS-MM/amos_test_crop_32",
        "layout": "flat",
        "exts": (".png",),
        "modality": "CT",
    },
    "m3d_cap": {
        "label": "M3D-Cap",
        "desc": "高清 CT 切片 + 病例报告文本",
        "root": "M3D/test_data/M3D_Cap/ct_quizze",
        "layout": "axial",
        "exts": (".png",),
        "modality": "CT",
        "text_file": "text.txt",
    },
    "m3d_test": {
        "label": "M3D-Test",
        "desc": "高清 CT 切片（VQA 测试集）",
        "root": "M3D/M3D_Test/ct_quizze",
        "layout": "axial",
        "exts": (".png",),
        "modality": "CT",
    },
}

# ---------- 缓存（目录结构基本静态，进程内缓存即可） ----------
_case_list_cache: Dict[str, List[str]] = {}
_slice_list_cache: Dict[Tuple[str, str], List[Path]] = {}


def _natural_key(name: str) -> Tuple[int, str]:
    """按文件名里第一段数字做自然排序：slice_000 < slice_002，0.png < 10.png。"""
    m = re.search(r"(\d+)", name)
    num = int(m.group(1)) if m else (1 << 30)
    return (num, name)


def _dataset_root(dataset_id: str) -> Path:
    return DATA_ROOT / DATASETS[dataset_id]["root"]


def list_case_names(dataset_id: str) -> List[str]:
    """病例目录名（自然排序、去掉隐藏/特殊目录），结果缓存。"""
    if dataset_id not in DATASETS:
        raise KeyError(dataset_id)
    if dataset_id in _case_list_cache:
        return _case_list_cache[dataset_id]
    root = _dataset_root(dataset_id)
    names: List[str] = []
    if root.is_dir():
        try:
            for entry in os.scandir(root):
                if entry.is_dir() and not entry.name.startswith((".", "_")) and CASE_RE.match(entry.name):
                    names.append(entry.name)
        except OSError:
            names = []
    names.sort(key=_natural_key)
    _case_list_cache[dataset_id] = names
    return names


def _slice_dir(dataset_id: str, case_id: str) -> Optional[Path]:
    """返回真正存放切片图的目录。flat 直接是病例目录；axial 取第一个 Axial_* 子目录。"""
    cfg = DATASETS[dataset_id]
    base = _dataset_root(dataset_id) / case_id
    if cfg["layout"] != "axial":
        return base if base.is_dir() else None
    if not base.is_dir():
        return None
    try:
        subs = sorted((e for e in os.scandir(base) if e.is_dir()), key=lambda e: e.name)
    except OSError:
        return None
    if not subs:
        return None
    axial = [e for e in subs if e.name.lower().startswith("axial")]
    chosen = axial[0] if axial else subs[0]
    return Path(chosen.path)


def list_slices(dataset_id: str, case_id: str) -> List[Path]:
    """病例切片图路径列表（按深度自然排序），结果缓存。"""
    if dataset_id not in DATASETS:
        raise KeyError(dataset_id)
    if not CASE_RE.match(case_id or ""):
        return []
    key = (dataset_id, case_id)
    if key in _slice_list_cache:
        return _slice_list_cache[key]
    cfg = DATASETS[dataset_id]
    sdir = _slice_dir(dataset_id, case_id)
    slices: List[Path] = []
    if sdir and sdir.is_dir():
        exts = cfg["exts"]
        try:
            for entry in os.scandir(sdir):
                if entry.is_file() and entry.name.lower().endswith(exts):
                    slices.append(Path(entry.path))
        except OSError:
            slices = []
    slices.sort(key=lambda p: _natural_key(p.name))
    _slice_list_cache[key] = slices
    return slices


def slice_path(dataset_id: str, case_id: str, index: int) -> Optional[Path]:
    """第 index 张切片的文件路径，含越界与路径逃逸校验。"""
    if dataset_id not in DATASETS or not CASE_RE.match(case_id or ""):
        return None
    slices = list_slices(dataset_id, case_id)
    if not slices or index < 0 or index >= len(slices):
        return None
    p = slices[index]
    try:
        p.resolve().relative_to(DATA_ROOT.resolve())
    except ValueError:
        return None
    return p


def _read_case_text(dataset_id: str, case_id: str) -> str:
    cfg = DATASETS[dataset_id]
    tf = cfg.get("text_file")
    if not tf or not CASE_RE.match(case_id or ""):
        return ""
    p = _dataset_root(dataset_id) / case_id / tf
    try:
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        pass
    return ""


def _has_text(dataset_id: str, case_id: str) -> bool:
    cfg = DATASETS[dataset_id]
    tf = cfg.get("text_file")
    if not tf:
        return False
    return (_dataset_root(dataset_id) / case_id / tf).is_file()


def list_datasets() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for ds_id, cfg in DATASETS.items():
        available = _dataset_root(ds_id).is_dir()
        n_cases: Optional[int] = None
        if available:
            try:
                n_cases = len(list_case_names(ds_id))
            except OSError:
                n_cases = None
        out.append({
            "id": ds_id,
            "label": cfg["label"],
            "desc": cfg.get("desc", ""),
            "modality": cfg.get("modality", ""),
            "available": available,
            "n_cases": n_cases,
            "has_text": bool(cfg.get("text_file")),
        })
    return out


def list_case_cards(dataset_id: str, limit: int = 60, offset: int = 0) -> Dict[str, Any]:
    """采样一页病例卡片信息（id / 切片数 / 缩略图索引 / 是否有报告）。"""
    if dataset_id not in DATASETS:
        raise KeyError(dataset_id)
    names = list_case_names(dataset_id)
    total = len(names)
    page = names[offset:offset + limit]
    cards: List[Dict[str, Any]] = []
    for name in page:
        n = len(list_slices(dataset_id, name))
        if n == 0:
            continue
        cards.append({
            "dataset": dataset_id,
            "case_id": name,
            "n_slices": n,
            "thumb_index": n // 2,
            "has_text": _has_text(dataset_id, name),
        })
    return {
        "dataset": dataset_id,
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(cards),
        "cards": cards,
    }


def case_detail(dataset_id: str, case_id: str) -> Optional[Dict[str, Any]]:
    """单病例详情：切片数、缩略图索引、模态、报告文本。切片图通过 /gallery/slice 按索引获取。"""
    if dataset_id not in DATASETS:
        raise KeyError(dataset_id)
    if not CASE_RE.match(case_id or ""):
        return None
    slices = list_slices(dataset_id, case_id)
    if not slices:
        return None
    n = len(slices)
    cfg = DATASETS[dataset_id]
    return {
        "dataset": dataset_id,
        "dataset_label": cfg["label"],
        "case_id": case_id,
        "n_slices": n,
        "thumb_index": n // 2,
        "modality": cfg.get("modality", ""),
        "text": _read_case_text(dataset_id, case_id),
    }


def slice_media_type(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
