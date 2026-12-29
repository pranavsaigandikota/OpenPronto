using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

namespace OpenPronto
{
    static class Program
    {
        [STAThread]
        static void Main(string[] args)
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string pythonw = Path.Combine(root, ".venv", "Scripts", "pythonw.exe");
            string setupDone = Path.Combine(root, ".venv", "setup-complete");
            string mainPy = Path.Combine(root, "main.py");
            string installScript = Path.Combine(root, "scripts", "install_openpronto.ps1");

            if (!File.Exists(mainPy))
            {
                MessageBox.Show(
                    "OpenPronto could not find its app files in:\n" + root,
                    "OpenPronto",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return;
            }

            if (!File.Exists(pythonw) || !File.Exists(setupDone))
            {
                DialogResult choice = MessageBox.Show(
                    "Welcome to OpenPronto!\n\nPronto needs to finish setting up before it can start. This downloads what it needs and can take several minutes. Start setup now?",
                    "OpenPronto Setup",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Information
                );
                if (choice != DialogResult.Yes) return;

                if (!File.Exists(installScript))
                {
                    MessageBox.Show(
                        "Setup script not found:\n" + installScript,
                        "OpenPronto",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return;
                }

                try
                {
                    ProcessStartInfo setupInfo = new ProcessStartInfo
                    {
                        FileName = "powershell.exe",
                        Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + installScript + "\" -NonInteractive",
                        WorkingDirectory = root,
                        UseShellExecute = true
                    };
                    using (Process p = Process.Start(setupInfo))
                    {
                        if (p != null) p.WaitForExit();
                    }
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        "Setup could not start:\n" + ex.Message,
                        "OpenPronto",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                }
                return;
            }

            string extraArgs = args.Length > 0 ? string.Join(" ", args) : "--workspace";
            ProcessStartInfo launchInfo = new ProcessStartInfo
            {
                FileName = pythonw,
                Arguments = "\"" + mainPy + "\" " + extraArgs,
                WorkingDirectory = root,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            launchInfo.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";

            try
            {
                Process.Start(launchInfo);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "OpenPronto failed to start:\n" + ex.Message,
                    "OpenPronto",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
