# Desplegar PPM en una VPS

Esta guía lleva PPM a producción en un servidor propio con Docker. Está escrita para seguirse paso a paso, por una persona o por un agente. Todo lo de producción está en estos archivos:

| Archivo | Qué es |
|---|---|
| `docker-compose.prod.yml` | las piezas de producción: `db`, `migrate`, `usuario-api`, `api` y `web` |
| `web/Dockerfile` · `web/Caddyfile` | la web ya construida, servida por Caddy, que además saca el certificado HTTPS y reenvía `/api/…` a la API |
| `api/Dockerfile` | la API (FastAPI) |
| `deploy/.env.example` | la configuración que cambia entre servidores; se copia como `.env` |
| `deploy/respaldo.sh` | el respaldo diario de la base y de los adjuntos |

`docker-compose.yml` (sin `.prod`) es solo para desarrollo: tiene Mailpit, recarga en caliente y contraseñas de prueba. **Nunca se usa en el servidor.**

## Cómo queda

```
Internet ──443/80──▶ web (Caddy)
                      ├─ /          la web (archivos de Vite)
                      └─ /api/…  ──▶ api:8000 (FastAPI + importador diario de SUNAT)
                                       └──▶ db:5432 (PostgreSQL 18, volumen pgdata), como ppm_api
```

**Dos usuarios de PostgreSQL.** `ppm` es el dueño de las tablas: solo lo usan `migrate`, los respaldos y quien entra a mano. La API entra como `ppm_api`, que no es dueño ni superusuario: sin ponerse un rol no puede leer ninguna tabla, y solo puede ponerse `ppm_app` (cada persona, con seguridad por fila) o `ppm_admin` (el importador de SUNAT y Z1, que solo lee y escribe el tipo de cambio y no ve cuentas ni movimientos de nadie). Qué protege y qué no: un error en el código que se olvide de ponerse el rol falla en vez de ver todo, y quien llegara a usar la conexión de la API no podría cambiar las tablas, quitar la seguridad por fila, saltarse las reglas de la base (el cuadre, el cierre) ni hacerse pasar por el dueño. Pero sí podría leer y cambiar datos de personas, porque con `ppm_app` la API declara de quién es cada pedido (`app.user_id`). Por eso la contraseña de `ppm_api` se cuida igual que la del dueño. Cada uno tiene su contraseña en `.env`.

Solo Caddy publica puertos (80 y 443). La API y la base quedan dentro de la red de Docker. El proyecto se llama `ppm-prod` (`name:` en el compose), así nunca se mezcla con uno de desarrollo.

## 1. Lo que hace falta antes

- **Una VPS** con Ubuntu 24.04 LTS (o Debian 12), 2 GB de RAM y 20 GB de disco como mínimo. Construir la web necesita la memoria; con 1 GB, agrega swap (paso 2).
- **Un dominio o subdominio** (por ejemplo `ppm.ejemplo.com`) con un registro **A** que apunte a la IP de la VPS. Debe resolver **antes** de levantar: Caddy pide el certificado a Let's Encrypt al arrancar.
- **Un proveedor de correo SMTP** con STARTTLS en el puerto 587 (por ejemplo Brevo, Resend, Amazon SES o el SMTP de Google Workspace). Lo usa «Olvidé mi contraseña». La API no soporta SSL directo en el 465.
- **El correo del administrador**: quien verá Z1 (tipo de cambio).
- **Opcional, para «Continuar con Google»**: un cliente OAuth de Google (paso 1b). Sin él, PPM funciona igual y el botón no aparece.

### 1b. El cliente de Google (opcional)

