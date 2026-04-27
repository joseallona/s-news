import logging

import numpy as np

logger = logging.getLogger(__name__)

# Prototype texts extracted from real examples.
# Non-articles: contact pages, indexes, data widgets, listings, opinion, encyclopedic entries.
# Articles: hard news with specific events, named actors, time anchors, attribution.

_NON_ARTICLE_PROTOTYPES = [
    # Contact page
    "Para contactarse con nosotros. Redacción: Gastón Fenés. Celular: +54 341. Email: info@energiaestrategica.com. Nombre. Empresa. Cargo. Dirección de correo electrónico. Mensaje.",
    # Category index
    "El ausentismo escolar hace que alumnos de primaria pierdan hasta un año de clases. El informe advierte que los estudiantes faltan en promedio un mes por año y que la acumulación de inasistencias reduce los días efectivos de clase.",
    # Encyclopedic/definition entry
    "El estrecho de Ormuz es un brazo de mar angosto entre el golfo de Omán, localizado al sudeste, y el golfo Pérsico, al sudoeste. Es una vía crucial en el comercio marítimo, sobre todo de petróleo.",
    # News index / pagination
    "FES Government & Investment se desarrollará los días 7 y 8 de octubre, dentro de una agenda que contempla la participación de ministros de energía, organismos reguladores y representantes del sector eléctrico de los 27 países miembro.",
    # Live data widget (exchange rates)
    "Dólar oficial Compra 1360 Venta 1410. Dólar blue Compra 1400 Venta 1420. Dólar tarjeta Venta 1833. Dólar CCL Venta 1484. Dólar MEP Venta 1424. Dólar mayorista Venta 1378. Euro Compra 1565 Venta 1665.",
    # Topic hub / tag page
    "Suscriptores. Alconada Mon: dudas y certezas detrás del celular. Entrevista. Alconada Mon: qué es lo peor que le puede pasar a un periodista. Zuchovicki destacó un cambio clave en la Argentina.",
    # Latest news feed listing
    "Una exreina de la belleza mexicana fue asesinada por su suegra. Javier Milei y sus medidas en vivo. A cuánto cotizan el dólar oficial y el blue. El gobierno porteño desaloja un predio ocupado por más de 100 personas.",
    # Financial data dashboard
    "Merval. Actualización general del panel. ETF. Actualización general del panel. Dólar oficial Compra 1360 Venta 1410. Dólar blue Compra 1400 Venta 1420. Información de referencia bursátil.",
    # Horoscope / templated content
    "Horóscopo de hoy por signo. Horóscopo de Cáncer de hoy jueves. Horóscopo de Sagitario de hoy. Horóscopo de Capricornio de hoy. Horóscopo de Acuario de hoy. Horóscopo de Géminis de hoy.",
    # Opinion / editorial
    "A los economistas que aparecen en la tele les encanta hacer analogías entre las decisiones de política económica y las decisiones económicas de familias y empresas, como si el agente Estado fuese lo mismo que los agentes privados. Una típica es no podés gastar más de lo que te ingresa.",
]

