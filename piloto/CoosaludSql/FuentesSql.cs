namespace CoosaludPiloto;

internal sealed class FuentesSql : UserControl
{
    internal readonly TextBox Servidor = new() { Text = Environment.GetEnvironmentVariable("CRUCE_SQL_SERVIDOR") ?? "", PlaceholderText = "Servidor SQL de la sucursal" };
    private readonly ComboBox servidores = new() { DropDownStyle = ComboBoxStyle.DropDownList, Visible = false };
    private readonly Label origen = new() { AutoSize = true };
    private readonly Label revision = new() { AutoSize = true };
    internal readonly ComboBox BaseSql = Lista(), Nacional = Lista(), Bdua = Lista();
    internal readonly ComboBox Anterior = Lista();
    internal Tabla? CorteAnterior => Anterior.SelectedItem as Tabla;
    internal readonly Button Validar = new() { Text = "Validar servidor", AutoSize = true };
    internal readonly Button Listar = new() { Text = "Listar tablas", AutoSize = true };
    internal readonly TextBox Documento = new()
    {
        MaxLength = 128, PlaceholderText = "Número completo, incluidos los ceros iniciales"
    };
    internal readonly Button Consultar = new() { Text = "Buscar afiliado", AutoSize = true };
    internal readonly Button Ejecutar = new() { Text = "Ejecutar cruce", AutoSize = true, Padding = new Padding(6, 2, 6, 2) };
    internal readonly Label Resumen = new() { AutoSize = true };
    internal bool DosTablas => Nacional.SelectedItem is Tabla && Bdua.SelectedItem is Tabla
        && !Equals(Nacional.SelectedItem, Bdua.SelectedItem);
    internal bool SeleccionCompleta => DosTablas
        && (CorteAnterior == null || (!Equals(CorteAnterior, Nacional.SelectedItem) && !Equals(CorteAnterior, Bdua.SelectedItem)));
    private bool columnasValidas, consultable;

    internal FuentesSql()
    {
        Dock = DockStyle.Fill;
        AutoScroll = true;
        var panel = new TableLayoutPanel { AutoSize = true, Dock = DockStyle.Top, Padding = new Padding(12), ColumnCount = 1 };
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        Controls.Add(panel);

        var cabecera = new TableLayoutPanel
        {
            AutoSize = true, Dock = DockStyle.Top, Padding = new Padding(16, 12, 16, 12), ColumnCount = 1
        };
        cabecera.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        var marca = new Label { Text = "COOSALUD   /   ASEGURAMIENTO ANTIOQUIA", AutoSize = true };
        var titulo = new Label { Text = "Cruce mensual de afiliados", AutoSize = true };
        cabecera.Controls.Add(marca);
        cabecera.Controls.Add(titulo);
        Estilo.AlCambiarVista(cabecera, () =>
        {
            cabecera.BackColor = Estilo.Cabecera;
            marca.Font = Estilo.Fuente(9, FontStyle.Bold);
            marca.ForeColor = Estilo.Marca;
            titulo.Font = Estilo.Fuente(17, FontStyle.Bold);
            titulo.ForeColor = Estilo.Blanco;
        });
        panel.Controls.Add(cabecera);

        void Seccion(string nombre)
        {
            var etiqueta = new Label { Text = nombre, AutoSize = true, Margin = new Padding(3, 16, 3, 2) };
            Estilo.AlCambiarVista(etiqueta, () =>
            {
                etiqueta.Font = Estilo.Fuente(12, FontStyle.Bold);
                etiqueta.ForeColor = Estilo.Verde;
            });
            panel.Controls.Add(etiqueta);
        }
        void Campo(string nombre, string etiqueta, Control control, Button? accion = null)
        {
            control.AccessibleName = nombre;
            panel.Controls.Add(new Label { Text = etiqueta, AutoSize = true, Margin = new Padding(3, 8, 3, 2) });
            if (accion == null)
            {
                control.Dock = DockStyle.Top;
                panel.Controls.Add(control);
                return;
            }
            var fila = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 2, Margin = Padding.Empty };
            fila.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            fila.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            control.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            fila.Controls.Add(control, 0, 0);
            if (control == Servidor)
            {
                servidores.AccessibleName = "Servidor del catálogo de TI";
                servidores.Anchor = AnchorStyles.Left | AnchorStyles.Right;
                fila.Controls.Add(servidores, 0, 1);
                fila.SetRowSpan(accion, 2);
            }
            accion.MinimumSize = new Size(160, 0);
            fila.Controls.Add(accion, 1, 0);
            panel.Controls.Add(fila);
        }

