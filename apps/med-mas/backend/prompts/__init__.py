"""prompts: 提示词模板集中管理。

铁律：所有提示词必须在本包内定义，业务逻辑（agents/*、core/*）
禁止直接书写多行 prompt 字面量，只能从本包导入模板/构造函数。
"""

from __future__ import annotations


def escape_braces(text: str) -> str:
    """把字符串中的 ``{`` / ``}`` 双写，使其在 ``str.format`` 中被视为字面量。

    该 helper 供各 build 函数在传入 JSON / 用户内容前做防御式转义，
    防止业务数据中的花括号被误解释为占位符（触发 ``KeyError`` 或
    ``IndexError``）。
    """

    if text is None:
        return ""
    return text.replace("{", "{{").replace("}", "}}")


__all__ = ["escape_braces"]
