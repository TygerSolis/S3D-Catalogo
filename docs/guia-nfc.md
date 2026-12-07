# Saludo navideño con NFC (`/felices-fiestas/`)

Página de demostración para los clientes que reciben una pieza con chip NFC: al acercar el celular se abre un saludo
navideño (guirnalda, árbol con luces, regalos y nieve) que entra en una sola pantalla. «Nuestros productos» abre la
colección navideña con fotos y precios (cada una lleva a su ficha) y «Ver todo el catálogo». Otros botones abren ventanas:
ejemplos de uso (Wi-Fi, WhatsApp, web, contacto, LinkedIn, reseñas), un saludo con el nombre de su empresa y cómo cambiar
lo que abre la pieza; el cuarto guarda el contacto de S3D en el celular.
No aparece en Google ni tiene enlaces desde el catálogo, y no muestra el aviso de cookies.

## 1. Dirección que se graba en los chips

```
https://tygersolis.github.io/S3D-Catalogo/felices-fiestas/
```

- Grábala **solo cuando la página esté aprobada** y publicada en la web principal.
- **No grabes la dirección de la vista previa** (`…/vista-previa/felices-fiestas/`): deja de existir cuando se aprueba un cambio.

### Saludo con el nombre del cliente (opcional)

Agrega `?para=` y el nombre, con `%20` en lugar de cada espacio:

```
https://tygersolis.github.io/S3D-Catalogo/felices-fiestas/?para=equipo%20de%20Ferreter%C3%ADa%20L%C3%B3pez
```

La página muestra «¡Felices Fiestas, equipo de Ferretería López!». Si quieres, pídeme los enlaces de varios
clientes y te los preparo listos para copiar. Máximo 40 letras; otros símbolos se ignoran.

## 2. Cómo grabar un chip

1. Instala gratis **NFC Tools** (Android, o iPhone 7 en adelante). En Android, activa el NFC en Ajustes.
2. Abre «Escribir» → «Agregar un registro» → «URL / URI» y pega la dirección.
3. Toca «Escribir» y acerca el celular a la pieza hasta que la app lo confirme.
4. **No uses «Bloquear»**: es permanente, y la página promete al cliente que puede cambiar lo que abre la pieza.

Chip recomendado: NTAG213 (alcanza para la dirección, incluso con un nombre largo); NTAG215 o 216 si quieres más espacio.

## 3. Antes de entregar

- Prueba cada pieza con un **Android** y un **iPhone**. Desde el iPhone XS se lee sin abrir nada (sale un aviso arriba);
  del iPhone 7 al X hay que abrir el «Lector de etiquetas NFC» del Centro de control.
- El chip debe quedar cerca de la superficie y lejos de metal (el metal bloquea la señal). Si lo pones dentro de la
  impresión, deja poco plástico encima (1–2 mm) y pruébalo antes de cerrar la pieza.

## 4. Resultados

En Umami, las visitas a `/felices-fiestas/` son los escaneos (y quien abra el enlace por otro medio). Eventos:
`fiestas_demo` (qué ejemplo de uso tocaron), `fiestas_whatsapp` (botón: cotizar, personalizado o cambiar) y
`fiestas_contacto` (guardaron el contacto de S3D), `fiestas_producto` (qué producto abrieron) y `fiestas_catalogo`.
En el catálogo, las visitas que llegan desde el saludo traen `utm_source=nfc`.

Para cambiar textos, ejemplos o el año, pídemelo: la página la genera `scripts/build_product_pages.py`
(`pagina_felices_fiestas`).
