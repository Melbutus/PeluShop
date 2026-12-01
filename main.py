import logging
import os
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Literal, Optional

import httpx
import jwt
from jwt.exceptions import InvalidTokenError
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pwdlib import PasswordHash
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, ForeignKey, Boolean, true
from sqlalchemy.orm import declarative_base, sessionmaker, Session, relationship

# =====================================================
# 1. CONFIGURACIÓN DE SEGURIDAD
# =====================================================
load_dotenv()
SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError("Falta SECRET_KEY en el archivo .env")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60

password_hash = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")


def obtener_password_hash(password: str) -> str:
    return password_hash.hash(password)


def verificar_password(plain_password: str, hashed_password: str) -> bool:
    return password_hash.verify(plain_password, hashed_password)


def crear_token_acceso(data: dict) -> str:
    to_encode = data.copy()
    to_encode["exp"] = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


# =====================================================
# 2. BASE DE DATOS
# =====================================================
# En tu PC usa SQLite; en producción se define DATABASE_URL (PostgreSQL) como variable de entorno
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./pelushop.db")
# Algunos proveedores entregan la URL como "postgres://", y SQLAlchemy pide "postgresql://"
if SQLALCHEMY_DATABASE_URL.startswith("postgres://"):
    SQLALCHEMY_DATABASE_URL = SQLALCHEMY_DATABASE_URL.replace("postgres://", "postgresql://", 1)

if SQLALCHEMY_DATABASE_URL.startswith("sqlite"):
    engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
else:
    # pool_pre_ping: si la base "se durmió" (plan gratuito), reconecta en vez de fallar
    engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)

# El servidor en la nube trabaja en UTC; el negocio, en hora argentina
ZONA_NEGOCIO = ZoneInfo("America/Argentina/Buenos_Aires")


def ahora_local() -> datetime:
    """Hora actual de la peluquería, sin zona (para comparar con los turnos guardados)."""
    return datetime.now(ZONA_NEGOCIO).replace(tzinfo=None)
Base = declarative_base()


# =====================================================
# 3. MODELOS (tablas)
# =====================================================
class Servicio(Base):
    __tablename__ = "servicios"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, index=True)
    precio = Column(Float)
    duracion_minutos = Column(Integer)


class Cliente(Base):
    __tablename__ = "clientes"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, index=True)
    telefono = Column(String)
    email = Column(String, index=True)
    # Puede ser NULL: clientes cargados a mano por el admin (ej: llamaron por teléfono)
    usuario_id = Column(Integer, ForeignKey("usuarios.id"), nullable=True, unique=True)


class Turno(Base):
    __tablename__ = "turnos"
    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    servicio_id = Column(Integer, ForeignKey("servicios.id"), nullable=False)
    mascota_id = Column(Integer, ForeignKey("mascotas.id"), nullable=True)  # NULL en los turnos viejos
    inicio = Column(DateTime, nullable=False, index=True)
    fin = Column(DateTime, nullable=False)
    estado = Column(String, default="reservado")  # "reservado" o "cancelado"
    mascota = relationship("Mascota")

    @property
    def mascota_nombre(self):
        return self.mascota.nombre if self.mascota else None


class Mascota(Base):
    __tablename__ = "mascotas"
    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String, nullable=False)
    raza = Column(String, nullable=False)
    tamano = Column(String, nullable=False)  # "chico", "mediano" o "grande"
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    # "Borrar" una mascota la desactiva: los turnos viejos conservan su nombre
    activa = Column(Boolean, nullable=False, default=True, server_default=true())


class Usuario(Base):
    __tablename__ = "usuarios"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True)
    hashed_password = Column(String)  # Nunca guardamos la contraseña real
    es_admin = Column(Boolean, default=False)


# Crear las tablas (siempre después de definir todos los modelos)
Base.metadata.create_all(bind=engine)


# =====================================================
# 4. ESQUEMAS (Pydantic): lo que la API recibe y devuelve
# =====================================================
class ServicioCrear(BaseModel):
    nombre: str
    precio: float
    duracion_minutos: int


class ServicioRespuesta(ServicioCrear):
    id: int
    model_config = {"from_attributes": True}


