# MediSphere · Golva Technology Company

Sistema centralizado de inventario hospitalario (Python + Flask). Se abre en el navegador.

## Qué instalar
- **Python 3.10 o superior** (https://www.python.org/downloads/ — marcar "Add Python to PATH").
- Un navegador moderno (Chrome / Edge).
- Las librerías se instalan con `requirements.txt` (Flask, reportlab, segno). No necesita internet para funcionar.

## Cómo correrlo en VS Code
1. Abre la carpeta `medisphere` en VS Code (File > Open Folder).
2. Abre la terminal: **Ctrl + ñ**.
3. Crea y activa el entorno virtual:

   Windows (PowerShell):

       python -m venv venv
       venv\Scripts\Activate.ps1

   (si PowerShell lo bloquea: `Set-ExecutionPolicy -Scope Process Bypass`)

   Mac y Linux:

fffffffffffffffffffff



       python3 -m venv venv
       source venv/bin/activate

4. Instala las dependencias:

       pip install -r requirements.txt

5. Ejecuta (con datos de ejemplo para la demostración):

       python app.py --demo

   o vacío: `python app.py`

   Se abre **Microsoft Edge automáticamente** en http://127.0.0.1:5000: muestra el logo 2 segundos y carga la interfaz de escritorio.
   Para detener el programa: **Ctrl + C**. Para no abrir el navegador: `python app.py --no-browser`.

   > La dirección es `http://127.0.0.1:5000` (local). Funciona con la cámara sin necesidad de https; con https el navegador mostraría una advertencia de certificado.

Para reiniciar los datos: detén el programa, borra `golva.db` y vuelve a ejecutar.

## Logo y vistas
- El logo (`static/logo.png`) se muestra solo en la pantalla de inicio de 2 segundos (reemplázalo por otra imagen con el mismo nombre si lo necesitas). En el resto de las pantallas solo aparece el nombre MediSphere en texto.
- Arriba de cada pantalla hay dos botones: **Vista escritorio** (app profesional a pantalla completa con barra lateral) y **Vista móvil** (marco de teléfono). La primera vez que se elige Vista móvil aparece la pantalla negra con el logo y "Golva Technology Company" (2 segundos).

## Cámara / QR
La cámara funciona en `http://127.0.0.1:5000` (localhost). Permite el acceso a la cámara cuando el navegador lo pida.
Los 4 códigos QR de la demo (Q1–Q4) se escanean con la cámara (también se puede escribir Q1, Q2, Q3 o Q4):

| QR | Cajas | Unidad por caja |
|----|-------|-----------------|
| Q1 | 4 | 100 |
| Q2 | 5 | 400 |
| Q3 | 1 | 100 |
| Q4 | 1 | 1 |

- **Alma cenan → Asignar mercancía:** al escanear, la información se agrega sola al registro, a las alertas, a los informes, al PDF y a la auditoría.
- **Salud → Confirmar recepción:** al escanear cualquiera de los 4 QR se guarda como *Recibido* con sus cajas/unidades, y aparece en los informes (incluido el que se envía a almacén desde Alertas → Informes → *Enviar informe a almacén*).
- **Almacén → Administración de usuarios:** crear, bloquear/activar y eliminar usuarios; tabla de permisos por perfil.
- **Almacén → Integración Sistema Nacional de Salud:** simulación de API REST (`/api/sns/v1/estado`, `/api/sns/v1/inventario`, clave `GOLVA-DEMO-KEY`); sincroniza el inventario, devuelve un folio y guarda el historial (en cola si está sin conexión).
Si no hay cámara, el código también se puede escribir manualmente.

## Guion de demostración (5 min)
1. Pantalla de inicio con el logo → login → alternar **Vista escritorio / Vista móvil** (la primera vez en móvil se muestra la pantalla negra de inicio).
2. **Almacén** (Panamá, usuario `admin`, cualquier clave): nombre y cédula → *Asignar mercancía* (medicamento con caducidad próxima) → escanear un QR (Q1–Q4).
3. Cerrar sesión → **Salud** (Panamá, departamento Farmacia, usuario `cruiz`): *Alertas* → aparece la asignación → *Enviar* escaneando el QR.
4. Volver a **Almacén** → *Alertas > Recibidos* muestra el gancho verde.
5. Salud: *Hacer solicitud*, *Gestión de préstamos*, *Alerta de vencimiento* (en rojo).
6. *Registro de auditoría* → **Descargar PDF** con gráficas.
7. Botón Online/Offline en el inicio para mostrar el modo sin conexión.


## Pruebas automatizadas (Fase 3)

```
python pruebas/test_medisphere.py
```
Ejecuta 15 casos de prueba, mide tiempos de respuesta y éxito de tareas con una base de datos temporal (no toca `golva.db`) y guarda `pruebas/resultados.json`.
