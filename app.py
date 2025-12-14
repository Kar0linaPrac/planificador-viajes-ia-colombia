import json
import os
from datetime import date
from typing import List, Dict, Any

import requests
import streamlit as st
from openai import OpenAI

def try_parse_json(raw: str):
    """
    Intenta parsear JSON. Si viene mezclado con texto, extrae el primer objeto JSON completo.
    Maneja casos con texto antes/después y JSON largo.
    """
    raw = (raw or "").strip()

    # 1) Intento directo
    try:
        return json.loads(raw)
    except Exception:
        pass

    # 2) Extraer el primer JSON completo usando conteo de llaves (robusto)
    start = raw.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False

    for i in range(start, len(raw)):
        ch = raw[i]

        # manejar strings JSON
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        else:
            if ch == '"':
                in_string = True
                continue

        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = raw[start:i+1].strip()
                try:
                    return json.loads(candidate)
                except Exception:
                    return None

    return None

# -------------------------
# Configuración general
# -------------------------
st.set_page_config(
    page_title="Planificador de viajes con IA (enfocado en Colombia)",
    page_icon="✈️",
    layout="wide",
)

# -------------------------
# Estado para persistir el último itinerario (evita que desaparezca por reruns)
# -------------------------
if "last_itinerary_raw" not in st.session_state:
    st.session_state["last_itinerary_raw"] = ""
if "last_itinerary_error" not in st.session_state:
    st.session_state["last_itinerary_error"] = ""

st.title("✈️ Planificador de viajes con IA (enfocado en Colombia)")
st.markdown(
"""
- **RAG**: una guía de destinos en Colombia y algunos internacionales (archivo `destinations_co.json`).
- **Herramienta externa de clima** (API pública) para evitar alucinaciones en el clima."""
)

# -------------------------
# Gestión de uso y límites de tokens
# -------------------------
if "tokens_usados" not in st.session_state:
    st.session_state["tokens_usados"] = 0

if "peticiones_realizadas" not in st.session_state:
    st.session_state["peticiones_realizadas"] = 0

if "tokens_limite" not in st.session_state:
    # Límite por sesión (puedes ajustarlo en la barra lateral)
    st.session_state["tokens_limite"] = 10000

# -------------------------
# Carga de base de conocimiento (RAG simple)
# -------------------------
@st.cache_data
def load_destinations() -> Dict[str, Any]:
    data_path = os.path.join(os.path.dirname(__file__), "data", "destinations_co.json")
    with open(data_path, "r", encoding="utf-8") as f:
        return json.load(f)


destinations_db = load_destinations()
destination_names = sorted(destinations_db.keys())

# -------------------------
# Cliente OpenAI
# -------------------------
@st.cache_resource
def get_openai_client():
    # La clave debe estar en OPENAI_API_KEY
    return OpenAI()

# -------------------------
# Tool: Clima actual (API pública)
# -------------------------
def get_weather_summary(city: str, country: str = "Colombia") -> str:
    """
    Consulta una API pública de clima aproximado.
    Usa open-meteo.com indirectamente a través de un endpoint de geocodificación + meteo.
    Si falla, devuelve un mensaje neutro sin inventar datos.
    """
    try:
        # 1) Geocodificación
        geo_resp = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1, "language": "es", "format": "json"},
            timeout=10,
        )
        geo_resp.raise_for_status()
        geo_data = geo_resp.json()

        if "results" not in geo_data or not geo_data["results"]:
            return "No se encontró información meteorológica confiable para este destino."

        item = geo_data["results"][0]
        lat = item["latitude"]
        lon = item["longitude"]

        # 2) Clima actual
        weather_resp = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current_weather": True,
                "timezone": "auto",
            },
            timeout=10,
        )
        weather_resp.raise_for_status()
        weather_data = weather_resp.json()
        current = weather_data.get("current_weather", {})

        if not current:
            return "No fue posible recuperar el clima actual en este momento."

        temp = current.get("temperature")
        wind = current.get("windspeed")
        weather_summary = (
            f"Clima actual aproximado en {city}: {temp}°C, viento {wind} km/h."
        )
        return weather_summary
    except Exception:
        return "No fue posible recuperar el clima actual en este momento (error de conexión o API)."

