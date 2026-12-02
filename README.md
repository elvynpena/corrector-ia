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

### 1. Instala Ollama (la IA local)

Descárgalo de <https://ollama.com/download> e instálalo. Queda funcionando en segundo plano
(icono de la llama junto al reloj).

### 2. Instala Corrector IA

Descarga `CorrectorIA-Setup-x.y.z.exe` desde la sección **Releases** del repositorio
(o desde los *Artifacts* de la última ejecución de **Actions**) y ejecútalo. No pide permisos de
administrador.

La primera vez, si el modelo de IA no está descargado, el programa te ofrece descargarlo
(unos 3 GB para el modelo por defecto). También puedes hacerlo tú en una terminal:

```bash
ollama pull gemma3:4b
```

> Windows SmartScreen puede avisar de que el instalador es de un "editor desconocido" porque no
> está firmado digitalmente. Pulsa **Más información → Ejecutar de todas formas**.

## Uso

- **Ctrl + clic derecho** sobre un texto seleccionado → menú de Corrector IA.
- **Ctrl + Shift + Espacio** → el mismo menú, con el teclado.
- Mientras la IA trabaja verás un aviso “⏳ Corrigiendo…” junto al cursor.
- El icono junto al reloj tiene: **Pausar**, **Probar conexión con la IA**, **Abrir configuración**,
  **Recargar configuración**, **Iniciar con Windows** y **Salir**.

## Configuración

Menú del icono → **Abrir configuración** (archivo `%APPDATA%\CorrectorIA\config.json`).
Después de guardar, usa **Recargar configuración**.

```jsonc
{
  "provider": "ollama",                 // "ollama" u "openai" (LM Studio, llama.cpp, Jan…)
  "base_url": "http://localhost:11434", // con LM Studio: "http://localhost:1234/v1"
  "model": "gemma3:4b",
  "temperature": 0.2,
  "timeout_seconds": 180,
  "keep_alive": "30m",                  // tiempo que el modelo queda cargado en memoria
  "mouse_modifier": "ctrl",             // "ctrl", "shift" u "off"
  "hotkey": "<ctrl>+<shift>+<space>",   // "" para desactivarlo
  "restore_clipboard": true,            // devuelve el portapapeles a como estaba
  "max_chars": 12000,
  "actions": [
    {
      "id": "corregir",
      "label": "Corregir texto",
      "mode": "replace",                // "replace" = reemplaza la selección; "window" = muestra ventana
      "prompt": "Eres un corrector profesional. ..."
    }
  ]
}
```

Para añadir una opción nueva (por ejemplo, "Resumir"), agrega otro objeto a `actions` con su
`id`, `label`, `mode` y las instrucciones en `prompt`.

### ¿Qué modelo usar?

| Modelo | Tamaño aprox. | Comentario |
|---|---|---|
| `gemma3:4b` (por defecto) | 3,3 GB | Buen español, funciona en la mayoría de equipos (8 GB RAM). |
| `qwen2.5:7b` / `llama3.1:8b` | 4,5–5 GB | Mejor calidad; recomendable con 16 GB RAM o tarjeta gráfica. |
| `gemma3:12b` | 8 GB | Muy buena calidad; requiere GPU con 10–12 GB o mucha paciencia. |

Cámbialo en `"model"` y descárgalo con `ollama pull <modelo>`.

## Privacidad

Todo se procesa en tu computadora: el texto se envía solo a Ollama en `localhost`.
El programa guarda un registro técnico (sin tu texto) en `%APPDATA%\CorrectorIA\corrector-ia.log`.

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

Crear el instalador (necesita [Inno Setup 6](https://jrsoftware.org/isinfo.php); el script lo
instala con winget/choco si falta):

```bash
powershell -ExecutionPolicy Bypass -File build.ps1
```

El instalador queda en `dist\installer\`.

### Publicar una versión

GitHub Actions compila el instalador en cada push a `main` (lo deja en *Artifacts*). Para publicar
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
  llm.py        cliente de Ollama / API compatible con OpenAI (solo biblioteca estándar)
  config.py     configuración y prompts por defecto
  textutil.py   limpieza de las respuestas del modelo
  ui.py         menú, aviso flotante y ventana de resultado (tkinter)
  tray.py       icono de la bandeja (pystray)
packaging/      launcher de PyInstaller e instalador de Inno Setup
```

## Licencia

MIT. Usa [Ollama](https://ollama.com) (MIT), [pynput](https://github.com/moses-palmer/pynput) (LGPL-3.0),
[pystray](https://github.com/moses-palmer/pystray) (LGPL-3.0), [Pillow](https://python-pillow.org) (MIT-CMU)
y [pyperclip](https://github.com/asweigart/pyperclip) (BSD).
