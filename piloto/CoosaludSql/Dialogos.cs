namespace CoosaludPiloto;

internal static class Dialogos
{
    internal static string Cantidad(long total) => total == 1 ? "1 fila" : $"{total:N0} filas";

    private static Form VentanaAuxiliar(string titulo, int ancho = 680, int alto = 490)
    {
        var ventana = new Form
        {
            Text = titulo, ShowInTaskbar = false, StartPosition = FormStartPosition.CenterParent,
            Font = Estilo.Fuente(), AutoScaleDimensions = new SizeF(96, 96), AutoScaleMode = AutoScaleMode.Dpi,
            ClientSize = new Size(ancho, alto), MinimumSize = new Size(390, 275), Padding = new Padding(14)
        };
        ventana.Shown += (_, _) => Ventana.AjustarArea(ventana);
        return ventana;
    }

    private static Button Accion(string texto, DialogResult resultado) =>
        new() { Text = texto, DialogResult = resultado, AutoSize = true };

    private static void Preparar(Form ventana, Control centro, string descripcion, params Button[] opciones)
    {
        var cerrar = Accion("Cerrar", DialogResult.Cancel);
        var acciones = Ventana.Fila([.. opciones, cerrar]);
        acciones.Dock = DockStyle.Bottom;
        ventana.Controls.Add(centro);
        var titulo = new Label
        {
            AutoSize = true, Dock = DockStyle.Top, Text = descripcion, UseMnemonic = false, Padding = new Padding(0, 0, 0, 10)
        };
        ventana.Controls.Add(titulo);
        void AjustarDescripcion() => titulo.MaximumSize = new Size(Math.Max(1, ventana.ClientSize.Width - ventana.Padding.Horizontal), 0);
        AjustarDescripcion();
        ventana.ClientSizeChanged += (_, _) => AjustarDescripcion();
        ventana.Controls.Add(acciones);
        ventana.CancelButton = cerrar;
        ventana.AcceptButton = opciones[0];
        centro.TabIndex = 0;
        Estilo.Preparar(ventana);
    }

    internal static void Tiempos(Form padre, string texto)
    {
        using var ventana = VentanaAuxiliar("Tiempos del cruce", 550, 340);
        var cerrar = Accion("Cerrar", DialogResult.Cancel);
        cerrar.Dock = DockStyle.Bottom;
        ventana.Controls.Add(new TextBox { ReadOnly = true, Multiline = true, Dock = DockStyle.Fill,
            Text = texto, AccessibleName = "Duración de cada etapa", ScrollBars = ScrollBars.Vertical });
        ventana.Controls.Add(cerrar);
        ventana.CancelButton = cerrar;
        Estilo.Preparar(ventana);
        ventana.ShowDialog(padre);
    }

    internal static int[]? Columnas(Form padre, string[] titulos, string alcance)
    {
        using var ventana = VentanaAuxiliar("Seleccionar columnas", 560, 570);
        var lista = new CheckedListBox
        {
            Dock = DockStyle.Fill, CheckOnClick = true, AccessibleName = "Columnas para exportar",
            HorizontalScrollbar = true, IntegralHeight = false
        };
        static bool Contacto(string titulo) => titulo is "TELEFONO" or "CELULAR" or "CORREO_ELECTRONICO";
        foreach (string titulo in titulos) lista.Items.Add(titulo, !Contacto(titulo));
        var continuar = Accion("Continuar", DialogResult.OK);
        var todas = Accion("Todas", DialogResult.None);
        var ninguna = Accion("Ninguna", DialogResult.None);
        var sinContacto = Accion("Sin contacto", DialogResult.None);
        void Marcar(Func<string, bool> incluir)
        {
            for (int i = 0; i < titulos.Length; i++) lista.SetItemChecked(i, incluir(titulos[i]));
        }
        todas.Click += (_, _) => Marcar(_ => true);
        ninguna.Click += (_, _) => Marcar(_ => false);
        sinContacto.Visible = titulos.Any(Contacto);
        sinContacto.Click += (_, _) =>
        {
            for (int i = 0; i < titulos.Length; i++)
                if (Contacto(titulos[i])) lista.SetItemChecked(i, false);
        };
        lista.ItemCheck += (_, e) => continuar.Enabled = e.NewValue == CheckState.Checked ||
            lista.CheckedIndices.Cast<int>().Any(i => i != e.Index);
        Preparar(ventana, lista, alcance, continuar, todas, ninguna, sinContacto);
        return ventana.ShowDialog(padre) == DialogResult.OK ? lista.CheckedIndices.Cast<int>().ToArray() : null;
    }

