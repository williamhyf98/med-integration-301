"""
backend.parsers.wsi
-------------------

WSI（Whole-Slide Image，全切片病理影像）解析子包。参考
:mod:`backend.parsers.dicom` 的组织方式：本子包提供底层"目录 → PNG + manifest"
的适配器；上层门面 :mod:`backend.parsers.wsi_parser` 负责调用适配器、做
缓存、并把结果转成 :class:`backend.core.state.RawDicomSeries`
（``modality="WSI"``），复用 vision_specialist 的判读通路。

支持格式
~~~~~~~~
- ``.svs`` —— Aperio SVS
- ``.ndpi`` —— Hamamatsu NDPI

关键差异点（相对 DICOM）
~~~~~~~~~~~~~~~~~~~~~~~~
- WSI 单文件通常几百 MB - 数 GB（金字塔多分辨率），**永远不加载全分辨率**
- 每张 WSI 输出：``Image/*_thumbnail.png`` + ``Image/*_level{N}.png``
  （每 pyramid level 一张 <=1024px 缩略图）+ ``Associated/*.png``（label/macro）
- 依赖 openslide-python + openslide-bin（都是 pip 可装的 wheel）
"""

from backend.parsers.wsi.adapter import (
    WSI_SUFFIXES,
    export_wsi_images,
)

__all__ = ["WSI_SUFFIXES", "export_wsi_images"]
