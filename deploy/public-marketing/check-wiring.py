"""New release routing only: no signup, authentication or financial commands."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent

def run(*args):
    return subprocess.run(args, capture_output=True, check=True).stdout

def main(overlay, evidence):
    assert not evidence.exists(), "Do not rerun completed evidence"
    evidence.mkdir(parents=True)
    records = []
    name = "public-marketing-wiring-20261201"
    try:
        config = run("docker", "run", "--rm", "--network=none", "-v", str(overlay / "default.conf") + ":/etc/nginx/conf.d/default.conf:ro", "nginx:1.27-alpine", "nginx", "-t")
        (evidence / "nginx-check.txt").write_bytes(config)
        run("docker", "run", "-d", "--network=none", "--name", name,
            "-v", str(overlay / "default.conf") + ":/etc/nginx/conf.d/default.conf:ro",
            "-v", str(overlay / "html") + ":/usr/share/nginx/html:ro", "nginx:1.27-alpine")
        # nginx configuration is checked above; docker exec serializes startup.
        run("docker", "exec", name, "nginx", "-t")
        cases = [
            ("app.foodchainservice.com", "/", "marketing/index.html"),
            ("app.foodchainservice.com", "/?campaign=launch", "marketing/index.html"),
            ("sketchbiz.foodchainservice.com", "/", "index.html"),
            ("theloft.foodchainservice.com", "/?x=1", "index.html"),
            ("app.foodchainservice.com", "/signup?plan=fcs-free", "index.html"),
            ("sketchbiz.foodchainservice.com", "/signup?plan=fcs-free", "index.html"),
            ("app.foodchainservice.com", "/platform-workspaces.html", "index.html"),
            ("app.foodchainservice.com", "/api/v1/fallback-probe", "index.html"),
        ]
        for host, path, expected in cases:
            body = run("docker", "exec", name, "wget", "-qO-", "--header", "Host: " + host, "http://127.0.0.1" + path)
            assert body == (overlay / "html" / expected).read_bytes(), (host, path)
            records.append({"host": host, "path": path, "sha256": hashlib.sha256(body).hexdigest()})
        manifest = json.loads((HERE / "manifest.json").read_text())
        for path in manifest["generatedFiles"]:
            if not path.startswith("dist/marketing-assets/"):
                continue
            uri = "/" + path[5:]
            body = run("docker", "exec", name, "wget", "-qO-", "--header", "Host: app.foodchainservice.com", "http://127.0.0.1" + uri)
            assert hashlib.sha256(body).hexdigest() == manifest["generatedFiles"][path]["sha256"]
        probe = subprocess.run(["docker", "exec", name, "wget", "-qO-", "--header", "Host: sketchbiz.foodchainservice.com", "http://127.0.0.1" + manifest["assetPrefix"] + "app.js"], capture_output=True)
        assert probe.returncode != 0 and b"404" in probe.stderr
        result = run("node", str(HERE / "check-worker.mjs"), str(overlay / "html/sw.js"), str(HERE / "baseline-sw.js"))
        (evidence / "worker-check.txt").write_bytes(result)
        (evidence / "result.json").write_text(json.dumps({"status": "PASS", "scope": "new release wiring only", "requests": records, "marketing_assets": "all hash matched; tenant namespace denied", "worker": result.decode().strip()}, indent=2) + "\n")
        print("PASS new-only nginx/worker routing and marketing asset wiring")
    except BaseException:
        (evidence / "failure.txt").write_text(__import__("traceback").format_exc())
        raise
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)

if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
