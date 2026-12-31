# Centro de Control FARO — despliegue privado (demo y lectura restringida)

**Modo demostración por defecto.** El backend de Render conserva los datos ficticios
existentes, el catálogo v4 fijado por el motor y la lógica del Laboratorio.
El modo real se prepara en desarrollo; sólo consulta PostgreSQL con los roles privados
creados y verificados el 19-12-2026. No utiliza claves REST de Supabase, service_role,
ticket ChileCompra, SMTP ni Resend. El panel local `admin_faro.py` conserva su configuración
y no se expone directamente. **No habilitar conexiones reales ni cambiar Render sin
aprobación de la administradora.**

## 1. Pruebas y rama

Aplicar el parche adicional en el worktree `fap_panel_desarrollo`, sobre la rama
`feature/centro-control-faro`. Mantener `rubros_faro_v4.json` (copia ya verificada).
No añadir `__pycache__`, `.env`, credenciales ni los archivos de feedback pendientes.
No ejecutar `git add .`. La entrada de `.gitattributes` impide transformar bytes del catálogo.

En Windows, para verificar el código sin arrancar Gunicorn:

```powershell
python -m pip install "PyJWT[crypto]>=2.13,<3" "cryptography>=50.0,<51" "psycopg[binary]==3.3.10"
python -m unittest discover -s tests_render -v
node --test tests_render/worker.test.mjs
python -m unittest -v test_laboratorio_faro.py
Get-FileHash .\rubros_faro_v4.json -Algorithm SHA256
```

SHA-256 esperado (sin distinguir mayúsculas):
`aa25c2d7e4b95650416807ece5c988a3292655918736565ec12ef9e9cf05bee2`.

Revisar las diferencias y confirmar antes de subir sólo el panel. La rama de desarrollo
no activa el scheduler ni los workflows manuales; algún workflow de pruebas puede arrancar
por cambios de archivos, por lo que no se deben despachar manualmente procesos reales.

## 2. Render Free

Cuando la rama esté publicada: New > Web Service > repositorio `fap`.
- Name: `faro-admin` (si está disponible, de lo contrario otro nombre único).
- Branch: `feature/centro-control-faro`.
- Language: Python; Root Directory: vacío.
- Build Command: `pip install -r requirements-render.txt`
- Start Command: `gunicorn admin_render:application --bind 0.0.0.0:$PORT --workers 1 --threads 2 --timeout 120`
- Instance Type: Free; Auto-Deploy: Off; Health Check Path: `/healthz`.
- En modo demo, no claves de las bases ni otros secretos operativos. No introducir un medio de pago.
- `FARO_PANEL_MODE=demo` (también es el valor predeterminado si falta la variable).

El servicio arranca en modo cerrado aunque falten los ajustes de Access; únicamente
`GET /healthz` devuelve `{"status":"ok"}`. GET `/` y todas las API del panel deben dar 403
sin el secreto del gateway y un JWT correcto. Conservar la URL HTTPS asignada onrender.com.

## 3. Cloudflare Zero Trust Free

Crear un Worker **nuevo**, `faro-admin`, usando `cloudflare/faro-admin.mjs` como código
JavaScript de módulo. No editar faro-proxy ni faro-scheduler. El Worker sólo acepta una
invocación autenticada con Access (`ctx.access`) y reenvía el JWT; no verifica firmas ni
procesa oportunidades. Cloudflare Access debe insertarle `Cf-Access-Jwt-Assertion`.

En la configuración Access de este Worker: Protect this Worker behind Access > All traffic.
Autorizar explícitamente sólo el correo de la administradora. No proteger todos los Workers.
Confirmar team name y AUD de esa aplicación, no de otra. El origen público exacto será
similar a `https://faro-admin.faro-radar.workers.dev`.

Crear una clave aleatoria compartida **en la laptop**, que no se debe pegar en este chat:

```powershell
$proxySecret = (python -c "import secrets; print(secrets.token_urlsafe(48))")
Set-Clipboard -Value $proxySecret
```

Configurar en el Worker `FARO_RENDER_ORIGIN` con la URL exacta HTTPS de Render
(sin barra final) y `FARO_PROXY_SECRET` como Secret, usando la clave del portapapeles.
En Render, configurar:

| Variable | Valor |
| --- | --- |
| FARO_ACCESS_TEAM | Team name de Cloudflare, sin el dominio |
| FARO_ACCESS_AUD | AUD exacto de la aplicación Access |
| FARO_ACCESS_EMAIL | Correo autorizado, único |
| FARO_PUBLIC_ORIGIN | URL HTTPS exacta del Worker, sin barra final |
| FARO_PROXY_SECRET | La misma clave privada generada en el paso anterior |

Después de configurar ambos servicios, limpiar la variable y el portapapeles:

