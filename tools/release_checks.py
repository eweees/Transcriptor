"""Fast, model-free release checks. No application imports or network calls."""
import ast
import base64
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
version = (ROOT / 'VERSION').read_text().strip()
assert re.fullmatch(r'\d+\.\d+\.\d+', version), 'Invalid VERSION'
files = []
for folder in ('src', 'tools', 'tests', 'docs', 'requirements', 'assets', 'licenses', '.github'):
    files.extend(p for p in (ROOT / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
files.extend(p for p in ROOT.iterdir() if p.is_file())
secret = re.compile(r'(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|hf_[A-Za-z0-9]{25,}|sk-[A-Za-z0-9]{30,}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----)')
for file in files:
    if file.suffix in ('.py', '.pyw'):
        ast.parse(file.read_text('utf-8-sig'), filename=str(file))
    if file.stat().st_size > 5 * 1024**2:
        raise AssertionError('Unexpected large source file: ' + str(file.relative_to(ROOT)))
    try:
        text = file.read_text('utf-8-sig')
    except UnicodeError:
        continue
    assert not secret.search(text), 'Possible secret in ' + str(file.relative_to(ROOT))
    if file.suffix == '.md' and 'licenses' not in file.relative_to(ROOT).parts:
        for link in re.findall(r'!?\[[^\]]*\]\(([^)]+)\)', text):
            target = link.split('#')[0]
            if not target or '://' in target or target.startswith('mailto:'):
                continue
            assert (file.parent / target).exists(), f'Broken local link: {file.name}: {target}'
assets = json.loads((ROOT / 'assets/runtime-assets.json').read_text('utf-8-sig'))
for relative, encoded in assets.items():
    assert (ROOT / relative).resolve().is_relative_to(ROOT)
    base64.b64decode(encoded, validate=True)
# Prevent developer-specific storage paths from leaking into the runtime.
for file in (ROOT / 'src').rglob('*.py*'):
    if file.is_file() and file.suffix in ('.py', '.pyw'):
        assert not re.search(r'[A-Za-z]:[\\/](?:Users[\\/]|localmodel)', file.read_text('utf-8-sig')), str(file)
for required in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'requirements/windows.lock'):
    assert (ROOT / required).is_file(), required
print(f'Release {version}: source syntax, assets, local links and publication patterns passed ({len(files)} files).')
