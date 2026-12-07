#!/usr/bin/env python3
"""Genera las páginas estáticas de producto, el sitemap y el ItemList del índice.

A partir de productos.json crea producto/<slug>/index.html por cada producto
(contenido visible sin JavaScript, metadatos para compartir y datos
estructurados schema.org), actualiza sitemap.xml y el bloque ItemList de
index.html. Añade el campo "slug" a productos.json si falta.

Uso (desde cualquier carpeta):  python3 scripts/build_product_pages.py
Hay que volver a ejecutarlo cada vez que cambie productos.json.
"""
import base64
import html
import json
import math
import re
import shutil
import sys
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import quote

from validar_productos import validar

ROOT = Path(__file__).resolve().parents[1]
# Datos de contacto y URL: se editan SOLO en config.json (este script los lleva a todas las páginas,
# a la portada y a tienda.js).
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
BASE_URL = CONFIG["urlBase"]
WHATSAPP = CONFIG["whatsapp"]
WHATSAPP_VISIBLE = CONFIG["whatsappVisible"]
PEDIDOS_URL = CONFIG.get("pedidosUrl", "")
assert PEDIDOS_URL == "" or re.fullmatch(r"https://script\.google\.com/macros/s/[\w-]+/exec", PEDIDOS_URL), "pedidosUrl inválida en config.json"
# Temporada (p. ej. Navidad): ambientación y categoría destacada entre «desde» y «hasta» (ambas incluidas).
# Las páginas llevan las fechas y temporada.js decide en el navegador, así nada depende del día en que se genera.
# Para quitarla del todo, se borra el bloque «temporada» de config.json y se regenera.
TEMPORADA = CONFIG.get("temporada")
if TEMPORADA:
    assert re.fullmatch(r"[a-z0-9-]+", TEMPORADA["id"]), "temporada.id: solo minúsculas, números y guiones"
    assert date.fromisoformat(TEMPORADA["desde"]) <= date.fromisoformat(TEMPORADA["hasta"]), "temporada: «desde» es posterior a «hasta»"
    assert TEMPORADA["titulo"].strip() and TEMPORADA["categoria"].strip() and TEMPORADA["aviso"].strip(), "temporada: faltan titulo, categoria o aviso"
HAY_PRODUCTOS_TEMPORADA = False   # lo fija main(): el enlace «Ver colección» solo aparece si la categoría tiene productos
# Promesa visible en la portada y las fichas, costos de envío referenciales y rangos de la guía de regalos.
PLAZO = CONFIG["promesa"]["plazo"]
ENVIOS = CONFIG["envios"]
assert ENVIOS["zonas"] and all(z["zona"].strip() and isinstance(z["precio"], (int, float)) and z["precio"] >= 0 for z in ENVIOS["zonas"]), "envios.zonas inválidas en config.json"
RANGOS = CONFIG["rangosPrecio"]
assert all(re.fullmatch(r"[a-z0-9-]+", r["id"]) and r["min"] <= r["max"] for r in RANGOS), "rangosPrecio inválidos en config.json"
assert all(a["max"] < b["min"] for a, b in zip(RANGOS, RANGOS[1:])), "rangosPrecio: los rangos se superponen o no van en orden"
# Píxel de Meta (anuncios): vacío = apagado (sin aviso de cookies ni orígenes de Facebook en la CSP).
META_PIXEL = CONFIG.get("metaPixel", "")
assert re.fullmatch(r"(\d{10,20})?", META_PIXEL), "metaPixel inválido en config.json (solo el número del píxel)"
# Enlace para dejar una reseña en el perfil de Google («Pedir reseñas»); /resena/ redirige a él.
RESENAS = CONFIG.get("resenasGoogle", "")
assert re.fullmatch(r"(https://g\.page/r/[\w-]+/review)?", RESENAS), "resenasGoogle inválido en config.json (https://g.page/r/…/review)"
# «Lo más pedido» (mas-pedidos.json, lo escribe scripts/mas_pedidos.py desde el registro de pedidos): los primeros
# MAS_PEDIDOS_ETIQUETA llevan la etiqueta y salen en la portada. main() lo fija (vacío al generar una ficha suelta).
MAS_PEDIDOS_ETIQUETA = 6
LLAVERO = CONFIG.get("llavero")   # personalizador /llavero/ (D14); sin este bloque no se genera la página
MAS_PEDIDOS: list[dict] = []
OUT_DIR = ROOT / "producto"
# Política de seguridad (CSP) de todas las páginas: solo se ejecuta JavaScript de archivos propios y de Umami
# (sin código en línea ni atributos onclick). Si se añade un servicio externo, hay que permitir aquí su origen.
# Con el píxel de Meta encendido se permite además Facebook (solo se carga si el visitante acepta las cookies).
FACEBOOK = " https://connect.facebook.net https://www.facebook.com" if META_PIXEL else ""
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://cloud.umami.is" + (" https://connect.facebook.net" if META_PIXEL else ""),
    "connect-src 'self' https://cloud.umami.is https://gateway.umami.is https://script.google.com https://script.googleusercontent.com" + FACEBOOK,
    "img-src 'self' data:" + (" https://www.facebook.com" if META_PIXEL else ""),
    "media-src 'self'",
    "font-src 'self'",
    "style-src 'self' 'unsafe-inline'",   # hay atributos style y estilos que pone el JavaScript
    "frame-src https://www.google.com https://maps.google.com",   # mapa del taller (se carga al pulsar)
    "object-src 'none'",
    "base-uri 'self' https://tygersolis.github.io",   # 404.html usa <base href> con la URL publicada
    "form-action 'self'",
])
META_CSP = f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
ITEMLIST_START = "<!-- ITEMLIST:START -->"
ITEMLIST_END = "<!-- ITEMLIST:END -->"

esc = html.escape

CHROME_DIR = ROOT / "scripts" / "chrome"
CHROME_MARCAS = {
    "top": ("<!-- CHROME-TOP:START -->", "<!-- CHROME-TOP:END -->"),
    "pie": ("<!-- CHROME-FOOTER:START -->", "<!-- CHROME-FOOTER:END -->"),
    "pagos": ("<!-- CHROME-PAGOS:START -->", "<!-- CHROME-PAGOS:END -->"),
    "promesa": ("<!-- CHROME-PROMESA:START -->", "<!-- CHROME-PROMESA:END -->"),
    "envios": ("<!-- CHROME-ENVIOS:START -->", "<!-- CHROME-ENVIOS:END -->"),
    "rangos": ("<!-- RANGOS:START -->", "<!-- RANGOS:END -->"),
    "masPedidos": ("<!-- MAS-PEDIDOS:START -->", "<!-- MAS-PEDIDOS:END -->"),
}


def plantilla(nombre: str, base: str) -> str:
    """Lee scripts/chrome/<nombre>.html y resuelve {{base}} (prefijo relativo a la raíz del sitio) y los datos de contacto."""
    texto = (CHROME_DIR / f"{nombre}.html").read_text(encoding="utf-8")
    texto = texto.replace("{{temporada_aviso}}", aviso_temporada(base))
    return texto.replace("{{base}}", base).replace("{{whatsapp}}", WHATSAPP).replace("{{whatsapp_visible}}", WHATSAPP_VISIBLE)


def aviso_temporada(base: str) -> str:
    """Mensaje de la barra de aviso durante la temporada (temporada.js decide si se ve)."""
    if not TEMPORADA:
        return ""
    aviso = f'\n    <span class="con-temporada aviso-temporada"><svg class="ico" aria-hidden="true"><use href="#i-tree"/></svg>{esc(TEMPORADA["aviso"])}</span>'
    if HAY_PRODUCTOS_TEMPORADA:
        aviso += f'\n    <a class="con-temporada" href="{base}?categoria={quote(TEMPORADA["categoria"])}#catalogo">Ver colección</a>'
    return aviso


def html_temporada() -> str:
    """Atributos de <html> con la temporada; temporada.js los lee para activar la ambientación."""
    if not TEMPORADA:
        return ""
    return "".join(f' data-temporada{sufijo}="{esc(TEMPORADA[clave])}"' for sufijo, clave in
                   (("", "id"), ("-desde", "desde"), ("-hasta", "hasta"), ("-categoria", "categoria"), ("-titulo", "titulo")))


def script_temporada(base: str) -> str:
    """temporada.js va en <head> sin defer: pone la clase de temporada antes de pintar."""
    return f'\n    <script src="{base}temporada.js?v=1"></script>' if TEMPORADA else ""


def es_de_temporada(p: dict) -> bool:
    return bool(TEMPORADA) and p.get("categoria") == TEMPORADA["categoria"]


def chrome_superior(base: str) -> str:
    """Íconos + barra de aviso + navegación, idénticos en la portada y en las fichas."""
    return plantilla("sprite", base) + "\n" + plantilla("header", base)


def chrome_pie(base: str) -> str:
    return plantilla("footer", base)


def bloque_promesa(base: str) -> str:
    """Franja de confianza (portada y fichas): taller propio, plazo, envíos y formas de pago."""
    return f"""<ul class="promesa" aria-label="Por qué comprar en S3D">
    <li><svg class="ico" aria-hidden="true"><use href="#i-printer"/></svg><span><strong>Hecho en Lima</strong> en nuestro propio taller</span></li>
    <li><svg class="ico" aria-hidden="true"><use href="#i-package-check"/></svg><span><strong>{esc(PLAZO)}</strong> elaborado a pedido</span></li>
    <li><svg class="ico" aria-hidden="true"><use href="#i-send"/></svg><span><strong>Envíos a todo el Perú</strong> o recojo gratis</span></li>
    <li><svg class="ico" aria-hidden="true"><use href="#i-smartphone"/></svg><span><strong>Paga con Yape o Plin</strong> transferencia o efectivo</span></li>
</ul>
"""


def precio_envio(zona: dict) -> str:
    return "Gratis" if zona["precio"] == 0 else f"desde S/ {zona['precio']:.2f}"


def tabla_envios() -> str:
    filas = "\n".join(
        f"""        <tr><th scope="row"><strong>{esc(z['zona'])}</strong>{f'<span>{esc(z["detalle"])}</span>' if z.get('detalle') else ''}</th><td>{precio_envio(z)}</td></tr>"""
        for z in ENVIOS["zonas"]
    )
    return f"""<table class="envios-tabla">
    <thead><tr><th scope="col">Entrega</th><th scope="col">Costo</th></tr></thead>
    <tbody>
{filas}
    </tbody>
</table>
<p class="envios-nota">{esc(ENVIOS['nota'])}</p>
"""


def resumen_envios() -> str:
    """«Envío desde S/ 10 · recojo gratis» para el título desplegable de la ficha."""
    pagados = [z["precio"] for z in ENVIOS["zonas"] if z["precio"] > 0]
    partes = [f"desde S/ {min(pagados):.2f}"] if pagados else []
    if any(z["precio"] == 0 for z in ENVIOS["zonas"]):
        partes.append("recojo gratis")
    return " · ".join(partes)


def bloque_envios_portada() -> str:
    return f"""<div class="envios" id="envios">
    <h3 class="envios-titulo"><svg class="ico" aria-hidden="true"><use href="#i-send"/></svg>Costos de envío</h3>
{sangrar(tabla_envios())}</div>
"""


def opciones_rangos() -> str:
    """Opciones del filtro de precio del catálogo (catalogo.js lee data-min/data-max)."""
    return "\n".join(f'<option value="{esc(r["id"])}" data-min="{r["min"]}" data-max="{r["max"]}">{esc(r["titulo"])}</option>' for r in RANGOS) + "\n"


def rango_de(p: dict) -> dict | None:
    """Rango de precio del producto según su precio más bajo (los «a cotizar» no tienen rango)."""
    if p.get("requiereCotizacion") or not p.get("precio"):
        return None
    minimo = precios(p)[0]
    return next((r for r in RANGOS if r["min"] <= minimo <= r["max"]), None)


def medida_cm(medida: str | None) -> float | None:
    """Lado más largo en cm de textos como «25CM», «24,5 cm», «23X23X4CM» o «20/28/16CM» (None si no hay cm)."""
    if not medida or not re.search(r"cm", medida, re.I):
        return None
    numeros = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", medida)]
    return max(numeros) if numeros else None


CELULAR_CM = 15


