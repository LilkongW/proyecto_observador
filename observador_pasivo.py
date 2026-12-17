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
import re
import signal
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

import uiautomator2 as u2
from PIL import Image, ImageStat

TARGET_PACKAGE = "com.bancodevenezuela.bdvdigital"
BIOMETRIC_OVERLAY_PACKAGES = {
    "com.android.systemui",
    "com.miui.biometric",
    "com.miui.securitycenter",
    "com.xiaomi.biometric",
    "com.android.biometric",
    "com.android.settings",
}
TRACKED_BUTTON_KEYWORDS = ("compra", "continuar", "limpiar", "aceptar", "confirmar")
ALERT_KEYWORDS = (
    "error",
    "fallida",
    "fallido",
    "tarde",
    "intenta",
    "selecciona",
    "máximo",
    "maximo",
    "disponible",
    "operación",
    "operacion",
    "saldo",
    "límite",
    "limite",
    "sesión",
    "sesion",
    "exitosa",
    "exitoso",
    "aprobada",
    "rechazada",
    "comprobante",
    "tasa de cambio",
)
BOUNDS_RE = re.compile(r"^\[(\d+),(\d+)\]\[(\d+),(\d+)\]$")


@dataclass
class NodeSummary:
    """Resumen estructurado de un nodo visible en la app objetivo."""

    label: str
    cls: str
    clickable: bool
    enabled: bool
    selected: bool
    bounds: str
    text: str = ""
    focused: bool = False

    def short_key(self) -> Tuple[str, str, bool, bool, bool]:
        return (self.label, self.cls, self.clickable, self.enabled, self.selected)


@dataclass
class TrackedButtonState:
    """Estado detallado de un botón rastreado en la jerarquía XML."""

    cls: str
    enabled: bool
    clickable: bool
    bounds: str

    @property
    def is_active(self) -> bool:
        return self.enabled and self.clickable

    def to_dict(self) -> Dict[str, object]:
        return {
            "cls": self.cls,
            "enabled": self.enabled,
            "clickable": self.clickable,
            "activo": self.is_active,
            "bounds": self.bounds,
        }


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
        self, screen_tag: str, active_buttons: Dict[str, TrackedButtonState], now: float
    ) -> List[str]:
        """Actualiza estado de botones rastreados en una pantalla y devuelve eventos."""
        events: List[str] = []
        for btn_name in TRACKED_BUTTON_KEYWORDS:
            key = (screen_tag, btn_name)
            if btn_name in active_buttons:
                is_active = active_buttons[btn_name].is_active
                self.was_seen.add(key)
                if not is_active and key not in self.unavailable_since:
                    self.unavailable_since[key] = now
                    events.append(
                        f"Botón '{btn_name}' deshabilitado/no clickable (inicio espera)"
                    )
                elif is_active and key in self.unavailable_since:
                    elapsed = now - self.unavailable_since.pop(key)
                    if 0.2 <= elapsed <= 180.0:
                        self.durations.setdefault(btn_name, []).append(elapsed)
                        events.append(
                            f"COOLDOWN '{btn_name}' habilitado tras {elapsed:.2f} s"
                        )
            elif key in self.was_seen and key not in self.unavailable_since:
                self.unavailable_since[key] = now
        return events


def parse_bounds(bounds: str) -> Optional[Tuple[int, int, int, int]]:
    """Convierte '[x1,y1][x2,y2]' en una tupla (x1, y1, x2, y2)."""
    match = BOUNDS_RE.match(bounds.strip())
    if not match:
        return None
    x1, y1, x2, y2 = (int(match.group(i)) for i in range(1, 5))
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def sample_button_rgb(
    image: Image.Image, bounds: str
) -> Optional[Tuple[int, int, int]]:
    """Calcula el color RGB promedio del área interior de un botón."""
    rect = parse_bounds(bounds)
    if rect is None:
        return None
    x1, y1, x2, y2 = rect
    width, height = image.size
    box_w = x2 - x1
    box_h = y2 - y1
    pad_x = max(1, int(box_w * 0.10)) if box_w >= 20 else 0
    pad_y = max(1, int(box_h * 0.15)) if box_h >= 20 else 0
    cx1 = max(0, min(width - 1, x1 + pad_x))
    cy1 = max(0, min(height - 1, y1 + pad_y))
    cx2 = max(cx1 + 1, min(width, x2 - pad_x))
    cy2 = max(cy1 + 1, min(height, y2 - pad_y))
    if cx2 <= cx1 or cy2 <= cy1:
        return None
    crop = image.crop((cx1, cy1, cx2, cy2)).convert("RGB")
    means = ImageStat.Stat(crop).mean
    if len(means) < 3:
        return None
    return (int(means[0]), int(means[1]), int(means[2]))


