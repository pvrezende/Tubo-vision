from __future__ import annotations

import json
import urllib.request
import urllib.error
import re
import subprocess
import sys
import os
import shutil
import threading
import time
import queue
from pathlib import Path
from datetime import date
from collections import deque
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

import cv2
import numpy as np
from PIL import Image, ImageTk

try:
    import serial
except Exception:
    serial = None

try:
    cv2.setNumThreads(1)
except Exception:
    pass

from vision.camera import CameraManager
from vision.config import load_config
from vision.inspection import Inspector
from vision.model_registry import ModelRegistry
from vision.roi import draw_roi
from vision.segmentation_filter import robust_capillary_mask

from utils.logger import logger, configure_logger
from utils.performance import PerformanceTimer, PerformanceMonitor
from utils.thread_monitor import ThreadMonitor
from utils.watchdog import Watchdog, WatchdogState
