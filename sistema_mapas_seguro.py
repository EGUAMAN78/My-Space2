import io
import sqlite3
import tempfile
import threading

import customtkinter as ctk
from tkinter import filedialog
from datetime import datetime
from pathlib import Path

from database_setup import crear_sistema_control


# PDF de mapas y carpeta /cartas del proyecto.
CARPETA_MAPAS = Path(__file__).resolve().parent / "cartas"

# PDF de listado de pedidos (texto extraído con PyMuPDF).
CARPETA_LISTADOS = Path(__file__).resolve().parent / "listados"

# Certificados de autenticidad generados en el flujo de dos pasos.
CARPETA_CERTIFICADOS = Path(__file__).resolve().parent / "certificados"

# Tamaño ISO 216 (vertical) para el PDF del certificado: "A4" | "A1" | "A0".
CERTIFICADO_TAMANO_PAPEL = "A4"

DB_NAME = "control_impresiones.db"

ARCHIVO_REPORTE_DIA = Path(__file__).resolve().parent / "reporte_dia.txt"

# Lista desplegable del buscador: 3 filas visibles + scroll interno
_MAX_LINEAS_LISTA_BUSCADOR = 3
_ALTURA_BOTON_LISTA_PDF = 34
_PADY_BOTON_LISTA = 2
_ALTURA_SCROLL_RESULTADOS = (
    _MAX_LINEAS_LISTA_BUSCADOR * (_ALTURA_BOTON_LISTA_PDF + 2 * _PADY_BOTON_LISTA) + 14
)


def _ruta_db() -> Path:
    return Path(__file__).resolve().parent / DB_NAME


