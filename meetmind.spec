# PyInstaller build file. Run: python -m PyInstaller --noconfirm meetmind.spec
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

from scripts.diagnose import DEPENDENCIES, SOURCE_ONLY

datas = [("dictionary/keywords.json", "dictionary"), ("assets/icon.ico", "assets")]
datas += collect_data_files("faster_whisper") + collect_data_files("arabic_reshaper")
for distribution in DEPENDENCIES:
    if distribution not in SOURCE_ONLY:
        datas += copy_metadata(distribution)

analysis = Analysis(
    ["main.py"],
    pathex=["."],
    datas=datas,
    binaries=collect_dynamic_libs("ctranslate2"),
    hiddenimports=["gui.main_window"],
    excludes=["tkinter", *SOURCE_ONLY, "PySide6.QtWebEngineCore", "PySide6.QtQml"],
)
exe = EXE(
    PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True,
    name="MeetMindAI", console=False, icon="assets/icon.ico",
)
COLLECT(exe, analysis.binaries, analysis.datas, name="MeetMindAI")
