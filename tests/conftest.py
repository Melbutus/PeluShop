import os

# Tiene que estar ANTES de importar main (main exige SECRET_KEY)
os.environ.setdefault("SECRET_KEY", "clave-solo-para-tests-con-mas-de-32-caracteres")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main


@pytest.fixture
def sesion_factory():
    """Una base de datos nueva y vacía, en memoria, para CADA test (no toca pelushop.db)."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    main.Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def client(sesion_factory, monkeypatch):
    def get_db_de_prueba():
        db = sesion_factory()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[main.get_db] = get_db_de_prueba

    # Los tests nunca usan internet ni mandan mensajes de Telegram reales
    monkeypatch.setattr(main, "obtener_feriados", lambda anio: {})
    monkeypatch.setattr(main, "obtener_razas", lambda: ["Labrador"])
    avisos = []
    monkeypatch.setattr(main, "enviar_telegram", lambda texto: avisos.append(texto) or True)

    with TestClient(main.app) as c:
        c.avisos = avisos
        yield c

    main.app.dependency_overrides.clear()