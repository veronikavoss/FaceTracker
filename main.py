import os
import sys

# ========================================================
# [RAM 70% 핵심 최적화] ClickBar 모드 최상단 조기 분기!
# FaceTracker.exe --click-bar 로 실행될 때 OpenCV(cv2), NumPy,
# FaceTrackerGUI, QtMultimedia 등 70MB+의 무거운 모듈을 메모리에
# 아예 올리지 않고 즉시 ClickBar만 경량 실행합니다.
# ========================================================
if __name__ == "__main__":
    _exe_name = os.path.basename(sys.argv[0]).lower()
    if "clickbar" in _exe_name or "--click-bar" in sys.argv:
        import click_bar
        click_bar.main()
        sys.exit(0)

# OpenBLAS / OpenMP 다중 스레딩 충돌 및 메모리 오류 방지
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

import time
import traceback
import ctypes
import threading
from ctypes import wintypes

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QIcon
from PySide6.QtCore import QTimer
import cv2

from tracker import FaceTracker
from gui import FaceTrackerGUI
import config

# Windows 부팅 시(시작 프로그램/작업 스케줄러) CWD가 C:\Windows\System32로 시작되어
# 권한 오류나 설정/모델 파일을 찾지 못하고 종료되는 문제를 100% 방지하기 위해
# 프로세스 시작 즉시 CWD를 실행 파일이 위치한 폴더로 전환합니다.
try:
    os.chdir(config.get_base_dir())
except Exception:
    pass

def global_exception_handler(exctype, value, tb):
    """콘솔 창이 숨겨진 배포 환경에서 예기치 않은 오류 발생 시 exe 옆 error.log에 기록"""
    base_dir = config.get_base_dir()
    log_file = os.path.join(base_dir, "error.log")
    err_msg = "".join(traceback.format_exception(exctype, value, tb))
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Unhandled Exception:\n{err_msg}\n")
    except Exception:
        pass
    sys.__excepthook__(exctype, value, tb)

sys.excepthook = global_exception_handler


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HANDLE),
        ("ptScreenPos", _POINT),
    ]


