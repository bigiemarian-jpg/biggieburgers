import shutil
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "biggie.db"
BACKUP_PATH = BASE_DIR / "biggie.db.bak"

shutil.copy2(DB_PATH, BACKUP_PATH)
print(f"Backup creado en: {BACKUP_PATH}")

conn = sqlite3.connect(DB_PATH)
cur = conn.cursor()

precios_productos = [
    ("La Big Mack", "$12.000"),
    ("Burger Doble", "$13.500"),
    ("Biggie Especial", "$13.000"),
    ("Cuarto de Libra Simple", "$9.000"),
    ("Cuarto de Libra Doble", "$11.500"),
    ("Stacker Doble", "$12.500"),
    ("Stacker Triple", "$15.000"),
    ("Biggie Tasty", "$13.000"),
    ("Cheese Burger Simple", "$8.500"),
    ("Cheese Burger Doble", "$11.000"),
    ("Sándwich de Tapa de Asado a la Cacerola", "$15.000"),
    ("Sándwich de Milanesa", "$10.500"),
    ("Sándwich de Milanesa Especial", "$15.000"),
    ("Papas Clásicas", "$5.500"),
    ("Papas con Cheddar", "$7.000"),
    ("Papas con Cheddar y Bacon", "$8.500"),
]

for nombre, precio in precios_productos:
    cur.execute("UPDATE productos SET precio = ? WHERE nombre = ?", (precio, nombre))

# Extras según la imagen (si existen en adicionales)
extras_updates = [
    ("Medallón smash extra", 3500),
    ("Extra cheddar", 1500),
    ("Panceta crocante", 2500),
]
for nombre, precio in extras_updates:
    cur.execute("UPDATE adicionales SET precio = ? WHERE nombre = ?", (precio, nombre))

# Agrega Huevo extra si todavía no está cargado
existe_huevo = cur.execute(
    "SELECT COUNT(*) FROM adicionales WHERE LOWER(nombre) LIKE '%huevo%'"
).fetchone()[0]
if existe_huevo == 0:
    burger_ids = ",".join(
        str(r[0]) for r in cur.execute("SELECT id FROM secciones WHERE slug = 'hamburguesas'").fetchall()
    )
    cur.execute(
        "INSERT INTO adicionales (nombre, precio, tipo, secciones_ids, activo, orden) VALUES (?, ?, 'EXTRA', ?, 1, 4)",
        ("Huevo extra", 1500, burger_ids),
    )

conn.commit()

print("\nProductos actualizados:")
for row in cur.execute("SELECT id, nombre, precio FROM productos ORDER BY id"):
    print(row)

conn.close()