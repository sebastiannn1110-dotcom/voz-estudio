"""Download one pinned public Piper voice, with size and SHA256 verification.

Usage: python scripts/download_model.py
No account or private audio is transmitted.
"""
import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'models'
MODEL = 'es_MX-ald-medium'
REPO = 'rhasspy/piper-voices'
REL = 'es/es_MX/ald/medium/'
LIMIT = 150 * 1024 * 1024

def get_json(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)

def main():
    DIR.mkdir(exist_ok=True)
    lock = DIR / 'model-lock.json'
    pinned = ROOT / 'models.lock.json'
    prior = json.loads(pinned.read_text(encoding='utf-8')) if pinned.exists() else (json.loads(lock.read_text()) if lock.exists() else None)
    revision = prior['revision'] if prior else get_json(f'https://huggingface.co/api/models/{REPO}')['sha']
    info = get_json(f'https://huggingface.co/api/models/{REPO}/revision/{revision}?blobs=true')
    rows = {x['rfilename']: x for x in info['siblings']}
    files = []
    for name in [MODEL+'.onnx', MODEL+'.onnx.json', 'MODEL_CARD']:
        target = DIR / name
        entry = rows[REL+name]
        expected = next((f['sha256'] for f in prior['files'] if f['name'] == name), None) if prior else entry.get('lfs', {}).get('sha256')
        url = f'https://huggingface.co/{REPO}/resolve/{revision}/{REL}{name}'
        if not target.exists():
            partial = target.with_suffix(target.suffix+'.part')
            total = 0
            try:
                with urllib.request.urlopen(url, timeout=60) as response, partial.open('wb') as output:
                    while block := response.read(1024*1024):
                        total += len(block)
                        if total > LIMIT:
                            raise RuntimeError('Download exceeds the fixed limit.')
                        output.write(block)
                partial.replace(target)
            finally:
                partial.unlink(missing_ok=True)
        sha = hashlib.sha256(target.read_bytes()).hexdigest()
        if expected and sha != expected:
            raise RuntimeError('Model hash differs from upstream LFS metadata.')
        files.append({'name': name, 'sha256': sha, 'size_bytes': target.stat().st_size, 'source': url})
    record = {'repository': REPO, 'revision': revision, 'model': MODEL, 'files': files,
              'captured_at': datetime.now(timezone.utc).isoformat(), 'privacy_classification': 'public'}
    lock.write_text(json.dumps(record, indent=2), encoding='utf-8')
    print(json.dumps(record, indent=2))

if __name__ == '__main__':
    main()