class NativeMouseController:
    """
    외부 창 완전 절연(Zero-Coupling) 초저지연 네이티브 마우스 컨트롤러.

    1. 외부 창 상태 검사(SendMessageTimeoutW / IsHungAppWindow) 완전 폐기:
       - 응답 없음(Hung) 창이나 WerFault.exe 모달 창과 일절 통신하지 않으므로
         외부 앱 프리징에 의해 트래커나 마우스 워커가 연쇄 블로킹될 가능성을 0%로 차단합니다.

    2. 평소 이동: SetCursorPos 0ms 상시 직결 + Windows 부팅 커서 자동 기상(Wake-up):
       - 일반 커서 이동 시 OS 입력 큐를 거치지 않고 DWM 하드웨어 커서 좌표를 즉시 갱신합니다.
       - Windows 부팅 직후 물리 마우스 미접촉으로 OS가 커서 모양을 숨겨둔 상태(CURSOR_SHOWING == 0)를
         GetCursorInfo로 실시간 감지해 비동기 워커에서 미세 패킷(+1/-1)을 1회 주입함으로써
         커서 그래픽이 즉시 화면에 나타나도록 100% 보장합니다.

    3. 드래그 중(좌/우클릭 유지 상태): 절대좌표(ABSOLUTE|VIRTUALDESK) 비동기 mouse_event + 20ms SetCursorPos 안전망:
       - 현재 커서 좌표 + (dx, dy)를 가상 데스크톱 정규화 절대좌표(0~65535)로 1:1 무오차 변환해
         MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK로 전송합니다.
       - Windows 자체 마우스 가속을 완전히 우회하여 평소 이동(SetCursorPos)과 100% 동일한
         1:1 픽셀 이동 속도를 유지하면서도 드래그 앤 드롭·캡처·아이콘 정렬을 완벽 지원합니다.
       - 워커가 OS 입력 큐에 20ms 이상 묶이면 즉시 SetCursorPos로 자동 페일오버합니다.
    """
    VK_LBUTTON = 0x01
    VK_RBUTTON = 0x02
    CURSOR_SHOWING = 0x00000001
    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_VIRTUALDESK = 0x4000
    MOUSEEVENTF_ABSOLUTE = 0x8000
    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79

    def __init__(self):
        self.user32 = ctypes.windll.user32

        # Win32 API 64비트 시그니처 완전 명시
        self.user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
        self.user32.GetCursorPos.restype = wintypes.BOOL
        self.user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        self.user32.SetCursorPos.restype = wintypes.BOOL
        self.user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CURSORINFO)]
        self.user32.GetCursorInfo.restype = wintypes.BOOL
        self.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user32.GetAsyncKeyState.restype = ctypes.c_short
        self.user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        self.user32.GetSystemMetrics.restype = ctypes.c_int
        self.user32.mouse_event.argtypes = [
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t
        ]
        self.user32.mouse_event.restype = None

        self.accum_x = 0.0
        self.accum_y = 0.0

        # 드래그 및 부팅 커서 기상 전용 비동기 버퍼 및 워커
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._pending_dx = 0
        self._pending_dy = 0
        self._wake_cursor_requested = False
        self._cursor_awakened = False
        self._last_cursor_vis_check = 0.0
        self._worker_busy_since = 0.0

        self._pt = _POINT()
        self._ci = _CURSORINFO()
        self._ci.cbSize = ctypes.sizeof(_CURSORINFO)

        # 드래그 절대좌표 mouse_event 및 커서 기상 전담 백그라운드 워커 스레드 시작
        self._worker_thread = threading.Thread(
            target=self._worker_loop, name="NativeMouseDragWorker", daemon=True
        )
        self._worker_thread.start()

    def request_wake_cursor(self):
        """
        Windows 부팅 직후 물리 마우스 미접촉으로 OS(DWM)가 마우스 커서 그래픽을 숨겨둔 상태를
        비동기 워커에서 0ms 비블로킹 미세 이동 패킷(+1/-1)으로 즉시 깨웁니다.
        """
        with self._lock:
            self._wake_cursor_requested = True
        self._wake_event.set()

    def _pixel_to_abs_virtual(self, tx: int, ty: int):
        """
        물리 픽셀 좌표 (tx, ty)를 Windows VIRTUALDESK 절대좌표 (0~65535)로 1:1 무오차 변환.
        - 픽셀 정중앙(+0.5) 매핑으로 1px 절삭/밀림 없이 SetCursorPos와 100% 동일한 이동량을 보장합니다.
        - 다중 모니터(음수 좌표 포함) 환경도 완벽히 지원합니다.
        """
        vx = self.user32.GetSystemMetrics(self.SM_XVIRTUALSCREEN)
        vy = self.user32.GetSystemMetrics(self.SM_YVIRTUALSCREEN)
        vw = max(1, self.user32.GetSystemMetrics(self.SM_CXVIRTUALSCREEN))
        vh = max(1, self.user32.GetSystemMetrics(self.SM_CYVIRTUALSCREEN))

        clamped_x = max(vx, min(vx + vw - 1, tx))
        clamped_y = max(vy, min(vy + vh - 1, ty))

        if clamped_x <= vx:
            abs_x = 0
        elif clamped_x >= vx + vw - 1:
            abs_x = 65535
        else:
            abs_x = int(((clamped_x - vx) + 0.5) * 65536.0 / vw)

        if clamped_y <= vy:
            abs_y = 0
        elif clamped_y >= vy + vh - 1:
            abs_y = 65535
        else:
            abs_y = int(((clamped_y - vy) + 0.5) * 65536.0 / vh)

        return abs_x, abs_y

    def _worker_loop(self):
        """드래그 절대좌표 이동 및 Windows 부팅 커서 기상 전담 고우선순위 스레드"""
        config.set_current_thread_high_priority()
        pt = _POINT()
        abs_flags = self.MOUSEEVENTF_MOVE | self.MOUSEEVENTF_ABSOLUTE | self.MOUSEEVENTF_VIRTUALDESK
        neg_one = ctypes.c_uint32(-1).value

        while True:
            self._wake_event.wait()
            self._wake_event.clear()

            with self._lock:
                do_wake = self._wake_cursor_requested
                self._wake_cursor_requested = False
                dx = self._pending_dx
                dy = self._pending_dy
                self._pending_dx = 0
                self._pending_dy = 0

            if do_wake:
                self._worker_busy_since = time.monotonic()
                try:
                    # OS 입력 스트림에 +1/-1 미세 패킷 1회 주입 -> 숨겨진 부팅 커서 스프라이트 즉시 표시
                    self.user32.mouse_event(self.MOUSEEVENTF_MOVE, 1, 0, 0, 0)
                    self.user32.mouse_event(self.MOUSEEVENTF_MOVE, neg_one, 0, 0, 0)
                    self._cursor_awakened = True
                except Exception:
                    pass
                finally:
                    self._worker_busy_since = 0.0

            if dx == 0 and dy == 0:
                continue

            # Win32 호출 진입 직전에 타임스탬프를 기록하여 20ms 안전망이 100% 정확히 작동하도록 보장
            self._worker_busy_since = time.monotonic()
            try:
                if self.user32.GetCursorPos(ctypes.byref(pt)):
                    abs_x, abs_y = self._pixel_to_abs_virtual(pt.x + dx, pt.y + dy)
                    self.user32.mouse_event(abs_flags, abs_x, abs_y, 0, 0)
            except Exception:
                pass
            finally:
                self._worker_busy_since = 0.0

    def _is_mouse_button_down(self) -> bool:
        """좌클릭 또는 우클릭이 현재 눌린 드래그 상태인지 비블로킹 커널 상태 조회"""
        try:
            l_down = (self.user32.GetAsyncKeyState(self.VK_LBUTTON) & 0x8000) != 0
            if l_down:
                return True
            r_down = (self.user32.GetAsyncKeyState(self.VK_RBUTTON) & 0x8000) != 0
            return r_down
        except Exception:
            return False

    def _ensure_cursor_visible_nonblocking(self):
        """부팅 직후 또는 커서 숨김 상태일 때 비동기 워커로 커서 기상 요청 (0ms 비블로킹, 0.5초 쓰로틀링)"""
        now = time.monotonic()
        if not self._cursor_awakened:
            if now - self._last_cursor_vis_check >= 0.5:
                self._last_cursor_vis_check = now
                self.request_wake_cursor()
            return

        if now - self._last_cursor_vis_check >= 0.5:
            self._last_cursor_vis_check = now
            try:
                self._ci.cbSize = ctypes.sizeof(_CURSORINFO)
                if self.user32.GetCursorInfo(ctypes.byref(self._ci)):
                    if (self._ci.flags & self.CURSOR_SHOWING) == 0:
                        self.request_wake_cursor()
            except Exception:
                pass

    def move(self, dx, dy):
        """추적 스레드에서 호출되는 0ms 무중단 커서 이동 디스패치"""
        self.accum_x += dx
        self.accum_y += dy

        move_x = int(self.accum_x)
        move_y = int(self.accum_y)

        self.accum_x -= move_x
        self.accum_y -= move_y

        if move_x == 0 and move_y == 0:
            return

        # 부팅 직후 등 OS가 커서 모양을 숨겨둔 상태라면 0ms 비블로킹으로 커서 모양 기상
        self._ensure_cursor_visible_nonblocking()

        # 1. 평소 일반 이동 (드래그 중이 아님):
        #    외부 창 상태와 100% 무관하게 DWM 하드웨어 커서를 SetCursorPos로 0ms 직접 이동
        if not self._is_mouse_button_down():
            if self.user32.GetCursorPos(ctypes.byref(self._pt)):
                self.user32.SetCursorPos(self._pt.x + move_x, self._pt.y + move_y)
            return

        # 2. 드래그 중 (좌/우클릭 유지 상태):
        #    워커가 OS 입력 큐에 20ms 이상 묶여 있으면 즉시 SetCursorPos로 페일오버
        busy_since = self._worker_busy_since
        if busy_since > 0.0 and (time.monotonic() - busy_since) > 0.02:
            if self.user32.GetCursorPos(ctypes.byref(self._pt)):
                self.user32.SetCursorPos(self._pt.x + move_x, self._pt.y + move_y)
            return

        # 정상 드래그: 고우선순위 워커 스레드로 비동기 전달 (평소와 100% 동일한 1:1 픽셀 속도)
        with self._lock:
            self._pending_dx += move_x
            self._pending_dy += move_y
        self._wake_event.set()


