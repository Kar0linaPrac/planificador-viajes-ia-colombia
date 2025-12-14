
# Planificador de Viajes con IA (enfocado en Colombia)

Este proyecto es un prototipo académico para la clase de **Inteligencia Artificial Generativa**.

Implementa:

- **LLM (OpenAI)** para generar itinerarios personalizados.
- **Prompt Engineering** a través de un `SYSTEM_PROMPT` especializado en viajeros colombianos.
- **RAG (Retrieval Augmented Generation)** usando una base de conocimiento local en `data/destinations_co.json`.
- **Tool Use / Browsing** mediante llamadas a una API pública de clima (open-meteo) para evitar alucinaciones sobre el estado del tiempo.

El enfoque está pensado para:

- Estudiantes de Colombia.
- Viajes nacionales (Cartagena, Bogotá, Medellín, San Andrés, Eje Cafetero) y algunos destinos internacionales frecuentes (Madrid, Ciudad de México).
- Presupuestos en **pesos colombianos (COP)**.


## 1. Requisitos

- Python 3.10+ recomendado
- Una cuenta en OpenAI y una API Key activa
- pip

## 2. Instalación

1. Crea y activa un entorno virtual (opcional pero recomendado):

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # En Windows: .venv\Scripts\activate
   ```

2. Instala las dependencias:

   ```bash
   pip install -r requirements.txt
   ```

3. Exporta tu API Key de OpenAI:

   **Linux / macOS:**

   ```bash
   export OPENAI_API_KEY="TU_API_KEY_AQUI"
   ```

   **Windows (PowerShell):**

   ```powershell
   setx OPENAI_API_KEY "TU_API_KEY_AQUI"
   ```

## 3. Ejecutar la aplicación

En la raíz del proyecto (donde está `app.py`), ejecuta:

```bash
streamlit run app.py
```

Se abrirá una interfaz web local (normalmente en `http://localhost:8501`).

## 4. Explicación técnica para el profesor

### 4.1 Prompt Engineering

En `app.py` existe una constante `SYSTEM_PROMPT` que define el rol del modelo:

- Planificador de viajes especializado en viajeros colombianos.
- Uso de COP.
- Estructura de salida (resumen, mapa de días, detalle día a día, recomendaciones, gastos aproximados, consejos).

Además, el mensaje del usuario (`user_message`) inyecta:

- Preferencias del usuario (origen, destino, días, presupuesto, intereses, restricciones, fechas).
- Contexto del destino (desde RAG).
- Información de clima (desde la herramienta externa).

### 4.2 RAG (Generación Aumentada por Recuperación)

- Se utiliza el archivo `data/destinations_co.json` como base de conocimiento.
- El método `build_context_block` construye un bloque de texto estructurado con:
  - País, región, etiquetas.
  - Presupuesto diario aproximado en COP (bajo/medio/alto).
  - Principales atractivos.
  - Tips y recomendaciones.
- Este contexto se pasa al modelo como parte del input, cumpliendo el patrón RAG.

### 4.3 Tool Use / Browsing

- La función `get_weather_summary` realiza dos llamadas:
  1. A la API de **geocodificación** de open-meteo para convertir el nombre de la ciudad en coordenadas (latitud/longitud).
  2. A la API de **forecast** de open-meteo para recuperar el clima actual.
- Si algo falla (no hay internet, API caída, etc.), devuelve un mensaje neutro sin inventar datos.
- El resumen de clima se pasa como contexto al modelo, de forma que no “alucine” sobre el clima actual.

### 4.4 Limitaciones y extensiones posibles

- Actualmente no se consultan precios de vuelos en tiempo real; esto se podría ampliar con una API adicional.
- La base de conocimiento (RAG) puede ampliarse con más ciudades, reseñas y datos.
- Podría añadirse un modo de exportar el itinerario a PDF o a un archivo de texto.

## 5. Cómo mostrar este trabajo en la clase

En la presentación puedes:

1. Mostrar el diagrama conceptual:
   - Usuario → Interfaz Streamlit → LLM + RAG + Tool de clima → Itinerario.
2. Explicar brevemente:
   - Qué es Prompt Engineering y cómo lo aplicaste.
   - Qué es RAG y cómo usas `destinations_co.json`.
   - Qué es Tool Use y cómo llamas a la API de clima.
3. Hacer una demo rápida:
   - Origen: Bogotá.
   - Destino: Cartagena.
   - 5 días, presupuesto medio, intereses en playa y gastronomía.

Con eso cubres los requisitos de la actividad con un enfoque práctico adaptado a Colombia.
