import customtkinter as ctk
from datetime import datetime


class AppImpresionV2(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Sistema de Impresión Blindado v2.0")
        self.geometry("700x600")

        # --- PANEL SUPERIOR: CONTROLES ---
        self.label_titulo = ctk.CTkLabel(
            self, text="Panel de Impresión de Mapas", font=("Arial", 22, "bold")
        )
        self.label_titulo.pack(pady=20)

        self.btn_imprimir = ctk.CTkButton(
            self,
            text="EJECUTAR IMPRESIÓN SEGURA",
            fg_color="#D32F2F",
            height=50,
            font=("Arial", 14, "bold"),
            command=self.simular_proceso_seguro,
        )
        self.btn_imprimir.pack(pady=10)

        # --- PANEL INFERIOR: CONSOLA DE ACTIVIDAD ---
        self.label_consola = ctk.CTkLabel(
            self, text="Monitor de Seguridad en Tiempo Real:"
        )
        self.label_consola.pack(pady=(20, 0), padx=30, anchor="w")

        # El cuadro de texto donde veremos todo
        self.txt_log = ctk.CTkTextbox(
            self,
            width=640,
            height=250,
            font=("Consolas", 12),
            fg_color="black",
            text_color="#00FF00",
        )
        self.txt_log.pack(pady=10, padx=20)
        self.agregar_log("Sistema iniciado. Esperando orden del usuario...")

    def agregar_log(self, mensaje):
        """Añade una línea a la consola visual con la hora actual"""
        hora = datetime.now().strftime("%H:%M:%S")
        self.txt_log.insert("end", f"[{hora}] {mensaje}\n")
        self.txt_log.see("end")  # Auto-scroll hacia abajo

    def simular_proceso_seguro(self):
        """Esto es lo que vería el usuario paso a paso"""
        self.btn_imprimir.configure(state="disabled")

        # Simulamos los pasos de seguridad que antes eran invisibles
        self.agregar_log("Iniciando protocolo de seguridad...")
        self.after(800, lambda: self.agregar_log("Verificando identidad del operador... [EXITO]"))
        self.after(
            1600,
            lambda: self.agregar_log("Accediendo a carpeta restringida de mapas... [CONECTADO]"),
        )
        self.after(
            2400,
            lambda: self.agregar_log(
                "Analizando hardware de impresión... No se detectan PDF virtuales."
            ),
        )
        self.after(3200, lambda: self.agregar_log("Enviando ráfaga de datos a la cola física..."))
        self.after(
            4000,
            lambda: self.agregar_log(
                "ACTUALIZANDO BASE DE DATOS: Impresión marcada como 'USADA'."
            ),
        )
        self.after(
            4800,
            lambda: self.agregar_log(
                "PROCESO TERMINADO. Archivo eliminado de memoria temporal."
            ),
        )

        def _listo_otro_trabajo():
            self.agregar_log("Listo. Puede ejecutar otra impresión segura sin cerrar la aplicación.")
            self.btn_imprimir.configure(state="normal")

        self.after(5000, _listo_otro_trabajo)


if __name__ == "__main__":
    app = AppImpresionV2()
    app.mainloop()
