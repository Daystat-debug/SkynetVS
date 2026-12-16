"""Windows 64-bit. Private WGL surface, GPU or the Qt distribution's llvmpipe."""
import ctypes as c
from pathlib import Path
import struct
import PySide6
from PySide6.QtGui import QImage

P, I, F, S = c.c_void_p, c.c_int, c.c_float, c.c_char_p
user = c.WinDLL("user32")
gdi = c.WinDLL("gdi32")


def bind(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype, f.argtypes = result, args
    return f


VERTEX = b"""#version 120
varying vec2 vUv;
void main() {
    gl_Position = gl_Vertex;
    vUv = vec2(gl_Vertex.x, -gl_Vertex.y);
}
"""
FB, RB, COLOR = 0x8D40, 0x8D41, 0x8CE0


class Volume:
    """One context per view. Create, draw and dispose on the widget's thread."""
    window = dc = context = None
    size = 0

    def __init__(self, software):
        self.software = software
        self.gl = gl = c.WinDLL(str(Path(PySide6.__file__).with_name("opengl32sw.dll"))
                                if software else "opengl32.dll")
        self.current = bind(gl, "wglMakeCurrent", I, P, P)
        self.getdc = bind(gl, "wglGetCurrentDC", P)
        self.getrc = bind(gl, "wglGetCurrentContext", P)
        self.proc = bind(gl, "wglGetProcAddress", P, S)
        try:
            self.window = bind(user, "CreateWindowExW", P, I, c.c_wchar_p, c.c_wchar_p,
                               I, I, I, I, I, P, P, P, P)(
                0x08000080, "STATIC", "", -2147483648, 0, 0, 8, 8, None, None, None, None)
            if not self.window:
                raise RuntimeError("WGL window")
            self.dc = bind(user, "GetDC", P, P)(self.window)
            fmt = struct.pack("HHIBB30x", 40, 1, 0x24, 0, 32)
            choose = bind(gl if software else gdi, ("wgl" if software else "")+"ChoosePixelFormat", I, P, P)
            apply = bind(gl if software else gdi, ("wgl" if software else "")+"SetPixelFormat", I, P, I, P)
            if not self.dc or not apply(self.dc, choose(self.dc, fmt), fmt):
                raise RuntimeError("WGL pixel format")
            self.context = bind(gl, "wglCreateContext", P, P)(self.dc)
            previous = self.enter()
            try:
                self.initialize()
            finally:
                self.current(*previous)
        except Exception:
            self.close()
            raise

    def enter(self):
        previous = self.getdc(), self.getrc()
        if not self.context or not self.current(self.dc, self.context):
            raise RuntimeError("WGL context")
        return previous

    def close(self, *_):
        if self.context:
            bind(self.gl, "wglDeleteContext", I, P)(self.context)
            self.context = None
        if self.dc:
            bind(user, "ReleaseDC", I, P, P)(self.window, self.dc)
            self.dc = None
        if self.window:
            bind(user, "DestroyWindow", I, P)(self.window)
            self.window = None

    def initialize(self):
        def fn(name, ret, *args):
            try:
                f = bind(self.gl, "gl"+name, ret, *args)
            except AttributeError:
                addr = self.proc(("gl"+name).encode())
                if addr in (None, 1, 2, 3, P(-1).value):
                    raise RuntimeError(name)
                f = c.WINFUNCTYPE(ret, *args)(addr)
            setattr(self, name, f)

        for name, result, args in (
            ("GetString", S, [I]), ("GetError", I, []), ("CreateShader", I, [I]),
            ("ShaderSource", None, [I,I,P,P]), ("CompileShader", None, [I]),
            ("GetShaderiv", None, [I,I,P]), ("GetShaderInfoLog", None, [I,I,P,P]),
            ("CreateProgram", I, []), ("AttachShader", None, [I,I]), ("LinkProgram", None, [I]),
            ("GetProgramiv", None, [I,I,P]), ("GetProgramInfoLog", None, [I,I,P,P]),
            ("GetUniformLocation", I, [I,S]), ("UseProgram", None, [I]),
            ("Uniform1f", None, [I,F]), ("Uniform3f", None, [I,F,F,F]),
            ("GenFramebuffers", None, [I,P]), ("BindFramebuffer", None, [I,I]),
            ("GenRenderbuffers", None, [I,P]), ("BindRenderbuffer", None, [I,I]),
            ("RenderbufferStorage", None, [I]*4), ("FramebufferRenderbuffer", None, [I]*4),
            ("CheckFramebufferStatus", I, [I]), ("Viewport", None, [I]*4),
            ("ReadPixels", None, [I]*6+[P]), ("Begin", None, [I]), ("End", None, []),
            ("Vertex2f", None, [F,F])
        ):
            fn(name, result, *args)
        self.driver = " / ".join(self.GetString(i).decode() for i in [0x1F01, 0x1F02])
        self.programs = [self.program(Path(__file__).with_name(n+".frag").read_bytes())
                         for n in ("compact", "large")]
        fb, rb = I(), I()
        self.GenFramebuffers(1, c.byref(fb))
        self.GenRenderbuffers(1, c.byref(rb))
        self.BindFramebuffer(FB, fb)
        self.BindRenderbuffer(RB, rb)
        self.rb = rb

    def program(self, source):
        prog = self.CreateProgram()
        def verify(obj, query, log, key):
            ok = I()
            query(obj, key, c.byref(ok))
            if not ok.value:
                buf = c.create_string_buffer(4096)
                log(obj, len(buf), None, buf)
                raise RuntimeError(buf.value.decode())
        for stage, src in ((0x8B31, VERTEX), (0x8B30, source)):
            sh = self.CreateShader(stage)
            self.ShaderSource(sh, 1, c.byref(S(src)), None)
            self.CompileShader(sh)
            verify(sh, self.GetShaderiv, self.GetShaderInfoLog, 0x8B81)
            self.AttachShader(prog, sh)
        self.LinkProgram(prog)
        verify(prog, self.GetProgramiv, self.GetProgramInfoLog, 0x8B82)
        return prog, {}

    def draw(self, side, large, values):
        previous = self.enter()
        try:
            if side != self.size:
                self.RenderbufferStorage(RB, 0x8058, side, side)
                self.FramebufferRenderbuffer(FB, COLOR, RB, self.rb)
                if self.CheckFramebufferStatus(FB) != 0x8CD5:
                    raise RuntimeError("FBO")
                self.Viewport(0, 0, side, side)
                self.size = side
            program, locations = self.programs[large]
            self.UseProgram(program)
            for name, value in values.items():
                if name not in locations:
                    locations[name] = self.GetUniformLocation(program, ("u"+name).encode())
                if isinstance(value, tuple):
                    self.Uniform3f(locations[name], *value)
                else:
                    self.Uniform1f(locations[name], value)
            self.Begin(4)
            self.Vertex2f(-1, -1)
            self.Vertex2f(3, -1)
            self.Vertex2f(-1, 3)
            self.End()
            image = QImage(side, side, QImage.Format.Format_RGBA8888)
            self.ReadPixels(0, 0, side, side, 0x1908, 0x1401, c.addressof(c.c_char.from_buffer(image.bits())))
            if self.GetError():
                raise RuntimeError("OpenGL readback")
            return image
        finally:
            self.current(*previous)