def dibujo_tamano(medida: str | None) -> str:
    """Comparación de tamaño (SVG, sin JavaScript): la pieza junto a un celular de ~15 cm, a la misma escala."""
    cm = medida_cm(medida)
    if not cm or cm > 200:
        return ""
    alto = 120                          # alto del dibujo para la mayor de las dos medidas
    escala = alto / max(cm, CELULAR_CM)
    cel_alto, cel_ancho = CELULAR_CM * escala, 7.2 * escala
    pieza_alto, pieza_ancho = cm * escala, max(min(cm * escala * .7, 90), 14)
    base_y = alto + 22
    x_cel, x_pieza = 30, 30 + cel_ancho + 34
    ancho_total = x_pieza + pieza_ancho + 30
    radio = max(min(cel_ancho * .14, 6), 1.5)
    txt = lambda v: f"{v:g}".replace(".", ",")
    etiqueta = f"{txt(cm)} cm"
    return f"""                <figure class="pp-tamano">
                    <svg viewBox="0 0 {ancho_total:.0f} {base_y + 26:.0f}" role="img" aria-label="Referencia de tamaño: la pieza mide {etiqueta} en su lado más largo y un celular mide unos {CELULAR_CM} cm">
                        <line x1="10" y1="{base_y:.1f}" x2="{ancho_total - 10:.0f}" y2="{base_y:.1f}" class="pp-tamano-suelo"/>
                        <rect x="{x_cel}" y="{base_y - cel_alto:.1f}" width="{cel_ancho:.1f}" height="{cel_alto:.1f}" rx="{radio:.1f}" class="pp-tamano-celular"/>
                        <rect x="{x_cel + cel_ancho * .1:.1f}" y="{base_y - cel_alto * .93:.1f}" width="{cel_ancho * .8:.1f}" height="{cel_alto * .86:.1f}" rx="{radio * .5:.1f}" class="pp-tamano-pantalla"/>
                        <rect x="{x_pieza:.1f}" y="{base_y - pieza_alto:.1f}" width="{pieza_ancho:.1f}" height="{pieza_alto:.1f}" rx="{min(6, pieza_ancho / 4):.1f}" class="pp-tamano-pieza"/>
                        <text x="{x_pieza + pieza_ancho / 2:.1f}" y="{base_y - pieza_alto - 6:.1f}" text-anchor="middle" class="pp-tamano-cifra">{etiqueta}</text>
                        <text x="{x_cel + cel_ancho / 2:.1f}" y="{base_y + 17:.1f}" text-anchor="middle" class="pp-tamano-nombre">Celular</text>
                        <text x="{x_pieza + pieza_ancho / 2:.1f}" y="{base_y + 17:.1f}" text-anchor="middle" class="pp-tamano-nombre">Tu pieza</text>
                    </svg>
                    <figcaption>Tamaño real comparado con un celular (~{CELULAR_CM} cm). La pieza mide <strong>{etiqueta}</strong> en su lado más largo.</figcaption>
                </figure>"""


def sangrar(texto: str, espacios: int = 4) -> str:
    return "\n".join((" " * espacios + linea) if linea.strip() else linea for linea in texto.rstrip("\n").split("\n")) + "\n"


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def url_ruta(ruta: str, prefijo: str = "") -> str:
    """Codifica una ruta de asset (puede contener espacios) para usarla en una URL."""
    return prefijo + quote(ruta, safe="/")


def miniatura(ruta: str) -> str:
    """Ruta del nivel pequeño (assets/sm/) para tarjetas y miniaturas."""
    return re.sub(r"^assets/", "assets/sm/", ruta)


def nivel_medio(ruta: str) -> str:
    """Ruta del nivel intermedio (assets/md/): foto principal de la ficha en pantallas estrechas."""
    return re.sub(r"^assets/", "assets/md/", ruta)


def avif(ruta: str) -> str:
    return re.sub(r"\.(webp|png|jpe?g)$", ".avif", ruta, flags=re.I)


def precio_de(p: dict, color: str | None = None) -> float:
    """Precio del producto o, si el color elegido tiene precio propio (p. ej. un árbol con luz LED), el de ese color."""
    c = next((c for c in p.get("colores") or [] if c["nombre"] == color), None)
    return c["precio"] if c and c.get("precio") is not None else p["precio"]


def precios(p: dict) -> list[float]:
    """Precios distintos del producto (más de uno si algún color tiene precio propio), de menor a mayor."""
    return sorted({precio_de(p, c["nombre"]) for c in p.get("colores") or []} or {p["precio"]})


def precio_txt(p: dict) -> str:
    if p.get("requiereCotizacion"):
        return "Cotizar"
    lista = precios(p)
    return f"Desde S/ {lista[0]:.2f}" if len(lista) > 1 else f"S/ {lista[0]:.2f}"


# Disponibilidad -> frase del mensaje de WhatsApp, etiqueta visible y valor schema.org (igual que en catalogo.js).
DISPONIBILIDAD = {
    "A pedido": ("Es un producto elaborado a pedido y deseo consultar el costo de envío.", "", "https://schema.org/MadeToOrder"),
    "En stock": ("Figura en stock y deseo consultar el costo de envío.", "En stock", "https://schema.org/InStock"),
    "Agotado": ("Figura como agotado; quisiera saber si pueden elaborarlo y el costo de envío.", "Agotado", "https://schema.org/OutOfStock"),
}


def texto_disponibilidad(p: dict) -> str:
    return DISPONIBILIDAD[p.get("disponibilidad", "A pedido")][0]


def activos(todos: list[dict]) -> list[dict]:
    """Productos visibles en el catálogo (los ocultos conservan su ficha, pero no se listan)."""
    return [q for q in todos if q.get("activo", True)]


def mensaje_whatsapp(p: dict, color: str | None, enlace: str) -> str:
    col = f" (Color: {color})" if color else ""
    if p.get("requiereCotizacion"):
        base = f"Hola, me interesa cotizar el modelo 3D: {p['nombre']}{col}."
    else:
        base = f"Hola, me interesa el modelo 3D: {p['nombre']}{col} - Precio: S/ {precio_de(p, color):.2f} (incluye IGV)."
    return f"{base} {texto_disponibilidad(p)}\n{enlace}"


def url_whatsapp(p: dict, color: str | None, enlace: str) -> str:
    return f"https://api.whatsapp.com/send?phone={WHATSAPP}&text={quote(mensaje_whatsapp(p, color, enlace), safe='')}"


def imagen_principal(p: dict) -> str:
    return p["colores"][0]["img"] if p.get("colores") else p["imagenes"][0]


def galeria(p: dict) -> list[dict]:
    """Medios de la galería: una entrada por color si hay colores; si no, las imágenes."""
    if p.get("colores"):
        return [{"src": c["img"], "etiqueta": c["nombre"]} for c in p["colores"]]
    return [{"src": s, "etiqueta": f"Foto {i + 1}"} for i, s in enumerate(p["imagenes"])]


def descripcion_meta(p: dict) -> str:
    partes = [p["descripcion"].strip().replace("\n", " ")]
    if not p.get("requiereCotizacion"):
        lista = precios(p)
        rango = f"S/ {lista[0]:.2f} a S/ {lista[-1]:.2f} según el color" if len(lista) > 1 else f"S/ {lista[0]:.2f}"
        partes.append(f"Precio {rango} (incluye IGV).")
    partes.append("Elaborado a pedido en S3D; medidas y colores personalizables.")
    texto = " ".join(partes)
    return texto if len(texto) <= 300 else texto[:297].rstrip() + "…"


def fotos_extra(p: dict) -> list[str]:
    """Fotos de un producto con colores que no son la foto de ningún color (se muestran como miniaturas aparte)."""
    if not p.get("colores"):
        return []
    de_color = {c["img"] for c in p["colores"]}
    return [s for s in dict.fromkeys(p["imagenes"]) if s not in de_color]


def json_ld_producto(p: dict, url: str) -> str:
    imagenes = [BASE_URL + url_ruta(s) for s in dict.fromkeys([g["src"] for g in galeria(p)] + fotos_extra(p))]
    datos = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": p["nombre"],
        "image": imagenes,
        "description": p["descripcion"].strip(),
        "sku": f"S3D-{p['id']}",
        "category": p["categoria"],
        "material": p["material"],
        "brand": {"@type": "Brand", "name": "S3D"},
        "url": url,
    }
    if p.get("medida"):
        datos["size"] = p["medida"]
    if not p.get("requiereCotizacion"):
        lista = precios(p)
        datos["offers"] = {
            "@type": "Offer",
            "url": url,
            "priceCurrency": "PEN",
            "price": f"{lista[0]:.2f}",
            "itemCondition": "https://schema.org/NewCondition",
            "availability": DISPONIBILIDAD[p.get("disponibilidad", "A pedido")][2],
            "seller": {"@type": "Organization", "name": "S3D"},
        }
        if len(lista) > 1:   # precio según el color: rango de precios
            datos["offers"] = {**datos["offers"], "@type": "AggregateOffer", "lowPrice": f"{lista[0]:.2f}",
                               "highPrice": f"{lista[-1]:.2f}", "offerCount": len(p["colores"])}
            del datos["offers"]["price"]
    migas = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Catálogo", "item": BASE_URL},
            {"@type": "ListItem", "position": 2, "name": p["categoria"], "item": f"{BASE_URL}?categoria={quote(p['categoria'])}"},
            {"@type": "ListItem", "position": 3, "name": p["nombre"], "item": url},
        ],
    }
    return "\n".join(
        f'    <script type="application/ld+json">{json.dumps(d, ensure_ascii=False)}</script>' for d in (datos, migas)
    )


def tarjeta_relacionada(p: dict) -> str:
    img = imagen_principal(p)
    return f"""                <a class="pp-related-card" href="../{esc(p['slug'])}/" data-evento="ficha_relacionado" data-producto="{esc(p['nombre'])}">
                    <picture><source srcset="{esc(url_ruta(avif(miniatura(img)), '../../'))}" type="image/avif"><img src="{esc(url_ruta(miniatura(img), '../../'))}" alt="{esc(p['nombre'])}" loading="lazy" decoding="async"></picture>
                    <strong>{esc(p['nombre'])}</strong>
                    <span>{esc(precio_txt(p))}</span>
                </a>"""


def leer_mas_pedidos(todos: list[dict]) -> list[dict]:
    """Productos de mas-pedidos.json en su orden, solo los visibles y no agotados (la cola de redes usa la lista entera)."""
    ruta = ROOT / "mas-pedidos.json"
    ids = json.loads(ruta.read_text(encoding="utf-8")).get("ids", []) if ruta.exists() else []
    por_id = {p["id"]: p for p in activos(todos) if p.get("disponibilidad") != "Agotado"}
    return [por_id[i] for i in ids if i in por_id]


def es_mas_pedido(p: dict) -> bool:
    return any(q["id"] == p["id"] for q in MAS_PEDIDOS[:MAS_PEDIDOS_ETIQUETA])


def bloque_mas_pedidos() -> str:
    """Sección «Lo más pedido» de la portada (vacía si nadie llega al mínimo de pedidos)."""
    lista = MAS_PEDIDOS[:MAS_PEDIDOS_ETIQUETA]
    if not lista:
        return ""
    tarjetas = "\n".join(
        f"""        <a class="mas-pedidos-card" href="producto/{esc(p['slug'])}/" data-evento="ficha_mas_pedidos" data-producto="{esc(p['nombre'])}">
            <picture><source srcset="{esc(url_ruta(avif(miniatura(imagen_principal(p)))))}" type="image/avif"><img src="{esc(url_ruta(miniatura(imagen_principal(p))))}" alt="" loading="lazy" decoding="async" width="160" height="200"></picture>
            <span class="mas-pedidos-num">{i}</span>
            <strong>{esc(p['nombre'])}</strong>
            <span class="mas-pedidos-precio">{esc(precio_txt(p))}</span>
        </a>"""
        for i, p in enumerate(lista, 1)
    )
    ids = ",".join(str(p["id"]) for p in lista)
    return f"""<section id="mas-pedidos" class="mas-pedidos no-print" aria-labelledby="mas-pedidos-titulo" data-ids="{ids}">
    <div class="mas-pedidos-cab">
        <h2 id="mas-pedidos-titulo"><svg class="ico" aria-hidden="true"><use href="#i-sparkles"/></svg>Lo más pedido</h2>
        <p>Lo que más nos pidieron en los últimos 30 días.</p>
    </div>
    <div class="mas-pedidos-lista">
{tarjetas}
    </div>
</section>
"""


def relacionados(p: dict, todos: list[dict], n: int = 4) -> list[dict]:
    """«También te puede gustar»: los siguientes de la misma categoría (dando la vuelta al final del catálogo) y, si
    no alcanzan, los de otras categorías con el precio más parecido."""
    mismos = [q for q in activos(todos) if q["categoria"] == p["categoria"] and q["id"] != p["id"]]
    idx = next((i for i, q in enumerate(todos) if q["id"] == p["id"]), 0)
    orden = sorted(mismos, key=lambda q: (todos.index(q) - idx) % len(todos))[:n]
    if len(orden) < n:
        ref = precios(p)[0] if p.get("precio") and not p.get("requiereCotizacion") else None
        otros = [q for q in activos(todos) if q["categoria"] != p["categoria"] and q["id"] != p["id"]]
        if ref is not None:
            otros.sort(key=lambda q: abs(precios(q)[0] - ref) if q.get("precio") and not q.get("requiereCotizacion") else float("inf"))
        orden += otros[: n - len(orden)]
    return orden


