"""Read the running Photoshop server's method table. Never invoke a script."""
import ctypes as c


def ready():
    from photoshop_dispatch import GUID, photoshop_registration
    ole = c.OleDLL('ole32')
    automation = c.OleDLL('oleaut32')
    ole.CoInitialize(None)
    try:
        cls, iid, null = GUID(), GUID(), GUID()
        ole.CLSIDFromProgID(photoshop_registration(), c.byref(cls))
        ole.CLSIDFromString('{00020400-0000-0000-C000-000000000046}', c.byref(iid))
        ptr = c.c_void_p
        unknown, dispatch = ptr(), ptr()
        def method(obj, index, result, *args):
            table = c.cast(obj, c.POINTER(c.POINTER(ptr))).contents
            return c.WINFUNCTYPE(result, ptr, *args)(table[index])
        automation.GetActiveObject(c.byref(cls), None, c.byref(unknown))
        try:
            query = method(unknown, 0, c.c_int32, c.POINTER(GUID), c.POINTER(ptr))
            if query(unknown, c.byref(iid), c.byref(dispatch)) != 0:
                return False
            try:
                lookup = method(dispatch, 5, c.c_int32, c.POINTER(GUID), c.POINTER(c.c_wchar_p),
                                c.c_uint, c.c_uint, c.POINTER(c.c_int32))
                name = (c.c_wchar_p * 1)('DoJavaScript')
                return lookup(dispatch, c.byref(null), name, 1, 0, c.byref(c.c_int32())) == 0
            finally:
                method(dispatch, 2, c.c_uint)(dispatch)
        finally:
            method(unknown, 2, c.c_uint)(unknown)
    finally:
        ole.CoUninitialize()


if __name__ == '__main__':
    raise SystemExit(0 if ready() else 1)
