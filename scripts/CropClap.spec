from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).parent
data, binaries, hidden = collect_all("mediapipe")
data += [(str(root / f), f) for f in ("models", "assets", "firmware")]
a = Analysis([str(root / "main.py")], pathex=[str(root)], datas=data, binaries=binaries, hiddenimports=hidden, excludes=["tkinter"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="CropClap", console=False, icon=str(root / "assets" / "cropclap.ico"))
COLLECT(exe, a.binaries, a.datas, name="CropClap")
