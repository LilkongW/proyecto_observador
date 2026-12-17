# Flujo de Compra de Divisas - App BDV (Android)

Documento de referencia del flujo observado en capturas iniciales (`1.jpg` / `2.jpg`), sesiones reales en vivo (`logs_observacion/2026-12-17_08-29-50/`), especificaciones del usuario y análisis técnico del dispositivo.

## Datos técnicos confirmados

- **Dispositivo**: Xiaomi/Redmi `21121119VL` (`selene`), resolución física `1080x2400` (las capturas iniciales `1.jpg`/`2.jpg` están en `576x1280`, factor de escala `1.875`), conectado vía ADB (`eacd44900512`).
- **Aplicación**: `com.bancodevenezuela.bdvdigital` (`com.gracaconsultores.bdvdigital.MainActivity`, `versionCode=413`, `targetSdk=36`).
- **Framework y Accesibilidad**: **Flutter** con Semantics completamente expuestos vía `uiautomator` (`content-desc` limpios) y **sin `FLAG_SECURE`** en vistas principales ni en `Compra de divisas` Paso 1 (`screenshot()` funciona en `1080x2400`).

## Selectores confirmados en vivo (`uiautomator`)

- **Pantalla `Inicio`**:
  - Encabezado: `android.view.View` (`content-desc="Inicio"`).
  - Pestaña activa: `android.widget.Button` (`content-desc="Inicio\nTab 1 of 6"`, `selected="true"`).
  - Saldos legibles directamente en `Inicio`:
    - `Saldo Cuenta Corriente\nBs. <monto>\n<cuenta>`
    - `Saldo Cuenta USD\n$ <monto>\n<cuenta>`
  - Botón `Divisas`: `android.widget.Button` (`content-desc="Divisas\nTab 5 of 6"`, `bounds="[720,2113][900,2270]"`).

- **Menú desplegable `Divisas`**:
  - Animación de apertura (~0.3–0.7 s): inicialmente `Divisas` aparece más abajo (`[460,2076][620,2145]`) antes de estabilizarse en `[460,1712][620,1781]` con todas las opciones visibles (`Compra`, `Venta`, `Retiro`, `Scrim`).
  - Título modal estable: `android.view.View` (`content-desc="Divisas"`, `bounds="[460,1712][620,1781]"`).
  - Opción `Compra` disponible: `android.widget.Button` (`content-desc="Compra"`, `clickable="true"`, `enabled="true"`, `bounds="[0,1808][1080,1962]"`).
  - Opción `Compra` bloqueada / en espera: cambia a `android.view.View` (`content-desc="Compra"`, `clickable="false"`, `enabled="false"`).
  - **Cooldown observado en vivo para `Compra`**: variable al abrir el menú; en sesión del `2026-12-17` se midieron **`0.87 s`**, **`2.36 s`** y **`5.42 s`**.
  - Otras opciones: `Venta`, `Retiro`, fondo `Scrim` (`[0,0][1080,1684]`).

- **Overlay de carga**:
  - `android.view.View` (`content-desc="Realizando operación"`, `bounds="[0,103][1080,2270]"`).
  - Tiempos observados: `~0.86 s` al abrir `Compra de divisas` Paso 1 y hasta `~6.0 s` antes de expulsar con error.

- **Pantalla `Compra de divisas` — Paso 1 (confirmado en vivo `2026-12-17`)**:
  - **Comportamiento dinámico en 2 sub-estados**:
    1. **Al entrar (sin `Cuenta destino` elegida)**:
       - `View` título: `content-desc="Compra de divisas"` (`[198,148][654,212]`)
       - `Button`: `content-desc="Cuenta a debitar:\n0102****6113"` (`[55,298][1025,430]`)
       - `View`: `content-desc="Saldo disponible: <monto> Bs"` (`[69,444][632,496]`)
       - `Button`: `content-desc="Cuenta destino:"` (`[55,579][1025,711]`)
       - **El campo `Monto:` (`EditText`) aún NO existe en la jerarquía ni en pantalla.**
       - `Button`: `content-desc="Continuar"` (`[236,752][494,884]`)
       - `Button`: `content-desc="Limpiar"` (`[602,752][844,884]`)
    2. **Tras elegir `Cuenta destino:`**:
       - `Button`: `content-desc="Cuenta destino:\n0102****6924"` (`[55,579][1025,711]`)
       - `View`: `content-desc="Saldo disponible: <monto> $"` (`[69,725][486,777]`)
       - **Aparece `EditText` de `Monto:`**: `android.widget.EditText` (`content-desc=""`, `text=""`, `clickable="true"`, `enabled="true"`, `bounds="[55,859][1025,991]"`). Al escribir `15000`, el `text` pasa a `"150,00"`.
       - **Los botones bajan de posición**: `Continuar` pasa a `[236,1033][494,1165]` y `Limpiar` a `[602,1033][844,1165]`.
  - **Validación de `Continuar`**: tanto visualmente (color magenta idéntico) como en XML (`Button`, `enabled="true"`, `clickable="true"`), `Continuar` permanece activo incluso con el formulario vacío. El bot debe validar explícitamente que `Cuenta destino:` tenga cuenta seleccionada y `EditText` tenga monto antes de pulsar, y localizar `Continuar` por `content-desc` (no por coordenadas fijas).

