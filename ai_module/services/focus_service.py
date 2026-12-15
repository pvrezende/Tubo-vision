"""Operator-requested camera restart, autofocus, lock and persistence."""
import math
import threading
import time
from tkinter import messagebox

import cv2
from PIL import Image

from vision.focus_settings import load_focus, save_focus
from vision.manual_camera import hold_manual


class FocusServiceMixin:
    def _focus_status(self, text):
        if threading.current_thread() is not threading.main_thread():
            self._ui_submit('focus:status', lambda: self._focus_status(text))
            return
        self.camera_focus_status_var.set(text)
        self._set_status_text(text)
        if text != getattr(self, '_last_logged_focus_status', None):
            self._last_logged_focus_status = text
            log = getattr(self, '_camera_log', None)
            if callable(log):
                log('info', f'FOCO: {text}')

    def _search_camera_focus_now_from_ui(self):
        if getattr(self, 'camera_focus_cycle_active', False):
            return
        if (self._roi_inspection_busy() or getattr(self, 'roi_editor_active', False)
                or getattr(self, 'camera_reconnect_in_progress', False)):
            messagebox.showinfo('Foco da câmera',
                                'Desligue o automático e aguarde os testes, o ajuste de ROI ou a reconexão antes de buscar foco.',
                                parent=self.root)
            return
        manager = self.inspector.camera
        index = manager.current_index
        if index is None:
            index = int(self.selected_camera.get())
        self.camera_focus_lock_enabled_var.set(True)
        self._save_camera_image_settings()
        self.camera_focus_cycle_active = True
        self._focus_generation = getattr(self, '_focus_generation', 0) + 1
        self.camera_focus_restart_in_progress = True
        self.camera_autofocus_active = False
        self.camera_autofocus_until_ts = 0.0
        self._focus_status(f'Reiniciando câmera {index} para buscar foco...')
        self._set_camera_runtime_status('RECONECTANDO', 'busca_de_foco')
        width, height = self._get_safe_preview_render_size()
        self._apply_preview_pil_image(Image.new('RGB', (width, height), 'black'), -1)
        threading.Thread(target=self._restart_capture_for_focus, args=(int(index),), daemon=True).start()

    def _restart_capture_for_focus(self, index):
        try:
            self._stop_camera_reader_worker(join_timeout=0.8)
            with self.camera_io_lock:
                self.inspector.camera.release()
                self._reset_camera_frame_buffer()
                self.current_frame = None
                self._install_validated_camera_capture(index)
            self._tune_camera_capture_for_production()
            cap = self._get_camera_capture()
            accepted = self._set_camera_autofocus_enabled(True)
            self._ui_submit('focus:restarted', lambda: self._begin_focus_after_restart(index, cap, accepted))
        except Exception as exc:
            self._ui_submit('focus:failed', lambda error=str(exc): self._focus_restart_failed(error))

    def _focus_restart_failed(self, error):
        self.camera_focus_restart_in_progress = False
        self.camera_focus_cycle_active = False
        self._set_camera_runtime_status('OFFLINE', error)
        self._focus_status(f'Não foi possível reiniciar a câmera para foco: {error}')
        self._recover_camera_async(reason='falha ao reiniciar para foco')

    def _begin_focus_after_restart(self, index, cap, accepted):
        self.camera_focus_restart_in_progress = False
        self.camera_failure_count = 0
        self.camera_black_frame_count = 0
        self.camera_frozen_same_frames = 0
        self.camera_frozen_last_small_gray = None
        self.camera_focus_score_ema = 0.0
        self._reset_auto_state()
        self.cached_presence = None
        self._set_camera_runtime_status('ONLINE', 'camera_reiniciada_para_foco')
        self._start_camera_reader_worker(force=True)
        if cap is None or not accepted:
            self.camera_focus_cycle_active = False
            self._focus_status('Câmera reiniciada, mas o driver não confirmou autofocus. O foco não foi salvo.')
            return
        self._focus_status('Imagem recuperada. Buscando foco por 4 segundos...')
        self.root.after(4000, lambda: self._queue_finish_focus_search(cap, index))

    def _queue_finish_focus_search(self, cap, index):
        threshold = max(1.0, float(self.camera_blur_min_score_var.get()))
        threading.Thread(target=self._finish_focus_search, args=(cap, index, threshold), daemon=True).start()

    def _finish_focus_search(self, cap, index, threshold=None, confirmed=False):
        try:
            if cap is None or self._get_camera_capture() is not cap:
                self._focus_status('Busca cancelada: a câmera foi desconectada ou substituída.')
                return
            with self.camera_io_lock:
                value = float(cap.get(cv2.CAP_PROP_FOCUS))
                confirmed_driver, detail = hold_manual(cap, cv2.CAP_PROP_FOCUS, cv2.CAP_PROP_AUTOFOCUS, value)
                if not confirmed_driver:
                    self._focus_status(f'O driver não confirmou foco manual. O foco não foi salvo. {detail}')
                    return
            frame = self._get_latest_camera_frame()
            if threshold is None:
                threshold = max(1.0, float(self.camera_blur_min_score_var.get()))
            if not confirmed and (frame is None or self._frame_focus_score(frame) < threshold):
                self._focus_status('Busca encerrada com nitidez insuficiente. O foco anterior salvo foi mantido; ajuste a peça/iluminação e tente novamente.')
                return
            save_focus(self.cfg.root_dir, self.cfg.instance.line_number, index, value)
            self._focus_status(f'Foco travado e salvo para esta linha, câmera {index} (posição {value:g}).')
        except Exception as exc:
            self._focus_status(f'Não foi possível salvar o foco: {exc}')
        finally:
            self.camera_focus_cycle_active = False
            self.camera_autofocus_active = False
            self.camera_autofocus_until_ts = 0.0

    def _restore_saved_camera_focus(self, index):
        if getattr(self, 'camera_focus_cycle_active', False):
            return None
        value = load_focus(self.cfg.root_dir, self.cfg.instance.line_number, index)
        if value is None:
            return None
        cap = self._get_camera_capture()
        if cap is None:
            return False
        with self.camera_io_lock:
            return hold_manual(cap, cv2.CAP_PROP_FOCUS, cv2.CAP_PROP_AUTOFOCUS, value)[0]

    def _disable_camera_automatic_controls(self):
        cap = self._get_camera_capture()
        if cap is None:
            return
        results = []
        with self.camera_io_lock:
            # A startup exposure readback is not a calibrated production exposure.
            # The previous -7 lock produced dark frames on the WCI1080P.
            exposure_ok = bool(cap.set(cv2.CAP_PROP_AUTO_EXPOSURE, 1))
            self._camera_log('info' if exposure_ok else 'warning',
                             f'Exposição automática solicitada para recuperar luminosidade: aceito={exposure_ok}')
            results.append('Exposição automática solicitada' if exposure_ok else 'Driver não aceitou recuperar exposição automática')
            controls = []
            if not getattr(self, 'camera_focus_cycle_active', False):
                controls.append(('Foco', cv2.CAP_PROP_FOCUS, cv2.CAP_PROP_AUTOFOCUS))
            for name, prop, automatic in controls:
                ok, detail = hold_manual(cap, prop, automatic)
                self._camera_log('info' if ok else 'warning', f'MANUAL {name}: {detail}')
                results.append(f'{name}: manual aceito pelo driver' if ok else f'{name}: modo manual NÃO confirmado')
        self._focus_status(' | '.join(results))

    @staticmethod
    def _focus_matches(cap, value):
        actual = float(cap.get(cv2.CAP_PROP_FOCUS))
        autofocus = float(cap.get(cv2.CAP_PROP_AUTOFOCUS))
        return (math.isfinite(actual) and math.isclose(actual, value, rel_tol=0, abs_tol=0.5)
                and math.isfinite(autofocus) and autofocus == 0)

    def _maintain_saved_focus(self, cap, value, generation=None):
        try:
            with self.camera_io_lock:
                if (getattr(self, 'camera_focus_cycle_active', False)
                        or (generation is not None and generation != getattr(self, '_focus_generation', 0))
                        or self._get_camera_capture() is not cap):
                    return
                if self._focus_matches(cap, value):
                    return
                actual = cap.get(cv2.CAP_PROP_FOCUS)
                autofocus = cap.get(cv2.CAP_PROP_AUTOFOCUS)
            # Monitoring must never move the lens while a part is being inspected.
            self._focus_status(f'Foco divergente: salvo={value:g}, atual={actual}, autofocus={autofocus}. '
                               'Pare o automático e confirme o foco em Config. Nenhum ajuste automático foi enviado.')
        except Exception as exc:
            self._focus_status(f'Não foi possível verificar o foco fixo: {exc}')
        finally:
            self._focus_monitor_running = False

    def _manage_camera_focus_during_preview(self, frame, frame_blurry):
        if getattr(self, 'camera_focus_cycle_active', False):
            return
        index = self.inspector.camera.current_index
        value = load_focus(self.cfg.root_dir, self.cfg.instance.line_number, index) if index is not None else None
        if value is None:
            if getattr(self, '_focus_missing_camera', None) != index or not getattr(self, '_focus_missing_reported', False):
                self._focus_missing_camera = index
                self._focus_missing_reported = True
                self._focus_status('Foco ainda não confirmado e salvo. Com a imagem nítida, use Foco está bom — fixar em Config.')
            return
        self._focus_missing_reported = False
        # A saved lens position belongs to the camera, regardless of model settings.
        self.camera_autofocus_active = False
        self.camera_autofocus_until_ts = 0.0
        now = time.monotonic()
        if (getattr(self, '_focus_monitor_running', False)
                or now - getattr(self, '_focus_monitor_ts', 0) < 2):
            return
        cap = self._get_camera_capture()
        if cap is None:
            return
        self._focus_monitor_ts = now
        self._focus_monitor_running = True
        threading.Thread(target=self._maintain_saved_focus,
                         args=(cap, value, getattr(self, '_focus_generation', 0)), daemon=True).start()

    def _apply_camera_focus_lock(self, force=False):
        # Legacy preview callbacks must not issue lens commands, even when forced.
        self._manage_camera_focus_during_preview(None, False)

    def _lock_camera_focus_now_from_ui(self):
        if getattr(self, 'camera_focus_cycle_active', False):
            return
        self.camera_focus_lock_enabled_var.set(True)
        self._save_camera_image_settings()
        self.camera_focus_cycle_active = True
        self._focus_generation = getattr(self, '_focus_generation', 0) + 1
        cap = self._get_camera_capture()
        index = self.inspector.camera.current_index
        threading.Thread(target=self._finish_focus_search, args=(cap, index, 0, True), daemon=True).start()