    private static DataGridView Tabla(string nombre) => new()
    {
        AccessibleName = nombre, Dock = DockStyle.Fill, ReadOnly = true, MultiSelect = false,
        AllowUserToAddRows = false, RowHeadersVisible = false, AllowUserToDeleteRows = false,
        SelectionMode = DataGridViewSelectionMode.FullRowSelect, StandardTab = true,
        ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.AutoSize,
        AutoSizeRowsMode = DataGridViewAutoSizeRowsMode.DisplayedCells
    };

    internal static Categoria? Grafica(Form padre, string dimension, List<Categoria> grupos, bool mensual = false)
    {
        using var ventana = VentanaAuxiliar(mensual ? "Comparación mensual" : "Distribución por " + dimension);
        var tabla = Tabla(dimension);
        tabla.Columns.Add("Grupo", dimension);
        tabla.Columns.Add("Filas", "Filas");
        tabla.Columns.Add("Proporcion", "Porcentaje");
        tabla.Columns[0].AutoSizeMode = DataGridViewAutoSizeColumnMode.Fill;
        tabla.Columns[0].MinimumWidth = 160;
        tabla.Columns[0].DefaultCellStyle.WrapMode = DataGridViewTriState.True;
        tabla.Columns[1].Width = 120;
        tabla.Columns[2].Width = 190;
        long total = grupos.Sum(g => g.Filas);
        foreach (var grupo in grupos)
        {
            string titulo = grupo.Valor.Length > 0 ? grupo.Valor : dimension == "Motivo" ? "Sin observación" : "Sin dato";
            int fila = tabla.Rows.Add(titulo, grupo.Filas, $"{(double)grupo.Filas / total:P1}");
            tabla.Rows[fila].Tag = grupo;
        }
        tabla.Columns[1].DefaultCellStyle.Format = "N0";
        tabla.CellPainting += (_, e) =>
        {
            if (e.ColumnIndex != 2 || e.RowIndex < 0 || SystemInformation.HighContrast || e.Graphics == null) return;
            var categoria = (Categoria)tabla.Rows[e.RowIndex].Tag!;
            var area = e.CellBounds;
            e.PaintBackground(e.ClipBounds, true);
            using var pincel = new SolidBrush(tabla.Rows[e.RowIndex].Selected ? Estilo.Papel : Estilo.Verde);
            e.Graphics.FillRectangle(pincel, area.X, area.Bottom - 5,
                (int)(area.Width * (double)categoria.Filas / total), 4);
            e.PaintContent(e.ClipBounds);
            e.Handled = true;
        };
        var aplicar = Accion(mensual ? "Ver movimientos" : "Aplicar filtro", DialogResult.OK);
        aplicar.Enabled = grupos.Count > 0;
        tabla.CellDoubleClick += (_, e) => { if (e.RowIndex >= 0) aplicar.PerformClick(); };
        tabla.KeyDown += (_, e) =>
        {
            if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; aplicar.PerformClick(); }
        };
        Preparar(ventana, tabla, mensual
            ? $"Cortes completos · {Cantidad(total)}. Los ingresos y retiros indican presencia en un solo corte."
            : $"{Cantidad(total)} de la selección actual. Elija un grupo para filtrar la tabla.", aplicar);
        return ventana.ShowDialog(padre) == DialogResult.OK ? tabla.CurrentRow?.Tag as Categoria : null;
    }

    internal static DialogResult PaginaMensual(Form padre, Categoria grupo, long pagina, List<string[]> datos)
    {
        using var ventana = VentanaAuxiliar("Comparación mensual · " + grupo.Valor, 960, 550);
        var tabla = Tabla("Movimientos del corte");
        foreach (var nombre in Movimiento.Columnas)
        {
            int i = tabla.Columns.Add(nombre, nombre);
            tabla.Columns[i].Width = i == 3 ? 220 : 150;
        }
        tabla.Columns[1].Width = 75;
        tabla.Columns[2].DisplayIndex = 0;
        tabla.Columns[2].Frozen = true;
        tabla.DefaultCellStyle.WrapMode = DataGridViewTriState.True;
        foreach (var fila in datos) tabla.Rows.Add(fila);
        var atras = Accion("Anterior", DialogResult.Retry);
        var siguiente = Accion("Siguiente", DialogResult.Yes);
        var excel = Accion("Excel del grupo", DialogResult.OK);
        atras.Enabled = pagina > 0;
        siguiente.Enabled = (pagina + 1) * Cruce.PorPagina < grupo.Filas;
        Preparar(ventana, tabla, $"{grupo.Valor} · {Cantidad(grupo.Filas)} · Página {pagina + 1:N0} de {(grupo.Filas - 1) / Cruce.PorPagina + 1:N0}",
            atras, siguiente, excel);
        return ventana.ShowDialog(padre);
    }
}
