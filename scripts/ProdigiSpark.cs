// Per-user Edge native messaging host. No network, clipboard, files or logging.
using System;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Automation;

internal static class ProdigiSpark {
    const string Origin = "chrome-extension://cakljpcnjfimphkifglkhhilafmkpnmc/";
    static readonly string Spark = Path.Combine(Environment.GetFolderPath(
        Environment.SpecialFolder.LocalApplicationData), @"Programs\SparkDesktop\Spark Desktop.exe");

    internal static string MatchSubject(string label, DateTime since, DateTime now) {
        var match = Regex.Match(label, @"^From: Prodigi, Subject: Prodigi verification code: ([0-9]{6}), Date: (\d{1,2} [A-Za-z]{3}, \d{1,2}:\d{2} [AP]M)(?:,|$)");
        DateTime stamp;
        if (!match.Success || !DateTime.TryParseExact(match.Groups[2].Value + " " + since.Year,
            "d MMM, h:mm tt yyyy", CultureInfo.InvariantCulture, DateTimeStyles.None, out stamp)) return null;
        var minute = since.Date.AddHours(since.Hour).AddMinutes(since.Minute);
        if (stamp < minute || stamp > now || since > now || now - since > TimeSpan.FromMinutes(3)) return null;
        return match.Groups[1].Value;
    }

    static AutomationElement[] Elements(AutomationElement root, ControlType type) {
        return root.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, type))
            .Cast<AutomationElement>().ToArray();
    }

    static bool Invoke(AutomationElement element) {
        object action;
        if (element == null || !element.TryGetCurrentPattern(InvokePattern.Pattern, out action)) return false;
        ((InvokePattern)action).Invoke();
        return true;
    }

    static bool OpenNotifications(AutomationElement root) {
        var labels = Elements(root, ControlType.Text).Where(x => x.Current.Name == "Notifications").ToArray();
        if (labels.Length != 1) return false;
        var node = labels[0];
        for (int i = 0; i < 4 && node != null; i++) {
            var type = node.Current.ControlType;
            if ((type == ControlType.Button || type == ControlType.Hyperlink || type == ControlType.ListItem)
                && node.Current.Name.StartsWith("Notifications", StringComparison.Ordinal)) return Invoke(node);
            node = TreeWalker.ControlViewWalker.GetParent(node);
        }
        return false;
    }

    static string Lookup(DateTime since) {
        if (!File.Exists(Spark) || since > DateTime.Now || DateTime.Now - since > TimeSpan.FromMinutes(3)) return null;
        Process.Start(new ProcessStartInfo(Spark) { UseShellExecute = false });
        bool switched = false, opened = false;
        var watch = Stopwatch.StartNew();
        while (watch.Elapsed.TotalSeconds < 85 && DateTime.Now - since < TimeSpan.FromMinutes(3)) {
            Thread.Sleep(1500);
            var app = Process.GetProcessesByName("Spark Desktop").SingleOrDefault(p =>
                p.MainWindowHandle != IntPtr.Zero && String.Equals(p.MainModule.FileName, Spark, StringComparison.OrdinalIgnoreCase));
            if (app == null) continue;
            var root = AutomationElement.FromHandle(app.MainWindowHandle);
            var buttons = Elements(root, ControlType.Button);
            var account = buttons.SingleOrDefault(b => Regex.IsMatch(b.Current.Name, @"^Sports Cave AU account(?:,|$)"));
            if (account == null) continue;
            if (!account.Current.Name.StartsWith("Sports Cave AU account, selected", StringComparison.Ordinal)) {
                if (switched || !Invoke(account)) return null;
                switched = true;
                continue;
            }
            var links = Elements(root, ControlType.Hyperlink);
            var codes = links.Select(x => MatchSubject(x.Current.Name, since, DateTime.Now))
                .Where(x => x != null).Distinct().ToArray();
            if (codes.Length > 1) return null;
            if (codes.Length == 1 && account.Current.Name.StartsWith("Sports Cave AU account, selected", StringComparison.Ordinal))
                return codes[0];
            if (!opened) {
                var notifications = buttons.Concat(links).FirstOrDefault(b =>
                    Regex.IsMatch(b.Current.Name, @"^Notifications(?:$|,| \d)"));
                opened = Invoke(notifications) || OpenNotifications(root);
            }
        }
        return null;
    }

    [MTAThread]
    public static void Main(string[] args) {
        if (args.Length < 1 || args[0] != Origin) return;
        string code = null;
        try {
            var reader = new BinaryReader(Console.OpenStandardInput());
            int length = reader.ReadInt32();
            if (length < 1 || length > 128) return;
            var request = Regex.Match(Encoding.UTF8.GetString(reader.ReadBytes(length)), "^\\{\"since\":([0-9]{13})\\}$");
            if (request.Success) code = Lookup(new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc)
                .AddMilliseconds(long.Parse(request.Groups[1].Value)).ToLocalTime());
        } catch { /* Manual verification remains available. */ }
        var bytes = Encoding.UTF8.GetBytes(code == null ? "{}" : "{\"code\":\"" + code + "\"}");
        using (var writer = new BinaryWriter(Console.OpenStandardOutput())) {
            writer.Write(bytes.Length);
            writer.Write(bytes);
        }
    }
}
