namespace CoosaludPiloto;

internal static class Estilo
{
    internal const int Minimo = 9, Normal = 10, Maximo = 14;
    internal static int Puntos { get; private set; } = Normal;
    internal static bool Oscuro { get; private set; }
    private static readonly Dictionary<(int, FontStyle), Font> fuentes = [];
    private static event Action? Cambio;
    private static readonly string Archivo = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), "Coosalud", "Piloto", "vista.ini");

    internal static void CargarVista()
    {
        try
        {
            if (File.ReadAllLines(Archivo) is [var tema, var letra] && int.TryParse(letra, out int puntos)
                && puntos is >= Minimo and <= Maximo)
            {
                Oscuro = tema == "oscuro";
                Puntos = puntos;
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
    }

    internal static void CambiarVista(bool oscuro, int puntos, bool guardar = true)
    {
        Oscuro = oscuro;
        Puntos = Math.Clamp(puntos, Minimo, Maximo);
        Cambio?.Invoke();
        if (!guardar) return;
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Archivo)!);
            File.WriteAllLines(Archivo, [Oscuro ? "oscuro" : "claro", Puntos.ToString()]);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Un perfil de solo lectura permite cambiar la vista durante la sesión.
        }
    }

    internal static void AlCambiarVista(Control control, Action aplicar)
    {
        aplicar();
        Cambio += aplicar;
        control.Disposed += (_, _) => Cambio -= aplicar;
    }

    // Las variantes de fuente se comparten durante la vida de la aplicación.
    internal static Font Fuente(int basePuntos = Normal, FontStyle estilo = FontStyle.Regular)
    {
        int puntos = basePuntos + Puntos - Normal;
        if (!fuentes.TryGetValue((puntos, estilo), out var fuente))
            fuentes[(puntos, estilo)] = fuente = new Font("Segoe UI", puntos, estilo);
        return fuente;
    }

    private static Color ColorVista(int claro, int oscuro, Color contraste) =>
        SystemInformation.HighContrast ? contraste : Color.FromArgb(unchecked((int)0xFF000000) | (Oscuro ? oscuro : claro));
    private static Color Texto(int claro, int oscuro) => ColorVista(claro, oscuro, SystemColors.WindowText);
    private static Color Superficie(int claro, int oscuro) => ColorVista(claro, oscuro, SystemColors.Window);

    internal static Color Tinta => Texto(0x153444, 0xEDF5F8);
    internal static Color Secundario => Texto(0x465F6C, 0xB6CAD4);
    internal static Color Verde => Texto(0x00645B, 0x75E5CE);
    internal static Color Alerta => Texto(0xA02D27, 0xFFB6AF);
    internal static Color Pendiente => Texto(0x805000, 0xFFDA87);
    internal static Color Fondo => Superficie(0xEFF4F6, 0x0E1821);
    internal static Color Papel => Superficie(0xFFFFFF, 0x192833);
    internal static Color Menta => Superficie(0xDCF5EE, 0x143F3B);
    internal static Color Coral => Superficie(0xFDEAE7, 0x502930);
    internal static Color Ambar => Superficie(0xFFF2D1, 0x473719);
    internal static Color AzulClaro => Superficie(0xE1ECF3, 0x283E50);
    internal static Color Cabecera => Superficie(0x153444, 0x102331);
    internal static Color Marca => Texto(0x9EE3D7, 0x75E5CE);
    internal static Color Blanco => Texto(0xFFFFFF, 0xFFFFFF);
    internal static Color Borde => Texto(0xB9CBD1, 0x47616E);

    internal static void Entrada(TextBox campo)
    {
        campo.BackColor = Fondo;
        campo.ForeColor = Tinta;
        campo.BorderStyle = BorderStyle.FixedSingle;
    }

    internal static void Preparar(Control raiz)
    {
        raiz.Font = Fuente();
        raiz.BackColor = Fondo;
        raiz.ForeColor = Tinta;
        foreach (Control control in raiz.Controls) PrepararHijo(control);
        AlCambiarVista(raiz, () =>
        {
            raiz.Font = Fuente();
            raiz.BackColor = Fondo;
            raiz.ForeColor = Tinta;
        });
    }

    private static void PrepararHijo(Control control)
    {
        switch (control)
        {
            case Button boton:
                PrepararBoton(boton, boton.Text is "Ejecutar cruce" or "Buscar afiliado" or "Buscar" or "Aplicar filtro" or "Continuar");
                return;
            case DataGridView tabla:
                tabla.EnableHeadersVisualStyles = false;
                tabla.BorderStyle = BorderStyle.None;
                tabla.CellBorderStyle = DataGridViewCellBorderStyle.SingleHorizontal;
                tabla.ColumnHeadersBorderStyle = DataGridViewHeaderBorderStyle.None;
                tabla.ColumnHeadersDefaultCellStyle.Padding = new Padding(5);
                tabla.DefaultCellStyle.Padding = new Padding(4);
                AlCambiarVista(tabla, () =>
                {
                    tabla.BackgroundColor = tabla.DefaultCellStyle.BackColor = Papel;
                    tabla.GridColor = Borde;
                    tabla.ColumnHeadersDefaultCellStyle.BackColor = tabla.ColumnHeadersDefaultCellStyle.SelectionBackColor = AzulClaro;
                    tabla.ColumnHeadersDefaultCellStyle.SelectionForeColor = Tinta;
                    tabla.ColumnHeadersDefaultCellStyle.ForeColor = tabla.DefaultCellStyle.ForeColor = Tinta;
                    tabla.AlternatingRowsDefaultCellStyle.BackColor = Fondo;
                    tabla.DefaultCellStyle.SelectionBackColor = SystemInformation.HighContrast ? SystemColors.Highlight : Verde;
                    tabla.DefaultCellStyle.SelectionForeColor = SystemInformation.HighContrast ? SystemColors.HighlightText : Papel;
                });
                return;
            case LinkLabel enlace:
                AlCambiarVista(enlace, () => { enlace.LinkColor = Verde; enlace.ActiveLinkColor = Tinta; });
                break;
            case TextBox campo:
                AlCambiarVista(campo, () => Entrada(campo));
                break;
            case ComboBox or ListBox:
                AlCambiarVista(control, () => { control.BackColor = Papel; control.ForeColor = Tinta; });
                break;
            case TabPage or GroupBox:
                AlCambiarVista(control, () => { control.BackColor = Papel; control.ForeColor = Tinta; });
                break;
        }
        foreach (Control hijo in control.Controls) PrepararHijo(hijo);
    }

    private static void PrepararBoton(Button boton, bool principal)
    {
        boton.AutoSizeMode = AutoSizeMode.GrowAndShrink;
        boton.Padding = new Padding(8, 3, 8, 3);
        AlCambiarVista(boton, () =>
        {
            if (SystemInformation.HighContrast) return;
            boton.FlatStyle = FlatStyle.Flat;
            boton.BackColor = principal ? Verde : Papel;
            boton.ForeColor = principal ? Papel : Verde;
            boton.FlatAppearance.BorderColor = principal ? Verde : Texto(0x6F9196, 0x7498A7);
            boton.FlatAppearance.MouseOverBackColor = principal ? Texto(0x004E49, 0x9AF3DF) : Menta;
            boton.FlatAppearance.MouseDownBackColor = principal ? Tinta : AzulClaro;
        });
        // Mantener legibles los botones desactivados en ambos temas.
        boton.Paint += (_, e) =>
        {
            if (boton.Enabled || SystemInformation.HighContrast) return;
            e.Graphics.Clear(Oscuro ? AzulClaro : Fondo);
            ControlPaint.DrawBorder(e.Graphics, boton.ClientRectangle, Borde, ButtonBorderStyle.Solid);
            TextRenderer.DrawText(e.Graphics, boton.Text, boton.Font, boton.ClientRectangle, Secundario,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.HidePrefix);
        };
    }

    internal static FlowLayoutPanel Barra()
    {
        var tema = new Button { AutoSize = true, Enabled = !SystemInformation.HighContrast };
        var menos = new Button { Text = "A−", AccessibleName = "Reducir letra", AutoSize = true };
        var mas = new Button { Text = "A+", AccessibleName = "Aumentar letra", AutoSize = true };
        var puntos = new Label { AutoSize = true, Anchor = AnchorStyles.Left };
        var barra = Ventana.Fila(tema, menos, puntos, mas);
        barra.Margin = Padding.Empty;
        tema.Click += (_, _) => CambiarVista(!Oscuro, Puntos);
        menos.Click += (_, _) => CambiarVista(Oscuro, Puntos - 1);
        mas.Click += (_, _) => CambiarVista(Oscuro, Puntos + 1);
        AlCambiarVista(barra, () =>
        {
            tema.Text = !tema.Enabled ? "Alto contraste" : Oscuro ? "Modo claro" : "Modo oscuro";
            puntos.Text = $"{Puntos} pt";
            menos.Enabled = Puntos > Minimo;
            mas.Enabled = Puntos < Maximo;
        });
        return barra;
    }

    internal static void AjustarArea(Form ventana)
    {
        if (ventana.WindowState != FormWindowState.Normal) return;
        var area = Screen.FromControl(ventana).WorkingArea;
        var minimo = ventana.MinimumSize;
        if (minimo.Width > area.Width || minimo.Height > area.Height)
            ventana.MinimumSize = new Size(Math.Min(minimo.Width, area.Width), Math.Min(minimo.Height, area.Height));
        ventana.MinimumSize = new Size(Math.Min(area.Width, ventana.MinimumSize.Width), Math.Min(area.Height, ventana.MinimumSize.Height));
        int ancho = Math.Min(ventana.Width, area.Width);
        int alto = Math.Min(ventana.Height, area.Height);
        ventana.Bounds = new Rectangle(Math.Clamp(ventana.Left, area.Left, area.Right - ancho),
            Math.Clamp(ventana.Top, area.Top, area.Bottom - alto), ancho, alto);
    }
}
