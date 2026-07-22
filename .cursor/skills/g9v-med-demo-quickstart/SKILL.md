---
name: g9v-med-demo-quickstart
description: >-
  Newbie entry router for the G9-V-Med-Demo medical multimodal demo. Use when a
  person who has never touched this project says they want to see the demo,
  start the demo, look at the chat UI, figure out where to begin, or asks
  generally how to use this project for the first time. Routes to the right
  detailed skill and gives the one-liner.
---

# med-integration-301 Quickstart

This is the entry skill for new people. It only routes — the heavy lifting lives in other skills.

## You want to...

| Intent | Read this skill | Try this command first |
| --- | --- | --- |
| 看 demo / 第一次启动 / 跟模型聊几句 | `.cursor/skills/g9v-med-demo-ops/SKILL.md` | `bash deploy_demo.sh` |
| 改 demo（加模型 / 调采样 / 改前端 / Think 模式 / SQLite） | `.cursor/skills/g9v-med-demo-guide/SKILL.md` | `cat docs/todo.md docs/changelog.md \| head -200` |
| 试战创伤 RAG 模式（前端 5177） | `.cursor/skills/war-trauma-rag-demo/SKILL.md` | `cd g9v_med && npm run dev:rag` |
| demo 挂了 / 端口冲突 / 模型列表加载失败 | `.cursor/skills/g9v-med-demo-ops/SKILL.md` 的 "Recover Common Failures" | 先看 `tmux ls`、`ss -tlnp \| grep -E ':5173\|:8000\|:8100'`、`nvidia-smi` |

## Minimal first-time path

1. 按 `.cursor/rules/project-memory.mdc` 读 `docs/todo.md`、`docs/changelog.md`、`docs/实验记录.md` 前 200 行，一句话总结当前焦点。
2. 用上面的表选意图，跳到对应详细 SKILL，按它的步骤来。
3. 不要在本 SKILL 里直接执行复杂命令——这只是路由。

## Must ask the user before running

- 是要复用现有 tmux session 还是重新启动？
- 用哪些 GPU？默认 `VLLM_GPUS=6,7`，但常常要根据 `nvidia-smi` 调整。
- 默认加载哪个模型？默认 `Qwen3.5-9B`。
- 端口换不换？默认 backend 8000 / frontend 5173 / vLLM 8100。

## Do not

- 不要不看 `nvidia-smi` 就 kill GPU 进程。
- 不要直接覆盖 `chat_history.db`。
- 不要 ignore `g9v-med-demo-ops` 的恢复清单去乱排查。
