"""Build a relocatable Apple Silicon .app with runtime and offline models."""
import base64
import hashlib
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILD = REPO / 'build-macos'
APP = BUILD / 'Transcriptor.app'
CONTENTS = APP / 'Contents'
STUDIO = CONTENTS / 'Resources/studio'
REVISION = '180301a192bb45bc2b2ca122e0d4aab24ffe7a96'


def run(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def download(url, destination, expected=None):
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + '.part')
    with urllib.request.urlopen(url, timeout=120) as source, partial.open('wb') as target:
        shutil.copyfileobj(source, target)
    actual = hashlib.sha256(partial.read_bytes()).hexdigest()
    if expected and actual != expected:
        raise RuntimeError(f'Checksum failed: {url}; expected {expected}; received {actual}')
    partial.replace(destination)


def main():
    if sys.platform != 'darwin' or platform.machine() != 'arm64':
        raise RuntimeError('Build on an Apple Silicon Mac.')
    if APP.exists():
        raise RuntimeError('Choose a clean build directory.')
    STUDIO.mkdir(parents=True)
    for pattern in ('Studio.pyw', 'studio_*.py'):
        for file in REPO.glob(pattern):
            shutil.copy2(file, STUDIO)
    shutil.copytree(REPO / 'scripts', STUDIO / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(REPO / 'licenses', STUDIO / 'licenses')
    assets = json.loads((REPO / 'macos-assets.json').read_text(encoding='utf-8-sig'))
    for name, encoded in assets.items():
        target = STUDIO / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(encoded))

    # uv supplies the relocatable python-build-standalone runtime, including Tcl/Tk.
    env = dict(os.environ, UV_PYTHON_INSTALL_DIR=str(BUILD / 'python'))
    run('uv', 'python', 'install', '3.12', env=env)
    location = subprocess.check_output(['uv', 'python', 'find', '--managed-python', '3.12'], env=env, text=True).strip()
    prefix = Path(subprocess.check_output([location, '-c', 'import sys; print(sys.base_prefix)'], text=True).strip())
    shutil.copytree(prefix, STUDIO / 'runtime', symlinks=True)
    python = STUDIO / 'runtime/bin/python3'
    run('uv', 'pip', 'install', '--python', python, '--break-system-packages', '-r', REPO / 'requirements-macos.txt')
    run(python, '-c', 'import tkinter,torch,torchaudio,sherpa_onnx,sounddevice,docx,reportlab; print(torch.__version__)')

    model_base = f'https://huggingface.co/ai-sage/GigaAM-v4/resolve/{REVISION}/'
    download(model_base + 'model.safetensors', STUDIO / 'GigaAM/model.safetensors',
             '2c38690c38edbd9dfc2190f1a2dacdcfbea2a692078457fc145a6034c031840a')
    download(model_base + 'vad.safetensors', STUDIO / 'GigaAM/vad.safetensors',
             'fd8dfeba717992416d7f76689977c4ae9e9cc99737c1853ed625355b9f2bf692')
    download('https://huggingface.co/nvidia/Nemotron-3-Diarization/resolve/'
             'f667ed73aee57d40cc39428eb768b4fd87a0a29e/Nemotron-3-Diarization.q8_0.gguf',
             STUDIO / 'NvidiaNemotron/Nemotron-3-Diarization.q8_0.gguf',
             '08456d9e22cd9a323c0364d98375f3746d6e68507ebb705cd46438c534c7a3a1')
    download('https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/'
             '3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx',
             STUDIO / 'speaker-model/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx',
             '53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b')

    archive_name = 'nemo-speech-0.3.1-macos-aarch64-metal.tar.gz'
    url = 'https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.3.1/' + archive_name
    archive = BUILD / archive_name
    checksum = BUILD / (archive_name + '.sha256')
    download(url + '.sha256', checksum)
    download(url, archive, checksum.read_text().split()[0])
    nemo_stage = BUILD / 'nemo'
    with tarfile.open(archive) as source:
        source.extractall(nemo_stage, filter='data')
    nemo = next(nemo_stage.rglob('bin/nemo-speech')).parent.parent
    shutil.copytree(nemo, STUDIO / 'NeMoSpeech')

    # Build LGPL-only FFmpeg and supply its exact source alongside the binary.
    source_archive = STUDIO / 'licenses/ffmpeg-source/ffmpeg-7.1.1.tar.xz'
    download('https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz', source_archive)
    ffmpeg_source = BUILD / 'ffmpeg-source'
    with tarfile.open(source_archive) as source:
        source.extractall(ffmpeg_source, filter='data')
    source = ffmpeg_source / 'ffmpeg-7.1.1'
    flags = ['--disable-autodetect', '--disable-network', '--disable-debug', '--disable-doc',
             '--disable-ffplay', '--disable-ffprobe', '--disable-avdevice', '--enable-small']
    run('./configure', *flags, cwd=source)
    run('make', '-j', str(min(4, os.cpu_count() or 2)), cwd=source)
    (STUDIO / 'ffmpeg').mkdir()
    shutil.copy2(source / 'ffmpeg', STUDIO / 'ffmpeg/ffmpeg')
    (STUDIO / 'licenses/ffmpeg-source/configure-flags.txt').write_text('\n'.join(flags))
    for license in source.glob('COPYING*'):
        shutil.copy2(license, STUDIO / 'licenses/ffmpeg-source')

    package_licenses = STUDIO / 'licenses/macos-python-packages'
    for metadata in (STUDIO / 'runtime/lib/python3.12/site-packages').glob('*.dist-info'):
        for file in metadata.rglob('*'):
            if file.is_file() and file.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE')):
                target = package_licenses / metadata.name / file.relative_to(metadata)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, target)

    executable = CONTENTS / 'MacOS/Transcriptor'
    executable.parent.mkdir()
    run('swiftc', '-O', REPO / 'scripts/mac_launcher.swift', '-o', executable)
    info = dict(CFBundleName='Transcriptor', CFBundleDisplayName='Transcriptor',
                CFBundleIdentifier='com.eweees.transcriptor', CFBundleExecutable='Transcriptor',
                CFBundlePackageType='APPL', CFBundleShortVersionString='1.5.0', CFBundleVersion='150',
                LSMinimumSystemVersion='14.0', NSHighResolutionCapable=True,
                NSMicrophoneUsageDescription='Запись голоса для локальной расшифровки в диктофоне.')
    iconset = BUILD / 'Transcriptor.iconset'
    iconset.mkdir()
    run(python, '-c', '''from PIL import Image
import pathlib, sys
logo = Image.open(sys.argv[1]).convert('RGBA')
for size in (16, 32, 128, 256, 512):
    for scale in (1, 2):
        name = f'icon_{size}x{size}' + ('@2x' if scale == 2 else '') + '.png'
        logo.resize((size * scale, size * scale), Image.Resampling.LANCZOS).save(pathlib.Path(sys.argv[2]) / name)
''', STUDIO / 'studio-mark.png', iconset)
    run('iconutil', '-c', 'icns', iconset, '-o', CONTENTS / 'Resources/Transcriptor.icns')
    info['CFBundleIconFile'] = 'Transcriptor.icns'
    (CONTENTS / 'Info.plist').write_bytes(plistlib.dumps(info))
    # Exercise runtime and UI after moving the complete bundle to a path with spaces.
    relocated = BUILD / 'Проверка переноса/Transcriptor.app'
    relocated.parent.mkdir()
    APP.rename(relocated)
    moved = relocated / 'Contents/Resources/studio'
    run(moved / 'runtime/bin/python3', REPO / 'scripts/smoke_macos.py', moved)
    relocated.rename(APP)
    run('codesign', '--force', '--deep', '--sign', '-', APP)
    output = REPO / 'dist'
    output.mkdir(exist_ok=True)
    dmg = output / 'Transcriptor-macOS-AppleSilicon-1.5-beta.dmg'
    run('hdiutil', 'create', '-volname', 'Transcriptor', '-srcfolder', APP, '-format', 'UDZO', dmg)
    print(f'Built {dmg}', flush=True)


if __name__ == '__main__':
    main()

