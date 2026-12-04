# -*- coding: utf-8 -*-
"""
Auto-actualizador standalone para RPGTerminal (Consola / Rich, sin dependencias externas).
"""

from __future__ import annotations

import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import webbrowser
from typing import Any, Dict, Optional, Tuple

APP_NAME = "RPG Terminal"
APP_ID = "rpg_terminal"
GITHUB_REPO = "Media-Hub-Site/RPGTerminal"
DEFAULT_VERSION = '1.1.5'
FALLBACK_SETUP_ASSET = "MediaHub-RPGTerminal-Setup.exe"
FALLBACK_ZIP_ASSET = "MediaHub-RPGTerminal.zip"

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_LATEST_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _build_ssl_context() -> ssl.SSLContext:
    try:
        return ssl.create_default_context()
    except Exception:
        return ssl._create_unverified_context()


def _request_headers() -> Dict[str, str]:
    headers = {
        "User-Agent": f"MediaHub-{APP_ID}-Updater",
        "Accept": "application/vnd.github+json",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _get_hub_apps_dir() -> str:
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return os.path.normcase(os.path.abspath(os.path.join(home, ".mediahub", "apps")))


def is_portable_launcher_install() -> bool:
    if not getattr(sys, "frozen", False):
        return False
    try:
        exe_path = os.path.normcase(os.path.abspath(sys.executable))
        return exe_path.startswith(_get_hub_apps_dir() + os.sep)
    except Exception:
        return False


def get_current_version() -> str:
    candidates: list[str] = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.dirname(os.path.abspath(sys.executable)))
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            candidates.append(meipass)
    # TerminalGameClient/src/core/updater.py -> subir 4 niveles hasta la raíz de RPGTerminal
    here = os.path.dirname(os.path.abspath(__file__))
    for depth in (3, 4, 2, 1):
        cand = here
        for _ in range(depth):
            cand = os.path.dirname(cand)
        if cand not in candidates:
            candidates.append(cand)
    for base in candidates:
        vf = os.path.join(base, "version.json")
        if os.path.isfile(vf):
            try:
                with open(vf, "r", encoding="utf-8") as fh:
                    v = str(json.load(fh).get("version", "")).strip().lstrip("vV")
                if v:
                    return v
            except Exception:
                pass
    return DEFAULT_VERSION


def parse_version_tuple(version_str: str) -> Tuple[int, ...]:
    cleaned = str(version_str or "").strip().lstrip("vV").split("-", 1)[0]
    nums = re.findall(r"\d+", cleaned)
    return tuple(int(n) for n in nums)


def is_newer_version(current: str, latest: str) -> bool:
    cur_t = parse_version_tuple(current)
    lat_t = parse_version_tuple(latest)
    if not cur_t or not lat_t:
        return bool(latest and current != latest)
    max_len = max(len(cur_t), len(lat_t))
    return (lat_t + (0,) * (max_len - len(lat_t))) > (cur_t + (0,) * (max_len - len(cur_t)))


def extract_version_from_tag(tag: str) -> str:
    m = re.search(r"v?(\d+(?:\.\d+)+)", str(tag or ""), re.IGNORECASE)
    return m.group(1) if m else str(tag or "").strip().lstrip("vV")


def _check_latest_tag_via_redirect(timeout: float = 2.5) -> str:
    req = urllib.request.Request(RELEASES_LATEST_URL, headers=_request_headers(), method="HEAD")
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_build_ssl_context()),
        _NoRedirectHandler(),
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            loc = resp.headers.get("Location", "")
    except urllib.error.HTTPError as exc:
        loc = exc.headers.get("Location", "") if exc.headers else ""
    except Exception:
        return ""
    if "/releases/tag/" in loc:
        return loc.split("/releases/tag/")[-1].split("?")[0].strip()
    return ""


