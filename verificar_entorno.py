#!/usr/bin/env python3
"""Verificación previa (100% pasiva) del entorno Windows + ADB + uiautomator2 + BDV."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from typing import Optional

TARGET_PACKAGE = "com.bancodevenezuela.bdvdigital"


def check_dependencies() -> bool:
    """Verifica que las librerías requeridas estén instaladas en el Python actual."""
    print(f"[1/4] Python: {sys.version.split()[0]} ({sys.executable})")
    missing = []
    for mod in ("uiautomator2", "adbutils", "PIL", "cv2"):
        try:
            __import__(mod)
        except Exception as exc:
            missing.append(f"{mod} ({exc})")
    if missing:
        print(f"  [ERROR] Faltan dependencias: {', '.join(missing)}")
        print("  Ejecuta: .\\.venv\\Scripts\\pip install -r requirements.txt")
        return False
    print("  [OK] Dependencias Python listas (uiautomator2, adbutils, pillow, opencv).")
    return True


def check_adb_cli() -> None:
    """Muestra qué binario adb está en PATH (avisa si es una versión antigua)."""
    adb_bin = shutil.which("adb")
    if not adb_bin:
        print("  [AVISO] 'adb' no está en el PATH de esta terminal (adbutils usará su binario propio).")
        return
    try:
        out = subprocess.check_output([adb_bin, "version"], text=True, timeout=5)
        first_line = out.splitlines()[0] if out else "desconocida"
        print(f"  [INFO] adb en PATH: {adb_bin} -> {first_line}")
        if "1.0.31" in out:
            print(
                "  [AVISO] Esa versión de adb en PATH (1.0.31) es muy antigua; "
                "abre una nueva terminal para usar Platform-Tools 37.x."
            )
    except Exception as exc:
        print(f"  [AVISO] No se pudo consultar versión de adb en PATH: {exc}")


def check_device(serial: Optional[str]) -> Optional[str]:
    """Comprueba que haya un dispositivo Android conectado y autorizado."""
    import adbutils

    print("\n[2/4] Conexión ADB con dispositivo Android")
    check_adb_cli()

    try:
        infos = adbutils.adb.list(extended=True)
    except Exception as exc:
        print(f"  [ERROR] No se pudo consultar el servidor ADB: {exc}")
        return None

    if not infos:
        print("  [PENDIENTE] No hay teléfonos conectados por USB.")
        print("  Pasos en tu Xiaomi/Android:")
        print("    1. Conecta el cable USB en modo transferencia/depuración.")
        print("    2. Activa 'Depuración USB' en Opciones de desarrollador.")
        print("    3. Desbloquea la pantalla y acepta el aviso '¿Permitir depuración USB?'.")
        return None

    for info in infos:
        print(f"  - Detectado: serial={info.serial} estado={info.state} tags={info.tags}")

    ready = [i for i in infos if i.state == "device"]
    if serial:
        match = [i for i in infos if i.serial == serial]
        if not match:
            print(f"  [ERROR] No se encontró el serial solicitado: {serial}")
            return None
        if match[0].state != "device":
            print(f"  [ERROR] El dispositivo {serial} está en estado '{match[0].state}'.")
            return None
        return serial

    if not ready:
        print("  [PENDIENTE] El teléfono figura pero no está autorizado ('device').")
        print("  Desbloquea el teléfono y acepta la clave RSA en pantalla.")
        return None

    return ready[0].serial


def check_uiautomator_and_bdv(serial: str) -> bool:
    """Verifica lectura pasiva vía uiautomator2, app BDV y permisos Xiaomi."""
    import adbutils
    import uiautomator2 as u2

    print(f"\n[3/4] Prueba pasiva de uiautomator2 sobre '{serial}'")
    adb_dev = adbutils.adb.device(serial=serial)
    model = adb_dev.shell("getprop ro.product.model").strip()
    brand = adb_dev.shell("getprop ro.product.manufacturer").strip()
    android_ver = adb_dev.shell("getprop ro.build.version.release").strip()
    adb_input = adb_dev.shell("getprop persist.security.adbinput").strip()
    bdv_path = adb_dev.shell(f"pm path {TARGET_PACKAGE}").strip()

    print(f"  - Dispositivo: {brand} {model} (Android {android_ver})")
    if bdv_path:
        print(f"  [OK] App BDV instalada: {bdv_path.splitlines()[0]}")
    else:
        print(f"  [AVISO] No se encontró el paquete {TARGET_PACKAGE}.")

    if "xiaomi" in brand.lower() or "redmi" in brand.lower():
        if adb_input == "1":
            print("  [OK] 'Depuración USB (Ajustes de seguridad)' activa (persist.security.adbinput=1).")
        else:
            print(
                f"  [AVISO] persist.security.adbinput='{adb_input or 'vacío'}'. "
                "Para observar pasivamente no hace falta, pero para la futura fase de "
                "llenado automático deberás activar 'Depuración USB (Ajustes de seguridad)' "
                "en Opciones de desarrollador de MIUI/HyperOS."
            )

    try:
        d = u2.connect(serial)
        info = d.info
        cur = d.app_current()
        print(
            f"  [OK] uiautomator2 conectado ({info.get('displayWidth')}x{info.get('displayHeight')}) | "
            f"En primer plano: {cur.get('package')}/{cur.get('activity')}"
        )

        xml_raw = d.dump_hierarchy(compressed=True)
        root = ET.fromstring(xml_raw)
        all_nodes = list(root.iter("node"))
        bdv_nodes = [n for n in all_nodes if n.attrib.get("package") == TARGET_PACKAGE]
        print(
            f"  [OK] Lectura XML correcta: {len(all_nodes)} nodos totales, "
            f"{len(bdv_nodes)} nodos de BDV."
        )

        img = d.screenshot()
        print(f"  [OK] Captura de pantalla correcta: {img.size[0]}x{img.size[1]} ({img.mode}).")
    except Exception as exc:
        print(f"  [ERROR] Falló lectura con uiautomator2: {exc}")
        return False

    print("\n[4/4] Comando recomendado para capturar mañana en horario cambiario:")
    print("  .\\.venv\\Scripts\\python.exe observador_pasivo.py --capturas")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verifica que Python, ADB y uiautomator2 estén listos para BDV."
    )
    parser.add_argument("--serial", default=None, help="Serial ADB específico")
    args = parser.parse_args()

    if not check_dependencies():
        return 1
    serial = check_device(args.serial)
    if not serial:
        return 2
    if not check_uiautomator_and_bdv(serial):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