def pagina(p: dict, todos: list[dict]) -> str:
    slug = p["slug"]
    url = f"{BASE_URL}producto/{slug}/"
    medios = galeria(p)
    principal = medios[0]["src"]
    og_img = BASE_URL + url_ruta(principal)
    repetido = sum(1 for q in todos if q["nombre"] == p["nombre"]) > 1
    nombre_titulo = f"{p['nombre']} {p['medida']}" if repetido and p.get("medida") else p["nombre"]
    titulo = f"{nombre_titulo} | {p['categoria']} en 3D | S3D"
    desc = descripcion_meta(p)
    tiene_colores = bool(p.get("colores"))

    miniaturas = ""
    if tiene_colores:
        botones = "\n".join(
            f"""                    <button type="button" class="pp-swatch{' is-active' if i == 0 else ''}" data-pp-color="{esc(c['nombre'])}" data-img="{esc(url_ruta(c['img'], '../../'))}" data-wa="{esc(url_whatsapp(p, c['nombre'], url))}" data-precio="{'' if p.get('requiereCotizacion') else f"{precio_de(p, c['nombre']):.2f}"}" style="background-color:{esc(c['hex'])}" aria-label="Color {esc(c['nombre'])}" aria-pressed="{'true' if i == 0 else 'false'}" title="{esc(c['nombre'])}"></button>"""
            for i, c in enumerate(p["colores"])
        )
        miniaturas = f"""                <div class="pp-colors" role="group" aria-label="Colores disponibles">
                    <p>Color: <strong id="pp-color-name">{esc(p['colores'][0]['nombre'])}</strong></p>
                    <div class="pp-swatches">
{botones}
                    </div>
                </div>"""
    if tiene_colores:
        # Con colores, las miniaturas solo aparecen si hay fotos extra o video: todas las fotos (la del color primero).
        con_miniaturas = bool(fotos_extra(p) or p.get("video"))
        medios = [{"src": s, "etiqueta": f"Foto {i + 1}"} for i, s in enumerate(dict.fromkeys([p["colores"][0]["img"]] + p["imagenes"]))]
    else:
        con_miniaturas = len(medios) > 1 or bool(p.get("video"))
    if con_miniaturas:
        thumbs = "\n".join(
            f"""                    <button type="button" class="pp-thumb{' is-active' if i == 0 else ''}" data-pp-thumb data-src="{esc(url_ruta(m['src'], '../../'))}" aria-label="Ver {esc(m['etiqueta'].lower())}"{' aria-current="true"' if i == 0 else ''}><picture><source srcset="{esc(url_ruta(avif(miniatura(m['src'])), '../../'))}" type="image/avif"><img src="{esc(url_ruta(miniatura(m['src']), '../../'))}" alt="" loading="lazy" decoding="async"></picture></button>"""
            for i, m in enumerate(medios)
        )
        if p.get("video"):
            thumbs += f"""
                    <button type="button" class="pp-thumb pp-thumb-video" data-pp-video aria-label="Ver video del producto"><span aria-hidden="true">▶</span></button>"""
        miniaturas += f"""{chr(10) if miniaturas else ""}                <div class="pp-thumbs" aria-label="Miniaturas">
{thumbs}
                </div>"""

    video = (
        f"""                <video id="pp-video" class="pp-video" src="{esc(url_ruta(p['video'], '../../'))}" controls playsinline preload="none" hidden></video>"""
        if p.get("video")
        else ""
    )

    datos = [("Medida publicada", p.get("medida")), ("Material", p.get("material")), ("Tipo", p.get("tipo")), ("Colección", p.get("coleccion"))]
    ficha = "\n".join(
        f"                    <div><dt>{k}</dt><dd>{esc(str(v))}</dd></div>" for k, v in datos if v
    )
    color0 = p["colores"][0]["nombre"] if tiene_colores else None
    precio_html = (
        '<span class="pp-price-main">Cotizar</span>'
        if p.get("requiereCotizacion")
        else f'<span class="pp-price-main"><small>S/</small> <span id="pp-price-value">{precio_de(p, color0):.2f}</span></span><span class="pp-price-note">Incluye IGV · {"según el color elegido" if len(precios(p)) > 1 else "según la medida publicada"}</span>'
    )
    boton = "Cotizar por WhatsApp" if p.get("requiereCotizacion") else "Comprar por WhatsApp"
    rel = relacionados(p, todos)
    bloque_rel = (
        f"""        <section class="pp-related" aria-labelledby="pp-related-title">
            <h2 id="pp-related-title">También te puede gustar</h2>
            <div class="pp-related-grid">
{chr(10).join(tarjeta_relacionada(q) for q in rel)}
            </div>
        </section>"""
        if rel
        else ""
    )
    cat_q = quote(p["categoria"])
    opciones_color = "".join(f'<option value="{esc(c["nombre"])}">{esc(c["nombre"])}</option>' for c in p.get("colores", []))
    campo_color = (
        f"""<label for="cq-color">Color</label>
                        <select id="cq-color" name="color"><option value="">Sin preferencia</option>{opciones_color}<option value="__otro">Otro (lo detallo en las notas)</option></select>"""
        if opciones_color
        else """<label for="cq-color">Color o colores</label>
                        <input id="cq-color" name="color" type="text" maxlength="80" placeholder="Ej.: negro con detalles dorados">"""
    )
    abierto = " open" if p.get("requiereCotizacion") or not p.get("precio") else ""
    cotizador = f"""                <details class="pp-cotizador"{abierto}>
                    <summary><svg class="ico" aria-hidden="true"><use href="#i-pencil-ruler"/></svg><span>Personalizar o cambiar la medida</span><svg class="ico pp-flecha" aria-hidden="true"><use href="#i-chevron-down"/></svg></summary>
                    <form id="pp-cotizador" class="pp-form" novalidate>
                        <p class="pp-form-intro">Cuéntanos qué necesitas y te cotizamos por WhatsApp. El precio publicado corresponde a la medida publicada ({esc(p.get('medida') or '—')}).</p>
                        <label for="cq-medida">Medida que necesitas</label>
                        <input id="cq-medida" name="medida" type="text" maxlength="80" placeholder="Ej.: 10 cm más grande">
                        {campo_color}
                        <label for="cq-texto">Nombre o texto a incluir <span>(opcional)</span></label>
                        <input id="cq-texto" name="texto" type="text" maxlength="80" placeholder="Ej.: el nombre de tu mascota">
                        <label for="cq-notas">Otros detalles <span>(opcional)</span></label>
                        <textarea id="cq-notas" name="notas" rows="3" maxlength="400" placeholder="Cuéntanos cualquier otro detalle que quieras agregar"></textarea>
                        <button type="submit" class="pp-form-enviar"><svg class="ico" aria-hidden="true"><use href="#i-send"/></svg>Pedir cotización por WhatsApp</button>
                    </form>
                </details>"""
    marca_temporada = (
        f'\n                <p class="pp-temporada-tag con-temporada"><svg class="ico" aria-hidden="true"><use href="#i-tree"/></svg>{esc(TEMPORADA["titulo"])}</p>'
        if es_de_temporada(p) else ""
    )
    if es_mas_pedido(p):
        marca_temporada += '\n                <p class="pp-mas-pedido"><svg class="ico" aria-hidden="true"><use href="#i-sparkles"/></svg>Lo más pedido</p>'
    # Productos que también se diseñan en el personalizador (/llavero/): enlace con su modelo ya elegido.
    modelo_llavero = next((m["id"] for m in (LLAVERO or {}).get("modelos", []) if m.get("productoId") == p["id"]), None)
    disena = (
        f'                <a class="pp-disena" href="../../llavero/?modelo={esc(modelo_llavero)}" data-evento="llavero_desde_ficha" data-producto="{esc(p["nombre"])}"><svg class="ico" aria-hidden="true"><use href="#i-wand-sparkles"/></svg><span>Diseña el tuyo: mira cómo queda con tu nombre y el precio por cantidad</span></a>\n'
        if modelo_llavero else ""
    )
    fecha_attr = f' data-fecha-alta="{esc(p["fechaAlta"])}"' if p.get("fechaAlta") else ""
    tamano = dibujo_tamano(p.get("medida"))
    tamano = tamano + "\n" if tamano else ""
    precio_barra = "A cotizar" if p.get("requiereCotizacion") else f"S/ {precio_de(p, color0):.2f}"
    etiqueta = DISPONIBILIDAD[p.get("disponibilidad", "A pedido")][1]
    clase_disp = "pp-disp-stock" if etiqueta == "En stock" else "pp-disp-agotado"
    etiqueta_disp = f'\n                <p class="pp-disp {clase_disp}">{esc(etiqueta)}</p>' if etiqueta else ""
    aviso_pausa = (
        '\n                <p class="pp-pausado" role="status">Este producto no está disponible en el catálogo por ahora. Escríbenos si te interesa o <a href="../../#catalogo">mira el catálogo</a>.</p>'
        if not p.get("activo", True) else ""
    )

    return f"""<!DOCTYPE html>
<html lang="es"{html_temporada()}>
<head>
    <meta charset="UTF-8">
    {META_CSP}{script_temporada("../../")}
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{esc(titulo)}</title>
    <meta name="description" content="{esc(desc)}">
    <link rel="canonical" href="{esc(url)}">
    <meta property="og:type" content="product">
    <meta property="og:locale" content="es_PE">
    <meta property="og:site_name" content="S3D">
    <meta property="og:title" content="{esc(nombre_titulo)} | S3D">
    <meta property="og:description" content="{esc(desc)}">
    <meta property="og:url" content="{esc(url)}">
    <meta property="og:image" content="{esc(og_img)}">
    <meta property="og:image:alt" content="{esc(p['nombre'])}">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{esc(nombre_titulo)} | S3D">
    <meta name="twitter:description" content="{esc(desc)}">
    <meta name="twitter:image" content="{esc(og_img)}">
    <meta name="theme-color" content="#002244">
    <link rel="icon" href="../../assets/logo-96.webp" type="image/webp">
    <link rel="apple-touch-icon" href="../../assets/logo-192.png">
    <link rel="preload" href="../../assets/fonts/manrope-latin.woff2" as="font" type="font/woff2" crossorigin>
    <link rel="preload" href="../../assets/fonts/spacegrotesk-latin.woff2" as="font" type="font/woff2" crossorigin>
    <link rel="stylesheet" href="../../fonts.css?v=1">
    <link rel="stylesheet" href="../../chrome.css?v=10">
    <link rel="stylesheet" href="../../producto.css?v=14">
{json_ld_producto(p, url)}
</head>
<body>
{sangrar(chrome_superior("../../"))}

    <main class="pp-main">
        <nav class="pp-breadcrumb" aria-label="Ruta">
            <a href="../../#catalogo">Catálogo</a><span aria-hidden="true">/</span>
            <a href="../../?categoria={cat_q}#catalogo">{esc(p['categoria'])}</a><span aria-hidden="true">/</span>
            <span aria-current="page">{esc(p['nombre'])}</span>
        </nav>

        <article class="pp-product{' pp-temporada' if es_de_temporada(p) else ''}" data-producto="{esc(p['nombre'])}" data-id="{p['id']}" data-slug="{esc(p['slug'])}" data-precio="{'' if p.get('requiereCotizacion') or not p.get('precio') else precio_de(p, color0)}" data-cotizar="{'1' if p.get('requiereCotizacion') or not p.get('precio') else ''}" data-medida="{esc(p.get('medida') or '')}" data-imagen="{esc(miniatura(imagen_principal(p)))}" data-precio-txt="{esc(precio_txt(p))}" data-meta-tipo="{'product_group' if tiene_colores else 'product'}"{fecha_attr}>
            <div class="pp-gallery">
                <div class="pp-stage" id="pp-stage" role="button" tabindex="0" aria-label="Ampliar imagen en alta resolución">
                    <span class="pp-ribbon" data-new hidden aria-hidden="true"><span>Nuevo</span></span>
                    <picture id="pp-picture"><source data-md media="(max-width: 859px)" srcset="{esc(url_ruta(avif(nivel_medio(principal)), '../../'))}" type="image/avif"><source data-md media="(max-width: 859px)" srcset="{esc(url_ruta(nivel_medio(principal), '../../'))}" type="image/webp"><source id="pp-main-src" srcset="{esc(url_ruta(avif(principal), '../../'))}" type="image/avif"><img id="pp-main-img" src="{esc(url_ruta(principal, '../../'))}" alt="{esc(p['nombre'])}" fetchpriority="high" decoding="async"></picture>
{video}
                </div>
{miniaturas}
            </div>

            <div class="pp-info">
                <p class="pp-new" data-new hidden>Producto nuevo en S3D</p>{marca_temporada}
                <p class="pp-kicker">{esc(p.get('coleccion') or p['categoria'])}</p>
                <h1>{esc(p['nombre'])}</h1>
                <div class="pp-price">{precio_html}</div>{etiqueta_disp}{aviso_pausa}
{sangrar(bloque_promesa("../../"), 16)}                <p class="pp-desc">{esc(p['descripcion'].strip())}</p>
                <dl class="pp-facts">
{ficha}
                </dl>
{tamano}                <a id="pp-buy" class="pp-buy" data-producto="{esc(p['nombre'])}" href="{esc(url_whatsapp(p, color0, url))}" target="_blank" rel="noopener noreferrer">{boton}</a>
                <div class="pp-acciones">
                    <button type="button" class="pp-add" id="pp-add"><svg class="ico" aria-hidden="true"><use href="#i-plus"/></svg><span>Añadir al pedido</span></button>
                    <button type="button" class="pp-icono" id="pp-fav" aria-pressed="false" aria-label="Guardar en favoritos" title="Guardar en favoritos"><svg class="ico" aria-hidden="true"><use href="#i-heart"/></svg></button>
                    <button type="button" class="pp-icono" id="pp-share" aria-label="Compartir este producto" title="Compartir"><svg class="ico" aria-hidden="true"><use href="#i-share-2"/></svg></button>
                </div>
{disena}{sangrar(plantilla("pagos", "../../"), 16)}                <ul class="pp-perks">
                    <li>Todos los productos se elaboran a pedido en nuestro taller</li>
                    <li>El precio corresponde a la medida publicada; si lo quieres más grande o más pequeño, el costo varía</li>
                    <li>Personalizable: medidas, colores y detalles. Escríbenos y lo evaluamos</li>
                </ul>
                <details class="pp-envios">
                    <summary><svg class="ico" aria-hidden="true"><use href="#i-send"/></svg><span>Costos de envío <small>{esc(resumen_envios())}</small></span><svg class="ico pp-flecha" aria-hidden="true"><use href="#i-chevron-down"/></svg></summary>
{sangrar(tabla_envios(), 20)}                </details>
{cotizador}
            </div>
        </article>

{bloque_rel}
        <section class="pp-related pp-vistos" id="pp-vistos" aria-labelledby="pp-vistos-title" hidden>
            <h2 id="pp-vistos-title">Vistos recientemente</h2>
            <div class="pp-related-grid"></div>
        </section>
    </main>

    <div class="pp-barra no-print" id="pp-barra" hidden>
        <div class="pp-barra-info"><strong>{esc(p['nombre'])}</strong><span id="pp-barra-precio">{esc(precio_barra)}</span></div>
        <button type="button" class="pp-barra-btn" id="pp-barra-btn"><svg class="ico" aria-hidden="true"><use href="#i-whatsapp"/></svg>{"Cotizar" if p.get("requiereCotizacion") else "Pedir"} por WhatsApp</button>
    </div>

{sangrar(chrome_pie("../../"))}

    <script src="../../chrome.js?v=2" defer></script>
    <script src="../../tienda.js?v=3" defer></script>
    <script src="../../analytics.js?v=8" defer></script>
    <script src="../../producto.js?v=13" defer></script>
</body>
</html>
"""


