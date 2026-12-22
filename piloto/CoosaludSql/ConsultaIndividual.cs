using System.Data;
using Microsoft.Data.SqlClient;

namespace CoosaludPiloto;

internal sealed record Coincidencias(Tabla Tabla, List<string[]> Filas, bool HayMas)
{
    internal string Resumen => HayMas ? $"Primeros {Filas.Count} registros" : Filas.Count switch
    {
        0 => "Sin coincidencia",
        1 => "1 registro",
        _ => $"{Filas.Count:N0} registros"
    };
}

internal sealed record ConsultaIndividual(string Documento, Coincidencias Nacional, Coincidencias Bdua)
{
    internal const int Limite = 100;
    internal static readonly (string Etiqueta, string[] Opciones)[] Campos =
    [
        ("Tipo de documento", ["TIPO_IDENTIFICACION"]),
        ("Número de documento", ["NUMERO_IDENTIFICACION"]),
        ("Primer nombre", ["PRIMER_NOMBRE"]),
        ("Segundo nombre", ["SEGUNDO_NOMBRE"]),
        ("Primer apellido", ["PRIMER_APELLIDO"]),
        ("Segundo apellido", ["SEGUNDO_APELLIDO"]),
        ("Estado", ["ESTADO"]),
        ("Régimen", ["REGIMEN"]),
        ("ID de afiliación", ["AFL_ID_BDUA", "SERIAL_BDUA"]),
        ("Fecha de afiliación", [Cruce.FechaAfiliacion]),
        ("Fin de afiliación", [Cruce.FechaFinAfiliacion]),
        ("IPS asignada", ["IPS_ASIGNADA", "CODIGOIPS"]),
        ("Departamento", ["DEPARTAMENTO"]),
        ("Municipio", ["CIUDAD", "MUNICIPIO"])
    ];
}

internal static partial class Cruce
{
    // Consulta independiente del corte mensual. Solo se leen las dos tablas elegidas.
    internal static async Task<ConsultaIndividual> ConsultarDocumento(SqlConnection cn, Tabla nacional, Tabla bdua,
        string documento, CancellationToken ct)
    {
        documento = documento.Trim();
        if (documento.Length is 0 or > 128) throw new ArgumentException("Ingrese el número de documento completo.");
        if (nacional == bdua) throw new ArgumentException("Elija dos tablas distintas.");
        var (mapas, tipos) = await Campos(cn, nacional, bdua, null, ct);
        using var cmd = cn.CreateCommand();
        cmd.CommandTimeout = Espera;
        cmd.CommandText = ConsultaFuente(cmd, nacional, mapas[0], tipos[0], documento, 0) + "\n" +
                          ConsultaFuente(cmd, bdua, mapas[1], tipos[1], documento, 1);
        using var rd = await cmd.ExecuteReaderAsync(CommandBehavior.SequentialAccess, ct);
        var datosNacionales = await LeerFuente(nacional);
        if (!await rd.NextResultAsync(ct))
            throw new InvalidOperationException("SQL Server no devolvió el resultado de BDUA.");
        return new(documento, datosNacionales, await LeerFuente(bdua));

        async Task<Coincidencias> LeerFuente(Tabla tabla)
        {
            var filas = new List<string[]>();
            while (await rd.ReadAsync(ct))
            {
                if (filas.Count == ConsultaIndividual.Limite) return new(tabla, filas, true);
                var fila = new string[ConsultaIndividual.Campos.Length];
                for (int i = 0; i < fila.Length; i++) fila[i] = rd.IsDBNull(i) ? "" : rd.GetString(i).Trim();
                filas.Add(fila);
            }
            return new(tabla, filas, false);
        }
    }

    private static string ConsultaFuente(SqlCommand cmd, Tabla tabla, Dictionary<string,string> mapa,
        string? tipo, string documento, int indice)
    {
        if (!mapa.TryGetValue("NUMERO_IDENTIFICACION", out string? columna))
            throw new InvalidOperationException($"Falta NUMERO_IDENTIFICACION en {tabla}.");
        string Proyectar((string Etiqueta, string[] Opciones) campo)
        {
            string? nombre = campo.Opciones.FirstOrDefault(mapa.ContainsKey);
            if (nombre == null) return "CAST(NULL AS nvarchar(1))";
            string formato = nombre.StartsWith("FECHA_", StringComparison.Ordinal) ? ", 23" : "";
            return $"CONVERT(nvarchar(max), {mapa[nombre]}{formato})";
        }
        // La igualdad directa aprovecha un índice de la fuente si existe. No se aplican
        // conversiones a la columna en los tipos habituales de documento.
        string parametro = $"@numero{indice}";
        bool digitos = documento.All(char.IsAsciiDigit);
        bool ansi = (tipo is "varchar" or "char") && documento.All(char.IsAscii);
        var sqlTipo = ansi ? SqlDbType.VarChar : SqlDbType.NVarChar;
        cmd.Parameters.Add(parametro, sqlTipo, 128).Value = documento;
        string condicion;
        if (tipo is "char" or "varchar" or "nchar" or "nvarchar")
        {
            condicion = $"{columna} = {parametro}";
            if (digitos)
            {
                // Algunos cargues de Excel guardan números como texto terminado en .0.
                cmd.Parameters.Add(parametro + "Excel", sqlTipo, 130).Value = documento + ".0";
                condicion += $" OR {columna} = {parametro}Excel";
            }
        }
        else if (tipo is "tinyint" or "smallint" or "int" or "bigint" or "decimal" or "numeric")
        {
            string destino = tipo is "decimal" or "numeric" ? "decimal(38,0)" : tipo;
            condicion = digitos ? $"{columna} = TRY_CONVERT({destino}, {parametro})" : "1=0";
        }
        else
            condicion = $"{Texto(columna)} = {parametro}";

        var columnas = ConsultaIndividual.Campos.Select(c => $"{Proyectar(c)} AS {Tabla.Citar(c.Opciones[0])}");
        // Si hay varias filas, ofrecer primero la afiliación más reciente que tenga fecha.
        string orden = mapa.ContainsKey(FechaAfiliacion) ? $" ORDER BY {Tabla.Citar(FechaAfiliacion)} DESC" : "";
        return $"""
            SELECT TOP ({ConsultaIndividual.Limite + 1}) {string.Join(", ", columnas)}
            FROM {tabla.Sql} WHERE {condicion}{orden};
            """;
    }
}
