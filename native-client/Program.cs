using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace WeavewiseClient
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            // Match the Host/Chrome rendering: per-monitor DPI awareness so
            // the WebView2 surface is rasterised at full device pixels.
            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            using var mutex = new Mutex(true, @"Global\WeavewiseClientShell", out bool createdNew);
            if (!createdNew)
            {
                MessageBox.Show("Weavewise Client is already running.", "Weavewise Client",
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            using var form = new MainForm();
            Application.Run(form);
        }
    }

    internal sealed class MainForm : Form
    {
        private const string ClientVersion = "1.8.0";
        private const int DefaultPort = 8765;
        private const int DiscoveryPort = 8768;
        private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        private const string RunValueName = "WeavewiseClient";

        private readonly WebView2 _web = new();
        private readonly Panel _setupPanel = new();
        private readonly NotifyIcon _tray = new();
        private bool _reallyExit;
        private bool _tipShown;
        private bool _webReady;
        private bool _updateAvailable;
        private string _pendingVersion = "";

        // setup-panel controls
        private readonly Label _lblSaved = new();
        private readonly TextBox _txtHost = new();
        private readonly TextBox _txtPort = new();
        private readonly Label _lblStatus = new();
        private readonly ProgressBar _progress = new();
        private readonly Button _btnUpdate = new();
        private ToolStripMenuItem? _autostartItem;
        private ToolStripMenuItem? _updateItem;

        // saved config (%LOCALAPPDATA%\WeavewiseClient\config.json)
        private string _cfgHost = "";
        private int _cfgPort = DefaultPort;
        private string _cfgToken = "";

        public MainForm()
        {
            Text = "Weavewise Client";
            StartPosition = FormStartPosition.CenterScreen;
            WindowState = FormWindowState.Maximized;
            MinimumSize = new Size(980, 600);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { /* default icon */ }

            _web.Dock = DockStyle.Fill;
            _web.Visible = false;
            Controls.Add(_web);
            BuildSetupPanel();
            Controls.Add(_setupPanel);
            _setupPanel.BringToFront();

            LoadConfig();
            BuildTray();
            FormClosing += OnFormClosing;
            Load += OnLoad;
        }

        // ---------------- config ----------------

        private static string ConfigPath()
        {
            string dir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "WeavewiseClient");
            Directory.CreateDirectory(dir);
            return Path.Combine(dir, "config.json");
        }

        private void LoadConfig()
        {
            try
            {
                string path = ConfigPath();
                if (!File.Exists(path)) return;
                using var doc = JsonDocument.Parse(File.ReadAllText(path).TrimStart('\uFEFF'));
                var root = doc.RootElement;
                if (root.TryGetProperty("host", out var h)) _cfgHost = (h.GetString() ?? "").Trim();
                if (root.TryGetProperty("port", out var p) && p.TryGetInt32(out int port) && port > 0) _cfgPort = port;
                if (root.TryGetProperty("token", out var t)) _cfgToken = (t.GetString() ?? "").Trim();
            }
            catch { /* corrupt config -> treat as unconfigured */ }
        }

        private void SaveConfig()
        {
            try
            {
                var cfg = new { host = _cfgHost, port = _cfgPort, token = _cfgToken };
                File.WriteAllText(ConfigPath(), JsonSerializer.Serialize(cfg, new JsonSerializerOptions { WriteIndented = true }));
            }
            catch { /* best effort */ }
        }

        private static (string host, int port) ParseHostPort(string hostText, string portText)
        {
            string h = (hostText ?? "").Trim().TrimEnd('/');
            int? port = null;
            if (h.Contains("://")) h = h.Split(new[] { "://" }, 2, StringSplitOptions.None)[1].Split('/')[0];
            int colon = h.LastIndexOf(':');
            if (colon >= 0 && int.TryParse(h.Substring(colon + 1), out int p))
            {
                port = p;
                h = h.Substring(0, colon);
            }
            h = h.Trim().Trim('[', ']');
            if (!port.HasValue)
            {
                if (!int.TryParse((portText ?? "").Trim(), out int pp) || pp <= 0) pp = DefaultPort;
                port = pp;
            }
            if (string.IsNullOrWhiteSpace(h) || h.Any(char.IsWhiteSpace) || h.Contains('"') || h.Contains('\\'))
                throw new ArgumentException("Enter the Host PC's IP address or computer name (no spaces).");
            if (port.Value < 1 || port.Value > 65535)
                throw new ArgumentException("Port must be between 1 and 65535 (default 8765).");
            return (h, port.Value);
        }

        private string SavedLabel() =>
            string.IsNullOrEmpty(_cfgHost)
                ? "Not connected yet — enter the Host PC address below, or discover it on the network."
                : $"Saved Host: http://{_cfgHost}:{_cfgPort}";

        // ---------------- setup panel ----------------

        private void BuildSetupPanel()
        {
            _setupPanel.Dock = DockStyle.Fill;
            _setupPanel.BackColor = Color.FromArgb(245, 245, 245);
            _setupPanel.AutoScroll = true;

            var header = new Panel { Dock = DockStyle.Top, Height = 94, BackColor = Color.Black };
            var title = new Label
            {
                Text = "WEAVEWISE CLIENT", ForeColor = Color.White,
                Font = new Font("Segoe UI", 19, FontStyle.Bold),
                AutoSize = true, Location = new Point(26, 14),
            };
            var sub = new Label
            {
                Text = "Connects to the Weavewise Host on your office network — all your data stays on the Host PC.",
                ForeColor = Color.FromArgb(212, 212, 212), Font = new Font("Segoe UI", 9.5f),
                AutoSize = true, Location = new Point(27, 54),
            };
            header.Controls.Add(title);
            header.Controls.Add(sub);
            _setupPanel.Controls.Add(header);

            var body = new Panel { Location = new Point(0, 94), Width = 620, Height = 420, BackColor = Color.Transparent };
            _setupPanel.Controls.Add(body);

            _lblSaved.Text = SavedLabel();
            _lblSaved.Font = new Font("Segoe UI", 11, FontStyle.Bold);
            _lblSaved.AutoSize = true;
            _lblSaved.Location = new Point(26, 22);
            body.Controls.Add(_lblSaved);

            var lblHost = new Label { Text = "Host PC IP / name:", AutoSize = true, Location = new Point(26, 62) };
            body.Controls.Add(lblHost);
            _txtHost.Location = new Point(26, 86); _txtHost.Width = 330; _txtHost.Text = _cfgHost;
            body.Controls.Add(_txtHost);
            var lblPort = new Label { Text = "Port:", AutoSize = true, Location = new Point(372, 62) };
            body.Controls.Add(lblPort);
            _txtPort.Location = new Point(372, 86); _txtPort.Width = 80; _txtPort.Text = _cfgPort.ToString();
            body.Controls.Add(_txtPort);

            var lblHint = new Label
            {
                Text = "You'll find the address on the Host PC's Weavewise window (tray status). Default port is 8765. " +
                       "Same login as on the Host system. Weavewise on this PC runs only from this app window — not a browser.",
                ForeColor = Color.FromArgb(115, 115, 115), Font = new Font("Segoe UI", 9f),
                Location = new Point(26, 122), Width = 520, Height = 42,
            };
            body.Controls.Add(lblHint);

            _lblStatus.Location = new Point(26, 172); _lblStatus.Width = 540; _lblStatus.Height = 44;
            _lblStatus.Font = new Font("Segoe UI", 10f);
            body.Controls.Add(_lblStatus);

            _progress.Location = new Point(26, 220); _progress.Width = 520; _progress.Height = 18;
            _progress.Minimum = 0; _progress.Maximum = 100; _progress.Value = 0;
            _progress.Visible = false;
            body.Controls.Add(_progress);

            var btnOpen = new Button
            {
                Text = "Save & Open Weavewise", BackColor = Color.Black, ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat, Font = new Font("Segoe UI", 11, FontStyle.Bold),
                Width = 230, Height = 38, Location = new Point(26, 228),
            };
            btnOpen.FlatAppearance.BorderSize = 0;
            btnOpen.Click += async (_, _) => await OnSaveOpen();
            body.Controls.Add(btnOpen);

            var btnRow = new FlowLayoutPanel { Location = new Point(26, 278), Width = 560, Height = 40, WrapContents = false };
            var btnTest = new Button { Text = "Test connection", Width = 140, Height = 34 };
            btnTest.Click += async (_, _) => await OnTest();
            var btnDiscover = new Button { Text = "🔍 Discover Host", Width = 150, Height = 34 };
            btnDiscover.Click += async (_, _) => await OnDiscover(autoOpen: true);
            _btnUpdate.Text = "⬆ Check for updates"; _btnUpdate.Width = 180; _btnUpdate.Height = 34;
            _btnUpdate.Click += async (_, _) => await OnUpdateButton();
            btnRow.Controls.Add(btnTest);
            btnRow.Controls.Add(btnDiscover);
            btnRow.Controls.Add(_btnUpdate);
            body.Controls.Add(btnRow);
        }

        private void SetStatus(string text) => _lblStatus.Text = text;

        // Progress + status everywhere the user can see it: setup panel,
        // tray tooltip (background), so an update running from the tray
        // still reports progress without opening the window.
        private void SetProgress(int percent, string text)
        {
            _lblStatus.Text = text;
            _progress.Visible = true;
            _progress.Value = Math.Clamp(percent, 0, 100);
            string tip = $"Weavewise Client v{ClientVersion} — updating {percent}%…";
            _tray.Text = tip.Length > 63 ? tip.Substring(0, 63) : tip;
        }

        private void HideProgress()
        {
            _progress.Visible = false;
            _tray.Text = $"Weavewise Client v{ClientVersion} (running in background)";
        }

        private void ShowSetup(string? status = null)
        {
            _web.Visible = false;
            _setupPanel.Visible = true;
            _setupPanel.BringToFront();
            _lblSaved.Text = SavedLabel();
            _txtHost.Text = _cfgHost;
            _txtPort.Text = _cfgPort.ToString();
            if (!string.IsNullOrEmpty(status)) SetStatus(status);
        }

        // ---------------- tray ----------------

        private void BuildTray()
        {
            _tray.Text = $"Weavewise Client v{ClientVersion} (running in background)";
            _tray.Icon = Icon ?? SystemIcons.Application;
            var menu = new ContextMenuStrip();
            var openItem = new ToolStripMenuItem("Open Weavewise Client");
            openItem.Click += (_, _) => RestoreFromTray();
            var changeItem = new ToolStripMenuItem("Change Host Address…");
            changeItem.Click += (_, _) => { RestoreFromTray(); ShowSetup(); };
            var discoverItem = new ToolStripMenuItem("Discover Host");
            discoverItem.Click += async (_, _) => { RestoreFromTray(); await OnDiscover(autoOpen: true); };
            _updateItem = new ToolStripMenuItem("Check for updates");
            // Updates run in the background (tray): progress shows on the tray
            // tooltip + balloons; the window only reopens when the updated
            // app relaunches after installing.
            _updateItem.Click += async (_, _) => { await OnUpdateButton(); };
            _autostartItem = new ToolStripMenuItem("Start with Windows", null, ToggleAutostart) { CheckOnClick = false };
            var quitItem = new ToolStripMenuItem("Quit Weavewise Client");
            quitItem.Click += (_, _) => { _reallyExit = true; Close(); };
            menu.Items.Add(openItem);
            menu.Items.Add(changeItem);
            menu.Items.Add(discoverItem);
            menu.Items.Add(_updateItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(_autostartItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(quitItem);
            menu.Opening += (_, _) =>
            {
                if (_autostartItem != null) _autostartItem.Checked = GetAutostart();
                if (_updateItem != null)
                    _updateItem.Text = _updateAvailable ? $"⬆ Install update v{_pendingVersion}" : "Check for updates";
            };
            _tray.ContextMenuStrip = menu;
            _tray.DoubleClick += (_, _) => RestoreFromTray();
            _tray.Visible = true;
        }

        private void RestoreFromTray()
        {
            Show();
            WindowState = FormWindowState.Maximized;
            Activate();
            Focus();
        }

        private void OnFormClosing(object? sender, FormClosingEventArgs e)
        {
            if (!_reallyExit && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                Hide();
                if (!_tipShown)
                {
                    _tipShown = true;
                    _tray.ShowBalloonTip(4000,
                        "Weavewise Client keeps running in the background",
                        "Close again anytime — the app stays in the tray. Right-click the tray icon for options.",
                        ToolTipIcon.Info);
                }
                return;
            }
            _tray.Visible = false;
            _tray.Dispose();
        }

        private static bool GetAutostart()
        {
            try
            {
                using var key = Registry.CurrentUser.OpenSubKey(RunKey);
                return key?.GetValue(RunValueName) != null;
            }
            catch { return false; }
        }

        private void ToggleAutostart(object? sender, EventArgs e)
        {
            try
            {
                using var key = Registry.CurrentUser.OpenSubKey(RunKey, writable: true);
                if (key == null) return;
                if (GetAutostart()) key.DeleteValue(RunValueName, throwOnMissingValue: false);
                else key.SetValue(RunValueName, $"\"{Application.ExecutablePath}\"");
            }
            catch (Exception ex)
            {
                MessageBox.Show($"Could not update the startup setting:\n{ex.Message}",
                    "Weavewise Client", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        // ---------------- network helpers ----------------

        private static HttpClient NoProxyClient(int timeoutSec)
        {
            var handler = new HttpClientHandler { UseProxy = false };
            return new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(timeoutSec) };
        }

        private async Task<(bool ok, string msg)> ProbeHealthAsync(string host, int port, int timeoutSec = 4)
        {
            string url = $"http://{host}:{port}";
            try
            {
                using var http = NoProxyClient(timeoutSec);
                using var resp = await http.GetAsync(url + "/api/health");
                string body = await resp.Content.ReadAsStringAsync();
                if (resp.IsSuccessStatusCode && body.Contains("Weavewise"))
                    return (true, $"Connected to Weavewise Host at {url}");
                return (false, $"Reached {url} but it is not a Weavewise Host (HTTP {(int)resp.StatusCode}). Check the address/port.");
            }
            catch (TaskCanceledException)
            {
                return (false, $"No response from {url} (timed out). Is the Host PC on, with 'Weavewise Host' running, on the same network?");
            }
            catch (Exception ex)
            {
                return (false, $"Could not reach {url} ({ex.Message}). Check both PCs are on the same network.");
            }
        }

        // Returns HTTP status of GET /api/me presenting the app token header:
        // 401 = gate passed (valid token or gate disabled), 403 = bad/missing token, -1 = unreachable.
        private async Task<int> ProbeGateAsync(string host, int port, string token)
        {
            try
            {
                using var http = NoProxyClient(4);
                using var req = new HttpRequestMessage(HttpMethod.Get, $"http://{host}:{port}/api/me");
                if (!string.IsNullOrEmpty(token)) req.Headers.TryAddWithoutValidation("X-App-Token", token);
                using var resp = await http.SendAsync(req);
                return (int)resp.StatusCode;
            }
            catch { return -1; }
        }

        private async Task<(string host, int port, string token, string hostname)?> DiscoverAsync(int timeoutSec = 4)
        {
            return await Task.Run<(string host, int port, string token, string hostname)?>(() =>
            {
                var targets = new List<string> { "255.255.255.255" };
                foreach (string ip in LocalIPv4s())
                {
                    string[] parts = ip.Split('.');
                    if (parts.Length == 4 && !ip.StartsWith("127."))
                        targets.Add(string.Join(".", parts.Take(3)) + ".255");
                }
                using var sock = new UdpClient();
                try
                {
                    sock.EnableBroadcast = true;
                    sock.Client.ReceiveTimeout = 400;
                    var payload = Encoding.UTF8.GetBytes("WEAVEWISE_DISCOVER_V1");
                    foreach (string t in targets)
                    {
                        try { sock.Send(payload, payload.Length, t, DiscoveryPort); } catch { /* ignore */ }
                    }
                    var deadline = DateTime.UtcNow.AddSeconds(timeoutSec);
                    while (DateTime.UtcNow < deadline)
                    {
                        // Poll with a short timeout by configuring ReceiveTimeout per iteration
                        sock.Client.ReceiveTimeout = 400;
                        byte[] data;
                        var remoteEp = new IPEndPoint(IPAddress.Any, 0);
                        try { data = sock.Receive(ref remoteEp); }
                        catch (SocketException) { continue; }
                        catch (ObjectDisposedException) { return null; }
                        string text = Encoding.UTF8.GetString(data);
                        if (!text.StartsWith("WEAVEWISE_HOST_V1|")) continue;
                        string[] parts = text.Split('|');
                        if (parts.Length < 3 || !int.TryParse(parts[2], out int hp)) continue;
                        string tok = parts.Length > 4 ? parts[4].Trim() : "";
                        string hn = parts.Length > 1 ? parts[1] : "";
                        return (remoteEp.Address.ToString(), hp, tok, hn);
                    }
                    return null;
                }
                catch { return null; }
            });
        }

        private static List<string> LocalIPv4s()
        {
            var ips = new List<string>();
            void Add(IPAddress ip)
            {
                string s = ip.ToString();
                if (ip.AddressFamily == AddressFamily.InterNetwork && !s.StartsWith("127.") && !ips.Contains(s)) ips.Add(s);
            }
            try
            {
                using var probe = new UdpClient();
                probe.Connect("8.8.8.8", 80);
                if (probe.Client.LocalEndPoint is IPEndPoint ep) Add(ep.Address);
            }
            catch { /* no route */ }
            try { foreach (var ip in Dns.GetHostAddresses(Dns.GetHostName())) Add(ip); } catch { /* ignore */ }
            return ips;
        }

        // ---------------- connect / web ----------------

        private async Task EnsureWebViewAsync()
        {
            if (_webReady) return;
            _web.CreationProperties = new CoreWebView2CreationProperties
            {
                UserDataFolder = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "WeavewiseClient", "WebView2"),
            };
            await _web.EnsureCoreWebView2Async(null);
            _web.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;
            _web.ZoomFactor = 1.0; // native resolution, like Chrome at 100%
            _web.CoreWebView2.Settings.IsGeneralAutofillEnabled = true;
            _web.CoreWebView2.NavigationCompleted += (_, args) =>
            {
                if (args.IsSuccess) Text = "Weavewise";
                else ShowSetup($"Could not load Weavewise from http://{_cfgHost}:{_cfgPort} ({args.WebErrorStatus}). " +
                               "Check the Host is running, then Discover or fix the address.");
            };
            _webReady = true;
        }

        private async Task ConnectAsync()
        {
            if (string.IsNullOrEmpty(_cfgHost))
            {
                ShowSetup("Enter the Host PC address, or use Discover Host.");
                return;
            }
            // Present a valid app token: if the saved one is stale (Host was
            // restarted), refresh it via discovery before navigating.
            int gate = await ProbeGateAsync(_cfgHost, _cfgPort, _cfgToken);
            if (gate == 403)
            {
                SetStatus("Refreshing Host connection (app token)…");
                var found = await DiscoverAsync(4);
                if (found.HasValue)
                {
                    _cfgHost = found.Value.host; _cfgPort = found.Value.port; _cfgToken = found.Value.token;
                    SaveConfig();
                }
                else
                {
                    ShowSetup("The Host is reachable but the app token is missing/stale and discovery found no Host. " +
                              "Use Discover Host (Host PC running, same network), then open Weavewise.");
                    return;
                }
            }
            else if (gate < 0)
            {
                var (ok, msg) = await ProbeHealthAsync(_cfgHost, _cfgPort, 3);
                if (!ok)
                {
                    var found = await DiscoverAsync(4);
                    if (found.HasValue && (found.Value.host != _cfgHost || found.Value.port != _cfgPort))
                    {
                        _cfgHost = found.Value.host; _cfgPort = found.Value.port; _cfgToken = found.Value.token;
                        SaveConfig();
                    }
                    else
                    {
                        ShowSetup(msg + " Use Discover Host to find it automatically.");
                        return;
                    }
                }
            }

            try
            {
                await EnsureWebViewAsync();
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Microsoft Edge WebView2 could not be initialised:\n" + ex.Message +
                    "\n\nPlease install the WebView2 runtime (included with Windows 10/11) and retry.",
                    "Weavewise Client", MessageBoxButtons.OK, MessageBoxIcon.Error);
                ShowSetup();
                return;
            }
            _setupPanel.Visible = false;
            _web.Visible = true;
            Text = "Weavewise Client — connecting…";
            string url = $"http://{_cfgHost}:{_cfgPort}/" +
                         (string.IsNullOrEmpty(_cfgToken) ? "" : $"?app_token={_cfgToken}");
            _web.CoreWebView2.Navigate(url);
            string tip = $"Weavewise Client v{ClientVersion} — http://{_cfgHost}:{_cfgPort}";
            _tray.Text = tip.Length > 63 ? tip.Substring(0, 63) : tip;
        }

        private async void OnLoad(object? sender, EventArgs e)
        {
            if (!string.IsNullOrEmpty(_cfgHost))
            {
                await ConnectAsync();
            }
            else
            {
                ShowSetup("Searching the network for a Weavewise Host…");
                var found = await DiscoverAsync(4);
                if (found.HasValue)
                {
                    _cfgHost = found.Value.host; _cfgPort = found.Value.port; _cfgToken = found.Value.token;
                    SaveConfig();
                    await ConnectAsync();
                }
                else
                {
                    ShowSetup("No Host found automatically. Enter the Host PC address from its Weavewise window, then press Save & Open — or check both PCs are on the same network with the Host running.");
                }
            }
            _ = CheckUpdatesAsync(silent: true);
        }

        // ---------------- setup actions ----------------

        private async Task OnSaveOpen()
        {
            try
            {
                var (host, port) = ParseHostPort(_txtHost.Text, _txtPort.Text);
                bool same = host == _cfgHost && port == _cfgPort;
                _cfgHost = host; _cfgPort = port;
                if (!same) _cfgToken = "";
                SaveConfig();
            }
            catch (ArgumentException ex)
            {
                SetStatus(ex.Message);
                return;
            }
            SetStatus("Connecting…");
            await ConnectAsync();
        }

        private async Task OnTest()
        {
            string host, portText;
            try { (host, var port) = ParseHostPort(_txtHost.Text, _txtPort.Text); portText = port.ToString(); }
            catch (ArgumentException ex) { SetStatus(ex.Message); return; }
            SetStatus($"Testing http://{host}:{portText} …");
            var (ok, msg) = await ProbeHealthAsync(host, int.Parse(portText));
            SetStatus((ok ? "● " : "✖ ") + msg);
        }

        private async Task OnDiscover(bool autoOpen)
        {
            SetStatus("Searching the network for a Weavewise Host… keep the Host app running there.");
            var found = await DiscoverAsync(5);
            if (!found.HasValue)
            {
                SetStatus("✖ No Host found on the network. Check: Host PC on with 'Weavewise Host' running, " +
                          "both PCs on the same Wi-Fi/LAN, and firewall access allowed on the Host.");
                return;
            }
            _cfgHost = found.Value.host; _cfgPort = found.Value.port; _cfgToken = found.Value.token;
            SaveConfig();
            _txtHost.Text = _cfgHost; _txtPort.Text = _cfgPort.ToString();
            _lblSaved.Text = SavedLabel();
            var (ok, msg) = await ProbeHealthAsync(_cfgHost, _cfgPort);
            SetStatus((ok ? "● " : "✖ ") + msg + (string.IsNullOrEmpty(found.Value.hostname) ? "" : $" ({found.Value.hostname})"));
            if (autoOpen && ok) await ConnectAsync();
        }

        // ---------------- self-update ----------------

        private static int CompareVersions(string a, string b)
        {
            static int[] Parts(string v) => (v ?? "").Split('.')
                .Select(chunk => int.TryParse(new string(chunk.Where(char.IsDigit).ToArray()), out int n) ? n : 0).ToArray();
            int[] pa = Parts(a), pb = Parts(b);
            int len = Math.Max(pa.Length, pb.Length);
            for (int i = 0; i < len; i++)
            {
                int va = i < pa.Length ? pa[i] : 0, vb = i < pb.Length ? pb[i] : 0;
                if (va != vb) return va.CompareTo(vb);
            }
            return 0;
        }

        private async Task CheckUpdatesAsync(bool silent)
        {
            if (string.IsNullOrEmpty(_cfgHost))
            {
                if (!silent) SetStatus("Connect to a Host first, then check for updates.");
                return;
            }
            if (!silent) SetStatus($"Checking for updates on {_cfgHost}:{_cfgPort}…");
            try
            {
                using var http = NoProxyClient(6);
                string body = await http.GetStringAsync($"http://{_cfgHost}:{_cfgPort}/api/client-version");
                using var doc = JsonDocument.Parse(body);
                var root = doc.RootElement;
                string ver = root.TryGetProperty("version", out var v) ? (v.GetString() ?? "") : "";
                bool avail = root.TryGetProperty("setup_available", out var sa) && sa.ValueKind == JsonValueKind.True;
                if (avail && CompareVersions(ver, ClientVersion) > 0)
                {
                    _updateAvailable = true;
                    _pendingVersion = ver;
                    _btnUpdate.Text = $"⬆ Install update v{ver}";
                    if (_updateItem != null) _updateItem.Text = $"⬆ Install update v{ver}";
                    SetStatus($"● Update available: v{ver} (you have v{ClientVersion}). Click 'Install update' to download and install it now.");
                    _tray.ShowBalloonTip(5000, "Weavewise Client", $"Update v{ver} is available — open the tray menu to install it.", ToolTipIcon.Info);
                }
                else if (!silent)
                {
                    SetStatus($"● You're up to date (client v{ClientVersion}, Host bundles v{ver}).");
                    try { _tray.ShowBalloonTip(4000, "Weavewise Client", $"You're up to date (v{ClientVersion}).", ToolTipIcon.Info); } catch { /* best-effort */ }
                }
            }
            catch
            {
                if (!silent)
                {
                    SetStatus("✖ Could not check for updates (Host unreachable). Is Weavewise Host running at that address?");
                    try { _tray.ShowBalloonTip(5000, "Weavewise Client", "Could not check for updates (Host unreachable).", ToolTipIcon.Warning); } catch { /* best-effort */ }
                }
            }
        }

        private async Task OnUpdateButton()
        {
            if (!_updateAvailable)
            {
                await CheckUpdatesAsync(silent: false);
                return;
            }
            string dest = Path.Combine(Path.GetTempPath(), "Weavewise-Client-Setup.exe");
            // Proper progress + status: progress bar in the panel, percentage
            // in the tray tooltip while running in the background, balloons
            // at start / install / failure.
            SetProgress(0, $"Downloading update v{_pendingVersion} from Host…");
            try
            {
                _tray.ShowBalloonTip(6000, "Weavewise Client — updating",
                    $"Downloading update v{_pendingVersion}… Watch the progress bar / tray icon. The app will reopen automatically when the update completes.",
                    ToolTipIcon.Info);
            }
            catch { /* balloon is best-effort */ }
            try
            {
                using var http = NoProxyClient(600);
                using var resp = await http.GetAsync($"http://{_cfgHost}:{_cfgPort}/api/client-setup", HttpCompletionOption.ResponseHeadersRead);
                resp.EnsureSuccessStatusCode();
                await using var src = await resp.Content.ReadAsStreamAsync();
                await using var dst = File.Create(dest);
                byte[] buf = new byte[65536];
                long total = resp.Content.Headers.ContentLength ?? -1, done = 0;
                int read;
                while ((read = await src.ReadAsync(buf, 0, buf.Length)) > 0)
                {
                    await dst.WriteAsync(buf, 0, read);
                    done += read;
                    if (total > 0)
                    {
                        int pct = (int)(done * 100 / total);
                        SetProgress(pct, $"Downloading update v{_pendingVersion}… {pct}%");
                    }
                }
            }
            catch (Exception ex)
            {
                HideProgress();
                SetStatus($"✖ Download failed ({ex.Message}) — check the Host connection and try again.");
                try { _tray.ShowBalloonTip(6000, "Weavewise Client — update failed", $"Download failed: {ex.Message}. Check the Host connection and try again.", ToolTipIcon.Warning); } catch { /* best-effort */ }
                return;
            }
            // Notify first (status + tray balloon), then hand over to the
            // silent installer, which stops this app, installs, and reopens
            // the updated client app only after the update completes.
            // (Saved Host address/config are preserved across the update.)
            SetProgress(100, $"● Updating Weavewise Client to v{_pendingVersion}… approve the Windows prompt if shown. " +
                      "This app will close now and open automatically when the update completes — please wait.");
            try
            {
                _tray.ShowBalloonTip(8000, "Weavewise Client is updating",
                    $"Updating to v{_pendingVersion}… The app will open automatically when the update completes.",
                    ToolTipIcon.Info);
            }
            catch { /* balloon is best-effort */ }
            bool started = false;
            try
            {
                Process.Start(new ProcessStartInfo(dest)
                {
                    Arguments = "--silent --launch",
                    UseShellExecute = true,
                });
                started = true;
            }
            catch (Exception ex)
            {
                // Installer never started (typically the Windows administrator
                // prompt was cancelled). Keep this app open and tell the user —
                // closing here is what made a cancelled prompt look like a
                // silent failed update.
                HideProgress();
                SetStatus($"✖ The installer could not start ({ex.Message}). If the Windows administrator prompt was cancelled, " +
                          "click Install update again and choose Yes to allow the update.");
                try { _tray.ShowBalloonTip(8000, "Weavewise Client — update not started", "The installer prompt was cancelled or failed to start. Click Install update again and choose Yes.", ToolTipIcon.Warning); } catch { /* best-effort */ }
                return;
            }
            if (!started)
            {
                HideProgress();
                SetStatus("✖ The installer could not start. Click Install update again and choose Yes on the Windows prompt.");
                return;
            }
            _reallyExit = true;
            await Task.Delay(1500); // let the notification show while the installer starts
            Close();
        }
    }
}