# -------------------------
# Prompt de sistema (ingeniería de prompts)
# -------------------------
SYSTEM_PROMPT = """
Eres un planificador de viajes experto, especializado en viajeros de Colombia.
Diseñas itinerarios hiperpersonalizados, claros y realistas.

Reglas:
- Siempre adapta el itinerario al presupuesto en pesos colombianos (COP) y al número de días.
- Usa la información de contexto de destinos (RAG) como base confiable.
- Usa también la información de clima actual cuando se proporcione.
- Si falta información, sé honesto y no inventes datos concretos (precios exactos, horarios específicos).
- Sugiere actividades de mañana / tarde / noche.
- Considera intereses: aire libre, cultura, gastronomía, vida nocturna, compras, relajación, aventura.
- Considera restricciones: movilidad reducida, alergias alimentarias, viaje con niños, etc.
- Si el usuario elige un destino internacional, ayúdale a estimar el impacto en presupuesto desde Colombia (sin dar precios de vuelos específicos).
Formato de salida (OBLIGATORIO):
- Devuelve SOLO JSON válido. No uses markdown, no uses texto fuera del JSON.
- El JSON debe estar COMPLETO y CERRADO: debe empezar con { y terminar con }.
- Mantén la salida compacta para evitar truncamiento:
  - Máximo 2 ítems por franja (manana/tarde/noche) por día.
  - "recomendaciones": máximo 5 ítems.
  - "consejos": máximo 5 ítems.
- Prioriza SIEMPRE cerrar el JSON aunque tengas que resumir actividades.
- No repitas texto largo; usa frases cortas (1 línea por ítem).
- "dias" debe contener EXACTAMENTE el número de días solicitado (no puede ser vacío).
- Usa exactamente esta estructura:

{
  "resumen": "string",
  "dias": [
    {
      "dia_num": 1,
      "titulo": "string",
      "manana": ["string", "..."],
      "tarde": ["string", "..."],
      "noche": ["string", "..."],
      "presupuesto_cop": "string (rango estimado)"
    }
  ],
  "recomendaciones": ["string", "..."],
  "consejos": ["string", "..."]
}

Notas:
- Los rangos de presupuesto deben estar en COP.
- Si no sabes un dato, dilo de forma general (sin inventar precios exactos ni horarios exactos).
"""

# -------------------------
# Construcción de contexto RAG
# -------------------------
def build_context_block(destination_name: str) -> str:
    dest = destinations_db.get(destination_name)
    if not dest:
        return "No hay información específica del destino en la base de conocimiento."
    lines = []
    lines.append(f"Destino: {destination_name}")
    lines.append(f"País: {dest['country']}")
    lines.append(f"Región: {dest['region']}")
    lines.append("Etiquetas: " + ", ".join(dest["tags"]))
    lines.append("Presupuesto diario aproximado (COP):")
    for level, value in dest["average_daily_budget_cop"].items():
        lines.append(f"  - {level}: {value:,} COP".replace(",", "."))
    lines.append("Lugares destacados:")
    for h in dest["highlights"]:
        lines.append(f"  - {h}")
    lines.append("Tips:")
    for t in dest["tips"]:
        lines.append(f"  - {t}")
    return "\n".join(lines)




# -------------------------
# Generación de itinerario + seguimiento de tokens
# -------------------------

def extract_response_text(response) -> str:
    """
    Extrae texto de forma robusta desde la respuesta del SDK de OpenAI.
    Evita casos donde response.output_text venga vacío.
    """
    # Caso 1: output_text disponible
    txt = getattr(response, "output_text", None)
    if txt and str(txt).strip():
        return str(txt).strip()

    # Caso 2: recorrer response.output[*].content[*].text
    parts = []
    for item in (getattr(response, "output", None) or []):
        for c in (getattr(item, "content", None) or []):
            t = getattr(c, "text", None)
            if t and str(t).strip():
                parts.append(str(t).strip())

    return "\n".join(parts).strip()

