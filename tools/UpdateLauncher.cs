using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;

[assembly: AssemblyTitle("Обновление Расшифровки записей")]
[assembly: AssemblyFileVersion("1.5.0.0")]

internal static class UpdateLauncher
{
    private const string PreviousLauncher = "FBAA379ACDC2FED969F8AF5BA580B961E89B05FD3BBFEC3A3FC87D253735122B";
    private const string PreviousReadme = "95EE506A910B257DDFF2DEA872E8229AF4AEFDA4E8B8A89EF83CEFDD26D7E5D0";
    private const string AppName = "Расшифровка записей";

    [STAThread]
    private static int Main(string[] args)
    {
        bool scripted = args.Length == 2 && args[0] == "--apply";
        try
        {
            string root;
            if (scripted)
                root = args[1];
            else
            {
                Application.EnableVisualStyles();
                if (MessageBox.Show("Закройте приложение. Затем выберите его папку TranscriptionStudio.\n\n"
                    + "Внутри должны быть Studio.pyw, runtime и модели.", AppName,
                    MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK)
                    return 0;
                using (var dialog = new FolderBrowserDialog())
                {
                    dialog.Description = "Папка приложения, в которой лежат Studio.pyw и runtime";
                    dialog.ShowNewFolderButton = false;
                    if (dialog.ShowDialog() != DialogResult.OK) return 0;
                    root = dialog.SelectedPath;
                }
            }
            string backup = Apply(Path.GetFullPath(root));
            if (!scripted)
                MessageBox.Show("Обновление установлено. Теперь открывайте TranscriptionStudio.exe.\n\n"
                    + "Копия прежних файлов сохранена в " + Path.GetFileName(backup) + ".",
                    AppName, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }
        catch (Exception exception)
        {
            if (scripted) Console.Error.WriteLine(exception);
            else MessageBox.Show(exception.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static string Apply(string root)
    {
        foreach (string required in new[] { "Studio.pyw", @"runtime\pythonw.exe", @"GigaAM\model.safetensors" })
            if (!File.Exists(Path.Combine(root, required)))
                throw new IOException("Выберите папку установленного приложения TranscriptionStudio. Не найдено " + required);

        string backup = Path.Combine(root, "update-backup-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fff"));
        Directory.CreateDirectory(backup);
        var touched = new List<string>();
        try
        {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("studio-update.zip"))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Read))
            {
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    string relative = entry.FullName == "scripts/transcribe.py" ? @"scripts\transcribe.py" : entry.Name;
                    if ((relative == entry.Name && entry.FullName != entry.Name) || String.IsNullOrEmpty(entry.Name))
                        throw new IOException("Обновление содержит неожиданный путь.");
                    string target = Path.Combine(root, relative);
                    if (File.Exists(target))
                    {
                        string saved = Path.Combine(backup, relative);
                        Directory.CreateDirectory(Path.GetDirectoryName(saved));
                        File.Copy(target, saved);
                    }
                    touched.Add(relative);
                    using (Stream input = entry.Open())
                    using (var output = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None))
                        input.CopyTo(output);
                }
            }
            foreach (string oldFile in Directory.GetFiles(root, "*", SearchOption.TopDirectoryOnly))
            {
                string ext = Path.GetExtension(oldFile).ToLowerInvariant();
                if (ext != ".txt" && ext != ".exe")
                    continue;
                long length = new FileInfo(oldFile).Length;
                if (ext == ".exe" && length != 5120 || ext == ".txt" && length > 5000) continue;
                string hash;
                using (var sha = SHA256.Create())
                using (var stream = File.OpenRead(oldFile))
                    hash = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
                if (hash == PreviousLauncher || hash == PreviousReadme)
                {
                    File.Move(oldFile, Path.Combine(backup, Path.GetFileName(oldFile)));
                    touched.Add(Path.GetFileName(oldFile));
                }
            }
            return backup;
        }
        catch
        {
            foreach (string name in touched)
            {
                string target = Path.Combine(root, name);
                string saved = Path.Combine(backup, name);
                if (File.Exists(saved)) File.Copy(saved, target, true);
                else if (File.Exists(target)) File.Delete(target);
            }
            throw;
        }
    }
}
