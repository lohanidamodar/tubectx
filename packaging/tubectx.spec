# Builds one self-contained program: pyinstaller packaging/tubectx.spec
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ["entry.py"],
    datas=collect_data_files("tubectx", includes=["*.md"]),
    excludes=["tkinter"],
)
# The Google library carries descriptions of hundreds of APIs. Only YouTube's is needed, and
# leaving the rest out makes the program much smaller and faster to start.
a.datas = [d for d in a.datas if "discovery_cache" not in d[0] or d[0].endswith("youtube.v3.json")]
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="tubectx", console=True, upx=False)
