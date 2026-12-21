#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
fetch_digest.py
Digest RSS para Ac2ality sin IA ni Anthropic.

Qué hace:
  1. Descarga feeds RSS.
  2. Descarta lo antiguo, las promociones y los contenidos de servicio.
  3. Clasifica cada artículo en una sección pensada para público joven.
  4. Agrupa los artículos de distintos medios que cuentan la misma noticia.
  5. Puntúa cada noticia por repercusión, gancho y cercanía con los jóvenes.
  6. (Ya no marca noticias sensibles: se quitó el 21/12/2026 porque no aportaba.)
  7. Guarda digest.json para que index.html lo pueda leer directamente.

Para ajustar el criterio editorial basta con tocar las listas de las secciones 1 a 3.
Ac2ality Digest.exe lee este mismo archivo al arrancar, así que los cambios también le llegan.

Ejecutar manualmente:
  python fetch_digest.py

Dependencia:
  pip install feedparser

Uso recomendado en GitHub Actions:
  python fetch_digest.py
  git add digest.json
  git commit / push
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
import hashlib
import html
import json
import math
import os
import re
import ssl
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable
import socket
import tempfile
import threading
import time
import urllib.request
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse, urlunparse

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

import feedparser


# ─────────────────────────────────────────────
# 0. CONFIGURACIÓN GENERAL
# ─────────────────────────────────────────────

PROJECT_NAME = "ac2ality-news-digest"
OUTPUT_FILE = "digest.json"

WINDOW_HOURS = 12
MAX_TOTAL_ARTICLES = 150    # noticias en portada
MAX_ARTICLES_PER_SOURCE = 100

# Si una noticia no tiene fecha en el RSS, se puede incluir.
# En RSS reales hay fuentes que no informan bien la fecha.
INCLUDE_UNDATED_ARTICLES = True

# Puntuación mínima para incluir una noticia (ver la sección 5).
MIN_SCORE = 20

USER_AGENT = "Mozilla/5.0 (compatible; Ac2alityDigestBot/1.0)"
FEED_TIMEOUT_SECONDS = 15

if ZoneInfo:
    LOCAL_TZ = ZoneInfo("Europe/Madrid")
else:
    LOCAL_TZ = timezone.utc

# ─────────────────────────────────────────────
# 1. FUENTES RSS
# ─────────────────────────────────────────────
# Criterios:
# - Solo medios en español: las keywords están en español y las noticias en inglés
#   no se podían clasificar ni agrupar con las demás.
# - Una sola entrada por medio, salvo que una sección aporte noticias propias.
# - RSS oficial cuando funciona; Google News cuando el medio no tiene o está parado.
# - Google News limita las peticiones (error 429): conviene no pasar de unas 20.


def google_news(sitio: str) -> str:
    return f"https://news.google.com/rss/search?q=site:{sitio}+when:1d&hl=es&gl=ES&ceid=ES:es"


_EL_PAIS = "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/section/{}/portada"

FEEDS = [
    # Actualidad general
    ("EFE", google_news("efe.com")),
    ("Europa Press", google_news("europapress.es")),
    ("RTVE Noticias", google_news("rtve.es/noticias")),
    ("Antena 3 Noticias", google_news("antena3.com/noticias")),
    ("La Sexta Noticias", google_news("lasexta.com/noticias")),
    ("Telecinco Noticias", google_news("telecinco.es/noticias")),
    ("Cadena SER", google_news("cadenaser.com")),
    ("El País Últimas", _EL_PAIS.format("ultimas-noticias")),
    ("El País España", _EL_PAIS.format("espana")),
    ("El País Sociedad", _EL_PAIS.format("sociedad")),
    ("El Mundo", google_news("elmundo.es")),
    ("ABC", google_news("abc.es")),
    ("La Vanguardia Portada", "https://www.lavanguardia.com/rss/home.xml"),
    ("La Vanguardia Sociedad", "https://www.lavanguardia.com/rss/vida.xml"),
    ("elDiario.es", "https://www.eldiario.es/rss/"),
    ("20 Minutos", "https://www.20minutos.es/rss/"),
    ("20 Minutos España", "https://www.20minutos.es/rss/nacional/"),
    ("El Español", google_news("elespanol.com")),
    ("La Razón", google_news("larazon.es")),
    ("El Confidencial", "https://rss.elconfidencial.com/espana/"),
    ("HuffPost", "https://www.huffingtonpost.es/feeds/index.xml"),
    ("OKDiario Portada", "https://okdiario.com/feed"),
    ("Newtral", "https://www.newtral.es/feed/"),

    # Sucesos
    ("La Vanguardia Sucesos", "https://www.lavanguardia.com/rss/sucesos.xml"),
    ("OKDiario Sucesos", "https://okdiario.com/sucesos/feed"),

    # Mundo
    ("BBC Mundo", "https://feeds.bbci.co.uk/mundo/rss.xml"),
    ("France 24 Español", "https://www.france24.com/es/rss"),
    ("DW Español", "https://rss.dw.com/rdf/rss-sp-all"),
    ("Euronews Español", "https://es.euronews.com/rss"),
    ("El País Internacional", _EL_PAIS.format("internacional")),
    ("La Vanguardia Internacional", "https://www.lavanguardia.com/rss/internacional.xml"),

    # Deportes
    ("Marca", google_news("marca.com")),
    ("AS Portada", "https://feeds.as.com/mrss-s/pages/as/site/as.com/portada"),
    ("Mundo Deportivo", "https://www.mundodeportivo.com/rss/home.xml"),
    ("El País Deportes", _EL_PAIS.format("deportes")),
    ("OKDiario Deportes", "https://okdiario.com/deportes/feed"),

    # IA, tecnología y ciencia
    ("Xataka", "https://www.xataka.com/feedburner.xml"),
    ("Genbeta", "https://www.genbeta.com/feedburner.xml"),
    ("Hipertextual", "https://hipertextual.com/feed"),
    ("El País Tecnología", _EL_PAIS.format("tecnologia")),
    ("La Vanguardia Tecnología", "https://www.lavanguardia.com/rss/tecnologia.xml"),
    ("El País Ciencia", _EL_PAIS.format("ciencia")),

    # Famosos, música, series y videojuegos
    ("20 Minutos Gente", "https://www.20minutos.es/rss/gente/"),
    ("El País Gente", _EL_PAIS.format("gente")),
    ("La Vanguardia Gente", "https://www.lavanguardia.com/rss/gente.xml"),
    ("OKDiario Famosos", "https://okdiario.com/noticias/famosos/feed"),
    ("Diez Minutos", google_news("diezminutos.es")),
    ("FlooxerNow", google_news("flooxernow.com")),
    ("LOS40", google_news("los40.com")),
    ("Europa FM", google_news("europafm.com")),
    ("El País Televisión", _EL_PAIS.format("television")),
    ("Vertele", "https://vertele.eldiario.es/rss/"),
    ("Espinof", "https://www.espinof.com/feedburner.xml"),
    ("3DJuegos", "https://www.3djuegos.com/index.xml"),
]

# Secciones de un mismo medio: al contar cuántos medios publican una noticia, cuentan
# como uno solo.
MEDIOS_AGRUPADOS = ["20 Minutos", "El País", "La Vanguardia", "OKDiario"]

# Los medios especializados indican por sí solos la sección de la noticia.
FEED_SECTION = {
    "La Vanguardia Sucesos": "SUCESOS",
    "OKDiario Sucesos": "SUCESOS",
    "El País Internacional": "MUNDO",
    "La Vanguardia Internacional": "MUNDO",
    "Marca": "DEPORTES",
    "AS Portada": "DEPORTES",
    "Mundo Deportivo": "DEPORTES",
    "El País Deportes": "DEPORTES",
    "OKDiario Deportes": "DEPORTES",
    "El País Tecnología": "IA Y TECNOLOGÍA",
    "La Vanguardia Tecnología": "IA Y TECNOLOGÍA",
    "Genbeta": "IA Y TECNOLOGÍA",
    "El País Ciencia": "SALUD Y CIENCIA",
    "20 Minutos Gente": "FAMOSOS E INFLUENCERS",
    "El País Gente": "FAMOSOS E INFLUENCERS",
    "La Vanguardia Gente": "FAMOSOS E INFLUENCERS",
    "OKDiario Famosos": "FAMOSOS E INFLUENCERS",
    "Diez Minutos": "FAMOSOS E INFLUENCERS",
    "LOS40": "MÚSICA, SERIES Y GAMING",
    "Europa FM": "MÚSICA, SERIES Y GAMING",
    "El País Televisión": "MÚSICA, SERIES Y GAMING",
    "Vertele": "MÚSICA, SERIES Y GAMING",
    "Espinof": "MÚSICA, SERIES Y GAMING",
    "3DJuegos": "MÚSICA, SERIES Y GAMING",
}

# Lo mismo con la dirección de la noticia, cuando incluye la sección.
URL_SECTION = [
    (r"/(deportes?|futbol|baloncesto|tenis|motor)/", "DEPORTES"),
    (r"/sucesos/", "SUCESOS"),
    (r"/(politica|elecciones)/", "POLÍTICA"),
    (r"/(internacional|mundo)/", "MUNDO"),
    (r"/(gente|famosos|corazon|celebrities|influencers)/", "FAMOSOS E INFLUENCERS"),
    (r"/(tecnologia|inteligencia-artificial)/", "IA Y TECNOLOGÍA"),
    (r"/(television|series|musica|cine|videojuegos)/", "MÚSICA, SERIES Y GAMING"),
]


# ─────────────────────────────────────────────
# 2. SECCIONES Y PALABRAS CLAVE
# ─────────────────────────────────────────────
# Cómo se escriben los términos:
# - "ley"       busca la palabra completa y su plural. No salta dentro de "leyenda".
# - "asesin*"   busca cualquier palabra que empiece así: asesino, asesinato, asesinada…
# - Da igual escribirlos con o sin tildes o mayúsculas.
#
# "fuertes": bastan por sí solos para meter la noticia en la sección.
# "apoyo":   términos más ambiguos; hacen falta varios a la vez.