class ClienteCrear(BaseModel):
    nombre: str
    telefono: str
    email: str


class ClienteRespuesta(ClienteCrear):
    id: int
    model_config = {"from_attributes": True}


class PerfilActualizar(BaseModel):
    nombre: str = Field(min_length=1)
    telefono: str


class TurnoCrear(BaseModel):
    servicio_id: int
    mascota_id: int
    inicio: datetime
    cliente_id: Optional[int] = None  # Solo lo usa el admin; un cliente reserva siempre para sí mismo


class TurnoRespuesta(BaseModel):
    id: int
    cliente_id: int
    servicio_id: int
    mascota_id: Optional[int] = None
    mascota_nombre: Optional[str] = None
    inicio: datetime
    fin: datetime
    estado: str
    model_config = {"from_attributes": True}


class MascotaCrear(BaseModel):
    nombre: str = Field(min_length=1)
    raza: str = Field(min_length=1)
    tamano: Literal["chico", "mediano", "grande"]


class MascotaRespuesta(MascotaCrear):
    id: int
    cliente_id: int
    activa: bool = True
    model_config = {"from_attributes": True}


class UsuarioCrear(BaseModel):
    email: str
    password: str = Field(min_length=8)


class UsuarioRespuesta(BaseModel):
    id: int
    email: str
    es_admin: bool
    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    token_type: str


