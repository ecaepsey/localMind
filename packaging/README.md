# Packaging and releases

## Windows installer

`packaging/windows/`:

| File | Purpose |
|---|---|
| `LocalMind.spec` | PyInstaller build of `LocalMind.exe` (a folder build; native libraries for sqlite-vec and PDFium, and the compiled web app, are included) |
| `entry.py` | Entry point: `localmind.desktop.launcher` |
| `LocalMind.iss` | Inno Setup 6 installer: per-user install (no admin rights), shortcuts, optional start with Windows, stops a running LocalMind before replacing files, keeps a copy of itself for rollback, asks before deleting data on uninstall |
| `build.ps1` | Builds the web app, the PyInstaller folder and the installer; writes the installer's SHA-256 |
| `smoke_test.py` | Installed-app test stages for a clean machine (used by CI) |

Build on Windows (needs uv, Node.js 20+, Inno Setup 6):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
# -> dist\LocalMind-Setup-<version>.exe (+ .sha256)
```

The version comes from `backend/src/localmind/__init__.py`. The installer accepts `/RESTART=1` (start LocalMind after a silent install, used by in-app updates) and, for the uninstaller, `/DELETEDATA=1` (delete customer data in a silent uninstall).

On macOS and Linux the same spec builds a native folder build, which is useful to check the bundling (`uv run pyinstaller ../packaging/windows/LocalMind.spec` from `backend/` with the `build` dependency group); production installers for those platforms are out of scope.

## Continuous integration

`.github/workflows/windows.yml` runs on every push to `main`, on pull requests and on demand, on GitHub's Windows runners (a fresh machine each run):

1. **tests**: Ruff, mypy, pytest, ESLint, tsc and Vitest on Windows.
2. **installer**: builds the installer (and a second, newer one), then installs it and runs `smoke_test.py`. The stages are: install; setup with the real Ollama download and small models; a cited answer with outbound internet blocked for LocalMind and its Ollama; restart; upgrade over the running app; uninstall keeping data; reinstall; uninstall deleting data. The installers and logs are uploaded as artifacts.

## Repositories

- **Source (private):** this repository. CI runs here; nothing is published from it directly.
- **Releases (public): `ecaepsey/localmind-releases`.** Contains only release assets: `LocalMind-Setup-<version>.exe`, its `.sha256`, `LocalMind-Setup.exe` (a copy with a fixed name), `latest.json`, `latest.json.sig` and the release notes. No source code, secrets, databases, documents or build folders.
  - The landing page links to `https://github.com/ecaepsey/localmind-releases/releases/latest/download/LocalMind-Setup.exe`, which always serves the latest published installer.
  - Installed apps read `https://github.com/ecaepsey/localmind-releases/releases/latest/download/latest.json` (and `.sig`). `LOCALMIND_UPDATE_URL` can point them to your own server later; what is trusted is the signing key, not the address.

One-time setup:

1. Create the **public** repository `ecaepsey/localmind-releases`, empty or with a README.
2. Create a fine-grained personal access token with **Contents: read and write** on `localmind-releases` only, and add it to this repository as the Actions secret `RELEASES_TOKEN`.
3. Create the signing key on your machine (never commit the private key; back it up, because without it no update can be published to existing installations):
   ```bash
   uv run --project backend python packaging/release/release.py keygen ~/.localmind/release-key.pem
   ```
   This writes only the **public** key into `backend/src/localmind/modules/updates/release.py`; commit that change.

## Releasing a version

1. Bump `__version__` in `backend/src/localmind/__init__.py` (and `version` in `backend/pyproject.toml`), commit and push.
2. Tag and push: `git tag v0.2.0 && git push origin v0.2.0`. `.github/workflows/release.yml` checks that the tag matches the version, builds the installer on Windows, and creates a **draft** release in `localmind-releases` with only the installer, its `.sha256` and `LocalMind-Setup.exe`.
3. Download the installer from the draft and sign the release information locally:
   ```bash
   uv run --project backend python packaging/release/release.py sign \
     --key ~/.localmind/release-key.pem --installer LocalMind-Setup-0.2.0.exe --version 0.2.0 \
     --base-url https://github.com/ecaepsey/localmind-releases/releases/download/v0.2.0 \
     --notes-en "What changed" --notes-ru "Что изменилось" --out dist/
   ```
4. Attach `dist/latest.json` and `dist/latest.json.sig` to the draft, add the release notes, and publish it. Installed apps see the update from then on.

## Code signing

Installers are currently unsigned, so Windows SmartScreen warns on first run ("Windows protected your PC" → More info → Run anyway; see `docs/INSTALL.md`). Before commercial distribution, buy an OV or EV code-signing certificate and sign `LocalMind.exe` and the installer with `signtool` after the PyInstaller and Inno Setup steps (Inno Setup's `SignTool` directive can sign the installer and uninstaller). In-app updates do not depend on it: they verify the Ed25519-signed release information.
