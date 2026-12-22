using System.Windows.Forms.Automation;

namespace CoosaludPiloto;

internal sealed class ResultadosCruce : UserControl
{
    internal readonly ComboBox Filtro = new() { DropDownStyle = ComboBoxStyle.DropDownList, Width = 230, AccessibleName = "Filtrar resultado" };
    internal readonly TextBox Documento = new() { AccessibleName = "Buscar por documento", Width = 114, MaxLength = 128 };
    internal readonly TextBox Nombre = new() { AccessibleName = "Buscar por nombres y apellidos", Width = 160, MaxLength = 180 };
    internal readonly CheckBox Exacto = new() { Text = "Documento exacto", AutoSize = true, Anchor = AnchorStyles.Left };
    internal readonly ComboBox Dimension = new() { DropDownStyle = ComboBoxStyle.DropDownList, Width = 138, AccessibleName = "Agrupar por" };
    internal readonly Button Analizar = new() { Text = "Gráficas y filtros", AutoSize = true };
    internal readonly Button Comparar = new() { Text = "Comparar meses", AutoSize = true };
    internal readonly Button ExcelFiltro = new() { Text = "Excel filtrado", AutoSize = true };
    private readonly Label aplicados = new() { AutoSize = true, LiveSetting = AutomationLiveSetting.Polite, UseMnemonic = false };
    private bool libre, hayCruce, filtrado, conAnterior;
    private long paginaActual, totalActual;
    private BusquedaPersona aplicada;
    internal bool Pendiente => Documento.Text.Trim() != (aplicada.Documento?.Trim() ?? "")
        || Nombre.Text.Trim() != (aplicada.Nombre?.Trim() ?? "") || (Documento.Text.Trim().Length > 0 && Exacto.Checked != aplicada.Exacto);
    internal readonly Button Buscar = new() { Text = "Buscar", AutoSize = true };
    internal readonly Button LimpiarBusqueda = new() { Text = "Limpiar", AccessibleName = "Limpiar búsqueda", AutoSize = true };
    internal readonly Button Exportar = new() { Text = "Exportar CSV", AutoSize = true };
    internal readonly Button ExportarFiltro = new() { Text = "Exportar resultado filtrado", AutoSize = true };
    internal readonly Button Informe = new() { Text = "Informe Excel", AutoSize = true };
    internal readonly Button Atras = new() { Text = "Anterior", AutoSize = true };
    internal readonly Button Adelante = new() { Text = "Siguiente", AutoSize = true };
    private readonly Button detalle = new() { Text = "Ver &ficha", AutoSize = true, Enabled = false };
    private readonly Label resumen = new() { AutoSize = true, Text = "Ejecute el cruce en Fuentes SQL para ver los resultados." };
    private readonly Label indicador = new()
    {
        AutoSize = true, Anchor = AnchorStyles.Left, LiveSetting = AutomationLiveSetting.Polite
    };
    private readonly Button baseDepurada = BotonCifra("Base depurada"), totalCruce = BotonCifra("Cruzan"),
        sinCoincidencia = BotonCifra("Sin coincidencia"), verificar = BotonCifra("Por verificar");
    private readonly LinkLabel verDepuracion = new() { Text = "Ver depuración", AutoSize = true };
    private Conteos? depuracion;
    private readonly Label pasoDocumento = Valor("Paso 1 · Tipo y número de documento"), pasoAfiliado = Valor("Paso 2 · AFL_ID_BDUA");
    private readonly List<FiltroCruce> filtrosDisponibles = [];
    private readonly Button sinLlave = BotonCifra("Sin llave utilizable");
    private readonly DataGridView tabla = new()
    {
        Dock = DockStyle.Fill, AccessibleName = "Afiliados", ReadOnly = true, AllowUserToAddRows = false,
        RowHeadersVisible = false, AutoGenerateColumns = false, MultiSelect = false, StandardTab = true,
        SelectionMode = DataGridViewSelectionMode.FullRowSelect, AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill,
        ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.AutoSize,
        AutoSizeRowsMode = DataGridViewAutoSizeRowsMode.DisplayedCells,
        BackgroundColor = SystemColors.Window
    };