_ARTICLE_PROTOTYPES = [
    # Energy — government decision, time anchor
    "El Gobierno postergó al menos hasta 2027 la privatización de las importaciones de Gas Natural Licuado (GNL), por los efectos de la guerra en Medio Oriente, que aumentó los precios internacionales de la energía y hubiera tenido un impacto mayor aún en las tarifas en Argentina.",
    # Energy — investigative report, byline, dateline
    "El Minerva Gloria está atracado en un muelle en la bahía Mississippi Sound. La refinería en la que se procesa el petróleo que Venezuela envía a EE.UU. tras la caída de Maduro. Corresponsal de Negocios de la BBC informa desde Pascagoula, Mississippi.",
    # Energy — regulatory news, named body, specific resolution
    "La Secretaría de Energía flexibilizó el esquema regulatorio del Mercado Eléctrico Mayorista (MEM) para adaptarlo a la volatilidad internacional en el abastecimiento de combustibles y eliminó penalidades que pesaban sobre las centrales térmicas. La medida fue oficializada mediante la Resolución 99/2026.",
    # Health — crisis report, named institution, named source with title
    "El Instituto de Oncología Ángel H. Roffo, referente nacional en tratamientos contra el cáncer, atraviesa una crisis que amenaza su funcionamiento cotidiano. La falta de presupuesto desde noviembre de 2024 dejó a la institución en una situación crítica. Federico López Ponsati, delegado de la Comisión Interna, describió el problema.",
    # Energy — policy decision, named body
    "La Secretaría de Energía decidió finalmente no avanzar con la contratación de un agregador comercial privado para la importación de gas natural licuado (GNL) durante el invierno, debido al escenario de precios elevados e inestables derivado de la guerra en Medio Oriente.",
    # Energy — corporate news, named CEO, process milestone
    "La petrolera bajo control estatal YPF dio un nuevo paso en el proceso de desinversión de su participación en Metrogas, al avanzar hacia la etapa de due diligence. Según informó la petrolera que preside Horacio Marín, la decisión se enmarca en la revisión estratégica de su portafolio.",
    # Energy — first-ever event, named companies, specific infrastructure
    "TotalEnergies y Ámbar Energía concretaron la primera exportación de testeo de gas natural de Vaca Muerta hacia la central termoeléctrica de Uruguaiana, a través del Gasoducto del Mercosur. La operación es la primera que se registra por ese ducto desde 2021.",
    # Energy — market reporting, direct quote, price data
    "Hay distintos tipos de contratos de venta de gas a las distribuidoras. Están los contratos firmes anuales, los contratos con ventanas y también existen contratos de muy corta duración, de 45, 60 o 90 días. A nadie debería sorprenderle que el precio del gas supere los 10 dólares por millón de BTU, explicó el gerente comercial de una de las mayores productoras.",
    # Energy — business strategy, named company, direct quote
    "La apertura del mercado eléctrico en Argentina redefine la dinámica competitiva y obliga a los tecnólogos a ampliar su propuesta de valor. Goldwind avanza con una estrategia que rompe el esquema tradicional y amplía su alcance más allá de sus propias turbinas.",
    # Energy — feature with news hook, specific facts
    "La transición de ciudades estadounidenses hacia la energía renovable ya no es solo una aspiración, sino una realidad palpable. Un grupo selecto de comunidades demostró que es posible abastecer la demanda eléctrica con fuentes limpias como la energía eólica, la solar, la hidroeléctrica y la biomasa.",
    # Politics — judicial ruling, named judges, specific case
    "La Cámara del Trabajo dejó en suspenso el fallo del juez que frenó la reforma laboral. Así lo resolvieron los camaristas María Dora González y Víctor Pesino. El Gobierno había presentado un recurso de per saltum ante la Corte, que todavía no resolvió la disputa de fondo. Es un revés para la CGT.",
    # Politics — government censorship, institutional action
    "El Gobierno prohíbe el ingreso de todos los periodistas acreditados a la Casa Rosada. En una medida con escasos precedentes, se les quitó la huella digital a los representantes de todos los medios. Ayer denunció a dos trabajadores de TN por presunto espionaje.",
    # Business — CEO profile, company valuation, investigative narrative
    "El creador de Vista cuenta detalles inéditos de su historia, revela la fórmula del único startup de garage energético argentino que se convirtió en la petrolera independiente más importante del país. Galuccio convirtió un cheque en blanco en una empresa de US$ 8.000 millones.",
    # Crime/society — breaking news, specific location, eyewitness sourcing
    "El gobierno porteño desaloja un predio en La Paternal ocupado por más de 100 personas. El operativo comenzó este jueves por la mañana. Los vecinos denunciaron violencia y la falta de una orden judicial. La Policía de la Ciudad buscaba desalojar este jueves en el barrio porteño.",
    # Economy — fiscal investigation, named sectors, data-driven
    "Crece la deuda del Estado con empresas y proveedores para sostener el superávit fiscal. Son pagos de bienes o servicios que fueron devengados, pero el Tesoro no pagó. Energía y fondos para el transporte son dos de los rubros más relevantes.",
    # International — named organization, specific action, dateline
    "La Fundación Gates confirmó este miércoles una revisión externa exhaustiva de sus vínculos con Jeffrey Epstein. El proceso busca examinar intercambios y protocolos internos frente a un creciente escrutinio público y político. Washington.",
    # Health — expert interview, named specialist, seasonal hook
    "Con la llegada del otoño y los primeros fríos queda inaugurada la temporada de virus respiratorios. El cardiólogo Jorge Tartaglione expuso los principales motivos que hacen de la vacunación una decisión fundamental para la prevención. La gripe parece una infección banal pero no lo es.",
    # Sports/crime — named club, institutional protocol, urgency
    "Rosario Central resolvió suspender de manera inmediata las actividades de la categoría 2013 tras una denuncia por violencia y abuso entre menores. El club activó el protocolo institucional y convocó a una reunión urgente con familias y entrenadores.",
]

_centroids = None


def _get_centroids():
    global _centroids
    if _centroids is not None:
        return _centroids

    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')

    non_article_embs = model.encode(_NON_ARTICLE_PROTOTYPES, normalize_embeddings=True)
    article_embs = model.encode(_ARTICLE_PROTOTYPES, normalize_embeddings=True)

    non_centroid = non_article_embs.mean(axis=0)
    art_centroid = article_embs.mean(axis=0)

    non_centroid = non_centroid / np.linalg.norm(non_centroid)
    art_centroid = art_centroid / np.linalg.norm(art_centroid)

    _centroids = (art_centroid, non_centroid)
    logger.info("Article classifier: centroids computed from %d/%d prototypes",
                len(_ARTICLE_PROTOTYPES), len(_NON_ARTICLE_PROTOTYPES))
    return _centroids


def is_article(text: str, margin: float = -0.05) -> bool:
    """
    Returns True if text is likely a news article based on cosine similarity
    to prototype centroids. Fails open (returns True) on any error so we
    never silently drop content due to a classifier crash.

    margin: how much the non-article centroid must beat the article centroid
            to trigger a rejection. Negative = permissive (only reject clear
            non-articles); positive = strict (require clear article signal).
            -0.05 means reject only if non-article score exceeds article by >5pts.
    """
    if not text:
        return False

    words = text.split()
    if len(words) < 60:
        return False

    try:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
        lede = ' '.join(words[:200])
        emb = model.encode(lede, normalize_embeddings=True)

        art_centroid, non_centroid = _get_centroids()
        sim_article = float(np.dot(emb, art_centroid))
        sim_non = float(np.dot(emb, non_centroid))

        result = sim_article > sim_non + margin
        logger.debug(
            "Classifier: sim_article=%.3f sim_non=%.3f → %s",
            sim_article, sim_non, "ARTICLE" if result else "NON-ARTICLE",
        )
        return result

    except Exception as exc:
        logger.warning("Article classifier error — defaulting to True: %s", exc)
        return True
