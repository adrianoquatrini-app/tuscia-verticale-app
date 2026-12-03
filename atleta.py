import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
import os
import io
import re
from datetime import datetime
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import math
import hmac
import hashlib
import json
import base64
import time

def prepara_df_visualizzazione(df_in):
    df_out = df_in.copy()
    for col in df_out.columns:
        if df_out[col].dtype == 'object':
            df_out[col] = df_out[col].apply(lambda x: "" if pd.isna(x) else str(x).strip())
    return df_out

def parse_date_eu(val):
    if pd.isna(val) or val is None:
        return pd.NaT
    if isinstance(val, (pd.Timestamp, pd.DatetimeIndex)):
        return val.normalize() if isinstance(val, pd.Timestamp) else val
    s = str(val).strip().split(' ')[0].replace('_', '-')
    if not s or s.lower() in ['nan', 'nat', 'none', '']:
        return pd.NaT
    m_iso = re.match(r'^(\d{4})-(\d{2})-(\d{2})$', s)
    if m_iso:
        y, p1, p2 = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if p1 > 12 and p2 <= 12: # Tindeq hardware con formato invertito YYYY-DD-MM
            res = pd.to_datetime(f"{y:04d}-{p2:02d}-{p1:02d}", format='%Y-%m-%d', errors='coerce')
        else:
            res = pd.to_datetime(f"{y:04d}-{p1:02d}-{p2:02d}", format='%Y-%m-%d', errors='coerce')
        return res.normalize() if pd.notna(res) else res
    m_eu = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})$', s)
    if m_eu:
        d, m, y = int(m_eu.group(1)), int(m_eu.group(2)), int(m_eu.group(3))
        if y < 100: y += 2000
        res = pd.to_datetime(f"{y:04d}-{m:02d}-{d:02d}", format='%Y-%m-%d', errors='coerce')
        return res.normalize() if pd.notna(res) else res
    res = pd.to_datetime(s, errors='coerce')
    return res.normalize() if pd.notna(res) else res

def formatta_data_breve(val):
    if val is None or pd.isna(val):
        return "N/D"
    if isinstance(val, (pd.Timestamp, datetime)):
        return val.strftime('%d/%m/%Y')
    s = str(val).split(' ')[0].strip()
    if s in ['N/D', 'None', 'nan', 'NaT', '']:
        return "N/D"
    m_eu = re.match(r'^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$', s)
    if m_eu:
        return f"{int(m_eu.group(1)):02d}/{int(m_eu.group(2)):02d}/{m_eu.group(3)}"
    m_iso = re.match(r'^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$', s)
    if m_iso:
        return f"{int(m_iso.group(3)):02d}/{int(m_iso.group(2)):02d}/{m_iso.group(1)}"
    dt = parse_date_eu(s)
    if pd.notna(dt):
        return dt.strftime('%d/%m/%Y')
    return s[:10]

CARTELLA_ARCHIVIO = "Archivio_CSV"

# --- CONNESSIONE CLOUD SICURA ---
@st.cache_data(ttl=43200)
def carica_dati_cloud():
    id_db = st.secrets["link_database"].split("/d/")[1].split("/")[0]
    id_cred = st.secrets["link_credenziali"].split("/d/")[1].split("/")[0]
    
    # Il parametro decimal="," aiuta con il formato italiano
    df_atleti = pd.read_csv(f"https://docs.google.com/spreadsheets/d/{id_db}/export?format=csv", decimal=",")
    credenziali = pd.read_csv(f"https://docs.google.com/spreadsheets/d/{id_cred}/export?format=csv")
    
    if 'Data' in df_atleti.columns:
        # 1. Rimuove eventuali spazi invisibili dal testo
        df_atleti['Data'] = df_atleti['Data'].astype(str).str.strip()
        
        # 2. Converte la data. Togliendo dayfirst=True, Pandas si adatta automaticamente 
        # sia al formato italiano che a quello internazionale di Google Sheets.
        df_atleti['Data'] = pd.to_datetime(df_atleti['Data'], format='mixed', errors='coerce')
        
        # (ELIMINATA LA RIGA dropna). 
        # Ora se una data è formattata male su Sheets, viene ignorata per i grafici 
        # ma la riga non viene distrutta e l'atleta continua a esistere!
    
    # FILTRO GLOBALE: forza tutte le metriche di test a tornare numeri (come faceva Excel)
    for col in df_atleti.columns:
        # Escludiamo solo le vere colonne di testo
        if col not in ['Data', 'DataStr', 'Atleta', 'Gruppo']:
            if df_atleti[col].dtype == 'object':
                # Sostituisce virgole sfuggite e forza a numerico (i testi non validi diventano NaN per i grafici)
                df_atleti[col] = pd.to_numeric(df_atleti[col].astype(str).str.replace(',', '.'), errors='coerce')
                
    return df_atleti, credenziali

TESTI_FISIOLOGIA = {
    "Panca": "Maximum Strength Testing (Slow Speed Strength)\nMigliorare la tua forza massima aumenta il potenziale di impulso complessivo...",
    "Squat": "Maximum Strength Testing (Slow Speed Strength)\nMigliorare la tua forza massima aumenta il potenziale di impulso complessivo...",
    "Deadlift": "Maximum Strength Testing (Slow Speed Strength)\nLa forza totale del corpo.",
    "Concentrica": "Maximum Strength Testing (Isometria)\nAl fine di eseguire i massimi livelli di lavoro muscolare, la forza deve essere portata molto lentamente.",
    "Eccentrica": "Maximum Strength Testing (Isometria)\nAl fine di eseguire i massimi livelli di lavoro muscolare, la forza deve essere portata molto lentamente...",
    "Vertical Pull 120°": "Forza di Trazione (Upper Body)\nMisuriamo la capacità di tiro e bloccaggio. L'isometria sovrastima del 10-15% il movimento dinamico.",
    "Vertical Pull 90°": "Forza di Trazione (Upper Body)\nMisuriamo la capacità di tiro e bloccaggio ad angoli articolari specifici...",
    "RFD Dita": "Rates of Force Development (High Speed Strength - Dita)\nMisura la codifica della velocità neurale e la 'forza di contatto' (la capacità di afferrare una presa dinamicamente senza farsela sfuggire).",
    "Vertical Pull RFD": "Rates of Force Development (High Speed Strength - Tirata)\nMisura la potenza esplosiva dei grandi muscoli di tirata (dorso/braccia). Fondamentale per i lanci e i movimenti balistici dinamici.",
    "Endurance 30''": "Anaerobic Capacity (30-Second Max Effort Test)\nValutiamo la capacità del sistema energetico glicolitico senza riposo.",
    "Critical Force 7:3": "Maximum Finger Repeaters (7:3x25)\nLa Critical Force rappresenta il massimo livello di forza sostenibile in uno stato di equilibrio metabolico."
}

st.set_page_config(page_title="Vetrina Atleta", layout="wide", initial_sidebar_state="collapsed")
st.markdown("""
<style>
    /* 5. Sfondo Globale: Chiaro, omogeneo e neutrale ovunque */
    html, body, .stApp, .main,
    div[data-testid="stAppViewContainer"],
    div[data-testid="stAppViewBlockContainer"],
    header[data-testid="stHeader"] {
        background-color: #f8fafc !important;
        color: #334155 !important;
        font-family: 'Inter', sans-serif;
    }

    header[data-testid="stHeader"] { display: none !important; }
    footer { display: none !important; }
    [data-testid="stSidebar"] { display: none !important; }
    [data-testid="collapsedControl"] { display: none !important; }

    /* Titoli: Rimozione di ogni sfondo per evitare effetto pezza */
    h1, h2, h3, h4, h5,
    div[data-testid="stHeadingWithActionElements"],
    div[data-testid="stMarkdownContainer"] h1,
    div[data-testid="stMarkdownContainer"] h2,
    div[data-testid="stMarkdownContainer"] h3,
    div[data-testid="stMarkdownContainer"] h4,
    div[data-testid="stMarkdownContainer"] h5 {
        color: #0f172a !important;
        font-weight: 700;
        margin-bottom: 0.75rem;
        background: transparent !important;
        background-color: transparent !important;
    }

    /* Design Responsivo: 1000px max su PC, fluido su Mobile */
    @media (min-width: 1024px) {
        .main .block-container {
            max-width: 1000px !important;
            padding-top: 1.5rem !important;
            padding-bottom: 2rem !important;
            margin: 0 auto !important;
        }
    }
    @media (max-width: 1023px) {
        .main .block-container {
            max-width: 100% !important;
            padding-top: 1rem !important;
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }
    }

    /* 1. Metriche Native (st.metric): Testi scuri e delta ad alto contrasto */
    div[data-testid="stMetric"] {
        background-color: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        padding: 1rem 1.25rem !important;
        box-shadow: 0 1px 3px rgba(0,0,0,0.05) !important;
    }
    [data-testid="stMetricLabel"] * { color: #475569 !important; font-weight: bold !important; opacity: 1 !important; }
    [data-testid="stMetricValue"] * { color: #0f172a !important; }
    div[data-testid="stMetricDelta"] {
        font-weight: 700 !important;
    }
    div[data-testid="stMetricDelta"]:has(svg[data-testid="stMetricDeltaIcon-Up"]),
    div[data-testid="stMetricDelta"] svg[data-testid="stMetricDeltaIcon-Up"],
    div[data-testid="stMetricDelta"] svg[data-testid="stMetricDeltaIcon-Up"] + div {
        color: #15803d !important;
        fill: #15803d !important;
    }
    div[data-testid="stMetricDelta"]:has(svg[data-testid="stMetricDeltaIcon-Down"]),
    div[data-testid="stMetricDelta"] svg[data-testid="stMetricDeltaIcon-Down"],
    div[data-testid="stMetricDelta"] svg[data-testid="stMetricDeltaIcon-Down"] + div {
        color: #b91c1c !important;
        fill: #b91c1c !important;
    }

    /* 2. Pulsanti e Input: Sfondo bianco/chiaro, testo scuro e bordi definiti */
    .stButton > button {
        background-color: #ffffff !important;
        color: #0f172a !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 6px !important;
        font-weight: 600 !important;
        box-shadow: 0 1px 2px rgba(0,0,0,0.05) !important;
    }
    .stButton > button:hover {
        background-color: #f1f5f9 !important;
        border-color: #94a3b8 !important;
        color: #0f172a !important;
    }
    button[kind="primary"], .stButton > button[kind="primary"] {
        background-color: #2563eb !important;
        color: #ffffff !important;
        border: 1px solid #1d4ed8 !important;
    }
    button[kind="primary"]:hover, .stButton > button[kind="primary"]:hover {
        background-color: #1d4ed8 !important;
        color: #ffffff !important;
    }

    div[data-baseweb="input"],
    div[data-baseweb="input"] > div {
        background-color: #ffffff !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 6px !important;
        color: #0f172a !important;
    }
    div[data-baseweb="input"]:focus-within {
        border-color: #2563eb !important;
        box-shadow: 0 0 0 1px #2563eb !important;
    }
    input, input[type="text"], input[type="password"] {
        background-color: #ffffff !important;
        color: #0f172a !important;
        font-weight: 500 !important;
    }
    input::placeholder {
        color: #94a3b8 !important;
    }
    div[data-testid="stTextInput"] label,
    div[data-testid="stSelectbox"] label,
    div[data-testid="stRadio"] label {
        color: #1e293b !important;
        font-weight: 600 !important;
    }

    /* 3. Menu a tendina (Selectbox): Sfondo bianco con testo scuro (addio sfondo nero) */
    div[data-baseweb="select"],
    div[data-baseweb="select"] > div {
        background-color: #ffffff !important;
        color: #0f172a !important;
        border: 1px solid #cbd5e1 !important;
        border-radius: 6px !important;
    }
    div[data-baseweb="select"] * {
        color: #0f172a !important;
        background-color: transparent;
    }
    div[data-baseweb="select"] svg {
        fill: #475569 !important;
        color: #475569 !important;
    }
    div[data-baseweb="popover"],
    div[data-baseweb="popover"] > div,
    ul[data-baseweb="menu"],
    div[data-baseweb="menu"] {
        background-color: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
        box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.1) !important;
    }
    li[role="option"],
    div[role="option"] {
        background-color: #ffffff !important;
        color: #0f172a !important;
        font-weight: 500 !important;
    }
    li[role="option"]:hover,
    div[role="option"]:hover,
    li[aria-selected="true"] {
        background-color: #f1f5f9 !important;
        color: #2563eb !important;
    }

    /* 4. Tabs: Inattivi grigio scuro su sfondo chiaro, attivi blu scuro su bianco */
    .stTabs [data-baseweb="tab"] * { color: #1e293b !important; font-weight: 600 !important; opacity: 1 !important; visibility: visible !important; }
    .stTabs [aria-selected="true"] * { color: #2563eb !important; }
    .stTabs [data-baseweb="tab-list"] {
        gap: 6px;
        background-color: transparent !important;
        border-bottom: 2px solid #e2e8f0 !important;
        padding-bottom: 0px !important;
    }
    .stTabs [data-baseweb="tab"] {
        background-color: #f1f5f9 !important;
        border: 1px solid #cbd5e1 !important;
        border-bottom: none !important;
        border-radius: 6px 6px 0 0 !important;
        padding: 8px 16px !important;
    }
    .stTabs [data-baseweb="tab"]:hover {
        background-color: #e2e8f0 !important;
    }
    .stTabs [data-baseweb="tab"][aria-selected="true"] {
        background-color: #ffffff !important;
        border-top: 3px solid #2563eb !important;
        border-left: 1px solid #cbd5e1 !important;
        border-right: 1px solid #cbd5e1 !important;
        border-bottom: 2px solid #ffffff !important;
        font-weight: 700 !important;
    }

    /* Box & Card Soft Slate */
    .bio-info-box { background-color: #ffffff; padding: 15px; border-left: 4px solid #3b82f6; border-radius: 6px; font-size: 0.9em; color: #475569; margin-bottom: 20px; box-shadow: 0 1px 2px rgba(0,0,0,0.05); }
    .coach-tip { background-color: #f0fdf4; padding: 15px; border-left: 4px solid #16a34a; border-radius: 6px; font-size: 0.9em; color: #166534; margin-bottom: 20px; box-shadow: 0 1px 2px rgba(0,0,0,0.05); line-height: 1.5; }
    .card-container { display: flex; gap: 1.5rem; margin-bottom: 2rem; flex-wrap: wrap; }

    .metric-card { 
        background: #ffffff; 
        border: 1px solid #e2e8f0; 
        padding: 1.25rem 1.5rem; 
        border-radius: 8px; 
        flex: 1; 
        min-width: 240px; 
        box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.05), 0 2px 4px -1px rgba(0, 0, 0, 0.03); 
    }
    .metric-title { font-size: 0.85rem; color: #64748b; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 0.5rem; }
    .metric-value { font-size: 2.2rem; color: #0f172a; font-weight: 800; line-height: 1.2; }
    .metric-unit { font-size: 1rem; color: #64748b; font-weight: 600; }
    .metric-bw { font-size: 0.95rem; color: #10b981; font-weight: 700; margin-top: 0.25rem; display: block; }
    .metric-sub { font-size: 0.95rem; color: #334155; font-weight: 500; margin-top: 0.75rem; border-top: 1px solid #e2e8f0; padding-top: 0.5rem; }

    div[data-testid="stExpander"] {
        background-color: #ffffff !important;
        border: 1px solid #e2e8f0 !important;
        border-radius: 8px !important;
    }
    div[data-testid="stExpander"] summary {
        color: #0f172a !important;
    }

    /* Alert Asimmetria */
    div.stAlert { color: #333333 !important; }
    div.stAlert * { color: #333333 !important; }
    div[data-testid="stAlert"] * { color: #333333 !important; }

    /* Risoluzione definitiva overflow popup, tooltip, toast e alert su mobile */
    div[data-baseweb="tooltip"],
    div[data-baseweb="popover"],
    div[data-testid="stTooltipContent"],
    div[role="tooltip"],
    div[data-testid="stPopoverBody"] {
        max-width: calc(100vw - 32px) !important;
        width: auto !important;
        box-sizing: border-box !important;
        word-break: break-word !important;
        overflow-wrap: break-word !important;
        white-space: normal !important;
    }

    div[data-baseweb="tooltip"] *,
    div[data-baseweb="popover"] *,
    div[data-testid="stTooltipContent"] *,
    div[role="tooltip"] *,
    div[data-testid="stPopoverBody"] * {
        max-width: 100% !important;
        word-break: break-word !important;
        overflow-wrap: break-word !important;
        white-space: normal !important;
    }

    div[data-testid="stToastContainer"] {
        max-width: calc(100vw - 24px) !important;
        width: auto !important;
        left: 12px !important;
        right: 12px !important;
        box-sizing: border-box !important;
    }

    div[data-testid="stToast"],
    div[data-baseweb="toast"],
    div[data-testid="stAlert"],
    div.stAlert {
        max-width: 100% !important;
        width: 100% !important;
        box-sizing: border-box !important;
        word-break: break-word !important;
        overflow-wrap: break-word !important;
        white-space: normal !important;
    }

    div[data-testid="stToast"] *,
    div[data-baseweb="toast"] *,
    div[data-testid="stAlert"] *,
    div.stAlert * {
        max-width: 100% !important;
        word-break: break-word !important;
        overflow-wrap: break-word !important;
        white-space: normal !important;
    }
</style>
""", unsafe_allow_html=True)

