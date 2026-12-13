// Edge requires an executable. Launch just the installed, isolated Python host.
using System;
using System.Diagnostics;
using System.IO;
class Studio {
    static void Copy(Stream input, Stream output) {
        byte[] buffer = new byte[32768];
        int count;
        try {
            while ((count = input.Read(buffer, 0, buffer.Length)) > 0) {
                output.Write(buffer, 0, count);
                output.Flush();
            }
        } catch (IOException) { }
        finally { try { output.Close(); } catch (IOException) {} }
    }
    static int Main(string[] args) {
        const string origin = "chrome-extension://cakljpcnjfimphkifglkhhilafmkpnmc/";
        if (args.Length == 0 || args[0] != origin) return 2;
        string root = AppDomain.CurrentDomain.BaseDirectory;
        var start = new ProcessStartInfo(File.ReadAllText(Path.Combine(root, "python.txt")).Trim(),
            "-I -B \"" + Path.Combine(root, "mockup_host.py") + "\" " + origin) {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true
        };
        using (Process child = Process.Start(start)) {
            var thread = new System.Threading.Thread(() => Copy(Console.OpenStandardInput(), child.StandardInput.BaseStream));
            thread.IsBackground = true;
            thread.Start();
            Copy(child.StandardOutput.BaseStream, Console.OpenStandardOutput());
            child.WaitForExit();
            return child.ExitCode;
        }
    }
}
