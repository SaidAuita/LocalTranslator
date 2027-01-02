using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace LocalTranslatorSetup
{
    internal static class SetupProgram
    {
        public const string AppVersion = "1.5.11";
        public const string AppName = "Local Translator";
        public const string UninstallRegKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\LocalTranslator";

        [STAThread]
        static void Main(string[] args)
        {
            Application.SetHighDpiMode(HighDpiMode.SystemAware);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool isRu = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.Equals("ru", StringComparison.OrdinalIgnoreCase)
                     || CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.Equals("uk", StringComparison.OrdinalIgnoreCase)
                     || CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.Equals("be", StringComparison.OrdinalIgnoreCase);

            if (args.Length > 0 && args[0].Equals("--uninstall", StringComparison.OrdinalIgnoreCase))
            {
                RunUninstaller(isRu);
                return;
            }

            Application.Run(new InstallerForm(isRu));
        }

        private static void RunUninstaller(bool isRu)
        {
            string msg = isRu
                ? "Удалить Local Translator с вашего компьютера?\n(Скачанные ИИ-модели сохранятся, чтобы не качать их заново.)"
                : "Uninstall Local Translator from your computer?\n(Downloaded AI models will be kept safe.)";
            if (MessageBox.Show(msg, AppName, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
                return;

            try
            {
                foreach (var p in Process.GetProcessesByName("LocalTranslator"))
                {
                    try { p.Kill(); p.WaitForExit(2000); } catch { }
                }

                string installDir = AppContext.BaseDirectory.TrimEnd('\\', '/');
                try
                {
                    using var reg = Registry.CurrentUser.OpenSubKey(UninstallRegKey);
                    string? regDir = reg?.GetValue("InstallLocation") as string;
                    if (!string.IsNullOrWhiteSpace(regDir) && Directory.Exists(regDir))
                        installDir = regDir;
                }
                catch { }

                // Remove shortcuts
                string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Local Translator.lnk");
                string startMenuDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Local Translator");
                try { if (File.Exists(desktopLnk)) File.Delete(desktopLnk); } catch { }
                try { if (Directory.Exists(startMenuDir)) Directory.Delete(startMenuDir, true); } catch { }

                // Remove autostart & uninstall registry entries
                try
                {
                    using var runKey = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true);
                    runKey?.DeleteValue("LocalTranslator", false);
                }
                catch { }
                try { Registry.CurrentUser.DeleteSubKeyTree(UninstallRegKey, false); } catch { }

                // Self-delete directory via background cmd after exit
                Process.Start(new ProcessStartInfo
                {
                    FileName = "cmd.exe",
                    Arguments = $"/C timeout /t 2 /nobreak >nul & rmdir /s /q \"{installDir}\"",
                    CreateNoWindow = true,
                    UseShellExecute = false
                });

                MessageBox.Show(
                    isRu ? "Local Translator успешно удалён." : "Local Translator has been uninstalled.",
                    AppName,
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Uninstall Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }
    }

    public class InstallerForm : Form
    {
        private readonly bool _ru;
        private readonly TextBox _installPathBox;
        private readonly ComboBox _modelsDriveCombo;
        private readonly CheckBox _cbDesktop;
        private readonly CheckBox _cbStartMenu;
        private readonly CheckBox _cbAutostart;
        private readonly CheckBox _cbLaunchNow;
        private readonly ProgressBar _progressBar;
        private readonly Label _statusLabel;
        private readonly Button _installBtn;
        private readonly Button _cancelBtn;

        public InstallerForm(bool isRu)
        {
            _ru = isRu;
            Text = _ru ? $"Установка Local Translator v{SetupProgram.AppVersion}" : $"Local Translator v{SetupProgram.AppVersion} Setup";
            Size = new Size(580, 500);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(19, 21, 28);
            ForeColor = Color.FromArgb(226, 232, 240);
            Font = new Font("Segoe UI", 9.5f);

            var titleLbl = new Label
            {
                Text = $"🌐 Local Translator v{SetupProgram.AppVersion}",
                Font = new Font("Segoe UI", 15f, FontStyle.Bold),
                ForeColor = Color.FromArgb(248, 250, 252),
                Location = new Point(24, 18),
                AutoSize = true
            };
            Controls.Add(titleLbl);

            var subLbl = new Label
            {
                Text = _ru
                    ? "Офлайн ИИ-переводчик (200+ языков), голосовой ввод с микрофона, смена раскладки и OCR."
                    : "Offline AI Translator (200+ languages), smartphone-style voice input, layout switcher & Screen OCR.",
                ForeColor = Color.FromArgb(148, 163, 184),
                Location = new Point(24, 50),
                Size = new Size(520, 24)
            };
            Controls.Add(subLbl);

            // Install path
            var dirLbl = new Label
            {
                Text = _ru ? "Папка установки программы:" : "Application install folder:",
                ForeColor = Color.FromArgb(203, 213, 225),
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                Location = new Point(24, 86),
                AutoSize = true
            };
            Controls.Add(dirLbl);

            string defaultInstallDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs", "LocalTranslator");

            _installPathBox = new TextBox
            {
                Text = defaultInstallDir,
                Location = new Point(24, 110),
                Size = new Size(424, 28),
                BackColor = Color.FromArgb(33, 37, 48),
                ForeColor = Color.White,
                BorderStyle = BorderStyle.FixedSingle
            };
            Controls.Add(_installPathBox);

            var browseBtn = new Button
            {
                Text = _ru ? "Обзор..." : "Browse...",
                Location = new Point(456, 108),
                Size = new Size(88, 30),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(37, 42, 56),
                ForeColor = Color.White
            };
            browseBtn.FlatAppearance.BorderColor = Color.FromArgb(56, 65, 82);
            browseBtn.Click += (_, _) =>
            {
                using var fbd = new FolderBrowserDialog { SelectedPath = _installPathBox.Text };
                if (fbd.ShowDialog() == DialogResult.OK && !string.IsNullOrWhiteSpace(fbd.SelectedPath))
                    _installPathBox.Text = fbd.SelectedPath;
            };
            Controls.Add(browseBtn);

            // Models Drive selector
            var modelsLbl = new Label
            {
                Text = _ru
                    ? "Диск для хранения ИИ-моделей (переводчик и голосовой ввод):"
                    : "Drive for storing AI models (translator & voice models):",
                ForeColor = Color.FromArgb(203, 213, 225),
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                Location = new Point(24, 152),
                AutoSize = true
            };
            Controls.Add(modelsLbl);

            _modelsDriveCombo = new ComboBox
            {
                Location = new Point(24, 176),
                Size = new Size(520, 28),
                DropDownStyle = ComboBoxStyle.DropDownList,
                BackColor = Color.FromArgb(33, 37, 48),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            PopulateDrives();
            Controls.Add(_modelsDriveCombo);

            // Options
            _cbDesktop = CreateCheckBox(_ru ? "Создать ярлык на Рабочем столе" : "Create Desktop shortcut", 218, true);
            _cbStartMenu = CreateCheckBox(_ru ? "Добавить в меню «Пуск»" : "Add to Start Menu", 246, true);
            _cbAutostart = CreateCheckBox(_ru ? "Запускать в системном трее вместе с Windows" : "Start minimized in system tray with Windows", 274, false);
            _cbLaunchNow = CreateCheckBox(_ru ? "Запустить Local Translator сразу после установки" : "Launch Local Translator after installation", 302, true);

            _statusLabel = new Label
            {
                Text = _ru ? "Готов к установке." : "Ready to install.",
                ForeColor = Color.FromArgb(148, 163, 184),
                Location = new Point(24, 344),
                Size = new Size(520, 22)
            };
            Controls.Add(_statusLabel);

            _progressBar = new ProgressBar
            {
                Location = new Point(24, 370),
                Size = new Size(520, 20),
                Minimum = 0,
                Maximum = 100,
                Value = 0
            };
            Controls.Add(_progressBar);

            _cancelBtn = new Button
            {
                Text = _ru ? "Отмена" : "Cancel",
                Location = new Point(332, 412),
                Size = new Size(96, 36),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(51, 65, 85),
                ForeColor = Color.White
            };
            _cancelBtn.FlatAppearance.BorderSize = 0;
            _cancelBtn.Click += (_, _) => Close();
            Controls.Add(_cancelBtn);

            _installBtn = new Button
            {
                Text = _ru ? "Установить" : "Install",
                Location = new Point(438, 412),
                Size = new Size(106, 36),
                FlatStyle = FlatStyle.Flat,
                BackColor = Color.FromArgb(37, 99, 235),
                ForeColor = Color.White,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold)
            };
            _installBtn.FlatAppearance.BorderSize = 0;
            _installBtn.Click += async (_, _) => await RunInstallAsync();
            Controls.Add(_installBtn);
        }

        private CheckBox CreateCheckBox(string text, int y, bool isChecked)
        {
            var cb = new CheckBox
            {
                Text = text,
                Location = new Point(26, y),
                Size = new Size(510, 24),
                Checked = isChecked,
                ForeColor = Color.FromArgb(226, 232, 240)
            };
            Controls.Add(cb);
            return cb;
        }

        private sealed class DriveOption
        {
            public string Label { get; init; } = "";
            public string ModelsPath { get; init; } = "";
            public override string ToString() => Label;
        }

        private void PopulateDrives()
        {
            int bestIdx = 0;
            long maxFree = -1;
            int idx = 0;

            foreach (var d in DriveInfo.GetDrives())
            {
                if (!d.IsReady || (d.DriveType != DriveType.Fixed && d.DriveType != DriveType.Removable))
                    continue;
                double freeGb = d.AvailableFreeSpace / (1024.0 * 1024.0 * 1024.0);
                string mPath = d.Name.StartsWith("C", StringComparison.OrdinalIgnoreCase)
                    ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LocalTranslator", "models")
                    : Path.Combine(d.Name, "Models_Translator");

                bool hasExisting = Directory.Exists(Path.Combine(mPath, "nllb-200-distilled-1.3B-ct2-int8"));
                string tag = hasExisting
                    ? (_ru ? " [✓ Найдены модели!]" : " [✓ Models found!]")
                    : "";

                string lbl = _ru
                    ? $"Диск {d.Name} ({mPath}) — свободно {freeGb:F1} ГБ{tag}"
                    : $"Drive {d.Name} ({mPath}) — {freeGb:F1} GB free{tag}";

                _modelsDriveCombo.Items.Add(new DriveOption { Label = lbl, ModelsPath = mPath });
                if (hasExisting)
                {
                    bestIdx = idx;
                    maxFree = long.MaxValue;
                }
                else if (d.AvailableFreeSpace > maxFree)
                {
                    maxFree = d.AvailableFreeSpace;
                    bestIdx = idx;
                }
                idx++;
            }

            if (_modelsDriveCombo.Items.Count > 0)
                _modelsDriveCombo.SelectedIndex = bestIdx;
        }

        private async Task RunInstallAsync()
        {
            string targetDir = _installPathBox.Text.Trim();
            if (string.IsNullOrWhiteSpace(targetDir)) return;

            string modelsDir = (_modelsDriveCombo.SelectedItem as DriveOption)?.ModelsPath ?? "";

            _installBtn.Enabled = false;
            _cancelBtn.Enabled = false;

            try
            {
                _statusLabel.Text = _ru ? "Закрытие запущенных копий Local Translator..." : "Closing running instances...";
                await Task.Run(() =>
                {
                    foreach (var p in Process.GetProcessesByName("LocalTranslator"))
                    {
                        try { p.Kill(); p.WaitForExit(3000); } catch { }
                    }
                });

                Directory.CreateDirectory(targetDir);
                if (!string.IsNullOrWhiteSpace(modelsDir))
                    Directory.CreateDirectory(modelsDir);

                using Stream? payloadStream = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip");
                if (payloadStream == null)
                    throw new InvalidOperationException("Installer payload resource is missing.");

                using var archive = new ZipArchive(payloadStream, ZipArchiveMode.Read);
                int total = Math.Max(1, archive.Entries.Count);
                int current = 0;

                foreach (var entry in archive.Entries)
                {
                    current++;
                    string relPath = entry.FullName.Replace('\\', '/');
                    // Strip top-level "LocalTranslator/" prefix if present inside zip
                    if (relPath.StartsWith("LocalTranslator/", StringComparison.OrdinalIgnoreCase))
                        relPath = relPath.Substring("LocalTranslator/".Length);
                    if (string.IsNullOrEmpty(relPath)) continue;

                    string destPath = Path.Combine(targetDir, relPath.Replace('/', Path.DirectorySeparatorChar));
                    if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                    {
                        Directory.CreateDirectory(destPath);
                    }
                    else
                    {
                        string? parent = Path.GetDirectoryName(destPath);
                        if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
                        entry.ExtractToFile(destPath, overwrite: true);
                    }

                    if (current % 15 == 0 || current == total)
                    {
                        int pct = (int)((current * 90.0) / total);
                        _progressBar.Value = Math.Min(90, pct);
                        _statusLabel.Text = _ru
                            ? $"Распаковка файлов ({current} из {total})..."
                            : $"Extracting files ({current} of {total})...";
                        Application.DoEvents();
                    }
                }

                // Save initial user configuration in %APPDATA%\LocalTranslator\config.json
                _statusLabel.Text = _ru ? "Настройка путей и ярлыков..." : "Configuring settings and shortcuts...";
                ConfigureInitialSettings(modelsDir);

                string exePath = Path.Combine(targetDir, "LocalTranslator.exe");

                // Copy installer self as Uninstall.exe and register in Windows Apps & Features
                string uninstallerPath = Path.Combine(targetDir, "Uninstall.exe");
                try
                {
                    string selfExe = Environment.ProcessPath ?? "";
                    if (!string.IsNullOrEmpty(selfExe) && File.Exists(selfExe))
                        File.Copy(selfExe, uninstallerPath, overwrite: true);
                }
                catch { }

                RegisterUninstaller(targetDir, exePath, uninstallerPath);

                if (_cbDesktop.Checked)
                {
                    string desktopLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Local Translator.lnk");
                    CreateShortcut(desktopLnk, exePath, targetDir);
                }

                if (_cbStartMenu.Checked)
                {
                    string smDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Local Translator");
                    Directory.CreateDirectory(smDir);
                    CreateShortcut(Path.Combine(smDir, "Local Translator.lnk"), exePath, targetDir);
                    CreateShortcut(Path.Combine(smDir, "Uninstall Local Translator.lnk"), uninstallerPath, targetDir, "--uninstall");
                }

                using (var runKey = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true))
                {
                    if (_cbAutostart.Checked)
                        runKey?.SetValue("LocalTranslator", $"\"{exePath}\" --tray");
                    else
                        runKey?.DeleteValue("LocalTranslator", false);
                }

                _progressBar.Value = 100;
                _statusLabel.Text = _ru ? "✓ Установка успешно завершена!" : "✓ Installation completed!";

                if (_cbLaunchNow.Checked && File.Exists(exePath))
                {
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = exePath,
                        WorkingDirectory = targetDir,
                        UseShellExecute = true
                    });
                }
                else
                {
                    MessageBox.Show(
                        _ru ? "Local Translator успешно установлен!" : "Local Translator installed successfully!",
                        SetupProgram.AppName,
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Information);
                }

                Close();
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Setup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                _installBtn.Enabled = true;
                _cancelBtn.Enabled = true;
            }
        }

        private void ConfigureInitialSettings(string modelsDir)
        {
            try
            {
                string appDataDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "LocalTranslator");
                Directory.CreateDirectory(appDataDir);
                string cfgFile = Path.Combine(appDataDir, "config.json");

                var dict = new System.Collections.Generic.Dictionary<string, object>();
                if (File.Exists(cfgFile))
                {
                    try
                    {
                        string existing = File.ReadAllText(cfgFile);
                        var parsed = JsonSerializer.Deserialize<System.Collections.Generic.Dictionary<string, object>>(existing);
                        if (parsed != null) dict = parsed;
                    }
                    catch { }
                }

                if (!string.IsNullOrWhiteSpace(modelsDir))
                    dict["models_root_dir"] = modelsDir;
                if (!dict.ContainsKey("ui_language"))
                    dict["ui_language"] = _ru ? "ru" : "en";

                string outJson = JsonSerializer.Serialize(dict, new JsonSerializerOptions { WriteIndented = true });
                File.WriteAllText(cfgFile, outJson);
            }
            catch { }
        }

        private static void RegisterUninstaller(string installDir, string exePath, string uninstallerPath)
        {
            try
            {
                using var key = Registry.CurrentUser.CreateSubKey(SetupProgram.UninstallRegKey);
                key.SetValue("DisplayName", SetupProgram.AppName);
                key.SetValue("DisplayVersion", SetupProgram.AppVersion);
                key.SetValue("Publisher", "PH-CU-S Ecosystem");
                key.SetValue("DisplayIcon", exePath);
                key.SetValue("InstallLocation", installDir);
                key.SetValue("UninstallString", $"\"{uninstallerPath}\" --uninstall");
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
            catch { }
        }

        private static void CreateShortcut(string shortcutPath, string targetExe, string workDir, string args = "")
        {
            try
            {
                Type? shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return;
                dynamic? shell = Activator.CreateInstance(shellType);
                if (shell == null) return;
                dynamic lnk = shell.CreateShortcut(shortcutPath);
                lnk.TargetPath = targetExe;
                lnk.WorkingDirectory = workDir;
                if (!string.IsNullOrEmpty(args)) lnk.Arguments = args;
                lnk.IconLocation = targetExe + ",0";
                lnk.Description = "Local Translator — Offline AI Translator & Voice Dictation";
                lnk.Save();
            }
            catch { }
        }
    }
}
