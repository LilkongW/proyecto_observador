# Proyecto  — Observador Pasivo y Plan de Automatización de Compra de Divisas

Documento de contexto y traspaso (*handoff*) para retomar el proyecto desde cualquier otra PC o conversación.

---

## 1. Objetivo del proyecto

Construir un sistema que automatice de forma **rápida, segura y con apariencia humana** el proceso repetitivo de compra de divisas (menudeo) en la app oficial del **Banco de Venezuela** (`com.bancodevenezuela.bdvdigital` en Android).

Debido a la alta demanda y a que los errores del banco expulsan al usuario a la pantalla principal (`Inicio`), el sistema debe:
- Funcionar como una **máquina de estados** que recupere el flujo automáticamente desde la pantalla donde caiga.
- Reaccionar rápido en cuanto los botones (`Compra`, `Continuar`) estén disponibles tras su tiempo de espera (*cooldown*).
- **Respetar la seguridad y naturalidad**: operar solo sobre la interfaz oficial vía `uiautomator2`, con pausas y variación de coordenadas humanas, **sin modificar el APK ni evadir la autenticación biométrica** (cuando aparezca la huella, el bot avisará al usuario para que coloque el dedo y retomará al instante).

---

## 2. Estado actual del proyecto

### Completado hasta ahora (Fase 1 — Análisis pasivo inicial)
1. **Análisis del dispositivo y app**:
   - Teléfono de pruebas: Xiaomi/Redmi (`21121119VL`), resolución `1080x2400`.
   - App: `com.bancodevenezuela.bdvdigital` (`MainActivity`, `versionCode=413`, `targetSdk=36`).
   - Framework: **Flutter**, **sin `FLAG_SECURE`** en vistas principales y con nodos de accesibilidad (**Semantics / `content-desc`**) completamente legibles por `uiautomator2`.
2. **Selectores y patrones ya confirmados en vivo** (documentados en [FLUJO_COMPRA_DIVISAS.md](FLUJO_COMPRA_DIVISAS.md)):
   - `Inicio`: saldos en Bs y USD legibles directamente (`Saldo Cuenta Corriente`, `Saldo Cuenta USD`) — útil para verificar si una compra se acreditó tras un error visual.
   - Menú `Divisas`: botón `Compra` disponible (`Button`, `enabled=true`, `clickable=true`) vs. bloqueado/cooldown (`View`, `enabled=false`, `clickable=false`).
   - Desplegables Flutter (`Venta de divisas`, `Transferencias propias`, `PagomóvilBDV`): abren overlay `View` (`content-desc="Dismiss"`) con opciones `Button`.
   - Campo numérico `Monto`: `EditText` con **máscara automática de centavos de derecha a izquierda** (para `300,00` hay que enviar `30000`).
   - Botón `Continuar`: mantiene `enabled="true"` en XML aunque falten campos, por lo que el bot debe validar el formulario antes de pulsarlo.
   - Overlay de carga (`Realizando operación`) y snackbar inferior de error (`bounds="[0,1907][1080,2113]"`).
3. **Herramienta de observación pasiva lista**:
   - [observador_pasivo.py](observador_pasivo.py): lee la UI cada `0.25s` usando `uiautomator2` v3.13.0 (sin instalar APKs en el teléfono y sin enviar toques), enmascara contraseñas, guarda snapshots XML deduplicados en `logs_observacion/<fecha>/` y mide cooldowns de botones.

### Pendiente (siguiente sesión en horario cambiario, ~8:00 a. m. L–V)
Ejecutar `observador_pasivo.py` mientras el usuario intenta comprar manualmente cuando el mercado cambiario esté abierto para capturar por primera vez:
- Nodos exactos de `Compra de divisas` (Paso 1 y Paso 2 desplegado).
- Textos literales de las opciones en `Destino de los fondos` (`Ahorro` vs `Ahorros`) y `Actividad Economica:`.
- Comportamiento del diálogo biométrico de huella y pantalla final de confirmación (`Continuar` / `Confirmar` / `Aceptar`).
- Mensajes de error reales y duración exacta (en segundos) del cooldown de `Compra` y `Continuar`.

