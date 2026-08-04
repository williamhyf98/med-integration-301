"""scripts.build_api_request

把一个患者数据目录（例如 ``data/FA001/110000_01_01_0001``）转换成
``/v1/diagnose`` 接口所需的 JSON 请求体，便于用 ``curl -d @file`` 演示
HTTP 接口。

用法::

    # 打印到 stdout
    python scripts/build_api_request.py --data-dir data/FA001/110000_01_01_0001 --patient-id FA001

    # 存到文件
    python scripts/build_api_request.py \
        --data-dir data/FA001/110000_01_01_0001 \
        --patient-id FA001 \
        --out /tmp/fa001_request.json

    # 然后 curl 提交
    curl -X POST http://127.0.0.1:8081/v1/diagnose \
         -H "Content-Type: application/json" \
         --data-binary @/tmp/fa001_request.json | jq .

产出的 JSON 结构与 :class:`backend.api.schemas.DiagnoseRequest` 对齐：

    {
        "patient_id": "FA001",
        "raw_bundle": {
            "patient_id": "FA001",
            "xml_documents": [...],
            "dicom_series": [...],   # 只含元数据，图片资产由服务器 orchestrator 现场渲染
            "ecg_records": [...],    # 同上，signal/image 资产由服务器生成
            "intake_meta": {...}
        },
        "client_trace_id": null
    }
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 允许 `python scripts/build_api_request.py` 直接运行时也能 import scripts.*
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", required=True, help="患者原始数据目录（含 医学影像/检查报告/等子目录）")
    parser.add_argument("--patient-id", default=None,
                        help="患者标识；默认取 --data-dir 的目录名")
    parser.add_argument("--out", default=None,
                        help="写入的 JSON 文件路径；缺省打印到 stdout")
    parser.add_argument("--client-trace-id", default=None,
                        help="可选：客户端追踪 id，用于跨端串日志")
    args = parser.parse_args()

    root = Path(args.data_dir).resolve()
    if not root.exists():
        print(f"data dir not found: {root}", file=sys.stderr)
        return 2

    patient_id = args.patient_id or root.name

    # 复用 run_from_data 已有的目录扫描 + parser 拼装逻辑
    from scripts.run_from_data import _build_bundle_from_dirs

    bundle = _build_bundle_from_dirs(patient_id=patient_id, root=root)
    total = (
        len(bundle.xml_documents)
        + len(bundle.dicom_series)
        + len(bundle.ecg_records)
    )
    if total == 0:
        print(f"warn: no XML / DICOM / ECG detected under {root}", file=sys.stderr)

    request_body = {
        "patient_id": patient_id,
        "raw_bundle": bundle.model_dump(mode="json"),
        "client_trace_id": args.client_trace_id,
    }
    text = json.dumps(request_body, ensure_ascii=False, indent=2)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text, encoding="utf-8")
        print(
            f"==> wrote {out_path}  ({len(text)} bytes, "
            f"n_xml={len(bundle.xml_documents)}, "
            f"n_dicom={len(bundle.dicom_series)}, "
            f"n_ecg={len(bundle.ecg_records)})",
            file=sys.stderr,
        )
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