def _fetch_release_json(timeout: float = 4.0) -> Optional[Dict[str, Any]]:
    req = urllib.request.Request(API_URL, headers=_request_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_build_ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def fetch_latest_release(current_version: Optional[str] = None, timeout: float = 2.5) -> Optional[Dict[str, Any]]:
    curr_v = (current_version or get_current_version()).strip().lstrip("vV")
    raw_tag = _check_latest_tag_via_redirect(timeout=timeout)
    data = None
    if raw_tag:
        lat_v = extract_version_from_tag(raw_tag)
    else:
        data = _fetch_release_json(timeout=timeout)
        if not data:
            return None
        raw_tag = str(data.get("tag_name", "")).strip()
        lat_v = extract_version_from_tag(raw_tag)

    if not lat_v or not is_newer_version(curr_v, lat_v):
        return None

    if data is None:
        data = _fetch_release_json(timeout=4.0)

    portable_mode = is_portable_launcher_install()
    download_url = ""
    asset_name = ""
    notes = ""
    release_url = f"https://github.com/{GITHUB_REPO}/releases/tag/{raw_tag}"
    if data:
        notes = str(data.get("body") or "").strip()
        release_url = str(data.get("html_url") or release_url)
        assets = data.get("assets", []) or []
        target_ext = ".zip" if portable_mode else ".exe"
        for a in assets:
            n = str(a.get("name", ""))
            if n.lower().endswith(target_ext):
                download_url = str(a.get("browser_download_url") or "")
                asset_name = n
                break
    if not download_url:
        asset_name = FALLBACK_ZIP_ASSET if portable_mode else FALLBACK_SETUP_ASSET
        download_url = f"https://github.com/{GITHUB_REPO}/releases/latest/download/{asset_name}"

    return {
        "version": lat_v,
        "tag": raw_tag or f"v{lat_v}",
        "current_version": curr_v,
        "notes": notes,
        "download_url": download_url,
        "asset_name": asset_name,
        "release_url": release_url,
        "is_portable": portable_mode,
    }


def _launch_portable_zip_updater(zip_path: str, target_version: str) -> None:
    app_dir = os.path.dirname(os.path.abspath(sys.executable))
    exe_path = os.path.abspath(sys.executable)
    pid = os.getpid()
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    installed_json = os.path.join(home, ".mediahub", "installed_versions.json")
    script_path = os.path.join(tempfile.gettempdir(), f"mh_update_{APP_ID}_{pid}.ps1")
    ps_script = f"""$ErrorActionPreference = 'SilentlyContinue'
$pidToWait = {pid}
for ($i = 0; $i -lt 60; $i++) {{
    if (-not (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 300
}}
$zipPath = '{zip_path.replace("'", "''")}'
$appDir = '{app_dir.replace("'", "''")}'
$exePath = '{exe_path.replace("'", "''")}'
$verFile = Join-Path $appDir 'version.json'
$hubFile = '{installed_json.replace("'", "''")}'
Expand-Archive -Path $zipPath -DestinationPath $appDir -Force
@{{ version = '{target_version}' }} | ConvertTo-Json | Set-Content -Path $verFile -Encoding utf8
if (Test-Path $hubFile) {{
    try {{
        $obj = Get-Content $hubFile -Raw | ConvertFrom-Json
        $obj | Add-Member -NotePropertyName '{APP_ID}' -NotePropertyValue '{target_version}' -Force
        $obj | ConvertTo-Json | Set-Content -Path $hubFile -Encoding utf8
    }} catch {{}}
}}
Remove-Item -Path $zipPath -Force -ErrorAction SilentlyContinue
if (Test-Path $exePath) {{
    Start-Process -FilePath $exePath -WorkingDirectory $appDir
}}
Remove-Item -Path $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
"""
    with open(script_path, "w", encoding="utf-8") as fh:
        fh.write(ps_script)
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", script_path],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        close_fds=True,
    )


def check_and_prompt_update() -> None:
    """Verifica actualizaciones al inicio de la terminal y ofrece instalar antes de jugar."""
    if os.environ.get("MEDIAHUB_LAUNCHED_BY_HUB") == "1" or os.environ.get("MEDIAHUB_DISABLE_UPDATER") == "1":
        return

    try:
        info = fetch_latest_release(timeout=2.5)
    except Exception:
        return
    if not info:
        return

    try:
        from rich.console import Console
        from rich.panel import Panel

        console = Console()
        notes_preview = (info.get("notes") or "Nueva versión disponible en GitHub Releases.")[:500]
        body = (
            f"[bold cyan]¡Nueva versión de {APP_NAME} disponible![/bold cyan]\n"
            f"Versión instalada: [yellow]v{info['current_version']}[/yellow]  →  "
            f"Nueva versión: [bold green]v{info['version']}[/bold green]\n\n"
            f"{notes_preview}"
        )
        console.print(Panel(body, title="Actualización Disponible", border_style="cyan"))
    except Exception:
        print(f"\n=== Actualización disponible para {APP_NAME}: v{info['current_version']} -> v{info['version']} ===")

    try:
        choice = input("¿Descargar e instalar ahora? [S] Sí / [G] Ver en GitHub / [Enter] Jugar ahora: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return

    if choice == "g":
        webbrowser.open(info["release_url"])
        return
    if choice not in ("s", "si", "sí", "y", "yes"):
        return

    save_path = os.path.join(tempfile.gettempdir(), info.get("asset_name") or FALLBACK_SETUP_ASSET)
    print(f"Descargando {info['asset_name']}...")
    try:
        req = urllib.request.Request(info["download_url"], headers={"User-Agent": f"MediaHub-{APP_ID}-Updater"})
        with urllib.request.urlopen(req, timeout=30, context=_build_ssl_context()) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(save_path, "wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if total > 0:
                        pct = min(100, int((done / total) * 100))
                        print(f"\rProgreso: {pct:3d}%", end="", flush=True)
        print("\nDescarga completa. Iniciando actualización...")
        if save_path.lower().endswith(".zip") and info.get("is_portable") and sys.platform == "win32":
            _launch_portable_zip_updater(save_path, info["version"])
            sys.exit(0)
        elif save_path.lower().endswith(".exe") and sys.platform == "win32":
            os.startfile(save_path)
            sys.exit(0)
        else:
            webbrowser.open(info["release_url"])
    except Exception as exc:
        print(f"\nNo se pudo completar la descarga automática ({exc}).")
        print(f"Descarga manual: {info['release_url']}")
