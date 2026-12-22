using System.Data;
using System.Text;
using Microsoft.Data.SqlClient;

namespace CoosaludPiloto;

internal enum FiltroCruce { Todos, SinCoincidencia, SoloDocumento, SoloAfiliado, Ambas, Cruzan, PorVerificar, SinLlave, DocumentoMultiple, IdMultiple }

internal readonly record struct BusquedaPersona(string? Documento, string? Nombre, bool Exacto = false,
    IReadOnlyDictionary<string, string>? Grupos = null)
{
    internal bool Vacia => string.IsNullOrWhiteSpace(Documento) && string.IsNullOrWhiteSpace(Nombre) && Grupos is not { Count: > 0 };
}

internal sealed record Conteos(long Total, long Documento, long? Afiliado, long Cruzan,
    long Recibidas, long EnAlcance, long PorVerificar, long SinLlave, long DocumentoMultiple = 0, long IdMultiple = 0)
{
    internal long Adicionales => Cruzan - Documento;
    internal long SinCoincidencia => Total - Cruzan;
    internal long? Ambas => Afiliado - Adicionales;
    internal long Duplicados => EnAlcance - Total;
    internal long Filas(FiltroCruce filtro) => filtro switch
    {
        FiltroCruce.SinCoincidencia => SinCoincidencia,
        FiltroCruce.SoloDocumento => Documento - (Ambas ?? 0),
        FiltroCruce.SoloAfiliado => Adicionales,
        FiltroCruce.Ambas => Ambas ?? 0,
        FiltroCruce.Cruzan => Cruzan,
        FiltroCruce.PorVerificar => PorVerificar,
        FiltroCruce.SinLlave => SinLlave,
        FiltroCruce.DocumentoMultiple => DocumentoMultiple,
        FiltroCruce.IdMultiple => IdMultiple,
        _ => Total
    };
}

internal sealed record Tabla(string Esquema, string Nombre)
{
    public override string ToString() => $"{Esquema}.{Nombre}";
    internal string Sql => $"{Citar(Esquema)}.{Citar(Nombre)}";
    internal static string Citar(string campo) => "[" + campo.Replace("]", "]]") + "]";
}

internal static partial class Cruce
{
    internal static int Espera => int.TryParse(Environment.GetEnvironmentVariable("CRUCE_SQL_TIMEOUT"), out int segundos)
        && segundos is >= 10 and <= 7200 ? segundos : 300;
    internal const int PorPagina = 100;
    internal const string Departamentos = "'05','17','27'";
    internal const string Estados = "'ACTIVO EN PROCESO DE TRASLADO DE SALIDA','COBERTURA INICIAL','VIGENTE','VIGENTE CS','VIGENTE - PENDIENTE INICIO COBERTURA RC'";
    internal const string FechaAfiliacion = "FECHA_AFILIACION";
    internal const string FechaFinAfiliacion = "FECHA_FIN_AFILIACION";
    internal const string Conflicto = "Llaves en filas distintas de BDUA";
    internal const string SinLlave = "Sin llave utilizable";
    private const string NoCruza = "p.Documento=0 AND ISNULL(p.Afiliado,0)=0";
    internal static readonly string[] CamposSinergia =
    [
        "PRIMER_APELLIDO", "SEGUNDO_APELLIDO", "PRIMER_NOMBRE", "SEGUNDO_NOMBRE", "SEXO", "FECHA_NACIMIENTO",
        "DIVIPOLA", "DEPARTAMENTO", "CIUDAD", "TELEFONO", "CELULAR", "CORREO_ELECTRONICO",
        FechaAfiliacion, FechaFinAfiliacion
    ];
    internal static readonly string[] Columnas =
    [
        "Tipo", "Documento", "Estado", "Régimen", "Departamento de portabilidad", "Ciudad de portabilidad",
        "IPS asignada", "Tipo y número", "AFL_ID_BDUA", "Cruza", .. CamposSinergia,
        "Motivo", "AFL_ID_BDUA nacional", "AFL_ID_BDUA en BDUA por documento", "Documento en BDUA por AFL_ID_BDUA", "Alerta de llaves BDUA"
    ];
    internal static readonly int IndiceMotivo = Array.IndexOf(Columnas, "Motivo");

