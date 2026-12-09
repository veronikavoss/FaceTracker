import os
import sys
import json
import time
import ctypes
from ctypes import wintypes
import threading
import queue
from typing import Any

def play_sound(freq, duration):
    """GUI 스레드 지연을 방지하는 백그라운드 비동기 비프음 재생"""
    try:
        import winsound
        threading.Thread(target=winsound.Beep, args=(freq, duration), daemon=True).start()
    except Exception:
        pass

def play_click_sound():
    """사용자 지정 마우스 클릭 효과음(click.wav)을 비동기(0ms 지연)로 재생"""
    try:
        import winsound
        wav_path = os.path.join(get_base_dir(), "click.wav")
        if os.path.exists(wav_path):
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        else:
            threading.Thread(target=winsound.Beep, args=(1400, 30), daemon=True).start()
    except Exception:
        pass

from PySide6.QtCore import Qt, QPoint, QRect, QRectF, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QBrush, QFont, QPainterPath, QCursor, QIcon
from PySide6.QtWidgets import (
    QApplication, QWidget, QHBoxLayout, QVBoxLayout, QPushButton,
    QLabel, QDialog, QSlider, QCheckBox, QFrame, QComboBox
)

# ========================================================
# Win32 API 상수 및 함수 선언
# ========================================================
user32 = ctypes.windll.user32

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_MAXIMIZEBOX = 0x00010000
WS_THICKFRAME = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WM_NCHITTEST = 0x0084
HTCLIENT = 1

HWND_TOPMOST = wintypes.HWND(-1)
HWND_NOTOPMOST = wintypes.HWND(-2)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000
GW_HWNDPREV = 3

CLICKBAR_MUTEX_NAME = "Local\\FaceTracker_ClickBar_SingleInstance_Mutex"
CLICKBAR_SHUTDOWN_EVENT_NAME = "Local\\FaceTracker_ClickBar_Shutdown_Event"
HIGH_PRIORITY_CLASS = 0x00000080
THREAD_PRIORITY_HIGHEST = 2
WAIT_OBJECT_0 = 0

# 64-bit Windows ctypes API 타입 시그니처 명시 (포인터 인자 오류 및 1400 에러 원천 차단)
user32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.UINT
]
user32.SetWindowPos.restype = wintypes.BOOL

user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = wintypes.LONG

user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
user32.SetWindowLongW.restype = wintypes.LONG

user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND

user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL

user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

user32.mouse_event.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t
]
user32.mouse_event.restype = None

user32.SendMessageW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]
user32.SendMessageW.restype = ctypes.c_ssize_t

user32.ReleaseCapture.argtypes = []
user32.ReleaseCapture.restype = wintypes.BOOL

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010

EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000

WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.HWND,
    wintypes.LONG,
    wintypes.LONG,
    wintypes.DWORD,
    wintypes.DWORD
)

kernel32 = ctypes.windll.kernel32
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.GetCurrentThread.restype = wintypes.HANDLE
kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.SetPriorityClass.restype = wintypes.BOOL
kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
kernel32.SetThreadPriority.restype = wintypes.BOOL
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
kernel32.ResetEvent.restype = wintypes.BOOL
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

def elevate_process_priority():
    """타 앱 CPU 100% 폭주·응답 없음 상황에서도 클릭바가 밀리지 않도록 HIGH_PRIORITY_CLASS로 격상"""
    try:
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), HIGH_PRIORITY_CLASS)
    except Exception:
        pass

def trim_process_memory():
    """
    가벼운 Python 가비지 컬렉션만 수행합니다.
    (SetProcessWorkingSetSize(-1, -1) 호출은 물리 RAM을 디스크로 강제 페이지아웃시켜
    외부 앱 부하 시 프리징을 유발하므로 제거했습니다.)
    """
    try:
        import gc
        gc.collect()
    except Exception:
        pass


class _AsyncClickDispatcher:
    """
    마우스 클릭(mouse_event) 주입을 Qt 메인 UI 스레드에서 완전히 분리한 비동기 워커.
    - 응답 없음 창이나 모달 창 위에서 클릭이 발생해도 ClickBar UI 및 25ms 머무름 타이머가
      단 1ms도 멈추지 않도록 보장합니다.
    """
    def __init__(self):
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="ClickBarMouseWorker", daemon=True)
        self._thread.start()

    def _loop(self):
        try:
            kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)
        except Exception:
            pass
        while True:
            action = self._queue.get()
            try:
                if action == "LEFT":
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                elif action == "DOUBLE":
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                    time.sleep(0.04)
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                elif action == "DRAG_DOWN":
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                elif action == "DRAG_UP":
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                elif action == "RIGHT":
                    user32.mouse_event(MOUSEEVENTF_RIGHTDOWN, 0, 0, 0, 0)
                    user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
            except Exception:
                pass

    def dispatch(self, action: str):
        self._queue.put(action)


_click_dispatcher = _AsyncClickDispatcher()

def get_base_dir():
    """
    실행 파일(Nuitka/PyInstaller) 환경과 일반 스크립트 실행 환경을 자동 감지하여 기준 폴더 반환.
    Nuitka standalone, PyInstaller, 일반 python 실행 모두에서 항상 정확한 실행 폴더 절대 경로를 반환합니다.
    """
    if getattr(sys, 'frozen', False) or hasattr(sys, '__compiled__') or '__compiled__' in globals():
        return os.path.dirname(os.path.abspath(sys.executable))
    
    exe_name = os.path.basename(sys.executable).lower()
    if not exe_name.startswith("python"):
        return os.path.dirname(os.path.abspath(sys.executable))
        
    return os.path.dirname(os.path.abspath(__file__))

def get_config_dir():
    """클릭바 설정을 영구 보존하는 표준 설정 폴더 (%APPDATA%\\FaceTracker) 반환"""
    base_dir = get_base_dir()
    if os.path.exists(os.path.join(base_dir, "portable.flag")):
        return base_dir

    appdata = os.environ.get("APPDATA")
    if appdata:
        cfg_dir = os.path.join(appdata, "FaceTracker")
    else:
        cfg_dir = os.path.join(os.path.expanduser("~"), ".facetracker")

    try:
        os.makedirs(cfg_dir, exist_ok=True)
        return cfg_dir
    except Exception:
        return base_dir

# CWD가 시스템 폴더(예: C:\Windows\System32)로 시작할 때의 경로/권한 문제를 100% 방지
try:
    os.chdir(get_base_dir())
except Exception:
    pass

CONFIG_PATH = os.path.join(get_config_dir(), "clickbar_config.json")

# 최초 전환 시 기존 실행 폴더의 clickbar_config.json을 영구 폴더로 자동 이관
try:
    if not os.path.exists(CONFIG_PATH):
        _legacy_cb_cfg = os.path.join(get_base_dir(), "clickbar_config.json")
        if os.path.abspath(_legacy_cb_cfg) != os.path.abspath(CONFIG_PATH) and os.path.exists(_legacy_cb_cfg):
            import shutil
            shutil.copy2(_legacy_cb_cfg, CONFIG_PATH)
except Exception:
    pass

BUTTON_SIZE_PRESETS = {
    "small":  (38, 38, 1.05),
    "medium": (44, 46, 1.30),
    "large":  (52, 54, 1.55),
}

DEFAULT_CONFIG = {
    "active": False,
    "current_mode": "LEFT",
    "dwell_time": 0.8,
    "dwell_radius": 10,
    "auto_revert": True,
    "sound_enabled": True,
    "dwell_on_bar": True,
    "always_on_top": True,
    "button_size": "medium",
    "show_dwell_progress": True,
    "pos_x": 400,
    "pos_y": 30
}

def _get_screen_available_geometry(pt: QPoint) -> QRect:
    """멀티 모니터 환경에서 지정 좌표가 속한 모니터의 사용 가능 영역 반환"""
    screen = QApplication.screenAt(pt) or QApplication.primaryScreen()
    return screen.availableGeometry()

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                cfg = DEFAULT_CONFIG.copy()
                cfg.update(data)
                return cfg
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()

