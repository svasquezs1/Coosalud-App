namespace CoosaludPiloto;

// Solo cuentan entradas en el hilo de la aplicación, también en los diálogos modales.
// El reloj sigue avanzando aunque el equipo se suspenda o se retrase un Tick.
internal sealed class Inactividad : IMessageFilter, IDisposable
{
    internal const int Minutos = 15;
    private const long Limite = Minutos * 60_000L;
    private readonly System.Windows.Forms.Timer reloj = new() { Interval = 1000 };
    private readonly Action limpiar;
    private long? ultimaEntrada;
    private Point posicion;

    internal Inactividad(Action limpiar)
    {
        this.limpiar = limpiar;
        reloj.Tick += (_, _) => Comprobar(Environment.TickCount64);
    }

    internal void Iniciar()
    {
        posicion = Cursor.Position;
        ultimaEntrada = Environment.TickCount64;
        Application.AddMessageFilter(this);
        reloj.Start();
    }

    public bool PreFilterMessage(ref Message mensaje)
    {
        switch (mensaje.Msg)
        {
            case 0x0200: // WM_MOUSEMOVE, también se envía al cambiar la distribución.
                if (posicion == Cursor.Position) return false;
                posicion = Cursor.Position;
                break;
            case 0x0100 or 0x0104: // Tecla o combinación con Alt.
            case >= 0x0201 and <= 0x020E: // Botones y rueda.
            case 0x0246: // WM_POINTERDOWN
                break;
            default:
                return false;
        }
        return RegistrarEntrada(Environment.TickCount64);
    }

    internal bool RegistrarEntrada(long ahora)
    {
        bool vencido = Comprobar(ahora);
        ultimaEntrada = ahora;
        // No ejecutar un clic o una tecla sobre la ficha anterior al reanudar.
        return vencido;
    }

    internal bool Comprobar(long ahora)
    {
        if (ultimaEntrada is not long ultima || ahora - ultima < Limite) return false;
        ultimaEntrada = null;
        limpiar();
        return true;
    }

    public void Dispose()
    {
        Application.RemoveMessageFilter(this);
        reloj.Dispose();
    }
}
