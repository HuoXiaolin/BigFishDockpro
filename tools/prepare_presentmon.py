"""Prepare PresentMon and the small desktop frame-counting helper."""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request,urlopen
from zipfile import ZipFile

from PyInstaller.utils.win32.icon import CopyIcons_FromIco

ROOT=Path(__file__).resolve().parents[1]
URL='https://github.com/GameTechDev/PresentMon/releases/download/v2.3.1/PresentMon-2.3.1-x64.exe'
SHA='364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c'
TARGET=ROOT/'artifacts'/'presentmon'/'PresentMon.exe'
ORIGINAL=TARGET.with_name('PresentMon-2.3.1-original.exe')
APP_ICON=ROOT/'assets'/'dock.ico'
SOURCE_URL='https://codeload.github.com/GameTechDev/PresentMon/zip/refs/tags/v2.3.1'
SOURCE_SHA='93eac1c91fdca07f3a6331789ca32ac310ca438e82d15de3fb2c44dabd281305'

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
    library = target.with_suffix('.dll')
    if (not target.is_file() or not library.is_file() or not stamp.is_file()
            or stamp.read_text('ascii') != fingerprint):
        staged = target.with_suffix('.pending.exe')
        staged_dll = library.with_suffix('.pending.dll')
        libraries = ['-ld3d11', '-ldxgi', '-ldxguid']
        subprocess.run([compiler, *args, str(source), '-o', str(staged), *libraries], check=True)
        subprocess.run([compiler, *args, '-shared', '-DDOCK_COMPONENT', str(source),
                        '-o', str(staged_dll), *libraries], check=True)
        CopyIcons_FromIco(str(staged), [str(APP_ICON)])
        os.replace(staged, target)
        os.replace(staged_dll, library)
        stamp.write_text(fingerprint, encoding='ascii')
    return target


def prepare_component(toolchain):
    """Build the pinned console collector as a native module for the Dock executable."""
    compiler = toolchain.resolve() / 'shell_styler/compiler/bin/clang++.exe'
    wrapper = Path(__file__).with_name('PresentMonComponent.cpp').resolve()
    compatibility = Path(__file__).with_name('presentmon_sdk.h').resolve()
    target = TARGET.with_suffix('.dll')
    stamp = target.with_suffix('.dll.sha256')
    version = subprocess.check_output([compiler, '--version'])
    fingerprint = hashlib.sha256(
        SOURCE_SHA.encode('ascii') + wrapper.read_bytes() + compatibility.read_bytes()
        + Path(__file__).read_bytes() + version + os.fsencode(compiler),
    ).hexdigest()
    if target.is_file() and stamp.is_file() and stamp.read_text('ascii') == fingerprint:
        return target
    archive = TARGET.with_name('source-v2.3.1.zip')
    if not archive.is_file():
        with urlopen(Request(SOURCE_URL, headers={'User-Agent': 'BigFishDockpro-build'}), timeout=85) as source:
            data = source.read(128 * 1024 * 1024 + 1)
        if hashlib.sha256(data).hexdigest() != SOURCE_SHA:
            raise ValueError('Unexpected PresentMon 2.3.1 source archive')
        pending = archive.with_suffix('.pending')
        pending.write_bytes(data)
        pending.replace(archive)
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != SOURCE_SHA:
            raise ValueError('PresentMon source archive checksum mismatch')

    with tempfile.TemporaryDirectory(prefix='component-', dir=TARGET.parent) as directory:
        build = Path(directory)
        with ZipFile(archive) as source:
            source.extractall(build)
        project = build / 'PresentMon-2.3.1'
        (build / 'generated').mkdir()
        (build / 'generated/version.h').write_text('#define PRESENT_MON_VERSION "2.3.1"\n', encoding='ascii')
        hidden_enum = re.compile(r'static (\w+)(\s+const\s+\1\s*=\s*)\(\1\)')
        for header in (project / 'PresentData/ETW').glob('*.h'):
            code = header.read_text(encoding='utf-8-sig')
            match = re.search(r'\bnamespace\s+(\w+)\s*\{', code)
            if match:
                scope = match[1]
                code = hidden_enum.sub(
                    lambda enum: f'static {scope}::{enum[1]}{enum[2]}({scope}::{enum[1]})', code,
                )
                header.write_text(code, encoding='utf-8')
        consumer = project / 'PresentData/PresentMonTraceConsumer.cpp'
        code = consumer.read_text(encoding='utf-8-sig')
        code = re.sub(
            r'\bD3DPRESENT_(DONOTFLIP|FLIPRESTART|FORCEIMMEDIATE)\b',
            lambda flag: f'static_cast<uint32_t>(Microsoft_Windows_D3D9::D3D9PresentFlags::{flag[0]})',
            code,
        )
        consumer.write_text(code, encoding='utf-8')
        sources = [*sorted((project / 'PresentMon').glob('*.cpp')),
                   *sorted((project / 'PresentData').glob('*.cpp')),
                   project / 'IntelPresentMon/CommonUtilities/Hash.cpp', wrapper]
        # MSVC interprets bare %s in wprintf as wide. Use %ls explicitly for
        # the help, errors and CSV process names on the LLVM-MinGW runtime.
        wide_string = re.compile(r'L"(?:\\.|[^"\\])*"')
        wide_percent_s = re.compile(r'%(?P<width>[-+ #0]*[0-9*]*(?:\.[0-9*]+)?)s')
        for source in sources:
            if source == wrapper:
                continue
            code = source.read_text(encoding='utf-8-sig')
            normalized = wide_string.sub(lambda match: wide_percent_s.sub(r'%\g<width>ls', match[0]), code)
            if normalized != code:
                source.write_text(normalized, encoding='utf-8')
        args = [str(compiler), '--target=x86_64-w64-windows-gnu', '-std=c++23', '-O2', '-DNDEBUG',
                '-D_WIN32_WINNT=0x0a00', '-DWIN32_LEAN_AND_MEAN', '-DUNICODE', '-D_UNICODE', '-DNOMINMAX',
                '-fms-extensions', '-Wno-nonportable-include-path', '-Wno-macro-redefined',
                '-static', '-shared', '-I'+str(build), '-include', str(compatibility)]
        staged = build / target.name
        result = subprocess.run([*args, *map(str, sources), '-ladvapi32', '-lshell32', '-ltdh', '-luser32',
                                 '-lole32', '-ldxguid', '-o', str(staged)], cwd=build, timeout=240,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8',
                                errors='replace')
        if result.returncode:
            errors = [line for line in result.stdout.splitlines() if 'error:' in line or 'undefined symbol' in line]
            raise RuntimeError('\n'.join(errors) or result.stdout[-5000:])
        staged.replace(target)
    stamp.write_text(fingerprint, encoding='ascii')
    return target


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--toolchain', type=Path, default=Path(r'D:\Agant\toolchain'))
    options = parser.parse_args()
    print(prepare())
    print(prepare_desktop_probe(options.toolchain))
    print(prepare_component(options.toolchain))
