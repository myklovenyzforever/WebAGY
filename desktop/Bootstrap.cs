using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

internal static class Paths {
    public static readonly string Root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
    static readonly string Runtime=Path.Combine(Root,"runtime");
    public static readonly string WV = Directory.Exists(Runtime) ? Path.Combine(Runtime,"webview") :
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
        @"Microsoft Office\root\Office16\ADDINS\Microsoft Power Query for Excel Integrated\bin");
    public static readonly string Python = ResolvePython();
    static string ResolvePython() {
        if (Directory.Exists(Runtime)) return Path.Combine(Runtime,@"python\python.exe");
        // Source-only test harnesses copy the host without the distribution.
        var root = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var preferred = Path.Combine(root,@"Programs\Python\Python313\python.exe");
        return File.Exists(preferred) ? preferred : Path.Combine(root,@"Programs\Python\Python312\python.exe");
    }
    public static string Local(bool smoke) { return Path.Combine(Root, smoke ? @"out\desktop-test" : "local"); }

    public static ProcessStartInfo Backend(string mod, string args) {
        if (!File.Exists(Python)) throw new FileNotFoundException("未找到工作台 Python，请重新运行安装程序或完整解压便携包");
        var p = new ProcessStartInfo(Python, "-B -X utf8 -u -m webagy." + mod + " " + args);
        p.WorkingDirectory = Root;
        p.EnvironmentVariables.Remove("PYTHONPATH");
        p.EnvironmentVariables.Remove("PYTHONHOME");
        p.EnvironmentVariables["PYTHONNOUSERSITE"]="1";
        p.UseShellExecute = false;
        p.CreateNoWindow = true;
        p.RedirectStandardInput = p.RedirectStandardOutput = p.RedirectStandardError = true;
        p.StandardOutputEncoding = new UTF8Encoding(false);
        p.StandardErrorEncoding = new UTF8Encoding(false);
        return p;
    }
}

#if NATIVE
public static class NativeHost {
    private const string Origin = "chrome-extension://lnljodmjeadbmcjnfohncfmhbmeimgjg/";
    private static byte[] Read(Stream input, int n) {
        var bytes = new byte[n];
        int pos = 0;
        while (pos < n) {
            int len = input.Read(bytes, pos, n-pos);
            if (len <= 0) throw new EndOfStreamException();
            pos += len;
        }
        return bytes;
    }
    // The persistent port accepts one subscription, and only signals a button press.
    // The extension must claim a fresh desktop ticket separately before a tab reload.
    private static int Watch(Stream input, string profile, bool smoke) {
        byte[] hash;
        using (var sha = System.Security.Cryptography.SHA256.Create())
            hash = sha.ComputeHash(Encoding.UTF8.GetBytes("usage:" + profile));
        string name = @"Local\WebAGY.Quota." + (smoke ? "smoke." : "live.") +
            BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
        using (var bell = new System.Threading.EventWaitHandle(false, System.Threading.EventResetMode.AutoReset, name))
        using (var quit = new System.Threading.ManualResetEvent(false)) {
            var reader = new System.Threading.Thread(delegate() {
                try { input.ReadByte(); } catch { }
                try { quit.Set(); } catch { }
            });
            reader.IsBackground = true;
            reader.Start();
            var output = Console.OpenStandardOutput();
            var events = new System.Threading.WaitHandle[] { quit, bell };
            while (System.Threading.WaitHandle.WaitAny(events) == 1) {
                byte[] msg = Encoding.UTF8.GetBytes("{\"type\":\"quota-button\"}");
                output.Write(BitConverter.GetBytes(msg.Length), 0, 4);
                output.Write(msg, 0, msg.Length);
                output.Flush();
            }
        }
        return 0;
    }
    public static int Main(string[] args) {
        if (args.Length < 1 || args[0] != Origin) return 2;
        try {
            // Chrome's optional --parent-window argument is never forwarded.
            string extra = args.Length == 2 && args[1] == "--smoke"
                ? " --test-data \"" + Paths.Local(true) + "\"" : "";
            var input = Console.OpenStandardInput();
            byte[] header = Read(input, 4);
            int size = BitConverter.ToInt32(header, 0);
            // One bounded, atomic sidebar snapshot. The Python handler enforces lower limits for all other frames.
            if (size <= 0 || size > 131072) return 3;
            var payload = Read(input,size);
            if (size < 128) {
                var ticket = System.Text.RegularExpressions.Regex.Match(Encoding.UTF8.GetString(payload),
                    @"\A\{""type"":""watch-usage"",""profile"":""([a-f0-9]{24})""\}\z");
                if (!ticket.Success) ticket = System.Text.RegularExpressions.Regex.Match(Encoding.UTF8.GetString(payload),
                    @"\A\{""profile"":""([a-f0-9]{24})"",""type"":""watch-usage""\}\z");
                if (ticket.Success) return Watch(input, ticket.Groups[1].Value, extra.Length > 0);
            }
            using (var p = Process.Start(Paths.Backend("native", Origin + extra))) {
                var send = p.StandardInput.BaseStream;
                send.Write(header,0,4);
                send.Write(payload,0,size);
                send.Close();
                if (!p.WaitForExit(15000)) { p.Kill(); return 4; }
                var receive = p.StandardOutput.BaseStream;
                var prefix = Read(receive,4);
                size = BitConverter.ToInt32(prefix,0);
                if(size <= 0 || size > 2048) return 5;
                var response = Read(receive,size);
                var output = Console.OpenStandardOutput();
                output.Write(prefix,0,4);
                output.Write(response,0,size);
                output.Flush();
                return p.ExitCode;
            }
        } catch { return 6; }
    }
}
#else
public static class Bootstrap {
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    public static bool Smoke;
    public static bool Reference;
    public static bool Connect;
    public static int ExitCode;
    public static void Error(Exception ex) {
        ExitCode = 1;
        if (Smoke) {
            Directory.CreateDirectory(Paths.Local(true));
            File.WriteAllText(Path.Combine(Paths.Local(true),"error.txt"),ex.ToString());
        } else {
            MessageBox.Show("WebAGY 无法继续。请重新运行安装器，或完整解压便携包后启动 WebAGY.exe。\n\n" +
                ex.GetBaseException().Message, "WebAGY", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }
    [STAThread] public static int Main(string[] args) {
        Smoke = Array.IndexOf(args,"--smoke") >= 0;
        Reference = Smoke && Array.IndexOf(args,"--reference") >= 0;
        Connect = !Smoke && Array.IndexOf(args,"--connect") >= 0;
        AppDomain.CurrentDomain.AssemblyResolve += delegate(object sender, ResolveEventArgs ev) {
            var lib = new AssemblyName(ev.Name).Name;
            if (lib != "Microsoft.Web.WebView2.Core" && lib != "Microsoft.Web.WebView2.WinForms") return null;
            return Assembly.LoadFrom(Path.Combine(Paths.WV,lib+".dll"));
        };
        try {
            try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) {}
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.ThreadException += delegate(object s, System.Threading.ThreadExceptionEventArgs e) {
                Error(e.Exception); Application.Exit();
            };
            Start();
        } catch (Exception ex) { Error(ex); }
        return ExitCode;
    }
    [System.Runtime.CompilerServices.MethodImpl(System.Runtime.CompilerServices.MethodImplOptions.NoInlining)]
    static void Start() { Application.Run(new Workbench()); }
}
#endif
