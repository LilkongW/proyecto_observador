#!/usr/bin/env python3
"""Asistente rápido para llenar Paso 1 de Compra de divisas en BDV.

Reutiliza PassiveObserver para seguir observando y capturando todo el flujo
(incluyendo Paso 2, biometría, confirmación final y errores), mientras automatiza
únicamente el llenado rápido de 'Cuenta destino' y 'Monto' en Paso 1.
"""

from __future__ import annotations

import argparse
import random
import re
import signal
import sys
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import List, Optional, Tuple

from observador_pasivo import NodeSummary, PassiveObserver, parse_bounds

MAX_MONTO_POR_OPERACION = Decimal("500.00")
KEYCODE_DEL = "67"


def monto_to_cents_digits(monto_raw: str) -> str:
    """Convierte un monto como '150' o '150,50' a dígitos de centavos ('15000')."""
    normalized = monto_raw.strip().replace(" ", "")
    if "," in normalized and "." in normalized:
        # Formato latino '1.234,56' -> quitar separador de miles y usar '.' decimal
        if normalized.rfind(",") > normalized.rfind("."):
            normalized = normalized.replace(".", "").replace(",", ".")
        else:
            normalized = normalized.replace(",", "")
    else:
        normalized = normalized.replace(",", ".")

    try:
        amount = Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"Monto inválido: {monto_raw!r}") from exc

    if amount <= 0:
        raise ValueError("El monto debe ser mayor que 0.")
    if amount > MAX_MONTO_POR_OPERACION:
        raise ValueError(
            f"El monto ({amount}) supera el máximo por operación ({MAX_MONTO_POR_OPERACION} $)."
        )

    cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return str(cents)


def digits_only(text: str) -> str:
    """Extrae solo dígitos de un texto formateado (ej. '150,00' -> '15000')."""
    return re.sub(r"\D", "", text or "")


def pick_random_point(bounds: str, rng: random.Random) -> Optional[Tuple[int, int]]:
    """Elige un punto aleatorio dentro del 50% central de un bounding box."""
    rect = parse_bounds(bounds)
    if rect is None:
        return None
    x1, y1, x2, y2 = rect
    w = x2 - x1
    h = y2 - y1
    pad_x = max(1, int(w * 0.25)) if w >= 8 else 0
    pad_y = max(1, int(h * 0.25)) if h >= 8 else 0
    rx1, rx2 = min(x1 + pad_x, x2 - 1), max(x2 - pad_x, x1 + 1)
    ry1, ry2 = min(y1 + pad_y, y2 - 1), max(y2 - pad_y, y1 + 1)
    if rx2 < rx1:
        rx1, rx2 = x1, x2
    if ry2 < ry1:
        ry1, ry2 = y1, y2
    return (rng.randint(rx1, rx2), rng.randint(ry1, ry2))


def find_destination_button(nodes: List[NodeSummary]) -> Optional[NodeSummary]:
    """Localiza el botón desplegable 'Cuenta destino:' en Paso 1."""
    for n in nodes:
        if n.cls == "Button" and n.enabled and n.label.lower().startswith("cuenta destino:"):
            return n
    return None


def is_destination_selected(btn: NodeSummary) -> bool:
    """Indica si 'Cuenta destino:' ya tiene una cuenta seleccionada."""
    _, _, rest = btn.label.partition(":")
    return bool(rest.strip())


def find_dropdown_option(
    nodes: List[NodeSummary], cuenta_hint: Optional[str] = None
) -> Optional[NodeSummary]:
    """Encuentra la opción de cuenta destino dentro del desplegable abierto."""
    candidates: List[NodeSummary] = []
    for n in nodes:
        if n.cls != "Button" or not (n.enabled and n.clickable):
            continue
        lbl = n.label.strip()
        low = lbl.lower()
        if not lbl or low == "dismiss" or low.startswith("cuenta "):
            continue
        if low in ("continuar", "limpiar", "open navigation menu"):
            continue
        if "tab " in low or lbl.isdigit():
            continue
        candidates.append(n)

    if not candidates:
        return None
    if cuenta_hint:
        hint_low = cuenta_hint.lower()
        for c in candidates:
            if hint_low in c.label.lower():
                return c
    return candidates[0]


def find_monto_edittext(nodes: List[NodeSummary]) -> Optional[NodeSummary]:
    """Localiza el campo EditText de Monto en Paso 1."""
    for n in nodes:
        if n.cls == "EditText" and n.enabled and n.clickable:
            return n
    return None


