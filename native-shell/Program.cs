using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace WeavewiseHost
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            // Match Chrome's rendering: per-monitor DPI awareness so the
            // WebView2 surface is rasterised at full device pixels.
            Application.SetHighDpiMode(HighDpiMode.PerMonitorV2);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            // Single instance (the Python server also guards the port, but a
            // clean early exit avoids a confusing second window).
            using var mutex = new Mutex(true, @"Global\WeavewiseHostShell", out bool createdNew);
            if (!createdNew)
            {
                MessageBox.Show("Weavewise Host is already running.", "Weavewise",
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            string appDir = AppContext.BaseDirectory;
            string serverExe = Path.Combine(appDir, "server", "WeavewiseServer.exe");
            if (!File.Exists(serverExe))
            {
                MessageBox.Show(
                    $"The bundled server was not found:\n{serverExe}\n\n" +
                    "Please reinstall Weavewise Host.",
                    "Weavewise Host", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            string portStr = Environment.GetEnvironmentVariable("WEAVEWISE_PORT") ?? "8765";
            if (!int.TryParse(portStr, out int port)) port = 8765;

            // Per-launch token: the server only accepts requests from this
            // machine when they carry it (app-window-only access). The child
            // server inherits it via the process environment.
            string appToken = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
            Environment.SetEnvironmentVariable("WEAVEWISE_APP_TOKEN", appToken);

            using var form = new MainForm($"http://127.0.0.1:{port}/?app_token={appToken}", port, appDir, serverExe);
            Application.Run(form);
        }
    }

    internal sealed class MainForm : Form
    {
        private readonly string _url;
        private readonly int _port;
        private readonly WebView2 _web = new();
        private readonly NotifyIcon _tray = new();
        private readonly System.Windows.Forms.Timer _statusTimer = new();
        private bool _reallyExit;
        private bool _tipShown;
        private ToolStripMenuItem? _autostartItem;
        private ToolStripMenuItem? _statusItem1;
        private ToolStripMenuItem? _statusItem2;
        private string _lastLanKey = "";

        private const string AppVersion = "1.8.0";
        private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
        private const string RunValueName = "WeavewiseHost";

        private readonly string _appDir;
        private readonly string _serverExe;
        private Process? _server;

        public MainForm(string url, int port = 8765, string appDir = "", string serverExe = "")
        {
            _url = url;
            _port = port;
            _appDir = appDir;
            _serverExe = serverExe;
            try { _server = StartServerProcess(); }
            catch (Exception ex)
            {
                MessageBox.Show($"Could not start the Weavewise server:\n{ex.Message}",
                    "Weavewise Host", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            Text = "Weavewise";
            StartPosition = FormStartPosition.CenterScreen;
            WindowState = FormWindowState.Maximized;
            MinimumSize = new System.Drawing.Size(980, 600);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { /* default icon */ }
            _web.Dock = DockStyle.Fill;
            Controls.Add(_web);
            Load += OnLoad;

            // System-tray background operation: closing the window hides it
            // (the server keeps running); quit only via the tray menu.
            _tray.Text = $"Weavewise Host v{AppVersion} (running in background)";
            _tray.Icon = Icon ?? SystemIcons.Application;
            var menu = new ContextMenuStrip();
            _statusItem1 = new ToolStripMenuItem("● Starting…") { Enabled = false, Font = new Font(Font, FontStyle.Bold) };
            _statusItem2 = new ToolStripMenuItem("") { Enabled = false };
            menu.Items.Add(_statusItem1);
            menu.Items.Add(_statusItem2);
            menu.Items.Add(new ToolStripSeparator());
            var openItem = new ToolStripMenuItem("Open Weavewise");
            openItem.Click += (_, _) => RestoreFromTray();
            var restartItem = new ToolStripMenuItem("Restart Server");
            restartItem.Click += (_, _) => RestartServer();
            _autostartItem = new ToolStripMenuItem("Start with Windows", null, ToggleAutostart)
            {
                CheckOnClick = false,
            };
            var quitItem = new ToolStripMenuItem("Quit Weavewise Host");
            quitItem.Click += (_, _) => { _reallyExit = true; Close(); };
            menu.Items.Add(openItem);
            menu.Items.Add(restartItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(_autostartItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(quitItem);
            menu.Opening += (_, _) =>
            {
                if (_autostartItem != null) _autostartItem.Checked = GetAutostart();
            };
            _tray.ContextMenuStrip = menu;
            _tray.DoubleClick += (_, _) => RestoreFromTray();
            _tray.Visible = true;
            FormClosing += OnFormClosing;

            // Background status: keep tray tooltip/menu in sync with the
            // machine's current LAN addresses (DHCP-aware, like the old
            // Tkinter status card showed).
            _statusTimer.Interval = 20000;
            _statusTimer.Tick += (_, _) => RefreshTrayStatus();
            _statusTimer.Start();
            RefreshTrayStatus();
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
                        "Weavewise Host keeps running in the background",
                        "Close again anytime — the app keeps serving from the tray icon. Right-click the tray icon for options.",
                        ToolTipIcon.Info);
                }
                return;
            }
            _tray.Visible = false;
            _tray.Dispose();
        }

        // Tray status mirrors the old Tkinter status card: current LAN
        // address(es) (or warning), refreshed every 20s + on menu open.
        private static System.Net.IPAddress[] LanIPv4s()
        {
            var found = new List<System.Net.IPAddress>();
            void Add(System.Net.IPAddress ip)
            {
                if (ip.AddressFamily == System.Net.Sockets.AddressFamily.InterNetwork
                    && !ip.ToString().StartsWith("127.") && !found.Contains(ip)) found.Add(ip);
            }
            try
            {
                using var probe = new System.Net.Sockets.UdpClient();
                probe.Connect("8.8.8.8", 80);
                if (probe.Client.LocalEndPoint is System.Net.IPEndPoint ep) Add(ep.Address);
            }
            catch { /* no route yet */ }
            try
            {
                foreach (var ip in System.Net.Dns.GetHostAddresses(System.Net.Dns.GetHostName())) Add(ip);
            }
            catch { /* ignore */ }
            var routable = found.Where(ip => !ip.ToString().StartsWith("169.254.")).ToList();
            var linkLocal = found.Where(ip => ip.ToString().StartsWith("169.254.")).ToList();
            routable.AddRange(linkLocal);
            return routable.ToArray();
        }

        private void RefreshTrayStatus()
        {
            try
            {
                var ips = LanIPv4s();
                var routable = ips.Where(ip => !ip.ToString().StartsWith("169.254.")).ToArray();
                var linkLocal = ips.Where(ip => ip.ToString().StartsWith("169.254.")).ToArray();
                string key = string.Join(",", ips.Select(ip => ip.ToString()));
                string line1, line2;
                if (routable.Length > 0)
                {
                    line1 = $"● Running v{AppVersion} — http://{routable[0]}:{_port}";
                    line2 = routable.Length > 1
                        ? $"+{routable.Length - 1} more address(es) · port {_port}"
                        : $"Port {_port} · localhost + LAN (dual-stack)";
                }
                else if (linkLocal.Length > 0)
                {
                    line1 = "⚠ No network address found for other PCs";
                    line2 = $"Only local-link {linkLocal[0]} — connect Wi-Fi/LAN (DHCP)";
                }
                else
                {
                    line1 = "⚠ No network address found";
                    line2 = "Connect this PC to Wi-Fi/LAN (DHCP) to share";
                }
                if (_statusItem1 != null) _statusItem1.Text = line1;
                if (_statusItem2 != null) _statusItem2.Text = line2;
                string tip = line1.Length > 63 ? line1.Substring(0, 63) : line1;
                _tray.Text = tip;
                if (key != _lastLanKey && _lastLanKey.Length > 0)
                {
                    _tray.ShowBalloonTip(4000, "Weavewise Host",
                        routable.Length > 0
                            ? $"Network address: http://{routable[0]}:{_port} — clients can connect now."
                            : "Network address lost — check Wi-Fi/LAN connection (DHCP).",
                        routable.Length > 0 ? ToolTipIcon.Info : ToolTipIcon.Warning);
                }
                _lastLanKey = key;
            }
            catch { /* status is best-effort */ }
        }

        private Process? StartServerProcess()
        {
            if (string.IsNullOrEmpty(_serverExe) || !File.Exists(_serverExe)) return null;
            var psi = new ProcessStartInfo(_serverExe)
            {
                WorkingDirectory = _appDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
            };
            psi.Environment["WEAVEWISE_HOME"] = _appDir;
            psi.Environment["WEAVEWISE_PORT"] = _port.ToString();
            return Process.Start(psi);
        }

        private void StopServer()
        {
            try
            {
                if (_server != null && !_server.HasExited)
                {
                    _server.Kill(entireProcessTree: true);
                    _server.WaitForExit(5000);
                }
            }
            catch { /* already gone */ }
            _server = null;
        }

        private void RestartServer()
        {
            StopServer();
            try
            {
                _server = StartServerProcess();
            }
            catch (Exception ex)
            {
                MessageBox.Show($"Could not restart the server:\n{ex.Message}",
                    "Weavewise Host", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            _tray.ShowBalloonTip(3000, "Weavewise Host", "Server restarted.", ToolTipIcon.Info);
            RefreshTrayStatus();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                StopServer();
                _statusTimer.Dispose();
                _tray.Dispose();
            }
            base.Dispose(disposing);
        }

        private void RestoreFromTray()
        {
            Show();
            WindowState = FormWindowState.Maximized;
            Activate();
            Focus();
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
                if (GetAutostart())
                {
                    key.DeleteValue(RunValueName, throwOnMissingValue: false);
                }
                else
                {
                    key.SetValue(RunValueName, $"\"{Application.ExecutablePath}\"");
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show($"Could not update the startup setting:\n{ex.Message}",
                    "Weavewise Host", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        private async void OnLoad(object? sender, EventArgs e)
        {
            Text = "Weavewise — starting…";
            bool ready = await WaitForServerAsync();
            if (IsDisposed) return;
            if (!ready)
            {
                MessageBox.Show(
                    "The Weavewise server did not start in time.\n" +
                    "Please close other Weavewise windows and try again.",
                    "Weavewise Host", MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
                return;
            }
            try
            {
                // Explicit per-user WebView2 profile folder: the default
                // (beside the exe) is unwritable when installed under
                // Program Files and the shell is launched unelevated.
                _web.CreationProperties = new CoreWebView2CreationProperties
                {
                    UserDataFolder = Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                        "WeavewiseHost", "WebView2"),
                };
                await _web.EnsureCoreWebView2Async(null);
                _web.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;
                _web.ZoomFactor = 1.0; // native resolution, like Chrome at 100%
                _web.CoreWebView2.Settings.IsGeneralAutofillEnabled = true;
                _web.CoreWebView2.NavigationCompleted += (_, args) =>
                {
                    if (args.IsSuccess) Text = "Weavewise";
                };
                _web.Source = new Uri(_url);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Microsoft Edge WebView2 could not be initialised:\n" + ex.Message +
                    "\n\nPlease install the WebView2 runtime (included with Windows 10/11) and retry.",
                    "Weavewise Host", MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
            }
        }

        private async Task<bool> WaitForServerAsync()
        {
            using var handler = new HttpClientHandler { UseProxy = false };
            using var http = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(2) };
            // _url may carry ?app_token=... - strip query before appending path
            string health = _url.Split('?')[0] + "api/health";
            for (int i = 0; i < 60; i++)
            {
                if (IsDisposed) return false;
                try
                {
                    using var resp = await http.GetAsync(health);
                    if (resp.IsSuccessStatusCode) return true;
                }
                catch { /* server not up yet */ }
                await Task.Delay(1000);
            }
            return false;
        }
    }
}
