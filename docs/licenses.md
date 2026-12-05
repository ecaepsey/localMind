# Dependency and model licenses

Every dependency must allow commercial redistribution. This table records the licenses as understood when each dependency was added. **Re-verify all of them before the first commercial release**, and generate a full transitive list with `pip-licenses` and `license-checker`.

## Backend (runtime)

| Package | License |
|---|---|
| fastapi | MIT |
| starlette | BSD-3-Clause |
| uvicorn | BSD-3-Clause |
| pydantic, pydantic-settings | MIT |
| httpx | BSD-3-Clause |
| SQLite (via Python's stdlib `sqlite3`, bundled with Python) | Public domain |
| python-multipart | Apache-2.0 |
| sqlite-vec (SQLite extension, bundled in the wheel) | MIT / Apache-2.0 (verified 0.1.9 on 2026-12-03; pre-1.0; no Windows ARM wheel) |
| cryptography (Ed25519 check of signed update information) | Apache-2.0 OR BSD-3-Clause (verified 51.0.1 on 2026-12-05); its dependencies cffi (MIT-0) and pycparser (BSD-3-Clause) |
| psutil (CPU, memory and disk figures on the System health page) | BSD-3-Clause (verified 7.2.2 on 2026-12-04; wheels for Windows, macOS and Linux) |
| pypdfium2 (Python bindings) | Apache-2.0 / BSD-3-Clause |
| PDFium (bundled in the pypdfium2 wheel) | BSD-3-Clause / Apache-2.0 |
| Libraries bundled in the PDFium binary: FreeType, HarfBuzz, ICU, libjpeg-turbo, libpng, libtiff, OpenJPEG, Little CMS, zlib, abseil, AGG, fast_float, highway, simdutf, dragonbox | Permissive (FTL/BSD/MIT/zlib/IJG/Unicode/Apache-2.0); the musl Linux build also bundles libgcc/libstdc++ under the GCC Runtime Library Exception |

PDFium's bundled notices are in the wheel's `pypdfium2-*.dist-info/licenses/` folder (verified for 5.15.2 on 2026-12-03). **The installer must ship these notice files.** PyMuPDF was rejected (AGPL or a paid license).

## Windows packaging (shipped in or used to build the installer)

| Component | License | Notes |
|---|---|---|
| Python runtime (bundled by PyInstaller) | PSF License | Permits redistribution. |
| PyInstaller (bootloader bundled in `LocalMind.exe`) | GPL-2.0-or-later **with the bootloader exception** | The exception explicitly allows distributing the built program under any license. Verified 6.22.3, 2026-12-05. |
| pyinstaller-hooks-contrib (build only) | GPL-2.0-or-later / Apache-2.0 | Build-time hooks, not distributed. |
| Inno Setup 6 (installer and uninstaller stubs) | Inno Setup License | Free for commercial use; requires keeping its copyright notice in the documentation. |
| Ollama v0.40.19 (`ollama-windows-amd64.zip`) | MIT | **Not redistributed**: downloaded by the customer's setup wizard from Ollama's GitHub release and verified by SHA-256. The archive includes NVIDIA CUDA runtime libraries under NVIDIA's redistribution terms, which apply to Ollama's distribution, not to LocalMind's installer. |

## Frontend (bundled)

| Package | License |
|---|---|
| react, react-dom | MIT |
| react-markdown, remark-gfm, rehype-highlight | MIT |
| highlight.js | BSD-3-Clause |
| tailwindcss, @tailwindcss/typography | MIT |

Build-only tools (Vite, TypeScript, ESLint, Vitest, pytest, ruff, mypy, types-psutil (Apache-2.0, type stubs from typeshed), Playwright for manual browser checks outside the repository) are not distributed.

## AI runtime and models

| Component | License | Notes |
|---|---|---|
| Ollama | MIT | Will be redistributed by the installer (Phase 4). |
| Qwen3 (0.6B–32B dense) | Apache 2.0 | Default family. Confirm on each model card. Verified from the bundled license in Ollama: `qwen3:0.6b`, `qwen3:1.7b`, `qwen3:4b` (2026-11-30). |
| BGE-M3 (`bge-m3` in Ollama, embeddings) | MIT | Verified from the license bundled in the Ollama model, 2026-12-03. Downloaded by the administrator from the Knowledge Base page (1.16 GB), not shipped in the installer. |
| Qwen2.5-3B | Qwen Research License | **Not for commercial use. Do not ship.** |
