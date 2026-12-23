// A stand-in for Star Citizen in the build's Cockpit check (cockpit_check.py), built as StarCitizen.exe:
// a window that fills the main screen, like the game in Borderless. It writes down when it comes in front
// ("front"), when it no longer is ("back"), and what it is given ("click", "key x").
//   StarCitizen.exe <file to write to>
using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

class Game : Form
{
    readonly string log;

    void Say(string what)
    {
        File.AppendAllText(log, what + "\n");
    }

    Game(string path)
    {
        log = path;
        Text = "Star Citizen";
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        Bounds = Screen.PrimaryScreen.Bounds;
        BackColor = Color.FromArgb(14, 28, 48);
        KeyPreview = true;
        Activated += (s, e) => Say("front");
        Deactivate += (s, e) => Say("back");
        MouseDown += (s, e) => Say("click");
        KeyPress += (s, e) => Say("key " + e.KeyChar);
    }

    [STAThread]
    static void Main(string[] args)
    {
        Application.Run(new Game(args[0]));
    }
}
