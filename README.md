# Overview

A local Windows PC monitoring dashboard built with Python's standard library,
HTML, CSS, and vanilla JavaScript. No Python packages or frontend build tools
are required.

## Start

Install Python 3.10 or later if it is not already available, then double-click
`app.py` or run:

```powershell
python app.py
```

Overview opens in your browser. Keep the console window open while using it;
press Ctrl+C or close the window to stop the server. It listens only on
`127.0.0.1` using an automatically selected port.

## Measurements

- CPU load comes from `GetSystemTimes`, and memory from Windows memory APIs.
  Installed memory and usable memory can differ because of hardware reservations.
- GPU load is the busiest reported GPU engine across all adapters, using Windows
  GPU performance counters. It is not a per-adapter average; availability
  depends on the driver and Windows performance counters.
- Network rates are measured on active physical adapters, excluding filter and
  virtual adapters to avoid double counting. Adapter status is not an internet
  connectivity test. The graph shows download history scaled to the highest
  visible sample.
- Storage reports accessible fixed and removable logical drives. USB entries
  are currently present Windows Plug and Play device instances, so a single
  physical device can have multiple entries.
- FPS, CPU/GPU temperatures, USB negotiated speed, per-port activity, and USB
  power consumption are unavailable without an additional compatible source.
  Overview does not install or integrate one, and never fabricates readings.
- Gaming mode rearranges and highlights existing metrics; it does not change
  Windows priorities or performance settings.

The interface polls the local server every two seconds. GPU counters update
approximately every five seconds and hardware/device inventory approximately
every minute. When a Windows API or counter cannot provide a reading, the
dashboard reports it as unavailable.

## Tests

```powershell
python -m unittest
```
