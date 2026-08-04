"""scripts.run_batch

批量并发跑一批病例（40 例场景）。asyncio.Semaphore 控制上限，
每例独立 try/except，一例挂不影响其它。

用法::

    # 跑 APP_DATA_ROOT 下全部 case
    python scripts/run_batch.py --out-dir /tmp/batch_reports --concurrency 8

    # 只跑指定 case_id 列表
    python scripts/run_batch.py --case-ids FA001 FA002 FA003 --mode live

    # mock 模式（快速烟测）
    python scripts/run_batch.py --mode mock

产出（out_dir 内）::

    <case_id>.md          — 9 段 Markdown 报告
    <case_id>.json        — 完整 API GeneratePlanResponse
    _summary.json         — 40 例汇总（status/duration_ms/error）
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# 允许 `python scripts/run_batch.py` 直跑
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument(
        "--data-root", default=None,
        help="病例根目录；默认取 APP_DATA_ROOT / data",
    )
    p.add_argument(
        "--case-ids", nargs="+", default=None,
        help="只跑指定 case_id（多个空格分开）；缺省则跑 --data-root 下所有子目录",
    )
    p.add_argument(
        "--out-dir", default="/tmp/med-mas-batch",
        help="输出目录（每例一份 md + json + 全局 _summary.json）",
    )
    p.add_argument(
        "--concurrency", type=int, default=None,
        help="并发上限；缺省取 APP_MAX_CONCURRENT_CASES（8）",
    )
    p.add_argument(
        "--mode", choices=("mock", "live"), default="live",
        help="mock 用内置 fake LLM/RAG（不消耗算力）；live 真调 122B + MedRAS",
    )
    return p.parse_args()


async def _run() -> int:
    args = _parse_args()

    if args.data_root:
        os.environ["APP_DATA_ROOT"] = args.data_root
    from backend.core.config import get_settings
    get_settings.cache_clear()

    from backend.utils.logger import configure_logging, get_logger
    configure_logging(force=True)
    log = get_logger("run_batch")

    # mock 模式：装 fake 客户端
    if args.mode == "mock":
        from scripts.run_from_data import _install_mocks
        _install_mocks()
        log.warning("run_batch.mock mode")

    settings = get_settings()

    # 拉取 case_id 列表
    if args.case_ids:
        case_ids = list(args.case_ids)
    else:
        from backend.api.diagnosis_service import scan_server_cases
        items = await scan_server_cases()
        case_ids = [it["case_id"] for it in items]
    if not case_ids:
        log.error("no case_id to run", extra={"data_root": settings.app.data_root})
        return 2

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    conc = args.concurrency or settings.app.max_concurrent_cases
    log.info(
        "run_batch.begin",
        extra={
            "n_cases": len(case_ids),
            "concurrency": conc,
            "mode": args.mode,
            "data_root": settings.app.data_root,
            "out_dir": str(out_dir),
        },
    )

    print(f"\n==> batch begin: {len(case_ids)} cases, concurrency={conc}, mode={args.mode}")
    print(f"    data_root = {settings.app.data_root}")
    print(f"    out_dir   = {out_dir}")

    from backend.api.diagnosis_service import generate_plan_for_case

    sem = asyncio.Semaphore(conc)
    t_all = time.perf_counter()

    async def _one(cid: str) -> Dict[str, Any]:
        async with sem:
            t0 = time.perf_counter()
            try:
                resp = await generate_plan_for_case(cid)
                # 落盘 md + json
                md_path = out_dir / f"{cid}.md"
                json_path = out_dir / f"{cid}.json"
                md_path.write_text(resp.get("plan_markdown") or "", encoding="utf-8")
                json_path.write_text(
                    json.dumps(resp, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                item = {
                    "case_id": cid,
                    "status": resp.get("status"),
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "n_citations": len(resp.get("citations") or []),
                    "n_warnings": len(resp.get("warnings") or []),
                    "human_review_needed": bool(resp.get("human_review_needed")),
                    "md_path": str(md_path),
                    "json_path": str(json_path),
                    "error": None,
                }
                print(
                    f"    [{item['status']:>12}] {cid:24}  "
                    f"{item['duration_ms']/1000:6.1f}s  "
                    f"cites={item['n_citations']}"
                    + (" ⚠human" if item["human_review_needed"] else "")
                )
                return item
            except Exception as exc:  # noqa: BLE001
                log.exception("run_batch.case failed", extra={"case_id": cid})
                item = {
                    "case_id": cid,
                    "status": "failed",
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                }
                print(f"    [      failed] {cid:24}  {item['error']}")
                return item

    items = await asyncio.gather(*(_one(c) for c in case_ids))

    summary = {
        "total": len(case_ids),
        "concurrency": conc,
        "mode": args.mode,
        "total_duration_ms": int((time.perf_counter() - t_all) * 1000),
        "n_done": sum(1 for it in items if it.get("status") == "done"),
        "n_needs_human": sum(1 for it in items if it.get("status") == "needs_human"),
        "n_failed": sum(1 for it in items if it.get("status") == "failed"),
        "items": items,
    }
    (out_dir / "_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8",
    )

    print(
        f"\n==> batch done in {summary['total_duration_ms']/1000:.1f}s: "
        f"done={summary['n_done']}, needs_human={summary['n_needs_human']}, "
        f"failed={summary['n_failed']}"
    )
    print(f"    summary => {out_dir / '_summary.json'}")

    log.info("run_batch.done", extra=summary)
    return 0 if summary["n_failed"] == 0 else 1


def main() -> int:
    return asyncio.run(_run())


if __name__ == "__main__":
    sys.exit(main())
