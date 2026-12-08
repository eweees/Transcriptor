using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Reflection;

[assembly: AssemblyTitle("Расшифровка записей")]
[assembly: AssemblyDescription("Расшифровка записей")]
[assembly: AssemblyProduct("Расшифровка записей")]
[assembly: AssemblyFileVersion("1.5.0.0")]
[assembly: AssemblyVersion("1.5.0.0")]

internal static class Launcher
{
    [STAThread]
    private static void Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try
        {
            string python = Path.Combine(root, "runtime", "pythonw.exe");
            string app = Path.Combine(root, "Studio.pyw");
            var start = new ProcessStartInfo(python);
            start.Arguments = "-s -X utf8 " + Quote(app);
            if (args.Length != 0)
                start.Arguments += " " + Quote(Path.GetFullPath(args[0]));
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.EnvironmentVariables.Remove("PYTHONHOME");
            start.EnvironmentVariables.Remove("PYTHONPATH");
            var installed = Directory.GetParent(root.TrimEnd(Path.DirectorySeparatorChar));
            if (installed != null &&
                File.Exists(Path.Combine(installed.FullName, "venv", "Scripts", "python.exe")) &&
                File.Exists(Path.Combine(installed.FullName, "NeMoSpeech", "bin", "nemo-speech.exe")) &&
                File.Exists(Path.Combine(installed.FullName, "GigaAM", "model.safetensors")))
                start.EnvironmentVariables["STUDIO_CUDA_ASSETS"] = installed.FullName;
            Process.Start(start);
        }
        catch (Exception exception)
        {
            MessageBox.Show("Не удалось запустить приложение. Распакуйте весь архив перед запуском.\n\n"
                + exception.Message, "Расшифровка записей", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private static string Quote(string argument)
    {
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char character in argument)
        {
            if (character == '\\') { slashes++; continue; }
            if (character == '"') result.Append('\\', slashes + 1);
            result.Append('\\', slashes);
            result.Append(character);
            slashes = 0;
        }
        return result.Append('\\', slashes * 2).Append('"').ToString();
    }
}