@dataclass
class VisualButtonTracker:
    """Detecta cambios de color en botones aunque su XML siga con enabled=true."""

    baselines: Dict[Tuple[str, str], Tuple[str, Tuple[int, int, int], float]] = field(
        default_factory=dict
    )
    durations: Dict[str, List[float]] = field(default_factory=dict)

    def reset_pending(self) -> None:
        self.baselines.clear()

    def update(
        self,
        screen_tag: str,
        tracked_buttons: Dict[str, TrackedButtonState],
        image: Image.Image,
        now: float,
    ) -> List[Tuple[str, Dict[str, object]]]:
        """Compara RGB actual de cada botón con su línea base y reporta cambios."""
        changes: List[Tuple[str, Dict[str, object]]] = []
        for btn_name, state in tracked_buttons.items():
            rgb = sample_button_rgb(image, state.bounds)
            if rgb is None:
                continue
            key = (screen_tag, btn_name)
            prev = self.baselines.get(key)
            if prev is None or prev[0] != state.bounds:
                self.baselines[key] = (state.bounds, rgb, now)
                continue
            _, prev_rgb, since = prev
            max_diff = max(abs(rgb[i] - prev_rgb[i]) for i in range(3))
            if max_diff >= 20:
                elapsed = now - since
                self.baselines[key] = (state.bounds, rgb, now)
                if 0.2 <= elapsed <= 180.0:
                    self.durations.setdefault(btn_name, []).append(elapsed)
                msg = (
                    f"Botón '{btn_name}' cambió color RGB {prev_rgb} -> {rgb} "
                    f"en {screen_tag} tras {elapsed:.2f} s"
                )
                extra: Dict[str, object] = {
                    "boton": btn_name,
                    "rgb_anterior": list(prev_rgb),
                    "rgb_actual": list(rgb),
                    "bounds": state.bounds,
                    "segundos_desde_estado_anterior": round(elapsed, 2),
                }
                changes.append((msg, extra))
        return changes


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
        focused = elem.attrib.get("focused") == "true"
        bounds = elem.attrib.get("bounds") or ""

        if label or cls == "EditText":
            nodes.append(
                NodeSummary(
                    label=label,
                    cls=cls,
                    clickable=clickable,
                    enabled=enabled,
                    selected=selected,
                    bounds=bounds,
                    text=txt,
                    focused=focused,
                )
            )
            canonical_lines.append(
                f"{cls}|{label}|t={txt}|c={int(clickable)}|e={int(enabled)}|s={int(selected)}|{bounds}"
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

    if "realizando operación" in joined or "realizando operacion" in joined:
        return "Cargando_Operacion"
    if any(n.label == "Dismiss" for n in nodes):
        if "compra de divisas" in joined:
            return "CompraDivisas_Desplegable"
        return "Desplegable_BDV"
    if any("compra de divisas" in lbl for lbl in labels_lower):
        if "destino de los fondos" in joined or "actividad economica" in joined:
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


def extract_tracked_buttons(nodes: List[NodeSummary]) -> Dict[str, TrackedButtonState]:
    """Devuelve el estado detallado de botones clave visibles en pantalla."""
    found: Dict[str, TrackedButtonState] = {}
    for n in nodes:
        low = n.label.lower().strip()
        for kw in TRACKED_BUTTON_KEYWORDS:
            if low == kw or (n.cls == "Button" and kw in low and len(low) <= 24):
                candidate = TrackedButtonState(
                    cls=n.cls,
                    enabled=n.enabled,
                    clickable=n.clickable,
                    bounds=n.bounds,
                )
                prev = found.get(kw)
                if prev is None or (candidate.is_active and not prev.is_active):
                    found[kw] = candidate
    return found


def extract_alerts(nodes: List[NodeSummary]) -> List[str]:
    """Extrae avisos, tasas, mensajes de validación o errores visibles."""
    alerts: List[str] = []
    seen: Set[str] = set()
    for n in nodes:
        low = n.label.lower()
        if any(kw in low for kw in ALERT_KEYWORDS) and n.label not in seen:
            seen.add(n.label)
            alerts.append(n.label)
    return alerts


class PassiveObserver:
    """Bucle principal de observación pasiva sobre BDV."""

    def __init__(
        self,
        serial: Optional[str],
        output_root: Path,
        interval: float,
        save_screenshots: bool,
        on_bdv_frame: Optional[Callable[["PassiveObserver", str, List[NodeSummary], float], None]] = None,
    ) -> None:
        self.serial = serial
        self.interval = interval
        self.save_screenshots = save_screenshots
        self.on_bdv_frame = on_bdv_frame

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
        self.alerts_seen: List[str] = []
        self.alerts_seen_set: Set[str] = set()
        self.cooldown_tracker = CooldownTracker()
        self.visual_tracker = VisualButtonTracker()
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
                    {"package": pkg, "activity": activity},
                )
        elif self.last_pkg != pkg:
            self.log_event(
                "PAUSA_APP",
                f"Fuera de BDV (en primer plano: {pkg or 'desconocida'}/{activity or '?'}). Sin capturar.",
                {"package": pkg, "activity": activity},
            )
        self.last_pkg = pkg

    def _capture_image(self) -> Optional[Image.Image]:
        if not self.save_screenshots:
            return None
        try:
            img = self.device.screenshot()
            return img if isinstance(img, Image.Image) else None
        except Exception as exc:
            self.log_event("AVISO", f"No se pudo obtener captura PNG: {exc}")
            return None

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
            self.visual_tracker.reset_pending()
        tracked_buttons = extract_tracked_buttons(nodes)
        buttons_summary = {k: v.is_active for k, v in tracked_buttons.items()}
        buttons_detail = {k: v.to_dict() for k, v in tracked_buttons.items()}

        for ev in self.cooldown_tracker.update(screen_tag, tracked_buttons, now):
            self.log_event("COOLDOWN", ev, {"pantalla": screen_tag})

        current_image: Optional[Image.Image] = None
        if self.save_screenshots and (ui_hash != self.last_ui_hash or tracked_buttons):
            current_image = self._capture_image()

        if ui_hash != self.last_ui_hash:
            self.snapshot_count += 1
            snap_base = f"{self.snapshot_count:04d}_{screen_tag}"
            snap_xml_path = self.snapshots_dir / f"{snap_base}.xml"
            snap_xml_path.write_text(sanitized_xml, encoding="utf-8")

            if current_image is not None:
                try:
                    current_image.save(self.snapshots_dir / f"{snap_base}.png")
                except Exception as exc:
                    self.log_event("AVISO", f"No se pudo guardar captura PNG: {exc}")

            new_labels = sorted(current_labels - self.last_labels)
            for lbl in new_labels:
                self.label_appearances[lbl] += 1

            for alert in extract_alerts(nodes):
                if alert in new_labels or alert not in self.alerts_seen_set:
                    if alert not in self.alerts_seen_set:
                        self.alerts_seen_set.add(alert)
                        self.alerts_seen.append(alert)
                    self.log_event(
                        "AVISO_UI",
                        alert.replace("\n", " / "),
                        {"pantalla": screen_tag, "snapshot": snap_xml_path.name},
                    )

            if screen_tag != self.last_screen_tag:
                self.log_event(
                    "CAMBIO_PANTALLA",
                    f"{self.last_screen_tag or 'INICIO_SESION'} -> {screen_tag} ({snap_xml_path.name})",
                    {"botones": buttons_summary, "botones_detalle": buttons_detail},
                )
            elif new_labels:
                preview = " | ".join(lbl.replace("\n", " ")[:70] for lbl in new_labels[:4])
                self.log_event(
                    "CAMBIO_UI",
                    f"En {screen_tag}, nuevo texto/estado: {preview}",
                    {
                        "snapshot": snap_xml_path.name,
                        "botones": buttons_summary,
                        "botones_detalle": buttons_detail,
                    },
                )
            else:
                self.log_event(
                    "CAMBIO_UI",
                    f"Actualización estructural en {screen_tag}",
                    {
                        "snapshot": snap_xml_path.name,
                        "botones": buttons_summary,
                        "botones_detalle": buttons_detail,
                    },
                )

            if screen_tag not in self.screens_seen:
                self.screens_seen[screen_tag] = nodes

            self.last_ui_hash = ui_hash
            self.last_labels = current_labels
            self.last_screen_tag = screen_tag
            self.write_summary()

        if current_image is not None and tracked_buttons:
            visual_changes = self.visual_tracker.update(
                screen_tag, tracked_buttons, current_image, now
            )
            if visual_changes:
                vis_snapshot_name: Optional[str] = None
                if ui_hash == self.last_ui_hash:
                    self.snapshot_count += 1
                    vis_base = f"{self.snapshot_count:04d}_{screen_tag}_visual"
                    (self.snapshots_dir / f"{vis_base}.xml").write_text(
                        sanitized_xml, encoding="utf-8"
                    )
                    try:
                        current_image.save(self.snapshots_dir / f"{vis_base}.png")
                        vis_snapshot_name = f"{vis_base}.png"
                    except Exception as exc:
                        self.log_event("AVISO", f"No se pudo guardar PNG visual: {exc}")
                for msg, extra in visual_changes:
                    if vis_snapshot_name:
                        extra["snapshot"] = vis_snapshot_name
                    self.log_event("CAMBIO_VISUAL_BOTON", msg, extra)
                self.write_summary()

        if self.on_bdv_frame is not None:
            self.on_bdv_frame(self, screen_tag, nodes, now)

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

        lines.append("\n=== Cooldowns medidos en botones (XML) ===")
        if not self.cooldown_tracker.durations:
            lines.append("  (No se detectaron ciclos completos deshabilitado -> habilitado)")
        for btn, durs in self.cooldown_tracker.durations.items():
            avg = sum(durs) / len(durs)
            lines.append(
                f"  - {btn}: {len(durs)} eventos | min={min(durs):.2f}s | prom={avg:.2f}s | max={max(durs):.2f}s"
            )

        if self.save_screenshots:
            lines.append("\n=== Cambios visuales medidos en botones (RGB) ===")
            if not self.visual_tracker.durations:
                lines.append("  (No se detectaron transiciones visuales de color)")
            for btn, durs in self.visual_tracker.durations.items():
                avg = sum(durs) / len(durs)
                lines.append(
                    f"  - {btn}: {len(durs)} eventos | min={min(durs):.2f}s | prom={avg:.2f}s | max={max(durs):.2f}s"
                )

        lines.append("\n=== Avisos, tasas y errores detectados ===")
        if not self.alerts_seen:
            lines.append("  (Ninguno registrado)")
        for alert in self.alerts_seen:
            lines.append(f"  - {alert.replace(chr(10), ' / ')}")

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
    try:
        observer = PassiveObserver(
            serial=args.serial,
            output_root=Path(args.salida),
            interval=args.intervalo,
            save_screenshots=args.capturas,
        )
    except Exception as exc:
        print(
            f"[ERROR] No se pudo conectar con el dispositivo Android vía ADB/uiautomator2: {exc}\n"
            "Verifica:\n"
            "  1. Cable USB conectado y teléfono desbloqueado.\n"
            "  2. 'Depuración USB' habilitada (y aceptar el aviso de confianza en pantalla).\n"
            "  3. Ejecuta 'verificar_entorno.py' o 'adb devices' para comprobar el estado.",
            file=sys.stderr,
        )
        return 1

    def _stop(_signum: int, _frame: object) -> None:
        observer.running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    observer.run(duration=args.duracion)
    return 0


if __name__ == "__main__":
    sys.exit(main())
