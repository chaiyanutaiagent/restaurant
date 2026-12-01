"""Reproduce only the reviewed overlays on exact retained release source."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def compose(backend, frontend, output):
    assert not output.exists(), 'Do not overwrite an assembled candidate'
    manifest = json.loads((HERE / 'source-manifest.json').read_text())
    for area, baseline in [('backend', backend), ('frontend', frontend)]:
        destination = output / area
        shutil.copytree(baseline, destination, ignore=shutil.ignore_patterns('node_modules','dist*','.env*','android','uploads','__pycache__','.git'))
        for name, entry in manifest[area].items():
            rel = Path(name)
            assert not rel.is_absolute() and '..' not in rel.parts
            target = destination / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if entry['before'] is None:
                assert not (baseline / rel).exists()
                shutil.copyfile(HERE / 'new' / area / rel, target)
            else:
                assert sha(baseline / rel) == entry['before'], name
                shutil.copyfile(baseline / rel, target)
                patch = HERE / 'patches' / area / rel.with_suffix(rel.suffix + '.patch')
                subprocess.run(['patch','-p1','-d',str(destination),'-i',str(patch)], check=True, capture_output=True)
            assert sha(target) == entry['after'], name

if __name__ == '__main__':
    compose(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve())
