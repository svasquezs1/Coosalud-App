using System.Security.Principal;
using System.Text.Json;

namespace CoosaludPiloto;

internal sealed record ServidorSql(string Nombre, string Servidor, string[]? GruposWindows)
{
    public override string ToString() => Nombre;

    internal static async Task<ServidorSql[]> Cargar(string ruta, CancellationToken ct)
    {
        await using var archivo = File.OpenRead(ruta);
        var lista = await JsonSerializer.DeserializeAsync<ServidorSql[]>(archivo,
            new JsonSerializerOptions { PropertyNameCaseInsensitive = true }, ct);
        if (lista == null || lista.Any(s => s == null
            || string.IsNullOrWhiteSpace(s.Nombre) || string.IsNullOrWhiteSpace(s.Servidor)
            || s.GruposWindows?.Any(string.IsNullOrWhiteSpace) == true))
            throw new InvalidDataException("El catálogo requiere Nombre y Servidor en cada entrada. Los grupos vacíos no son válidos.");

        using var identidad = WindowsIdentity.GetCurrent();
        var usuario = new WindowsPrincipal(identidad);
        return lista.Where(s => s.GruposWindows == null || s.GruposWindows.Length == 0 || s.GruposWindows.Any(usuario.IsInRole))
            .DistinctBy(s => s.Servidor.Trim(), StringComparer.OrdinalIgnoreCase)
            .OrderBy(s => s.Nombre, StringComparer.CurrentCultureIgnoreCase).ToArray();
    }
}