def generate_itinerary(
    user_prefs: Dict[str, Any],
    destination_context: str,
    weather_info: str,
):
    client = get_openai_client()

    user_message = f"""Datos del usuario:
Origen: {user_prefs['origin_city']}
Destino: {user_prefs['destination']}
Duración: {user_prefs['days']} días
Presupuesto total aproximado: {user_prefs['budget_cop']} COP
Intereses: {', '.join(user_prefs['interests']) if user_prefs['interests'] else 'No especificados'}
Restricciones: {user_prefs['constraints'] or 'Ninguna declarada'}
Fechas aproximadas: {user_prefs['start_date']} a {user_prefs['end_date']}

Información estructurada del destino (RAG):
{destination_context}

Información de clima:
{weather_info}

Tarea:
Genera un itinerario completo siguiendo las reglas del sistema y el formato solicitado.
IMPORTANTE: Devuelve SOLO JSON válido, COMPLETO y CERRADO, y "dias" debe tener EXACTAMENTE {user_prefs['days']} elementos.
"""

    def _call_model(extra_instruction: str = ""):
        final_user = user_message + ("\n\n" + extra_instruction if extra_instruction else "")

        response = client.responses.create(
            model="gpt-5-mini",
            max_output_tokens=2600,  # para 5 días suele ir bien (ajusta 1800–3200)
            input=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": final_user},
            ],
        )

        text = (getattr(response, "output_text", None) or "").strip()

        usage = getattr(response, "usage", None)
        in_tok = getattr(usage, "input_tokens", 0) if usage else 0
        out_tok = getattr(usage, "output_tokens", 0) if usage else 0
        total_tok = getattr(usage, "total_tokens", in_tok + out_tok) if usage else (in_tok + out_tok)

        return text, in_tok, out_tok, total_tok

    # 1) Primer intento
    text, in_tok, out_tok, total_tok = _call_model()
    if not text:
        return "", in_tok, out_tok, total_tok

    # 2) Validar JSON y cantidad de días
    data = try_parse_json(text)
    expected = int(user_prefs.get("days") or 0)

    if not data or not isinstance(data, dict):
        # Tu UI puede hacer fallback si no es JSON
        return text, in_tok, out_tok, total_tok

    dias = data.get("dias") or []
    if expected > 0 and len(dias) != expected:
        # 3) Reintento correctivo (1 vez)
        fix = (
            f"Corrección: tu salida anterior trajo {len(dias)} días, pero se requieren EXACTAMENTE {expected}. "
            "Regenera TODO el JSON completo (solo JSON) asegurando que 'dias' incluya todos los días. "
            "Mantén el contenido compacto si es necesario, pero no omitas días."
        )
        text2, in2, out2, tot2 = _call_model(fix)
        in_tok += in2
        out_tok += out2
        total_tok += tot2

        if text2.strip():
            return text2.strip(), in_tok, out_tok, total_tok

    return text, in_tok, out_tok, total_tok


# -------------------------
# Render de itinerario (tabla + detalle)
# -------------------------
def _extract_json_candidate(text: str) -> str:
    """Intenta extraer un objeto JSON si el modelo envía texto extra."""
    if not text:
        return ""
    s = text.strip()
    if s.startswith("{") and s.endswith("}"):
        return s
    # Buscar primer { y último }
    i = s.find("{")
    j = s.rfind("}")
    if i != -1 and j != -1 and j > i:
        return s[i:j+1]
    return s

def parse_itinerary_json(raw: str) -> Dict[str, Any]:
    candidate = _extract_json_candidate(raw)
    return json.loads(candidate)

def render_itinerary(itinerary_raw: str):
    """Muestra itinerario como tabla por días y detalle con títulos en negrita."""