CATEGORIES = {
    "POLÍTICA": {
        "fuertes": [
            "gobierno", "congreso", "senado", "moncloa", "ministr*", "presidente del gobierno",
            "elecciones", "electoral", "investidura", "moción de censura", "diputad*",
            "eurodiputad*", "parlamento", "psoe", "pp", "vox", "sumar", "podemos", "junts", "erc",
            "bildu", "pnv", "extrema derecha", "ultraderecha", "comisión europea",
            "tribunal supremo", "tribunal constitucional", "constitucional", "amnistía",
            "corrupción", "malversación", "fiscalía europea", "referéndum", "decreto ley",
        ],
        "apoyo": [
            "ley", "reforma", "decreto", "prohib*", "aprueb*", "multa", "impuesto", "bruselas",
            "alcald*", "partido político", "pacto", "dimisión", "dimite", "dimitir",
            "audiencia nacional", "fiscalía", "juez", "jueza", "rey", "manifestación",
            "protesta", "huelga", "derechos",
        ],
    },

    "SUCESOS": {
        "fuertes": [
            "asesin*", "homicid*", "crimen", "apuñal*", "tiroteo", "secuestr*", "desaparecid*",
            "desaparición", "cadáver", "detenid*", "arrestad*", "violación", "violador",
            "agresión", "agredi*", "agresor", "maltrato", "violencia machista",
            "violencia de género", "acoso", "narco*", "droga", "robo", "roban", "atraco",
            "okupa*", "estafa", "guardia civil", "mossos", "policía", "udef", "uco",
            "atropell*", "incendio", "explosión", "derrumbe", "descarril*", "accidente",
            "terremoto", "dana", "inundacion*", "evacuad*", "muere", "mueren", "fallece*",
        ],
        "apoyo": [
            "muert*", "herid*", "víctima", "juicio", "condena*", "prisión", "cárcel", "juzgado",
            "sospechos*", "investigan", "denuncia*", "sentencia", "rescate", "rescatad*",
            "emergencia", "alerta roja", "temporal", "tragedia",
        ],
    },

    "MUNDO": {
        "fuertes": [
            "trump", "casa blanca", "estados unidos", "ee uu", "eeuu", "putin", "rusia",
            "ucrania", "zelenski", "israel", "gaza", "palestin*", "netanyahu", "irán", "china",
            "xi jinping", "corea del norte", "venezuela", "cuba", "méxico", "argentina", "milei",
            "reino unido", "francia", "macron", "alemania", "italia", "otan", "onu",
            "guerra", "bombarde*", "misil", "alto el fuego", "golpe de estado", "refugiad*",
            "epstein", "corte penal internacional", "unión europea", "ue",
        ],
        "apoyo": [
            "ataque", "ejército", "militar", "conflicto", "frontera", "migrantes", "aranceles",
            "embajada", "atentado", "crisis", "internacional", "países", "nuclear",
        ],
    },

    "IA Y TECNOLOGÍA": {
        "fuertes": [
            "inteligencia artificial", "ia", "chatgpt", "openai", "gemini", "claude", "grok",
            "deepfake", "chatbot", "tiktok", "instagram", "whatsapp", "youtube", "telegram",
            "red social", "redes sociales", "algoritmo", "apple", "iphone", "google",
            "microsoft", "nvidia", "elon musk", "tesla", "spacex", "nasa", "robot*", "hacke*",
            "ciberataque", "ciberseguridad", "filtración de datos", "criptomoneda", "bitcoin",
            "smartphone", "android",
        ],
        "apoyo": [
            "app", "móvil", "privacidad", "pantallas", "tecnológic*", "internet",
            "virus informático", "satélite", "cohete", "dron", "meta",
        ],
    },

    "DEPORTES": {
        "fuertes": [
            "fútbol", "futbolista", "real madrid", "barça", "fc barcelona", "atlético de madrid",
            "champions", "laliga", "mundial de fútbol", "eurocopa", "copa del rey",
            "selección española", "balón de oro", "fichaje", "tenis", "roland garros",
            "wimbledon", "baloncesto", "nba", "fórmula 1", "f1", "motogp", "ufc", "boxeo",
            "kings league", "juegos olímpicos", "ciclista", "exciclista", "deportista",
        ],
        "apoyo": [
            "entrenador", "gol", "derbi", "clásico", "liga", "mundial", "campeon*", "medalla",
            "lesión", "estadio", "vestuario", "árbitro", "partido", "equipo",
        ],
    },

    "FAMOSOS E INFLUENCERS": {
        "fuertes": [
            "influencer", "streamer", "youtuber", "tiktoker", "instagramer", "twitch",
            "creador* de contenido", "famos*", "celebrity", "celebrities", "celebridad",
            "casa real", "princesa leonor", "leonor", "infanta sofía", "juan carlos i",
            "reality", "gran hermano", "la isla de las tentaciones", "supervivientes",
            "la velada del año", "only fans", "onlyfans", "georgina",
        ],
        "apoyo": [
            "actor", "actriz", "cantante", "modelo", "presentador*", "novi*", "pareja",
            "ruptura", "separación", "divorcio", "boda", "embarazada", "romance", "infidelidad",
            "seguidores", "podcast", "papa", "príncipe", "princesa",
        ],
    },

    "MÚSICA, SERIES Y GAMING": {
        "fuertes": [
            "netflix", "hbo", "disney", "prime video", "spotify", "eurovisión", "benidorm fest",
            "grammy", "oscars", "premios goya", "reguetón", "videojuego", "gta", "nintendo",
            "playstation", "xbox", "fortnite", "minecraft", "steam", "epic games", "anime",
            "marvel", "star wars", "harry potter", "videoclip", "sold out",
        ],
        "apoyo": [
            "concierto", "festival", "gira", "álbum", "canción", "disco", "serie", "temporada",
            "película", "tráiler", "estreno", "taquilla", "entradas", "reventa", "gamer",
            "saga", "cine", "música",
        ],
    },

    "SALUD Y CIENCIA": {
        # Solo avances y alertas importantes: la salud cotidiana (dietas, hábitos, consejos)
        # queda fuera a propósito.
        "fuertes": [
            "vacuna", "cáncer", "alzhéimer", "parkinson", "vih", "ébola",
            "pandemia", "epidemia", "brote", "ensayo clínico", "terapia génica", "crispr",
            "trasplante", "células madre", "premio nobel", "descubr*", "hallazgo", "salud mental",
            "suicidio", "ansiedad", "depresión", "vaper", "vapear", "ozempic",
        ],
        "apoyo": [
            "científic*", "médic*", "investigadores", "enfermedad", "virus", "tratamiento",
            "tumor", "curar", "cura", "hospital", "paciente", "fármaco", "especie", "fósil",
            "planeta", "cerebro",
        ],
    },

    "JÓVENES Y SOCIEDAD": {
        "fuertes": [
            "jóvenes", "adolescente", "menores de 16", "generación z", "gen z", "millennial",
            "acceso a la vivienda", "precio de la vivienda", "crisis de la vivienda",
            "vivienda protegida", "primera vivienda", "alquiler", "emancip*", "hipoteca",
            "salario mínimo", "smi",
            "jornada laboral", "universidad", "universitari*", "selectividad", "pau", "beca",
            "bullying", "acoso escolar", "feminis*", "machis*", "lgtbi*", "trans", "homófob*",
            "homofobia", "racis*", "aborto", "eutanasia", "botellón",
            "carnet de conducir", "bono cultural", "consentimiento",
        ],
        "apoyo": [
            "estudiante", "instituto", "alumn*", "colegio", "vivienda", "empleo", "sueldo", "salario",
            "paro", "precio", "inflación", "renfe", "metro", "igualdad", "maltrato animal",
            "cambio climático", "familias",
        ],
    },
}

# Noticias que no encajan en ninguna sección pero que publica al menos este número de
# medios. Evita perder una noticia importante solo porque no use ninguna palabra clave.
FALLBACK_CATEGORY = "LO MÁS COMENTADO"
FALLBACK_MIN_OUTLETS = 5

# Gancho: señales en el titular de que la noticia sorprende, indigna o genera debate.
HOOK_TERMS = [
    "viral", "polémica", "polémico", "escándalo", "indignación", "debate",
    "histórico", "histórica", "récord", "primera vez", "insólito", "insólita",
    "sin precedentes", "inédito", "inédita", "bombazo", "filtra*", "desvela", "revela",
    "confiesa", "rompe su silencio", "estalla", "carga contra", "arremete", "critica*",
    "responde", "boicot", "cancel*", "prohib*", "veta", "multa", "dimite", "dimisión",
    "detenid*", "condenad*", "muere", "mueren", "asesin*", "amenaza", "denuncia", "ultimátum",
    "adictivo", "adicción", "bulo",
]

# Cercanía: temas que tocan directamente la vida o el consumo digital de los jóvenes.
YOUTH_TERMS = [
    "jóvenes", "joven", "adolescente", "menores", "generación z", "gen z", "estudiante",
    "universidad", "universitari*", "selectividad", "instituto", "beca", "tiktok", "instagram",
    "youtube", "twitch", "whatsapp", "redes sociales", "red social", "influencer", "streamer",
    "youtuber", "tiktoker", "ia", "inteligencia artificial", "chatgpt", "videojuego", "netflix",
    "spotify", "festival", "concierto", "entradas", "reventa", "acceso a la vivienda",
    "precio de la vivienda", "crisis de la vivienda", "vivienda protegida", "alquiler",
    "emancip*", "salario mínimo", "salud mental", "ansiedad", "bullying", "acoso", "machis*",
    "feminis*", "lgtbi*", "racis*", "onlyfans", "vapear", "vaper",
]

# Nombres propios con tirón entre los jóvenes. Es la única lista que envejece: conviene
# repasarla cada pocos meses.
PEOPLE_TERMS = [
    "ibai", "auronplay", "thegrefg", "rubius", "illojuan", "djmario", "dulceida",
    "lola lolita", "marina rivers", "rosalía", "aitana", "quevedo", "bad bunny", "karol g",
    "bizarrap", "rauw alejandro", "c. tangana", "lola índigo", "ana mena", "dellafuente",
    "taylor swift", "dua lipa", "billie eilish", "ester expósito", "jenna ortega", "zendaya",
    "lamine", "mbappé", "vinicius", "pedri", "nico williams", "bellingham", "messi",
    "cristiano ronaldo", "alcaraz", "fernando alonso", "carlos sainz", "topuria",
    "alexia putellas", "elon musk", "mrbeast", "jordi wild", "broncano",
    "la revuelta", "el hormiguero",
]

KEYWORDS = sorted(
    {t for grupos in CATEGORIES.values() for terms in grupos.values() for t in terms}
    | set(HOOK_TERMS) | set(YOUTH_TERMS) | set(PEOPLE_TERMS)
)


# ─────────────────────────────────────────────
# 3. EXCLUSIONES Y ALERTAS
# ─────────────────────────────────────────────

# Se descartan siempre que aparecen en el titular.
EXCLUDE_TERMS = [
    # Azar
    "horóscopo", "tarot", "zodiaco", "bonoloto", "primitiva", "euromillones", "quiniela",
    "cupón", "cuponazo", "lotería", "pronóstico y cuotas",
    # Compras y promociones
    "código descuento", "chollo", "oferta flash", "mejores ofertas", "precio mínimo",
    "prime day", "black friday", "cyber monday", "rebajad*", "en oferta", "de oferta",
    "ideas de regalo", "regalos para", "lidl", "aldi",
    # Servicio y relleno
    "programación tv", "dónde ver", "cómo ver", "a qué hora", "capítulo de hoy",
    "avance semanal", "receta", "cómo limpiar", "truco", "santoral", "crucigrama", "sudoku",
    "últimas noticias", "noticias de hoy", "en vivo hoy", "once inicial", "alineaciones probables", "posibles alineaciones", "puntuaciones",
]

