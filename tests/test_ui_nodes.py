"""uiautomator 层级解析：按文案找控件、按 bounds 算点击坐标。"""

from maa_campus import ui_nodes

DUMP = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="yx.c520.xyz"
        clickable="false" enabled="true" bounds="[0,0][1080,1920]">
    <node index="0" text="" class="android.view.View" package="yx.c520.xyz"
          clickable="true" enabled="true" bounds="[300,1600][780,1700]">
      <node index="0" text="结束" class="android.widget.TextView" package="yx.c520.xyz"
            clickable="false" enabled="true" bounds="[400,1620][680,1680]" />
    </node>
    <node index="1" text="结束并恢复" class="android.widget.TextView" package="yx.c520.xyz"
          clickable="false" enabled="true" bounds="[60,1500][260,1560]" />
    <node index="2" text="结束" class="android.widget.TextView" package="yx.c520.xyz"
          clickable="false" enabled="true" bounds="[0,0][0,0]" />
    <node index="3" text="确定结束" class="android.widget.TextView" package="yx.c520.xyz"
          clickable="false" enabled="true" bounds="[540,1100][800,1180]" />
    <node index="4" text="" content-desc="关闭" class="android.view.View" package="yx.c520.xyz"
          clickable="true" enabled="true" bounds="[980,60][1060,140]" />
    <node index="5" text="删除" class="android.widget.TextView" package="com.other.app"
          clickable="true" enabled="true" bounds="[10,10][100,100]" />
  </node>
</hierarchy>
"""


def test_parse_dump_reads_fields():
    nodes = ui_nodes.parse_dump(DUMP)
    assert len(nodes) == 8
    root = nodes[0]
    assert root.package == "yx.c520.xyz"
    assert root.bounds == (0, 0, 1080, 1920)
    assert root.visible is True


def test_parse_dump_rejects_invalid_xml():
    assert ui_nodes.parse_dump("not xml") == []
    assert ui_nodes.parse_dump("") == []


def test_find_node_exact_match_skips_zero_bounds_and_picks_innermost():
    nodes = ui_nodes.parse_dump(DUMP)
    node = ui_nodes.find_node(nodes, ["^结束$"])
    assert node is not None
    assert node.text == "结束"
    assert node.bounds == (400, 1620, 680, 1680)
    assert node.center() == (540, 1650)


def test_find_node_does_not_match_substring_by_default():
    nodes = ui_nodes.parse_dump(DUMP)
    node = ui_nodes.find_node(nodes, ["^结束$"])
    assert node is not None and node.text == "结束"
    # 非精确模式下「结束」也能匹配到「结束并恢复」，但应优先最小面积
    loose = ui_nodes.find_node(nodes, ["结束"], exact=False)
    assert loose is not None
    assert loose.area <= nodes[1].area


def test_find_node_content_desc():
    nodes = ui_nodes.parse_dump(DUMP)
    node = ui_nodes.find_node(nodes, ["^关闭$"])
    assert node is not None
    assert node.desc == "关闭"
    assert node.center() == (1020, 100)


def test_find_node_package_filter():
    nodes = ui_nodes.parse_dump(DUMP)
    assert ui_nodes.find_node(nodes, ["^删除$"], package="yx.c520.xyz") is None
    assert ui_nodes.find_node(nodes, ["^删除$"], package="com.other.app") is not None
    assert ui_nodes.has_package(nodes, "yx.c520.xyz") is True
    assert ui_nodes.has_package(nodes, "com.none") is False


def test_find_node_missing_returns_none():
    nodes = ui_nodes.parse_dump(DUMP)
    assert ui_nodes.find_node(nodes, ["^开始跑步$"]) is None
    assert ui_nodes.find_node([], ["^结束$"]) is None


def test_node_center_and_visibility():
    node = ui_nodes.UiNode(text="x", desc="", resource_id="", klass="", package="p",
                           bounds=(10, 20, 30, 60), clickable=False, enabled=True)
    assert node.center() == (20, 40)
    hidden = ui_nodes.UiNode(text="x", desc="", resource_id="", klass="", package="p",
                             bounds=(0, 0, 0, 0), clickable=False, enabled=True)
    assert hidden.visible is False
    disabled = ui_nodes.UiNode(text="x", desc="", resource_id="", klass="", package="p",
                               bounds=(0, 0, 10, 10), clickable=False, enabled=False)
    assert disabled.visible is False


CONTAINER_DUMP = """<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node text="" package="yx.c520.xyz" clickable="true" enabled="true" bounds="[0,0][1080,1920]" />
  <node text="" package="yx.c520.xyz" clickable="true" enabled="true" bounds="[100,1500][900,1800]" />
  <node text="" package="yx.c520.xyz" clickable="false" enabled="true" bounds="[400,1600][700,1750]" />
  <node text="" package="yx.c520.xyz" clickable="true" enabled="true" bounds="[0,0][0,0]" />
</hierarchy>
"""


def test_find_clickable_at_picks_smallest_container():
    nodes = ui_nodes.parse_dump(CONTAINER_DUMP)
    node = ui_nodes.find_clickable_at(nodes, 500, 1650, package="yx.c520.xyz")
    assert node is not None
    assert node.bounds == (100, 1500, 900, 1800)  # 比整屏容器更小


def test_find_clickable_at_returns_none_outside_or_other_package():
    nodes = ui_nodes.parse_dump(CONTAINER_DUMP)
    assert ui_nodes.find_clickable_at(nodes, 2000, 2000, package="yx.c520.xyz") is None
    assert ui_nodes.find_clickable_at(nodes, 500, 1650, package="com.other.app") is None

