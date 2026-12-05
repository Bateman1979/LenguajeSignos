"""
Punto de entrada principal del aplicativo de transcripción de voz en tiempo real y LSE.
Inicia el servidor web local con la API REST y WebSockets para el Panel de Control interactivo.
"""

import argparse
import uvicorn


def main():
    parser = argparse.ArgumentParser(
        description="Servidor del Panel de Control Web - Transcripción en tiempo real y LSE"
    )
    parser.add_argument(
        "--web",
        action="store_true",
        default=True,
        help="Iniciar el servidor del Panel de Control Web interactivo (comportamiento predeterminado)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Puerto para el servidor web (por defecto: 8000)",
    )
    parser.add_argument(
        "--host",
        type=str,
        default="0.0.0.0",
        help="Dirección de escucha del servidor (por defecto: 0.0.0.0)",
    )
    args = parser.parse_args()

    print(f"\n🚀 Iniciando Panel de Control Web en http://localhost:{args.port}...")
    print("Accede desde el navegador para configurar el hardware, micrófonos y monitorear la sesión.\n")
    uvicorn.run("src.server:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
