"""Release signing for in-app updates (run by the release owner, never in CI).

Once, create the signing key (the private key stays on your machine, outside the repository;
keep a backup: without it no update can ever be published to existing installations):

    uv run --project backend python packaging/release/release.py keygen ~/.localmind/release-key.pem

For each release, after building the installer:

    uv run --project backend python packaging/release/release.py sign \\
        --key ~/.localmind/release-key.pem --installer dist/LocalMind-Setup-0.2.0.exe \\
        --version 0.2.0 --base-url https://github.com/ecaepsey/localmind-releases/releases/download/v0.2.0 \\
        --notes-en "What changed" --notes-ru "Что изменилось" --out dist/

Then attach latest.json and latest.json.sig to the draft release that the release workflow
created in ecaepsey/localmind-releases, and publish it. The app reads `<update URL>` and
`<update URL>.sig` (default: the latest release of localmind-releases).
"""

import argparse
import base64
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
KEY_CONSTANT = ROOT / "backend" / "src" / "localmind" / "modules" / "updates" / "release.py"


def keygen(path: Path) -> None:
    path = path.expanduser().resolve()
    if path.is_relative_to(ROOT):
        sys.exit("Keep the private key outside the repository.")
    if path.exists():
        sys.exit(f"{path} exists; refusing to overwrite a signing key.")
    key = Ed25519PrivateKey.generate()
    path.parent.mkdir(parents=True, exist_ok=True)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as out:
        out.write(pem)
    public = base64.b64encode(
        key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ).decode()
    source = KEY_CONSTANT.read_text()
    updated = re.sub(r'^UPDATE_PUBLIC_KEY = ".*"$', f'UPDATE_PUBLIC_KEY = "{public}"', source, flags=re.M)
    KEY_CONSTANT.write_text(updated)
    print(f"Private key: {path} (back it up; never commit it)")
    print(f"Public key written to {KEY_CONSTANT.relative_to(ROOT)}: {public}")


def sign(args: argparse.Namespace) -> None:
    key = serialization.load_pem_private_key(Path(args.key).expanduser().read_bytes(), None)
    if not isinstance(key, Ed25519PrivateKey):
        sys.exit("Not an Ed25519 signing key.")
    installer = Path(args.installer)
    data = installer.read_bytes()
    manifest = {
        "version": args.version,
        "released_at": datetime.now(UTC).isoformat(),
        "notes": {"en": args.notes_en, "ru": args.notes_ru or args.notes_en},
        "installer": {
            "url": f"{args.base_url.rstrip('/')}/{installer.name}",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
        },
    }
    body = json.dumps(manifest, ensure_ascii=False, indent=1).encode()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "latest.json").write_bytes(body)
    (out / "latest.json.sig").write_text(base64.b64encode(key.sign(body)).decode())
    print(f"Wrote {out / 'latest.json'} and latest.json.sig for {installer.name} ({len(data)} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("keygen", help="create the release signing key")
    generate.add_argument("path", type=Path)
    signing = commands.add_parser("sign", help="write signed latest.json for an installer")
    signing.add_argument("--key", required=True)
    signing.add_argument("--installer", required=True)
    signing.add_argument("--version", required=True)
    signing.add_argument("--base-url", required=True)
    signing.add_argument("--notes-en", required=True)
    signing.add_argument("--notes-ru", default="")
    signing.add_argument("--out", default="dist")
    args = parser.parse_args()
    if args.command == "keygen":
        keygen(args.path)
    else:
        sign(args)


if __name__ == "__main__":
    main()
