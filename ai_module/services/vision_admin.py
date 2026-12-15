import hashlib
import hmac
import secrets
import sqlite3
import tkinter as tk
from contextlib import closing
from tkinter import messagebox, ttk


def _digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)


def authenticate(path, password, replacement=None):
    if not password or (replacement is not None and not replacement.strip()):
        return False
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS admin (id INTEGER PRIMARY KEY, salt BLOB, digest BLOB)")
        row = db.execute("SELECT salt, digest FROM admin WHERE id=1").fetchone()
        if row is None:
            salt = secrets.token_bytes(16)
            row = salt, _digest("123", salt)
            db.execute("INSERT INTO admin VALUES (1, ?, ?)", row)
        # 1 = liderança, 2 = administrador local. Cada um altera só a própria senha.
        owner = db.execute("SELECT salt, digest FROM admin WHERE id=2").fetchone()
        leader_ok = hmac.compare_digest(_digest(password, row[0]), row[1])
        owner_ok = owner is not None and hmac.compare_digest(_digest(password, owner[0]), owner[1])
        if not (leader_ok or owner_ok):
            return False
        if replacement is not None:
            other = row if owner_ok else owner
            if replacement == password or (other and hmac.compare_digest(
                    _digest(replacement, other[0]), other[1])):
                return False
            salt = secrets.token_bytes(16)
            db.execute("UPDATE admin SET salt=?, digest=? WHERE id=?",
                       (salt, _digest(replacement, salt), 2 if owner_ok else 1))
        return True


class VisionAdminMixin:
    def _admin_draft(self, group, live):
        # Os leitores da inspeção continuam usando os valores aprovados.
        cls = tk.BooleanVar if isinstance(live, tk.BooleanVar) else tk.StringVar
        draft = cls(self.root, value=live.get())
        self._admin_fields.setdefault(group, []).append((live, draft))
        return draft

    def _reset_admin_drafts(self):
        for fields in self._admin_fields.values():
            for live, draft in fields:
                draft.set(live.get())

    def _leader_action(self, action, group=None):
        def execute():
            fields = self._admin_fields.get(group, ())
            if not self._require_admin():
                for live, draft in fields:
                    draft.set(live.get())
                return
            try:
                for live, draft in fields:
                    if isinstance(live, tk.DoubleVar):
                        float(draft.get())
                    elif isinstance(live, tk.IntVar):
                        int(draft.get())
            except (ValueError, tk.TclError):
                messagebox.showerror("Valor inválido", "Confira os valores numéricos.", parent=self.root)
                return
            for live, draft in fields:
                live.set(draft.get())
            return action()
        return execute

    def _renew_admin_timeout(self, event=None):
        if not getattr(self, "controls_drawer_visible", False):
            return
        if getattr(self, "_admin_timer", None):
            self.root.after_cancel(self._admin_timer)
        self._admin_timer = self.root.after(120_000, self._lock_admin_drawer)

    def _lock_admin_drawer(self):
        self._admin_timer = None
        self._sidebar_go_to("visao")

    def _admin_prompt(self, label):
        # O posicionamento padrão de simpledialog limita a janela à tela primária.
        # Use as coordenadas reais da instância, inclusive em monitores à esquerda.
        modal = self.root.grab_current()
        parent = modal.winfo_toplevel() if modal else self.root
        side = "A" if int(self.cfg.instance.line_number) == 1 else "B"
        dialog = tk.Toplevel(parent)
        dialog.withdraw()
        answer = None

        def accept(event=None):
            nonlocal answer
            answer = entry.get()
            dialog.destroy()

        try:
            dialog.title(f"Autorização da visão — Lado {side}")
            dialog.transient(parent)
            dialog.resizable(False, False)
            dialog.attributes("-topmost", True)
            body = ttk.Frame(dialog, padding=18)
            body.pack(fill="both", expand=True)
            ttk.Label(body, text=f"Autorização • Lado {side}",
                      font=("Segoe UI", 12, "bold")).pack(anchor="w")
            ttk.Label(body, text=label, wraplength=340).pack(anchor="w", pady=(10, 5))
            entry = ttk.Entry(body, show="*", width=38)
            entry.pack(fill="x")
            buttons = ttk.Frame(body)
            buttons.pack(fill="x", pady=(14, 0))
            ttk.Button(buttons, text="Confirmar", command=accept).pack(side="right")
            ttk.Button(buttons, text="Cancelar", command=dialog.destroy).pack(side="right", padx=8)
            dialog.bind("<Return>", accept)
            dialog.bind("<Escape>", lambda event: dialog.destroy())
            dialog.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_reqheight()) // 2
            dialog.geometry(f"+{x}+{y}")
            dialog.deiconify()
            dialog.wait_visibility()
            dialog.lift()
            dialog.grab_set()
            entry.focus_set()
            self.root.wait_window(dialog)
            return answer
        finally:
            if dialog.winfo_exists():
                dialog.destroy()
            if modal and modal.winfo_exists():
                modal.grab_set()

    def _require_admin(self, change=False, *, purpose=""):
        label = "Sua senha atual" if change else "Senha da liderança ou do administrador"
        current = self._admin_prompt(f"{purpose}\n{label}" if purpose else label)
        if current is None:
            return False
        new = None
        if change:
            new = self._admin_prompt("Sua nova senha para os lados A e B")
            if new is None:
                return False
            if not new.strip() or new == current:
                messagebox.showerror("Senha inválida", "Escolha uma senha diferente e não vazia.", parent=self.root)
                return False
            confirm = self._admin_prompt("Confirme a nova senha")
            if confirm is None:
                return False
            if new != confirm:
                messagebox.showerror("Senha inválida", "As novas senhas não coincidem.", parent=self.root)
                return False
        try:
            valid = authenticate(self.cfg.root_dir / "configs" / "vision_admin.sqlite3", current, new)
        except (sqlite3.Error, OSError, ValueError, TypeError):
            messagebox.showerror("Acesso bloqueado", "Não foi possível validar a senha da visão.", parent=self.root)
            return False
        if not valid:
            messagebox.showerror("Acesso bloqueado", "Senha atual incorreta ou nova senha indisponível." if change else "Senha incorreta.", parent=self.root)
        return valid

    def _change_admin_password(self):
        if self._require_admin(change=True):
            self._sidebar_go_to("visao")
            messagebox.showinfo("Administrador da visão", "Senha alterada para os dois lados.", parent=self.root)