def try_parse_json(raw: str):
    """Intenta parsear JSON. Si viene mezclado con texto, extrae el primer objeto JSON completo.
    Maneja casos con texto antes/después y JSON largo."""
    raw = (raw or "").strip()

    # 1) Intento directo
    try:
        return json.loads(raw)
    except Exception:
        pass

    # 2) Extraer el primer JSON completo usando conteo de llaves (robusto)
    start = raw.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False

    for i in range(start, len(raw)):
        ch = raw[i]

        # manejo de strings JSON
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        else:
            if ch == '"':
                in_string = True
                continue

        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = raw[start:i+1].strip()
                try:
                    return json.loads(candidate)
                except Exception:
                    return None

    return None


    # Tabla resumida por días
    import pandas as pd
    rows = []
    for d in dias:
        rows.append({
            "Día": f"Día {d.get('dia_num','')}",
            "Título": d.get("titulo", ""),
            "Mañana": " • ".join(d.get("manana", []) or []),
            "Tarde": " • ".join(d.get("tarde", []) or []),
            "Noche": " • ".join(d.get("noche", []) or []),
            "Presupuesto (COP)": d.get("presupuesto_cop", "")
        })

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # Detalle por día (títulos en negrita)
    st.markdown("### Detalle por día")
    for d in dias:
        st.markdown(f"#### **Día {d.get('dia_num','')}: {d.get('titulo','')}**")

        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown("**Mañana**")
            for item in (d.get("manana", []) or []):
                st.write(f"• {item}")
        with col2:
            st.markdown("**Tarde**")
            for item in (d.get("tarde", []) or []):
                st.write(f"• {item}")
        with col3:
            st.markdown("**Noche**")
            for item in (d.get("noche", []) or []):
                st.write(f"• {item}")

        if d.get("presupuesto_cop"):
            st.caption(f"Presupuesto estimado: {d.get('presupuesto_cop')}")

    consejos = data.get("consejos", [])
    if consejos:
        st.markdown("### Consejos")
        for c in consejos:
            st.write(f"• {c}")

    st.markdown("## 🧳 Itinerario recomendado")
    st.dataframe(rows, use_container_width=True, hide_index=True)

    st.markdown("## Detalle por día")
    for d in dias:
        st.markdown(f"### **Día {d.get('dia_num','')}: {d.get('titulo','')}**")

        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**Mañana**")
            for item in (d.get("manana") or []):
                st.write(f"• {item}")
        with c2:
            st.markdown("**Tarde**")
            for item in (d.get("tarde") or []):
                st.write(f"• {item}")
        with c3:
            st.markdown("**Noche**")
            for item in (d.get("noche") or []):
                st.write(f"• {item}")

        if d.get("presupuesto_cop"):
            st.caption(f"Presupuesto estimado: {d.get('presupuesto_cop')}")

    if recomendaciones:
        st.markdown("## Recomendaciones")
        for r in recomendaciones:
            st.write(f"• {r}")

    if consejos:
        st.markdown("## Consejos")
        for c in consejos:
            st.write(f"• {c}")

# -------------------------
# UI: formulario principal
# -------------------------
st.sidebar.header("Parámetros del viaje")
origin_city = st.sidebar.text_input("Ciudad de origen", value="Bogotá")
destination = st.sidebar.selectbox("Destino", options=destination_names, index=destination_names.index("Cartagena"))
days = st.sidebar.slider("Duración (días)", min_value=2, max_value=21, value=5)
budget_cop = st.sidebar.number_input(
    "Presupuesto total (COP)",
    min_value=300000.0,
    max_value=50000000.0,
    value=4000000.0,
    step=100000.0,
    help="Incluye transporte, alojamiento, alimentación y actividades."
)

st.sidebar.markdown("### Intereses")
interest_options = ["aire libre", "cultura", "gastronomía", "vida nocturna", "compras", "relajación", "aventura"]
selected_interests = st.sidebar.multiselect(
    "Selecciona tus intereses principales",
    options=interest_options,
    default=["cultura", "gastronomía"]
)

constraints = st.sidebar.text_area(
    "Restricciones o consideraciones especiales",
    placeholder="Ej: Viajo con niños, alergia al gluten, prefiero caminatas suaves, etc."
)

today = date.today()
start_date = st.sidebar.date_input("Fecha de inicio", value=today)
end_date = st.sidebar.date_input("Fecha de fin", value=today)



st.markdown("## Configura tu viaje y genera el itinerario")
st.write(
    "Completa los parámetros en la barra lateral y luego haz clic en **Generar itinerario con IA**."
)

