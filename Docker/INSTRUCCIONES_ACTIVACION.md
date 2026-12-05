# 🛡️ Guía Rápida de Activación: Servidor Keycloak en Docker (Cualquier PC)

Este documento detalla el procedimiento exacto para levantar el servidor de identidad **Keycloak** en cualquier computadora mañana usando Docker, garantizando persistencia total con **Aiven PostgreSQL**.

---

## 1. Requisitos Previos en la PC de Destino

1. Tener instalado y abierto **Docker Desktop** (asegúrate de que el icono en la barra de tareas esté en verde/activo).
2. Tener copiado o clonado este repositorio (`EsmeraldasResiliente_6B`).

---

## 2. Cómo Iniciar Keycloak (2 Métodos)

### Método A (Más Fácil - 1 Clic en Windows):
* Entra en la carpeta `docker` y haz doble clic sobre:
  ```text
  iniciar_keycloak.bat
  ```
  El script verificará Docker, descargará la imagen oficial de Keycloak (si es la primera vez), lo conectará a Aiven Cloud y abrirá automáticamente tu navegador en `http://localhost:8080`.

### Método B (Desde Terminal o PowerShell):
Abre una terminal en la carpeta `docker` y ejecuta:
```bash
docker compose up -d
```
Para ver los registros de arranque en tiempo real:
```bash
docker compose logs -f
```

---

## 3. Acceso a la Consola de Administración

* **URL Web:** [http://localhost:8080](http://localhost:8080)
* **Usuario Maestro:** `admin`
* **Contraseña:** configurada en Docker/.env (KEYCLOAK_ADMIN_PASSWORD)

---

## 4. ¿Por qué NO se pierden los datos si cambias de PC?

> [!NOTE]
> Todo lo que configures en Keycloak (el Realm `esmeraldas-resiliente`, los clientes de React/Django/Móvil, los roles y los usuarios) **no se guarda en el disco duro de la PC local**.
> Se almacena de forma instantánea y encriptada en la base de datos de **Aiven PostgreSQL en la Nube**.
> 
> Por lo tanto:
> * Puedes apagar la PC hoy.
> * Encender otra PC mañana en otro lugar.
> * Ejecutar `docker compose up -d` y **todos tus usuarios y configuraciones estarán exactamente igual**.
> 
> ✅ **ESTADO ACTUAL:** El Realm `esmeraldas-resiliente`, los 4 Roles (`ADMINISTRADOR`, `GESTOR`, `OPERADOR`, `DIGITALIZADOR`), los Clientes (`frontend-web` con Implicit & Standard Flow) y los 4 Usuarios ya están **CREADOS Y GUARDADOS EN AIVEN**. Por lo tanto, mañana al encender otra PC **NO necesitas crearlos de nuevo**, ya estarán disponibles automáticamente.

---

## 5. Configuración del Realm y Usuarios para la Demo del Hackathon (Referencia)

*(Solo como referencia en caso de que quieras auditar o ver los datos en la consola)*

### A. Crear Realm
* Menú superior izquierdo (debajo de "Keycloak") -> clic en **Master** -> **Create Realm**.
* **Realm name:** `esmeraldas-resiliente`
* Clic en **Create**.

### B. Crear Roles (Realm Roles)
En el menú izquierdo, ve a **Realm Roles** -> **Create Role**:
1. `GESTOR` *(Mando y Dirección COE)*
2. `OPERADOR` *(Consola de Situación y Despacho)*
3. `DIGITALIZADOR` *(Censo de campo móvil en zonas de riesgo)*
4. `INVITADO` *(Consulta ciudadana y reportes comunitarios)*

### C. Crear Clientes (Clients)
1. **Frontend Web (React):**
   * *Client ID:* `frontend-web`
   * *Client authentication:* `Off` (Público)
   * *Valid redirect URIs:* `http://localhost:5173/*` y `https://esmeraldasresiliente-6b.onrender.com/*`
   * *Web origins:* `*`
2. **Backend API (Django):**
   * *Client ID:* `backend-api`
   * *Client authentication:* `On`
3. **App Móvil (Flutter):**
   * *Client ID:* `mobile-app`
   * *Client authentication:* `Off`

### D. Crear los Usuarios Reales
En **Users** -> **Add user**:
* **Antonella Garcia Mendoza:**
  * *Username:* `antonella`
  * *Email:* `Antonella123@gmail.com`
  * *First Name:* `Antonella` | *Last Name:* `Garcia Mendoza`
  * Pestaña *Credentials*: Password `<definir contraseña segura>` -> Desactivar *Temporary*.
  * Pestaña *Role mapping*: Asignar rol `GESTOR`.
* **Axel Rosero Pulup:**
  * *Username:* `axel`
  * *Email:* `Axelrosero123@gmail.com`
  * *First Name:* `Axel` | *Last Name:* `Rosero Pulup`
  * Pestaña *Credentials*: Password `<definir contraseña segura>` -> Desactivar *Temporary*.
  * Pestaña *Role mapping*: Asignar rol `OPERADOR`.
* **Jomira Figueroa Chiriboga:**
  * *Username:* `jomira`
  * *Email:* `Jomira123@gmail.com`
  * *First Name:* `Jomira` | *Last Name:* `Figueroa Chiriboga`
  * Pestaña *Credentials*: Password `<definir contraseña segura>` -> Desactivar *Temporary*.
  * Pestaña *Role mapping*: Asignar rol `DIGITALIZADOR`.

---

## 6. Resolución de Problemas (Troubleshooting)

### Conflicto de Puerto 8080:
Si en Docker Desktop tienes otro contenedor usando el puerto 8080 (por ejemplo `sgim-migracion`):
1. Detén el otro contenedor desde la interfaz de Docker Desktop haciendo clic en el botón de Stop (cuadrado).
2. O bien, cambia la línea de puertos en `docker-compose.yml` de `"8080:8080"` a `"8081:8080"`, e ingresas a [http://localhost:8081](http://localhost:8081).

### Aviso "Docker Desktop - WSL not installed":
Si al abrir Docker Desktop en Windows aparece un mensaje que dice *"Windows Subsystem for Linux (WSL) is not installed"*:
1. Esto ocurre cuando la interfaz gráfica de Docker intenta arrancar antes de que el servicio de Windows WSL2 responda.
2. Abre PowerShell como Administrador y ejecuta:
   ```powershell
   wsl --update
   ```
3. Si el mensaje persiste, simplemente ejecuta en PowerShell:
   ```powershell
   wsl -d docker-desktop -e echo "WSL listo"
   ```
   Y luego abre Docker Desktop normalmente. El motor cargará de inmediato.

### Enlazar Keycloak a la Nube con Cloudflare Tunnel:
Para que la versión web en Render (`https://esmeraldasresiliente-6b.onrender.com`) pueda autenticarse con tu Keycloak local:
Abre una terminal CMD o PowerShell y ejecuta:
```bash
cloudflared tunnel --url http://localhost:8080
```
Copia la URL `https://xxxx.trycloudflare.com` que te genera y úsala para iniciar sesión.

### Cómo detener Keycloak:
Haz doble clic sobre `detener_keycloak.bat` o ejecuta:
```bash
docker compose down
```

