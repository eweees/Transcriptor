"""Build the Windows installer and portable ZIP from a clean checkout."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILD = REPO / 'build'
APP = BUILD / 'TranscriptionStudio'
DIST = REPO / 'dist'
VERSION = (REPO / 'VERSION').read_text(encoding='ascii').strip()
MODEL_REVISION = '180301a192bb45bc2b2ca122e0d4aab24ffe7a96'


def run(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def download(url, destination, expected=None):
    destination.parent.mkdir(parents=True, exist_ok=True)
    cache_root = os.environ.get('TRANSCRIPTOR_BUILD_CACHE')
    cached = Path(cache_root) / expected if cache_root and expected else None
    if cached and cached.is_file():
        with cached.open('rb') as stream:
            valid = hashlib.file_digest(stream, 'sha256').hexdigest() == expected
        if valid:
            shutil.copyfile(cached, destination)
            print('Verified cache:', destination.name, flush=True)
            return
    partial = destination.with_suffix(destination.suffix + '.part')
    for attempt in range(3):
        try:
            print('Downloading', destination.name, flush=True)
            with urllib.request.urlopen(url, timeout=120) as source, partial.open('wb') as target:
                shutil.copyfileobj(source, target)
            actual = hashlib.sha256(partial.read_bytes()).hexdigest()
            if expected and actual != expected:
                raise ValueError(f'Checksum failed for {destination.name}: {actual}')
            partial.replace(destination)
            return
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2)


def archive(folder, target, prefix=''):
    with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for file in sorted(folder.rglob('*')):
            if file.is_file() and '__pycache__' not in file.parts and file.suffix != '.pyc':
                output.write(file, (Path(prefix) / file.relative_to(folder)).as_posix())
    with zipfile.ZipFile(target) as output:
        if output.testzip():
            raise RuntimeError(f'ZIP integrity check failed: {target}')


def main():
    if os.name != 'nt':
        raise RuntimeError('Build on Windows x64.')
    if APP.exists():
        raise RuntimeError('Use a clean build directory.')
    shutil.copytree(REPO / 'src/transcriptor', APP, ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(REPO / 'licenses', APP / 'licenses')
    for name in ('VERSION', 'LICENSE', 'THIRD_PARTY_NOTICES.md'):
        shutil.copy2(REPO / name, APP / name)
    assets = json.loads((REPO / 'assets/runtime-assets.json').read_text(encoding='utf-8-sig'))
    for relative, encoded in assets.items():
        target = APP / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(encoded))

    env = dict(os.environ, UV_PYTHON_INSTALL_DIR=str(BUILD / 'python'))
    run('uv', 'python', 'install', '3.12.16', env=env)
    location = subprocess.check_output(['uv', 'python', 'find', '--managed-python', '3.12.16'], env=env, text=True).strip()
    prefix = Path(subprocess.check_output([location, '-c', 'import sys; print(sys.base_prefix)'], text=True).strip())
    shutil.copytree(prefix, APP / 'runtime')
    python = APP / 'runtime/python.exe'
    wheelhouse = os.environ.get('TRANSCRIPTOR_WHEELHOUSE')
    wheel_options = ['--no-index', '--find-links', wheelhouse] if wheelhouse else []
    run('uv', 'pip', 'install', '--python', python, '--break-system-packages',
        '--require-hashes', '--index-strategy', 'unsafe-best-match',
        *wheel_options, '-r', REPO / 'requirements/windows.lock')
    run(python, REPO / 'tools/make_brand.py', APP)

    model_base = f'https://huggingface.co/ai-sage/GigaAM-v4/resolve/{MODEL_REVISION}/'
    download(model_base + 'model.safetensors', APP / 'GigaAM/model.safetensors',
             '2c38690c38edbd9dfc2190f1a2dacdcfbea2a692078457fc145a6034c031840a')
    download(model_base + 'vad.safetensors', APP / 'GigaAM/vad.safetensors',
             'fd8dfeba717992416d7f76689977c4ae9e9cc99737c1853ed625355b9f2bf692')
    download('https://huggingface.co/nvidia/Nemotron-3-Diarization/resolve/'
             'f667ed73aee57d40cc39428eb768b4fd87a0a29e/Nemotron-3-Diarization.q8_0.gguf',
             APP / 'NvidiaNemotron/Nemotron-3-Diarization.q8_0.gguf',
             '08456d9e22cd9a323c0364d98375f3746d6e68507ebb705cd46438c534c7a3a1')
    download('https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/'
             '3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx',
             APP / 'speaker-model/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx',
             '53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b')

    name = 'nemo-speech-0.3.1-windows-x86_64-cpu.zip'
    base = 'https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.3.1/'
    checksum = BUILD / (name + '.sha256')
    binary = BUILD / name
    download(base + name + '.sha256', checksum)
    download(base + name, binary, checksum.read_text().split()[0])
    unpacked = BUILD / 'nemo'
    with zipfile.ZipFile(binary) as source:
        source.extractall(unpacked)
    nemo = next(unpacked.rglob('nemo-speech.exe')).parent.parent
    shutil.copytree(nemo / 'bin', APP / 'NeMoSpeechCPU/bin')
    shutil.copytree(nemo / 'share/licenses', APP / 'licenses/NeMoSpeech', dirs_exist_ok=True)
    for dll in (nemo / 'bin').glob('*.dll'):
        if dll.name.startswith(('msvcp140', 'vcruntime140')) or dll.name in ('concrt140.dll', 'vcomp140.dll'):
            shutil.copy2(dll, APP / 'runtime')
    run(python, APP / 'scripts/utf8_manifest.py', APP / 'NeMoSpeechCPU/bin/nemo-speech.exe')

    # Compile a self-contained LGPL FFmpeg and provide its matching source.
    ffmpeg_tar = APP / 'licenses/ffmpeg-source/ffmpeg-7.1.6.tar.xz'
    download('https://ffmpeg.org/releases/ffmpeg-7.1.6.tar.xz', ffmpeg_tar,
             'd1406dea139dba8b99409d78222272fe25fe30cc5dad7e11c70874f45e4ed17f')
    with tarfile.open(ffmpeg_tar) as source:
        source.extractall(BUILD / 'ffmpeg-source', filter='data')
    source = BUILD / 'ffmpeg-source/ffmpeg-7.1.6'
    bash = Path(os.environ.get('MSYS2_LOCATION', 'C:/msys64')) / 'usr/bin/bash.exe'
    posix = subprocess.check_output([str(bash.parent / 'cygpath.exe'), '-u', str(source)], text=True).strip()
    flags = ['--disable-autodetect', '--disable-network', '--disable-debug', '--disable-doc',
             '--disable-ffplay', '--disable-ffprobe', '--disable-avdevice', '--enable-small',
             '--target-os=mingw32', '--arch=x86_64', '--disable-x86asm', '--extra-ldflags=-static']
    import shlex
    command = 'export PATH=/mingw64/bin:$PATH; cd ' + shlex.quote(posix)
    command += ' && ./configure ' + shlex.join(flags) + ' && make -j' + str(min(4, os.cpu_count() or 2))
    run(bash, '-lc', command)
    (APP / 'ffmpeg').mkdir()
    shutil.copy2(source / 'ffmpeg.exe', APP / 'ffmpeg/ffmpeg.exe')
    (ffmpeg_tar.parent / 'configure-flags.txt').write_text('\n'.join(flags))
    for license in source.glob('COPYING*'):
        shutil.copy2(license, ffmpeg_tar.parent)
    run(APP / 'ffmpeg/ffmpeg.exe', '-version')

    # Drop build-only headers and import libraries from this new staging folder.
    packages = APP / 'runtime/Lib/site-packages'
    for item in (packages / 'torch/include', packages / 'torch/bin'):
        if item.resolve().is_relative_to(APP.resolve()) and item.exists():
            shutil.rmtree(item)
    for file in packages.rglob('*.lib'):
        file.unlink()
    for metadata in packages.glob('*.dist-info'):
        for file in metadata.rglob('*'):
            if file.is_file() and file.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE')):
                target = APP / 'licenses/python-packages' / metadata.name / file.relative_to(metadata)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, target)
    run(python, '-c', 'import importlib.metadata; from pathlib import Path; import sys; '
        'root=Path(sys.argv[1]); missing=[d.metadata["Name"] for d in importlib.metadata.distributions() '
        'if not (root/d._path.name).is_dir()]; assert not missing, missing', APP / 'licenses/python-packages')
    runtime_licenses = APP / 'licenses/python-runtime'
    runtime_licenses.mkdir()
    for file in (APP / 'runtime').rglob('LICENSE*'):
        if 'site-packages' not in file.parts and file.is_file():
            target = runtime_licenses / file.relative_to(APP / 'runtime')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)
    run(python, '-c', 'import importlib.metadata,json; from pathlib import Path; '
        'Path(__import__("sys").argv[1]).write_text(json.dumps('
        '{d.metadata["Name"]:d.version for d in importlib.metadata.distributions()},indent=2))',
        APP / 'licenses/installed-packages.json')
    runtime = APP / 'runtime'
    numpy_tests = sorted((packages / 'numpy').rglob('tests'), reverse=True)
    for folder in [runtime / 'include', runtime / 'Lib/idlelib',
                   runtime / 'Lib/test', *numpy_tests]:
        if folder.is_dir():
            shutil.rmtree(folder)
    run(python, '-s', '-c', 'import tkinter, numpy, torch, torchaudio; tkinter.Tcl()')
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    version_source = BUILD / 'VersionInfo.cs'
    version_source.write_text('using System.Reflection;\n' +\
        f'[assembly: AssemblyFileVersion("{VERSION}.0")]\n' +\
        f'[assembly: AssemblyVersion("{VERSION}.0")]\n', encoding='utf-8')
    run(compiler, '/nologo', '/target:winexe', '/platform:x64', '/codepage:65001',
        '/reference:System.Windows.Forms.dll', f'/win32icon:{APP / "studio.ico"}',
        f'/out:{APP / "TranscriptionStudio.exe"}', REPO / 'tools/Launcher.cs', version_source)
    shutil.copy2(REPO / 'docs/installation.txt', APP / 'START_HERE.txt')

    manifest = {'schema': 1, 'version': VERSION, 'files': {}}
    for file in sorted(APP.rglob('*')):
        if file.is_file() and '__pycache__' not in file.parts and file.suffix != '.pyc' and file.name != 'distribution-manifest.json':
            with file.open('rb') as stream:
                manifest['files'][file.relative_to(APP).as_posix()] = hashlib.file_digest(stream, 'sha256').hexdigest()
    (APP / 'distribution-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    run(python, '-I', APP / 'scripts/verify_distribution.py', APP)

    DIST.mkdir(exist_ok=True)
    archive(APP, DIST / f'Transcriptor-Windows-x64-{VERSION}.zip', APP.name)
    run(os.environ.get('ISCC_PATH', 'ISCC.exe'), f'/DReleaseVersion={VERSION}',
        REPO / 'tools/installer.iss')
    artifacts = [DIST / f'Transcriptor-Windows-x64-{VERSION}{suffix}'
                 for suffix in ('.zip', '-Setup.exe')]
    sums = []
    for file in artifacts:
        with file.open('rb') as stream:
            sums.append(f'{hashlib.file_digest(stream, "sha256").hexdigest()}  {file.name}')
    (DIST / 'SHA256SUMS.txt').write_text('\n'.join(sums) + '\n')
    print('Release archives verified:', *[f.name for f in DIST.iterdir()], flush=True)


if __name__ == '__main__':
    main()
