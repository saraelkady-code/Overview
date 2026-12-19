"""Overview: a dependency-free Windows monitoring dashboard."""

import argparse
import ctypes
from ctypes import wintypes
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gpu_adapters import enumerate_adapters


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
LOG = logging.getLogger("overview")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GITHUB_PAGES_ORIGIN = "https://saraelkady-code.github.io"
LOCAL_PORT = 8765


class FILETIME(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    def value(self):
        return (self.high << 32) | self.low


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD), ("load", wintypes.DWORD),
        ("total_physical", ctypes.c_ulonglong), ("available_physical", ctypes.c_ulonglong),
        ("total_page", ctypes.c_ulonglong), ("available_page", ctypes.c_ulonglong),
        ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
        ("available_extended_virtual", ctypes.c_ulonglong),
    ]


class MIB_IF_ROW2(ctypes.Structure):
    _fields_ = [
        ("luid", ctypes.c_ulonglong), ("index", wintypes.ULONG),
        ("guid", ctypes.c_ubyte * 16), ("alias", wintypes.WCHAR * 257),
        ("description", wintypes.WCHAR * 257), ("address_length", wintypes.ULONG),
        ("address", ctypes.c_ubyte * 32), ("permanent_address", ctypes.c_ubyte * 32),
        ("mtu", wintypes.ULONG), ("type", wintypes.ULONG),
        ("tunnel_type", wintypes.ULONG), ("media_type", wintypes.ULONG),
        ("physical_medium_type", wintypes.ULONG), ("access_type", wintypes.ULONG),
        ("direction_type", wintypes.ULONG), ("flags", ctypes.c_ubyte),
        ("oper_status", wintypes.ULONG), ("admin_status", wintypes.ULONG),
        ("media_connect_state", wintypes.ULONG), ("network_guid", ctypes.c_ubyte * 16),
        ("connection_type", wintypes.ULONG), ("transmit_speed", ctypes.c_ulonglong),
        ("receive_speed", ctypes.c_ulonglong), ("in_octets", ctypes.c_ulonglong),
        ("in_ucast", ctypes.c_ulonglong), ("in_non_ucast", ctypes.c_ulonglong),
        ("in_discards", ctypes.c_ulonglong), ("in_errors", ctypes.c_ulonglong),
        ("in_unknown", ctypes.c_ulonglong), ("in_ucast_octets", ctypes.c_ulonglong),
        ("in_multicast_octets", ctypes.c_ulonglong), ("in_broadcast_octets", ctypes.c_ulonglong),
        ("out_octets", ctypes.c_ulonglong), ("out_ucast", ctypes.c_ulonglong),
        ("out_non_ucast", ctypes.c_ulonglong), ("out_discards", ctypes.c_ulonglong),
        ("out_errors", ctypes.c_ulonglong), ("out_ucast_octets", ctypes.c_ulonglong),
        ("out_multicast_octets", ctypes.c_ulonglong), ("out_broadcast_octets", ctypes.c_ulonglong),
        ("out_queue", ctypes.c_ulonglong),
    ]


class MIB_IF_TABLE2(ctypes.Structure):
    _fields_ = [("count", wintypes.ULONG), ("rows", MIB_IF_ROW2 * 1)]


def cpu_percent(previous, current):
    """GetSystemTimes kernel time includes idle time."""
    if previous is None:
        return None
    idle, kernel, user = (current[i] - previous[i] for i in range(3))
    total = kernel + user
    if total <= 0 or idle < 0 or idle > total:
        return None
    return round(100 * (total - idle) / total, 1)


def counter_rate(previous, current, elapsed):
    if previous is None or elapsed <= 0:
        return None
    # A reset must not appear as a fabricated traffic spike.
    if current < previous:
        return None
    return round((current - previous) / elapsed)


def powershell_json(script, timeout=25):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, creationflags=CREATE_NO_WINDOW, check=True,
    )
    if not result.stdout.strip():
        raise ValueError("PowerShell returned no data")
    return json.loads(result.stdout)


