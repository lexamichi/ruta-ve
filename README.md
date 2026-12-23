# RUTA VE

Sistema de información, planificación y seguimiento del transporte público en Barquisimeto.
Proyecto de Implantación de Sistemas (Ingeniería en Sistemas, 7.º semestre, UNEFA Núcleo Lara).

Aplicación web adaptable a móviles (PWA) + panel de administración. Flask, SQLite o PostgreSQL, Leaflet y OpenStreetMap.

> **Importante:** el sistema trae datos de **demostración inventados** (`sembrar_demo.py`). Antes del piloto se borran
> y se cargan los datos del levantamiento en campo desde el panel de administración.

## Puesta en marcha (desarrollo)

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-desarrollo.txt

python sembrar_demo.py --conductor   # opcional: rutas de ejemplo y una cuenta de conductor
python app.py
```

Abre http://127.0.0.1:5000. La primera vez, la consola muestra la contraseña inicial del administrador
(usuario `admin`); el sistema obliga a cambiarla al entrar. También queda en `config.json`.

Pruebas: `python -m pytest` (37 pruebas: planificador, API, cuentas, permisos, incidencias, administración, CSV).

## Qué hace, módulo por módulo

| Módulo de la propuesta | Dónde está |
|---|---|
| Gestión de usuarios (registro, autenticación, roles) | `app.py` (login, registro, cuenta, `/admin/usuarios`); roles `pasajero`, `conductor`, `admin` |
| Gestión de rutas | `/admin/rutas` · tablas `rutas` y `ruta_paradas` (ida y vuelta) |
| Gestión de paradas | `/admin/paradas` (ubicar tocando el mapa) · tabla `paradas` |
| Planificación de viajes | `planificador.py` · `GET /api/planificar` · página de inicio |
| Gestión de tarifas (con fecha de verificación) | `/admin/tarifas` · tabla `tarifas` con historial |
| Reporte de incidencias | `/reportar`, `POST /api/incidencias` · tabla `incidencias` |
| Administración (validación y depuración) | `/admin/incidencias` (validar, rechazar, resolver), verificación en campo de rutas y paradas |
| Estadísticas | `/admin` (resumen) · `base_datos.estadisticas()` · exportación CSV |

Indicadores de evaluación del piloto (objetivo 7), disponibles en `/admin`: tiempo medio de consulta,
porcentaje de datos verificados (rutas, paradas, tarifas oficiales), satisfacción (valoración de 1 a 5 que
los usuarios envían desde el pie de página), rutas más buscadas y búsquedas sin resultado.

### Flujo de una incidencia
Cualquiera puede reportar (con o sin cuenta; los de conductores se priorizan). El reporte queda **pendiente**
y no se ve públicamente. Un administrador lo **valida** (se publica como aviso con vencimiento automático,
por defecto 24 h), lo **rechaza** o, más tarde, lo marca **resuelto**.

### Planificador
Busca viajes directos y con un transbordo sobre las paradas registradas, respetando el sentido de cada ruta.
Usa distancias en línea recta (con un factor de rodeo de 1,25), 18 km/h de velocidad media y 75 m/min caminando;
la espera es la mitad de la frecuencia de la ruta (8 min si no se registró). **Los tiempos son estimaciones**
y la interfaz lo dice. Los parámetros se ajustan en `config.json` (`velocidad_bus_kmh`, `velocidad_caminando_m_min`).

## API pública (JSON)

| Método y ruta | Descripción |
|---|---|
| `GET /api/rutas` · `GET /api/rutas/<codigo>` | Rutas, o el detalle con paradas, tarifas y avisos |
| `GET /api/paradas?lat=&lon=&radio=` | Paradas (las más cercanas si se indica posición) |
| `GET /api/planificar?olat=&olon=&dlat=&dlon=&radio=` | Opciones de viaje |
| `GET /api/avisos` | Avisos vigentes |
| `POST /api/incidencias` | Reporte (`Content-Type: application/json`) |
| `POST /api/valoracion` | Satisfacción (`puntuacion` 1 a 5, `comentario`) |
| `GET /salud` | Comprobación de funcionamiento |

## Editor de recorrido y paradas (administración)

- **Rutas → editar → Recorrido y paradas.** Dos modos sobre el mapa: *Paradas* (tocar una parada gris la agrega; tocar un lugar vacío crea una parada nueva ahí mismo) y *Trazado* (tocar para dibujar puntos, arrastrar para moverlos, tocar un punto para quitarlo, arrastrar los puntos pequeños para curvar un tramo). *Ajustar a las calles* pega el recorrido a las calles usando el servicio público de OSRM (usa tus puntos si dibujaste alguno; si no, las paradas). *Deshacer* y *Borrar trazado* están a mano. La vuelta puede copiarse de la ida al revés.
- El trazado se guarda por sentido en la tabla `ruta_trazados` (se crea sola al iniciar) y lo usan el mapa de inicio, la ficha de la ruta y el planificador. Sin trazado se unen las paradas con líneas rectas.
- **Paradas.** Buscador de lugares (Nominatim), botón de ubicación, aviso de paradas muy cercanas (menos de 15 m se bloquea salvo confirmación), validación de que quede a menos de ~65 km de Barquisimeto, filtros por estado y las rutas que usan cada parada.
- **Mapa.** Teselas de OpenStreetMap (no piden clave) con un filtro CSS para el estilo *Oscuro* y el estilo *Calles* sin filtro; si el acceso directo falla sostenidamente el mapa pasa solo al proxy `/tiles/`. OpenStreetMap pide atribución (ya incluida) y uso moderado; para producción con mucho tráfico conviene un proveedor propio o de pago. Ojo: CARTO dejó de ofrecer teselas sin clave de API.

## Despliegue en la nube (Render + Supabase + GitHub)

Costo: 0. Limitaciones del plan gratis (verificadas en la documentación oficial):
Render duerme el servicio tras 15 min sin tráfico (el primer acceso tarda ~1 min) y su disco es
efímero; Supabase pausa proyectos con poca actividad tras 7 días. **No uses la base de datos
gratuita de Render**: expira a los 30 días.

1. **GitHub**: sube esta carpeta a un repositorio *privado*
   (`git init && git add . && git commit -m "RUTA VE" && git branch -M main &&
   git remote add origin <URL> && git push -u origin main`).
   Usa un *token de acceso personal* como contraseña, nunca tu contraseña de la cuenta.
2. **Supabase**: New project. Guarda la contraseña de la base de datos. Luego *Connect* →
   **Session pooler** (host `...pooler.supabase.com`, puerto **5432**). Copia la URI y reemplaza
   `[YOUR-PASSWORD]`. No uses la conexión directa (solo IPv6) ni el puerto 6543 (transaction pooler):
   la app fija el esquema con `SET search_path`, que es estado de sesión.
   Las tablas quedan en el esquema `rutave`, que la API pública de Supabase no expone.
3. **Render**: New → Blueprint → elige el repositorio. Pide dos valores:
   `DATABASE_URL` (la URI del paso 2) y `RUTAVE_CLAVE_ADMIN` (tu contraseña inicial).
4. Abre la URL `https://ruta-ve-xxxx.onrender.com`, entra como `admin` y cambia la clave.
   Con `RUTAVE_DEMO=1` se cargan 3 rutas inventadas; ponlo en `0` y borra esos datos antes del piloto.
