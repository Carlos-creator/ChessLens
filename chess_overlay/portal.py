"""Captura de pantalla en Linux con Wayland: portal ScreenCast (xdg-desktop-portal) + PipeWire.

En Wayland las apps no pueden leer la pantalla directamente (mss devuelve todo negro). El portal
pide permiso una vez (el diálogo del escritorio) y entrega un stream de PipeWire por monitor; lo
leemos con gst-launch-1.0 (paquetes gstreamer1.0-tools y gstreamer1.0-pipewire) y guardamos el
último cuadro de cada monitor. El permiso se recuerda con restore_token, así que el diálogo sale
solo la primera vez.

Un solo PortalScreenCast por proceso (get()); es seguro leerlo desde varios hilos.
"""
from __future__ import annotations

import itertools
import logging
import os
import shutil
import subprocess
import sys
import threading
import time

import numpy as np

from .paths import DATA_DIR

log = logging.getLogger("chess_overlay")

TOKEN_FILE = DATA_DIR / "portal_token.txt"
MAX_FPS = 15  # la visión lee unas pocas veces por segundo; más solo gasta CPU
FIRST_FRAME_TIMEOUT = 8.0  # KWin manda cuadros negros los primeros segundos del stream


class PortalError(RuntimeError):
    pass


def _system_env() -> dict:
    """Entorno para gst-launch: en el ejecutable de PyInstaller, sin las librerías empaquetadas
    (LD_LIBRARY_PATH apunta a _internal y rompería el GStreamer del sistema)."""
    env = dict(os.environ)
    if "LD_LIBRARY_PATH_ORIG" in env:
        env["LD_LIBRARY_PATH"] = env.pop("LD_LIBRARY_PATH_ORIG")
    elif getattr(sys, "frozen", False):
        env.pop("LD_LIBRARY_PATH", None)
    return env


def _has_color(buf: bytearray) -> bool:
    """¿Hay algo que no sea negro? Muestra de píxeles, sin mirar el byte de relleno de BGRx."""
    px = np.frombuffer(buf, np.uint8).reshape(-1, 4)[::997, :3]
    return bool(px.any())


class _Stream:
    """Un monitor: proceso gst-launch que escribe cuadros BGRx crudos por stdout."""

    def __init__(self, node: int, fd: int, left: int, top: int, width: int, height: int):
        self.left, self.top, self.width, self.height = left, top, width, height
        self._frame: bytes | None = None
        self._ready = threading.Event()
        self._black_until = time.monotonic() + FIRST_FRAME_TIMEOUT - 1
        caps = f"video/x-raw,format=BGRx,width={width},height={height}"
        cmd = [shutil.which("gst-launch-1.0") or "gst-launch-1.0", "-q",
               "pipewiresrc", f"fd={fd}", f"path={node}", "always-copy=true", "keepalive-time=500", "!",
               "videorate", f"max-rate={MAX_FPS}", "!", "videoconvert", "!", "videoscale", "!", caps, "!",
               "fdsink", "fd=1", "sync=false"]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(fd,),
                                      bufsize=0, env=_system_env())
        threading.Thread(target=self._read, daemon=True, name=f"portal-{node}").start()

    def _read(self):
        size = self.width * self.height * 4
        out = self._proc.stdout
        while True:
            buf = bytearray(size)
            view, got = memoryview(buf), 0
            while got < size:
                n = out.readinto(view[got:])
                if not n:
                    err = self._proc.stderr.read().decode(errors="replace").strip()
                    log.warning("Captura PipeWire terminada: %s", err or f"código {self._proc.poll()}")
                    self._ready.set()
                    return
                got += n
            self._frame = bytes(buf)
            if not self._ready.is_set() and (_has_color(buf) or time.monotonic() > self._black_until):
                self._ready.set()

    @property
    def monitor(self) -> dict:
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}

    def frame(self) -> np.ndarray:
        """Último cuadro del monitor (BGR, solo lectura)."""
        self._ready.wait(FIRST_FRAME_TIMEOUT)
        if self._frame is None:
            raise PortalError("La captura de pantalla (PipeWire) no entrega imagen.")
        img = np.frombuffer(self._frame, np.uint8).reshape(self.height, self.width, 4)
        return img[:, :, :3]

    def close(self):
        if self._proc.poll() is None:
            self._proc.terminate()


