"""Installed-app test for a clean Windows machine (run by .github/workflows/windows.yml).

Each stage drives the installed LocalMind the way a customer would, through the installer and
the app's own API, and fails loudly with the reason. Standard library only.

    python smoke_test.py install <installer.exe>
    python smoke_test.py setup              # first launch, runtime + model download, setup
    python smoke_test.py chat               # document upload and a cited answer
    python smoke_test.py restart            # stop, no leftover processes, start, data kept
    python smoke_test.py upgrade <newer-installer.exe>
    python smoke_test.py uninstall [--delete-data]
    python smoke_test.py reinstall-keeps-data <installer.exe>
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

LOCAL = Path(os.environ["LOCALAPPDATA"])
APP_DIR = LOCAL / "Programs" / "LocalMind"
EXE = APP_DIR / "LocalMind.exe"
DATA = LOCAL / "LocalMind"
START_MENU = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
# Small models keep CI fast; customers get the recommendation from the setup wizard.
CHAT_MODEL = os.environ.get("SMOKE_CHAT_MODEL", "qwen3:0.6b")
DOCUMENT = (
    "# Returns policy\n\nCustomers may return goods within 30 days with the receipt. "
    "The returns desk is open Monday to Friday.\n"
)


def log(message: str) -> None:
    print(f"[smoke] {message}", flush=True)


def fail(message: str) -> None:
    log(f"FAILED: {message}")
    # Shown as an annotation on the workflow run (readable without opening the logs).
    print(f"::error title=Installed-app test::{message}", flush=True)
    for name in ("launcher.log", "localmind.log", "ollama.log"):
        path = DATA / "logs" / name
        if path.exists():
            print(f"----- {name} (last 40 lines) -----")
            print("\n".join(path.read_text(errors="replace").splitlines()[-40:]))
    sys.exit(1)


def wait(condition: Any, seconds: float, what: str) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = condition()
        if result:
            return result
        time.sleep(1)
    fail(f"timed out after {seconds:.0f} s waiting for {what}")


def url() -> str:
    try:
        return str(json.loads((DATA / "instance.json").read_text())["url"])
    except (OSError, ValueError, KeyError):
        return ""


def api(method: str, path: str, body: Any = None, raw: bytes | None = None, ctype: str = "") -> Any:
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    headers = {"Content-Type": ctype or "application/json"} if data is not None else {}
    request = urllib.request.Request(f"{url()}/api/v1{path}", data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 - localhost
        text = response.read().decode()
    return json.loads(text) if text.strip().startswith(("{", "[")) else text


def healthy() -> bool:
    try:
        return bool(url()) and api("GET", "/health")["components"]["backend"]["status"] == "ok"
    except OSError:
        return False


def processes(name: str) -> list[str]:
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return [line for line in out.splitlines() if line.lower().startswith(f'"{name.lower()}"')]


def resources(moment: str) -> None:
    """Memory of LocalMind's processes and disk used by the app and its data."""
    memory = []
    for name in ("LocalMind.exe", "ollama.exe"):
        for line in processes(name):
            fields = [f.strip('"') for f in line.split('","')]
            memory.append(f"{name} {fields[-1]}")

    def size(folder: Path) -> int:
        return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) if folder.exists() else 0

    log(
        f"Resources {moment}: {', '.join(memory) or 'no processes'}; "
        f"program files {size(APP_DIR) / 2**20:.0f} MB, data {size(DATA) / 2**20:.0f} MB"
    )


def uninstaller_running() -> bool:
    out = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=False
    ).stdout
    return any(line.lower().startswith('"_iu') for line in out.splitlines())


def start() -> None:
    # LOCALMIND_EMBEDDING_MODEL is set for the whole CI job (small model, also after upgrades).
    subprocess.Popen([str(EXE), "--background"], close_fds=True)  # noqa: S603
    wait(healthy, 120, "LocalMind to answer")
    log(f"LocalMind is running at {url()}")