```powershell
Remove-Variable proxySecret
Set-Clipboard -Value " "
```

El backend exige firma RS256, emisor, audiencia, caducidad, correo y secreto de proxy.
No expone claves o datos a peticiones no autenticadas. Usar exclusivamente la URL del Worker.

## 4. Verificaciones antes de habilitar cualquier fuente real

- URL directa de Render `/`, `/admin.js`, `/api/resumen` y `/api/laboratorio/catalogo`: 403.
- Render `/healthz`: 200, sin datos.
- Ventana privada en la URL del Worker: Cloudflare pide autenticación; correo no autorizado no entra.
- Correo autorizado: panel DEMOSTRACIÓN, 5 empresas ficticias; catálogo y simulación funcionan.
- POST desde otro origen y rutas fuera de la lista: bloqueados.
- Medir CPU, respuesta y arranque en frío realmente en Render y Worker.
- Si no se recibe JWT, verificar la configuración; no relajar las comprobaciones para hacerlo funcionar.

## 5. Modo real preparado — NO activar todavía

Las migraciones de Supabase ya se aplicaron en los proyectos correctos, sin LOGIN:
- FARO: `20261219074053_faro_panel_clientes_rol_restringido`, rol `faro_panel_clientes_ro`.
- radar_faro: `20261219074115_faro_panel_radar_roles_restringidos`, rol `faro_panel_radar_ro`.
- El propietario técnico `faro_panel_candidatos_owner` permanece NOLOGIN siempre.
- Reutilizar el ZIP anterior `FARO_roles_restringidos_propuesta.zip` para fixtures y reversión;
  no ejecutar de nuevo las migraciones en Supabase.

La implementación de `admin_postgres.py` utiliza psycopg, columnas explícitas y
parámetros SQL. Cada lectura abre una conexión con TLS `verify-full`, puerto 5432,
transacción READ ONLY/REPEATABLE READ, verifica current_user, session_user, RLS y cierra
la conexión antes de devolver datos. El resumen limita clientes a 1.000 y alertas a
10.000 de los últimos 30 días; el Laboratorio conserva su tope de 5.000, páginas de
hasta 200 por id y caché de 5 minutos. Su única fuente de oportunidades es
`faro_panel.leer_candidatos`. El feedback figura como no habilitado.
El presupuesto de lectura es 40 segundos por operación y las consultas individuales
tienen plazo de hasta 15 segundos; no hay reintentos automáticos. La simulación
concurrente se rechaza (429) en lugar de saturar CPU. El presupuesto no equivale a
una garantía del tiempo total de respuesta en Render Free; medir con datos reales.

**Sólo después de autorizar la habilitación de los dos LOGIN**, crear contraseñas
al azar distintas de 43–128 caracteres URL-safe, diferentes al secreto de proxy.
No pegar contraseñas en el chat, la URL, los comandos de Git ni las capturas.
En Supabase Connect obtener el host de cada proyecto (Session pooler, puerto
5432; no usar el pooler de transacciones de puerto 6543). Descargar el certificado
CA de cada proyecto desde Database Settings. La aplicación deriva el usuario
exacto de cada host, sin posibilidad de usar postgres ni service_role. También
admite conexión directa a `db.<ref>.supabase.co` si la red dispone de IPv6; no
comprar el add-on IPv4. Guardar las CA como Secret Files en Render.

| Variable en Render | Valor previsto (sin secretos aquí) |
| --- | --- |
| FARO_PANEL_MODE | `demo` hasta terminar la preparación, luego `real` |
| FARO_CLIENTES_DB_HOST | Host del Session pooler de FARO, sin URL, puerto ni usuario |
| FARO_CLIENTES_DB_PASSWORD | Contraseña del rol `faro_panel_clientes_ro` |
| FARO_CLIENTES_DB_CA | Ruta de archivo CA, p. ej. `/etc/secrets/faro-clientes-ca.crt` |
| FARO_RADAR_DB_HOST | Host del Session pooler de radar_faro, sin URL, puerto ni usuario |
| FARO_RADAR_DB_PASSWORD | Contraseña distinta del rol `faro_panel_radar_ro` |
| FARO_RADAR_DB_CA | Ruta de archivo CA, p. ej. `/etc/secrets/faro-radar-ca.crt` |

**Fallos cerrados:** `real` sin configuración correcta, error de DB, identidad no
conservada por el pooler, certificado inválido o modo desconocido => HTTP 503 en
las rutas de datos correspondientes. Jamás se sustituye silenciosamente por demo.
No cambiar `sslmode`, roles ni comprobaciones para evitar un fallo.
`/healthz` continúa devolviendo estado genérico, no consulta ninguna base.
El botón de cierre de sesión local se oculta bajo Cloudflare Access; el usuario
cierra la sesión allí. No se crean claves, migraciones ni tablas aquí.

