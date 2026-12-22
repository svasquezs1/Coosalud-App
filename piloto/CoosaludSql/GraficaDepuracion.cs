namespace CoosaludPiloto;

internal sealed class GraficaDepuracion : TableLayoutPanel
{
    private readonly (Label Etiqueta, Panel Barra)[] etapas = new (Label, Panel)[4];
    private static readonly string[] Nombres = ["Filas recibidas", "En alcance", "Duplicados descartados", "Base depurada"];

    internal GraficaDepuracion()
    {
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        Dock = DockStyle.Top;
        AccessibleName = "Depuración respecto de las filas recibidas";
        ColumnCount = 1;
        ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        for (int fila = 0; fila < etapas.Length; fila++)
        {
            var etiqueta = new Label { AutoSize = true, Dock = DockStyle.Top };
            var barra = new Panel
            {
                Dock = DockStyle.Top, Height = 12, Margin = new Padding(3, 0, 3, 10),
                TabStop = false, AccessibleRole = AccessibleRole.Graphic
            };
            barra.Paint += (_, e) =>
            {
                int ancho = Math.Max(0, barra.ClientSize.Width - 2);
                int alto = Math.Max(0, barra.ClientSize.Height - 2);
                e.Graphics.Clear(Estilo.Fondo);
                using var borde = new Pen(Estilo.Secundario);
                using var relleno = new SolidBrush(Estilo.Verde);
                e.Graphics.DrawRectangle(borde, 0, 0, ancho + 1, alto + 1);
                if (barra.Tag is int porcentaje)
                    e.Graphics.FillRectangle(relleno, 1, 1, ancho * porcentaje / 100, alto);
            };
            barra.Resize += (_, _) => barra.Invalidate();
            etapas[fila] = (etiqueta, barra);
            Controls.Add(etiqueta, 0, fila * 2);
            Controls.Add(barra, 0, fila * 2 + 1);
        }
    }

    internal void Mostrar(Conteos conteos)
    {
        long[] numeros = [conteos.Recibidas, conteos.EnAlcance, conteos.Duplicados, conteos.Total];
        for (int i = 0; i < etapas.Length; i++)
        {
            var (etiqueta, barra) = etapas[i];
            int porcentaje = conteos.Recibidas == 0 ? 0 : (int)Math.Clamp(Math.Round(100d * numeros[i] / conteos.Recibidas), 0, 100);
            etiqueta.Text = $"{Nombres[i]}: {numeros[i]:N0} ({porcentaje}%)";
            barra.AccessibleName = $"{Nombres[i]}: {numeros[i]:N0} ({porcentaje}% de las filas recibidas)";
            barra.Tag = porcentaje;
            barra.Invalidate();
        }
    }
}