def actualizar_chrome_indice() -> None:
    """Mantiene la cabecera y el pie de index.html idénticos a los de las fichas (misma plantilla)."""
    indice = ROOT / "index.html"
    contenido = indice.read_text(encoding="utf-8")
    bloques = {"top": sangrar(chrome_superior("")), "pie": sangrar(chrome_pie("")), "pagos": sangrar(plantilla("pagos", ""), 12),
               "promesa": sangrar(f'<div class="promesa-portada no-print">\n{sangrar(bloque_promesa(""))}</div>\n'),
               "envios": sangrar(bloque_envios_portada(), 12), "rangos": sangrar(opciones_rangos(), 28),
               "masPedidos": sangrar(bloque_mas_pedidos())}
    for clave, (inicio, fin) in CHROME_MARCAS.items():
        nuevo = f"    {inicio}\n{bloques[clave]}    {fin}"
        if inicio in contenido:
            contenido = re.sub(re.escape(inicio) + r".*?" + re.escape(fin), lambda _: nuevo.strip(), contenido, flags=re.S)
        elif clave not in ("top", "pie"):
            continue  # las marcas se colocan una vez a mano en index.html
        else:
            if clave == "top":
                a = contenido.index('    <div class="announcement-bar')
                b = contenido.index("</nav>", a) + len("</nav>\n")
            else:
                a = contenido.index('    <footer id="contacto"')
                b = contenido.index("</footer>", a) + len("</footer>")
            contenido = contenido[:a] + nuevo + ("\n" if clave == "top" else "") + contenido[b:]
    indice.write_text(contenido, encoding="utf-8")


