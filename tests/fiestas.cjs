// Saludo navideño con NFC (/felices-fiestas/, D15): saludo con nombre seguro, ejemplos de uso, WhatsApp y contacto.
const fs = require('fs');
const path = require('path');
const { assert, RAIZ, leerJson, abrir } = require('./util.cjs');

const leer = archivo => fs.readFileSync(path.join(RAIZ, archivo), 'utf8');

module.exports = {
    async 'la página carga sin errores, fuera del buscador y sin aviso de cookies ni píxel'({ browser }) {
        const p = await abrir(browser, 'felices-fiestas/');
        assert.equal(await p.locator('h1').innerText(), '¡Felices Fiestas!');
        assert.equal(await p.locator('#ff-para').isHidden(), true);
        const html = leer('felices-fiestas/index.html');
        assert.ok(html.includes('<meta name="robots" content="noindex">'), 'debe llevar noindex');
        assert.ok(/<html lang="es" data-sin-pixel>/.test(html), 'debe apagar el píxel y el aviso de cookies');
        assert.ok(leer('analytics.js').includes("hasAttribute('data-sin-pixel')"), 'analytics.js debe respetar data-sin-pixel');
        assert.ok(!leer('sitemap.xml').includes('felices-fiestas'), 'no va en el sitemap');
        for (const archivo of ['index.html', 'scripts/chrome/footer.html', 'scripts/chrome/header.html']) {
            assert.ok(!leer(archivo).includes('felices-fiestas'), `${archivo} no debe enlazar el saludo`);
        }
        assert.equal(await p.locator('.s3d-cookies').count(), 0);
        assert.deepEqual(p.errores, []);
        assert.deepEqual(p.violaciones, []);
        await p.contexto.close();
    },
    async '?para= personaliza el título con texto limpio (nunca como HTML)'({ browser }) {
        const p = await abrir(browser, 'felices-fiestas/?para=' + encodeURIComponent('equipo de <img src=x>Ferretería López y un nombre larguísimo'));
        assert.equal(await p.locator('#ff-para').isVisible(), true);
        const nombre = await p.locator('#ff-para-nombre').textContent();
        assert.equal(nombre, 'equipo de img srcxFerretería López y un');
        assert.equal(await p.locator('#ff-para-nombre img').count(), 0);
        assert.equal(await p.locator('h1').innerText(), `¡Felices Fiestas, ${nombre}!`);
        assert.equal(await p.title(), `¡Felices Fiestas, ${nombre}! | S3D`);
        assert.deepEqual(p.errores, []);
        await p.contexto.close();
    },
    async 'los ejemplos de uso cambian con clic y con las flechas, y se cuentan'({ browser }) {
        const p = await abrir(browser, 'felices-fiestas/');
        await p.click('[data-hoja="ff-hoja-usos"]');
        assert.equal(await p.locator('#ff-hoja-usos').evaluate(d => d.open), true);
        const visibles = () => p.locator('.ff-uso:not([hidden])').evaluateAll(ps => ps.map(x => x.id));
        assert.deepEqual(await visibles(), ['ff-uso-wifi']);
        await p.click('#ff-tab-resenas');
        assert.deepEqual(await visibles(), ['ff-uso-resenas']);
        assert.equal(await p.getAttribute('#ff-tab-resenas', 'aria-selected'), 'true');
        assert.equal(await p.getAttribute('#ff-tab-wifi', 'aria-selected'), 'false');
        await p.keyboard.press('ArrowRight');   // de la última vuelve a la primera
        assert.deepEqual(await visibles(), ['ff-uso-wifi']);
        assert.equal(await p.evaluate(() => document.activeElement.id), 'ff-tab-wifi');
        await p.keyboard.press('End');
        assert.deepEqual(await visibles(), ['ff-uso-resenas']);
        await p.waitForFunction(() => window.umami);
        assert.ok(p.eventos.some(e => e.nombre === 'fiestas_demo' && e.datos.uso === 'resenas'), 'falta el evento fiestas_demo');
        assert.ok(p.eventos.some(e => e.nombre === 'fiestas_ventana' && e.datos.ventana === 'usos'), 'falta el evento fiestas_ventana');
        await p.contexto.close();
    },
    async 'WhatsApp usa el número de config.json y el saludo propio lleva el nombre escrito'({ browser }) {
        const { whatsapp } = leerJson('config.json');
        const p = await abrir(browser, 'felices-fiestas/', {
            preparar: async pagina => pagina.context().route('https://api.whatsapp.com/**', r => r.fulfill({ contentType: 'text/html', body: 'wa' }))
        });
        const enlaces = await p.locator('a[href*="api.whatsapp.com"]').evaluateAll(as => as.map(a => a.href));
        assert.equal(enlaces.length, 3);
        for (const url of enlaces) {
            assert.equal(new URL(url).searchParams.get('phone'), whatsapp);
        }
        await p.click('[data-hoja="ff-hoja-saludo"]');
        await p.fill('#ff-nombre', 'Clínica <b>San Juan</b>');
        assert.equal(await p.locator('#ff-muestra-nombre').textContent(), 'Clínica bSan Juanb');
        const texto = new URL(await p.getAttribute('#ff-pedir-personal', 'href')).searchParams.get('text');
        assert.ok(texto.startsWith('Hola S3D, vi el saludo navideño con NFC'), texto);
        assert.ok(texto.endsWith('Sería con el nombre: «Clínica bSan Juanb».'), texto);
        await p.fill('#ff-nombre', '');
        assert.equal(await p.locator('#ff-muestra-nombre').textContent(), 'equipo de Ferretería López');
        await p.click('#ff-hoja-saludo [data-cerrar]');
        const [nueva] = await Promise.all([p.contexto.waitForEvent('page'), p.click('[data-ff-boton="cotizar"]')]);
        await nueva.close();
        await p.waitForFunction(() => window.umami);
        assert.ok(p.eventos.some(e => e.nombre === 'fiestas_whatsapp' && e.datos.boton === 'cotizar'));
        assert.ok(p.eventos.some(e => e.nombre === 'clic_whatsapp' && e.datos.zona === 'felices-fiestas'));
        await p.contexto.close();
    },
    async '«Nuestros productos» muestra la colección navideña y lleva a las fichas y al catálogo'({ browser }) {
        const { temporada } = leerJson('config.json');
        const esperados = leerJson('productos.json')
            .filter(q => q.activo !== false && q.disponibilidad !== 'Agotado' && q.categoria === temporada.categoria)
            .sort((a, b) => a.orden - b.orden).slice(0, 12);
        assert.ok(esperados.length > 0, 'no hay productos de temporada para probar');
        const p = await abrir(browser, 'felices-fiestas/', {
            preparar: async pagina => pagina.route(/\/producto\/|\?utm_source=nfc/, r => r.fulfill({ contentType: 'text/html', body: 'destino' }))
        });
        assert.equal(await p.locator('.ff-miniaturas img').count(), Math.min(3, esperados.length));
        assert.ok((await p.locator('.ff-opcion-ancha').innerText()).includes(temporada.titulo));
        await p.click('[data-hoja="ff-hoja-productos"]');
        assert.equal(await p.locator('#ff-hoja-productos h2').innerText(), `✦ ${temporada.titulo}`);
        const tarjetas = await p.locator('.ff-producto').evaluateAll(as => as.map(a => [a.getAttribute('href'), a.querySelector('strong').textContent]));
        assert.deepEqual(tarjetas, esperados.map(q => [`../producto/${q.slug}/?utm_source=nfc&utm_campaign=felices-fiestas`, q.nombre]));
        assert.equal(await p.getAttribute('[data-ff-catalogo]', 'href'), '../?utm_source=nfc&utm_campaign=felices-fiestas');
        await p.click('[data-ff-catalogo]');
        await p.waitForFunction(() => document.body && document.body.textContent === 'destino');
        assert.ok(p.url().endsWith('/?utm_source=nfc&utm_campaign=felices-fiestas'), p.url());
        await p.contexto.close();
    },
    async 'Agéndanos: en Android abre «Nuevo contacto» con los datos (y s3d.vcf de respaldo); en iPhone, s3d.vcf'({ browser }) {
        const { whatsapp } = leerJson('config.json');
        const android = 'Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36';
        const p = await abrir(browser, 'felices-fiestas/', { vp: { width: 390, height: 844 },
            preparar: async pagina => pagina.addInitScript(ua => Object.defineProperty(navigator, 'userAgent', { get: () => ua }), android) });
        const enlaces = await p.locator('a[data-ff-contacto]').evaluateAll(as => as.map(a => a.getAttribute('href')));
        assert.equal(enlaces.length, 2);
        const respaldo = new URL('s3d.vcf', p.url()).href;   // p.url() ya es …/felices-fiestas/
        for (const href of enlaces) {
            assert.ok(href.startsWith('intent:#Intent;action=android.intent.action.INSERT;type=vnd.android.cursor.dir/contact;'), href);
            assert.ok(href.includes(`;S.phone=${encodeURIComponent('+' + whatsapp)};`), href);
            assert.ok(href.includes(`;S.name=${encodeURIComponent('S3D Impresión 3D')};`), href);
            assert.ok(href.endsWith(`;S.browser_fallback_url=${encodeURIComponent(respaldo)};end`), href);
        }
        // Al tocarlo aparece el aviso de cómo terminar (la navegación al intent se evita en la prueba).
        await p.evaluate(() => document.addEventListener('click', e => e.preventDefault(), true));
        await p.click('.ff-opcion[data-ff-contacto]');
        assert.equal(await p.locator('#ff-aviso-contacto').isVisible(), true);
        await p.waitForFunction(() => window.umami);
        assert.ok(p.eventos.some(e => e.nombre === 'fiestas_contacto'));
        await p.contexto.close();
        // Fuera de Android (iPhone, computadora) sigue siendo s3d.vcf.
        const q = await abrir(browser, 'felices-fiestas/');
        assert.deepEqual(await q.locator('a[data-ff-contacto]').evaluateAll(as => as.map(a => a.getAttribute('href'))), ['s3d.vcf', 's3d.vcf']);
        await q.contexto.close();
    },
    'el contacto de S3D (s3d.vcf) es una vCard válida con los datos de config.json'() {
        const { whatsapp, urlBase } = leerJson('config.json');
        const vcf = leer('felices-fiestas/s3d.vcf');
        assert.ok(vcf.startsWith('BEGIN:VCARD\r\nVERSION:3.0\r\n') && vcf.endsWith('END:VCARD\r\n'));
        assert.ok(!/[^\r]\n/.test(vcf), 'todas las líneas terminan en CRLF');
        for (const linea of vcf.split('\r\n')) assert.ok(Buffer.byteLength(linea) <= 75, `línea de más de 75 octetos: ${linea.slice(0, 30)}`);
        const desplegado = vcf.replace(/\r\n /g, '');
        assert.ok(desplegado.includes(`\r\nTEL;TYPE=CELL,VOICE:+${whatsapp}\r\n`));
        assert.ok(desplegado.includes(`\r\nURL:${urlBase}\r\n`));
        const foto = desplegado.match(/\r\nPHOTO;ENCODING=b;TYPE=PNG:([A-Za-z0-9+/=]+)\r\n/);
        assert.ok(foto, 'falta la foto');
        assert.ok(Buffer.from(foto[1], 'base64').equals(fs.readFileSync(path.join(RAIZ, 'assets/logo-192.png'))), 'la foto no es el logo');
    },
    async 'todo entra en una pantalla de celular, sin desplazarse, también con un nombre largo'({ browser }) {
        for (const [ancho, alto, ruta] of [[390, 844, ''], [360, 740, '?para=' + encodeURIComponent('equipo de Distribuidora Internacional')]]) {
            const p = await abrir(browser, 'felices-fiestas/' + ruta, { vp: { width: ancho, height: alto } });
            const sobra = await p.evaluate(() => [document.documentElement.scrollHeight - innerHeight, document.documentElement.scrollWidth - innerWidth]);
            assert.deepEqual(sobra, [0, 0], `${ancho}×${alto}${ruta}: sobra ${sobra}`);
            for (const selector of ['h1', '.ff-arbol', '.ff-opciones', '[data-ff-boton="cotizar"]', '.ff-pie']) {
                const caja = await p.locator(selector).boundingBox();
                assert.ok(caja && caja.y >= 0 && caja.y + caja.height <= alto, `${selector} no se ve completo en ${ancho}×${alto}`);
            }
            assert.deepEqual(p.errores, []);
            await p.contexto.close();
        }
    },
    async 'las ventanas se abren y se cierran con la ✕, con Esc y tocando fuera'({ browser }) {
        const p = await abrir(browser, 'felices-fiestas/', { vp: { width: 390, height: 844 } });
        const abierta = id => p.locator(`#${id}`).evaluate(d => d.open);
        await p.click('[data-hoja="ff-hoja-cambiar"]');
        assert.equal(await p.locator('#ff-hoja-cambiar ol').isVisible(), true);
        await p.click('#ff-hoja-cambiar [data-cerrar]');
        assert.equal(await abierta('ff-hoja-cambiar'), false);
        await p.click('[data-hoja="ff-hoja-usos"]');
        await p.keyboard.press('Escape');
        assert.equal(await abierta('ff-hoja-usos'), false);
        await p.click('[data-hoja="ff-hoja-saludo"]');
        await p.mouse.click(195, 40);   // el fondo oscuro, arriba de la ventana
        assert.equal(await abierta('ff-hoja-saludo'), false);
        // Tocar dentro de la ventana no la cierra.
        await p.click('[data-hoja="ff-hoja-usos"]');
        await p.click('#ff-hoja-usos h2');
        assert.equal(await abierta('ff-hoja-usos'), true);
        assert.deepEqual(p.errores, []);
        assert.deepEqual(p.violaciones, []);
        await p.contexto.close();
    }
};
