# Overview

Overview is a Windows desktop performance monitor. It shows CPU, individual
graphics adapters, memory, logical drives, and network activity in a
local-first dashboard. The executable includes Python; visitors do not need
to install Python or configure a browser.

## Download and run

Download `Overview-Setup.exe` from the project's
[latest release](https://github.com/saraelkady-code/Overview/releases/latest)
and open it on Windows 10 or later. The Microsoft Edge WebView2 Runtime must
be installed; it is included with most current Windows installations.
Overview does not install itself or start automatically.

The app is not code-signed. Windows SmartScreen may show a warning about an
unrecognized app. Only run an executable obtained from a source you trust.
Readings stay on the PC, and no account is required. Diagnostic logs are
written to `%LOCALAPPDATA%\Overview\desktop.log`.

## Publish the download page and app

1. Commit and push the project to the `main` branch on GitHub:

   ```powershell
   git add .github\workflows\pages.yml .github\workflows\release.yml .gitignore README.md app.js app.py index.html style.css test_app.py dashboard.html desktop.py gpu_adapters.py landing.css overview.ico requirements-build.txt
   git commit -m "Create Windows desktop app"
   git push origin main
   ```

   Under **Settings → Pages → Build and deployment**, select **GitHub
   Actions**. The Pages workflow publishes the download page.
2. Create and push a version tag, for example:

   ```powershell
   git tag v1.0.0
   git push origin v1.0.0
   ```

   The Windows release workflow tests the project, builds `Overview.exe`,
   packages it with Inno Setup, and attaches `Overview-Setup.exe` to a
   GitHub Release. Wait for the workflow to succeed.
   The website's download button points to the latest published release, so
   it will not work until a release with that asset exists.
3. Share the published GitHub Pages URL. Search engine listing is separate
   from publishing and is not guaranteed by this project.

## Build from source

On Windows with Python 3.14:

```powershell
python -m pip install -r requirements-build.txt
python -m unittest -v
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Overview --icon overview.ico --add-data "overview.ico;." --add-data "dashboard.html;." --add-data "app.js;." --add-data "style.css;." desktop.py
```

The installer build is `installer\Overview-Setup.exe` and can be created with
Inno Setup's `ISCC.exe installer.iss`. To run directly from source after
installing the dependencies, run `python desktop.py`.

## Measurements

- CPU utilization and memory are read from Windows APIs.
- Each graphics adapter detected through DXGI has its own view with activity
  for each reported engine, aggregated across processes. Windows can expose
  multiple logical adapters for one physical GPU; performance-counter and
  driver support varies, and missing readings are shown as unavailable.
- Disk read/write rates come from Windows logical-disk performance counters.
  Storage capacity is reported for accessible fixed and removable drives.
- Network rates are measured on active physical adapters, excluding filter
  and virtual adapters. Adapter status is not an internet connectivity test.
- FPS, temperatures, USB speed, and USB power are unavailable without an
  additional compatible source and are never fabricated.

The dashboard refreshes every two seconds; GPU and disk counters update about
every five seconds, and hardware inventory approximately every minute.

## Legacy browser mode

For development, `python app.py` still opens the monitor in a browser. The
optional `python app.py --install-autostart` command is for that legacy
background monitor only; remove `Overview.lnk` from `shell:startup` to undo
it. The desktop app does not require this option.
