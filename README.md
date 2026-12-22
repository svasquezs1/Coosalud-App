# Cruce de afiliados — Coosalud EPS

Aplicación de escritorio (Python · Flask · DuckDB · ventana propia con pywebview; también funciona en el navegador) que automatiza el **cruce mensual de afiliados**: cruce contra BDUA → IPS por municipio y régimen → documentos y contactos → archivos para descargar.
Proyecto académico EAFIT (Sistemas de Información, 2026-2) con Coosalud EPS. Equipo: Santiago José Puello Berrocal · Juan Diego Muñoz Buitrago · Sebastián Vásquez Saldarriaga.

> 🔒 **Este repositorio no contiene datos reales y nunca debe contenerlos** (datos de salud, Ley 1581 de 2012). Para probar se usan solo los archivos de `datos_prueba_ficticios/`.

## Accesos directos
| Quiero… | Ir a |
|---|---|
| Ejecutarlo ya | [1. Inicio rápido](#1-inicio-rápido) |
| Usarlo con 6 a 10 millones de afiliados / armar el .exe | [Aplicación de escritorio y archivos grandes](#aplicación-de-escritorio-y-archivos-grandes) |
| Saber cómo se usa | [2. Uso paso a paso](#2-uso-paso-a-paso) |
| Ver qué columnas piden y qué archivos entrega | [3. Archivos de entrada y salida](#3-archivos-de-entrada-y-salida) |
| Entender las reglas del negocio | [4. Reglas de negocio](#4-reglas-de-negocio) |
| Entender cómo está construido | [5. Arquitectura](#5-arquitectura) |
| Conocer las reglas de buena programación | [6. Buenas prácticas](#6-buenas-prácticas-de-programación) |
| Revisar seguridad y privacidad | [7. Seguridad y privacidad](#7-seguridad-y-privacidad) |
| Correr las pruebas | [8. Pruebas](#8-pruebas) |
| Ponerlo en un servidor | [9. Servidor de la empresa](#9-servidor-de-la-empresa) |
| Ver qué está hecho y qué falta | [10. Estado y backlog](#10-estado-del-proyecto-y-backlog) |
| Subirlo a GitHub (privado) | [11. Subir a GitHub](#11-subir-a-github-de-forma-privada) |
| Resolver un error | [12. Problemas frecuentes](#12-problemas-frecuentes) |
| Enviar los archivos por correo a cada municipio | [Envío por correo](#envío-por-correo-a-cada-municipio) |

---

## 1. Inicio rápido
Requisitos: **Python 3.11 o superior** (probado con 3.13 y 3.14).

**Opción A — un solo comando**
- Mac / Linux: `./iniciar.sh` (si no deja: `chmod +x iniciar.sh`)
- Windows: doble clic en `iniciar.bat`

Crean el entorno `.venv`, instalan lo necesario y abren la aplicación **en su propia ventana**. Para usarla en el navegador (<http://localhost:8080>): `./iniciar.sh --navegador` o `iniciar.bat --navegador`.

**Opción B — manual**
```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py                      # en el navegador: http://localhost:8080
# o, en ventana propia:  pip install -r requirements-escritorio.txt && python escritorio.py
```
> ⚠️ Ejecute siempre con el entorno activo (`python app.py` después de activarlo, o `.venv/bin/python app.py`). Con el Python del sistema aparece `ModuleNotFoundError: No module named 'pandas'`.

Para probar: en el paso 1 suba los cinco archivos de `datos_prueba_ficticios/` (`BD_SINERGIA_DEMO.xlsx` = base nacional; los otros cuatro = tablas BDUA).

---

## 2. Uso paso a paso
| Paso | Qué hace | Botón principal |
|---|---|---|
| **1. Cargar archivos** | Sube la base nacional y 1–4 tablas BDUA (Excel o CSV); valida columnas y dice cuál falta (y deja elegir qué columna del archivo es); la tabla **Nombres de columnas** renombra campos sin tocar el archivo; se marcan los estados vigentes y los departamentos (`05,17,27`) | Subir archivos → Continuar al cruce |
| **2. Cruce con BDUA** | Depura repetidos; muestra cuántos cruzan, cuáles **no** cruzan y qué no vigentes sí aparecen en BDUA. Llaves a elegir (una, dos o las tres): tipo y número (por defecto), solo número y `AFL_ID_BDUA` | Ejecutar cruce |
| **3. IPS por municipio** | Compara la IPS de cada afiliado con la regla de su municipio y régimen. Las reglas se agregan, editan, quitan, importan/exportan en CSV | Revisar IPS |
| **4. Documentos y contactos** | Revisa edad vs. tipo de documento (a una fecha de referencia) y separa a quienes tienen celular/correo válidos | Revisar documentos y contactos |
| **5. Resumen** | Indicadores del ciclo y afiliados por IPS | Continuar a descargas y envíos |
| **6. Descargas y envíos** | 9 archivos en Excel o CSV, más un archivo por régimen, municipio e IPS (`BD SUBSIDIADO - ABEJORRAL <IPS>`), uno a uno o todos en un ZIP. Cuatro partes: **Descargas**, **Correos** (uno por municipio), **Mensaje** (con vista previa) y **Enviados** | Descargar · Revisar y enviar |

**Cómo está organizada la pantalla.** A la izquierda van los seis pasos, con un chulo en los que ya terminó. Cada paso muestra solo lo principal; los detalles (reglas, listas de afiliados, todos los números, ayuda en «¿Cómo funciona?») están cerrados y se abren con un clic. Las zonas donde se cargan o se descargan archivos tienen fondo gris.

Arriba, en cualquier paso: **Ver cédulas / Ocultar cédulas** (por defecto salen enmascaradas; cambia todas las listas y usted queda en el mismo punto de la pantalla), **Modo oscuro / Modo claro** (se recuerda para la próxima vez) y **Opciones → Limpiar todos los datos** (púlselo al terminar). Los pasos van en orden y, si cambia algo de un paso, **se borran los resultados de los siguientes** a propósito.

---

## 3. Archivos de entrada y salida
**Nombres de columnas (alias).** Si el nivel nacional cambia un nombre, no hay que tocar el archivo ni el código: en el paso 1, «Nombres de columnas» dice cómo se llama en el archivo y cómo la reconoce la aplicación, o se elige la columna al ver el aviso «Falta X». Los valores iniciales (`CODIGOIPS`→`IPS_ASIGNADA`, `PORTABILIDAD_VIGENTE`→`PORTABILIDAD`, `DIVIPOLA_PORTABILIDAD`→`DANE`, `COD_TIPO_POBLACION`→`TIPO_POBLACION`, etc., tomados del mapeo del cargue a SQL) están en `datos/alias_columnas.csv`; lo que se edite en pantalla dura la sesión y se puede descargar/cargar en CSV. Mayúsculas, minúsculas y espacios no importan, y si el archivo ya trae el nombre de destino no se renombra.

**Base nacional** — obligatorias: `TIPO_IDENTIFICACION`, `NUMERO_IDENTIFICACION`, `ESTADO`, `DEPARTAMENTO`, `PORTABILIDAD`, `DEPARTAMENTO_PORTABILIDAD`, `CIUDAD_PORTABILIDAD`, `REGIMEN`, `IPS_ASIGNADA`, `FECHA_NACIMIENTO`. Opcionales: `CELULAR`, `CORREO_ELECTRONICO` (sin ellas se omite la parte de contactos), `CIUDAD`.
**Tablas BDUA** (`AFI_BDUA`, `AFI_EPSS42`, `AFI_ESSC24`, `AFI_EPS042`) — obligatorias: `TIPO_IDENTIFICACION`, `NUMERO_IDENTIFICACION`, `ESTADO`. Las columnas extra se ignoran. Hoy se lee **solo la primera hoja** de cada Excel.

**Salidas (paso 6):** `base_final_depurada` · `vigentes_que_no_cruzan_con_BDUA` · `no_vigentes_encontrados_en_BDUA` · `IPS_por_corregir` · `municipios_sin_regla_de_IPS` · `documentos_por_revisar` · `contactos_para_envio` · `sin_contacto_valido` · `resumen_del_ciclo` (solo conteos, sin datos personales). Nombre: `<archivo>_AAAA-MM-DD.xlsx|csv`.

---

## 4. Reglas de negocio
Las marcadas **(por confirmar)** deben validarse con Sandra / el Dr. Edwin; **(pendiente)** = aún no implementado.

1. **Vigentes:** estado dentro de los marcados en pantalla. Preseleccionados: `VIGENTE`, `VIGENTE CS`, `COBERTURA INICIAL`, `ACTIVO EN PROCESO DE TRASLADO DE SALIDA`, `VIGENTE - PENDIENTE INICIO COBERTURA RC`, `AC` **(por confirmar)**.
2. **Alcance:** vigentes cuyo `DEPARTAMENTO` está en la lista, o con `PORTABILIDAD = SI` hacia un departamento de la lista.
3. **Base depurada:** una fila por persona (`TIPO|NÚMERO`); si está repetida se prefiere la de portabilidad hacia la zona.
4. **Cruce:** llaves a elegir (HU-24), se puede marcar una, dos o las tres: `TIPO|NÚMERO` (por defecto), solo número y `AFL_ID_BDUA`, contra las tablas BDUA. Con varias marcadas, el afiliado cruza si coincide por **cualquiera** de ellas, y la pantalla muestra cuántos coinciden por cada una. Quien no tenga el dato de ninguna llave marcada no cruza y se informa cuántos son. Con `AFL_ID_BDUA`, la columna debe estar en todos los archivos; si falta, se avisa antes de cruzar.
5. **IPS:** regla = `DEPARTAMENTO + MUNICIPIO + RÉGIMEN` (o `*`) → IPS principal + otras permitidas, usando el **departamento/municipio de portabilidad**. Correcta si la IPS es una permitida; si no, se propone la principal; sin regla → lista con la IPS más frecuente y botón "Crear regla". Aplicar la propuesta trabaja en una copia (`IPS_ORIGINAL`). *(pendiente: portabilidad según el procedimiento SQL, IPS por residencia)*.
6. **Documentos (reglas iniciales, por confirmar):** CC 18–120 años · TI 7–17 · RC 0–6 · CN máximo 90 días de vida (los CN vencidos pueden salir de la base final). La edad se calcula a la fecha de referencia elegida.
7. **Contactos:** celular válido = 10 dígitos que empiezan por 3 (se ignora el prefijo 57); correo válido = forma `algo@dominio.ext`. Categorías: ambos · solo celular · solo correo · ninguno.
8. **Pendientes de la reunión con Sandra:** sincronización (añadir activos / eliminar inactivos), identificación de personas especiales CIDH (`TIPO_POBLACION = 9-CIDH`) antes de documentos y contactos, y exportables por municipio y por `CODIGOIPS`.

Las reglas de IPS y de documento por defecto están en `datos/reglas_ips.csv` (67 reglas; incluye 05-042 Santa Fe de Antioquia, que aparece en las consultas por municipio del área) y `datos/reglas_documento.csv`: son **datos editables, no código**.

---

## 5. Arquitectura
```mermaid
flowchart LR
  N[Navegador] --> A[app.py<br/>rutas · sesión · cabeceras]
  A --> T[templates/ · static/]
  A --> P[cruce/proceso.py<br/>cruzar · revisar_ips · revisar_documentos_y_contactos]
  A --> L[cruce/lectura.py] & E[cruce/exportar.py] & S[cruce/sesion.py]
  S --> C[cruce/config.py] --> R[(datos/*.csv)]
```
| Archivo | Responsabilidad | No debe |
|---|---|---|
| `app.py` | Rutas Flask, sesión, cabeceras de seguridad, descargas | Contener reglas de negocio |
| `cruce/proceso.py` | Las 3 reglas de negocio como **funciones puras** (consultas DuckDB) | Importar Flask ni leer archivos |
| `cruce/motor.py` | DuckDB en memoria (comprimida) por sesión y `Tabla`: tabla/vista con orden `_fila` que se usa como un DataFrame sin traer millones de filas a Python | Conocer las reglas |
| `cruce/lectura.py` | Excel/CSV/SQL → Tabla de texto con encabezados en MAYÚSCULAS (los CSV grandes, por partes de un millón de filas) | Decidir qué columnas importan |
| `cruce/exportar.py` | Tabla → `.xlsx`/`.csv` por tramos (a memoria en el navegador, directo al archivo elegido en escritorio) | Conocer las reglas |
| `cruce/sesion.py` | Estado por persona; navegador: se borra a las **72 h sin uso** (hilo de limpieza); escritorio: al cerrar. Borra en cascada | Conocer HTTP |
| `cruce/municipios.py` | Agrupa la base final por régimen, municipio e IPS y arma los archivos por prestador (nombres de archivo) | Leer o escribir archivos |
| `cruce/sqlserver.py` | Lectura de tablas desde SQL Server (solo SELECT, nombres validados) → la misma tabla de texto que un archivo | Conocer Flask ni guardar claves |
| `cruce/acceso.py` | Quién usa la app: usuario del equipo, clave compartida o usuario de Windows | Conocer las rutas |
| `cruce/config.py` | Constantes y carga de reglas y alias por defecto | Tener reglas incrustadas |
| `servidor.py` | Arranque con waitress y variables de entorno (modo navegador) | Tener rutas |
| `escritorio.py` | Ventana propia, diálogos del sistema para abrir/guardar, servidor interno con llave | Tener reglas |
| `templates/` `static/` | Pantallas en HTML + CSS. `static/app.js` solo agrega comodidad (pestañas, conservar la posición, guardar solo): **sin él todo sigue funcionando** | Calcular nada |
| `tests/` | 65 pruebas con datos ficticios | Usar datos reales |

**Decisiones clave y por qué**
- *Flask + HTML en el servidor, sin JS:* lo usa una analista desde el navegador sin instalar nada; menos piezas y más fácil de asegurar con un equipo de tres.
- *Capas con dependencias en un solo sentido* (`app.py → cruce/`, nunca al revés): la lógica se prueba sin servidor y se puede cambiar la fuente de datos (p. ej. SQL Server) tocando solo `lectura.py`.
- *Sin persistencia:* nada queda guardado al terminar. En el navegador todo vive en memoria; la aplicación de escritorio se apoya en una carpeta privada que se borra al cerrar. Menos copias de datos de salud = menos riesgo.
- *DuckDB en vez de pandas para los datos:* con 6 a 20 millones de afiliados pandas necesita decenas de GB de RAM. DuckDB trabaja con columnas comprimidas y por partes. Las reglas siguen siendo funciones puras, escritas en SQL.
- *Reglas como datos (CSV + pantalla):* los contratos cambian casi cada mes.
- *Un solo proceso con varios hilos:* el estado de cada persona vive en la memoria del proceso (no usar varios *workers*).
- *Columnas internas con prefijo `_` (`_k`, `_tabla`, `_estado`):* un error real (`KeyError: 'ESTADO_BDUA'`) mostró que la base nacional puede traer columnas con el mismo nombre que las de salida.

**Rutas:** `GET /paso/<n>` · `POST /paso/1/subir|quitar|continuar` · `POST /paso/2/ejecutar` · `POST /paso/3/accion` · `GET /reglas_ips.csv` · `POST /paso/4/accion` · `GET /descargar?clave=…&formato=xlsx|csv` · `POST /mascara` · `POST /limpiar`. Cada acción es un `POST` que redirige a un `GET` (así recargar no repite la acción).

**Cómo crece sin romper las capas:** llave `AFL_ID_BDUA` = parámetro nuevo en `cruzar()`; portabilidad/sincronización/CIDH = funciones puras nuevas en `cruce/` + un paso en `app.py`; SQL Server = módulo nuevo que devuelva los mismos `DataFrame` que `lectura.py`.

---

## 6. Buenas prácticas de programación
**Principios:** KISS (lo más simple que cumpla) · YAGNI (nada que ninguna historia pida) · DRY (cada regla en un solo lugar) · separación de responsabilidades · alta cohesión y bajo acoplamiento · fallar pronto y con un mensaje claro · privacidad por diseño.

**SOLID aplicado:** *S* un motivo de cambio por módulo (⚠️ `app.py` aún mezcla rutas con armado de tablas) · *O* agregar una regla de IPS no modifica código · *L* cualquier fuente que entregue un `DataFrame` con las columnas esperadas sirve · *I* las funciones piden solo lo que usan (`revisar_ips(base, reglas, aplicar)`) · *D* la lógica no depende de Flask: recibe datos y reglas por parámetro.

**Reglas para escribir código aquí**
1. **Lógica en `cruce/`, no en `app.py`.** Una ruta se lee en ~10 líneas: validar → llamar → guardar en sesión → redirigir. `cruce/` no importa Flask.
2. **Funciones puras:** todo entra por parámetros (incluida la fecha de referencia); no se lee la hora del sistema, ni archivos, ni globales.
3. **No mutar las entradas:** `base.copy()` antes de agregar columnas; devolver resultados nuevos (`dataclass`).
4. **Nombres:** `snake_case`; dominio en español (`cruzar`, `reglas_ips`), términos técnicos universales en inglés; nombres que dicen *qué es* (`por_corregir`, no `df2`); constantes con nombre, sin números mágicos.
5. **Tipos y docstrings** en funciones públicas; el comentario explica el **porqué**, no el qué.
6. **Datos externos no confiables:** leer todo como texto (no se pierden ceros: `05`, `001`), normalizar al entrar, validar columnas y decir cuál falta, tolerar duplicados y vacíos, usar columnas internas con prefijo `_`.
7. **Datos grandes (DuckDB):** nunca traer una tabla completa a Python (`Tabla.df()` es solo para tablas pequeñas y pruebas); usar `len()`, `head()`, `contar_por()` y `lotes()`. Cada tabla lleva `_fila` y todo resultado se ordena por ella. Nombres de columna con `q()`, valores con `lit()`/`lista_lit()`: **nunca** pegar texto del usuario en el SQL. Columnas internas con prefijo `_`/`__`. Para comprobar un cambio: las salidas deben quedar idénticas a las de antes con los datos ficticios (ver sección 8).
8. **Errores:** excepciones específicas; `except Exception` solo en el borde (subida de archivos) y convertido en mensaje comprensible; **mensajes y registros sin datos personales**.
9. **Configuración y secretos:** variables de entorno (`CRUCE_HOST`, `CRUCE_PUERTO`, `CRUCE_CLAVE`, `CRUCE_USUARIO`); valores por defecto seguros; nunca claves en el código.
10. **Seguridad:** Jinja con autoescape (no `|safe` con datos), nada de `eval`/`pickle`, validar entradas del usuario, claves con `secrets.compare_digest`.
11. **Dependencias:** pocas y justificadas; rangos con tope mayor (`flask>=3.0,<4`).
12. **Rendimiento:** primero correcto y probado, luego medir. Con ~400 000 filas el cálculo tarda segundos; lo lento es leer/escribir Excel → usar CSV.
13. **Cada error real → una prueba de regresión** antes de corregirlo.

**Antipatrones a evitar:** datos reales en el repo · "función Dios" que lee, calcula y muestra · variables globales mutables · reglas incrustadas en el código · `except: pass` · optimizar sin medir · pull requests gigantes.

**Lista para revisar un pull request:** ¿cumple todos los criterios de aceptación? · ¿hay pruebas que fallarían si se rompe? · ¿casos límite (vacíos, duplicados, ceros, fechas inválidas)? · ¿la lógica nueva está en `cruce/`? · ¿sin datos reales ni secretos? · ¿no escribe archivos ni registra datos personales? · ¿pruebas en verde? · ¿lo revisó otra persona?

**Git:** una historia = una rama (`HU-09-documentos-edad`) = un pull request pequeño revisado por otra persona. Commits: `HU-09: validar edad contra el tipo de documento` (prefijos sin historia: `fix:`, `docs:`, `test:`, `refactor:`, `chore:`).

**Deuda técnica conocida:** `app.py` (≈370 líneas) mezcla rutas con descargas y tablas; `proceso.py` se dividirá en módulos al agregar portabilidad y CIDH; solo se lee la primera hoja de un Excel; estilo compacto (varias instrucciones por línea); sin token CSRF (se usa `SameSite=Strict`); sin límites de tamaño ni de sesiones simultáneas; `int(accion[7:])` sin validar; con un proxy HTTPS la cookie necesitará `ProxyFix` para marcarse `Secure`.

---

## 7. Seguridad y privacidad
- **Sin persistencia:** los datos de cada persona viven en su propia base DuckDB de la sesión y se borran con *Limpiar*.
  - **Navegador:** se borran a las **72 horas sin uso**. Un hilo revisa cada 5 minutos, así que se borran aunque nadie vuelva a entrar. Se configura con `CRUCE_INACTIVIDAD_HORAS`.
  - **Escritorio:** no vencen por tiempo; se borran al cerrar la ventana. La carpeta de trabajo privada también se borra al cerrar, y al abrir si quedó algo de un apagado forzado.
  - Lo descargado se genera al momento.
- **Escritorio:** el servidor interno escucha solo en `127.0.0.1`, en un puerto al azar, y exige una llave de un solo uso que solo conoce la ventana. Otro programa o usuario del mismo equipo no puede entrar aunque encuentre el puerto.
- **SQL dentro de la aplicación:** los nombres de columna van entre comillas con `q()` y los valores escapados con `lit()`. Las pruebas cubren columnas con nombres «raros» (`_K`, `ESTADO_BDUA`).
- **Redirecciones:** solo hacia páginas de la misma aplicación; un `Referer` externo se ignora.
- **Archivos del ZIP:** los nombres se limpian (sin `/`, `\`, `..` ni caracteres de control) para que nada pueda salirse de su carpeta al descomprimir.
- **Excel generado:** el texto nunca se convierte en fórmula ni en enlace (`strings_to_formulas=False`).
- **Recomendación pendiente (CSV):** si un dato de origen empieza por `=`, `+`, `-` o `@`, Excel puede tomarlo como fórmula al abrir el CSV. Hoy los datos se exportan tal cual vienen, para no alterarlos. Si el área lo pide, se puede anteponer un apóstrofo a esos valores.
- **Cabeceras:** CSP `default-src 'none'` (sin scripts ni recursos externos), `Cache-Control: no-store`, `nosniff`, `Referrer-Policy: no-referrer`. Cookie `sid` `HttpOnly` + `SameSite=Strict`.
- **Acceso:** escucha solo en `127.0.0.1` por defecto; si se abre a la red, **definir `CRUCE_CLAVE`** o usar el usuario de Windows (sección 9). Sin HTTPS los datos viajan sin cifrar por la red interna → TI debe poner HTTPS delante.
- **Documentos enmascarados** en pantalla (`12••••••89`).
- **Repositorio:** `.gitignore` bloquea `.xlsx`, `.csv`, `.sql`, `.zip`, `.env`, `.pem`; solo se permiten `datos/*.csv` (reglas) y `datos_prueba_ficticios/*.xlsx` (inventados: documentos que empiezan por 9000/8000 y apellido `FICTICIO`). Antes de cada push: `git status` y revisar qué se sube.
- Si se sube algo sensible por error: avisar de inmediato, no apilar commits, limpiar el historial (`git filter-repo`), rotar secretos e informar a Coosalud.
- **Claves de SQL:** nunca se guardan en la sesión ni en disco, ni se muestran (los errores no arrastran la excepción original, que podría traer la cadena de conexión); con autenticación de Windows no hay clave. Los nombres de bases y tablas se validan (solo letras, números y `_`) y las tablas se eligen de las que el servidor listó.
- **Correo:** la clave de la cuenta de correo solo vive en la memoria de la sesión (o en `CRUCE_SMTP_CLAVE`); nunca se escribe en disco. La conexión SMTP siempre va cifrada (STARTTLS o SSL con certificado verificado). El asunto no admite saltos de línea (no se pueden colar cabeceras). Se envía solo lo que la persona marca en la vista previa, y el registro de envíos no guarda datos de afiliados.
- **Pendiente:** roles por usuario, HTTPS en modo servidor, registro de uso sin datos personales.

---

## 8. Pruebas
```bash
python -m pytest              # 81 pruebas (~40 s)
python -m pytest -k ips       # solo las de IPS
```
`tests/test_sesion.py` prueba cuánto duran los datos (72 h en el navegador, sin límite en escritorio). `tests/test_escritorio.py` prueba la app de escritorio: la llave, abrir y guardar archivos, Excel en varias hojas y la carpeta de trabajo. `tests/test_acceso_sql.py` prueba el acceso y SQL Server. `tests/test_cruce.py` prueba la **lógica** directamente (cruce, IPS, documentos, celulares, vencimiento de sesiones, regresión de columnas) y `tests/test_web.py` recorre los **6 pasos** con el cliente de Flask (pasos bloqueados en orden, máscara, cabeceras, que **no queden archivos temporales**, 4 descargas × 2 formatos, reglas, clave, archivo dañado, CSV con columnas faltantes). Las cifras esperadas (654 filas, 522 en la base, 492 cruzan, 350 IPS correctas, 65 por corregir, 517 en la base final…) salen de un cálculo independiente sobre los datos ficticios.

---

## 9. Servidor de la empresa
Objetivo: la analista abre `https://servidor-interno:puerto` desde su equipo, sin instalar nada. Propuesta (a validar con TI):
1. Servidor interno con Python 3.11+, usuario de servicio sin privilegios y memoria suficiente (**medir** con archivos del tamaño real).
2. Variables: `CRUCE_HOST=127.0.0.1` (la app solo escucha en local) y `CRUCE_CLAVE=<clave>`; **un solo proceso** (`python app.py`) registrado como servicio (systemd en Linux; NSSM o Programador de tareas en Windows) con arranque automático.
3. Un **proxy inverso con HTTPS** (certificado interno) delante, reenviando a `127.0.0.1:8080`.
4. Verificar: acceso desde otro equipo, 401 sin clave, sin respuesta fuera de la red interna, y **ningún archivo de datos** en el servidor tras varios ciclos.

| Variable | Por defecto | Uso |
|---|---|---|
| `CRUCE_HOST` | `127.0.0.1` | `0.0.0.0` abre a toda la red (solo con clave) |
| `CRUCE_PUERTO` | `8080` | Puerto |
| `CRUCE_INACTIVIDAD_HORAS` | `72` | Horas sin uso tras las que se borran los datos de una sesión (solo navegador) |
| `CRUCE_USUARIO` / `CRUCE_CLAVE` | `cruce` / vacío | Con clave, la app pide usuario y clave |
| `CRUCE_AUTH_WINDOWS` | vacío | `1` = el usuario lo informa el servidor web de la empresa (ver abajo) |
| `CRUCE_CABECERA_USUARIO` | `X-Remote-User` | Cabecera con el usuario (también se lee `REMOTE_USER`) |
| `CRUCE_PROXY_IPS` | `127.0.0.1,::1` | De dónde se acepta esa cabecera (el servidor web de adelante) |
| `CRUCE_USUARIOS_PERMITIDOS` | vacío (todos) | Lista separada por comas, p. ej. `scarvajal,ehoyos` |
| `CRUCE_SQL_SERVIDOR` | vacío | Servidor SQL que propone la pantalla del paso 1 |
| `CRUCE_SQL_BASE` | `SALUS` | Única base de datos que contiene las tablas nacional y BDUA (admite `CRUCE_SQL_BASE_NACIONAL` como valor anterior) |
| `CRUCE_SQL_USUARIO` / `CRUCE_SQL_CLAVE` | vacío | Solo si no se usa autenticación de Windows |
| `CRUCE_SQL_DRIVER` | `ODBC Driver 18 for SQL Server` | Nombre del controlador instalado |
| `CRUCE_SQL_CONFIAR_CERTIFICADO` | vacío | `1` solo si TI lo indica (certificado interno sin cadena de confianza) |

### Entrada con el usuario de Windows (HU-19)
La aplicación no autentica a nadie por sí sola: lo hace un servidor web de la empresa y la aplicación solo lee el resultado.
1. La app corre solo en local: `CRUCE_HOST=127.0.0.1`, `CRUCE_AUTH_WINDOWS=1` y, si se quiere limitar, `CRUCE_USUARIOS_PERMITIDOS`.
2. En el mismo servidor, **IIS** con *Autenticación de Windows* activa y *Application Request Routing* / *URL Rewrite* reenvía a `http://127.0.0.1:8080` y copia `LOGON_USER` en la cabecera `X-Remote-User` (variable de servidor `HTTP_X_REMOTE_USER`). Ahí mismo se pone el HTTPS.
3. La app acepta la cabecera **solo si la petición viene de `CRUCE_PROXY_IPS`**: quien llegue directo desde la red no puede decir quién es (recibe 401). Si el usuario no está en la lista, 403.
4. Se admite `EMPRESA\usuario` y `usuario@empresa.com`; se muestra `usuario` arriba a la derecha. Cada sesión queda atada a su usuario: otra persona con la misma cookie obtiene una sesión nueva.
5. **No probado contra el IIS real de Coosalud** (no hubo acceso): validar en el servidor con una prueba de 401 sin cabecera, 200 con usuario y 403 con un usuario no permitido.
Sin esto, en el propio equipo (127.0.0.1) no se pide nada y se muestra el usuario del equipo.

### Lectura desde SQL Server (HU-12)
Paso 1 → «Leer directamente desde SQL Server». Indique el servidor y una sola base de datos. **Buscar tablas** consulta directamente `sys.tables` y `sys.schemas`, mostrando solo las tablas cuyo nombre contiene `sinergia` y las tablas BDUA (`AFI_`), con esquema y nombre completo. Seleccione manualmente una **Tabla nacional (SALUS)** y una **Tabla BDUA**, distintas, y pulse **Leer tablas**. Así se evita recorrer tablas no relacionadas. Lo leído usa el mismo proceso que los archivos subidos, sin guardarse en disco.
- **Instalación en el equipo donde corre la aplicación:** `pyodbc` está incluido en `requirements.txt`. Los iniciadores `iniciar.bat` e `iniciar.sh` instalan las dependencias también cuando `.venv` ya existe. Si la instalación falla, detienen el arranque y muestran el error.
- **Actualizar manualmente en Windows (CMD):** desde la carpeta del proyecto, ejecute `.venv\Scripts\python.exe -m pip install -r requirements.txt`, reinicie la aplicación y recargue la página.
- **Controlador del sistema:** instale por separado *ODBC Driver 18 for SQL Server* de Microsoft en el equipo donde corre la aplicación. No se instala con pip. Si se usa otro controlador, configure su nombre exacto en `CRUCE_SQL_DRIVER`.
- **Botón «Buscar tablas» bloqueado:** significa que la aplicación no pudo importar `pyodbc`; todavía no se ha intentado conectar al servidor. Con `pyodbc` disponible, el botón se habilita; si falta el controlador ODBC, el error aparecerá al intentar conectar.
- **Credenciales:** si el usuario de SQL se deja vacío, se usa la autenticación integrada de Windows (`Trusted_Connection=yes`): es el usuario con el que corre la aplicación, así que quien la abre en su equipo no escribe nada. TI debe darle **solo lectura** sobre la base de datos y las dos tablas seleccionadas. Con un usuario de SQL, la clave se pide en cada lectura y no se guarda.
- Solo se ejecutan `SELECT * FROM [base].[esquema].[tabla]` y la consulta al catálogo `sys.tables`/`sys.schemas`, sin filtros de nombre ni fecha. Se muestran todas las tablas visibles para el usuario en la base seleccionada, para elegir manualmente la nacional y BDUA. La conexión se abre con `ApplicationIntent=ReadOnly` y sin tiempo de espera, para permitir consultas sobre bases grandes.
- **No probado contra el SQL Server real** (no hubo acceso). Las pruebas usan una base SQLite en memoria que imita al servidor. Antes de usarlo: probar con una tabla pequeña y comparar contra los archivos (mismo número de filas y misma cifra de cruce).
- Si la aplicación corre como servicio, «su usuario de Windows» es el de la cuenta del servicio, no el de cada persona: en ese caso conviene una cuenta de servicio de solo lectura.

---

## 10. Estado del proyecto y backlog
**Resumen (corte 24-oct-2026):** 29 historias y 95 tareas · 113 puntos · **Sprint 1 cerrado (28 puntos, 8 de 8 historias, 24 de 24 criterios cumplidos)** · HU-09, HU-10 y HU-11 ya tienen una primera versión en el código y quedan *en revisión* (faltan pruebas de casos límite y validar con Sandra).
Responsables propuestos: **DAT** Sebastián (datos y reglas) · **WEB** Santiago (app y pantallas) · **OPS** Juan Diego (calidad, servidor, documentación). Scrum Master rotativo: S1 Santiago, S2 Juan Diego, S3 Sebastián, S4 Santiago. Dueño del producto: Dr. Edwin (por confirmar).
**Definición de terminado:** criterios cumplidos con prueba · pull request aprobado por otra persona · pruebas en verde · sin datos reales · sin archivos de datos en el servidor.

**Sprint 1 - MVP funcional: cruce e IPS de punta a punta (local, datos ficticios)** — 28 puntos

| ID | Historia | Pts | Estado |
|---|---|---|---|
| HU-01 | Subir la base nacional y las tablas BDUA del mes en Excel o CSV | 3 | ✅ Hecho |
| HU-02 | Marcar qué estados cuentan como vigentes y en qué departamentos opera Coosalud | 2 | ✅ Hecho |
| HU-03 | Ejecutar el cruce y ver cuántos afiliados cruzan y cuáles no | 5 | ✅ Hecho |
| HU-04 | Descargar la base depurada y las listas del cruce | 3 | ✅ Hecho |
| HU-05 | Comparar la IPS de cada afiliado con la regla de su municipio y régimen | 5 | ✅ Hecho |
| HU-06 | Agregar, editar, quitar, importar y exportar las reglas de IPS desde la pantalla | 5 | ✅ Hecho |
| HU-07 | Que la aplicación no guarde los datos y que se puedan borrar de inmediato | 3 | ✅ Hecho |
| HU-08 | Que los documentos se oculten en pantalla y que el acceso pueda protegerse con clave | 2 | ✅ Hecho |

**Sprint 2 - Reglas que salieron de la prueba con Sandra: llave AFL_ID_BDUA, portabilidad, sincronización, personas especiales y validación con datos reales** — 26 puntos

| ID | Historia | Pts | Estado |
|---|---|---|---|
| HU-16 | Que los municipios sin regla de IPS se asignen según el municipio de residencia del afiliado | 5 | ⬜ Por hacer |
| HU-17 | Probar la aplicación con una muestra de mis propios datos en mi equipo y reportar diferencias | 3 | ⬜ Por hacer |
| HU-24 | Elegir con qué llave o llaves se hace el cruce (AFL_ID_BDUA, tipo y número de documento, solo el número, o varias a la vez) | 3 | 🟡 En revisión (probada con datos ficticios; falta validar con Sandra) |
| HU-25 | Que la IPS de los afiliados con portabilidad se asigne según el municipio al que se trasladaron, como lo hace hoy el procedimiento de actualización de IPS_ASIGNADA | 5 | 🟡 En revisión (las reglas de `datos/reglas_ips.csv` son las del procedimiento actual; falta probarlas con Sandra) |
| HU-26 | Que los afiliados activos se añadan a la base depurada y que los que no estén activos se eliminen | 5 | ⬜ Por hacer |
| HU-27 | Identificar a las personas especiales (población CIDH) al final del proceso y antes de documentos y contactos | 5 | ⬜ Por hacer |

**Sprint 3 - Documentos, contactos, resumen, exportables por municipio e instalación en el servidor** — 26 puntos

| ID | Historia | Pts | Estado |
|---|---|---|---|
| HU-09 | Revisar si el tipo de documento es coherente con la edad, con reglas editables | 5 | 🟡 En revisión |
| HU-10 | Separar a quienes tienen celular y correo válidos | 5 | 🟡 En revisión |
| HU-11 | Un resumen del ciclo con indicadores | 3 | 🟡 En revisión |
| HU-18 | Abrir la aplicación desde mi equipo con el navegador, escribiendo la dirección del servidor | 5 | ⬜ Por hacer |
| HU-28 | Descargar la base por municipio y, dentro de cada uno, por código de IPS asignada (CODIGOIPS) | 5 | 🟡 En revisión (archivos por prestador y servicio según las consultas del área; falta confirmar nombres y columnas con Sandra) |
| HU-29 | Ver todos los municipios y, dentro de cada uno, todos los archivos que se pueden descargar y compartir | 3 | 🟡 En revisión |
| HU-30 | Renombrar columnas desde la pantalla cuando el nivel nacional cambie sus nombres (pedido por Sandra) | 3 | 🟡 En revisión |

**Sprint 4 - Seguridad y acceso, lectura de SQL Server, manual y entrega final** — 28 puntos

| ID | Historia | Pts | Estado |
|---|---|---|---|
| HU-19 | Que cada persona entre con su propio usuario y clave | 5 | 🟡 En revisión (usuario de Windows vía IIS construido y probado con pruebas automáticas; falta validarlo en el servidor de Coosalud) |
| HU-20 | Que la conexión al servidor sea cifrada (https) | 3 | ⬜ Por hacer |
| HU-21 | Que dos o más analistas trabajen al tiempo sin que se mezclen sus datos y sin que el servidor se quede sin memoria | 3 | ⬜ Por hacer |
| HU-14 | Un registro de quién ejecutó cada cruce, cuándo y con qué totales, sin guardar datos personales | 3 | ⬜ Por hacer |
| HU-12 | Que la aplicación lea la tabla interna de afiliados desde SQL Server | 8 | 🟡 En revisión (construida con autenticación de Windows; probada con una base simulada; falta probarla contra el servidor real) |
| HU-22 | Un manual con pantallas y una capacitación | 3 | ⬜ Por hacer |
| HU-23 | Ver un ciclo completo en el servidor de la empresa y aceptar formalmente el producto | 3 | ⬜ Por hacer |

**Futuro (fuera de los 4 sprints)** — 5 puntos

| ID | Historia | Pts | Estado |
|---|---|---|---|
| HU-13 | Saber a qué IPS regresa un afiliado que volvió a su municipio | 5 | 💤 Futuro |
| HU-15 | Que el ciclo se ejecute de forma programada cada mes | 0 | 💤 Futuro |

---

## 11. Subir a GitHub de forma privada
```bash
cd coosalud-cruce-afiliados
git init -b main
git add .
git status                      # ← revise: solo código, reglas y los 5 Excel ficticios; nada real
git commit -m "HU-01 a HU-08: MVP del Sprint 1 (cruce, IPS, documentos, contactos, descargas)"
gh auth login                   # una vez (necesita GitHub CLI)
gh repo create coosalud-cruce-afiliados --private --source . --remote origin --push
```
Sin `gh`: cree un repositorio **Private** vacío en github.com y ejecute `git remote add origin <URL>` y `git push -u origin main`.
Después: invitar a los compañeros (*Settings → Collaborators*) y a las profesoras como lectoras, y activar la protección de `main` si el plan lo permite.

---

## 12. Problemas frecuentes
| Síntoma | Causa | Solución |
|---|---|---|
| `ModuleNotFoundError: No module named 'pandas'` | Se ejecutó con el Python del sistema | Activar `.venv` e instalar `requirements.txt` (sección 1) |
| `KeyError: 'ESTADO_BDUA'` | Versión anterior al arreglo (la base nacional trae esa columna) | Usar esta versión: ya está corregido y tiene prueba |
| "Faltan columnas: X" | La columna cambió de nombre | Revisar los encabezados; ver sección 3 |
| "No se pudo leer el archivo «x»" | El aviso dice la causa (vacío, dañado, con contraseña, fila con columnas de más) | Seguir la indicación del aviso; lo que ya estaba cargado no se pierde |
| Pantalla de error con un código (`DISCO-3FA2B1`) | Un error que ninguna pantalla resolvió | Leer «Cómo se soluciona» y volver con el botón. Si se repite, enviar a TI el detalle o `registro_errores.csv` (ver «Cómo se manejan los errores») |
| No abre desde otro equipo | `CRUCE_HOST=127.0.0.1` o firewall | `CRUCE_HOST=0.0.0.0` + `CRUCE_CLAVE` + abrir el puerto interno |
| La sesión se cerró sola (navegador) | 72 horas sin uso | Volver a cargar los archivos |
| «El equipo se quedó sin memoria» | Archivo muy grande para la RAM en modo navegador | Usar la aplicación de escritorio (se apoya en disco) o cerrar otros programas |
| Lento con Excel grande | Leer/escribir Excel es lento | Usar CSV |

### Cómo se manejan los errores
- **Pantalla (`templates/error.html` y `error_general` en `app.py`):** todo error sin resolver muestra qué pasó, cómo se soluciona, qué sigue cargado y botones para volver. Nunca una página en blanco.
- **El progreso cambia solo si todo salió bien:** primero se lee el archivo o se calcula el paso y después se reemplaza lo anterior (`motor.todo_o_nada` borra lo que quedó a medias). Las descargas se escriben con otro nombre y solo al final toman el elegido (`exportar.escribir_completo`).
- **Correos:** si uno falla, los demás siguen; al final quedan en pantalla solo los que faltan, con la razón. Un correo cuya conexión se cortó no se repite solo, porque pudo haber salido.
- **Registro para TI (`cruce/errores.py`):** `registro_errores.csv`, en la carpeta de configuración, con fecha, código, versión, sistema, paso, tipo de error y lugar del código. Se descarga en *Opciones → Registro de errores para TI*. **No guarda el texto original del error**, porque puede traer la fila de un afiliado.
- **Para agregar un error conocido:** añadir el caso en `errores.explicar` y su prueba en `tests/test_errores.py`. Para un mensaje propio, lanzar `ErrorUsuario("...")`, sin datos de afiliados.

## Aplicación de escritorio y archivos grandes
**Para qué:** una persona, en su propio PC (Windows para el cliente; Mac y Linux también), cruza **6 a 10 millones de afiliados**. Ni pandas ni Excel sirven a esa escala: pandas necesita más de 20 GB de RAM y Excel admite como máximo 1.048.576 filas por hoja.

**Cómo funciona:** las pantallas son las mismas, en una ventana propia (`escritorio.py`, con Edge WebView2 en Windows). Los datos viven en una base **DuckDB en memoria y comprimida**, propia de la sesión. No es un servidor aparte ni hay que instalar nada más. Los archivos se abren directo desde el disco con **«Elegir archivo en el equipo…»**, sin subirlos. Las descargas se guardan donde la persona elija.

**Medido** con datos ficticios de 10 millones de filas × 37 columnas (CSV de 5,2 GB), en un equipo de 4 núcleos:

| Paso | Tiempo |
|---|---|
| Leer la base nacional (CSV) | 34 s |
| Leer 4 tablas BDUA (9,4 millones de filas) | 3 s |
| Cruce con BDUA | 16 s |
| IPS por municipio | 2 s |
| Documentos y contactos | 5 s |
| Exportar la base final (7 millones de filas, CSV de 3,6 GB) | 13 s |

La RAM máxima fue de **4,4 GB** (todo en memoria).

**Equipos de 8 GB y hasta 20 millones de afiliados.** La aplicación de escritorio limita la memoria de DuckDB a ~25 % de la RAM del equipo (entre 1,5 y 8 GB) y, cuando no alcanza, se apoya en una **carpeta de trabajo privada del usuario**:
- Windows: `%LOCALAPPDATA%\CruceCoosalud\trabajo`
- Mac: `~/Library/Caches/CruceCoosalud/trabajo`
- Linux: `~/.cache/CruceCoosalud/trabajo`

Esa carpeta se borra al cerrar la aplicación, y también al abrirla si quedó algo de un apagado forzado. Medido con **20 millones** de filas × 37 columnas (CSV de 9,9 GB) y la memoria de DuckDB limitada a 2 GB, como en un equipo de 8 GB:

| Paso | Tiempo |
|---|---|
| Leer la base nacional | 1 min 51 s |
| Leer 4 tablas BDUA (18,8 millones de filas) | 5 s |
| Cruce con BDUA | 47 s |
| IPS, documentos y contactos | 12 s |
| Agrupar por municipio y prestador | 22 s |
| Exportar la base final (14 millones de filas, CSV de 6,9 GB) | 33 s |
| **Total** | **≈ 4 minutos** |

La RAM del proceso llegó como máximo a **3 GB**. La carpeta de trabajo llegó a **4,3 GB**, menos de la mitad del CSV de entrada. Con `CRUCE_SOLO_MEMORIA=1` no se escribe nada en disco, pero se necesita mucha más RAM. Para millones de filas, **use CSV**, que sale en segundos. Excel escribe unas 6.000 filas por segundo y, pasadas 1.048.576 filas, sigue en las hojas «Datos 2», «Datos 3»… La pantalla del paso 6 propone CSV automáticamente cuando hay más de 200.000 afiliados.

**Privacidad:** en modo navegador DuckDB trabaja solo en memoria: si falta memoria, la operación falla con un mensaje. La aplicación de escritorio usa la carpeta de trabajo privada que se explicó arriba y la borra al cerrar. Al exportar CSV o Excel grandes se escriben partes de apoyo **junto al archivo de destino** y se borran al terminar. La ventana usa modo privado (sin caché) y el servidor interno solo atiende a la ventana: escucha en 127.0.0.1, en un puerto al azar, y pide una llave de un solo uso. Al cerrar la ventana, todo desaparece.

| Variable | Uso |
|---|---|
| `CRUCE_MEMORIA` | Límite de RAM para DuckDB, p. ej. `4GB` (escritorio: ~25 % de la RAM; navegador: ~80 %) |
| `CRUCE_CARPETA_TRABAJO` | Carpeta de apoyo en disco (escritorio: la carpeta privada indicada arriba; navegador: ninguna) |
| `CRUCE_SOLO_MEMORIA` | `1` = la aplicación de escritorio no usa disco |
| `CRUCE_HILOS` | Núcleos que usa DuckDB (menos = menos memoria a la vez) |
| `CRUCE_MAX_SUBIDA_GB` | Tamaño máximo de un archivo subido en modo navegador (por defecto 4; el servidor incluido no recibe más de 1 GB por envío) |

**Armar el ejecutable** (carpeta `dist/CruceCoosalud/` con `CruceCoosalud.exe`):
- Automático: en GitHub, pestaña *Actions* → **Escritorio** → *Run workflow*. Arma Windows, Mac y Linux, corre las pruebas, prueba el ejecutable sin ventana (`--comprobar`) y deja cada versión para descargar en *Artifacts*.
- A mano: `pip install -r requirements-escritorio.txt` y luego `pyinstaller empaquetado/coosalud.spec`. Se arma en cada sistema: el `.exe` de Windows se arma en Windows.
- Para SQL Server, el equipo del cliente necesita *ODBC Driver 18 for SQL Server*.

## Glosario
**EPS** entidad promotora de salud · **IPS** institución prestadora (código en `IPS_ASIGNADA`) · **BDUA** base de datos única de afiliados · **Vigente** afiliación activa según el estado · **Portabilidad** atención en un municipio distinto al de afiliación · **CIDH** población especial `9-CIDH` · **CODIGOIPS** código de la IPS asignada · **CC / TI / RC / CN** cédula / tarjeta de identidad / registro civil / certificado de nacido vivo · **HU-xx** historia de usuario xx · **Función pura** función cuyo resultado depende solo de sus parámetros.


## Archivos por prestador (HU-28)

Las consultas del área no arman un archivo por código de IPS, sino por **prestador y servicio** (por ejemplo «Recuperación», «P Y M»,
«Droguería»). Algunos incluyen a todo el régimen contributivo, otros a los afiliados sin IPS y Promedan cambia la IPS.
Esa lógica está en `datos/archivos_prestadores.csv` (Caucasia, El Bagre, Nechí, Quibdó, Zaragoza y Promedan) y se puede cambiar
desde el paso 6 («Descargas → Archivos por prestador»): se descarga, se edita en Excel y se vuelve a cargar.

| Columna | Qué significa |
|---|---|
| `ARCHIVO` | Nombre del archivo. Varias filas con el mismo nombre se suman (sin repetir afiliados). |
| `DEPARTAMENTO`, `MUNICIPIO`, `REGIMEN` | De portabilidad, como en las consultas. Régimen `*` = los dos. |
| `IPS_INCLUIDAS` | Códigos de IPS separados por `;`, o `*` para cualquiera. |
| `INCLUIR_SIN_IPS` | `SI` = entran también los que no tienen IPS. |
| `IPS_FORZADA` | Si se llena, el archivo sale con esa IPS (Promedan). |
| `ADICIONAL` | `SI` = se entrega además de los archivos por municipio e IPS; `NO` = los reemplaza en ese régimen y municipio. |

Un afiliado puede estar en más de un archivo (igual que hoy), pero nunca dos veces en el mismo.


## Envío por correo a cada municipio

En el paso **6. Descargas y envíos**, las partes «Correos», «Mensaje» y «Enviados» tienen todo para el envío:

1. **Correos.** Una fila por municipio del ciclo: se escribe el correo y se guarda solo. Varios correos se separan con `;`. En «Más» están la copia (CC), el régimen y, si hace falta, un asunto y un mensaje solo para ese municipio. Se puede filtrar por los que faltan y los que están listos. En «Libreta de correos» se descarga en CSV, se edita en Excel y se vuelve a cargar. Si un municipio tiene un contacto para subsidiado y otro para contributivo, use «Agregar otro contacto»: sale un correo para cada uno.
2. **Mensaje.** Un asunto y un mensaje para todos, con la vista previa al lado y campos que se llenan solos: `{municipio}`, `{regimen}`, `{fecha}`, `{afiliados}`, `{n_archivos}`, `{archivos}` y `{departamento}`. El asunto y el mensaje propios de la libreta reemplazan a los generales para ese municipio.
3. **Vista previa y envío.** «Revisar y enviar» muestra cada correo (para, CC, asunto, texto y adjuntos) con una casilla; solo se envían los marcados. Con «Ver y enviar solo este» en «Más», o «Enviar por correo a…» desde sus archivos, también se puede enviar a uno solo. Cada correo lleva todos los archivos del municipio (p. ej. Amalfi subsidiado y contributivo), en Excel o CSV y, si se quiere, comprimidos en un ZIP.
4. **Registro.** Cada envío queda con fecha, municipio, destinatarios, archivos, forma y resultado. Se ve en «Enviados» y se descarga en CSV.

**Formas de envío**

| Forma | Cuándo usarla |
|---|---|
| **Outlook de escritorio** (recomendada) | Usa el Outlook abierto en el equipo, sin clave: los correos salen de su cuenta y quedan en «Elementos enviados», o se dejan en «Borradores» para revisarlos. **Windows:** Outlook clásico (el «nuevo Outlook» de Windows no deja que otro programa lo use). **Mac:** Outlook heredado; en Outlook, desactive «Nuevo Outlook», porque Microsoft canceló AppleScript en el nuevo. La primera vez el Mac pide permiso para que la aplicación (o Terminal) use Outlook: pulse «Aceptar»; si lo negó, se activa en Configuración del Sistema > Privacidad y seguridad > Automatización. |
| **Cuenta de Outlook / Office 365 por SMTP** | `smtp.office365.com`, puerto `587`, su correo y su clave. Desde finales de diciembre de 2026 Microsoft apaga por defecto el «SMTP autenticado» en Office 365, así que TI debe activarlo para el buzón; con verificación en dos pasos se usa una contraseña de aplicación. El botón «Guardar y probar la conexión» lo comprueba sin enviar nada. |
| **Borradores .eml** | Cualquier equipo. Descarga un archivo `.eml` por correo (o un ZIP con todos). Con doble clic se abren en Outlook como correo nuevo, con los adjuntos, y se pulsa Enviar. |

**Qué se guarda en el equipo.** Para no escribirlo cada mes, la libreta (`contactos_municipios.csv`), el modo claro u oscuro de la aplicación de escritorio (`modo.json`), el mensaje y los datos de conexión **sin la clave** (`correo.json`) y el registro (`registro_envios.csv`) se guardan en `~/.cruce_coosalud` (o en `CRUCE_CARPETA_CONFIG`; en el servidor con usuario de Windows, una subcarpeta por persona). Ninguno tiene datos de afiliados.

| Variable | Por defecto | Para qué |
|---|---|---|
| `CRUCE_CARPETA_CONFIG` | `~/.cruce_coosalud` | Dónde se guardan la libreta, el mensaje y el registro |
| `CRUCE_SMTP_CLAVE` | vacío | Clave de la cuenta SMTP si no se quiere escribir en pantalla |
| `CRUCE_CORREO_MAX_MB` | `20` | Peso máximo de los adjuntos de un correo; si se pasa, ese correo no sale y se explica en el registro |

> Envíe los archivos solo a destinatarios autorizados (Ley 1581 de 2012). Para municipios muy grandes, use CSV con «Comprimir en ZIP».
