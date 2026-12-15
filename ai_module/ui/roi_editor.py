"""Modal editor: edits a draft ROI over live frames; applies only on Save."""
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
from PIL import Image, ImageTk

from vision.roi_settings import drag_roi, fit_viewport, preview_to_frame


class ROIEditor(tk.Toplevel):
    def __init__(self, parent, frame_provider, rect, side, on_save, on_close):
        super().__init__(parent)
        self.title(f'Ajustar ROI — Lado {side}')
        self.geometry('920x660')
        self.minsize(560, 420)
        self.transient(parent)
        self.frame_provider = frame_provider
        self.on_save = on_save
        self.on_close = on_close
        self.rect = tuple(rect)
        self.original = tuple(rect)
        self.viewport = None
        self.frame_size = None
        self.drag = None
        self.timer = None
        self.closed = False
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        ttk.Label(self, text=f'Área de inspeção — Lado {side}', font=('Segoe UI', 13, 'bold')).grid(
            row=0, column=0, sticky='w', padx=14, pady=(12, 8))
        self.canvas = tk.Canvas(self, bg='#0b1722', highlightthickness=0, cursor='crosshair')
        self.canvas.grid(row=1, column=0, sticky='nsew', padx=14)
        self.info = tk.StringVar(self)
        ttk.Label(self, textvariable=self.info).grid(row=2, column=0, sticky='w', padx=14, pady=8)
        ttk.Label(self, text='Arraste os quadrados dos cantos para redimensionar.\n'
                  'Arraste dentro do retângulo para mover. Só será aplicado ao salvar.').grid(
            row=3, column=0, sticky='w', padx=14)
        actions = ttk.Frame(self)
        actions.grid(row=4, column=0, sticky='ew', padx=14, pady=12)
        ttk.Button(actions, text='Desfazer ajustes', command=self.reset).pack(side='left')
        ttk.Button(actions, text='Cancelar', command=self.close).pack(side='right', padx=(8, 0))
        ttk.Button(actions, text='Salvar ROI', command=self.save).pack(side='right')
        self.canvas.bind('<ButtonPress-1>', self.start_drag)
        self.canvas.bind('<B1-Motion>', self.move_drag)
        self.canvas.bind('<ButtonRelease-1>', self.end_drag)
        self.bind('<Escape>', lambda event: self.close())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.grab_set()
        self.timer = self.after(50, self.render)

    def render(self):
        if self.closed:
            return
        frame = self.frame_provider()
        if frame is not None and frame.size:
            h, w = frame.shape[:2]
            if self.frame_size is not None and self.frame_size != (w, h):
                self.info.set('A resolução da câmera mudou. Cancele e abra o ajuste novamente.')
                self.viewport = None
                self.timer = self.after(100, self.render)
                return
            self.frame_size = (w, h)
            self.viewport = fit_viewport((w, h), (max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())))
            ox, oy, dw, dh = self.viewport
            rgb = cv2.cvtColor(cv2.resize(frame, (dw, dh)), cv2.COLOR_BGR2RGB)
            self.photo = ImageTk.PhotoImage(Image.fromarray(rgb), master=self)
            self.canvas.delete('frame')
            self.canvas.create_image(ox, oy, image=self.photo, anchor='nw', tags='frame')
            self.canvas.tag_lower('frame')
            self.draw_handles()
        self.timer = self.after(100, self.render)

    def draw_handles(self):
        if self.viewport is None:
            return
        ox, oy, dw, dh = self.viewport
        w, h = self.frame_size
        x1, y1, x2, y2 = self.rect
        left, top = ox + x1 * dw / w, oy + y1 * dh / h
        right, bottom = ox + x2 * dw / w, oy + y2 * dh / h
        self.corners = {'nw': (left, top), 'ne': (right, top), 'sw': (left, bottom), 'se': (right, bottom)}
        self.canvas.delete('roi')
        self.canvas.create_rectangle(left, top, right, bottom, outline='#ffff00', width=2, tags='roi')
        for x, y in self.corners.values():
            self.canvas.create_rectangle(x-7, y-7, x+7, y+7, fill='#ffff00', outline='#111827', tags='roi')
        self.info.set(f'Imagem: {w} × {h} px | ROI: ({x1}, {y1}) até ({x2}, {y2}) | {x2-x1} × {y2-y1} px')

    def start_drag(self, event):
        if self.viewport is None:
            return
        handle = next((name for name, (x, y) in self.corners.items()
                       if abs(event.x-x) <= 10 and abs(event.y-y) <= 10), None)
        point = self.point(event)
        if handle is None:
            raw_point = preview_to_frame((event.x, event.y), self.frame_size, self.viewport)
            if raw_point is None:
                return
            x1, y1, x2, y2 = self.rect
            if not (x1 <= point[0] <= x2 and y1 <= point[1] <= y2):
                return
            handle = 'move'
        self.drag = (handle, point, self.rect)

    def point(self, event):
        ox, oy, dw, dh = self.viewport
        point = (max(ox, min(ox+dw, event.x)), max(oy, min(oy+dh, event.y)))
        return preview_to_frame(point, self.frame_size, self.viewport)

    def move_drag(self, event):
        if self.drag is None or self.viewport is None:
            return
        handle, origin, rect = self.drag
        self.rect = drag_roi(rect, handle, self.point(event), origin, self.frame_size)
        self.draw_handles()

    def end_drag(self, event):
        self.drag = None

    def reset(self):
        self.rect = self.original
        self.drag = None
        self.draw_handles()

    def save(self):
        if self.viewport is None:
            return
        try:
            self.on_save(self.rect, self.frame_size)
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror('Não foi possível salvar ROI', str(exc), parent=self)
            return
        self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.grab_release()
        self.destroy()
        self.on_close()
