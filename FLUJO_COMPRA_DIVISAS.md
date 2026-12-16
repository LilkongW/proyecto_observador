# Flujo de Compra de Divisas - App BDV (Android)

Documento de referencia del flujo observado en las capturas (`1.jpg` y `2.jpg`), especificaciones del usuario y análisis técnico del dispositivo.

## Datos técnicos confirmados

- **Dispositivo**: Xiaomi/Redmi `21121119VL` (`selene`), resolución física `1080x2400` (las capturas `1.jpg`/`2.jpg` están en `576x1280`, factor de escala exacto `1.875`), conectado vía ADB (`eacd44900512`).
- **Aplicación**: `com.bancodevenezuela.bdvdigital` (`MainActivity`, `versionCode=413`, `targetSdk=36`).
- **Framework y Accesibilidad**: **Flutter** con Semantics completamente expuestos vía `uiautomator` (`content-desc` limpios) y **sin `FLAG_SECURE`** en la ventana principal.

## Selectores confirmados en vivo (`uiautomator`)

- **Pantalla `Inicio`**:
  - Encabezado: `android.view.View` (`content-desc="Inicio"`).
  - Pestaña activa: `android.widget.Button` (`content-desc="Inicio\nTab 1 of 6"`, `selected="true"`).
  - Saldos legibles directamente en `Inicio`:
    - `Saldo Cuenta Corriente\nBs. <monto>\n<cuenta>`
    - `Saldo Cuenta USD\n$ <monto>\n<cuenta>`
  - Botón `Divisas`: `android.widget.Button` (`content-desc="Divisas\nTab 5 of 6"`, `bounds="[720,2113][900,2167]"`).
- **Menú desplegable `Divisas`**:
  - Título modal: `android.view.View` (`content-desc="Divisas"`, `bounds="[460,1712][620,1781]"`).
  - Opción `Compra` disponible: `android.widget.Button` (`content-desc="Compra"`, `clickable="true"`, `enabled="true"`, `bounds="[0,1808][1080,1962]"`).
  - Opción `Compra` bloqueada / en espera: cambia a `android.view.View` (`content-desc="Compra"`, `clickable="false"`, `enabled="false"`).
  - Otras opciones: `Venta`, `Retiro`, fondo `Scrim`.
- **Patrones globales de formularios Flutter en BDV** *(confirmados en `Venta_de_divisas`, `Transferencias_propias` y `PagomóvilBDV`)*:
  - **Overlay de carga**: `android.view.View` con `content-desc="Realizando operación"`.
  - **Banner/Snackbar de error inferior**: `android.view.View` sobre la barra inferior (`bounds="[0,1907][1080,2113]"`), ej. `content-desc="Las operaciones cambiarias estarán disponibles más tarde. Intenta luego."`.
  - **Desplegables (`DropdownButton`)**:
    - Cerrado vacío: `android.widget.Button` con `content-desc="Cuenta destino:"`.
    - Cerrado con valor: `android.widget.Button` con `content-desc="Cuenta destino:\n0102****6924"` (o `Cuenta a debitar:\n0102****6113`).
    - Abierto: abre overlay modal con `android.view.View` (`content-desc="Dismiss"`, `bounds="[0,0][1080,2270]"`) y las opciones como `android.widget.Button` con el texto de cada ítem en `content-desc`.
  - **Campo numérico `Monto:`**: `android.widget.EditText` con **máscara automática de centavos de derecha a izquierda** (ej. teclear `24287358` muestra `242.873,58 Bs`; por tanto para `300,00` se envían dígitos `30000`). Al enfocarlo, el teclado virtual oculta temporalmente la barra inferior de pestañas.
  - **Botón `Continuar`**: aparece como `android.widget.Button` (`content-desc="Continuar"`), y mantiene `enabled="true"` en XML aunque visualmente esté inactivo cuando falta llenar algún campo; la lógica debe validar los campos antes de pulsar.
