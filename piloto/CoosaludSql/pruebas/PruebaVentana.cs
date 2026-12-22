using System.Diagnostics;

namespace CoosaludPiloto;

internal static class PruebaVentana
{
    // Ejercita los mismos controles que usa el funcionario contra el corte ficticio de LocalDB.
    internal static int Ejecutar(Ventana ventana, bool soloAccesibilidad = false)
    {
        int codigo = 1;
        ventana.Shown += async (_, _) =>
        {
            try
            {
                var controles = Descendientes(ventana).ToArray();
                T Campo<T>(string nombre) where T : Control =>
                    controles.OfType<T>().Single(c => c.AccessibleName == nombre);
                Button Boton(string texto) => controles.OfType<Button>().Single(b => b.Text == texto);
                var grid = controles.OfType<DataGridView>().Single();
                var modulos = Campo<TabControl>("Módulos del Piloto");
                var vistaFuentes = modulos.TabPages[0].Controls.OfType<FuentesSql>().Single();
                var vistaResultados = modulos.TabPages[1].Controls.OfType<ResultadosCruce>().Single();
                if (soloAccesibilidad)
                {
                    VerificarAccesibilidad(modulos, vistaResultados, grid);
                    codigo = 0;
                    return;
                }
                Campo<TextBox>("Servidor").Text = @"(localdb)\PilotoBDUA";
                var bases = Campo<ComboBox>("Base de datos");
                var listar = Boton("Listar tablas");
                var validar = Boton("Validar servidor");
                var actividad = Campo<ProgressBar>("Operación en curso");
                int inicios = 0;
                actividad.VisibleChanged += (_, _) => { if (actividad.Visible) inicios++; };
                async Task VerificarCarga(Action iniciar, Func<bool> listo)
                {
                    int anteriores = inicios;
                    iniciar();
                    await Esperar(listo);
                    if (actividad.Visible || inicios != anteriores + 1)
                        throw new InvalidOperationException("El indicador debe mostrarse durante la operación y ocultarse al terminar.");
                }
                if (bases.Enabled || listar.Enabled) throw new InvalidOperationException("Catálogo habilitado antes de validar.");
                await VerificarCarga(validar.PerformClick, () => bases.Enabled);
                if (bases.Items.Contains("master") || !bases.Items.Contains("OtraBasePrueba")
                    || !bases.Items.Contains("CoosaludPrueba") || bases.DropDownStyle != ComboBoxStyle.DropDownList)
                    throw new InvalidOperationException("El selector no muestra las bases de usuario esperadas.");
                bases.SelectedItem = "CoosaludPrueba";
                await VerificarCarga(listar.PerformClick, () => listar.Enabled);
                var nacional = Campo<ComboBox>("Tabla nacional");
                var bdua = Campo<ComboBox>("Tabla BDUA");
                nacional.SelectedItem = new Tabla("dbo", "BD_SINERGIA_DEMO");
                await Esperar(() => listar.Enabled);
                bdua.SelectedItem = new Tabla("cortes", "bdua_enero");
                await Esperar(() => listar.Enabled);
                if (vistaFuentes.Ejecutar.Enabled || vistaFuentes.Documento.Enabled)
                    throw new InvalidOperationException("BDUA sin número debe impedir consultar y ejecutar el cruce.");
                bdua.SelectedItem = new Tabla("cortes", "consolidado_bdua");
                var ejecutar = Boton("Ejecutar cruce");
                await Esperar(() => ejecutar.Enabled);
                var filtro = Campo<ComboBox>("Filtrar resultado");
                vistaFuentes.Documento.Text = "0000006";
                if (!vistaFuentes.Consultar.Enabled) throw new InvalidOperationException("Consulta individual no habilitada.");
                vistaFuentes.Consultar.PerformClick();
                await Esperar(() => Application.OpenForms.OfType<FichaConsulta>().Any());
                var individual = Application.OpenForms.OfType<FichaConsulta>().Single();
                if (grid.RowCount != 0 || modulos.SelectedIndex != 0 ||
                    Descendientes(individual).OfType<ComboBox>().Single(c => c.AccessibleName == "Registro en BDUA").Items.Count != 2)
                    throw new InvalidOperationException("La consulta individual debe funcionar sin iniciar el cruce.");
                individual.Close();
                for (int vuelta = 0; vuelta < 2; vuelta++)
                {
                    modulos.SelectedIndex = 0;
                    await VerificarCarga(() =>
                    {
                        ejecutar.PerformClick();
                        modulos.SelectedIndex = 1;
                    }, () => ejecutar.Enabled && grid.RowCount == 100);
                    var afiliado = grid.Rows.Cast<DataGridViewRow>().Single(r => Equals(r.Cells["Documento"].Value, "0000001"));
                    if (!Equals(afiliado.Cells["Nombre"].Value, "Ana María Gómez Pérez")
                        || !Equals(afiliado.Cells[Cruce.FechaAfiliacion].Value, "2020-02-03")
                        || !Equals(afiliado.Cells[Cruce.FechaFinAfiliacion].Value, "2026-11-30")
                        || afiliado.Tag is not string[] datos || datos[15] != "1990-01-02")
                        throw new InvalidOperationException("La tabla debe mostrar los datos de la fila nacional seleccionada.");
                    if (!Campo<Label>("Paso 1 · Tipo y número de documento").Text.StartsWith("79 por documento", StringComparison.Ordinal)
                        || !Campo<Label>("Paso 2 · AFL_ID_BDUA").Text.StartsWith("104 por AFL_ID_BDUA", StringComparison.Ordinal))
                        throw new InvalidOperationException("Falta el resumen de los dos pasos.");
                    await VerificarCarga(Boton("Siguiente").PerformClick, () => Boton("Anterior").Enabled);
                }
                var totalCruce = Campo<Button>("Cruzan");
                if (!totalCruce.Text.StartsWith("157"))
                    throw new InvalidOperationException("El total debe contar una sola vez las coincidencias por ambas llaves.");
                await VerificarCarga(Campo<Button>("Por verificar").PerformClick, () => filtro.Enabled && grid.RowCount == 25);
                if (grid.Rows.Cast<DataGridViewRow>().Any(r => !Equals(r.Cells["Motivo"].Value, Cruce.Conflicto)))
                    throw new InvalidOperationException("La tarjeta debe filtrar solo los conflictos.");
                await VerificarCarga(() => filtro.SelectedItem = "Ambas llaves", () => filtro.Enabled && grid.RowCount == 26);
                if (grid.Rows.Cast<DataGridViewRow>().Any(r => !Equals(r.Cells["Llave"].Value, "Ambas llaves"))
                    || Boton("Anterior").Enabled || Boton("Siguiente").Enabled || !vistaResultados.ExportarFiltro.Enabled)
                    throw new InvalidOperationException("El filtro debe mostrar solo coincidencias por ambas llaves.");
                var seleccion = grid.Rows[2].Cells["Documento"];
                grid.CurrentCell = seleccion;
                int operaciones = inicios;
                modulos.SelectedIndex = 0;
                if (!Equals(bdua.SelectedItem, new Tabla("cortes", "consolidado_bdua")))
                    throw new InvalidOperationException("Cambiar de pestaña debe conservar las fuentes seleccionadas.");
                modulos.SelectedIndex = 1;
                if (inicios != operaciones || !ReferenceEquals(vistaFuentes.Parent, modulos.TabPages[0])
                    || !ReferenceEquals(vistaResultados.Parent, modulos.TabPages[1])
                    || !ReferenceEquals(grid.CurrentCell, seleccion) || filtro.SelectedIndex != 4 || grid.RowCount != 26)
                    throw new InvalidOperationException("Cambiar de pestaña debe conservar la instancia, el filtro y la tabla.");
                await VerificarCarga(() => filtro.SelectedItem = "Sin coincidencia", () => filtro.Enabled);
                vistaResultados.Documento.Text = "0000001";
                vistaResultados.Nombre.Text = "GOMEZ Ana";
                await VerificarCarga(vistaResultados.Buscar.PerformClick, () => filtro.Enabled && grid.RowCount == 1);
                if (!Equals(grid.Rows[0].Cells["Documento"].Value, "0000001") || !vistaResultados.ExportarFiltro.Enabled)
                    throw new InvalidOperationException("La búsqueda debe combinar documento, nombre y filtro de coincidencias.");
                await VerificarCarga(() => filtro.SelectedItem = "Ambas llaves", () => filtro.Enabled && grid.RowCount == 0);
                await VerificarCarga(vistaResultados.LimpiarBusqueda.PerformClick, () => filtro.Enabled && grid.RowCount == 26);
                if (vistaResultados.Documento.TextLength != 0 || vistaResultados.Nombre.TextLength != 0 || filtro.SelectedIndex != 4)
                    throw new InvalidOperationException("Limpiar debe conservar el filtro de coincidencias.");
                modulos.SelectedIndex = 0;
                bdua.SelectedItem = new Tabla("cortes", "corte_bdua");
                if (!totalCruce.Text.StartsWith("—") || vistaFuentes.Documento.TextLength != 0)
                    throw new InvalidOperationException("Se conservó información del corte anterior.");
                await Esperar(() => ejecutar.Enabled);
                await VerificarCarga(ejecutar.PerformClick, () => ejecutar.Enabled && grid.RowCount == 100);
                if (!totalCruce.Text.StartsWith("79") || filtro.Items.Contains("Ambas llaves")
                    || Campo<Label>("Paso 2 · AFL_ID_BDUA").Text != "AFL_ID_BDUA no disponible en este corte"
                    || !Boton("Exportar CSV").Enabled)
                    throw new InvalidOperationException("El corte sin identificador debe conservar el cruce por documento.");
                bases.SelectedItem = "OtraBasePrueba";
                if (grid.RowCount != 0 || nacional.Items.Count != 0 || bdua.Items.Count != 0 || ejecutar.Enabled)
                    throw new InvalidOperationException("El cambio de base conservó el corte anterior.");
                Campo<TextBox>("Servidor").Text = @"(localdb)\OtroServidor";
                if (bases.Enabled || listar.Enabled || bases.Items.Count != 0)
                    throw new InvalidOperationException("La conexión modificada debe validarse de nuevo.");
                if (!ventana.Visible || grid.RowCount != 0 || ejecutar.Enabled)
                    throw new InvalidOperationException("Estado incorrecto al cambiar la conexión.");
                codigo = 0;
            }
            catch (Exception ex) { Console.Error.WriteLine(ex); }
            finally { ventana.Close(); }
        };
        Application.Run(ventana);
        return codigo;
    }

