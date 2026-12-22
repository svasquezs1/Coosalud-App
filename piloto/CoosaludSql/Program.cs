using System.Diagnostics;
using Microsoft.Data.SqlClient;

namespace CoosaludPiloto;

internal static class Program
{
    private const string LocalDb = @"Server=(localdb)\PilotoBDUA;Database=CoosaludPrueba;Integrated Security=true;Encrypt=true;TrustServerCertificate=true;Pooling=false";

    [STAThread]
    private static int Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        if (args.Length == 0) Estilo.CargarVista();
        using var ventana = new Ventana();
        if (args is ["--verificar-ventana"])
            return PruebaVentana.Ejecutar(ventana);
        if (args is ["--verificar-accesibilidad"])
            return PruebaVentana.Ejecutar(ventana, soloAccesibilidad: true);
        if (args is ["--verificar-localdb" or "--medir-localdb", var directorio])
        {
            ventana.CreateControl();
            try
            {
                return Task.Run(() => args[0] == "--medir-localdb" ? Medir(directorio) : Verificar(directorio)).GetAwaiter().GetResult();
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex);
                return 1;
            }
        }
        Application.Run(ventana);
        return 0;
    }

    private static async Task<int> Medir(string directorio)
    {
        var reloj = Stopwatch.StartNew();
        using var cn = new SqlConnection(LocalDb);
        await cn.OpenAsync();
        var conteos = await Cruce.Ejecutar(cn, new Tabla("dbo", "BD_SINERGIA_CARGA"),
            new Tabla("dbo", "AFI_CARGA"), default);
        if (conteos.Afiliado != null || conteos.Cruzan != conteos.Documento) return 4;
        await Cruce.Leer(cn, 0, _ => Task.CompletedTask, default);
        using var proceso = Process.GetCurrentProcess();
        var linea = FormattableString.Invariant($"{conteos.Total},{conteos.Cruzan},{reloj.Elapsed.TotalSeconds:F2},{proceso.PeakWorkingSet64 / 1048576.0:F1}");
        await File.WriteAllTextAsync(Path.Combine(directorio, "medicion-piloto.log"), linea);
        return 0;
    }

    private static async Task VerificarConsultaIndividual(SqlConnection cn)
    {
        Task<ConsultaIndividual> Buscar(string numero) =>
            Cruce.ConsultarDocumento(cn, new("dbo", "BD_SINERGIA_DEMO"), new("cortes", "consolidado_bdua"), numero, default);

        // Se ejecuta antes de crear cualquier tabla temporal del cruce.
        var ambas = await Buscar(" 0000006 ");
        if (ambas.Nacional.Filas.Single()[1] != "0000006" || ambas.Bdua.Filas.Count != 2 ||
            !ambas.Bdua.Filas.Select(f => f[8]).ToHashSet().SetEquals(["B6", "A6"]))
            throw new InvalidOperationException("La consulta debe preservar las dos coincidencias de BDUA y los ceros iniciales.");
        var nacional = await Buscar("0000001");
        if (nacional.Nacional.Filas.Count != 3 || nacional.Bdua.Filas.Count != 0 ||
            !nacional.Nacional.Filas.Any(f => f[2] == "Ana" && f[9] == "2020-02-03" && f[10] == "2026-11-30"))
            throw new InvalidOperationException("Se omitieron datos o se depuró la consulta individual.");
        var soloBdua = await Buscar("otro");
        if (soloBdua.Nacional.Filas.Count != 0 || !soloBdua.Bdua.HayMas || soloBdua.Bdua.Filas.Count != ConsultaIndividual.Limite)
            throw new InvalidOperationException("La consulta debe distinguir la presencia exclusiva en BDUA e informar el límite.");
        var retirado = await Buscar("003");
        var decimalExcel = await Buscar("00123");
        if (retirado.Nacional.Filas.Single()[6] != "RETIRADO" || decimalExcel.Nacional.Filas.Count != 1 ||
            decimalExcel.Bdua.Filas.Count != 1)
            throw new InvalidOperationException("La consulta no debe limitarse a vigentes y debe reconocer los cargues con .0.");
        foreach (string numero in new[] { "000000", "%", "0000006'" })
        {
            var ninguna = await Buscar(numero);
            if (ninguna.Nacional.Filas.Count != 0 || ninguna.Bdua.Filas.Count != 0)
                throw new InvalidOperationException("La consulta debe usar el número completo y literal.");
        }
        var numerica = new Tabla("dbo", "PERSONAS_NUMERICAS");
        var texto = new Tabla("dbo", "PERSONAS_TEXTO");
        var minima = await Cruce.ValidarFuentes(cn, numerica, texto, default);
        var conCeros = await Cruce.ConsultarDocumento(cn, numerica, texto, "00152", default);
        var sinCeros = await Cruce.ConsultarDocumento(cn, numerica, texto, "152", default);
        var alfanumerico = await Cruce.ConsultarDocumento(cn, numerica, texto, "EX152", default);
        if (!minima.Consultable || minima.Faltantes.Length == 0 ||
            conCeros.Nacional.Filas.Single()[1] != "152" || conCeros.Bdua.Filas.Single()[1] != "00152" ||
            sinCeros.Bdua.Filas.Count != 0 || alfanumerico.Nacional.Filas.Count != 0 || alfanumerico.Bdua.Filas.Count != 1)
            throw new InvalidOperationException("La consulta debe admitir tablas mínimas y distinguir números de texto.");
        using var detectar = cn.CreateCommand();
        detectar.CommandText = "SELECT OBJECT_ID('tempdb..#N'), OBJECT_ID('tempdb..#Pasos')";
        using var rd = await detectar.ExecuteReaderAsync();
        if (!await rd.ReadAsync() || !rd.IsDBNull(0) || !rd.IsDBNull(1))
            throw new InvalidOperationException("La consulta individual no debe crear el cruce mensual.");
    }

    private static async Task<int> Verificar(string directorio)
    {
        using var cn = new SqlConnection(LocalDb);
        await cn.OpenAsync();
        var (nacionales, bdua) = await Cruce.Catalogo(cn, default);
        string[] esperadas = ["dbo.AFI_DEMO", "cortes.bdua_enero", "cortes.consolidado_BdUa_mes", "cortes.corte_bdua", "cortes.consolidado_bdua"];
        if (!bdua.Select(t => t.ToString()).ToHashSet().SetEquals(esperadas)
            || !nacionales.Select(t => t.ToString()).ToHashSet().SetEquals(["dbo.BD_SINERGIA_DEMO", "cortes.corte_salus"]))
            throw new InvalidOperationException("El catálogo no clasificó las tablas del corte correctamente.");
        await VerificarConsultaIndividual(cn);
        var conteos = await Cruce.Ejecutar(cn, nacionales.Single(t => t.Nombre == "BD_SINERGIA_DEMO"),
            bdua.Single(t => t == new Tabla("cortes", "consolidado_bdua")), default);
        var esquema = await Cruce.ValidarFuentes(cn, new Tabla("dbo", "BD_SINERGIA_DEMO"), new Tabla("cortes", "bdua_enero"), default);
        if (esquema.Faltantes.Length != 2 || esquema.Afiliado ||
            (conteos.Recibidas, conteos.EnAlcance, conteos.Duplicados, conteos.PorVerificar, conteos.SinLlave) != (319, 317, 2, 25, 1))
            throw new InvalidOperationException("La validación de columnas o los conteos de revisión no coinciden.");
        string csv = Path.Combine(directorio, "piloto.csv");
        await Cruce.Exportar(cn, csv, default);
        await Cruce.Exportar(cn, Path.Combine(directorio, "piloto-sin-coincidencia.csv"), FiltroCruce.SinCoincidencia, default);
        var busqueda = new BusquedaPersona("000001", "gomez ANA");
        var encontrada = await Cruce.Buscar(cn, FiltroCruce.SinCoincidencia, busqueda, default);
        if (encontrada.Total != 1 || encontrada.Filas.Single()[1] != "0000001"
            || (await Cruce.Buscar(cn, FiltroCruce.Ambas, busqueda, default)).Total != 0
            || (await Cruce.Buscar(cn, FiltroCruce.Todos, new BusquedaPersona("%", null), default)).Total != 0
            || (await Cruce.Buscar(cn, FiltroCruce.Todos, busqueda with { Exacto = true }, default)).Total != 0
            || (await Cruce.Buscar(cn, FiltroCruce.Todos, busqueda with { Exacto = true, Documento = "0000001" }, default)).Total != 1)
            throw new InvalidOperationException("La búsqueda no respetó los criterios o el texto literal.");
        if ((conteos.DocumentoMultiple, conteos.IdMultiple) != (1, 1))
            throw new InvalidOperationException("Se contaron asociaciones repetidas en BDUA como llaves distintas.");
        foreach (string dimension in Cruce.Dimensiones.Keys)
        {
            var grupos = await Cruce.Agrupar(cn, FiltroCruce.SinCoincidencia, default, dimension, default);
            if (grupos.Sum(g => g.Filas) != conteos.SinCoincidencia)
                throw new InvalidOperationException($"La distribución por {dimension} no coincide con el filtro.");
        }
        var seleccion = new BusquedaPersona(null, null, Grupos: new Dictionary<string, string>
            { ["Departamento"] = "05", ["Tipo de documento"] = "CC" });
        var grupo = await Cruce.Buscar(cn, FiltroCruce.Todos, seleccion, default);
        if (grupo.Total != 312 || grupo.Filas.Count != Cruce.PorPagina)
            throw new InvalidOperationException("El filtro combinado no contó todas las páginas.");
        int[] columnas = [0, 1, 12, 22, 23];
        await InformeCruce.ExportarVista(Path.Combine(directorio, "piloto-filtrado.xlsx"), "Corte de prueba",
            Cruce.Columnas, columnas, grupo.Total, recibir => Cruce.Leer(cn, null, FiltroCruce.Todos, recibir, default, seleccion), default);
        await Cruce.Exportar(cn, Path.Combine(directorio, "piloto-filtrado.csv"), FiltroCruce.Todos, default, seleccion, columnas);
        await Cruce.Exportar(cn, Path.Combine(directorio, "piloto-busqueda.csv"), FiltroCruce.SinCoincidencia, default, busqueda);
        await InformeCruce.Exportar(cn, Path.Combine(directorio, "piloto.xlsx"),
            new Corte(cn.Database, new Tabla("dbo", "BD_SINERGIA_DEMO"), new Tabla("cortes", "consolidado_bdua")),
            conteos, default);
        await File.WriteAllTextAsync(Path.ChangeExtension(csv, ".resumen"), $"{conteos.Total},{conteos.Documento},{conteos.Afiliado},{conteos.Adicionales},{conteos.Cruzan}");
        var docs = new List<string>();
        for (long p = 0; p * Cruce.PorPagina < conteos.Total; p++)
        {
            int antes = docs.Count;
            await Cruce.Leer(cn, p, f => { docs.Add(f[1]); return Task.CompletedTask; }, default);
            if (docs.Count - antes != Math.Min(Cruce.PorPagina, conteos.Total - antes)) return 2;
        }
        if (docs.Distinct().LongCount() != conteos.Total) return 3;

        using var meses = new SqlConnection(LocalDb);
        await meses.OpenAsync();
        await Cruce.Ejecutar(meses, new("dbo", "BD_SINERGIA_DEMO"), new("cortes", "consolidado_bdua"), default,
            new("dbo", "ANTERIOR_DEMO"));
        var resumen = (await Cruce.ResumenMensual(meses, default)).ToDictionary(g => g.Valor, g => g.Filas);
        if ((resumen["Ingreso"], resumen["Retiro"], resumen["Cambio"], resumen["Sin cambio"],
            resumen["Sin documento completo"]) != (2, 1, 1, 311, 2))
            throw new InvalidOperationException("Resumen de movimientos incorrecto.");
        var cambios = new List<string[]>();
        await Cruce.Movimientos(meses, "Cambio", 0, f => { cambios.Add(f); return Task.CompletedTask; }, default);
        if (cambios.Single() is not [_, _, "0000003", "IPS", _, _, _, _, "ANTERIOR", "IPS; \"Demo\"", ..])
            throw new InvalidOperationException("La comparación debe mostrar la IPS de cada mes.");
        return 0;
    }
}
