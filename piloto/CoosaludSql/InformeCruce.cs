using System.Globalization;
using System.IO.Compression;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using Microsoft.Data.SqlClient;

namespace CoosaludPiloto;

internal sealed record Corte(string Base, Tabla Nacional, Tabla Bdua, Tabla? Anterior = null)
{
    public override string ToString() =>
        $"Base: {Base} · Nacional: {Nacional} · BDUA: {Bdua}" + (Anterior == null ? "" : $" · Anterior: {Anterior}");
}

internal static class InformeCruce
{
    private const string Hoja = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private const string Documento = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private const string Paquete = "http://schemas.openxmlformats.org/package/2006/relationships";
    private const string Tipos = "http://schemas.openxmlformats.org/package/2006/content-types";
    private const int LimiteFilas = 1_048_576;
    private static readonly Regex EscapeExcel = new(@"_x[0-9a-fA-F]{4}_|[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]", RegexOptions.CultureInvariant);

    internal static Task Exportar(SqlConnection cn, string destino, Corte corte, Conteos conteos, CancellationToken ct, int[]? indices = null) =>
        Exportar(destino, corte, conteos, (filtro, recibir) => Cruce.Leer(cn, null, filtro, recibir, ct), ct, indices);

    internal static async Task Exportar(string destino, Corte corte, Conteos conteos,
        Func<FiltroCruce, Func<string[], Task>, Task> leer, CancellationToken ct, int[]? indices = null)
    {
        indices ??= Enumerable.Range(0, Cruce.Columnas.Length).ToArray();
        string temporal = destino + "." + Guid.NewGuid().ToString("N") + ".tmp";
        var nombres = new List<string>();
        try
        {
            using (var zip = ZipFile.Open(temporal, ZipArchiveMode.Create))
            {
                using (var xml = AbrirHoja(zip, nombres, "Resumen", [32, 96], ["Indicador", "Valor"]))
                {
                    Fila(xml, ["Base de datos", corte.Base]);
                    Fila(xml, ["Tabla nacional", corte.Nacional.ToString()]);
                    Fila(xml, ["Tabla BDUA", corte.Bdua.ToString()]);
                    Fila(xml, ["Departamentos", Cruce.Departamentos.Replace("'", "").Replace(",", ", ")]);
                    Fila(xml, ["Estados vigentes", Cruce.Estados.Replace("'", "").Replace(",", ", ")]);
                    Fila(xml, ["Prioridad de depuración", "Portabilidad hacia la zona, seguida de IPS y datos del registro"]);
                    Fila(xml, ["Filas recibidas", conteos.Recibidas]);
                    Fila(xml, ["Filas en alcance", conteos.EnAlcance]);
                    Fila(xml, ["Duplicados descartados", conteos.Duplicados]);
                    Fila(xml, ["Base depurada", conteos.Total]);
                    Fila(xml, ["Cruzan", conteos.Cruzan]);
                    Fila(xml, ["Sin coincidencia", conteos.SinCoincidencia]);
                    Fila(xml, ["Sin llave utilizable", conteos.SinLlave]);
                    Fila(xml, ["Por verificar por llaves", conteos.PorVerificar]);
                    Fila(xml, ["Documento con varios ID", NumeroODisponibilidad(conteos.Afiliado.HasValue ? conteos.DocumentoMultiple : null)]);
                    Fila(xml, ["ID con varios documentos", NumeroODisponibilidad(conteos.Afiliado.HasValue ? conteos.IdMultiple : null)]);
                    Fila(xml, ["Lectura de Por verificar", "Estos casos ya están incluidos en Cruzan."]);
                    Fila(xml, ["Coinciden por documento", conteos.Documento]);
                    Fila(xml, ["Coinciden por AFL_ID_BDUA", NumeroODisponibilidad(conteos.Afiliado)]);
                    Fila(xml, [conteos.Afiliado.HasValue ? "Solo por documento" : "Por documento", conteos.Filas(FiltroCruce.SoloDocumento)]);
                    Fila(xml, ["Solo por AFL_ID_BDUA", NumeroODisponibilidad(conteos.Afiliado.HasValue ? conteos.Adicionales : null)]);
                    Fila(xml, ["Por ambas llaves", NumeroODisponibilidad(conteos.Ambas)]);
                }

                await Detalle("Sin coincidencia", FiltroCruce.SinCoincidencia);
                await Detalle("Por verificar", FiltroCruce.PorVerificar);
                await Detalle("Detalle", FiltroCruce.Todos);
                EscribirPaquete(zip, nombres);

                async Task Detalle(string nombre, FiltroCruce filtro)
                {
                    int parte = 1;
                    int fila = 1;
                    XmlWriter xml = NuevaHoja(nombre);
                    try
                    {
                        await leer(filtro, campos =>
                        {
                            ct.ThrowIfCancellationRequested();
                            if (fila == LimiteFilas)
                            {
                                xml.Dispose();
                                xml = NuevaHoja($"{nombre} {++parte}");
                                fila = 1;
                            }
                            Fila(xml, indices.Select(i => campos[i]).ToArray());
                            fila++;
                            return Task.CompletedTask;
                        });
                    }
                    finally { xml.Dispose(); }
                }

                XmlWriter NuevaHoja(string nombre) => AbrirDetalle(zip, nombres, nombre, Cruce.Columnas, indices);
            }
            ct.ThrowIfCancellationRequested();
            File.Move(temporal, destino, true);
        }
        finally { File.Delete(temporal); }
    }