def actualizar_csp_indice() -> None:
    """Escribe (o actualiza) la política CSP en index.html, la misma que llevan las páginas generadas."""
    indice = ROOT / "index.html"
    contenido = indice.read_text(encoding="utf-8")
    if 'http-equiv="Content-Security-Policy"' in contenido:
        contenido = re.sub(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">', lambda _: META_CSP, contenido, count=1)
    else:
        contenido = contenido.replace('<meta charset="UTF-8">\n', f'<meta charset="UTF-8">\n    {META_CSP}\n', 1)
    indice.write_text(contenido, encoding="utf-8")


def actualizar_temporada_indice() -> None:
    """Pone en index.html los atributos de temporada en <html> y temporada.js en <head> (o los quita)."""
    indice = ROOT / "index.html"
    contenido = re.sub(r'<html lang="es"[^>]*>', lambda _: f'<html lang="es"{html_temporada()}>', indice.read_text(encoding="utf-8"), count=1)
    contenido = re.sub(r'\n *<script src="temporada\.js[^"]*"></script>', "", contenido)
    contenido = contenido.replace(META_CSP, META_CSP + script_temporada(""), 1)
    indice.write_text(contenido, encoding="utf-8")


def sincronizar_contacto() -> None:
    """Lleva el número de config.json a las partes que no salen de plantillas: el resto de index.html y tienda.js."""
    indice = ROOT / "index.html"
    texto = re.sub(r"phone=\d+", f"phone={WHATSAPP}", indice.read_text(encoding="utf-8"))
    texto = re.sub(r"\+\d{2} \d{3} \d{3} \d{3}", WHATSAPP_VISIBLE, texto)
    indice.write_text(texto, encoding="utf-8")
    tienda = ROOT / "tienda.js"
    texto = re.sub(r"const WHATSAPP = '\d+';", f"const WHATSAPP = '{WHATSAPP}';", tienda.read_text(encoding="utf-8"))
    texto = re.sub(r"const PEDIDOS_URL = '[^'\n]*';", lambda _: f"const PEDIDOS_URL = '{PEDIDOS_URL}';", texto)
    tienda.write_text(texto, encoding="utf-8")
    analitica = ROOT / "analytics.js"
    analitica.write_text(re.sub(r"pixelId: '\d*'", f"pixelId: '{META_PIXEL}'", analitica.read_text(encoding="utf-8")), encoding="utf-8")


def actualizar_itemlist(todos: list[dict]) -> None:
    indice = ROOT / "index.html"
    contenido = indice.read_text(encoding="utf-8")
    elementos = [
        {"@type": "ListItem", "position": i + 1, "url": f"{BASE_URL}producto/{p['slug']}/", "name": p["nombre"]}
        for i, p in enumerate(activos(todos))
    ]
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": "Catálogo S3D", "numberOfItems": len(elementos), "itemListElement": elementos}
    bloque = f'{ITEMLIST_START}\n    <script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>\n    {ITEMLIST_END}'
    if ITEMLIST_START in contenido:
        contenido = re.sub(re.escape(ITEMLIST_START) + r".*?" + re.escape(ITEMLIST_END), lambda _: bloque, contenido, flags=re.S)
    else:
        contenido = contenido.replace("    <link rel=\"preload\" href=\"assets/fonts/manrope-latin.woff2\" as=\"font\" type=\"font/woff2\" crossorigin>", f"    {bloque}\n\n    <link rel=\"preload\" href=\"assets/fonts/manrope-latin.woff2\" as=\"font\" type=\"font/woff2\" crossorigin>", 1)
    indice.write_text(contenido, encoding="utf-8")


# Fecha de la política de privacidad: actualizarla a mano cuando cambie el texto (así la generación es reproducible).
FECHA_PRIVACIDAD = "24/11/2026"
FECHA_TERMINOS = "21/11/2026"

ORDEN_CATEGORIAS = ["Muñecos Coleccionables", "Adornos", "Holders", "Barbería", "Mascota", "Llaveros", "Line Art", "Iluminación LED 3D", "Dummy", "Accesorios"]


def pagina_estatica(titulo: str, descripcion: str, base: str, canonical: str | None, cuerpo: str, robots: str | None = None, base_href: str | None = None, cabeza: str = "", scripts: str = "") -> str:
    """Página informativa con la misma cabecera y pie que el resto del sitio."""
    etiqueta_base = f'    <base href="{esc(base_href)}">\n' if base_href else ""
    meta_robots = f'    <meta name="robots" content="{robots}">\n' if robots else ""
    enlace_canonico = f'    <link rel="canonical" href="{esc(canonical)}">\n' if canonical else ""
    return f"""<!DOCTYPE html>
<html lang="es"{html_temporada()}>
<head>
    <meta charset="UTF-8">
    {META_CSP}{script_temporada(base)}
{etiqueta_base}    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{esc(titulo)}</title>
    <meta name="description" content="{esc(descripcion)}">
{meta_robots}{enlace_canonico}{cabeza}    <meta name="theme-color" content="#002244">
    <link rel="icon" href="{base}assets/logo-96.webp" type="image/webp">
    <link rel="apple-touch-icon" href="{base}assets/logo-192.png">
    <link rel="preload" href="{base}assets/fonts/manrope-latin.woff2" as="font" type="font/woff2" crossorigin>
    <link rel="preload" href="{base}assets/fonts/spacegrotesk-latin.woff2" as="font" type="font/woff2" crossorigin>
    <link rel="stylesheet" href="{base}fonts.css?v=1">
    <link rel="stylesheet" href="{base}chrome.css?v=10">
    <link rel="stylesheet" href="{base}paginas.css?v=3">
</head>
<body>
{sangrar(chrome_superior(base))}
    <main class="pg-main">
{cuerpo}
    </main>

{sangrar(chrome_pie(base))}
    <script src="{base}chrome.js?v=2" defer></script>
{scripts}    <script src="{base}analytics.js?v=8" defer></script>
</body>
</html>
"""


def pagina_privacidad() -> str:
    hoy = FECHA_PRIVACIDAD
    # Solo cuando el registro de pedidos está encendido (config.json «pedidosUrl»).
    registro = """

        <h2>Registro de tus pedidos</h2>
        <p>Cuando pulsas &laquo;Comprar&raquo;, envías tu lista de pedido o pides una cotización, guardamos en una hoja de cálculo de S3D (Google) un <strong>código de pedido</strong> (por ejemplo, S3D-7K4Q2), los productos, cantidades, colores o medidas elegidos, el total referencial, la página desde la que pediste y la fecha. Ese mismo código aparece al inicio de tu mensaje de WhatsApp para que podamos darte seguimiento. <strong>No guardamos tu nombre ni tu teléfono</strong> en ese registro.</p>""" if PEDIDOS_URL else ""
    # Solo con el píxel de Meta encendido (config.json «metaPixel»): se carga únicamente si el visitante acepta.
    pixel = """

        <h2>Cookies de Meta para nuestros anuncios</h2>
        <p>Anunciamos S3D en Facebook e Instagram. Para saber si esos anuncios funcionan y mostrarlos a personas a quienes puedan interesar, usamos el <strong>píxel de Meta</strong>, que guarda cookies en tu navegador y envía a Meta qué páginas y productos ves y cuándo pulsas &laquo;Comprar&raquo;, &laquo;Añadir al pedido&raquo; o escribes por WhatsApp. <strong>Solo se activa si pulsas &laquo;Aceptar&raquo;</strong> en el aviso de cookies; si lo rechazas, el sitio funciona igual. Puedes cambiar tu decisión cuando quieras con &laquo;Preferencias de cookies&raquo; al pie de cada página. Meta trata esos datos según su propia <a href="https://www.facebook.com/privacy/policy/" target="_blank" rel="noopener noreferrer">política de privacidad</a>.</p>""" if META_PIXEL else ""
    tercero_meta = """
            <li><strong>Meta (Facebook e Instagram)</strong>: el píxel de anuncios, solo si lo aceptas.</li>""" if META_PIXEL else ""
    tercero_google = """
            <li><strong>Google (Apps Script y Hojas de cálculo)</strong>: guarda el registro de pedidos descrito arriba.</li>""" if PEDIDOS_URL else ""
    cuerpo = f"""        <p class="pg-kicker">Transparencia</p>
        <h1>Política de privacidad</h1>
        <p class="pg-actualizado">Última actualización: {hoy}</p>
        <p>En S3D queremos que sepas con claridad qué información se usa cuando visitas este sitio y cuando nos escribes para hacer un pedido.</p>

        <h2>Qué medimos</h2>
        <p>Usamos <strong>Umami</strong>, un servicio de estadísticas pensado para la privacidad, para saber de forma <strong>anónima y agregada</strong> cuántas personas visitan el sitio y qué productos o categorías despiertan más interés (por ejemplo, qué producto se abre más o qué se busca). Esta medición:</p>
        <ul>
            <li>no usa cookies de seguimiento ni de publicidad;</li>
            <li>no identifica a las personas ni guarda tu nombre, correo o teléfono;</li>
            <li>respeta la opción &laquo;No rastrear&raquo; de tu navegador.</li>
        </ul>

        <h2>Qué se guarda solo en tu dispositivo</h2>
        <p>Tu lista de pedido, tus productos favoritos, los últimos productos que viste{" y tu decisión sobre las cookies" if META_PIXEL else ""} se guardan únicamente en tu navegador (almacenamiento local). No se envían a ningún servidor nuestro y puedes borrarlos cuando quieras limpiando los datos del sitio.</p>

        <h2>Cuando nos escribes por WhatsApp o correo</h2>
        <p>Al pulsar &laquo;Comprar&raquo;, &laquo;Pedir por WhatsApp&raquo; o enviar tu lista de pedido, se abre WhatsApp con un mensaje ya redactado. Desde ese momento la conversación se rige por las condiciones de WhatsApp. Usamos los datos que nos compartas (por ejemplo, tu nombre, tu número y tu dirección de entrega) <strong>solo para atender tu pedido</strong> y no los cedemos a terceros.</p>{registro}{pixel}

        <h2>Servicios de terceros</h2>
        <ul>
            <li><strong>GitHub Pages</strong>: aloja este sitio.</li>
            <li><strong>Google Maps</strong>: el mapa de nuestra ubicación solo se carga si pulsas «Ver el mapa del taller»; a partir de ese momento Google puede recibir datos técnicos de tu visita.</li>
            <li><strong>Umami</strong>: estadísticas anónimas, como se explica arriba.</li>{tercero_google}{tercero_meta}
        </ul>

        <h2>Nuestras redes sociales</h2>
        <p>S3D publica sus productos en sus propias cuentas de Facebook, Instagram y TikTok mediante las herramientas oficiales de cada plataforma. Esas conexiones solo sirven para publicar nuestro contenido en nuestras cuentas: no leen ni guardan datos de quienes visitan este sitio ni de sus cuentas.</p>

        <h2>Tus derechos y contacto</h2>
        <p>Si quieres consultar, corregir o pedir que eliminemos datos que nos hayas compartido por WhatsApp o correo, escríbenos a <a href="mailto:ventas.s3d@gmail.com">ventas.s3d@gmail.com</a> o por <a href="https://api.whatsapp.com/send?phone={WHATSAPP}" target="_blank" rel="noopener noreferrer">WhatsApp</a>.</p>
        <p class="pg-aviso">Este texto es informativo y puede actualizarse. Si el negocio crece o empieza a recopilar más datos, conviene revisarlo con asesoría legal.</p>"""
    return pagina_estatica("Política de privacidad | S3D", "Qué mide S3D en este sitio (estadísticas anónimas" + (" y, si lo aceptas, el píxel de Meta" if META_PIXEL else ", sin cookies") + "), qué se guarda en tu dispositivo y cómo usamos los datos que compartes por WhatsApp.", "../", f"{BASE_URL}privacidad/", cuerpo)


def pagina_terminos() -> str:
    """Términos y condiciones (los exige TikTok para aprobar la app de publicación). Base a revisar con asesoría legal."""
    wa = f"https://api.whatsapp.com/send?phone={WHATSAPP}"
    cuerpo = f"""        <p class="pg-kicker">Condiciones de compra</p>
        <h1>Términos y condiciones</h1>
        <p class="pg-actualizado">Última actualización: {FECHA_TERMINOS}</p>
        <p>Estos términos explican cómo funcionan los pedidos en <strong>S3D</strong>, taller de impresión 3D en Lima, Perú. Al hacer un pedido aceptas estas condiciones. Si tienes dudas, escríbenos antes de comprar.</p>

        <h2>Este sitio</h2>
        <p>Este sitio es un catálogo: muestra nuestros productos, precios y medidas. Los pedidos se hacen y se confirman por <a href="{wa}" target="_blank" rel="noopener noreferrer">WhatsApp</a> ({esc(WHATSAPP_VISIBLE)}) o por correo a <a href="mailto:ventas.s3d@gmail.com">ventas.s3d@gmail.com</a>. Un pedido queda confirmado cuando acordamos contigo el producto, el precio, la entrega y el pago.</p>

        <h2>Productos a pedido y personalización</h2>
        <ul>
            <li>Elaboramos cada pieza a pedido en nuestro taller. Las fotos son referenciales: por el proceso de impresión 3D, los colores, texturas y acabados pueden variar ligeramente.</li>
            <li>Las medidas publicadas corresponden al precio indicado. Otras medidas, colores, nombres o diseños se cotizan aparte.</li>
            <li>Antes de fabricar un pedido personalizado te confirmamos los detalles por WhatsApp.</li>
        </ul>

        <h2>Precios y pagos</h2>
        <ul>
            <li>Los precios están en soles (S/) e incluyen IGV. El costo de envío no está incluido y se cotiza según tu distrito o provincia.</li>
            <li>Aceptamos Yape, Plin, transferencia bancaria y efectivo. Las condiciones de pago (por ejemplo, si se requiere un adelanto) se acuerdan al confirmar el pedido.</li>
            <li>Los precios pueden cambiar; el que vale es el que acordamos al confirmar tu pedido.</li>
        </ul>

        <h2>Tiempos y entregas</h2>
        <ul>
            <li>El tiempo habitual de elaboración es de un día para otro, según el modelo y la carga de trabajo. Te confirmamos la fecha al hacer el pedido.</li>
            <li>Enviamos a todo el Perú mediante agencias de transporte o coordinamos la entrega en Lima.</li>
        </ul>

        <h2>Cambios, defectos y reclamos</h2>
        <p>Si tu pedido llega dañado o con un defecto de fabricación, escríbenos lo antes posible con fotos del producto. Lo revisamos y, si corresponde, lo reparamos, lo reponemos o te devolvemos el importe. Esto no limita los derechos que te reconoce el Código de Protección y Defensa del Consumidor (Ley 29571). Para cualquier reclamo, escríbenos a <a href="mailto:ventas.s3d@gmail.com">ventas.s3d@gmail.com</a> o por WhatsApp.</p>

        <h2>Marcas y contenido</h2>
        <p>Las fotos y textos de este sitio son de S3D. Los nombres de marcas, personajes o equipos mencionados pertenecen a sus respectivos titulares y se usan solo para describir el producto.</p>

        <h2>Redes sociales</h2>
        <p>Publicamos nuestros productos en nuestras cuentas de Facebook, Instagram y TikTok con las herramientas oficiales de cada plataforma. Al usar esas plataformas también aplican sus propias condiciones. Más detalles en nuestra <a href="../privacidad/">política de privacidad</a>.</p>

        <h2>Cambios a estos términos</h2>
        <p>Podemos actualizar estos términos; la fecha de arriba indica la última versión. Se rigen por las leyes del Perú.</p>
        <p class="pg-aviso">Este texto es informativo y conviene revisarlo con asesoría legal.</p>"""
    return pagina_estatica("Términos y condiciones | S3D", "Cómo funcionan los pedidos en S3D: productos a pedido, precios con IGV, pagos, envíos a todo el Perú y reclamos.", "../", f"{BASE_URL}terminos/", cuerpo)


def tarjeta_pagina(p: dict, base: str) -> str:
    img = miniatura(imagen_principal(p))
    marca = '<em class="pg-card-temporada con-temporada">' + esc(TEMPORADA["titulo"]) + "</em>" if es_de_temporada(p) else ""
    return f"""            <a class="pg-card" href="{base}producto/{esc(p['slug'])}/" data-evento="ficha_regalos" data-producto="{esc(p['nombre'])}">
                <picture><source srcset="{esc(url_ruta(avif(img), base))}" type="image/avif"><img src="{esc(url_ruta(img, base))}" alt="" loading="lazy" decoding="async"></picture>
                {marca}<strong>{esc(p['nombre'])}</strong>
                <span>{esc(precio_txt(p))}</span>
            </a>"""


def pagina_regalos(todos: list[dict]) -> str:
    """Guía de regalos por rango de precio (destino de anuncios). Dentro de cada rango, de menor a mayor precio;
    durante la temporada sus productos llevan la marca (temporada.js decide si se ve)."""
    grupos = [(r, sorted((p for p in activos(todos) if rango_de(p) is r), key=lambda p: (precios(p)[0], p["orden"]))) for r in RANGOS]
    grupos = [(r, ps) for r, ps in grupos if ps]
    chips = "\n".join(f'            <a class="pg-chip" href="#{esc(r["id"])}">{esc(r["titulo"])} <small>({len(ps)})</small></a>' for r, ps in grupos)
    secciones = "\n\n".join(
        f"""        <section class="pg-rango" id="{esc(r['id'])}" aria-labelledby="t-{esc(r['id'])}">
            <div class="pg-rango-cab">
                <h2 id="t-{esc(r['id'])}">{esc(r['titulo'])}</h2>
                <a href="../?precio={quote(r['id'])}#catalogo">Ver en el catálogo</a>
            </div>
            <div class="pg-grid">
{chr(10).join(tarjeta_pagina(p, "../") for p in ps)}
            </div>
        </section>"""
        for r, ps in grupos
    )
    wa = f"https://api.whatsapp.com/send?phone={WHATSAPP}&text={quote('Hola, estoy buscando un regalo impreso en 3D y quisiera una recomendación.', safe='')}"
    llavero = """        <a class="pg-destacado" href="../llavero/" data-evento="llavero_desde_regalos">
            <svg class="ico" aria-hidden="true"><use href="#i-wand-sparkles"/></svg>
            <span><strong>¿Un regalo con su nombre?</strong> Diseña un llavero personalizado y mira cómo queda; por cantidad, ideal para recuerdos.</span>
        </a>
""" if LLAVERO else ""
    cuerpo = f"""        <p class="pg-kicker">Guía de regalos</p>
        <h1>Regalos impresos en 3D por precio</h1>
        <p>Elige tu presupuesto y encuentra el regalo ideal. Todo se fabrica a pedido en nuestro taller de Lima; muchos modelos se pueden personalizar con nombres, colores o medidas.</p>
{sangrar(bloque_promesa("../"), 8)}{llavero}        <nav class="pg-chips" aria-label="Rangos de precio">
{chips}
        </nav>

{secciones}

        <p class="pg-aviso">¿No sabes qué regalar? <a href="{esc(wa)}" target="_blank" rel="noopener noreferrer">Escríbenos por WhatsApp</a>: te recomendamos según la persona y tu presupuesto. Los precios incluyen IGV; el envío se cotiza aparte (<a href="../#envios">ver costos de envío</a>).</p>"""
    return pagina_estatica("Regalos impresos en 3D por precio | S3D", "Guía de regalos de S3D: figuras, adornos, llaveros y más, impresos en 3D en Lima y ordenados por precio. Envíos a todo el Perú.", "../", f"{BASE_URL}regalos/", cuerpo)


def pagina_resena() -> str:
    """Atajo /resena/ (para WhatsApp y el pie): lleva al formulario de reseñas del perfil de Google."""
    destino = esc(RESENAS)
    cuerpo = f"""        <p class="pg-kicker">Tu opinión nos ayuda</p>
        <h1>Gracias por elegir S3D</h1>
        <p>Te llevamos a Google para que dejes tu reseña; solo toma un minuto y ayuda a que más personas nos encuentren.</p>
        <p><a class="pg-btn" href="{destino}" rel="noopener noreferrer">Dejar mi reseña en Google</a></p>"""
    return pagina_estatica("Déjanos tu reseña | S3D", "Cuéntanos qué te pareció tu pedido de S3D en Google.", "../", None, cuerpo,
                           robots="noindex", cabeza=f'    <meta http-equiv="refresh" content="1; url={destino}">\n')


def modelos_llavero(todos: list[dict]) -> list[dict]:
    """Modelos del personalizador con su escala de precios [(desde, precio por unidad), ...]. Un modelo con
    «productoId» toma nombre, ficha y precio de ese producto de la hoja (si está oculto, agotado o sin precio, no
    se ofrece). Las escalas que no bajan el precio se ignoran con un aviso (la hoja nunca debe romper la web)."""
    if not LLAVERO:
        return []
    por_id = {p["id"]: p for p in activos(todos)}
    salida = []
    for m in LLAVERO["modelos"]:
        assert re.fullmatch(r"[a-z0-9-]+", m["id"]), f"id de modelo inválido: {m['id']}"
        if "productoId" in m:
            p = por_id.get(m["productoId"])
            if not p or p.get("disponibilidad") == "Agotado" or p.get("requiereCotizacion") or not p.get("precio"):
                print(f"Aviso: el modelo «{m['nombre']}» del personalizador no se ofrece (producto {m['productoId']} oculto, agotado o sin precio).")
                continue
            base, registro, slug = float(precios(p)[0]), p["nombre"], p["slug"]
        else:
            base, registro, slug = float(m["precio"]), m["registro"], None
        escalas = [(1, base)]
        for e in m.get("escalas", []):
            desde, precio = int(e["desde"]), float(e["precio"])
            if desde > escalas[-1][0] and precio < escalas[-1][1]:
                escalas.append((desde, precio))
            else:
                print(f"Aviso: escala «desde {desde}» de «{m['nombre']}» ignorada (debe ser más cantidad y menor precio que la anterior).")
        salida.append({**m, "registro": registro, "slug": slug, "escalas": escalas})
    return salida


def texto_escalas(escalas: list[tuple[int, float]]) -> list[str]:
    """[(1, 10), (12, 8.5), (50, 7.5)] → ["1 a 11: S/ 10.00", "12 a 49: S/ 8.50", "50 o más: S/ 7.50"]."""
    filas = []
    for i, (desde, precio) in enumerate(escalas):
        hasta = escalas[i + 1][0] - 1 if i + 1 < len(escalas) else None
        rango = (f"{desde}" if hasta == desde else f"{desde} a {hasta}") if hasta else f"{desde} o más"
        filas.append(f"{rango}: S/ {precio:.2f}")
    return filas


def estilos_letras_llavero() -> str:
    """@font-face de las letras del personalizador (archivos propios, licencia OFL), dentro de <head>."""
    reglas = []
    for letra in LLAVERO["letras"]:
        assert (ROOT / letra["archivo"]).is_file(), f"falta la tipografía {letra['archivo']}"
        assert re.fullmatch(r"[A-Za-z0-9 ]+", letra["familia"]), f"familia inválida: {letra['familia']}"
        reglas.append(f"@font-face {{ font-family: '{letra['familia']}'; font-display: swap; src: url('../{letra['archivo']}') format('woff2'); }}")
    return "    <style>\n" + "\n".join(f"        {r}" for r in reglas) + "\n    </style>\n"


def pagina_llavero(todos: list[dict]) -> str:
    """Personalizador «Diseña tu llavero» (D14): el formulario sale completo en el HTML (sirve sin JavaScript);
    llavero.js dibuja la vista previa, calcula el precio por cantidad y arma el pedido de WhatsApp con código S3D."""
    modelos = modelos_llavero(todos)
    colores = LLAVERO["colores"]
    for c in colores:
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", c["hex"]), f"color inválido: {c}"
    maximo = int(LLAVERO["maxLetras"])

    def radio_modelo(i: int, m: dict) -> str:
        escalas = json.dumps([[d, p] for d, p in m["escalas"]])
        return f"""                    <label class="ll-opcion ll-modelo">
                        <input type="radio" name="modelo" value="{esc(m['id'])}" data-nombre="{esc(m['nombre'])}" data-registro="{esc(m['registro'])}" data-escalas="{esc(escalas)}" data-formas="{'1' if m.get('formas') else ''}"{' checked' if i == 0 else ''}>
                        <span><strong>{esc(m['nombre'])}</strong><small>{esc(m['texto'])}</small><em>Desde S/ {m['escalas'][-1][1]:.2f} c/u</em></span>
                    </label>"""

    def radios_color(nombre: str, elegido: str) -> str:
        return "\n".join(
            f"""                    <label class="ll-color" title="{esc(c['nombre'])}"><input type="radio" name="{nombre}" value="{esc(c['nombre'])}" data-hex="{esc(c['hex'])}"{' checked' if c['nombre'] == elegido else ''}><span class="ll-muestra" style="--c:{esc(c['hex'])}"></span><span class="ll-color-nombre">{esc(c['nombre'])}</span></label>"""
            for c in colores
        )

    formas = next((m["formas"] for m in modelos if m.get("formas")), [])
    radios_formas = "\n".join(
        f"""                    <label class="ll-opcion ll-chip"><input type="radio" name="forma" value="{esc(f['id'])}" data-nombre="{esc(f['nombre'])}"{' checked' if i == 0 else ''}><span>{esc(f['nombre'])}</span></label>"""
        for i, f in enumerate(formas)
    )
    radios_letras = "\n".join(
        f"""                    <label class="ll-opcion ll-chip"><input type="radio" name="letra" value="{esc(l['id'])}" data-nombre="{esc(l['nombre'])}" data-familia="{esc(l['familia'])}"{' checked' if i == 0 else ''}><span style="font-family:'{esc(l['familia'])}',sans-serif">{esc(l['nombre'])}</span></label>"""
        for i, l in enumerate(LLAVERO["letras"])
    )
    tablas = "\n".join(
        f"""                <ul class="ll-escalas" data-modelo="{esc(m['id'])}"{'' if i == 0 else ' hidden'}>
{chr(10).join(f'                    <li data-desde="{d}">{esc(t)}</li>' for (d, _), t in zip(m['escalas'], texto_escalas(m['escalas'])))}
                </ul>"""
        for i, m in enumerate(modelos)
    )
    ficha_soporte = next((m for m in modelos if m.get("slug")), None)
    enlace_ficha = f'<p class="ll-ficha">Mira las fotos del <a href="../producto/{esc(ficha_soporte["slug"])}/">{esc(ficha_soporte["nombre"].lower())}</a> ya impreso.</p>' if ficha_soporte else ""
    wa = f"https://api.whatsapp.com/send?phone={WHATSAPP}&text={quote('Hola, quiero un llavero personalizado con nombre.', safe='')}"
    precio_inicial = modelos[0]["escalas"][0][1] if modelos else 0
    cuerpo = f"""        <p class="pg-kicker">Personalizado</p>
        <h1>Diseña tu llavero con nombre</h1>
        <p>Escribe el nombre, elige la letra y los colores, y mira cómo queda. Lo fabricamos en nuestro taller de Lima; para recuerdos de cumpleaños, baby showers o eventos, el precio baja por cantidad.</p>
        <div class="ll">
            <div class="ll-vista">
                <svg id="ll-svg" class="ll-svg" viewBox="0 0 400 160" role="img" aria-labelledby="ll-svg-titulo"><title id="ll-svg-titulo">Vista previa del llavero</title><g id="ll-dibujo"></g></svg>
                <p class="ll-nota">Vista previa referencial: confirmamos el diseño por WhatsApp antes de imprimir.</p>
                {enlace_ficha}
            </div>
            <form id="ll-form" class="ll-form" data-max="{maximo}" novalidate>
                <fieldset>
                    <legend>Modelo</legend>
{chr(10).join(radio_modelo(i, m) for i, m in enumerate(modelos))}
                </fieldset>
                <fieldset id="ll-formas">
                    <legend>Forma</legend>
                    <div class="ll-fila">
{radios_formas}
                    </div>
                </fieldset>
                <div class="ll-campo">
                    <label for="ll-nombre">Nombre <small id="ll-cuenta">0/{maximo}</small></label>
                    <input id="ll-nombre" name="nombre" type="text" maxlength="{maximo}" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="Ej.: JUDITH" aria-describedby="ll-ayuda">
                    <p id="ll-ayuda" class="ll-ayuda">Hasta {maximo} caracteres: letras (con tildes y ñ), números, espacios, &amp;, punto y guion.</p>
                    <p id="ll-error" class="ll-error" role="alert" hidden></p>
                </div>
                <fieldset>
                    <legend>Letra</legend>
                    <div class="ll-fila">
{radios_letras}
                    </div>
                </fieldset>
                <fieldset>
                    <legend>Color de la base</legend>
                    <div class="ll-colores">
{radios_color("base", LLAVERO["colorBase"])}
                    </div>
                </fieldset>
                <fieldset>
                    <legend>Color de las letras</legend>
                    <div class="ll-colores">
{radios_color("letras", LLAVERO["colorLetras"])}
                    </div>
                    <p id="ll-contraste" class="ll-ayuda" hidden>Con el mismo color en la base y las letras, el nombre casi no se lee.</p>
                </fieldset>
                <fieldset>
                    <legend>Cantidad</legend>
                    <div class="ll-cantidad">
                        <button type="button" data-delta="-1" aria-label="Quitar uno"><svg class="ico" aria-hidden="true"><use href="#i-minus"/></svg></button>
                        <input id="ll-cantidad" name="cantidad" type="number" min="1" max="999" step="1" value="1" inputmode="numeric" aria-label="Cantidad">
                        <button type="button" data-delta="1" aria-label="Agregar uno"><svg class="ico" aria-hidden="true"><use href="#i-plus"/></svg></button>
                    </div>
{tablas}
                </fieldset>
                <div class="ll-total" aria-live="polite">
                    <span>Total referencial</span>
                    <strong id="ll-total">S/ {precio_inicial:.2f}</strong>
                    <small id="ll-unitario">1 × S/ {precio_inicial:.2f}</small>
                </div>
                <a id="ll-pedir" class="pg-btn ll-pedir" href="{esc(wa)}" target="_blank" rel="noopener noreferrer"><svg class="ico" aria-hidden="true"><use href="#i-whatsapp"/></svg>Pedir por WhatsApp</a>
                <p class="ll-ayuda">Precios con IGV. {esc(PLAZO)}; el envío se cotiza aparte (<a href="../#envios">ver costos de envío</a>).</p>
            </form>
        </div>"""
    return pagina_estatica("Diseña tu llavero con nombre | S3D", "Llaveros personalizados con nombre impresos en 3D en Lima: elige letra y colores, mira la vista previa y pide por WhatsApp. Precios por cantidad para recuerdos y eventos.", "../", f"{BASE_URL}llavero/", cuerpo,
                           cabeza=estilos_letras_llavero() + '    <link rel="stylesheet" href="../llavero.css?v=1">\n',
                           scripts='    <script src="../tienda.js?v=3" defer></script>\n    <script src="../llavero.js?v=1" defer></script>\n')


# ---------- Saludo navideño con NFC (/felices-fiestas/, D15) ----------
# Demo para clientes: la pieza impresa lleva un chip NFC con esta dirección. Fuera del sitemap y sin enlaces desde el
# sitio (noindex); sin aviso de cookies ni píxel (<html data-sin-pixel>), con analítica sin cookies.
USOS_NFC = [
    ("wifi", "Wi-Fi de recepción", "wifi", "Red Wi-Fi", "Oficina-Invitados", "Conectar",
     "Sus visitas se conectan a la red de invitados sin dictar la clave. En la mayoría de celulares Android se conecta "
     "con un toque; en iPhone puede abrir una página con la clave lista para copiar.",
     "recepción, sala de espera y sala de reuniones"),
    ("whatsapp", "WhatsApp Business", "chat", "WhatsApp", "«Hola, quisiera hacer un pedido…»", "Enviar",
     "Abre un chat con su equipo con el mensaje ya escrito: pedidos, citas o soporte sin buscar el número.",
     "mostradores, empaques y vehículos de reparto"),
    ("web", "Web / Catálogo", "web", "suempresa.com", "Catálogo · Promoción del mes", "Abrir",
     "Lleva a su web, catálogo, carta digital o la promoción del mes. El destino se puede cambiar cuando quiera, "
     "sin cambiar la pieza.",
     "vitrinas, stands y ferias"),
    ("contacto", "Tarjeta de contacto", "contacto", "Nuevo contacto", "Nombre Apellido · Gerente comercial", "Guardar",
     "Guarda nombre, cargo, teléfono y correo en los contactos con un toque: una tarjeta de presentación que no se pierde.",
     "reuniones, eventos y visitas comerciales"),
    ("linkedin", "LinkedIn", "linkedin", "LinkedIn", "Perfil de la empresa", "Seguir",
     "Abre el perfil de la empresa o de su vendedor para conectar al instante, sin deletrear nombres.",
     "ferias, eventos y reuniones de negocio"),
    ("resenas", "Reseñas de Google", "estrella", "★★★★★", "Cuéntenos cómo le fue", "Opinar",
     "Lleva al cliente directo a dejar su reseña en Google: más opiniones, más confianza para nuevos clientes.",
     "caja, mostrador y entrega de pedidos"),
]

ICONOS_FIESTAS = {
    "nfc": '<path d="M6 8.5a5 5 0 0 1 0 7M9.5 6a9 9 0 0 1 0 12M13 3.5a13 13 0 0 1 0 17"/>',
    "wifi": '<path d="M2.5 9a14 14 0 0 1 19 0M5.5 12.5a9.5 9.5 0 0 1 13 0M8.8 16a5 5 0 0 1 6.4 0"/><circle cx="12" cy="19.2" r="1.1"/>',
    "chat": '<path d="M20 11.5a8 8 0 0 1-11.8 7L4 20l1.5-4A8 8 0 1 1 20 11.5z"/>',
    "web": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    "contacto": '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="11" r="2.2"/><path d="M5.8 16a3.4 3.4 0 0 1 6.4 0M14.5 10h4M14.5 13.5h3"/>',
    "linkedin": '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 10.5V16M8 7.6v.1M11.5 16v-5.5M11.5 13a2.5 2.5 0 0 1 5 0v3"/>',
    "estrella": '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8-4.3-4.1 5.9-.9z"/>',
    "agendar": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M19 7.5v6M16 10.5h6"/>',
    "regalo": '<rect x="3.5" y="9" width="17" height="11" rx="1.5"/><path d="M2.5 9h19M12 9v11M12 9c-1.5-3.5-6-4.5-6-1.5 0 1.5 3 1.5 6 1.5zM12 9c1.5-3.5 6-4.5 6-1.5 0 1.5-3 1.5-6 1.5z"/>',
    "cambiar": '<path d="M19.5 9A8 8 0 0 0 5.2 7.2M4.5 15a8 8 0 0 0 14.3 1.8M5 3.5v4h4M19 20.5v-4h-4"/>',
    "cerrar": '<path d="M6 6l12 12M18 6 6 18"/>',
    "bolsa": '<path d="M5 8h14l-1.2 12H6.2z"/><path d="M9 10V6.5a3 3 0 0 1 6 0V10"/>',
}
UTM_FIESTAS = "utm_source=nfc&utm_campaign=felices-fiestas"
NOMBRE_CONTACTO, CORREO_CONTACTO = "S3D Impresión 3D", "ventas.s3d@gmail.com"
# Enlaces «Agéndanos»: s3d.vcf + los datos con los que fiestas.js abre «Nuevo contacto» en Android.
DATOS_CONTACTO = f'data-ff-contacto data-nombre="{NOMBRE_CONTACTO}" data-telefono="+{WHATSAPP}" data-correo="{CORREO_CONTACTO}"'   # visitas al catálogo que llegan desde el saludo NFC


def productos_fiestas(todos: list[dict]) -> tuple[str, list[dict]]:
    """Ventana «Nuestros productos» del saludo NFC: la colección de temporada (o, sin temporada, lo más nuevo)."""
    lista = [p for p in activos(todos) if p.get("disponibilidad") != "Agotado"]
    temporada = sorted((p for p in lista if es_de_temporada(p)), key=lambda p: p["orden"])
    if temporada:
        return TEMPORADA["titulo"], temporada[:12]
    return "Lo más nuevo", sorted(lista, key=lambda p: p.get("fechaAlta", ""), reverse=True)[:8]

COLORES_LUCES = ["#ef4444", "#facc15", "#22c55e", "#60a5fa"]


def icono_fiestas(nombre: str, clase: str = "ff-icono") -> str:
    return (f'<svg class="{clase}" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONOS_FIESTAS[nombre]}</svg>')


def nieve_fiestas(puntos: int = 28, copos: int = 10) -> str:
    """Nieve con posición, tamaño y velocidad fijos (la página generada no cambia entre ejecuciones): puntos y copos ❄."""
    nieve = []
    for i in range(puntos):
        x = (i * 37 + 11) % 100
        tamano = 2 + (i * 7) % 5
        duracion = 9 + (i * 5) % 9
        retraso = -((i * 13) % 17)
        deriva = ((i * 11) % 41) - 20
        opacidad = 0.35 + ((i * 3) % 6) / 10
        nieve.append(f'<i style="--x:{x}%;--s:{tamano}px;--t:{duracion}s;--d:{retraso}s;--v:{deriva}px;--o:{min(opacidad, .9):.2f}"></i>')
    for i in range(copos):
        x = (i * 29 + 5) % 100
        tamano = 11 + (i * 5) % 9
        duracion = 12 + (i * 7) % 8
        retraso = -((i * 7) % 19)
        deriva = ((i * 17) % 61) - 30
        opacidad = 0.45 + ((i * 3) % 4) / 10
        nieve.append(f'<b style="--x:{x}%;--s:{tamano}px;--t:{duracion}s;--d:{retraso}s;--v:{deriva}px;--o:{opacidad:.2f}">❄&#xFE0E;</b>')
    return "".join(nieve)


def guirnalda_fiestas() -> str:
    """Guirnalda de luces que cuelga en cuatro tramos, con dos esferas que se mecen (SVG decorativo)."""
    tramos = [(0, 100), (100, 200), (200, 300), (300, 400)]
    alto, caida = 6, 46   # y de los puntos de amarre y del punto de control (la curva baja ~20)
    cable = "M0 6" + "".join(f" Q{(a + b) / 2} {caida} {b} {alto}" for a, b in tramos)
    focos = []
    n = 0
    for a, b in tramos:
        for t in (0.2, 0.5, 0.8):
            x = (1 - t) ** 2 * a + 2 * (1 - t) * t * (a + b) / 2 + t ** 2 * b
            y = (1 - t) ** 2 * alto + 2 * (1 - t) * t * caida + t ** 2 * alto
            color = COLORES_LUCES[n % len(COLORES_LUCES)]
            focos.append(f'<g class="ff-foco" style="--c:{color};--r:{(n * 0.37) % 1.6:.2f}s">'
                         f'<circle class="ff-halo" cx="{x:.1f}" cy="{y + 10:.1f}" r="9"/>'
                         f'<rect x="{x - 2:.1f}" y="{y - 1:.1f}" width="4" height="5" rx="1" fill="#4b5563"/>'
                         f'<ellipse class="ff-bombilla" cx="{x:.1f}" cy="{y + 9.5:.1f}" rx="3.6" ry="5.4"/></g>')
            n += 1
    esferas = []
    for x, largo, r, color, claro, retraso in ((100, 40, 11, "#d4af37", "#fde68a", "0s"), (300, 30, 9, "#dc2626", "#fca5a5", "-1.3s")):
        esferas.append(f'<g class="ff-esfera" style="transform-origin:{x}px {alto}px;--d:{retraso}">'
                       f'<line x1="{x}" y1="{alto}" x2="{x}" y2="{alto + largo}" stroke="#9ca3af" stroke-width="1"/>'
                       f'<rect x="{x - 3}" y="{alto + largo - 1}" width="6" height="5" rx="1" fill="#9ca3af"/>'
                       f'<circle cx="{x}" cy="{alto + largo + 4 + r}" r="{r}" fill="{color}"/>'
                       f'<path d="M{x - r + 2} {alto + largo + 4 + r} Q{x} {alto + largo + 4 + r + 4} {x + r - 2} {alto + largo + 4 + r}" stroke="{claro}" stroke-width="1.4" fill="none" opacity=".8"/>'
                       f'<circle cx="{x - r * 0.38:.1f}" cy="{alto + largo + 4 + r * 0.62:.1f}" r="{r * 0.28:.1f}" fill="#fff" opacity=".55"/></g>')
    return (f'<svg class="ff-guirnalda" viewBox="0 0 400 80" aria-hidden="true">'
            f'<path d="{cable}" fill="none" stroke="#14532d" stroke-width="3" stroke-linecap="round"/>'
            f'<path d="{cable}" fill="none" stroke="#166534" stroke-width="1.2" stroke-dasharray="2 5" stroke-linecap="round"/>'
            f'{"".join(esferas)}{"".join(focos)}</svg>')


def arbol_fiestas() -> str:
    """Árbol de Navidad con estrella, luces que titilan y regalos al pie (SVG decorativo)."""
    puntas = []
    for k in range(10):
        radio = 12 if k % 2 == 0 else 5
        angulo = -math.pi / 2 + k * math.pi / 5
        puntas.append(f"{60 + radio * math.cos(angulo):.1f},{17 + radio * math.sin(angulo):.1f}")
    luces = [(52, 44), (68, 52), (58, 58), (44, 76), (62, 82), (78, 88), (50, 94), (34, 112), (52, 118), (70, 116),
             (88, 124), (42, 132), (62, 136), (80, 138)]
    puntos = "".join(f'<circle class="ff-luz" cx="{x}" cy="{y}" r="2.6" style="--c:{COLORES_LUCES[i % 4]};--r:{(i * 0.29) % 1.4:.2f}s"/>'
                     for i, (x, y) in enumerate(luces))
    return f"""<svg class="ff-arbol" viewBox="0 0 120 172" aria-hidden="true">
                    <defs>
                        <linearGradient id="ff-verde" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#22c55e"/><stop offset="1" stop-color="#14532d"/></linearGradient>
                        <radialGradient id="ff-resplandor"><stop offset="0" stop-color="#fde68a" stop-opacity=".9"/><stop offset="1" stop-color="#fde68a" stop-opacity="0"/></radialGradient>
                    </defs>
                    <ellipse cx="60" cy="164" rx="58" ry="6" fill="#fff" opacity=".14"/>
                    <rect x="53" y="136" width="14" height="20" rx="2" fill="#78350f"/>
                    <path d="M60 80 106 140Q60 150 14 140Z" fill="url(#ff-verde)"/>
                    <path d="M60 48 94 100Q60 108 26 100Z" fill="url(#ff-verde)"/>
                    <path d="M60 24 84 64Q60 70 36 64Z" fill="url(#ff-verde)"/>
                    <path d="M40 62Q62 74 82 60M30 98Q62 114 92 96M18 138Q60 154 102 136" fill="none" stroke="#f0d78c" stroke-width="2.2" stroke-dasharray=".5 4.5" stroke-linecap="round"/>
                    {puntos}
                    <circle class="ff-resplandor" cx="60" cy="17" r="20" fill="url(#ff-resplandor)"/>
                    <polygon class="ff-estrella" points="{' '.join(puntas)}" fill="#facc15" stroke="#fde68a" stroke-width="1"/>
                    <g class="ff-regalos">
                        <rect x="2" y="140" width="32" height="24" rx="2" fill="#dc2626"/><rect x="15" y="140" width="6" height="24" fill="#facc15"/><rect x="2" y="149" width="32" height="5" fill="#facc15"/>
                        <path d="M18 140c-6-7-13-3-8 0zM18 140c6-7 13-3 8 0z" fill="#facc15"/>
                        <rect x="66" y="150" width="20" height="14" rx="2" fill="#2563eb"/><rect x="74" y="150" width="4" height="14" fill="#e5e7eb"/>
                        <rect x="86" y="144" width="30" height="20" rx="2" fill="#d4af37"/><rect x="98" y="144" width="6" height="20" fill="#b91c1c"/><rect x="86" y="151" width="30" height="5" fill="#b91c1c"/>
                        <path d="M101 144c-5-6-11-3-7 0zM101 144c5-6 11-3 7 0z" fill="#b91c1c"/>
                    </g>
                </svg>"""


def pagina_felices_fiestas(todos: list[dict]) -> str:
    """Saludo navideño con NFC: todo en una pantalla (saludo, decoración y cuatro opciones que abren ventanas)."""
    def wa(texto: str) -> str:
        return esc(f"https://api.whatsapp.com/send?phone={WHATSAPP}&text={quote(texto, safe='')}")
    wa_cotizar = wa("Hola S3D, acabo de escanear el obsequio NFC y me gustaría personalizarlo o cotizar piezas NFC para mi oficina.")
    wa_personal = wa("Hola S3D, vi el saludo navideño con NFC y quiero uno personalizado para regalar.")
    wa_cambiar = wa("Hola S3D, quiero cambiar lo que abre mi pieza NFC. Me gustaría que abra: ")
    pestanas, paneles = [], []
    for i, (uso, chip, icono, titulo, linea, accion, texto, ideal) in enumerate(USOS_NFC):
        activa = i == 0
        pestanas.append(f'<button type="button" role="tab" id="ff-tab-{uso}" aria-controls="ff-uso-{uso}" '
                        f'aria-selected="{"true" if activa else "false"}" tabindex="{0 if activa else -1}" data-uso="{uso}">{esc(chip)}</button>')
        extra = (f'\n                    <p><a class="ff-enlace" href="s3d.vcf" {DATOS_CONTACTO}>Pruébelo: agende el número de S3D con un toque</a></p>'
                 if uso == "contacto" else "")
        paneles.append(f"""                <div class="ff-uso" role="tabpanel" id="ff-uso-{uso}" aria-labelledby="ff-tab-{uso}"{"" if activa else " hidden"}>
                    <div class="ff-aviso" aria-hidden="true">
                        <span class="ff-aviso-icono">{icono_fiestas(icono)}</span>
                        <span class="ff-aviso-texto"><strong>{esc(titulo)}</strong><small>{esc(linea)}</small></span>
                        <em>{esc(accion)}</em>
                    </div>
                    <p>{esc(texto)}</p>
                    <p class="ff-ideal">Ideal para {esc(ideal)}.</p>{extra}
                </div>""")

    def hoja(id_: str, titulo: str, cuerpo: str) -> str:
        return f"""    <dialog class="ff-hoja" id="ff-hoja-{id_}" aria-labelledby="ff-hoja-{id_}-titulo">
        <div class="ff-hoja-marco">
            <div class="ff-hoja-cabeza">
                <h2 id="ff-hoja-{id_}-titulo">{titulo}</h2>
                <button type="button" class="ff-cerrar" data-cerrar aria-label="Cerrar">{icono_fiestas("cerrar")}</button>
            </div>
{cuerpo}
        </div>
    </dialog>"""

    hoja_usos = hoja("usos", "⚡ Esta pieza es interactiva y reutilizable", f"""            <p>El chip NFC integrado en este obsequio es <strong>100% modificable</strong>. Cuando termine la campaña navideña, pueden cambiar lo que abre, sin costo, para darle un uso funcional en su oficina. Toque un ejemplo:</p>
            <div class="ff-usos" role="tablist" aria-label="Ejemplos de uso del chip NFC">
                {"".join(pestanas)}
            </div>
{chr(10).join(paneles)}""")
    hoja_saludo = hoja("saludo", "✦ Su propio saludo NFC", f"""            <p>Este mismo detalle puede llevar el nombre de su empresa para regalar a sus clientes, colaboradores o proveedores. Pruébelo:</p>
            <label for="ff-nombre">Nombre para el saludo</label>
            <input id="ff-nombre" type="text" maxlength="40" autocomplete="organization" placeholder="Ej.: equipo de Ferretería López">
            <p class="ff-muestra" aria-live="polite">¡Felices Fiestas, <span id="ff-muestra-nombre">equipo de Ferretería López</span>!</p>
            <a class="ff-btn" id="ff-pedir-personal" href="{wa_personal}" target="_blank" rel="noopener noreferrer" data-ff-boton="personalizado">{icono_fiestas("chat")}Quiero mi saludo personalizado</a>""")
    hoja_cambiar = hoja("cambiar", "¿Cómo cambio lo que abre esta pieza?", f"""            <ol>
                <li>Instale gratis la app <strong>NFC Tools</strong> (Android, o iPhone 7 en adelante). En Android, active el NFC en Ajustes.</li>
                <li>Abra «Escribir», toque «Agregar un registro» y elija qué debe abrir: enlace (URL), Wi-Fi, contacto, texto…</li>
                <li>Toque «Escribir» y acerque el celular a la pieza hasta que la app lo confirme.</li>
            </ol>
            <p class="ff-ojo">No use la opción «Bloquear»: es permanente y la pieza ya no se podría volver a cambiar.</p>
            <p>¿Prefiere que lo hagamos nosotros? <a class="ff-enlace" href="{wa_cambiar}" target="_blank" rel="noopener noreferrer" data-ff-boton="cambiar">Escríbanos por WhatsApp</a> y lo cambiamos sin costo.</p>""")
    coleccion, destacados = productos_fiestas(todos)
    # Fotos en webp del nivel pequeño (sin recomprimir): en estas fotos pesa menos que el avif.
    foto = lambda q: esc(url_ruta(miniatura(imagen_principal(q)), "../"))
    tarjetas = "\n".join(
        f"""                <a class="ff-producto" href="../producto/{esc(q['slug'])}/?{esc(UTM_FIESTAS)}" data-evento="fiestas_producto" data-producto="{esc(q['nombre'])}">
                    <img src="{foto(q)}" alt="" width="160" height="160" loading="lazy" decoding="async">
                    <strong>{esc(q['nombre'])}</strong>
                    <span>{esc(precio_txt(q))}</span>
                </a>""" for q in destacados)
    hoja_productos = hoja("productos", f"✦ {esc(coleccion)}", f"""            <p>Diseñados e impresos en 3D en nuestro taller de Lima. Toque uno para ver sus fotos, colores y precio.</p>
            <div class="ff-productos">
{tarjetas}
            </div>
            <a class="ff-btn" href="../?{esc(UTM_FIESTAS)}" data-ff-catalogo>{icono_fiestas("bolsa")}Ver todo el catálogo</a>""")
    miniaturas = "".join(f'<img src="{foto(q)}" alt="" width="34" height="34" decoding="async" fetchpriority="low">' for q in destacados[:3])
    imagen = f"{BASE_URL}assets/logo-192.png"
    return f"""<!DOCTYPE html>
<html lang="es" data-sin-pixel>
<head>
    <meta charset="UTF-8">
    {META_CSP}
    <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
    <title>¡Felices Fiestas! | S3D</title>
    <meta name="description" content="Saludo navideño de S3D con tecnología NFC: acerque su celular a la pieza y descubra todo lo que puede hacer por su oficina.">
    <meta name="robots" content="noindex">
    <meta property="og:type" content="website">
    <meta property="og:title" content="¡Felices Fiestas! | S3D">
    <meta property="og:description" content="Un saludo navideño con tecnología NFC, diseñado e impreso en 3D por S3D.">
    <meta property="og:image" content="{esc(imagen)}">
    <meta name="theme-color" content="#0f1012">
    <link rel="icon" href="../assets/logo-96.webp" type="image/webp">
    <link rel="apple-touch-icon" href="../assets/logo-192.png">
    <link rel="preload" href="../assets/fonts/manrope-latin.woff2" as="font" type="font/woff2" crossorigin>
    <link rel="preload" href="../assets/fonts/spacegrotesk-latin.woff2" as="font" type="font/woff2" crossorigin>
    <link rel="stylesheet" href="../fonts.css?v=1">
    <link rel="stylesheet" href="../fiestas.css?v=5">
</head>
<body class="ff-cuerpo">
    <div class="ff-nieve" aria-hidden="true">{nieve_fiestas()}</div>
    <main class="ff">
        <article class="ff-tarjeta">
            {guirnalda_fiestas()}
            <p class="ff-sello">✦ Experiencia NFC · S3D</p>
            <div class="ff-portada">
                {arbol_fiestas()}
                <div class="ff-saludo">
                    <h1>¡Felices Fiestas<span id="ff-para" hidden>, <span id="ff-para-nombre"></span></span>!</h1>
                    <p class="ff-intro">Gracias por su confianza y paciencia. Les deseamos un cierre de año lleno de éxitos y un excelente 2027 para todo su equipo.</p>
                </div>
            </div>
            <p class="ff-tap">{icono_fiestas("nfc", "ff-ondas")}<span>Llegó aquí con solo acercar su celular a la pieza: eso es <strong>NFC</strong>, y se puede reutilizar.</span></p>
            <div class="ff-opciones">
                <button type="button" class="ff-opcion ff-opcion-ancha" data-hoja="ff-hoja-productos">{icono_fiestas("bolsa")}<span class="ff-opcion-texto">Nuestros productos<small>{esc(coleccion)}</small></span><span class="ff-miniaturas" aria-hidden="true">{miniaturas}</span></button>
                <button type="button" class="ff-opcion" data-hoja="ff-hoja-usos">{icono_fiestas("wifi")}<span>Usos del chip</span></button>
                <button type="button" class="ff-opcion" data-hoja="ff-hoja-saludo">{icono_fiestas("regalo")}<span>Su propio saludo</span></button>
                <button type="button" class="ff-opcion" data-hoja="ff-hoja-cambiar">{icono_fiestas("cambiar")}<span>Cambiar el chip</span></button>
                <a class="ff-opcion" href="s3d.vcf" {DATOS_CONTACTO} aria-label="Agéndanos: guardar el número de S3D en sus contactos">{icono_fiestas("agendar")}<span>Agéndanos</span></a>
            </div>
            <a class="ff-btn" href="{wa_cotizar}" target="_blank" rel="noopener noreferrer" data-ff-boton="cotizar">{icono_fiestas("chat")}Personalizar o cotizar para mi oficina</a>
            <footer class="ff-pie">Diseñado y fabricado por <strong>S3D · Soluciones 3D</strong> · <a href="../">Catálogo</a> · <a href="../privacidad/">Privacidad</a></footer>
        </article>
    </main>
    <p class="ff-toast" id="ff-aviso-contacto" role="status" hidden>Si se descargó el archivo «s3d.vcf», ábralo y toque «Guardar» para agendarnos.</p>

{hoja_productos}
{hoja_usos}
{hoja_saludo}
{hoja_cambiar}
    <script src="../fiestas.js?v=4" defer></script>
    <script src="../analytics.js?v=8" defer></script>
</body>
</html>
"""


def vcard_s3d() -> str:
    """Contacto de S3D (felices-fiestas/s3d.vcf): número y web de config.json, logo incrustado; vCard 3.0 con CRLF."""
    foto = base64.b64encode((ROOT / "assets" / "logo-192.png").read_bytes()).decode("ascii")
    lineas = ["BEGIN:VCARD", "VERSION:3.0", f"N:;{NOMBRE_CONTACTO};;;", f"FN:{NOMBRE_CONTACTO}", "ORG:S3D",
              "TITLE:Impresión 3D en Lima", f"TEL;TYPE=CELL,VOICE:+{WHATSAPP}", f"EMAIL;TYPE=INTERNET,WORK:{CORREO_CONTACTO}",
              f"URL:{BASE_URL}", "NOTE:Regalos\\, llaveros\\, figuras y piezas con NFC impresas en 3D. Pedidos por WhatsApp.",
              f"PHOTO;ENCODING=b;TYPE=PNG:{foto}", "END:VCARD"]
    plegadas = []
    for linea in lineas:   # líneas largas: trozos de 74 caracteres; la continuación empieza con un espacio
        trozos = [linea[:74]] + [" " + linea[i:i + 73] for i in range(74, len(linea), 73)]
        plegadas.extend(trozos)
    return "\r\n".join(plegadas) + "\r\n"


def pagina_404(todos: list[dict]) -> str:
    destacados = sorted([p for p in activos(todos) if p.get("badge") == "Top Ventas"], key=lambda p: p.get("heroOrden", 10**6))[:4]
    cats = "\n".join(f'            <a class="pg-chip" href="./?categoria={quote(c)}#catalogo">{esc(c)}</a>' for c in ORDEN_CATEGORIAS)
    tarjetas = "\n".join(
        f"""            <a class="pg-card" href="producto/{esc(p['slug'])}/">
                <picture><source srcset="{esc(url_ruta(avif(miniatura(imagen_principal(p)))))}" type="image/avif"><img src="{esc(url_ruta(miniatura(imagen_principal(p))))}" alt="" loading="lazy" decoding="async"></picture>
                <strong>{esc(p['nombre'])}</strong>
                <span>{esc(precio_txt(p))}</span>
            </a>"""
        for p in destacados
    )
    wa = f"https://api.whatsapp.com/send?phone={WHATSAPP}&text={quote('Hola, no encontré lo que buscaba en la web de S3D y quisiera consultar.', safe='')}"
    cuerpo = f"""        <p class="pg-kicker">Error 404</p>
        <h1>Esta página no existe</h1>
        <p>El enlace puede estar mal escrito o el producto ya no está disponible. Prueba buscando lo que necesitas:</p>
        <form class="pg-buscar" action="./" method="get" role="search">
            <input type="search" name="buscar" placeholder="Buscar modelo, colección..." aria-label="Buscar productos">
            <button class="pg-btn" type="submit">Buscar</button>
        </form>

        <h2>Explora por categoría</h2>
        <div class="pg-chips">
{cats}
        </div>

        <h2>Lo más vendido</h2>
        <div class="pg-grid">
{tarjetas}
        </div>

        <p style="margin-top:2rem">¿No encuentras lo que buscas? <a href="{esc(wa)}" target="_blank" rel="noopener noreferrer">Escríbenos por WhatsApp</a> y te ayudamos.</p>"""
    # Se sirve en cualquier ruta inexistente: <base> hace que las rutas relativas apunten siempre a la raíz del sitio.
    return pagina_estatica("Página no encontrada | S3D", "La página que buscas no existe. Explora el catálogo de S3D.", "", None, cuerpo, robots="noindex", base_href=BASE_URL)


def escribir_sitemap(todos: list[dict]) -> None:
    """Sitemap sin <lastmod>: es opcional y una fecha inexacta es peor que no ponerla; así la generación es reproducible."""
    filas = [f"  <url>\n    <loc>{BASE_URL}</loc>\n    <priority>1.0</priority>\n  </url>"]
    filas.append(f"  <url>\n    <loc>{BASE_URL}privacidad/</loc>\n    <priority>0.3</priority>\n  </url>")
    filas.append(f"  <url>\n    <loc>{BASE_URL}terminos/</loc>\n    <priority>0.3</priority>\n  </url>")
    filas.append(f"  <url>\n    <loc>{BASE_URL}regalos/</loc>\n    <priority>0.8</priority>\n  </url>")
    if LLAVERO:
        filas.append(f"  <url>\n    <loc>{BASE_URL}llavero/</loc>\n    <priority>0.8</priority>\n  </url>")
    filas += [f"  <url>\n    <loc>{BASE_URL}producto/{p['slug']}/</loc>\n    <priority>0.7</priority>\n  </url>" for p in todos]
    (ROOT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "\n".join(filas) + "\n</urlset>\n",
        encoding="utf-8",
    )


def main() -> None:
    ruta_json = ROOT / "productos.json"
    productos = json.loads(ruta_json.read_text(encoding="utf-8"))

    base = [slugify(p["nombre"]) for p in productos]
    for p, b in zip(productos, base):
        # Los nombres repetidos (p. ej. DUMMY) se distinguen con el id.
        p["slug"] = p.get("slug") or (b if base.count(b) == 1 else f"{b}-{p['id']}")
    errores = validar(productos)
    if errores:
        print("No se generó nada; corrige estos datos:\n" + "\n".join(f"  ✗ {e}" for e in errores))
        sys.exit(1)
    productos.sort(key=lambda p: p["orden"])   # sort estable: a igual orden, se respeta el orden del archivo
    global HAY_PRODUCTOS_TEMPORADA
    HAY_PRODUCTOS_TEMPORADA = any(es_de_temporada(p) for p in activos(productos))
    global MAS_PEDIDOS
    MAS_PEDIDOS = leer_mas_pedidos(productos)
    ruta_json.write_text(json.dumps(productos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    for p in productos:
        carpeta = OUT_DIR / p["slug"]
        carpeta.mkdir(parents=True)
        (carpeta / "index.html").write_text(pagina(p, productos), encoding="utf-8")

    (ROOT / "privacidad").mkdir(exist_ok=True)
    (ROOT / "privacidad" / "index.html").write_text(pagina_privacidad(), encoding="utf-8")
    (ROOT / "terminos").mkdir(exist_ok=True)
    (ROOT / "terminos" / "index.html").write_text(pagina_terminos(), encoding="utf-8")
    (ROOT / "regalos").mkdir(exist_ok=True)
    (ROOT / "regalos" / "index.html").write_text(pagina_regalos(productos), encoding="utf-8")
    if LLAVERO:
        (ROOT / "llavero").mkdir(exist_ok=True)
        (ROOT / "llavero" / "index.html").write_text(pagina_llavero(productos), encoding="utf-8")
    (ROOT / "felices-fiestas").mkdir(exist_ok=True)
    (ROOT / "felices-fiestas" / "index.html").write_text(pagina_felices_fiestas(productos), encoding="utf-8")
    (ROOT / "felices-fiestas" / "s3d.vcf").write_bytes(vcard_s3d().encode("utf-8"))
    (ROOT / "404.html").write_text(pagina_404(productos), encoding="utf-8")
    if RESENAS:
        (ROOT / "resena").mkdir(exist_ok=True)
        (ROOT / "resena" / "index.html").write_text(pagina_resena(), encoding="utf-8")

    actualizar_itemlist(productos)
    actualizar_chrome_indice()
    actualizar_csp_indice()
    actualizar_temporada_indice()
    sincronizar_contacto()
    escribir_sitemap(productos)
    import redes, catalogo_meta   # aquí y no arriba: ambos importan este módulo
    redes.escribir(productos)
    catalogo_meta.escribir(productos)
    print(f"{len(productos)} páginas generadas en {OUT_DIR.relative_to(ROOT)}/, sitemap.xml e ItemList actualizados")


if __name__ == "__main__":
    main()
