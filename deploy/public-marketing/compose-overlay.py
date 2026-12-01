"""Compose a public-web overlay; never replace a SPA baseline or delete assets."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
BASE_IMAGE = "sha256:6ec0d5c0ebba5f79c46132bbb490f1328a38dcda3b478047980d2d677560ce9f"
BASE_SW = "96668b612d7d4ad01a58bac9a6808746c3528d35d3cb873faa9adb2d8d4ea204"
BASE_NGINX = "7410d7b9ee3704ef15ab647bd941b13c3efb354be69db798e21371e6cdede727"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def compose(dist, output):
    assert not output.exists(), "Completed overlay is immutable"
    sw = (HERE / "baseline-sw.js").read_bytes()
    nginx = (HERE / "baseline-nginx.conf").read_bytes()
    assert sha(sw) == BASE_SW and sha(nginx) == BASE_NGINX
    manifest = json.loads((HERE / "manifest.json").read_text())
    for name, entry in manifest["generatedFiles"].items():
        if name.startswith("dist/"):
            assert sha((HERE / "static" / name[5:]).read_bytes()) == entry["sha256"], name
    html = output / "html"
    shutil.copytree(dist, html)
    shutil.copytree(HERE / "static", html, dirs_exist_ok=True)
    # Keep all historical assets in the immutable base image and its precache.
    # Update current build entries without altering Workbox/private API behavior.
    source = sw.decode()
    match = re.search(r'e\.precacheAndRoute\((\[.*?\]),\{\}\)', source)
    assert match
    entries = dict(re.findall(r'\{url:"([^"]+)",revision:("[^"]+"|null)\}', match[1]))
    for file in sorted(dist.rglob("*")):
        if file.is_file():
            name = file.relative_to(dist).as_posix()
            if name in {"sw.js"} or name.startswith("workbox-"):
                continue
            entries[name] = "null" if name.startswith("assets/") else json.dumps(hashlib.md5(file.read_bytes()).hexdigest())
    literal = "[" + ",".join("{url:" + json.dumps(k) + ",revision:" + v + "}" for k, v in entries.items()) + "]"
    source = source[:match.start(1)] + literal + source[match.end(1):]
    marker = '{denylist:['
    assert source.count(marker) == 1
    source = source.replace(marker, '{denylist:[...(self.location.hostname==="app.foodchainservice.com"?[/^\\/(?:\\?.*)?$/]:[]),', 1)
    (html / "sw.js").write_text(source)
    # map is evaluated by nginx in http context; an exact location confines the
    # landing to central root, including query strings. SPA index stays intact.
    config = 'map $host $public_root_file {\n  default /index.html;\n  app.foodchainservice.com /marketing/index.html;\n}\n\n' + nginx.decode()
    anchor = '  location / {\n'
    assert config.count(anchor) == 1
    additions = '''  location = / {
    add_header Cache-Control "no-store, no-cache, must-revalidate, proxy-revalidate, max-age=0" always;
    try_files $public_root_file =404;
  }

  location ^~ /marketing-assets/ {
    if ($host != app.foodchainservice.com) { return 404; }
    add_header Cache-Control "public, max-age=31536000, immutable" always;
    try_files $uri =404;
  }

  location ^~ /marketing/ {
    internal;
  }

'''
    config = config.replace(anchor, additions + anchor, 1)
    (output / "default.conf").write_text(config)
    for file in output.rglob("*"):
        file.chmod(0o755 if file.is_dir() else 0o644)
    files = {f.relative_to(output).as_posix(): sha(f.read_bytes()) for f in sorted(output.rglob("*")) if f.is_file()}
    (output / "overlay-manifest.json").write_text(json.dumps({"base_image": BASE_IMAGE, "base_sw": BASE_SW, "base_nginx": BASE_NGINX, "files": files}, indent=2) + "\n")

if __name__ == "__main__":
    compose(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
