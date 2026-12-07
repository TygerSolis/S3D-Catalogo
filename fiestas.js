/**
 * Saludo navideño con NFC (/felices-fiestas/, D15).
 *  - ?para=<nombre> personaliza el título («¡Felices Fiestas, equipo de X!»): cada chip puede llevar su propio enlace.
 *    El nombre se limpia (letras, números, espacio y & . , ' ( ) · -; máx. 40) y se escribe con textContent.
 *  - Todo entra en una pantalla: las opciones abren ventanas (<dialog>) que se cierran con ✕, Esc o tocando fuera.
 *  - Ejemplos de uso en pestañas accesibles (clic, flechas, Inicio y Fin): qué pasaría al acercar el celular.
 *  - «Su propio saludo»: vista previa con el nombre que escribe el visitante; el WhatsApp lleva ese nombre.
 *  - Analítica: fiestas_ventana { ventana }, fiestas_demo { uso }, fiestas_whatsapp { boton }, fiestas_contacto,
 *    fiestas_catalogo (y fiestas_producto { producto } por data-evento, en analytics.js); sin píxel aquí.
 */
(function () {
    const MAX = 40;
    const NO_PERMITIDOS = /[^\p{L}\p{N} &.,'’()·-]/gu;
    const limpiar = texto => String(texto || '').replace(NO_PERMITIDOS, '').replace(/\s+/g, ' ').trim().slice(0, MAX).trim();
    const track = (evento, datos) => { if (window.s3dTrack) window.s3dTrack(evento, datos); };

    // ---------- Saludo con nombre desde la dirección ----------
    const para = limpiar(new URLSearchParams(location.search).get('para'));
    const caja = document.getElementById('ff-para');
    const destino = document.getElementById('ff-para-nombre');
    if (para && caja && destino) {
        destino.textContent = para;
        caja.hidden = false;
        caja.closest('h1').classList.add('ff-con-nombre');   // título más pequeño para que siga entrando en pantalla
        document.title = `¡Felices Fiestas, ${para}! | S3D`;
    }

    // ---------- Ventanas ----------
    document.querySelectorAll('[data-hoja]').forEach(boton => {
        boton.addEventListener('click', () => {
            const hoja = document.getElementById(boton.dataset.hoja);
            if (!hoja || typeof hoja.showModal !== 'function' || hoja.open) return;
            hoja.showModal();
            track('fiestas_ventana', { ventana: boton.dataset.hoja.replace('ff-hoja-', '') });
        });
    });
    document.querySelectorAll('.ff-hoja').forEach(hoja => {
        // Tocar fuera (el fondo es el propio <dialog>: su contenido ocupa todo el recuadro) o la ✕ la cierra.
        hoja.addEventListener('click', evento => {
            if (evento.target === hoja || evento.target.closest('[data-cerrar]')) hoja.close();
        });
    });

    // ---------- Ejemplos de uso (pestañas) ----------
    const pestanas = [...document.querySelectorAll('.ff-usos [role="tab"]')];
    function elegir(pestana, enfocar) {
        pestanas.forEach(otra => {
            const activa = otra === pestana;
            otra.setAttribute('aria-selected', String(activa));
            otra.tabIndex = activa ? 0 : -1;
            const panel = document.getElementById(otra.getAttribute('aria-controls'));
            if (panel) panel.hidden = !activa;
        });
        if (enfocar) pestana.focus();
    }
    pestanas.forEach((pestana, i) => {
        pestana.addEventListener('click', () => {
            if (pestana.getAttribute('aria-selected') === 'true') return;
            elegir(pestana);
            track('fiestas_demo', { uso: pestana.dataset.uso });
        });
        pestana.addEventListener('keydown', evento => {
            const paso = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[evento.key];
            let siguiente = null;
            if (paso) siguiente = pestanas[(i + paso + pestanas.length) % pestanas.length];
            else if (evento.key === 'Home') siguiente = pestanas[0];
            else if (evento.key === 'End') siguiente = pestanas[pestanas.length - 1];
            if (!siguiente) return;
            evento.preventDefault();
            elegir(siguiente, true);
        });
    });

    // ---------- Su propio saludo ----------
    const nombre = document.getElementById('ff-nombre');
    const muestra = document.getElementById('ff-muestra-nombre');
    const pedir = document.getElementById('ff-pedir-personal');
    if (nombre && muestra && pedir) {
        const ejemplo = muestra.textContent;
        const base = new URL(pedir.href);   // número y mensaje vienen del HTML (config.json)
        const telefono = base.searchParams.get('phone');
        const mensaje = base.searchParams.get('text') || '';
        nombre.addEventListener('input', () => {
            const valor = limpiar(nombre.value);
            muestra.textContent = valor || ejemplo;
            const texto = valor ? `${mensaje} Sería con el nombre: «${valor}».` : mensaje;
            pedir.href = `${base.origin}${base.pathname}?phone=${encodeURIComponent(telefono)}&text=${encodeURIComponent(texto)}`;
        });
    }

    // ---------- Agéndanos ----------
    // En iPhone, s3d.vcf abre la ficha del contacto («Crear contacto nuevo»). En Android, Chrome descargaría el archivo:
    // se intenta abrir la pantalla «Nuevo contacto» de la app de contactos con los datos ya puestos (intent de Android);
    // si el celular no lo permite, el navegador usa browser_fallback_url y baja s3d.vcf, con un aviso de cómo terminar.
    const esAndroid = /Android/i.test(navigator.userAgent);
    const avisoContacto = document.getElementById('ff-aviso-contacto');
    let temporizador = null;
    document.querySelectorAll('a[data-ff-contacto]').forEach(enlace => {
        if (!esAndroid || !enlace.dataset.telefono) return;
        const v = encodeURIComponent;
        const respaldo = new URL(enlace.getAttribute('href'), location.href).href;
        const datos = [['name', enlace.dataset.nombre], ['phone', enlace.dataset.telefono], ['email', enlace.dataset.correo], ['company', 'S3D']]
            .filter(([, valor]) => valor).map(([clave, valor]) => `S.${clave}=${v(valor)}`);
        enlace.href = `intent:#Intent;action=android.intent.action.INSERT;type=vnd.android.cursor.dir/contact;${datos.join(';')};i.phone_type=2;S.browser_fallback_url=${v(respaldo)};end`;
        enlace.addEventListener('click', () => {
            if (!avisoContacto) return;
            avisoContacto.hidden = false;
            clearTimeout(temporizador);
            temporizador = setTimeout(() => { avisoContacto.hidden = true; }, 8000);
        });
    });

    // ---------- Analítica de botones ----------
    document.addEventListener('click', evento => {
        const boton = evento.target.closest('[data-ff-boton]');
        if (boton) track('fiestas_whatsapp', { boton: boton.dataset.ffBoton });
        if (evento.target.closest('[data-ff-contacto]')) track('fiestas_contacto');
        if (evento.target.closest('[data-ff-catalogo]')) track('fiestas_catalogo');
    });
})();
