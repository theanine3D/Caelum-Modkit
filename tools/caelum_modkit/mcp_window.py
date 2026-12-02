"""File > MCP Settings…: the Modkit's MCP server (mcp_server.py) and how to connect an AI agent to it.

The window turns the server on and off (kept for the next start), sets its port, shows the access token (Copy, New
Token), and bounds what an agent may do: change the project, write files, and where files may be written. Help opens
the setup instructions with this installation's own address, token and command, each with a Copy button.
One window at a time (gui.Modkit.mcp_settings_window).
"""
import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import mcp_server, uistate

INTRO = ("An AI agent that supports MCP (Model Context Protocol) can connect to this Modkit and work in it for you: find "
         "and export assets, edit cards and story chapters, add new ones, import models, scenes, animations and textures "
         "you edited in Blender or a picture editor, and build the modpack. You see each change here, and each change is "
         "one Undo step. The server listens on this computer only.")

HELP_PARTS = (
    ("heading", "WHAT IT IS"),
    ("text", "The Modkit can run an MCP server (Model Context Protocol). An AI agent that supports MCP, such as Claude Code, "
             "Claude Desktop, Cursor or VS Code, connects to the running Modkit and works in it for you. It can find and "
             "export assets, edit cards and story chapters, add new cards and chapters, and build the modpack. It can also "
             "import what you edited outside the Modkit: scenes, characters, and the models of NPCs, cards and props with "
             "their animations from Blender (GLB files), and textures and card art from PNG pictures. It makes the same "
             "checks as the Modkit's own Import and Replace buttons. You see every change in the Modkit's window, and each "
             "change is one Undo step."),
    ("heading", "TURN IT ON"),
    ("text", "1. In File > MCP Settings…, tick \"Run the MCP server\" and press Apply. The status line shows the address.\n"
             "2. Open your disc and your project in the Modkit (the agent can also open or make a project).\n"
             "3. Keep the Modkit open while the agent works."),
    ("heading", "CONNECT YOUR AGENT"),
    ("text", "There are two ways. Use the one your agent supports; the buttons below copy each piece."),
    ("subheading", "A. By address (HTTP)"),
    ("text", "Give the agent the address and the access token. The token goes in a header named Authorization, with "
             "the word Bearer before it."),
    ("label", "Claude Code: run this once in a terminal:"),
    ("snippet", "claude"),
    ("label", "Agents with a JSON configuration file (the key names can differ; see your agent's MCP documentation):"),
    ("snippet", "http_json"),
    ("subheading", "B. By command (stdio)"),
    ("text", "The agent starts a small helper that passes its requests to the running Modkit. The helper reads the address "
             "and token from the Modkit's own settings, so the agent's configuration holds no token."),
    ("label", "Claude Desktop (Settings > Developer > Edit Config) and other agents that start a command:"),
    ("snippet", "stdio_json"),
    ("heading", "THEN ASK"),
    ("text", "Restart the agent (or reload its MCP servers) so it finds the Modkit. Then ask in your own words, for example:\n"
             "• Export every card picture to a folder on my desktop.\n"
             "• Make the Saber cost 1 and give it the Slicer's ability.\n"
             "• Add a new card based on the Booma, called Moon Booma, with 6 HP.\n"
             "• Add a new Hunters chapter after the last one, based on chapter 3, and rewrite the chief's dialogue.\n"
             "• Export all the music as WAV.\n"
             "• I changed the Booma's walk in Blender; the file is booma.glb on my desktop. Import it.\n"
             "• Replace the Saber's model with sword.glb from my desktop.\n"
             "• Put the PNGs in the folder city_textures back into the city's texture file.\n"
             "The agent reads the Modkit's own guides first, so it knows the game's rules: for example, a new chapter can "
             "only come after the last chapter, never between existing ones, and a texture keeps its size."),
    ("heading", "SAFETY"),
    ("text", "• The server is off until you turn it on, and it listens on this computer only (127.0.0.1).\n"
             "• The access token keeps other programs out. New Token makes the old one useless; give the agent the new "
             "one (way B needs no change).\n"
             "• Untick \"Allow the agent to change the project\" and the agent can only look and export. Untick \"Allow the "
             "agent to write files\" and it cannot export, build or make projects. The folder setting keeps written files "
             "inside one folder.\n"
             "• To import, the agent reads the model and picture files you name, anywhere on this computer. The folder "
             "setting limits only where it writes.\n"
             "• The disc image is never changed. Nothing reaches your project folder until the project is saved, and "
             "Project > Undo takes back each change.\n"
             "• An agent does what its instructions say. Connect only agents you trust, and check what it changed (the rows "
             "marked Modified) before you save or build."),
    ("heading", "IF IT DOES NOT CONNECT"),
    ("text", "• The status line must say Running. If the port is in use, choose another port and press Apply, then give the "
             "agent the new address.\n"
             "• \"Missing or wrong access token\": copy the token again; it changes when you press New Token.\n"
             "• Way B says the Modkit is not running: start the Modkit and turn the server on; the agent can then try again "
             "without a restart.\n"
             "• The Modkit must have a disc open. Tools that change things need a project."),
)


