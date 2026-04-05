import sqlite3
from pathlib import Path


def crear_sistema_control(ruta_db: str | Path | None = None, *, verbose: bool = True):
    """Crea tablas y usuario por defecto. Si ruta_db es None, usa control_impresiones.db en cwd."""
    db = str(ruta_db) if ruta_db is not None else "control_impresiones.db"
    conn = sqlite3.connect(db)
    cursor = conn.cursor()

    # 1. Tabla de Usuarios (Solo ellos pueden imprimir)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            rol TEXT CHECK(rol IN ('admin', 'operador')) NOT NULL
        )
    ''')

    # 2. Tabla de Mapas (Inventario de archivos protegidos)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS mapas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre_mapa TEXT NOT NULL,
            ruta_archivo TEXT NOT NULL,
            version TEXT
        )
    ''')

    # 3. Tabla de Logs (Registro riguroso de auditoría)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS registro_impresion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            id_usuario INTEGER,
            id_mapa INTEGER,
            fecha_hora TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            nombre_archivo_original TEXT,
            estado_impresion TEXT, -- 'EXITOSO', 'BLOQUEADO', 'ERROR'
            FOREIGN KEY (id_usuario) REFERENCES usuarios(id),
            FOREIGN KEY (id_mapa) REFERENCES mapas(id)
        )
    ''')

    # 4. Tokens de un solo uso (pareados usuario + mapa)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tokens_impresion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            token TEXT UNIQUE NOT NULL,
            id_usuario INTEGER NOT NULL,
            id_mapa INTEGER NOT NULL,
            consumido INTEGER NOT NULL DEFAULT 0 CHECK(consumido IN (0, 1)),
            fecha_creacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (id_usuario) REFERENCES usuarios(id),
            FOREIGN KEY (id_mapa) REFERENCES mapas(id)
        )
    ''')

    # Insertar un usuario administrador por defecto para pruebas
    try:
        cursor.execute("INSERT INTO usuarios (username, password, rol) VALUES (?, ?, ?)", 
                       ('admin_mapas', 'segura123', 'admin'))
        conn.commit()
    except sqlite3.IntegrityError:
        pass

    if verbose:
        print("✅ Sistema de control de base de datos creado con éxito.")
    conn.close()

if __name__ == "__main__":
    crear_sistema_control()