# =====================================================
# 5. CONEXIÓN A LA BD Y FUNCIONES DE PROTECCIÓN
# =====================================================
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_usuario_actual(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    error_credenciales = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido o vencido",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email = payload.get("sub")
    except InvalidTokenError:
        raise error_credenciales
    if email is None:
        raise error_credenciales
    usuario = db.query(Usuario).filter(Usuario.email == email).first()
    if usuario is None:
        raise error_credenciales
    return usuario


def solo_admin(usuario: Usuario = Depends(get_usuario_actual)):
    if not usuario.es_admin:
        raise HTTPException(status_code=403, detail="Se necesita rol de administrador")
    return usuario


def get_cliente_actual(usuario: Usuario = Depends(get_usuario_actual), db: Session = Depends(get_db)):
    cliente = db.query(Cliente).filter(Cliente.usuario_id == usuario.id).first()
    if cliente is None:
        raise HTTPException(status_code=404, detail="Este usuario no tiene perfil de cliente")
    return cliente


# =====================================================
# 6. REGLAS DEL NEGOCIO (se cambian acá)
# =====================================================
HORA_APERTURA = 9                 # 9:00
HORA_CIERRE = 18                  # 18:00 (el turno tiene que terminar antes)
DIAS_ATENCION = {0, 1, 2, 3, 4, 5}  # 0 = lunes ... 5 = sábado, 6 = domingo (cerrado)
EXTRA_MINUTOS_POR_TAMANO = {"chico": 0, "mediano": 15, "grande": 30}


# =====================================================
# 7. API EXTERNA: RAZAS DE PERROS (Dog CEO)
# =====================================================
DOG_API_URL = "https://dog.ceo/api/breeds/list/all"
CACHE_RAZAS_HORAS = 24
_cache_razas = {"datos": None, "expira": None}


def obtener_razas() -> list[str]:
    """Lista de razas desde Dog CEO, guardada en memoria para no consultarla en cada pedido."""
    ahora = datetime.now()
    if _cache_razas["datos"] is not None and _cache_razas["expira"] > ahora:
        return _cache_razas["datos"]

    try:
        respuesta = httpx.get(DOG_API_URL, timeout=5.0)
        respuesta.raise_for_status()
        crudo = respuesta.json()["message"]
        if not isinstance(crudo, dict):
            raise ValueError("Formato inesperado")
    except (httpx.HTTPError, ValueError, KeyError):
        # Si la API externa falla pero ya teníamos una copia, usamos la anterior
        if _cache_razas["datos"] is not None:
            return _cache_razas["datos"]
        raise HTTPException(
            status_code=503,
            detail="No se pudo consultar el servicio de razas. Probá más tarde.",
        )

    # La API devuelve {"hound": ["afghan", "basset"], "terrier": []}.
    # Lo convertimos en nombres legibles: "Afghan Hound", "Basset Hound", "Terrier"
    razas = []
    for raza, subrazas in crudo.items():
        if subrazas:
            razas.extend(f"{sub} {raza}".title() for sub in subrazas)
        else:
            razas.append(raza.title())
    razas.sort()

    _cache_razas["datos"] = razas
    _cache_razas["expira"] = ahora + timedelta(hours=CACHE_RAZAS_HORAS)
    return razas


# =====================================================
# 7b. API EXTERNA: FERIADOS DE ARGENTINA (ArgentinaDatos)
# =====================================================
logger = logging.getLogger("pelushop")

FERIADOS_API_URL = "https://api.argentinadatos.com/v1/feriados/{anio}"
CACHE_FERIADOS_HORAS = 24
_cache_feriados: dict[int, dict] = {}  # {anio: {"datos": {date: nombre}, "expira": datetime}}


def obtener_feriados(anio: int) -> Optional[dict[date, str]]:
    """Devuelve {fecha: nombre} de los feriados del año, o None si no se pudo saber.

    A diferencia de las razas, acá NO devolvemos error 503 si la API falla:
    preferimos seguir aceptando turnos antes que dejar el negocio sin reservas.
    """
    ahora = datetime.now()
    en_cache = _cache_feriados.get(anio)
    if en_cache and en_cache["expira"] > ahora:
        return en_cache["datos"]

    try:
        respuesta = httpx.get(FERIADOS_API_URL.format(anio=anio), timeout=5.0)
        respuesta.raise_for_status()
        crudo = respuesta.json()
        if not isinstance(crudo, list):
            raise ValueError("Formato inesperado")
        datos = {}
        for item in crudo:
            datos[date.fromisoformat(item["fecha"])] = item.get("nombre", "Feriado")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        logger.warning("No se pudo consultar la API de feriados (año %s)", anio)
        # Si ya teníamos una copia vieja, la usamos igual
        return en_cache["datos"] if en_cache else None

    _cache_feriados[anio] = {"datos": datos, "expira": ahora + timedelta(hours=CACHE_FERIADOS_HORAS)}
    return datos


# =====================================================
# 7c. API EXTERNA: AVISOS POR TELEGRAM (Bot API)
# =====================================================
# Las credenciales viven en el .env, nunca en el código ni en GitHub.
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
TELEGRAM_URL = "https://api.telegram.org/bot{token}/sendMessage"


def enviar_telegram(texto: str) -> bool:
    """Manda un mensaje al dueño. Nunca lanza error: un aviso que falla no debe romper un turno."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return False  # Telegram no está configurado: la función es opcional
    try:
        respuesta = httpx.post(
            TELEGRAM_URL.format(token=TELEGRAM_BOT_TOKEN),
            json={"chat_id": TELEGRAM_CHAT_ID, "text": texto},  # texto plano: sin formato, sin inyección
            timeout=5.0,
        )
        respuesta.raise_for_status()
        return True
    except httpx.HTTPError as error:
        # OJO: no logueamos el mensaje del error, porque httpx incluye la URL y ahí va el token
        logger.warning("No se pudo enviar el aviso por Telegram (%s)", type(error).__name__)
        return False


def texto_aviso(titulo: str, turno, cliente, servicio, mascota) -> str:
    return (
        f"{titulo}\n"
        f"Cliente: {cliente.nombre}\n"
        f"Mascota: {mascota.nombre} ({mascota.tamano})\n"
        f"Servicio: {servicio.nombre}\n"
        f"Fecha: {turno.inicio.strftime('%d/%m/%Y')}\n"
        f"Horario: {turno.inicio.strftime('%H:%M')} a {turno.fin.strftime('%H:%M')} hs"
    )


# =====================================================
# 8. APP Y RUTAS
# =====================================================
app = FastAPI(title="API PeluShop")

# CORS: permite que el HTML (otro origen) haga pedidos a la API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # En producción: poner tu dominio real
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api")
def inicio():
    return {"mensaje": "¡Bienvenido a la API de Turnos para Peluquería Canina!"}


# ---------- Servicios ----------
@app.post("/servicios", response_model=ServicioRespuesta)
def crear_servicio(datos: ServicioCrear, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    servicio = Servicio(**datos.model_dump())
    db.add(servicio)
    db.commit()
    db.refresh(servicio)
    return servicio


@app.get("/servicios", response_model=list[ServicioRespuesta])
def listar_servicios(db: Session = Depends(get_db)):
    return db.query(Servicio).all()


# ---------- Clientes (solo admin) ----------
@app.post("/clientes", response_model=ClienteRespuesta)
def crear_cliente(datos: ClienteCrear, db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    cliente = Cliente(**datos.model_dump())
    db.add(cliente)
    db.commit()
    db.refresh(cliente)
    return cliente


@app.get("/clientes", response_model=list[ClienteRespuesta])
def listar_clientes(db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    return db.query(Cliente).all()


# ---------- Mi perfil (cliente logueado) ----------
@app.get("/mi-perfil", response_model=ClienteRespuesta)
def ver_mi_perfil(cliente: Cliente = Depends(get_cliente_actual)):
    return cliente


@app.put("/mi-perfil", response_model=ClienteRespuesta)
def actualizar_mi_perfil(
    datos: PerfilActualizar,
    db: Session = Depends(get_db),
    cliente: Cliente = Depends(get_cliente_actual),
):
    cliente.nombre = datos.nombre
    cliente.telefono = datos.telefono
    db.commit()
    db.refresh(cliente)
    return cliente


# ---------- Feriados (consulta a la API externa) ----------
@app.get("/feriados/{anio}")
def listar_feriados(anio: int):
    feriados = obtener_feriados(anio)
    if feriados is None:
        raise HTTPException(status_code=503, detail="No se pudo consultar el servicio de feriados. Probá más tarde.")
    return [{"fecha": f.isoformat(), "nombre": n} for f, n in sorted(feriados.items())]


# ---------- Razas (consulta a la API externa) ----------
@app.get("/razas", response_model=list[str])
def listar_razas():
    return obtener_razas()


# ---------- Mascotas (cliente logueado) ----------
@app.post("/mascotas", response_model=MascotaRespuesta)
def crear_mascota(
    datos: MascotaCrear,
    db: Session = Depends(get_db),
    cliente: Cliente = Depends(get_cliente_actual),
):
    mascota = Mascota(**datos.model_dump(), cliente_id=cliente.id)
    db.add(mascota)
    db.commit()
    db.refresh(mascota)
    return mascota


@app.get("/mis-mascotas", response_model=list[MascotaRespuesta])
def mis_mascotas(db: Session = Depends(get_db), cliente: Cliente = Depends(get_cliente_actual)):
    return db.query(Mascota).filter(
        Mascota.cliente_id == cliente.id,
        Mascota.activa == True,  # noqa: E712  (las "borradas" no se listan)
    ).order_by(Mascota.nombre).all()


# Solo admin: ve todas las mascotas
@app.get("/mascotas", response_model=list[MascotaRespuesta])
def listar_mascotas(db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    return db.query(Mascota).order_by(Mascota.nombre).all()


# Solo admin: carga una mascota para un cliente (ej: el que llamó por teléfono)
@app.post("/clientes/{cliente_id}/mascotas", response_model=MascotaRespuesta)
def crear_mascota_de_cliente(
    cliente_id: int,
    datos: MascotaCrear,
    db: Session = Depends(get_db),
    admin: Usuario = Depends(solo_admin),
):
    cliente = db.get(Cliente, cliente_id)
    if cliente is None:
        raise HTTPException(status_code=404, detail="El cliente no existe")
    mascota = Mascota(**datos.model_dump(), cliente_id=cliente.id)
    db.add(mascota)
    db.commit()
    db.refresh(mascota)
    return mascota


@app.delete("/mascotas/{mascota_id}", status_code=status.HTTP_204_NO_CONTENT)
def borrar_mascota(
    mascota_id: int,
    db: Session = Depends(get_db),
    cliente: Cliente = Depends(get_cliente_actual),
):
    mascota = db.query(Mascota).filter(
        Mascota.id == mascota_id,
        Mascota.cliente_id == cliente.id,  # Solo puede borrar las suyas
        Mascota.activa == True,  # noqa: E712
    ).first()
    if mascota is None:
        raise HTTPException(status_code=404, detail="La mascota no existe")

    # No se puede borrar si tiene turnos futuros sin cancelar
    turno_pendiente = db.query(Turno).filter(
        Turno.mascota_id == mascota.id,
        Turno.estado != "cancelado",
        Turno.inicio >= ahora_local(),
    ).first()
    if turno_pendiente is not None:
        raise HTTPException(status_code=409, detail="No se puede borrar: tiene turnos reservados")

    # Borrado "lógico": no eliminamos la fila para no romper el historial de turnos
    mascota.activa = False
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- Turnos ----------
@app.post("/turnos", response_model=TurnoRespuesta)
def crear_turno(
    datos: TurnoCrear,
    tareas: BackgroundTasks,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    # ¿Para qué cliente es el turno?
    if usuario.es_admin:
        # El admin reserva en nombre de un cliente (ej: el que llamó por teléfono)
        if datos.cliente_id is None:
            raise HTTPException(status_code=400, detail="El admin debe indicar el cliente_id")
        cliente = db.get(Cliente, datos.cliente_id)
        if cliente is None:
            raise HTTPException(status_code=404, detail="El cliente no existe")
    else:
        # Un cliente reserva siempre para sí mismo, sin importar lo que mande
        cliente = db.query(Cliente).filter(Cliente.usuario_id == usuario.id).first()
        if cliente is None:
            raise HTTPException(status_code=404, detail="Este usuario no tiene perfil de cliente")

    servicio = db.get(Servicio, datos.servicio_id)
    if servicio is None:
        raise HTTPException(status_code=404, detail="El servicio no existe")

    # La mascota tiene que existir y ser del cliente para el que se reserva
    mascota = db.get(Mascota, datos.mascota_id)
    if mascota is None or not mascota.activa or mascota.cliente_id != cliente.id:
        raise HTTPException(status_code=404, detail="La mascota no existe")

    # Los perros más grandes necesitan más tiempo
    duracion = servicio.duracion_minutos + EXTRA_MINUTOS_POR_TAMANO.get(mascota.tamano, 0)

    # Sacamos la zona horaria para comparar siempre fechas "simples"
    inicio = datos.inicio.replace(tzinfo=None)
    fin = inicio + timedelta(minutes=duracion)

    if inicio < ahora_local():
        raise HTTPException(status_code=400, detail="No se puede reservar en el pasado")

    # Horario de atención: días permitidos y el turno completo dentro del horario
    if inicio.weekday() not in DIAS_ATENCION:
        raise HTTPException(status_code=400, detail="Ese día no atendemos.")

    # Feriados nacionales (si la API no responde, no bloqueamos la reserva)
    feriados = obtener_feriados(inicio.year)
    if feriados is not None and inicio.date() in feriados:
        raise HTTPException(status_code=400, detail=f"Ese día es feriado ({feriados[inicio.date()]}) y no atendemos.")
    apertura = inicio.replace(hour=HORA_APERTURA, minute=0, second=0, microsecond=0)
    cierre = inicio.replace(hour=HORA_CIERRE, minute=0, second=0, microsecond=0)
    if inicio < apertura or fin > cierre:
        raise HTTPException(
            status_code=400,
            detail=f"Atendemos de {HORA_APERTURA}:00 a {HORA_CIERRE}:00 hs y el turno debe terminar antes del cierre.",
        )

    # Regla de negocio: no se pueden superponer turnos
    choque = db.query(Turno).filter(
        Turno.estado != "cancelado",
        Turno.inicio < fin,
        Turno.fin > inicio,
    ).first()
    if choque is not None:
        raise HTTPException(status_code=409, detail="Ese horario ya está ocupado")

    turno = Turno(
        cliente_id=cliente.id,
        servicio_id=servicio.id,
        mascota_id=mascota.id,
        inicio=inicio,
        fin=fin,
    )
    db.add(turno)
    db.commit()
    db.refresh(turno)

    # Avisamos al dueño DESPUÉS de responder, así el cliente no espera a Telegram
    tareas.add_task(enviar_telegram, texto_aviso("🐶 Nuevo turno", turno, cliente, servicio, mascota))
    return turno


# Solo el administrador ve todos los turnos
@app.get("/turnos", response_model=list[TurnoRespuesta])
def listar_turnos(db: Session = Depends(get_db), admin: Usuario = Depends(solo_admin)):
    return db.query(Turno).order_by(Turno.inicio).all()


# Cada cliente ve solo sus propios turnos
@app.get("/mis-turnos", response_model=list[TurnoRespuesta])
def mis_turnos(db: Session = Depends(get_db), cliente: Cliente = Depends(get_cliente_actual)):
    return db.query(Turno).filter(Turno.cliente_id == cliente.id).order_by(Turno.inicio).all()


# El admin cancela cualquier turno; un cliente, solo los suyos
@app.put("/turnos/{turno_id}/cancelar", response_model=TurnoRespuesta)
def cancelar_turno(
    turno_id: int,
    tareas: BackgroundTasks,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    turno = db.get(Turno, turno_id)
    if turno is None:
        raise HTTPException(status_code=404, detail="El turno no existe")

    if not usuario.es_admin:
        cliente = db.query(Cliente).filter(Cliente.usuario_id == usuario.id).first()
        if cliente is None or turno.cliente_id != cliente.id:
            # 404 y no 403: así no revelamos que el turno de otra persona existe
            raise HTTPException(status_code=404, detail="El turno no existe")

    if turno.estado == "cancelado":
        raise HTTPException(status_code=400, detail="El turno ya estaba cancelado")

    turno.estado = "cancelado"
    db.commit()
    db.refresh(turno)

    cliente_turno = db.get(Cliente, turno.cliente_id)
    servicio_turno = db.get(Servicio, turno.servicio_id)
    if turno.mascota is not None:
        tareas.add_task(
            enviar_telegram,
            texto_aviso("❌ Turno cancelado", turno, cliente_turno, servicio_turno, turno.mascota),
        )
    return turno


# Solo admin: manda un mensaje de prueba para verificar que Telegram quedó bien configurado
@app.post("/telegram/prueba")
def probar_telegram(admin: Usuario = Depends(solo_admin)):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        raise HTTPException(status_code=400, detail="Faltan TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en el .env")
    if not enviar_telegram("✅ PeluShop: el aviso por Telegram funciona."):
        raise HTTPException(status_code=502, detail="Telegram rechazó el mensaje. Revisá el token y el chat id.")
    return {"enviado": True}


# ---------- Usuarios y login ----------
@app.post("/registro", response_model=UsuarioRespuesta)
def registrar_usuario(datos: UsuarioCrear, db: Session = Depends(get_db)):
    if db.query(Usuario).filter(Usuario.email == datos.email).first():
        raise HTTPException(status_code=400, detail="El email ya está registrado")

    nuevo_usuario = Usuario(
        email=datos.email,
        hashed_password=obtener_password_hash(datos.password),
        es_admin=False,  # El registro público nunca crea administradores
    )
    db.add(nuevo_usuario)
    db.flush()  # Asigna el id sin guardar todavía de forma definitiva

    nuevo_cliente = Cliente(
        nombre=datos.email.split("@")[0],  # Nombre provisorio
        email=datos.email,
        telefono="",
        usuario_id=nuevo_usuario.id,
    )
    db.add(nuevo_cliente)

    db.commit()  # Un solo guardado: se crean los dos o ninguno
    db.refresh(nuevo_usuario)
    return nuevo_usuario


@app.post("/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    usuario = db.query(Usuario).filter(Usuario.email == form_data.username).first()

    if not usuario or not verificar_password(form_data.password, usuario.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = crear_token_acceso(data={"sub": usuario.email})
    return {"access_token": access_token, "token_type": "bearer"}


# Quién soy (el frontend lo usa para saber si mostrar el panel de admin o el de cliente)
@app.get("/me", response_model=UsuarioRespuesta)
def quien_soy(usuario: Usuario = Depends(get_usuario_actual)):
    return usuario


# =====================================================
# 9. FRONTEND (lo sirve la misma app: un solo servicio, sin problemas de CORS)
# =====================================================
# Va AL FINAL: así las rutas de la API tienen prioridad sobre los archivos.
CARPETA_FRONTEND = Path(__file__).parent / "frontend"
if CARPETA_FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=CARPETA_FRONTEND, html=True), name="frontend")