def snippets(settings):
    """The pieces a user copies into an agent's configuration, for this installation and these settings."""
    c = mcp_server.client_commands(settings)
    header = {"Authorization": "Bearer " + c["token"]}
    http = {"mcpServers": {"caelum-modkit": {"type": "http", "url": c["url"], "headers": header}}}
    if not settings["require_token"]:
        http["mcpServers"]["caelum-modkit"].pop("headers")
    stdio = {"mcpServers": {"caelum-modkit": {"command": c["python"], "args": [c["entry"], "mcp"]}}}
    claude = f'claude mcp add --transport http caelum-modkit {c["url"]}'
    if settings["require_token"]:
        claude += f' --header "Authorization: Bearer {c["token"]}"'
    return {"url": c["url"], "token": c["token"], "claude": claude, "http_json": json.dumps(http, indent=2),
            "stdio_json": json.dumps(stdio, indent=2)}


class McpWindow:
    def __init__(self, root, server):
        self.root, self.server = root, server
        settings = server.settings()
        self.window = window = tk.Toplevel(root)
        window.title("MCP Settings")
        window.transient(root)
        window.resizable(False, False)
        body = ttk.Frame(window, padding=16);body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text=INTRO, wraplength=520, justify="left").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        self.enabled = tk.BooleanVar(value=settings["enabled"])
        ttk.Checkbutton(body, text="Run the MCP server (also when the Modkit starts)", variable=self.enabled).grid(
            row=1, column=0, columnspan=3, sticky="w")
        self.state = tk.StringVar()
        self.state_label = ttk.Label(body, textvariable=self.state, wraplength=520, justify="left")
        self.state_label.grid(row=2, column=0, columnspan=3, sticky="w", pady=(2, 10))
        ttk.Label(body, text="Port:").grid(row=3, column=0, sticky="w")
        self.port = tk.StringVar(value=str(settings["port"]))
        self.port_entry = ttk.Entry(body, textvariable=self.port, width=8)
        self.port_entry.grid(row=3, column=1, sticky="w", padx=8, pady=3)
        self.require_token = tk.BooleanVar(value=settings["require_token"])
        ttk.Checkbutton(body, text="Require the access token", variable=self.require_token).grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Label(body, text="Access token:").grid(row=5, column=0, sticky="w")
        self.token = tk.StringVar(value=settings["token"])
        self.token_entry = ttk.Entry(body, textvariable=self.token, width=40, state="readonly")
        self.token_entry.grid(row=5, column=1, sticky="we", padx=8, pady=3)
        token_buttons = ttk.Frame(body);token_buttons.grid(row=5, column=2, sticky="e")
        self.copy_token_button = ttk.Button(token_buttons, text="Copy", command=lambda: self.copy(self.token.get(), "Access token"))
        self.copy_token_button.pack(side="left", padx=(0, 4))
        self.new_token_button = ttk.Button(token_buttons, text="New Token", command=self.new_token)
        self.new_token_button.pack(side="left")
        uistate.tooltip(self.new_token_button, "Make a new access token. The old one stops working when you press Apply: give agents that connect by address the new one")
        self.allow_edits = tk.BooleanVar(value=settings["allow_edits"])
        ttk.Checkbutton(body, text="Allow the agent to change the project", variable=self.allow_edits).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.allow_files = tk.BooleanVar(value=settings["allow_files"])
        ttk.Checkbutton(body, text="Allow the agent to write files (exports, modpack builds, new projects)", variable=self.allow_files).grid(
            row=7, column=0, columnspan=3, sticky="w")
        ttk.Label(body, text="Write files only inside this folder (empty: any folder):", wraplength=520).grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(8, 0))
        self.export_root = tk.StringVar(value=settings["export_root"])
        self.root_entry = ttk.Entry(body, textvariable=self.export_root)
        self.root_entry.grid(row=9, column=0, columnspan=2, sticky="we", pady=3)
        ttk.Button(body, text="Browse…", command=self.browse).grid(row=9, column=2, sticky="e", padx=(8, 0))
        buttons = ttk.Frame(body);buttons.grid(row=10, column=0, columnspan=3, sticky="we", pady=(14, 0))
        self.help_button = ttk.Button(buttons, text="Help", command=self.show_help)
        self.help_button.pack(side="left")
        uistate.tooltip(self.help_button, "How to connect your AI agent to the Modkit, with the address, token and command to copy")
        ttk.Button(buttons, text="Close", command=self.close).pack(side="right")
        self.apply_button = ttk.Button(buttons, text="Apply", command=self.apply)
        self.apply_button.pack(side="right", padx=(0, 6))
        window.bind("<Escape>", lambda _: self.close())
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.help_window = None
        self.refresh_state()
        window.update_idletasks()
        x = root.winfo_rootx() + (root.winfo_width() - window.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - window.winfo_reqheight()) // 3
        window.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.tick()

    # ---- state ----
    def refresh_state(self):
        server = self.server
        text = server.describe()
        if server.running:
            served = server.dispatcher.requests
            if served:
                text += f" · {served} tool calls, last: {server.dispatcher.last}"
        self.state.set(text)

    def tick(self):
        """The status line follows the server (an agent's calls, a port that could not be opened)."""
        if not self.window.winfo_exists():return
        self.refresh_state()
        self.window.after(1000, self.tick)

    def values(self):
        """The window's settings (raises ValueError with a message for the user)."""
        try:
            port = int(self.port.get().strip())
        except ValueError:
            raise ValueError("The port is a number from 1024 to 65535") from None
        if not 1024 <= port <= 65535:
            raise ValueError("The port is a number from 1024 to 65535")
        folder = self.export_root.get().strip()
        if folder and not Path(folder).expanduser().is_dir():
            raise ValueError(f"This folder does not exist: {folder}")
        return {"enabled": bool(self.enabled.get()), "port": port, "token": self.token.get(), "require_token": bool(self.require_token.get()),
                "allow_edits": bool(self.allow_edits.get()), "allow_files": bool(self.allow_files.get()),
                "export_root": str(Path(folder).expanduser().resolve()) if folder else ""}

    def apply(self):
        try:
            settings = self.values()
            ok = self.server.apply(settings)
        except (ValueError, OSError) as error:
            messagebox.showerror("MCP Settings", str(error), parent=self.window)
            return False
        self.refresh_state()
        if not ok:
            messagebox.showerror("MCP Settings", self.server.error, parent=self.window)
        return ok

    def new_token(self):
        self.token.set(mcp_server.new_token())

    def browse(self):
        folder = filedialog.askdirectory(title="Folder the agent may write files into", parent=self.window)
        if folder:
            self.export_root.set(folder)

    def copy(self, text, what):
        self.window.clipboard_clear()
        self.window.clipboard_append(text)
        self.state.set(f"{what} copied to the clipboard.")

    def close(self):
        if self.help_window is not None and self.help_window.winfo_exists():
            self.help_window.destroy()
        if self.window.winfo_exists():
            self.window.destroy()

    # ---- help ----
    def show_help(self):
        """Setup instructions with this installation's address, token and command (the settings as applied)."""
        from . import i18n
        if self.help_window is not None and self.help_window.winfo_exists():
            self.help_window.lift()
            return self.help_window
        pieces = snippets(self.server.settings())
        self.help_window = window = tk.Toplevel(self.root)
        window.title("Caelum Modkit Help: MCP")
        window.geometry("780x640")
        frame = ttk.Frame(window, padding=10);frame.pack(fill="both", expand=True)
        text = tk.Text(frame, wrap="word", font=("TkDefaultFont", 10), relief="flat", padx=8, pady=8)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y");text.pack(side="left", fill="both", expand=True)
        text.tag_configure("heading", font=("TkDefaultFont", 11, "bold"), spacing1=10, spacing3=3)
        text.tag_configure("subheading", font=("TkDefaultFont", 10, "bold"), spacing1=6, spacing3=2)
        text.tag_configure("snippet", font=("TkFixedFont", 9), background="#f0f0f0", lmargin1=12, lmargin2=12, spacing1=2, spacing3=6)
        for kind, value in HELP_PARTS:
            if kind == "snippet":
                text.insert("end", pieces[value] + "\n", "snippet")
            else:
                text.insert("end", i18n.tr_text(value) + "\n", kind if kind in ("heading", "subheading") else ())
        text.configure(state="disabled")
        self.help_text = text
        bar = ttk.Frame(window, padding=(10, 0, 10, 10));bar.pack(fill="x")
        self.help_buttons = {}
        for label, key, what in (("Copy Address", "url", "Address"), ("Copy Token", "token", "Access token"),
                                 ("Copy Claude Code Command", "claude", "Claude Code command"),
                                 ("Copy Address Configuration", "http_json", "Address configuration"),
                                 ("Copy Command Configuration", "stdio_json", "Command configuration")):
            button = ttk.Button(bar, text=label, command=lambda k=key, w=what: self.copy_from_help(pieces[k], w))
            button.pack(side="left", padx=(0, 6))
            self.help_buttons[key] = button
        ttk.Button(bar, text="Close", command=window.destroy).pack(side="right")
        window.bind("<Escape>", lambda _: window.destroy())
        return window

    def copy_from_help(self, text, what):
        self.help_window.clipboard_clear()
        self.help_window.clipboard_append(text)
        if self.window.winfo_exists():
            self.state.set(f"{what} copied to the clipboard.")
