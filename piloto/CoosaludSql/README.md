# CoosaludPiloto para Windows x64

El piloto permite consultar un documento en las tablas nacional y BDUA de la misma base o ejecutar el cruce mensual completo. La lista nacional incluye nombres que contienen `SINERGIA` o `SALUS`. La lista BDUA incluye nombres que contienen `BDUA` en cualquier posición o comienzan por `AFI_`, en cualquier esquema y sin distinguir mayúsculas. Es la primera etapa de la migración de Coosalud. El flujo de archivos Excel, las reglas de IPS y documentos y los reportes por prestador siguen disponibles en la aplicación habitual.

## Probar en la sucursal

1. Extraiga `CoosaludPiloto.exe` del artefacto **CoosaludPiloto-Windows-x64** de la rama `piloto/coosalud-cruce-sql` en GitHub Actions y guárdelo en una carpeta propia. El ejecutable incluye .NET y el cliente SQL.
2. Escriba el servidor y pulse **Validar servidor**. El piloto se conecta a `master` con su cuenta de Windows y conexión cifrada. Acepta automáticamente el certificado presentado por el servidor, sin validar su cadena de confianza ni su nombre. Elija una de las bases de usuario disponibles y pulse **Listar tablas**. Puede precargar el servidor con `CRUCE_SQL_SERVIDOR` y preseleccionar una base de la lista con `CRUCE_SQL_BASE`.
3. Seleccione las tablas nacional y BDUA en **Fuentes SQL**. Puede hacer una consulta individual o continuar con el cruce mensual.

## Buscar un afiliado sin ejecutar el cruce

1. En **Consulta individual**, escriba el número completo, incluidos los ceros iniciales. Pulse **Buscar afiliado** o **Enter**. El atajo **Ctrl+F** lleva a ese campo en la pestaña **Fuentes SQL**.
2. La ficha presenta los registros de cada fuente lado a lado. Si hay varias coincidencias, elija una en la lista de cada columna. Se muestran hasta 100 por fuente y se avisa si quedan más. Si hay fecha de afiliación se ordena de la más reciente a la más antigua.
3. Compruebe el tipo de documento antes de comparar datos. Un mismo número puede corresponder a personas distintas. La ficha advierte si los tipos seleccionados difieren. **Sin coincidencia** indica que la fuente no devolvió filas. **Sin dato** indica un campo vacío o ausente en un registro encontrado.
4. Cierre la ficha con **Esc** o **Cerrar** y escriba otro número. Se mantienen los resultados y filtros de cualquier cruce mensual abierto. La limpieza por inactividad también cierra esta ficha y borra el número consultado.

Solo se requiere `NUMERO_IDENTIFICACION` en ambas tablas. La consulta usa una conexión independiente y dos búsquedas por igualdad en un mismo comando. Lee las fuentes originales sin procesar el mes anterior, crear tablas temporales, descartar duplicados ni filtrar por territorio o estado. Incluye afiliados retirados. No busca coincidencias parciales ni por identificador de afiliación.

En columnas de texto se conservan los ceros iniciales y se admite el sufijo `.0` de algunos cargues de Excel. Las columnas numéricas se consultan por valor, pues SQL Server no conserva ceros iniciales en un número. El rendimiento depende de los índices disponibles en cada fuente.

## Ejecutar el cruce mensual

1. Para comparar dos meses también puede elegir un **Corte nacional anterior** de la misma base. Las tablas deben ser distintas. Pulse **Ejecutar cruce**.
2. El piloto filtra por los cinco estados vigentes y los departamentos 05, 17 y 27 del lector SQL de Coosalud. Depura por tipo y número normalizados, prioriza la portabilidad hacia la zona y desempata por IPS, identificador y demás datos de la fila. Primero compara tipo y número de documento. Después busca `AFL_ID_BDUA` en la misma base depurada, admitiendo `SERIAL_BDUA` en BDUA. Si falta la segunda llave, se conserva el cruce por documento.
3. Al terminar, **Resultados** muestra la primera página. **Ver tiempos** desglosa la duración de la conexión, validación, depuración, preparación de llaves, cruce, comparación opcional y primera página. Puede cancelar la operación con **Esc**.

## Revisar el corte

Las tarjetas muestran el total del corte y los porcentajes sobre la base depurada. Pulse una para cambiar el tipo de resultado. **Cruzan** cuenta una vez cada registro coincidente. **Por verificar** identifica dentro de ese grupo los casos en que las dos llaves coinciden en filas distintas de BDUA. **Sin llave utilizable** está incluido en **Sin coincidencia**. **Ver depuración** muestra filas recibidas, en alcance, duplicados y base depurada.

**Mostrar** permite aislar las coincidencias por llave. Si ambas fuentes tienen identificador, también permite revisar documentos con varios identificadores y viceversa. Las alertas se basan en asociaciones distintas de BDUA para las llaves del registro nacional. Pueden coincidir en una fila y son independientes del motivo **Por verificar**.