    internal static async Task<List<string>> Bases(SqlConnection cn, CancellationToken ct)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        cmd.CommandText = """
            SELECT name FROM sys.databases
            WHERE database_id > 4 AND state = 0 AND HAS_DBACCESS(name) = 1
            ORDER BY name
            """;
        using var rd = await cmd.ExecuteReaderAsync(ct);
        var bases = new List<string>();
        while (await rd.ReadAsync(ct)) bases.Add(rd.GetString(0));
        return bases;
    }

    internal static async Task<(List<Tabla> Nacionales, List<Tabla> Bdua)> Catalogo(SqlConnection cn, CancellationToken ct)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        cmd.CommandText = """
            SELECT s.name, t.name, categoria.Nacional, categoria.Bdua
            FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id
            CROSS APPLY (VALUES (UPPER(t.name))) nombre(normalizado)
            CROSS APPLY (VALUES (
                CASE WHEN nombre.normalizado LIKE '%SINERGIA%' OR nombre.normalizado LIKE '%SALUS%' THEN 1 ELSE 0 END,
                CASE WHEN nombre.normalizado LIKE '%BDUA%' OR nombre.normalizado LIKE 'AFI[_]%' THEN 1 ELSE 0 END
            )) categoria(Nacional, Bdua)
            WHERE categoria.Nacional=1 OR categoria.Bdua=1
            ORDER BY t.create_date DESC, s.name, t.name
            """;
        using var rd = await cmd.ExecuteReaderAsync(ct);
        var nacionales = new List<Tabla>();
        var bdua = new List<Tabla>();
        while (await rd.ReadAsync(ct))
        {
            var tabla = new Tabla(rd.GetString(0), rd.GetString(1));
            if (rd.GetInt32(2) == 1) nacionales.Add(tabla);
            if (rd.GetInt32(3) == 1) bdua.Add(tabla);
        }
        return (nacionales, bdua);
    }

    // Un solo viaje para todas las fuentes. Se vuelve a leer al ejecutar para detectar cambios de esquema.
    private static async Task<(Dictionary<string,string>[] Mapas, string?[] TiposNumero)> Campos(SqlConnection cn, Tabla nacional, Tabla bdua,
        Tabla? anterior, CancellationToken ct)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        Tabla[] tablas = anterior == null ? [nacional, bdua] : [nacional, bdua, anterior];
        var tiposNumero = new string?[tablas.Length];
        var mapas = tablas.Select(_ => new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase)).ToArray();
        cmd.CommandText = string.Join(" UNION ALL ", tablas.Select((tabla, i) =>
        {
            cmd.Parameters.Add($"@tabla{i}", SqlDbType.NVarChar, 517).Value = tabla.Sql;
            return $"SELECT {i}, name, TYPE_NAME(system_type_id) FROM sys.columns WHERE object_id=OBJECT_ID(@tabla{i})";
        }));
        using var rd = await cmd.ExecuteReaderAsync(ct);
        while (await rd.ReadAsync(ct))
        {
            string nombre = rd.GetString(1);
            int tabla = rd.GetInt32(0);
            string clave = nombre.Trim().Replace(' ', '_');
            if (mapas[tabla].TryAdd(clave, Tabla.Citar(nombre)) &&
                clave.Equals("NUMERO_IDENTIFICACION", StringComparison.OrdinalIgnoreCase) && !rd.IsDBNull(2))
                tiposNumero[tabla] = rd.GetString(2);
        }
        return (mapas, tiposNumero);
    }

    private static string Campo(Dictionary<string,string> campos, params string[] opciones)
    {
        foreach (var opcion in opciones)
            if (campos.TryGetValue(opcion, out var sql)) return sql;
        throw new InvalidOperationException($"Falta la columna {string.Join(" / ", opciones)} en el corte seleccionado.");
    }

    private static readonly string[][] RequeridasNacional =
    [
        ["PORTABILIDAD_VIGENTE", "PORTABILIDAD"], ["DEPARTAMENTO"], ["DEPARTAMENTO_PORTABILIDAD"], ["ESTADO"],
        ["TIPO_IDENTIFICACION"], ["NUMERO_IDENTIFICACION"], ["REGIMEN"], ["CIUDAD_PORTABILIDAD"], ["IPS_ASIGNADA", "CODIGOIPS"]
    ];
    private static readonly string[][] RequeridasBdua = [["TIPO_IDENTIFICACION"], ["NUMERO_IDENTIFICACION"]];

    internal static async Task<(string[] Faltantes, bool Afiliado, bool Consultable)> ValidarFuentes(
        SqlConnection cn, Tabla nacional, Tabla bdua, CancellationToken ct, Tabla? anterior = null)
    {
        var (mapas, _) = await Campos(cn, nacional, bdua, anterior, ct);
        var n = mapas[0];
        var b = mapas[1];
        static IEnumerable<string> Faltantes(Dictionary<string, string> columnas, string[][] requeridas, string fuente) =>
            requeridas.Where(opciones => !opciones.Any(columnas.ContainsKey))
                .Select(opciones => $"{fuente}: {string.Join(" / ", opciones)}");
        var faltantes = Faltantes(n, RequeridasNacional, "Nacional").Concat(Faltantes(b, RequeridasBdua, "BDUA"));
        if (anterior != null) faltantes = faltantes.Concat(Faltantes(mapas[2], RequeridasNacional, "Anterior"));
        return (faltantes.ToArray(), PuedeCruzarAfiliado(n, b),
            n.ContainsKey("NUMERO_IDENTIFICACION") && b.ContainsKey("NUMERO_IDENTIFICACION"));
    }

    private static bool PuedeCruzarAfiliado(Dictionary<string, string> nacional, Dictionary<string, string> bdua) =>
        nacional.ContainsKey("AFL_ID_BDUA") && (bdua.ContainsKey("AFL_ID_BDUA") || bdua.ContainsKey("SERIAL_BDUA"));

    // Equivale a preparar_tabla para identificadores numéricos recibidos como texto o decimal.
    private static string Texto(string campo)
    {
        var s = $"ISNULL(LTRIM(RTRIM(CONVERT(nvarchar(max), {campo}))), N'') COLLATE Latin1_General_100_BIN2";
        return $"CASE WHEN {s} IN (N'nan',N'NaT',N'None') THEN N'' WHEN {s} LIKE N'_%[.]0' AND LEFT({s}, IIF(LEN({s})>2,LEN({s})-2,0)) NOT LIKE N'%[^0-9]%' THEN LEFT({s},LEN({s})-2) ELSE {s} END";
    }

    private static string AliasSinergia(string campo) => Tabla.Citar("Dato_" + campo);

    internal static async Task<Conteos> Ejecutar(SqlConnection cn, Tabla nacional, Tabla bdua, CancellationToken ct,
        Tabla? anterior = null, IProgress<string>? avance = null)
    {
        avance?.Report("Validando las fuentes");
        var (mapas, _) = await Campos(cn, nacional, bdua, anterior, ct);
        bool afl = PuedeCruzarAfiliado(mapas[0], mapas[1]);
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        // Los lotes que crean #tablas se ejecutan en la misma sesión y sin parámetros.
        avance?.Report("Depurando el corte nacional");
        cmd.CommandText = Depurar(nacional, mapas[0], afl, false);
        await cmd.ExecuteNonQueryAsync(ct);
        avance?.Report("Preparando las llaves de BDUA");
        cmd.CommandText = PrepararBdua(bdua, mapas[1], afl);
        await cmd.ExecuteNonQueryAsync(ct);
        avance?.Report("Cruzando documentos y revisando inconsistencias");
        cmd.CommandText = ConsultaCruce(afl);
        Conteos conteos;
        using (var rd = await cmd.ExecuteReaderAsync(ct))
        {
            await rd.ReadAsync(ct);
            conteos = new Conteos(rd.GetInt64(0), rd.GetInt64(1), rd.IsDBNull(2) ? null : rd.GetInt64(2), rd.GetInt64(3),
                rd.GetInt64(4), rd.GetInt64(5), rd.GetInt64(6), rd.GetInt64(7), rd.GetInt64(8), rd.GetInt64(9));
        }
        if (anterior != null)
        {
            avance?.Report("Comparando los dos cortes nacionales");
            cmd.CommandText = Depurar(anterior, mapas[2], afl && mapas[2].ContainsKey("AFL_ID_BDUA"), true);
            await cmd.ExecuteNonQueryAsync(ct);
            cmd.CommandText = CompararCortes;
            await cmd.ExecuteNonQueryAsync(ct);
        }
        return conteos;
    }

    private static string Depurar(Tabla nacional, Dictionary<string,string> n, bool afl, bool anterior)
    {
        var port = Campo(n, "PORTABILIDAD_VIGENTE", "PORTABILIDAD");
        var dep = Campo(n, "DEPARTAMENTO");
        var destino = Campo(n, "DEPARTAMENTO_PORTABILIDAD");
        var estado = Campo(n, "ESTADO");
        var tipo = Campo(n, "TIPO_IDENTIFICACION");
        var num = Campo(n, "NUMERO_IDENTIFICACION");
        var regiones = $"({Departamentos})";
        var regimen = Texto(Campo(n, "REGIMEN"));
        var ciudad = Texto(Campo(n, "CIUDAD_PORTABILIDAD"));
        var ips = Texto(Campo(n, "IPS_ASIGNADA", "CODIGOIPS"));
        var afiliado = afl ? Texto(Campo(n, "AFL_ID_BDUA")) : "CAST(N'' AS nvarchar(max))";
        var disponibles = CamposSinergia.Where(n.ContainsKey).ToDictionary(c => c, c =>
            $"ISNULL(CONVERT(nvarchar(max), {n[c]}{(c.StartsWith("FECHA_", StringComparison.Ordinal) ? ", 23" : "")}), N'') COLLATE Latin1_General_100_BIN2");
        var proyeccion = string.Join(", ", CamposSinergia.Select(c =>
            $"{disponibles.GetValueOrDefault(c, "CAST(N'' AS nvarchar(max))")} AS {AliasSinergia(c)}"));
        var ordenDepurada = string.Concat(CamposSinergia.Where(disponibles.ContainsKey).Select(c => ", " + AliasSinergia(c)));
        var columnasSinergia = string.Join(", ", CamposSinergia.Select(AliasSinergia));
        string tabla = anterior ? "#Anterior" : "#N";
        string contar = anterior ? "" : $"SELECT COUNT_BIG(*) AS Total INTO #Recibidas FROM {nacional.Sql};";
        string datos = string.Join(", ", CamposSinergia.Select(c => $"{AliasSinergia(c)} nvarchar(max) COLLATE Latin1_General_100_BIN2"));
        // ANSI_WARNINGS impide truncar silenciosamente llaves largas. El resto de los datos conserva su longitud.
        return $"""
            SET NOCOUNT ON;
            SET ANSI_WARNINGS ON;
            {contar}
            CREATE TABLE {tabla} (
                Id bigint PRIMARY KEY CLUSTERED,
                Tipo nvarchar(128) COLLATE Latin1_General_100_BIN2 NOT NULL,
                Numero nvarchar(128) COLLATE Latin1_General_100_BIN2 NOT NULL,
                Estado nvarchar(max) COLLATE Latin1_General_100_BIN2, Regimen nvarchar(max) COLLATE Latin1_General_100_BIN2,
                Departamento nvarchar(max) COLLATE Latin1_General_100_BIN2, Ciudad nvarchar(max) COLLATE Latin1_General_100_BIN2,
                Ips nvarchar(max) COLLATE Latin1_General_100_BIN2, Afl nvarchar(128) COLLATE Latin1_General_100_BIN2 NOT NULL,
                {datos}, EnAlcance bigint);
            WITH normal AS (
                SELECT UPPER({Texto(tipo)}) AS Tipo, {Texto(num)} AS Numero,
                    {Texto(estado)} AS Estado, {regimen} AS Regimen,
                    {Texto(destino)} AS Departamento, {ciudad} AS Ciudad,
                    {ips} AS Ips, {afiliado} AS Afl, {proyeccion},
                    COUNT_BIG(*) OVER () AS EnAlcance,
                    CASE WHEN {port}='SI' AND {destino} IN {regiones} THEN 0 ELSE 1 END AS Prioridad
                FROM {nacional.Sql}
                WHERE {estado} IN ({Estados})
                  AND ({dep} IN {regiones} OR ({port}='SI' AND {destino} IN {regiones})
                       OR ({port}='NO' AND {destino} IN {regiones} AND {dep} NOT IN {regiones}))
                  AND NOT ({port}='NO' AND {destino} NOT IN {regiones} AND {dep} IN {regiones})
            ), depurada AS (
                SELECT *, ROW_NUMBER() OVER(PARTITION BY Tipo, Numero
                    ORDER BY Prioridad, Ips, Afl, Estado, Regimen, Departamento, Ciudad{ordenDepurada}) AS orden
                FROM normal
            )
            INSERT INTO {tabla}
            SELECT ROW_NUMBER() OVER(ORDER BY Tipo, Numero), Tipo, Numero, Estado, Regimen,
                   Departamento, Ciudad, Ips, Afl, {columnasSinergia}, EnAlcance FROM depurada WHERE orden=1;
            CREATE UNIQUE INDEX idx_documento ON {tabla}(Numero,Tipo);
            """;
    }

    private static string PrepararBdua(Tabla bdua, Dictionary<string,string> b, bool afl) => $"""
        CREATE TABLE #B (
            Tipo nvarchar(128) COLLATE Latin1_General_100_BIN2 NOT NULL,
            Numero nvarchar(128) COLLATE Latin1_General_100_BIN2 NOT NULL,
            Afl nvarchar(128) COLLATE Latin1_General_100_BIN2 NOT NULL);
        INSERT INTO #B
        SELECT DISTINCT UPPER({Texto(Campo(b,"TIPO_IDENTIFICACION"))}),
               {Texto(Campo(b,"NUMERO_IDENTIFICACION"))},
               {(afl ? Texto(Campo(b,"AFL_ID_BDUA","SERIAL_BDUA")) : "N''")}
        FROM {bdua.Sql};
        CREATE UNIQUE CLUSTERED INDEX idx_b_doc ON #B(Tipo,Numero,Afl);
        {(afl ? "CREATE INDEX idx_b_afl ON #B(Afl);" : "")}
        """;

    private static string ConsultaCruce(bool afl)
    {
        string porAfiliado = afl ? """
            , afiliados AS (
                SELECT Afl, MIN(CONCAT_WS(N' ', NULLIF(Tipo,N''), NULLIF(Numero,N''))) AS Documento,
                       COUNT_BIG(CASE WHEN Tipo<>N'' AND Numero<>N'' THEN 1 END) AS Documentos
                FROM #B WHERE Afl<>N'' GROUP BY Afl
            )
            """ : "";
        string evidencia = afl ? """
            CASE WHEN a.Afl IS NULL THEN 0 ELSE 1 END AS Afiliado,
            CASE WHEN d.Numero IS NOT NULL AND a.Afl IS NOT NULL AND comun.Afl IS NULL THEN 1 ELSE 0 END AS Conflicto,
            COALESCE(comun.Afl, d.Afl, N'') AS AflPorDocumento,
            CASE WHEN comun.Afl IS NULL THEN ISNULL(a.Documento,N'') ELSE CONCAT_WS(N' ', NULLIF(n.Tipo,N''), n.Numero)
            END AS DocumentoPorAfl,
            CASE WHEN d.Ids>1 THEN 1 ELSE 0 END AS DocumentoMultiple,
            CASE WHEN a.Documentos>1 THEN 1 ELSE 0 END AS IdMultiple
            """ : "CAST(NULL AS int) AS Afiliado, 0 AS Conflicto, N'' AS AflPorDocumento, N'' AS DocumentoPorAfl, 0 AS DocumentoMultiple, 0 AS IdMultiple";
        string unionesAfiliado = afl ? """
            LEFT JOIN afiliados a ON a.Afl=n.Afl
            LEFT JOIN #B comun ON comun.Tipo=n.Tipo AND comun.Numero=n.Numero AND comun.Afl=n.Afl
                AND comun.Numero<>N'' AND comun.Afl<>N''
            """ : "";
        string conteoAfiliado = afl ? "COUNT_BIG(CASE WHEN Afiliado=1 THEN 1 END)" : "CAST(NULL AS bigint)";
        return $"""
            WITH documentos AS (
                SELECT Tipo, Numero, MIN(NULLIF(Afl,N'')) AS Afl, COUNT_BIG(NULLIF(Afl,N'')) AS Ids
                FROM #B WHERE Numero<>N'' GROUP BY Tipo, Numero
            ){porAfiliado}
            SELECT n.Id, CASE WHEN d.Numero IS NULL THEN 0 ELSE 1 END AS Documento, {evidencia},
                   CASE WHEN (n.Tipo=N'' OR n.Numero=N'') AND n.Afl=N'' THEN 1 ELSE 0 END AS SinLlave
              INTO #Pasos FROM #N n
              LEFT JOIN documentos d ON d.Tipo=n.Tipo AND d.Numero=n.Numero
              {unionesAfiliado};
            CREATE UNIQUE CLUSTERED INDEX idx_p ON #Pasos(Id);
            DROP TABLE #B;
            SELECT COUNT_BIG(*), COUNT_BIG(CASE WHEN Documento=1 THEN 1 END),
                   {conteoAfiliado},
                   COUNT_BIG(CASE WHEN Documento=1 OR Afiliado=1 THEN 1 END),
                   (SELECT Total FROM #Recibidas), ISNULL((SELECT MAX(EnAlcance) FROM #N),0),
                   COUNT_BIG(CASE WHEN p.Conflicto=1 THEN 1 END),
                   COUNT_BIG(CASE WHEN p.SinLlave=1 AND {NoCruza} THEN 1 END),
                   COUNT_BIG(CASE WHEN DocumentoMultiple=1 THEN 1 END),
                   COUNT_BIG(CASE WHEN IdMultiple=1 THEN 1 END) FROM #Pasos p;
            """;
    }

    internal static async Task Leer(SqlConnection cn, long? pagina, Func<string[], Task> recibir, CancellationToken ct)
        => await Leer(cn, pagina, FiltroCruce.Todos, recibir, ct);

    private static string Motivo => $"""
        CASE WHEN p.Conflicto=1 THEN N'{Conflicto}'
                        WHEN p.SinLlave=1 AND {NoCruza} THEN N'{SinLlave}'
                        WHEN {NoCruza} AND p.Afiliado IS NULL THEN N'Sin coincidencia por documento · AFL_ID_BDUA no disponible'
                        WHEN {NoCruza} THEN N'Sin coincidencia en BDUA'
                        WHEN p.Afiliado IS NULL THEN N'AFL_ID_BDUA no disponible'
                        ELSE N'' END
        """;
    private const string Resultados = " FROM #N n JOIN #Pasos p ON p.Id=n.Id";

    private static string Condicion(SqlCommand cmd, FiltroCruce filtro, BusquedaPersona busqueda)
    {
        var condiciones = new List<string>();
        string coincidencia = filtro switch
        {
            FiltroCruce.SinCoincidencia => NoCruza,
            FiltroCruce.SoloDocumento => "p.Documento=1 AND ISNULL(p.Afiliado,0)=0",
            FiltroCruce.SoloAfiliado => "p.Documento=0 AND p.Afiliado=1",
            FiltroCruce.Ambas => "p.Documento=1 AND p.Afiliado=1",
            FiltroCruce.Cruzan => "(p.Documento=1 OR p.Afiliado=1)",
            FiltroCruce.PorVerificar => "p.Conflicto=1",
            FiltroCruce.DocumentoMultiple => "p.DocumentoMultiple=1",
            FiltroCruce.IdMultiple => "p.IdMultiple=1",
            FiltroCruce.SinLlave => NoCruza + " AND p.SinLlave=1",
            _ => ""
        };
        if (coincidencia.Length > 0) condiciones.Add(coincidencia);
        if (!string.IsNullOrWhiteSpace(busqueda.Documento))
        {
            cmd.Parameters.Add("@documento", SqlDbType.NVarChar, 128).Value = busqueda.Documento.Trim();
            condiciones.Add(busqueda.Exacto ? "n.Numero=@documento" : "CHARINDEX(@documento, n.Numero) > 0");
        }
        if (!string.IsNullOrWhiteSpace(busqueda.Nombre))
        {
            string[] terminos = busqueda.Nombre.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)
                .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            const string nombreCompleto = "CONCAT_WS(N' ', n.Dato_PRIMER_NOMBRE, n.Dato_SEGUNDO_NOMBRE, " +
                "n.Dato_PRIMER_APELLIDO, n.Dato_SEGUNDO_APELLIDO) COLLATE Latin1_General_100_CI_AI";
            for (int i = 0; i < terminos.Length; i++)
            {
                string parametro = $"@nombre{i}";
                cmd.Parameters.Add(parametro, SqlDbType.NVarChar, 180).Value = terminos[i];
                condiciones.Add($"CHARINDEX({parametro}, {nombreCompleto}) > 0");
            }
        }
        if (busqueda.Grupos != null)
        {
            foreach (var (nombre, valor) in busqueda.Grupos)
            {
                string parametro = $"@grupo{cmd.Parameters.Count}";
                cmd.Parameters.Add(parametro, SqlDbType.NVarChar, -1).Value = valor;
                condiciones.Add($"({Dimensiones[nombre]})={parametro}");
            }
        }
        return condiciones.Count == 0 ? "" : " WHERE " + string.Join(" AND ", condiciones);
    }

    internal static async Task<(long Total, List<string[]> Filas)> Buscar(SqlConnection cn, FiltroCruce filtro,
        BusquedaPersona busqueda, CancellationToken ct)
    {
        var filas = new List<string[]>(PorPagina);
        long total = await Consultar(cn, 0, filtro, fila =>
        {
            filas.Add(fila);
            return Task.CompletedTask;
        }, ct, busqueda, contar: true);
        return (total, filas);
    }

    internal static Task Leer(SqlConnection cn, long? pagina, FiltroCruce filtro, Func<string[], Task> recibir,
        CancellationToken ct, BusquedaPersona busqueda = default) =>
        Consultar(cn, pagina, filtro, recibir, ct, busqueda, contar: false);

    private static async Task<long> Consultar(SqlConnection cn, long? pagina, FiltroCruce filtro,
        Func<string[], Task> recibir, CancellationToken ct, BusquedaPersona busqueda, bool contar)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        string condicion = Condicion(cmd, filtro, busqueda);
        string origen = Resultados;
        string recuento = "";
        string paginacion = "";
        if (contar)
        {
            // Contar solo las llaves filtradas y recuperar el detalle de las primeras 100.
            // Evita repetir búsquedas parciales en dos viajes al servidor.
            origen += $" JOIN (SELECT TOP ({PorPagina}) n.Id, COUNT_BIG(*) OVER () AS Total" +
                Resultados + condicion + " ORDER BY n.Id) encontrados ON encontrados.Id=n.Id";
            condicion = "";
            recuento = ", encontrados.Total";
        }
        else if (pagina is long p)
        {
            cmd.Parameters.Add("@inicio", SqlDbType.BigInt).Value = p * PorPagina;
            if (condicion.Length == 0)
            {
                condicion = " WHERE n.Id > @inicio AND n.Id <= @fin";
                cmd.Parameters.Add("@fin", SqlDbType.BigInt).Value = (p + 1) * PorPagina;
            }
            else
            {
                paginacion = $" OFFSET @inicio ROWS FETCH NEXT {PorPagina} ROWS ONLY";
            }
        }
        string datos = string.Join(", ", CamposSinergia.Select(c => "n." + AliasSinergia(c)));
        cmd.CommandText = $"""
            SELECT n.Tipo, n.Numero, n.Estado, n.Regimen, n.Departamento, n.Ciudad, n.Ips,
                   CASE p.Documento WHEN 1 THEN N'Sí' ELSE N'No' END,
                   CASE p.Afiliado WHEN 1 THEN N'Sí' WHEN 0 THEN N'No' ELSE N'No disponible' END,
                   CASE WHEN p.Documento=1 OR p.Afiliado=1 THEN N'Sí' ELSE N'No' END, {datos},
                   {Motivo},
                   n.Afl, p.AflPorDocumento, p.DocumentoPorAfl,
                   CONCAT_WS(N' · ', CASE WHEN p.DocumentoMultiple=1 THEN N'Documento con varios ID' END,
                                      CASE WHEN p.IdMultiple=1 THEN N'ID con varios documentos' END)
            """ + recuento + origen + condicion + " ORDER BY n.Id" + paginacion;
        long total = 0;
        using var rd = await cmd.ExecuteReaderAsync(CommandBehavior.SequentialAccess, ct);
        while (await rd.ReadAsync(ct))
        {
            var fila = new string[Columnas.Length];
            for (int i = 0; i < fila.Length; i++) fila[i] = rd.GetString(i);
            if (contar && total == 0) total = rd.GetInt64(fila.Length);
            await recibir(fila);
        }
        return total;
    }

    internal static async Task Exportar(SqlConnection cn, string destino, CancellationToken ct)
        => await Exportar(cn, destino, FiltroCruce.Todos, ct);

    internal static async Task Exportar(SqlConnection cn, string destino, FiltroCruce filtro, CancellationToken ct,
        BusquedaPersona busqueda = default, int[]? indices = null)
    {
        indices ??= Enumerable.Range(0, Columnas.Length).ToArray();
        string temporal = destino + "." + Guid.NewGuid().ToString("N") + ".tmp";
        string Linea(string[] fila) => string.Join(";", indices.Select(i => fila[i]).Select(s => "\"" + s.Replace("\"", "\"\"") + "\""));
        try
        {
            await using (var salida = new StreamWriter(temporal, false, new UTF8Encoding(true)))
            {
                await salida.WriteLineAsync(Linea(Columnas));
                await Leer(cn, null, filtro, fila => salida.WriteLineAsync(Linea(fila)), ct, busqueda);
            }
            ct.ThrowIfCancellationRequested();
            File.Move(temporal, destino, true);
        }
        finally { File.Delete(temporal); }
    }
}