class PortalScreenCast:
    _instance: PortalScreenCast | None = None
    _lock = threading.Lock()

    @classmethod
    def get(cls) -> PortalScreenCast:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def __init__(self):
        from jeepney import DBusAddress
        from jeepney.io.blocking import open_dbus_connection

        if not shutil.which("gst-launch-1.0"):
            raise PortalError("Falta GStreamer para capturar la pantalla en Wayland. Instálalo con: "
                              "sudo apt install gstreamer1.0-tools gstreamer1.0-pipewire")
        self._conn = open_dbus_connection(bus="SESSION", enable_fds=True)
        self._portal = DBusAddress("/org/freedesktop/portal/desktop", bus_name="org.freedesktop.portal.Desktop",
                                   interface="org.freedesktop.portal.ScreenCast")
        self._sender = self._conn.unique_name[1:].replace(".", "_")
        self._tokens = itertools.count()

        res = self._request("CreateSession", "a{sv}", lambda opts: (opts,),
                            {"session_handle_token": ("s", "chesslens")})
        session = res["session_handle"][1]
        opts = {"types": ("u", 1), "multiple": ("b", True), "cursor_mode": ("u", 1), "persist_mode": ("u", 2)}
        token = TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""
        if token:
            opts["restore_token"] = ("s", token)
        self._request("SelectSources", "oa{sv}", lambda o: (session, o), opts)
        res = self._request("Start", "osa{sv}", lambda o: (session, "", o), {})
        if "restore_token" in res:
            TOKEN_FILE.write_text(res["restore_token"][1], encoding="utf-8")
        streams = res.get("streams", ("", []))[1]
        if not streams:
            raise PortalError("El escritorio no compartió ninguna pantalla.")

        self.streams: list[_Stream] = []
        for node, props in streams:
            x, y = props.get("position", ("", (0, 0)))[1]
            w, h = props["size"][1]
            self.streams.append(_Stream(node, self._open_remote(session), x, y, w, h))
        self.streams.sort(key=lambda s: (s.left, s.top))
        log.info("Captura por portal: %s", [s.monitor for s in self.streams])

    def _request(self, method: str, signature: str, args, options: dict) -> dict:
        """Llama a un método del portal y espera su señal Response (puede esperar al diálogo)."""
        from jeepney import MatchRule, message_bus, new_method_call

        token = f"chesslens{next(self._tokens)}"
        path = f"/org/freedesktop/portal/desktop/request/{self._sender}/{token}"
        rule = MatchRule(type="signal", interface="org.freedesktop.portal.Request", member="Response",
                         path=path)
        self._conn.send_and_get_reply(message_bus.AddMatch(rule))
        with self._conn.filter(rule) as queue:
            reply = self._conn.send_and_get_reply(
                new_method_call(self._portal, method, signature, args({**options, "handle_token": ("s", token)})))
            if reply.header.message_type.name == "error":
                raise PortalError(f"Portal {method}: {reply.body}")
            code, results = self._conn.recv_until_filtered(queue).body
        if code != 0:
            raise PortalError("No diste permiso para compartir la pantalla." if code == 1
                              else f"El portal falló en {method} (código {code}).")
        return results

    def _open_remote(self, session: str) -> int:
        from jeepney import new_method_call
        reply = self._conn.send_and_get_reply(
            new_method_call(self._portal, "OpenPipeWireRemote", "oa{sv}", (session, {})))
        return reply.body[0].to_raw_fd()

    def monitors(self) -> list[dict]:
        return [s.monitor for s in self.streams]

    def grab(self, x: int, y: int, w: int, h: int) -> np.ndarray:
        """Región en coordenadas absolutas; lo que cae fuera de los monitores queda negro."""
        out = np.zeros((h, w, 3), np.uint8)
        for s in self.streams:
            x0, y0 = max(x, s.left), max(y, s.top)
            x1, y1 = min(x + w, s.left + s.width), min(y + h, s.top + s.height)
            if x0 < x1 and y0 < y1:
                out[y0 - y:y1 - y, x0 - x:x1 - x] = s.frame()[y0 - s.top:y1 - s.top, x0 - s.left:x1 - s.left]
        return out

    def close(self):
        for s in self.streams:
            s.close()
        self._conn.close()
