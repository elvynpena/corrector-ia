# Corrector IA

Corrige y redacta **el texto que seleccionas en cualquier programa de Windows** usando una
**IA local** (sin API, sin pagar por uso, sin que tu texto salga de tu computadora).

1. Selecciona un texto (en Outlook, Word, el navegador, WhatsApp Desktop, el Bloc de notas…).
2. Mantén **Ctrl** y haz **clic derecho**.
3. Elige una opción:

| Opción | Qué hace |
|---|---|
| **Corregir texto** | Corrige ortografía, gramática, acentos y puntuación, y **reemplaza** la selección. |
| **Mejorar redacción** | Lo deja más claro y profesional, y reemplaza la selección. |
| **Redactar email** | Convierte tus notas en un correo completo (asunto, saludo, cuerpo, despedida). Se abre en una ventana para revisarlo, copiarlo o pegarlo. |
| **Responder este email** | Selecciona un correo recibido y te propone una respuesta. |
| **Traducir al inglés** | Traducción natural, en ventana aparte. |

Las opciones se pueden cambiar o ampliar en la configuración (ver abajo).

> **¿Por qué Ctrl + clic derecho y no solo clic derecho?** El menú del clic derecho pertenece a
> cada programa (Word, Chrome, Outlook…) y Windows no permite añadir opciones a todos ellos.
> Corrector IA escucha el clic derecho de todo el sistema y, **solo cuando tienes Ctrl pulsado**,
> muestra su propio menú. El clic derecho normal sigue funcionando como siempre.
> También puedes abrir el menú con el atajo **Ctrl + Shift + Espacio**.

## Instalación

1. Descarga `CorrectorIA-Setup-x.y.z.exe` desde la sección **Releases** del repositorio
   (o desde los *Artifacts* de la última ejecución en **Actions**) y ejecútalo.
   No pide permisos de administrador.
2. Al abrirse por primera vez aparece la ventana de **Ajustes**: pulsa **Descargar** en el modelo
   *Recomendado*. Se descarga una sola vez (unos 2,5 GB) y queda listo.

