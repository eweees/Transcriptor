"""Optional CUDA installer. Uses the bundled Python; never downloads model weights."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import venv
import zipfile
from pathlib import Path


def wheel_requirement(package):
    hashes = {
        'torch': '3a01f0b64c10a82d444d9fd06b3e8c567b1158b76b2764b8f51bfd8f535064b0',
        'torchaudio': '88896c7bfa486102439fab6c85ac834176617e9c06eb0be9074c07ee1183b47d',
    }
    url = f'https://download-r2.pytorch.org/whl/cu128/{package}-2.9.1%2Bcu128-cp312-cp312-win_amd64.whl'
    return package + ' @ ' + url + ' --hash=sha256:' + hashes[package]


def download(url, target, digest):
    if target.is_file():
        with target.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() == digest:
                return
    partial = target.with_suffix(target.suffix + '.part')
    # Resume a partial binary only when the server confirms the requested range.
    offset = partial.stat().st_size if partial.exists() else 0
    request = urllib.request.Request(url, headers={'Range': f'bytes={offset}-'} if offset else {})
    with urllib.request.urlopen(request, timeout=120) as source:
        resumed = offset and source.status == 206 and source.headers.get('Content-Range', '').startswith(f'bytes {offset}-')
        with partial.open('ab' if resumed else 'wb') as output:
            shutil.copyfileobj(source, output, length=1024*1024)
    with partial.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != digest:
        partial.unlink(missing_ok=True)
        raise ValueError('SHA-256 mismatch: ' + target.name)
    partial.replace(target)


def verify(python):
    subprocess.run([str(python), '-I', '-c',
        'import torch,torchaudio; assert torch.cuda.is_available(), "CUDA unavailable; check NVIDIA driver"; '
        'x=torch.ones(8,device="cuda"); assert x.sum().item()==8; '
        'print(torch.cuda.get_device_name(0)); print(torch.__version__,torchaudio.__version__)'], check=True)


def main(target):
    if os.name != 'nt' or sys.version_info[:2] != (3, 12):
        raise RuntimeError('Windows x64 Python 3.12 is required')
    target.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(target).free < 10 * 1024**3:
        raise RuntimeError('At least 10 GiB of free space is required')
    import msvcrt
    with (target / 'install.lock').open('a+b') as install_lock:
        install_lock.seek(0)
        msvcrt.locking(install_lock.fileno(), msvcrt.LK_NBLCK, 1)
        return install_components(target)


def install_components(target):
    ready = target / 'ready.json'
    ready.unlink(missing_ok=True)
    print('Installing NVIDIA acceleration. Keep this window open.', flush=True)
    venv.EnvBuilder(system_site_packages=True, with_pip=True).create(target / 'venv')
    python = target / 'venv/Scripts/python.exe'
    downloads = target / 'downloads'
    downloads.mkdir(exist_ok=True)
    requirements = target / 'cuda-wheels.txt'
    requirements.write_text('\n'.join(wheel_requirement(p) for p in ('torch', 'torchaudio')) + '\n', encoding='utf-8')
    env = dict(os.environ, PIP_CACHE_DIR=str(downloads), PIP_DISABLE_PIP_VERSION_CHECK='1')
    subprocess.run([str(python), '-I', '-m', 'pip', 'install', '--no-deps', '--ignore-installed',
                    '--require-hashes', '--timeout', '120', '-r', str(requirements)], env=env, check=True)
    base = 'https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v0.3.1/'
    name = 'nemo-speech-0.3.1-windows-x86_64-cuda.zip'
    digest = 'bb10ec6dc4bbc0b385a3a8c104ec85e64453a66b55ed1b7634fb978ea3844279'
    if len(digest) != 64 or any(c not in '0123456789abcdefABCDEF' for c in digest):
        raise ValueError('Invalid official checksum')
    archive = downloads / name
    download(base + name, archive, digest)
    unpacked = target / 'nemo-download'
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            if not (unpacked / entry.filename).resolve().is_relative_to(unpacked.resolve()):
                raise ValueError('Unsafe archive path')
        source.extractall(unpacked)
    binary = next(unpacked.rglob('nemo-speech.exe')).parent.parent
    shutil.copytree(binary / 'bin', target / 'NeMoSpeech/bin', dirs_exist_ok=True)
    shutil.copytree(binary / 'share/licenses', target / 'licenses/NeMoSpeech', dirs_exist_ok=True)
    verify(python)
    subprocess.run([str(target / 'NeMoSpeech/bin/nemo-speech.exe'), '--version'], check=True)
    ready.write_text(json.dumps({'torch': '2.9.1+cu128', 'nemo': '0.3.1', 'nemo_archive_sha256': digest, 'base_runtime': str(Path(sys.base_prefix).resolve())}, indent=2), encoding='utf-8')
    shutil.rmtree(unpacked)
    if downloads.resolve().is_relative_to(target.resolve()):
        shutil.rmtree(downloads)
    print('Ready. Restart Transcriptor. The CPU installation is unchanged.', flush=True)


if __name__ == '__main__':
    try:
        main(Path(sys.argv[1]).resolve())
    except Exception as error:
        print('Installation failed:', error, flush=True)
        input('Press Enter to close. Retry from the application after fixing the error.')
        raise SystemExit(1)
    input('Press Enter to close.')
