"""
MAP-CONTROL PRO v4.0 — Lista /cartas, vista previa y diálogo de impresión del sistema.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import customtkinter as ctk
import fitz  # PyMuPDF
from PIL import Image

try:
    import win32api
except ImportError:
    win32api = None  # type: ignore


class SistemaImpresionMapas(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        self.title("MAP-CONTROL PRO v4.0")
        self.geometry("900x700")
        ctk.set_appearance_mode("dark")

        base = Path(__file__).resolve().parent
        self.ruta_cartas = base / "cartas"
        self.ruta_cartas.mkdir(parents=True, exist_ok=True)

        self.archivo_seleccionado: str | None = None
        self._preview_ctk_image: ctk.CTkImage | None = None

        self.frame_izq = ctk.CTkFrame(self, width=400)
        self.frame_izq.pack(side="left", fill="both", padx=10, pady=10)

        self.lbl_buscar = ctk.CTkLabel(
            self.frame_izq, text="🔍 BUSCAR MAPA:", font=("Arial", 12, "bold")
        )
        self.lbl_buscar.pack(pady=5)

        self.entry_busqueda = ctk.CTkEntry(
            self.frame_izq, placeholder_text="Escriba nombre o código..."
        )
        self.entry_busqueda.pack(fill="x", padx=10, pady=5)
        self.entry_busqueda.bind("<KeyRelease>", self.filtrar_lista)

        self.lista_scroll = ctk.CTkScrollableFrame(
            self.frame_izq, label_text="Archivos Disponibles"
        )
        self.lista_scroll.pack(fill="both", expand=True, padx=10, pady=10)

        self.frame_der = ctk.CTkFrame(self)
        self.frame_der.pack(side="right", fill="both", expand=True, padx=10, pady=10)

        self.lbl_preview = ctk.CTkLabel(
            self.frame_der,
            text="VISTA PREVIA",
            width=300,
            height=300,
            fg_color="black",
        )
        self.lbl_preview.pack(pady=20)

        self.btn_imprimir = ctk.CTkButton(
            self.frame_der,
            text="📄 CONFIGURAR E IMPRIMIR",
            state="disabled",
            fg_color="#2e7d32",
            hover_color="#1b5e20",
            command=self.abrir_dialogo_impresora,
        )
        self.btn_imprimir.pack(pady=20, padx=20, fill="x")

        self.txt_log = ctk.CTkTextbox(
            self,
            height=100,
            font=("Consolas", 10),
            fg_color="black",
            text_color="#00FF00",
        )
        self.txt_log.pack(side="bottom", fill="x", padx=10, pady=10)

        self.cargar_todos_los_archivos()

    def escribir_log(self, mensaje: str) -> None:
        self.txt_log.insert(
            "end", f"[{datetime.now().strftime('%H:%M:%S')}] {mensaje}\n"
        )
        self.txt_log.see("end")

    def cargar_todos_los_archivos(self) -> None:
        for widget in self.lista_scroll.winfo_children():
            widget.destroy()

        if not self.ruta_cartas.is_dir():
            self.escribir_log("No existe la carpeta /cartas.")
            return

        archivos = sorted(
            f.name for f in self.ruta_cartas.iterdir() if f.suffix.lower() == ".pdf"
        )
        for archivo in archivos:
            btn = ctk.CTkButton(
                self.lista_scroll,
                text=archivo,
                fg_color="transparent",
                border_width=1,
                border_color="#444",
                text_color="white",
                anchor="w",
                command=lambda a=archivo: self.seleccionar_archivo(a),
            )
            btn.pack(fill="x", pady=2)
        self.escribir_log(f"Cargados {len(archivos)} mapas del directorio /cartas.")

    def filtrar_lista(self, _event=None) -> None:
        busqueda = self.entry_busqueda.get().lower().strip()
        for widget in self.lista_scroll.winfo_children():
            texto = widget.cget("text").lower()
            if not busqueda or busqueda in texto:
                widget.pack(fill="x", pady=2)
            else:
                widget.pack_forget()

    def seleccionar_archivo(self, nombre: str) -> None:
        self.archivo_seleccionado = str(self.ruta_cartas / nombre)
        self.btn_imprimir.configure(state="normal")
        self.escribir_log(f"Seleccionado: {nombre}")
        self.mostrar_miniatura(self.archivo_seleccionado)

    def mostrar_miniatura(self, ruta: str) -> None:
        try:
            data = Path(ruta).read_bytes()
            doc = fitz.open(stream=data, filetype="pdf")
            try:
                page = doc.load_page(0)
                pix = page.get_pixmap(matrix=fitz.Matrix(0.5, 0.5), alpha=False)
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            finally:
                doc.close()

            img.thumbnail((250, 300), Image.Resampling.LANCZOS)
            self._preview_ctk_image = ctk.CTkImage(
                light_image=img,
                dark_image=img,
                size=(img.width, img.height),
            )
            self.lbl_preview.configure(image=self._preview_ctk_image, text="")
        except Exception as e:
            self._preview_ctk_image = None
            self.lbl_preview.configure(
                image=None, text=f"No se pudo cargar vista previa\n{str(e)[:80]}"
            )

    def abrir_dialogo_impresora(self) -> None:
        if not self.archivo_seleccionado or not os.path.isfile(self.archivo_seleccionado):
            return

        nombre = os.path.basename(self.archivo_seleccionado)
        self.escribir_log(
            f"Abriendo configuración de Windows para {nombre}..."
        )

        if win32api is None:
            self.escribir_log("❌ Instale pywin32: pip install pywin32")
            return

        ruta_abs = str(Path(self.archivo_seleccionado).resolve())
        try:
            # SW_SHOWNORMAL = 1: favorece mostrar el diálogo / visor asociado
            rc = int(win32api.ShellExecute(0, "print", ruta_abs, None, ".", 1))
            if rc <= 32:
                self.escribir_log(f"❌ ShellExecute falló (código {rc}).")
            else:
                self.escribir_log("✅ Orden de impresión enviada al sistema operativo.")
        except Exception as e:
            self.escribir_log(f"❌ Error: {e}")


if __name__ == "__main__":
    app = SistemaImpresionMapas()
    app.mainloop()
