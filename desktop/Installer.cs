using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Collections;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Installer {
    internal sealed class Options {
        public bool Silent, Shortcuts=true, Native=true, WebView=true, Launch=true, Uninstall, Record=true;
        public string Dir, Log, Result;
    }
    internal sealed class Summary {
        public bool ok;
        public string version, error;
        public List<string> warnings=new List<string>();
        public bool installed, native_registered, webview_present;
    }
    const string HostKey=@"Software\Google\Chrome\NativeMessagingHosts\local.webagy.companion";
    const string HostName="local.webagy.companion";
    static readonly string ExeName="WebAGY.exe";
    static Summary report;
    static StreamWriter log;
    static Options opt;
    static Form progress;
    static Label progressText;
    static void Stage(string message){
        if(progress==null)return;
        progressText.Text=message;
        Application.DoEvents();
    }
    static string manifestPath;
    static string installRecord;

    static void Write(string text) {
        if(log!=null){log.WriteLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+" "+text);log.Flush();}
    }
    static string DefaultDir(){return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),@"Programs\WebAGY");}
    static string Full(string path){
        string full=Path.GetFullPath(path);
        return full.Length<=3?full:full.TrimEnd(Path.DirectorySeparatorChar,Path.AltDirectorySeparatorChar);
    }
    static bool Owned(string path,string root){return path!=root&&path.StartsWith(root+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase);}

    static bool WebViewPresent(){
        foreach(var hive in new[]{RegistryHive.LocalMachine,RegistryHive.CurrentUser}){
            try{
                using(var baseKey=RegistryKey.OpenBaseKey(hive,hive==RegistryHive.LocalMachine?RegistryView.Registry32:RegistryView.Registry64))
                using(var key=baseKey.OpenSubKey(@"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")){
                    if(key!=null){object v=key.GetValue("pv");if(v!=null&&v.ToString()!=""&&v.ToString()!="0.0.0.0")return true;}
                }
            }catch(Exception){}
        }
        return false;
    }

    static void RemoveOwnedTree(string path){
        path=Full(path);
        if(!Directory.Exists(path))return;
        // Iterative walk, never following junctions or cloud placeholders.
        var pending=new Stack<string>();pending.Push(path);
        var dirs=new Stack<string>();
        while(pending.Count>0){
            string current=pending.Pop();
            var attributes=File.GetAttributes(current);
            if((attributes&(FileAttributes.ReparsePoint|FileAttributes.Offline))!=0)
                throw new IOException("Refusing linked or offline install path");
            if((attributes&FileAttributes.Directory)==0){File.Delete(current);continue;}
            foreach(var child in Directory.GetFileSystemEntries(current))pending.Push(child);
            dirs.Push(current);
        }
        while(dirs.Count>0)Directory.Delete(dirs.Pop(),false);
    }

    static bool Running(string dir){
        string prefix=Full(dir)+Path.DirectorySeparatorChar;
        foreach(string name in new[]{"WebAGY","WebAGY.Native","python","pythonw","cloudflared-2026.12.2"})
        foreach(var p in Process.GetProcessesByName(name)){
            try{using(p){if(Full(p.MainModule.FileName).StartsWith(prefix,StringComparison.OrdinalIgnoreCase))return true;}}
            catch{}
        }
        return false;
    }

    static void CheckInstall(string dir,bool localAllowed) {
        for(var d=new DirectoryInfo(dir); d!=null; d=d.Parent)
            if(d.Exists&&(d.Attributes&FileAttributes.ReparsePoint)!=0)
                throw new IOException("请使用本机普通目录，不能使用链接或重定向目录。");
        if(!Directory.Exists(dir)||!Directory.EnumerateFileSystemEntries(dir).Any())return;
        string manifest=Path.Combine(dir,"install-manifest.json");
        if(!File.Exists(manifest)||!File.Exists(Path.Combine(dir,ExeName))||
           (File.GetAttributes(manifest)&FileAttributes.ReparsePoint)!=0)
            throw new IOException("目录中已有其他文件。请选择空目录，或使用原安装器创建的目录。");
        var json=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
        var data=json.Deserialize<Dictionary<string,object>>(File.ReadAllText(manifest));
        var allowed=new HashSet<string>(StringComparer.OrdinalIgnoreCase){"install-manifest.json"};
        foreach(var row in ((IEnumerable)data["files"]).Cast<Dictionary<string,object>>()){
            string rel=((string)row["name"]).Replace('/','\\');
            if(!Owned(Full(Path.Combine(dir,rel)),dir)||!allowed.Add(rel))
                throw new IOException("原安装清单无效。");
        }
        if(allowed.Count<100||!allowed.Contains(ExeName)||!allowed.Contains(@"runtime\python\python.exe"))
            throw new IOException("原安装清单不完整。");
        var todo=new Stack<string>();todo.Push(dir);
        while(todo.Count>0)foreach(string file in Directory.EnumerateFileSystemEntries(todo.Pop())){
            var attr=File.GetAttributes(file);
            if((attr&(FileAttributes.ReparsePoint|FileAttributes.Offline))!=0)
                throw new IOException("安装目录中存在链接或离线文件，未替换。");
            string name=file.Substring(dir.Length+1);
            if((attr&FileAttributes.Directory)!=0) {
                if(localAllowed&&name.Equals("local",StringComparison.OrdinalIgnoreCase))continue;
                todo.Push(file);
            }else if(!allowed.Contains(name))throw new IOException("安装目录中有额外文件，请先移走再继续："+name);
        }
    }

    static void Extract(string resource,string destination){
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
        using(var zip=new ZipArchive(stream,ZipArchiveMode.Read,true)){
            int pos=0;
            foreach(var entry in zip.Entries){
                if(++pos%150==0)Stage("正在解压运行库  "+pos+" / "+zip.Entries.Count);
                string name=entry.FullName.Replace('/',Path.DirectorySeparatorChar);
                string target=Full(Path.Combine(destination,name));
                if(!Owned(target,Full(destination))||name.IndexOfAny(new[]{':','*','?','"','<','>','|'})>=0)
                    throw new IOException("Unsafe package entry");
                if(((entry.ExternalAttributes>>16)&0xF000)==0xA000||(entry.ExternalAttributes&0x400)!=0)throw new IOException("Linked package entry");
                if(entry.FullName.EndsWith("/")){Directory.CreateDirectory(target);continue;}
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                using(var input=entry.Open())using(var output=File.Create(target)){
                    input.CopyTo(output,1024*1024);
                }
            }
        }
    }

    static string Hash(string path){
        using(var sha=SHA256.Create())using(var stream=File.OpenRead(path)){
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
        }
    }

    static void VerifyPayload(string dir,JavaScriptSerializer json){
        var data=json.Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(dir,"install-manifest.json")));
        var files=((IEnumerable)data["files"]).Cast<Dictionary<string,object>>().ToList();
        if(files.Count<100)throw new IOException("Incomplete payload manifest");
        var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach(var item in files){
            if(seen.Count%150==0)Stage("正在核对文件  "+seen.Count+" / "+files.Count);
            string name=(string)item["name"];
            if(name.StartsWith("local/",StringComparison.OrdinalIgnoreCase)||!seen.Add(name))throw new IOException("Duplicate package entry");
            string path=Path.Combine(dir,name.Replace('/',Path.DirectorySeparatorChar));
            if(!Owned(Full(path),Full(dir))||!File.Exists(path))throw new IOException("Missing package file");
            long size=Convert.ToInt64(item["size"],System.Globalization.CultureInfo.InvariantCulture);
            var info=new FileInfo(path);
            if(info.Length!=size||Hash(path)!=(string)item["sha256"])throw new IOException("Payload integrity check failed");
        }
    }

    static string CreateShortcut(string path,string dir){
        Type type=Type.GetTypeFromProgID("WScript.Shell");
        dynamic shell=Activator.CreateInstance(type);
        dynamic link=shell.CreateShortcut(path);
        link.TargetPath=Path.Combine(dir,ExeName);
        link.Arguments="--connect";
        link.WorkingDirectory=dir;
        link.IconLocation=Path.Combine(dir,@"assets\WebAGY.ico");
        link.Description="WebAGY · Gemini Web 本机工作台";
        link.Save();
        MarshalRelease(link);MarshalRelease(shell);
        return path;
    }
    static void MarshalRelease(object value){if(value!=null&&System.Runtime.InteropServices.Marshal.IsComObject(value))System.Runtime.InteropServices.Marshal.ReleaseComObject(value);}

    static void Shortcuts(string dir,List<string> previous){
        string desktop=Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        string programs=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),"WebAGY");
        Directory.CreateDirectory(programs);
        foreach(var path in new[]{Path.Combine(desktop,"WebAGY.lnk"),Path.Combine(programs,"WebAGY.lnk")}){
            if(File.Exists(path)){
                Type type=Type.GetTypeFromProgID("WScript.Shell");dynamic shell=Activator.CreateInstance(type);dynamic old=shell.CreateShortcut(path);
                string target=old.TargetPath;string args=old.Arguments;MarshalRelease(old);MarshalRelease(shell);
                if(!String.Equals(Full(target),Full(Path.Combine(dir,ExeName)),StringComparison.OrdinalIgnoreCase)&&
                   !String.Equals(Full(target),Full(Path.Combine(previous.FirstOrDefault()??dir,ExeName)),StringComparison.OrdinalIgnoreCase)){
                    report.warnings.Add("Kept an unrelated shortcut: "+path);continue;
                }
            }
            CreateShortcut(path,dir);
        }
    }

    static void RegisterNative(string dir,List<string> previous){
        using(var key=Registry.CurrentUser.CreateSubKey(HostKey)){
            object current=key.GetValue("");
            if(current!=null){
                string value=current.ToString();
                if(!String.Equals(value,Path.Combine(dir,HostName+".json"),StringComparison.OrdinalIgnoreCase)){
                    report.warnings.Add("Kept an unrelated Chrome Native Messaging registration.");return;
                }
                previous.Add(value);
            }
            key.SetValue("",Path.Combine(dir,HostName+".json"),RegistryValueKind.String);
            report.native_registered=true;
        }
    }

    static void RestoreNative(List<string> previous){
        try{
            if(previous.Count==0)using(var key=Registry.CurrentUser.OpenSubKey(HostKey,true)){if(key!=null)Registry.CurrentUser.DeleteSubKey(HostKey);}
            else using(var key=Registry.CurrentUser.CreateSubKey(HostKey))key.SetValue("",previous[0],RegistryValueKind.String);
        }catch(Exception e){report.warnings.Add("Could not fully restore Native Messaging registration: "+e.Message);}
    }

    static void InstallWebView(string dir){
        if(WebViewPresent()){report.webview_present=true;return;}
        string setup=Path.Combine(dir,@"runtime\bin\MicrosoftEdgeWebview2Setup.exe");
        if(!File.Exists(setup)){report.warnings.Add("WebView2 Runtime is missing and the bundled installer is unavailable.");return;}
        try{
            var p=new ProcessStartInfo(setup,"/silent /install"){UseShellExecute=false,CreateNoWindow=true};
            using(var process=Process.Start(p)){process.WaitForExit();}
            report.webview_present=WebViewPresent();
            if(!report.webview_present)report.warnings.Add("WebView2 Runtime installation was cancelled or could not be verified.");
        }catch(Exception e){report.warnings.Add("WebView2 Runtime installation was cancelled or failed: "+e.Message);}
    }

    static void Perform(){
        string dir=Full(opt.Dir);
        opt.Dir=dir;
        if(dir.Length<4||dir==Path.GetPathRoot(dir)||dir==Environment.GetFolderPath(Environment.SpecialFolder.Windows)||
           dir==Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles)||dir==Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86))
            throw new IOException("Choose a normal per-user installation folder.");
        if(Running(dir))throw new IOException("请在 WebAGY 停止隧道并退出工作台，关闭扩展的固定页同步或退出 Chrome，再尝试升级。");
        bool exists=Directory.Exists(dir);
        CheckInstall(dir,true);
        string parent=Path.GetDirectoryName(dir);
        if(!Directory.Exists(parent))Directory.CreateDirectory(parent);
        string stage=Path.Combine(parent,".webagy-stage-"+Guid.NewGuid().ToString("N"));
        string backup=Path.Combine(parent,".webagy-backup-"+Guid.NewGuid().ToString("N"));
        bool movedOld=false,committed=false;
        var previousNative=new List<string>();
        string localNew=Path.Combine(dir,"local");
        bool keepBackup=false;
        try{
            Write("Extracting payload");
            Directory.CreateDirectory(stage);
            Extract("WebAGY.payload",stage);
            var json=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
            VerifyPayload(stage,json);
            manifestPath=Path.Combine(stage,"install-manifest.json");
            var manifest=json.Deserialize<Dictionary<string,object>>(File.ReadAllText(manifestPath));
            report.version=(string)manifest["version"];
            if(report.version!=typeof(Installer).Assembly.GetName().Version.ToString(3))throw new IOException("Installer and payload versions differ");
            foreach(var name in new[]{ExeName,"WebAGY.Native.exe",HostName+".json",@"runtime\python\python.exe",@"runtime\bin\cloudflared-2026.12.2.exe"}){
                string path=Path.Combine(stage,name.Replace('/',Path.DirectorySeparatorChar));
                if(!File.Exists(path))throw new IOException("Incomplete package");
            }
            Stage("正在更新程序文件…");
            Write("Installing to "+dir);
            CheckInstall(dir,true);
            if(exists){Directory.Move(dir,backup);movedOld=true;}
            try{Directory.Move(stage,dir);}catch{if(movedOld){Directory.Move(backup,dir);movedOld=false;}throw;}
            // From this point the new program is complete. A failure while
            // migrating local data must never cause it to be rolled back and
            // deleted with the previous tree.
            committed=true;
            if(movedOld&&Directory.Exists(Path.Combine(backup,"local"))){
                if(Directory.Exists(localNew))RemoveOwnedTree(localNew);
                try{Directory.Move(Path.Combine(backup,"local"),localNew);}
                catch(Exception e){
                    keepBackup=true;
                    report.warnings.Add("Local data was preserved in the previous-version backup. Restore or move it from: "+Path.Combine(backup,"local"));
                    Write("LOCAL DATA MIGRATION WARNING "+e.Message);
                }
            }
            Write("Installation committed; local data preserved");
        }finally{
            if(Directory.Exists(stage))RemoveOwnedTree(stage);
            if(!committed&&movedOld){
                try{
                    if(Directory.Exists(dir))RemoveOwnedTree(dir);
                    Directory.Move(backup,dir);
                    Write("Previous installation restored");
                }catch(Exception rollback){Write("ROLLBACK NEEDS ATTENTION "+rollback.Message);}
            }
        }
        if(committed){
            if(opt.Record)try{
                Directory.CreateDirectory(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"WebAGY"));
                string record=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"WebAGY","installation.json");
                File.WriteAllText(record,"{\"version\":\""+report.version+"\",\"directory\":"+new JavaScriptSerializer().Serialize(dir)+"}",new UTF8Encoding(false));
                installRecord=record;
            }catch(Exception e){report.warnings.Add("Installation record needs attention: "+e.Message);}
            try{
                if(opt.Native)RegisterNative(dir,previousNative);else report.native_registered=false;
            }catch(Exception e){report.warnings.Add("Chrome host registration needs attention: "+e.Message);}
            try{if(opt.Shortcuts)Shortcuts(dir,new List<string>{backup});}catch(Exception e){report.warnings.Add("Shortcuts need attention: "+e.Message);}
            Stage("正在检查 Microsoft WebView2 Runtime…");
            if(opt.WebView)InstallWebView(dir);else report.webview_present=WebViewPresent();
            if(!keepBackup)try{if(Directory.Exists(backup))RemoveOwnedTree(backup);}catch(Exception e){report.warnings.Add("Previous version backup could not be removed: "+e.Message);}
            report.installed=true;report.ok=true;
        }
    }

    static void Uninstall(){
        string dir=Full(opt.Dir);
        if(Running(dir))throw new IOException("请先停止隧道并退出 WebAGY 和 Chrome。");
        if(!Directory.Exists(dir)||!File.Exists(Path.Combine(dir,ExeName)))throw new IOException("No WebAGY installation found at this path.");
        if(Directory.Exists(Path.Combine(dir,"local"))){
            throw new IOException("请先将安装目录中的 local 文件夹移至安全位置，再卸载。不会删除你的本机数据。");
        }
        CheckInstall(dir,false);
        if(opt.Native)using(var key=Registry.CurrentUser.OpenSubKey(HostKey,true)){
            if(key!=null){
                string value=Convert.ToString(key.GetValue(""));
                if(String.Equals(value,Path.Combine(dir,HostName+".json"),StringComparison.OrdinalIgnoreCase))Registry.CurrentUser.DeleteSubKey(HostKey);
            }
        }
        var links=new List<string>();
        Type type=Type.GetTypeFromProgID("WScript.Shell");
        if(opt.Shortcuts&&type!=null)foreach(var path in new[]{
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),"WebAGY.lnk"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),@"WebAGY\WebAGY.lnk")}){
            try{
                if(!File.Exists(path))continue;
                dynamic shell=Activator.CreateInstance(type);dynamic link=shell.CreateShortcut(path);string target=link.TargetPath;
                MarshalRelease(link);MarshalRelease(shell);
                if(String.Equals(Full(target),Full(Path.Combine(dir,ExeName)),StringComparison.OrdinalIgnoreCase))links.Add(path);
            }catch{}
        }
        foreach(var path in links)File.Delete(path);
        // Local data was checked above. Program files are removed only after
        // that check succeeds.
        RemoveOwnedTree(dir);
        try{
            string record=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"WebAGY","installation.json");
            if(opt.Record)File.WriteAllText(record,"{\"uninstalled\":true,\"directory\":"+new JavaScriptSerializer().Serialize(dir)+"}",new UTF8Encoding(false));
        }catch{}
        report.installed=false;report.ok=true;report.version="uninstalled";
    }

    static Options Parse(string[] args){
        var o=new Options();
        for(int i=0;i<args.Length;i++){
            switch(args[i]){
                case "--silent":o.Silent=true;break;
                case "--dir":o.Dir=args[++i];break;
                case "--log":o.Log=args[++i];break;
                case "--result":o.Result=args[++i];break;
                case "--no-shortcuts":o.Shortcuts=false;break;
                case "--no-native":o.Native=false;break;
                case "--no-webview":o.WebView=false;break;
                case "--no-launch":o.Launch=false;break;
                case "--no-record":o.Record=false;break;
                case "--uninstall":o.Uninstall=true;break;
                case "--help":Console.WriteLine("WebAGY installer. Use --silent --dir PATH --no-shortcuts --no-native --no-webview --no-launch --no-record for isolated validation.");Environment.Exit(0);break;
                default:throw new ArgumentException("Unknown option");
            }
        }
        if(String.IsNullOrWhiteSpace(o.Dir))o.Dir=DefaultDir();
        if(String.IsNullOrWhiteSpace(o.Log))o.Log=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"WebAGY","install.log");
        return o;
    }

    [STAThread]
    public static int Main(string[] args){
        opt=Parse(args);
        report=new Summary();
        Application.EnableVisualStyles();
        if(!opt.Silent){
            progress=new Form{Text="WebAGY",ClientSize=new Size(456,164),BackColor=Color.White,
                FormBorderStyle=FormBorderStyle.FixedDialog,StartPosition=FormStartPosition.CenterScreen,ControlBox=false,
                Font=new Font("Microsoft YaHei UI",10)};
            progressText=new Label{Left=24,Top=68,Width=410,Height=28,Text="正在准备…"};
            progress.Controls.AddRange(new Control[]{new Label{Left=22,Top=18,Width=410,Height=42,
                Text=opt.Uninstall?"正在卸载 WebAGY":"正在安装 WebAGY",Font=new Font("Microsoft YaHei UI",15,FontStyle.Bold)},
                progressText,new ProgressBar{Left=24,Top=110,Width=408,Style=ProgressBarStyle.Marquee,Height=9}});
            progress.Show();Application.DoEvents();
        }
        try{
            Directory.CreateDirectory(Path.GetDirectoryName(Full(opt.Log)));
            log=new StreamWriter(new FileStream(opt.Log,FileMode.Append,FileAccess.Write,FileShare.ReadWrite)){AutoFlush=true};
            Write("Installer "+Assembly.GetExecutingAssembly().GetName().Version);
            if(opt.Uninstall)Uninstall();else Perform();
        }catch(Exception e){
            report.ok=false;report.error=e.GetBaseException().Message;Write("ERROR "+report.error);
        }finally{
            if(progress!=null){progress.Close();progress.Dispose();}
            if(log!=null)log.Dispose();
            if(!String.IsNullOrWhiteSpace(opt.Result)){
                string json=new JavaScriptSerializer().Serialize(report);
                File.WriteAllText(opt.Result,json,new UTF8Encoding(false));
            }
        }
        if(opt.Silent){
            Console.WriteLine(new JavaScriptSerializer().Serialize(report));return report.ok?0:1;
        }
        using(var form=new Form{
            Text=report.ok?(opt.Uninstall?"WebAGY 已卸载":"WebAGY 安装完成"):"WebAGY 安装未完成",
            ClientSize=new Size(560,320),StartPosition=FormStartPosition.CenterScreen,FormBorderStyle=FormBorderStyle.FixedDialog,
            MaximizeBox=false,MinimizeBox=false,BackColor=Color.White,Font=new Font("Microsoft YaHei UI",10)}){
            var title=new Label{Left=28,Top=24,Width=500,Height=34,Text=report.ok?(opt.Uninstall?"程序已移除。备份仍在原处。":"安装完成，打开 WebAGY 即可开始配置。"):"安装没有完成",Font=new Font("Microsoft YaHei UI",15,FontStyle.Bold)};
            var detail=new TextBox{Left=28,Top=74,Width=500,Height=150,Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,BorderStyle=BorderStyle.None};
            detail.Text=report.ok?String.Join(Environment.NewLine,report.warnings)+Environment.NewLine+Environment.NewLine+"安装位置："+Full(opt.Dir):report.error;
            var close=new Button{Left=390,Top=260,Width=138,Height=36,Text="关闭",DialogResult=DialogResult.OK};
            var launch=new Button{Left=236,Top=260,Width=138,Height=36,Text="打开 WebAGY",DialogResult=DialogResult.OK};
            launch.Click+=delegate{if(report.ok&&!opt.Uninstall&&opt.Launch)try{Process.Start(new ProcessStartInfo(Path.Combine(Full(opt.Dir),ExeName),"--connect"){WorkingDirectory=Full(opt.Dir)});}catch{}};
            launch.Visible=report.ok&&!opt.Uninstall&&opt.Launch;
            close.Click+=delegate{form.Close();};
            launch.Click+=delegate{form.Close();};
            form.Controls.AddRange(new Control[]{title,detail,close,launch});form.AcceptButton=report.ok&&!opt.Uninstall&&opt.Launch?launch:close;
            Application.Run(form);
        }
        return report.ok?0:1;
    }
}
