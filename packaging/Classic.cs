using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("SM5 Commander Classic")]
[assembly: AssemblyProduct("SM5 Commander Classic")]
[assembly: AssemblyVersion("1.1.2.0")]
[assembly: AssemblyFileVersion("1.1.2.0")]

internal static class Classic
{
    const string Title = "SM5 Commander Classic";
    const string Exe = "SM5_WIN.exe";
    const string GameHash = "e4a2e2a1fdef3b6ea7244512c623691e671bc7f74a38b3f1d8bb327715eb6c74";
    static readonly string Settings = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SM5-Commander-Classic", "game.txt");
    static readonly Dictionary<string,string> Files = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
    static bool quiet, edit, select;
    static string game;

    static Stream Resource(string name)
    {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }

    static string Hash(string path)
    {
        using (var f = File.OpenRead(path))
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(f)).Replace("-", "").ToLowerInvariant();
    }

    static void ReadManifest()
    {
        using (var input = new StreamReader(Resource("files.sha256"), Encoding.UTF8)) {
            string line;
            while ((line = input.ReadLine()) != null)
                Files.Add(line.Substring(65), line.Substring(0, 64));
        }
    }

    static string ChooseGame()
    {
        string beside = AppDomain.CurrentDomain.BaseDirectory;
        if (!select && File.Exists(Path.Combine(beside, Exe))) return beside;
        if (!select && File.Exists(Settings)) {
            string saved = File.ReadAllText(Settings, Encoding.UTF8).Trim();
            if (Path.IsPathRooted(saved) && File.Exists(Path.Combine(saved, Exe))) return saved;
        }
        if (quiet) throw new ArgumentException("Use --check --game <game folder>.");
        using (var dialog = new OpenFileDialog()) {
            dialog.Title = "选择繁体中文版游戏 · Select SM5_WIN.exe";
            dialog.Filter = "SM5_WIN.exe|SM5_WIN.exe";
            dialog.CheckFileExists = true;
            dialog.RestoreDirectory = true;
            if (dialog.ShowDialog() != DialogResult.OK) return null;
            if (!String.Equals(Path.GetFileName(dialog.FileName), Exe, StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("请选择 SM5_WIN.exe。Select SM5_WIN.exe.");
            return Path.GetDirectoryName(dialog.FileName);
        }
    }

    static ProcessStartInfo Runtime(string home, bool windowed, string args)
    {
        string runtime = Path.Combine(home, "runtime");
        var info = new ProcessStartInfo(Path.Combine(runtime, windowed ? "pythonw.exe" : "python.exe"),
                                        "-E -B -X utf8 " + args);
        info.WorkingDirectory = home;
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(runtime, "tcl", "tcl8.6");
        info.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(runtime, "tcl", "tk8.6");
        info.EnvironmentVariables.Remove("PYTHONHOME");
        info.EnvironmentVariables.Remove("PYTHONPATH");
        return info;
    }

    static void Check(string home)
    {
        var info = Runtime(home, false, "classic_setup.py --check");
        info.RedirectStandardError = true;
        info.StandardErrorEncoding = Encoding.UTF8;
        using (var process = Process.Start(info)) {
            string problem = process.StandardError.ReadToEnd();
            process.WaitForExit();
            if (process.ExitCode != 0)
                throw new InvalidDataException("游戏检查失败。Game check failed.\n" + problem.Trim());
        }
    }

    static void Verify(string home, bool initial)
    {
        if ((File.GetAttributes(home) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("CommanderClassic must be a regular folder.");
        foreach (var item in Files) {
            // Deployments and user options are editable after first launch.
            if (!initial && (item.Key.StartsWith("Deployments/") || item.Key.StartsWith("docs/")
                || item.Key == "more-models.on" || item.Key == "README.md")) continue;
            string path = Path.Combine(home, item.Key);
            if (!File.Exists(path) || Hash(path) != item.Value)
                throw new InvalidDataException("文件不同，未覆盖。Existing files preserved.\n" +
                    path + "\n请先还原游戏并备份旧目录。Restore the game and back up the old folder first.");
        }
    }

    static void Install(string home)
    {
        string temp = Path.Combine(game, "Classic-Setup-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(temp);
        try {
            using (var data = Resource("classic.zip"))
            using (var zip = new ZipArchive(data, ZipArchiveMode.Read)) {
                foreach (var entry in zip.Entries) {
                    string dest = Path.GetFullPath(Path.Combine(temp, entry.FullName));
                    if (!Files.ContainsKey(entry.FullName) ||
                        !dest.StartsWith(temp + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException(entry.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    using (var input = entry.Open())
                    using (var file = new FileStream(dest, FileMode.CreateNew, FileAccess.Write))
                        input.CopyTo(file);
                }
            }
            Verify(temp, true);
            Check(temp);
            // After the child check exits, a transient Windows file handle
            // can still prevent the final directory rename. Never merge with
            // an existing installation or retry unrelated filesystem errors.
            for (int attempt = 0; ; attempt++) {
                try { Directory.Move(temp, home); break; }
                catch (IOException ex) {
                    int code = ex.HResult & 65535;
                    if ((code != 5 && code != 32 && code != 33) ||
                        attempt >= 12 || Directory.Exists(home)) throw;
                }
                catch (UnauthorizedAccessException) {
                    if (attempt >= 12 || Directory.Exists(home)) throw;
                }
                Thread.Sleep(200);
            }
        } finally {
            // Only this launch's unpublished, randomly named staging folder.
            if (Directory.Exists(temp) && (File.GetAttributes(temp) & FileAttributes.ReparsePoint) == 0)
                Directory.Delete(temp, true);
        }
    }

    // Accept released 1.1.0 and 1.1.1 sources, including partially upgraded
    // installations. Hash and path must match the same manifest entry.
    // Validate the whole installation before replacing any file. A retry can
    // finish an interrupted upgrade because each file has its own checksum.
    static void Upgrade(string home)
    {
        if ((File.GetAttributes(home) & FileAttributes.ReparsePoint) != 0 ||
            (File.GetAttributes(Path.Combine(home, "src")) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("Use a regular CommanderClassic folder.");
        var known = new HashSet<string>(StringComparer.Ordinal);
        using (var reader = new StreamReader(Resource("upgrade.sha256"), Encoding.UTF8)) {
            string line;
            while ((line = reader.ReadLine()) != null)
                known.Add(line);
        }
        var updates = new Dictionary<string,string>();
        foreach (var item in Files) {
            string name = item.Key;
            if (name.StartsWith("Deployments/") || name.StartsWith("docs/") ||
                name == "more-models.on" || name == "README.md") continue;
            string path = Path.Combine(home, name);
            bool exists = File.Exists(path);
            string current = exists ? Hash(path) : null;
            if (current == item.Value) continue;
            bool added = name == "src/story_control.py" || name == "src/story_cases.py" ||
                         name == "src/guandu_pressure.py" || name == "src/player_company.py" ||
                         name == "src/player_options.py";
            if (exists ? (!known.Contains(current + " " + name) ||
                (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                : (!added || Directory.Exists(path)))
                throw new InvalidDataException("文件不同，未覆盖。Existing files preserved.\n" + path);
            updates.Add(name, current);
        }
        if (updates.Count == 0) return;
        if (Process.GetProcessesByName("SM5_WIN").Length > 0)
            throw new InvalidOperationException("请先关闭游戏。Close SM5 before updating.");
        string backup = Path.Combine(home, "Classic-before-1.1.2-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(backup);
        using (var data = Resource("classic.zip"))
        using (var zip = new ZipArchive(data, ZipArchiveMode.Read)) {
            // Verify every replacement before touching any existing source.
            foreach (string name in updates.Keys) {
                string staged = Path.Combine(backup, Path.GetFileName(name)) + ".new";
                using (var input = zip.GetEntry(name).Open())
                using (var output = new FileStream(staged, FileMode.CreateNew, FileAccess.Write))
                    input.CopyTo(output);
                if (Hash(staged) != Files[name]) throw new InvalidDataException("Invalid update " + name);
            }
            foreach (string name in updates.Keys) {
                string dest = Path.Combine(home, name);
                string saved = Path.Combine(backup, Path.GetFileName(name));
                string staged = saved + ".new";
                if (updates[name] != null) {
                    if ((File.GetAttributes(dest) & FileAttributes.ReparsePoint) != 0 ||
                        Hash(dest) != updates[name]) throw new IOException("Changed during update " + name);
                    File.Replace(staged, dest, saved);
                } else File.Move(staged, dest);
            }
        }
    }

    static string Prepare()
    {
        ReadManifest();
        if (!File.Exists(Path.Combine(game, Exe)) || Hash(Path.Combine(game, Exe)) != GameHash)
            throw new InvalidDataException("游戏版本不符。Select the supported Traditional Chinese PC edition.");
        string home = Path.Combine(game, "CommanderClassic");
        if (Directory.Exists(home)) {
            Upgrade(home);
            if (quiet) Check(home);
        } else {
            Install(home);
        }
        return home;
    }

    static string WithProgress()
    {
        if (quiet) return Prepare();
        using (var form = new Form()) {
            form.Text = Title;
            form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            form.FormBorderStyle = FormBorderStyle.FixedDialog;
            form.StartPosition = FormStartPosition.CenterScreen;
            form.ControlBox = false;
            form.ClientSize = new Size(400, 88);
            form.Controls.Add(new Label { Text = "正在准备军令…    Preparing Commander Classic…",
                Left=20, Top=17, Width=362, Height=25 });
            form.Controls.Add(new ProgressBar { Left=20, Top=49, Width=360, Height=15,
                Style=ProgressBarStyle.Marquee });
            Task<string> task = Task.Run(new Func<string>(Prepare));
            using (var timer = new System.Windows.Forms.Timer { Interval=100 }) {
                timer.Tick += delegate { if (task.IsCompleted) form.Close(); };
                timer.Start();
                form.ShowDialog();
            }
            return task.GetAwaiter().GetResult();
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        try {
            bool explicitPath = false;
            for (int i=0; i<args.Length; i++) {
                if (args[i] == "--check") quiet = true;
                else if (args[i] == "--edit") edit = true;
                else if (args[i] == "--select") select = true;
                else if (args[i] == "--game" && i+1 < args.Length) {
                    game = Path.GetFullPath(args[++i]);
                    explicitPath = true;
                } else throw new ArgumentException("Expected --game <folder>, --select, --check or --edit.");
            }
            if ((Control.ModifierKeys & Keys.Shift) != 0) select = true;
            if (game == null) game = ChooseGame();
            if (game == null) return 0;
            bool first;
            using (var gate = new Mutex(true, @"Local\SM5_Commander_Classic_1_1", out first)) {
                if (!first) throw new InvalidOperationException("军令正在运行。Commander Classic is already running.");
                string home = WithProgress();
                if (quiet) return 0;
                if (!explicitPath) {
                    try {
                        Directory.CreateDirectory(Path.GetDirectoryName(Settings));
                        File.WriteAllText(Settings, game, Encoding.UTF8);
                    } catch (IOException) { } catch (UnauthorizedAccessException) { }
                }
                using (var child = Process.Start(Runtime(home, true, edit ? "launch.pyw --edit" : "launch.pyw"))) {
                    child.WaitForExit();
                    if (child.ExitCode != 0) throw new InvalidOperationException(
                        "启动失败。Launch failed. Check CommanderClassic\\last-session.log.");
                }
            }
            return 0;
        } catch (Exception ex) {
            string message = ex.Message;
            if (ex is UnauthorizedAccessException)
                message += "\n请使用可写的游戏目录。Use a writable game directory.";
            if (quiet) Console.Error.WriteLine(message);
            else MessageBox.Show(message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