---

## 3. Reglas y preferencias del usuario

- **Cuenta a debitar**: ya viene preseleccionada por defecto.
- **Cuenta destino**: no viene preseleccionada, pero solo existe una cuenta disponible en el desplegable.
- **Monto**: el usuario lo define manualmente al iniciar cada sesión (límite observado por operación: `500.00 $`).
- **Paso 2 (`Destino de los fondos` / `Actividad Economica:`)**: seleccionar `Ahorros` en destino de fondos y cualquier opción válida en actividad económica.
- **Seguridad antifraude**: evitar patrones robóticos (usar jitter en tiempos y coordenadas dentro de cada botón, no spammear botones deshabilitados durante cooldown, aplicar backoff si el banco cierra operaciones, verificar saldo en `Inicio` antes de reintentar).

---

## 4. Cómo retomar en otra PC

### Preparación del entorno
1. Clonar el repositorio y entrar a la carpeta:
   ```bash
   git clone https://github.com/LilkongW/proyecto_observador.git
   cd proyecto_observador
   ```
2. Instalar `adb` (Android Platform Tools) y crear el entorno virtual de Python:
   ```bash
   python3 -m venv .venv
   # Linux/macOS:
   .venv/bin/pip install -r requirements.txt
   # Windows (PowerShell):
   # .venv\Scripts\pip install -r requirements.txt
   ```
3. En el teléfono Android:
   - Activar **Depuración USB** y autorizar la nueva PC (`adb devices`).
   - En Xiaomi/MIUI, para la fase futura de automatización táctil, activar también **"Depuración USB (Ajustes de seguridad)"** en Opciones de Desarrollador.

### Paso inmediato para capturar datos reales en vivo
1. Conectar el Xiaomi por USB y verificar en una terminal nueva que todo esté listo:
   ```powershell
   .\.venv\Scripts\python.exe verificar_entorno.py
   ```
2. Abrir la app del Banco de Venezuela e iniciar sesión.
3. Iniciar el observador pasivo **con capturas visuales** (clave para detectar cambios de color en botones como `Continuar` que mantienen `enabled="true"` en XML):
   ```powershell
   .\.venv\Scripts\python.exe observador_pasivo.py --capturas
   ```
4. Realizar los intentos manuales normalmente y detener con `Ctrl+C` al terminar. Se generará `logs_observacion/<fecha>/resumen.txt`, `eventos.jsonl` y `snapshots/*.xml` (+ `*.png`).

---

## 5. Prompt sugerido para retomar en un nuevo chat

Si abres un nuevo chat en otra PC, puedes darle esta indicación al asistente:

> "Lee `README.md`, `FLUJO_COMPRA_DIVISAS.md` y `observador_pasivo.py` para retomar el proyecto BDV. Ya tengo capturas de una sesión en `logs_observacion/<carpeta>/` (o voy a correr `observador_pasivo.py` ahora). Analiza los logs/snapshots para completar el mapa de `Compra de divisas` y avancemos con el plan del bot de máquina de estados (incluyendo modo dry-run)."

---

## 6. Hoja de ruta (Fase 2 — Implementación tras capturar sesión real)

1. Analizar `resumen.txt`, `eventos.jsonl` y `snapshots/*.xml` (+ `*.png`) de la sesión real en horario cambiario.
2. Completar [FLUJO_COMPRA_DIVISAS.md](FLUJO_COMPRA_DIVISAS.md) con selectores del Paso 2, biometría, confirmación final, errores y cooldowns reales (XML y visuales).
3. Implementar asistente/bot de **llenado rápido de formulario** como máquina de estados (selección automática de `Cuenta destino`, ingreso de `Monto`, selección en Paso 2 de `Destino de los fondos` / `Actividad Economica`, recuperación automática si expulsa a `Inicio`, detección rápida de disponibilidad tras cooldown y pausa con alerta cuando requiera huella o confirmación).
4. Probar primero en **modo *dry-run*** (llenado sin pulsar el envío final) y luego ejecutar pruebas controladas con monto configurado por el usuario.