class Win32HotkeyPoller(threading.Thread):
    """
    전역 로우레벨 키보드 훅(pynput WH_KEYBOARD_LL)을 완전히 제거한 무훅(Hookless) 단축키 감지기.

    - WH_KEYBOARD_LL 훅은 Windows 전체 입력 스트림과 Python GIL이 얽혀 타 앱 프리징 시
      연쇄 지연/멈춤을 유발할 수 있습니다.
    - GetAsyncKeyState 커널 키 상태 조회(25ms 주기)는 OS 입력 큐를 일절 가로채지 않으며
      어떤 앱이 응답 없음 상태여도 0ms 블로킹으로 단축키 토글을 안정적으로 수행합니다.
    """
    _SPECIAL_VK_MAP = {
        "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
        "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
        "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
        "f13": 0x7C, "f14": 0x7D, "f15": 0x7E, "f16": 0x7F,
        "f17": 0x80, "f18": 0x81, "f19": 0x82, "f20": 0x83,
        "f21": 0x84, "f22": 0x85, "f23": 0x86, "f24": 0x87,
        "esc": 0x1B, "escape": 0x1B, "space": 0x20, "enter": 0x0D, "return": 0x0D,
        "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
        "home": 0x24, "end": 0x23, "page_up": 0x21, "page_down": 0x22,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
        "pause": 0x13, "caps_lock": 0x14, "num_lock": 0x90, "scroll_lock": 0x91,
        "print_screen": 0x2C,
        "ctrl": 0x11, "ctrl_l": 0xA2, "ctrl_r": 0xA3,
        "alt": 0x12, "alt_l": 0xA4, "alt_r": 0xA5, "alt_gr": 0xA5,
        "shift": 0x10, "shift_l": 0xA0, "shift_r": 0xA1,
        "+": 0x6B, "add": 0x6B, "-": 0x6D, "subtract": 0x6D,
        "*": 0x6A, "multiply": 0x6A, "/": 0x6F, "divide": 0x6F,
        "`": 0xC0, "~": 0xC0, "=": 0xBB, "[": 0xDB, "]": 0xDD,
        "\\": 0xDC, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE,
    }

    def __init__(self, app_config, on_toggle_callback):
        super().__init__(name="Win32HotkeyPoller", daemon=True)
        self.app_config = app_config
        self.on_toggle_callback = on_toggle_callback
        self._stop_event = threading.Event()
        self.user32 = ctypes.windll.user32
        self.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user32.GetAsyncKeyState.restype = ctypes.c_short
        self.user32.VkKeyScanW.argtypes = [ctypes.c_wchar]
        self.user32.VkKeyScanW.restype = ctypes.c_short

    def _resolve_vk_codes(self, key_str: str):
        """설정된 단축키 문자열을 Win32 가상 키 코드(VK) 목록으로 변환"""
        if not key_str:
            return [0x7B]  # 기본 F12
        k = key_str.strip().lower()
        if k == "+":
            return [0x6B, 0xBB]  # 넘버패드 + 및 일반 + 모두 지원
        if k == "-":
            return [0x6D, 0xBD]
        if k in self._SPECIAL_VK_MAP:
            return [self._SPECIAL_VK_MAP[k]]
        if len(k) == 1:
            if "a" <= k <= "z":
                return [ord(k.upper())]
            if "0" <= k <= "9":
                return [ord(k), 0x60 + int(k)]
            vk_scan = self.user32.VkKeyScanW(k)
            if vk_scan != -1:
                return [vk_scan & 0xFF]
        return [0x7B]

    def stop(self):
        self._stop_event.set()

    def run(self):
        was_pressed = False
        last_key_str = None
        vk_codes = [0x7B]

        while not self._stop_event.is_set():
            try:
                cur_key_str = str(self.app_config.get("tracking_toggle_key", "f12")).lower()
                if cur_key_str != last_key_str:
                    last_key_str = cur_key_str
                    vk_codes = self._resolve_vk_codes(cur_key_str)
                    was_pressed = False

                is_pressed = any((self.user32.GetAsyncKeyState(vk) & 0x8000) != 0 for vk in vk_codes)
                if is_pressed and not was_pressed:
                    was_pressed = True
                    self.on_toggle_callback()
                elif not is_pressed:
                    was_pressed = False
            except Exception:
                pass
            self._stop_event.wait(0.025)