        Seccion("1. Conexión a SQL Server");
        Campo("Servidor", "&Servidor", Servidor, Validar);
        servidores.SelectedIndexChanged += (_, _) =>
            Servidor.Text = servidores.SelectedItem is ServidorSql entrada ? entrada.Servidor.Trim() : "";
        Campo("Base de datos", "&Base de datos", BaseSql, Listar);
        Seccion("2. Tablas del corte");
        Campo("Tabla nacional", "Tabla &nacional", Nacional);
        Campo("Tabla BDUA", "Tabla BDU&A", Bdua);
        Seccion("Consulta individual");
        Campo("Documento de consulta individual", "Número de &documento en Nacional y BDUA", Documento, Consultar);
        Documento.TextChanged += (_, _) => ActualizarConsulta();
        Documento.KeyDown += (_, e) =>
        {
            if (e.KeyCode != Keys.Enter) return;
            e.SuppressKeyPress = true;
            Consultar.PerformClick();
        };

        Seccion("Cruce mensual");
        Campo("Corte nacional anterior", "Corte nacional anterior (opcional, para comparar meses)", Anterior);
        panel.Controls.Add(origen);
        panel.Controls.Add(revision);
        Ejecutar.Margin = new Padding(3, 12, 3, 6);
        panel.Controls.Add(Ejecutar);
        panel.Controls.Add(Resumen);
        panel.SizeChanged += (_, _) => Resumen.MaximumSize = origen.MaximumSize = revision.MaximumSize =
            new Size(Math.Max(1, panel.ClientSize.Width - panel.Padding.Horizontal - 10), 0);
    }

    internal void Actualizar(bool libre)
    {
        Servidor.Enabled = libre;
        servidores.Enabled = libre;
        Validar.Enabled = libre && Servidor.Text.Trim().Length > 0;
        BaseSql.Enabled = libre && BaseSql.Items.Count > 0;
        Listar.Enabled = libre && BaseSql.SelectedItem is string;
        Nacional.Enabled = libre && Nacional.Items.Count > 0;
        Anterior.Enabled = libre && Anterior.Items.Count > 1;
        Bdua.Enabled = libre && Bdua.Items.Count > 0;
        Documento.Enabled = libre && DosTablas && consultable;
        ActualizarConsulta();
        Ejecutar.Enabled = libre && SeleccionCompleta && columnasValidas;
    }

    private void ActualizarConsulta() =>
        Consultar.Enabled = Documento.Enabled && !string.IsNullOrWhiteSpace(Documento.Text);

    internal void LimpiarDocumento()
    {
        Documento.Clear();
        Documento.ClearUndo();
    }

    internal void SeleccionPendiente()
    {
        LimpiarDocumento();
        consultable = columnasValidas = false;
        origen.Text = SeleccionCompleta ? $"Base: {BaseSql.SelectedItem} · Nacional: {Nacional.SelectedItem} · BDUA: {Bdua.SelectedItem}" : "";
        revision.Text = SeleccionCompleta ? "Pendiente de validar las columnas."
            : Nacional.SelectedItem != null && Bdua.SelectedItem != null ? "Elija tablas distintas para cada fuente." : "";
    }

    internal void MostrarValidacion(string[] faltantes, bool afiliado, bool puedeConsultar)
    {
        consultable = puedeConsultar;
        if (!SeleccionCompleta) return;
        columnasValidas = faltantes.Length == 0;
        revision.Text = columnasValidas ? afiliado ? "Fuentes listas para cruzar por documento y AFL_ID_BDUA."
            : "Fuentes listas para cruzar por documento. AFL_ID_BDUA no está disponible."
            : $"Faltan columnas para el cruce mensual · {string.Join(" · ", faltantes)}";
        if (!consultable) revision.Text += " La consulta requiere NUMERO_IDENTIFICACION en ambas tablas.";
    }

    internal void MostrarCatalogo(ServidorSql[] lista)
    {
        if (lista.Length == 0) return;
        string configurado = Servidor.Text.Trim();
        servidores.Items.AddRange(lista);
        Servidor.Visible = false;
        servidores.Visible = true;
        int preferido = Array.FindIndex(lista, s => s.Servidor.Trim().Equals(configurado, StringComparison.OrdinalIgnoreCase));
        servidores.SelectedIndex = preferido >= 0 ? preferido : lista.Length == 1 ? 0 : -1;
        if (servidores.SelectedIndex < 0) Servidor.Clear();
    }

    private static ComboBox Lista() => new() { DropDownStyle = ComboBoxStyle.DropDownList };
}
