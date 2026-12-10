import hashlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

cuda = load('cuda_installer', 'src/transcriptor/scripts/setup_cuda.py')
manifest = load('distribution', 'src/transcriptor/scripts/verify_distribution.py')
builder = load('release_builder', 'tools/build_windows.py')

class Response(io.BytesIO):
    status = 200
    headers = {}

class ReleaseTests(unittest.TestCase):
    def test_build_cache_requires_matching_hash(self):
        for valid in (True, False):
            with self.subTest(valid=valid), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                cache = root / 'cache';cache.mkdir()
                content = b'official locked payload'
                digest = hashlib.sha256(content).hexdigest()
                (cache / digest).write_bytes(content if valid else b'corrupt cache')
                target = root / 'output/model.bin'
                with patch.dict(builder.os.environ, {'TRANSCRIPTOR_BUILD_CACHE': str(cache)}), \
                     patch.object(builder.urllib.request, 'urlopen', return_value=Response(content)) as network:
                    builder.download('https://example.invalid/model', target, digest)
                self.assertEqual(target.read_bytes(), content)
                self.assertEqual(network.call_count, 0 if valid else 1)

    def test_hash_mismatch_never_promotes_partial_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'nemo.zip'
            target.write_bytes(b'old')
            with patch.object(cuda.urllib.request, 'urlopen', return_value=Response(b'corrupt')):
                with self.assertRaises(ValueError):
                    cuda.download('https://example.invalid/test', target, '0' * 64)
            self.assertEqual(target.read_bytes(), b'old')
            self.assertFalse(target.with_suffix('.zip.part').exists())

    def test_ignored_range_restarts_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'nemo.zip'
            target.with_suffix('.zip.part').write_bytes(b'partial')
            with patch.object(cuda.urllib.request, 'urlopen', return_value=Response(b'complete')):
                cuda.download('https://example.invalid/test', target, hashlib.sha256(b'complete').hexdigest())
            self.assertEqual(target.read_bytes(), b'complete')

    def test_confirmed_range_appends(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'nemo.zip'
            target.with_suffix('.zip.part').write_bytes(b'part')
            response = Response(b'ial')
            response.status = 206
            response.headers = {'Content-Range': 'bytes 4-6/7'}
            with patch.object(cuda.urllib.request, 'urlopen', return_value=response):
                cuda.download('https://example.invalid/test', target, hashlib.sha256(b'partial').hexdigest())
            self.assertEqual(target.read_bytes(), b'partial')

    def test_manifest_detects_tampering_and_path_escape(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            file = root / 'app.py';file.write_bytes(b'original')
            data = {'schema': 1, 'files': {'app.py': hashlib.sha256(b'original').hexdigest()}}
            (root / 'distribution-manifest.json').write_text(json.dumps(data))
            self.assertEqual(manifest.verify(root), 1)
            file.write_bytes(b'modified')
            with self.assertRaises(ValueError):manifest.verify(root)
            data['files'] = {'../outside': '0' * 64}
            (root / 'distribution-manifest.json').write_text(json.dumps(data))
            with self.assertRaises(ValueError):manifest.verify(root)

    @unittest.skipUnless(sys.platform == 'win32', 'Installer uses Windows file locking')
    def test_installer_marks_ready_only_after_gpu_verification(self):
        import zipfile
        from types import SimpleNamespace
        def fake_download(url, target, digest):
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('nemo/bin/nemo-speech.exe', b'test binary')
                archive.writestr('nemo/share/licenses/LICENSE', b'test license')
        for fail in (True, False):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                with patch.object(cuda.venv.EnvBuilder, 'create'), \
                     patch.object(cuda.subprocess, 'run'), \
                     patch.object(cuda.shutil, 'disk_usage', return_value=SimpleNamespace(free=20*1024**3)), \
                     patch.object(cuda, 'download', side_effect=fake_download), \
                     patch.object(cuda, 'verify', side_effect=RuntimeError('GPU failed') if fail else None):
                    if fail:
                        with self.assertRaises(RuntimeError): cuda.main(root)
                        self.assertFalse((root / 'ready.json').exists())
                        self.assertTrue((root / 'downloads').exists())
                    else:
                        cuda.main(root)
                        ready = json.loads((root / 'ready.json').read_text())
                        self.assertEqual(ready['torch'], '2.9.1+cu128')
                        self.assertEqual(Path(ready['base_runtime']), Path(sys.base_prefix).resolve())
                        self.assertFalse((root / 'downloads').exists())
                        self.assertTrue((root / 'licenses/NeMoSpeech/LICENSE').is_file())

    def test_cuda_wheels_have_fixed_hashes_and_official_urls(self):
        for name in ('torch', 'torchaudio'):
            requirement = cuda.wheel_requirement(name)
            self.assertIn('https://download-r2.pytorch.org/whl/cu128/', requirement)
            self.assertRegex(requirement, r'--hash=sha256:[0-9a-f]{64}$')

if __name__ == '__main__':unittest.main()
