using Microsoft.Data.SqlClient;
using System.Data;

namespace CoosaludPiloto;

internal sealed record Categoria(string Valor, long Filas);
internal static class Movimiento
{
    internal static readonly string[] Columnas = ["Movimiento", "Tipo", "Documento", "Cambios",
        "Estado anterior", "Estado actual", "Régimen anterior", "Régimen actual", "IPS anterior", "IPS actual",
        "Departamento anterior", "Departamento actual", "Destino anterior", "Destino actual"];
}

internal static partial class Cruce
{
    // Solo estas expresiones pueden formar parte del SQL. Los valores se parametrizan en Condicion.
    internal static readonly IReadOnlyDictionary<string, string> Dimensiones = new Dictionary<string, string>
    {
        ["Departamento"] = "n.Dato_DEPARTAMENTO", ["Municipio"] = "n.Dato_CIUDAD",
        ["IPS"] = "n.Ips", ["Régimen"] = "n.Regimen", ["Estado"] = "n.Estado",
        ["Tipo de documento"] = "n.Tipo", ["Motivo"] = Motivo
    };

    internal static async Task<List<Categoria>> Agrupar(SqlConnection cn, FiltroCruce filtro,
        BusquedaPersona busqueda, string dimension, CancellationToken ct)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        cmd.CommandText = $"SELECT grupo, COUNT_BIG(*) AS cantidad FROM (SELECT {Dimensiones[dimension]} AS grupo" +
            Resultados + Condicion(cmd, filtro, busqueda) + ") AS muestra GROUP BY grupo ORDER BY cantidad DESC, grupo";
        using var rd = await cmd.ExecuteReaderAsync(ct);
        var filas = new List<Categoria>();
        while (await rd.ReadAsync(ct)) filas.Add(new(rd.GetString(0), rd.GetInt64(1)));
        return filas;
    }

    // Ambos cortes usan la misma zona, estados y prioridad de depuración. Los documentos
    // incompletos no se clasifican como ingresos ni retiros.
    internal const string CompararCortes = """
        WITH pares AS (
            SELECT COALESCE(n.Tipo,a.Tipo) AS Tipo, COALESCE(n.Numero,a.Numero) AS Numero,
                   a.Id AS Antes, n.Id AS Ahora,
                   a.Estado AS EstadoAnterior, n.Estado AS EstadoActual,
                   a.Regimen AS RegimenAnterior, n.Regimen AS RegimenActual,
                   a.Ips AS IpsAnterior, n.Ips AS IpsActual,
                   a.Dato_DEPARTAMENTO AS DeptoAnterior, n.Dato_DEPARTAMENTO AS DeptoActual,
                   CONCAT_WS(N' / ', NULLIF(a.Departamento,N''), NULLIF(a.Ciudad,N'')) AS DestinoAnterior,
                   CONCAT_WS(N' / ', NULLIF(n.Departamento,N''), NULLIF(n.Ciudad,N'')) AS DestinoActual,
                   CONCAT_WS(N', ',
                        CASE WHEN a.Estado<>n.Estado THEN N'Estado' END,
                        CASE WHEN a.Regimen<>n.Regimen THEN N'Régimen' END,
                        CASE WHEN a.Ips<>n.Ips THEN N'IPS' END,
                        CASE WHEN a.Dato_DEPARTAMENTO<>n.Dato_DEPARTAMENTO THEN N'Departamento' END,
                        CASE WHEN a.Departamento<>n.Departamento OR a.Ciudad<>n.Ciudad THEN N'Portabilidad' END
                   ) AS Cambios
            FROM #Anterior a FULL OUTER JOIN #N n ON n.Tipo=a.Tipo AND n.Numero=a.Numero
                AND n.Numero<>N'' AND n.Tipo<>N''
        )
        SELECT CASE WHEN Tipo=N'' OR Numero=N'' THEN N'Sin documento completo'
                    WHEN Antes IS NULL THEN N'Ingreso'
                    WHEN Ahora IS NULL THEN N'Retiro'
                    WHEN Cambios<>N'' THEN N'Cambio' ELSE N'Sin cambio' END AS Clase,
               Tipo, Numero, Cambios, EstadoAnterior, EstadoActual, RegimenAnterior, RegimenActual, IpsAnterior, IpsActual,
               DeptoAnterior, DeptoActual, DestinoAnterior, DestinoActual,
               ROW_NUMBER() OVER(ORDER BY Tipo, Numero, Antes, Ahora) AS Id
        INTO #Cambios FROM pares;
        CREATE UNIQUE CLUSTERED INDEX idx_mov ON #Cambios(Clase,Id);
        DROP TABLE #Anterior;
        """;

    internal static async Task<List<Categoria>> ResumenMensual(SqlConnection cn, CancellationToken ct)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        cmd.CommandText = "SELECT Clase, COUNT_BIG(*) FROM #Cambios GROUP BY Clase ORDER BY Clase";
        using var rd = await cmd.ExecuteReaderAsync(ct);
        var filas = new List<Categoria>();
        while (await rd.ReadAsync(ct)) filas.Add(new(rd.GetString(0), rd.GetInt64(1)));
        return filas;
    }

    internal static async Task Movimientos(SqlConnection cn, string clase, long? pagina,
        Func<string[], Task> recibir, CancellationToken ct)
    {
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        cmd.Parameters.Add("@clase", SqlDbType.NVarChar, 40).Value = clase;
        cmd.CommandText = """
            SELECT Clase, Tipo, Numero, Cambios, EstadoAnterior, EstadoActual,
                   RegimenAnterior, RegimenActual, IpsAnterior, IpsActual,
                   DeptoAnterior, DeptoActual, DestinoAnterior, DestinoActual
            FROM #Cambios WHERE Clase=@clase ORDER BY Id
            """;
        if (pagina.HasValue)
        {
            cmd.CommandText += $" OFFSET @inicio ROWS FETCH NEXT {PorPagina} ROWS ONLY";
            cmd.Parameters.Add("@inicio", SqlDbType.BigInt).Value = pagina.Value * PorPagina;
        }
        using var rd = await cmd.ExecuteReaderAsync(CommandBehavior.SequentialAccess, ct);
        while (await rd.ReadAsync(ct))
        {
            var fila = new string[Movimiento.Columnas.Length];
            for (int i = 0; i < fila.Length; i++) fila[i] = rd.IsDBNull(i) ? "" : rd.GetString(i);
            await recibir(fila);
        }
    }
}