### Verificación antes del despliegue real

- Ejecutar los tests de la sección 1, incluidas las pruebas de conexión y modo real.
- Para reproducir el ensayo local integrado, descomprimir el ZIP anterior en
  `roles_faro`. En Linux con PostgreSQL 16+ (initdb, pg_ctl, psql), OpenSSL, Python,
  sin root y con psycopg instalado, ejecutar:
  `python tests_render/probar_postgres_local.py /ruta/a/roles_faro`.
  Puede configurarse `PG_BINDIR` si no están en PATH. Levanta dos clústeres temporales
  en loopback, crea roles con contraseñas de ensayo y un terminador TLS local
  (el tramo local puente-clúster no usa TLS), prueba WSGI/SQL y rechazo de hostname
  incorrecto, y borra todo. No usa ni alcanza hosts de producción.
- Desplegar primero con modo demo y verificar el mismo panel y Cloudflare.
- Con los dos LOGIN autorizados y las variables completas, verificar desde Render
  las conexiones por separado, TLS, identidad de sesión, RLS, latencia, paridad con
  el motor y que la vista original no sea accesible por el rol de aplicación.
- Sólo tras aprobar esas pruebas, cambiar `FARO_PANEL_MODE` a `real`; no activar
  envíos, reservas de cuotas, feedback ni workflows. Usar la misma URL protegida.
- Para volver inmediatamente al comportamiento anterior, cambiar a `demo` y
  desplegar manualmente; después, si se autoriza, retirar las contraseñas y
  deshabilitar LOGIN. No utilizar los scripts de rollback de esquema sin revisión.
- Auto-deploy debe permanecer Off. No fusionar main en esta etapa.

Documentación oficial consultada:
- https://render.com/docs/web-services
- https://render.com/docs/free
- https://developers.cloudflare.com/workers/configuration/cloudflare-access/
- https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/

- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://supabase.com/docs/guides/database/psql
- https://render.com/docs/configure-environment-variables

### Candidato: semáforo por informe

Mantener sin configurar `FARO_PANEL_VALORACIONES_INFORMES` (o en `0`) hasta aplicar y comprobar, en FARO, la migración de valoración por informe y la propuesta `faro_panel_valoraciones_informes_propuesto.sql` del PR #1 de faro-web. Tras autorización de despliegue, configurar exclusivamente `1` para habilitar la consulta agregada. Usa el rol PostgreSQL existente de clientes, solo `valor` y `respondida_at` con RLS. No consulta ni expone mensajes, clientes, token_hash o comentarios. No conceder acceso de escritura ni usar service_role. La valoración por oportunidad es independiente y queda sin cambios. La ventana de 30 días se basa en la primera respuesta; el conteo utiliza el último valor guardado. Cero respuestas válidas y fuente no disponible son estados diferentes. Si el módulo falla, el resto del resumen sigue operativo. Antes de activar, verificar el PR y los permisos con los tests aislados.

### Ficha del cliente de solo lectura

Con el mismo indicador `FARO_PANEL_VALORACIONES_INFORMES=1`, la ficha lee los
informes de cada cliente y sus valoraciones (máximo 20 informes por cliente,
1.000 en total por resumen, con aviso de vista parcial). Los totales y el
semáforo individual incluyen todo el historial conservado, no sólo las filas
visibles. Sólo los informes aceptados por SMTP se cuentan en el semáforo; los
informes sin respuesta no se consideran insatisfacción. No se confunde un
informe con una oportunidad. La pantalla distingue fallo de fuente y ausencia
de registros. El historial es opcional: si falla, el resumen previo sigue
funcionando. Se conserva la transacción de solo lectura y se comprueba RLS
de las dos tablas. El navegador nunca recibe RUT, mensaje_id, hashes ni tokens
de los informes; el comentario se inserta como texto.

Migración autorizada en FARO (no en radar_faro):
```sql
GRANT SELECT (mensaje_id,rut_cliente,numero,cantidad,plan,estado,creado_at,aceptado_at)
ON public.faro_informes TO faro_panel_clientes_ro;
CREATE POLICY faro_panel_lectura_informes ON public.faro_informes
FOR SELECT TO faro_panel_clientes_ro USING (true);
GRANT SELECT (mensaje_id,comentario,actualizada_at)
ON public.faro_valoracion_informes TO faro_panel_clientes_ro;
```

El permiso previo sobre valor y respondida_at y la política previa de
valoraciones respondidas se conservan. No se concede SELECT de tabla completa
ni escritura. No se requieren nuevos endpoints, cambios en Worker, planes,
clientes, credenciales o procesos de entrega.
