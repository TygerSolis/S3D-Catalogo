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
        await p.fill('#ff-nombre', 'Clínica <b>San Juan</b>');
        assert.equal(await p.locator('#ff-muestra-nombre').textContent(), 'Clínica bSan Juanb');
        const texto = new URL(await p.getAttribute('#ff-pedir-personal', 'href')).searchParams.get('text');
        assert.ok(texto.startsWith('Hola S3D, vi el saludo navideño con NFC'), texto);
        assert.ok(texto.endsWith('Sería con el nombre: «Clínica bSan Juanb».'), texto);
        await p.fill('#ff-nombre', '');
        assert.equal(await p.locator('#ff-muestra-nombre').textContent(), 'equipo de Ferretería López');
        const [nueva] = await Promise.all([p.contexto.waitForEvent('page'), p.click('[data-ff-boton="cotizar"]')]);
        await nueva.close();
        await p.waitForFunction(() => window.umami);
        assert.ok(p.eventos.some(e => e.nombre === 'fiestas_whatsapp' && e.datos.boton === 'cotizar'));
        assert.ok(p.eventos.some(e => e.nombre === 'clic_whatsapp' && e.datos.zona === 'felices-fiestas'));
        await p.contexto.close();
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
    async 'en el celular no hay desplazamiento lateral y el cambio de chip se despliega'({ browser }) {
        const p = await abrir(browser, 'felices-fiestas/?para=' + encodeURIComponent('equipo de Distribuidora Internacional'), { vp: { width: 360, height: 740 } });
        await p.click('.ff-cambiar summary');
        assert.equal(await p.locator('.ff-cambiar ol').isVisible(), true);
        await p.click('#ff-tab-contacto');
        assert.equal(await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 0);
        assert.deepEqual(p.errores, []);
        await p.contexto.close();
    }
};