    private static XmlWriter AbrirDetalle(ZipArchive zip, List<string> nombres, string nombre, string[] columnas, int[] indices)
    {
        var titulos = indices.Select(i => columnas[i]).ToArray();
        return AbrirHoja(zip, nombres, nombre, titulos.Select(t => t switch
        {
            "Motivo" or "Cambios" or "Alerta de llaves BDUA" => 56,
            "CORREO_ELECTRONICO" or "IPS asignada" => 38,
            _ => Math.Max(22, t.Length + 4)
        }).ToArray(), titulos);
    }

    internal static async Task ExportarVista(string destino, string origen, string[] columnas, int[] indices,
        long total, Func<Func<string[], Task>, Task> leer, CancellationToken ct)
    {
        string temporal = destino + "." + Guid.NewGuid().ToString("N") + ".tmp";
        var nombres = new List<string>();
        try
        {
            using (var zip = ZipFile.Open(temporal, ZipArchiveMode.Create))
            {
                using (var resumen = AbrirHoja(zip, nombres, "Resumen", [32, 96], ["Indicador", "Valor"]))
                {
                    Fila(resumen, ["Origen", origen]);
                    Fila(resumen, ["Filas seleccionadas", total]);
                }
                int parte = 1, fila = 1;
                long escritas = 0;
                var xml = AbrirDetalle(zip, nombres, "Detalle", columnas, indices);
                try
                {
                    await leer(datos =>
                    {
                        ct.ThrowIfCancellationRequested();
                        if (fila == LimiteFilas)
                        {
                            xml.Dispose();
                            xml = AbrirDetalle(zip, nombres, $"Detalle {++parte}", columnas, indices);
                            fila = 1;
                        }
                        Fila(xml, indices.Select(i => datos[i]).ToArray());
                        fila++;
                        escritas++;
                        return Task.CompletedTask;
                    });
                }
                finally { xml.Dispose(); }
                if (escritas != total) throw new InvalidOperationException("No se exportaron todas las filas de la selección.");
                EscribirPaquete(zip, nombres);
            }
            ct.ThrowIfCancellationRequested();
            File.Move(temporal, destino, true);
        }
        finally { File.Delete(temporal); }
    }

    private static object NumeroODisponibilidad(long? valor) =>
        valor is long disponible ? disponible : "No disponible en este corte";

    private static XmlWriter Abrir(ZipArchive zip, string ruta) =>
        XmlWriter.Create(zip.CreateEntry(ruta).Open(), new XmlWriterSettings { CloseOutput = true, Encoding = new UTF8Encoding(false) });

