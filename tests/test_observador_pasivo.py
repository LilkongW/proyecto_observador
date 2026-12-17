"""Pruebas unitarias para la lógica pura de observador_pasivo.py."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

from observador_pasivo import (
    CooldownTracker,
    VisualButtonTracker,
    extract_alerts,
    extract_tracked_buttons,
    infer_screen_tag,
    parse_bdv_hierarchy,
    parse_bounds,
    sample_button_rgb,
)


def make_xml(*nodes: str) -> str:
    body = "\n".join(nodes)
    return f"<hierarchy rotation='0'>\n{body}\n</hierarchy>"


def make_node(
    cls: str,
    desc: str = "",
    text: str = "",
    pkg: str = "com.bancodevenezuela.bdvdigital",
    clickable: bool = False,
    enabled: bool = True,
    selected: bool = False,
    password: bool = False,
    bounds: str = "[0,0][1080,100]",
) -> str:
    return (
        f'<node class="android.widget.{cls}" '
        f'package="{pkg}" '
        f'content-desc="{desc}" '
        f'text="{text}" '
        f'clickable="{str(clickable).lower()}" '
        f'enabled="{str(enabled).lower()}" '
        f'selected="{str(selected).lower()}" '
        f'password="{str(password).lower()}" '
        f'bounds="{bounds}" />'
    )


class TestObservadorPasivo(unittest.TestCase):
    def test_password_redaction_and_package_filtering(self) -> None:
        xml = make_xml(
            make_node("EditText", text="MiClave123", password=True, clickable=True),
            make_node("View", desc="Ignorar", pkg="com.android.systemui"),
        )
        ui_hash, tag, nodes, sanitized = parse_bdv_hierarchy(xml)
        self.assertTrue(ui_hash)
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0].label, "***")
        root = ET.fromstring(sanitized)
        texts = [el.attrib.get("text") for el in root.iter("node")]
        self.assertIn("***", texts)
        self.assertNotIn("MiClave123", texts)
        self.assertEqual(tag, "Vista_BDV")

    def test_infer_screen_tags(self) -> None:
        inicio_xml = make_xml(
            make_node("View", desc="Inicio"),
            make_node("View", desc="Saldo Cuenta Corriente\nBs. 1.250,00\n0102****6113"),
            make_node("Button", desc="Divisas\nTab 5 of 6", clickable=True),
        )
        _, tag_inicio, _, _ = parse_bdv_hierarchy(inicio_xml)
        self.assertEqual(tag_inicio, "Inicio")

        menu_xml = make_xml(
            make_node("View", desc="Divisas"),
            make_node("Button", desc="Compra", clickable=True, enabled=True),
            make_node("Button", desc="Venta", clickable=True, enabled=True),
        )
        _, tag_menu, _, _ = parse_bdv_hierarchy(menu_xml)
        self.assertEqual(tag_menu, "Menu_Divisas")

        paso1_xml = make_xml(
            make_node("View", desc="Compra de divisas"),
            make_node("Button", desc="Cuenta destino:", clickable=True),
            make_node("EditText", text="300,00", clickable=True),
            make_node("Button", desc="Continuar", clickable=True, enabled=True),
        )
        _, tag_p1, _, _ = parse_bdv_hierarchy(paso1_xml)
        self.assertEqual(tag_p1, "CompraDivisas_Paso1")

        dropdown_xml = make_xml(
            make_node("View", desc="Compra de divisas"),
            make_node("View", desc="Dismiss", clickable=True),
            make_node("Button", desc="0102****6924", clickable=True),
        )
        _, tag_dd, _, _ = parse_bdv_hierarchy(dropdown_xml)
        self.assertEqual(tag_dd, "CompraDivisas_Desplegable")

        paso2_xml = make_xml(
            make_node("View", desc="Compra de divisas"),
            make_node("View", desc="Tasa de cambio USD: 45,12 Bs."),
            make_node("Button", desc="Destino de los fondos", clickable=True),
            make_node("Button", desc="Actividad Economica:", clickable=True),
        )
        _, tag_p2, _, _ = parse_bdv_hierarchy(paso2_xml)
        self.assertEqual(tag_p2, "CompraDivisas_Paso2")

        loading_xml = make_xml(
            make_node("View", desc="Compra de divisas"),
            make_node("View", desc="Realizando operación"),
        )
        _, tag_load, _, _ = parse_bdv_hierarchy(loading_xml)
        self.assertEqual(tag_load, "Cargando_Operacion")

    def test_cooldown_tracker_with_clickable_and_enabled(self) -> None:
        tracker = CooldownTracker()

        disabled_xml = make_xml(
            make_node("View", desc="Divisas"),
            make_node("View", desc="Compra", clickable=False, enabled=False),
            make_node("Button", desc="Venta", clickable=True, enabled=True),
        )
        _, tag1, nodes1, _ = parse_bdv_hierarchy(disabled_xml)
        btns1 = extract_tracked_buttons(nodes1)
        self.assertFalse(btns1["compra"].is_active)
        evs1 = tracker.update(tag1, btns1, 100.0)
        self.assertEqual(len(evs1), 1)
        self.assertIn("inicio espera", evs1[0])

        enabled_xml = make_xml(
            make_node("View", desc="Divisas"),
            make_node("Button", desc="Compra", clickable=True, enabled=True),
            make_node("Button", desc="Venta", clickable=True, enabled=True),
        )
        _, tag2, nodes2, _ = parse_bdv_hierarchy(enabled_xml)
        btns2 = extract_tracked_buttons(nodes2)
        self.assertTrue(btns2["compra"].is_active)
        evs2 = tracker.update(tag2, btns2, 114.5)
        self.assertEqual(len(evs2), 1)
        self.assertIn("14.50 s", evs2[0])
        self.assertEqual(tracker.durations["compra"], [14.5])

    def test_visual_button_tracker_detects_color_change_with_same_xml(self) -> None:
        xml = make_xml(
            make_node("View", desc="Compra de divisas"),
            make_node(
                "Button",
                desc="Continuar",
                clickable=True,
                enabled=True,
                bounds="[100,1800][980,1920]",
            ),
        )
        _, tag, nodes, _ = parse_bdv_hierarchy(xml)
        btns = extract_tracked_buttons(nodes)

        img_grey = Image.new("RGB", (1080, 2400), (255, 255, 255))
        ImageDraw.Draw(img_grey).rectangle([100, 1800, 980, 1920], fill=(165, 165, 170))

        img_magenta = Image.new("RGB", (1080, 2400), (255, 255, 255))
        ImageDraw.Draw(img_magenta).rectangle(
            [100, 1800, 980, 1920], fill=(188, 17, 89)
        )

        tracker = VisualButtonTracker()
        self.assertEqual(tracker.update(tag, btns, img_grey, 10.0), [])
        self.assertEqual(tracker.update(tag, btns, img_grey, 15.0), [])

        changes = tracker.update(tag, btns, img_magenta, 22.35)
        self.assertEqual(len(changes), 1)
        msg, extra = changes[0]
        self.assertIn("continuar", msg)
        self.assertIn("12.35 s", msg)
        self.assertEqual(extra["boton"], "continuar")
        self.assertEqual(len(tracker.durations["continuar"]), 1)
        self.assertAlmostEqual(tracker.durations["continuar"][0], 12.35, places=4)

    def test_parse_bounds_and_extract_alerts(self) -> None:
        self.assertEqual(parse_bounds("[10,20][110,220]"), (10, 20, 110, 220))
        self.assertIsNone(parse_bounds("[10,20][10,220]"))
        self.assertIsNone(parse_bounds("invalido"))

        img = Image.new("RGB", (200, 300), (10, 20, 30))
        self.assertEqual(sample_button_rgb(img, "[10,20][110,220]"), (10, 20, 30))

        xml = make_xml(
            make_node("View", desc="Compra de divisas"),
            make_node("View", desc="Tasa de cambio USD: 45,12 Bs."),
            make_node(
                "View",
                desc="Las operaciones cambiarias estarán disponibles más tarde. Intenta luego.",
            ),
            make_node("View", desc="Autenticación fallida"),
        )
        _, _, nodes, _ = parse_bdv_hierarchy(xml)
        alerts = extract_alerts(nodes)
        self.assertEqual(len(alerts), 3)
        self.assertTrue(any("Tasa de cambio" in a for a in alerts))
        self.assertTrue(any("Autenticación fallida" in a for a in alerts))


if __name__ == "__main__":
    unittest.main()
