# ADR 0010: Windows installer, desktop launcher, setup wizard and updates

**Status:** Accepted, 2026-12-05

## Context
Phase 7 turns LocalMind into an application a business installs and runs without technical help: a Windows installer, first-launch setup, reliable start and stop, and updates. Normal use must stay offline, and customer data must survive restarts, updates and uninstallation unless the user explicitly deletes it. The owner approved:
- downloading Ollama during setup (pinned version, verified) instead of bundling it;
- GitHub Releases as the initial update source, configurable later;
- `cryptography` for signature checks;
- localhost-only operation in Phase 7;
- unsigned installers for now.

## Decision
- **Packaging:** PyInstaller **folder** build (faster start and fewer antivirus false positives than a single-file build) wrapped in an **Inno Setup 6** installer.
  - NSIS was considered: it is equally capable but scripts are harder to maintain. MSI was rejected as needless complexity.
  - The installer is **per-user** (`PrivilegesRequired=lowest`): program files go to `%LOCALAPPDATA%\Programs\LocalMind` and data to `%LOCALAPPDATA%\LocalMind`, the existing default data folder.
- **One executable, three roles:**
  - `LocalMind.exe` (launcher):
    - holds an OS file lock, so only one instance runs; a second launch opens the browser at the running one;
    - picks a free port from 8080;
    - runs the server as a child process and restarts it after a crash (three times in five minutes), but not after a requested quit;
    - opens the browser.
  - `--serve`: the server.
  - The document-processing children run through `multiprocessing.freeze_support()`.
  - On Windows the launcher joins a job object that kills its children when it ends, so the server and the private Ollama never outlive it. The job allows breakaway, so the update installer can outlive the app it replaces.
  - Quit (button in the app, Stop shortcut, `--stop`, the installer) calls `POST /system/shutdown`, so requests finish and the private runtime is stopped.
- **AI runtime (refines ADR 0003):** at startup, an Ollama already answering at the configured address is used as is, models included. Otherwise LocalMind runs a private instance on `127.0.0.1:11435`:
  - It uses the user's installed Ollama binary if there is one; otherwise the pinned official `ollama-windows-amd64.zip` (v0.40.19, SHA-256 cross-checked with the release's `sha256sum.txt`) downloaded during setup.
  - The download resumes from a partial file, is verified before unpacking, and is unpacked with member-name checks.
  - The private instance is restarted with backoff and reported as failed after five restarts in ten minutes. LocalMind never stops an Ollama it did not start.
  - Models live in Ollama's default folder, so they are shared with, and reused from, any Ollama the user has.
- **Hardware detection and recommendation:**
  - **Sources:** `psutil` (memory, cores, disk), `nvidia-smi` or Windows' CIM query (graphics cards), with short time limits.
  - **Rules:** under 8 GB of memory, `qwen3:0.6b` with a warning; otherwise `qwen3:1.7b`. `qwen3:4b` is offered as experimental and never recommended (its reasoning leak from Phase 5 is open).
  - **Reuse:** an installed model that suits the computer is preferred over a download.
  - **Warnings:** too little memory or disk, unsupported architecture, no graphics card.
- **Setup wizard:**
  - **Screens:** an in-browser `/setup` with 8 screens, reusing the existing profile fields, knowledge modes and upload components.
  - **Progress:** saved in `app_state`, so the wizard reopens at the same step. Installations from before Phase 7 (with a saved profile, documents or conversations) skip it.
  - **Preparation:** installs or starts the runtime, then downloads the chosen and the search model through Ollama, with progress, pause and retry. Ollama resumes partial model downloads.
  - **Model choice:** the chosen chat model is stored and replaces the configured default.
- **Updates:** checked only when the user asks.
  - A release publishes `latest.json`, its Ed25519 signature `latest.json.sig`, and the installer. The app trusts only release information signed with the private key matching the embedded public key, and installs only an installer whose SHA-256 and size match it.
  - The key is created and kept by the release owner (`packaging/release/release.py`). The download address (`LOCALMIND_UPDATE_URL`) can change without changing what is trusted.
  - **Installing:** back up the data with the Phase 6 service, record `updates/pending.json`, and start the installer detached (`/VERYSILENT /RESTART=1`). The installer stops LocalMind, replaces the program files and starts it again; database migrations run at startup.
  - **Outcome:** the new launcher records success once its server answers. If it cannot start, it restores the pre-update backup offline and reinstalls the previous version from the installer copy that every install keeps in `updates/installers` (newest three kept).
- **Uninstall** stops LocalMind first and asks whether to delete the data (default: keep it). A silent uninstall keeps data unless `/DELETEDATA=1` is passed. Start-with-Windows entries are removed either way.
- **Network:** the launcher refuses any listening address but `127.0.0.1` (no accounts yet).
- **Verification:**
  - **Windows:** GitHub Actions on a fresh Windows machine per run: the test suites, plus the installer built and exercised end to end, including the real runtime download and a cited answer with outbound internet blocked by firewall rules.
  - **macOS:** the same launcher, runtime manager and PyInstaller spec are tested on the developer's Mac.

## Alternatives considered
- **Bundling Ollama:** a roughly 1.9 GB installer, and redistributing NVIDIA's GPU libraries. Rejected by the owner in favour of a verified download.
- **A Windows service:** needs administrator rights and a separate desktop component to open the browser; per-user processes are simpler and enough for a single-user install.
- **A tray icon:** needs an LGPL library or substantial Windows API code; Quit in the app and the Stop shortcut cover shutdown. Possible later.
- **Authenticode as the only update check:** requires a code-signing certificate, which is not bought yet. The Ed25519 signature works without it and can be combined with it later.

## Consequences
- Unsigned installers trigger SmartScreen on first run until a certificate is used.
- Setup needs the internet once (runtime and models). An offline installation is possible only if Ollama and the models are already present.
- The first update can only be published after the owner runs `keygen` and commits the public key; until then update checks are disabled.
- If the release signing key is lost, existing installations cannot receive signed updates (a manual reinstall still works).
- Windows ARM, Windows Server, multi-user machines and proxies were not tested.
