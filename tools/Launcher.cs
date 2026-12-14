// Small .NET Framework GUI shim. The Python application handles local video processing and optional API calls.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("唇迹")]
[assembly: AssemblyDescription("唇迹 · 本地唇语识别")]
[assembly: AssemblyProduct("LipTrace")]
[assembly: AssemblyVersion("1.4.0.0")]

internal static class Launcher
{
    [STAThread]
    public static int Main(string[] args)
    {
        bool check = args.Length == 1 && args[0] == "--check";
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string home = Environment.GetEnvironmentVariable("LIPREADER_HOME");
            if (String.IsNullOrWhiteSpace(home))
                home = Directory.Exists(@"D:\") ? @"D:\CodexData\LipReader" : Path.Combine(root, "runtime");
            home = Path.GetFullPath(home);
            string interpreter = Path.Combine(home, @"runtime\Scripts\pythonw.exe");
            string app = Path.Combine(root, "app.py");
            if (!File.Exists(app) || !File.Exists(Path.Combine(root, @"web\index.html")))
                throw new FileNotFoundException("请把唇迹.exe 和项目内的其他文件保存在同一个文件夹中。");
            if (!File.Exists(interpreter))
                throw new FileNotFoundException("没有找到本地运行环境。请双击同目录中的“安装或修复.cmd”。");
            var start = new ProcessStartInfo(interpreter, "-E -s -B -X utf8 \"" + app + "\"" + (check ? " --check" : ""));
            start.WorkingDirectory = root;
            start.CreateNoWindow = true;
            start.UseShellExecute = false;
            start.EnvironmentVariables["LIPREADER_HOME"] = home;
            using (var child = Process.Start(start))
            {
                if (child == null) throw new InvalidOperationException("无法启动本地环境。");
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception e)
        {
            if (!check)
                MessageBox.Show(e.Message, "唇迹 · 启动提示", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