@st.cache_data
def leggi_curva_csv(file_sel):
    try:
        with open(file_sel, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        start_idx = next((i for i, l in enumerate(lines) if l.lower().startswith('time,weight') or l.lower().startswith('time,force')), -1)
        if start_idx == -1:
            return None, None, "Formato CSV non valido"
        df_curva = pd.read_csv(io.StringIO("".join(lines[start_idx:])))
        col_peso = 'weight' if 'weight' in df_curva.columns else (df_curva.columns[1] if len(df_curva.columns) > 1 else None)
        if not col_peso or col_peso not in df_curva.columns:
            return None, None, "Colonna peso non trovata"
        df_curva[col_peso] = pd.to_numeric(df_curva[col_peso], errors='coerce')
        time_raw = pd.to_numeric(df_curva['time'], errors='coerce')
        if time_raw.empty or pd.isna(time_raw.iloc[0]):
            return None, None, "Colonna tempo non valida"
        if time_raw.max() > 100000:
            df_curva['time_sec'] = (time_raw - time_raw.iloc[0]) / 1_000_000
        else:
            df_curva['time_sec'] = time_raw - time_raw.iloc[0]
        return df_curva, col_peso, None
    except Exception:
        return None, None, "Dati non disponibili (N/D)"

df, credenziali = carica_dati_cloud()
if 'Data_dt' not in df.columns and 'Data' in df.columns:
    df['Data_dt'] = pd.to_datetime(df['Data'], format='mixed', errors='coerce').dt.normalize()

atleti_lista = sorted(df['Atleta'].dropna().unique().tolist()) if 'Atleta' in df.columns else []

def calcola_macro_kpi_storici(df_atleta_in):
    """
    Calcola l'ultimo valore valido e il delta (differenza in kg) rispetto alla
    penultima seduta valida per le 4 macro-categorie biomeccaniche.
    """
    df_sort = df_atleta_in.sort_values(by='Data_dt', na_position='first').copy() if 'Data_dt' in df_atleta_in.columns else df_atleta_in.copy()
    
    # 1. Trazione 1RM (Pull-Up 1RM Calcolata o Reale)
    serie_1rm = []
    for _, row in df_sort.iterrows():
        v = None
        for col in ['Pull-Up 1RM Calcolata', 'Pull-Up 1RM Reale']:
            if col in row and pd.notna(row[col]):
                num = pd.to_numeric(str(row[col]).replace(',', '.'), errors='coerce')
                if pd.notna(num) and num > 0:
                    v = float(num)
                    break
        if v is not None:
            serie_1rm.append((v, formatta_data_breve(row.get('Data', ''))))
            
    val_1rm, delta_1rm, dt_1rm = None, None, None
    if serie_1rm:
        val_1rm, dt_1rm = serie_1rm[-1]
        if len(serie_1rm) > 1:
            delta_1rm = val_1rm - serie_1rm[-2][0]

    # 2. Forza Dita Concentrica (max DX/SX per seduta valida)
    serie_conc = []
    for _, row in df_sort.iterrows():
        v_dx = pd.to_numeric(str(row.get('Concentrica DX', '')).replace(',', '.'), errors='coerce')
        v_sx = pd.to_numeric(str(row.get('Concentrica SX', '')).replace(',', '.'), errors='coerce')
        ndx = float(v_dx) if pd.notna(v_dx) and v_dx > 0 else 0.0
        nsx = float(v_sx) if pd.notna(v_sx) and v_sx > 0 else 0.0
        if ndx > 0 or nsx > 0:
            m = max(ndx, nsx)
            lato = "DX" if ndx >= nsx else "SX"
            serie_conc.append((m, lato, formatta_data_breve(row.get('Data', ''))))
            
    val_conc, delta_conc, lato_conc, dt_conc = None, None, "", None
    if serie_conc:
        val_conc, lato_conc, dt_conc = serie_conc[-1]
        if len(serie_conc) > 1:
            delta_conc = val_conc - serie_conc[-2][0]

    # 3. Forza Dita Eccentrica (max DX/SX per seduta valida)
    serie_ecc = []
    for _, row in df_sort.iterrows():
        v_dx = pd.to_numeric(str(row.get('Eccentrica DX', '')).replace(',', '.'), errors='coerce')
        v_sx = pd.to_numeric(str(row.get('Eccentrica SX', '')).replace(',', '.'), errors='coerce')
        ndx = float(v_dx) if pd.notna(v_dx) and v_dx > 0 else 0.0
        nsx = float(v_sx) if pd.notna(v_sx) and v_sx > 0 else 0.0
        if ndx > 0 or nsx > 0:
            m = max(ndx, nsx)
            lato = "DX" if ndx >= nsx else "SX"
            serie_ecc.append((m, lato, formatta_data_breve(row.get('Data', ''))))
            
    val_ecc, delta_ecc, lato_ecc, dt_ecc = None, None, "", None
    if serie_ecc:
        val_ecc, lato_ecc, dt_ecc = serie_ecc[-1]
        if len(serie_ecc) > 1:
            delta_ecc = val_ecc - serie_ecc[-2][0]

    # 4. Endurance 30s (Media o Picco per seduta valida)
    serie_end = []
    for _, row in df_sort.iterrows():
        v_dx = pd.to_numeric(str(row.get("Endurance 30'' DX - Forza Media", '')).replace(',', '.'), errors='coerce')
        v_sx = pd.to_numeric(str(row.get("Endurance 30'' SX - Forza Media", '')).replace(',', '.'), errors='coerce')
        if not (pd.notna(v_dx) and v_dx > 0) and not (pd.notna(v_sx) and v_sx > 0):
            v_dx = pd.to_numeric(str(row.get("Endurance 30'' DX - Picco Max", row.get("Endurance 30'' DX", ''))).replace(',', '.'), errors='coerce')
            v_sx = pd.to_numeric(str(row.get("Endurance 30'' SX - Picco Max", row.get("Endurance 30'' SX", ''))).replace(',', '.'), errors='coerce')
        ndx = float(v_dx) if pd.notna(v_dx) and v_dx > 0 else 0.0
        nsx = float(v_sx) if pd.notna(v_sx) and v_sx > 0 else 0.0
        if ndx > 0 or nsx > 0:
            m = max(ndx, nsx)
            lato = "DX" if ndx >= nsx else "SX"
            serie_end.append((m, lato, formatta_data_breve(row.get('Data', ''))))
            
    val_end, delta_end, lato_end, dt_end = None, None, "", None
    if serie_end:
        val_end, lato_end, dt_end = serie_end[-1]
        if len(serie_end) > 1:
            delta_end = val_end - serie_end[-2][0]

    return {
        "1rm": (val_1rm, delta_1rm, dt_1rm),
        "conc": (val_conc, delta_conc, lato_conc, dt_conc),
        "ecc": (val_ecc, delta_ecc, lato_ecc, dt_ecc),
        "end": (val_end, delta_end, lato_end, dt_end)
    }

# ==============================================================================
# 1. GATEKEEPER: LOGIN DINAMICO DA CREDENZIALI CLOUD & PERSISTENZA COOKIE (F5)
# ==============================================================================
COOKIE_CONFIG = st.secrets.get("cookie", {
    "name": "tindeq_atleta_cookie",
    "key": "una_firma_segreta_qualsiasi_molto_lunga",
    "expiry_days": 30
})

class CookieAuthenticator:
    """
    Gestore per l'autenticazione persistente e cookie di sessione.
    Risolve la disconnessione su reload (F5) memorizzando un token HMAC crittografato
    con scadenza definita in expiry_days (default 30 giorni).
    """
    def __init__(self, cookie_config):
        self.cookie_name = cookie_config.get("name", "tindeq_atleta_cookie")
        self.cookie_key = cookie_config.get("key", "una_firma_segreta_qualsiasi_molto_lunga")
        self.expiry_days = int(cookie_config.get("expiry_days", 30))

    def genera_token(self, username, ruolo, nome_atleta):
        exp = int(time.time()) + (self.expiry_days * 86400)
        payload = json.dumps({"u": username, "r": ruolo, "a": nome_atleta, "exp": exp}, separators=(',', ':'))
        p_b64 = base64.urlsafe_b64encode(payload.encode('utf-8')).decode('utf-8')
        sig = hmac.new(self.cookie_key.encode('utf-8'), p_b64.encode('utf-8'), hashlib.sha256).hexdigest()
        return f"{p_b64}.{sig}"

    def valida_token(self, token_str):
        if not token_str or "." not in token_str:
            return None
        try:
            p_b64, sig = token_str.rsplit(".", 1)
            exp_sig = hmac.new(self.cookie_key.encode('utf-8'), p_b64.encode('utf-8'), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, exp_sig):
                return None
            p_json = base64.urlsafe_b64decode(p_b64.encode('utf-8')).decode('utf-8')
            data = json.loads(p_json)
            if time.time() > data.get("exp", 0):
                return None
            return data
        except Exception:
            return None

    def ripristina_sessione(self):
        token = None
        try:
            token = st.context.cookies.get(self.cookie_name)
        except Exception:
            pass
        if not token:
            token = st.query_params.get(self.cookie_name)
        if token:
            data = self.valida_token(token)
            if data:
                st.session_state.logged_in = True
                st.session_state.nome_utente = data.get("u")
                st.session_state.ruolo = data.get("r")
                st.session_state.nome_atleta_esatto = data.get("a")
                if self.cookie_name not in st.query_params:
                    st.query_params[self.cookie_name] = token
                return True
            else:
                if self.cookie_name in st.query_params:
                    del st.query_params[self.cookie_name]
        return False

    def salva_sessione(self, username, ruolo, nome_atleta):
        token = self.genera_token(username, ruolo, nome_atleta)
        st.query_params[self.cookie_name] = token

    def logout(self):
        if self.cookie_name in st.query_params:
            del st.query_params[self.cookie_name]
        st.session_state.logged_in = False
        st.session_state.ruolo = None
        st.session_state.nome_utente = None
        st.session_state.nome_atleta_esatto = None

# Inizializzazione authenticator da configurazione secrets
authenticator = CookieAuthenticator(COOKIE_CONFIG)

if 'logged_in' not in st.session_state:
    st.session_state.logged_in = False
    st.session_state.ruolo = None
    st.session_state.nome_utente = None
    st.session_state.nome_atleta_esatto = None

# Ripristino automatico della sessione al reload (F5) tramite cookie persistente
if not st.session_state.logged_in:
    authenticator.ripristina_sessione()

if not st.session_state.logged_in:
    df_credenziali = credenziali.copy()
    col_l1, col_l2, col_l3 = st.columns([1, 2, 1])
    with col_l2:
        col_log_l, col_log_c, col_log_r = st.columns([1, 1.5, 1])
        with col_log_c:
            st.image("logo_asd.png", width=150)
        st.markdown("<div style='text-align: center; margin-top: 0.5rem; margin-bottom: 1.5rem;'>", unsafe_allow_html=True)
        st.title("Vetrina Atleta")
        st.caption("Piattaforma di consultazione dati personali Tindeq")
        st.markdown("</div>", unsafe_allow_html=True)
        
        with st.form("login_form", clear_on_submit=False):
            st.markdown("#### Accesso Riservato")
            user_input = st.text_input("Username:", placeholder="Inserisci il tuo username").strip()
            pass_input = st.text_input("Password:", type="password", placeholder="Inserisci la password").strip()
            btn_accedi = st.form_submit_button("Accedi alla Vetrina", type="primary", use_container_width=True)
            
            if btn_accedi:
                match_riga = None
                for _, row in df_credenziali.iterrows():
                    u_csv = str(row['username']).strip()
                    p_csv = str(row['password']).strip()
                    if u_csv.lower() == user_input.lower() and p_csv == pass_input:
                        match_riga = row
                        break
                        
                if match_riga is not None:
                    atleta_target = str(match_riga['nome_atleta_esatto']).strip()
                    u_clean = str(match_riga['username']).strip()
                    st.session_state.logged_in = True
                    st.session_state.nome_atleta_esatto = atleta_target
                    if u_clean.lower() == "admin" or atleta_target.upper() == "TUTTI":
                        st.session_state.ruolo = "Admin"
                        st.session_state.nome_utente = u_clean
                    else:
                        st.session_state.ruolo = "Atleta"
                        st.session_state.nome_utente = atleta_target
                    
                    # Salva il cookie persistente (valido per expiry_days, es. 30 giorni) per evitare disconnessioni su F5
                    authenticator.salva_sessione(st.session_state.nome_utente, st.session_state.ruolo, st.session_state.nome_atleta_esatto)
                    st.rerun()
                else:
                    st.error("Credenziali non corrette. Riprova.")
        st.stop()

# ==============================================================================
# 2. INTESTAZIONE & VINCOLO SESSIONE ATLETA (Sola Lettura)
# ==============================================================================
col_top_h, col_top_out = st.columns([3, 1])
with col_top_h:
    if st.session_state.ruolo == "Admin" or str(st.session_state.nome_atleta_esatto).upper() == "TUTTI":
        col_logo, col_titolo = st.columns([1, 8], vertical_alignment="center")
        with col_logo:
            st.image("logo_asd.png", width=80)
        with col_titolo:
            st.title("Vetrina Atleta — Vista Admin")
        col_sel_at, col_sz = st.columns([2, 1])
        with col_sel_at:
            mostra_inattivi = st.checkbox("Mostra anche atleti inattivi (> 2 anni)", value=False, key="atleta_mostra_inattivi")
            lista_atleti_sel = atleti_lista
            if not mostra_inattivi and 'Data_dt' in df.columns and 'Atleta' in df.columns:
                soglia_attivi = pd.Timestamp.now() - pd.DateOffset(years=2)
                ultimi_test = df.groupby('Atleta')['Data_dt'].max()
                ultimi_test = pd.to_datetime(ultimi_test, errors='coerce')
                atleti_attivi = set(ultimi_test[(ultimi_test >= soglia_attivi) | (ultimi_test.isna())].index)
                lista_filtrata = [a for a in atleti_lista if a in atleti_attivi]
                if lista_filtrata:
                    lista_atleti_sel = lista_filtrata
            atleta_selezionato = st.selectbox("Seleziona Profilo Atleta:", lista_atleti_sel, key="sel_coach_atleta")
        with col_sz:
            dim_grafico = st.radio("Dimensione Grafici:", ["Compatta (Piccola)", "Standard (Grande)"], horizontal=True, key="sel_dim_grafico")
    else:
        atleta_selezionato = st.session_state.nome_atleta_esatto
        col_logo, col_titolo = st.columns([1, 8], vertical_alignment="center")
        with col_logo:
            st.image("logo_asd.png", width=80)
        with col_titolo:
            st.title(f"Vetrina Atleta — {atleta_selezionato}")
        dim_grafico = "Standard (Grande)"

with col_top_out:
    st.write("")
    st.caption(f"**{st.session_state.nome_utente}** ({st.session_state.ruolo})")
    col_btn_sync, col_btn_logout = st.columns([1, 1])
    with col_btn_sync:
        if st.button("Sincronizza Dati", key="btn_sync_top", use_container_width=True, help="Ricarica i dati aggiornati dal Cloud Google Sheets"):
            st.cache_data.clear()
            st.rerun()
    with col_btn_logout:
        if st.button("Esci", key="btn_logout", use_container_width=True):
            authenticator.logout()
            st.rerun()

fig_size = (10, 4) if dim_grafico == "Standard (Grande)" else (8, 2.5)
df_atleta = df[df['Atleta'] == atleta_selezionato].copy()
if 'Data' in df_atleta.columns:
    df_atleta['Data'] = pd.to_datetime(df_atleta['Data'], format='mixed', errors='coerce').dt.normalize()
    df_atleta = df_atleta.sort_values(by='Data', na_position='first').copy()
    df_atleta['Data_dt'] = df_atleta['Data']

# --- FUNZIONI DI ORDINAMENTO CRONOLOGICO MENÙ ---
def estrai_data_per_ordinamento(chiave_tendina):
    match = re.search(r'\[(\d{2}/\d{2}/\d{4})\]', chiave_tendina)
    if match:
        try: return datetime.strptime(match.group(1), "%d/%m/%Y")
        except: pass
    return datetime.min

# --- FUNZIONI DI SUPPORTO ARCHIVIO ---
def estrai_lato(nome_file_pulito):
    if 'dx' in nome_file_pulito: return "DX"
    if 'sx' in nome_file_pulito: return "SX"
    return "Lato Sconosciuto"

def individua_colonna_db(percorso):
    nome_file = os.path.basename(percorso).lower()
    nome_file_pulito = nome_file.replace("endurance_test_", "").replace("rfd_test_", "").replace("cf_test_", "").replace("data_set_", "")
    percorso_lower = percorso.lower()
    parti_percorso = percorso_lower.replace('\\', '/').split('/')
    lato = estrai_lato(nome_file_pulito)
    lato_suff = f" {lato}" if lato != "Lato Sconosciuto" else " (Lato Sconosciuto)"
    
    if '7-3x25' in parti_percorso: return f"Dita - Critical Force 7:3 {lato}" if lato != "Lato Sconosciuto" else "Dita - Critical Force 7:3"
    if '30s' in parti_percorso: return f"Endurance 30''{lato_suff} - Picco Max"
    if 'fingers' in parti_percorso:
        if 'conc' in nome_file_pulito: return f"Dita - Concentrica {lato}" if lato != "Lato Sconosciuto" else "Dita - Concentrica"
        if 'ecc' in nome_file_pulito: return f"Dita - Eccentrica {lato}" if lato != "Lato Sconosciuto" else "Dita - Eccentrica"
        return f"Dita - Stese {lato}" if lato != "Lato Sconosciuto" else "Dita - Stese"
    
    in_cartella_endurance = 'endurance' in parti_percorso
    in_cartella_peak = 'peak' in parti_percorso
    in_cartella_rfd = 'rfd' in parti_percorso
    
    if in_cartella_endurance:
        if 'cf' in nome_file_pulito or '73' in nome_file_pulito or '7-3' in nome_file_pulito or '7 3' in nome_file_pulito:
            return f"Dita - Critical Force 7:3 {lato}" if lato != "Lato Sconosciuto" else "Dita - Critical Force 7:3"
        return f"Endurance 30''{lato_suff} - Picco Max"
            
    if in_cartella_rfd:
        if 'vertical' in nome_file_pulito or 'pull' in nome_file_pulito or '120' in nome_file_pulito or '90' in nome_file_pulito: return f"Vertical Pull RFD {lato}" if lato != "Lato Sconosciuto" else "Vertical Pull RFD (Sconosciuto)"
        return f"RFD Dita {lato}" if lato != "Lato Sconosciuto" else "RFD Dita (Sconosciuto)"
            
    if in_cartella_peak:
        if 'conc' in nome_file_pulito: return f"Dita - Concentrica {lato}" if lato != "Lato Sconosciuto" else "Dita - Concentrica"
        if 'ecc' in nome_file_pulito: return f"Dita - Eccentrica {lato}" if lato != "Lato Sconosciuto" else "Dita - Eccentrica"
        if 'stese' in nome_file_pulito: return f"Dita - Stese {lato}" if lato != "Lato Sconosciuto" else "Dita - Stese"
        if '120' in nome_file_pulito or 'vertical' in nome_file_pulito or 'pull' in nome_file_pulito: return f"Vertical Pull 120° {lato}" if lato != "Lato Sconosciuto" else "Vertical Pull 120° (Sconosciuto)"
        if '90' in nome_file_pulito: return f"Vertical Pull 90° {lato}" if lato != "Lato Sconosciuto" else "Vertical Pull 90° (Sconosciuto)"
        return "Test Sconosciuto"

    if 'cf' in nome_file_pulito or '73' in nome_file_pulito or '7-3' in nome_file_pulito or '7 3' in nome_file_pulito:
        return f"Dita - Critical Force 7:3 {lato}" if lato != "Lato Sconosciuto" else "Dita - Critical Force 7:3"
    if any(x in nome_file_pulito for x in ['endurance', '30s', '30 sec', '30dx', '30sx', '30 dx', '30 sx']): return f"Endurance 30''{lato_suff} - Picco Max"
    if 'rfd' in nome_file_pulito:
        if 'vertical' in nome_file_pulito or 'pull' in nome_file_pulito or '120' in nome_file_pulito or '90' in nome_file_pulito: return f"Vertical Pull RFD {lato}" if lato != "Lato Sconosciuto" else "Vertical Pull RFD (Sconosciuto)"
        return f"RFD Dita {lato}" if lato != "Lato Sconosciuto" else "RFD Dita (Sconosciuto)"
    if 'conc' in nome_file_pulito: return f"Dita - Concentrica {lato}" if lato != "Lato Sconosciuto" else "Dita - Concentrica"
    if 'ecc' in nome_file_pulito: return f"Dita - Eccentrica {lato}" if lato != "Lato Sconosciuto" else "Dita - Eccentrica"
    if 'stese' in nome_file_pulito: return f"Dita - Stese {lato}" if lato != "Lato Sconosciuto" else "Dita - Stese"
    if '120' in nome_file_pulito or 'vertical' in nome_file_pulito or 'pull' in nome_file_pulito: return f"Vertical Pull 120° {lato}" if lato != "Lato Sconosciuto" else "Vertical Pull 120° (Sconosciuto)"
    if '90' in nome_file_pulito: return f"Vertical Pull 90° {lato}" if lato != "Lato Sconosciuto" else "Vertical Pull 90° (Sconosciuto)"
    
    return "Test Sconosciuto"

def calcola_record_assoluto(colonna_base, df_target=None):
    df_src = df_target if df_target is not None else df_atleta
    test_manuali_esatti = ['Panca', 'Squat', 'Deadlift', 'Push-up MAX rep', 'N° Trazioni', "Sit-up in 30''", 'Planck palla medica sec.', 'Box Jump', 'Squat contro parete']
    if colonna_base in test_manuali_esatti:
        cols = [c for c in df_src.columns if c == colonna_base]
    else:
        cols = [c for c in df_src.columns if colonna_base in c and 'Media' not in c]
        
    val_max = 0; info = {"valore": 0, "lato": "", "data": "", "bw": 0}
    for c in cols:
        df_temp = df_src.dropna(subset=[c])
        if not df_temp.empty:
            for idx, row in df_temp.iterrows():
                val = pd.to_numeric(str(row[c]).replace(',', '.'), errors='coerce')
                if pd.notna(val) and val > val_max:
                    val_max = val
                    peso = row['Peso Corporeo'] if 'Peso Corporeo' in row and pd.notna(row['Peso Corporeo']) else 0
                    if (pd.isna(peso) or peso == 0) and 'Peso Corporeo' in df_src.columns:
                        pesi_validi = pd.to_numeric(df_src['Peso Corporeo'].astype(str).str.replace(',', '.'), errors='coerce').dropna()
                        peso = pesi_validi.iloc[-1] if not pesi_validi.empty else 0
                    info = {"valore": val, "lato": c.split(' ')[-1] if 'DX' in c or 'SX' in c else "Assoluto", "data": row['Data'], "bw": peso}
    return info

def render_card(titolo, info, unit="kg", fmax=None):
    if info["valore"] > 0:
        formato_card = ".0f" if (titolo == "N° Trazioni" or unit == "rep") else ".1f"
        unit_card = "" if titolo == "N° Trazioni" else unit
        html = f'<div class="metric-card"><div class="metric-title">{titolo}</div>'
        html += f'<div class="metric-value">{info["valore"]:{formato_card}} <span class="metric-unit">{unit_card}</span></div>'
        
        # Conversione sicura per evitare TypeError se 'bw' è una stringa o vuoto
        bw_val = pd.to_numeric(str(info["bw"]).replace(',', '.'), errors='coerce')
        if pd.notna(bw_val) and bw_val > 0 and unit == "kg":
            perc = (info["valore"] / bw_val) * 100
            html += f'<span class="metric-bw">{perc:.1f}% BW</span>'
        elif unit == "kg/s":
            if pd.notna(bw_val) and bw_val > 0:
                html += f'<span class="metric-bw">{((info["valore"] / 10.0) / bw_val) * 100:.0f}% BW in 0,1s</span>'
            if fmax is not None and pd.notna(fmax) and fmax > 0:
                html += f'<span class="metric-bw" style="color: #6366f1;">{(fmax / info["valore"]) * 1000:.0f} ms al Max</span>'
            
        data_card = formatta_data_breve(info["data"])
        html += f'<div class="metric-sub">Lato: {info["lato"]} | Data: <b>{data_card}</b></div></div>'
        return html
    return None

tab1, tab4, tab5, tab_riepilogo = st.tabs(["Record & Best", "Storico Analitico", "Analisi Avanzata", "Riepilogo Qualità"])

with tab1:

    # ==============================================================================
    # SPIDER CHART BIOMECCANICO RADIALE (% BODYWEIGHT)
    # ==============================================================================
    st.markdown("### Profilo Biomeccanico — Forza Massima & Metabolismo")

    peso_kpi = None
    if 'Peso Corporeo' in df_atleta.columns:
        p_validi = pd.to_numeric(df_atleta['Peso Corporeo'].astype(str).str.replace(',', '.'), errors='coerce').dropna()
        if not p_validi.empty:
            peso_kpi = float(p_validi.iloc[-1])

    if not peso_kpi or peso_kpi <= 0:
        st.warning("Peso corporeo non disponibile: registra il peso corporeo dell'atleta per visualizzare lo Spider Chart del profilo biomeccanico (% BW).")
    else:
        # Helper per estrarre l'ultimo valore valido (>0) in ordine cronologico e la rispettiva DataStr
        def estrai_ultimo_test_valido(colonne):
            cols_exist = [c for c in colonne if c in df_atleta.columns]
            if not cols_exist:
                return 0.0, None
            df_num = df_atleta[cols_exist].apply(lambda col: pd.to_numeric(col.astype(str).str.replace(',', '.'), errors='coerce'))
            max_per_riga = df_num.max(axis=1)
            valide = df_atleta[max_per_riga > 0]
            if not valide.empty:
                valide_dt = valide.dropna(subset=['Data'])
                r = valide_dt.iloc[-1] if not valide_dt.empty else valide.iloc[-1]
                v = float(max_per_riga.loc[r.name])
                raw_dt = r.get('Data')
                if pd.isna(raw_dt) or raw_dt is None:
                    raw_dt = r.get('DataStr')
                dt = formatta_data_breve(raw_dt)
                return v, dt
            return 0.0, None

        ottieni_ultimo_valore = lambda df, cols: estrai_ultimo_test_valido(cols)

        # 1. Dita Concentrica (picco max tra DX e SX)
        val_conc, data_conc = estrai_ultimo_test_valido(['Concentrica DX', 'Concentrica SX'])

        # 2. Dita Eccentrica (picco max tra DX e SX)
        val_ecc, data_ecc = estrai_ultimo_test_valido(['Eccentrica DX', 'Eccentrica SX'])

        # 3. Dita Stese (picco max tra DX e SX)
        stese_picco, d_stese = ottieni_ultimo_valore(df_atleta, ['Stese DX', 'Stese SX'])

        # 4. Endurance 30s (Forza Media tra DX e SX)
        cols_end_media = [c for c in df_atleta.columns if "endurance 30''" in c.lower() and "forza media" in c.lower()]
        if not cols_end_media:
            cols_end_media = [c for c in df_atleta.columns if "endurance" in c.lower() and "30" in c.lower() and "media" in c.lower()]
        if not cols_end_media:
            cols_end_media = ["Endurance 30'' DX - Forza Media", "Endurance 30'' SX - Forza Media"]
        cols_end_use = cols_end_media
        val_end, data_end = estrai_ultimo_test_valido(cols_end_media)
        if val_end <= 0:
            cols_end_backup = [c for c in df_atleta.columns if "endurance 30''" in c.lower() and "picco" in c.lower()]
            if cols_end_backup:
                val_end, data_end = estrai_ultimo_test_valido(cols_end_backup)
                cols_end_use = cols_end_backup
        endurance_dx, _ = estrai_ultimo_test_valido([c for c in cols_end_use if "dx" in c.lower()])
        endurance_sx, _ = estrai_ultimo_test_valido([c for c in cols_end_use if "sx" in c.lower()])

        # 5. Critical Force 7:3 (picco max tra DX e SX)
        cols_cf = [c for c in df_atleta.columns if "critical force" in c.lower()]
        val_cf, data_cf = estrai_ultimo_test_valido(cols_cf)
        cf_dx, _ = estrai_ultimo_test_valido([c for c in cols_cf if "dx" in c.lower()])
        cf_sx, _ = estrai_ultimo_test_valido([c for c in cols_cf if "sx" in c.lower()])

        # 6. Trazione 1RM (Pull-Up 1RM Calcolata o Reale)
        val_trazione, data_trazione = estrai_ultimo_test_valido(['Pull-Up 1RM Calcolata', 'Pull-Up 1RM Reale'])

        # Conversione in Forza Relativa (% Bodyweight) con l'ultimo peso noto
        categorie = ['Dita Concentrica', 'Dita Eccentrica', 'Dita Stese', 'Endurance 30s (Forza Media)', 'Critical Force 7:3', 'Trazione 1RM']
        valori_kg = [val_conc, val_ecc, stese_picco, val_end, val_cf, val_trazione]
        date_test = [formatta_data_breve(data_conc), formatta_data_breve(data_ecc), formatta_data_breve(d_stese), formatta_data_breve(data_end), formatta_data_breve(data_cf), formatta_data_breve(data_trazione)]
        valori_perc = [(v / peso_kpi) * 100 if v > 0 else 0.0 for v in valori_kg]
        perc_conc, perc_ecc, perc_stese, perc_end, perc_cf, perc_trazione = valori_perc

        if not any(v > 0 for v in valori_kg):
            st.info("Nessun dato valido registrato nello storico per le 6 macro-categorie dello Spider Chart.")
        else:
            # Fissaggio dinamico della scala radiale
            max_val_rilevato = max(valori_perc) if valori_perc else 0.0
            if max_val_rilevato < 100.0:
                max_scala = 100.0
            else:
                max_scala = float(math.ceil(max_val_rilevato / 10.0) * 10)

            # Chiusura ciclica del poligono radar e customdata con le date reali
            r_vals = valori_perc + [valori_perc[0]]
            theta_vals = categorie + [categorie[0]]
            customdata_vals = date_test + [date_test[0]]

            layout_radar = go.Layout(
                polar=dict(
                    radialaxis=dict(
                        visible=True,
                        range=[0, 100],
                        autorange=False,
                        ticksuffix="%",
                        tickfont=dict(size=11, color="#475569"),
                        gridcolor="#cbd5e1",
                    ),
                    angularaxis=dict(
                        tickfont=dict(size=12, color="#0f172a", family="Inter, sans-serif"),
                        gridcolor="#e2e8f0",
                    ),
                    bgcolor="rgba(248, 250, 252, 0.5)"
                ),
                title=dict(
                    text=f"Profilo Biomeccanico — Ultimi Test Registrati (% BW — Peso: {peso_kpi:.1f} kg)",
                    font=dict(size=15, color="#0f172a"),
                    x=0.5,
                    xanchor='center'
                ),
                margin=dict(l=85, r=85, t=50, b=40),  # Aumenta i margini laterali per non tagliare le etichette di testo lunghe
                showlegend=False,
                height=450,
                dragmode=False
            )

            fig_spider = go.Figure(
                data=go.Scatterpolar(
                    r=r_vals,
                    theta=theta_vals,
                    customdata=customdata_vals,
                    fill='toself',
                    fillcolor='rgba(37, 99, 235, 0.25)',
                    line=dict(color='#2563eb', width=2),
                    marker=dict(size=7, color='#1d4ed8'),
                    name=atleta_selezionato,
                    hovertemplate="<b>%{theta}</b>: %{r:.1f}% BW<br>Data test: %{customdata}<extra></extra>"
                ),
                layout=layout_radar
            )

            st.plotly_chart(fig_spider, use_container_width=True, config={'displayModeBar': False})

            # Didascalia con le date reali degli ultimi test validi
            st.caption(
                f"Profilo basato sugli ultimi test validi — "
                f"Dita Concentrica: {formatta_data_breve(data_conc)} | "
                f"Dita Eccentrica: {formatta_data_breve(data_ecc)} | "
                f"Dita Stese: {formatta_data_breve(d_stese)} | "
                f"Endurance 30s (Forza Media): {formatta_data_breve(data_end)} | "
                f"Critical Force 7:3: {formatta_data_breve(data_cf)} | "
                f"Trazione 1RM: {formatta_data_breve(data_trazione)}"
            )

            # --- VALUTAZIONE BIOMECCANICA (LINGUAGGIO SEMPLICE PER L'ATLETA) ---
            st.markdown("##### Valutazione del Tuo Profilo (Spiegazione Semplice)")

            # 1. Sicurezza Dita e Pulegge (Concentrica vs Eccentrica)
            if val_conc > 0 and val_ecc > 0:
                ratio_pe = (val_conc / val_ecc) * 100
                d_info = f"(Concentrica: {formatta_data_breve(data_conc)} | Eccentrica: {formatta_data_breve(data_ecc)})"
                if val_conc >= (0.95 * val_ecc):
                    st.error(
                        f"**1. Sicurezza Dita e Tendini — Attenzione Pulegge {d_info}:** I muscoli delle dita riescono a tirare "
                        f"({val_conc:.1f} kg / {perc_conc:.1f}% del tuo peso) quasi quanto o più di quello che i tuoi tendini e pulegge "
                        f"reggono in sicurezza ({val_ecc:.1f} kg / {perc_ecc:.1f}% del tuo peso; rapporto **{ratio_pe:.1f}%**, soglia sicura < 95%). "
                        f"Evita lanci su tacche piccole e movimenti bruschi: inserisci tenute controllate al trave per rinforzare tendini e pulegge."
                    )
                else:
                    st.success(
                        f"**1. Sicurezza Dita e Tendini — Tutto Ok {d_info}:** I tuoi tendini e legamenti hanno un buon margine di sicurezza. "
                        f"La tenuta passiva ({val_ecc:.1f} kg) è più alta della forza attiva ({val_conc:.1f} kg), rapporto al **{ratio_pe:.1f}%** "
                        f"(sotto la soglia di rischio del 95%). Puoi allenare la forza in sicurezza."
                    )
            elif val_conc > 0 or val_ecc > 0:
                st.info("1. Sicurezza Dita e Tendini: Manca uno dei due test (Concentrica o Eccentrica) per controllare il margine di sicurezza delle tue pulegge.")

            # 2. Forza Braccia vs Forza Dita (Trazione 1RM vs Dita Concentrica)
            if perc_trazione > 0 and perc_conc > 0:
                diff_mt = perc_trazione - perc_conc
                d_info_mt = f"(Trazione: {formatta_data_breve(data_trazione)} | Dita: {formatta_data_breve(data_conc)})"
                if diff_mt > 15.0:
                    st.warning(
                        f"**2. Braccia vs Dita — Dita da Rinforzare {d_info_mt}:** Hai tanta forza nelle braccia e nella schiena "
                        f"({perc_trazione:.1f}% del peso in trazione), ma le dita ({perc_conc:.1f}% del peso) fanno fatica a tenere prese piccole "
                        f"per sfruttare tutta quella forza (differenza di **{diff_mt:.1f} punti %**). "
                        f"Consiglio: dedica più spazio a sospensioni al trave per far crescere la forza delle dita."
                    )
                elif diff_mt < -15.0:
                    st.info(
                        f"**2. Braccia vs Dita — Dita Forti, Braccia da Potenziare {d_info_mt}:** Le tue dita sono molto forti "
                        f"({perc_conc:.1f}% del peso) rispetto alla forza di trazione delle braccia ({perc_trazione:.1f}% del peso, scarto {abs(diff_mt):.1f}%). "
                        f"Consiglio: allena di più le trazioni e i bloccaggi per sfruttare al massimo le prese che già riesci a tenere."
                    )
                else:
                    st.success(
                        f"**2. Braccia vs Dita — Equilibrio Ottimale {d_info_mt}:** Ottima armonia tra forza di trazione ({perc_trazione:.1f}% del peso) "
                        f"e forza delle dita ({perc_conc:.1f}% del peso, differenza di soli {abs(diff_mt):.1f}%). "
                        f"La forza di braccia e schiena si trasferisce bene sulle prese."
                    )
            elif perc_trazione > 0 or perc_conc > 0:
                st.info("2. Braccia vs Dita: Servono sia il test di Trazione 1RM che quello delle Dita (Concentrica) per confrontare braccia e dita.")

            # 3. Resistenza Breve 30s (Endurance 30s Forza Media vs Dita Concentrica)
            if endurance_dx > 0 and endurance_sx > 0:
                asimmetria_metabolica = abs(endurance_dx - endurance_sx) / max(endurance_dx, endurance_sx) * 100
            else:
                asimmetria_metabolica = 0

            if perc_end > 0 and perc_conc > 0:
                ratio_end = (perc_end / perc_conc) * 100
                d_info_end = f"(Resistenza 30s: {formatta_data_breve(data_end)} | Forza Dita: {formatta_data_breve(data_conc)})"
                if asimmetria_metabolica > 15:
                    st.warning(
                        f"⚠️ **3. Resistenza Breve (30s) {d_info_end}:** Un braccio si stanca molto prima dell'altro "
                        f"(differenza del {asimmetria_metabolica:.1f}% — DX: {endurance_dx:.1f} kg | SX: {endurance_sx:.1f} kg). "
                        f"Allena il braccio più debole con qualche serie mirata per pareggiare la tenuta."
                    )
                elif perc_end < (0.50 * perc_conc):
                    st.warning(
                        f"**3. Resistenza Breve (30s) — Cala in Fretta {d_info_end}:** Nei 30 secondi di sforzo continuo riesci a tenere solo il "
                        f"**{ratio_end:.1f}%** della tua forza massima ({perc_end:.1f}% del peso contro {perc_conc:.1f}%). "
                        f"In parete significa che sui passi intensi ti stanchi velocemente. Inserisci serie ripetute su prese medie per aumentare la tenuta."
                    )
                elif perc_end >= (0.70 * perc_conc):
                    st.success(
                        f"**3. Resistenza Breve (30s) — Ottima Tenuta {d_info_end}:** Nei 30 secondi mantieni ben il **{ratio_end:.1f}%** "
                        f"della tua forza massima ({perc_end:.1f}% del peso) con entrambi i lati ben equilibrati. Ottima capacità di reggere sezioni dure!"
                    )
                else:
                    st.info(
                        f"**3. Resistenza Breve (30s) — Nella Norma {d_info_end}:** Mantieni il **{ratio_end:.1f}%** della tua forza massima "
                        f"({perc_end:.1f}% del peso) per 30 secondi. Livello discreto, con buon margine di miglioramento."
                    )
            elif perc_end > 0:
                if asimmetria_metabolica > 15:
                    st.warning(
                        f"⚠️ **3. Resistenza Breve (30s) (test: {formatta_data_breve(data_end)}):** Differenza importante tra i due lati "
                        f"({asimmetria_metabolica:.1f}% — DX: {endurance_dx:.1f} kg | SX: {endurance_sx:.1f} kg). Serve lavoro mirato sul lato più debole."
                    )
                else:
                    st.info(f"3. Resistenza Breve (30s): Media registrata a {perc_end:.1f}% del peso ({val_end:.1f} kg, test: {formatta_data_breve(data_end)}). Fai anche il test di Forza Concentrica per vedere quanta forza riesci a mantenere.")
            else:
                st.caption("3. Resistenza Breve (30s): Nessun test Endurance 30s registrato finora.")

            # 4. Equilibrio Tipo di Presa (Dita Stese vs Semiarcuata Concentrica)
            if stese_picco > 0 and val_conc > 0:
                ratio_presa = (stese_picco / val_conc) * 100
                d_info_presa = f"(Dita Stese: {formatta_data_breve(d_stese)} | Concentrica Semiarcuata: {formatta_data_breve(data_conc)})"
                if ratio_presa >= 85.0:
                    st.success(
                        f"**4. Equilibrio Tipo di Presa — Ben Bilanciato {d_info_presa}:** "
                        f"A dita stese tiri **{stese_picco:.1f} kg**, cioè il **{ratio_presa:.1f}%** della semiarcuata concentrica ({val_conc:.1f} kg). "
                        f"Sei forte sia sulle tacche in semiarcuata che sulle prese aperte/svase, riducendo il rischio di fastidi alle dita."
                    )
                else:
                    st.warning(
                        f"**4. Equilibrio Tipo di Presa — Prevalenza Semiarcuata {d_info_presa}:** "
                        f"A dita stese tiri **{stese_picco:.1f} kg**, cioè solo il **{ratio_presa:.1f}%** della semiarcuata concentrica ({val_conc:.1f} kg, obiettivo > 85%). "
                        f"Sei molto più forte in semiarcuata rispetto a quando tieni le dita stese. "
                        f"Allena di più le sospensioni a dita stese (presa aperta): ti aiuterà sugli svasi e proteggerà le pulegge delle dita."
                    )
            elif stese_picco > 0 or val_conc > 0:
                st.info("4. Equilibrio Tipo di Presa: Manca uno tra il test Dita Concentrica (Semiarcuata) e Dita Stese (Aperta) per il confronto.")
            else:
                st.caption("4. Equilibrio Tipo di Presa: Nessun dato disponibile per Dita Stese e Concentrica Semiarcuata.")

            # 5. Resistenza sulle Vie Lunghe / Recupero (Critical Force vs Dita Concentrica)
            if cf_dx > 0 and cf_sx > 0:
                asimmetria_cf = abs(cf_dx - cf_sx) / max(cf_dx, cf_sx) * 100
            else:
                asimmetria_cf = 0

            if val_cf > 0 and val_conc > 0:
                ratio_cf = (val_cf / val_conc) * 100
                d_info_cf = f"(Critical Force: {formatta_data_breve(data_cf)} | Concentrica: {formatta_data_breve(data_conc)})"
                if asimmetria_cf > 15:
                    st.warning(
                        f"⚠️ **5. Resistenza Lunga & Recupero {d_info_cf}:** Un avambraccio recupera peggio dell'altro "
                        f"(differenza del {asimmetria_cf:.1f}% nel test 7:3 — DX: {cf_dx:.1f} kg | SX: {cf_sx:.1f} kg). Dedica qualche serie extra al lato più debole."
                    )
                elif ratio_cf >= 45.0:
                    st.success(
                        f"**5. Resistenza Lunga & Recupero — Ottimo Motore Aerobico {d_info_cf}:** "
                        f"Nel test ripetuto (7:3) sostieni il **{ratio_cf:.1f}%** della tua forza massima ({val_cf:.1f} kg su {val_conc:.1f} kg). "
                        f"I tuoi avambracci recuperano molto bene mentre scali: un grande vantaggio sulle vie lunghe!"
                    )
                else:
                    st.info(
                        f"**5. Resistenza Lunga & Recupero — Margini di Miglioramento {d_info_cf}:** "
                        f"Nel test ripetuto (7:3) sostieni il **{ratio_cf:.1f}%** della tua forza massima ({val_cf:.1f} kg su {val_conc:.1f} kg; obiettivo > 45%). "
                        f"Gli avambracci tendono ad accumulare fatica ('ghisa'). Fai più arrampicata continua su gradi facili senza arrivare al cedimento per insegnare alle dita a recuperare in parete."
                    )
                st.info(
                    "💡 **Cosa significa questo dato?** L'Indice Aerobico confronta la tua Resistenza (test 7:3) con la tua Forza Pura (Forza Concentrica). "
                    "In pratica, ti dice quanta della tua forza massima riesci a usare a lungo in parete senza 'ghisarti'. "
                    "Più questa percentuale è alta, più il tuo motore aerobico è efficiente sulle vie lunghe!"
                )
            elif val_cf > 0 or val_conc > 0:
                if val_cf > 0 and asimmetria_cf > 15:
                    st.warning(
                        f"⚠️ **5. Resistenza Lunga & Recupero (test: {formatta_data_breve(data_cf)}):** Differenza importante tra i due lati "
                        f"({asimmetria_cf:.1f}% — DX: {cf_dx:.1f} kg | SX: {cf_sx:.1f} kg). Serve lavoro mirato sul lato più debole."
                    )
                else:
                    st.info("5. Resistenza Lunga & Recupero: Servono entrambi i test (Critical Force 7:3 e Dita Concentrica) per calcolare il livello di recupero.")
            else:
                st.caption("5. Resistenza Lunga & Recupero: Nessun test Critical Force 7:3 registrato finora.")

            # --- 6. ANALISI RFD (VALORE ASSOLUTO, /BW E /FMAX) ---
            cols_rfd = [c for c in df_atleta.columns if "rfd" in c.lower() and "dita" in c.lower()]
            if not cols_rfd:
                cols_rfd = [c for c in df_atleta.columns if "rfd" in c.lower() and not "pull" in c.lower()]
            rfd_picco, d_rfd = ottieni_ultimo_valore(df_atleta, cols_rfd)

            rfd_dx_val, rfd_sx_val = 0.0, 0.0
            if d_rfd:
                r_rfd = df_atleta[df_atleta['Data'].apply(formatta_data_breve) == str(formatta_data_breve(d_rfd))]
                if r_rfd.empty and 'DataStr' in df_atleta.columns:
                    r_rfd = df_atleta[df_atleta['DataStr'].apply(formatta_data_breve) == str(formatta_data_breve(d_rfd))]
                if not r_rfd.empty:
                    u_rfd = r_rfd.iloc[-1]
                    col_dx = next((c for c in cols_rfd if "dx" in c.lower()), None)
                    col_sx = next((c for c in cols_rfd if "sx" in c.lower()), None)
                    v_dx_r = pd.to_numeric(str(u_rfd.get(col_dx, 0)).replace(',', '.'), errors='coerce') if col_dx else 0.0
                    v_sx_r = pd.to_numeric(str(u_rfd.get(col_sx, 0)).replace(',', '.'), errors='coerce') if col_sx else 0.0
                    rfd_dx_val = float(v_dx_r) if pd.notna(v_dx_r) and v_dx_r > 0 else 0.0
                    rfd_sx_val = float(v_sx_r) if pd.notna(v_sx_r) and v_sx_r > 0 else 0.0

            rfd_picco = max(rfd_dx_val, rfd_sx_val, rfd_picco if rfd_picco else 0.0)
            if rfd_picco > 0:
                # Calcoli intuitivi su scala 0,1s e millisecondi
                forza_01s = rfd_picco / 10.0
                dx_01s = rfd_dx_val / 10.0
                sx_01s = rfd_sx_val / 10.0

                if peso_kpi and peso_kpi > 0:
                    perc_bw_01s = (forza_01s / peso_kpi) * 100
                    dx_bw_01s = (dx_01s / peso_kpi) * 100 if dx_01s > 0 else 0.0
                    sx_bw_01s = (sx_01s / peso_kpi) * 100 if sx_01s > 0 else 0.0
                else:
                    perc_bw_01s = None
                    dx_bw_01s = 0.0
                    sx_bw_01s = 0.0

                tempo_max_ms = (val_conc / rfd_picco) * 1000 if (val_conc and val_conc > 0) else None

                if rfd_picco >= 180:
                    badge_rfd = "Esplosività Top (Élite)"
                    diagnosi_rfd = "Attivi la forza delle dita in un istante: grandissima capacità di fermare prese dinamiche e lanci al volo."
                elif rfd_picco >= 120:
                    badge_rfd = "Buona Esplosività (Avanzato)"
                    diagnosi_rfd = "Buona velocità di attivazione: riesci a chiudere bene la presa sulla maggior parte dei movimenti dinamici."
                else:
                    badge_rfd = "Partenza Lenta (Motore Diesel)"
                    diagnosi_rfd = "Hai forza nelle dita, ma ci metti un po' troppo tempo a tirarla fuori al volo: inserisci lavori rapidi ed esplosivi al trave o al campus per diventare più veloce a prendere la presa."

                st.markdown("---")
                st.markdown("##### 6. Esplosività delle Dita (Velocità di Presa - RFD)")
                col_rfd1, col_rfd2, col_rfd3 = st.columns(3)
                with col_rfd1:
                    delta_lati = f"DX: {dx_01s:.1f} | SX: {sx_01s:.1f} kg" if (dx_01s > 0 and sx_01s > 0) else None
                    st.metric(
                        "⚡ Scatto Dita (in 0,1 s)",
                        f"{forza_01s:.1f} kg",
                        delta=delta_lati,
                        help="Quanti kg riesci a scaricare sulla presa nel primo decimo di secondo (un battito di ciglia)."
                    )
                with col_rfd2:
                    delta_bw = f"DX: {dx_bw_01s:.0f}% | SX: {sx_bw_01s:.0f}%" if (dx_bw_01s > 0 and sx_bw_01s > 0) else (f"Peso: {peso_kpi:.1f} kg" if (peso_kpi and peso_kpi > 0) else None)
                    st.metric(
                        "⚖️ Spinta sul tuo Peso (in 0,1 s)",
                        f"{perc_bw_01s:.0f}% BW" if perc_bw_01s is not None else "N/D",
                        delta=delta_bw,
                        help="Percentuale del tuo peso corporeo che riesci a generare con le dita in un solo decimo di secondo."
                    )
                with col_rfd3:
                    st.metric(
                        "⏱️ Tempo al tuo Massimo",
                        f"{tempo_max_ms:.0f} ms" if tempo_max_ms is not None else "N/D",
                        delta=f"su Max {val_conc:.1f} kg" if (val_conc and val_conc > 0) else None,
                        help="Quanti millisecondi ci metti teoricamente ad arrivare alla tua forza massima a questa velocità. Più il numero è basso, più sei esplosivo!"
                    )

                asim_rfd_txt = ""
                if rfd_dx_val > 0 and rfd_sx_val > 0:
                    gap_rfd = (abs(rfd_dx_val - rfd_sx_val) / rfd_picco) * 100
                    ld_rfd = "DX" if rfd_dx_val < rfd_sx_val else "SX"
                    if gap_rfd > 15.0:
                        asim_rfd_txt = f" <br>⚠️ <b>Differenza tra i due lati:</b> {gap_rfd:.1f}% (lato più lento: {ld_rfd}) — allena un po' di più la reattività sulla mano {ld_rfd}."

                txt_dettagli = f" — <b>{perc_bw_01s:.0f}% del tuo peso</b>" if perc_bw_01s is not None else ""
                if tempo_max_ms is not None:
                    txt_dettagli += f" — <b>{tempo_max_ms:.0f} ms per arrivare al massimo</b>"

                st.markdown(
                    f"<div style='background-color: #f8fafc; border-left: 4px solid #8b5cf6; padding: 12px 16px; border-radius: 6px; margin-top: 10px; font-size: 0.92em; color: #1e293b; line-height: 1.5;'>"
                    f"<b>Diagnosi Contact Strength [{formatta_data_breve(d_rfd)}]:</b> {badge_rfd}<br>"
                    f"Picco allo scatto: <b>{forza_01s:.1f} kg in 0,1 s</b>{txt_dettagli} <small style='color: #64748b;'>({rfd_picco:.1f} kg/s)</small>. {diagnosi_rfd}{asim_rfd_txt}"
                    f"</div>",
                    unsafe_allow_html=True
                )
                st.info(
                    "💡 **Cosa significano questi numeri?** Pensa a un'auto: la **Forza Massima** è la velocità massima che puoi raggiungere, "
                    "mentre l'**RFD** è lo **scatto da 0 a 100**. Quando fai un lancio in parete non hai tempo di stringere con calma: hai circa "
                    "**un decimo di secondo (0,1 s)** per aggrapparti prima di cadere. Più **kg** (e **% del tuo peso**) riesci a mettere sulla "
                    "presa in quel battito di ciglia — e meno **millisecondi (ms)** ci metti ad arrivare al tuo massimo — più riuscirai a tenere i lanci al volo!"
                )
            else:
                st.caption("6. Nessun test RFD (Forza Rapida Dita) disponibile nello storico dell'atleta.")

    st.markdown("---")
    
    st.markdown("### I Tuoi Record Personali (All-Time)")
    st.markdown("<div class='coach-tip'><b>L'Occhio del Coach:</b> I record più importanti sono quelli relativi al tuo peso corporeo (% BW). Nel Bouldering moderno, un target d'élite è superare l'<b>80% BW</b> di trazione a dito singolo (Concentrica) e il <b>50-60% BW</b> di zavorra nel Pull-up. Un divario troppo alto tra le due evidenzia una debolezza nella trasmissione della forza sulla parete.</div>", unsafe_allow_html=True)
    
    st.markdown("#### Specifici (Dita, Trazione, Isometria)")
    colonne_specifiche = [
        ('Pull-Up 1RM Calcolata', 'Trazione (1RM)'), ('Pull-Up 1RM Reale', 'Trazione (1RM Reale)'),
        ('Concentrica', 'Dita Concentrica'), ('Eccentrica', 'Dita Eccentrica'), ('Stese', 'Dita Stese'),
        ('Vertical Pull 120°', 'Isometria Trazione 120°'), ('RFD Dita', 'Forza Esplosiva (RFD)'), ('Critical Force 7:3', 'Critical Force')
    ]
    fmax_conc_rec = calcola_record_assoluto('Concentrica')["valore"]
    cards_html_spec = []
    for col_db, label in colonne_specifiche:
        info = calcola_record_assoluto(col_db)
        if info["valore"] > 0:
            unita = "kg/s" if "RFD" in col_db else "kg"
            fmax_pass = fmax_conc_rec if "RFD" in col_db else None
            card = render_card(label, info, unit=unita, fmax=fmax_pass)
            if card: cards_html_spec.append(card)
            
    if cards_html_spec: st.markdown(f'<div class="card-container">{"".join(cards_html_spec)}</div>', unsafe_allow_html=True)
    else: st.info("Nessun record specifico registrato.")
    
    st.markdown("---")
    with st.expander("Mostra Misurazioni Manuali e Test Generali (Panca, Squat, Corpo Libero)", expanded=False):
        colonne_generali = ['Panca', 'Squat', 'Deadlift', 'Push-up MAX rep', 'N° Trazioni', "Sit-up in 30''", 'Planck palla medica sec.', 'Box Jump', 'Squat contro parete']
        cards_html_gen = []
        for col in colonne_generali:
            try:
                info = calcola_record_assoluto(col)
                if info["valore"] > 0:
                    if "rep" in col.lower() or "up" in col.lower() or "trazioni" in col.lower(): unita = "rep"
                    elif "sec" in col.lower() or "parete" in col.lower(): unita = "sec"
                    else: unita = "kg"
                    
                    card = render_card(col, info, unit=unita)
                    if card: cards_html_gen.append(card)
            except Exception:
                pass
                
        if cards_html_gen: st.markdown(f'<div class="card-container">{"".join(cards_html_gen)}</div>', unsafe_allow_html=True)
        else: st.info("Nessun record generale registrato (N/D).")

# --- LETTURA E CATEGORIZZAZIONE CHIRURGICA ---
cartella = os.path.join(CARTELLA_ARCHIVIO, f"{atleta_selezionato} ASSES")
file_forza = {}
file_endurance = {}

if os.path.exists(cartella):
    for root, dirs, files in os.walk(cartella):
        for file in files:
            if 'info.csv' in file.lower() or 'data_set_1' in file.lower(): continue
            if file.lower().endswith(".csv"):
                percorso_completo = os.path.join(root, file)
                col_base = individua_colonna_db(percorso_completo)
                
                data_t = "??/??/??"
                match1 = re.search(r'(\d{2})_(\d{2})_(\d{4})', file)
                if match1:
                    data_t = f"{match1.group(1)}/{match1.group(2)}/{match1.group(3)}"
                else:
                    match2 = re.search(r'(20\d{2})(\d{2})(\d{2})', file)
                    if match2:
                        data_t = f"{match2.group(3)}/{match2.group(2)}/{match2.group(1)}"
                    else:
                        try:
                            with open(percorso_completo, 'r', encoding='utf-8', errors='ignore') as f:
                                l1 = f.readline().strip()
                                l2 = f.readline().strip()
                                if l1.lower().startswith('date,') and ',' in l2:
                                    raw_d = l2.split(',')[0].strip()
                                    if ' ' in raw_d: raw_d = raw_d.split(' ')[0]
                                    dt_p = pd.to_datetime(raw_d, errors='coerce')
                                    if pd.notna(dt_p):
                                        data_t = dt_p.strftime('%d/%m/%Y')
                        except:
                            pass
                
                if data_t == "??/??/??":
                    try:
                        mtime = os.path.getmtime(percorso_completo)
                        data_t = datetime.fromtimestamp(mtime).strftime("%d/%m/%Y")
                    except:
                        pass
                
                alias_pulito = file if col_base == "Test Sconosciuto" else col_base.replace(" - Picco Max", "")
                for k in ["Concentrica", "Eccentrica", "Stese", "Critical Force"]:
                    if k.lower() in alias_pulito.lower() and not alias_pulito.lower().startswith("dita"):
                        alias_pulito = f"Dita - {alias_pulito}"
                chiave_tendina = f"[{data_t}] {alias_pulito}"
                
                col_basso = col_base.lower()
                is_endurance = "endurance" in col_basso or "critical force" in col_basso or "30''" in col_basso
                
                if is_endurance:
                    file_endurance[chiave_tendina] = percorso_completo
                elif col_base != "Test Sconosciuto":
                    file_forza[chiave_tendina] = percorso_completo
                else:
                    if '30s' in file.lower() or '7-3' in file.lower() or 'cf' in file.lower(): file_endurance[chiave_tendina] = percorso_completo
                    else: file_forza[chiave_tendina] = percorso_completo

if False:
    st.markdown("### Laboratorio Forza (Curve Isometria & RFD)")
    st.markdown("<div class='coach-tip'><b>Pillola Biomeccanica:</b> Una linea che sale molto ripida nei primissimi decimi di secondo indica un eccellente <i>Tasso di Sviluppo della Forza (RFD)</i>. Questa è la famosa 'forza di contatto' che ti permette di tenere le prese in modo dinamico. Una curva tremolante in cima, invece, evidenzia una scarsa stiffness (rigidità) tendinea.</div>", unsafe_allow_html=True)
    
    if file_forza:
        # FIX ORDINAMENTO: Uso la funzione che estrae la data reale
        chiavi_ordinate = sorted(file_forza.keys(), key=estrai_data_per_ordinamento, reverse=True)
        alias_sel = st.selectbox("Seleziona una Curva di Forza (in ordine cronologico):", chiavi_ordinate)
        confronto_bilaterale = st.toggle("Sovrapponi Lato Opposto (Confronto DX/SX)", key="toggle_bilaterale_forza")
        if alias_sel:
            file_sel = file_forza[alias_sel]
            df_curva, col_peso, err_msg = leggi_curva_csv(file_sel)
            if df_curva is not None and col_peso in df_curva.columns:
                try:
                    picco_max = df_curva[col_peso].max()
                    val_picco = f"{picco_max:.1f} kg" if pd.notna(picco_max) else "N/D"
                    st.success(f"**Picco Rilevato:** {val_picco}")
                    
                    fig, ax = plt.subplots(figsize=fig_size)
                    if confronto_bilaterale:
                        alias_opp = None
                        if " DX" in alias_sel:
                            alias_opp = alias_sel.replace(" DX", " SX")
                        elif " SX" in alias_sel:
                            alias_opp = alias_sel.replace(" SX", " DX")
                            
                        if alias_opp and alias_opp in file_forza:
                            df_opp, col_peso_opp, _ = leggi_curva_csv(file_forza[alias_opp])
                            if df_opp is not None and col_peso_opp in df_opp.columns:
                                if " DX" in alias_sel:
                                    ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#3b82f6', linewidth=2, label='Lato Destro (DX)')
                                    ax.plot(df_opp['time_sec'], df_opp[col_peso_opp], color='#10b981', linewidth=2, label='Lato Sinistro (SX)')
                                else:
                                    ax.plot(df_opp['time_sec'], df_opp[col_peso_opp], color='#3b82f6', linewidth=2, label='Lato Destro (DX)')
                                    ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#10b981', linewidth=2, label='Lato Sinistro (SX)')
                                ax.legend()
                            else:
                                st.info("Test del lato opposto non trovato per questa specifica data.")
                                ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#8b5cf6', linewidth=2)
                        else:
                            st.info("Test del lato opposto non trovato per questa specifica data.")
                            ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#8b5cf6', linewidth=2)
                    else:
                        ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#8b5cf6', linewidth=2)
                    ax.set_ylabel("Forza (kg)"); ax.set_xlabel("Tempo (s)"); ax.grid(True, alpha=0.3)
                    st.pyplot(fig, use_container_width=True)
                except Exception:
                    st.info("Curva non disponibile per questo test (N/D).")
            else:
                st.info("Dati curva non disponibili (N/D).")
    else: st.warning("Nessun test di Forza Specifica trovato nel tuo archivio.")

if False:
    st.markdown("### Laboratorio Endurance (Sistemi Energetici)")
    st.markdown("<div class='coach-tip'><b>Fisiologia dell'Arrampicata:</b> Nel test <b>7:3 (Critical Force)</b> cerchiamo il <i>plateau metabolico</i>: la forza media che riesci a mantenere nell'ultimo blocco di ripetizioni. Nel test <b>30s</b>, un crollo repentino della forza (box rossi) indica una scarsa capillarizzazione: il muscolo si acidifica velocemente e le cellule non riescono a smaltire le scorie.</div>", unsafe_allow_html=True)
    
    def colore_percentuale(val):
        if pd.isna(val) or val == "": return ''
        try: 
            v = float(val)
            if v >= 90: return 'background-color: #dcfce7; color: #166534; font-weight: bold;' 
            elif v >= 80: return 'background-color: #fef08a; color: #854d0e; font-weight: bold;'
            elif v >= 70: return 'background-color: #fed7aa; color: #9a3412; font-weight: bold;'
            else: return 'background-color: #fee2e2; color: #991b1b; font-weight: bold;'
        except: return ''
        
    def formatta_numero(val): return f"{val:.1f}" if isinstance(val, (int, float)) else val

    if file_endurance:
        # FIX ORDINAMENTO: Uso la funzione che estrae la data reale
        chiavi_ordinate = sorted(file_endurance.keys(), key=estrai_data_per_ordinamento, reverse=True)
        alias_sel = st.selectbox("Seleziona una Curva Metabolica (in ordine cronologico):", chiavi_ordinate)
        confronto_bilaterale = st.toggle("Sovrapponi Lato Opposto (Confronto DX/SX)", key="toggle_bilaterale_endurance")
        if alias_sel:
            file_sel = file_endurance[alias_sel]
            try:
                with open(file_sel, 'r', encoding='utf-8', errors='ignore') as f: lines = f.readlines()
                start_idx = next((i for i, l in enumerate(lines) if l.lower().startswith('time,weight') or l.lower().startswith('time,force')), -1)
                
                if start_idx != -1:
                    df_curva = pd.read_csv(io.StringIO("".join(lines[start_idx:])))
                    col_peso = 'weight' if 'weight' in df_curva.columns else df_curva.columns[1]
                    df_curva['time_sec'] = pd.to_numeric(df_curva['time'], errors='coerce')
                    if df_curva['time_sec'].max() > 100000: df_curva['time_sec'] = (df_curva['time_sec'] - df_curva['time_sec'].iloc[0]) / 1_000_000
                    else: df_curva['time_sec'] = df_curva['time_sec'] - df_curva['time_sec'].iloc[0]
                    
                    fig, ax = plt.subplots(figsize=fig_size)
                    if confronto_bilaterale:
                        alias_opp = None
                        if " DX" in alias_sel:
                            alias_opp = alias_sel.replace(" DX", " SX")
                        elif " SX" in alias_sel:
                            alias_opp = alias_sel.replace(" SX", " DX")
                            
                        if alias_opp and alias_opp in file_endurance:
                            df_opp, col_peso_opp, _ = leggi_curva_csv(file_endurance[alias_opp])
                            if df_opp is not None and col_peso_opp in df_opp.columns:
                                if " DX" in alias_sel:
                                    ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#3b82f6', linewidth=1.5, label='Lato Destro (DX)')
                                    ax.plot(df_opp['time_sec'], df_opp[col_peso_opp], color='#10b981', linewidth=1.5, label='Lato Sinistro (SX)')
                                else:
                                    ax.plot(df_opp['time_sec'], df_opp[col_peso_opp], color='#3b82f6', linewidth=1.5, label='Lato Destro (DX)')
                                    ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#10b981', linewidth=1.5, label='Lato Sinistro (SX)')
                                ax.legend()
                            else:
                                st.info("Test del lato opposto non trovato per questa specifica data.")
                                ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#0ea5e9', linewidth=1.5)
                        else:
                            st.info("Test del lato opposto non trovato per questa specifica data.")
                            ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#0ea5e9', linewidth=1.5)
                    else:
                        ax.plot(df_curva['time_sec'], df_curva[col_peso], color='#0ea5e9', linewidth=1.5)
                    ax.set_ylabel("Forza (kg)"); ax.set_xlabel("Tempo (s)"); ax.grid(True, alpha=0.3)
                    st.pyplot(fig, use_container_width=True)
                    
                    nome = os.path.basename(file_sel).lower()
                    if "30" in nome or "endurance" in nome:
                        df_curva['Sec'] = np.floor(df_curva['time_sec']).astype(int)
                        df_30 = df_curva[(df_curva['Sec'] >= 0) & (df_curva['Sec'] < 30)].groupby('Sec')[col_peso].mean().reset_index()
                        df_30.columns = ['Intervallo (s)', 'Forza Media (kg)']
                        df_30['Intervallo (s)'] = df_30['Intervallo (s)'].apply(lambda x: f"{x}-{x+1}s")
                        picco_ass = df_30['Forza Media (kg)'].max()
                        df_30['% Max'] = round((df_30['Forza Media (kg)'] / picco_ass) * 100, 1)
                        for col in ['Forza Media (kg)', '% Max']: df_30[col] = df_30[col].apply(formatta_numero)
                        
                        try: styled_df = df_30.style.map(colore_percentuale, subset=['% Max'])
                        except AttributeError: styled_df = df_30.style.applymap(colore_percentuale, subset=['% Max'])
                        st.markdown(styled_df.to_html(index=False), unsafe_allow_html=True)
                        
                    elif "73" in nome or "7-3" in nome or "cf" in nome:
                        df_curva['Set'] = np.floor(df_curva['time_sec'] / 10).astype(int) + 1
                        df_73 = df_curva[df_curva['Set'] <= 25].groupby('Set')[col_peso].max().reset_index()
                        df_73.columns = ['Set', 'Picco (kg)']
                        picco_ass = df_73['Picco (kg)'].max()
                        df_73['% del Max'] = round((df_73['Picco (kg)'] / picco_ass) * 100, 1)
                        for col in ['Picco (kg)', '% del Max']: df_73[col] = df_73[col].apply(formatta_numero)
                        
                        try: styled_df = df_73.style.map(colore_percentuale, subset=['% del Max'])
                        except AttributeError: styled_df = df_73.style.applymap(colore_percentuale, subset=['% del Max'])
                        st.markdown(styled_df.to_html(index=False), unsafe_allow_html=True)
                else: st.error("Formato CSV non valido.")
            except Exception as e: st.error(f"Errore lettura curva: {e}")
    else: st.warning("Nessun test Endurance trovato nel tuo archivio.")

with tab4:
    st.markdown("### Storico Analitico (Progressioni)")
    st.markdown("<div class='coach-tip'><b>Come Leggere i Grafici:</b> La progressione in <i>Carico Assoluto (kg)</i> mostra la tua forza pura. Seleziona <i>Forza Relativa (% BW)</i> per capire se sei realmente più forte sulla parete, o se l'aumento dei carichi è solo una compensazione di un eventuale aumento di peso corporeo.</div>", unsafe_allow_html=True)
    
    # --- GRIGLIA MACRO-METRICHE STORICHE (MOBILE-FIRST) ---
    kpis = calcola_macro_kpi_storici(df_atleta)
    ultima_riga = df_atleta.iloc[-1] if not df_atleta.empty else pd.Series(dtype='object')
    ultime_trazioni = ultima_riga['N° Trazioni'] if 'N° Trazioni' in ultima_riga and not pd.isna(ultima_riga['N° Trazioni']) else "N/D"
    if ultime_trazioni == "N/D" and 'N° Trazioni' in df_atleta.columns:
        serie_traz = pd.to_numeric(df_atleta['N° Trazioni'].astype(str).str.replace(',', '.'), errors='coerce').dropna()
        if not serie_traz.empty:
            ultime_trazioni = int(serie_traz.iloc[-1])
    elif ultime_trazioni != "N/D":
        try:
            ultime_trazioni = int(float(str(ultime_trazioni).replace(',', '.')))
        except (ValueError, TypeError):
            pass

    col_m1, col_m2, col_m3, col_m4, col_m5 = st.columns(5)
    with col_m1:
        v1, d1, dt1 = kpis["1rm"]
        st.metric(
            "Trazione 1RM",
            f"{v1:.1f} kg" if v1 is not None else "N/D",
            delta=f"{d1:+.1f} kg" if d1 is not None else None,
            help="Carico massimale teorico calcolato di trazione (ultimo test vs penultimo)."
        )
    with col_m2:
        vc, dc, lc, dtc = kpis["conc"]
        d_lbl_c = f"{dc:+.1f} kg ({lc})" if dc is not None else (f"Lato: {lc}" if lc else None)
        st.metric(
            "Dita Concentrica",
            f"{vc:.1f} kg" if vc is not None else "N/D",
            delta=d_lbl_c,
            help="Picco di forza concentrica massima dita su tacca (DX/SX vs penultimo test)."
        )
    with col_m3:
        ve, de, le, dte = kpis["ecc"]
        d_lbl_e = f"{de:+.1f} kg ({le})" if de is not None else (f"Lato: {le}" if le else None)
        st.metric(
            "Dita Eccentrica",
            f"{ve:.1f} kg" if ve is not None else "N/D",
            delta=d_lbl_e,
            help="Forza eccentrica dita/freno tendineo (DX/SX vs penultimo test)."
        )
    with col_m4:
        vnd, dnd, lnd, dtnd = kpis["end"]
        d_lbl_nd = f"{dnd:+.1f} kg ({lnd})" if dnd is not None else (f"Lato: {lnd}" if lnd else None)
        st.metric(
            "Endurance 30s",
            f"{vnd:.1f} kg" if vnd is not None else "N/D",
            delta=d_lbl_nd,
            help="Test di resistenza continua 30 secondi (ultimo test vs penultimo)."
        )
    with col_m5:
        st.metric(
            "Pull-up Max (Corpo libero)",
            ultime_trazioni,
            help="Numero massimo di trazioni a corpo libero registrate."
        )
    st.markdown("---")
    
    # --- FUNZIONI DI FORMATTAZIONE ED ORDINAMENTO KINESIOLOGICO METRICHE ---
    def formatta_etichetta_metrica(raw):
        keywords = ["concentrica", "eccentrica", "stese", "critical force", "endurance"]
        raw_clean = raw.strip()
        if any(k in raw_clean.lower() for k in keywords):
            if not raw_clean.lower().startswith("dita"):
                return f"Dita - {raw_clean}"
        return raw_clean

    def priorita_metrica(label):
        l = label.lower()
        # 1°: Test Dita (voci che iniziano con "Dita - " o contengono "RFD Dita")
        if l.startswith("dita - ") or "rfd dita" in l or "dita" in l or "tacca" in l:
            return 1
        # 2°: Trazione (Vertical Pull, Pull-Up, Isometria)
        if "vertical pull" in l or "pull-up" in l or "pull up" in l or "trazion" in l or "isometria" in l:
            return 2
        # 4°: Test Secondari (Push-up, Sit-up, Salti, Campus, Squat parete) - valutato prima di Big Lifts per via di squat parete
        if "squat contro parete" in l or "squat parete" in l or "push-up" in l or "push up" in l or "sit-up" in l or "sit up" in l or "jump" in l or "salto" in l or "salti" in l or "campus" in l or "planck" in l or "plank" in l or "h.j." in l or "l.j." in l:
            return 4
        # 3°: Big Lifts (Panca, Squat, Deadlift)
        if "panca" in l or "squat" in l or "deadlift" in l or "stacco" in l:
            return 3
        # 5°: Antropometria (Peso, Addome, Braccio, Petto, Bacino, Coscia)
        if any(k in l for k in ["peso", "addome", "braccio", "petto", "bacino", "coscia", "circonferenza", "pliche"]):
            return 5
        return 6

    test_eseguiti = set()
    for col in df_atleta.columns:
        if col in ['Data', 'DataStr', 'Data_dt', 'Atleta', 'Gruppo']: continue
        if not df_atleta[col].dropna().empty: test_eseguiti.add(col.replace(' DX', '').replace(' SX', ''))
        
    if test_eseguiti:
        col_s1, col_s2 = st.columns([1, 1])
        
        # Mappatura UI -> Colonna originale grezza
        mappa_ui_to_raw = {}
        for raw in test_eseguiti:
            label_ui = formatta_etichetta_metrica(raw)
            if label_ui in mappa_ui_to_raw and mappa_ui_to_raw[label_ui] != raw:
                label_ui = f"{label_ui} ({raw})"
            mappa_ui_to_raw[label_ui] = raw
            
        # Ordinamento logico secondo i gruppi di priorità kinesiologici e alfabetico interno
        opzioni_ordinate = sorted(list(mappa_ui_to_raw.keys()), key=lambda x: (priorita_metrica(x), x))
        
        test_sel_ui = col_s1.selectbox("Seleziona Metrica da analizzare:", opzioni_ordinate)
        test_sel = mappa_ui_to_raw[test_sel_ui]
        metrica_selezionata = test_sel
        is_rfd_sel = "rfd" in metrica_selezionata.lower()
        if metrica_selezionata == "N° Trazioni":
            unita = ""        # Nessuna unità di misura (è solo un numero)
            formato = ".0f"   # Nessun decimale (es. 7 anziché 7.0)
        elif metrica_selezionata == "Trazione Isometria 90°":
            unita = " sec"
            formato = ".1f"
        elif "(cm)" in metrica_selezionata:
            unita = " cm"
            formato = ".1f"
        elif "Sec" in metrica_selezionata or "sec" in metrica_selezionata or "30''" in metrica_selezionata:
            unita = ""
            formato = ".1f"
        elif is_rfd_sel:
            unita = " kg/s"
            formato = ".1f"
        else:
            unita = " kg"
            formato = ".1f"   # Mantiene i decimali per i pesi (es. 27.5 kg)

        if is_rfd_sel:
            modalita = col_s2.radio("Modalità di Visualizzazione:", ["Assoluto (kg/s)", "Relativo al Peso (BW/s)", "Relativo a Fmax (% Fmax/s)"], horizontal=True)
        else:
            modalita = col_s2.radio("Modalità di Visualizzazione:", ["Carico Assoluto (kg)", "Forza Relativa (% BW)"], horizontal=True)
        
        chiave_testo = next((k for k in TESTI_FISIOLOGIA.keys() if k.lower() in test_sel.lower()), None)
        if chiave_testo: st.markdown(f"<div class='bio-info-box'><b>Anatomia e Funzione:</b><br>{TESTI_FISIOLOGIA[chiave_testo].replace(chr(10), '<br>')}</div>", unsafe_allow_html=True)
            
        fig = go.Figure()
        match_dx = [c for c in df_atleta.columns if c.replace(' DX', '') == test_sel and ' DX' in c]
        match_sx = [c for c in df_atleta.columns if c.replace(' SX', '') == test_sel and ' SX' in c]
        
        if metrica_selezionata == "N° Trazioni":
            unita_plot = unita
            formato_plot = formato
            unita_misura = "N° Trazioni"
        elif metrica_selezionata == "Trazione Isometria 90°":
            unita_plot = unita
            formato_plot = formato
            unita_misura = "Tempo (sec)"
        elif modalita == "Forza Relativa (% BW)":
            unita_plot = " %"
            formato_plot = ".1f"
            unita_misura = "% BW"
        elif modalita == "Relativo al Peso (BW/s)":
            unita_plot = " BW/s"
            formato_plot = ".2f"
            unita_misura = "BW/s"
        elif modalita == "Relativo a Fmax (% Fmax/s)":
            unita_plot = "% Fmax/s"
            formato_plot = ".0f"
            unita_misura = "% Fmax/s"
        elif is_rfd_sel:
            unita_plot = unita
            formato_plot = formato
            unita_misura = "kg/s"
        else:
            unita_plot = unita
            formato_plot = formato
            unita_misura = f"Forza ({unita.strip()})" if unita.strip() else metrica_selezionata

        def trova_serie_fmax_plot(col_target, df_src):
            col_l = col_target.lower()
            lato = "dx" if "dx" in col_l else ("sx" if "sx" in col_l else None)
            if "pull" in col_l:
                cands = [c for c in df_src.columns if "vertical pull 120" in c.lower()]
            else:
                cands = [c for c in df_src.columns if "concentrica" in c.lower()]
            if lato:
                cands_lato = [c for c in cands if lato in c.lower()]
                if cands_lato:
                    cands = cands_lato
            if not cands:
                return None
            df_f = df_src[cands].apply(lambda s: pd.to_numeric(s.astype(str).str.replace(',', '.'), errors='coerce'))
            serie = df_f.max(axis=1)
            return serie.where(serie > 0).ffill().bfill()

        def plot_linea_plotly(col_nome, colore, label):
            df_plot = df_atleta.dropna(subset=['Data']).copy()
            if col_nome not in df_plot.columns or df_plot.empty:
                return False
            y_vals = pd.to_numeric(df_plot[col_nome].astype(str).str.replace(',', '.'), errors='coerce')
            if modalita == "Forza Relativa (% BW)" and metrica_selezionata not in ["N° Trazioni", "Trazione Isometria 90°"] and 'Peso Corporeo' in df_plot.columns:
                pesi = pd.to_numeric(df_plot['Peso Corporeo'].astype(str).str.replace(',', '.'), errors='coerce')
                pesi = pesi.where(pesi > 0)
                y_vals = (y_vals / pesi) * 100
            elif modalita == "Relativo al Peso (BW/s)" and 'Peso Corporeo' in df_atleta.columns:
                pesi_full = pd.to_numeric(df_atleta['Peso Corporeo'].astype(str).str.replace(',', '.'), errors='coerce')
                pesi_full = pesi_full.where(pesi_full > 0).ffill().bfill()
                pesi = pesi_full.loc[df_plot.index]
                y_vals = y_vals / pesi
            elif modalita == "Relativo a Fmax (% Fmax/s)":
                fmax_full = trova_serie_fmax_plot(col_nome, df_atleta)
                if fmax_full is not None:
                    fmax_plot = fmax_full.loc[df_plot.index]
                    y_vals = (y_vals / fmax_plot) * 100
                else:
                    y_vals = pd.Series(np.nan, index=df_plot.index)

            df_plot['_y_val'] = y_vals.replace([np.inf, -np.inf], np.nan)
            df_plot = df_plot.dropna(subset=['Data', '_y_val']).sort_values(by='Data')
            if df_plot.empty:
                return False
            y_vals = df_plot['_y_val']

            if metrica_selezionata == "N° Trazioni":
                # Forza il formato a zero decimali senza scritte aggiuntive
                etichette_grafico = [f"{v:.0f}" if pd.notna(v) else "" for v in y_vals]
            elif modalita == "Forza Relativa (% BW)":
                etichette_grafico = [f"{v:.1f} %" if pd.notna(v) else "" for v in y_vals]
            elif modalita == "Relativo al Peso (BW/s)":
                etichette_grafico = [f"{v:.2f} BW/s" if pd.notna(v) else "" for v in y_vals]
            elif modalita == "Relativo a Fmax (% Fmax/s)":
                etichette_grafico = [f"{v:.0f}% Fmax/s" if pd.notna(v) else "" for v in y_vals]
            else:
                # Forza il formato a 1 decimale con i kg (o unità corrente)
                etichette_grafico = [f"{v:.1f}{unita}" if pd.notna(v) else "" for v in y_vals]
            fig.add_trace(go.Scatter(
                x=df_plot['Data'],
                y=y_vals,
                mode='lines+markers+text',
                name=label,
                text=etichette_grafico,
                textposition='top center',
                line=dict(color=colore, width=2.5),
                marker=dict(size=8, color=colore),
                connectgaps=True,
                hovertemplate=f"<b>%{{x|%d/%m/%Y}}</b><br>{label}: %{{text}}<extra></extra>"
            ))
            return True
            
        if match_dx and match_sx:
            plot_linea_plotly(match_dx[0], '#3b82f6', 'Lato Destro (DX)')
            plot_linea_plotly(match_sx[0], '#10b981', 'Lato Sinistro (SX)')
        else:
            plot_linea_plotly(test_sel, '#3b82f6', test_sel_ui)

        if not (match_dx and match_sx) and metrica_selezionata in df_atleta.columns:
            s_stat = pd.to_numeric(df_atleta[metrica_selezionata].astype(str).str.replace(',', '.'), errors='coerce').dropna()
            if not s_stat.empty:
                ultimo_valore = float(s_stat.iloc[-1])
                best_val_stat = float(s_stat.max())
                col_u_at, col_b_at = st.columns(2)
                col_u_at.metric("Ultimo Valore", value=f"{ultimo_valore:{formato}}{unita}")
                col_b_at.metric("Massimale Storico", value=f"{best_val_stat:{formato}}{unita}")

        fig.update_layout(
            title=dict(
                text=f"📈 Andamento Storico — {test_sel_ui} ({unita_misura})",
                font=dict(size=16)
            ),
            xaxis_title="Data Test",
            yaxis_title=unita_misura,
            hovermode='x unified',
            template='plotly_white',
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=40, t=60, b=40),
            height=420 if dim_grafico == "Standard (Grande)" else 300,
            dragmode=False
        )
        fig.update_xaxes(
            type='date',
            tickformat='%d/%m/%Y',
            hoverformat='%d/%m/%Y',
            fixedrange=True,
            gridcolor='rgba(0,0,0,0.08)'
        )
        fig.update_yaxes(
            fixedrange=True,
            gridcolor='rgba(0,0,0,0.08)',
            dtick=1 if metrica_selezionata == "N° Trazioni" else None,
            tickformat=".0f" if metrica_selezionata == "N° Trazioni" else None
        )
        st.plotly_chart(fig, use_container_width=True, config={'displayModeBar': False})
            
        with st.expander("Tabella Dati Completa (Record evidenziati in DarkGoldenRod)", expanded=False):
            df_tab4 = df_atleta.drop(columns=['Data_dt', '_Data_Sort'], errors='ignore').dropna(axis=1, how='all').copy()
            if 'Data' in df_tab4.columns and pd.api.types.is_datetime64_any_dtype(df_tab4['Data']):
                df_tab4['Data'] = df_tab4['Data'].dt.strftime('%d/%m/%Y')
            colonne_numeriche = []
            for c in df_tab4.columns:
                if c in ['Data', 'DataStr', 'Atleta', 'Gruppo']:
                    continue
                s_num = pd.to_numeric(df_tab4[c].astype(str).str.replace(',', '.'), errors='coerce')
                if not s_num.dropna().empty:
                    df_tab4[c] = s_num
                    colonne_numeriche.append(c)
                    
            if colonne_numeriche:
                try:
                    fmt_dict = {c: ("{:.0f}" if c == "N° Trazioni" else "{:.1f}") for c in colonne_numeriche}
                    styled_df_tab4 = df_tab4.style.highlight_max(subset=colonne_numeriche, color='#b8860b', axis=0).format(fmt_dict, na_rep="-")
                    st.dataframe(styled_df_tab4, width='stretch', hide_index=True)
                except Exception:
                    st.dataframe(prepara_df_visualizzazione(df_tab4), width='stretch', hide_index=True)
            else:
                st.dataframe(prepara_df_visualizzazione(df_tab4), width='stretch', hide_index=True)
    else: st.info("Nessun dato storico.")

