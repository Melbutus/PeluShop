from getpass import getpass
from main import SessionLocal, Usuario, obtener_password_hash

db = SessionLocal()
email = input("Email del usuario: ")
usuario = db.query(Usuario).filter(Usuario.email == email).first()

if usuario is None:
    print("No existe un usuario con ese email. Los que hay son:")
    for u in db.query(Usuario).all():
        print(" -", u.email, "(admin)" if u.es_admin else "")
else:
    nueva = getpass("Nueva contraseña (mínimo 8 caracteres): ")
    if len(nueva) < 8:
        print("Es muy corta, probá de nuevo.")
    else:
        usuario.hashed_password = obtener_password_hash(nueva)
        db.commit()
        print("Contraseña actualizada.")

db.close()