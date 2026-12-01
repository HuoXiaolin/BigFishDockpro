"""Build the Dock's small CPU rasterizer with the existing Windows toolchain."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


def prepare(toolchain):
    root = Path(__file__).resolve().parents[1]
    source = root/'tools'/'DockRefraction.cpp'
    target = root/'artifacts'/'dock-render'/'DockRefraction.dll'
    compiler = toolchain/'mingw'/'mingw64'/'bin'/'g++.exe'
    flags = ['-std=c++17','-O3','-shared','-static','-s','-Wall','-Wextra','-Werror']
    stamp = target.with_suffix('.sha256')
    version = subprocess.check_output([compiler, '-dumpfullversion'])
    fingerprint = hashlib.sha256(source.read_bytes()+version+' '.join(flags).encode()).hexdigest()
    if not target.is_file() or not stamp.is_file() or stamp.read_text('ascii') != fingerprint:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            staged = Path(temp)/target.name
            subprocess.run([compiler,*flags,source,'-o',staged], check=True)
            os.replace(staged,target)
        stamp.write_text(fingerprint,encoding='ascii')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--toolchain',type=Path,default=Path(r'D:\Agant\toolchain'))
    print(prepare(parser.parse_args().toolchain))
