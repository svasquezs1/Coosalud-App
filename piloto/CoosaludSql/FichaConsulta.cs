using System.Windows.Forms.Automation;

namespace CoosaludPiloto;

internal sealed class FichaConsulta : Form
{
    internal FichaConsulta(ConsultaIndividual consulta)
    {
        Text = "Consulta individual de afiliados";
        StartPosition = FormStartPosition.CenterParent;
        ShowInTaskbar = false;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = Estilo.Fuente();
        ClientSize = new Size(900, 680);
        MinimumSize = new Size(430, 350);
        Shown += (_, _) => Ventana.AjustarArea(this);
        var panel = new TableLayoutPanel
        {
            Dock = DockStyle.Top, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Padding = new Padding(12), ColumnCount = 2, RowCount = 5
        };
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        for (int i = 0; i < 5; i++)
            panel.RowStyles.Add(i == 3 ? new RowStyle(SizeType.Percent, 100) : new RowStyle(SizeType.AutoSize));
        var cuerpo = new Panel { Dock = DockStyle.Fill, AutoScroll = true };
        cuerpo.Controls.Add(panel);
        cuerpo.ClientSizeChanged += (_, _) => panel.MinimumSize = new Size(0, cuerpo.ClientSize.Height);
        Controls.Add(cuerpo);
        panel.MinimumSize = new Size(0, cuerpo.ClientSize.Height);

        void AnchoCompleto(Control control, int fila)
        {
            panel.Controls.Add(control, 0, fila);
            panel.SetColumnSpan(control, 2);
        }
        var titulo = new Label
        {
            AutoSize = true, UseMnemonic = false, Text = $"Documento {consulta.Documento}",
            Font = Estilo.Fuente(15, FontStyle.Bold), ForeColor = Estilo.Verde, Margin = new Padding(3, 0, 3, 9)
        };
        AnchoCompleto(titulo, 0);
        var nacional = Fuente("Nacional", consulta.Nacional, 0);
        var bdua = Fuente("BDUA", consulta.Bdua, 1);
        var aviso = new Label
        {
            Dock = DockStyle.Top, AutoSize = true, LiveSetting = AutomationLiveSetting.Polite,
            Padding = new Padding(0, 6, 0, 6), UseMnemonic = false
        };
        AnchoCompleto(aviso, 2);
        var tabla = new DataGridView
        {
            AccessibleName = "Comparación por documento", Dock = DockStyle.Fill, ReadOnly = true,
            MinimumSize = new Size(0, 130),
            AllowUserToAddRows = false, AllowUserToDeleteRows = false, RowHeadersVisible = false,
            StandardTab = true, MultiSelect = false, SelectionMode = DataGridViewSelectionMode.FullRowSelect,
            ColumnHeadersHeightSizeMode = DataGridViewColumnHeadersHeightSizeMode.AutoSize,
            AutoSizeRowsMode = DataGridViewAutoSizeRowsMode.AllCells,
            AutoSizeColumnsMode = DataGridViewAutoSizeColumnsMode.Fill
        };
        foreach (var nombre in new[] { "Dato", "Nacional", "BDUA" })
        {
            var columna = tabla.Columns[tabla.Columns.Add(nombre, nombre)];
            columna.MinimumWidth = 150;
            columna.SortMode = DataGridViewColumnSortMode.NotSortable;
        }
        tabla.Columns[0].AutoSizeMode = DataGridViewAutoSizeColumnMode.None;
        tabla.Columns[0].Width = 205;
        tabla.Columns[0].Frozen = true;
        tabla.DefaultCellStyle.WrapMode = DataGridViewTriState.True;
        AnchoCompleto(tabla, 3);
        var cerrar = new Button { AutoSize = true, Text = "Cerrar", Anchor = AnchorStyles.Right, DialogResult = DialogResult.Cancel };
        AnchoCompleto(cerrar, 4);
        CancelButton = cerrar;
        Estilo.Preparar(this);
        nacional.SelectedIndexChanged += (_, _) => Mostrar();
        bdua.SelectedIndexChanged += (_, _) => Mostrar();
        Mostrar();

        ComboBox Fuente(string nombre, Coincidencias datos, int columna)
        {
            var grupo = new TableLayoutPanel
            {
                AutoSize = true, Dock = DockStyle.Fill, ColumnCount = 1, Padding = new Padding(8),
                BackColor = datos.Filas.Count == 0 ? Estilo.Ambar : Estilo.Menta
            };
            grupo.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            grupo.Controls.Add(new Label
            {
                Text = $"{nombre} · {datos.Resumen}", AutoSize = true, Font = Estilo.Fuente(11, FontStyle.Bold),
                ForeColor = datos.Filas.Count == 0 ? Estilo.Pendiente : Estilo.Verde
            });
            grupo.Controls.Add(new Label { Text = datos.Tabla.ToString(), AutoSize = false, Height = Font.Height + 4,
                AutoEllipsis = true, Dock = DockStyle.Top, UseMnemonic = false });
            var lista = new ComboBox
            {
                DropDownStyle = ComboBoxStyle.DropDownList, Dock = DockStyle.Top, AccessibleName = "Registro en " + nombre,
                Visible = datos.Filas.Count > 1
            };
            for (int i = 0; i < datos.Filas.Count; i++)
            {
                var fila = datos.Filas[i];
                var descripcion = string.Join(" · ", new[] { fila[0], fila[6], fila[8], fila[9] }.Where(s => s.Length > 0));
                lista.Items.Add($"{i + 1} de {datos.Filas.Count}    {descripcion}");
            }
            if (lista.Items.Count > 0) lista.SelectedIndex = 0;
            grupo.Controls.Add(lista);
            panel.Controls.Add(grupo, columna, 1);
            return lista;
        }

        void Mostrar()
        {
            var n = consulta.Nacional.Filas.ElementAtOrDefault(nacional.SelectedIndex);
            var b = consulta.Bdua.Filas.ElementAtOrDefault(bdua.SelectedIndex);
            bool distintos = n != null && b != null && n[0].Length > 0 && b[0].Length > 0 &&
                !string.Equals(n[0], b[0], StringComparison.OrdinalIgnoreCase);
            aviso.ForeColor = distintos ? Estilo.Alerta : Estilo.Secundario;
            aviso.Text = (n, b) switch
            {
                (null, null) => "El número no aparece en ninguna de las dos tablas.",
                (null, _) => "El número solo aparece en BDUA.",
                (_, null) => "El número solo aparece en la tabla nacional.",
                _ when distintos => "Los tipos de documento son diferentes. Verifique si los registros corresponden a la misma persona.",
                _ => "Búsqueda solo por número. Verifique el tipo de documento y los datos de cada registro."
            };
            if (aviso.IsHandleCreated) aviso.AccessibilityObject.RaiseLiveRegionChanged();
            tabla.Rows.Clear();
            for (int i = 0; i < ConsultaIndividual.Campos.Length; i++)
            {
                string Valor(string[]? fila) => fila == null ? "—" : fila[i].Length == 0 ? "Sin dato" : fila[i];
                if (i > 1 && string.IsNullOrEmpty(n?[i]) && string.IsNullOrEmpty(b?[i])) continue;
                tabla.Rows.Add(ConsultaIndividual.Campos[i].Etiqueta, Valor(n), Valor(b));
            }
            tabla.ClearSelection();
        }
    }
}
