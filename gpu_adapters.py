"""Enumerate Windows graphics adapters and their performance-counter IDs."""

import ctypes
from ctypes import wintypes
import logging


LOG = logging.getLogger("overview")
KMTQAITYPE_ADAPTERTYPE = 15


class GUID(ctypes.Structure):
    _fields_ = [
        ("data1", wintypes.DWORD), ("data2", wintypes.WORD),
        ("data3", wintypes.WORD), ("data4", ctypes.c_ubyte * 8),
    ]


class LUID(ctypes.Structure):
    _fields_ = [("low", wintypes.DWORD), ("high", wintypes.LONG)]


class ADAPTER_DESC1(ctypes.Structure):
    _fields_ = [
        ("description", wintypes.WCHAR * 128), ("vendor_id", wintypes.UINT),
        ("device_id", wintypes.UINT), ("subsys_id", wintypes.UINT),
        ("revision", wintypes.UINT), ("dedicated_video_memory", ctypes.c_size_t),
        ("dedicated_system_memory", ctypes.c_size_t), ("shared_system_memory", ctypes.c_size_t),
        ("adapter_luid", LUID), ("flags", wintypes.UINT),
    ]


class OPEN_ADAPTER_FROM_LUID(ctypes.Structure):
    _fields_ = [("luid", LUID), ("handle", wintypes.UINT)]


class QUERY_ADAPTER_INFO(ctypes.Structure):
    _fields_ = [
        ("handle", wintypes.UINT), ("kind", wintypes.UINT),
        ("data", ctypes.c_void_p), ("size", wintypes.UINT),
    ]


class CLOSE_ADAPTER(ctypes.Structure):
    _fields_ = [("handle", wintypes.UINT)]


def is_indirect_display_only(flags):
    # D3DKMT_ADAPTERTYPE: IndirectDisplayDevice without RenderSupported.
    return bool(flags & 0x40) and not bool(flags & 0x01)


def adapter_type(luid):
    gdi = ctypes.WinDLL("gdi32")
    open_adapter = gdi.D3DKMTOpenAdapterFromLuid
    open_adapter.argtypes = [ctypes.POINTER(OPEN_ADAPTER_FROM_LUID)]
    open_adapter.restype = ctypes.c_long
    query = gdi.D3DKMTQueryAdapterInfo
    query.argtypes = [ctypes.POINTER(QUERY_ADAPTER_INFO)]
    query.restype = ctypes.c_long
    close_adapter = gdi.D3DKMTCloseAdapter
    close_adapter.argtypes = [ctypes.POINTER(CLOSE_ADAPTER)]
    close_adapter.restype = ctypes.c_long
    opened = OPEN_ADAPTER_FROM_LUID(luid, 0)
    status = open_adapter(ctypes.byref(opened))
    if status != 0:
        raise OSError(f"D3DKMTOpenAdapterFromLuid failed: 0x{status & 0xFFFFFFFF:08X}")
    try:
        flags = wintypes.UINT()
        info = QUERY_ADAPTER_INFO(
            opened.handle, KMTQAITYPE_ADAPTERTYPE, ctypes.addressof(flags), ctypes.sizeof(flags)
        )
        status = query(ctypes.byref(info))
        if status != 0:
            raise OSError(f"D3DKMTQueryAdapterInfo failed: 0x{status & 0xFFFFFFFF:08X}")
        return flags.value
    finally:
        closed = CLOSE_ADAPTER(opened.handle)
        status = close_adapter(ctypes.byref(closed))
        if status != 0:
            LOG.warning("D3DKMTCloseAdapter failed: 0x%08X", status & 0xFFFFFFFF)


def _method(interface, index, result_type, *argument_types):
    table = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result_type, ctypes.c_void_p, *argument_types)(table[index])


def _release(interface):
    _method(interface, 2, wintypes.ULONG)(interface)


def enumerate_adapters():
    iid = GUID(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))
    factory = ctypes.c_void_p()
    create = ctypes.WinDLL("dxgi").CreateDXGIFactory1
    create.argtypes = [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    create.restype = ctypes.c_long
    result = create(ctypes.byref(iid), ctypes.byref(factory))
    if result < 0:
        raise OSError(f"CreateDXGIFactory1 failed: 0x{result & 0xFFFFFFFF:08X}")

    adapters = []
    try:
        enumerate_one = _method(factory, 12, ctypes.c_long, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
        index = 0
        while True:
            adapter = ctypes.c_void_p()
            result = enumerate_one(factory, index, ctypes.byref(adapter))
            if result & 0xFFFFFFFF == 0x887A0002:
                break
            if result < 0:
                raise OSError(f"EnumAdapters1 failed: 0x{result & 0xFFFFFFFF:08X}")
            try:
                description = ADAPTER_DESC1()
                get_desc = _method(adapter, 10, ctypes.c_long, ctypes.POINTER(ADAPTER_DESC1))
                result = get_desc(adapter, ctypes.byref(description))
                if result < 0:
                    raise OSError(f"GetDesc1 failed: 0x{result & 0xFFFFFFFF:08X}")
                if not description.flags & 2:
                    luid = description.adapter_luid
                    try:
                        display_only = is_indirect_display_only(adapter_type(luid))
                    except OSError as exc:
                        LOG.warning("Could not identify GPU adapter type for %s: %s",
                                    description.description, exc)
                        display_only = False
                    if not display_only:
                        adapters.append({
                            "id": f"{luid.high & 0xFFFFFFFF:08X}_{luid.low:08X}",
                            "name": description.description,
                            "dedicated_memory": description.dedicated_video_memory,
                        })
            finally:
                _release(adapter)
            index += 1
    finally:
        _release(factory)
    return adapters
