"""
Control seguro de impresión de mapas contra la base SQLite del proyecto.
Windows: envío a la impresora predeterminada vía ShellExecute (driver del sistema),
sin copiar el mapa a Descargas ni a carpetas temporales del usuario desde este código.
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import subprocess
import sys
import winreg
from pathlib import Path


DB_NAME = "control_impresiones.db"

# Nombres / fragmentos típicos de impresoras PDF virtuales (comparación en minúsculas).
MARCADORES_IMPRESORA_PDF = (
    "microsoft print to pdf",
    "print to pdf",
    "adobe pdf",
    "pdfwriter",
    "cutepdf",
    "bullzip",
    "pdf-xchange",
    "pdf xchange",
    "nova pdf",
    "foxit reader pdf",
    "win2pdf",
    "doro pdf",
    "pdf24",
    "primopdf",
    "7-pdf",
    "frappe pdf",
    "soda pdf",
    "pdfforge",
)

_GS_CANDIDATES = ("gswin64c", "gswin32c", "gs")


def _ruta_db(db_path: str | None = None) -> Path:
    base = Path(db_path) if db_path else Path(__file__).resolve().parent / DB_NAME
    return base if base.is_file() or base.suffix else base / DB_NAME


def usuario_existe(id_usuario: int, db_path: str | None = None) -> bool:
    """Devuelve True si hay una fila en `usuarios` con ese id."""
    path = _ruta_db(db_path)
    conn = sqlite3.connect(path)
    try:
        cur = conn.execute(
            "SELECT 1 FROM usuarios WHERE id = ? LIMIT 1", (id_usuario,)
        )
        return cur.fetchone() is not None
    finally:
        conn.close()


def obtener_impresora_predeterminada() -> str | None:
    """
    Lee el nombre de la impresora predeterminada desde el registro de Windows.
    Formato del valor Device: "NombreImpresora,winspool,Ne00:"
    """
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows NT\CurrentVersion\Windows",
        )
        try:
            device, _ = winreg.QueryValueEx(key, "Device")
        finally:
            winreg.CloseKey(key)
    except OSError:
        return None
    if not device or not isinstance(device, str):
        return None
    nombre = device.split(",", 1)[0].strip()
    return nombre or None


def impresora_predeterminada_es_pdf_virtual() -> bool:
    """True si el nombre de la impresora predeterminada coincide con heurísticas de PDF virtual."""
    nombre = obtener_impresora_predeterminada()
    if not nombre:
        return True
    lower = nombre.lower()
    return any(marker in lower for marker in MARCADORES_IMPRESORA_PDF)


def _buscar_ejecutable_ghostscript() -> str | None:
    import shutil

    for name in _GS_CANDIDATES:
        p = shutil.which(name)
        if p and os.path.isfile(p):
            return p
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    for root in (pf, pf86):
        try:
            gs_dir = Path(root) / "gs"
            if not gs_dir.is_dir():
                continue
            for sub in sorted(gs_dir.iterdir(), reverse=True):
                if not sub.is_dir():
                    continue
                for exe in ("gswin64c.exe", "gswin32c.exe"):
                    cand = sub / "bin" / exe
                    if cand.is_file():
                        return str(cand)
        except OSError:
            continue
    return None


def _imprimir_con_ghostscript(ruta_pdf: str, nombre_impresora: str) -> tuple[bool, str]:
    """
    Envía el PDF a la impresora vía mswinpr2 leyendo solo la ruta de origen (-f),
    sin copiar el archivo a Descargas ni a Temp desde este código.
    """
    gs = _buscar_ejecutable_ghostscript()
    if not gs:
        return False, "Ghostscript (gswin64c/gswin32c) no está en PATH ni en Program Files."
    ruta_abs = str(Path(ruta_pdf).resolve())
    if not os.path.isfile(ruta_abs):
        return False, "Archivo no encontrado."
    out = f"%printer%{nombre_impresora}"
    args = [
        gs,
        "-dNOPAUSE",
        "-dBATCH",
        "-dQUIET",
        "-dNOSAFER",
        "-sDEVICE=mswinpr2",
        f"-sOutputFile={out}",
        "-f",
        ruta_abs,
    ]
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return False, "Ghostscript superó el tiempo de espera."
    except OSError as e:
        return False, f"No se pudo ejecutar Ghostscript: {e}"
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or f"código {proc.returncode}"
        return False, f"Ghostscript falló: {err}"
    return True, ""


def _imprimir_con_win32print_raw(ruta_archivo: str, nombre_impresora: str) -> tuple[bool, str]:
    """
    Envía los bytes del archivo en bruto a la cola (RAW), leyendo solo desde la ruta
    indicada (sin copiar a Descargas/Temp). Útil si la impresora acepta PDF en RAW.
    """
    try:
        import win32print
    except ImportError:
        return False, "Instale pywin32 (win32print) para el modo RAW de respaldo."
    ruta_abs = str(Path(ruta_archivo).resolve())
    try:
        datos = Path(ruta_abs).read_bytes()
    except OSError as e:
        return False, f"No se pudo leer el archivo: {e}"
    try:
        hprinter = win32print.OpenPrinter(nombre_impresora)
    except Exception as e:
        return False, f"No se pudo abrir la impresora: {e}"
    try:
        win32print.StartDocPrinter(
            hprinter,
            1,
            ("Mapa controlado", None, "RAW"),
        )
        win32print.StartPagePrinter(hprinter)
        win32print.WritePrinter(hprinter, datos)
        win32print.EndPagePrinter(hprinter)
        win32print.EndDocPrinter(hprinter)
    except Exception as e:
        try:
            win32print.AbortPrinter(hprinter)
        except Exception:
            pass
        return False, f"win32print (RAW): {e}"
    finally:
        win32print.ClosePrinter(hprinter)
    return True, ""


def _imprimir_shellexecute_print(ruta_pdf: str) -> tuple[bool, str]:
    """Envía el PDF a imprimir con el driver predeterminado de Windows (no RAW)."""
    try:
        import win32api
    except ImportError:
        return False, "Instale pywin32 (pip install pywin32) para imprimir con el driver del sistema."

    ruta_abs = str(Path(ruta_pdf).resolve())
    if not Path(ruta_abs).is_file():
        return False, "El archivo PDF no existe."

    try:
        win32api.ShellExecute(0, "print", ruta_abs, None, ".", 0)
    except Exception as e:
        return False, str(e)
    return True, "ShellExecute print (Windows)"


def imprimir_pdf_shell_execute_print(ruta_pdf: str) -> tuple[bool, str]:
    """
    Abre el flujo de impresión del sistema para elegir impresora y papel.
    Equivalente a: win32api.ShellExecute(0, 'print', ruta, None, '.', 0).
    """
    return _imprimir_shellexecute_print(ruta_pdf)


def abrir_dialogo_impresion_interactivo(ruta_pdf: str) -> tuple[bool, str]:
    """
    Abre el flujo nativo de impresión de Windows para el PDF (aplicación asociada:
    diálogo de impresión con impresora, tamaño de papel y bandeja según el driver).
    Usa ShellExecute con el verbo ``print`` y SW_SHOWNORMAL para favorecer la UI.
    """
    if sys.platform != "win32":
        return False, "Este script solo admite Windows."

    ruta_abs = str(Path(ruta_pdf).resolve())
    if not Path(ruta_abs).is_file():
        return False, "El archivo PDF no existe."
    if Path(ruta_abs).suffix.lower() != ".pdf":
        return False, "Solo se admiten archivos .pdf"

    try:
        import win32api
    except ImportError:
        return False, "Instale pywin32 (pip install pywin32)."

    # SW_SHOWNORMAL = 1: muestra ventana del visor / diálogo de impresión
    try:
        rc = int(
            win32api.ShellExecute(0, "print", ruta_abs, None, ".", 1)
        )
    except Exception as e:
        return False, str(e)
    if rc <= 32:
        return False, f"No se pudo abrir el diálogo de impresión (código {rc})."
    return True, "Diálogo de impresión del sistema."


def resumen_capacidades_impresora_predeterminada() -> str:
    """
    Una línea informativa usando el nombre de la impresora predeterminada y
    capacidades consultables vía win32print.DeviceCapabilities (papeles y bandejas).
    """
    try:
        import win32print
    except ImportError:
        return ""

    try:
        nombre = win32print.GetDefaultPrinter()
    except Exception:
        return ""
    if not nombre:
        return ""

    partes = [f"Predeterminada: {nombre}"]
    try:
        # DC_PAPERNAMES = 16, DC_BINNAMES = 12 (wingdi.h)
        papeles = win32print.DeviceCapabilities(nombre, "", 16)
        bandejas = win32print.DeviceCapabilities(nombre, "", 12)
        if papeles and isinstance(papeles, (list, tuple)) and len(papeles):
            partes.append(f"papeles: {len(papeles)}")
        if bandejas and isinstance(bandejas, (list, tuple)) and len(bandejas):
            partes.append(f"bandejas: {len(bandejas)}")
    except Exception:
        pass

    return " · ".join(partes)


def _imprimir_silencioso_fisico(ruta_archivo: str, nombre_impresora: str) -> tuple[bool, str]:
    ext = Path(ruta_archivo).suffix.lower()
    ok, msg = _imprimir_con_ghostscript(ruta_archivo, nombre_impresora)
    if ok:
        return True, "Ghostscript (mswinpr2)."
    if ext == ".pdf":
        ok2, msg2 = _imprimir_con_win32print_raw(ruta_archivo, nombre_impresora)
        if ok2:
            return True, "win32print RAW."
        return False, f"{msg} | Respaldo: {msg2}"
    return False, msg


def _insertar_registro(
    conn: sqlite3.Connection,
    id_usuario: int | None,
    id_mapa: int | None,
    nombre_archivo: str | None,
    estado: str,
) -> None:
    conn.execute(
        """
        INSERT INTO registro_impresion
            (id_usuario, id_mapa, nombre_archivo_original, estado_impresion)
        VALUES (?, ?, ?, ?)
        """,
        (id_usuario, id_mapa, nombre_archivo, estado),
    )


def _ya_imprimio_exitoso_hoy(
    conn: sqlite3.Connection, id_usuario: int, id_mapa: int
) -> bool:
    cur = conn.execute(
        """
        SELECT 1 FROM registro_impresion
        WHERE id_usuario = ? AND id_mapa = ?
          AND estado_impresion = 'EXITOSO'
          AND date(fecha_hora, 'localtime') = date('now', 'localtime')
        LIMIT 1
        """,
        (id_usuario, id_mapa),
    )
    return cur.fetchone() is not None


def _ya_imprimio_archivo_hoy(
    conn: sqlite3.Connection,
    id_usuario: int,
    nombre_archivo: str,
) -> bool:
    """Un EXITOSO hoy para el mismo usuario y mismo nombre de archivo (rutas desde carpeta)."""
    cur = conn.execute(
        """
        SELECT 1 FROM registro_impresion
        WHERE id_usuario = ?
          AND id_mapa IS NULL
          AND nombre_archivo_original = ?
          AND estado_impresion = 'EXITOSO'
          AND date(fecha_hora, 'localtime') = date('now', 'localtime')
        LIMIT 1
        """,
        (id_usuario, nombre_archivo),
    )
    return cur.fetchone() is not None


def id_usuario_por_username(username: str, db_path: str | None = None) -> int | None:
    """Devuelve el id de usuario si existe una fila con ese username (sin distinguir mayúsculas)."""
    path = _ruta_db(db_path)
    conn = sqlite3.connect(path)
    try:
        cur = conn.execute(
            "SELECT id FROM usuarios WHERE lower(trim(username)) = lower(trim(?)) LIMIT 1",
            (username,),
        )
        row = cur.fetchone()
        return int(row[0]) if row else None
    except sqlite3.OperationalError:
        return None
    finally:
        conn.close()


def imprimir_pdf_ruta_segura(
    ruta_pdf: str,
    id_usuario: int | None = None,
    db_path: str | None = None,
) -> tuple[bool, str]:
    """
    Impresión de un PDF por ruta (ShellExecute): bloqueo de impresora PDF virtual,
    registro en registro_impresion (id_mapa NULL) y comprobación de un EXITOSO
    hoy por usuario+nombre de archivo cuando id_usuario no es None.
    """
    if sys.platform != "win32":
        return False, "Este script solo admite Windows."

    ruta = os.path.normpath(ruta_pdf)
    if not os.path.isfile(ruta):
        return False, f"El archivo no existe: {ruta}"
    if Path(ruta).suffix.lower() != ".pdf":
        return False, "Solo se admiten archivos .pdf"

    nombre_log = os.path.basename(ruta)
    path = _ruta_db(db_path)
    conn = sqlite3.connect(path)
    try:
        if id_usuario is not None and _ya_imprimio_archivo_hoy(conn, id_usuario, nombre_log):
            _insertar_registro(conn, id_usuario, None, nombre_log, "BLOQUEADO")
            conn.commit()
            return (
                False,
                "Ya consta una impresión EXITOSA de este archivo para este usuario hoy.",
            )

        if impresora_predeterminada_es_pdf_virtual():
            _insertar_registro(conn, id_usuario, None, nombre_log, "BLOQUEADO")
            conn.commit()
            imp = obtener_impresora_predeterminada() or "(desconocida)"
            return (
                False,
                f"Impresora predeterminada parece PDF virtual ({imp}).",
            )

        nombre_impresora = obtener_impresora_predeterminada()
        if not nombre_impresora:
            _insertar_registro(conn, id_usuario, None, nombre_log, "ERROR")
            conn.commit()
            return False, "No se pudo determinar la impresora predeterminada."

        ok, detalle = _imprimir_shellexecute_print(ruta)
        if not ok:
            _insertar_registro(conn, id_usuario, None, nombre_log, "ERROR")
            conn.commit()
            return False, f"Error al imprimir ({detalle})."

        _insertar_registro(conn, id_usuario, None, nombre_log, "EXITOSO")
        conn.commit()
        return True, f"Trabajo enviado al driver de impresora ({detalle.strip().rstrip('.')})."
    finally:
        conn.close()


def _validar_y_obtener_token_id(
    conn: sqlite3.Connection, token: str, id_usuario: int, id_mapa: int
) -> int | None:
    cur = conn.execute(
        """
        SELECT id FROM tokens_impresion
        WHERE token = ? AND id_usuario = ? AND id_mapa = ? AND consumido = 0
        """,
        (token, id_usuario, id_mapa),
    )
    row = cur.fetchone()
    return int(row[0]) if row else None


def _marcar_token_consumido(conn: sqlite3.Connection, token: str) -> None:
    conn.execute(
        "UPDATE tokens_impresion SET consumido = 1 WHERE token = ?",
        (token,),
    )


def emitir_token_impresion(
    id_usuario: int,
    id_mapa: int,
    db_path: str | None = None,
) -> str | None:
    """
    Genera y guarda un token de un solo uso para el par (usuario, mapa).
    Devuelve el token en texto plano una sola vez, o None si usuario/map no existen.
    """
    path = _ruta_db(db_path)
    conn = sqlite3.connect(path)
    try:
        if not conn.execute(
            "SELECT 1 FROM usuarios WHERE id = ?", (id_usuario,)
        ).fetchone():
            return None
        if not conn.execute(
            "SELECT 1 FROM mapas WHERE id = ?", (id_mapa,)
        ).fetchone():
            return None
        raw = secrets.token_urlsafe(32)
        conn.execute(
            """
            INSERT INTO tokens_impresion (token, id_usuario, id_mapa, consumido)
            VALUES (?, ?, ?, 0)
            """,
            (raw, id_usuario, id_mapa),
        )
        conn.commit()
        return raw
    finally:
        conn.close()


def imprimir_mapa_seguro(
    id_mapa: int,
    id_usuario: int,
    token: str,
    db_path: str | None = None,
) -> tuple[bool, str]:
    """
    Valida un token de un solo uso, comprueba que no haya un EXITOSO hoy para el mismo
    usuario y mapa, registra el intento y envía a la impresora física sin usar el
    visor asociado de Windows (ShellExecute print). Este módulo no copia el mapa a
    Descargas ni a carpetas temporales.

    Returns:
        (éxito_lógico, mensaje descriptivo)
    """
    if sys.platform != "win32":
        return False, "Este script solo admite Windows."

    if not token or not str(token).strip():
        return False, "Se requiere un token de un solo uso."

    path = _ruta_db(db_path)
    conn = sqlite3.connect(path)
    try:
        if not usuario_existe(id_usuario, str(path)):
            _insertar_registro(conn, id_usuario, id_mapa, None, "ERROR")
            conn.commit()
            return False, "Usuario no existe."

        tid = _validar_y_obtener_token_id(conn, token.strip(), id_usuario, id_mapa)
        if tid is None:
            _insertar_registro(conn, id_usuario, id_mapa, None, "ERROR")
            conn.commit()
            return False, "Token inválido, ya consumido o no corresponde a usuario/mapa."

        cur = conn.execute(
            "SELECT nombre_mapa, ruta_archivo FROM mapas WHERE id = ?",
            (id_mapa,),
        )
        row = cur.fetchone()
        if not row:
            _insertar_registro(conn, id_usuario, id_mapa, None, "ERROR")
            conn.commit()
            return False, "Mapa no encontrado."

        nombre_mapa, ruta_archivo = row
        ruta = os.path.normpath(ruta_archivo)
        nombre_log = os.path.basename(ruta) or nombre_mapa

        if not os.path.isfile(ruta):
            _insertar_registro(conn, id_usuario, id_mapa, nombre_log, "ERROR")
            conn.commit()
            return False, f"El archivo no existe: {ruta}"

        if _ya_imprimio_exitoso_hoy(conn, id_usuario, id_mapa):
            _insertar_registro(conn, id_usuario, id_mapa, nombre_log, "BLOQUEADO")
            _marcar_token_consumido(conn, token.strip())
            conn.commit()
            return False, "Ya existe una impresión EXITOSA de este mapa por este usuario hoy."

        if impresora_predeterminada_es_pdf_virtual():
            _insertar_registro(conn, id_usuario, id_mapa, nombre_log, "BLOQUEADO")
            _marcar_token_consumido(conn, token.strip())
            conn.commit()
            imp = obtener_impresora_predeterminada() or "(desconocida)"
            return False, (
                "Impresión no enviada: la impresora predeterminada parece PDF virtual "
                f"({imp})."
            )

        nombre_impresora = obtener_impresora_predeterminada()
        if not nombre_impresora:
            _insertar_registro(conn, id_usuario, id_mapa, nombre_log, "ERROR")
            _marcar_token_consumido(conn, token.strip())
            conn.commit()
            return False, "No se pudo determinar la impresora predeterminada."

        ok, detalle = _imprimir_shellexecute_print(ruta)
        if not ok:
            _insertar_registro(conn, id_usuario, id_mapa, nombre_log, "ERROR")
            _marcar_token_consumido(conn, token.strip())
            conn.commit()
            return False, f"Error al imprimir ({detalle})."

        _insertar_registro(conn, id_usuario, id_mapa, nombre_log, "EXITOSO")
        _marcar_token_consumido(conn, token.strip())
        conn.commit()
        return True, f"Trabajo enviado al driver de impresora ({detalle.strip().rstrip('.')})."
    finally:
        conn.close()


if __name__ == "__main__":
    t = emitir_token_impresion(1, 1)
    if t:
        ok, msg = imprimir_mapa_seguro(1, 1, t)
        print(ok, msg)
    else:
        print("No se pudo emitir token (¿existen usuario 1 y mapa 1?).")