No hay que instalar nada más: el instalador ya incluye el **motor de IA**
([llama.cpp](https://github.com/ggml-org/llama.cpp)), que usa la tarjeta gráfica si la hay
(NVIDIA, AMD o Intel) y, si no, el procesador.

> Windows SmartScreen puede avisar de que el instalador es de un "editor desconocido" porque no
> está firmado digitalmente. Pulsa **Más información → Ejecutar de todas formas**.

## Uso

- **Ctrl + clic derecho** sobre un texto seleccionado → menú de Corrector IA.
- **Ctrl + Shift + Espacio** → el mismo menú, con el teclado.
- Mientras la IA trabaja verás un aviso “⏳ Corrigiendo…” junto al cursor.
- Doble clic en el icono junto al reloj abre **Ajustes y modelos**. Su menú tiene además
  **Pausar**, **Probar la IA**, **Iniciar con Windows** y **Salir**.

## Ajustes y modelos

Doble clic en el icono → **Ajustes**:

- **Modelo de IA**: descarga, usa o borra modelos con un botón (la descarga se puede cancelar y
  continúa donde se quedó). También puedes usar cualquier archivo `.gguf` propio.
- **Cómo abrir el menú**: Ctrl o Shift + clic derecho, y el atajo de teclado.
- **Usar la tarjeta gráfica** e **Iniciar con Windows**.

| Modelo | Descarga | Comentario |
|---|---|---|
| Gemma 3 4B — Recomendado | 2,5 GB | Buen español y rápido. Va bien con 8 GB de RAM. |
| Llama 3.2 3B — Ligero | 2,0 GB | Para equipos con poca memoria. |
| Qwen 2.5 7B — Mejor calidad | 4,7 GB | Mejor con 16 GB de RAM o tarjeta gráfica. |
| Gemma 3 12B — Máxima calidad | 7,3 GB | Necesita una tarjeta gráfica potente. |

Los modelos se guardan en `%LOCALAPPDATA%\CorrectorIA\models`. Para no ocupar memoria, el modelo
se descarga de la RAM tras 30 minutos sin usarlo y se vuelve a cargar solo (unos segundos) la
siguiente vez.

### Configuración avanzada

**Ajustes → Configuración avanzada…** abre `%APPDATA%\CorrectorIA\config.json`. Ahí puedes cambiar
las instrucciones de cada opción del menú o añadir opciones nuevas:

```jsonc
{
  "provider": "local",          // "local" (motor incluido), "ollama" u "openai" (LM Studio, etc.)
  "model": "gemma3-4b",         // id del catálogo o ruta a un .gguf
  "gpu": true,
  "context_size": 8192,
  "idle_unload_minutes": 30,    // 0 = no liberar nunca la memoria
  "mouse_modifier": "ctrl",     // "ctrl", "shift" u "off"
  "hotkey": "<ctrl>+<shift>+<space>",
  "restore_clipboard": true,
  "actions": [
    {
      "id": "corregir",
      "label": "Corregir texto",
      "mode": "replace",        // "replace" = reemplaza la selección; "window" = muestra ventana
      "prompt": "Eres un corrector profesional. ..."
    }
  ]
}
```

Después de editar el archivo, pulsa **Guardar** en Ajustes (o reinicia el programa) para aplicar los cambios.

## Privacidad

Todo se procesa en tu computadora: el texto se envía solo al motor de IA local (`127.0.0.1`).
Lo único que se descarga de Internet son los modelos (desde Hugging Face), cuando tú lo pides.
El programa guarda registros técnicos (sin tu texto) en `%APPDATA%\CorrectorIA\`.

## Limitaciones conocidas

- Funciona copiando (Ctrl+C) y pegando (Ctrl+V) por ti, así que solo puede **reemplazar** texto en
  campos editables. En una página web de solo lectura usa las opciones con ventana o copia el resultado.
- Si `restore_clipboard` está activo y en el portapapeles tenías una **imagen**, no se puede restaurar
  (solo se restaura texto).
- No funciona dentro de programas abiertos **como administrador** (Windows lo impide), salvo que
  Corrector IA también se ejecute como administrador.
- Algunos antivirus desconfían de programas que detectan atajos de teclado globales; si lo bloquea,
  añádelo a las excepciones.

## Desarrollo

Requisitos: Windows 10/11, Python 3.10+.

```bash
python -m pip install -e ".[dev]"
```

```bash
python -m corrector_ia
```

```bash
python -m pytest
```

Crear el instalador. El script descarga el motor (llama.cpp, versión fijada en `build.ps1`) y
necesita [Inno Setup 6](https://jrsoftware.org/isinfo.php), que instala con winget/choco si falta:

```bash
powershell -ExecutionPolicy Bypass -File build.ps1
```

El instalador queda en `dist\installer\`.

### Publicar una versión

GitHub Actions compila el instalador en cada push (lo deja en *Artifacts*), comprueba que los
enlaces de los modelos funcionan y hace una prueba real en Windows: descarga un modelo, arranca el
motor y corrige una frase. Para publicar
una versión en **Releases**, crea una etiqueta:

```bash
git tag v0.1.0
```

```bash
git push origin v0.1.0
```

### Estructura

```
src/corrector_ia/
  app.py        flujo principal (atajo → copiar → menú → IA → pegar/ventana)
  hooks.py      Ctrl + clic derecho y atajo de teclado globales (pynput)
  winapi.py     portapapeles, Ctrl+C/Ctrl+V simulados, foco de ventanas
  engine.py     arranca y vigila el motor de IA incluido (llama-server)
  models.py     catálogo y descarga de modelos
  settings_ui.py ventana de Ajustes
  llm.py        cliente HTTP para el motor (API compatible con OpenAI) u Ollama
  config.py     configuración y prompts por defecto
  textutil.py   limpieza de las respuestas del modelo
  ui.py         menú, aviso flotante y ventana de resultado (tkinter)
  tray.py       icono de la bandeja (pystray)
packaging/      launcher de PyInstaller e instalador de Inno Setup
```

## Licencia

MIT. Incluye [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT). Usa [pynput](https://github.com/moses-palmer/pynput) (LGPL-3.0),
[pystray](https://github.com/moses-palmer/pystray) (LGPL-3.0), [Pillow](https://python-pillow.org) (MIT-CMU)
y [pyperclip](https://github.com/asweigart/pyperclip) (BSD).