# 초고속 무중단 네이티브 마우스 컨트롤러 초기화
mouse = NativeMouseController()

# FaceTracker 단일 인스턴스 보장 및 기존 창 활성화용 커널 객체 이름
FACETRACKER_MUTEX_NAME = "Local\\FaceTracker_Main_SingleInstance_Mutex"
FACETRACKER_SHOW_EVENT_NAME = "Local\\FaceTracker_Main_ShowWindow_Event"
_facetracker_mutex = None
_facetracker_show_event = None


def _acquire_single_instance_or_activate_existing() -> bool:
    """
    FaceTracker 중복 실행을 커널 Mutex로 0ms 비블로킹 차단합니다.
    이미 실행 중이면 FindWindowW 없이 커널 Event로 기존 창 활성화를 요청하고 False를 반환합니다.
    """
    global _facetracker_mutex, _facetracker_show_event
    if sys.platform != "win32":
        return True
    try:
        ERROR_ALREADY_EXISTS = 183
        EVENT_MODIFY_STATE = 0x0002
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.GetLastError.restype = wintypes.DWORD
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = wintypes.HANDLE
        kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.SetEvent.restype = wintypes.BOOL
        kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
        kernel32.ResetEvent.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        is_relaunch = "--relaunch" in sys.argv
        attempts = 30 if is_relaunch else 1
        for attempt in range(attempts):
            _facetracker_mutex = kernel32.CreateMutexW(None, False, FACETRACKER_MUTEX_NAME)
            if kernel32.GetLastError() != ERROR_ALREADY_EXISTS:
                break
            if attempt < attempts - 1:
                if _facetracker_mutex:
                    kernel32.CloseHandle(_facetracker_mutex)
                    _facetracker_mutex = None
                time.sleep(0.1)
                continue
            h_ev = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, FACETRACKER_SHOW_EVENT_NAME)
            if h_ev:
                kernel32.SetEvent(h_ev)
                kernel32.CloseHandle(h_ev)
            return False

        _facetracker_show_event = kernel32.CreateEventW(None, True, False, FACETRACKER_SHOW_EVENT_NAME)
        if _facetracker_show_event:
            kernel32.ResetEvent(_facetracker_show_event)
        return True
    except Exception:
        return True


