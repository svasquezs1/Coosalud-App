using System.Diagnostics;
using System.Windows.Forms.Automation;
using Microsoft.Data.SqlClient;

namespace CoosaludPiloto;

internal sealed class Ventana : Form
{
    private readonly TabControl modulos = new() { Dock = DockStyle.Fill, AccessibleName = "Módulos del Piloto" };
    private readonly FuentesSql fuentes = new();
    private readonly ResultadosCruce resultados = new();
    private readonly ProgressBar actividad = new()
    {
        Style = ProgressBarStyle.Marquee, MarqueeAnimationSpeed = 0, Visible = false,
        AccessibleName = "Operación en curso", Anchor = AnchorStyles.Left
    };
    private readonly Button cancelar = new() { Text = "Cancelar operación", AutoSize = true };
    private readonly Label estado = new()
    {
        AutoSize = true, AccessibleRole = AccessibleRole.StatusBar, LiveSetting = AutomationLiveSetting.Polite,
        Text = "Seleccione las fuentes SQL para ejecutar el cruce."
    };
    private readonly Inactividad inactividad;
    private bool vencida;
    private readonly LinkLabel tiempos = new() { AutoSize = true, Anchor = AnchorStyles.Left, Visible = false };
    private string informeTiempos = "";
    private CancellationTokenSource? operacion;
    private SqlConnection? resultado;
    private Conteos? conteos;
    private Corte? corte;
    private FiltroCruce filtroActual;
    private BusquedaPersona busquedaActual;
    private long pagina;
    private long totalFiltrado;
    private bool cerrarAlTerminar;

