/* Comodidad en pantalla: pestañas, abrir y cerrar, modo claro/oscuro y, sobre todo, que la página no se mueva de donde
   estaba la persona. Todo funciona también sin este archivo (con más texto a la vista). No guarda datos de afiliados:
   en la pestaña del navegador solo recuerda la posición y qué bloques estaban abiertos. */
"use strict";
(function () {
  const raiz = document.documentElement;
  raiz.classList.add("js");
  const $ = (sel, desde) => (desde || document).querySelector(sel);
  const $$ = (sel, desde) => Array.from((desde || document).querySelectorAll(sel));

  // ---------------------------------------------------------------- memoria de la posición (por página)
  const llave = (ruta) => "vista:" + ruta;
  const leer = (k) => { try { return JSON.parse(sessionStorage.getItem(k)); } catch (e) { return null; } };
  const anotar = (k, v) => { try { v === null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* sin memoria: sigue igual */ } };
  let congelada = false;                       // la posición ya se decidió (p. ej. «ir arriba»)

  function recordar(extra) {
    if (congelada) return;
    anotar(llave(location.pathname), Object.assign({
      y: window.scrollY,
      abiertos: $$("details[open][id]").map((d) => d.id),
      plegados: $$("[data-abre][aria-expanded=true]").map((b) => b.dataset.abre).filter((id) => id !== "opciones" && id !== "ayuda"),
      pestana: ($(".panel.on") || {}).id || "",
      tablas: $$(".tw").map((t) => t.scrollTop),
      formato: ($("input[type=radio][name=formato]:checked") || {}).value,
      filtro: ($("[data-filtra]") || {}).value,
    }, extra || {}));
  }

  function recuperar() {
    const v = leer(llave(location.pathname)), ancla = decodeURIComponent(location.hash.slice(1));
    const destino = ancla && document.getElementById(ancla);
    const irALista = leer("ir-a-lista");
    anotar("ir-a-lista", null);
    if (ancla) history.replaceState(null, "", location.pathname + location.search);       // el navegador no salta por su cuenta
    if (v && v.formato) { const r = $('input[type=radio][name=formato][value="' + v.formato + '"]'); if (r) { r.checked = true; ponerFormato(v.formato); } }
    if (v && v.filtro) { const f = $("[data-filtra]"); if (f) { f.value = v.filtro; filtrar(f); } }
    if (v && v.pestana) mostrarPestana(v.pestana);
    if (destino) mostrarPestana(ancla);
    if (v) {
      v.abiertos.forEach((id) => { const d = document.getElementById(id); if (d) d.open = true; });
      v.plegados.forEach((id) => abrir(id, true));
    }
    if (destino) for (let d = destino; d; d = d.parentElement) if (d.tagName === "DETAILS") d.open = true;
    if (destino && (irALista || !v)) { if (irALista || !destino.classList.contains("panel")) destino.scrollIntoView({ block: "start" }); }
    else if (v) {
      $$(".tw").forEach((t, i) => { if (v.tablas[i]) t.scrollTop = v.tablas[i]; });
      window.scrollTo(0, destino && destino.classList.contains("panel") && v.pestana !== ancla ? 0 : v.y);      // otra pestaña: desde arriba
    }
    if (v && v.agregada) enfocarNueva(v.agregada);
  }

  function enfocarNueva(accion) {              // al agregar una fila, el cursor queda en ella
    const f = $$("form").find((x) => x.getAttribute("action") === accion);
    if (!f) return;
    const filas = $$("tbody tr", f).length ? $$("tbody tr", f) : $$(".contacto", f).filter((c) => $("input[name=c_nombre][type=text]", c));
    const campo = filas.length && $("input:not([type=hidden])", filas[filas.length - 1]);
    if (campo) { campo.scrollIntoView({ block: "center" }); campo.focus({ preventScroll: true }); }
  }

  // ---------------------------------------------------------------- pestañas y bloques
  function mostrarPestana(id) {
    const el = document.getElementById(id), panel = el && el.closest(".panel");
    if (!panel) return;
    $$("[data-pestanas] a").forEach((a) => {
      const p = document.getElementById(a.hash.slice(1)), si = p === panel;
      p.classList.toggle("on", si);
      si ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current");
    });
  }

  function abrir(id, si) {
    const p = document.getElementById(id);
    if (!p) return;
    const abierto = si === undefined ? p.classList.contains("plegado") : si;
    p.classList.toggle("plegado", !abierto);
    $$('[data-abre="' + id + '"]').forEach((b) => b.setAttribute("aria-expanded", String(abierto)));
  }

  // ---------------------------------------------------------------- envío en segundo plano
  function enviar(form, datos) {
    const cuerpo = new URLSearchParams(datos);
    // keepalive: termina de guardar aunque la persona cambie de página (el navegador lo limita a 64 KB)
    return fetch(form.getAttribute("action"), { method: "POST", body: cuerpo, credentials: "same-origin", keepalive: cuerpo.toString().length < 60000 });
  }

  // Ver u ocultar cédulas: se cambian solo las tablas, sin recargar; así no se pierde el lugar ni lo que se esté escribiendo
  async function cedulas(form) {
    const botones = $$("[data-cedulas] button");
    botones.forEach((b) => { b.disabled = true; });
    try {
      const r = await enviar(form, new FormData(form));
      if (!r.ok) throw new Error(r.status);
      const doc = new DOMParser().parseFromString(await r.text(), "text/html");
      if (!doc.body || doc.body.dataset.paso !== document.body.dataset.paso) throw new Error("otra página");
      $$("[data-con-cedulas]").forEach((t) => {
        const n = doc.getElementById(t.id);
        if (n) $("tbody", t).replaceWith(document.adoptNode($("tbody", n)));
      });
      const texto = $("[data-cedulas-texto]", doc).textContent;
      $$("[data-cedulas-texto]").forEach((e) => { e.textContent = texto; });
    } catch (e) {
      if (e instanceof TypeError) avisar("La aplicación no respondió. Revise que siga abierta; lo que ve en pantalla no se pierde.");
      else { recordar(); location.reload(); }
    } finally {
      botones.forEach((b) => { b.disabled = false; });
    }
  }

  function guardarSolo(form) {
    let enCurso = false, otraVez = false;
    const nota = $("[data-guardado]", form);
    const listo = nota && nota.textContent;
    async function guardar() {
      if (enCurso) { otraVez = true; return; }
      enCurso = true;
      if (nota) nota.textContent = "Guardando…";
      const datos = new FormData(form);
      $$("input[type=file]", form).forEach((i) => datos.delete(i.name));
      datos.set("accion", "auto");
      try {
        const r = await enviar(form, datos);
        if (!(r.headers.get("Content-Type") || "").includes("json")) throw new Error(r.status);
        const res = await r.json();
        if (nota) nota.textContent = res.error || "Guardado.";
        if (res.filas) estados(form, res.filas);
      } catch (e) {
        if (nota) nota.textContent = "No se pudo guardar. Revise que la aplicación siga abierta.";
      }
      enCurso = false;
      if (otraVez) { otraVez = false; guardar(); }
      else if (nota) setTimeout(() => { if (nota.textContent === "Guardado.") nota.textContent = listo; }, 2500);
    }
    form.addEventListener("change", (e) => { if (e.target.type !== "file" && e.target.name) guardar(); });
  }

  function estados(form, problemas) {
    $$(".contacto", form).forEach((c, i) => {
      if (c.dataset.estado === "fuera" || problemas[i] === undefined) return;
      const mal = problemas[i], etiqueta = $(".etiqueta", c);
      if (c.dataset.estado === (mal ? "falta" : "listo") && !mal) return;      // no cambió (conserva «Enviado»)
      c.dataset.estado = mal ? "falta" : "listo";
      etiqueta.className = "etiqueta" + (mal ? " mal" : "");
      etiqueta.textContent = mal || "Listo";
    });
    ["falta", "listo"].forEach((q) => $$('[data-cuenta="' + q + '"]', form).forEach((e) => { e.textContent = $$('.contacto[data-estado="' + q + '"]', form).length; }));
  }

  // ---------------------------------------------------------------- mensaje del correo
  function verMuestra() {
    const m = $("#muestra");
    if (!m) return;
    const campos = JSON.parse(m.dataset.campos);
    $$("[data-muestra]").forEach((e) => {
      $('[data-sale="' + e.dataset.muestra + '"]', m).textContent = e.value.replace(/\{(\w+)\}/g, (t, k) => (k in campos ? campos[k] : t));
    });
  }

  function ponerFormato(formato) { $$("a[data-formato]").forEach((a) => { a.href = a.href.replace(/formato=\w+/, "formato=" + formato); }); }

  function filtrar(campo) {
    const q = sinTildes(campo.value); let n = 0;
    $$(campo.dataset.filtra).forEach((x) => { x.hidden = !sinTildes(x.dataset.nombre).includes(q); if (!x.hidden) n++; });
    $("[data-sin-resultados]").hidden = n > 0;
  }

  const sinTildes = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();

  // ---------------------------------------------------------------- avisos y espera
  function avisar(texto) {
    $$(".aviso").forEach((a) => a.remove());
    const a = document.createElement("div"), t = document.createElement("span"), b = document.createElement("button");
    a.className = "aviso err"; a.setAttribute("role", "alert"); t.textContent = texto;
    b.className = "btn sec"; b.type = "button"; b.dataset.cerrar = ""; b.textContent = "Entendido";
    a.append(t, b); $("main").append(a);
  }

  async function copiar(boton) {
    const texto = boton.dataset.copiar;
    let listo = false;
    try { await navigator.clipboard.writeText(texto); listo = true; }
    catch (e) {                                // la ventana de escritorio puede no dar acceso al portapapeles
      const c = document.createElement("textarea");
      c.value = texto; c.className = "sr"; document.body.append(c); c.select();
      try { listo = document.execCommand("copy"); } catch (e2) { /* se avisa abajo */ }
      c.remove();
    }
    boton.textContent = listo ? "Copiado" : "No se pudo copiar";
  }

  // Un archivo más grande de lo que recibe el servidor se avisa antes de subirlo (si no, el navegador corta con un error)
  function muyGrande(form) {
    const limite = Number(document.body.dataset.limiteSubida);
    const total = $$("input[type=file]", form).reduce((n, i) => n + Array.from(i.files).reduce((m, f) => m + f.size, 0), 0);
    if (!limite || total < limite) return false;
    avisar("Lo que eligió pesa " + (total / 1024 ** 3).toFixed(1).replace(".", ",") + " GB y en el navegador se admite hasta " +
      (limite / 1024 ** 3).toFixed(0) + " GB. Use la aplicación de escritorio, cargue los archivos uno por uno o guárdelos como CSV.");
    $$("input[type=file]", form).forEach((i) => { i.value = ""; });
    return true;
  }

  let espera = 0, enCurso = false;             // enCurso: un doble clic no envía dos veces los mismos correos
  function ocupado() { clearTimeout(espera); espera = setTimeout(mostrarEspera, 400); }
  function mostrarEspera() {
    $$(".aviso").forEach((a) => a.remove());
    const a = document.createElement("div");
    a.className = "aviso espera"; a.setAttribute("role", "status"); a.textContent = "Un momento, estamos trabajando…";
    $("main").append(a);
  }

  // ---------------------------------------------------------------- al abrir la página
  document.addEventListener("DOMContentLoaded", () => {
    if ("scrollRestoration" in history) history.scrollRestoration = "manual";
    recuperar();
    verMuestra();
    $$("form[data-guarda-solo]").forEach(guardarSolo);
    const marcados = () => $$("[data-marcados]").forEach((e) => { e.textContent = $$("#enviar input[name=id]:checked").length; });
    marcados();
    // Lo último usado en un campo de texto del mensaje: ahí se agregan los datos
    let campo = $("textarea[data-muestra]");
    $$("[data-muestra]").forEach((e) => e.addEventListener("focus", () => { campo = e; }));

    document.addEventListener("click", (e) => {
      const t = e.target.closest("a,button");
      if (!t) return;
      if (t.closest("[data-pestanas]")) { e.preventDefault(); mostrarPestana(t.hash.slice(1)); history.replaceState(null, "", location.pathname + location.search); return; }
      if (t.dataset.abre) return abrir(t.dataset.abre);
      if (t.dataset.copiar) { copiar(t); return; }
      if ("cerrar" in t.dataset) return t.closest(".aviso").remove();
      if (t.dataset.campo && campo) {
        campo.setRangeText(t.dataset.campo, campo.selectionStart, campo.selectionEnd, "end");
        campo.focus(); verMuestra(); campo.dispatchEvent(new Event("change", { bubbles: true })); return;
      }
      if (t.dataset.ver) {
        $$("[data-ver]").forEach((b) => b.setAttribute("aria-pressed", String(b === t)));
        $$(".contacto").forEach((c) => { c.hidden = t.dataset.ver !== "todos" && c.dataset.estado !== t.dataset.ver; });
        return;
      }
      if ("elegir" in t.dataset) {             // «Cargar…»: primero se elige el archivo y luego se envía solo
        const f = $("input[type=file]", t.parentElement);
        if (!f.files.length) { e.preventDefault(); f.click(); }
        return;
      }
      if (t.tagName === "A" && "arriba" in t.dataset) { recordar(); anotar(llave(t.pathname), null); congelada = true; }
      if (t.tagName === "A" && "lista" in t.dataset) anotar("ir-a-lista", true);
    });

    document.addEventListener("change", (e) => {
      const t = e.target;
      if (t.type === "file" && t.files.length) $("[data-elegir]", t.parentElement).click();
      if (t.name === "formato" && t.type === "radio") ponerFormato(t.value);
      if (t.name === "forma") { abrir("cuenta-smtp", t.value === "smtp"); $("#como-se-envia summary .nota").textContent = t.parentElement.textContent.trim().split(":")[0]; }
      if (t.name === "estado" || t.name === "deps") {
        $("#vigentes summary .nota").textContent = $$("[name=estado]:checked").length + " de " + $$("[name=estado]").length + " estados marcados · departamentos " + $("[name=deps]").value;
      }
      marcados();
    });

    document.addEventListener("input", (e) => {
      if (e.target.dataset.muestra) verMuestra();
      if (e.target.dataset.filtra) filtrar(e.target);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.dataset.filtra) e.preventDefault(); });

    document.addEventListener("submit", (e) => {
      const f = e.target, b = e.submitter;
      if ("cedulas" in f.dataset) { e.preventDefault(); cedulas(f); return; }
      if ("modoForm" in f.dataset) {
        e.preventDefault();
        const nuevo = raiz.dataset.modo === "oscuro" ? "claro" : "oscuro", datos = new FormData();
        raiz.dataset.modo = nuevo; datos.set("modo", nuevo); enviar(f, datos).catch(() => {});
        return;
      }
      if (muyGrande(f)) { e.preventDefault(); return; }
      if (enCurso) { e.preventDefault(); return; }
      if ("descarga" in f.dataset) return;     // baja un archivo: la página no cambia
      if (b && "resultado" in b.dataset) { recordar({ y: 0, abiertos: [], plegados: [] }); congelada = true; }
      else if (b && "arriba" in b.dataset) {      // la página siguiente se ve desde arriba
        recordar(); anotar(llave(f.id === "continuar" ? "/paso/2" : f.id === "libreta" ? "/paso/6/correo/revisar" : ""), null); congelada = true;
      }
      else if (b && b.value === "agregar") { recordar({ agregada: f.getAttribute("action") }); congelada = true; }
      else recordar();
      enCurso = true;
      ocupado();
    });
  });
  window.addEventListener("pagehide", () => recordar());
  window.addEventListener("pageshow", (e) => { congelada = false; enCurso = false; clearTimeout(espera); if (e.persisted) $$(".aviso.espera").forEach((a) => a.remove()); });
})();