# Direcciones que se descartan siempre: opinión, compras y secciones de servicio.
EXCLUDE_URL = (
    r"/(opinion|blogs?|cartas-al-director|editorial|editoriales|recetas?|gastronomia|"
    r"horoscopo|loterias?|compras|escaparate|de-compras|seleccion|decoracion|moda|belleza|"
    r"branded|brandcontent|patrocinado|patrocinada)/"
)

# Temas poco llamativos: no se descartan, pero bajan mucho en la clasificación.
DULL_TERMS = [
    # Economía y administración
    "ibex*", "bolsa", "dividendo", "accionista*", "euríbor", "pib", "deuda pública", "fondos",
    "convenio", "subvención", "licitación", "pleno municipal", "presupuestos",
    "junta directiva", "consejo de administración", "facturación", "polígono", "consejer*",
    "tipos de interés", "bce", "banco central", "filial", "opa",
    # Consejos y entrevistas de relleno
    "consejos", "recomiend*", "según un experto", "según los expertos", "experto en",
    "experta en", "nutricionista", "psicólog*", "dermatólog*", "cardiólog*", "hábitos",
    "dieta", "menopausia", "jubila*", "pensionistas", "pensiones", "limpieza", "decoración",
    "plantas", "belén", "villancico", "turrón", "palabra del año", "efemérides",
    # Deporte menor
    "segunda división", "primera rfef", "squash", "petanca", "balonmano", "entrenamiento",
    "rueda de prensa", "convocatoria", "sorteo",
]

# "Nombre Apellido, psicóloga: «…»": formato de entrevista intemporal, muy repetido.
EXPERT_QUOTE_RE = re.compile(r"^[^,:]{5,45}, [^:]{4,90}: ?[\"“«'‘]")

# Palabras que no excluyen, pero marcan la noticia como sensible para revisarla.
SENSITIVE_TERMS = [
    # Violencia
    "asesin*", "homicid*", "feminicidio", "violación", "violador", "agresión", "agredi*",
    "abuso sexual", "abusos", "maltrato", "violencia machista", "violencia de género",
    "secuestr*", "trata de personas", "acoso", "bullying", "tiroteo", "apuñal*",
    # Muerte y desapariciones
    "suicid*", "autolesi*", "muert*", "muere", "mueren", "fallec*", "cadáver", "desaparecid*",
    "herid*", "víctima",
    # Menores
    "menor de edad", "menores", "niño", "niña", "bebé", "adolescente",
    # Guerra, terrorismo y catástrofes
    "guerra", "atentado", "terroris*", "bomba", "bombarde*", "terremoto", "inundacion*",
    # Salud
    "brote", "epidemia", "pandemia", "sobredosis",
    # Verificación
    "bulo", "fake news", "desinformación", "deepfake",
]


# Peso editorial de cada medio. Influye poco en la puntuación; sobre todo decide qué
# medio da el titular cuando varios publican la misma noticia.
SOURCE_WEIGHTS = {
    "EFE": 5, "Europa Press": 4, "RTVE Noticias": 4, "BBC Mundo": 4,
    "Antena 3 Noticias": 4, "La Sexta Noticias": 3, "Telecinco Noticias": 2, "Cadena SER": 3,
    "El País Últimas": 4, "El País España": 4, "El País Sociedad": 4,
    "El País Internacional": 4, "El País Deportes": 4, "El País Tecnología": 4,
    "El País Ciencia": 4, "El País Gente": 3, "El País Televisión": 3,
    "El Mundo": 3, "ABC": 3, "elDiario.es": 3, "El Confidencial": 3, "HuffPost": 3,
    "La Vanguardia Portada": 3, "La Vanguardia Sociedad": 3, "La Vanguardia Sucesos": 3,
    "La Vanguardia Internacional": 3, "La Vanguardia Tecnología": 3, "La Vanguardia Gente": 3,
    "20 Minutos": 3, "20 Minutos España": 3, "20 Minutos Gente": 2,
    "El Español": 2, "La Razón": 2, "Newtral": 4,
    "OKDiario Portada": 2, "OKDiario Sucesos": 2, "OKDiario Deportes": 2, "OKDiario Famosos": 2,
    "France 24 Español": 3, "DW Español": 3, "Euronews Español": 3,
    "Marca": 3, "AS Portada": 3, "Mundo Deportivo": 2,
    "Xataka": 4, "Genbeta": 2, "Hipertextual": 3,
    "Diez Minutos": 1, "FlooxerNow": 3, "LOS40": 3, "Europa FM": 3, "Vertele": 2,
    "Espinof": 2, "3DJuegos": 2,
}

# Peso por defecto para fuentes no ponderadas. La validación de configuración lo avisa.
DEFAULT_SOURCE_WEIGHT = 0


def validate_configuration() -> list[str]:
    """
    Revisa incoherencias de configuración sin detener la ejecución.
    Sirve para detectar rápidamente cambios editoriales pendientes de revisar:
      - feeds duplicados por nombre;
      - feeds duplicados por URL;
      - feeds presentes en FEEDS sin peso en SOURCE_WEIGHTS.
    """
    warnings: list[str] = []

    feed_names = [name for name, _ in FEEDS]
    feed_urls = [url for _, url in FEEDS]

    duplicated_names = sorted(name for name, count in Counter(feed_names).items() if count > 1)
    duplicated_urls = sorted(url for url, count in Counter(feed_urls).items() if count > 1)
    feeds_without_weight = sorted(name for name in set(feed_names) if name not in SOURCE_WEIGHTS)

    if duplicated_names:
        warnings.append(
            "Feeds duplicados por nombre: " + ", ".join(duplicated_names)
        )

    if duplicated_urls:
        warnings.append(
            "Feeds duplicados por URL: " + ", ".join(duplicated_urls)
        )

    if feeds_without_weight:
        warnings.append(
            "Feeds sin peso en SOURCE_WEIGHTS: " + ", ".join(feeds_without_weight)
        )

    return warnings


# ─────────────────────────────────────────────
# 4. UTILIDADES DE TEXTO, FECHAS Y URLS
# ─────────────────────────────────────────────

def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def now_local() -> datetime:
    return now_utc().astimezone(LOCAL_TZ)


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# Extensiones que claramente no son imágenes de portada útiles (iconos, trackers de 1x1, etc.)
_IMAGE_URL_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.IGNORECASE)
_BAD_IMAGE_HINTS = ("1x1", "pixel", "spacer", "blank.gif", "favicon", "tracker")


def _is_usable_image_url(url: str) -> bool:
    if not url or not url.startswith(("http://", "https://")):
        return False
    lowered = url.lower()
    return not any(hint in lowered for hint in _BAD_IMAGE_HINTS)


def _best_from_media_list(items: Any) -> str:
    """media_content / media_thumbnail son listas de dicts con 'url' y a veces 'width'/'height'."""
    if not items:
        return ""

    candidates = []
    for item in items:
        url = ""
        if isinstance(item, dict):
            url = item.get("url", "")
        if url and _is_usable_image_url(url):
            try:
                width = int(item.get("width", 0) or 0)
            except (TypeError, ValueError):
                width = 0
            candidates.append((width, url))

    if not candidates:
        return ""

    # Preferimos la imagen más ancha disponible (suele ser la de mejor calidad).
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def extract_image_url(entry: Any, raw_summary_html: str = "") -> str:
    """
    Intenta extraer una imagen de portada del entry de feedparser, probando
    en orden las fuentes más fiables primero:
      1. media:content (MRSS) — El País, BBC, etc.
      2. media:thumbnail
      3. enclosures con type image/*
      4. links con rel="enclosure" y type image/*
      5. primer <img> dentro del HTML crudo del summary/content (Google News, blogs)
    Devuelve "" si no encuentra ninguna imagen utilizable.
    """
    try:
        media_content_url = _best_from_media_list(getattr(entry, "media_content", None) or entry.get("media_content"))
        if media_content_url:
            return media_content_url
    except Exception:
        pass

    try:
        media_thumb_url = _best_from_media_list(entry.get("media_thumbnail"))
        if media_thumb_url:
            return media_thumb_url
    except Exception:
        pass

    try:
        for enclosure in entry.get("enclosures", []) or []:
            url = enclosure.get("href") or enclosure.get("url", "")
            enclosure_type = (enclosure.get("type") or "").lower()
            if url and enclosure_type.startswith("image/") and _is_usable_image_url(url):
                return url
    except Exception:
        pass

    try:
        for link in entry.get("links", []) or []:
            link_type = (link.get("type") or "").lower()
            if link.get("rel") == "enclosure" and link_type.startswith("image/"):
                url = link.get("href", "")
                if url and _is_usable_image_url(url):
                    return url
    except Exception:
        pass

    # Último recurso: buscar un <img src="..."> en el HTML crudo del resumen/contenido.
    html_blobs = [raw_summary_html]
    try:
        for content_item in entry.get("content", []) or []:
            html_blobs.append(content_item.get("value", ""))
    except Exception:
        pass

    for blob in html_blobs:
        if not blob:
            continue
        match = _IMAGE_URL_RE.search(blob)
        if match and _is_usable_image_url(match.group(1)):
            return match.group(1)

    return ""


def normalize_text(text: str) -> str:
    """Minúsculas, sin tildes y con espacios normalizados."""
    text = strip_html(text)
    text = text.lower()
    text = unicodedata.normalize("NFD", text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def short_url(url: str, max_len: int = 70) -> str:
    try:
        parsed = urlparse(url)
        domain = parsed.netloc.replace("www.", "")
        path = parsed.path.rstrip("/")
        value = f"{domain}{path}"
        return value[: max_len - 1] + "…" if len(value) > max_len else value
    except Exception:
        return url[: max_len - 1] + "…" if len(url) > max_len else url


def canonical_url(url: str) -> str:
    """Normaliza URL para deduplicar."""
    if not url:
        return ""

    try:
        parsed = urlparse(url.strip())
        scheme = "https"
        netloc = parsed.netloc.lower().replace("www.", "")
        path = parsed.path.rstrip("/")

        # Eliminamos query/fragment para evitar duplicados por UTM.
        return urlunparse((scheme, netloc, path, "", "", ""))
    except Exception:
        return url.strip().lower()


def article_id(url: str, title: str) -> str:
    base = canonical_url(url) or normalize_text(title)
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]


def parse_entry_datetime(entry: Any) -> datetime | None:
    """Devuelve fecha UTC si existe."""
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc)
            except Exception:
                continue
    return None


