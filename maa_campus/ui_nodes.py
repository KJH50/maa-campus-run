"""uiautomator 层级解析与按控件 bounds 精确点击。

为什么需要：MaaFramework 的 OCR 点击按「文字识别框」定位，Compose 页面里
「结束」按钮旁边常有说明文案（如「结束并恢复」「松手停止移动」），OCR 可能
命中说明文字而点错位置。uiautomator 能拿到控件真实 bounds，按 bounds 中心
点击更稳，也便于在日志里留下可复现的坐标。

本模块只做纯解析，不碰设备：device 交互在 adb.uiautomator_dump()，
点击在 flow.tap_ui_text()（含重试）。
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass

_BOUNDS_RE = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")


@dataclass(frozen=True)
class UiNode:
    """一个 uiautomator 节点（只保留点击决策需要的字段）。"""

    text: str
    desc: str
    resource_id: str
    klass: str
    package: str
    bounds: tuple[int, int, int, int]
    clickable: bool
    enabled: bool

    @property
    def label(self) -> str:
        return self.text or self.desc

    @property
    def width(self) -> int:
        return max(0, self.bounds[2] - self.bounds[0])

    @property
    def height(self) -> int:
        return max(0, self.bounds[3] - self.bounds[1])

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def visible(self) -> bool:
        """bounds 非零且启用：Compose 常把不可见节点导出成 [0,0][0,0]。"""
        return self.enabled and self.width > 0 and self.height > 0

    def center(self) -> tuple[int, int]:
        x = self.bounds[0] + self.width // 2
        y = self.bounds[1] + self.height // 2
        return x, y


def _parse_bounds(raw: str) -> tuple[int, int, int, int] | None:
    m = _BOUNDS_RE.search(raw or "")
    if not m:
        return None
    return tuple(int(g) for g in m.groups())  # type: ignore[return-value]


def parse_dump(xml_text: str) -> list[UiNode]:
    """解析 uiautomator dump 的 XML；不是合法 XML 时返回空列表。"""
    if not xml_text or "<hierarchy" not in xml_text:
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    nodes: list[UiNode] = []
    for el in root.iter("node"):
        bounds = _parse_bounds(el.get("bounds") or "")
        if bounds is None:
            continue
        nodes.append(
            UiNode(
                text=(el.get("text") or "").strip(),
                desc=(el.get("content-desc") or "").strip(),
                resource_id=(el.get("resource-id") or "").strip(),
                klass=(el.get("class") or "").strip(),
                package=(el.get("package") or "").strip(),
                bounds=bounds,
                clickable=(el.get("clickable") or "").lower() == "true",
                enabled=(el.get("enabled") or "").lower() != "false",
            )
        )
    return nodes


def packages(nodes: list[UiNode]) -> set[str]:
    """层级里出现过的包名（用于确认 dump 是不是目标 App 的界面）。"""
    return {n.package for n in nodes if n.package}


def has_package(nodes: list[UiNode], package: str) -> bool:
    return bool(package) and package in packages(nodes)


def _matcher(patterns: list[str], exact: bool):
    compiled: list[re.Pattern[str]] = []
    for pattern in patterns:
        try:
            compiled.append(re.compile(pattern))
        except re.error:
            compiled.append(re.compile(re.escape(pattern)))
    if exact:
        return lambda text: any(p.fullmatch(text) for p in compiled)
    return lambda text: any(p.search(text) for p in compiled)


def find_node(nodes: list[UiNode], patterns: list[str], *, exact: bool = True,
              package: str | None = None, include_desc: bool = True) -> UiNode | None:
    """按文字（可选 content-desc）找最合适的可点击目标。

    选择顺序：可见 > 文本完全匹配 > clickable > 面积更小（更内层，避免点到
    整屏容器）。返回 None 表示没找到。
    """
    if not nodes:
        return None
    match = _matcher(patterns, exact)
    candidates: list[UiNode] = []
    for node in nodes:
        if not node.visible:
            continue
        if package and node.package and node.package != package:
            continue
        text_hit = bool(node.text) and match(node.text)
        desc_hit = include_desc and bool(node.desc) and match(node.desc)
        if not (text_hit or desc_hit):
            continue
        candidates.append(node)
    if not candidates:
        return None
    candidates.sort(key=lambda n: (0 if n.text else 1, 0 if n.clickable else 1, n.area))
    return candidates[0]


def find_clickable_at(nodes: list[UiNode], x: int, y: int, *,
                      package: str | None = None) -> UiNode | None:
    """找到包含指定点的最小可点击节点。

    用于把 OCR 定位到的文字点对齐到控件真实 bounds 中心（部分 Compose 页面
    只给父容器 bounds，文字节点是 [0,0][0,0]）。
    """
    best: UiNode | None = None
    for node in nodes:
        if not node.visible or not node.clickable:
            continue
        if package and node.package and node.package != package:
            continue
        left, top, right, bottom = node.bounds
        if left <= x <= right and top <= y <= bottom:
            if best is None or node.area < best.area:
                best = node
    return best