- **Pendiente de capturar en vivo** (mañana con operaciones cambiarias activas):
  - Nodos exactos de `Compra de divisas` (Paso 1 y Paso 2), opciones reales de `Destino de los fondos` y `Actividad Economica:`, comportamiento exacto de `Continuar` en espera, diálogo de huella, pantalla final de confirmación y mensajes de error específicos de compra.

## Flujo paso a paso

1. **Pantalla principal (`Inicio`)**
   - Barra inferior de navegación con 6 pestañas: `Inicio`, `Transfer...`, `Pagos`, `Servicios`, `Divisas`, `Tarjeta`.
   - Acción: Pulsar **`Divisas`**.

2. **Menú desplegable de Divisas**
   - Se despliegan las opciones del módulo de divisas.
   - Acción: Seleccionar **`Compra`**.

3. **Pantalla `Compra de divisas` — Paso 1 (Captura `1.jpg`)**
   - Campos visibles:
     - `Cuenta a debitar:` ya viene **preseleccionada** por defecto (ej. `0102****6113`, saldo en Bs).
     - `Cuenta destino:` **NO viene preseleccionada**, pero existe **una sola cuenta** disponible para elegir (ej. `0102****6924`, saldo en `$`).
     - `Monto:` campo numérico definido por el usuario en cada sesión (`2.jpg` indica límite máximo por operación de `500.00 $`).
   - Botones: `Continuar` y `Limpiar`.
   - Acción:
     1. Abrir desplegable `Cuenta destino:` y seleccionar la única cuenta disponible.
     2. Ingresar el `Monto` configurado para la sesión.
     3. Pulsar **`Continuar`**.

4. **Autenticación biométrica (Huella)**
   - Al pulsar `Continuar` se solicita la huella dactilar (acción manual del usuario).
   - Nota observada en `1.jpg`: Si falla, aparece un banner inferior rojo con el texto `Autenticación fallida`.

5. **Pantalla `Compra de divisas` — Paso 2 desplegado en la misma vista (Captura `2.jpg`)**
   - Los campos `Cuenta a debitar`, `Cuenta destino` y `Monto` quedan bloqueados (deshabilitados).
   - Aparece `Tasa de cambio USD: <valor> Bs.` y el texto informativo `Monto máximo para la compra de divisas por operación es de 500.00 $`.
   - Se despliegan dos selectores obligatorios:
     - `Destino de los fondos` (mensaje de validación si falta: `Selecciona el destino de los fondos`).
     - `Actividad Economica:` (mensaje de validación si falta: `Selecciona una actividad economica`).
   - Acción:
     1. En `Destino de los fondos`, seleccionar **`Ahorros`**.
     2. En `Actividad Economica:`, seleccionar cualquier opción válida.
     3. Pulsar **`Continuar`** (botón magenta activo).

6. **Confirmación final** *(pendiente de confirmar UI exacta en vivo)*
   - Tras el `Continuar` del paso 5, aparece la pantalla/vista de confirmación.
   - Acción: Pulsar **`Continuar`** nuevamente para ejecutar la compra.

## Comportamiento ante errores, tiempos de espera y recuperación

- **Cooldown / Tiempo de espera en botones**: Según experiencia del usuario, tanto el botón **`Compra`** como **`Continuar`** tienen un tiempo de espera obligatorio antes de poder volver a presionarse (se debe respetar o detectar cuándo vuelve a estar habilitado/activo en la UI).
- Los errores del banco (timeout, error de servicio, sesión, etc.) suelen expulsar al usuario hacia la pantalla principal (`Inicio`) o mostrar un aviso de error en pantalla.
- La automatización debe operar como una **máquina de estados**: detectar continuamente la pantalla actual y reanudar desde el paso correspondiente (reiniciando el ciclo en `Divisas -> Compra` si volvió a `Inicio`) hasta completar el monto objetivo requerido o alcanzar un límite de parada.