def format_datetime_utc(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.astimezone(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")


def format_datetime_local(dt: datetime | None) -> str:
    if not dt:
        return ""
    return dt.astimezone(LOCAL_TZ).strftime("%d/%m/%Y %H:%M")


def is_recent(entry: Any) -> bool:
    dt = parse_entry_datetime(entry)

    if not dt:
        return INCLUDE_UNDATED_ARTICLES

    # Algunos medios envían fechas futuras por error: se admite solo una hora de margen.
    return timedelta(hours=-1) <= now_utc() - dt <= timedelta(hours=WINDOW_HOURS)


# ─────────────────────────────────────────────
# 5. FILTRADO, CLASIFICACIÓN Y SCORING
# ─────────────────────────────────────────────
#
# Cada artículo se clasifica por separado y después se agrupan los que cuentan la misma
# noticia. La puntuación es de la noticia, no del artículo:
#
#   repercusión  6 puntos por medio distinto que la publica (máximo 90)
#   gancho       5 por señal en los titulares (máximo 15)
#   cercanía     6 por tema joven en los titulares (máximo 18)
#   nombres      8 por persona con tirón en los titulares (máximo 16)
#   encaje       hasta 6 según lo claro que esté que pertenece a su sección
#   sección      ajuste fijo de CATEGORY_SCORE_BONUS
#   medio        peso del medio que da el titular
#   actualidad   hasta 4 por ser reciente
#   relleno      la puntuación baja a la mitad si es un tema poco llamativo o una entrevista
#                intemporal, por muchos medios que lo publiquen

# Solo se analiza el principio del resumen: algunos medios envían el texto completo y
# acumulaban coincidencias solo por ser más largos.
SUMMARY_CHARS = 300

# En caso de empate entre secciones gana la de número más alto.
CATEGORY_PRIORITY = {
    "IA Y TECNOLOGÍA": 9,
    "JÓVENES Y SOCIEDAD": 8,
    "FAMOSOS E INFLUENCERS": 7,
    "DEPORTES": 6,
    "SUCESOS": 5,
    "POLÍTICA": 4,
    "SALUD Y CIENCIA": 3,
    "MÚSICA, SERIES Y GAMING": 2,
    "MUNDO": 1,
}

CATEGORY_SCORE_BONUS = {
    "IA Y TECNOLOGÍA": 6,
    "JÓVENES Y SOCIEDAD": 6,
    "FAMOSOS E INFLUENCERS": 5,
    "SALUD Y CIENCIA": 4,
    "SUCESOS": 4,
    "DEPORTES": 4,
    "MÚSICA, SERIES Y GAMING": 4,
    "POLÍTICA": 3,
    "MUNDO": 3,
}


@lru_cache(maxsize=None)
@lru_cache(maxsize=None)
def term_pattern(term: str) -> re.Pattern[str]:
    """
    Palabra o frase completa, con plural opcional; el asterisco admite cualquier final.
    Antes se buscaba el texto en cualquier posición y "mar" saltaba con "marca" o "tomar".
    """
    cuerpo = "[a-z0-9]*".join(re.escape(p) for p in normalize_text(term).split("*"))
    plural = "" if term.endswith("*") else "(?:s|es)?"
    return re.compile(rf"(?<![a-z0-9]){cuerpo}{plural}(?![a-z0-9])")


def find_matches(text_norm: str, terms: list[str]) -> list[str]:
    return [term for term in terms if term_pattern(term).search(text_norm)]


def clean_title(title: str) -> str:
    """Quita el ' - Medio' que añade Google News al final del titular."""
    return re.sub(r"\s+-\s+[^-]{2,40}$", "", title).strip() or title


def is_excluded(title_norm: str, url: str) -> bool:
    terms = find_matches(title_norm, EXCLUDE_TERMS)
    if terms:
        with _EXCLUDED_LOCK:
            EXCLUDED_HITS.update(terms)
    return bool(terms or re.search(EXCLUDE_URL, urlparse(url).path.lower()))


def classify_article(
    source_name: str, title: str, summary: str, url: str
) -> tuple[str, int, list[str]]:
    """
    Devuelve (sección, puntos, keywords). Un término fuerte vale 3 y uno de apoyo 1; en el
    titular valen el doble. La sección del medio o de la dirección suma 4.
    Con menos de 3 puntos el artículo se queda sin sección ("").
    """
    title_norm = normalize_text(title)
    summary_norm = normalize_text(summary[:SUMMARY_CHARS])
    path = urlparse(url).path.lower()

    pistas = {FEED_SECTION.get(source_name, "")}
    pistas |= {seccion for patron, seccion in URL_SECTION if re.search(patron, path)}

    best: tuple[str, int, list[str]] = ("", 0, [])
    for category, grupos in CATEGORIES.items():
        puntos = 4 if category in pistas else 0
        hits: list[str] = []
        for grupo, valor in (("fuertes", 3), ("apoyo", 1)):
            en_titulo = find_matches(title_norm, grupos[grupo])
            en_resumen = [
                t for t in find_matches(summary_norm, grupos[grupo]) if t not in en_titulo
            ]
            puntos += valor * (2 * len(en_titulo) + len(en_resumen))
            hits += en_titulo + en_resumen

        if puntos >= 3 and (puntos, CATEGORY_PRIORITY.get(category, 0)) > (
            best[1], CATEGORY_PRIORITY.get(best[0], 0)
        ):
            best = (category, puntos, hits)

    return best


def editorial_risk_level(category: str, sensitive: list[str]) -> str:
    """Orienta la revisión humana; no bloquea ninguna noticia."""
    delicada = category in {"SUCESOS", "POLÍTICA", "MUNDO", "SALUD Y CIENCIA"}
    if sensitive and delicada:
        return "alto"
    return "medio" if sensitive or delicada else "bajo"


def recommended_format(category: str, score: int, risk: str) -> str:
    """Formato sugerido para trabajar la noticia. No publica nada."""
    if risk == "alto":
        return "Revisión humana"
    if category in {"IA Y TECNOLOGÍA", "SALUD Y CIENCIA", "POLÍTICA", "JÓVENES Y SOCIEDAD"}:
        return "Carrusel explicativo"
    if category in {"FAMOSOS E INFLUENCERS", "MÚSICA, SERIES Y GAMING", "DEPORTES"}:
        return "Reel"
    return "Post individual" if score >= 40 else "5 cosas de hoy"


def build_article(source_name: str, entry: Any) -> dict[str, Any] | None:
    title = strip_html(entry.get("title", "")).strip()
    url = entry.get("link", "").strip()
    raw_summary_html = entry.get("summary", "") or entry.get("description", "")
    summary = strip_html(raw_summary_html)

    # Google News añade el medio al titular y, como resumen, repite el titular.
    if "news.google.com" in url:
        title = clean_title(title)
        summary = ""

    if not title or not url or is_excluded(normalize_text(title), url):
        return None

    category, category_points, category_keywords = classify_article(
        source_name, title, summary, url
    )
    published_dt = parse_entry_datetime(entry)

    return {
        "id": article_id(url, title),
        "title": title,
        "url": url,
        "url_short": short_url(url),
        "image": extract_image_url(entry, raw_summary_html),
        "source": source_name,
        "published": format_datetime_utc(published_dt),
        "published_local": format_datetime_local(published_dt),
        "published_iso": published_dt.isoformat() if published_dt else "",
        "category": category,
        "category_points": category_points,
        "category_keywords": category_keywords[:12],
        "summary": summary[:500],
    }


# ── Agrupación de artículos en noticias ─────────────────────────────────────

SIMILARITY_THRESHOLD = 0.30     # parecido mínimo para juntar dos artículos en la misma noticia
REPEATED_THRESHOLD = 0.55       # a partir de aquí, un artículo repite otro y no aporta nada nuevo
MAX_VERSIONS = 5                # versiones distintas que se muestran en el desglose

STOPWORDS = set("""
a al ante como con contra cual cuando de del desde donde dos e el ella en entre era es esta estan
estas este esto estos fue ha han hasta hay la las le les lo los mas me mi muy ni no nos o para pero
por porque que quien se ser si sin sobre son su sus tambien te tiene tras tres tu un una uno unos y
ya asi hoy ayer ahora anos ano dia dias vez nuevo nueva primer primera gran puede hace parte
ultima hora directo video fotos claves
""".split())


def outlet_name(source_name: str) -> str:
    return next((m for m in MEDIOS_AGRUPADOS if source_name.startswith(m)), source_name)


def _word_vectors(texts: list[str]) -> list[dict[str, float]]:
    """TF-IDF normalizado; las palabras se recortan como raíz aproximada."""
    docs = []
    for text in texts:
        words = re.findall(r"[a-z0-9]+", normalize_text(text))
        docs.append({w[:6] for w in words if w not in STOPWORDS and (len(w) > 2 or w.isdigit())})

    frequency = Counter(w for doc in docs for w in doc)
    vectors = []
    for doc in docs:
        vector = {w: math.log(len(docs) / frequency[w]) + 0.1 for w in doc}
        norm = math.sqrt(sum(x * x for x in vector.values())) or 1.0
        vectors.append({w: x / norm for w, x in vector.items()})
    return vectors


def add_text_vectors(articles: list[dict[str, Any]]) -> None:
    """Guarda en cada artículo el vector de su titular y el de titular + resumen."""
    titles = _word_vectors([a["title"] for a in articles])
    full = _word_vectors([f"{a['title']} {a['summary']}" for a in articles])
    for article, title_vector, full_vector in zip(articles, titles, full):
        article["_vt"], article["_vc"] = title_vector, full_vector


def text_similarity(a: dict[str, Any], b: dict[str, Any]) -> float:
    """
    Parecido entre dos artículos, de 0 a 1. Compara titular y resumen; si a uno de los dos
    le falta el resumen (pasa con todo lo que llega por Google News), solo los titulares,
    para no separarlos por eso. Exige al menos dos palabras en común.
    """
    key = "_vc" if a["summary"] and b["summary"] else "_vt"
    va, vb = a[key], b[key]
    common = va.keys() & vb.keys()
    return sum(va[w] * vb[w] for w in common) if len(common) >= 2 else 0.0


def cluster_articles(articles: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """
    Agrupa los artículos que cuentan la misma noticia. Une los pares más parecidos primero
    y exige parecido medio con todo el grupo, para no encadenar noticias distintas.
    """
    add_text_vectors(articles)
    index: dict[str, list[int]] = {}
    for i, article in enumerate(articles):
        for word in article["_vc"].keys() | article["_vt"].keys():
            index.setdefault(word, []).append(i)

    cache: dict[tuple[int, int], float] = {}

    def similarity(i: int, j: int) -> float:
        key = (i, j) if i < j else (j, i)
        if key not in cache:
            cache[key] = text_similarity(articles[i], articles[j])
        return cache[key]

    # Solo se comparan los artículos que comparten alguna palabra poco común.
    pairs = []
    for i, article in enumerate(articles):
        candidates = {
            j for word in article["_vc"].keys() | article["_vt"].keys()
            if len(index[word]) <= 250 for j in index[word] if j < i
        }
        pairs += [(v, i, j) for j in candidates if (v := similarity(i, j)) >= SIMILARITY_THRESHOLD]

    group_of = {i: [i] for i in range(len(articles))}
    for _, i, j in sorted(pairs, reverse=True):
        a, b = group_of[i], group_of[j]
        if a is b:
            continue
        mean = sum(similarity(x, y) for x in a for y in b) / (len(a) * len(b))
        if mean >= SIMILARITY_THRESHOLD * 0.8:
            a.extend(b)
            for x in b:
                group_of[x] = a

    groups = {id(group): group for group in group_of.values()}
    return [[articles[i] for i in group] for group in groups.values()]


def build_versions(main_article: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, list]:
    """
    Desglose de una noticia: las versiones que aportan algo distinto (otro titular, otra
    imagen, otro enfoque) y los medios que la publican casi igual. Un artículo es repetido
    si tiene el mismo titular o se parece más de REPEATED_THRESHOLD a una versión ya elegida.
    """
    shown = [main_article]
    versions, repeated, more = [], [], []
    for article in sorted(others, key=lambda a: a["published_iso"] or "9999"):
        link = {"name": outlet_name(article["source"]), "feed": article["source"],
                "title": article["title"], "url": article["url"]}
        same_title = any(normalize_text(article["title"]) == normalize_text(v["title"]) for v in shown)
        best = max(text_similarity(article, v) for v in shown)
        if same_title or best > REPEATED_THRESHOLD:
            repeated.append(link)
        elif len(versions) < MAX_VERSIONS:
            shown.append(article)
            versions.append({
                **link,
                "image": article["image"],
                "summary": article["summary"],
                "published_iso": article["published_iso"],
                "published_local": article["published_local"],
                "similarity": round(100 * text_similarity(article, main_article)),
            })
        else:
            more.append(link)
    return {"versions": versions, "repeated_in": repeated, "more_outlets": more}


def build_story(group: list[dict[str, Any]]) -> dict[str, Any]:
    """Convierte un grupo de artículos en una noticia puntuada, con un titular principal."""
    # Titular principal: con resumen propio, parecido a los demás titulares del grupo (para
    # que cuente la noticia y no una reacción) y, a igualdad, del medio de más peso.
    words = {id(a): set(re.findall(r"[a-z0-9]{3,}", normalize_text(a["title"]))) for a in group}
    common = Counter(w for ws in words.values() for w in ws if w not in STOPWORDS)

    def headline_key(article: dict[str, Any]) -> tuple[bool, float]:
        own = [w for w in words[id(article)] if w not in STOPWORDS]
        typical = sum(common[w] for w in own) / (len(group) * math.sqrt(len(own) or 1))
        weight = SOURCE_WEIGHTS.get(article["source"], DEFAULT_SOURCE_WEIGHT)
        return bool(article["summary"]), typical + weight / 20

    ordered = sorted(group, key=headline_key, reverse=True)
    by_outlet: dict[str, dict[str, Any]] = {}
    for article in ordered:
        by_outlet.setdefault(outlet_name(article["source"]), article)
    main_article = ordered[0]
    outlets = len(by_outlet)

    # Sección: la que suma más puntos entre todos los artículos del grupo.
    votes: Counter = Counter()
    for article in group:
        if article["category"]:
            votes[article["category"]] += article["category_points"]
    category = max(votes, key=lambda c: (votes[c], CATEGORY_PRIORITY.get(c, 0))) if votes else ""
    if sum(a["category"] == category for a in group) * 3 < len(group):
        category = ""
    if not category and outlets >= FALLBACK_MIN_OUTLETS:
        category = FALLBACK_CATEGORY

    titles = normalize_text(" . ".join(a["title"] for a in by_outlet.values()))
    hooks = find_matches(titles, HOOK_TERMS)
    youth = find_matches(titles, YOUTH_TERMS)
    people = find_matches(titles, PEOPLE_TERMS)

    score = (
        min(6 * outlets, 90)
        + min(5 * len(hooks), 15)
        + min(6 * len(youth), 18)
        + min(8 * len(people), 16)
        + min(max(a["category_points"] for a in group) // 3, 6)
        + CATEGORY_SCORE_BONUS.get(category, 0)
        + SOURCE_WEIGHTS.get(main_article["source"], DEFAULT_SOURCE_WEIGHT)
    )
    if find_matches(normalize_text(main_article["title"]), DULL_TERMS) or (
        EXPERT_QUOTE_RE.search(main_article["title"])
    ):
        score //= 2
    if main_article["published_iso"]:
        age = now_utc() - datetime.fromisoformat(main_article["published_iso"])
        score += 4 if age <= timedelta(hours=6) else 2

    keywords = list(dict.fromkeys(
        people + youth + hooks
        + [k for a in by_outlet.values() if a["category"] == category
           for k in a["category_keywords"]]
    ))
    # El aviso de noticias sensibles se quitó (21/12/2026): no aportaba. Los campos se
    # mantienen vacíos para que las versiones anteriores de la app sigan funcionando.
    sensitive: list[str] = []
    risk = "bajo"

    story = {k: v for k, v in main_article.items() if k != "category_points" and not k.startswith("_")}
    story.update({
        "category": category,
        "score": score,
        "num_outlets": outlets,
        "other_sources": [
            {"name": name, "feed": a["source"], "title": a["title"], "url": a["url"]}
            for name, a in by_outlet.items() if a is not main_article
        ],
        **build_versions(main_article, [a for a in by_outlet.values() if a is not main_article]),
        "first_outlet": outlet_name(min(by_outlet.values(), key=lambda a: a["published_iso"] or "9999")["source"]),
        "image": main_article["image"] or next((a["image"] for a in ordered if a["image"]), ""),
        "matched_keywords": [k.replace("*", "") for k in keywords[:12]],
        "is_sensitive": bool(sensitive),
        "sensitive_terms": [k.replace("*", "") for k in sensitive[:10]],
        "editorial_risk": risk,
        "needs_human_review": risk != "bajo",
        "recommended_format": recommended_format(category, score, risk),
    })
    return story


def build_stories(
    articles: list[dict[str, Any]],
    trends: list[dict[str, Any]] | None = None,
    trends_out: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """
    Agrupa, puntúa y ordena. Descarta lo que no tiene sección o no llega a MIN_SCORE.
    Si se pasan tendencias de Google, suben las noticias que coinciden con ellas y en
    trends_out quedan las tendencias con las noticias de la portada en que aparecen.
    """
    unique: dict[str, dict[str, Any]] = {}
    for article in articles:
        unique.setdefault(canonical_url(article["url"]), article)

    stories = [build_story(group) for group in cluster_articles(list(unique.values()))]
    matched = apply_trends(stories, trends or [])
    stories = [s for s in stories if s["category"] and s["score"] >= MIN_SCORE]
    stories.sort(key=lambda s: (s["score"], s["published_iso"]), reverse=True)
    stories = stories[:MAX_TOTAL_ARTICLES]
    if trends_out is not None:
        kept = {s["id"] for s in stories}
        trends_out.extend({**t, "story_ids": [i for i in t["story_ids"] if i in kept]} for t in matched)
    return stories


# ─────────────────────────────────────────────
# 6. FETCH RSS
# ─────────────────────────────────────────────

# Caracteres de control no válidos en XML 1.0 (causan "not well-formed (invalid token)").
_INVALID_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

# Etiquetas de cierre de raíz habituales en feeds RSS/Atom/RDF.
_ROOT_CLOSING_TAGS = ("</rss>", "</feed>", "</rdf:RDF>")


def _build_ssl_context() -> ssl.SSLContext:
    """
    Confía en los certificados del sistema y, además, en los de certifi. Los del sistema
    hacen falta en la red de la empresa, que a veces firma las conexiones con su propio
    certificado; los de certifi, en la app de macOS, que no encuentra los del sistema.
    """
    context = ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(cafile=certifi.where())
    except Exception:
        pass
    return context


_SSL_CONTEXT = _build_ssl_context()


# Google News responde con error 429 si recibe muchas peticiones a la vez.
_GOOGLE_SLOTS = threading.Semaphore(3)


def _open_url(url: str, timeout: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout, context=_SSL_CONTEXT) as response:
        return response.read()


def _download_raw_bytes(url: str, timeout: int = FEED_TIMEOUT_SECONDS) -> bytes:
    """Descarga el feed como bytes crudos, sin pasar por el opener interno de feedparser."""
    if "news.google.com" not in url:
        return _open_url(url, timeout)

    with _GOOGLE_SLOTS:
        try:
            return _open_url(url, timeout)
        except HTTPError as exc:
            if exc.code != 429:
                raise
            time.sleep(5)
            return _open_url(url, timeout)


def _sanitize_xml_bytes(raw: bytes) -> str:
    """
    Decodifica los bytes de forma tolerante y elimina caracteres de control
    inválidos en XML. Esto evita el típico mismatch "declared as us-ascii,
    but parsed as utf-8" y muchos errores "not well-formed (invalid token)".
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")

    # Quita BOM si aparece a mitad de cadena tras decodificar mal.
    text = text.lstrip("\ufeff")
    return _INVALID_XML_CHARS.sub("", text)


def _truncate_after_root(text: str) -> str | None:
    """
    Corrige el error "junk after document element": recorta el documento
    justo después de la etiqueta de cierre de la raíz, descartando cualquier
    contenido sobrante (HTML de error, texto extra, etc.) que el servidor
    haya añadido a continuación.
    """
    for closing_tag in _ROOT_CLOSING_TAGS:
        idx = text.rfind(closing_tag)
        if idx != -1:
            return text[: idx + len(closing_tag)]
    return None


def _parse_with_recovery(name: str, raw: bytes) -> tuple[Any, str | None]:
    """
    Intenta parsear el feed en varias pasadas, de menos a más agresiva:
      1. Bytes originales (deja que feedparser detecte la codificación).
      2. Texto saneado (sin caracteres de control inválidos).
      3. Texto saneado y truncado tras la etiqueta raíz (corrige "junk after
         document element").
    Devuelve el primer resultado con entries, o el último intento si ninguno
    tuvo éxito.
    """
    feed = feedparser.parse(raw)
    if feed.entries:
        return feed, (f"Feed con incidencias de parseo: {feed.bozo_exception}" if feed.bozo else None)

    sanitized = _sanitize_xml_bytes(raw)
    feed = feedparser.parse(sanitized)
    if feed.entries:
        return feed, f"Feed saneado (caracteres de control inválidos) — revisar fuente: {name}"

    truncated = _truncate_after_root(sanitized)
    if truncated is not None:
        feed = feedparser.parse(truncated)
        if feed.entries:
            return feed, f"Feed truncado tras la raíz (contenido sobrante del servidor) — revisar fuente: {name}"

    # Ningún intento recuperó entradas: devolvemos el último resultado tal cual.
    error = f"Error al parsear el feed: {feed.bozo_exception}" if feed.bozo else None
    return feed, error


def fetch_feed(name: str, url: str) -> tuple[list[dict[str, Any]], str | None]:
    """
    Descarga y parsea un feed RSS.
    Devuelve:
      (artículos, error)
    """
    try:
        try:
            raw = _download_raw_bytes(url)
        except (URLError, socket.timeout, OSError) as exc:
            # Si la descarga manual falla (DNS, timeout, TLS...), recurrimos
            # al mecanismo interno de feedparser como último recurso.
            feed = feedparser.parse(url, request_headers={"User-Agent": USER_AGENT})
            if not feed.entries:
                return [], f"Error de descarga: {exc}"
            raw = None

        if raw is not None:
            feed, parse_error = _parse_with_recovery(name, raw)
        else:
            parse_error = f"Feed con incidencias de parseo: {feed.bozo_exception}" if feed.bozo else None

        if feed.bozo and not feed.entries:
            return [], parse_error or f"Error al parsear el feed: {feed.bozo_exception}"

        articles = []

        for entry in feed.entries:
            if not is_recent(entry):
                continue

            article = build_article(name, entry)

            if article:
                articles.append(article)

            if len(articles) >= MAX_ARTICLES_PER_SOURCE:
                break

        return articles, parse_error

    except Exception as exc:
        return [], str(exc)


# ─────────────────────────────────────────────
# 7. RESÚMENES POR FUENTE Y SECCIÓN
# ─────────────────────────────────────────────

def group_articles_by_source(
    source_results: list[dict[str, Any]],
    kept_articles: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    kept_ids = {a["id"] for a in kept_articles}

    output_sources = []

    for source in source_results:
        filtered_articles = [
            article
            for article in source["articles"]
            if article["id"] in kept_ids
        ]

        output_sources.append({
            "name": source["name"],
            "url": source["url"],
            "articles": filtered_articles,
            "count": len(filtered_articles),
            "error": source["error"],
        })

    return output_sources


def build_category_summary(articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}

    for article in articles:
        category = article.get("category") or "OTRAS"
        counts[category] = counts.get(category, 0) + 1

    return [
        {"name": category, "count": count}
        for category, count in sorted(counts.items(), key=lambda item: item[1], reverse=True)
    ]


def build_source_summary(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "name": source["name"],
            "count": source["count"],
            "error": source["error"],
        }
        for source in sorted(sources, key=lambda item: item["count"], reverse=True)
    ]


# ─────────────────────────────────────────────
# 8. EJECUCIÓN (CLI y app de escritorio)
# ─────────────────────────────────────────────
# run_digest() es la función que usa la app de escritorio: descarga las
# fuentes en paralelo e informa del progreso mediante un callback, sin
# imprimir nada. main() la envuelve para seguir funcionando en terminal y
# en GitHub Actions exactamente igual que antes.

MAX_PARALLEL_FEEDS = 12

ProgressCallback = Callable[[dict[str, Any]], None]


def build_digest_output(
    source_results: list[dict[str, Any]],
    all_articles: list[dict[str, Any]],
    trends: list[dict[str, Any]] | None = None,
    trends_error: str | None = None,
) -> dict[str, Any]:
    trend_list: list[dict[str, Any]] = []
    stories = build_stories(all_articles, trends, trend_list)
    output_sources = group_articles_by_source(source_results, stories)

    generated_utc = now_utc()
    generated_local = generated_utc.astimezone(LOCAL_TZ)

    return {
        "project": PROJECT_NAME,
        "generated_at": generated_utc.isoformat(),
        "generated_at_local": generated_local.isoformat(),
        "date": generated_local.strftime("%d/%m/%Y"),
        "timezone": "Europe/Madrid",
        "window_hours": WINDOW_HOURS,
        "total_feeds": len(FEEDS),
        "total_articles_raw": len(all_articles),
        "total_articles": len(stories),
        "sources_with_errors": sum(1 for source in output_sources if source["error"]),
        "categories": build_category_summary(stories),
        "source_summary": build_source_summary(output_sources),
        "articles": stories,
        "sources": output_sources,
        "config_status": CONFIG_STATUS,
        "trends": trend_list,
        "trends_countries": TRENDS_COUNTRIES,
        "trends_error": trends_error,
        "keyword_hits": keyword_hits(all_articles),
    }


def write_json_atomic(path: str | os.PathLike[str], data: dict[str, Any]) -> None:
    """Escribe en un temporal y lo renombra: nunca deja un digest.json a medias."""
    path = os.fspath(path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".digest-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def run_digest(
    output_path: str | os.PathLike[str] | None = OUTPUT_FILE,
    progress: ProgressCallback | None = None,
    max_workers: int = MAX_PARALLEL_FEEDS,
) -> dict[str, Any]:
    """
    Descarga todas las fuentes en paralelo, genera el digest y (opcionalmente)
    lo guarda en output_path.

    progress recibe eventos dict con "type":
      start        {total}
      feed_start   {index, name}
      feed_done    {index, name, count, error, done, total, articles_so_far}
      processing   {}
      done         {total_articles, sources_with_errors, output_path}
    """
    def emit(event: dict[str, Any]) -> None:
        if progress:
            try:
                progress(event)
            except Exception:
                pass  # un fallo de la interfaz nunca debe parar la descarga

    load_config()                 # por si se ha cambiado desde la app
    with _EXCLUDED_LOCK:
        EXCLUDED_HITS.clear()
    total = len(FEEDS)
    emit({"type": "start", "total": total})

    results: list[dict[str, Any] | None] = [None] * total
    done = 0
    articles_so_far = 0
    lock = threading.Lock()

    def worker(index: int, name: str, url: str) -> None:
        nonlocal done, articles_so_far
        emit({"type": "feed_start", "index": index, "name": name})
        articles, error = fetch_feed(name, url)
        results[index] = {"name": name, "url": url, "articles": articles, "error": error}
        with lock:
            done += 1
            articles_so_far += len(articles)
            snapshot = {"done": done, "articles_so_far": articles_so_far}
        emit({
            "type": "feed_done",
            "index": index,
            "name": name,
            "count": len(articles),
            "error": error,
            "total": total,
            **snapshot,
        })

    workers = max(1, min(max_workers, total))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="feed") as pool:
        trends_future = pool.submit(fetch_trends) if TRENDS_ENABLED else None
        futures = [pool.submit(worker, i, name, url) for i, (name, url) in enumerate(FEEDS)]
        for future in as_completed(futures):
            future.result()
        fresh_trends, trends_error = trends_future.result() if trends_future else ([], None)

    emit({"type": "processing"})

    # Se conserva el orden original de FEEDS para que el resultado sea estable.
    source_results = [r for r in results if r is not None]
    all_articles = [a for r in source_results for a in r["articles"]]
    trends = fresh_trends
    if TRENDS_ENABLED and output_path:
        try:
            trends = update_trends_history(os.path.dirname(os.path.abspath(output_path)), fresh_trends)
        except Exception as exc:  # noqa: BLE001
            trends_error = trends_error or f"No se pudo guardar el historial de tendencias: {exc}"
    output = build_digest_output(source_results, all_articles, trends, trends_error)

    if output_path:
        write_json_atomic(output_path, output)

    emit({
        "type": "done",
        "total_articles": output["total_articles"],
        "sources_with_errors": output["sources_with_errors"],
        "output_path": os.fspath(output_path) if output_path else None,
    })
    return output



# ─────────────────────────────────────────────
# 9. CONFIGURACIÓN EDITABLE DESDE LA APP
# ─────────────────────────────────────────────
# Las palabras clave y los medios se pueden cambiar desde la app sin tocar este archivo.
# Los cambios se guardan en configuracion_digest.json, junto a este archivo. Si ese archivo
# falta o tiene un error, se usa la configuración original escrita arriba, así que un
# cambio mal hecho nunca deja el digest sin funcionar. Antes de cada cambio se guarda una
# copia en copias_seguridad/configuracion.

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "configuracion_digest.json")
CONFIG_BACKUP_DIR = os.path.join(BASE_DIR, "copias_seguridad", "configuracion")
MAX_CONFIG_BACKUPS = 30

# Listas de palabras generales (además de las de cada sección), con su nombre visible.
TERM_LISTS = {
    "gancho": ("Gancho (suben puntos)", "HOOK_TERMS"),
    "jovenes": ("Temas jóvenes (suben puntos)", "YOUTH_TERMS"),
    "famosos": ("Famosos con tirón (suben puntos)", "PEOPLE_TERMS"),
    "aburridos": ("Temas poco llamativos (bajan puntos)", "DULL_TERMS"),
    "excluir": ("Excluir siempre (se descartan)", "EXCLUDE_TERMS"),
}

CONFIG_STATUS = "original"      # "original", "personalizada" o el error que impidió cargarla
EXCLUDED_HITS: Counter = Counter()
_EXCLUDED_LOCK = threading.Lock()


def current_config() -> dict[str, Any]:
    """La configuración que se está usando, en el formato del archivo."""
    return {
        "version": 1,
        "secciones": {
            name: {"fuertes": list(g["fuertes"]), "apoyo": list(g["apoyo"]),
                   "extra": CATEGORY_SCORE_BONUS.get(name, 0)}
            for name, g in CATEGORIES.items()
        },
        "listas": {key: list(globals()[var]) for key, (_, var) in TERM_LISTS.items()},
        "medios": [
            {"nombre": name, "url": url, "seccion": FEED_SECTION.get(name, ""),
             "peso": SOURCE_WEIGHTS.get(name, DEFAULT_SOURCE_WEIGHT)}
            for name, url in FEEDS
        ],
    }


DEFAULT_CONFIG = current_config()


def _clean_terms(terms: Any) -> list[str]:
    if not isinstance(terms, list):
        raise ValueError("una lista de palabras no tiene el formato correcto")
    seen, out = set(), []
    for term in terms:
        term = re.sub(r"\s+", " ", str(term)).strip().lower()
        if term and normalize_text(term) not in seen:
            seen.add(normalize_text(term))
            out.append(term)
    return out


def validate_config(config: Any) -> tuple[dict[str, Any] | None, list[str]]:
    """Comprueba una configuración y la devuelve limpia, o los errores que la impiden."""
    errors: list[str] = []
    if not isinstance(config, dict):
        return None, ["La configuración no tiene el formato correcto."]
    clean: dict[str, Any] = {"version": 1, "secciones": {}, "listas": {}, "medios": []}

    # Las secciones se pueden añadir, quitar y renombrar desde la app.
    secciones = config.get("secciones")
    if not isinstance(secciones, dict) or not secciones:
        errors.append("Tiene que haber al menos una sección.")
        secciones = {}
    for raw_name, grupos in secciones.items():
        name = re.sub(r"\s+", " ", str(raw_name)).strip().upper()
        if not name or len(name) > 40:
            errors.append("Cada sección necesita un nombre de 40 letras como máximo.")
            continue
        if normalize_text(name) == normalize_text(FALLBACK_CATEGORY):
            errors.append(f"«{FALLBACK_CATEGORY}» ya la usa el digest para lo que publican muchos medios.")
            continue
        if any(normalize_text(name) == normalize_text(n) for n in clean["secciones"]):
            errors.append(f"La sección {name} está repetida.")
            continue
        try:
            fuertes, apoyo = _clean_terms(grupos.get("fuertes", [])), _clean_terms(grupos.get("apoyo", []))
            extra = max(0, min(10, int(grupos.get("extra", CATEGORY_SCORE_BONUS_ORIGINAL.get(name, 3)))))
        except (ValueError, AttributeError, TypeError):
            errors.append(f"La sección {name} no tiene el formato correcto.")
            continue
        if not fuertes:
            errors.append(f"La sección {name} necesita al menos una palabra fuerte.")
        clean["secciones"][name] = {"fuertes": fuertes, "apoyo": apoyo, "extra": extra}

    listas = config.get("listas") or {}
    for key in TERM_LISTS:
        try:
            clean["listas"][key] = _clean_terms(listas.get(key, DEFAULT_CONFIG["listas"][key]))
        except ValueError:
            errors.append(f"La lista «{TERM_LISTS[key][0]}» no tiene el formato correcto.")

    for terms in [*clean["listas"].values(), *(g[k] for g in clean["secciones"].values() for k in ("fuertes", "apoyo"))]:
        for term in terms:
            if not normalize_text(term.replace("*", "")):
                errors.append(f"«{term}» no es una palabra válida.")

    medios = config.get("medios")
    if not isinstance(medios, list) or not medios:
        errors.append("Tiene que haber al menos un medio.")
        medios = []
    names, urls = set(), set()
    for medio in medios:
        if not isinstance(medio, dict):
            errors.append("Un medio no tiene el formato correcto.")
            continue
        name = re.sub(r"\s+", " ", str(medio.get("nombre", ""))).strip()
        url = str(medio.get("url", "")).strip()
        seccion = str(medio.get("seccion") or "")
        try:
            peso = int(medio.get("peso", DEFAULT_SOURCE_WEIGHT))
        except (TypeError, ValueError):
            peso = DEFAULT_SOURCE_WEIGHT
        if not name:
            errors.append("Hay un medio sin nombre.")
        elif name.lower() in names:
            errors.append(f"El medio «{name}» está repetido.")
        if urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc:
            errors.append(f"La dirección de «{name or 'un medio'}» no es válida.")
        elif url in urls:
            errors.append(f"La dirección de «{name}» ya la usa otro medio.")
        if seccion and seccion not in clean["secciones"]:
            seccion = ""
        names.add(name.lower())
        urls.add(url)
        clean["medios"].append({"nombre": name, "url": url, "seccion": seccion,
                                "peso": max(0, min(5, peso))})
    return (None if errors else clean), errors


def apply_config(config: dict[str, Any]) -> None:
    """Pone en uso una configuración ya validada."""
    global FEEDS, KEYWORDS
    CATEGORIES.clear()
    CATEGORIES.update({n: {"fuertes": g["fuertes"], "apoyo": g["apoyo"]} for n, g in config["secciones"].items()})
    CATEGORY_SCORE_BONUS.clear()
    CATEGORY_SCORE_BONUS.update({n: g.get("extra", 0) for n, g in config["secciones"].items()})
    CATEGORY_PRIORITY.clear()       # en empates gana la de prioridad más alta; las nuevas, las últimas
    CATEGORY_PRIORITY.update({n: CATEGORY_PRIORITY_ORIGINAL.get(n, 0) for n in config["secciones"]})
    for key, (_, var) in TERM_LISTS.items():
        globals()[var][:] = config["listas"][key]
    FEEDS = [(m["nombre"], m["url"]) for m in config["medios"]]
    FEED_SECTION.clear()
    FEED_SECTION.update({m["nombre"]: m["seccion"] for m in config["medios"] if m["seccion"]})
    SOURCE_WEIGHTS.clear()
    SOURCE_WEIGHTS.update({m["nombre"]: m["peso"] for m in config["medios"]})
    KEYWORDS = sorted(
        {t for grupos in CATEGORIES.values() for terms in grupos.values() for t in terms}
        | set(HOOK_TERMS) | set(YOUTH_TERMS) | set(PEOPLE_TERMS)
    )


def load_config() -> str:
    """Lee configuracion_digest.json si existe; si falla, vuelve a la original."""
    global CONFIG_STATUS
    if not os.path.exists(CONFIG_PATH):
        apply_config(DEFAULT_CONFIG)
        CONFIG_STATUS = "original"
        return CONFIG_STATUS
    try:
        with open(CONFIG_PATH, encoding="utf-8") as file:
            clean, errors = validate_config(json.load(file))
        if errors:
            raise ValueError(" ".join(errors[:3]))
        apply_config(clean)
        CONFIG_STATUS = "personalizada"
    except Exception as exc:  # noqa: BLE001  (un error aquí nunca debe parar el digest)
        apply_config(DEFAULT_CONFIG)
        CONFIG_STATUS = f"El archivo de configuración tiene un error y se usa la original: {exc}"
    return CONFIG_STATUS


def _backup_config() -> str | None:
    """Copia el archivo de configuración actual antes de cambiarlo. Guarda las últimas 30."""
    if not os.path.exists(CONFIG_PATH):
        return None
    os.makedirs(CONFIG_BACKUP_DIR, exist_ok=True)
    stamp, n = now_local().strftime("%Y-%m-%d_%H%M%S"), 1
    name = stamp + ".json"
    while os.path.exists(os.path.join(CONFIG_BACKUP_DIR, name)):
        n += 1
        name = f"{stamp}_{n}.json"
    with open(CONFIG_PATH, "rb") as src, open(os.path.join(CONFIG_BACKUP_DIR, name), "wb") as dst:
        dst.write(src.read())
    backups = sorted(f for f in os.listdir(CONFIG_BACKUP_DIR) if f.endswith(".json"))
    for old in backups[:-MAX_CONFIG_BACKUPS]:
        os.remove(os.path.join(CONFIG_BACKUP_DIR, old))
    return name


def save_config(config: Any) -> dict[str, Any]:
    clean, errors = validate_config(config)
    if errors:
        return {"ok": False, "errors": errors}
    backup = _backup_config()
    write_json_atomic(CONFIG_PATH, clean)
    load_config()
    return {"ok": True, "backup": backup, "status": CONFIG_STATUS}


def reset_config() -> dict[str, Any]:
    """Vuelve a la configuración original. La personalizada queda en las copias."""
    backup = _backup_config()
    if os.path.exists(CONFIG_PATH):
        os.remove(CONFIG_PATH)
    load_config()
    return {"ok": True, "backup": backup, "status": CONFIG_STATUS}


def list_config_backups() -> list[str]:
    if not os.path.isdir(CONFIG_BACKUP_DIR):
        return []
    return sorted((f for f in os.listdir(CONFIG_BACKUP_DIR) if f.endswith(".json")), reverse=True)


def restore_config_backup(name: str) -> dict[str, Any]:
    if name not in list_config_backups():
        return {"ok": False, "errors": ["Esa copia no existe."]}
    try:
        with open(os.path.join(CONFIG_BACKUP_DIR, name), encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return {"ok": False, "errors": ["Esa copia está dañada y no se puede usar."]}
    return save_config(data)


def config_payload() -> dict[str, Any]:
    """Todo lo que necesita la pestaña de configuración de la app."""
    return {
        "config": current_config(),
        "status": CONFIG_STATUS,
        "listas": {key: label for key, (label, _) in TERM_LISTS.items()},
        "secciones": list(CATEGORIES),
        "fallback": FALLBACK_CATEGORY,
        "backups": list_config_backups(),
    }


def keyword_hits(articles: list[dict[str, Any]]) -> dict[str, int]:
    """
    En cuántos artículos aparece cada palabra (titular o principio del resumen). Una
    palabra que nunca aparece probablemente sobra. Los excluidos se cuentan al descargar,
    porque esos artículos ya no llegan aquí.
    """
    texts = [normalize_text(a["title"]) + " . " + normalize_text(a["summary"][:SUMMARY_CHARS]) for a in articles]
    starts, pos = [], 0
    for text in texts:
        starts.append(pos)
        pos += len(text) + 1
    big = "\n".join(texts)
    terms = {t for g in CATEGORIES.values() for ts in g.values() for t in ts}
    for key, (_, var) in TERM_LISTS.items():
        if key != "excluir":
            terms |= set(globals()[var])
    import bisect
    hits = {}
    for term in terms:
        found = {bisect.bisect_right(starts, m.start()) - 1 for m in term_pattern(term).finditer(big)}
        hits[term] = len(found)
    with _EXCLUDED_LOCK:
        for term in EXCLUDE_TERMS:
            hits[term] = EXCLUDED_HITS.get(term, 0)
    return hits


def test_feed(address: str) -> dict[str, Any]:
    """
    Comprueba un medio antes de añadirlo. Acepta la dirección de un RSS o la de una web:
    en una web busca su RSS y, si no tiene, prueba con Google News.
    """
    address = (address or "").strip()
    if not address:
        return {"ok": False, "error": "Escribe la dirección del medio o de su RSS."}
    if not re.match(r"https?://", address, re.I):
        address = "https://" + address
    host = urlparse(address).netloc.lower()
    if not host:
        return {"ok": False, "error": "La dirección no es válida."}

    tried: list[str] = []

    def read(url: str) -> tuple[Any, bytes] | tuple[None, bytes]:
        tried.append(url)
        try:
            raw = _download_raw_bytes(url, timeout=8)
        except Exception:  # noqa: BLE001
            return None, b""
        feed, _ = _parse_with_recovery("prueba", raw)
        return (feed if feed is not None and getattr(feed, "entries", None) else None), raw

    feed, raw = read(address)
    via = "rss"
    if feed is None and raw:
        from urllib.parse import urljoin
        page = raw[:400_000].decode("utf-8", "ignore")
        links = [
            urljoin(address, html.unescape(m.group(2)))
            for tag in re.findall(r"<link[^>]+>", page, re.I)
            if re.search(r"application/(rss|atom)\+xml", tag, re.I)
            for m in [re.search(r"href=([\"'])(.*?)\1", tag, re.I)] if m
        ]
        for url in links[:4]:
            feed, _ = read(url)
            if feed is not None:
                address, via = url, "rss de la web"
                break
    if feed is None:
        root = f"{urlparse(address).scheme}://{host}"
        for suffix in ("/feed", "/rss", "/rss.xml", "/feed.xml", "/index.xml", "/rss/"):
            feed, _ = read(root + suffix)
            if feed is not None:
                address, via = root + suffix, "rss de la web"
                break
    if feed is None:
        site = (host[4:] if host.startswith("www.") else host) + urlparse(address).path.rstrip("/")
        url = google_news(site)
        feed, _ = read(url)
        if feed is not None:
            address, via = url, "google news"
    if feed is None:
        return {"ok": False, "error": "No he encontrado noticias en esa dirección ni en Google News.",
                "tried": tried}

    name = "" if via == "google news" else re.sub(r"\s*[-|:·].*$", "", strip_html(feed.feed.get("title", ""))).strip()
    name = name or (host[4:] if host.startswith("www.") else host).split(".")[0].capitalize()
    recent = [e for e in feed.entries if is_recent(e)]
    built = [a for a in (build_article(name, e) for e in recent) if a]
    return {
        "ok": True,
        "feed_url": address,
        "via": via,
        "suggested_name": name[:40],
        "total": len(feed.entries),
        "recent": len(recent),
        "useful": len(built),
        "with_section": sum(1 for a in built if a["category"]),
        "examples": [strip_html(e.get("title", "")) for e in feed.entries[:5]],
    }


CATEGORIES_ORIGINAL = tuple(CATEGORIES)
CATEGORY_PRIORITY_ORIGINAL = dict(CATEGORY_PRIORITY)
CATEGORY_SCORE_BONUS_ORIGINAL = dict(CATEGORY_SCORE_BONUS)
load_config()



# ─────────────────────────────────────────────
# 10. GOOGLE TRENDS: LO MÁS BUSCADO EN ESPAÑA
# ─────────────────────────────────────────────
# Fuente pública de Google Trends (sin clave). Cada consulta devuelve las 10 búsquedas que
# más suben, con un volumen aproximado y las noticias que Google relaciona con ellas. Como
# son pocas, se acumulan las de las últimas 24 horas en tendencias_google.json, junto al
# digest. Si la fuente falla, el digest se genera igual, sin tendencias.

TRENDS_ENABLED = True
TRENDS_URL = "https://trends.google.com/trending/rss?geo={}"
# Países cuyas tendencias se consultan. Solo las de España suben puntos a las noticias;
# las demás se pueden consultar en la app para ver qué es viral fuera.
TRENDS_COUNTRIES = {
    "ES": "España", "US": "Estados Unidos", "GB": "Reino Unido", "MX": "México",
    "AR": "Argentina", "CO": "Colombia", "FR": "Francia", "IT": "Italia",
    "DE": "Alemania", "PT": "Portugal", "BR": "Brasil", "JP": "Japón", "KR": "Corea del Sur",
}
TRENDS_SCORING_GEO = "ES"
TRENDS_KEEP_HOURS = 24
TRENDS_FILE = "tendencias_google.json"
# Las tendencias solo se ven en "Lo más buscado": no cambian la portada (decisión del 21/12/2026).
# Con True volverían a dar puntos y la etiqueta 🔥 a las noticias de la portada.
TRENDS_AFFECT_FRONTPAGE = False
TRENDS_FALLBACK_MIN_TRAFFIC = 1000   # con esto, una noticia sin sección entra igualmente


def trend_points(traffic: int) -> int:
    """Puntos extra para una noticia que coincide con una búsqueda en tendencia."""
    if traffic >= 10_000:
        return 20
    if traffic >= 1_000:
        return 10
    if traffic >= 100:
        return 5
    return 2


def _parse_traffic(label: str) -> int:
    digits = re.sub(r"[^\d]", "", label or "")
    return int(digits) if digits else 0


def fetch_trends() -> tuple[list[dict[str, Any]], str | None]:
    """Las tendencias de todos los países. Nunca lanza: devuelve el error como texto."""
    trends, failed = [], []
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="trends") as pool:
        for geo, (found, error) in zip(TRENDS_COUNTRIES, pool.map(fetch_trends_geo, TRENDS_COUNTRIES)):
            trends += found
            if error:
                failed.append(TRENDS_COUNTRIES[geo])
    return trends, (f"Google Trends no responde para: {', '.join(failed)}" if failed else None)


def fetch_trends_geo(geo: str) -> tuple[list[dict[str, Any]], str | None]:
    """Las tendencias del momento en un país."""
    import xml.etree.ElementTree as ET
    ns = {"ht": "https://trends.google.com/trending/rss"}
    try:
        root = ET.fromstring(_download_raw_bytes(TRENDS_URL.format(geo), timeout=12))
    except Exception as exc:  # noqa: BLE001
        return [], f"Google Trends no responde: {exc}"
    trends = []
    for item in root.iter("item"):
        term = (item.findtext("title") or "").strip()
        if not term:
            continue
        label = (item.findtext("ht:approx_traffic", namespaces=ns) or "").strip()
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc)
        except (TypeError, ValueError):
            published = now_utc()
        news = []
        for n in item.findall("ht:news_item", ns):
            url = (n.findtext("ht:news_item_url", namespaces=ns) or "").strip()
            title = html.unescape((n.findtext("ht:news_item_title", namespaces=ns) or "").strip())
            if url and title:
                news.append({
                    "title": title,
                    "url": url,
                    "source": (n.findtext("ht:news_item_source", namespaces=ns) or "").strip(),
                    "image": (n.findtext("ht:news_item_picture", namespaces=ns) or "").strip(),
                })
        trends.append({
            "geo": geo,
            "term": term,
            "traffic": _parse_traffic(label),
            "traffic_label": label,
            "published_iso": published.isoformat(),
            "image": (item.findtext("ht:picture", namespaces=ns) or "").strip(),
            "news": news,
        })
    return trends, None


def update_trends_history(folder: str, fresh: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Junta las tendencias nuevas con las guardadas y quita las de hace más de 24 horas."""
    path = os.path.join(folder, TRENDS_FILE)
    try:
        with open(path, encoding="utf-8") as file:
            saved = json.load(file).get("trends", [])
    except (OSError, ValueError, AttributeError):
        saved = []
    limit = now_utc() - timedelta(hours=TRENDS_KEEP_HOURS)
    merged: dict[str, dict[str, Any]] = {}
    for trend in [*saved, *fresh]:
        try:
            if datetime.fromisoformat(trend["published_iso"]) < limit:
                continue
        except (KeyError, ValueError):
            continue
        trend.setdefault("geo", "ES")          # el historial antiguo solo tenía España
        key = trend["geo"] + "|" + normalize_text(trend["term"])
        old = merged.get(key)
        if old is None:
            merged[key] = dict(trend)
            continue
        if trend["traffic"] >= old["traffic"]:
            old.update(traffic=trend["traffic"], traffic_label=trend["traffic_label"])
        old["published_iso"] = max(old["published_iso"], trend["published_iso"])
        urls = {n["url"] for n in old["news"]}
        old["news"] += [n for n in trend["news"] if n["url"] not in urls]
        old["image"] = old["image"] or trend["image"]
    result = list(merged.values())
    try:
        write_json_atomic(path, {"updated_at": now_utc().isoformat(), "trends": result})
    except OSError:
        pass
    return result


def _trend_is_dull(trend: dict[str, Any]) -> bool:
    """Las búsquedas de bolsa, lotería y similares no interesan: se quitan."""
    text = normalize_text(trend["term"] + " . " + (trend["news"][0]["title"] if trend["news"] else ""))
    return bool(find_matches(text, EXCLUDE_TERMS) or find_matches(text, DULL_TERMS))


def _story_matches_trend(story: dict[str, Any], trend: dict[str, Any], trend_urls: set[str]) -> bool:
    """
    Una noticia coincide con una tendencia si Google enlaza alguno de sus artículos, o si
    las palabras de la búsqueda aparecen en sus titulares (todas menos una si son tres o más).
    """
    story_urls = {canonical_url(story["url"])} | {canonical_url(o["url"]) for o in story["other_sources"]}
    if story_urls & trend_urls:
        return True
    # Se compara por raíces (las 6 primeras letras), para que «indulto» encuentre «indultará».
    stems = lambda text: {w[:6] for w in re.findall(r"[a-z0-9]+", normalize_text(text)) if w not in STOPWORDS}
    words = stems(trend["term"])
    if not words:
        return False
    if len(words) == 1:       # una sola palabra («israel»): tiene que estar en el titular principal
        return words <= stems(story["title"])
    titles = stems(" . ".join([story["title"], *(o["title"] for o in story["other_sources"])]))
    return len(words - titles) <= (1 if len(words) >= 3 else 0)


def apply_trends(stories: list[dict[str, Any]], trends: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Da puntos a las noticias que coinciden con una búsqueda en tendencia y devuelve las
    tendencias ordenadas por volumen, cada una con las noticias del digest en que aparece.
    """
    useful = [t for t in trends if not _trend_is_dull(t)]
    useful.sort(key=lambda t: (t["traffic"], t["published_iso"]), reverse=True)
    output = []
    for trend in useful:
        urls = {canonical_url(n["url"]) for n in trend["news"]}
        matched = [s for s in stories if _story_matches_trend(s, trend, urls)]
        if not TRENDS_AFFECT_FRONTPAGE or trend.get("geo", "ES") != TRENDS_SCORING_GEO:
            output.append({**trend, "story_ids": [s["id"] for s in matched]})
            continue                          # las de otros países no suben puntos
        for story in matched:
            best = story.get("trend")
            if not best or trend["traffic"] > best["traffic"]:
                bonus = trend_points(trend["traffic"]) - (trend_points(best["traffic"]) if best else 0)
                story["score"] += bonus
                story["trend"] = {"term": trend["term"], "traffic": trend["traffic"],
                                  "traffic_label": trend["traffic_label"]}
            if not story["category"] and trend["traffic"] >= TRENDS_FALLBACK_MIN_TRAFFIC:
                story["category"] = FALLBACK_CATEGORY
        output.append({**trend, "story_ids": [s["id"] for s in matched]})
    return output


def main() -> int:
    start = now_utc()

    print(
        f"[{start.strftime('%Y-%m-%d %H:%M UTC')}] "
        f"Iniciando fetch Ac2ality de {len(FEEDS)} feeds..."
    )

    config_warnings = validate_configuration()
    if config_warnings:
        print("\nAVISOS DE CONFIGURACIÓN:")
        for warning in config_warnings:
            print(f"  ⚠️ {warning}")
        print()

    def cli_progress(event: dict[str, Any]) -> None:
        if event["type"] == "feed_done":
            print(
                f"  [{event['done']:>3}/{event['total']}] {event['name']}: "
                f"{event['count']} artículos"
                + (f" | AVISO: {event['error']}" if event["error"] else ""),
                flush=True,
            )

    output = run_digest(OUTPUT_FILE, progress=cli_progress)

    print()
    print(f"Total artículos brutos: {output['total_articles_raw']}")
    print(f"Noticias seleccionadas: {output['total_articles']}")
    print(f"Fuentes con error/aviso: {output['sources_with_errors']}")
    print(f"Fichero guardado: {OUTPUT_FILE}")
    print(f"Tiempo total: {(now_utc() - start).total_seconds():.1f} s")

    return 0


if __name__ == "__main__":
    sys.exit(main())
