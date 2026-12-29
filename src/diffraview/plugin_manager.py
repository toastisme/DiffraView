import asyncio
import atexit
import json
import os
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class PluginLoadError(Exception):
    pass


class PluginManager:
    """
    Loads third-party DiffraView plugins.

    A plugin is any folder containing a `diffraview-plugin.json` manifest
    (name; optional viewerEntry, actionsEntry, viewerTabs, logo) plus pre-built
    static web assets. The manifest's entries are served over a small stdlib
    HTTP server so the client can load them in an iframe regardless of where
    the client is running relative to the server.
    """

    MANIFEST_FILENAME = "diffraview-plugin.json"
    SERVER_STARTUP_TIMEOUT = 120

    def __init__(self, port: int = 50030):
        self.port = port
        self.root_dir = None
        self.name = None
        self.viewer_entry = None
        self.actions_entry = None
        self.viewer_tabs = []
        self.logo = None
        self.logo_light = None
        self.server = None
        self.params_provider = None
        self._server_proc = None
        # Clients connecting together each call start_server
        self._server_lock = threading.Lock()
        self._httpd = None
        self._thread = None

    def is_loaded(self) -> bool:
        return self.root_dir is not None

    def load(self, folder: str) -> dict:
        manifest_path = os.path.join(folder, self.MANIFEST_FILENAME)
        if not os.path.isfile(manifest_path):
            raise PluginLoadError(f"No {self.MANIFEST_FILENAME} found in {folder}")

        with open(manifest_path) as f:
            try:
                manifest = json.load(f)
            except json.JSONDecodeError as e:
                raise PluginLoadError(f"Invalid {self.MANIFEST_FILENAME}: {e}")

        name = manifest.get("name")
        viewer_entry = manifest.get("viewerEntry")
        actions_entry = manifest.get("actionsEntry")
        logo = manifest.get("logo")
        logo_light = manifest.get("logoLight")

        if not name or not isinstance(name, str):
            raise PluginLoadError(f"{self.MANIFEST_FILENAME} is missing a valid 'name'")
        if viewer_entry is not None:
            if not isinstance(viewer_entry, str):
                raise PluginLoadError(
                    f"{self.MANIFEST_FILENAME}'s 'viewerEntry' must be a string or null"
                )
            if not os.path.isfile(os.path.join(folder, viewer_entry)):
                raise PluginLoadError(f"viewerEntry '{viewer_entry}' not found in {folder}")
        viewer_tabs = self._parse_viewer_tabs(manifest.get("viewerTabs"), folder)

        if actions_entry is not None:
            if not isinstance(actions_entry, str):
                raise PluginLoadError(
                    f"{self.MANIFEST_FILENAME}'s 'actionsEntry' must be a string or null"
                )
            if not os.path.isfile(os.path.join(folder, actions_entry)):
                raise PluginLoadError(f"actionsEntry '{actions_entry}' not found in {folder}")

        if not (viewer_entry or actions_entry or viewer_tabs):
            raise PluginLoadError(
                f"{self.MANIFEST_FILENAME} needs a 'viewerEntry', 'actionsEntry' or 'viewerTabs'"
            )

        if logo is not None:
            if not isinstance(logo, str):
                raise PluginLoadError(f"{self.MANIFEST_FILENAME}'s 'logo' must be a string or null")
            if not os.path.isfile(os.path.join(folder, logo)):
                raise PluginLoadError(f"logo '{logo}' not found in {folder}")

        # Light-theme logo, padded like DiffraView's logo_light.png (dark
        # rounded rectangle, 30/297 of the logo width each side, 22/297
        # top and bottom) so the client can size it the same way.
        if logo_light is not None:
            if not isinstance(logo_light, str):
                raise PluginLoadError(
                    f"{self.MANIFEST_FILENAME}'s 'logoLight' must be a string or null"
                )
            if not os.path.isfile(os.path.join(folder, logo_light)):
                raise PluginLoadError(f"logoLight '{logo_light}' not found in {folder}")

        server = self._parse_server(manifest.get("server"), folder)

        # "module:function" building model predictions for pipeline runs
        params_provider = manifest.get("paramsProviders")
        if params_provider is not None and (
            not isinstance(params_provider, str) or ":" not in params_provider
        ):
            raise PluginLoadError(
                f"{self.MANIFEST_FILENAME}'s 'paramsProviders' must be 'module:function'"
            )

        self.unload()

        self.root_dir = folder
        self.name = name
        self.viewer_entry = viewer_entry
        self.actions_entry = actions_entry
        self.viewer_tabs = viewer_tabs
        self.logo = logo
        self.logo_light = logo_light
        self.server = server
        self.params_provider = params_provider

        self._start_static_server()
        return self.info()

    def info(self) -> dict:
        """The `plugin` state the client is sent for the loaded plugin."""
        base_url = f"http://127.0.0.1:{self.port}/"
        return {
            "name": self.name,
            "viewerUrl": (base_url + self.viewer_entry) if self.viewer_entry else None,
            "actionsUrl": (base_url + self.actions_entry) if self.actions_entry else None,
            "viewerTabs": [
                {"id": t["id"], "label": t["label"], "url": base_url + t["entry"]}
                for t in self.viewer_tabs
            ],
            # Replaces DiffraView's own top-right logo while this plugin is
            # active (see App.tsx) -- optional so a plugin without a `logo`
            # entry just keeps DiffraView's default.
            "logoUrl": (base_url + self.logo) if self.logo else None,
            "logoLightUrl": (base_url + self.logo_light) if self.logo_light else None,
        }

    def _start_static_server(self):
        # SimpleHTTPRequestHandler sends Last-Modified but no Cache-Control,
        # so browsers apply heuristic caching to plugin assets -- an iframe
        # whose src URL never changes can then keep serving a stale plugin
        # build across reloads/rebuilds even after a hard refresh of the
        # outer DiffraView page. Disable caching entirely so plugin authors
        # always see their latest rebuilt dist/.
        class _NoCacheHandler(SimpleHTTPRequestHandler):
            def end_headers(self):
                self.send_header("Cache-Control", "no-store")
                super().end_headers()

        handler = partial(_NoCacheHandler, directory=self.root_dir)
        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def _parse_viewer_tabs(self, tabs, folder):
        """Tabs added to DiffraView's viewers: [{"id", "label", "entry"}]."""
        if tabs is None:
            return []
        name = self.MANIFEST_FILENAME
        if not isinstance(tabs, list):
            raise PluginLoadError(f"{name}'s 'viewerTabs' must be a list")
        result, ids = [], set()
        for tab in tabs:
            if not isinstance(tab, dict) or not all(
                isinstance(tab.get(k), str) and tab.get(k) for k in ("id", "label", "entry")
            ):
                raise PluginLoadError(f"{name}'s 'viewerTabs' need an 'id', 'label' and 'entry'")
            if tab["id"] in ids:
                raise PluginLoadError(f"{name}'s viewer tab id '{tab['id']}' is repeated")
            if not os.path.isfile(os.path.join(folder, tab["entry"])):
                raise PluginLoadError(f"viewer tab entry '{tab['entry']}' not found in {folder}")
            ids.add(tab["id"])
            result.append({k: tab[k] for k in ("id", "label", "entry")})
        return result

    def _parse_server(self, server, folder):
        """
        Optional backend the plugin's pages talk to:
        {"script": "<path in folder>", "args": [...], "port": <int>}.
        Run with this Python on load, stopped on unload or exit.
        """
        if server is None:
            return None
        name = self.MANIFEST_FILENAME
        if not isinstance(server, dict):
            raise PluginLoadError(f"{name}'s 'server' must be an object or null")
        script, args, port = server.get("script"), server.get("args", []), server.get("port")
        if not isinstance(script, str) or not os.path.isfile(os.path.join(folder, script)):
            raise PluginLoadError(f"{name}'s server 'script' not found in {folder}")
        if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
            raise PluginLoadError(f"{name}'s server 'args' must be a list of strings")
        if not isinstance(port, int) or isinstance(port, bool):
            raise PluginLoadError(f"{name}'s server 'port' must be an integer")
        return {"script": script, "args": args, "port": port}

    def _port_open(self, port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.25)
            return s.connect_ex(("127.0.0.1", port)) == 0

    def start_server(self):
        """
        Starts the plugin's backend unless something already listens on its
        port (e.g. one started by hand), then waits until it listens.
        """
        with self._server_lock:
            self._start_server()

    def _start_server(self):
        if self.server is None or self._server_proc is not None:
            return
        port = self.server["port"]
        if self._port_open(port):
            print(f"Plugin server port {port} already in use; using that server")
            return
        proc = self._server_proc = subprocess.Popen(
            [sys.executable, self.server["script"], *self.server["args"]],
            cwd=self.root_dir,
        )
        atexit.register(self.stop_server)
        deadline = time.monotonic() + self.SERVER_STARTUP_TIMEOUT
        while not self._port_open(port):
            if proc.poll() is not None:
                self._server_proc = None
                raise PluginLoadError(
                    f"{self.name}'s server exited during startup (code {proc.returncode}); "
                    "see the DiffraView server output"
                )
            if time.monotonic() > deadline:
                self.stop_server()
                raise PluginLoadError(f"{self.name}'s server did not start on port {port}")
            time.sleep(0.25)

    async def start_server_async(self):
        await asyncio.to_thread(self.start_server)

    def stop_server(self):
        proc, self._server_proc = self._server_proc, None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    def unload(self):
        self.stop_server()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
            self._thread = None
        self.root_dir = None
        self.name = None
        self.viewer_entry = None
        self.actions_entry = None
        self.viewer_tabs = []
        self.logo = None
        self.logo_light = None
        self.server = None
        self.params_provider = None