STATIC_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$cpu = @(Get-CimInstance Win32_Processor | Select-Object -ExpandProperty Name)
$gpu = @(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name)
$os = Get-CimInstance Win32_OperatingSystem | Select-Object -ExpandProperty Caption
$usb = @(Get-CimInstance Win32_PnPEntity -Filter "PNPDeviceID LIKE 'USB\\%'" |
    Where-Object { $_.Present -eq $true } |
    Select-Object Name, Status, PNPDeviceID)
@{cpu=$cpu; gpu=$gpu; os=$os; usb=$usb} | ConvertTo-Json -Depth 4 -Compress
"""

GPU_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$engines = @(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine)
$groups = @{}
foreach ($engine in $engines) {
    if ($engine.Name -match '^(?:pid_\d+_)?luid_0x([0-9a-f]{8})_0x([0-9a-f]{8})_phys_(\d+)_eng_(\d+)_engtype_(.+)$') {
        $adapter = "$($Matches[1].ToUpperInvariant())_$($Matches[2].ToUpperInvariant())"
        $key = "phys_$($Matches[3])_eng_$($Matches[4])"
        if (-not $groups.ContainsKey($adapter)) { $groups[$adapter] = @{} }
        if (-not $groups[$adapter].ContainsKey($key)) {
            $groups[$adapter][$key] = @{name=$Matches[5]; usage=0.0}
        }
        $groups[$adapter][$key].usage += [double]$engine.UtilizationPercentage
    }
}
@{engines=$groups} | ConvertTo-Json -Depth 5 -Compress
"""

DISK_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
$disks = @(Get-CimInstance Win32_PerfFormattedData_PerfDisk_LogicalDisk |
    Where-Object { $_.Name -match '^[A-Za-z]:$' } |
    Select-Object Name, PercentDiskTime, DiskReadBytesPerSec, DiskWriteBytesPerSec)