def asegurar_tabla_auditoria_gui() -> None:
    conn = sqlite3.connect(_ruta_db())
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auditoria_impresiones_gui (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                operador TEXT NOT NULL,
                cliente TEXT NOT NULL,
                mapa TEXT NOT NULL,
                fecha_hora TEXT NOT NULL,
                resultado TEXT NOT NULL DEFAULT 'EXITOSO'
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def guardar_auditoria_gui(operador: str, cliente: str, mapa: str, resultado: str) -> None:
    conn = sqlite3.connect(_ruta_db())
    try:
        conn.execute(
            """
            INSERT INTO auditoria_impresiones_gui
                (operador, cliente, mapa, fecha_hora, resultado)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                operador.strip(),
                cliente.strip(),
                mapa.strip(),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                resultado,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def listar_pdfs_carpeta() -> list[Path]:
    if not CARPETA_MAPAS.is_dir():
        return []
    return sorted(CARPETA_MAPAS.glob("*.pdf"), key=lambda p: p.name.lower())


def filtrar_pdfs(pdfs: list[Path], consulta: str) -> list[Path]:
    q = consulta.strip().lower()
    if not q:
        return pdfs
    out: list[Path] = []
    for p in pdfs:
        nombre = p.name.lower()
        stem = p.stem.lower()
        if q in nombre or q in stem:
            out.append(p)
            continue
        digitos_q = "".join(c for c in q if c.isdigit())
        if digitos_q and digitos_q in stem.replace(" ", ""):
            out.append(p)
    return out


def obtener_folio_reverso(nombre_archivo: str | Path) -> str:
    """
    Identificador para el reverso del certificado de autenticidad.

    - Toma el nombre del archivo (sin extensión) y solo la parte antes del primer ``_``.
    - Mayúsculas.
    - Si comienza por ``IOA``, inserta un espacio tras ``IOA`` (p. ej. ``IOA5070`` → ``IOA 5070``).
    - Longitud máxima: 9 caracteres.
    """
    stem = Path(nombre_archivo).stem
    if "_" in stem:
        fragmento = stem.split("_", 1)[0]
    else:
        fragmento = stem

    s = fragmento.strip().upper()
    if not s:
        return ""

    if s.startswith("IOA"):
        if len(s) == 3:
            pass
        elif len(s) > 3 and s[3] != " ":
            s = "IOA " + s[3:]

    return s[:9]


def procesar_folio(nombre_archivo: str | Path) -> str:
    """
    Folio para certificado (reverso): antes del primer ``_``, mayúsculas, máx. 9 caracteres,
    espacio tras ``IOA`` (p. ej. ``ioa5070_mapa.pdf`` → ``IOA 5070``).
    """
    return obtener_folio_reverso(nombre_archivo)


def _certificado_iso_portrait_pt(codigo: str) -> tuple[float, float]:
    """Ancho × alto en puntos (origen abajo-izq), ISO 216 vertical."""
    from reportlab.lib.units import mm

    iso_mm = {
        "A0": (841, 1189),
        "A1": (594, 841),
        "A4": (210, 297),
    }
    w_mm, h_mm = iso_mm.get(codigo.strip().upper(), iso_mm["A4"])
    return (w_mm * mm, h_mm * mm)


def _reportlab_fuente_unicode() -> tuple[str, str, str]:
    """
    (cuerpo, negrita, folio_negrita). Prefiere Vera embebida en ReportLab (UTF-8);
    si no, Helvetica/WinAnsi (requiere texto limitado a latin-1).
    """
    try:
        import reportlab
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        fonts_dir = Path(reportlab.__file__).resolve().parent / "fonts"
        vera = fonts_dir / "Vera.ttf"
        verabd = fonts_dir / "VeraBd.ttf"
        if vera.is_file():
            reg = pdfmetrics.getRegisteredFontNames()
            if "VeraRL" not in reg:
                pdfmetrics.registerFont(TTFont("VeraRL", str(vera)))
            if verabd.is_file() and "VeraBdRL" not in reg:
                pdfmetrics.registerFont(TTFont("VeraBdRL", str(verabd)))
            return ("VeraRL", "VeraBdRL", "VeraBdRL")
    except Exception:
        pass
    return ("Helvetica", "Helvetica-Bold", "Times-Bold")


def _texto_canvas_reportlab(s: str, fuente_unicode: bool) -> str:
    if fuente_unicode:
        return s
    return s.encode("latin-1", "replace").decode("latin-1")


def _generar_certificado_fitz_fallback(
    ruta_salida: Path,
    folio: str,
    operador: str,
    cliente: str,
    nombre_mapa: str,
    impresion_mapa_cancelada: bool,
) -> None:
    """Certificado simple si ReportLab no está instalado o falla."""
    import fitz

    ruta_salida.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    try:
        page = doc.new_page(width=595, height=842)
        y = 72.0
        for ln in (
            "CERTIFICADO DE AUTENTICIDAD - REVERSO",
            "",
            f"Folio: {folio}",
            f"Archivo mapa: {nombre_mapa}",
            f"Operador: {operador}",
            f"Cliente / proyecto: {cliente}",
            f"Emitido: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        ):
            page.insert_text((72, y), ln, fontsize=11, color=(0, 0, 0))
            y += 18.0
        if impresion_mapa_cancelada:
            y = max(y + 24.0, 720.0)
            page.insert_text(
                (72, y),
                "CARTA CANCELADA",
                fontsize=16,
                color=(0.85, 0, 0),
            )
        doc.save(str(ruta_salida))
    finally:
        doc.close()


def _generar_certificado_reportlab_canvas(
    ruta_salida: Path,
    folio: str,
    operador: str,
    cliente: str,
    nombre_mapa: str,
    impresion_mapa_cancelada: bool,
    tamano_papel: str | None,
) -> None:
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    f_body, f_bold, f_folio = _reportlab_fuente_unicode()
    fuente_u = f_body == "VeraRL"

    codigo = (tamano_papel or CERTIFICADO_TAMANO_PAPEL).strip().upper()
    ruta_salida.parent.mkdir(parents=True, exist_ok=True)

    W, H = _certificado_iso_portrait_pt(codigo)
    c = canvas.Canvas(str(ruta_salida), pagesize=(W, H))

    ref_w = 210 * mm
    k = max(0.82, min(3.0, W / ref_w))
    kf = k**0.35

    margin_l = max(10 * mm, W * 0.012)
    margin_r = margin_l
    margin_bot = max(8 * mm, H * 0.008)
    margin_top = max(8 * mm, H * 0.008)

    T = lambda s: _texto_canvas_reportlab(s, fuente_u)
    mapa_t = T(nombre_mapa[:100])
    op_t = T(operador[:50])
    cl_t = T(cliente[:50])

    # Cabecera compacta (ASCII en títulos fijos para evitar WinAnsi)
    c.setFillColorRGB(0, 0, 0)
    y_hdr = H - margin_top
    fs_h = max(7.5, 9 * kf)
    c.setFont(f_bold, fs_h)
    c.drawString(margin_l, y_hdr - 4 * mm, "CERTIFICADO DE AUTENTICIDAD - REVERSO")
    c.setFont(f_body, max(7, 8 * kf))
    c.drawString(margin_l, y_hdr - 9 * mm, f"Mapa: {mapa_t}")
    c.drawString(
        margin_l,
        y_hdr - 13 * mm,
        f"Operador: {op_t}  |  Cliente: {cl_t}",
    )
    c.drawString(
        margin_l,
        y_hdr - 17 * mm,
        f"Emitido: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    )

    # —— Banda inferior: franja cancelación + rejilla 6 columnas ——
    cancel_h = (11 * mm * (k**0.12)) if impresion_mapa_cancelada else 0.0
    # Altura útil: máx. ~3 renglones de texto en edición vs sellos 40 mm / QR 30 mm
    content_h = max(40 * mm, 30 * mm + 6 * mm, 20 * mm)

    y_grid_bottom = margin_bot + cancel_h
    y_grid_top = y_grid_bottom + content_h

    if impresion_mapa_cancelada:
        c.setFillColorRGB(0.85, 0, 0)
        c.setFont(f_folio, max(11, 14 * kf))
        c.drawCentredString(
            W / 2,
            margin_bot + cancel_h / 2 - 2 * mm,
            "CARTA CANCELADA",
        )
        c.setFillColorRGB(0, 0, 0)

    inner_w = W - margin_l - margin_r
    x0 = margin_l

    w_sello = 40 * mm
    w_qr = 30 * mm
    w_rem = inner_w - w_sello - w_qr
    if w_rem < 30 * mm:
        w_rem = max(20 * mm, inner_w * 0.5)
        w_sello = min(40 * mm, inner_w * 0.22)
        w_qr = min(30 * mm, inner_w * 0.16)
        w_rem = inner_w - w_sello - w_qr

    wf = w_rem * 0.18
    wn = w_rem * 0.26
    we = w_rem * 0.34
    wg_nom = w_rem * 0.22
    s_cols = wf + wn + we + wg_nom
    wf = wf * w_rem / s_cols
    wn = wn * w_rem / s_cols
    we = we * w_rem / s_cols
    wg = inner_w - wf - w_sello - wn - we - w_qr

    x1 = x0 + wf
    x2 = x1 + w_sello
    x3 = x2 + wn
    x4 = x3 + we
    x5 = x4 + w_qr
    x6 = x5 + wg

    # Líneas verticales finas solo entre columnas (5 trazos)
    c.setStrokeColorRGB(0.55, 0.55, 0.55)
    c.setLineWidth(0.35)
    for xv in (x1, x2, x3, x4, x5):
        c.line(xv, y_grid_bottom, xv, y_grid_top)

    # Col 1 — Folio (negrita, destacado)
    folio_pt = max(10, 13 * kf)
    c.setFont(f_folio, folio_pt)
    c.drawCentredString(
        (x0 + x1) / 2,
        y_grid_bottom + content_h / 2 - folio_pt * 0.15,
        T(folio),
    )

    # Col 2 — Hueco lógico 4×4 cm (ESPACIO_SELLO_EMPRESA); columna x1–x2, sin trazo de caja

    # Col 3 — Nombre placeholder (máx. 40 caracteres)
    c.setFont(f_body, max(7, 8 * kf))
    nombre_banda = "XXXXXX"[:40]
    c.drawCentredString(
        (x2 + x3) / 2,
        y_grid_bottom + content_h / 2 - 1 * mm,
        nombre_banda,
    )

    # Col 4 — Tres filas de texto (placeholders salvo fecha impresión)
    fecha_imp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lineas_edicion = (
        "Edición: [Dato]",
        "Fecha Publicación: [Fecha]",
        f"Fecha Impresión: {fecha_imp}",
    )
    fs_ed = max(7, 8 * kf)
    c.setFont(f_body, fs_ed)
    pad_x = max(1.2 * mm, (x4 - x3) * 0.04)
    y_text = y_grid_top - 4 * mm
    leading = fs_ed * 1.15
    for i, ln in enumerate(lineas_edicion):
        c.drawString(x3 + pad_x, y_text - i * leading, T(ln))

    # Col 5 — Hueco lógico 3×3 cm (ESPACIO_QR); columna x4–x5, sin trazo de caja

    # Col 6 — Esquema: horizontal + tres verticales (extremos y centro)
    c.setStrokeColorRGB(0, 0, 0)
    c.setLineWidth(0.45)
    pad_g = max(1.5 * mm, wg * 0.06)
    gx0 = x5 + pad_g
    gx1 = x6 - pad_g
    gy_axis = y_grid_bottom + content_h * 0.52
    hal = min(12 * mm, content_h * 0.38)
    c.line(gx0, gy_axis, gx1, gy_axis)
    span = gx1 - gx0
    vx_positions = (
        gx0 + span * 0.1,
        gx0 + span * 0.5,
        gx1 - span * 0.1,
    )
    for vx_i in vx_positions:
        c.line(vx_i, gy_axis - hal, vx_i, gy_axis + hal)

    c.save()


def generar_certificado_autenticidad_pdf(
    ruta_salida: Path,
    folio: str,
    operador: str,
    cliente: str,
    nombre_mapa: str,
    impresion_mapa_cancelada: bool,
    tamano_papel: str | None = None,
) -> None:
    """
    Certificado con banda técnica inferior (ReportLab).
    Si falta ReportLab o falla el dibujo (p. ej. fuentes), usa respaldo PyMuPDF.
    """
    try:
        _generar_certificado_reportlab_canvas(
            ruta_salida,
            folio,
            operador,
            cliente,
            nombre_mapa,
            impresion_mapa_cancelada,
            tamano_papel,
        )
    except ImportError:
        _generar_certificado_fitz_fallback(
            ruta_salida,
            folio,
            operador,
            cliente,
            nombre_mapa,
            impresion_mapa_cancelada,
        )
    except Exception:
        _generar_certificado_fitz_fallback(
            ruta_salida,
            folio,
            operador,
            cliente,
            nombre_mapa,
            impresion_mapa_cancelada,
        )


def _limpiar_linea_listado(texto: str) -> str:
    """Quita invisibles (ZWSP, etc.), normaliza espacios y recorta."""
    t = (
        texto.replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\ufeff", "")
    )
    return " ".join(t.split()).strip()


def extraer_lineas_desde_pdf_listado(ruta_pdf: Path) -> list[str]:
    """
    Extrae texto de todas las páginas del PDF de listado, una entrada por línea
    no vacía (sin duplicados exactos, en orden de aparición).
    """
    import fitz

    doc = fitz.open(str(ruta_pdf))
    try:
        orden: list[str] = []
        visto: set[str] = set()
        for page in doc:
            bloque = page.get_text()
            for raw in bloque.splitlines():
                lim = _limpiar_linea_listado(raw)
                if not lim:
                    continue
                clave = lim.casefold()
                if clave in visto:
                    continue
                visto.add(clave)
                orden.append(lim)
        return orden
    finally:
        doc.close()


def enlace_inteligente_cartas(linea: str, carpeta: Path) -> tuple[Path | None, str]:
    """
    Si la línea es 'MAPA-A' o termina en .pdf, busca un *.pdf en /cartas con el mismo
    nombre de archivo sin distinguir mayúsculas/minúsculas.
    """
    s = _limpiar_linea_listado(linea)
    if not s:
        return None, ""
    if s.lower().endswith(".pdf"):
        stem_busqueda = Path(s).stem
    else:
        stem_busqueda = s
    clave = stem_busqueda.casefold()
    if not carpeta.is_dir():
        return None, stem_busqueda
    for p in carpeta.glob("*.pdf"):
        if p.stem.casefold() == clave:
            return p.resolve(), p.stem
    return None, stem_busqueda


def cargar_listado_desde_pdf_lista(
    ruta_listado_pdf: str | Path,
    carpeta_cartas: str | Path,
) -> tuple[list[dict[str, Path | str]], list[str]]:
    """
    Lee el PDF de listado, limpia líneas y enlaza con ``{nombre}.pdf`` en /cartas.

    Returns:
        (lista {"nombre", "ruta"}, nombres sin archivo en cartas)
    """
    carpeta = Path(carpeta_cartas)
    ruta = Path(ruta_listado_pdf)
    try:
        lineas = extraer_lineas_desde_pdf_listado(ruta)
    except Exception as e:
        raise OSError(f"No se pudo leer el PDF de listado: {e}") from e
    encontrados: list[dict[str, Path | str]] = []
    sin_archivo: list[str] = []
    sin_archivo_visto: set[str] = set()
    rutas_anadidas: set[Path] = set()

    for linea in lineas:
        pdf_path, nombre = enlace_inteligente_cartas(linea, carpeta)
        if pdf_path is not None:
            if pdf_path not in rutas_anadidas:
                rutas_anadidas.add(pdf_path)
                encontrados.append({"nombre": nombre, "ruta": pdf_path})
        elif nombre and nombre.casefold() not in sin_archivo_visto:
            sin_archivo_visto.add(nombre.casefold())
            sin_archivo.append(nombre)

    return encontrados, sin_archivo


def pdf_primera_pagina_pil(ruta: Path, max_side: int = 220):
    """Primera página del PDF a PIL en memoria (PyMuPDF + BytesIO, sin archivo temporal)."""
    try:
        import fitz
        from PIL import Image
    except ImportError as e:
        raise RuntimeError(
            "Instale dependencias: pip install pymupdf pillow"
        ) from e

    data = ruta.read_bytes()
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        page = doc[0]
        pix = page.get_pixmap(matrix=fitz.Matrix(1.25, 1.25), alpha=False)
        buf = io.BytesIO(pix.tobytes("png"))
        im = Image.open(buf).convert("RGB")
    finally:
        doc.close()
    im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return im


class AppMapasPro(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("SECURITY PRINT v3.0 - DISTRIBUIDORA DE MAPAS")
        self.geometry("1120x820")
        ctk.set_appearance_mode("dark")

        CARPETA_MAPAS.mkdir(parents=True, exist_ok=True)
        CARPETA_LISTADOS.mkdir(parents=True, exist_ok=True)
        CARPETA_CERTIFICADOS.mkdir(parents=True, exist_ok=True)
        crear_sistema_control(_ruta_db(), verbose=False)
        asegurar_tabla_auditoria_gui()

        self.ruta_seleccionada: Path | None = None
        self._ruta_seleccion_resolved: Path | None = None
        self.impresiones_exitosas_listado_pdf: int = 0
        self._preview_ctk_image: ctk.CTkImage | None = None
        self._search_after_id: str | None = None
        self._btns_lista: dict[Path, ctk.CTkButton] = {}
        self._paths_solo_listado: list[Path] | None = None
        self._sesion_impresos_ok: set[Path] = set()
        self._ui_bloqueada: bool = False
        self._certificado_pendiente_impresion: bool = False
        self._ruta_certificado_actual: Path | None = None
        self._mapa_flujo_pr: Path | None = None
        self._mapa_flujo_nombre: str = ""
        self._folio_flujo: str = ""
        self._usuario_flujo: str = ""
        self._cliente_flujo: str = ""

        self.sidebar = ctk.CTkFrame(self, width=200, corner_radius=0)
        self.sidebar.pack(side="left", fill="y")

        self.logo_label = ctk.CTkLabel(
            self.sidebar,
            text="MAP-CONTROL\nPRO",
            font=("Impact", 28),
            text_color="#1f538d",
        )
        self.logo_label.pack(fill="x", padx=20, pady=5)

        self.main_frame = ctk.CTkFrame(self, corner_radius=15, fg_color="#1e1e2e")
        self.main_frame.pack(side="right", fill="both", expand=True, padx=20, pady=20)

        self.txt_log = ctk.CTkTextbox(
            self.main_frame,
            height=120,
            font=("Consolas", 11),
            fg_color="#000000",
            text_color="#00FF00",
        )
        self.txt_log.pack(side="bottom", fill="x", padx=20, pady=8)
        try:
            self.txt_log._textbox.tag_configure(
                "log_seguridad_ok", foreground="#7fff7f"
            )
        except Exception:
            self._log_tag_seguridad_ok = None
        else:
            self._log_tag_seguridad_ok = "log_seguridad_ok"

        self.header = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.header.pack(fill="x", padx=20, pady=(8, 4))

        self.label_titulo = ctk.CTkLabel(
            self.header,
            text="ORDEN DE IMPRESIÓN",
            font=("Arial", 20, "bold"),
            anchor="w",
        )
        self.label_titulo.pack(side="left", fill="x", expand=True)

        self.fila_header_controles = ctk.CTkFrame(self.header, fg_color="transparent")
        self.fila_header_controles.pack(side="right")

        self.btn_cargar = self._btn_moderno(
            self.fila_header_controles,
            "📂 Cargar listado (PDF)",
            self.cargar_lista_pedidos,
            width=200,
        )
        self.btn_cargar.pack(side="left", padx=(0, 8))

        self.btn_reiniciar = self._btn_moderno(
            self.fila_header_controles,
            "🔄 REINICIAR",
            self.reiniciar_interfaz,
            width=120,
        )
        self.btn_reiniciar.pack(side="left")

        self.body = ctk.CTkFrame(self.main_frame, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=20, pady=8)

        self.col_izq = ctk.CTkFrame(self.body, fg_color="transparent")
        self.col_izq.pack(side="left", fill="both", expand=True, padx=(0, 12))

        self.col_der = ctk.CTkFrame(self.body, fg_color="#252536", corner_radius=12, width=268)
        self.col_der.pack(side="right", fill="y")
        self.col_der.pack_propagate(False)

        self.entry_user = ctk.CTkEntry(
            self.col_izq,
            placeholder_text="NOMBRE DEL OPERADOR (usuario en BD)",
            height=36,
        )
        self.entry_user.pack(fill="x", padx=20, pady=4)

        self.entry_cliente = ctk.CTkEntry(
            self.col_izq,
            placeholder_text="NOMBRE DEL CLIENTE / PROYECTO",
            height=36,
        )
        self.entry_cliente.pack(fill="x", padx=20, pady=4)

        ctk.CTkLabel(
            self.col_izq,
            text="Buscador (escriba para filtrar /cartas; ▼ despliega u oculta resultados):",
            anchor="w",
        ).pack(fill="x", padx=20, pady=(6, 2))

        self.fila_buscar = ctk.CTkFrame(self.col_izq, fg_color="transparent")
        self.fila_buscar.pack(fill="x", padx=20, pady=4)

        self.entry_buscar = ctk.CTkEntry(
            self.fila_buscar,
            placeholder_text="Nombre o código…",
            height=36,
        )
        self.entry_buscar.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.entry_buscar.bind("<KeyRelease>", self._on_busqueda_key)

        self._panel_resultados_abierto = False
        self.btn_toggle_resultados = ctk.CTkButton(
            self.fila_buscar,
            text="▼",
            width=40,
            height=36,
            font=("Segoe UI", 16),
            fg_color="#2a2a40",
            hover_color="#3d3d55",
            state="disabled",
            command=self._toggle_panel_resultados_busqueda,
        )
        self.btn_toggle_resultados.pack(side="right")

        self.frame_resultados = ctk.CTkFrame(self.col_izq, fg_color="transparent")

        self.scroll_lista = ctk.CTkScrollableFrame(
            self.frame_resultados,
            fg_color="#18182a",
            corner_radius=8,
            height=_ALTURA_SCROLL_RESULTADOS,
        )
        self.scroll_lista.pack(fill="both", expand=True)

        self.fila_seleccion = ctk.CTkFrame(self.col_izq, fg_color="transparent")
        self.fila_seleccion.pack(fill="x", padx=20, pady=4)

        self.label_mapa_sel = ctk.CTkLabel(
            self.fila_seleccion,
            text="Mapa seleccionado: —",
            anchor="w",
            font=("Consolas", 12),
        )
        self.label_mapa_sel.pack(side="left", fill="x", expand=True, padx=(0, 12))

        self.label_pendientes_listado = ctk.CTkLabel(
            self.fila_seleccion,
            text="",
            font=("Segoe UI", 12, "bold"),
            text_color="#b8b8d0",
            anchor="e",
        )
        self.label_pendientes_listado.pack(side="right")

        self.label_carpeta = ctk.CTkLabel(
            self.col_izq,
            text=(
                f"Mapas (/cartas): {CARPETA_MAPAS}\n"
                f"PDF listado: {CARPETA_LISTADOS}"
            ),
            font=("Consolas", 9),
            text_color="gray",
            anchor="w",
            justify="left",
        )
        self.label_carpeta.pack(fill="x", padx=20, pady=4)

        self.label_prev_titulo = ctk.CTkLabel(
            self.col_der, text="Vista previa", font=("Arial", 14, "bold")
        )
        self.label_prev_titulo.pack(fill="x", padx=16, pady=8)

        self.label_preview = ctk.CTkLabel(
            self.col_der,
            text="Busque en /cartas\ny pulse ▼ para ver\ncoincidencias",
            width=220,
            height=220,
            fg_color="#0d0d12",
            corner_radius=8,
        )
        self.label_preview.pack(fill="x", padx=16, pady=8)

        self.btn_imprimir = ctk.CTkButton(
            self.col_der,
            text="📄 Imprimir",
            height=48,
            font=("Segoe UI Semibold", 14),
            fg_color="#1f538d",
            hover_color="#2563a8",
            state="disabled",
            command=self._on_boton_imprimir_principal,
        )
        self.btn_imprimir.pack(fill="x", padx=16, pady=(4, 12))

        self.escribir_log(
            "Sistema en línea. Busque en /cartas y use ▼ para desplegar resultados (máx. 3 filas visibles)."
        )
        self.refrescar_lista_mapas()

        self.protocol("WM_DELETE_WINDOW", self._cerrar_aplicacion)

    def _btn_moderno(
        self,
        master,
        text: str,
        command,
        width: int | None = None,
    ) -> ctk.CTkButton:
        kw: dict = {
            "fg_color": "transparent",
            "border_width": 1,
            "border_color": "#4a4a62",
            "hover_color": "#2a2a3d",
            "text_color": "#e8e8f0",
            "height": 40,
            "font": ("Segoe UI", 13),
            "command": command,
        }
        if width is not None:
            kw["width"] = width
        return ctk.CTkButton(master, text=text, **kw)

    def escribir_log(self, mensaje: str, *, seguridad_ok: bool = False) -> None:
        hora = datetime.now().strftime("%H:%M:%S")
        linea = f"[{hora}] {mensaje}\n"
        tag = getattr(self, "_log_tag_seguridad_ok", None) if seguridad_ok else None
        if tag:
            self.txt_log.insert("end", linea, (tag,))
        else:
            self.txt_log.insert("end", linea)
        self.txt_log.see("end")

    def reiniciar_interfaz(self) -> None:
        self._ui_bloqueada = False
        self._certificado_pendiente_impresion = False
        self._ruta_certificado_actual = None
        self._mapa_flujo_pr = None
        self._mapa_flujo_nombre = ""
        self._folio_flujo = ""
        self._usuario_flujo = ""
        self._cliente_flujo = ""
        self._paths_solo_listado = None
        self._sesion_impresos_ok.clear()
        self.impresiones_exitosas_listado_pdf = 0
        self.entry_user.delete(0, "end")
        self.entry_cliente.delete(0, "end")
        self.entry_buscar.delete(0, "end")
        self.ruta_seleccionada = None
        self._ruta_seleccion_resolved = None
        self.label_mapa_sel.configure(text="Mapa seleccionado: —")
        self.btn_imprimir.configure(
            text="📄 Imprimir",
            state="disabled",
            command=self._on_boton_imprimir_principal,
        )
        self._vista_previa_inactiva()
        self._actualizar_label_pendientes()
        self.refrescar_lista_mapas()
        self.escribir_log(
            "🔄 REINICIAR: listado externo desactivado, contador de sesión en 0, lista refrescada."
        )

    def _on_boton_imprimir_principal(self) -> None:
        if self._certificado_pendiente_impresion:
            self._ejecutar_imprimir_certificado_reverso()
        else:
            self.ejecutar_imprimir_seleccion()

    def _on_busqueda_key(self, _event=None) -> None:
        if self._ui_bloqueada:
            return
        if self._search_after_id is not None:
            try:
                self.after_cancel(self._search_after_id)
            except Exception:
                pass
        self._search_after_id = self.after(100, self._debounce_refrescar)

    def _debounce_refrescar(self) -> None:
        self._search_after_id = None
        self.refrescar_lista_mapas()

    def _base_paths_lista(self) -> list[Path]:
        if not CARPETA_MAPAS.is_dir():
            return []
        if self._paths_solo_listado is not None:
            return [p for p in self._paths_solo_listado if p.is_file()]
        return listar_pdfs_carpeta()

    def _paths_visibles(self) -> list[Path]:
        q = self.entry_buscar.get().strip()
        if not q:
            return []
        return filtrar_pdfs(self._base_paths_lista(), q)

    def _sincronizar_visibilidad_panel_resultados(self) -> None:
        q = self.entry_buscar.get().strip()
        if not q:
            self.frame_resultados.pack_forget()
            return
        if self._panel_resultados_abierto:
            self.frame_resultados.pack(fill="x", padx=20, pady=4, after=self.fila_buscar)
        else:
            self.frame_resultados.pack_forget()

    def _toggle_panel_resultados_busqueda(self) -> None:
        if self._ui_bloqueada:
            return
        if not self.entry_buscar.get().strip():
            return
        self._panel_resultados_abierto = not self._panel_resultados_abierto
        self.btn_toggle_resultados.configure(
            text="▲" if self._panel_resultados_abierto else "▼"
        )
        self._sincronizar_visibilidad_panel_resultados()

    def _retirar_impreso_del_filtro_listado(self, pr: Path) -> bool:
        """Si hay listado PDF activo y el archivo está en la lista, lo quita. True si se retiró."""
        if self._paths_solo_listado is None:
            return False
        n0 = len(self._paths_solo_listado)
        self._paths_solo_listado = [
            p for p in self._paths_solo_listado if p.resolve() != pr
        ]
        return len(self._paths_solo_listado) < n0

    def _actualizar_label_pendientes(self) -> None:
        if self._paths_solo_listado is not None:
            self.label_pendientes_listado.configure(
                text=f"Pendientes: {len(self._paths_solo_listado)}"
            )
        else:
            self.label_pendientes_listado.configure(text="")

    def _aplicar_limpieza_seguridad_post_impresion(self) -> None:
        """Tras enviar a Windows: vacía búsqueda, oculta resultados, limpia selección y vista previa."""
        self.entry_buscar.delete(0, "end")
        self._panel_resultados_abierto = False
        self.btn_toggle_resultados.configure(text="▼", state="disabled")
        self.frame_resultados.pack_forget()
        self.refrescar_lista_mapas()

    def refrescar_lista_mapas(self) -> None:
        if self._ui_bloqueada:
            return
        for w in self.scroll_lista.winfo_children():
            w.destroy()
        self._btns_lista.clear()

        q = self.entry_buscar.get().strip()
        if not q:
            self._panel_resultados_abierto = False
            self.btn_toggle_resultados.configure(text="▼", state="disabled")
            self.frame_resultados.pack_forget()
            self._limpiar_seleccion_lista()
            self._actualizar_label_pendientes()
            return

        self.btn_toggle_resultados.configure(state="normal")

        if not CARPETA_MAPAS.is_dir():
            ctk.CTkLabel(
                self.scroll_lista,
                text="Carpeta /cartas no disponible",
                text_color="gray",
            ).pack(padx=8, pady=12)
            self._limpiar_seleccion_lista()
            self._sincronizar_visibilidad_panel_resultados()
            return

        visibles = self._paths_visibles()
        if not visibles:
            ctk.CTkLabel(
                self.scroll_lista,
                text="Ningún PDF coincide con la búsqueda",
                text_color="gray",
            ).pack(padx=8, pady=12)
            self._limpiar_seleccion_lista()
            self._sincronizar_visibilidad_panel_resultados()
            return

        sel = self._ruta_seleccion_resolved
        for p in visibles:
            key = p.resolve()
            es_sel = sel is not None and key == sel

            btn = ctk.CTkButton(
                self.scroll_lista,
                text=p.name,
                anchor="w",
                height=_ALTURA_BOTON_LISTA_PDF,
                font=("Consolas", 12),
                fg_color="#1f538d" if es_sel else "#2a2a40",
                hover_color="#2563a8" if es_sel else "#3d3d55",
                border_width=0,
                command=lambda p=p: self.seleccionar_mapa_desde_lista(p),
            )
            btn.pack(fill="x", padx=4, pady=_PADY_BOTON_LISTA)
            self._btns_lista[key] = btn

        if sel is not None and sel not in self._btns_lista:
            self._limpiar_seleccion_lista()

        self._actualizar_label_pendientes()
        self._sincronizar_visibilidad_panel_resultados()

    def _limpiar_seleccion_lista(self) -> None:
        self.ruta_seleccionada = None
        self._ruta_seleccion_resolved = None
        self.label_mapa_sel.configure(text="Mapa seleccionado: —")
        self.btn_imprimir.configure(state="disabled")
        self._vista_previa_inactiva()

    def seleccionar_mapa_desde_lista(self, path: Path) -> None:
        if self._ui_bloqueada:
            return
        if not path.is_file():
            return
        self.ruta_seleccionada = path
        self._ruta_seleccion_resolved = path.resolve()
        self.label_mapa_sel.configure(text=f"Mapa seleccionado: {path.name}")
        self.btn_imprimir.configure(state="normal")
        folio_rev = procesar_folio(path)
        self.escribir_log(
            f"[FOLIO REVERSO] '{folio_rev}' (archivo: {path.name})"
        )
        for key, btn in self._btns_lista.items():
            es = key == self._ruta_seleccion_resolved
            btn.configure(
                fg_color="#1f538d" if es else "#2a2a40",
                hover_color="#2563a8" if es else "#3d3d55",
            )
        self._cargar_vista_previa_async(path)

    def _vista_previa_inactiva(self) -> None:
        self._preview_req_id = getattr(self, "_preview_req_id", 0) + 1
        self._preview_ctk_image = None
        self._preview_pil_ref = None
        try:
            self.label_preview.configure(
                image=None,
                text="Busque en /cartas\ny pulse ▼ para ver\ncoincidencias",
            )
        except Exception:
            pass

    def _cargar_vista_previa_async(self, path: Path) -> None:
        self._preview_req_id = getattr(self, "_preview_req_id", 0) + 1
        req = self._preview_req_id

        def trabajo():
            try:
                pil = pdf_primera_pagina_pil(path, max_side=220)
            except Exception as e:
                self.after(0, lambda: self._preview_error(str(e), req))
                return

            def aplicar():
                if req != getattr(self, "_preview_req_id", 0):
                    return
                try:
                    if not self.winfo_exists():
                        return
                except Exception:
                    return
                self._preview_pil_ref = pil
                self._preview_ctk_image = ctk.CTkImage(
                    light_image=pil,
                    dark_image=pil,
                    size=(pil.width, pil.height),
                )
                try:
                    self.label_preview.configure(
                        image=self._preview_ctk_image, text=""
                    )
                except Exception:
                    pass

            self.after(0, aplicar)

        threading.Thread(target=trabajo, daemon=True).start()

    def _preview_error(self, msg: str, req: int | None = None) -> None:
        if req is not None and req != getattr(self, "_preview_req_id", 0):
            return
        try:
            if self.winfo_exists():
                self.label_preview.configure(
                    image=None,
                    text=f"Vista previa\nno disponible\n{msg[:40]}",
                )
        except Exception:
            pass

    def cargar_lista_pedidos(self) -> None:
        if self._ui_bloqueada:
            return
        inicial = str(CARPETA_LISTADOS.resolve())
        if not Path(inicial).is_dir():
            CARPETA_LISTADOS.mkdir(parents=True, exist_ok=True)

        ruta = filedialog.askopenfilename(
            title="PDF de listado de mapas",
            initialdir=inicial,
            filetypes=[
                ("PDF listado", "*.pdf"),
                ("Todos los archivos", "*.*"),
            ],
        )
        if not ruta:
            return
        path = Path(ruta)
        if path.suffix.lower() != ".pdf":
            self.escribir_log("⚠️ Listado: el archivo debe ser PDF.")
            return

        try:
            items, sin_pdf = cargar_listado_desde_pdf_lista(path, CARPETA_MAPAS)
        except OSError as e:
            self.escribir_log(f"❌ Listado PDF: {e}")
            return
        except Exception as e:
            self.escribir_log(
                f"❌ Listado PDF: no se pudo leer (¿PyMuPDF?). {e}"
            )
            return

        orden: list[Path] = []
        visto: set[Path] = set()
        for item in items:
            pdf = item["ruta"]
            assert isinstance(pdf, Path)
            r = pdf.resolve()
            if r not in visto:
                visto.add(r)
                orden.append(pdf)

        if not orden:
            self.escribir_log(
                "Listado PDF: ningún mapa enlazado con PDF en /cartas."
            )
            return

        self._paths_solo_listado = list(orden)
        self.entry_buscar.delete(0, "end")
        self._actualizar_label_pendientes()

        for nombre in sin_pdf:
            self.escribir_log(
                f"⚠️ El mapa [{nombre}] no está en la carpeta de origen"
            )

        self.escribir_log(
            f"📂 Listado PDF: {len(orden)} mapas enlazados; "
            f"sin archivo en /cartas: {len(sin_pdf)}."
        )
        self.refrescar_lista_mapas()

        if sin_pdf:
            self.escribir_log(
                f"Listado: con PDF en /cartas: {len(orden)}; "
                f"sin PDF en /cartas: {len(sin_pdf)}."
            )

    def _bloquear_ui_flujo_mapa(self) -> None:
        self._ui_bloqueada = True
        self.entry_buscar.configure(state="disabled")
        self.btn_toggle_resultados.configure(state="disabled")
        self.btn_cargar.configure(state="disabled")
        self.btn_reiniciar.configure(state="disabled")
        for b in self._btns_lista.values():
            b.configure(state="disabled")
        self.entry_user.configure(state="disabled")
        self.entry_cliente.configure(state="disabled")
        self.btn_imprimir.configure(state="disabled")

    def _desbloquear_ui_por_fallo_generacion_cert(self) -> None:
        self._ui_bloqueada = False
        self._certificado_pendiente_impresion = False
        self._ruta_certificado_actual = None
        self._mapa_flujo_pr = None
        self._mapa_flujo_nombre = ""
        self._folio_flujo = ""
        self.entry_buscar.configure(state="normal")
        self.btn_cargar.configure(state="normal")
        self.btn_reiniciar.configure(state="normal")
        self.entry_user.configure(state="normal")
        self.entry_cliente.configure(state="normal")
        if self.entry_buscar.get().strip():
            self.btn_toggle_resultados.configure(state="normal")
        else:
            self.btn_toggle_resultados.configure(state="disabled")
        tien_sel = (
            self.ruta_seleccionada is not None
            and self.ruta_seleccionada.is_file()
        )
        self.btn_imprimir.configure(
            text="📄 Imprimir",
            state="normal" if tien_sel else "disabled",
            command=self._on_boton_imprimir_principal,
        )
        self.refrescar_lista_mapas()

    def _finalizar_flujo_dos_pasos_y_reactivar(self) -> None:
        usuario = self._usuario_flujo
        cliente = self._cliente_flujo
        nombre_mapa = self._mapa_flujo_nombre or ""
        pr = self._mapa_flujo_pr

        if pr is not None and pr not in self._sesion_impresos_ok:
            self._sesion_impresos_ok.add(pr)
            retirado = self._retirar_impreso_del_filtro_listado(pr)
            if retirado:
                self.impresiones_exitosas_listado_pdf += 1

        try:
            guardar_auditoria_gui(
                usuario, cliente, nombre_mapa, "CICLO_MAPA_CERTIFICADO"
            )
        except sqlite3.Error as e:
            self.escribir_log(f"ERROR auditoría GUI: {e}")

        self._ui_bloqueada = False
        self._aplicar_limpieza_seguridad_post_impresion()

        self._certificado_pendiente_impresion = False
        self._ruta_certificado_actual = None
        self._mapa_flujo_pr = None
        self._mapa_flujo_nombre = ""
        self._folio_flujo = ""
        self._usuario_flujo = ""
        self._cliente_flujo = ""

        self.btn_imprimir.configure(
            text="📄 Imprimir",
            state="disabled",
            command=self._on_boton_imprimir_principal,
        )
        self._actualizar_label_pendientes()
        self.escribir_log(
            "[SEGURIDAD] Archivo procesado y retirado de la memoria activa"
        )
        self.escribir_log("Sistema reactivado", seguridad_ok=True)

    def _ejecutar_imprimir_certificado_reverso(self) -> None:
        cert = self._ruta_certificado_actual
        if cert is None or not cert.is_file():
            self._finalizar_flujo_dos_pasos_y_reactivar()
            return

        self.escribir_log(
            f"Abriendo diálogo de impresión del certificado (reverso): {cert.name}"
        )
        try:
            import win32api
        except ImportError:
            self.escribir_log(
                "❌ Certificado: instale pywin32 (pip install pywin32)."
            )
            self._finalizar_flujo_dos_pasos_y_reactivar()
            return

        shell_ok = False
        try:
            rc = int(
                win32api.ShellExecute(
                    0, "print", str(cert.resolve()), None, ".", 0
                )
            )
            shell_ok = rc > 32
        except Exception as e:
            self.escribir_log(str(e))

        if shell_ok:
            self.escribir_log(
                "Diálogo de impresión del certificado (reverso) cerrado."
            )
        else:
            self.escribir_log(
                "Impresión del certificado no iniciada o rechazada por el sistema."
            )

        self._finalizar_flujo_dos_pasos_y_reactivar()

    def _on_certificado_pdf_listo(
        self, ruta_cert: Path, mapa_cancelado: bool, gen: int
    ) -> None:
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if gen != getattr(self, "_cert_pdf_gen", 0):
            return
        if not self._ui_bloqueada:
            return
        if mapa_cancelado:
            self.escribir_log(
                "Certificado generado (incluye CARTA CANCELADA al final).",
                seguridad_ok=True,
            )
        else:
            self.escribir_log(
                "Certificado generado (sin CARTA CANCELADA).",
                seguridad_ok=True,
            )
        self._ruta_certificado_actual = ruta_cert
        self._certificado_pendiente_impresion = True
        self._cargar_vista_previa_async(ruta_cert)
        self.btn_imprimir.configure(
            text="📄 IMPRIMIR CERTIFICADO (REVERSO)",
            state="normal",
            command=self._on_boton_imprimir_principal,
        )

    def _on_error_certificado_pdf(self, err: str, gen: int) -> None:
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        if gen != getattr(self, "_cert_pdf_gen", 0):
            return
        self._desbloquear_ui_por_fallo_generacion_cert()
        self.escribir_log(f"❌ Certificado PDF: {err}")

    def _generar_certificado_pdf_segundo_plano(
        self,
        ruta_cert: Path,
        folio: str,
        usuario: str,
        cliente: str,
        nombre: str,
        mapa_cancelado: bool,
    ) -> None:
        self._cert_pdf_gen = getattr(self, "_cert_pdf_gen", 0) + 1
        gen = self._cert_pdf_gen
        self.escribir_log("Generando PDF del certificado en segundo plano…")

        def trabajo() -> None:
            try:
                generar_certificado_autenticidad_pdf(
                    ruta_cert,
                    folio,
                    usuario,
                    cliente,
                    nombre,
                    mapa_cancelado,
                )
            except Exception as e:
                self.after(
                    0,
                    lambda err=str(e), g=gen: self._on_error_certificado_pdf(
                        err, g
                    ),
                )
                return
            self.after(
                0,
                lambda g=gen,
                p=ruta_cert,
                c=mapa_cancelado: self._on_certificado_pdf_listo(p, c, g),
            )

        threading.Thread(target=trabajo, daemon=True).start()

    def ejecutar_imprimir_seleccion(self) -> None:
        if self._certificado_pendiente_impresion:
            return
        usuario = self.entry_user.get().strip()
        cliente = self.entry_cliente.get().strip()
        if not usuario or not cliente:
            self.escribir_log(
                "Impresión omitida: complete operador y cliente para auditoría."
            )
            return

        path = self.ruta_seleccionada
        if path is None or not path.is_file():
            self.escribir_log("Impresión omitida: seleccione un mapa en la lista.")
            return

        nombre = path.name
        pr = path.resolve()

        if pr in self._sesion_impresos_ok:
            self.escribir_log(
                "Impresión omitida: este mapa ya se procesó en la sesión. "
                "Use REINICIAR para volver a imprimirlo."
            )
            return

        try:
            import win32api
        except ImportError:
            msg = "Instale pywin32 (pip install pywin32)."
            self.escribir_log(f"❌ {msg}")
            return

        self._bloquear_ui_flujo_mapa()

        folio = procesar_folio(path)
        self.escribir_log("Folio extraído", seguridad_ok=True)

        self._mapa_flujo_pr = pr
        self._mapa_flujo_nombre = nombre
        self._folio_flujo = folio
        self._usuario_flujo = usuario
        self._cliente_flujo = cliente

        self.escribir_log(
            f"Abriendo configuración de hardware para [{nombre}]"
        )

        ruta_pdf = str(pr)
        shell_ok = False
        shell_msg = ""
        try:
            rc = int(win32api.ShellExecute(0, "print", ruta_pdf, None, ".", 0))
            shell_ok = rc > 32
            if not shell_ok:
                shell_msg = f"ShellExecute falló (código {rc})."
        except Exception as e:
            shell_msg = str(e)

        mapa_cancelado = not shell_ok
        if mapa_cancelado:
            if shell_msg:
                self.escribir_log(f"❌ {shell_msg}")
            self.escribir_log(
                "Impresión cancelada: la carta no se envió a impresora "
                "(o el diálogo del sistema falló).",
                seguridad_ok=True,
            )
        else:
            self.escribir_log(
                "Diálogo de impresión del mapa cerrado; generando certificado."
            )

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe = "".join(
            c if c.isalnum() or c in "._-" else "_" for c in folio
        )[:20]
        ruta_cert = CARPETA_CERTIFICADOS / f"CERT_{safe}_{stamp}.pdf"
        self._generar_certificado_pdf_segundo_plano(
            ruta_cert,
            folio,
            usuario,
            cliente,
            nombre,
            mapa_cancelado,
        )

    def _escribir_reporte_dia(self) -> None:
        ahora = datetime.now()
        lineas = [
            f"Reporte del día {ahora.strftime('%Y-%m-%d')}",
            f"Generado al cerrar la aplicación: {ahora.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "Resumen - listado PDF -> /cartas:",
            f"  Impresiones registradas con listado PDF activo (ShellExecute): {self.impresiones_exitosas_listado_pdf}",
            "",
        ]
        texto = "\n".join(lineas) + "\n"
        base = Path(__file__).resolve().parent
        candidatos = [
            ARCHIVO_REPORTE_DIA,
            base / "reporte_dia_SECURITY_PRINT.txt",
            Path(tempfile.gettempdir()) / "reporte_dia_SECURITY_PRINT.txt",
        ]
        errores: list[str] = []
        for dest in candidatos:
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(texto, encoding="utf-8", newline="\n")
                self._ultimo_reporte_ruta = dest
                return
            except OSError as e:
                errores.append(f"{dest}: {e}")
        raise OSError(" | ".join(errores) if errores else "Sin destino de reporte")

    def _cerrar_aplicacion(self) -> None:
        try:
            self._escribir_reporte_dia()
            try:
                ruta_rep = getattr(self, "_ultimo_reporte_ruta", ARCHIVO_REPORTE_DIA)
                self.escribir_log(f"Reporte del día guardado: {ruta_rep}")
            except Exception:
                pass
        except Exception as e:
            try:
                self.escribir_log(f"❌ Reporte del día: {e}")
            except Exception:
                pass
        try:
            self.update_idletasks()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    app = AppMapasPro()
    app.mainloop()