En [Google Cloud Console](https://console.cloud.google.com), dentro de un proyecto, en **Google Auth Platform**:

1. **Branding**: nombre de la app `PPM`, tu correo de asistencia y, en dominios autorizados, el dominio de `PPM_DOMAIN`. El logo va después: exige verificar la marca (ver abajo).
2. **Audience**: tipo *Externo*. Mientras esté en *Testing* solo entran los correos de *Test users*; cuando funcione, *Publish app* (con solo nombre y correo no pide revisión).
3. **Data access**: solo `openid`, `.../auth/userinfo.email` y `.../auth/userinfo.profile`.
4. **Clients › Create client**: *Aplicación web*, sin orígenes de JavaScript, y en **URIs de redireccionamiento autorizados**, exactamente `https://TU-DOMINIO/api/auth/google/callback` (y, para probar en tu equipo, `http://localhost:5173/api/auth/google/callback`).
5. Copia el Client ID y el secreto (Google muestra el secreto una sola vez) a `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET` del `.env`.

**El logo (opcional): verificar la marca.** Para que se vea el logo de PPM al entrar con Google, Google revisa la app (unos días hábiles con estos permisos). Pide tres cosas:

1. **El dominio verificado** en [Search Console](https://search.google.com/search-console), con la misma cuenta de Google del proyecto: *Agregar propiedad › Dominio*, el dominio raíz (`ejemplo.com`, que cubre `ppm.ejemplo.com`), y el registro **TXT** que te da, en tu DNS. No lo borres después.
2. **La página de privacidad** de PPM ya en producción: `https://TU-DOMINIO/privacidad`. Pon `PRIVACY_EMAIL` en el `.env` para que muestre tu correo de contacto.
3. En **Branding**: el logo (cuadrado, 120×120 px, PNG: el de `web/public/icon-maskable-512.png` reducido), *página principal* `https://TU-DOMINIO`, *política de privacidad* `https://TU-DOMINIO/privacidad` y el dominio raíz en *dominios autorizados*. Luego, **Verification Center › Enviar a verificación**.

Para probar en tu equipo con la Google de verdad (sin ellas, el desarrollo usa una Google falsa en http://localhost:8099), pon en el `.env` del repo las dos de arriba y además `GOOGLE_AUTH_URL=https://accounts.google.com/o/oauth2/v2/auth` y `GOOGLE_TOKEN_URL=https://oauth2.googleapis.com/token`.

## 2. Preparar el servidor (una sola vez)

Como root:

```bash
apt update && apt upgrade -y
apt install -y git ufw

# Docker y su plugin compose, desde el repositorio oficial
curl -fsSL https://get.docker.com | sh

# Cortafuegos: solo SSH y web
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw allow 443/udp
ufw --force enable

# Solo si la VPS tiene 1 GB de RAM: 2 GB de swap
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
```

Comprueba con `docker compose version` (debe ser 2.24 o más nuevo).

## 3. Traer el código y configurarlo

```bash
git clone https://github.com/Dfunn1k/ppm.git /opt/ppm
cd /opt/ppm
cp deploy/.env.example .env
chmod 600 .env
openssl rand -hex 24      # úsalo como POSTGRES_PASSWORD
openssl rand -hex 24      # otra, para PPM_API_PASSWORD
nano .env                 # llena todo
```

| Variable | Qué poner |
|---|---|
| `PPM_DOMAIN` | el dominio, sin `https://` |
| `POSTGRES_PASSWORD` | la salida de `openssl rand -hex 24`. **Solo letras y números**: va dentro de una URL |
| `PPM_API_PASSWORD` | otra salida de `openssl rand -hex 24`, distinta: la contraseña de `ppm_api`. También solo letras y números |
| `SMTP_HOST` · `SMTP_PORT` · `SMTP_USER` · `SMTP_PASSWORD` | los datos del proveedor de correo (puerto 587) |
| `SMTP_STARTTLS` | `true` |
| `MAIL_FROM` | el remitente, de un dominio verificado en el proveedor: `PPM <no-responder@ejemplo.com>` |
| `ADMIN_EMAILS` | el o los correos de administrador, separados por coma |
| `GOOGLE_CLIENT_ID` · `GOOGLE_CLIENT_SECRET` | opcionales: el cliente de Google del paso 1b. Vacíos, no aparece «Continuar con Google» |
| `PRIVACY_EMAIL` | opcional: el correo de contacto de la página de privacidad (`/privacidad`). Es pública: mejor un alias que reenvíe a tu correo. Vacío, la página no muestra «Contacto» |

`.env` tiene secretos: no se sube a git (ya está en `.gitignore`) ni se copia a ningún otro lado.

## 4. Levantar

```bash
cd /opt/ppm
docker compose -f docker-compose.prod.yml up -d --build
```

En orden: arranca `db`; `migrate` aplica todas las migraciones y termina; `usuario-api` le pone a `ppm_api` la contraseña de `.env` y termina; arranca `api`; `web` construye la app y pide el certificado.

Para no escribir `-f docker-compose.prod.yml` cada vez, en esa sesión:

```bash
export COMPOSE_FILE=docker-compose.prod.yml
```

El resto de la guía lo asume.

## 5. Comprobar que funciona

```bash
docker compose ps -a                      # db (healthy), api y web «Up»; migrate y usuario-api «Exited (0)»
docker compose logs migrate               # «Applied: 0001_base.sql» … hasta la última
curl -s https://ppm.ejemplo.com/api/health   # tu dominio: {"status":"ok","postgres":"18.x"}
```

Luego, en el navegador:

1. Abre `https://ppm.ejemplo.com`: sale «Iniciar sesión» con el refrán.
2. Crea una cuenta con el correo de `ADMIN_EMAILS` y pasa los 3 pasos.
3. En **Más** debe aparecer **Tipo de cambio**, con el dólar de SUNAT de hoy. El importador trae el tipo al arrancar y luego todos los días a las 09:00 de Lima.
4. Cierra sesión y prueba «¿Olvidaste tu contraseña?»: el correo debe llegar. Si no llega, mira `docker compose logs api`.

## 6. Respaldos (obligatorio)

`deploy/respaldo.sh` hace un `pg_dump` comprimido de la base y un `.tar.gz` de los adjuntos (los extractos importados, en el volumen `filestore`) en `/var/backups/ppm`, y guarda los últimos 14 días. Los dos van juntos: una ficha de adjunto en la base sin su archivo no sirve. Prográmalo con cron (como root):

```bash
crontab -e
# cada día a las 04:15 (hora del servidor)
15 4 * * * /opt/ppm/deploy/respaldo.sh >> /var/log/ppm-respaldo.log 2>&1
```

Pruébalo una vez a mano: `/opt/ppm/deploy/respaldo.sh`.

**Copia los respaldos fuera de la VPS.** Si el servidor se pierde, se pierden con él. Cualquier destino sirve: `rclone` a un bucket o `rsync` a otra máquina.

### Restaurar

```bash
cd /opt/ppm
docker compose stop api web
docker compose exec -T db pg_restore -U ppm -d ppm --clean --if-exists < /var/backups/ppm/ppm-AAAA-MM-DD_HHMM.dump
docker compose run --rm --no-deps -T api sh -c 'rm -rf /var/lib/ppm/filestore && tar xzf - -C /var/lib/ppm' \
  < /var/backups/ppm/ppm-adjuntos-AAAA-MM-DD_HHMM.tar.gz      # los adjuntos del mismo día
docker compose start api web
```

En un servidor nuevo, primero levanta todo (paso 4) para que existan la base y sus roles. Después restaura.

## 7. Actualizar a una versión nueva

Con el acceso del apartado 7a preparado, `.github/workflows/deploy.yml` actualiza producción después
de cada merge a `main`. Se activa al terminar API, Web o Versión, pero solo despliega cuando **los
tres workflows de push aprobaron el mismo SHA** y ese SHA sigue siendo el HEAD de `main`. Las pruebas
corren en cada push a `main`, incluso si el cambio solo toca documentación o despliegue.

El workflow usa una llave SSH dedicada para ejecutar `deploy/release.py` en la VPS: comprueba `main`
limpio y el SHA, respalda y valida base y adjuntos, etiqueta las imágenes anteriores, avanza con
fast-forward al SHA aprobado, construye solo el compose de producción, aplica las migraciones con
`dbmate up` en orden y comprueba contenedores, HTTPS, assets, migraciones y fuentes de la API. Actions
comprueba además `/api/health` desde fuera de la VPS. No restaura datos automáticamente ante un fallo.

Solo hay un despliegue a la vez y un merge nuevo no cancela una migración en curso. Un SHA que ya está
desplegado solo vuelve a comprobar salud. Si `main` avanzó antes del preflight, se detiene y espera al
CI del nuevo HEAD. Los eventos tempranos, cuando todavía faltan pruebas, muestran el motivo en el
resumen y omiten el job de producción. El reintento manual es **Actions › Despliegue › Run workflow**
en `main`; exige los mismos tres resultados de CI.

Los logs completos y el registro con SHA anterior, candidato y respaldos quedan en
`/home/ubuntu/.cache/ppm-desplegar/`; Actions conserva su log 14 días. Un fallo de CI impide el
despliegue. Un fallo posterior deja el registro en la etapa correspondiente y exige revisar el log
y las migraciones antes de decidir una reversión.

Para actualizar a mano (alternativa al workflow):

```bash
cd /opt/ppm
/opt/ppm/deploy/respaldo.sh                     # primero, un respaldo
git pull --ff-only
docker compose up -d --build                    # migrate aplica solo las migraciones nuevas
docker compose ps && curl -s https://ppm.ejemplo.com/api/health   # tu dominio
```

Las migraciones solo avanzan. Nunca se edita una que ya está en `main`, así que actualizar es seguro.

**Una sola vez, en un servidor que se desplegó antes de `ppm_api`:** antes del `docker compose up`, agrega a `.env` la línea `PPM_API_PASSWORD=` con la salida de `openssl rand -hex 24`. Sin ella, Docker Compose se detiene con «Falta PPM_API_PASSWORD en .env» y no cambia nada.

Si una actualización falla:

1. Vuelve al commit anterior: `git checkout <commit>` y luego `docker compose up -d --build`.
2. Si la migración nueva ya cambió datos, restaura el respaldo del paso 1.

### 7a. Preparar el acceso de GitHub Actions (una sola vez)

El destino es el servidor existente, `ubuntu@ppm.danychavezdev.com`, puerto 22. No se copia `.env` a
GitHub. Solo hace falta un secreto de Actions, `PPM_DEPLOY_SSH_KEY`.

1. Como `ubuntu`, desde una copia revisada de este repositorio, ejecuta:

   ```bash
   python3 deploy/install_ssh.py
   ```

   Crea `~/.ssh/ppm_github_actions` (privada, permisos 600), instala el receptor y un script de
   arranque en `~/.local/lib/ppm-deploy/` y agrega su llave pública a `authorized_keys` conservando
   las demás. La llave lleva `restrict` y un comando forzado: solo acepta `check` o `deploy` seguido
   de un SHA completo; no permite una shell, puertos reenviados, agente SSH ni terminal. Ejecutarlo
   otra vez conserva la misma llave. El primer despliegue usa el script instalado si el checkout
   aún no trae `deploy/release.py`; los siguientes usan el script del repo ya desplegado.

2. En **Settings › Secrets and variables › Actions › New repository secret**, crea
   `PPM_DEPLOY_SSH_KEY` con el contenido completo de `~/.ssh/ppm_github_actions`. Usa esta llave
   dedicada, nunca la llave personal ni la de acceso de la VPS a GitHub. No la subas al repo ni la
   pegues en chats. El workflow usa el entorno `production`; para despliegue sin intervención,
   ese entorno debe permitir despliegues desde `main` sin aprobación manual.

3. `deploy/known_hosts` fija la llave pública Ed25519 de **esta** VPS, obtenida de
   `/etc/ssh/ssh_host_ed25519_key.pub`. Si cambia el servidor o su llave, verifica la nueva por la
   consola del servidor y actualiza ese archivo por PR. Nunca desactives la verificación del host.

4. Como `ubuntu` en la VPS, comprueba el acceso restringido sin desplegar:

   ```bash
   ssh -i ~/.ssh/ppm_github_actions -o IdentitiesOnly=yes -o BatchMode=yes \
     -o StrictHostKeyChecking=yes -o UserKnownHostsFile=deploy/known_hosts \
     ubuntu@ppm.danychavezdev.com check
   ```

Tras guardar el secreto y hacer merge del PR, el CI de ese merge activa el primer despliegue.
Si alguna vez cambia `deploy/ssh_entrypoint.py`, vuelve a ejecutar el instalador después de revisar
el cambio para actualizar el comando instalado; la llave no cambia.

## 8. Operar

| Para | Comando |
|---|---|
| Ver qué corre | `docker compose ps` |
| Logs | `docker compose logs -f api` (o `web`, `db`) |
| Reiniciar la API | `docker compose restart api` |
| Cambiar algo de `.env` | editar `.env` y `docker compose up -d` (recrea lo que cambió) |
| Cambiar la contraseña de `ppm_api` | editar `PPM_API_PASSWORD` en `.env` y `docker compose up -d`: `usuario-api` la pone y la API se recrea con ella |
| Entrar a la base | `docker compose exec db psql -U ppm -d ppm` |
| Espacio de Docker | `docker system df`; limpiar imágenes viejas con `docker image prune` |

El importador de SUNAT escribe en los logs de `api` solo cuando falla («Importador de SUNAT, intento N de 6…»). Si SUNAT no responde, reintenta 5 veces cada 30 minutos. Si falla todo, se sigue usando el último tipo. El administrador puede cargarlo a mano o usar «Traer de SUNAT ahora» en Z1.

### Claude en PPM (conector MCP)

PPM trae un conector para Claude en `https://<tu dominio>/api/mcp`. Para usarlo, en Claude
(claude.ai, el celular o Desktop): Ajustes › Conectores › Agregar conector personalizado, pega esa
dirección y pulsa Conectar; PPM te pregunta «¿Dejas que Claude entre a tu PPM?». En Claude Code:
`claude mcp add --transport http ppm https://<tu dominio>/api/mcp`. La misma dirección está en
Mi cuenta › Apps conectadas, con el botón Copiar.

Claude descubre al portero OAuth en la raíz del dominio (`/.well-known/oauth-authorization-server`
y `/.well-known/oauth-protected-resource/api/mcp`), así que el proxy manda `/.well-known/oauth-*` a
la API tal cual, sin quitarle nada (`web/Caddyfile` y `deploy/proxy/ppm.caddy`). No pide variables
nuevas: usa `APP_URL`. Para cortar el acceso de todas las apps a la vez: «Cerrar sesión en todos
lados» en Mi cuenta.

## Lo que nunca se hace

- **`docker compose down -v`**: el `-v` borra los volúmenes `pgdata` y `filestore`, es decir, **todos los datos y los adjuntos**. Para detener, `docker compose down` (sin `-v`) o `stop`.
- Publicar el puerto 5432 de la base o el 8000 de la API.
- Usar `docker-compose.yml` (el de desarrollo) en el servidor.
- Editar una migración que ya está en `main` o tocar la base a mano para «arreglar» datos sin respaldo.
- Levantar la API con más de un proceso (`--workers`): el importador de SUNAT corre dentro de ella.
- Poner `COOKIE_SECURE=false`: sin HTTPS, la cookie de sesión no debe viajar.
- Conectar la API como `ppm` (el dueño): perdería la protección de `ppm_api`.

## 9. Monitoreo (UptimeRobot)

Un servicio de afuera consulta `/api/health` cada 5 minutos y te avisa si deja de responder. `/api/health` responde `200` con `{"status":"ok",…}` solo si la API está viva **y** llega a la base; si la base no responde, devuelve `500`. Responde a `GET` y a `HEAD`. Tiene que ser de afuera: un monitor en la misma VPS se cae con ella.

Dos detalles de UptimeRobot que importan:

- **Cuenta como arriba cualquier respuesta entre 200 y 399**, también una redirección. Por eso la URL va siempre con `https://`: con `http://`, Caddy responde con una redirección (308) aunque la API esté caída, y el monitor nunca avisaría.
- **Por defecto consulta con `HEAD`.** `/api/health` lo atiende, pero `GET` es lo más directo: es lo que hace un navegador y devuelve el cuerpo con `"status":"ok"`.

Pasos:

1. Crea una cuenta en [uptimerobot.com](https://uptimerobot.com) y confirma tu correo. Para uso personal alcanza el plan gratis (revisa sus condiciones en su página de precios).
2. **New monitor**:
   - Si tu plan ofrece el tipo **Keyword**, úsalo: URL `https://ppm.ejemplo.com/api/health` (tu dominio), palabra `"status":"ok"` y que avise cuando **no** aparezca. Es lo más estricto: solo cuenta como arriba si la API dice que llega a la base.
   - Si no, tipo **HTTP(s)**, con la misma URL. En **Advanced Settings**, elige el método **GET**.
   - **Intervalo:** 5 minutos.
3. En los contactos de alerta, deja tu correo (y la app de UptimeRobot o Telegram, si quieres el aviso en el celular).
4. Pruébalo: `docker compose stop api`, espera el aviso (unos 5 a 10 minutos) y vuelve con `docker compose start api`. Debe llegar un segundo aviso de que volvió.


## Proxy de entrada compartido (activación coordinada)

El modo predeterminado sigue siendo `standalone`: el Caddy de PPM sirve web,
API y TLS. Fusionar este cambio no transfiere por sí solo los puertos públicos.
Para compartir la VPS, prepara primero el proyecto de infraestructura separado
`/opt/proxy-entrada`, sus certificados y la reversión. Luego activa en `.env`:

```dotenv
PPM_WEB_TARGET=static
PPM_BIND_ADDRESS=127.0.0.1
PPM_HTTP_PORT=18080
PPM_HTTPS_PORT=18443
PPM_INGRESS_NETWORK=ppm-ingress
```

`web` pasa a ser nginx sin privilegios, solo para archivos de Vite. No tiene
TLS ni proxy de API. El Caddy compartido se conecta a la red externa
`ppm-ingress`, creada por este compose, y dirige `/api/*` a `ppm-api:8000`
quitando `/api`, y el resto a `ppm-web:80`. Ningún puerto de API o base se
publica. La base no pertenece a la red de entrada. La web tiene raíz de solo
lectura y tmpfs; sus archivos quedan dentro de la imagen y cada despliegue
recrea esa imagen sin copiar artefactos a directorios mutables compartidos.
La API conserva su red normal para PostgreSQL y sus conexiones salientes.
El proxy debe preservar las cabeceras de seguridad del Caddyfile de PPM.

Los mapeos de loopback se conservan para diagnóstico/compatibilidad; en modo
static, solo el puerto HTTP tiene servicio. El proxy utiliza DNS Docker,
no direcciones IP de contenedores. Las dos aplicaciones usan redes de entrada
distintas y el proxy no monta el socket de Docker ni los datos de las apps.

Transición: respaldar y validar; guardar copia privada de `.env`; cambiar las
variables; recrear solo `web`; iniciar el proxy; comprobar HTTPS, API, assets,
rutas SPA, caché y Fábrica. La base y la API no necesitan reiniciarse por el
cambio de servidor estático, pero la primera adopción de la red sí requiere
recrear la API. Programar una breve ventana. No usar `down` ni borrar volúmenes.
El despliegue automático sigue leyendo las mismas variables de `.env`.

Reversión de infraestructura: parar el proxy, restaurar las variables previas,
recrear `web` con `PPM_WEB_TARGET=standalone`. Conservar los volúmenes
`caddy_data`/`caddy_config`, también en modo compartido, para mantener la
reversión. No ejecutar dos administradores de certificados para el mismo
servicio a la vez. La reversión de código/datos sigue la sección existente.

El bloque de PPM del proxy que manda es `deploy/proxy/ppm.caddy`: un cambio se
hace primero ahí, en un PR (el CI lo prueba con `deploy/probar_proxy.py`), y
después se copia al servidor. Si la copia del servidor difiere, se corrige el
servidor, no el repo.

El Caddy compartido tiene su propio ciclo de cambios; actualizar PPM no lo
recrea. Sus certificados deben respaldarse de forma privada. Hay un solo
punto de entrada en una sola VPS: esta configuración no constituye alta
disponibilidad ni evita una caída del servidor completo.

### Paso a paso en la VPS

Todo como root o con `sudo`, con `export COMPOSE_FILE=docker-compose.prod.yml` en `/opt/ppm`. Los
pasos 1 a 4 no tocan nada de lo que está funcionando; la caída empieza en el paso 5 y dura lo que
tarda el proxy en arrancar (segundos si copiaste los certificados en el paso 4).

**1. Comprobar la red de entrada.** La crea el compose de PPM desde la 0.55.0, con la API adentro:

```bash
docker network inspect ppm-ingress --format '{{range .Containers}}{{.Name}} {{end}}'
# debe listar ppm-prod-api-1 y ppm-prod-web-1
```

**2. Respaldo y copia de `.env`.**

```bash
/opt/ppm/deploy/respaldo.sh
cp /opt/ppm/.env /root/ppm.env.antes-del-proxy && chmod 600 /root/ppm.env.antes-del-proxy
```

**3. Armar el proyecto del proxy.** Tres archivos en `/opt/proxy-entrada`:

```bash
mkdir -p /opt/proxy-entrada/sitios
cp /opt/ppm/deploy/proxy/ppm.caddy /opt/proxy-entrada/sitios/ppm.caddy
```

`/opt/proxy-entrada/Caddyfile`:

```caddyfile
import sitios/*.caddy
```

`/opt/proxy-entrada/sitios/fabrica.caddy` (con el dominio de Fábrica y la dirección y el puerto del
puente privado donde escucha su servicio de systemd):

```caddyfile
fabrica.TU-DOMINIO {
    reverse_proxy DIRECCION-DEL-PUENTE:PUERTO
}
```

`/opt/proxy-entrada/compose.yml`:

```yaml
name: proxy-entrada
services:
  caddy:
    image: caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
      - "443:443/udp"
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - ./sitios:/etc/caddy/sitios:ro
      - caddy_data:/data          # los certificados: van en el respaldo privado
      - caddy_config:/config
    networks:
      - ppm-ingress               # llega a ppm-web y ppm-api por su nombre
      - salida                    # Let's Encrypt y Fábrica
    security_opt:
      - no-new-privileges:true
    logging:
      driver: json-file
      options: { max-size: 10m, max-file: "3" }
networks:
  ppm-ingress:
    external: true                # la crea el compose de PPM; el proxy solo se une
  salida: {}
volumes:
  caddy_data:
  caddy_config:
```

Validar antes de seguir (no levanta nada):

```bash
cd /opt/proxy-entrada
docker compose config -q
docker run --rm -v /opt/proxy-entrada:/etc/caddy:ro caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0 \
  caddy validate --config /etc/caddy/Caddyfile
docker compose create             # crea los volúmenes del proxy, sin arrancarlo
```

**4. Llevar los certificados (opcional, recomendado).** Así el proxy no los pide de nuevo y la caída
es de segundos. Copia el almacén de Caddy de PPM al del proxy; el de PPM queda intacto para volver:

```bash
docker run --rm -v ppm-prod_caddy_data:/de:ro -v proxy-entrada_caddy_data:/a alpine \
  sh -c 'mkdir -p /a/caddy && cp -a /de/caddy/. /a/caddy/'
```

**5. El cambio (empieza la caída).** Agrega a `/opt/ppm/.env` las cinco líneas de arriba
(`PPM_WEB_TARGET=static` y las demás) y recrea solo la web: deja libres el 80 y el 443.

```bash
cd /opt/ppm
docker compose up -d --build web
docker compose ps web             # nginx, en 127.0.0.1:18080
cd /opt/proxy-entrada
docker compose up -d
docker compose logs --tail 50 caddy   # sin errores de certificado
```

**6. Comprobar.**

```bash
curl -s https://ppm.danychavezdev.com/api/health        # {"status":"ok", ...}
curl -sI https://ppm.danychavezdev.com/inicio | head -1  # 200: las rutas de la app
python3 /opt/ppm/deploy/release.py check                  # la misma revisión del despliegue automático
```

Abre PPM en el navegador y en el celular, entra y registra algo de prueba; abre Fábrica por su
dominio. Si todo va bien, termina la caída. Agrega `/opt/proxy-entrada` (sobre todo el volumen
`proxy-entrada_caddy_data`) al respaldo privado.

**Si algo falla (volver atrás).**

```bash
cd /opt/proxy-entrada && docker compose stop
cp /root/ppm.env.antes-del-proxy /opt/ppm/.env
cd /opt/ppm && docker compose up -d --build web   # vuelve el Caddy de PPM, con sus certificados
```

Mientras PPM esté en modo compartido, nunca levantes el Caddy de PPM y el proxy a la vez: los dos
pedirían el 80 y el 443.