    internal ResultadosCruce()
    {
        Dock = DockStyle.Fill;
        AutoScroll = true;
        var panel = new TableLayoutPanel
        {
            Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(8), ColumnCount = 1, RowCount = 9
        };
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        for (int i = 0; i < panel.RowCount; i++)
            panel.RowStyles.Add(i == 6 ? new RowStyle(SizeType.Percent, 100) : new RowStyle(SizeType.AutoSize));
        Dimension.Items.AddRange(Cruce.Dimensiones.Keys.ToArray());
        Dimension.SelectedIndex = 0;
        tabla.MinimumSize = new Size(0, 156);
        Controls.Add(panel);
        ClientSizeChanged += (_, _) => panel.MinimumSize = new Size(0, ClientSize.Height);
        panel.Controls.Add(resumen, 0, 0);
        var tarjetas = new TableLayoutPanel
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Top, ColumnCount = 5
        };
        foreach (var (boton, filtro) in new[]
        {
            (baseDepurada, FiltroCruce.Todos), (totalCruce, FiltroCruce.Cruzan),
            (sinCoincidencia, FiltroCruce.SinCoincidencia), (verificar, FiltroCruce.PorVerificar), (sinLlave, FiltroCruce.SinLlave)
        })
        {
            tarjetas.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 20));

            tarjetas.Controls.Add(boton);
            boton.Click += (_, _) => SeleccionarFiltro(filtro);
        }
        panel.Controls.Add(tarjetas, 0, 1);
        verDepuracion.LinkClicked += (_, _) => MostrarDepuracion();
        panel.Controls.Add(Ventana.Fila(verDepuracion, pasoDocumento, pasoAfiliado), 0, 2);
        panel.Controls.Add(Ventana.Fila(Dimension, Analizar, Comparar, Exacto, new Label { Text = "&Mostrar", AutoSize = true, Anchor = AnchorStyles.Left }, Filtro), 0, 3);
        panel.Controls.Add(aplicados, 0, 5);
        Buscar.Anchor = LimpiarBusqueda.Anchor = AnchorStyles.Bottom | AnchorStyles.Left;
        panel.Controls.Add(Ventana.Fila(CampoBusqueda("D&ocumento", Documento),
            CampoBusqueda("Nombres y ape&llidos", Nombre), Buscar, LimpiarBusqueda), 0, 4);
        panel.Controls.Add(tabla, 0, 6);
        panel.Controls.Add(Ventana.Fila(detalle, Atras, Adelante, indicador), 0, 7);
        panel.Controls.Add(Ventana.Fila(Exportar, ExportarFiltro, Informe, ExcelFiltro), 0, 8);
        panel.SizeChanged += (_, _) => aplicados.MaximumSize = resumen.MaximumSize = new Size(Math.Max(1, panel.ClientSize.Width - panel.Padding.Horizontal - 10), 0);

        tabla.Columns.Add("Documento", "Documento");
        tabla.Columns.Add("Nombre", "Nombre");
        tabla.Columns["Documento"]!.AutoSizeMode = DataGridViewAutoSizeColumnMode.None;
        tabla.Columns["Documento"]!.Width = 135;
        tabla.Columns["Documento"]!.Frozen = true;
        tabla.Columns.Add("Cruza", "Resultado");
        tabla.Columns.Add("Motivo", "Motivo");
        tabla.Columns.Add("Llave", "Llave");
        tabla.Columns.Add(Cruce.FechaAfiliacion, "Fecha de afiliación");
        tabla.Columns.Add(Cruce.FechaFinAfiliacion, "Fecha fin de afiliación");
        tabla.Columns.Add("Alerta", "Alerta de llaves");
        tabla.Columns["Nombre"]!.FillWeight = 190;
        tabla.Columns["Cruza"]!.FillWeight = 130;
        tabla.Columns["Motivo"]!.FillWeight = 155;
        tabla.DefaultCellStyle.WrapMode = DataGridViewTriState.True;
        foreach (DataGridViewColumn columna in tabla.Columns)
        {
            columna.MinimumWidth = Math.Max(columna.MinimumWidth, 100);
            columna.SortMode = DataGridViewColumnSortMode.NotSortable;
            columna.HeaderCell.Style.WrapMode = DataGridViewTriState.True;
        }
        tabla.Columns[Cruce.FechaAfiliacion]!.DefaultCellStyle.WrapMode = DataGridViewTriState.False;
        tabla.Columns[Cruce.FechaFinAfiliacion]!.DefaultCellStyle.WrapMode = DataGridViewTriState.False;
        tabla.FontChanged += (_, _) => AjustarAnchoFechas();
        tabla.DpiChangedAfterParent += (_, _) => AjustarAnchoFechas();
        AjustarAnchoFechas();
        tabla.SelectionChanged += (_, _) => detalle.Enabled = libre && hayCruce && tabla.CurrentRow?.Tag is string[];
        tabla.CellPainting += (_, e) =>
        {
            if (!tabla.Focused || e.RowIndex < 0 || e.ColumnIndex < 0 ||
                tabla.CurrentCellAddress != new Point(e.ColumnIndex, e.RowIndex)) return;
            e.Paint(e.ClipBounds, e.PaintParts & ~DataGridViewPaintParts.Focus);
            var borde = Rectangle.Inflate(e.CellBounds, -2, -2);
            bool seleccionada = (e.State & DataGridViewElementStates.Selected) != 0;
            var color = seleccionada ? tabla.DefaultCellStyle.SelectionForeColor : Estilo.Tinta;
            using var linea = new Pen(color, 2);
            e.Graphics?.DrawRectangle(linea, borde);
            e.Handled = true;
        };
        tabla.GotFocus += (_, _) => tabla.Invalidate();
        tabla.LostFocus += (_, _) => tabla.Invalidate();
        tabla.CurrentCellChanged += (_, _) => tabla.Invalidate();
        detalle.Click += (_, _) => AbrirFicha();
        tabla.CellDoubleClick += (_, e) => { if (e.RowIndex >= 0) AbrirFicha(); };
        tabla.KeyDown += (_, e) =>
        {
            if (e.KeyCode != Keys.Enter) return;
            e.SuppressKeyPress = true;
            AbrirFicha();
        };
        Documento.KeyDown += BuscarConEnter;
        Nombre.KeyDown += BuscarConEnter;
        Documento.TextChanged += (_, _) => Refrescar();
        Nombre.TextChanged += (_, _) => Refrescar();
        Exacto.CheckedChanged += (_, _) => Refrescar();
        tabla.CellFormatting += (_, e) =>
        {
            if (e.RowIndex < 0 || tabla.Rows[e.RowIndex].Tag is not string[] datos || e.CellStyle == null) return;
            bool pendiente = datos[Cruce.IndiceMotivo] == Cruce.Conflicto || !string.IsNullOrEmpty(datos[^1]);
            (e.CellStyle.ForeColor, e.CellStyle.BackColor) = pendiente ? (Estilo.Pendiente, Estilo.Ambar)
                : datos[9] == "Sí" ? (Estilo.Verde, Estilo.Menta) : (Estilo.Alerta, Estilo.Coral);
        };
        tarjetas.SizeChanged += (_, _) =>
        {
            int columnas = tarjetas.Width < LogicalToDeviceUnits(680) ? 2 : 5;
            if (columnas == tarjetas.ColumnCount) return;
            tarjetas.SuspendLayout();
            tarjetas.ColumnCount = columnas;
            tarjetas.ColumnStyles.Clear();
            for (int i = 0; i < columnas; i++) tarjetas.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f / columnas));
            tarjetas.ResumeLayout(true);
        };
        Limpiar();
    }

    private void AnchoFiltro()
    {
        if (Filtro.Items.Count == 0) return;
        Filtro.DropDownWidth = Math.Max(Filtro.Width, Filtro.Items.Cast<string>().Max(t => TextRenderer.MeasureText(t, Filtro.Font).Width) + 24);
    }

    internal void Estilizar()
    {
        Estilo.AlCambiarVista(this, () =>
        {
            foreach (var boton in new[] { baseDepurada, totalCruce, sinCoincidencia, verificar, sinLlave })
            {
                boton.Font = Estilo.Fuente(10, FontStyle.Bold);
                (boton.ForeColor, boton.BackColor) = boton == totalCruce ? (Estilo.Verde, Estilo.Menta)
                    : boton == sinCoincidencia ? (Estilo.Alerta, Estilo.Coral)
                    : boton == baseDepurada ? (Estilo.Tinta, Estilo.AzulClaro) : (Estilo.Pendiente, Estilo.Ambar);
                boton.FlatAppearance.MouseOverBackColor = Estilo.Fondo;
            }
            AnchoFiltro();
            aplicados.ForeColor = Pendiente ? Estilo.Pendiente : Estilo.Secundario;
            tabla.Invalidate();
        });
    }

    private void AjustarAnchoFechas()
    {
        int ancho = TextRenderer.MeasureText("0000-00-00", tabla.Font).Width + 12;
        tabla.Columns["Documento"]!.Width = Math.Max(135, TextRenderer.MeasureText("000000000000", tabla.Font).Width + 16);
        tabla.Columns[Cruce.FechaAfiliacion]!.MinimumWidth = ancho;
        tabla.Columns[Cruce.FechaFinAfiliacion]!.MinimumWidth = ancho;
    }

    private void BuscarConEnter(object? sender, KeyEventArgs e)
    {
        if (e.KeyCode != Keys.Enter) return;
        e.SuppressKeyPress = true;
        Buscar.PerformClick();
    }

    private static Control CampoBusqueda(string etiqueta, TextBox campo)
    {
        var grupo = new TableLayoutPanel
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, ColumnCount = 1, Margin = Padding.Empty
        };
        grupo.Controls.Add(new Label { Text = etiqueta, AutoSize = true });
        grupo.Controls.Add(campo);
        return grupo;
    }

    private static Label Valor(string titulo) => new() { AutoSize = true, AccessibleName = titulo };
    private static Button BotonCifra(string titulo) => new()
    {
        AccessibleName = titulo, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
        Dock = DockStyle.Fill, MinimumSize = new Size(0, 64)
    };

    private void MostrarCifra(Button boton, long? valor)
    {
        string porcentaje = valor.HasValue && depuracion is { Total: > 0 } ? $" · {(double)valor / depuracion.Total:P1}" : "";
        boton.Text = $"{(valor.HasValue ? valor.Value.ToString("N0") : "—")}{porcentaje}\n{boton.AccessibleName}";
        boton.AccessibleDescription = valor.HasValue ? $"{Dialogos.Cantidad(valor.Value)}{porcentaje}. Pulse para filtrar." : "Sin resultados todavía.";
    }

    internal FiltroCruce FiltroElegido => filtrosDisponibles[Filtro.SelectedIndex];
    internal void SeleccionarFiltro(FiltroCruce filtro) => Filtro.SelectedIndex = filtrosDisponibles.IndexOf(filtro);
    internal void Limpiar()
    {
        aplicada = default;
        Exacto.Checked = false;
        Filtro.Items.Clear();
        filtrosDisponibles.Clear();
        Documento.Clear();
        Documento.ClearUndo();
        Nombre.Clear();
        Nombre.ClearUndo();
        tabla.Rows.Clear();
        foreach (var boton in new[] { baseDepurada, totalCruce, sinCoincidencia, verificar, sinLlave }) MostrarCifra(boton, null);
        depuracion = null;
        conAnterior = false;
        Actualizar(false, false, 0, 0, false);
        pasoDocumento.Text = "Documento: pendiente";
        pasoAfiliado.Text = "AFL_ID_BDUA: pendiente";
        indicador.Text = "";
        resumen.Text = "Ejecute el cruce en Fuentes SQL para ver los resultados.";
    }

    internal void Actualizar(bool libre, bool hayCruce, long pagina, long total, bool filtrado)
    {
        (this.libre, this.hayCruce, paginaActual, totalActual, this.filtrado) = (libre, hayCruce, pagina, total, filtrado);
        Refrescar();
    }

    internal void Confirmar(BusquedaPersona busqueda)
    {
        aplicada = busqueda;
        Refrescar();
    }

    private void Refrescar()
    {
        bool listo = libre && hayCruce;
        bool pendiente = hayCruce && Pendiente;
        Documento.Enabled = Nombre.Enabled = Exacto.Enabled = Buscar.Enabled = LimpiarBusqueda.Enabled = listo;
        Exportar.Enabled = Filtro.Enabled = Informe.Enabled = listo && !pendiente;
        Dimension.Enabled = Analizar.Enabled = Exportar.Enabled && totalActual > 0;
        Comparar.Enabled = Exportar.Enabled && conAnterior;
        ExportarFiltro.Enabled = ExcelFiltro.Enabled = Exportar.Enabled && filtrado && totalActual > 0;
        ExportarFiltro.Text = filtrado ? $"Exportar resultado filtrado ({totalActual:N0})" : "Exportar resultado filtrado";
        baseDepurada.Enabled = totalCruce.Enabled = sinCoincidencia.Enabled = verificar.Enabled = sinLlave.Enabled = Exportar.Enabled;
        verDepuracion.Enabled = listo;
        detalle.Enabled = listo && tabla.CurrentRow?.Tag is string[];
        Atras.Enabled = Exportar.Enabled && paginaActual > 0;
        Adelante.Enabled = Exportar.Enabled && (paginaActual + 1) * Cruce.PorPagina < totalActual;
        aplicados.ForeColor = pendiente ? Estilo.Pendiente : Estilo.Secundario;
        aplicados.Text = pendiente ? "Cambios pendientes. Pulse Buscar o Limpiar antes de exportar."
            : aplicada.Grupos is { Count: > 0 } grupos ? string.Join(" · ", grupos.Select(g => $"{g.Key}: {(g.Value.Length == 0 ? "Sin dato" : g.Value)}")) : "";
        aplicados.Visible = aplicados.Text.Length > 0;
    }

    internal void MostrarCruce(Corte origen, Conteos conteos)
    {
        aplicada = default;
        Exacto.Checked = false;
        Filtro.Items.Clear();
        filtrosDisponibles.Clear();
        Documento.Clear();
        Documento.ClearUndo();
        Nombre.Clear();
        Nombre.ClearUndo();
        void Opcion(FiltroCruce filtro, string texto)
        {
            filtrosDisponibles.Add(filtro);
            Filtro.Items.Add(texto);
        }
        Opcion(FiltroCruce.Todos, "Todos");
        Opcion(FiltroCruce.SinCoincidencia, "Sin coincidencia");
        Opcion(FiltroCruce.SoloDocumento, conteos.Afiliado.HasValue ? "Solo por documento" : "Por documento");
        if (conteos.Afiliado.HasValue)
        {
            Opcion(FiltroCruce.SoloAfiliado, "Solo por AFL_ID_BDUA");
            Opcion(FiltroCruce.Ambas, "Ambas llaves");
        }
        Opcion(FiltroCruce.Cruzan, "Cruzan");
        Opcion(FiltroCruce.PorVerificar, "Por verificar");
        Opcion(FiltroCruce.SinLlave, "Sin llave utilizable");
        if (conteos.Afiliado.HasValue)
        {
            Opcion(FiltroCruce.DocumentoMultiple, $"Documento con varios ID ({conteos.DocumentoMultiple:N0})");
            Opcion(FiltroCruce.IdMultiple, $"ID con varios documentos ({conteos.IdMultiple:N0})");
        }
        AnchoFiltro();
        conAnterior = origen.Anterior != null;
        Filtro.SelectedIndex = 0;
        resumen.Text = origen.ToString();
        if (conteos.PorVerificar > 0 || conteos.SinLlave > 0)
            resumen.Text += Environment.NewLine + "Por verificar se incluye en Cruzan. Sin llave utilizable se incluye en Sin coincidencia.";
        depuracion = conteos;
        MostrarCifra(sinLlave, conteos.SinLlave);
        MostrarCifra(baseDepurada, conteos.Total);
        MostrarCifra(totalCruce, conteos.Cruzan);
        MostrarCifra(sinCoincidencia, conteos.SinCoincidencia);
        MostrarCifra(verificar, conteos.PorVerificar);
        pasoDocumento.Text = conteos.Ambas.HasValue
            ? $"{conteos.Documento:N0} por documento · {conteos.Filas(FiltroCruce.SoloDocumento):N0} solo documento"
            : $"{conteos.Documento:N0} por documento";
        pasoAfiliado.Text = conteos.Afiliado is long afl
            ? $"{afl:N0} por AFL_ID_BDUA · {conteos.Adicionales:N0} solo ID · {conteos.Ambas:N0} ambas"
            : "AFL_ID_BDUA no disponible en este corte";
    }

    internal void MostrarPagina(long pagina, long total, List<string[]> filas)
    {
        tabla.Rows.Clear();
        int fechaAfiliacion = Array.IndexOf(Cruce.Columnas, Cruce.FechaAfiliacion);
        int fechaFinAfiliacion = Array.IndexOf(Cruce.Columnas, Cruce.FechaFinAfiliacion);
        foreach (var fila in filas)
        {
            string nombre = string.Join(" ", new[] { fila[12], fila[13], fila[10], fila[11] }.Where(s => !string.IsNullOrWhiteSpace(s)));
            string llave = (fila[7], fila[8]) switch
            {
                ("Sí", "Sí") => "Ambas llaves",
                ("Sí", _) => "Documento",
                (_, "Sí") => "AFL_ID_BDUA",
                _ => "—"
            };
            int indice = tabla.Rows.Add(fila[1], nombre, fila[9] == "Sí" ? "Cruza" : "Sin coincidencia",
                fila[Cruce.IndiceMotivo], llave, fila[fechaAfiliacion], fila[fechaFinAfiliacion], fila[^1]);
            tabla.Rows[indice].Tag = fila;
        }
        if (tabla.Rows.Count > 0) tabla.CurrentCell = tabla.Rows[0].Cells[0];
        detalle.Enabled = libre && hayCruce && tabla.CurrentRow?.Tag is string[];
        indicador.Text = total == 0 ? "0 filas" :
            $"{Dialogos.Cantidad(total)} · Página {pagina + 1:N0} de {(total - 1) / Cruce.PorPagina + 1:N0}";
        if (indicador.IsHandleCreated) indicador.AccessibilityObject.RaiseLiveRegionChanged();
    }

    private void AbrirFicha()
    {
        if (!detalle.Enabled || tabla.CurrentRow?.Tag is not string[] fila) return;
        using var ficha = new FichaAfiliado(fila, Font);
        ficha.ShowDialog(FindForm());
    }

    private void MostrarDepuracion()
    {
        if (depuracion is not { } conteos) return;
        using var ventana = new Form
        {
            Text = "Depuración del cruce", StartPosition = FormStartPosition.CenterParent,
            AutoScaleDimensions = new SizeF(96, 96), AutoScaleMode = AutoScaleMode.Dpi,
            Font = Font, ClientSize = new Size(540, 300), MinimumSize = new Size(350, 210), ShowInTaskbar = false
        };
        var contenido = new Panel { Dock = DockStyle.Fill, AutoScroll = true, TabStop = false };
        var grafica = new GraficaDepuracion { Padding = new Padding(12) };
        grafica.Mostrar(conteos);
        contenido.Controls.Add(grafica);
        var cerrar = new Button
        {
            Text = "Cerrar", AutoSize = true, Dock = DockStyle.Bottom, DialogResult = DialogResult.Cancel
        };
        ventana.AcceptButton = cerrar;
        ventana.CancelButton = cerrar;
        ventana.Controls.Add(contenido);
        ventana.Controls.Add(cerrar);
        ventana.Shown += (_, _) => Ventana.AjustarArea(ventana);
        Estilo.Preparar(ventana);
        ventana.ShowDialog(FindForm());
    }
}