5. **Que no se duerma**: crea un monitor gratis (UptimeRobot o cron-job.org) que pida
   `https://TU-URL/salud` cada 5-10 min. Eso mantiene despierto Render y cuenta como actividad en Supabase,
   porque `/salud` consulta la base de datos. Ojo: 750 horas/mes alcanzan para un servicio encendido todo el mes.

Notas: `config.json` y la caché de mapas viven en disco efímero y se pierden al reiniciar
(las claves salen de variables de entorno). El límite de intentos de login es por proceso.

### Despliegue en un servidor propio

**Servidor propio (Linux):** `deploy/rutave.service` (systemd + Gunicorn) y `deploy/Caddyfile` (HTTPS automático).

```bash
pip install -r requirements-produccion.txt
RUTAVE_PROXY=1 RUTAVE_COOKIE_SEGURA=1 gunicorn --workers 2 --threads 4 wsgi:application
```

**PostgreSQL** (Supabase, Neon, etc.): define `DATABASE_URL=postgresql://...`. Las tablas se crean solas en el
esquema `rutave`. Sin `DATABASE_URL` se usa SQLite en `datos/rutave.db`.

Variables de entorno: `RUTAVE_DATOS`, `DATABASE_URL`, `RUTAVE_CLAVE_SECRETA`, `RUTAVE_CLAVE_ADMIN`,
`RUTAVE_COOKIE_SEGURA`, `RUTAVE_PROXY`. Ajustes del mapa (centro y zoom inicial) en `config.json`.

## Antes del piloto

1. Borrar las rutas y paradas de demostración y cargar las del levantamiento.
2. Marcar como **verificadas** las rutas y paradas comprobadas en campo; registrar las tarifas con su fecha y fuente.
3. Servir por HTTPS con `RUTAVE_COOKIE_SEGURA=1`; hacer copias de `datos/` (o de la base PostgreSQL).
4. Los mapas usan los servidores públicos de OpenStreetMap, aceptables para un piloto pequeño. Para más tráfico,
   usar un proveedor de teselas propio (se cambia en `static/js/comun.js`, función `crearMapa`).
5. Crear las cuentas de conductor desde `/admin/usuarios` (se genera una contraseña provisional).

## Limitaciones conocidas

- Sin seguimiento GPS en tiempo real (versión 2, como indica la propuesta).
- El límite de intentos (login, reportes) vive en memoria de cada proceso: con varios procesos de Gunicorn se aplica
  por proceso. Para un piloto es suficiente; a mayor escala conviene moverlo a Redis o al proxy.
- La PWA guarda en caché las páginas públicas y la API de consulta (rutas, paradas, avisos); el mapa y la búsqueda de
  viajes necesitan conexión.
- Las fuentes se cargan de Google Fonts; sin conexión se usan las del sistema.

## Origen del código

La base (autenticación con hash y CSRF, límite de intentos, capa SQLite/PostgreSQL, panel y despliegue) se adaptó del
servidor del proyecto "Unidad 17". Se dejó fuera todo lo relativo a agentes, rastreo de equipos y actualizaciones.