def main():
    # 0. 중복 실행 방지 (이미 실행 중이면 기존 창을 앞으로 띄우고 즉시 종료)
    if not _acquire_single_instance_or_activate_existing():
        sys.exit(0)

    # 1. 프로세스 우선순위를 HIGH_PRIORITY_CLASS로 즉시 격상 (타 앱 CPU 100% 폭주 시에도 커서 절대 무중단)
    config.elevate_process_priority()

    try:
        # Windows 작업 표시줄에서 FaceTracker가 독립된 앱 아이콘으로 확실히 표시되도록 AppUserModelID 등록
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FaceTracker.App")
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("Face Tracker")
    app.setApplicationVersion("1.0")
    ico_path = os.path.join(config.get_base_dir(), "facetracker.ico")
    if os.path.exists(ico_path):
        app.setWindowIcon(QIcon(ico_path))

    # 1. 설정 로드
    app_config = config.load_config()

    # 2. GUI 및 트래커 변수 선언
    tracker_lock = threading.Lock()
    tracker_ref = [None]
    gui = None

    last_gui_render_time = 0.0

    def is_preview_active():
        if gui is None:
            return False
        return (
            not gui.isMinimized()
            and gui.isVisible()
            and (not hasattr(gui, 'page_stack') or gui.page_stack.currentIndex() == 0)
        )

    # 3. 콜백 함수 정의 (이벤트 큐 포화 방지 프레임 드롭 가드 장착)
    def on_frame_callback(frame, tracking_enabled, nose_x, nose_y, fps, w, h):
        nonlocal last_gui_render_time
        if not is_preview_active():
            return
        # 메인 UI 스레드가 이전 프레임을 렌더링 중이면 시그널 방출을 즉시 스킵하여 Qt 큐 메모리 누적/프리징 100% 방어
        if getattr(gui, '_is_frame_busy', False):
            return

        # 화면 표시용 프리뷰 FPS 다이어트 (~18 FPS)
        now_t = time.monotonic()
        if now_t - last_gui_render_time < 0.055:
            return
        last_gui_render_time = now_t

        try:
            rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            h_f, w_f, ch = rgb_frame.shape
            bytes_per_line = ch * w_f
            q_img = QImage(rgb_frame.data, w_f, h_f, bytes_per_line, QImage.Format.Format_RGB888).copy()

            gui.frame_received_signal.emit(q_img, tracking_enabled, nose_x or 0, nose_y or 0, fps, w, h)
        except Exception:
            pass

    def on_move_callback(dx, dy):
        try:
            mouse.move(dx, dy)
        except Exception as e:
            print(f"마우스 제어 에러: {e}")

    # 4. 트래커 초기화 함수 (워치독에서 재사용 가능하도록 팩토리 분리)
    def create_tracker():
        return FaceTracker(
            config=app_config,
            on_frame_callback=on_frame_callback,
            on_move_callback=on_move_callback,
            is_preview_active_callback=is_preview_active
        )

    tracker_ref[0] = create_tracker()

    # 5. PySide6 GUI 초기화 및 표시 (시작 시 최소화 옵션 지원)
    gui = FaceTrackerGUI(app_config, tracker_ref[0], show_event_handle=_facetracker_show_event)
    if app_config.get("start_minimized", False):
        gui.showMinimized()
    else:
        gui.show()

    # Windows 부팅 직후 셸(DWM) 초기화 시점에도 숨겨진 커서 그래픽이 반드시 깨어나도록 비동기 기상 예약
    mouse.request_wake_cursor()
    QTimer.singleShot(1500, mouse.request_wake_cursor)
    QTimer.singleShot(3500, mouse.request_wake_cursor)

    # 6. 무훅(Hookless) 전역 단축키 감지기 시작 (pynput WH_KEYBOARD_LL 완전 제거)
    def on_toggle_hotkey():
        try:
            if gui and getattr(gui, "is_recording_hotkey", False):
                return
            with tracker_lock:
                cur_tracker = tracker_ref[0]
                if cur_tracker:
                    new_state = not cur_tracker.tracking_enabled
                    cur_tracker.set_tracking(new_state)
                    if new_state:
                        mouse.request_wake_cursor()
                    if gui:
                        gui.tracking_toggled_signal.emit(new_state)
        except Exception:
            pass

    hotkey_poller = Win32HotkeyPoller(app_config, on_toggle_hotkey)
    hotkey_poller.start()

    # 7. GUI 이벤트 루프와 100% 독립된 자가 치유 워치독 데몬 스레드
    #    Qt 메인 UI가 혹시 일시적으로 바쁘더라도 백그라운드에서 트래커 생존을 독자 감시·복구합니다.
    watchdog_stop_event = threading.Event()
    app_start_time = time.time()

    def watchdog_loop():
        while not watchdog_stop_event.wait(1.0):
            try:
                now = time.time()
                # 앱 실행 초기 6초는 카메라 하드웨어 초기화 및 해상도 협상 시간이므로 유예
                if now - app_start_time < 6.0:
                    continue

                with tracker_lock:
                    cur_tracker = tracker_ref[0]
                    if not cur_tracker or not cur_tracker.running:
                        continue

                    is_dead = not cur_tracker.is_alive()
                    is_hung = (now - getattr(cur_tracker, 'last_heartbeat', now)) > 4.0

                    if is_dead or is_hung:
                        print(f"[워치독] 카메라 또는 추적 스레드 멈춤 감지 (사망: {is_dead}, 멈춤: {is_hung}). 안전한 자동 복구를 시작합니다...")
                        old_enabled = getattr(cur_tracker, 'tracking_enabled', False)
                        try:
                            cur_tracker.stop_tracker()
                            if cur_tracker.cap and cur_tracker.cap.isOpened():
                                cur_tracker.cap.release()
                            if cur_tracker.is_alive():
                                cur_tracker.join(timeout=1.0)
                        except Exception as e:
                            print(f"[워치독] 기존 트래커 해제 예외: {e}")

                        new_tracker = create_tracker()
                        tracker_ref[0] = new_tracker
                        if gui:
                            gui.tracker = new_tracker
                        new_tracker.set_tracking(old_enabled)
                        new_tracker.start_tracker()
                        print("[워치독] 자가 치유 완료! 마우스 및 카메라가 정상 복구되었습니다.")
            except Exception as we:
                print(f"[워치독 예외 격리]: {we}")

    watchdog_thread = threading.Thread(target=watchdog_loop, name="TrackerWatchdog", daemon=True)
    watchdog_thread.start()

    # 8. 애플리케이션 종료 시 하드웨어 자원 완전 해제 훅 등록
    def clean_up():
        try:
            watchdog_stop_event.set()
            if hotkey_poller and hotkey_poller.is_alive():
                hotkey_poller.stop()
            if gui and gui.config.get("close_clickbar_on_exit", True):
                gui._terminate_click_bar()
            with tracker_lock:
                cur_tracker = tracker_ref[0]
                if cur_tracker:
                    cur_tracker.stop_tracker()
                    if cur_tracker.cap and cur_tracker.cap.isOpened():
                        cur_tracker.cap.release()
            if sys.platform == "win32":
                kernel32 = ctypes.windll.kernel32
                if _facetracker_show_event:
                    kernel32.CloseHandle(_facetracker_show_event)
                if _facetracker_mutex:
                    kernel32.CloseHandle(_facetracker_mutex)
        except Exception:
            pass

    app.aboutToQuit.connect(clean_up)

    # 트래커 백그라운드 스레드 시작
    tracker_ref[0].start_tracker()

    # Qt 메인 이벤트 루프 시작
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