class Paso1Assistant:
    """Máquina de estado ligera para rellenar únicamente Cuenta destino y Monto."""

    def __init__(
        self,
        monto_raw: str = "150",
        cuenta_hint: Optional[str] = None,
        dry_run: bool = False,
        beep: bool = True,
        rng: Optional[random.Random] = None,
    ) -> None:
        self.target_digits = monto_to_cents_digits(monto_raw)
        self.cuenta_hint = cuenta_hint
        self.dry_run = dry_run
        self.beep = beep
        self.rng = rng or random.Random()

        self.completed_in_visit = False
        self.waiting_dropdown_since: Optional[float] = None
        self.next_allowed_action_at: float = 0.0

    def _schedule_cooldown(self, now: float, base: float = 0.22, jitter: float = 0.12) -> None:
        self.next_allowed_action_at = now + base + self.rng.uniform(0.0, jitter)

    def _tap_node(
        self, observer: PassiveObserver, node: NodeSummary, reason: str
    ) -> bool:
        pt = pick_random_point(node.bounds, self.rng)
        if pt is None:
            return False
        x, y = pt
        if self.dry_run:
            observer.log_event(
                "ASISTENTE_DRY",
                f"[DRY-RUN] Pulsaría {reason} en ({x}, {y})",
                {"bounds": node.bounds},
            )
            return True
        observer.device.click(x, y)
        observer.log_event(
            "ASISTENTE",
            f"Pulsado {reason} en ({x}, {y})",
            {"bounds": node.bounds},
        )
        return True

    def _fill_monto(
        self, observer: PassiveObserver, edit: NodeSummary, current_digits: str
    ) -> None:
        pt = pick_random_point(edit.bounds, self.rng)
        if pt is None:
            return
        x, y = pt
        if self.dry_run:
            observer.log_event(
                "ASISTENTE_DRY",
                f"[DRY-RUN] Enfocaría EditText en ({x}, {y}) y escribiría dígitos '{self.target_digits}'",
            )
            return

        if not edit.focused:
            observer.device.click(x, y)
            time.sleep(0.12 + self.rng.uniform(0.02, 0.08))

        if current_digits:
            del_keys = [KEYCODE_DEL] * (len(current_digits) + 2)
            observer.device.shell(["input", "keyevent", *del_keys])
            time.sleep(0.05)

        # Usar 'input text' dispara el TextInputFormatter de Flutter sin instalar AdbKeyboard.
        observer.device.shell(["input", "text", self.target_digits])
        observer.log_event(
            "ASISTENTE",
            f"Ingresados dígitos '{self.target_digits}' en Monto (EditText)",
            {"prev_digits": current_digits},
        )

    def handle_frame(
        self,
        observer: PassiveObserver,
        screen_tag: str,
        nodes: List[NodeSummary],
        now: float,
    ) -> None:
        """Evalúa la pantalla actual y llena Cuenta destino + Monto en Paso 1."""
        in_dropdown = screen_tag == "CompraDivisas_Desplegable" or (
            screen_tag == "Desplegable_BDV"
            and self.waiting_dropdown_since is not None
            and (now - self.waiting_dropdown_since) <= 4.0
        )

        if screen_tag != "CompraDivisas_Paso1" and not in_dropdown:
            if screen_tag != "Cargando_Operacion":
                self.waiting_dropdown_since = None
            self.completed_in_visit = False
            return

        if self.completed_in_visit or now < self.next_allowed_action_at:
            return

        if in_dropdown:
            option = find_dropdown_option(nodes, self.cuenta_hint)
            if option and self._tap_node(
                observer, option, f"opción '{option.label.replace(chr(10), ' ')}'"
            ):
                self.waiting_dropdown_since = None
                self._schedule_cooldown(now, base=0.25, jitter=0.12)
            return

        dest_btn = find_destination_button(nodes)
        if dest_btn is None:
            return

        if not is_destination_selected(dest_btn):
            if self._tap_node(observer, dest_btn, "desplegable 'Cuenta destino'"):
                self.waiting_dropdown_since = now
                self._schedule_cooldown(now, base=0.25, jitter=0.12)
            return

        edit = find_monto_edittext(nodes)
        if edit is None:
            return

        current_digits = digits_only(edit.text)
        if current_digits == self.target_digits:
            self.completed_in_visit = True
            formatted = f"{int(self.target_digits) / 100:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            observer.log_event(
                "ASISTENTE_LISTO",
                f"Paso 1 listo (Cuenta destino + Monto {formatted}). Pulsa Continuar manualmente.",
            )
            if self.beep:
                print("\a", end="", flush=True)
            return

        self._fill_monto(observer, edit, current_digits)
        self._schedule_cooldown(now, base=0.22, jitter=0.10)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Asistente rápido de Paso 1 (Cuenta destino + Monto) + observador BDV"
    )
    parser.add_argument("--serial", default=None, help="Serial ADB del dispositivo")
    parser.add_argument(
        "--monto",
        default="150",
        help="Monto a escribir en USD (default: 150 -> 150,00)",
    )
    parser.add_argument(
        "--cuenta",
        default=None,
        help="Subcadena opcional para elegir cuenta destino si hubiera más de una",
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=0.20,
        help="Pausa entre lecturas en segundos (default: 0.20)",
    )
    parser.add_argument(
        "--duracion",
        type=float,
        default=None,
        help="Duración máxima en segundos (opcional; por defecto corre hasta Ctrl+C)",
    )
    parser.add_argument(
        "--sin-capturas",
        action="store_true",
        help="Desactivar capturas PNG (por defecto están activas para analizar Paso 2)",
    )
    parser.add_argument(
        "--sin-sonido",
        action="store_true",
        help="Desactivar aviso sonoro al completar Paso 1",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simular sin enviar clics ni texto al teléfono",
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
        assistant = Paso1Assistant(
            monto_raw=args.monto,
            cuenta_hint=args.cuenta,
            dry_run=args.dry_run,
            beep=not args.sin_sonido,
        )
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    try:
        observer = PassiveObserver(
            serial=args.serial,
            output_root=Path(args.salida),
            interval=args.intervalo,
            save_screenshots=not args.sin_capturas,
            on_bdv_frame=assistant.handle_frame,
        )
    except Exception as exc:
        print(
            f"[ERROR] No se pudo conectar con el dispositivo vía ADB/uiautomator2: {exc}\n"
            "Ejecuta 'verificar_entorno.py' para diagnosticar.",
            file=sys.stderr,
        )
        return 1

    def _stop(_signum: int, _frame: object) -> None:
        observer.running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    observer.log_event(
        "ASISTENTE_CONFIG",
        f"Modo={'DRY-RUN' if args.dry_run else 'ACTIVO'} | Monto objetivo dígitos='{assistant.target_digits}' | NO pulsa Continuar",
    )
    observer.run(duration=args.duracion)
    return 0


if __name__ == "__main__":
    sys.exit(main())
