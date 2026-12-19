# Centro de Control FARO — despliegue privado de demostración

**Sólo desarrollo.** El servidor de Render no tiene modo real: usa los datos ficticios
existentes, el catálogo v4 fijado por el motor y la lógica del Laboratorio sin cambios.
No utiliza claves de Supabase, ticket ChileCompra, SMTP ni Resend. No se ejecuta SQL.
El panel local `admin_faro.py` conserva su configuración y no se expone directamente.

## 1. Pruebas y rama

Aplicar el parche adicional en el worktree `fap_panel_desarrollo`, sobre la rama
`feature/centro-control-faro`. Mantener `rubros_faro_v4.json` (copia ya verificada).
No añadir `__pycache__`, `.env`, credenciales ni los archivos de feedback pendientes.
No ejecutar `git add .`. La entrada de `.gitattributes` impide transformar bytes del catálogo.

En Windows, para verificar el código sin arrancar Gunicorn:

```powershell
python -m pip install "PyJWT[crypto]>=2.13,<3" "cryptography>=50.0,<51"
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
- No claves de las bases ni otros secretos operativos. No introducir un medio de pago.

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
Set-Clipboard -Value ""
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

El modo real requiere una etapa posterior con credenciales de lectura de alcance mínimo,
pruebas de seguridad desplegadas, revisión de presupuestos y decisión explícita de la usuaria.
No se suben cambios de motores, migraciones SQL ni feedback en esta etapa.

Documentación oficial consultada:
- https://render.com/docs/web-services
- https://render.com/docs/free
- https://developers.cloudflare.com/workers/configuration/cloudflare-access/
- https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/
