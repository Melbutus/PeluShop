from datetime import datetime, timedelta

import pytest

import main

LUNES, DOMINGO = 0, 6


# ---------- Ayudas ----------
def proximo_dia(dia_semana: int, hora: int = 10, minuto: int = 0) -> datetime:
    """Primer día de la semana pedido (0 = lunes) que cae al menos 7 días en el futuro."""
    d = datetime.now().replace(hour=hora, minute=minuto, second=0, microsecond=0) + timedelta(days=7)
    while d.weekday() != dia_semana:
        d += timedelta(days=1)
    return d


def crear_usuario(client, email, password="clave12345"):
    r = client.post("/registro", json={"email": email, "password": password})
    assert r.status_code == 200
    r = client.post("/login", data={"username": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def crear_mascota(client, headers, nombre="Terry", tamano="grande"):
    r = client.post("/mascotas", json={"nombre": nombre, "raza": "Mestizo / otra", "tamano": tamano}, headers=headers)
    assert r.status_code == 200
    return r.json()


def reservar(client, headers, servicio_id, mascota_id, inicio: datetime):
    return client.post(
        "/turnos",
        json={"servicio_id": servicio_id, "mascota_id": mascota_id, "inicio": inicio.isoformat()},
        headers=headers,
    )


@pytest.fixture
def admin(client, sesion_factory):
    db = sesion_factory()
    db.add(main.Usuario(
        email="admin@test.com",
        hashed_password=main.obtener_password_hash("admin12345"),
        es_admin=True,
    ))
    db.commit()
    db.close()
    r = client.post("/login", data={"username": "admin@test.com", "password": "admin12345"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def servicio(client, admin):
    r = client.post(
        "/servicios",
        json={"nombre": "Baño y corte", "precio": 5000, "duracion_minutos": 60},
        headers=admin,
    )
    assert r.status_code == 200
    return r.json()


# ---------- Seguridad y roles ----------
def test_el_registro_publico_nunca_crea_admins(client):
    headers = crear_usuario(client, "ana@test.com")
    assert client.get("/me", headers=headers).json()["es_admin"] is False


def test_no_se_puede_registrar_el_mismo_email_dos_veces(client):
    crear_usuario(client, "ana@test.com")
    r = client.post("/registro", json={"email": "ana@test.com", "password": "otraclave123"})
    assert r.status_code == 400


def test_login_con_clave_incorrecta_da_401(client):
    crear_usuario(client, "ana@test.com")
    r = client.post("/login", data={"username": "ana@test.com", "password": "incorrecta1"})
    assert r.status_code == 401


def test_un_cliente_no_puede_usar_rutas_de_admin(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    assert client.get("/turnos", headers=headers).status_code == 403
    assert client.post("/servicios", json={"nombre": "x", "precio": 1, "duracion_minutos": 10}, headers=headers).status_code == 403


def test_sin_token_no_se_puede_reservar(client, servicio):
    r = client.post("/turnos", json={"servicio_id": 1, "mascota_id": 1, "inicio": "2030-01-07T10:00:00"})
    assert r.status_code == 401


# ---------- Reservas y reglas de negocio ----------
def test_la_duracion_suma_el_extra_por_tamano(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    grande = crear_mascota(client, headers, "Terry", "grande")
    inicio = proximo_dia(LUNES, 10)
    r = reservar(client, headers, servicio["id"], grande["id"], inicio)
    assert r.status_code == 200
    assert datetime.fromisoformat(r.json()["fin"]) == inicio + timedelta(minutes=60 + 30)
    assert r.json()["mascota_nombre"] == "Terry"


def test_no_se_pueden_superponer_turnos_y_cancelar_libera_el_horario(client, servicio):
    ana = crear_usuario(client, "ana@test.com")
    beto = crear_usuario(client, "beto@test.com")
    perro_ana = crear_mascota(client, ana, "Terry", "chico")
    perro_beto = crear_mascota(client, beto, "Fiji", "chico")
    inicio = proximo_dia(LUNES, 10)

    primero = reservar(client, ana, servicio["id"], perro_ana["id"], inicio)
    assert primero.status_code == 200

    choque = reservar(client, beto, servicio["id"], perro_beto["id"], inicio + timedelta(minutes=30))
    assert choque.status_code == 409

    assert client.put(f"/turnos/{primero.json()['id']}/cancelar", headers=ana).status_code == 200
    assert reservar(client, beto, servicio["id"], perro_beto["id"], inicio + timedelta(minutes=30)).status_code == 200


def test_no_se_puede_reservar_en_el_pasado(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")
    ayer = datetime.now() - timedelta(days=1)
    assert reservar(client, headers, servicio["id"], perro["id"], ayer).status_code == 400


def test_los_domingos_no_se_atiende(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")
    r = reservar(client, headers, servicio["id"], perro["id"], proximo_dia(DOMINGO, 10))
    assert r.status_code == 400
    assert "no atendemos" in r.json()["detail"]


def test_horario_de_atencion(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")  # chico: sin tiempo extra

    # Antes de abrir
    assert reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 8, 30)).status_code == 400
    # Empieza dentro del horario pero termina después del cierre (17:30 + 60 min = 18:30)
    assert reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 17, 30)).status_code == 400
    # Termina justo a las 18:00: es válido
    assert reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 17, 0)).status_code == 200


def test_no_se_reserva_en_feriados(client, servicio, monkeypatch):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")
    inicio = proximo_dia(LUNES, 10)
    monkeypatch.setattr(main, "obtener_feriados", lambda anio: {inicio.date(): "Feriado de prueba"})

    r = reservar(client, headers, servicio["id"], perro["id"], inicio)
    assert r.status_code == 400
    assert "Feriado de prueba" in r.json()["detail"]


def test_si_la_api_de_feriados_cae_igual_se_puede_reservar(client, servicio, monkeypatch):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")
    monkeypatch.setattr(main, "obtener_feriados", lambda anio: None)  # la API no respondió

    assert reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 10)).status_code == 200


# ---------- Privacidad entre clientes ----------
def test_no_se_puede_reservar_con_la_mascota_de_otro(client, servicio):
    ana = crear_usuario(client, "ana@test.com")
    beto = crear_usuario(client, "beto@test.com")
    perro_beto = crear_mascota(client, beto, "Fiji", "chico")

    r = reservar(client, ana, servicio["id"], perro_beto["id"], proximo_dia(LUNES, 10))
    assert r.status_code == 404


def test_cada_cliente_ve_y_cancela_solo_lo_suyo(client, servicio):
    ana = crear_usuario(client, "ana@test.com")
    beto = crear_usuario(client, "beto@test.com")
    perro_ana = crear_mascota(client, ana, "Terry", "chico")
    turno = reservar(client, ana, servicio["id"], perro_ana["id"], proximo_dia(LUNES, 10)).json()

    assert client.get("/mis-turnos", headers=beto).json() == []
    assert client.put(f"/turnos/{turno['id']}/cancelar", headers=beto).status_code == 404
    assert len(client.get("/mis-turnos", headers=ana).json()) == 1


# ---------- Mascotas: borrado lógico ----------
def test_no_se_borra_una_mascota_con_turno_futuro(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")
    turno = reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 10)).json()

    assert client.delete(f"/mascotas/{perro['id']}", headers=headers).status_code == 409

    client.put(f"/turnos/{turno['id']}/cancelar", headers=headers)
    assert client.delete(f"/mascotas/{perro['id']}", headers=headers).status_code == 204