with tab5:
    st.markdown("### Analisi Avanzata & Confronti Biomeccanici")
    df_bio = df_atleta.dropna(subset=['Peso Corporeo'])
    
    if not df_bio.empty:
        st.markdown("#### 1. Trazione (Motore) vs Dita (Trasmissione)")
        st.markdown("<div class='coach-tip'><b>Ottimizzazione:</b> Se il Motore (trazione) è molto forte ma la Trasmissione (dita) è bassa, la forza propulsiva viene persa appena la presa si riduce. Cerca di mantenere le due linee in proporzione equilibrata. (Valori in % BW)</div>", unsafe_allow_html=True)
        has_pull = 'Pull-Up 1RM Calcolata' in df_bio.columns or 'Pull-Up 1RM Reale' in df_bio.columns
        if has_pull and 'Concentrica DX' in df_bio.columns:
            df_mvst = df_bio.dropna(subset=['Data']).copy().sort_values(by='Data')
            if not df_mvst.empty:
                # --- FIX: Sostituzione virgola con punto prima della conversione float ---
                s_conc_dx = pd.to_numeric(df_mvst['Concentrica DX'].astype(str).str.replace(',', '.'), errors='coerce') if 'Concentrica DX' in df_mvst.columns else pd.Series(np.nan, index=df_mvst.index)
                s_conc_sx = pd.to_numeric(df_mvst['Concentrica SX'].astype(str).str.replace(',', '.'), errors='coerce') if 'Concentrica SX' in df_mvst.columns else pd.Series(np.nan, index=df_mvst.index)
                
                s_traz = pd.Series(np.nan, index=df_mvst.index)
                if 'Pull-Up 1RM Calcolata' in df_mvst.columns:
                    s_calc = pd.to_numeric(df_mvst['Pull-Up 1RM Calcolata'].astype(str).str.replace(',', '.'), errors='coerce')
                    if s_calc.dropna().gt(0).any():
                        s_traz = s_calc
                if s_traz.isna().all() and 'Pull-Up 1RM Reale' in df_mvst.columns:
                    s_traz = pd.to_numeric(df_mvst['Pull-Up 1RM Reale'].astype(str).str.replace(',', '.'), errors='coerce')
                
                s_peso = pd.to_numeric(df_mvst['Peso Corporeo'].astype(str).str.replace(',', '.'), errors='coerce')
                s_peso = s_peso.where(s_peso > 0)
                
                # Calcolo Percentuali
                df_mvst['Trasmissione %'] = ((pd.concat([s_conc_dx, s_conc_sx], axis=1).max(axis=1) / s_peso) * 100).replace([np.inf, -np.inf], np.nan)
                df_mvst['Motore %'] = ((s_traz / s_peso) * 100).replace([np.inf, -np.inf], np.nan)
                
                # Per l'integrata (Isometria Vertical Pull)
                s_iso_dx = pd.Series(np.nan, index=df_mvst.index)
                s_iso_sx = pd.Series(np.nan, index=df_mvst.index)
                if 'Vertical Pull 120° DX' in df_mvst.columns:
                    s_iso_dx = pd.to_numeric(df_mvst['Vertical Pull 120° DX'].astype(str).str.replace(',', '.'), errors='coerce')
                if 'Vertical Pull 120° SX' in df_mvst.columns:
                    s_iso_sx = pd.to_numeric(df_mvst['Vertical Pull 120° SX'].astype(str).str.replace(',', '.'), errors='coerce')
                
                df_mvst['Integrata %'] = ((pd.concat([s_iso_dx, s_iso_sx], axis=1).max(axis=1) / s_peso) * 100).replace([np.inf, -np.inf], np.nan)

                df_mot = df_mvst.dropna(subset=['Data', 'Motore %']).sort_values(by='Data')
                df_trasm = df_mvst.dropna(subset=['Data', 'Trasmissione %']).sort_values(by='Data')

                if not df_mot.empty or not df_trasm.empty:
                    fig_mvst = go.Figure()
                    if not df_mot.empty:
                        fig_mvst.add_trace(go.Scatter(
                            x=df_mot['Data'],
                            y=df_mot['Motore %'],
                            mode='lines+markers',
                            name='Motore (Trazione Pull-Up)',
                            line=dict(color='#3b82f6', width=2.5),
                            marker=dict(size=7),
                            connectgaps=True,
                            hovertemplate="<b>%{x|%d/%m/%Y}</b><br>Motore: %{y:.1f}% BW<extra></extra>"
                        ))
                    if not df_trasm.empty:
                        fig_mvst.add_trace(go.Scatter(
                            x=df_trasm['Data'],
                            y=df_trasm['Trasmissione %'],
                            mode='lines+markers',
                            name='Trasmissione (Concentrica Max Dita)',
                            line=dict(color='#8b5cf6', width=2.5),
                            marker=dict(size=7),
                            connectgaps=True,
                            hovertemplate="<b>%{x|%d/%m/%Y}</b><br>Trasmissione: %{y:.1f}% BW<extra></extra>"
                        ))
                    fig_mvst.update_layout(
                        title="Trazione (Motore) vs Dita (Trasmissione)",
                        xaxis_title="Data",
                        yaxis_title="% Bodyweight",
                        hovermode='x unified',
                        template='plotly_white',
                        height=400 if dim_grafico == "Standard (Grande)" else 300,
                        margin=dict(l=40, r=40, t=50, b=40),
                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                        dragmode=False
                    )
                    fig_mvst.update_xaxes(type='date', tickformat='%d/%m/%Y', hoverformat='%d/%m/%Y', fixedrange=True, gridcolor='rgba(0,0,0,0.08)')
                    fig_mvst.update_yaxes(fixedrange=True, gridcolor='rgba(0,0,0,0.08)')
                    st.plotly_chart(fig_mvst, use_container_width=True, config={'displayModeBar': False})
        
        st.markdown("#### 2. Sicurezza Strutturale (Dita & Pulegge)")
        st.markdown("<div class='coach-tip'><b>Come leggere questo dato:</b> La forza <b>Eccentrica</b> (tenuta passiva) è il limite di sicurezza dei tuoi tendini e pulegge. Se la forza <b>Concentrica</b> (quello che tiri attivamente) si avvicina al 95% dell'eccentrica, le pulegge sono molto sollecitate: meglio evitare movimenti bruschi e lavorare con tenute controllate.</div>", unsafe_allow_html=True)
        if 'Concentrica DX' in df_bio.columns and 'Eccentrica DX' in df_bio.columns:
            df_inf = df_bio.dropna(subset=['Concentrica DX', 'Concentrica SX', 'Eccentrica DX', 'Eccentrica SX']).copy()
            if not df_inf.empty:
                ult_inf = df_inf.iloc[-1]
                v_c_dx = pd.to_numeric(str(ult_inf.get('Concentrica DX', 0)).replace(',', '.'), errors='coerce') or 0.0
                v_c_sx = pd.to_numeric(str(ult_inf.get('Concentrica SX', 0)).replace(',', '.'), errors='coerce') or 0.0
                v_e_dx = pd.to_numeric(str(ult_inf.get('Eccentrica DX', 0)).replace(',', '.'), errors='coerce') or 0.0
                v_e_sx = pd.to_numeric(str(ult_inf.get('Eccentrica SX', 0)).replace(',', '.'), errors='coerce') or 0.0
                max_conc = max(float(v_c_dx), float(v_c_sx))
                max_ecc = max(float(v_e_dx), float(v_e_sx))
                
                c1, c2 = st.columns(2)
                c1.metric("Max Concentrica (Attiva)", f"{max_conc:.1f} kg")
                c2.metric("Max Eccentrica (Tenuta Limite)", f"{max_ecc:.1f} kg")
                
                if max_conc >= max_ecc * 0.95: st.error("**ATTENZIONE PULEGGE:** La forza attiva è vicina o supera la tenuta limite dei tendini. Riduci i carichi esplosivi e inserisci isometrie controllate.")
                else: st.success("Margine di sicurezza dei tendini nella norma.")

        def render_grafico_peso_vs_forza(df_src, serie_forza, serie_date, etichetta_forza, titolo_sezione, sottotitolo_forza, tip_html):
            """Grafico a doppio asse Peso Corporeo (rosso) vs Forza (verde)."""
            df_tmp = pd.DataFrame({
                'Data': serie_date,
                'Forza': pd.to_numeric(pd.Series(serie_forza).astype(str).str.replace(',', '.'), errors='coerce')
            }).dropna(subset=['Data', 'Forza']).sort_values(by='Data')
            df_tmp = df_tmp[df_tmp['Forza'] > 0]
            if df_tmp.empty:
                return
            st.markdown(titolo_sezione)
            st.caption(f"📌 Fonte dati linea verde: {sottotitolo_forza}")
            st.markdown(f"<div class='coach-tip'>{tip_html}</div>", unsafe_allow_html=True)
            fig_fz = make_subplots(specs=[[{"secondary_y": True}]])
            fig_fz.add_trace(
                go.Scatter(
                    x=df_tmp['Data'],
                    y=df_tmp['Forza'],
                    mode='lines+markers',
                    name=etichetta_forza,
                    line=dict(color='#10b981', width=2.5),
                    marker=dict(size=7),
                    connectgaps=True,
                    hovertemplate=f"<b>%{{x|%d/%m/%Y}}</b><br>{etichetta_forza}: %{{y:.1f}} kg<extra></extra>"
                ),
                secondary_y=False
            )
            df_bw_fz = df_src.dropna(subset=['Data']).copy()
            if 'Peso Corporeo' in df_bw_fz.columns:
                df_bw_fz['_val_bw'] = pd.to_numeric(df_bw_fz['Peso Corporeo'].astype(str).str.replace(',', '.'), errors='coerce')
                df_bw_fz = df_bw_fz.dropna(subset=['_val_bw']).sort_values(by='Data')
            else:
                df_bw_fz = df_bw_fz.iloc[0:0]
                df_bw_fz['_val_bw'] = pd.Series(dtype=float)
            fig_fz.add_trace(
                go.Scatter(
                    x=df_bw_fz['Data'],
                    y=df_bw_fz['_val_bw'],
                    name='Peso Corporeo',
                    mode='lines',
                    line=dict(color='#ef4444', width=2, dash='dot'),
                    connectgaps=True,
                    hovertemplate="<b>%{x|%d/%m/%Y}</b><br>Peso Corporeo: %{y:.1f} kg<extra></extra>"
                ),
                secondary_y=True
            )
            fig_fz.update_layout(
                title=f"Peso Corporeo vs {etichetta_forza}",
                dragmode=False,
                xaxis=dict(
                    title=dict(text="Data"),
                    type='date',
                    tickformat='%d/%m/%Y',
                    hoverformat='%d/%m/%Y',
                    fixedrange=True,
                    gridcolor='rgba(0,0,0,0.08)'
                ),
                hovermode='x unified',
                template='plotly_white',
                height=400 if dim_grafico == "Standard (Grande)" else 300,
                margin=dict(l=40, r=40, t=50, b=40),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
            )
            fig_fz.update_xaxes(fixedrange=True)
            fig_fz.update_yaxes(fixedrange=True)
            fig_fz.update_yaxes(title_text=etichetta_forza, secondary_y=False)
            fig_fz.update_yaxes(title_text="Peso Corporeo (kg)", tickformat=".1f", showgrid=False, secondary_y=True)
            st.plotly_chart(fig_fz, use_container_width=True, config={'displayModeBar': False})

        col_pull_fz = None
        etichetta_forza = ""
        sottotitolo_forza = ""

        if 'Pull-Up 1RM Calcolata' in df_atleta.columns and pd.to_numeric(df_atleta['Pull-Up 1RM Calcolata'].astype(str).str.replace(',', '.'), errors='coerce').dropna().gt(0).any():
            col_pull_fz = 'Pull-Up 1RM Calcolata'
            etichetta_forza = 'Pull-Up 1RM Stimata — Zavorra (kg)'
            sottotitolo_forza = 'Calcolata da somma bilaterale Vertical Pull 120°: ((DX + SX) × 0.85) - Peso Corporeo'
        elif 'Pull-Up 1RM Reale' in df_atleta.columns and pd.to_numeric(df_atleta['Pull-Up 1RM Reale'].astype(str).str.replace(',', '.'), errors='coerce').dropna().gt(0).any():
            col_pull_fz = 'Pull-Up 1RM Reale'
            etichetta_forza = 'Pull-Up 1RM Reale — Zavorra (kg)'
            sottotitolo_forza = 'Dato inserito manualmente dal test 1RM zavorrato'

        if col_pull_fz:
            df_fz = df_atleta.dropna(subset=['Data']).copy()
            if not df_fz.empty:
                s_fz = pd.to_numeric(df_fz[col_pull_fz].astype(str).str.replace(',', '.'), errors='coerce')
                render_grafico_peso_vs_forza(
                    df_atleta,
                    s_fz,
                    df_fz['Data'],
                    etichetta_forza,
                    f"#### 3. Peso Corporeo vs {etichetta_forza}",
                    sottotitolo_forza,
                    "<b>Rapporto Peso/Potenza (Trazione):</b> Se la linea verde (Forza) sale mentre la rossa (Peso) resta stabile o scende leggermente, stai diventando più leggero ed efficace in parete."
                )

        # 4. Peso Corporeo vs Forza Massima Dita (Concentrica Max)
        cols_dita_conc = [c for c in ['Concentrica DX', 'Concentrica SX'] if c in df_atleta.columns]
        if cols_dita_conc:
            df_dita_fz = df_atleta.dropna(subset=['Data']).copy()
            s_dita_max = df_dita_fz[cols_dita_conc].apply(
                lambda col: pd.to_numeric(col.astype(str).str.replace(',', '.'), errors='coerce')
            ).max(axis=1)
            render_grafico_peso_vs_forza(
                df_atleta,
                s_dita_max,
                df_dita_fz['Data'],
                "Forza Dita Concentrica Max (kg)",
                "#### 4. Peso Corporeo vs Forza Dita Concentrica Max (kg)",
                "Picco massimo per seduta tra mano Destra (DX) e Sinistra (SX) in mezza crimpatura",
                "<b>Rapporto Peso/Forza Dita:</b> Confronta l'andamento della forza delle dita (linea verde) con il tuo peso corporeo (linea rossa). Quando la forza dita cresce rispetto al peso, le tacche piccole diventano subito più facili."
            )

