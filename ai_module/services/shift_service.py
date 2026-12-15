import tkinter as tk
from tkinter import ttk, messagebox
from vision.shift_schedule import HOURS, current_shift, load_settings, save_settings, now_local
from vision.shift_schedule import shift_access, load_extra, default_weekly_extra, save_weekly_extra, load_work


class ShiftServiceMixin:
    def _present_shift_dialog(self, window):
        window.transient(self.root)
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2)
        window.geometry(f'+{x}+{y}')
        window.deiconify()
        window.attributes('-topmost', True)
        window.lift()
        window.grab_set()
        window.focus_force()

    def _cancel_shift_job(self, track_id, message):
        self.processing_track_ids.discard(track_id)
        self.queued_track_ids.discard(track_id)
        track = self.object_tracks.get(track_id)
        if track is not None:
            track.update(processing=False, queued=False, tested=False)
        self._set_status_text(message)
        self._finish_processing()

    def _current_shift_allowed(self):
        shift, setting = shift_access(self.cfg.root_dir)
        self.selected_turno.set(shift)
        if not setting['enabled']:
            start, end = HOURS[shift]
            self._set_status_text(f'Testes bloqueados — Turno {shift} ({start}–{end}): {setting["reason"]}')
        return setting['enabled']

    def _shift_tick(self):
        now = now_local()
        shift, entry = shift_access(self.cfg.root_dir, now)
        self.selected_turno.set(shift)
        settings = load_settings(self.cfg.root_dir)
        start, end = HOURS[shift]
        text = f'Turno {shift} — {start} às {end}'
        if entry['work']:
            text += ' — ' + '; '.join(f'Expediente operador T{item["shift"]}: {item["start"]}–{item["end"]}' for item in entry['work'])
        previous_work = getattr(self, '_active_work_previous', None)
        current_work = {(item['shift'], item['start'], item['end']) for item in entry['work']}
        ended = previous_work - current_work if previous_work is not None else set()
        self._active_work_previous = current_work
        if ended:
            text = 'Fim do expediente: ' + '; '.join(f'operador T{s} às {end}' for s, start, end in ended) + '\n' + text
        if entry['extra']:
            text += ' — ' + '; '.join(f'EXTRA turno {item["shift"]}: {item["start"]}–{item["end"]}' for item in entry['extras'])
        if not entry['enabled']:
            text += f' — BLOQUEADO: {entry["reason"]}'
        self.shift_status_var.set(text)
        # The date distinguishes recurring shifts after a long suspend.
        key = (now.date(), shift, entry['enabled'], entry['reason'], tuple((item['shift'], item['start'], item['end']) for item in entry['extras']))
        previous = getattr(self, '_shift_notice_key', None)
        self._shift_notice_key = key
        # Midnight belongs to the same third shift; no duplicate alert.
        changed = previous is None or previous[1:] != key[1:] or (previous[0] != key[0] and shift != '3')
        if changed or ended:
            self._show_shift_notice(text, entry['enabled'])
        self.root.after(1000, self._shift_tick)

    def _show_shift_notice(self, text, enabled):
        previous = getattr(self, '_shift_notice_window', None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        window = tk.Toplevel(self.root)
        self._shift_notice_window = window
        window.title('Turno de expediente')
        window.transient(self.root)
        ttk.Label(window, text=text, wraplength=480, padding=18).pack()
        ttk.Label(window, text=('Os novos testes serão contabilizados neste turno.' if enabled else
                               'Novos testes estão bloqueados por decisão da liderança.'), padding=12).pack()
        ttk.Button(window, text='Ciente', command=window.destroy).pack(pady=12)
        self._present_shift_dialog(window)

    def _configure_shifts(self):
        window = tk.Toplevel(self.root)
        window.title('Turnos de expediente — ambos os lados')
        settings = load_settings(self.cfg.root_dir)
        values = {}
        for row, (key, (start, end)) in enumerate(HOURS.items()):
            enabled = tk.BooleanVar(value=settings[key]['enabled'])
            reason = tk.StringVar(value=settings[key]['reason'])
            values[key] = (enabled, reason)
            ttk.Checkbutton(window, text=f'Turno {key}: {start} às {end}', variable=enabled).grid(row=row*2, column=0, sticky='w', padx=12, pady=8)
            ttk.Label(window, text='Motivo do bloqueio:').grid(row=row*2+1, column=0, padx=12)
            ttk.Entry(window, textvariable=reason, width=52).grid(row=row*2+1, column=1, padx=12)
        def save():
            if not self._require_admin():
                return
            data = {key: {'enabled': enabled.get(), 'reason': reason.get().strip()} for key, (enabled, reason) in values.items()}
            try:
                save_settings(self.cfg.root_dir, data)
            except (ValueError, OSError) as exc:
                messagebox.showerror('Turnos', str(exc), parent=window)
                return
            window.destroy()
        ttk.Button(window, text='Salvar para os dois lados', command=save).grid(row=7, column=0, columnspan=2, pady=14)
        ttk.Button(window, text='Configurar expediente normal dos operadores', command=lambda: self._configure_weekly_extra(work=True)).grid(row=9, column=0, columnspan=2, pady=10)
        ttk.Button(window, text='Configurar extras recorrentes e exceções', command=self._configure_weekly_extra).grid(row=8, column=0, columnspan=2, pady=10)
        self._present_shift_dialog(window)

    def _configure_weekly_extra(self, work=False):
        window = tk.Toplevel(self.root)
        window.title('Expediente normal — ambos os lados' if work else 'Horas extras — ambos os lados')
        data = load_work(self.cfg.root_dir) if work else load_extra(self.cfg.root_dir)
        if data.get('version') != 2:
            data = default_weekly_extra()
            from datetime import datetime, timedelta
            normal = load_work(self.cfg.root_dir)
            for shift, rule in data['rules'].items():
                for day, slot in rule['days'].items():
                    slot['start'] = normal['rules'][shift]['days'][day]['end']
                    slot['end'] = (datetime.strptime(slot['start'], '%H:%M') + timedelta(hours=2)).strftime('%H:%M')
        ttk.Label(window, text='Marque os dias para repetir toda semana. Horários em Manaus.\nSe o fim for anterior ao início, termina no dia seguinte.', padding=10).pack()
        notebook = ttk.Notebook(window)
        notebook.pack(fill='both', expand=True, padx=10)
        controls = {}
        exceptions = {}
        for shift in HOURS:
            page = ttk.Frame(notebook, padding=10)
            notebook.add(page, text=f'{"Operador" if work else "Extra"} turno {shift}')
            controls[shift] = {}
            for col, label in enumerate(('Dia habilitado', 'Início', 'Fim')):
                ttk.Label(page, text=label).grid(row=0, column=col)
            for day, label in enumerate(('Segunda', 'Terça', 'Quarta', 'Quinta', 'Sexta', 'Sábado', 'Domingo')):
                slot = data['rules'][shift]['days'][str(day)]
                enabled = tk.BooleanVar(value=slot['enabled'])
                start = tk.StringVar(value=slot['start'])
                end = tk.StringVar(value=slot['end'])
                controls[shift][str(day)] = (enabled, start, end)
                ttk.Checkbutton(page, text=label, variable=enabled).grid(row=day+1, column=0, sticky='w', pady=3)
                ttk.Entry(page, textvariable=start, width=9).grid(row=day+1, column=1, padx=10)
                ttk.Entry(page, textvariable=end, width=9).grid(row=day+1, column=2, padx=10)
            ttk.Label(page, text='Cancelar somente nestas datas (AAAA-MM-DD, separadas por vírgula):').grid(row=8, column=0, columnspan=3, pady=(12,4))
            excluded = tk.StringVar(value=', '.join(data['rules'][shift]['excluded_dates']))
            exceptions[shift] = excluded
            ttk.Entry(page, textvariable=excluded, width=58).grid(row=9, column=0, columnspan=3, sticky='ew')
            ttk.Label(page, text='A data é a do início do período. Remova a data para reativá-lo naquele dia.', wraplength=460).grid(row=10, column=0, columnspan=3, pady=5)
        def save():
            if not self._require_admin():
                return
            updated = {'version': 2, 'rules': {}}
            for shift in HOURS:
                updated['rules'][shift] = {
                    'days': {day: {'enabled': enabled.get(), 'start': start.get().strip(), 'end': end.get().strip()} for day, (enabled,start,end) in controls[shift].items()},
                    'excluded_dates': sorted(set(value.strip() for value in exceptions[shift].get().split(',') if value.strip()))}
            try:
                save_weekly_extra(self.cfg.root_dir, updated, 'production_work.json' if work else 'production_extra.json')
            except (ValueError, OSError, KeyError, TypeError) as exc:
                messagebox.showerror('Extra', str(exc), parent=window)
                return
            window.destroy()
        ttk.Button(window, text='Salvar programação para os dois lados', command=save).pack(pady=12)
        self._present_shift_dialog(window)