- Use **Ctrl+F** para ir al documento. La búsqueda parcial admite fragmentos literales. Active **Documento exacto** para buscar todo el número, incluidos los ceros iniciales. Los nombres y apellidos admiten términos en cualquier orden, sin distinguir mayúsculas ni tildes.
- Pulse **Buscar** o **Enter** para aplicar los cambios. Mientras estén pendientes se bloquean las exportaciones, las gráficas y la navegación entre páginas.
- Elija departamento, municipio, IPS, régimen, estado, tipo de documento o motivo y pulse **Gráficas y filtros**. Aplique un grupo a la selección actual. Puede combinar varios criterios. **Limpiar** quita la búsqueda y los grupos, conservando la opción de **Mostrar**.
- Cada página muestra hasta 100 filas. Abra **Ver ficha** con **Enter** sobre la fila o doble clic. La ficha incluye las fechas de afiliación y fin de afiliación, los datos nacionales, la ubicación de origen, la portabilidad y la evidencia de las llaves. Los campos opcionales ausentes aparecen como «Sin dato» y se exportan en blanco.
- Use **Ctrl+Tab** para cambiar de pestaña, **Ctrl++** y **Ctrl+−** para ajustar la letra entre 9 y 14 puntos y **Ctrl+0** para restaurar 10 puntos. El tema y la letra se guardan en `%LOCALAPPDATA%\Coosalud\Piloto\vista.ini`. Se respetan los colores de alto contraste de Windows.

Tras **15 minutos sin interacción** con el piloto se cierran las fichas, se cancela la operación activa, se limpian los resultados y la búsqueda y se libera la conexión del cruce. Se conservan las fuentes seleccionadas para volver a ejecutarlo. Los archivos ya exportados permanecen en su destino.

## Comparar meses

**Comparar meses** utiliza los dos cortes nacionales completos, con la misma depuración y sin aplicar los filtros de la tabla de resultados. La comparación se hace por tipo y número de documento. **Ingreso** indica presencia solo en el actual y **Retiro** solo en el anterior. Son diferencias de cobertura de los cortes y por sí solas no acreditan altas o bajas administrativas. Los registros sin documento completo se muestran aparte por cada corte.

**Cambio** identifica diferencias en estado, régimen, IPS, departamento de origen o destino de portabilidad. El resto de las parejas figura en **Sin cambio**. Abra un grupo para examinar los valores anteriores y actuales. **Excel del grupo** incluye todas sus páginas.

## Exportar

**Exportar CSV** e **Informe Excel** abarcan el corte completo. El informe contiene las hojas **Resumen**, **Sin coincidencia**, **Por verificar** y **Detalle**. **Exportar resultado filtrado** genera CSV y **Excel filtrado** genera un libro con resumen y detalle de toda la selección. Antes de guardar, compruebe el alcance y elija las columnas necesarias. Teléfono, celular y correo están desmarcados por defecto. El selector permite excluir otros datos personales.

Excel conserva los documentos como texto. Al importar CSV en Excel, elija punto y coma como delimitador e importe **Documento** como texto para conservar los ceros iniciales. Guarde los archivos con datos personales únicamente en ubicaciones autorizadas.

### Catálogo de servidores administrado por TI

TI puede configurar `CRUCE_SQL_CATALOGO` con la ruta a un archivo JSON. El Piloto ofrece las entradas aplicables a la cuenta de Windows. `GruposWindows` es opcional y acepta nombres de grupos del dominio. **Validar servidor** comprueba el acceso efectivo a SQL Server.

```json
[
  {
    "Nombre": "Servidor de la sucursal",
    "Servidor": "servidor-sql.ejemplo,1433",
    "GruposWindows": ["DOMINIO\\GrupoAseguramiento"]
  }
]
```

Si el catálogo no está configurado o no se puede cargar, sigue disponible la entrada manual. Después de elegir las tablas, el Piloto muestra las dos fuentes y valida sus columnas antes de habilitar **Ejecutar cruce**. Si falta el identificador de afiliado, se permite el cruce por documento.

La cuenta necesita lectura sobre las fuentes. El cálculo y sus índices usan tablas temporales privadas de la conexión en `tempdb`. Las tablas de origen permanecen intactas. El tipo, el número y el identificador admiten hasta 128 unidades UTF-16 cada uno tras normalizarse. Si una llave excede el límite al cargarla, se interrumpe la operación para evitar truncarla.

`CRUCE_SQL_TIMEOUT` configura el tiempo de espera de los comandos SQL en segundos, de 10 a 7200, con 300 por defecto. El límite de conexión es de 12 segundos. El tiempo de espera de un comando y la limpieza por inactividad funcionan de forma independiente.

## Comparar el consumo en un portátil

Con los agentes habituales activos, use el mismo equipo, corte, configuración de vigencia y llaves de tipo/número y afiliado en la aplicación de referencia. Ejecute una aplicación por vez desde un inicio limpio. Registre el tiempo de carga y cruce, el tiempo de exportación y el pico de memoria del proceso. El piloto muestra los segundos de cada operación y su pico de memoria desde la apertura en MiB. Compare el total depurado, las coincidencias y los documentos que quedaron fuera de BDUA. Para el ejecutable Python de un solo archivo sume los procesos del programa al medir memoria. Repita la comparación con el orden invertido para reducir el efecto de la caché del servidor.

## Compilar desde CMD

Desde esta carpeta, en un equipo de desarrollo con el SDK .NET 10 para Windows:

```bat
dotnet publish CoosaludPiloto.csproj -c Release -o publicado
```

El ejecutable queda en `publicado\CoosaludPiloto.exe`. La opción `--verificar-accesibilidad` ejecuta las comprobaciones de interfaz, búsqueda pendiente e inactividad con datos ficticios y sin conexión a SQL Server.

El flujo de Windows en `.github/workflows/piloto-cruce.yml` utiliza LocalDB, datos ficticios y el código Python de referencia para comprobar los conteos y las filas exportadas. También verifica la consulta individual antes de ejecutar el cruce, las asociaciones múltiples, los filtros combinados, los movimientos entre meses y una carga de 50.000 registros antes de publicar el artefacto.
