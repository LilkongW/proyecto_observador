import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from asistente_paso1 import (
    Paso1Assistant,
    digits_only,
    find_destination_button,
    find_dropdown_option,
    find_monto_edittext,
    is_destination_selected,
    monto_to_cents_digits,
    pick_random_point,
)
from observador_pasivo import NodeSummary


class TestAsistentePaso1(unittest.TestCase):
    def test_monto_to_cents_digits(self) -> None:
        self.assertEqual(monto_to_cents_digits("150"), "15000")
        self.assertEqual(monto_to_cents_digits("150,00"), "15000")
        self.assertEqual(monto_to_cents_digits("150.5"), "15050")
        self.assertEqual(monto_to_cents_digits("500.00"), "50000")
        self.assertEqual(digits_only("150,00"), "15000")

        for bad in ("0", "-10", "500.01", "abc"):
            with self.assertRaises(ValueError):
                monto_to_cents_digits(bad)

    def test_pick_random_point_stays_inside_bounds(self) -> None:
        rng = random.Random(42)
        for _ in range(20):
            pt = pick_random_point("[55,579][1025,711]", rng)
            self.assertIsNotNone(pt)
            x, y = pt
            self.assertTrue(55 <= x <= 1025)
            self.assertTrue(579 <= y <= 711)

    def test_paso1_full_fill_flow_without_clicking_continuar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            assistant = Paso1Assistant(
                monto_raw="150",
                dry_run=False,
                beep=False,
                rng=random.Random(7),
            )
            fake_observer = MagicMock()
            fake_observer.device = MagicMock()
            fake_observer.log_event = MagicMock()

            # 1. En Inicio no hace nada
            assistant.handle_frame(fake_observer, "Inicio", [], 1.0)
            fake_observer.device.click.assert_not_called()

            # 2. En Paso 1 sin cuenta destino -> abre desplegable
            paso1_empty = [
                NodeSummary("Compra de divisas", "View", False, True, False, "[198,148][654,212]"),
                NodeSummary("Cuenta a debitar:\n0102****6113", "Button", True, True, False, "[55,298][1025,430]"),
                NodeSummary("Cuenta destino:", "Button", True, True, False, "[55,579][1025,711]"),
                NodeSummary("Continuar", "Button", True, True, False, "[236,752][494,884]"),
            ]
            self.assertFalse(is_destination_selected(find_destination_button(paso1_empty)))
            assistant.handle_frame(fake_observer, "CompraDivisas_Paso1", paso1_empty, 2.0)
            self.assertEqual(fake_observer.device.click.call_count, 1)

            # 3. En desplegable abierto -> selecciona la única cuenta (ignorando Dismiss)
            dropdown_nodes = [
                NodeSummary("0102****6924", "Button", True, True, False, "[0,579][1080,711]"),
                NodeSummary("Dismiss", "View", True, True, False, "[0,0][1080,2270]"),
            ]
            opt = find_dropdown_option(dropdown_nodes)
            self.assertIsNotNone(opt)
            self.assertEqual(opt.label, "0102****6924")
            assistant.handle_frame(fake_observer, "CompraDivisas_Desplegable", dropdown_nodes, 3.0)
            self.assertEqual(fake_observer.device.click.call_count, 2)

            # 4. En Paso 1 con cuenta elegida y EditText vacío -> enfoca y escribe 15000
            paso1_ready = [
                NodeSummary("Cuenta destino:\n0102****6924", "Button", True, True, False, "[55,579][1025,711]"),
                NodeSummary("", "EditText", True, True, False, "[55,859][1025,991]", text="", focused=False),
                NodeSummary("Continuar", "Button", True, True, False, "[236,1033][494,1165]"),
            ]
            self.assertTrue(is_destination_selected(find_destination_button(paso1_ready)))
            self.assertIsNotNone(find_monto_edittext(paso1_ready))
            assistant.handle_frame(fake_observer, "CompraDivisas_Paso1", paso1_ready, 4.0)
            self.assertEqual(fake_observer.device.click.call_count, 3)
            fake_observer.device.shell.assert_called_with(["input", "text", "15000"])

            # 5. Ya con "150,00" en EditText -> marca listo y NO pulsa Continuar ni reescribe
            paso1_filled = [
                NodeSummary("Cuenta destino:\n0102****6924", "Button", True, True, False, "[55,579][1025,711]"),
                NodeSummary("150,00", "EditText", True, True, False, "[55,859][1025,991]", text="150,00", focused=True),
                NodeSummary("Continuar", "Button", True, True, False, "[236,1033][494,1165]"),
            ]
            assistant.handle_frame(fake_observer, "CompraDivisas_Paso1", paso1_filled, 5.0)
            self.assertTrue(assistant.completed_in_visit)
            self.assertEqual(fake_observer.device.click.call_count, 3)

            # 6. Si expulsa a Inicio, resetea para el siguiente intento
            assistant.handle_frame(fake_observer, "Inicio", [], 6.0)
            self.assertFalse(assistant.completed_in_visit)
            self.assertIsNotNone(Path(tmp))


if __name__ == "__main__":
    unittest.main()