@{disks=$disks} | ConvertTo-Json -Depth 3 -Compress
"""


def combine_gpu_readings(adapters, engine_data):
    readings = []
    for adapter in adapters:
        engines = []
        for engine_id, engine in sorted(engine_data.get(adapter["id"], {}).items()):
            value = engine["usage"]
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                value = None
            else:
                value = round(min(100.0, max(0.0, value)), 1)
            engines.append({"id": engine_id, "name": engine["name"], "usage": value})
        readings.append({**adapter, "engines": engines})
    return readings


class Monitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = {
            "cpu": None, "gpus": None, "memory": None, "installed_memory": None, "network": None,
            "drives": [], "disk_activity": None, "hardware": None, "updated": None,
            "hardware_error": None, "gpu_error": None,
        }
        self.previous_cpu = None
        self.previous_interfaces = None
        self.previous_network_time = None
        self.stop_event = threading.Event()
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.iphlp = ctypes.WinDLL("iphlpapi", use_last_error=True)
        self.iphlp.GetIfTable2.argtypes = [ctypes.POINTER(ctypes.POINTER(MIB_IF_TABLE2))]
        self.iphlp.FreeMibTable.argtypes = [ctypes.c_void_p]

    def start(self):
        for target in (self.sample_loop, self.hardware_loop, self.gpu_loop, self.disk_loop):
            threading.Thread(target=target, daemon=True).start()

    def snapshot(self):
        with self.lock:
            return self.data.copy()

    def update(self, **values):
        with self.lock:
            self.data.update(values)

    def read_cpu(self):
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        if not self.kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            raise ctypes.WinError(ctypes.get_last_error())
        current = (idle.value(), kernel.value(), user.value())
        result = cpu_percent(self.previous_cpu, current)
        self.previous_cpu = current
        return result

    def read_memory(self):
        status = MEMORYSTATUSEX()
        status.length = ctypes.sizeof(status)
        if not self.kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise ctypes.WinError(ctypes.get_last_error())
        return {"total": status.total_physical,
                "used": status.total_physical - status.available_physical,
                "percent": status.load}

    def read_installed_memory(self):
        kilobytes = ctypes.c_ulonglong()
        if not self.kernel.GetPhysicallyInstalledSystemMemory(ctypes.byref(kilobytes)):
            raise ctypes.WinError(ctypes.get_last_error())
        return kilobytes.value * 1024

    def read_interfaces(self):
        table = ctypes.POINTER(MIB_IF_TABLE2)()
        result = self.iphlp.GetIfTable2(ctypes.byref(table))
        if result != 0:
            raise OSError(result, "GetIfTable2 failed")
        try:
            count = table.contents.count
            address = ctypes.addressof(table.contents) + MIB_IF_TABLE2.rows.offset
            rows = (MIB_IF_ROW2 * count).from_address(address)
            # Physical, non-filter adapters avoid counting the same traffic
            # again on Windows' virtual filter interfaces.
            return {row.luid: (row.in_octets, row.out_octets) for row in rows
                    if row.flags & 1 and not row.flags & 2 and row.type != 24 and row.oper_status == 1}
        finally:
            self.iphlp.FreeMibTable(table)

    def read_network(self):
        now = time.monotonic()
        interfaces = self.read_interfaces()
        download = upload = None
        if self.previous_interfaces is not None and interfaces.keys() == self.previous_interfaces.keys():
            elapsed = now - self.previous_network_time
            rates = [(counter_rate(self.previous_interfaces[key][0], value[0], elapsed),
                      counter_rate(self.previous_interfaces[key][1], value[1], elapsed))
                     for key, value in interfaces.items()]
            if all(d is not None and u is not None for d, u in rates):
                download = sum(d for d, _ in rates)
                upload = sum(u for _, u in rates)
        self.previous_interfaces = interfaces
        self.previous_network_time = now
        return {"connected": bool(interfaces), "download": download, "upload": upload}

    def read_drives(self):
        length = self.kernel.GetLogicalDriveStringsW(0, None)
        if not length:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_unicode_buffer(length + 1)
        if not self.kernel.GetLogicalDriveStringsW(len(buffer), buffer):
            raise ctypes.WinError(ctypes.get_last_error())
        drives = []
        for root in buffer[:length].split("\0"):
            if not root or self.kernel.GetDriveTypeW(root) not in (2, 3):
                continue
            available, total, free = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
            if not self.kernel.GetDiskFreeSpaceExW(root, ctypes.byref(available),
                                                   ctypes.byref(total), ctypes.byref(free)):
                LOG.warning("Could not read drive %s", root)
                drives.append({"name": root, "total": None, "used": None, "free": None})
                continue
            drives.append({"name": root, "total": total.value, "used": total.value - free.value,
                           "free": free.value})
        return drives

    def sample_loop(self):
        while not self.stop_event.is_set():
            for name, reader in (("cpu", self.read_cpu), ("memory", self.read_memory),
                                 ("installed_memory", self.read_installed_memory),
                                 ("network", self.read_network), ("drives", self.read_drives)):
                try:
                    self.update(**{name: reader()})
                except (OSError, ValueError) as exc:
                    LOG.warning("%s reading unavailable: %s", name, exc)
                    self.update(**{name: [] if name == "drives" else None})
            self.update(updated=time.time())
            self.stop_event.wait(2)

    def hardware_loop(self):
        while not self.stop_event.is_set():
            try:
                self.update(hardware=powershell_json(STATIC_SCRIPT), hardware_error=None)
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                LOG.warning("Hardware information unavailable: %s", exc)
                self.update(hardware=None, hardware_error="Windows hardware query failed")
            self.stop_event.wait(60)

    def gpu_loop(self):
        while not self.stop_event.is_set():
            try:
                adapters = enumerate_adapters()
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                LOG.warning("GPU adapter enumeration unavailable: %s", exc)
                self.update(gpus=None, gpu_error="Windows GPU adapter enumeration unavailable")
                self.stop_event.wait(5)
                continue
            try:
                engine_data = powershell_json(GPU_SCRIPT, timeout=15)["engines"]
                readings = combine_gpu_readings(adapters, engine_data)
                self.update(gpus=readings, gpu_error=None)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
                LOG.warning("GPU performance counter unavailable: %s", exc)
                self.update(gpus=combine_gpu_readings(adapters, {}),
                            gpu_error="Windows GPU performance counter unavailable")
            self.stop_event.wait(5)

    def disk_loop(self):
        while not self.stop_event.is_set():
            try:
                self.update(disk_activity=powershell_json(DISK_SCRIPT, timeout=15)["disks"])
            except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
                LOG.warning("Disk activity counters unavailable: %s", exc)
                self.update(disk_activity=None)
            self.stop_event.wait(5)


def make_handler(monitor):
    class Handler(BaseHTTPRequestHandler):
        def validate_request(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.send_error(403)
                return False
            origin = self.headers.get("Origin")
            local_origin = f"http://127.0.0.1:{self.server.server_port}"
            if origin is not None and origin not in (GITHUB_PAGES_ORIGIN, local_origin):
                self.send_error(403)
                return False
            return True

        def add_cors_headers(self):
            if self.headers.get("Origin") == GITHUB_PAGES_ORIGIN:
                self.send_header("Access-Control-Allow-Origin", GITHUB_PAGES_ORIGIN)
                self.send_header("Vary", "Origin")

        def do_OPTIONS(self):
            if not self.validate_request():
                return
            self.send_response(204)
            self.add_cors_headers()
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            if not self.validate_request():
                return
            path = self.path.split("?", 1)[0]
            if path == "/api/status":
                content = json.dumps(monitor.snapshot(), allow_nan=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
            elif path == "/monitor-ready.js":
                content = b"window.overviewMonitorReady = true;"
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
            else:
                files = {"/": ("dashboard.html", "text/html; charset=utf-8"),
                         "/style.css": ("style.css", "text/css; charset=utf-8"),
                         "/app.js": ("app.js", "text/javascript; charset=utf-8")}
                if path not in files:
                    self.send_error(404)
                    return
                filename, content_type = files[path]
                try:
                    content = (ROOT / filename).read_bytes()
                except OSError:
                    LOG.exception("Unable to read application asset %s", filename)
                    self.send_error(500)
                    return
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.add_cors_headers()
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, format, *args):
            LOG.debug(format, *args)

    return Handler


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def autostart_shortcut():
    return (Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu"
            / "Programs" / "Startup" / "Overview.lnk")


def install_autostart():
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        raise SystemExit("pythonw.exe was not found next to python.exe.")
    arguments = f'"{ROOT / "app.py"}" --background'
    script = (
        "$shell = New-Object -ComObject WScript.Shell; "
        f"$link = $shell.CreateShortcut({ps_quote(autostart_shortcut())}); "
        f"$link.TargetPath = {ps_quote(pythonw)}; "
        f"$link.Arguments = {ps_quote(arguments)}; "
        f"$link.WorkingDirectory = {ps_quote(ROOT)}; "
        "$link.Save()"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True, timeout=25, creationflags=CREATE_NO_WINDOW,
    )
    print(f"Overview will start hidden when you sign in to Windows:\n{autostart_shortcut()}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Overview Windows monitor.")
    parser.add_argument("--background", action="store_true",
                        help="run hidden without opening a browser; logs go to a file")
    parser.add_argument("--install-autostart", action="store_true",
                        help="start Overview hidden each time you sign in to Windows")
    args = parser.parse_args(argv)
    if os.name != "nt":
        raise SystemExit("Overview requires Windows.")
    if args.install_autostart:
        install_autostart()
        return
    if args.background:
        # pythonw has no console, so logs must go to a file.
        log_dir = Path(os.environ.get("LOCALAPPDATA", ROOT)) / "Overview"
        log_dir.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s",
                            filename=log_dir / "overview.log", encoding="utf-8")
    else:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    monitor = Monitor()
    monitor.start()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", LOCAL_PORT), make_handler(monitor))
    except OSError as exc:
        if not args.background:
            raise
        # Another copy is probably already serving the monitor.
        LOG.error("Could not start Overview on port %s: %s", LOCAL_PORT, exc)
        monitor.stop_event.set()
        return
    url = f"http://127.0.0.1:{server.server_port}/"
    if args.background:
        LOG.info("Overview monitor is running at %s", url)
    else:
        print(f"Overview is running at {url}\nKeep this window open. Press Ctrl+C to stop.")
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Overview.")
    finally:
        monitor.stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
