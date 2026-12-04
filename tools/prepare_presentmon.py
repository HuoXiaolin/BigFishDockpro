"""Prepare PresentMon and the small desktop frame-counting helper."""
import argparse
import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from urllib.request import Request,urlopen

from PyInstaller.utils.win32.icon import CopyIcons_FromIco

ROOT=Path(__file__).resolve().parents[1]
URL='https://github.com/GameTechDev/PresentMon/releases/download/v2.3.1/PresentMon-2.3.1-x64.exe'
SHA='364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c'
TARGET=ROOT/'artifacts'/'presentmon'/'PresentMon.exe'
ORIGINAL=TARGET.with_name('PresentMon-2.3.1-original.exe')
APP_ICON=ROOT/'assets'/'dock.ico'

def verified(path):
    return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == SHA


def prepare():
    import pefile

    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if not verified(ORIGINAL):
        if verified(TARGET):
            data = TARGET.read_bytes()
        else:
            with urlopen(Request(URL, headers={'User-Agent': 'BigFishDockpro-build'}), timeout=35) as response:
                data = response.read(4 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != SHA:
            raise ValueError('PresentMon does not match the official x64 release digest.')
        pending = ORIGINAL.with_suffix('.pending')
        pending.write_bytes(data)
        os.replace(pending, ORIGINAL)

    staged = TARGET.with_suffix('.pending.exe')
    shutil.copyfile(ORIGINAL, staged)
    CopyIcons_FromIco(str(staged), [str(APP_ICON)])
    # An icon resource changes the Authenticode hash of the derivative.
    with pefile.PE(str(staged)) as image, pefile.PE(str(ORIGINAL)) as vendor:
        directory = image.OPTIONAL_HEADER.DATA_DIRECTORY[4]
        directory.VirtualAddress = directory.Size = 0
        source_code = next(section for section in vendor.sections if section.Name.rstrip(b'\0') == b'.text')
        packaged_code = next(section for section in image.sections if section.Name.rstrip(b'\0') == b'.text')
        if source_code.get_data() != packaged_code.get_data():
            raise ValueError('Adding the PresentMon icon changed executable code.')
        image.OPTIONAL_HEADER.CheckSum = image.generate_checksum()
        staged.write_bytes(image.write())
    os.replace(staged, TARGET)
    return TARGET

def prepare_desktop_probe(toolchain):
    source = ROOT/'tools'/'DesktopFrameProbe.cpp'
    compiler = toolchain.resolve()/'mingw'/'mingw64'/'bin'/'g++.exe'
    target = TARGET.with_name('DesktopFrameProbe.exe')
    stamp = target.with_suffix('.sha256')
    args = ['-std=c++17', '-O2', '-static', '-Wall', '-Wextra', '-Werror']
    fingerprint = hashlib.sha256(source.read_bytes() + APP_ICON.read_bytes() + os.fsencode(compiler) +
                                 subprocess.check_output([compiler, '-dumpfullversion']) +
                                 ' '.join(args).encode('ascii')).hexdigest()
    if not target.is_file() or not stamp.is_file() or stamp.read_text('ascii') != fingerprint:
        staged = target.with_suffix('.pending.exe')
        subprocess.run([compiler, *args, str(source), '-o', str(staged), '-ld3d11', '-ldxgi', '-ldxguid'], check=True)
        CopyIcons_FromIco(str(staged), [str(APP_ICON)])
        os.replace(staged, target)
        stamp.write_text(fingerprint, encoding='ascii')
    return target


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--toolchain', type=Path, default=Path(r'D:\Agant\toolchain'))
    print(prepare())
    print(prepare_desktop_probe(parser.parse_args().toolchain))