with tab_riepilogo:
    st.markdown("### Riepilogo Generale delle Tue Qualità")
    st.caption("Una fotografia semplice e completa di come stai andando in tutte le capacità dell'arrampicata: punti di forza e su cosa concentrarti nei prossimi allenamenti.")

    def _ultimo_test_riepilogo(colonne):
        cols_ok = [c for c in colonne if c in df_atleta.columns]
        if not cols_ok:
            return 0.0, None
        df_num = df_atleta[cols_ok].apply(lambda col: pd.to_numeric(col.astype(str).str.replace(',', '.'), errors='coerce'))
        max_r = df_num.max(axis=1)
        valide = df_atleta[max_r > 0]
        if valide.empty:
            return 0.0, None
        valide_dt = valide.dropna(subset=['Data'])
        r = valide_dt.iloc[-1] if not valide_dt.empty else valide.iloc[-1]
        raw_dt = r.get('Data') if (pd.notna(r.get('Data')) and r.get('Data') is not None) else r.get('DataStr')
        return float(max_r.loc[r.name]), formatta_data_breve(raw_dt)

    peso_r, _ = _ultimo_test_riepilogo(['Peso Corporeo'])
    conc_dx_r, _ = _ultimo_test_riepilogo(['Concentrica DX'])
    conc_sx_r, _ = _ultimo_test_riepilogo(['Concentrica SX'])
    conc_r, dt_conc_r = _ultimo_test_riepilogo(['Concentrica DX', 'Concentrica SX'])
    ecc_dx_r, _ = _ultimo_test_riepilogo(['Eccentrica DX'])
    ecc_sx_r, _ = _ultimo_test_riepilogo(['Eccentrica SX'])
    ecc_r, dt_ecc_r = _ultimo_test_riepilogo(['Eccentrica DX', 'Eccentrica SX'])
    stese_r, dt_stese_r = _ultimo_test_riepilogo(['Stese DX', 'Stese SX'])
    traz_r, dt_traz_r = _ultimo_test_riepilogo(['Pull-Up 1RM Calcolata', 'Pull-Up 1RM Reale'])

    cols_end_r = [c for c in df_atleta.columns if "endurance 30''" in c.lower() and "forza media" in c.lower()]
    if not cols_end_r:
        cols_end_r = [c for c in df_atleta.columns if "endurance" in c.lower() and "30" in c.lower() and "media" in c.lower()]
    if not cols_end_r:
        cols_end_r = ["Endurance 30'' DX - Forza Media", "Endurance 30'' SX - Forza Media"]
    end_r, dt_end_r = _ultimo_test_riepilogo(cols_end_r)
    if end_r <= 0:
        cols_end_r = [c for c in df_atleta.columns if "endurance 30''" in c.lower() and "picco" in c.lower()]
        end_r, dt_end_r = _ultimo_test_riepilogo(cols_end_r)
    end_dx_r, _ = _ultimo_test_riepilogo([c for c in cols_end_r if "dx" in c.lower()])
    end_sx_r, _ = _ultimo_test_riepilogo([c for c in cols_end_r if "sx" in c.lower()])

    cols_cf_r = [c for c in df_atleta.columns if "critical force" in c.lower()]
    cf_r, dt_cf_r = _ultimo_test_riepilogo(cols_cf_r)
    cf_dx_r, _ = _ultimo_test_riepilogo([c for c in cols_cf_r if "dx" in c.lower()])
    cf_sx_r, _ = _ultimo_test_riepilogo([c for c in cols_cf_r if "sx" in c.lower()])

    cols_rfd_r = [c for c in df_atleta.columns if "rfd" in c.lower() and "dita" in c.lower()]
    if not cols_rfd_r:
        cols_rfd_r = [c for c in df_atleta.columns if "rfd" in c.lower() and "pull" not in c.lower()]
    rfd_r, dt_rfd_r = _ultimo_test_riepilogo(cols_rfd_r)
    rfd_dx_r, _ = _ultimo_test_riepilogo([c for c in cols_rfd_r if "dx" in c.lower()])
    rfd_sx_r, _ = _ultimo_test_riepilogo([c for c in cols_rfd_r if "sx" in c.lower()])

    punti_forza = []
    priorita_lavoro = []

    if peso_r <= 0:
        st.warning("Per calcolare la scheda completa in rapporto al tuo peso corporeo, è necessario registrare almeno una volta il Peso Corporeo.")

    # Costruzione card delle 7 qualità principali + simmetria
    r1_c1, r1_c2 = st.columns(2)
    with r1_c1:
        st.markdown("#### 1. Forza Massima Dita")
        if conc_r > 0 and peso_r > 0:
            p_conc_r = (conc_r / peso_r) * 100
            if p_conc_r >= 80:
                st.success(f"🟢 **Livello Élite ({p_conc_r:.1f}% del peso — {conc_r:.1f} kg)** [{dt_conc_r}]: Dita molto forti, ottimo livello anche su tacche piccole.")
                punti_forza.append(f"Forza dita molto alta ({p_conc_r:.1f}% del peso)")
            elif p_conc_r >= 60:
                st.info(f"🟡 **Buon Livello ({p_conc_r:.1f}% del peso — {conc_r:.1f} kg)** [{dt_conc_r}]: Buona base di forza; margini di crescita con sospensioni mirate al trave.")
            else:
                st.warning(f"🟠 **Da Sviluppare ({p_conc_r:.1f}% del peso — {conc_r:.1f} kg)** [{dt_conc_r}]: La forza sulle prese piccole è ancora una base da costruire con gradualità.")
                priorita_lavoro.append(f"Costruire forza dita di base al trave (oggi {p_conc_r:.1f}% del tuo peso)")
        elif conc_r > 0:
            st.info(f"**{conc_r:.1f} kg** [{dt_conc_r}] (registra il peso corporeo per la valutazione relativa).")
        else:
            st.caption("Nessun test di Forza Concentrica Dita registrato.")

        st.markdown("#### 3. Esplosività Dita (Velocità di Presa)")
        if rfd_r > 0:
            forza_decimo = rfd_r / 10.0
            if conc_r > 0 and rfd_r > 0:
                tempo_risposta = conc_r / rfd_r
                sintesi_rfd = f"{forza_decimo:.1f} kg in 0,1s | Risposta in {tempo_risposta:.2f}s"
            else:
                sintesi_rfd = f"{forza_decimo:.1f} kg in 0,1s"
            if rfd_r >= 180:
                st.success(f"🟢 **Esplosività Top ({sintesi_rfd})** [{dt_rfd_r}]: Attivi subito la presa nei movimenti dinamici e nei lanci.")
                punti_forza.append(f"Ottima esplosività delle dita ({sintesi_rfd})")
            elif rfd_r >= 120:
                st.info(f"🟡 **Buona Reattività ({sintesi_rfd})** [{dt_rfd_r}]: Buona velocità nel chiudere le prese al volo.")
            else:
                st.warning(f"🟠 **Partenza Lenta ({sintesi_rfd})** [{dt_rfd_r}]: Hai forza ma ci metti un po' a tirarla fuori; inserisci lavori rapidi al trave.")
                priorita_lavoro.append("Migliorare l'esplosività e la velocità nel prendere le prese al volo (RFD)")
            st.caption("💡 Come leggerlo: indica quanti kg riesci a scaricare sulla presa in un decimo di secondo (0,1s) e in quanto tempo accendi la tua forza massima (più il tempo di risposta è basso, più sei veloce sui lanci).")
        else:
            st.caption("Nessun test RFD Dita registrato.")

        st.markdown("#### 5. Resistenza Lunga & Recupero (7:3)")
        if cf_r > 0 and conc_r > 0:
            ratio_cf_r = (cf_r / conc_r) * 100
            if ratio_cf_r >= 45.0:
                st.success(f"🟢 **Ottimo Motore Aerobico ({ratio_cf_r:.1f}% della forza max — {cf_r:.1f} kg)** [{dt_cf_r}]: Gli avambracci recuperano bene anche sulle vie lunghe.")
                punti_forza.append(f"Ottimo recupero aerobico sugli avambracci ({ratio_cf_r:.1f}%)")
            else:
                st.warning(f"🟠 **Tendenza a 'Ghisarsi' ({ratio_cf_r:.1f}% della forza max — {cf_r:.1f} kg)** [{dt_cf_r}]: Obiettivo > 45%. Inserisci arrampicata continua e facile senza arrivare al cedimento.")
                priorita_lavoro.append(f"Migliorare il recupero sulle vie lunghe con arrampicata facile e continua (oggi {ratio_cf_r:.1f}%, target > 45%)")
        else:
            st.caption("Servono Critical Force 7:3 e Concentrica per valutare il recupero lungo.")

    with r1_c2:
        st.markdown("#### 2. Forza di Trazione (Braccia & Schiena)")
        if traz_r > 0 and peso_r > 0:
            p_traz_r = (traz_r / peso_r) * 100
            if p_traz_r >= 50:
                st.success(f"🟢 **Motore Potente (+{p_traz_r:.1f}% del peso — +{traz_r:.1f} kg zavorra)** [{dt_traz_r}]: Ottima forza di tirata per passi atletici e strapiombi.")
                punti_forza.append(f"Grande forza di trazione (+{p_traz_r:.1f}% del peso)")
            elif p_traz_r >= 30:
                st.info(f"🟡 **Buona Base (+{p_traz_r:.1f}% del peso — +{traz_r:.1f} kg zavorra)** [{dt_traz_r}]: Forza di tirata equilibrata per la maggior parte dei blocchi.")
            else:
                st.warning(f"🟠 **Da Potenziare (+{p_traz_r:.1f}% del peso — +{traz_r:.1f} kg zavorra)** [{dt_traz_r}]: Rinforzare trazioni e bloccaggi ti darà più margine negli strapiombi.")
                priorita_lavoro.append(f"Potenziare la forza di trazione di braccia/schiena (+{p_traz_r:.1f}% del peso)")
        elif traz_r > 0:
            st.info(f"**+{traz_r:.1f} kg** [{dt_traz_r}]")
        else:
            st.caption("Nessun test Pull-Up 1RM registrato.")

        st.markdown("#### 4. Resistenza Breve (30s Intensità)")
        if end_r > 0 and conc_r > 0:
            ratio_end_r = (end_r / conc_r) * 100
            if ratio_end_r >= 70.0:
                st.success(f"🟢 **Ottima Tenuta sui Passi Duri ({ratio_end_r:.1f}% della forza max — {end_r:.1f} kg)** [{dt_end_r}]: Resisti bene anche sotto sforzo intenso.")
                punti_forza.append(f"Ottima tenuta su sforzi brevi e intensi ({ratio_end_r:.1f}%)")
            elif ratio_end_r >= 50.0:
                st.info(f"🟡 **Tenuta Intermedia ({ratio_end_r:.1f}% della forza max — {end_r:.1f} kg)** [{dt_end_r}]: Resistenza breve nella norma, migliorabile.")
            else:
                st.warning(f"🟠 **Calata Rapida ({ratio_end_r:.1f}% della forza max — {end_r:.1f} kg)** [{dt_end_r}]: Sui passi lunghi/intensi perdi forza in fretta; lavora su serie ripetute di 20-30s.")
                priorita_lavoro.append(f"Allenare la resistenza breve ad alta intensità (oggi {ratio_end_r:.1f}% in 30s)")
        else:
            st.caption("Servono Endurance 30s e Concentrica per valutare la resistenza breve.")

        st.markdown("#### 6. Equilibrio Prese (Aperta vs Semiarcuata)")
        if stese_r > 0 and conc_r > 0:
            ratio_st_r = (stese_r / conc_r) * 100
            if ratio_st_r >= 85.0:
                st.success(f"🟢 **Ottimo Equilibrio ({ratio_st_r:.1f}% — Dita Stese {stese_r:.1f} kg vs Dita Concentrica Semiarcuata {conc_r:.1f} kg)** [{dt_stese_r}]: Sei completo sia sulle tacche in semiarcuata che sulle prese aperte/svase.")
                punti_forza.append("Buon equilibrio tra presa aperta (dita stese) e semiarcuata (concentrica)")
            else:
                st.warning(f"🟠 **Prevalenza Semiarcuata ({ratio_st_r:.1f}% — Dita Stese {stese_r:.1f} kg vs Dita Concentrica Semiarcuata {conc_r:.1f} kg, obiettivo > 85%)** [{dt_stese_r}]: Allena anche le dita stese per andare meglio sugli svasi e proteggere le dita.")
                priorita_lavoro.append(f"Rinforzare la presa aperta a dita stese (oggi {ratio_st_r:.1f}% della semiarcuata concentrica)")
        else:
            st.caption("Servono Dita Stese (Aperta) e Dita Concentrica (Semiarcuata) per valutare l'equilibrio di presa.")

    st.markdown("---")
    r2_c1, r2_c2 = st.columns(2)
    with r2_c1:
        st.markdown("#### 7. Salute Tendini & Pulegge")
        if conc_r > 0 and ecc_r > 0:
            ratio_pul_r = (conc_r / ecc_r) * 100
            if conc_r >= ecc_r * 0.95:
                st.error(f"🔴 **Attenzione Rischio Pulegge ({ratio_pul_r:.1f}% — soglia < 95%)** [{dt_ecc_r}]: Evita prese brusche/dinamiche su tacche piccole e inserisci tenute lente di rinforzo tendineo.")
                priorita_lavoro.insert(0, f"PRIORITÀ SICUREZZA: Proteggere le pulegge (Concentrica al {ratio_pul_r:.1f}% dell'Eccentrica)")
            else:
                st.success(f"🟢 **Margine Sicuro ({ratio_pul_r:.1f}% — sotto il 95%)** [{dt_ecc_r}]: I tuoi tendini hanno una buona riserva rispetto alla forza massima.")
                punti_forza.append(f"Buon margine di sicurezza tendineo ({ratio_pul_r:.1f}%)")
        else:
            st.caption("Servono Concentrica ed Eccentrica per controllare la sicurezza dei tendini.")

    with r2_c2:
        st.markdown("#### 8. Equilibrio Destra vs Sinistra")
        asim_trovate = []
        controlli_asim = [
            ("Dita Concentrica", conc_dx_r, conc_sx_r, 15.0),
            ("Dita Eccentrica", ecc_dx_r, ecc_sx_r, 15.0),
            ("Resistenza 30s", end_dx_r, end_sx_r, 15.0),
            ("Critical Force 7:3", cf_dx_r, cf_sx_r, 15.0),
            ("Esplosività RFD", rfd_dx_r, rfd_sx_r, 15.0),
        ]
        for nome_c, v_dx_c, v_sx_c, soglia_c in controlli_asim:
            if v_dx_c > 0 and v_sx_c > 0:
                gap_c = (abs(v_dx_c - v_sx_c) / max(v_dx_c, v_sx_c)) * 100
                if gap_c > soglia_c:
                    lato_d_c = "DX" if v_dx_c < v_sx_c else "SX"
                    asim_trovate.append(f"{nome_c}: **{gap_c:.1f}%** (più debole {lato_d_c})")
        if asim_trovate:
            st.warning("⚠️ **Squilibri da pareggiare (> 15%):** " + " | ".join(asim_trovate))
            priorita_lavoro.append("Pareggiare le differenze tra mano destra e sinistra (" + "; ".join([a.replace('**', '') for a in asim_trovate]) + ")")
        else:
            st.success("🟢 **Destra e Sinistra Equilibrate:** Nessuna differenza rilevante (> 15%) nei test effettuati.")
            punti_forza.append("Buona simmetria tra braccio destro e sinistro")

    # Box finale di sintesi chiara per l'atleta
    st.markdown("---")
    st.markdown("#### In Sintesi: Il Tuo Piano d'Azione")
    col_sin1, col_sin2 = st.columns(2)
    with col_sin1:
        lista_pf = "".join([f"<li>{x}</li>" for x in punti_forza]) if punti_forza else "<li>Registra più test per evidenziare i tuoi punti di forza.</li>"
        st.markdown(
            f"<div style='background-color: #f0fdf4; border-left: 4px solid #16a34a; padding: 14px 18px; border-radius: 8px; color: #1e293b;'>"
            f"<b>🟢 I Tuoi Punti di Forza</b><ul style='margin-top: 8px; margin-bottom: 0; padding-left: 18px;'>{lista_pf}</ul></div>",
            unsafe_allow_html=True
        )
    with col_sin2:
        lista_pr = "".join([f"<li>{x}</li>" for x in priorita_lavoro]) if priorita_lavoro else "<li>Profilo molto equilibrato! Continua a progredire mantenendo tutte le qualità allenate.</li>"
        st.markdown(
            f"<div style='background-color: #fffbeb; border-left: 4px solid #d97706; padding: 14px 18px; border-radius: 8px; color: #1e293b;'>"
            f"<b>🎯 Su Cosa Lavorare Adesso</b><ul style='margin-top: 8px; margin-bottom: 0; padding-left: 18px;'>{lista_pr}</ul></div>",
            unsafe_allow_html=True
        )
