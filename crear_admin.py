from getpass import getpass
from main import SessionLocal, Usuario, obtener_password_hash

email = input("Email del admin: ")
password = getpass("Contraseña (mínimo 8 caracteres): ")

db = SessionLocal()
db.add(Usuario(email=email, hashed_password=obtener_password_hash(password), es_admin=True))
db.commit()
db.close()
print("Admin creado.")