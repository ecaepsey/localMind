# Installing LocalMind on Windows

LocalMind runs entirely on your computer. Your documents and conversations never leave it.

## What you need

- Windows 10 or 11, 64-bit (x64). ARM-based Windows PCs are not supported yet.
- At least 8 GB of memory (4 GB works with the small model, slowly). A graphics card makes answers faster but is not required.
- About 8 GB of free disk space: the AI runtime (about 2 GB unpacked), the models (2–4 GB) and your documents.
- An internet connection **once**, during setup, to download the AI runtime and models. After that, LocalMind works offline.

No administrator rights, Python, Node.js or other tools are needed.

## Install

1. Download the installer (`LocalMind-Setup.exe`) from the LocalMind website or https://github.com/ecaepsey/localmind-releases/releases/latest.
2. Open it. Windows may show **"Windows protected your PC"** (Microsoft Defender SmartScreen), because this early version is not yet signed with a code-signing certificate. Click **More info**, check that the file name is `LocalMind-Setup-…exe`, then click **Run anyway**.
3. Follow the installer: choose whether to create a desktop shortcut and whether to start LocalMind when you sign in to Windows, then click **Install**.
4. LocalMind opens in your web browser.

LocalMind is installed for your Windows account only, in `%LOCALAPPDATA%\Programs\LocalMind`. Your data is kept separately in `%LOCALAPPDATA%\LocalMind`.

## First launch: the setup wizard

The wizard takes a few minutes, plus download time:

1. **Welcome.**
2. **Hardware check**: memory, processor, graphics card and free disk space, with warnings if something is short.
3. **AI model**: LocalMind recommends a model for your computer. Models you already have in Ollama are reused; nothing is downloaded twice.
4. **Download**: LocalMind uses an Ollama that is already installed, or downloads its own copy (about 1.7 GB, checked against a known fingerprint before use), then the chat model and the search model. You can pause and continue; if the download is interrupted, or you close the browser or restart the computer, it continues where it stopped.
5. **Company profile** and 6. **Assistant**: your company's name and description, the assistant's name and how it uses your documents.
7. **Documents** (optional): drag in manuals, instructions or policies (PDF, Markdown, text).
8. **Ready**: start chatting.

If you close the wizard, it opens again at the same step next time.

## Everyday use

- **Open LocalMind**: the Start menu or desktop shortcut. If it is already running, the shortcut just opens it in the browser.
- **Quit**: the **Quit** button at the top of the page, or **Stop LocalMind** in the Start menu. LocalMind also stops its AI runtime (but never an Ollama you run yourself).
- **Start with Windows**: switch it on or off under **Administration → Company profile**.
- LocalMind is reachable only from this computer (`http://127.0.0.1:8080`, or the next free port if 8080 is taken). Access from other computers will come with user accounts in a later version.

## Updates

Under **Administration → System health → Updates**, click **Check for updates** (this only asks for the latest version number; none of your data is sent). If a new version is available, read what changed, click **Download**, then **Install and restart**. LocalMind backs up your data first, installs the update, and opens again with all documents, settings and conversations.

Updates are signed: LocalMind installs only updates whose information is signed by the LocalMind release key and whose installer matches the signed fingerprint. If a new version cannot start, LocalMind restores your data from before the update and reinstalls the previous version automatically.

You can also install a newer version by running its installer over the current one; your data is kept.

## Backups

**Administration → Backup & restore** saves everything to a file you can download and restore later. AI models are not included (they can be downloaded again). Backups are not encrypted: keep downloaded backups somewhere safe.

## Uninstall

Windows **Settings → Apps → Installed apps → LocalMind → Uninstall**. You are asked whether to also delete your data:

- **No** (default): documents, settings, conversations and backups stay in `%LOCALAPPDATA%\LocalMind`, and a later reinstall continues where you left off.
- **Yes**: that folder is deleted, including the downloaded AI runtime.

AI models stay in Ollama's model folder (`%USERPROFILE%\.ollama\models`), shared with any Ollama you use yourself. Delete that folder to free the space if you do not use Ollama otherwise.

## Troubleshooting

- **The browser does not open**: open `http://127.0.0.1:8080` yourself (or start LocalMind again; it opens the running copy).
- **Setup download fails**: check the internet connection and click **Retry**; it continues where it stopped.
- **Something else**: **Administration → System health** shows what is wrong and how to fix it. Logs are in `%LOCALAPPDATA%\LocalMind\logs` (they never contain your messages or documents).
