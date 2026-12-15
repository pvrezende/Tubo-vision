from ._common import *


class SettingsServiceMixin:

    def _roi_inspection_busy(self) -> bool:
        return bool(
            self.auto_mode.get()
            or getattr(self, 'camera_focus_cycle_active', False)
            or getattr(self, 'is_processing', False)
            or getattr(self, 'inspection_queue', None)
            or getattr(self, 'queued_track_ids', None)
            or getattr(self, 'processing_track_ids', None)
            or (getattr(self, 'inspection_worker_queue', None) is not None
                and self.inspection_worker_queue.unfinished_tasks > 0)
        )

    def _show_roi_editor(self):
        if getattr(self, 'roi_editor_active', False):
            return
        if self._roi_inspection_busy():
            messagebox.showinfo('Ajustar ROI', 'Desligue a esteira automática e aguarde os testes pendentes antes de ajustar a ROI.', parent=self.root)
            return
        frame = self._get_latest_camera_frame()
        if frame is None or not frame.size:
            messagebox.showinfo('Ajustar ROI', 'Conecte a câmera deste lado antes de ajustar a ROI.', parent=self.root)
            return
        from vision.roi import clamp_roi
        from ui.roi_editor import ROIEditor
        side = 'A' if int(self.cfg.instance.line_number) == 1 else 'B'
        self.roi_editor_active = True
        try:
            ROIEditor(self.root, self._get_latest_camera_frame,
                      clamp_roi(frame, self.cfg.roi), side,
                      self._save_roi_from_editor, self._finish_roi_editor)
        except Exception:
            self.roi_editor_active = False
            raise

    def _finish_roi_editor(self):
        self.roi_editor_active = False

    def _save_roi_from_editor(self, rect, frame_size):
        if not self._require_admin():
            raise RuntimeError("ROI mantida. Alteração não autorizada.")
        if self._roi_inspection_busy():
            raise RuntimeError('Aguarde o fim dos testes e desligue o automático antes de salvar.')
        frame = self._get_latest_camera_frame()
        if frame is None or (frame.shape[1], frame.shape[0]) != frame_size:
            raise RuntimeError('A câmera está indisponível ou a resolução mudou. Abra o ajuste novamente.')
        from vision.roi_settings import save_roi
        from vision.config import ROIConfig
        width, height = frame_size
        x1, y1, x2, y2 = rect
        if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
            raise ValueError('A ROI precisa ficar dentro da imagem da câmera.')
        save_roi(self.cfg.root_dir, self.cfg.instance.line_number, rect)
        self.cfg.roi = ROIConfig(True, *rect)
        self.inspector.cfg.roi = self.cfg.roi
        self._reset_auto_state()
        self.cached_presence = None
        self.last_presence_detection_ts = 0.0
        side = 'A' if int(self.cfg.instance.line_number) == 1 else 'B'
        self._set_status_text(f'ROI do lado {side} salva: ({x1}, {y1}) até ({x2}, {y2}).')

    def _get_line_storage_key(self) -> str:
        """Chave estável da linha atual para salvar configurações separadas."""
        try:
            line_no = int(self._get_current_line_number())
        except Exception:
            line_no = 1
        if line_no <= 0:
            line_no = 1
        return f"linha_{line_no}"


    def _get_line_model_bucket(self, data: dict, section: str, model_name: str | None = None) -> dict:
        """Retorna dados salvos para a combinação linha atual + modelo atual."""
        try:
            line_key = self._get_line_storage_key()
            model_key = self._get_active_model_storage_key(model_name)
            by_line = data.get(section, {}) if isinstance(data, dict) else {}
            if not isinstance(by_line, dict):
                return {}
            by_model = by_line.get(line_key, {})
            if not isinstance(by_model, dict):
                return {}
            item = by_model.get(model_key, {})
            return item if isinstance(item, dict) else {}
        except Exception:
            return {}


    def _set_line_model_bucket(self, data: dict, section: str, values: dict, model_name: str | None = None) -> dict:
        """Salva dados na combinação linha atual + modelo atual."""
        if not isinstance(data, dict):
            data = {}
        line_key = self._get_line_storage_key()
        model_key = self._get_active_model_storage_key(model_name)
        by_line = data.get(section, {})
        if not isinstance(by_line, dict):
            by_line = {}
        by_model = by_line.get(line_key, {})
        if not isinstance(by_model, dict):
            by_model = {}
        current = by_model.get(model_key, {})
        if not isinstance(current, dict):
            current = {}
        current.update(values or {})
        by_model[model_key] = current
        by_line[line_key] = by_model
        data[section] = by_line
        return data


    def _get_line_model_operational_settings(self, model_name: str | None = None) -> dict:
        """Configuração operacional por linha + modelo.

        Mantém fallback global e por modelo antigo, mas quando houver valor salvo
        em linha_1/modelo ou linha_2/modelo ele prevalece. Assim a Linha 1 não
        sobrescreve a Linha 2 e vice-versa.
        """
        settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
        result = {
            "reject_delay_seconds": float(settings.get("reject_delay_seconds", 1.0)),
            "reject_activation_seconds": float(settings.get("reject_activation_seconds", 0.5)),
            "inspection_capture_delay_seconds": float(settings.get("inspection_capture_delay_seconds", 0.0)),
        }
        item = self._get_line_model_bucket(settings, "operational_settings_by_line_model", model_name)
        for key in list(result.keys()):
            if key in item:
                try:
                    result[key] = float(item.get(key))
                except Exception:
                    pass
        result["reject_delay_seconds"] = max(0.0, min(60.0, result["reject_delay_seconds"]))
        result["reject_activation_seconds"] = max(0.1, min(8.0, result["reject_activation_seconds"]))
        result["inspection_capture_delay_seconds"] = max(0.0, min(10.0, result["inspection_capture_delay_seconds"]))
        return result


    def _set_line_model_operational_settings(self, values: dict, model_name: str | None = None) -> None:
        settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
        clean = {}
        for key, fallback in (
            ("reject_delay_seconds", 1.0),
            ("reject_activation_seconds", 0.5),
            ("inspection_capture_delay_seconds", 0.0),
        ):
            if key in values:
                try:
                    clean[key] = float(values.get(key))
                except Exception:
                    clean[key] = float(fallback)
        if "reject_delay_seconds" in clean:
            clean["reject_delay_seconds"] = max(0.0, min(60.0, clean["reject_delay_seconds"]))
            settings["reject_delay_seconds"] = clean["reject_delay_seconds"]
        if "reject_activation_seconds" in clean:
            clean["reject_activation_seconds"] = max(0.1, min(8.0, clean["reject_activation_seconds"]))
            settings["reject_activation_seconds"] = clean["reject_activation_seconds"]
        if "inspection_capture_delay_seconds" in clean:
            clean["inspection_capture_delay_seconds"] = max(0.0, min(10.0, clean["inspection_capture_delay_seconds"]))
            settings["inspection_capture_delay_seconds"] = clean["inspection_capture_delay_seconds"]
        self.inspection_settings = self._set_line_model_bucket(
            settings,
            "operational_settings_by_line_model",
            clean,
            model_name,
        )


    def _sync_line_model_operational_settings_to_ui(self, model_name: str | None = None) -> None:
        try:
            item = self._get_line_model_operational_settings(model_name)
            delay = float(item.get("reject_delay_seconds", 1.0))
            activation = float(item.get("reject_activation_seconds", 0.5))
            capture_delay = float(item.get("inspection_capture_delay_seconds", 0.0))
            self.reject_delay_seconds = delay
            self.reject_activation_seconds = activation
            self.inspection_capture_delay_seconds = capture_delay
            if hasattr(self, "reject_delay_var"):
                self.reject_delay_var.set(round(delay, 1))
            if hasattr(self, "reject_activation_var"):
                self.reject_activation_var.set(round(activation, 1))
            if hasattr(self, "inspection_capture_delay_var"):
                self.inspection_capture_delay_var.set(round(capture_delay, 1))
            if hasattr(self, "reject_delay_status_var"):
                self.reject_delay_status_var.set(
                    f"Atraso: {delay:.1f}s | Braço ligado: {activation:.1f}s | {self._get_line_storage_key()}"
                )
            if hasattr(self, "inspection_capture_delay_status_var"):
                self.inspection_capture_delay_status_var.set(
                    f"Captura salva: {capture_delay:.1f}s após ID | {self._get_line_storage_key()}"
                )
        except Exception:
            pass


    def _sync_line_model_camera_image_settings_to_ui(self, model_name: str | None = None) -> None:
        try:
            settings = self._load_camera_image_settings(model_name=model_name)
            self.image_settings = dict(settings)
            if hasattr(self, "image_brightness_var"):
                self.image_brightness_var.set(float(settings.get("brightness", 0.0)))
            if hasattr(self, "image_contrast_var"):
                self.image_contrast_var.set(float(settings.get("contrast", 100.0)))
            if hasattr(self, "image_saturation_var"):
                self.image_saturation_var.set(float(settings.get("saturation", 100.0)))
            if hasattr(self, "image_gamma_var"):
                self.image_gamma_var.set(float(settings.get("gamma", 100.0)))
            if hasattr(self, "image_sharpness_var"):
                self.image_sharpness_var.set(float(settings.get("sharpness", 0.0)))
            if hasattr(self, "image_apply_to_inspection_var"):
                self.image_apply_to_inspection_var.set(bool(settings.get("apply_to_inspection", True)))
            if hasattr(self, "camera_focus_lock_enabled_var"):
                self.camera_focus_lock_enabled_var.set(bool(settings.get("camera_focus_lock_enabled", True)))
            if hasattr(self, "camera_blur_guard_enabled_var"):
                self.camera_blur_guard_enabled_var.set(bool(settings.get("camera_blur_guard_enabled", True)))
            if hasattr(self, "camera_blur_min_score_var"):
                self.camera_blur_min_score_var.set(float(settings.get("camera_blur_min_score", 18.0)))
        except Exception:
            pass


    def _format_confidence_range_status(self, model_name: str | None = None) -> str:
        try:
            model = str(model_name or self.selected_model.get() or "").strip()
            item = self._get_model_confidence_range(model)
            enabled = bool(item.get("enabled", False))
            min_pct = float(item.get("min_pct", 80.0))
            max_pct = float(item.get("max_pct", 90.0))
        except Exception:
            settings = getattr(self, "inspection_settings", self._default_inspection_settings())
            model = str(model_name or "").strip()
            enabled = bool(settings.get("confidence_range_enabled", False))
            min_pct = float(settings.get("confidence_min_pct", 80.0))
            max_pct = float(settings.get("confidence_max_pct", 90.0))

        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct

        label = f"modelo {model}" if model else "modelo atual"
        if enabled:
            return f"Range ativo ({label}): aprova de {min_pct:.1f}% até {max_pct:.1f}%"
        return f"Range desativado ({label}) | salvo {min_pct:.1f}% a {max_pct:.1f}%"


    def _save_confidence_range_from_ui(self):
        """Salva pela tela o range de confiança de aprovação/rejeição por modelo."""
        model = str(self.selected_model.get() or "").strip()
        if not model:
            messagebox.showwarning(
                "Modelo não selecionado",
                "Selecione ou crie um modelo antes de salvar o range de confiança.",
                parent=self.root,
            )
            return

        try:
            min_pct = float(self.confidence_min_pct_var.get())
            max_pct = float(self.confidence_max_pct_var.get())
        except Exception:
            messagebox.showwarning(
                "Range inválido",
                "Informe valores numéricos para o range de confiança.",
                parent=self.root,
            )
            return

        min_pct = max(0.0, min(100.0, min_pct))
        max_pct = max(0.0, min(100.0, max_pct))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct

        if not self._require_admin(purpose=f"Modelo {model} • Salvar faixa de {min_pct:g}% a {max_pct:g}%"):
            self._sync_confidence_range_ui_for_model(model)
            return
        self.confidence_min_pct_var.set(round(min_pct, 1))
        self.confidence_max_pct_var.set(round(max_pct, 1))

        self._set_model_confidence_range(
            model_name=model,
            enabled=bool(self.confidence_range_enabled_var.get()),
            min_pct=float(min_pct),
            max_pct=float(max_pct),
        )
        self._save_inspection_settings()

        self.confidence_range_status_var.set(self._format_confidence_range_status(model))
        self._refresh_config_switches()
        self._refresh_main_shortcut_labels()
        self.status_var.set(f"Range do modelo {model} salvo: {self._format_confidence_range_status(model)}")


    def _get_confidence_range_settings(self, model_name: str | None = None) -> tuple[bool, float, float]:
        try:
            item = self._get_model_confidence_range(model_name)
            enabled = bool(item.get("enabled", False))
            min_pct = float(item.get("min_pct", 80.0))
            max_pct = float(item.get("max_pct", 90.0))
        except Exception:
            settings = self._normalize_inspection_settings(getattr(self, "inspection_settings", {}))
            enabled = bool(settings.get("confidence_range_enabled", False))
            min_pct = float(settings.get("confidence_min_pct", 80.0))
            max_pct = float(settings.get("confidence_max_pct", 90.0))

        min_pct = max(0.0, min(100.0, min_pct))
        max_pct = max(0.0, min(100.0, max_pct))
        if min_pct > max_pct:
            min_pct, max_pct = max_pct, min_pct
        return enabled, min_pct, max_pct


    def _refresh_state_buttons(self):
        """Atualiza todos os botões de estado do front novo."""
        try:
            self._refresh_main_shortcut_labels()
        except Exception:
            pass
        try:
            self._refresh_config_switches()
        except Exception:
            pass


    def _toggle_confidence_range_from_ui(self):
        """Liga/desliga o range do modelo ativo e salva imediatamente."""
        model = str(self.selected_model.get() or "").strip()
        if not model:
            return
        self._sync_confidence_range_ui_for_model(model)
        action = "Desativar" if self.confidence_range_enabled_var.get() else "Ativar"
        if not self._require_admin(purpose=f"Modelo {model} • {action} faixa de aprovação"):
            return
        try:
            self.confidence_range_enabled_var.set(not bool(self.confidence_range_enabled_var.get()))
            model = str(self.selected_model.get() or "").strip()
            if model:
                self._set_model_confidence_range(
                    model_name=model,
                    enabled=bool(self.confidence_range_enabled_var.get()),
                    min_pct=float(self.confidence_min_pct_var.get()),
                    max_pct=float(self.confidence_max_pct_var.get()),
                )
                self._save_inspection_settings()
            self.confidence_range_status_var.set(self._format_confidence_range_status(model))
        except Exception:
            pass
        self._refresh_state_buttons()