def save_config(cfg):
    try:
        temp_file = CONFIG_PATH + ".tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_file, CONFIG_PATH)
    except Exception as e:
        print(f"[설정 저장 오류]: {e}")

# ========================================================
# 1. 툴바 전용 커스텀 스타일 버튼
# ========================================================
class ClickBarButton(QPushButton):
    """
    사용자가 제공한 원본 이미지와 완벽하게 일치하는 벡터 아이콘 & 라벨 렌더링 버튼 (30% 콤팩트 축소).
    """
    def __init__(self, key, label, parent=None):
        super().__init__(parent)
        self.key = key
        self.label_text = label
        self.is_active_mode = False
        self.is_continuous = False
        self.is_power_on = True
        self.is_dragging_state = False
        self.icon_scale = 1.30
        self.dwell_progress = 0.0
        self.setFixedSize(44, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def apply_size(self, width: int, height: int, icon_scale: float):
        self.icon_scale = icon_scale
        self.setFixedSize(width, height)
        self.update()

    def mousePressEvent(self, event):
        win: Any = self.window()
        if getattr(win, 'is_follow_moving', False):
            stop_fn = getattr(win, '_stop_follow_moving', None)
            if callable(stop_fn):
                stop_fn()
            event.accept()
            return

        if self.key == "MOVE" and event.button() == Qt.MouseButton.LeftButton:
            start_pt = event.globalPosition().toPoint()
            drag_fn = getattr(win, '_start_native_drag', None)
            if callable(drag_fn):
                drag_fn()
            # 네이티브 드래그 종료 후, 마우스 이동이 거의 없는 단순 클릭이었으면 토글 클릭 시그널 방출
            end_pt = QCursor.pos()
            if (end_pt - start_pt).manhattanLength() <= 4:
                self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        w = rect.width()
        h = rect.height()

        # 1. 버튼 배경 및 테두리 결정
        border_style = Qt.PenStyle.SolidLine
        border_width = 1.2
        border_color = QColor(203, 213, 225)
        bg_color = QColor(248, 250, 252)
        text_color = QColor(51, 65, 85)

        if self.key == "ON/OFF" and not self.is_power_on:
            # OFF 상태: 은은한 레드 틴트 배경 & 레드 테두리 & 레드 텍스트
            if self.underMouse():
                bg_color = QColor(254, 226, 226)
                border_color = QColor(239, 68, 68)
            else:
                bg_color = QColor(254, 242, 242)
                border_color = QColor(248, 113, 113)
            text_color = QColor(220, 38, 38)
        elif self.is_active_mode:
            if self.is_continuous:
                # [연속 사용 모드 (고정)]: 선명한 스카이블루 배경 + 짙은 블루 실선 테두리 (꽉 찬 색상)
                bg_color = QColor(138, 226, 244)
                border_color = QColor(3, 105, 161)
                border_width = 1.6
                border_style = Qt.PenStyle.SolidLine
                text_color = QColor(15, 23, 42)
            else:
                # [1회 사용 모드]: 외곽선에 점선(Dashed) 표시! + 연한 파스텔 스카이블루 틴트 배경
                bg_color = QColor(224, 242, 254)
                border_color = QColor(2, 132, 199)
                border_width = 2.0
                border_style = Qt.PenStyle.DashLine
                text_color = QColor(3, 105, 161)
        elif self.underMouse():
            bg_color = QColor(241, 245, 249)
            border_color = QColor(148, 163, 184)
            text_color = QColor(30, 41, 59)

        # 특수 상태 배경
        if self.key == "DRAG" and self.is_dragging_state:
            bg_color = QColor(254, 215, 170)  # 드래그 중 앰버 하이라이트
            border_color = QColor(234, 88, 12)
            border_style = Qt.PenStyle.SolidLine
            border_width = 1.6

        # 라운드 박스 렌더링 (1회 사용 시 또렷한 점선 테두리)
        if border_style == Qt.PenStyle.DashLine:
            pen = QPen(border_color, border_width, Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([3, 2])
        else:
            pen = QPen(border_color, border_width, Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        painter.setBrush(QBrush(bg_color))
        inset = max(0.75, border_width / 2.0)
        painter.drawRoundedRect(QRectF(inset, inset, w - inset * 2.0, h - inset * 2.0), 2.5, 2.5)

        # 2. 아이콘 렌더링 (버튼 크기 프리셋에 맞춰 비례 확대 배치)
        cx = w / 2.0
        cy = h * 0.375
        painter.save()
        painter.translate(cx, cy)
        painter.scale(self.icon_scale, self.icon_scale)
        painter.translate(-cx, -cy)

        if self.key == "ON/OFF":
            # 전원 아이콘 (ON: 그린, OFF: 레드/그레이)
            icon_color = QColor(34, 197, 94) if self.is_power_on else QColor(239, 68, 68)
            pen = QPen(icon_color, 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            
            # 열린 원
            arc_r = 5.5
            painter.drawArc(QRect(int(cx - arc_r), int(cy - arc_r), int(arc_r * 2), int(arc_r * 2)), 30 * 16, 300 * 16)
            # 상단 수직선
            painter.drawLine(QPoint(int(cx), int(cy - 7)), QPoint(int(cx), int(cy - 1)))

        elif self.key == "LEFT":
            # 좌측 삼각형 화살표 ◀
            path = QPainterPath()
            path.moveTo(cx - 5.5, cy)
            path.lineTo(cx + 4.5, cy - 5.5)
            path.lineTo(cx + 4.5, cy + 5.5)
            path.closeSubpath()
            painter.setPen(QPen(QColor(15, 23, 42), 1.4))
            painter.setBrush(QBrush(QColor(226, 232, 240) if not self.is_active_mode else QColor(255, 255, 255)))
            painter.drawPath(path)

        elif self.key == "DOUBLE":
            # 이중 좌측 삼각형 ◀◀
            for offset in [-3.0, 3.5]:
                path = QPainterPath()
                path.moveTo(cx + offset - 5.0, cy)
                path.lineTo(cx + offset + 2.0, cy - 5.0)
                path.lineTo(cx + offset + 2.0, cy + 5.0)
                path.closeSubpath()
                painter.setPen(QPen(QColor(15, 23, 42), 1.2))
                painter.setBrush(QBrush(QColor(226, 232, 240) if not self.is_active_mode else QColor(255, 255, 255)))
                painter.drawPath(path)

        elif self.key == "DRAG":
            # 사용자 원본 이미지: 좌측 점선 + 우측으로 벌어지는 삼각형 (···◁)
            # 점선 3개 점
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(15, 23, 42)))
            for dot_x in [cx - 7.5, cx - 4.5, cx - 1.5]:
                painter.drawEllipse(QPoint(int(dot_x), int(cy)), 1.2, 1.2)
            
            # 좌측을 향하는 삼각형
            path = QPainterPath()
            path.moveTo(cx + 1.0, cy)
            path.lineTo(cx + 6.5, cy - 5.5)
            path.lineTo(cx + 6.5, cy + 5.5)
            path.closeSubpath()
            painter.setPen(QPen(QColor(15, 23, 42), 1.3))
            painter.setBrush(QBrush(QColor(226, 232, 240) if not self.is_active_mode else QColor(255, 255, 255)))
            painter.drawPath(path)

        elif self.key == "RIGHT":
            # 우측 삼각형 화살표 ▶
            path = QPainterPath()
            path.moveTo(cx + 5.5, cy)
            path.lineTo(cx - 4.5, cy - 5.5)
            path.lineTo(cx - 4.5, cy + 5.5)
            path.closeSubpath()
            painter.setPen(QPen(QColor(15, 23, 42), 1.4))
            painter.setBrush(QBrush(QColor(226, 232, 240) if not self.is_active_mode else QColor(255, 255, 255)))
            painter.drawPath(path)

        elif self.key == "SETUP":
            # 렌치 모양 🔧 (스케일 0.7배 축소)
            painter.save()
            painter.translate(cx, cy)
            painter.scale(0.7, 0.7)
            painter.rotate(-45)
            
            pen = QPen(QColor(51, 65, 85), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(QBrush(QColor(226, 232, 240)))
            
            wrench = QPainterPath()
            wrench.moveTo(-2, 9)
            wrench.lineTo(2, 9)
            wrench.lineTo(2, -1)
            wrench.lineTo(6, -2)
            wrench.lineTo(7, -6)
            wrench.lineTo(4, -8)
            wrench.lineTo(1, -5)
            wrench.lineTo(-1, -5)
            wrench.lineTo(-4, -8)
            wrench.lineTo(-7, -6)
            wrench.lineTo(-6, -2)
            wrench.lineTo(-2, -1)
            wrench.closeSubpath()
            
            painter.drawPath(wrench)
            painter.restore()

        elif self.key == "EXIT":
            # 빨간 사각 테두리 안의 X ❎
            box_r = 5.0
            painter.setPen(QPen(QColor(185, 28, 28), 1.2))
            painter.setBrush(QBrush(QColor(254, 226, 226)))
            painter.drawRoundedRect(QRect(int(cx - box_r), int(cy - box_r), int(box_r * 2), int(box_r * 2)), 1, 1)
            
            painter.setPen(QPen(QColor(185, 28, 28), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPoint(int(cx - 3), int(cy - 3)), QPoint(int(cx + 3), int(cy + 3)))
            painter.drawLine(QPoint(int(cx + 3), int(cy - 3)), QPoint(int(cx - 3), int(cy + 3)))

        elif self.key == "MOVE":
            # 4방향 독립 삼각형 화살표 ✥
            pen = QPen(QColor(51, 65, 85), 1.2)
            brush = QBrush(QColor(226, 232, 240))
            painter.setPen(pen)
            painter.setBrush(brush)
            
            # 상 (▲)
            up = QPainterPath()
            up.moveTo(cx, cy - 6.5)
            up.lineTo(cx - 3.5, cy - 1.5)
            up.lineTo(cx + 3.5, cy - 1.5)
            up.closeSubpath()
            painter.drawPath(up)
            
            # 하 (▼)
            dn = QPainterPath()
            dn.moveTo(cx, cy + 6.5)
            dn.lineTo(cx - 3.5, cy + 1.5)
            dn.lineTo(cx + 3.5, cy + 1.5)
            dn.closeSubpath()
            painter.drawPath(dn)
            
            # 좌 (◀)
            lf = QPainterPath()
            lf.moveTo(cx - 6.5, cy)
            lf.lineTo(cx - 1.5, cy - 3.5)
            lf.lineTo(cx - 1.5, cy + 3.5)
            lf.closeSubpath()
            painter.drawPath(lf)
            
            # 우 (▶)
            rt = QPainterPath()
            rt.moveTo(cx + 6.5, cy)
            rt.lineTo(cx + 1.5, cy - 3.5)
            rt.lineTo(cx + 1.5, cy + 3.5)
            rt.closeSubpath()
            painter.drawPath(rt)

        painter.restore()

        # 3. 하단 텍스트 라벨 렌더링
        font = QFont("Segoe UI", 6)
        font.setBold(True)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.2)
        painter.setFont(font)
        painter.setPen(text_color)
        
        text_rect = QRect(0, h - 12, w, 10)
        label = self.label_text
        if self.key == "ON/OFF":
            label = "ON" if self.is_power_on else "OFF"
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, label)

        # 4. 버튼 내부 초경량 머무름 진행 표시바 (별도 오버레이 창 없이 하단 2.5px 표시)
        if self.dwell_progress > 0.0:
            bar_w = max(0.0, (w - 4.0) * min(1.0, self.dwell_progress))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(2, 132, 199)))
            painter.drawRoundedRect(QRectF(2.0, h - 3.5, bar_w, 2.5), 1.0, 1.0)