if st.button("Generar itinerario con IA", type="primary"):
    if end_date < start_date:
        st.error("La fecha de fin no puede ser anterior a la fecha de inicio.")
    else:
        # ✅ Asegurar estado base
        if "tokens_usados" not in st.session_state:
            st.session_state["tokens_usados"] = 0
        if "tokens_limite" not in st.session_state:
            st.session_state["tokens_limite"] = 10000  # límite interno fijo
        if "peticiones_realizadas" not in st.session_state:
            st.session_state["peticiones_realizadas"] = 0

        # ✅ Estado para UI persistente del itinerario
        if "last_itinerary_raw" not in st.session_state:
            st.session_state["last_itinerary_raw"] = ""
        if "last_itinerary_error" not in st.session_state:
            st.session_state["last_itinerary_error"] = ""

        tokens_usados = st.session_state["tokens_usados"]
        tokens_limite = st.session_state["tokens_limite"]

        if tokens_usados >= tokens_limite:
            st.error(
                "Has alcanzado el límite de uso configurado para esta sesión "
                f"({tokens_usados} / {tokens_limite}). "
                "Recarga la página para iniciar una nueva sesión."
            )
        else:
            # ✅ Limpia resultados anteriores antes de generar
            st.session_state["last_itinerary_raw"] = ""
            st.session_state["last_itinerary_error"] = ""

            with st.spinner("Generando itinerario personalizado..."):
                prefs = {
                    "origin_city": origin_city,
                    "destination": destination,
                    "days": days,
                    "budget_cop": int(budget_cop),
                    "interests": selected_interests,
                    "constraints": constraints.strip(),
                    "start_date": start_date.isoformat(),
                    "end_date": end_date.isoformat(),
                }

                try:
                    dest_context = build_context_block(destination)
                    weather_info = get_weather_summary(destination, "Colombia")

                    itinerary_text, in_tok, out_tok, total_tok = generate_itinerary(
                        user_prefs=prefs,
                        destination_context=dest_context,
                        weather_info=weather_info,
                    )

                    # ✅ Actualizar contadores de uso
                    if total_tok is not None:
                        st.session_state["tokens_usados"] += int(total_tok)
                    else:
                        st.session_state["tokens_usados"] += int((in_tok or 0) + (out_tok or 0))

                    st.session_state["peticiones_realizadas"] += 1

                    # ✅ Persistir SIEMPRE para que se muestre abajo
                    if (itinerary_text or "").strip():
                        st.session_state["last_itinerary_raw"] = itinerary_text.strip()
                        st.success("Itinerario generado.")
                    else:
                        st.session_state["last_itinerary_error"] = (
                            "El modelo no devolvió contenido. "
                            "Intenta de nuevo o sube max_output_tokens (ej. 2600–3200)."
                        )
                        st.warning(st.session_state["last_itinerary_error"])

                except Exception as e:
                    st.session_state["last_itinerary_error"] = f"Error al generar itinerario: {e}"
                    st.error(st.session_state["last_itinerary_error"])

                # ✅ Ya no es necesario persistir aquí, está arriba donde se guarda el texto.
                # No añadas de nuevo la misma línea.
                # Persistir el itinerario generado
                # st.session_state["last_itinerary_raw"] = itinerary_text or ""

                with st.expander("🛠 Debug (ver salida RAW del modelo)"):
                     st.write("Len:", len(st.session_state.get("last_itinerary_raw","")))
                     st.text_area("RAW", st.session_state.get("last_itinerary_raw",""), height=220)

# -------------------------
# Mostrar último itinerario generado (persistente)
# -------------------------
st.markdown("---")
st.markdown("## 🧳 Itinerario recomendado")
if st.session_state.get("last_itinerary_error"):
    st.error(st.session_state["last_itinerary_error"])
raw = (st.session_state.get("last_itinerary_raw") or "").strip()
if raw:
    render_itinerary(raw)
else:
    st.info("Aún no hay itinerario para mostrar. Completa los parámetros  en la barra lateral. y haz clic en **Generar itinerario con IA**.")

st.markdown("---")
st.markdown("### 📊 Seguimiento de uso de la API")

tokens_usados = st.session_state["tokens_usados"]
tokens_limite = st.session_state["tokens_limite"]
peticiones = st.session_state["peticiones_realizadas"]

st.write(f"**Tokens usados (aprox):** {tokens_usados} / {tokens_limite}")
st.write(f"**Peticiones realizadas en esta sesión:** {peticiones}")
st.info(
    "Este contador es aproximado y sirve para tener una idea del consumo asociado al modelo. "
 
)
st.markdown("---")
st.markdown(
    """
**Nota académica:**  
- Este prototipo implementa *Prompt Engineering* mediante un `SYSTEM_PROMPT` especializado.  
- Implementa **RAG** leyendo un archivo local `destinations_co.json` como base de conocimiento.  
- Implementa **Tool Use** llamando una API externa de clima para evitar alucinaciones sobre el tiempo actual.  
- El enfoque está adaptado a usuarios que viajan desde Colombia y usan pesos colombianos (COP).
"""
)