- **Patrones globales de formularios Flutter en BDV** *(confirmados en `Venta_de_divisas`, `Transferencias_propias` y `PagomóvilBDV`)*:
  - **Desplegables (`DropdownButton`)**:
    - Abierto: overlay modal con `android.view.View` (`content-desc="Dismiss"`, `bounds="[0,0][1080,2270]"`) y las opciones como `android.widget.Button` con el texto de cada ítem en `content-desc`.
  - **Campo numérico `Monto:`**: `android.widget.EditText` con **máscara automática de centavos de derecha a izquierda** (teclear `15000` muestra `150,00`; `30000` muestra `300,00`). Al enfocarlo, el teclado virtual (`com.google.android.inputmethod.latin`) oculta temporalmente la barra inferior de pestañas.

- **Errores reales observados al expulsar a `Inicio` (`2026-12-17`)**:
  - **Error genérico reintentable**: `View` (`content-desc="Ocurrió un error inesperado."`, `[0,1951][1080,2113]`).
  - **Error HTTP 500 del backend (Dio/Flutter expuesto en snackbar)**: `View` (`content-desc="This exception was thrown because the response has a status code of 500..."`, `[0,1423][1080,2113]`) al enviar Paso 1.
  - **Cierre / no disponibilidad del módulo cambiario**: `View` (`content-desc="Las operaciones cambiarias estarán disponibles más tarde. Intenta luego."`, `[0,1907][1080,2113]`).

- **Pendiente de capturar en vivo** (en próxima ventana cambiaria abierta):
  - XML exacto del desplegable abierto de `Cuenta destino:` en Paso 1 (`Dismiss` + ítem `0102****6924`).
  - Paquete/actividad del diálogo biométrico de huella entre Paso 1 y Paso 2.
  - Nodos exactos de `Compra de divisas` Paso 2 y opciones literales de `Destino de los fondos` (`Ahorro` vs `Ahorros`) y `Actividad Economica:`.
  - Pantalla final de confirmación (`Continuar` / `Confirmar` / `Aceptar`) y mensaje/comprobante de compra exitosa.

## Flujo paso a paso

1. **Pantalla principal (`Inicio`)**
   - Barra inferior de navegación con 6 pestañas: `Inicio`, `Transfer...`, `Pagos`, `Servicios`, `Divisas`, `Tarjeta`.
   - Acción: Pulsar **`Divisas`**.

2. **Menú desplegable de Divisas**
   - Esperar a que el menú termine de subir y `Compra` pase de `View (enabled=false)` a `Button (enabled=true, clickable=true)`.
   - Acción: Seleccionar **`Compra`**.

3. **Pantalla `Compra de divisas` — Paso 1**
   - Campos visibles inicialmente: `Cuenta a debitar:` (preseleccionada, ej. `0102****6113`) y `Cuenta destino:` (sin seleccionar).
   - Al elegir la única cuenta en `Cuenta destino:` (`0102****6924`), aparece el `EditText` de `Monto:` y los botones `Continuar` / `Limpiar` se desplazan hacia abajo.
   - Acción:
     1. Abrir desplegable `Cuenta destino:` y seleccionar la cuenta disponible.
     2. Esperar aparición del `EditText`, enfocarlo y enviar los dígitos del monto configurado (con centavos, ej. `15000` para `150,00`).
     3. Verificar campos llenos y pulsar **`Continuar`**.

4. **Autenticación biométrica (Huella)** *(pendiente capturar transición exacta)*
   - Al pulsar `Continuar` se solicita la huella dactilar (acción manual del usuario).
   - Nota observada en `1.jpg`: Si falla, aparece un banner inferior rojo con el texto `Autenticación fallida`.

5. **Pantalla `Compra de divisas` — Paso 2 desplegado en la misma vista (Captura `2.jpg`)** *(pendiente XML en vivo)*
   - Los campos `Cuenta a debitar`, `Cuenta destino` y `Monto` quedan bloqueados (deshabilitados).
   - Aparece `Tasa de cambio USD: <valor> Bs.` y `Monto máximo para la compra de divisas por operación es de 500.00 $`.
   - Se despliegan dos selectores obligatorios:
     - `Destino de los fondos` (validación si falta: `Selecciona el destino de los fondos`).
     - `Actividad Economica:` (validación si falta: `Selecciona una actividad economica`).
   - Acción:
     1. En `Destino de los fondos`, seleccionar **`Ahorros`** (confirmar texto literal en vivo).
     2. En `Actividad Economica:`, seleccionar una opción válida configurada.
     3. Pulsar **`Continuar`**.

6. **Confirmación final** *(pendiente capturar en vivo)*
   - Tras el `Continuar` del paso 5, aparece la pantalla/vista de confirmación.
   - Acción: Pulsar **`Continuar`** / **`Confirmar`** para ejecutar la compra.

## Comportamiento ante errores, tiempos de espera y recuperación

- **Cooldown / Tiempo de espera**:
  - Confirmado en vivo que `Compra` en `Menu_Divisas` tiene un bloqueo corto variable (`~0.9 s` a `~5.4 s`) manejado mediante cambio de `View` deshabilitado a `Button` habilitado.
  - Queda por confirmar si `Continuar` entre Paso 2 y Confirmación presenta cooldown adicional.
- **Expulsión a `Inicio` ante errores**:
  - Errores como `Ocurrió un error inesperado.` o HTTP `500` devuelven al usuario a `Inicio` (manteniendo el teclado abierto brevemente si estaba enfocado).
  - La automatización de **llenado rápido de formulario** debe operar como una **máquina de estados**: detectar continuamente la pantalla actual, verificar saldo en `Inicio` antes de reintentar tras un `500`, detenerse/pausar si detecta `"disponibles más tarde"`, y reanudar desde el paso correspondiente en cuanto vuelva a abrir Paso 1.
