#!/usr/bin/env python3
"""Observador 100% pasivo para analizar el flujo real de la app BDV en Android.

Solo realiza lecturas locales de jerarquía UI vía uiautomator2 (cero toques,
cero modificación de la app, cero tráfico de red adicional). Ignora cualquier
aplicación distinta a com.bancodevenezuela.bdvdigital.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import uiautomator2 as u2

TARGET_PACKAGE = "com.bancodevenezuela.bdvdigital"
BIOMETRIC_OVERLAY_PACKAGES = {
    "com.android.systemui",
    "com.miui.biometric",
    "com.android.settings",
}
TRACKED_BUTTON_KEYWORDS = ("compra", "continuar", "limpiar", "aceptar", "confirmar")


@dataclass
class NodeSummary:
    """Resumen estructurado de un nodo visible en la app objetivo."""

    label: str
    cls: str
    clickable: bool
    enabled: bool
    selected: bool
    bounds: str

    def short_key(self) -> Tuple[str, str, bool, bool, bool]:
        return (self.label, self.cls, self.clickable, self.enabled, self.selected)


@dataclass
class CooldownTracker:
    """Rastrea periodos en los que un botón clave pasa a deshabilitado/ausente."""

    unavailable_since: Dict[Tuple[str, str], float] = field(default_factory=dict)
    was_seen: Set[Tuple[str, str]] = field(default_factory=set)
    durations: Dict[str, List[float]] = field(default_factory=dict)

    def reset_pending(self) -> None:
        """Limpia esperas pendientes al cambiar de pantalla para evitar falsos positivos."""
        self.unavailable_since.clear()
        self.was_seen.clear()

    def update(
        self, screen_tag: str, active_buttons: Dict[str, bool], now: float
    ) -> List[str]:
        """Actualiza estado de botones rastreados en una pantalla y devuelve eventos."""
        events: List[str] = []
        for btn_name in TRACKED_BUTTON_KEYWORDS:
            key = (screen_tag, btn_name)
            if btn_name in active_buttons:
                is_enabled = active_buttons[btn_name]
                self.was_seen.add(key)
                if not is_enabled and key not in self.unavailable_since:
                    self.unavailable_since[key] = now
                    events.append(f"Botón '{btn_name}' deshabilitado (inicio espera)")
                elif is_enabled and key in self.unavailable_since:
                    elapsed = now - self.unavailable_since.pop(key)
                    if 0.2 <= elapsed <= 180.0:
                        self.durations.setdefault(btn_name, []).append(elapsed)
                        events.append(
                            f"COOLDOWN '{btn_name}' habilitado tras {elapsed:.2f} s"
                        )
            elif key in self.was_seen and key not in self.unavailable_since:
                self.unavailable_since[key] = now
        return events


def sanitize_filename(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", text.strip()).strip("_")
    return cleaned[:40] or "vista"


def parse_bdv_hierarchy(xml_text: str) -> Tuple[str, str, List[NodeSummary], str]:
    """Extrae nodos del paquete BDV, redacta campos password y calcula hash estructural."""
    root = ET.fromstring(xml_text)
    nodes: List[NodeSummary] = []
    canonical_lines: List[str] = []

    for elem in root.iter("node"):
        if elem.attrib.get("package") != TARGET_PACKAGE:
            continue

        if elem.attrib.get("password") == "true" and elem.attrib.get("text"):
            elem.attrib["text"] = "***"

        desc = (elem.attrib.get("content-desc") or "").strip()
        txt = (elem.attrib.get("text") or "").strip()
        label = desc or txt
        cls = (elem.attrib.get("class") or "").split(".")[-1]
        clickable = elem.attrib.get("clickable") == "true"
        enabled = elem.attrib.get("enabled") == "true"
        selected = elem.attrib.get("selected") == "true"
        bounds = elem.attrib.get("bounds") or ""

        if label:
            nodes.append(
                NodeSummary(
                    label=label,
                    cls=cls,
                    clickable=clickable,
                    enabled=enabled,
                    selected=selected,
                    bounds=bounds,
                )
            )
            canonical_lines.append(
                f"{cls}|{label}|c={int(clickable)}|e={int(enabled)}|s={int(selected)}|{bounds}"
            )
        elif clickable:
            canonical_lines.append(f"{cls}|<sin_texto>|c=1|e={int(enabled)}|{bounds}")

    sanitized_xml = ET.tostring(root, encoding="unicode")
    ui_hash = hashlib.sha1("\n".join(canonical_lines).encode("utf-8")).hexdigest()[:16]
    screen_tag = infer_screen_tag(nodes)
    return ui_hash, screen_tag, nodes, sanitized_xml


def infer_screen_tag(nodes: List[NodeSummary]) -> str:
    """Clasifica de forma legible la pantalla actual a partir de sus nodos."""
    labels_lower = [n.label.lower() for n in nodes]
    joined = " || ".join(labels_lower)

    if any("compra de divisas" in lbl for lbl in labels_lower):
        if "destino de los fondos" in joined:
            return "CompraDivisas_Paso2"
        return "CompraDivisas_Paso1"
    if "compra" in labels_lower and "venta" in labels_lower and "divisas" in labels_lower:
        return "Menu_Divisas"
    if any(n.label == "Inicio" for n in nodes) and "saldo cuenta" in joined:
        return "Inicio"
    for n in nodes:
        if n.cls == "View" and 3 <= len(n.label) <= 35 and "\n" not in n.label:
            return sanitize_filename(n.label)
    return "Vista_BDV"


def extract_tracked_buttons(nodes: List[NodeSummary]) -> Dict[str, bool]:
    """Devuelve el estado enabled de botones clave visibles en pantalla."""
    found: Dict[str, bool] = {}
    for n in nodes:
        low = n.label.lower().strip()
        for kw in TRACKED_BUTTON_KEYWORDS:
            if low == kw or (n.cls == "Button" and kw in low and len(low) <= 24):
                found[kw] = found.get(kw, False) or n.enabled
    return found


class PassiveObserver:
    """Bucle principal de observación pasiva sobre BDV."""

    def __init__(
        self,
        serial: Optional[str],
        output_root: Path,
        interval: float,
        save_screenshots: bool,
    ) -> None:
        self.serial = serial
        self.interval = interval
        self.save_screenshots = save_screenshots

        session_name = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.session_dir = output_root / session_name
        self.snapshots_dir = self.session_dir / "snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.session_dir / "eventos.jsonl"
        self.summary_path = self.session_dir / "resumen.txt"

        self.device = u2.connect(serial) if serial else u2.connect()
        self.snapshot_count = 0
        self.last_ui_hash: Optional[str] = None
        self.last_labels: Set[str] = set()
        self.last_screen_tag: Optional[str] = None
        self.last_pkg: Optional[str] = None
        self.last_bdv_seen_at: float = 0.0
        self.biometric_wait_start: Optional[float] = None

        self.screens_seen: Dict[str, List[NodeSummary]] = {}
        self.label_appearances: Counter[str] = Counter()
        self.cooldown_tracker = CooldownTracker()
        self.running = True

    def log_event(self, kind: str, message: str, extra: Optional[dict] = None) -> None:
        ts = datetime.now().isoformat(timespec="milliseconds")
        record = {"timestamp": ts, "tipo": kind, "mensaje": message}
        if extra:
            record.update(extra)
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"[{ts}] [{kind}] {message}", flush=True)

    def handle_non_target(self, pkg: str, activity: str, now: float) -> None:
        bdv_recent = (now - self.last_bdv_seen_at) <= 20.0
        if bdv_recent and pkg in BIOMETRIC_OVERLAY_PACKAGES:
            if self.biometric_wait_start is None:
                self.biometric_wait_start = now
                self.log_event(
                    "VENTANA_SISTEMA",
                    f"Posible diálogo biométrico/sistema sobre BDV ({pkg}/{activity})",
                )
        elif self.last_pkg != pkg:
            self.log_event(
                "PAUSA_APP",
                f"Fuera de BDV (en primer plano: {pkg or 'desconocida'}). Sin capturar.",
            )
        self.last_pkg = pkg

    def process_bdv_frame(self, now: float) -> None:
        self.last_bdv_seen_at = now
        if self.biometric_wait_start is not None:
            bio_elapsed = now - self.biometric_wait_start
            self.biometric_wait_start = None
            self.log_event(
                "FIN_VENTANA_SISTEMA",
                f"Regresó el foco a BDV tras {bio_elapsed:.2f} s",
            )

        xml_raw = self.device.dump_hierarchy(compressed=True)
        ui_hash, screen_tag, nodes, sanitized_xml = parse_bdv_hierarchy(xml_raw)
        if not nodes:
            return

        current_labels = {n.label for n in nodes}
        if screen_tag != self.last_screen_tag:
            self.cooldown_tracker.reset_pending()
        tracked_buttons = extract_tracked_buttons(nodes)
        for ev in self.cooldown_tracker.update(screen_tag, tracked_buttons, now):
            self.log_event("COOLDOWN", ev, {"pantalla": screen_tag})

        if ui_hash != self.last_ui_hash:
            self.snapshot_count += 1
            snap_base = f"{self.snapshot_count:04d}_{screen_tag}"
            snap_xml_path = self.snapshots_dir / f"{snap_base}.xml"
            snap_xml_path.write_text(sanitized_xml, encoding="utf-8")

            if self.save_screenshots:
                try:
                    self.device.screenshot(str(self.snapshots_dir / f"{snap_base}.png"))
                except Exception as exc:
                    self.log_event("AVISO", f"No se pudo guardar captura PNG: {exc}")

            new_labels = sorted(current_labels - self.last_labels)
            for lbl in new_labels:
                self.label_appearances[lbl] += 1

            if screen_tag != self.last_screen_tag:
                self.log_event(
                    "CAMBIO_PANTALLA",
                    f"{self.last_screen_tag or 'INICIO_SESION'} -> {screen_tag} ({snap_xml_path.name})",
                    {"botones": tracked_buttons},
                )
            elif new_labels:
                preview = " | ".join(lbl.replace("\n", " ")[:70] for lbl in new_labels[:4])
                self.log_event(
                    "CAMBIO_UI",
                    f"En {screen_tag}, nuevo texto/estado: {preview}",
                    {"snapshot": snap_xml_path.name, "botones": tracked_buttons},
                )
            else:
                self.log_event(
                    "CAMBIO_UI",
                    f"Actualización estructural en {screen_tag}",
                    {"snapshot": snap_xml_path.name, "botones": tracked_buttons},
                )

            if screen_tag not in self.screens_seen:
                self.screens_seen[screen_tag] = nodes

            self.last_ui_hash = ui_hash
            self.last_labels = current_labels
            self.last_screen_tag = screen_tag

        self.last_pkg = TARGET_PACKAGE

    def write_summary(self) -> None:
        lines: List[str] = [
            f"Sesión de observación pasiva BDV: {self.session_dir.name}",
            f"Snapshots XML únicos guardados: {self.snapshot_count}",
            "",
            "=== Pantallas únicas detectadas ===",
        ]
        for tag, nodes in self.screens_seen.items():
            lines.append(f"\n[{tag}]")
            for n in nodes:
                if n.clickable or n.cls in ("Button", "EditText") or len(n.label) <= 60:
                    clean_lbl = n.label.replace("\n", " / ")
                    lines.append(
                        f"  - {n.cls} | '{clean_lbl}' | click={n.clickable} enabled={n.enabled} bounds={n.bounds}"
                    )

        lines.append("\n=== Cooldowns medidos en botones ===")
        if not self.cooldown_tracker.durations:
            lines.append("  (No se detectaron ciclos completo deshabilitado -> habilitado)")
        for btn, durs in self.cooldown_tracker.durations.items():
            avg = sum(durs) / len(durs)
            lines.append(
                f"  - {btn}: {len(durs)} eventos | min={min(durs):.2f}s | prom={avg:.2f}s | max={max(durs):.2f}s"
            )

        lines.append("\n=== Textos/Avisos nuevos más frecuentes ===")
        for lbl, count in self.label_appearances.most_common(40):
            lines.append(f"  - ({count}x) {lbl.replace(chr(10), ' / ')}")

        self.summary_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run(self, duration: Optional[float]) -> None:
        self.log_event(
            "INICIO",
            f"Observador pasivo iniciado (solo {TARGET_PACKAGE}). Logs en: {self.session_dir}",
        )
        start = time.monotonic()
        try:
            while self.running:
                if duration is not None and (time.monotonic() - start) >= duration:
                    break
                now = time.monotonic()
                try:
                    cur = self.device.app_current()
                    pkg = cur.get("package", "")
                    act = cur.get("activity", "")
                    if pkg == TARGET_PACKAGE:
                        self.process_bdv_frame(now)
                    else:
                        self.handle_non_target(pkg, act, now)
                except Exception as exc:
                    self.log_event("RECONECTANDO", f"Error temporal ADB/UI: {exc}")
                    time.sleep(1.0)
                    try:
                        self.device = u2.connect(self.serial) if self.serial else u2.connect()
                    except Exception:
                        pass
                time.sleep(self.interval)
        finally:
            self.write_summary()
            self.log_event("FIN", f"Resumen guardado en: {self.summary_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Observador pasivo de UI para com.bancodevenezuela.bdvdigital"
    )
    parser.add_argument("--serial", default=None, help="Serial ADB del dispositivo")
    parser.add_argument(
        "--intervalo",
        type=float,
        default=0.25,
        help="Pausa entre lecturas en segundos (default: 0.25)",
    )
    parser.add_argument(
        "--duracion",
        type=float,
        default=None,
        help="Duración máxima en segundos (opcional; por defecto corre hasta Ctrl+C)",
    )
    parser.add_argument(
        "--capturas",
        action="store_true",
        help="Guardar también PNG en cada cambio de estado (puede ser bloqueado por FLAG_SECURE)",
    )
    parser.add_argument(
        "--salida",
        default="logs_observacion",
        help="Carpeta raíz de logs (default: logs_observacion)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    observer = PassiveObserver(
        serial=args.serial,
        output_root=Path(args.salida),
        interval=args.intervalo,
        save_screenshots=args.capturas,
    )

    def _stop(_signum: int, _frame: object) -> None:
        observer.running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    observer.run(duration=args.duracion)
    return 0


if __name__ == "__main__":
    sys.exit(main())
