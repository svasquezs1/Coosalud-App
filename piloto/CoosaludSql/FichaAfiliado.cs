namespace CoosaludPiloto;

internal sealed class FichaAfiliado : Form
{
    internal FichaAfiliado(string[] fila, Font fuente)
    {
        Text = "Ficha del afiliado";
        StartPosition = FormStartPosition.CenterParent;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        Font = fuente;
        ClientSize = new Size(860, 650);
        MinimumSize = new Size(350, 280);
        Shown += (_, _) => Ventana.AjustarArea(this);
        DpiChanged += (_, _) => BeginInvoke(() => Ventana.AjustarArea(this));
        var cuerpo = new Panel { Dock = DockStyle.Fill, AutoScroll = true };
        var campos = new TableLayoutPanel { Dock = DockStyle.Top, AutoSize = true, ColumnCount = 2, Padding = new Padding(10) };
        campos.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        campos.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        cuerpo.Controls.Add(campos);
        var cerrar = new Button { Text = "&Cerrar", AutoSize = true, DialogResult = DialogResult.Cancel };
        CancelButton = cerrar;
        Controls.Add(cuerpo);
        Controls.Add(Ventana.Fila(cerrar));
        cerrar.Parent!.Dock = DockStyle.Bottom;

        Grupo("Identificación", ("Tipo", 0), ("Documento", 1), ("Primer nombre", 12), ("Segundo nombre", 13),
            ("Primer apellido", 10), ("Segundo apellido", 11), ("Sexo", 14), ("Fecha de nacimiento", 15));
        Grupo("Afiliación", ("Estado nacional", 2), ("Régimen", 3), ("IPS asignada", 6),
            ("Fecha de afiliación", Array.IndexOf(Cruce.Columnas, Cruce.FechaAfiliacion)),
            ("Fecha fin de afiliación", Array.IndexOf(Cruce.Columnas, Cruce.FechaFinAfiliacion)));
        Grupo("Ubicación", ("DIVIPOLA", 16), ("Departamento", 17), ("Ciudad", 18),
            ("Departamento de portabilidad", 4), ("Ciudad de portabilidad", 5));
        Grupo("Contacto", ("Teléfono", 19), ("Celular", 20), ("Correo electrónico", 21));
        Grupo("Cruce BDUA", ("Por tipo y número", 7), ("Por AFL_ID_BDUA", 8), ("Cruza", 9), ("Motivo", Cruce.IndiceMotivo));
        Grupo("Evidencia de las llaves", ("AFL_ID_BDUA nacional", Cruce.IndiceMotivo + 1),
            ("ID en BDUA por documento", Cruce.IndiceMotivo + 2), ("Documento en BDUA por ID", Cruce.IndiceMotivo + 3),
            ("Alerta de llaves", Cruce.IndiceMotivo + 4));
        void Distribuir()
        {
            int span = cuerpo.ClientSize.Width < LogicalToDeviceUnits(700) ? 2 : 1;
            campos.SuspendLayout();
            foreach (Control grupo in campos.Controls) campos.SetColumnSpan(grupo, span);
            campos.ResumeLayout(true);
        }
        cuerpo.ClientSizeChanged += (_, _) => Distribuir();
        Estilo.Preparar(this);
        Distribuir();

        void Grupo(string titulo, params (string Etiqueta, int Indice)[] datos)
        {
            var grupo = new GroupBox { Text = titulo, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Top };
            var tabla = new TableLayoutPanel { AutoSize = true, Dock = DockStyle.Top, ColumnCount = 2, Padding = new Padding(6) };
            tabla.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 43));
            tabla.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 57));
            foreach (var (etiqueta, indice) in datos)
            {
                tabla.Controls.Add(new Label { Text = etiqueta, AutoSize = true, Anchor = AnchorStyles.Left });
                var valor = new TextBox
                {
                    AccessibleName = etiqueta, ReadOnly = true, Dock = DockStyle.Top, Multiline = true,
                    Text = string.IsNullOrWhiteSpace(fila[indice]) ? "Sin dato" : fila[indice]
                };
                valor.SizeChanged += (_, _) =>
                {
                    int alto = TextRenderer.MeasureText(valor.Text, valor.Font, new Size(Math.Max(30, valor.ClientSize.Width - 6), int.MaxValue),
                        TextFormatFlags.WordBreak | TextFormatFlags.TextBoxControl | TextFormatFlags.NoPrefix).Height;
                    valor.Height = Math.Clamp(alto, valor.Font.Height, 5 * valor.Font.Height) + 8;
                };
                tabla.Controls.Add(valor);
            }
            grupo.Controls.Add(tabla);
            campos.Controls.Add(grupo);
        }
    }
}
