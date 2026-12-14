"""Rebuild the GUI launcher using Windows' built-in .NET Framework compiler."""

import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def build():
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    output = HERE.parent / "唇迹.exe"
    subprocess.run(
        [
            str(compiler),
            "/nologo",
            "/codepage:65001",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/reference:System.Windows.Forms.dll",
            "/win32icon:" + str(HERE / "icon.ico"),
            "/out:" + str(output),
            str(HERE / "Launcher.cs"),
        ],
        check=True,
    )
    print(output)


if __name__ == "__main__":
    build()