    internal Ventana()
    {
        inactividad = new Inactividad(Vencer);
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "Coosalud · Piloto de cruce SQL–BDUA";
        Font = Estilo.Fuente();
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(520, 350);
        ClientSize = new Size(1140, 770);

        var panel = new TableLayoutPanel { ColumnCount = 1, RowCount = 3, Dock = DockStyle.Fill, Padding = new Padding(8) };
        panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        panel.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        panel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
        Controls.Add(panel);
        var paginaFuentes = new TabPage("Fuentes SQL");
        var paginaResultados = new TabPage("Resultados");
        paginaFuentes.Controls.Add(fuentes);
        paginaResultados.Controls.Add(resultados);
        modulos.TabPages.AddRange([paginaFuentes, paginaResultados]);
        panel.Controls.Add(modulos, 0, 0);
        panel.Controls.Add(estado, 0, 1);
        panel.Controls.Add(Fila(Estilo.Barra(), actividad, cancelar, tiempos), 0, 2);
        tiempos.Text = "Ver tiempos";
        tiempos.LinkClicked += (_, _) => Dialogos.Tiempos(this, informeTiempos);
        Estilo.Preparar(this);
        resultados.Estilizar();
        Estilo.AlCambiarVista(this, () =>
        {
            tiempos.ForeColor = Estilo.Secundario;
            modulos.DrawMode = Estilo.Oscuro && !SystemInformation.HighContrast ? TabDrawMode.OwnerDrawFixed : TabDrawMode.Normal;
            modulos.Invalidate();
        });
        modulos.DrawItem += (_, e) =>
        {
            using var fondo = new SolidBrush(e.Index == modulos.SelectedIndex ? Estilo.Verde : Estilo.Papel);
            e.Graphics.FillRectangle(fondo, e.Bounds);
            TextRenderer.DrawText(e.Graphics, modulos.TabPages[e.Index].Text, modulos.Font, e.Bounds,
                e.Index == modulos.SelectedIndex ? Estilo.Papel : Estilo.Tinta,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
            e.DrawFocusRectangle();
        };
        panel.SizeChanged += (_, _) => estado.MaximumSize = new Size(Math.Max(1, panel.ClientSize.Width - panel.Padding.Horizontal - 8), 0);
        estado.TextChanged += (_, _) =>
        {
            if (estado.IsHandleCreated) estado.AccessibilityObject.RaiseLiveRegionChanged();
        };
        Shown += async (_, _) =>
        {
            AjustarArea(this);
            inactividad.Iniciar();
            if (Environment.GetEnvironmentVariable("CRUCE_SQL_CATALOGO")?.Trim() is not { Length: > 0 } ruta) return;
            await Hacer("Cargando servidores de TI…", async ct =>
            {
                var lista = await Task.Run(() => ServidorSql.Cargar(ruta, ct), ct);
                ct.ThrowIfCancellationRequested();
                if (lista.Length == 0)
                    throw new InvalidOperationException("El catálogo de TI no ofrece servidores para esta cuenta.");
                fuentes.MostrarCatalogo(lista);
            }, "Seleccione un servidor y pulse Validar servidor");
        };
        DpiChanged += (_, _) => BeginInvoke(() => AjustarArea(this));

        fuentes.Servidor.TextChanged += (_, _) => LimpiarBases();
        fuentes.BaseSql.SelectedIndexChanged += (_, _) => LimpiarCatalogo();
        fuentes.Nacional.SelectedIndexChanged += async (_, _) => await CambiarTablas();
        fuentes.Anterior.SelectedIndexChanged += async (_, _) => await CambiarTablas();
        fuentes.Bdua.SelectedIndexChanged += async (_, _) => await CambiarTablas();
        fuentes.Validar.Click += async (_, _) => await Hacer("Validando el servidor y consultando bases…", CargarBases);
        fuentes.Listar.Click += async (_, _) => await Hacer("Buscando tablas…", Catalogo);
        fuentes.Consultar.Click += async (_, _) => await ConsultaRapida();
        fuentes.Ejecutar.Click += async (_, _) => await Hacer("Conectando a la base…", Cruzar, "Cruce completado. Consulte la pestaña Resultados");
        resultados.Atras.Click += async (_, _) => await Hacer("Leyendo página…", ct => Pagina(pagina - 1, ct));
        resultados.Adelante.Click += async (_, _) => await Hacer("Leyendo página…", ct => Pagina(pagina + 1, ct));
        resultados.Filtro.SelectedIndexChanged += async (_, _) =>
        {
            if (resultados.Filtro.SelectedIndex >= 0)
                await AplicarFiltro(resultados.FiltroElegido, busquedaActual);
        };
        resultados.Buscar.Click += async (_, _) => await AplicarFiltro(filtroActual,
            new BusquedaPersona(resultados.Documento.Text, resultados.Nombre.Text, resultados.Exacto.Checked, busquedaActual.Grupos));
        resultados.LimpiarBusqueda.Click += async (_, _) => await AplicarFiltro(filtroActual, default, limpiar: true);
        resultados.Exportar.Click += async (_, _) => await Guardar(false, FiltroCruce.Todos);
        resultados.ExportarFiltro.Click += async (_, _) => await Guardar(false, filtroActual, busquedaActual);
        resultados.ExcelFiltro.Click += async (_, _) => await Guardar(true, filtroActual, busquedaActual);
        resultados.Analizar.Click += async (_, _) => await Analizar();
        resultados.Comparar.Click += async (_, _) => await Comparar();
        resultados.Informe.Click += async (_, _) => await Guardar(true, FiltroCruce.Todos);
        cancelar.Click += (_, _) => Cancelar();
        FormClosing += (_, e) =>
        {
            if (operacion == null) return;
            e.Cancel = true;
            cerrarAlTerminar = true;
            Cancelar();
        };
        Actualizar();
    }

    internal static FlowLayoutPanel Fila(params Control[] controles)
    {
        var fila = new FlowLayoutPanel { AutoSize = true, Dock = DockStyle.Top };
        fila.Controls.AddRange(controles);
        return fila;
    }

    internal static void AjustarArea(Form ventana) => Estilo.AjustarArea(ventana);

    internal void Vencer()
    {
        vencida = true;
        fuentes.LimpiarDocumento();
        Cancelar();
        foreach (Form modal in Application.OpenForms.Cast<Form>().Where(f => f.Modal).ToArray())
            modal.Close();
        // La conexión con las tablas temporales se libera al finalizar la cancelación.
        if (operacion == null) LimpiarResultado();
        else resultados.Limpiar();
        modulos.SelectedIndex = 0;
        estado.Text = AvisoInactividad;
    }

    private const string AvisoInactividad = "Datos borrados tras 15 minutos de inactividad. Puede volver a consultar o ejecutar el cruce.";

    protected override bool ProcessCmdKey(ref Message msg, Keys keys)
    {
        if (keys == Keys.Escape && operacion != null) Cancelar();
        else if (keys == (Keys.Control | Keys.F) && modulos.SelectedIndex == 0 && fuentes.Documento.Enabled)
        {
            fuentes.Documento.Focus();
            fuentes.Documento.SelectAll();
        }
        else if (keys == (Keys.Control | Keys.F) && resultados.Buscar.Enabled)
        {
            modulos.SelectedIndex = 1;
            resultados.Documento.Focus();
            resultados.Documento.SelectAll();
        }
        else if (keys == (Keys.Control | Keys.Oemplus) || keys == (Keys.Control | Keys.Add) ||
                 keys == (Keys.Control | Keys.Shift | Keys.Oemplus)) Estilo.CambiarVista(Estilo.Oscuro, Estilo.Puntos + 1);
        else if (keys == (Keys.Control | Keys.OemMinus) || keys == (Keys.Control | Keys.Subtract))
            Estilo.CambiarVista(Estilo.Oscuro, Estilo.Puntos - 1);
        else if (keys == (Keys.Control | Keys.D0)) Estilo.CambiarVista(Estilo.Oscuro, Estilo.Normal);
        else return base.ProcessCmdKey(ref msg, keys);
        return true;
    }

    private SqlConnection Conexion(string baseDatos) => new(new SqlConnectionStringBuilder {
        DataSource = fuentes.Servidor.Text.Trim(), InitialCatalog = baseDatos, IntegratedSecurity = true,
        Encrypt = SqlConnectionEncryptOption.Mandatory, TrustServerCertificate = true,
        ApplicationIntent = ApplicationIntent.ReadOnly, Pooling = false, ConnectTimeout = 12
    }.ConnectionString);

    private void LimpiarBases()
    {
        fuentes.BaseSql.Items.Clear();
        LimpiarCatalogo();
    }

    private async Task CargarBases(CancellationToken ct)
    {
        var preferida = fuentes.BaseSql.SelectedItem as string ?? Environment.GetEnvironmentVariable("CRUCE_SQL_BASE");
        LimpiarBases();
        using var cn = Conexion("master");
        var bases = await Task.Run(async () =>
        {
            await cn.OpenAsync(ct);
            return await Cruce.Bases(cn, ct);
        }, ct);
        ct.ThrowIfCancellationRequested();
        if (bases.Count == 0)
            throw new InvalidOperationException("Conexión establecida. Su cuenta no tiene bases de usuario disponibles en este servidor.");
        fuentes.BaseSql.Items.AddRange(bases.ToArray());
        fuentes.BaseSql.SelectedItem = preferida;
        if (bases.Count == 1) fuentes.BaseSql.SelectedIndex = 0;
        fuentes.Resumen.Text = $"Servidor conectado · {bases.Count} base(s) disponible(s). Seleccione la base del corte y pulse Listar tablas.";
    }

    private void LimpiarCatalogo()
    {
        fuentes.Anterior.Items.Clear();
        fuentes.Nacional.Items.Clear();
        fuentes.Bdua.Items.Clear();
        fuentes.SeleccionPendiente();
        LimpiarResultado();
    }

    private async Task CambiarTablas()
    {
        fuentes.SeleccionPendiente();
        LimpiarResultado();
        if (operacion != null || !fuentes.DosTablas) return;

        await Hacer("Validando las columnas de las tablas…", async ct =>
        {
            using var cn = Conexion((string)fuentes.BaseSql.SelectedItem!);
            await Task.Run(() => cn.OpenAsync(ct), ct);
            await ValidarSeleccion(cn, ct);
        }, "Validación de columnas completada");
    }

    private async Task ValidarSeleccion(SqlConnection cn, CancellationToken ct)
    {
        var nacional = (Tabla)fuentes.Nacional.SelectedItem!;
        var bdua = (Tabla)fuentes.Bdua.SelectedItem!;
        var anterior = fuentes.SeleccionCompleta ? fuentes.CorteAnterior : null;
        var (faltantes, afiliado, consultable) = await Task.Run(() => Cruce.ValidarFuentes(cn, nacional, bdua, ct, anterior), ct);
        ct.ThrowIfCancellationRequested();
        fuentes.MostrarValidacion(faltantes, afiliado, consultable);
    }

    private async Task ConsultaRapida()
    {
        if (operacion != null || !fuentes.Consultar.Enabled || fuentes.BaseSql.SelectedItem is not string baseDatos
            || fuentes.Nacional.SelectedItem is not Tabla nacional || fuentes.Bdua.SelectedItem is not Tabla bdua) return;
        string documento = fuentes.Documento.Text.Trim();
        ConsultaIndividual? consulta = null;
        await Hacer("Buscando el documento en Nacional y BDUA…", async ct =>
        {
            using var cn = Conexion(baseDatos);
            var datos = await Task.Run(async () =>
            {
                await cn.OpenAsync(ct);
                return await Cruce.ConsultarDocumento(cn, nacional, bdua, documento, ct);
            }, ct);
            ct.ThrowIfCancellationRequested();
            consulta = datos;
        }, "Consulta individual completada");
        if (consulta == null || vencida || IsDisposed) return;
        using var ficha = new FichaConsulta(consulta);
        ficha.ShowDialog(this);
        if (!vencida && !IsDisposed)
        {
            fuentes.Documento.Focus();
            fuentes.Documento.SelectAll();
        }
    }

    private void LimpiarResultado()
    {
        resultado?.Dispose();
        resultado = null;
        conteos = null;
        corte = null;
        tiempos.Visible = false;
        informeTiempos = "";
        pagina = totalFiltrado = 0;
        filtroActual = FiltroCruce.Todos;
        busquedaActual = default;
        resultados.Limpiar();
        fuentes.Resumen.Text = "";
        if (operacion == null) estado.Text = "Seleccione las fuentes SQL para ejecutar el cruce.";
        Actualizar();
    }

    private void Actualizar()
    {
        bool libre = operacion == null;
        fuentes.Actualizar(libre);
        resultados.Actualizar(libre, resultado != null, pagina, totalFiltrado,
            filtroActual != FiltroCruce.Todos || !busquedaActual.Vacia);
        cancelar.Visible = !libre;
        cancelar.Enabled = operacion is { IsCancellationRequested: false };
    }

    private void Cancelar()
    {
        if (operacion is not { IsCancellationRequested: false } activa) return;
        cancelar.Enabled = false;
        estado.Text = "Cancelando operación…";
        activa.Cancel();
    }

    private async Task Hacer(string mensaje, Func<CancellationToken, Task> accion, string completado = "Listo")
    {
        if (operacion != null) return;
        vencida = false;
        using var cancelacion = new CancellationTokenSource();
        operacion = cancelacion;
        Actualizar();
        estado.Text = mensaje;
        actividad.MarqueeAnimationSpeed = 60;
        actividad.Visible = true;
        var reloj = Stopwatch.StartNew();
        try
        {
            await accion(cancelacion.Token);
            using var proceso = Process.GetCurrentProcess();
            estado.Text = $"{completado} · {reloj.Elapsed.TotalSeconds:N1} s · Pico del proceso desde apertura: {proceso.PeakWorkingSet64 / 1048576:N0} MiB";
        }
        catch (Exception) when (cancelacion.IsCancellationRequested) { estado.Text = "Operación cancelada."; }
        catch (SqlException ex) when (ex.Number == -2)
        {
            estado.Text = $"Se agotó el tiempo de espera SQL. Revise la conexión y el límite configurado ({Cruce.Espera} s para cruce y lecturas).";
        }
        catch (SqlException ex) when (ex.Number is 8152 or 2628)
        {
            estado.Text = "Hay identificadores demasiado largos. Revise las llaves de las fuentes (máximo 128 caracteres).";
        }
        catch (Exception ex) { estado.Text = $"Error: {ex.Message}"; }
        finally
        {
            actividad.Visible = false;
            actividad.MarqueeAnimationSpeed = 0;
            operacion = null;
            if (vencida)
            {
                LimpiarResultado();
                estado.Text = AvisoInactividad;
            }
            Actualizar();
            if (cerrarAlTerminar) Close();
        }
    }

    private async Task Catalogo(CancellationToken ct)
    {
        LimpiarCatalogo();
        using var cn = Conexion((string)fuentes.BaseSql.SelectedItem!);
        var (nacionales, consolidados) = await Task.Run(async () =>
        {
            await cn.OpenAsync(ct);
            return await Cruce.Catalogo(cn, ct);
        }, ct);
        ct.ThrowIfCancellationRequested();
        fuentes.Anterior.Items.Add("Sin comparación mensual");
        fuentes.Anterior.Items.AddRange(nacionales.ToArray());
        fuentes.Anterior.SelectedIndex = 0;
        fuentes.Nacional.Items.AddRange(nacionales.ToArray());
        fuentes.Bdua.Items.AddRange(consolidados.ToArray());
        if (nacionales.Count > 0) fuentes.Nacional.SelectedIndex = 0;
        fuentes.Bdua.SelectedIndex = consolidados.FindIndex(t => !t.Equals(fuentes.Nacional.SelectedItem));
        fuentes.Resumen.Text = $"Base {cn.Database} · Tablas nacionales: {nacionales.Count} · Tablas BDUA: {consolidados.Count}";
        if (nacionales.Count == 0 || consolidados.Count == 0)
            throw new InvalidOperationException("Revise la base seleccionada y los permisos de lectura de su cuenta de Windows.");
        if (fuentes.SeleccionCompleta) await ValidarSeleccion(cn, ct);
    }

    private async Task AplicarFiltro(FiltroCruce seleccion, BusquedaPersona busqueda, bool limpiar = false)
    {
        if (operacion != null || resultado is not { } conexion || conteos is not { } cifras) return;
        await Hacer("Filtrando resultados…", async ct =>
        {
            try
            {
                long total;
                List<string[]> filas;
                if (busqueda.Vacia)
                {
                    total = cifras.Filas(seleccion);
                    filas = total == 0 ? [] : await LeerPagina(conexion, 0, seleccion, ct);
                }
                else
                    (total, filas) = await Task.Run(() => Cruce.Buscar(conexion, seleccion, busqueda, ct), ct);
                ct.ThrowIfCancellationRequested();
                filtroActual = seleccion;
                busquedaActual = busqueda;
                totalFiltrado = total;
                if (limpiar)
                {
                    resultados.Documento.Clear();
                    resultados.Nombre.Clear();
                    resultados.Exacto.Checked = false;
                }
                resultados.Confirmar(busqueda);
                MostrarPagina(0, filas);
            }
            finally
            {
                resultados.SeleccionarFiltro(filtroActual);
            }
        });
    }

    private async Task Analizar()
    {
        if (resultado is not { } cn || resultados.Pendiente || resultados.Dimension.SelectedItem is not string dimension) return;
        List<Categoria>? grupos = null;
        await Hacer("Calculando distribución…", async ct =>
        {
            grupos = await Task.Run(() => Cruce.Agrupar(cn, filtroActual, busquedaActual, dimension, ct), ct);
        });
        if (grupos == null || resultado != cn || IsDisposed || vencida) return;
        if (Dialogos.Grafica(this, dimension, grupos) is not { } elegido || vencida) return;
        var criterios = busquedaActual.Grupos?.ToDictionary() ?? new Dictionary<string,string>();
        criterios[dimension] = elegido.Valor;
        await AplicarFiltro(filtroActual, busquedaActual with { Grupos = criterios });
    }

    private async Task Comparar()
    {
        if (resultado is not { } cn || corte?.Anterior == null) return;
        List<Categoria>? grupos = null;
        await Hacer("Resumiendo cambios…", async ct =>
        {
            grupos = await Task.Run(() => Cruce.ResumenMensual(cn, ct), ct);
        });
        if (grupos == null || IsDisposed || vencida || resultado != cn) return;
        while (!vencida && Dialogos.Grafica(this, "Movimiento", grupos, mensual: true) is { } grupo)
        {
            long numero = 0;
            while (!vencida && !IsDisposed && resultado == cn)
            {
                List<string[]>? filas = null;
                await Hacer("Leyendo movimientos…", async ct =>
                {
                    var paginaMes = new List<string[]>();
                    await Task.Run(() => Cruce.Movimientos(cn, grupo.Valor, numero, datos =>
                    {
                        paginaMes.Add(datos);
                        return Task.CompletedTask;
                    }, ct), ct);
                    filas = paginaMes;
                });
                if (filas == null || IsDisposed || vencida) return;
                var accion = Dialogos.PaginaMensual(this, grupo, numero, filas);
                if (accion == DialogResult.Yes) numero++;
                else if (accion == DialogResult.Retry) numero--;
                else if (accion == DialogResult.OK) await Guardar(true, FiltroCruce.Todos, mensual: grupo);
                else break;
            }
            if (IsDisposed || resultado != cn) return;
        }
    }

    private async Task Guardar(bool excel, FiltroCruce seleccion, BusquedaPersona busqueda = default, Categoria? mensual = null)
    {
        if (resultado is not { } cn || corte is not { } actual || conteos is not { } cifras || resultados.Pendiente) return;
        bool filtrada = seleccion != FiltroCruce.Todos || !busqueda.Vacia;
        string[] titulos = mensual != null ? Movimiento.Columnas : Cruce.Columnas;
        string alcance = mensual != null ? $"{mensual.Valor} · {Dialogos.Cantidad(mensual.Filas)}"
            : filtrada ? $"Selección filtrada · {Dialogos.Cantidad(totalFiltrado)} de todas las páginas"
            : $"Corte completo · {Dialogos.Cantidad(cifras.Total)} de todas las páginas";
        var indices = Dialogos.Columnas(this, titulos, alcance);
        if (indices == null || indices.Length == 0 || vencida) return;
        string sufijo = mensual != null ? "-Mensual" : filtrada ? "-Filtrado" : "";
        using var dialogo = new SaveFileDialog
        {
            Filter = excel ? "Libro de Excel|*.xlsx" : "Archivo CSV|*.csv",
            FileName = $"Cruce{sufijo}.{(excel ? "xlsx" : "csv")}"
        };
        if (dialogo.ShowDialog(this) != DialogResult.OK || vencida || resultado != cn) return;
        string destino = dialogo.FileName;
        await Hacer(excel ? "Generando informe Excel…" : "Exportando CSV…", ct => Task.Run(() =>
        {
            if (!excel) return Cruce.Exportar(cn, destino, seleccion, ct, busqueda, indices);
            if (mensual != null) return InformeCruce.ExportarVista(destino, $"{actual} · {mensual.Valor}",
                titulos, indices, mensual.Filas, leer => Cruce.Movimientos(cn, mensual.Valor, null, leer, ct), ct);
            if (filtrada) return InformeCruce.ExportarVista(destino, $"{actual} · {seleccion}",
                titulos, indices, totalFiltrado, leer => Cruce.Leer(cn, null, seleccion, leer, ct, busqueda), ct);
            return InformeCruce.Exportar(cn, destino, actual, cifras, ct, indices);
        }, ct), "Exportación completada");
    }

    private async Task Cruzar(CancellationToken ct)
    {
        var seleccion = new Corte((string)fuentes.BaseSql.SelectedItem!, (Tabla)fuentes.Nacional.SelectedItem!, (Tabla)fuentes.Bdua.SelectedItem!, fuentes.CorteAnterior);
        var cn = Conexion(seleccion.Base);
        try
        {
            var reloj = Stopwatch.StartNew();
            var etapas = new List<string>();
            long inicio = 0;
            string etapa = "Conexión";
            void Paso(string siguiente)
            {
                long ahora = reloj.ElapsedMilliseconds;
                etapas.Add($"{etapa}: {(ahora - inicio) / 1000.0:N2} s");
                inicio = ahora;
                etapa = siguiente;
            }
            var avance = new Progreso(siguiente =>
            {
                Paso(siguiente);
                BeginInvoke(() =>
                {
                    if (operacion?.Token == ct && !ct.IsCancellationRequested) estado.Text = siguiente + "…";
                });
            });
            await Task.Run(() => cn.OpenAsync(ct), ct);
            var nuevo = await Task.Run(() => Cruce.Ejecutar(cn, seleccion.Nacional, seleccion.Bdua, ct, seleccion.Anterior, avance), ct);
            Paso("Primera página");
            estado.Text = "Cargando la primera página de resultados…";
            var filas = await LeerPagina(cn, 0, FiltroCruce.Todos, ct);
            ct.ThrowIfCancellationRequested();
            resultado?.Dispose();
            resultado = cn;
            conteos = nuevo;
            corte = seleccion;
            filtroActual = FiltroCruce.Todos;
            busquedaActual = default;
            totalFiltrado = nuevo.Total;
            resultados.MostrarCruce(seleccion, nuevo);
            MostrarPagina(0, filas);
            Paso("Fin");
            informeTiempos = string.Join(Environment.NewLine, etapas);
            tiempos.Visible = true;
            modulos.SelectedIndex = 1;
        }
        finally
        {
            if (resultado != cn) cn.Dispose();
        }
    }

    private sealed class Progreso(Action<string> reportar) : IProgress<string>
    {
        public void Report(string value) => reportar(value);
    }

    private static Task<List<string[]>> LeerPagina(SqlConnection cn, long nueva, FiltroCruce seleccion, CancellationToken ct,
        BusquedaPersona busqueda = default) =>
        Task.Run(async () =>
        {
            var filas = new List<string[]>(Cruce.PorPagina);
            await Cruce.Leer(cn, nueva, seleccion, fila => { filas.Add(fila); return Task.CompletedTask; }, ct, busqueda);
            return filas;
        }, ct);

    private async Task Pagina(long nueva, CancellationToken ct)
    {
        var filas = await LeerPagina(resultado!, nueva, filtroActual, ct, busquedaActual);
        ct.ThrowIfCancellationRequested();
        MostrarPagina(nueva, filas);
    }

    private void MostrarPagina(long nueva, List<string[]> filas)
    {
        pagina = nueva;
        resultados.MostrarPagina(nueva, totalFiltrado, filas);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { inactividad.Dispose(); resultado?.Dispose(); }
        base.Dispose(disposing);
    }
}