# ========================================================
# 3. 설정 대화상자 (Setup Dialog)
# ========================================================
class ClickBarSetupDialog(QDialog):
    """
    머무름 클릭 바 세부 설정 (대기 시간, 반경, 사운드, 자동 복귀 등)
    """
    def __init__(self, cfg, on_save_callback=None, parent_window: Any = None):
        super().__init__(None)  # 독립 윈도우로 생성하여 부모 종속 및 Z-order 충돌 방지
        self.cfg = cfg
        self.on_save_callback = on_save_callback
        self.parent_window: Any = parent_window
        self.setWindowTitle("Click Bar 설정")
        self.setFixedSize(410, 540)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)  # 설정창이 닫혀도 클릭바 앱이 절대 종료되지 않도록 보장
        ico_path = os.path.join(get_base_dir(), "clickbar.ico")
        if os.path.exists(ico_path):
            self.setWindowIcon(QIcon(ico_path))
        self.setStyleSheet("""
            QDialog {
                background-color: #182234;
                border: 1.5px solid #2D3E5B;
                border-radius: 12px;
                font-family: 'Pretendard', 'Malgun Gothic', '맑은 고딕', 'Segoe UI', sans-serif;
            }
            QLabel {
                color: #FFFFFF;
                font-size: 13px;
                font-weight: 600;
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: #2D3E5B;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: #38BDF8;
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #FFFFFF;
                border: 2px solid #38BDF8;
                width: 16px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 8px;
            }
            QCheckBox {
                color: #F1F5F9;
                font-size: 13px;
                font-weight: 500;
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 18px;
                height: 18px;
                border-radius: 4px;
                border: 1.5px solid #475569;
                background: #0F172A;
            }
            QCheckBox::indicator:checked {
                background: #0284C7;
                border-color: #38BDF8;
            }
            QComboBox {
                background-color: #0F172A;
                color: #F8FAFC;
                border: 1.5px solid #334155;
                border-radius: 6px;
                padding: 5px 10px;
                font-size: 13px;
                font-weight: 600;
            }
            QComboBox:hover { border-color: #38BDF8; }
            QComboBox::drop-down { border: none; width: 22px; }
            QComboBox QAbstractItemView {
                background-color: #0F172A;
                color: #F8FAFC;
                border: 1px solid #38BDF8;
                selection-background-color: #0284C7;
            }
            QPushButton#SaveBtn {
                background-color: #0284C7;
                color: #FFFFFF;
                font-size: 13px;
                font-weight: bold;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
            }
            QPushButton#SaveBtn:hover { background-color: #0369A1; }
            QPushButton#CancelBtn {
                background-color: #334155;
                color: #F8FAFC;
                font-size: 13px;
                font-weight: 600;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
            }
            QPushButton#CancelBtn:hover { background-color: #475569; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("⚙️  머무름 클릭 바(Click Bar) 설정")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #38BDF8; margin-bottom: 4px;")
        layout.addWidget(title)

        # 1. 머무름 시간 슬라이더 (0.1초 ~ 2.5초)
        time_box = QVBoxLayout()
        t_header = QHBoxLayout()
        t_lbl = QLabel("머무름 대기 시간 (Dwell Time):")
        cur_dwell = self.cfg.get('dwell_time', 0.8)
        self.t_val_lbl = QLabel(f"{cur_dwell:.1f}초")
        self.t_val_lbl.setStyleSheet("color: #38BDF8; font-weight: bold;")
        t_header.addWidget(t_lbl)
        t_header.addStretch()
        t_header.addWidget(self.t_val_lbl)
        time_box.addLayout(t_header)

        self.time_slider = QSlider(Qt.Orientation.Horizontal)
        self.time_slider.setRange(1, 25)  # 0.1 ~ 2.5s (최소 0.1초)
        self.time_slider.setValue(max(1, int(round(cur_dwell * 10))))
        self.time_slider.valueChanged.connect(self._on_time_changed)
        time_box.addWidget(self.time_slider)
        layout.addLayout(time_box)

        # 2. 떨림 방지 반경 슬라이더 (5px ~ 30px)
        rad_box = QVBoxLayout()
        r_header = QHBoxLayout()
        r_lbl = QLabel("떨림 방지 허용 반경 (Deadzone Radius):")
        self.r_val_lbl = QLabel(f"{self.cfg['dwell_radius']}px")
        self.r_val_lbl.setStyleSheet("color: #38BDF8; font-weight: bold;")
        r_header.addWidget(r_lbl)
        r_header.addStretch()
        r_header.addWidget(self.r_val_lbl)
        rad_box.addLayout(r_header)

        self.rad_slider = QSlider(Qt.Orientation.Horizontal)
        self.rad_slider.setRange(5, 30)
        self.rad_slider.setValue(int(self.cfg['dwell_radius']))
        self.rad_slider.valueChanged.connect(self._on_rad_changed)
        rad_box.addWidget(self.rad_slider)
        layout.addLayout(rad_box)

        # 3. 버튼 크기 선택 (작게 / 보통 / 크게)
        size_row = QHBoxLayout()
        size_lbl = QLabel("버튼 크기 (Button Size):")
        self.size_combo = QComboBox()
        self.size_combo.addItem("작게 (38 × 38)", "small")
        self.size_combo.addItem("보통 (44 × 46 · 기본)", "medium")
        self.size_combo.addItem("크게 (52 × 54)", "large")
        cur_sz = str(self.cfg.get("button_size", "medium")).lower()
        sz_idx = self.size_combo.findData(cur_sz)
        self.size_combo.setCurrentIndex(sz_idx if sz_idx >= 0 else 1)
        size_row.addWidget(size_lbl)
        size_row.addStretch()
        size_row.addWidget(self.size_combo)
        layout.addLayout(size_row)

        # 4. 체크박스 옵션들
        self.chk_topmost = QCheckBox("항상 위에 표시 (Always on Top)")
        self.chk_topmost.setChecked(self.cfg.get("always_on_top", True))
        layout.addWidget(self.chk_topmost)

        self.chk_revert = QCheckBox("클릭 후 일반 좌클릭(LEFT)으로 자동 복귀")
        self.chk_revert.setChecked(self.cfg.get("auto_revert", True))
        layout.addWidget(self.chk_revert)

        self.chk_sound = QCheckBox("클릭 실행 시 효과음 재생")
        self.chk_sound.setChecked(self.cfg.get("sound_enabled", True))
        layout.addWidget(self.chk_sound)

        self.chk_dwell_bar = QCheckBox("클릭바 버튼 위에서도 머무름으로 선택 허용")
        self.chk_dwell_bar.setChecked(self.cfg.get("dwell_on_bar", True))
        layout.addWidget(self.chk_dwell_bar)

        self.chk_dwell_progress = QCheckBox("버튼 위 머무름 진행 표시바 보기")
        self.chk_dwell_progress.setChecked(self.cfg.get("show_dwell_progress", True))
        layout.addWidget(self.chk_dwell_progress)

        layout.addStretch()

        # 하단 버튼 박스
        btn_box = QHBoxLayout()
        btn_box.addStretch()
        
        cancel_btn = QPushButton("취소")
        cancel_btn.setObjectName("CancelBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.close)
        
        save_btn = QPushButton("저장")
        save_btn.setObjectName("SaveBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._on_save)
        
        btn_box.addWidget(cancel_btn)
        btn_box.addWidget(save_btn)
        layout.addLayout(btn_box)

    def showEvent(self, event):
        super().showEvent(event)
        hwnd = int(self.winId())
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_ASYNCWINDOWPOS)
        # 설정창 표시 후에도 클릭바가 항상 더 최우선 최상단이 되도록 보장
        if self.parent_window and hasattr(self.parent_window, '_ensure_topmost') and self.parent_window.cfg.get("always_on_top", True):
            self.parent_window._ensure_topmost()

    def _on_time_changed(self, val):
        sec = val / 10.0
        self.t_val_lbl.setText(f"{sec:.1f}초")

    def _on_rad_changed(self, val):
        self.r_val_lbl.setText(f"{val}px")

    def _on_save(self):
        self.cfg["dwell_time"] = self.time_slider.value() / 10.0
        self.cfg["dwell_radius"] = self.rad_slider.value()
        self.cfg["button_size"] = self.size_combo.currentData() or "medium"
        self.cfg["always_on_top"] = self.chk_topmost.isChecked()
        self.cfg["auto_revert"] = self.chk_revert.isChecked()
        self.cfg["sound_enabled"] = self.chk_sound.isChecked()
        self.cfg["dwell_on_bar"] = self.chk_dwell_bar.isChecked()
        self.cfg["show_dwell_progress"] = self.chk_dwell_progress.isChecked()
        save_config(self.cfg)
        if self.on_save_callback:
            self.on_save_callback(self.cfg)
        self.close()

    def closeEvent(self, event):
        # 설정창이 닫힐 때 클릭바 쿨다운 부여 및 설정창 관련 잔여 메모리 즉시 반환
        if self.parent_window:
            self.parent_window.is_cooling_down = True
            self.parent_window.cooldown_end_time = time.time() + 0.5
            if self.parent_window.cfg.get("always_on_top", True) and hasattr(self.parent_window, '_ensure_topmost'):
                self.parent_window._ensure_topmost()
        trim_process_memory()
        event.accept()

# ========================================================
# 4. 메인 머무름 클릭 바 윈도우 (ClickBarWindow)
# ========================================================
class ClickBarWindow(QWidget):
    """
    화면 최상단에 항상 떠 있는 8버튼 머무름 클릭 툴바.
    """
    def __init__(self):
        super().__init__()
        self.cfg = load_config()
        # 처음 실행 시 항상 OFF 상태로 시작하도록 강제 초기화
        self.cfg["active"] = False

        # 윈도우 속성 설정 (작업표시줄 등록, 프레임리스)
        self.setWindowTitle("ClickBar")
        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        if self.cfg.get("always_on_top", True):
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setStyleSheet("background-color: #E2E8F0;")

        self.buttons = {}
        self.is_dragging_mouse = False  # DRAG 모드 동작 중 여부
        self.is_follow_moving = False  # MOVE 버튼 클릭 토글 이동 모드
        self.follow_offset_x = 0
        self.follow_offset_y = 0
        self.follow_move_start_time = 0.0
        self._progress_btn_key = None  # 머무름 진행 표시바가 표시 중인 버튼 키
        self.setup_dialog = None       # 설정창 인스턴스 (비모달 관리)
        self.last_topmost_check = 0.0  # 최상위 Z-order 보장 주기 관리

        # 1. UI 툴바 레이아웃 구성
        self._init_ui()

        # 2. Dwell 감지 타이머 초기화 (25ms 주기 고속 감지)
        self.last_cursor_x = -1
        self.last_cursor_y = -1
        self.dwell_anchor_x = -1
        self.dwell_anchor_y = -1
        self.dwell_start_time = 0.0
        self.is_cooling_down = False
        self.cooldown_end_time = 0.0
        self.drag_mouse_start_time = 0.0

        self.dwell_timer = QTimer(self)
        self.dwell_timer.timeout.connect(self._check_dwell_tick)
        self.dwell_timer.start(25)

        # 초기 모드 적용 (기본 LEFT는 연속 모드로 시작)
        cur_m = self.cfg.get("current_mode", "LEFT")
        self.is_continuous = (cur_m == "LEFT")
        self.set_mode(cur_m, is_continuous=self.is_continuous)
        pos_x = self.cfg.get("pos_x", 400)
        pos_y = self.cfg.get("pos_y", 30)
        self.move(pos_x, pos_y)
        ico_path = os.path.join(get_base_dir(), "clickbar.ico")
        if os.path.exists(ico_path):
            self.setWindowIcon(QIcon(ico_path))

        # 3. 팟플레이어 등 다른 창의 최상위 전환 시 즉시 최상위 복구 실시간 훅 등록
        self._hook = None
        self._hook_c_proc = None
        self._is_updating_topmost = False
        self._setup_foreground_hook()

        # 4. FaceTracker로부터 FindWindowW 없이 안전하게 종료 신호를 수신하기 위한 커널 이벤트 생성
        self._shutdown_event_handle = None
        try:
            self._shutdown_event_handle = kernel32.CreateEventW(
                None, True, False, CLICKBAR_SHUTDOWN_EVENT_NAME
            )
            if self._shutdown_event_handle:
                kernel32.ResetEvent(self._shutdown_event_handle)
        except Exception:
            self._shutdown_event_handle = None

    def _setup_foreground_hook(self):
        """다른 창이 최상위로 올라왔을 때 감지하여 클릭바를 최상단에 안전하게 유지하는 훅"""
        def hook_proc(hHook, event, hwnd, idObject, idChild, dwEventThread, dwmsEventTime):
            try:
                if not self.cfg.get("always_on_top", True):
                    return
                my_hwnd = self.winId() if self.isVisible() else 0
                dlg_hwnd = self.setup_dialog.winId() if (self.setup_dialog and self.setup_dialog.isVisible()) else 0
                if hwnd and hwnd != my_hwnd and hwnd != dlg_hwnd:
                    self._ensure_topmost()
            except Exception:
                pass

        self._hook_c_proc = WINEVENTPROC(hook_proc)
        self._hook = user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND,
            EVENT_SYSTEM_FOREGROUND,
            0,
            self._hook_c_proc,
            0,
            0,
            WINEVENT_OUTOFCONTEXT
        )

    def nativeEvent(self, eventType, message):
        """외곽 테두리 마우스 오버 시 Windows 크기 조절 화살표(HTLEFT/HTTOP 등)가 절대 나타나지 않도록 항상 HTCLIENT 반환"""
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_NCHITTEST:
                    return True, HTCLIENT
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def showEvent(self, event):
        super().showEvent(event)
        # Windows API를 호출하여 크기 조절 스타일 제거 + 작업 표시줄 노출(WS_EX_APPWINDOW) 및 포커스 비활성화(WS_EX_NOACTIVATE) 적용
        hwnd = int(self.winId())
        win_style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        new_win_style = win_style & ~(WS_THICKFRAME | WS_MAXIMIZEBOX)
        if new_win_style != win_style:
            user32.SetWindowLongW(hwnd, GWL_STYLE, new_win_style)

        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style = (style | WS_EX_APPWINDOW | WS_EX_NOACTIVATE) & ~WS_EX_TOOLWINDOW
        if self.cfg.get("always_on_top", True):
            style |= WS_EX_TOPMOST
        else:
            style &= ~WS_EX_TOPMOST
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        if self.cfg.get("always_on_top", True):
            self._ensure_topmost()

    def _is_topmost_lost(self):
        """내 창 위에 다른 최상위 창이 올라와 Z-order가 밀렸는지 실시간 검사"""
        if not self.isVisible():
            return False
        hwnd = int(self.winId())
        prev = user32.GetWindow(hwnd, GW_HWNDPREV)
        if prev and user32.IsWindowVisible(prev):
            dlg_hwnd = int(self.setup_dialog.winId()) if (self.setup_dialog and self.setup_dialog.isVisible()) else 0
            if prev != dlg_hwnd:
                return True
        return False

    def _ensure_topmost(self):
        """
        클릭바가 화면 최상단(HWND_TOPMOST)에 위치하도록 비동기 강제 유지.
        - SWP_ASYNCWINDOWPOS(0x4000)를 포함하여 외부 창이나 응답 없음 모달 창(WerFault.exe)이
          Z-Order 락을 걸고 있더라도 클릭바가 절대 블로킹되지 않고 즉시 최상위에 유지됩니다.
        """
        if not self.cfg.get("always_on_top", True) or not self.isVisible():
            return
        if self._is_updating_topmost:
            return
        self._is_updating_topmost = True
        try:
            hwnd = int(self.winId())
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        except Exception:
            pass
        finally:
            self._is_updating_topmost = False

    def _apply_always_on_top(self, enabled):
        """
        항상 위(Always on Top) 설정 토글 (작업표시줄 노출 상태 유지).
        enabled=True: WS_EX_APPWINDOW + WS_EX_TOPMOST (작업표시줄 표시 및 최상위 유지)
        enabled=False: WS_EX_TOPMOST 해제 및 일반 창 뒤로 내려갈 수 있도록 HWND_NOTOPMOST 설정
        """
        hwnd = self.winId()
        cur_pos = self.pos()

        # 1. Qt 윈도우 플래그 동기화 (작업표시줄 노출을 위해 Qt.Window 유지)
        flags = Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        if enabled:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()
        self.move(cur_pos)

        # 2. Win32 Style/Extended Style 및 Z-order 동기화 (크기 조절 불가 유지)
        hwnd = int(self.winId())
        win_style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        new_win_style = win_style & ~(WS_THICKFRAME | WS_MAXIMIZEBOX)
        if new_win_style != win_style:
            user32.SetWindowLongW(hwnd, GWL_STYLE, new_win_style)

        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        style = (style | WS_EX_APPWINDOW | WS_EX_NOACTIVATE) & ~WS_EX_TOOLWINDOW

        swp_flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS

        if enabled:
            style |= WS_EX_TOPMOST
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, swp_flags)
        else:
            style &= ~WS_EX_TOPMOST
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, swp_flags)

    def _apply_config_update(self, new_cfg):
        """설정창에서 변경된 설정을 즉시 실시간 동기화"""
        self.cfg = new_cfg
        self.set_mode(self.cfg.get("current_mode", "LEFT"))
        self._update_power_ui()
        self._apply_always_on_top(self.cfg.get("always_on_top", True))

    def _init_ui(self):
        # 외곽 테두리 및 여백 완전 제거 (가장자리 픽셀에서도 바로 버튼 클릭 가능)
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.frame = QFrame()
        self.frame.setStyleSheet("""
            QFrame {
                background-color: #E2E8F0;
                border: 1px solid #94A3B8;
                border-radius: 0px;
            }
        """)
        f_layout = QHBoxLayout(self.frame)
        f_layout.setContentsMargins(0, 0, 0, 0)
        f_layout.setSpacing(0)

        # 8개 버튼 정의 (키, 라벨)
        btn_defs = [
            ("ON/OFF", "ON/OFF"),
            ("LEFT",   "LEFT"),
            ("DOUBLE", "DOUBLE"),
            ("DRAG",   "DRAG"),
            ("RIGHT",  "RIGHT"),
            ("SETUP",  "SETUP"),
            ("EXIT",   "EXIT"),
            ("MOVE",   "MOVE")
        ]

        for key, label in btn_defs:
            btn = ClickBarButton(key, label, self)
            btn.clicked.connect(lambda checked=False, k=key: self._on_button_clicked(k))
            self.buttons[key] = btn
            f_layout.addWidget(btn)

        main_layout.addWidget(self.frame)

        # 전원 상태에 따른 초기 버튼 표시/숨김 동기화
        self._update_power_ui()

    def _update_power_ui(self):
        """전원(ON/OFF) 상태에 따라 버튼을 표시하거나 숨겨 툴바를 접고 펼침 (고정 크기 잠금)"""
        is_on = self.cfg.get("active", True)
        if "ON/OFF" in self.buttons:
            self.buttons["ON/OFF"].is_power_on = is_on
            self.buttons["ON/OFF"].update()

        other_keys = ["LEFT", "DOUBLE", "DRAG", "RIGHT", "SETUP", "EXIT", "MOVE"]
        if is_on:
            for k in other_keys:
                if k in self.buttons:
                    self.buttons[k].show()
        else:
            for k in other_keys:
                if k in self.buttons:
                    self.buttons[k].hide()

        visible_count = len(self.buttons) if is_on else 1
        size_key = str(self.cfg.get("button_size", "medium")).lower()
        btn_w, btn_h, icon_scale = BUTTON_SIZE_PRESETS.get(size_key, BUTTON_SIZE_PRESETS["medium"])
        for btn in self.buttons.values():
            btn.apply_size(btn_w, btn_h, icon_scale)

        border_px = 1
        target_w = max(btn_w, visible_count * btn_w) + border_px * 2
        target_h = btn_h + border_px * 2
        self.frame.setFixedSize(target_w, target_h)
        self.setFixedSize(target_w, target_h)

        # 멀티 모니터 환경에서 현재 클릭바가 위치한 모니터 기준으로 경계 보정
        center_pt = QPoint(self.x() + target_w // 2, self.y() + target_h // 2)
        screen = _get_screen_available_geometry(center_pt)
        cur_x = self.x()
        cur_y = self.y()
        new_x = max(screen.left(), min(cur_x, screen.left() + screen.width() - target_w))
        new_y = max(screen.top(), min(cur_y, screen.top() + screen.height() - target_h))
        if new_x != cur_x or new_y != cur_y:
            self.move(new_x, new_y)

    def _clear_button_dwell_progress(self):
        """버튼 내부 머무름 진행 표시바를 즉시 초기화"""
        if self._progress_btn_key and self._progress_btn_key in self.buttons:
            btn = self.buttons[self._progress_btn_key]
            if btn.dwell_progress != 0.0:
                btn.dwell_progress = 0.0
                btn.update()
        self._progress_btn_key = None

    def _get_button_under_cursor(self, cur_pos):
        """현재 마우스 커서 위치(QPoint 논리 좌표)에 위치한 버튼(key, btn)을 반환 (외곽 1px 경계 포함)"""
        if not self.isVisible():
            return None, None
        visible_btns = []
        for key, btn in self.buttons.items():
            if not btn.isVisible():
                continue
            btn_pos = btn.mapToGlobal(QPoint(0, 0))
            btn_rect = QRect(btn_pos, btn.size())
            if btn_rect.contains(cur_pos):
                return key, btn
            visible_btns.append((key, btn, btn_rect))

        # High-DPI 반올림 등으로 정확히 외곽 1px 경계에 걸쳤을 때도 가장 가까운 버튼으로 즉시 매칭
        if visible_btns and self.frameGeometry().contains(cur_pos):
            nearest = min(
                visible_btns,
                key=lambda item: abs(cur_pos.x() - item[2].center().x())
            )
            return nearest[0], nearest[1]
        return None, None

    def _start_follow_moving(self):
        """마우스 커서를 따라 툴바를 이동시키는 모드 시작"""
        cur_pos = QCursor.pos()
        now = time.time()
        self.is_follow_moving = True
        self.follow_move_start_time = now
        self.dwell_start_time = now
        self.dwell_anchor_x = cur_pos.x()
        self.dwell_anchor_y = cur_pos.y()
        self.follow_offset_x = self.x() - cur_pos.x()
        self.follow_offset_y = self.y() - cur_pos.y()
        self.is_cooling_down = False
        if "MOVE" in self.buttons:
            self.buttons["MOVE"].is_active_mode = True
            self.buttons["MOVE"].update()
        if self.cfg.get("sound_enabled", True):
            play_sound(1500, 35)

    def _stop_follow_moving(self):
        """마우스 따라오기 이동 모드 종료 및 현재 위치 고정"""
        if not self.is_follow_moving:
            return
        self.is_follow_moving = False
        if "MOVE" in self.buttons:
            self.buttons["MOVE"].is_active_mode = False
            self.buttons["MOVE"].update()
        self.cfg["pos_x"] = self.x()
        self.cfg["pos_y"] = self.y()
        save_config(self.cfg)
        self.is_cooling_down = True
        self.dwell_start_time = time.time()
        if self.cfg.get("sound_enabled", True):
            play_sound(1000, 35)

    def set_mode(self, mode, is_continuous=None):
        """클릭 모드(LEFT, DOUBLE, DRAG, RIGHT) 변경 및 1회/연속 모드 동기화"""
        self.cfg["current_mode"] = mode
        if is_continuous is not None:
            self.is_continuous = is_continuous
        elif mode == "LEFT":
            self.is_continuous = True
        save_config(self.cfg)

        for k in ["LEFT", "DOUBLE", "DRAG", "RIGHT"]:
            if k in self.buttons:
                is_active = (k == mode)
                self.buttons[k].is_active_mode = is_active
                self.buttons[k].is_continuous = (self.is_continuous if is_active else False)
                self.buttons[k].update()

    def _on_button_clicked(self, key):
        """버튼 클릭 처리 (1회 클릭: 점선 1회 사용 / 2회 클릭: 꽉 찬 색상 연속 고정 사용)"""
        # 이동 모드 중일 때 어떤 버튼이든 클릭되면 이동을 멈춤
        if self.is_follow_moving:
            self._stop_follow_moving()
            return

        if key == "ON/OFF":
            new_active = not self.cfg.get("active", True)
            self.cfg["active"] = new_active
            save_config(self.cfg)
            self._update_power_ui()
            if self.cfg.get("sound_enabled", True):
                play_sound(900 if new_active else 600, 40)

        elif key in ["LEFT", "DOUBLE", "DRAG", "RIGHT"]:
            cur_mode = self.cfg.get("current_mode", "LEFT")

            # 만약 드래그 중이었는데 다른 모드로 바꾸면 드래그 자동 해제
            if self.is_dragging_mouse and key != "DRAG":
                self._release_drag()

            if key != cur_mode:
                # 1) 다른 버튼을 처음 선택한 경우:
                # LEFT는 항상 기본 연속(고정) 모드, 다른 버튼(DOUBLE, DRAG, RIGHT)은 1회용(점선) 모드로 시작!
                if key == "LEFT":
                    self.set_mode("LEFT", is_continuous=True)
                    if self.cfg.get("sound_enabled", True):
                        play_sound(1200, 30)
                else:
                    self.set_mode(key, is_continuous=False)
                    if self.cfg.get("sound_enabled", True):
                        play_sound(1200, 30)
            else:
                # 2) 이미 선택되어 있는 버튼을 다시 누른 경우:
                if key != "LEFT":
                    if not self.is_continuous:
                        # 1회(점선) 모드 -> 연속(꽉 찬 색상) 모드로 승격!
                        self.set_mode(key, is_continuous=True)
                        if self.cfg.get("sound_enabled", True):
                            play_sound(1600, 45)  # 연속 사용 고정 알림 고음 피드백
                    else:
                        # 이미 연속 모드 상태에서 다시 누르면 -> 기본 LEFT(연속)으로 복귀!
                        self.set_mode("LEFT", is_continuous=True)
                        if self.cfg.get("sound_enabled", True):
                            play_sound(1000, 30)
                else:
                    # LEFT 버튼을 다시 누른 경우 항상 연속 모드 유지
                    self.set_mode("LEFT", is_continuous=True)
                    if self.cfg.get("sound_enabled", True):
                        play_sound(1200, 30)

        elif key == "SETUP":
            if self.is_dragging_mouse:
                self._release_drag()
            if self.setup_dialog is None or not self.setup_dialog.isVisible():
                self.setup_dialog = ClickBarSetupDialog(self.cfg, on_save_callback=self._apply_config_update, parent_window=self)
                self.setup_dialog.show()
            else:
                self.setup_dialog.raise_()
                self.setup_dialog.activateWindow()
            # 항상 위 모드일 때만 클릭바 Z-order 최상위 보장
            if self.cfg.get("always_on_top", True):
                self._ensure_topmost()
            self.is_cooling_down = True
            self.cooldown_end_time = time.time() + 0.4

        elif key == "EXIT":
            self.close()
            app = QApplication.instance()
            if app:
                app.quit()
            sys.exit(0)

        elif key == "MOVE":
            # 헤드 마우스 및 클릭 이동 토글 (한 번 누르면 이동, 한 번 더 누르면 멈춤)
            if self.is_follow_moving:
                self._stop_follow_moving()
            else:
                self._start_follow_moving()

    def _release_drag(self):
        """드래그 상태 마우스 버튼 업 해제"""
        if self.is_dragging_mouse:
            _click_dispatcher.dispatch("DRAG_UP")
            self.is_dragging_mouse = False
            self.cooldown_end_time = time.time() + 0.6
            if "DRAG" in self.buttons:
                self.buttons["DRAG"].is_dragging_state = False
                self.buttons["DRAG"].update()

    # ========================================================
    # 마우스 드래그를 통한 툴바 자유 위치 이동 (Win32 네이티브)
    # ========================================================
    def _start_native_drag(self):
        """Windows OS 네이티브 창 이동을 시작하여 끊김 없이 100% 부드럽게 마우스 드래그 수행"""
        self.is_cooling_down = True
        self.cooldown_end_time = time.time() + 0.6

        hwnd = int(self.winId())
        user32.ReleaseCapture()
        user32.SendMessageW(hwnd, 0x00A1, 2, 0)

        # 드래그 완료 후 최종 위치 저장 및 앵커 갱신
        self.cfg["pos_x"] = self.x()
        self.cfg["pos_y"] = self.y()
        save_config(self.cfg)

        cur_pos = QCursor.pos()
        self.dwell_anchor_x = cur_pos.x()
        self.dwell_anchor_y = cur_pos.y()
        self.dwell_start_time = time.time()
        self.cooldown_end_time = time.time() + 0.4

    def mousePressEvent(self, event):
        if self.is_follow_moving:
            # 따라오기 모드 중 창 클릭 시 현재 위치 고정
            self._stop_follow_moving()
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            # 1px 외곽선을 직접 클릭했을 때도 가장 가까운 버튼이 즉시 눌리도록 처리
            key, _ = self._get_button_under_cursor(event.globalPosition().toPoint())
            if key:
                self._on_button_clicked(key)
            else:
                self._start_native_drag()
            event.accept()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)

    # ========================================================
    # Dwell Click 감지 핵심 엔진 루프
    # ========================================================
    def _check_dwell_tick(self):
        try:
            # 0. FaceTracker로부터 커널 종료 이벤트가 수신되었는지 0ms 비블로킹 확인
            if self._shutdown_event_handle:
                if kernel32.WaitForSingleObject(self._shutdown_event_handle, 0) == WAIT_OBJECT_0:
                    kernel32.ResetEvent(self._shutdown_event_handle)
                    self.close()
                    return

            # 1. Qt의 전역 논리 좌표계(QPoint)로 커서 위치 획득 (High-DPI 배율 자동 보정)
            cur_pos = QCursor.pos()
            cur_x = cur_pos.x()
            cur_y = cur_pos.y()
            now = time.time()

            # [DwellClicker 공법 이식 & 초고속 복구]: 항상 위 옵션이 켜져 있을 때 0.5초 주기 무조건 강제 최상위 갱신
            if self.cfg.get("always_on_top", True):
                # 1) Z-order 밀림이 감지되었거나,
                # 2) 0.5초 주기로 무조건 SetWindowPos(HWND_TOPMOST)를 강제 재호출하여 어떤 창보다 즉시 맨 위로 복귀
                if self._is_topmost_lost() or (now - self.last_topmost_check >= 0.5):
                    self.last_topmost_check = now
                    self._ensure_topmost()

            # 0. MOVE 버튼 따라오기(Follow Moving) 모드 동작 중일 때
            if self.is_follow_moving:
                # 1) 사용자가 이동 중 물리 마우스 클릭을 누르면 즉시 멈춤 (시작 0.4초 이후 감지)
                if (now - self.follow_move_start_time > 0.4) and (user32.GetAsyncKeyState(0x01) & 0x8000):
                    self._stop_follow_moving()
                    return

                new_x = cur_x + self.follow_offset_x
                new_y = cur_y + self.follow_offset_y
                screen = _get_screen_available_geometry(cur_pos)
                nx = max(screen.left(), min(new_x, screen.left() + screen.width() - self.width()))
                ny = max(screen.top(), min(new_y, screen.top() + screen.height() - self.height()))
                self.move(nx, ny)

                # 2) 시작 직후 0.6초간은 원하는 새 위치로 이동할 수 있도록 Dwell 자동 고정 유예
                if now - self.follow_move_start_time < 0.6:
                    self.dwell_anchor_x = cur_x
                    self.dwell_anchor_y = cur_y
                    self.dwell_start_time = now
                    return

                # 3) 헤드 마우스 사용자가 원하는 위치에 마우스를 잠깐 멈추면(Dwell) 자동 고정
                dist_from_anchor = ((cur_x - self.dwell_anchor_x)**2 + (cur_y - self.dwell_anchor_y)**2)**0.5
                if dist_from_anchor > self.cfg.get("dwell_radius", 10):
                    self.dwell_anchor_x = cur_x
                    self.dwell_anchor_y = cur_y
                    self.dwell_start_time = now
                else:
                    elapsed = now - self.dwell_start_time
                    dwell_time = max(0.3, self.cfg.get("dwell_time", 0.8))
                    if elapsed >= dwell_time:
                        self._stop_follow_moving()
                return

            # 1. 커서가 이전에 클릭했던 앵커 반경을 벗어났는지 확인 (쿨다운 해제)
            if self.is_cooling_down:
                self._clear_button_dwell_progress()
                if now < self.cooldown_end_time:
                    return
                dist = ((cur_x - self.dwell_anchor_x)**2 + (cur_y - self.dwell_anchor_y)**2)**0.5
                if dist > self.cfg.get("dwell_radius", 10):
                    self.is_cooling_down = False
                    self.dwell_anchor_x = cur_x
                    self.dwell_anchor_y = cur_y
                    self.dwell_start_time = now
                else:
                    return

            # 2. 커서 이동량 검사 (떨림 방지 반경)
            dist_from_anchor = ((cur_x - self.dwell_anchor_x)**2 + (cur_y - self.dwell_anchor_y)**2)**0.5
            if dist_from_anchor > self.cfg.get("dwell_radius", 10):
                # 사용자가 새 위치로 이동 중
                self._clear_button_dwell_progress()
                self.dwell_anchor_x = cur_x
                self.dwell_anchor_y = cur_y
                self.dwell_start_time = now
                return

            # 3. 커서 위치 판별 (Qt 논리 좌표계 기준)
            # 3-1. 클릭바 프레임 영역 내부인지 확인
            frame_pos = self.frame.mapToGlobal(QPoint(0, 0))
            frame_rect = QRect(frame_pos, self.frame.size())
            is_on_bar = frame_rect.contains(cur_pos) or self.frameGeometry().contains(cur_pos)

            # 3-2. 정확히 어떤 버튼 위에 커서가 있는지 확인 (바 위에 있을 때만 조회하여 CPU/메모리 부하 절감)
            if is_on_bar:
                target_btn_key, target_btn = self._get_button_under_cursor(cur_pos)
            else:
                target_btn_key, target_btn = None, None

            # 3-3. 설정창 위인지 확인
            is_on_setup = False
            if self.setup_dialog and self.setup_dialog.isVisible():
                is_on_setup = self.setup_dialog.geometry().contains(cur_pos)

            # 4. 커서가 멈춰 있는 시간 계산 (최소 0.1초 Dwell 완벽 수용: max 0.05s)
            elapsed = now - self.dwell_start_time
            base_dwell = max(0.05, self.cfg.get("dwell_time", 0.8))

            # 툴바 버튼을 바꿀 때는 오작동을 방지하기 위해 최소 0.25초 보장, 일반 영역은 사용자 지정값(최소 0.1초) 적용
            target_dwell = max(0.25, base_dwell * 1.3) if is_on_bar else base_dwell

            # 4-1. 클릭바 버튼 위 머무름 진행 표시바 갱신 (초경량 버튼 내부 렌더링)
            if (
                is_on_bar
                and target_btn_key
                and target_btn is not None
                and not self.is_dragging_mouse
                and self.cfg.get("dwell_on_bar", True)
                and self.cfg.get("show_dwell_progress", True)
                and elapsed < target_dwell
            ):
                if self._progress_btn_key != target_btn_key:
                    self._clear_button_dwell_progress()
                prog = max(0.0, min(1.0, elapsed / max(0.05, target_dwell)))
                if abs(target_btn.dwell_progress - prog) >= 0.04:
                    target_btn.dwell_progress = prog
                    target_btn.update()
                self._progress_btn_key = target_btn_key
            else:
                self._clear_button_dwell_progress()

            # 5. 머무름 시간 도달 시 클릭 트리거!
            if elapsed >= target_dwell:
                self._clear_button_dwell_progress()
                self.is_cooling_down = True
                self.cooldown_end_time = now + 0.35  # 안전 쿨다운

                # 핵심 보호 1: 마우스 드래그 중인 경우
                # 커서가 어디에 있든 '드롭 완료(LEFTUP)'만 안전하게 수행
                if self.is_dragging_mouse:
                    if now - self.drag_mouse_start_time >= 0.35:
                        self._trigger_mouse_action(cur_x, cur_y)
                    return

                # [최우선 판별]
                # 1순위: 클릭바 툴바 위에서의 머무름 처리
                # 툴바 영역 내에서는 절대 OS 마우스 클릭(mouse_event)이 호출되지 않도록 완전 차단!
                if is_on_bar:
                    if self.cfg.get("dwell_on_bar", True) and target_btn_key:
                        self._on_button_clicked(target_btn_key)
                # 2순위: 설정창 위에서의 머무름 처리 (헤드마우스 사용자를 위한 위젯 직접 조작)
                elif is_on_setup:
                    self._trigger_dialog_dwell(cur_x, cur_y)
                # 3순위: 일반 화면 및 다른 윈도우 창 위에서의 머무름 클릭 처리 (ON 상태일 때)
                else:
                    if self.cfg.get("active", True):
                        self._trigger_mouse_action(cur_x, cur_y)
        except Exception as e:
            print(f"[ClickBar 예외 방어] Dwell 감지 틱 예외: {e}")
            self.dwell_start_time = time.time()
            self.is_cooling_down = False

    def _trigger_dialog_dwell(self, gx, gy):
        """설정창 위에서 머물렀을 때 내부 위젯(저장/취소 버튼, 체크박스, 슬라이더)을 100% 확실하게 조작"""
        if not self.setup_dialog or not self.setup_dialog.isVisible():
            return
        dlg = self.setup_dialog
        local_pos = dlg.mapFromGlobal(QPoint(gx, gy))
        widget = dlg.childAt(local_pos)

        target = widget
        while target and target != dlg:
            if isinstance(target, (QPushButton, QCheckBox, QSlider, QComboBox)):
                break
            target = target.parentWidget()

        handled = False
        if target:
            if isinstance(target, QPushButton):
                target.click()
                handled = True
            elif isinstance(target, QCheckBox):
                target.click()
                handled = True
            elif isinstance(target, QSlider):
                w_pt = target.mapFromGlobal(QPoint(gx, gy))
                ratio = max(0.0, min(1.0, w_pt.x() / max(1, target.width())))
                val = int(target.minimum() + ratio * (target.maximum() - target.minimum()))
                target.setValue(val)
                handled = True
            elif isinstance(target, QComboBox):
                next_idx = (target.currentIndex() + 1) % max(1, target.count())
                target.setCurrentIndex(next_idx)
                handled = True

        if not handled:
            # 특정 위젯이 잡히지 않은 경우에만 비동기 OS 레벨 마우스 클릭 발생
            _click_dispatcher.dispatch("LEFT")

        if self.cfg.get("sound_enabled", True):
            play_click_sound()

        self.is_cooling_down = True
        self.cooldown_end_time = time.time() + 0.5
        self.dwell_anchor_x = gx
        self.dwell_anchor_y = gy

    def _trigger_mouse_action(self, gx, gy):
        """선택된 모드에 따른 비동기 윈도우 마우스 이벤트 발생 (UI/타이머 블로킹 0ms)"""
        mode = self.cfg.get("current_mode", "LEFT")
        now = time.time()

        if mode == "LEFT":
            _click_dispatcher.dispatch("LEFT")

        elif mode == "DOUBLE":
            _click_dispatcher.dispatch("DOUBLE")
            self.cooldown_end_time = now + 0.5

        elif mode == "DRAG":
            if not self.is_dragging_mouse:
                # 1단계: 마우스 좌클릭 누른 상태 시작
                _click_dispatcher.dispatch("DRAG_DOWN")
                self.is_dragging_mouse = True
                self.drag_mouse_start_time = now
                self.cooldown_end_time = now + 0.4  # 시작 직후 0.4초간 즉시 드롭 방지
                if "DRAG" in self.buttons:
                    self.buttons["DRAG"].is_dragging_state = True
                    self.buttons["DRAG"].update()
            else:
                # 2단계: 마우스 좌클릭 해제 (드롭 완료)
                _click_dispatcher.dispatch("DRAG_UP")
                self.is_dragging_mouse = False
                self.cooldown_end_time = now + 0.6  # 드롭 후 0.6초간 안전 쿨다운
                if "DRAG" in self.buttons:
                    self.buttons["DRAG"].is_dragging_state = False
                    self.buttons["DRAG"].update()

        elif mode == "RIGHT":
            _click_dispatcher.dispatch("RIGHT")
            self.cooldown_end_time = now + 0.5

        # 클릭 사운드 피드백 (click.wav 재생)
        if self.cfg.get("sound_enabled", True):
            play_click_sound()

        # [1회 사용 / 연속 사용 복귀 로직]
        # 설정의 auto_revert가 켜져 있고 1회 사용 모드(not self.is_continuous)인 경우,
        # 마우스 액션 1회 완료 후 즉시 기본 LEFT(연속) 모드로 자동 복귀!
        if self.cfg.get("auto_revert", True) and not self.is_continuous and mode != "LEFT":
            if mode in ["DOUBLE", "RIGHT"] or (mode == "DRAG" and not self.is_dragging_mouse):
                self.set_mode("LEFT", is_continuous=True)

        # 동작 실행 후 쿨다운 상태 진입 및 앵커 갱신
        self.is_cooling_down = True
        self.dwell_anchor_x = gx
        self.dwell_anchor_y = gy

    def closeEvent(self, event):
        # 훅 해제
        if self._hook:
            try:
                user32.UnhookWinEvent(self._hook)
            except Exception:
                pass
            self._hook = None
        # 종료 시 드래그, 타이머, 커널 이벤트 핸들 해제
        self._release_drag()
        self.dwell_timer.stop()
        if hasattr(self, '_shutdown_event_handle') and self._shutdown_event_handle:
            try:
                kernel32.CloseHandle(self._shutdown_event_handle)
            except Exception:
                pass
            self._shutdown_event_handle = None
        event.accept()
        app = QApplication.instance()
        if app:
            app.quit()

# ========================================================
# 5. 진입점
# ========================================================
# 전역 Mutex 핸들 유지용 (가비지 컬렉션 방지)
_clickbar_mutex = None

def main():
    global _clickbar_mutex
    # 0. 프로세스 우선순위를 HIGH_PRIORITY_CLASS로 즉시 격상
    elevate_process_priority()

    # 1. 단일 인스턴스 보장 (Single Instance Guard): FindWindowW 없이 커널 Mutex만으로 0ms 검사
    ERROR_ALREADY_EXISTS = 183
    _clickbar_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, CLICKBAR_MUTEX_NAME)
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        sys.exit(0)

    try:
        # Windows 작업 표시줄에서 독립된 앱 아이콘으로 분리 표시되도록 AppUserModelID 등록
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FaceTracker.ClickBar")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("ClickBar")
    ico_path = os.path.join(get_base_dir(), "clickbar.ico")
    if os.path.exists(ico_path):
        app.setWindowIcon(QIcon(ico_path))

    # 설정창 등 어떤 보조 창이 닫혀도 클릭바 프로세스가 종료되지 않도록 보장
    app.setQuitOnLastWindowClosed(False)
    window = ClickBarWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