def test_borrar_una_mascota_conserva_el_historial(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    fiji = crear_mascota(client, headers, "Fiji", "chico")
    turno = reservar(client, headers, servicio["id"], fiji["id"], proximo_dia(LUNES, 10)).json()
    client.put(f"/turnos/{turno['id']}/cancelar", headers=headers)
    client.delete(f"/mascotas/{fiji['id']}", headers=headers)

    # Una mascota nueva no hereda el historial de la borrada (el bug de "toti")
    crear_mascota(client, headers, "Toti", "chico")

    assert [m["nombre"] for m in client.get("/mis-mascotas", headers=headers).json()] == ["Toti"]
    assert client.get("/mis-turnos", headers=headers).json()[0]["mascota_nombre"] == "Fiji"


def test_una_mascota_borrada_no_se_puede_usar_para_reservar(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, tamano="chico")
    client.delete(f"/mascotas/{perro['id']}", headers=headers)

    assert reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 10)).status_code == 404


# ---------- Avisos ----------
def test_se_avisa_por_telegram_al_reservar_y_al_cancelar(client, servicio):
    headers = crear_usuario(client, "ana@test.com")
    perro = crear_mascota(client, headers, "Terry", "chico")
    turno = reservar(client, headers, servicio["id"], perro["id"], proximo_dia(LUNES, 10)).json()

    assert len(client.avisos) == 1
    assert "Nuevo turno" in client.avisos[0] and "Terry" in client.avisos[0]

    client.put(f"/turnos/{turno['id']}/cancelar", headers=headers)
    assert len(client.avisos) == 2
    assert "cancelado" in client.avisos[1]