    private static XmlWriter AbrirHoja(ZipArchive zip, List<string> nombres, string nombre, int[] anchos, string[] columnas)
    {
        nombres.Add(nombre);
        var xml = Abrir(zip, $"xl/worksheets/sheet{nombres.Count}.xml");
        xml.WriteStartElement("worksheet", Hoja);
        xml.WriteStartElement("sheetViews", Hoja);
        xml.WriteStartElement("sheetView", Hoja);
        xml.WriteAttributeString("workbookViewId", "0");
        Vacio(xml, Hoja, "pane", ("ySplit", "1"), ("topLeftCell", "A2"), ("activePane", "bottomLeft"), ("state", "frozen"));
        xml.WriteEndElement();
        xml.WriteEndElement();
        xml.WriteStartElement("cols", Hoja);
        for (int i = 0; i < anchos.Length; i++)
        {
            string columna = (i + 1).ToString(CultureInfo.InvariantCulture);
            Vacio(xml, Hoja, "col", ("min", columna), ("max", columna),
                ("width", anchos[i].ToString(CultureInfo.InvariantCulture)), ("customWidth", "1"));
        }
        xml.WriteEndElement();
        xml.WriteStartElement("sheetData", Hoja);
        Fila(xml, columnas);
        return xml;
    }

    private static void Fila(XmlWriter xml, object[] campos)
    {
        xml.WriteStartElement("row", Hoja);
        foreach (var campo in campos)
        {
            xml.WriteStartElement("c", Hoja);
            if (campo is long numero)
                xml.WriteElementString("v", Hoja, numero.ToString(CultureInfo.InvariantCulture));
            else
            {
                xml.WriteAttributeString("t", "inlineStr");
                xml.WriteStartElement("is", Hoja);
                xml.WriteStartElement("t", Hoja);
                xml.WriteAttributeString("xml", "space", null, "preserve");
                xml.WriteString(EscapeExcel.Replace((string)campo, m =>
                    m.Length == 1 ? $"_x{(int)m.Value[0]:X4}_" : "_x005F_" + m.Value[1..]));
                xml.WriteEndElement();
                xml.WriteEndElement();
            }
            xml.WriteEndElement();
        }
        xml.WriteEndElement();
    }

    private static void EscribirPaquete(ZipArchive zip, List<string> nombres)
    {
        using (var xml = Abrir(zip, "[Content_Types].xml"))
        {
            xml.WriteStartElement("Types", Tipos);
            Vacio(xml, Tipos, "Default", ("Extension", "rels"), ("ContentType", "application/vnd.openxmlformats-package.relationships+xml"));
            Vacio(xml, Tipos, "Default", ("Extension", "xml"), ("ContentType", "application/xml"));
            const string libro = "application/vnd.openxmlformats-officedocument.spreadsheetml.";
            Vacio(xml, Tipos, "Override", ("PartName", "/xl/workbook.xml"), ("ContentType", libro + "sheet.main+xml"));
            for (int i = 1; i <= nombres.Count; i++)
                Vacio(xml, Tipos, "Override", ("PartName", $"/xl/worksheets/sheet{i}.xml"), ("ContentType", libro + "worksheet+xml"));
        }
        using (var xml = Abrir(zip, "_rels/.rels"))
        {
            xml.WriteStartElement("Relationships", Paquete);
            Vacio(xml, Paquete, "Relationship", ("Id", "rId1"), ("Type", Documento + "/officeDocument"), ("Target", "xl/workbook.xml"));
        }
        using (var xml = Abrir(zip, "xl/_rels/workbook.xml.rels"))
        {
            xml.WriteStartElement("Relationships", Paquete);
            for (int i = 1; i <= nombres.Count; i++)
                Vacio(xml, Paquete, "Relationship", ("Id", $"rId{i}"), ("Type", Documento + "/worksheet"), ("Target", $"worksheets/sheet{i}.xml"));
        }
        using (var xml = Abrir(zip, "xl/workbook.xml"))
        {
            xml.WriteStartElement("workbook", Hoja);
            xml.WriteStartElement("bookViews", Hoja);
            Vacio(xml, Hoja, "workbookView");
            xml.WriteEndElement();
            xml.WriteStartElement("sheets", Hoja);
            for (int i = 0; i < nombres.Count; i++)
            {
                xml.WriteStartElement("sheet", Hoja);
                xml.WriteAttributeString("name", nombres[i]);
                xml.WriteAttributeString("sheetId", (i + 1).ToString(CultureInfo.InvariantCulture));
                xml.WriteAttributeString("r", "id", Documento, $"rId{i + 1}");
                xml.WriteEndElement();
            }
        }
    }

    private static void Vacio(XmlWriter xml, string espacio, string elemento, params (string Nombre, string Valor)[] atributos)
    {
        xml.WriteStartElement(elemento, espacio);
        foreach (var (nombre, valor) in atributos) xml.WriteAttributeString(nombre, valor);
        xml.WriteEndElement();
    }
}