def stop() -> None:
    result = subprocess.run([str(EXE), "--stop"], timeout=120, check=False)  # noqa: S603
    if result.returncode != 0:
        fail(f"--stop exited with {result.returncode}")
    wait(lambda: not processes("LocalMind.exe"), 60, "LocalMind.exe to exit")
    wait(lambda: not processes("ollama.exe"), 60, "LocalMind's private Ollama to exit")
    if (DATA / "instance.json").exists():
        fail("instance.json left behind")
    log("Stopped; no LocalMind or Ollama processes left")


def run_installer(installer: str, *extra: str) -> None:
    command = [installer, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", *extra]
    result = subprocess.run(command, timeout=900, check=False)  # noqa: S603
    if result.returncode != 0:
        fail(f"installer exited with {result.returncode}")


def stage_install(installer: str) -> None:
    run_installer(installer, "/TASKS=desktopicon,autostart", f"/LOG={Path.cwd() / 'install.log'}")
    for path in (EXE, START_MENU / "LocalMind.lnk", START_MENU / "Stop LocalMind.lnk"):
        if not path.exists():
            fail(f"missing after install: {path}")
    desktop = Path(os.environ["USERPROFILE"]) / "Desktop" / "LocalMind.lnk"
    log(f"Installed to {APP_DIR}; desktop shortcut: {desktop.exists()}")
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        value, _ = winreg.QueryValueEx(key, "LocalMind")
    if "--background" not in value:
        fail(f"unexpected autostart entry: {value}")
    copies = list((DATA / "updates" / "installers").glob("LocalMind-Setup-*.exe"))
    if not copies:
        fail("the installer did not keep a copy for rollback")
    log("Shortcuts, start-with-Windows entry and rollback installer copy are in place")


def stage_setup() -> None:
    start()
    status = api("GET", "/setup/status")
    if status["completed"]:
        fail("a clean machine should start in the setup wizard")
    hw = status["hardware"]
    log(f"Hardware: {hw['os']} {hw['architecture']}, {hw['memory_total_bytes'] // 2**30} GB, "
        f"GPUs {[g['name'] for g in hw['gpus']]}, recommended {status['recommendation']['chat_model']}, "
        f"warnings {status['recommendation']['warnings']}, runtime {status['runtime']['state']}")
    api("POST", "/setup/model", {"model": CHAT_MODEL})
    api("POST", "/setup/prepare")
    started = time.monotonic()

    def ready() -> bool:
        s = api("GET", "/setup/status")
        if s["error_code"] and not s["preparing"]:
            fail(f"setup preparation failed: {s['error_code']}: {s['error_message']}")
        return bool(s["ready"])

    wait(ready, 2400, "the AI runtime and models")
    log(f"Runtime and models ready in {time.monotonic() - started:.0f} s")
    resources("after setup")
    api("PUT", "/business-profile", {"company_name": "Smoke Test LLP", "industry": "Retail",
                                     "description": "", "preferred_language": "English"})
    api("POST", "/setup/complete")
    log("Setup completed")


def stage_chat() -> None:
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"returns.md\"\r\n"
        f"Content-Type: text/markdown\r\n\r\n{DOCUMENT}\r\n--{boundary}--\r\n"
    ).encode()
    document = api("POST", "/documents", raw=body, ctype=f"multipart/form-data; boundary={boundary}")

    def indexed() -> bool:
        items = api("GET", f"/knowledge/indexing?document_id={document['id']}")["documents"]
        return bool(items) and items[0]["indexing_status"] == "indexed"

    wait(indexed, 300, "the document to be indexed")
    request = urllib.request.Request(
        f"{url()}/api/v1/chat/stream",
        data=json.dumps({"client_message_id": uuid.uuid4().hex,
                         "message": "Within how many days can customers return goods?"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=600) as response:  # noqa: S310 - localhost
        stream = response.read().decode()
    done = [json.loads(block.split("data: ", 1)[1]) for block in stream.split("\n\n")
            if block.startswith("event: done")]
    if not done:
        fail(f"no answer: {stream[-500:]}")
    cited = [c["document_name"] for c in done[0]["citations"] if c["cited"]]
    log(f"Answer: {done[0]['content'][:200]!r}; cited {cited}; validation {done[0]['validation_status']}")
    resources("after answering")
    if "returns.md" not in cited:
        fail("the answer did not cite the uploaded document")


def stage_restart() -> None:
    stop()
    start()
    documents = api("GET", "/documents")["total"]
    conversations = api("GET", "/conversations")["total"]
    completed = api("GET", "/setup/state")["completed"]
    log(f"After restart: setup completed {completed}, {documents} document(s), {conversations} conversation(s)")
    if not (completed and documents >= 1 and conversations >= 1):
        fail("data was not kept across the restart")


def stage_upgrade(installer: str) -> None:
    before = api("GET", "/documents")["total"]
    # Installed over the running app: the installer stops it first and restarts it after.
    run_installer(installer, "/RESTART=1")
    wait(healthy, 180, "LocalMind to restart after the upgrade")
    after = api("GET", "/documents")["total"]
    copies = sorted(p.name for p in (DATA / "updates" / "installers").glob("LocalMind-Setup-*.exe"))
    log(f"Upgraded; documents {before} -> {after}; kept installers {copies}")
    if after != before or len(copies) < 2:
        fail("the upgrade lost data or did not keep the previous installer")


def stage_uninstall(delete: bool) -> None:
    uninstaller = APP_DIR / "unins000.exe"
    if not uninstaller.exists():
        fail("uninstaller missing")
    log_file = Path.cwd() / ("uninstall-delete.log" if delete else "uninstall.log")
    args = [str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log_file}"]
    env = dict(os.environ)
    if delete:
        args.append("/DELETEDATA=1")
        env["LOCALMIND_DELETE_DATA"] = "1"
    subprocess.run(args, timeout=600, check=False, env=env)  # noqa: S603
    wait(lambda: not EXE.exists(), 120, "program files to be removed")
    # unins000.exe hands over to a temporary copy of itself (_iu*.tmp) and returns at once;
    # the data is deleted at the very end, so wait for that copy to finish.
    wait(lambda: not uninstaller_running(), 180, "the uninstaller to finish")
    wait(lambda: not processes("LocalMind.exe") and not processes("ollama.exe"), 60, "processes to exit")
    if (START_MENU / "LocalMind.lnk").exists():
        fail("Start Menu shortcut left behind")
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        try:
            winreg.QueryValueEx(key, "LocalMind")
            fail("start-with-Windows entry left behind")
        except FileNotFoundError:
            pass
    kept = (DATA / "localmind.db").exists()
    log(f"Uninstalled; data kept: {kept}")
    if kept == delete:
        lines = log_file.read_text(errors="replace").splitlines() if log_file.exists() else []
        relevant = [ln for ln in lines if "customer data" in ln.lower() or "localmind\\localmind" in ln.lower()]
        tail = " | ".join((relevant or lines)[-10:]) or "no uninstall log"
        fail(("customer data was deleted although it should be kept" if not delete
              else "customer data was kept although deletion was requested") + f" (uninstall log: {tail})")


def stage_reinstall_keeps_data(installer: str) -> None:
    run_installer(installer)
    start()
    if not api("GET", "/setup/state")["completed"] or api("GET", "/documents")["total"] < 1:
        fail("a reinstall did not find the kept data")
    log("Reinstall found the kept data; setup not repeated")
    stop()


def main() -> None:
    stage, args = sys.argv[1], sys.argv[2:]
    {
        "install": lambda: stage_install(args[0]),
        "setup": stage_setup,
        "chat": stage_chat,
        "restart": stage_restart,
        "upgrade": lambda: stage_upgrade(args[0]),
        "uninstall": lambda: stage_uninstall("--delete-data" in args),
        "reinstall-keeps-data": lambda: stage_reinstall_keeps_data(args[0]),
        "stop": stop,
    }[stage]()
    log(f"stage {stage}: passed")


if __name__ == "__main__":
    main()
