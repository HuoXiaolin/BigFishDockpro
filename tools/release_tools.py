"""Version resources and explicit, non-destructive local delivery export."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from portable_dotnet import BASENAME as DOTNET_PORTABLE, digest as file_digest

ROOT = Path(__file__).resolve().parent.parent
SOURCE_ROOT_FILES=['dock.py','build.ps1','bootstrap.ps1','version.json','LICENSE','README.md','使用说明.md','CHANGELOG.md','CHANGELOG_HISTORY.md','.gitignore','1-启动.bat','2-关闭.bat','3-修复依赖.bat','4-调试启动.bat','references/BrimDeck-PIN.json','references/OpenQuota-PIN.json','references/Wisland-PIN.json','references/pyinstaller-6.16.0.tar.gz']
SOURCE_DIRECTORIES=['app','tests','tools','assets','docs','licenses','references/BrimDeck','references/Wisland','references/ShellStyler','references/MinHook']
SOURCE_FILES=SOURCE_ROOT_FILES+sorted(path.relative_to(ROOT).as_posix() for directory in SOURCE_DIRECTORIES for path in (ROOT/directory).rglob('*') if path.is_file() and not {'__pycache__','bin','obj','.git'}.intersection(path.relative_to(ROOT).parts) and path.suffix not in ('.pyc','.pyo'))



def prepare():
    metadata = json.loads((ROOT/'version.json').read_text(encoding='utf-8'))
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
    # A manually selected development version is consumed only by the next
    # successful delivery, when generated/version.json replaces the source.
    if not metadata.pop('pending_release', False) and metadata.get('last_successful_release_date') != today:
        major, minor, patch = map(int, metadata['version'].split('.'))
        patch += 1
        if patch >= 10:
            minor, patch = minor + 1, 0
        metadata['version'] = f'{major}.{minor}.{patch}'
    metadata['last_successful_release_date'] = today
    generated = ROOT/'artifacts/generated'
    generated.mkdir(parents=True, exist_ok=True)
    (generated/'version.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    ver = metadata['version']
    number = tuple(map(int, ver.split('.'))) + (0,)
    text = f'''VSVersionInfo(
 ffi=FixedFileInfo(filevers={number!r}, prodvers={number!r}, mask=0x3f, flags=0,
  OS=0x40004, fileType=1, subtype=0, date=(0,0)),
 kids=[StringFileInfo([StringTable('080404b0', [
  StringStruct('CompanyName', 'HuoXiaolin'),
  StringStruct('FileDescription', '大肥鱼Dock'),
  StringStruct('FileVersion', '{ver}.0'),
  StringStruct('ProductVersion', '{ver}'),
  StringStruct('ProductName', '大肥鱼Dock'),
  StringStruct('InternalName', 'BigFishDockpro'),
  StringStruct('OriginalFilename', 'BigFishDockpro.exe'),
  StringStruct('LegalCopyright', 'Upstream WWQ; modifications HuoXiaolin')
 ])]), VarFileInfo([VarStruct('Translation',[2052,1200])])])
'''
    (generated/'version_info.txt').write_text(text, encoding='utf-8')
    print(ver)


def copy_files(source, target):
    target.mkdir(parents=True, exist_ok=True)
    for path in source.rglob('*'):
        if path.is_file() and not path.is_symlink():
            dest = target/path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)


def deliver(source_dir, release_dir, skip_tests=False):
    # Only the named project's leaves are managed. Unknown files and .git survive.
    source, release = Path(source_dir).resolve(), Path(release_dir).resolve()
    if source.name != 'BigFishDockpro' or release.name != 'BigFishDockpro':
        raise ValueError('Delivery targets must be the explicitly named BigFishDockpro directories.')
    if source == ROOT or release == ROOT or source == release:
        raise ValueError('Delivery targets must be separate from the development workspace.')
    installer = ROOT/'release/BigFishDockpro-Setup-x64.exe'
    receipt_path=ROOT/'artifacts/build-validation.json'
    receipt=json.loads(receipt_path.read_text(encoding='utf-8-sig')) if receipt_path.exists() else {}
    if receipt.get('tests_skipped') and not skip_tests:raise RuntimeError('This build skipped tests; explicit --skip-tests is required.')
    if not installer.exists():raise RuntimeError('Build the installer before delivery.')
    if receipt and hashlib.sha256(installer.read_bytes()).hexdigest()!=receipt.get('installer_sha256'):raise RuntimeError('Installer does not match the current build receipt.')
    current_results=receipt.get('validation_results')
    if not skip_tests and current_results is not None:
        if not isinstance(current_results,list) or not current_results:raise RuntimeError('Current build has no validation results.')
        for item in current_results:
            result_path=(ROOT/item['path']).resolve()
            if not result_path.is_relative_to((ROOT/'artifacts').resolve()):raise RuntimeError('Validation path is outside project artifacts.')
            if hashlib.sha256(result_path.read_bytes()).hexdigest()!=item['sha256']:raise RuntimeError('Validation result changed after this build.')
            if not json.loads(result_path.read_text(encoding='utf-8-sig')).get('passed'):raise RuntimeError('Current build validation failed.')
    source_files = list(SOURCE_FILES)
    if receipt.get('local_cursor_styles'):
        # Keep the source mirror reproducible without adding local themes to its Git tree.
        cursor_root = ROOT / 'artifacts/local-cursor-styles'
        proof = next((item for item in current_results or [] if item['kind'] == 'local-cursor-payload'), None)
        proof_path = cursor_root / 'result.json'
        if (proof is None or (ROOT / proof['path']).resolve() != proof_path.resolve() or
                file_digest(proof_path) != proof['sha256']):
            raise RuntimeError('Local cursor styles require the current payload verification result.')
        files = json.loads(proof_path.read_text(encoding='utf-8'))['local_files']
        for name, expected in files.items():
            path = cursor_root / name
            if (path.parent != cursor_root or ':' in name or
                    (name != 'index.json' and not name.endswith('.tar.xz')) or file_digest(path) != expected):
                raise RuntimeError('Local cursor payload changed after verification.')
            source_files.append(path.relative_to(ROOT).as_posix())
    if not skip_tests and current_results is None and not (ROOT/'artifacts/bundle-test/result.json').exists():
        raise RuntimeError('A verified installer is required before delivery.')
    if not skip_tests and current_results is None and not json.loads((ROOT/'artifacts/bundle-test/result.json').read_text(encoding='utf-8'))['passed']:
        raise RuntimeError('Bundle test did not pass.')
    digest = file_digest(installer)
    packages = [(installer, digest)]
    single = ROOT/'release/BigFishDockpro.exe'
    if receipt.get('singlefile_sha256') or (not receipt and single.is_file()):
        if single.stat().st_mtime < installer.stat().st_mtime:
            raise RuntimeError('Rebuild the single-file artifact alongside the current installer before delivery.')
        result = ROOT/'artifacts/singlefile-test/result.json'
        if not skip_tests and current_results is None and (not result.exists() or not json.loads(result.read_text(encoding='utf-8')).get('passed')):
            raise RuntimeError('Single-file verification is required before delivery.')
        single_digest = file_digest(single)
        if receipt and single_digest!=receipt.get('singlefile_sha256'):raise RuntimeError('Single file does not match the current build receipt.')
        packages.append((single, single_digest))
    offline = ROOT/'release'/DOTNET_PORTABLE
    offline_hash = None
    if receipt.get('dotnet_portable_sha256'):
        offline_hash = file_digest(offline)
        if offline_hash != receipt.get('dotnet_portable_sha256'):
            raise RuntimeError('Self-contained .NET executable does not match the current build.')
        if not skip_tests:
            verified = next((item for item in (current_results or []) if item['kind']=='offline-dotnet-portable'), None)
            if not verified or json.loads((ROOT/verified['path']).read_text(encoding='utf-8')).get('executable_sha256') != offline_hash:
                raise RuntimeError('Standalone .NET executable and embedded bridge verification is required.')
        packages.append((offline, offline_hash))
    release.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        for package, expected in packages:
            with NamedTemporaryFile(dir=release, suffix='.pending', delete=False) as temporary:
                item = Path(temporary.name)
            staged.append((item, release/package.name))
            shutil.copy2(package, item)
            if file_digest(item) != expected:
                raise RuntimeError('Delivered package hash differs: '+package.name)
        for item, destination in staged:
            item.replace(destination)
    finally:
        for item, _ in staged:item.unlink(missing_ok=True)
    manifest = [expected+'  '+package.name for package, expected in packages]
    shutil.copy2(ROOT/'artifacts/generated/version.json', ROOT/'version.json')
    source.mkdir(parents=True, exist_ok=True)
    for name in source_files:
        destination=source/name;destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/name,destination)
    # Retire only explicitly listed, obsolete source files.
    layout=json.loads((ROOT/'tools/source_layout.json').read_text(encoding='utf-8'))
    for name in layout['legacy_flat_files'] + layout.get('retired_source_files', []):
        path=source/name
        if name not in source_files and path.resolve().is_relative_to(source) and path.is_file():path.unlink()
    source_hashes = []
    for path in sorted(source.rglob('*')):
        relative = path.relative_to(source)
        if '.git' in relative.parts or not path.is_file() or path.name == 'SOURCE_SHA256SUMS.txt':
            continue
        if relative.as_posix() not in source_files:
            continue
        source_hashes.append(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+relative.as_posix())
    (source/'SOURCE_SHA256SUMS.txt').write_text('\n'.join(source_hashes)+'\n', encoding='utf-8')
    for directory in [ROOT/'release', release]:
        (directory/'SHA256SUMS.txt').write_text('\n'.join(manifest)+'\n', encoding='utf-8')
    report = {'development': str(ROOT), 'source': str(source), 'release': str(release),
              'installer': installer.name, 'sha256': digest, 'dotnet_portable': offline.name if offline_hash else None,
              'dotnet_portable_sha256': offline_hash, 'source_files': len(source_hashes),
              'version': json.loads((ROOT/'version.json').read_text(encoding='utf-8'))['version'], 'tests_skipped':bool(skip_tests), 'test_scope':receipt.get('test_scope','full' if not skip_tests else 'none')}
    (ROOT/'artifacts/delivery.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare', 'deliver'])
    parser.add_argument('--skip-tests',action='store_true',help='Explicitly deliver a build without running tests.')
    parser.add_argument('--source', default=r'D:\Agant\Github_Source\BigFishDockpro')
    parser.add_argument('--release', default=r'D:\Agant\Github_Releases\BigFishDockpro')
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare()
    else:
        deliver(args.source, args.release, args.skip_tests)
