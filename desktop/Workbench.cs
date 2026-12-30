using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

internal sealed class Workbench : Form {
    const string Host = "workbench.webagy.invalid";
    const string Page = "https://" + Host + "/index.html";
    readonly bool smoke = Bootstrap.Smoke;
    readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 16000000 };
    readonly string entry;
    CoreWebView2Controller control;
    CoreWebView2 web;
    Process python;
    StreamWriter commands;
    bool closing, workspaceReady, closeAllowed;
    TaskCompletionSource<bool> pendingSave;
    async void SaveBeforeClose(object sender,FormClosingEventArgs e) {
        if (e.CloseReason!=CloseReason.UserClosing || closeAllowed) return;
        if (tray!=null) { e.Cancel=true; Hide(); return; }
        if (!workspaceReady || web==null || python==null || python.HasExited) return;
        e.Cancel=true;
        if (pendingSave!=null) return;
        var save=new TaskCompletionSource<bool>();
        pendingSave=save;
        try {
            bool saved=false;
            try {
                web.PostWebMessageAsJson("{\"flushWorkspace\":true}");
                if (await Task.WhenAny(save.Task,Task.Delay(12000))==save.Task)
                    saved=save.Task.Result;
            } catch (InvalidOperationException) {}
            if (closing || IsDisposed) return;
            if (!saved && (smoke || MessageBox.Show(this,
                "未能保存全部工作现场。现在退出可能丢失最近的编辑。仍要退出吗？",
                "WebAGY",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)) {
                if (!Visible && !smoke) Show();
                return;
            }
            // Do not dispose the WebView from inside its own message handler.
            BeginInvoke((Action)(() => { closeAllowed=true; Close(); }));
        } finally { pendingSave=null; }
    }
    Timer watchdog;
    NotifyIcon tray;
    bool keepAwake;
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern uint SetThreadExecutionState(uint flags);

    void SetTray(bool enabled) {
        if (smoke) return;
        if (enabled && tray==null) {
            tray = new NotifyIcon { Icon = Icon, Text="WebAGY", ContextMenuStrip=new ContextMenuStrip() };
            EventHandler restore=delegate { Show(); if(WindowState==FormWindowState.Minimized) WindowState=FormWindowState.Normal; Activate(); };
            tray.DoubleClick+=restore;
            tray.ContextMenuStrip.Items.Add("打开 WebAGY",null,restore);
            tray.ContextMenuStrip.Items.Add("退出工作台",null,delegate { SetTray(false); Close(); });
            tray.Visible=true;
        } else if (!enabled && tray!=null) {
            tray.Visible=false;
            tray.ContextMenuStrip.Dispose();
            tray.Dispose();
            tray=null;
        }
    }
    [DllImport("user32.dll")] static extern bool ReleaseCapture();
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr hwnd, int msg, IntPtr wp, IntPtr lp);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int key, ref int value, int size);

    public Workbench() {
        entry = Page+(smoke ? "?smoke=1" : Bootstrap.Connect ? "?connect=1" : "");
        Text = "WebAGY";
        BackColor = Color.FromArgb(244,244,244);
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        var desk = Screen.PrimaryScreen.WorkingArea;
        Bounds = smoke ? new Rectangle(-12000,80,1714,918) :
            new Rectangle(desk.X+desk.Width/18,desk.Y+desk.Height/20,desk.Width*8/9,desk.Height*9/10);
        MinimumSize = new Size(820,550);
        if (smoke) ShowInTaskbar = false;
        Shown += Start;
        Resize += delegate {
            if (control!=null && WindowState != FormWindowState.Minimized) control.Bounds=ClientRectangle;
        };
        Activated += delegate { if (control!=null && !smoke) control.MoveFocus(CoreWebView2MoveFocusReason.Programmatic); };
        Move += delegate { if (control!=null) control.NotifyParentWindowPositionChanged(); };
        FormClosing += SaveBeforeClose;
        FormClosed += delegate {
            closing = true;
            SetTray(false);
            if(keepAwake) SetThreadExecutionState(0x80000000);
            if (control!=null) { control.Close(); control=null; }
            if (commands!=null) { try { commands.Close(); } catch {} }
            if (python!=null) python.Dispose();
        };
    }
    protected override bool ShowWithoutActivation { get { return smoke; } }
    protected override CreateParams CreateParams {
        get {
            var p=base.CreateParams;
            p.Style |= 0x00020000 | 0x00010000;
            return p;
        }
    }
    async void Start(object sender,EventArgs ev) {
        try {
            if (smoke) {
                watchdog = new Timer { Interval=100000 };
                watchdog.Tick += delegate { Bootstrap.Error(new Exception("UI self-check timed out")); Close(); };
                watchdog.Start();
            }
            int rounded=2;
            try { DwmSetWindowAttribute(Handle,33,ref rounded,4); } catch {}
            string data = Paths.Local(smoke);
            Directory.CreateDirectory(data);
            python = new Process { StartInfo=Paths.Backend("desktop",smoke?"--smoke":"") };
            python.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) {
                if (closing || IsDisposed || e.Data==null) return;
                try { BeginInvoke((Action)(() => { if (!closing && web!=null) web.PostWebMessageAsJson(e.Data); })); }
                catch (InvalidOperationException) {}
            };
            python.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) {
                if (smoke && !String.IsNullOrEmpty(e.Data))
                    File.AppendAllText(Path.Combine(data,"python.log"),e.Data+"\n");
            };
            python.EnableRaisingEvents = true;
            python.Exited += delegate {
                if (!closing && !IsDisposed) try {
                    BeginInvoke((Action)(() => {
                        if (!closing) { SetTray(false); Bootstrap.Error(new Exception("本机工作进程已退出")); Close(); }
                    }));
                } catch (InvalidOperationException) {}
            };
            python.Start();
            python.BeginOutputReadLine();
            python.BeginErrorReadLine();
            commands = new StreamWriter(python.StandardInput.BaseStream,new UTF8Encoding(false)) { AutoFlush=true };
            CoreWebView2Environment.SetLoaderDllFolderPath(Paths.WV);
            var options = new CoreWebView2EnvironmentOptions("--disable-background-networking --disable-sync --disable-extensions --no-first-run --disable-component-update" + (smoke?" --force-device-scale-factor="+(Bootstrap.Reference?"1.5":"1"):""));
            var env = await CoreWebView2Environment.CreateAsync(null,Path.Combine(data,"webview"),options);
            control = await env.CreateCoreWebView2ControllerAsync(Handle);
            control.Bounds = ClientRectangle;
            control.DefaultBackgroundColor = BackColor;
            web = control.CoreWebView2;
            var settings = web.Settings;
            settings.IsStatusBarEnabled = settings.AreDevToolsEnabled = settings.AreDefaultContextMenusEnabled = false;
            settings.AreHostObjectsAllowed = settings.IsGeneralAutofillEnabled = settings.IsPasswordAutosaveEnabled = false;
            settings.AreBrowserAcceleratorKeysEnabled = settings.IsSwipeNavigationEnabled = false;
            settings.IsZoomControlEnabled = false;
            web.SetVirtualHostNameToFolderMapping(Host, Path.Combine(Paths.Root,"ui"), CoreWebView2HostResourceAccessKind.Deny);
            web.NavigationStarting += delegate(object s,CoreWebView2NavigationStartingEventArgs e) { e.Cancel=e.Uri!=entry; };
            web.NewWindowRequested += delegate(object s,CoreWebView2NewWindowRequestedEventArgs e) { e.Handled=true; };
            web.DownloadStarting += delegate(object s, CoreWebView2DownloadStartingEventArgs e) { e.Cancel=true; };
            web.PermissionRequested += delegate(object s, CoreWebView2PermissionRequestedEventArgs e) {
                e.State=CoreWebView2PermissionState.Deny;
            };
            web.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            web.WebResourceRequested += delegate(object s, CoreWebView2WebResourceRequestedEventArgs e) {
                if (!e.Request.Uri.StartsWith("https://"+Host+"/",StringComparison.Ordinal))
                    e.Response=env.CreateWebResourceResponse(null,403,"Local only","");
            };
            web.WebMessageReceived += Message;
            web.NavigationCompleted += delegate(object s, CoreWebView2NavigationCompletedEventArgs e) {
                if (!e.IsSuccess && !closing) { Bootstrap.Error(new Exception(e.WebErrorStatus.ToString())); Close(); }
            };
            control.IsVisible = true;
            web.Navigate(entry);
        } catch (Exception ex) { Bootstrap.Error(ex); Close(); }
    }
    void Reply(int id,object data) { web.PostWebMessageAsJson(json.Serialize(new { id=id,data=data })); }
    void MaximizeWindow() {
        MaximizedBounds=Screen.FromControl(this).WorkingArea;
        WindowState=WindowState==FormWindowState.Maximized?FormWindowState.Normal:FormWindowState.Maximized;
    }
    async void Message(object sender, CoreWebView2WebMessageReceivedEventArgs e) {
        if (e.Source!=entry || closing) return;
        int id=0;
        try {
            var raw=e.WebMessageAsJson;
            if (raw.Length>5000000) return;
            var msg=json.Deserialize<Dictionary<string,object>>(raw);
            id=Convert.ToInt32(msg["id"]);
            string method=(string)msg["method"];
            var a=(Dictionary<string,object>)msg["args"];
            switch(method) {
                case "workspaceReady":
                    workspaceReady=true; Reply(id,true);return;
                case "workspaceFlushed":
                    Reply(id,true);
                    if (pendingSave!=null) pendingSave.TrySetResult((bool)a["saved"]);
                    return;
                case "zoom":
                    int percent=Convert.ToInt32(a["percent"]);
                    if(percent<75 || percent>150) throw new ArgumentOutOfRangeException();
                    control.ZoomFactor=percent/100.0;
                    Reply(id,Math.Round(control.ZoomFactor*100));return;
                case "behavior":
                    bool awake=(bool)a["awake"];
                    if (!smoke && awake!=keepAwake) {
                        if (SetThreadExecutionState(awake?0x80000001u:0x80000000u)==0) throw new InvalidOperationException();
                        keepAwake=awake;
                    }
                    SetTray((bool)a["tray"]);
                    Reply(id,true);return;
                case "window":
                    string act=(string)a["action"];
                    if(act=="close") { Reply(id,true); Close(); return; }
                    if(act=="min") WindowState=FormWindowState.Minimized;
                    if(act=="max") MaximizeWindow();
                    if(act=="drag" || act=="resize") {
                        int pos=act=="drag"?2:Convert.ToInt32(a["edge"]);
                        if(pos==2 || (pos>=10 && pos<=17 && WindowState==FormWindowState.Normal)) {
                            ReleaseCapture();
                            SendMessage(Handle,0x00A1,(IntPtr)pos,IntPtr.Zero);
                        }
                    }
                    Reply(id,true); return;
                case "choose":
                    if(smoke) { Reply(id,Path.Combine(Paths.Root,@"examples\MOF 吸附")); return; }
                    using(var dialog=new FolderBrowserDialog {Description="选择项目目录。仅在本机预览，原文件保持不变。",ShowNewFolderButton=false}) {
                        Reply(id,dialog.ShowDialog(this)==DialogResult.OK?dialog.SelectedPath:null);
                    }
                    return;
                case "copy":
                    string text=(string)a["text"];
                    if(text.Length>1000000) throw new Exception();
                    if(!smoke && text.Length>0) Clipboard.SetText(text,TextDataFormat.UnicodeText);
                    Reply(id,true); return;
                case "showExports":
                    string dir=Path.Combine(Paths.Local(smoke),"exports");
                    if(!smoke && Directory.Exists(dir)) Process.Start(new ProcessStartInfo(dir){UseShellExecute=true});
                    Reply(id,true); return;
                case "capture":
                    if(!smoke) return;
                    string name=(string)a["name"];
                    if(!System.Text.RegularExpressions.Regex.IsMatch(name,@"^[0-9a-z_-]{1,40}$")) throw new Exception();
                    await Task.Delay(230);
                    using(var stream=File.Create(Path.Combine(Paths.Root,"out",name+".png"))) {
                        await web.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream);
                    }
                    Reply(id,true);return;
                case "smokeSize":
                    if(!smoke) return;
                    Size=new Size(Convert.ToInt32(a["width"]),Convert.ToInt32(a["height"]));
                    await Task.Delay(250);
                    Reply(id,true);return;
                case "finished":
                    if(!smoke) return;
                    closeAllowed=true;
                    File.WriteAllText(Path.Combine(Paths.Local(true),Bootstrap.Reference?"reference.json":"result.json"),json.Serialize(a));
                    if(!(bool)a["ok"]) Bootstrap.ExitCode=1;
                    Close();return;
                default:
                    commands.WriteLine(json.Serialize(msg));
                    return;
            }
        } catch(Exception ex) {
            if(smoke) { Bootstrap.Error(ex); Close(); return; }
            web.PostWebMessageAsJson(json.Serialize(new {id=id,error="本机操作未完成，请检查窗口和权限。"}));
        }
    }
}