    private static void VerificarAccesibilidad(TabControl modulos, ResultadosCruce resultados, DataGridView tabla)
    {
        var fuentes = modulos.TabPages[0].Controls.OfType<FuentesSql>().Single();
        if (fuentes.Consultar.Enabled) throw new InvalidOperationException("Consulta habilitada sin tablas.");
        var n = new Tabla("dbo", "Nacional");
        var b = new Tabla("dbo", "BDUA");
        var actual = Enumerable.Repeat("", ConsultaIndividual.Campos.Length).ToArray();
        actual[0] = "CC";
        actual[1] = "0000006";
        var otro = (string[])actual.Clone();
        otro[0] = "TI";
        var consulta = new ConsultaIndividual(actual[1], new(n, [actual], false), new(b, [actual, otro], false));
        using (var ficha = new FichaConsulta(consulta))
        {
            var controles = Descendientes(ficha).ToList();
            controles.OfType<ComboBox>().Single(c => c.AccessibleName == "Registro en BDUA").SelectedIndex = 1;
            var datos = controles.OfType<DataGridView>().Single();
            if (!Equals(datos.Rows[0].Cells[2].Value, "TI") || !Equals(datos.Rows[0].Cells[1].Value, "CC") ||
                !controles.OfType<Label>().Any(l => l.Text.StartsWith("Los tipos de documento son diferentes")))
                throw new InvalidOperationException("Se deben distinguir los tipos en una búsqueda por número.");
        }
        fuentes.Documento.Text = actual[1];
        modulos.SelectedIndex = 1;
        var conteos = new Conteos(1, 1, null, 1, 2, 1, 0, 0);
        resultados.MostrarCruce(new Corte("Prueba", new Tabla("dbo", "Nacional"), new Tabla("dbo", "BDUA")), conteos);
        var fila = Enumerable.Repeat("", Cruce.Columnas.Length).ToArray();
        fila[1] = "0000001";
        fila[9] = "Sí";
        fila[Array.IndexOf(Cruce.Columnas, Cruce.FechaAfiliacion)] = "2020-02-03";
        fila[Array.IndexOf(Cruce.Columnas, Cruce.FechaFinAfiliacion)] = "2026-11-30";
        using (var ficha = new FichaAfiliado(fila, resultados.Font))
        {
            var campos = Descendientes(ficha).OfType<TextBox>().ToDictionary(c => c.AccessibleName!, c => c.Text);
            if (campos["Fecha de afiliación"] != "2020-02-03" || campos["Fecha fin de afiliación"] != "2026-11-30")
                throw new InvalidOperationException("La ficha debe mostrar las dos fechas de afiliación.");
        }
        resultados.MostrarPagina(0, 1, [fila]);
        resultados.Actualizar(true, true, 0, 1, true);

        if (tabla.AccessibilityObject.Name != "Afiliados" ||
            tabla.Columns["Motivo"]!.DisplayIndex != 3 || tabla.Columns["Llave"]!.DisplayIndex != 4)
            throw new InvalidOperationException("La tabla debe conservar su nombre accesible y priorizar resultado y motivo.");

        var detalle = Descendientes(resultados).OfType<Button>().Single(b => b.Text == "Ver &ficha");
        Control[] recorrido = [resultados.Filtro, resultados.Documento, resultados.Nombre,
            resultados.Buscar, resultados.LimpiarBusqueda, tabla, detalle,
            resultados.Exportar, resultados.ExportarFiltro, resultados.Informe];
        for (int i = 1; i < recorrido.Length; i++)
        {
            if (!resultados.SelectNextControl(recorrido[i - 1], true, true, true, false) || !recorrido[i].Focused)
                throw new InvalidOperationException($"Orden de tabulación incorrecto en el paso {i}.");
        }

        resultados.Documento.Text = "0000001";
        if (!resultados.Pendiente || resultados.ExportarFiltro.Enabled || resultados.ExcelFiltro.Enabled
            || resultados.Analizar.Enabled || resultados.Filtro.Enabled)
            throw new InvalidOperationException("No se debe exportar ni agrupar una búsqueda pendiente.");
        resultados.Confirmar(new BusquedaPersona("0000001", null));
        if (!resultados.ExcelFiltro.Enabled || !resultados.ExportarFiltro.Enabled)
            throw new InvalidOperationException("La selección aplicada debe permitir las dos exportaciones.");
        resultados.Exacto.Checked = true;
        if (resultados.ExcelFiltro.Enabled || resultados.ExportarFiltro.Enabled)
            throw new InvalidOperationException("Cambiar a documento exacto exige repetir la búsqueda.");
        resultados.Exacto.Checked = false;
        resultados.Nombre.Text = "Otra búsqueda";
        if (resultados.ExcelFiltro.Enabled || resultados.ExportarFiltro.Enabled)
            throw new InvalidOperationException("Cambiar el nombre exige repetir la búsqueda.");
        Estilo.CambiarVista(true, 12, guardar: false);
        var ventana = modulos.FindForm()!;
        ventana.Size = new Size(520, 350);
        tabla.Focus();
        if (tabla.Height <= tabla.ColumnHeadersHeight || tabla.DisplayedRowCount(true) < 1
            || !tabla.Columns["Documento"]!.Frozen || tabla.BackgroundColor != Estilo.Papel || tabla.Font.Size != 12)
            throw new InvalidOperationException("La tabla debe seguir siendo legible con letra grande en una ventana pequeña.");
        using var reloj = new Inactividad(((Ventana)ventana).Vencer);
        reloj.RegistrarEntrada(0);
        reloj.RegistrarEntrada(4_000);
        if (reloj.Comprobar(903_999) || tabla.RowCount == 0 || !reloj.Comprobar(904_000)
            || tabla.RowCount != 0 || resultados.Documento.TextLength != 0 || resultados.Nombre.TextLength != 0
            || fuentes.Documento.TextLength != 0 || fuentes.Documento.CanUndo
            || resultados.Documento.CanUndo || resultados.Nombre.CanUndo || resultados.Exportar.Enabled
            || modulos.SelectedIndex != 0 || reloj.Comprobar(1_900_000))
            throw new InvalidOperationException("La inactividad debe limpiar los resultados a los 15 minutos del último evento.");

        using var grafica = new GraficaDepuracion();
        grafica.Mostrar(conteos);
        if (!grafica.Controls.OfType<Panel>().Any(barra => barra.AccessibilityObject.Name ==
            "Base depurada: 1 (50% de las filas recibidas)"))
            throw new InvalidOperationException("La gráfica debe exponer el conteo y el porcentaje.");
    }

    private static IEnumerable<Control> Descendientes(Control padre) =>
        padre.Controls.Cast<Control>().SelectMany(c => Descendientes(c).Prepend(c));

    private static async Task Esperar(Func<bool> listo)
    {
        var tiempo = Stopwatch.StartNew();
        while (!listo())
        {
            if (tiempo.Elapsed.TotalSeconds > 30) throw new TimeoutException("El control no alcanzó el estado esperado.");
            await Task.Delay(50);
        }
    }
}
