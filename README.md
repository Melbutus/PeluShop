# 🐶 PeluShop

Sistema de **reserva de turnos para una peluquería canina**: los clientes se registran, cargan a sus mascotas y reservan turnos; el administrador ve y gestiona todos los turnos desde un panel.

Proyecto de portafolio full-stack: **API REST en Python (FastAPI)** + **SQLite (local) / PostgreSQL (producción)** + **frontend en HTML, CSS y JavaScript puro** (sin frameworks).

🔗 **Demo online:** [pelushop.onrender.com](https://pelushop.onrender.com/login.html) · [Documentación de la API](https://pelushop.onrender.com/docs)

> El servidor gratuito se duerme tras 15 minutos sin uso, así que la primera carga puede tardar cerca de un minuto. Podés registrarte con cualquier email de prueba.

![Pantalla de login](capturas/login.png)
![Reserva de turnos](capturas/reserva.png)
![Panel de administración](capturas/admin.png)
![Documentación Swagger](capturas/swagger.png)

## Funcionalidades

**Cliente**
- Registro e inicio de sesión.
- Perfil propio (nombre y teléfono).
- Alta y baja de mascotas (nombre, raza y tamaño). La lista de razas se obtiene de una API externa.
- Reserva y cancelación de sus propios turnos.

**Administrador**
- Panel con todos los turnos, con el nombre del cliente, la mascota y el servicio.
- Cancelación de cualquier turno.
- Alta de servicios y de clientes (por ejemplo, alguien que llamó por teléfono).

## Reglas de negocio

- **Sin superposición:** dos turnos no pueden ocuparse el mismo horario (409). Un turno cancelado libera el horario.
- **Duración según el tamaño de la mascota:** la del servicio + 0 min (chico), 15 min (mediano) o 30 min (grande).
- **Horario de atención:** lunes a sábado, de 9:00 a 18:00. El turno completo debe terminar antes del cierre. Los domingos no se atiende.
- **Feriados nacionales:** no se reserva en feriados (consulta a una API externa; si esta no responde, se sigue aceptando turnos).
- **No se reserva en el pasado.**
- **Mascotas con historial:** "borrar" una mascota la desactiva (borrado lógico), así los turnos viejos conservan su nombre. No se puede borrar una mascota con turnos futuros sin cancelar.

## APIs externas

| API | Para qué | Cómo se maneja |
|---|---|---|
| [Dog CEO](https://dog.ceo/dog-api/) | Lista de razas de perros para el formulario de mascotas | Timeout, caché de 24 h y copia vieja si la API falla. El usuario siempre puede elegir "Mestizo / otra" |
| [ArgentinaDatos](https://argentinadatos.com/) | Feriados nacionales | Timeout, caché de 24 h; si no hay respuesta, no se bloquea la reserva |
| [Telegram Bot API](https://core.telegram.org/bots/api) | Aviso al dueño cuando se reserva o cancela un turno (opcional) | Se envía en segundo plano (`BackgroundTasks`); si falla, la reserva no se ve afectada |

## Seguridad

- Contraseñas con **hash Argon2** (nunca se guardan en texto plano).
- Autenticación con **JWT** (vencen a los 60 minutos) y **roles** (cliente / administrador). El rol se consulta en la base de datos en cada pedido, no se confía en el token.
- El registro público **nunca** crea administradores: se crean con un script local (`crear_admin.py`).
- Cada cliente solo accede a sus propios datos. Los recursos ajenos responden **404** (no 403) para no revelar que existen.
- Las credenciales viven en un archivo `.env` fuera del repositorio.
- En el frontend, las tablas se arman con `textContent` (no `innerHTML`) para evitar XSS.

## Tecnologías

- **Backend:** Python, FastAPI, SQLAlchemy, Pydantic, SQLite (local) / PostgreSQL (producción), PyJWT, pwdlib (Argon2), httpx.
- **Frontend:** HTML, CSS y JavaScript (`fetch`), sin librerías.
- **Tests:** pytest (18 pruebas sobre las reglas de negocio, la seguridad y la privacidad entre clientes).

## Cómo correrlo localmente

Requiere Python 3.10 o superior.

```bash
# 1. Clonar e ingresar
git clone https://github.com/Melbutus/PeluShop.git
cd PeluShop

# 2. Entorno virtual e instalación
python -m venv venv
source venv/Scripts/activate      # Git Bash en Windows (en Linux/Mac: source venv/bin/activate)
pip install -r requirements.txt

# 3. Variables de entorno
cp .env.example .env
# Editá .env y poné una SECRET_KEY larga y aleatoria. Para generar una:
# python -c "import secrets; print(secrets.token_hex(32))"

# 4. Levantar la API
uvicorn main:app --reload
```

- La API queda en `http://127.0.0.1:8000` y su documentación interactiva (Swagger) en `http://127.0.0.1:8000/docs`.
- **Crear el administrador** (con el servidor detenido o en otra terminal): `python crear_admin.py` (en Git Bash: `winpty python crear_admin.py`).
- **Frontend:** lo sirve la propia API. Entrá a `http://127.0.0.1:8000/login.html`.
- Como administrador, cargá al menos un servicio (por ejemplo desde `/docs`, ruta `POST /servicios`) para que los clientes puedan reservar.

### Tests

```bash
pytest -v
```

Los tests usan una base de datos en memoria y reemplazan las APIs externas por versiones falsas: no necesitan internet ni tocan tus datos.

### Avisos por Telegram (opcional)

1. Creá un bot con [@BotFather](https://t.me/BotFather) y copiá el token.
2. Escribile un mensaje a tu bot y obtené tu `chat_id`.
3. Agregá `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` al `.env`.
4. Como administrador, probá con `POST /telegram/prueba` desde `/docs`.

Si no se configura, la función queda desactivada sin afectar al resto.

##  Endpoints principales

| Método | Ruta | Acceso | Descripción |
|---|---|---|---|
| POST | `/registro` | Público | Crea una cuenta de cliente |
| POST | `/login` | Público | Devuelve un token JWT |
| GET | `/me` | Logueado | Datos del usuario actual |
| GET / PUT | `/mi-perfil` | Cliente | Ver y editar el perfil |
| GET | `/servicios` | Público | Lista de servicios |
| POST | `/servicios` | Admin | Crea un servicio |
| GET | `/razas` | Público | Razas de perros (API externa) |
| GET | `/feriados/{anio}` | Público | Feriados del año (API externa) |
| POST / GET | `/mascotas`, `/mis-mascotas` | Cliente | Alta y lista de las propias mascotas |
| DELETE | `/mascotas/{id}` | Cliente | Borrado lógico de una mascota propia |
| GET | `/mascotas` | Admin | Todas las mascotas |
| POST | `/turnos` | Logueado | Reserva un turno |
| GET | `/mis-turnos` | Cliente | Turnos propios |
| GET | `/turnos` | Admin | Todos los turnos |
| PUT | `/turnos/{id}/cancelar` | Cliente (propios) / Admin | Cancela un turno |

La lista completa está en `/docs`.

## Despliegue

- **Servidor:** [Render](https://render.com) (plan gratuito), con una sola app que sirve la API y el frontend.
- **Base de datos:** PostgreSQL en [Neon](https://neon.com).
- **Variables de entorno:** `SECRET_KEY` y `DATABASE_URL`. Si `DATABASE_URL` no está definida, usa SQLite local.
- Zona horaria de negocio: Argentina (el servidor corre en UTC, por eso las reglas de horario usan `America/Argentina/Buenos_Aires`).

##  Próximos pasos

- Migraciones de base de datos con Alembic.
- Separar `main.py` en módulos (modelos, esquemas, rutas, servicios).
- Mostrar al cliente los horarios libres de un día.
- Restringir CORS al dominio real en producción.

##  Notas de diseño

- El token JWT se guarda en `localStorage`: es simple para un proyecto de aprendizaje, pero es vulnerable si hay XSS. En producción convendría una cookie `HttpOnly`.
- `CORS` está abierto (`*`) para desarrollo.

---

Proyecto realizado por [Melanie](https://github.com/Melbutus) como parte de su portafolio.