"""adb 封装：uiautomator dump 必须容忍「文件已写出但进程非 0 退出」（MuMu/Android 15 会 SIGSEGV）。"""

from maa_campus.adb import Adb, AdbError


class FakeAdb(Adb):
    def __init__(self, dump_fails: bool = True, xml: str = "<hierarchy><node/></hierarchy>"):
        super().__init__("adb.exe", "127.0.0.1:1")
        self.dump_fails = dump_fails
        self.xml = xml
        self.calls: list[str] = []

    def shell(self, cmd: str, timeout: int = 30) -> str:
        self.calls.append(cmd)
        if cmd.startswith("uiautomator dump") and self.dump_fails:
            raise AdbError("adb 失败(139): uiautomator dump")  # 模拟 SIGSEGV 退出
        if cmd.startswith("cat "):
            return self.xml
        return ""


def test_uiautomator_dump_tolerates_nonzero_exit():
    """dump 命令以 139 退出但文件已写出时，仍应读到 XML。"""
    adb = FakeAdb(dump_fails=True)
    xml = adb.uiautomator_dump()
    assert xml.startswith("<hierarchy")
    assert any(c.startswith("uiautomator dump") for c in adb.calls)
    assert any(c.startswith("cat ") for c in adb.calls)
    assert any(c.startswith("rm -f ") for c in adb.calls)


def test_uiautomator_dump_returns_empty_when_no_xml():
    adb = FakeAdb(dump_fails=False, xml="")
    assert adb.uiautomator_dump() == ""
    # 完整 dump 拿不到时用 --compressed 再试一次
    assert any("--compressed" in c for c in adb.calls)


def test_uiautomator_dump_accepts_compressed_fallback():
    class CompressedOnly(FakeAdb):
        def shell(self, cmd: str, timeout: int = 30) -> str:
            self.calls.append(cmd)
            if cmd.startswith("cat "):
                return "<hierarchy/>" if any("--compressed" in c for c in self.calls) else ""
            return ""

    adb = CompressedOnly(dump_fails=False)
    assert adb.uiautomator_dump() == "<hierarchy/>"
